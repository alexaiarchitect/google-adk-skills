"""Read an ADK agent statically: tools, schemas, agents, and known problems.

Everything here works on the syntax tree. Nothing is imported, so a broken
dependency, a missing virtualenv or a side effect in module scope cannot affect
a review, and reviews run in any Python 3.10+.

What the model sees of a tool is its **name, docstring and type hints** - ADK
derives the function declaration from exactly those. So a tool whose docstring
does not say when to use it, or whose parameters are untyped, is a tool the
model has to guess about, and guessing shows up as a trajectory failure.

Three things decide whether a name in an eval trajectory is real:

* **bound** - the name reached an agent's ``tools=`` list. Only a bound name can
  appear in a trajectory.
* **defined** - the function is in this project's source, so its contract can be
  checked.
* **opaque** - a toolset, an ``AgentTool`` or a built-in tool object. It is real,
  it has a trajectory name, and nothing about its arguments is knowable here.

:func:`resolve_tool` is the single place those three are decided, so every
caller that reports "the agent does not define this tool" reports the same set.
"""

from __future__ import annotations

import ast
import builtins
import json
import re
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .env import classify_model_id, is_live_model_id, runner_at_least, version_at_least
from .report import Finding
from .skills import (
    MAX_INSTRUCTION_LINES,
    MAX_INSTRUCTION_TOKENS,
    MIN_DESCRIPTION_CHARS,
    UNREADABLE,
    SkillInfo,
    descriptions_overlap,
    inline_skill,
    load_skill_dir,
    load_skills_dir,
    repeated_share,
)

#: Constructors that build an LLM agent.
LLM_AGENT_CALLS = {"Agent", "LlmAgent"}
#: Workflow shells superseded by `google.adk.workflow.Workflow` in ADK 2.x.
DEPRECATED_AGENT_CALLS = {"SequentialAgent", "ParallelAgent", "LoopAgent"}
AGENT_CALLS = LLM_AGENT_CALLS | DEPRECATED_AGENT_CALLS | {"Workflow"}

#: Module-level names the ADK loader looks for. An assignment to one of these
#: whose right-hand side is an attribute of some object (`wrapper._agent`) hides
#: the agent behind a runtime object, so nothing about it can be read here.
EXPORT_NAMES = ("root_agent", "app", "agent")

#: Wrappers whose bound trajectory name is the *wrapped function's* name.
#: `FunctionTool(func=fn)` is reported to the model as `fn`, so an eval case
#: names `fn`, not the variable the wrapper was assigned to.
WRAPPER_TOOL_CALLS = {"FunctionTool", "LongRunningFunctionTool"}

#: Tool objects whose contract is not visible in this project's source. They are
#: real tools with real trajectory names, so they must never be reported as
#: "the agent does not define this".
OPAQUE_TOOL_CALLS = {
    "McpToolset",
    "VertexAiSearchTool",
    "PreloadMemoryTool",
    "LoadMemoryTool",
    "ExampleTool",
    "APIHubToolset",
    "OpenAPIToolset",
    "BigQueryToolset",
    "ApplicationIntegrationToolset",
    "LangchainTool",
    "CrewaiTool",
    "GoogleApiToolset",
    "ComputerUseToolset",
    "AgentTool",
    "GoogleSearchTool",
    "UrlContextTool",
    "BuiltInCodeExecutionTool",
}

#: Bare tool objects ADK exports ready-made.
OPAQUE_TOOL_NAMES = {
    "google_search",
    "built_in_code_execution",
    "url_context",
    "exit_loop",
    "transfer_to_agent",
    "load_artifacts",
    "load_memory",
    "preload_memory",
    "enterprise_web_search",
    "google_maps_grounding",
}

#: Parameter names and annotations ADK fills in; never part of the declaration.
IMPLICIT_SELF = ("self", "cls")

#: Annotations that mark a function as a plugin / callback hook rather than a
#: tool, which is where a direct `session.state[...]` write is legitimate.
HOOK_ANNOTATIONS = ("InvocationContext", "CallbackContext")
HOOK_PREFIXES = ("before_", "after_", "on_")

#: Kwargs `generate_content_config` must never carry: ADK owns them.
FORBIDDEN_GCC_FIELDS = {"tools", "system_instruction", "response_schema"}
#: Sampling kwargs that belong inside `generate_content_config`.
MISPLACED_MODEL_KWARGS = {
    "temperature",
    "top_p",
    "top_k",
    "max_output_tokens",
    "candidate_count",
    "stop_sequences",
    "seed",
    "safety_settings",
    "response_mime_type",
}

#: AGT084: model ids this plugin treats as thinking models, where
#: `max_output_tokens` also has to hold the reasoning. adk-docs lists no
#: thinking-capable ids, so the family is set here: every Gemini 2.5, 3.x and 4
#: text id (`gemini-4-carbon`, `gemini-4-hydrogen` in adk-recipes) and the
#: `-latest` aliases (Live and TTS ids excluded).
THINKING_MODEL_PREFIXES = ("gemini-2.5-", "gemini-3", "gemini-4")
THINKING_MODEL_ALIASES = ("gemini-flash-latest", "gemini-pro-latest", "gemini-flash-lite-latest")
#: Below this an output cap on a thinking model starts to cut reasoning short.
MIN_THINKING_OUTPUT_TOKENS = 1024
_SRC_THINKING_CAP = (
    'Google Developers Blog, "Cost per task: Using cheap classifiers to route across Gemini '
    'models and thinking levels" (https://developers.googleblog.com/cost-per-task-using-'
    "cheap-classifiers-to-route-across-gemini-models-and-thinking-levels/); thinking family "
    "set by this plugin (adk-docs lists no thinking model ids)"
)


def is_thinking_model_id(model: str | None) -> bool:
    """Is this a model id in the plugin's thinking family (:data:`THINKING_MODEL_PREFIXES`,
    :data:`THINKING_MODEL_ALIASES`)? Live and TTS ids are not."""
    if not model:
        return False
    model = str(model).strip().lower()
    model = model.removeprefix("models/")
    if is_live_model_id(model) or "-tts" in model:
        return False
    return model in THINKING_MODEL_ALIASES or model.startswith(THINKING_MODEL_PREFIXES)


BLOCKING_CALLS = {
    "time.sleep": "time.sleep",
    "requests.get": "requests",
    "requests.post": "requests",
    "requests.put": "requests",
    "requests.delete": "requests",
    "requests.request": "requests",
    "urllib.request.urlopen": "urllib",
    "subprocess.run": "subprocess",
    "subprocess.check_output": "subprocess",
    "socket.create_connection": "socket",
}

#: `ContextCacheConfig` fields and their pydantic bounds, read off
#: `agents/context_cache_config.py` (byte-identical in 2.9.2 and 2.11.0;
#: `extra="forbid"`). `None` means no numeric bound.
CACHE_CONFIG_BOUNDS: dict[str, tuple[str, int] | tuple[str, int, int] | None] = {
    "cache_intervals": ("range", 1, 100),
    "ttl_seconds": ("gt", 0),
    "min_tokens": ("ge", 0),
    "create_http_options": None,
}
#: An instruction at least this long (about 2,000 tokens at ~4 chars a token,
#: the Gemini 2.5 cache floor) is worth caching in a multi-turn session.
LARGE_INSTRUCTION_CHARS = 8000
#: The smallest cacheable prefix Gemini accepts: 2,048 tokens on Gemini 2.5,
#: 4,096 on Gemini 3 and later (`agents/context_cache_config.py` names only
#: Gemini 2.5 and Gemini 3, on main and 2.14.1; ADK lists no separate Gemini 4
#: floor, so the "Gemini 3" entry covers Gemini 4 too).
CACHE_FLOOR_TOKENS = {"Gemini 2.5": 2048, "Gemini 3": 4096}
#: Rough size of one tool declaration in the request, in tokens.
TOOL_DECLARATION_TOKENS = 60
#: Characters per token, for an order-of-magnitude estimate.
CHARS_PER_TOKEN = 4
#: Wrappers that hold `static_instruction` text: `types.Content(parts=[...])`,
#: `types.Part(text=...)`, `types.Part.from_text(text=...)`.
CONTENT_WRAPPER_CALLS = {"Content", "UserContent", "ModelContent", "Part", "from_text"}
#: Module roots whose calls make text differ between runs or requests.
DYNAMIC_CALL_ROOTS = {"datetime", "date", "time", "uuid", "random", "secrets"}
#: ADK's state placeholder syntax in an instruction: `{var}`, `{var?}`,
#: `{app:var}`, `{artifact.name}`. Only `instruction` is ever filled.
PLACEHOLDER_RE = re.compile(r"\{[A-Za-z_][\w.:]*\??\}")

#: Plugins `google.adk.plugins` exports, with the release that added them.
#: Several live in private modules and are lazily re-exported, so the public
#: import path is the package, never the module.
PLUGIN_EXPORTS: dict[str, str] = {
    "BasePlugin": "2.0",
    "DebugLoggingPlugin": "2.0",
    "LoggingPlugin": "2.0",
    "ReflectAndRetryToolPlugin": "2.0",
    "ReflectAndRetryModelPlugin": "2.0",
    "ToolCallIntegrityPlugin": "2.11",
    "ToolCallIntegrityError": "2.11",
}

#: `SkillToolset` and what it is built from (`tools/skill_toolset.py`,
#: `skills/models.py`, `skills/_utils.py`; 2.9.2 and 2.12.0 alike for the
#: shapes read here, with the lifecycle and discovery enums from 2.10).
SKILL_TOOLSET_CALLS = {"SkillToolset"}
SKILL_CALLS = {"Skill"}
SKILL_DIR_LOADERS = {"load_skill_from_dir": "one", "load_skills_from_dir": "many"}
#: Loaders whose skills exist only at runtime.
SKILL_REMOTE_LOADERS = {
    "load_skill_from_gcs_dir": "gcs",
    "load_skills_from_gcs_dir": "gcs",
    "list_skills_in_gcs_dir": "gcs",
}
#: The tools a SkillToolset generates. `list_skills` is dropped under
#: `SkillDiscoveryMode.EAGER`; `unload_skill` exists only with
#: `ADK_ENABLE_SKILL_LIFECYCLE`; `search_skills` only with a `registry`.
SKILL_TOOL_NAMES = (
    "list_skills",
    "load_skill",
    "load_skill_resource",
    "run_skill_script",
    "unload_skill",
    "search_skills",
)
SKILL_LIFECYCLE_MODES = ("PERSISTENT", "BOUNDED", "EPHEMERAL")
#: The release that added `SkillLifecycleConfig` / `SkillLifecycleMode` /
#: `SkillDiscoveryMode` (first tag v2.10.0).
SKILL_LIFECYCLE_SINCE = "2.10"

#: `EventsCompactionConfig` fields and bounds (`apps/_configs.py`, identical in
#: 2.9.2, 2.11.0 and 2.12.0; `extra="forbid"`, every field defaults to None, and
#: a model validator wants each trigger pair set together and at least one).
COMPACTION_CONFIG_BOUNDS: dict[str, tuple[str, int] | None] = {
    "summarizer": None,
    "compaction_interval": ("gt", 0),
    "overlap_size": ("ge", 0),
    "token_threshold": ("gt", 0),
    "event_retention_size": ("ge", 0),
}
COMPACTION_PAIRS = (
    ("compaction_interval", "overlap_size"),
    ("token_threshold", "event_retention_size"),
)
#: A conversation this long is where uncompacted history starts to dominate the
#: request; a user-simulation scenario can run longer still.
LONG_CONVERSATION_INVOCATIONS = 6
#: A tool result this large in chat history is re-sent on every later request.
LARGE_TOOL_RETURN_CHARS = 2000

_SRC_SKILL_TOOLSET = "adk-python: tools/skill_toolset.py"
_SRC_SKILL_MODELS = "adk-python: skills/models.py"
_SRC_COMPACTION = "adk-python: apps/_configs.py (EventsCompactionConfig)"
_SRC_LLM_AGENT = "adk-python: agents/llm_agent.py"
_SRC_CACHE_CONFIG = "adk-python: agents/context_cache_config.py"
_SRC_CACHE_DOC = "adk-docs: docs/context/caching.md"
_SRC_BASE_AGENT = "adk-python: agents/base_agent.py"
_SRC_FUNCTION_TOOL = "adk-python: tools/function_tool.py"
_SRC_FUNCTION_DOC = "adk-docs: docs/tools-custom/function-tools.md"
_SRC_STATE_DOC = "adk-docs: docs/sessions/state.md"
_SRC_WORKFLOW = "adk-docs: docs/2.0/index.md"


# ---------------------------------------------------------------------------
# data
# ---------------------------------------------------------------------------


@dataclass
class FieldSpec:
    """One Pydantic model field and the constraints an eval case must respect."""

    name: str
    annotation: str | None = None
    required: bool = True
    literal_values: list[Any] = field(default_factory=list)
    pattern: str | None = None
    ge: float | None = None
    le: float | None = None
    gt: float | None = None
    lt: float | None = None
    min_length: int | None = None
    max_length: int | None = None
    default: Any = None
    description: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            k: v
            for k, v in asdict(self).items()
            if v not in (None, [], False) or k in ("name", "required")
        }


@dataclass
class ModelSpec:
    name: str
    fields: list[FieldSpec] = field(default_factory=list)
    base: str | None = None
    lineno: int = 0

    def field_map(self) -> dict[str, FieldSpec]:
        return {f.name: f for f in self.fields}

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "base": self.base,
            "fields": [f.to_dict() for f in self.fields],
        }


@dataclass
class ParamSpec:
    name: str
    annotation: str | None = None
    has_default: bool = False
    model: str | None = None  # a Pydantic model used as the parameter type
    injected: bool = False  # ToolContext / CallbackContext, not part of the schema

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v not in (None, False)} | {
            "name": self.name
        }


@dataclass
class ToolSpec:
    name: str
    params: list[ParamSpec] = field(default_factory=list)
    docstring: str | None = None
    returns: str | None = None
    is_async: bool = False
    lineno: int = 0
    raises: list[str] = field(default_factory=list)
    returns_dict: bool = False
    dict_keys: list[str] = field(default_factory=list)
    blocking_calls: list[str] = field(default_factory=list)
    file: str | None = None
    resolved: bool = True
    #: `*args` / `**kwargs`: the declaration is open, so an argument this
    #: extractor cannot see is not necessarily an argument the tool rejects.
    has_var_args: bool = False
    has_var_kwargs: bool = False
    decorators: list[str] = field(default_factory=list)
    #: The longest string literal this tool returns (directly, or as a value of
    #: a returned dict), in characters.
    large_return_chars: int = 0
    #: Names returned bare (`return POLICY_TEXT`), resolved against module
    #: string constants once every file is read.
    returned_names: list[str] = field(default_factory=list)
    #: `async def` with `yield` in its own body (or annotated `AsyncGenerator` /
    #: `AsyncIterator`): a streaming tool, NON_BLOCKING only under `run_live`.
    is_streaming: bool = False
    #: `yield` statements in the body, counted statically (a loop counts once).
    yield_count: int = 0

    @property
    def schema_params(self) -> list[ParamSpec]:
        return [p for p in self.params if not p.injected]

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "params": [p.to_dict() for p in self.params],
            "has_docstring": bool(self.docstring),
            "returns": self.returns,
            "is_async": self.is_async,
            "returns_dict": self.returns_dict,
            "dict_keys": self.dict_keys,
            "raises": self.raises,
            "blocking_calls": self.blocking_calls,
            "resolved": self.resolved,
            "has_var_args": self.has_var_args,
            "has_var_kwargs": self.has_var_kwargs,
            "large_return_chars": self.large_return_chars,
            "is_streaming": self.is_streaming,
        }


@dataclass
class AgentSpec:
    var: str | None
    call: str
    name: str | None = None
    model: str | None = None
    model_expr: str | None = None
    model_from_env: bool = False
    instruction_len: int = 0
    instruction_text: str | None = None
    has_instruction: bool = False
    #: True when `instruction=` is a callable (an `InstructionProvider`) rather
    #: than text: the specification is built at runtime and cannot be read here.
    instruction_is_dynamic: bool = False
    #: `static_instruction=` is set. ADK sends it verbatim as the system
    #: instruction (no placeholder filling) and it is the cacheable prefix.
    has_static_instruction: bool = False
    static_instruction_len: int = 0
    static_instruction_text: str | None = None
    #: Why the static instruction is not byte-identical from run to run
    #: (f-string, `.format`, `%`, a clock or random call, a `{var}`
    #: placeholder, an InstructionProvider). Empty when it is a plain literal.
    static_instruction_dynamic: list[str] = field(default_factory=list)
    has_global_instruction: bool = False
    tools: list[str] = field(default_factory=list)
    #: Toolsets, `AgentTool`s and built-in tool objects bound to this agent.
    opaque_tools: list[str] = field(default_factory=list)
    #: True when `tools=` is an expression this extractor cannot read, e.g.
    #: `tools=build_tools()`. Absence of a name then proves nothing.
    tools_unresolved: bool = False
    #: True for `Agent(**kwargs)`: every kwarg is decided at runtime, so a
    #: missing `name` or `instruction` here is unknowable rather than absent.
    kwargs_unresolved: bool = False
    sub_agents: list[str] = field(default_factory=list)
    output_schema: str | None = None
    input_schema: str | None = None
    output_key: str | None = None
    callbacks: list[str] = field(default_factory=list)
    kwargs: list[str] = field(default_factory=list)
    gcc_forbidden: list[str] = field(default_factory=list)
    #: `generate_content_config`'s `max_output_tokens` when it is a readable int.
    gcc_max_output_tokens: int | None = None
    #: The same config turns thinking off: `thinking_budget=0` or
    #: `thinking_level=MINIMAL` in its `thinking_config`.
    gcc_thinking_off: bool = False
    #: `include_contents=` as written: "default", "none", the source text of
    #: an expression, or None when unset (ADK's default is "default").
    include_contents: str | None = None
    #: `model=CascadeLive(...)` (google.adk.live, 2.13): runs under `run_live`
    #: although the inner model id is a text model.
    model_is_cascade: bool = False
    #: A module string constant `model=` names, kept apart from `model` so the
    #: model-policy rules keep their meaning; used only to tell live from text.
    model_constant: str | None = None
    #: AGT085: `max_parallel_workers=` is passed at all (any value, even None).
    max_parallel_workers_set: bool = False
    #: Its value when a literal or module constant: an int, or None for `None`.
    max_parallel_workers: int | None = None
    #: True when that value could not be read (an expression).
    max_parallel_workers_unread: bool = False
    #: `parallel_worker=` as written: True/False when readable, None when unset
    #: or an expression (see `parallel_worker_set`).
    parallel_worker: bool | None = None
    parallel_worker_set: bool = False
    #: AGT090: the class `model=` builds (`Claude`, `AnthropicLlm`, `LiteLlm`,
    #: `Gemini`, ...) after following a module constant; None for a string id.
    model_wrapper: str | None = None
    #: AGT090: `temperature` / `top_p` / `top_k` set in `generate_content_config`
    #: to anything but a literal None, in that order.
    gcc_sampling: list[str] = field(default_factory=list)
    #: AGT090: the same config turns Claude thinking or effort on
    #: (`thinking_budget` a non-zero int, or `effort=` not None); "" when not.
    gcc_reasoning: str = ""
    lineno: int = 0
    file: str | None = None

    @property
    def spec_text(self) -> str | None:
        """The text the agent's rules are written in: the static instruction
        (the cached system prefix) followed by the instruction, when readable."""
        parts = [t for t in (self.static_instruction_text, self.instruction_text) if t]
        return "\n\n".join(parts) if parts else None

    @property
    def cache_prefix_chars(self) -> int:
        """Characters of instruction in the cacheable prefix: the static
        instruction when there is one, else the instruction."""
        return self.static_instruction_len if self.has_static_instruction else self.instruction_len

    @property
    def cache_prefix_tokens_estimate(self) -> int:
        """Rough tokens in the prefix a context cache would store: instruction
        characters / 4, plus ~60 tokens per bound tool declaration."""
        tools = len(self.tools) + len(self.opaque_tools)
        return self.cache_prefix_chars // CHARS_PER_TOKEN + TOOL_DECLARATION_TOKENS * tools

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("instruction_text", None)
        data.pop("static_instruction_text", None)
        data["cache_prefix_tokens_estimate"] = self.cache_prefix_tokens_estimate
        return data


@dataclass
class AppSpec:
    var: str
    name: str | None = None
    plugins: list[str] = field(default_factory=list)
    root_agent: str | None = None
    kwargs: list[str] = field(default_factory=list)
    #: `context_cache_config=` is set to something other than `None`.
    context_cache_set: bool = False
    #: The `ContextCacheConfig(...)` kwargs, literal values where readable and
    #: the source text otherwise. None when unset or not a readable call.
    context_cache_config: dict[str, Any] | None = None
    #: Source text when the config is set but not a readable constructor call.
    context_cache_expr: str | None = None
    #: `events_compaction_config=` is set to something other than `None`.
    events_compaction_set: bool = False
    #: The `EventsCompactionConfig(...)` kwargs, as for the cache config.
    events_compaction_config: dict[str, Any] | None = None
    events_compaction_expr: str | None = None
    lineno: int = 0
    file: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SkillToolsetSpec:
    """One `SkillToolset(...)` and the skills it registers."""

    var: str | None
    file: str | None = None
    lineno: int = 0
    skills: list[SkillInfo] = field(default_factory=list)
    #: True when the registered set cannot be read: a registry, GCS, or an
    #: expression built at runtime. EVS074 / EVS073 then stay silent.
    skills_unresolved: bool = False
    unresolved_reason: str | None = None
    registry: bool = False
    #: "LAZY", "EAGER", the source text of an expression, or None (LAZY).
    discovery_mode: str | None = None
    #: `SkillLifecycleConfig(...)` kwargs: literals, mode names ("BOUNDED"),
    #: `{skill: mode}` for `skill_overrides`, source text otherwise.
    lifecycle_config: dict[str, Any] | None = None
    lifecycle_expr: str | None = None
    tool_name_prefix: str | None = None
    kwargs: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        """The name this toolset carries in an agent's `opaque_tools`."""
        return self.var or "SkillToolset"

    @property
    def tool_names(self) -> list[str]:
        """The tools this toolset can put in a trajectory, prefixed as ADK does."""
        names = [
            n
            for n in SKILL_TOOL_NAMES
            if not (n == "list_skills" and self.discovery_mode == "EAGER")
            and not (n == "search_skills" and not self.registry)
        ]
        if self.tool_name_prefix:
            names = [f"{self.tool_name_prefix}_{n}" for n in names]
        return names

    def to_dict(self) -> dict[str, Any]:
        return {
            "var": self.var,
            "file": self.file,
            "lineno": self.lineno,
            "skills": [skill.to_dict() for skill in self.skills],
            "skills_unresolved": self.skills_unresolved,
            "unresolved_reason": self.unresolved_reason,
            "registry": self.registry,
            "discovery_mode": self.discovery_mode,
            "lifecycle_config": self.lifecycle_config,
            "lifecycle_expr": self.lifecycle_expr,
            "tool_name_prefix": self.tool_name_prefix,
            "tools": self.tool_names,
        }


@dataclass
class StateWrite:
    """One direct `session.state[...] = ...`, and where it sits."""

    path: str
    lineno: int
    text: str
    enclosing: str | None = None
    is_hook: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ToolBinding:
    """What a trajectory name actually refers to in this project."""

    name: str
    #: defined | opaque | defined_not_bound | unresolved | unknown
    status: str
    spec: ToolSpec | None = None
    reason: str | None = None

    @property
    def is_real(self) -> bool:
        """Could a run legitimately emit this name?"""
        return self.status in ("defined", "opaque", "unresolved")

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "status": self.status, "reason": self.reason}


@dataclass
class ModuleFacts:
    """Everything statically knowable about one agent project."""

    files: list[str] = field(default_factory=list)
    tools: dict[str, ToolSpec] = field(default_factory=dict)
    models: dict[str, ModelSpec] = field(default_factory=dict)
    agents: list[AgentSpec] = field(default_factory=list)
    apps: list[AppSpec] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    imports: set[str] = field(default_factory=set)
    #: Module-level string constants, so `instruction=INSTRUCTION` and
    #: `instruction=prompt.SYSTEM` resolve to their text.
    str_constants: dict[str, str] = field(default_factory=dict)
    #: Module-level constants whose value comes from the environment, e.g.
    #: `MODEL = os.getenv("MODEL_NAME", "gemini-flash-latest")`, mapped to their
    #: fallback literal when there is one. `model=MODEL` is then env-driven.
    env_constants: dict[str, str | None] = field(default_factory=dict)
    #: Every module-level `NAME = <expr>`, so `static_instruction=STATIC` and
    #: `context_cache_config=CACHE` can be followed to what they hold.
    expr_constants: dict[str, ast.expr] = field(default_factory=dict)
    #: `from google.adk.plugins._private import X` style imports of a plugin
    #: the package re-exports: (file, line, module, name).
    private_plugin_imports: list[tuple[str, int, str, str]] = field(default_factory=list)
    #: Module-level `TOOLS = [...]`, so `tools=TOOLS` and `tools=[*TOOLS]`
    #: resolve. Values are the raw element expressions.
    list_constants: dict[str, list[Any]] = field(default_factory=dict)
    #: `CHECK = FunctionTool(func=check_condition)` -> {"CHECK": "check_condition"}.
    #: The trajectory carries the wrapped function's name, not the variable's.
    tool_aliases: dict[str, str] = field(default_factory=dict)
    #: `SKILLS = McpToolset(...)` -> {"SKILLS": "toolset"}.
    opaque_constants: dict[str, str] = field(default_factory=dict)
    #: Trajectory name -> why nothing about its contract is knowable here.
    opaque_tools: dict[str, str] = field(default_factory=dict)
    #: `AgentTool(agent=x)` bindings still to be resolved to the agent's `name`.
    _agent_tool_refs: list[str] = field(default_factory=list)
    #: Opaque `agent_tool` label (or `T = AgentTool(agent=x)` constant) -> the
    #: variable `x` it wraps, when `agent=` is a plain name. For AGT082.
    agent_tool_targets: dict[str, str] = field(default_factory=dict)
    #: Every definition seen for a name, before collision resolution.
    tool_candidates: dict[str, list[ToolSpec]] = field(default_factory=dict)
    #: file -> the `from module import name` pairs it declares, as "module.name".
    file_imports: dict[str, set[str]] = field(default_factory=dict)
    #: A name defined in more than one module, with the files it came from.
    tool_collisions: dict[str, list[str]] = field(default_factory=dict)
    #: Every module-level function name, so `instruction=build_prompt` can be
    #: told apart from `instruction=PROMPT`.
    callables: set[str] = field(default_factory=set)
    state_writes: list[StateWrite] = field(default_factory=list)
    syntax_errors: list[str] = field(default_factory=list)
    #: Export name -> the expression it was assigned, for exports that resolve to
    #: an object's attribute rather than to an `Agent(...)`/`App(...)` call, e.g.
    #: ``{"root_agent": "coordinator_wrapper._agent"}``.
    unresolved_exports: dict[str, str] = field(default_factory=dict)
    skill_toolsets: list[SkillToolsetSpec] = field(default_factory=list)
    #: `NAME.append(x)` / `NAME.extend(xs)` anywhere in a file, so a skills
    #: list filled in a loop (`skills.append(load_skill_from_gcs_dir(...))`)
    #: is seen to be filled.
    list_mutations: dict[str, list[ast.expr]] = field(default_factory=dict)

    @property
    def skills(self) -> list[SkillInfo]:
        return [skill for toolset in self.skill_toolsets for skill in toolset.skills]

    @property
    def registered_skill_names(self) -> set[str] | None:
        """Every skill name the agent's toolsets register, or None when there is
        no SkillToolset at all (then `load_skill` is not a tool, which EVS036
        reports) or the set is unknowable (a registry, GCS, or a list built at
        run time)."""
        if not self.skill_toolsets:
            return None
        if any(toolset.skills_unresolved for toolset in self.skill_toolsets):
            return None
        return {skill.name for skill in self.skills if skill.name}

    @property
    def app(self) -> AppSpec | None:
        """The App a loader would find.

        A project may build several (a factory plus a test double); the loader
        imports `agent.py` or the package `__init__.py`, so prefer one declared
        there before falling back to the first seen.
        """
        for app in self.apps:
            if Path(app.file or "").name in ("agent.py", "__init__.py"):
                return app
        return self.apps[0] if self.apps else None

    @property
    def agent_unresolved_reason(self) -> str | None:
        """Why the exported agent cannot be read from the source, if it cannot.

        Two shapes defeat static reading, and both are in real projects:

        * ``Agent(**kwargs)`` - the kwargs dict is assembled at runtime, often
          conditionally, so `name`, `model`, `instruction` and `tools` are all
          unknowable rather than absent;
        * ``root_agent = wrapper._agent`` - the export is an attribute of an
          object built at import time, so there is no constructor call to read.

        Returning a reason is what lets every check that depends on those fields
        say it was skipped instead of quietly reporting nothing.
        """
        reasons: list[str] = []
        agent = self.root_agent()
        if agent is not None and agent.kwargs_unresolved:
            reasons.append(
                f"`{agent.call}(**kwargs)` at {Path(agent.file or '?').name}:{agent.lineno} "
                "builds every field at runtime"
            )
        for var, expr in sorted(self.unresolved_exports.items()):
            reasons.append(
                f"`{var} = {expr}` exports an attribute of an object, not an "
                f"{'App' if var == 'app' else 'Agent'}(...) call"
            )
        return "; ".join(reasons) or None

    @property
    def agent_unresolved(self) -> bool:
        """True when the exported agent's construction is not statically readable."""
        return self.agent_unresolved_reason is not None

    @property
    def tools_unresolved(self) -> bool:
        """Did any agent bind tools through an expression we could not read?

        An unreadable agent construction counts: a tool list that is never
        written down cannot be enumerated, so the absence of a name proves
        nothing about the run.
        """
        return any(agent.tools_unresolved for agent in self.agents) or self.agent_unresolved

    @property
    def bound_tool_names(self) -> set[str]:
        """Function-like tool names passed to an agent.

        Deliberately excludes opaque tools: this set drives tool *coverage* and
        the AGT04x contract review, both of which only make sense for a tool
        whose source is here.
        """
        names: set[str] = set()
        for agent in self.agents:
            names.update(agent.tools)
        return names

    @property
    def opaque_tool_names(self) -> set[str]:
        return set(self.opaque_tools)

    @property
    def trajectory_tool_names(self) -> set[str]:
        """Every name a real run could emit: bound functions plus opaque tools."""
        return self.bound_tool_names | self.opaque_tool_names

    @property
    def tool_names(self) -> set[str]:
        return set(self.bound_tool_names) | set(self.tools)

    def root_agent(self) -> AgentSpec | None:
        for agent in self.agents:
            if agent.var == "root_agent":
                return agent
        return self.agents[0] if self.agents else None

    def resolve(self, name: str) -> ToolBinding:
        return resolve_tool(self, name)

    def to_dict(self) -> dict[str, Any]:
        return {
            "files": self.files,
            "tools": {name: spec.to_dict() for name, spec in self.tools.items()},
            "models": {name: spec.to_dict() for name, spec in self.models.items()},
            "agents": [agent.to_dict() for agent in self.agents],
            "app": self.app.to_dict() if self.app else None,
            "bound_tools": sorted(self.bound_tool_names),
            "opaque_tools": dict(sorted(self.opaque_tools.items())),
            "tools_unresolved": self.tools_unresolved,
            "agent_unresolved": self.agent_unresolved,
            "agent_unresolved_reason": self.agent_unresolved_reason,
            "unresolved_exports": dict(sorted(self.unresolved_exports.items())),
            "tool_collisions": self.tool_collisions,
            "state_writes": [w.to_dict() for w in self.state_writes],
            "syntax_errors": self.syntax_errors,
            "skill_toolsets": [t.to_dict() for t in self.skill_toolsets],
            "skills": [skill.to_dict() for skill in self.skills],
        }


# ---------------------------------------------------------------------------
# small AST helpers
# ---------------------------------------------------------------------------


def _literal(node: ast.AST | None) -> Any:
    if node is None:
        return None
    try:
        return ast.literal_eval(node)
    except Exception:
        return None


def _name_of(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Call):
        return _name_of(node.func)
    return None


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return ""


def _unparse(node: ast.AST | None) -> str | None:
    if node is None:
        return None
    try:
        return ast.unparse(node)
    except Exception:
        return None


def _kwarg(call: ast.Call, name: str) -> ast.expr | None:
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    return None


def _list_names(node: ast.AST | None) -> list[str]:
    if not isinstance(node, (ast.List, ast.Tuple)):
        return []
    names: list[str] = []
    for element in node.elts:
        name = _name_of(element)
        if name:
            names.append(name)
    return names


def _is_opaque_call(call_name: str | None) -> bool:
    """Is this constructor a tool object whose contract lives outside the source?"""
    if not call_name:
        return False
    if call_name in WRAPPER_TOOL_CALLS:
        return False
    # `build_skill_toolset(...)` is as much a toolset factory as `McpToolset`:
    # both hand back an object whose tool names are decided at runtime.
    return call_name in OPAQUE_TOOL_CALLS or call_name.lower().endswith("toolset")


def _wrapped_function(call: ast.Call) -> str | None:
    """The function inside `FunctionTool(fn)` / `FunctionTool(func=fn)`."""
    inner = _kwarg(call, "func")
    if inner is None and call.args:
        inner = call.args[0]
    return _name_of(inner)


def _agent_tool_target(call: ast.Call) -> str | None:
    """The variable an `AgentTool(agent=x)` / `AgentTool(x)` wraps, if a plain name."""
    agent = _kwarg(call, "agent") or (call.args[0] if call.args else None)
    return agent.id if isinstance(agent, ast.Name) else None


def _opaque_label(call: ast.Call, call_name: str, fallback: str | None = None) -> str:
    """The trajectory-visible name of an opaque tool object, best effort."""
    literal = _literal(_kwarg(call, "name"))
    if isinstance(literal, str) and literal:
        return literal
    if call_name == "AgentTool":
        agent = _kwarg(call, "agent") or (call.args[0] if call.args else None)
        agent_name = _name_of(agent)
        if agent_name:
            return agent_name
    return fallback or call_name


@dataclass
class Binding:
    """The result of reading one `tools=` expression."""

    bound: list[str] = field(default_factory=list)
    opaque: list[tuple[str, str]] = field(default_factory=list)
    #: False when part of the expression could not be read at all.
    resolved: bool = True


def _binding_names(node: ast.AST | None, facts: ModuleFacts, _depth: int = 0) -> Binding:
    """Read an agent's `tools=` expression into trajectory names.

    Handles the shapes real agents use: a literal list, a module-level constant,
    `[*BASE, extra]`, `FunctionTool(func=fn)` and its module-level alias,
    `AgentTool(agent=x)`, toolsets, and ADK's ready-made tool objects. Anything
    else - `tools=build_tools()`, a comprehension - leaves `resolved` False,
    which is the difference between "this agent has no such tool" and "we could
    not tell".
    """
    result = Binding()
    if node is None or _depth > 6:
        return result

    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        for element in node.elts:
            inner = _binding_names(element, facts, _depth + 1)
            result.bound.extend(inner.bound)
            result.opaque.extend(inner.opaque)
            result.resolved = result.resolved and inner.resolved
        return result

    if isinstance(node, ast.Starred):
        return _binding_names(node.value, facts, _depth + 1)

    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _binding_names(node.left, facts, _depth + 1)
        right = _binding_names(node.right, facts, _depth + 1)
        return Binding(
            bound=left.bound + right.bound,
            opaque=left.opaque + right.opaque,
            resolved=left.resolved and right.resolved,
        )

    if isinstance(node, (ast.Name, ast.Attribute)):
        name = _name_of(node)
        if not name:
            return Binding(resolved=False)
        if name in facts.tool_aliases:
            return Binding(bound=[facts.tool_aliases[name]])
        if name in facts.opaque_constants:
            return Binding(opaque=[(name, facts.opaque_constants[name])])
        if name in OPAQUE_TOOL_NAMES:
            return Binding(opaque=[(name, "builtin")])
        if name in facts.list_constants:
            inner = Binding()
            for element in facts.list_constants[name]:
                part = _binding_names(element, facts, _depth + 1)
                inner.bound.extend(part.bound)
                inner.opaque.extend(part.opaque)
                inner.resolved = inner.resolved and part.resolved
            return inner
        return Binding(bound=[name])

    if isinstance(node, ast.Call):
        call_name = _name_of(node.func)
        if call_name in WRAPPER_TOOL_CALLS:
            wrapped = _wrapped_function(node)
            return Binding(bound=[wrapped]) if wrapped else Binding(resolved=False)
        if call_name == "AgentTool":
            label = _opaque_label(node, call_name)
            target = _agent_tool_target(node)
            if target:
                facts.agent_tool_targets.setdefault(label, target)
            # The agent's declared `name=` may live in a file not parsed yet, so
            # record the variable and swap it for the name in a later pass.
            facts._agent_tool_refs.append(label)
            return Binding(opaque=[(label, "agent_tool")])
        if _is_opaque_call(call_name):
            return Binding(opaque=[(_opaque_label(node, call_name or ""), "toolset")])
        return Binding(resolved=False)

    return Binding(resolved=False)


def _string_value(node: ast.AST | None, constants: dict[str, str] | None = None) -> str | None:
    """Best-effort text of a string expression.

    Handles literals, f-strings, concatenation, `join`/`dedent`, and references
    to module-level string constants (including `prompt.SYSTEM` style
    attributes), which is how most real agents hold their instruction.
    """
    constants = constants or {}
    literal = _literal(node)
    if isinstance(literal, str):
        return literal
    if isinstance(node, ast.Name):
        return constants.get(node.id)
    if isinstance(node, ast.Attribute):
        return constants.get(node.attr)
    if isinstance(node, ast.JoinedStr):
        return "".join(
            part.value
            for part in node.values
            if isinstance(part, ast.Constant) and isinstance(part.value, str)
        )
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _string_value(node.left, constants) or ""
        right = _string_value(node.right, constants) or ""
        return left + right
    # "".join([...]) and textwrap.dedent("""...""")
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in ("join", "dedent", "format")
    ):
        parts = [_string_value(arg, constants) for arg in node.args]
        if isinstance(node.func.value, (ast.List, ast.Tuple)):
            parts = [_string_value(e, constants) for e in node.func.value.elts]
        return "".join(p for p in parts if p)
    return None


def _env_fallback(node: ast.AST | None) -> str | None:
    """The default in `os.getenv("X", "default")`, when there is one."""
    if isinstance(node, ast.Call) and _name_of(node) in ("getenv", "get") and len(node.args) >= 2:
        fallback = _literal(node.args[1])
        return fallback if isinstance(fallback, str) else None
    return None


def _env_lookup(node: ast.AST | None) -> bool:
    """Is this expression reading the model id from the environment?"""
    if node is None:
        return False
    text = _unparse(node) or ""
    return "environ" in text or "getenv" in text


# ---------------------------------------------------------------------------
# extraction
# ---------------------------------------------------------------------------


def _is_pydantic_model(node: ast.ClassDef) -> str | None:
    for base in node.bases:
        name = _name_of(base)
        if name in ("BaseModel", "RootModel"):
            return name
    return None


def _is_ellipsis(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is Ellipsis


def _field_default(call: ast.Call) -> bool:
    """`Field(...)` gives a default: a positional or `default=` one other than
    `...` (which means required), or `default_factory=`."""
    defaults = [*call.args[:1], *(kw.value for kw in call.keywords if kw.arg == "default")]
    if any(not _is_ellipsis(default) for default in defaults):
        return True
    return any(kw.arg == "default_factory" for kw in call.keywords)


def _annotated_default(annotation: ast.expr | None) -> bool:
    """`Annotated[T, Field(default=...)]`: the default is in the metadata."""
    if not (isinstance(annotation, ast.Subscript) and _name_of(annotation.value) == "Annotated"):
        return False
    metadata = annotation.slice.elts[1:] if isinstance(annotation.slice, ast.Tuple) else []
    return any(
        isinstance(item, ast.Call) and _name_of(item.func) == "Field" and _field_default(item)
        for item in metadata
    )


def _field_spec(name: str, annotation: ast.expr | None, value: ast.expr | None) -> FieldSpec:
    spec = FieldSpec(name=name, annotation=_unparse(annotation))

    if annotation is not None:
        text = spec.annotation or ""
        if isinstance(annotation, ast.Subscript) and _name_of(annotation.value) == "Literal":
            spec.literal_values = [
                _literal(element)
                for element in (
                    annotation.slice.elts
                    if isinstance(annotation.slice, ast.Tuple)
                    else [annotation.slice]
                )
            ]
        elif "Literal[" in text:
            inner = text[text.index("Literal[") + 8 :]
            inner = inner.rsplit("]", 1)[0]
            try:
                spec.literal_values = list(ast.literal_eval(f"[{inner}]"))
            except Exception:
                pass
        # Pydantic v2 requires a field without a default even when it may be None
        # (`Optional[str]`, `str | None`): ADK's declaration lists it in `required`
        # and validation fails without it. Only a default makes a field optional,
        # here or in `Annotated[..., Field(default=...)]`. A ClassVar or a private
        # `_name` is not a field at all.
        not_a_field = text.startswith(("ClassVar", "typing.ClassVar")) or name.startswith("_")
        if not_a_field or _annotated_default(annotation):
            spec.required = False

    if value is None:
        return spec

    if isinstance(value, ast.Call) and _name_of(value) == "Field":
        positional_default = value.args[0] if value.args else None
        if positional_default is not None and not _is_ellipsis(positional_default):
            spec.required = False
            spec.default = _literal(positional_default)
        for keyword in value.keywords:
            target = keyword.arg
            if target == "pattern" or target == "regex":
                spec.pattern = _literal(keyword.value)
            elif target in ("ge", "le", "gt", "lt", "min_length", "max_length"):
                setattr(spec, target, _literal(keyword.value))
            elif target == "description":
                spec.description = _literal(keyword.value)
            elif target == "default":
                if not _is_ellipsis(keyword.value):
                    spec.required = False
                    spec.default = _literal(keyword.value)
            elif target == "default_factory":
                spec.required = False
    elif not _is_ellipsis(value):  # `x: str = ...` is required too
        spec.required = False
        spec.default = _literal(value)
    return spec


def _collect_model(node: ast.ClassDef, base: str) -> ModelSpec:
    spec = ModelSpec(name=node.name, base=base, lineno=node.lineno)
    for item in node.body:
        if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
            spec.fields.append(_field_spec(item.target.id, item.annotation, item.value))
        elif isinstance(item, ast.Assign):
            for target in item.targets:
                if isinstance(target, ast.Name) and not target.id.startswith("model_config"):
                    spec.fields.append(_field_spec(target.id, None, item.value))
    return spec


INJECTED_ANNOTATIONS = {"ToolContext", "CallbackContext", "Context", "InputStream"}


def _is_hook(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Is this a plugin or callback hook rather than ordinary agent code?

    ADK hands a hook the invocation context precisely so it can read and write
    session state, so a direct `session.state[...]` write inside one is the
    documented shape, not the mistake AGT013 is looking for.
    """
    if node.name.startswith(HOOK_PREFIXES):
        return True
    for arg in [*node.args.args, *node.args.kwonlyargs, *node.args.posonlyargs]:
        annotation = _unparse(arg.annotation) or ""
        if any(marker in annotation for marker in HOOK_ANNOTATIONS):
            return True
    return False


def _collect_tool(
    node: ast.FunctionDef | ast.AsyncFunctionDef, models: dict[str, ModelSpec]
) -> ToolSpec:
    spec = ToolSpec(
        name=node.name,
        docstring=ast.get_docstring(node),
        returns=_unparse(node.returns),
        is_async=isinstance(node, ast.AsyncFunctionDef),
        lineno=node.lineno,
    )

    args = node.args
    spec.has_var_args = args.vararg is not None
    spec.has_var_kwargs = args.kwarg is not None
    defaults_start = len(args.args) - len(args.defaults)
    for index, arg in enumerate(args.args):
        # A bound method reaches here only when a module-level function shares
        # its name; `self` is never part of the declaration ADK builds.
        if index == 0 and arg.arg in IMPLICIT_SELF:
            continue
        annotation = _unparse(arg.annotation)
        param = ParamSpec(
            name=arg.arg,
            annotation=annotation,
            has_default=index >= defaults_start,
        )
        base_annotation = (annotation or "").replace("Optional[", "").rstrip("]")
        if base_annotation in INJECTED_ANNOTATIONS or arg.arg in (
            "tool_context",
            "callback_context",
        ):
            param.injected = True
        if base_annotation in models:
            param.model = base_annotation
        spec.params.append(param)
    for arg, default in zip(args.kwonlyargs, args.kw_defaults, strict=True):
        annotation = _unparse(arg.annotation)
        # `kw_defaults` holds None for a keyword-only parameter without a default,
        # which ADK declares required (`def f(order_id, *, region)`).
        param = ParamSpec(name=arg.arg, annotation=annotation, has_default=default is not None)
        if (annotation or "") in INJECTED_ANNOTATIONS or arg.arg in (
            "tool_context",
            "callback_context",
        ):
            param.injected = True
        spec.params.append(param)

    for child in ast.walk(node):
        if isinstance(child, ast.Raise):
            exc = _name_of(child.exc) if child.exc is not None else "re-raise"
            spec.raises.append(exc or "raise")
        elif isinstance(child, ast.Return):
            returned = [child.value] if child.value is not None else []
            if isinstance(child.value, ast.Dict):
                returned.extend(v for v in child.value.values if v is not None)
            for value in returned:
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    spec.large_return_chars = max(spec.large_return_chars, len(value.value))
                elif isinstance(value, ast.JoinedStr):
                    size = sum(
                        len(p.value)
                        for p in value.values
                        if isinstance(p, ast.Constant) and isinstance(p.value, str)
                    )
                    spec.large_return_chars = max(spec.large_return_chars, size)
                elif isinstance(value, ast.BinOp) and isinstance(value.op, ast.Mult):
                    text, count = _literal(value.left), _literal(value.right)
                    if isinstance(count, str):
                        text, count = count, text
                    if (
                        isinstance(text, str)
                        and isinstance(count, int)
                        and not isinstance(count, bool)
                    ):
                        spec.large_return_chars = max(spec.large_return_chars, len(text) * count)
                elif isinstance(value, ast.Name) and value.id not in spec.returned_names:
                    spec.returned_names.append(value.id)
            if isinstance(child.value, ast.Dict):
                spec.returns_dict = True
                for key in child.value.keys:
                    literal = _literal(key)
                    if isinstance(literal, str) and literal not in spec.dict_keys:
                        spec.dict_keys.append(literal)
        elif isinstance(child, ast.Call):
            dotted = _dotted(child.func)
            if dotted in BLOCKING_CALLS and not spec.is_async:
                spec.blocking_calls.append(dotted)
    if (spec.returns or "").startswith(("dict", "Dict", "typing.Dict")):
        spec.returns_dict = True
    if spec.is_async:
        spec.yield_count = _own_yields(node)
        annotated = re.search(r"\bAsync(?:Generator|Iterator)\b", spec.returns or "")
        spec.is_streaming = spec.yield_count > 0 or bool(annotated)
    return spec


def _own_yields(node: ast.AST) -> int:
    """`yield` expressions in a function's own body, not in nested functions."""
    count = 0
    stack = list(ast.iter_child_nodes(node))
    while stack:
        child = stack.pop()
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(child, (ast.Yield, ast.YieldFrom)):
            count += 1
        stack.extend(ast.iter_child_nodes(child))
    return count


def _resolve_model(
    node: ast.expr | None, env_constants: dict[str, str | None]
) -> tuple[str | None, bool]:
    """(model id, came from the environment) for a `model=` expression.

    Handles a literal, `os.getenv("MODEL_NAME", "default")` inline, a wrapper
    such as `Gemini(model=...)`, and a module-level constant holding either.
    """
    if node is None:
        return None, False

    if isinstance(node, ast.Name):
        if node.id in env_constants:
            return env_constants[node.id], True
        return None, False

    literal = _literal(node)
    if isinstance(literal, str):
        return literal, False

    if isinstance(node, ast.Call):
        if _name_of(node) in ("getenv", "get") and _env_lookup(node):
            # The useful id is the fallback, not the variable's name.
            return _env_fallback(node), True
        inner = _kwarg(node, "model")
        if inner is None and node.args:
            inner = node.args[0]
        return _resolve_model(inner, env_constants)

    return None, _env_lookup(node)


def _is_instruction_provider(node: ast.expr, facts: ModuleFacts | None) -> bool:
    """Does `instruction=` point at a callable rather than at text?

    ADK accepts an `InstructionProvider` - a callable given the context and
    returning the instruction for that turn. The specification then exists only
    at runtime, so coverage cannot be computed from it.
    """
    if isinstance(node, ast.Lambda):
        return True
    if isinstance(node, ast.Call):
        return False  # a call that builds text, e.g. dedent(...)
    name = _name_of(node)
    if not name or facts is None:
        return False
    if name in facts.str_constants or name in facts.env_constants:
        return False
    return name in facts.callables


def _dynamic_call(node: ast.AST) -> str | None:
    """`datetime.now()`, `time.time()`, `uuid.uuid4()`, `random.choice(...)`:
    a call whose result differs on every run, by dotted name."""
    if not isinstance(node, ast.Call):
        return None
    dotted = _dotted(node.func)
    if not dotted:
        return None
    parts = dotted.split(".")
    if parts[0] in DYNAMIC_CALL_ROOTS and len(parts) > 1:
        return dotted
    # `from datetime import datetime; datetime.now()` is covered above;
    # `from time import time; time()` and `from uuid import uuid4; uuid4()`:
    if len(parts) == 1 and parts[0] in ("uuid4", "uuid1", "now", "today", "utcnow"):
        return dotted
    return None


def scan_static_instruction(
    node: ast.AST | None,
    facts: ModuleFacts | None = None,
) -> tuple[str, list[str]]:
    """(readable text, reasons it is not byte-identical) for `static_instruction=`.

    `static_instruction` is the cacheable prefix: ADK sends it verbatim as the
    system instruction, never fills `{var}` placeholders in it, and the context
    cache fingerprints it. So anything that varies - an f-string, `.format`,
    `%`, a clock or random call, a callable - breaks the cache on every request
    and, for placeholders, reaches the model unfilled.

    Follows the shapes real agents use: a literal, a module constant (`Name`
    or `module.NAME`), `types.Content(parts=[types.Part(text=...)])`,
    `types.Part.from_text(text=...)`, lists of parts, concatenation and
    `textwrap.dedent`.
    """
    texts: list[str] = []
    reasons: list[str] = []
    expr_constants = facts.expr_constants if facts else {}
    str_constants = facts.str_constants if facts else {}
    callables = facts.callables if facts else set()

    def note(reason: str) -> None:
        if reason not in reasons:
            reasons.append(reason)

    def scan_calls(n: ast.AST) -> None:
        for child in ast.walk(n):
            dotted = _dynamic_call(child)
            if dotted:
                note(f"a call to `{dotted}()`")

    def visit(n: ast.AST | None, depth: int, seen: frozenset[str]) -> None:
        if n is None or depth > 10:
            return
        if isinstance(n, ast.Constant):
            if isinstance(n.value, str):
                texts.append(n.value)
                match = PLACEHOLDER_RE.search(n.value)
                if match:
                    note(f"a `{match.group(0)}` placeholder (never filled in a static instruction)")
            return
        if isinstance(n, ast.JoinedStr):
            note("an f-string")
            for part in n.values:
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    texts.append(part.value)
            scan_calls(n)
            return
        if isinstance(n, ast.Lambda):
            note("an InstructionProvider (lambda)")
            return
        if isinstance(n, (ast.Name, ast.Attribute)):
            name = _name_of(n)
            if not name or name in seen:
                return
            if name in expr_constants:
                visit(expr_constants[name], depth + 1, seen | {name})
            elif name in callables:
                note(f"an InstructionProvider callable `{name}`")
            elif name in str_constants:
                texts.append(str_constants[name])
            return
        if isinstance(n, (ast.List, ast.Tuple)):
            for element in n.elts:
                visit(element, depth + 1, seen)
            return
        if isinstance(n, ast.BinOp):
            if isinstance(n.op, ast.Mod):
                note("`%` formatting")
                visit(n.left, depth + 1, seen)
                scan_calls(n.right)
            elif isinstance(n.op, ast.Add):
                visit(n.left, depth + 1, seen)
                visit(n.right, depth + 1, seen)
            else:
                scan_calls(n)
            return
        if isinstance(n, ast.Call):
            dotted = _dynamic_call(n)
            if dotted:
                note(f"a call to `{dotted}()`")
                return
            func_name = _name_of(n.func)
            if isinstance(n.func, ast.Attribute) and n.func.attr == "format":
                note("`.format()`")
                visit(n.func.value, depth + 1, seen)
                scan_calls(n)
                return
            if func_name in CONTENT_WRAPPER_CALLS:
                for keyword in n.keywords:
                    if keyword.arg in ("parts", "text"):
                        visit(keyword.value, depth + 1, seen)
                for arg in n.args:
                    visit(arg, depth + 1, seen)
                return
            if func_name in ("dedent", "strip", "cleandoc"):
                for arg in n.args:
                    visit(arg, depth + 1, seen)
                if isinstance(n.func, ast.Attribute) and func_name == "strip":
                    visit(n.func.value, depth + 1, seen)
                return
            if func_name == "join":
                for arg in n.args:
                    visit(arg, depth + 1, seen)
                return
            # Anything else (a helper building the text at import time) is
            # unreadable; if it reads the clock inline, the scan says so.
            scan_calls(n)
            return
        scan_calls(n)

    visit(node, 0, frozenset())
    return "".join(texts), reasons


def _config_fields(node: ast.AST | None, facts: ModuleFacts | None) -> dict[str, ast.expr]:
    """The fields of a config written as `X(...)` or a dict literal, following a
    module constant; `{}` for anything else."""
    node = _follow_constant(node, facts)
    if isinstance(node, ast.Call):
        return {kw.arg: kw.value for kw in node.keywords if kw.arg}
    if isinstance(node, ast.Dict):
        return {
            k.value: v
            for k, v in zip(node.keys, node.values)
            if isinstance(k, ast.Constant) and isinstance(k.value, str)
        }
    return {}


def _gcc_token_settings(node: ast.AST | None, facts: ModuleFacts | None) -> tuple[int | None, bool]:
    """(max_output_tokens, thinking turned off) of a `generate_content_config`:
    `types.GenerateContentConfig(...)`, a module constant holding one, or a dict."""
    fields = _config_fields(node, facts)
    cap = _literal(_follow_constant(fields.get("max_output_tokens"), facts))
    if not isinstance(cap, int) or isinstance(cap, bool):
        cap = None
    thinking = _config_fields(fields.get("thinking_config"), facts)
    budget = _literal(_follow_constant(thinking.get("thinking_budget"), facts))
    level = _follow_constant(thinking.get("thinking_level"), facts)
    level_name = _literal(level) if isinstance(level, ast.Constant) else _name_of(level)
    off = (budget == 0 and not isinstance(budget, bool)) or (
        isinstance(level_name, str) and level_name.upper() == "MINIMAL"
    )
    return cap, off


#: The sampling fields `AnthropicLlm` maps onto the Messages API, in the order
#: `_build_anthropic_kwargs` adds them (the first one set is the one a
#: `TypeError` names).
CLAUDE_SAMPLING_FIELDS = ("temperature", "top_p", "top_k")


def _gcc_sampling_settings(
    node: ast.AST | None, facts: ModuleFacts | None
) -> tuple[list[str], str]:
    """(sampling fields set, what turns reasoning on) of a `generate_content_config`.

    A field counts unless it is a literal `None` (also through a module
    constant). Reasoning is on when `thinking_config.thinking_budget` is a
    non-zero int (`-1` adaptive, or a budget) or `effort=` is set to anything
    but None (`AnthropicGenerateContentConfig`); an unreadable budget is not
    counted, so the finding keeps its version-dependent severity."""
    fields = _config_fields(node, facts)
    sampling = []
    for name in CLAUDE_SAMPLING_FIELDS:
        if name not in fields:
            continue
        value = _follow_constant(fields[name], facts)
        if isinstance(value, ast.Constant) and value.value is None:
            continue
        sampling.append(name)
    reasoning = ""
    effort = _follow_constant(fields.get("effort"), facts)
    if effort is not None and not (isinstance(effort, ast.Constant) and effort.value is None):
        reasoning = "`effort`"
    thinking = _config_fields(fields.get("thinking_config"), facts)
    budget = _literal(_follow_constant(thinking.get("thinking_budget"), facts))
    if isinstance(budget, int) and not isinstance(budget, bool) and budget != 0:
        reasoning = (
            f"`thinking_budget={budget}`"
            if not reasoning
            else f"{reasoning} and `thinking_budget={budget}`"
        )
    return sampling, reasoning


def _gcc_sets_base_url(node: ast.AST | None, facts: ModuleFacts | None) -> bool:
    """Does a `generate_content_config` set `http_options.base_url` (or the
    `httpOptions` / `baseUrl` aliases) to something other than None or ""?
    `LlmAgent` rejects a truthy one at construction, 2.9.2 through 2.14.1."""
    fields = _config_fields(node, facts)
    http = fields.get("http_options", fields.get("httpOptions"))
    if http is None:
        return False
    options = _config_fields(_follow_constant(http, facts), facts)
    value = options.get("base_url", options.get("baseUrl"))
    if value is None:
        return False
    value = _follow_constant(value, facts)
    return not (isinstance(value, ast.Constant) and not value.value)


def _collect_agent(
    var: str | None,
    call: ast.Call,
    call_name: str,
    constants: dict[str, str] | None = None,
    env_constants: dict[str, str | None] | None = None,
    facts: ModuleFacts | None = None,
) -> AgentSpec:
    spec = AgentSpec(var=var, call=call_name, lineno=call.lineno)
    spec.kwargs = [kw.arg for kw in call.keywords if kw.arg]
    spec.kwargs_unresolved = any(kw.arg is None for kw in call.keywords)
    name_node = _kwarg(call, "name")
    spec.name = _literal(name_node)
    if spec.name is None and name_node is not None:
        # `name=constants.AGENT_NAME` is a name, not a missing one.
        spec.name = _string_value(name_node, constants)

    model_node = _kwarg(call, "model")
    spec.model_expr = _unparse(model_node)
    spec.model, spec.model_from_env = _resolve_model(model_node, env_constants or {})
    target = model_node
    if isinstance(target, ast.Name) and facts is not None:
        target = facts.expr_constants.get(target.id, target)
        if spec.model is None and target is not model_node:
            literal = _literal(target)
            if isinstance(literal, str):
                spec.model_constant = literal  # `MODEL = "gemini-3.8-live"`
    spec.model_is_cascade = isinstance(target, ast.Call) and _name_of(target.func) == "CascadeLive"
    if isinstance(target, ast.Call) and not (
        _name_of(target) in ("getenv", "get") and _env_lookup(target)
    ):
        spec.model_wrapper = _name_of(target.func)

    instruction_node = _kwarg(call, "instruction")
    if instruction_node is not None:
        spec.has_instruction = True
        text = _string_value(instruction_node, constants)
        if text:
            spec.instruction_text = text
            spec.instruction_len = len(text)
        elif _is_instruction_provider(instruction_node, facts):
            spec.instruction_is_dynamic = True

    static_node = _kwarg(call, "static_instruction")
    if static_node is not None and not (
        isinstance(static_node, ast.Constant) and static_node.value is None
    ):
        spec.has_static_instruction = True
        text, reasons = scan_static_instruction(static_node, facts)
        spec.static_instruction_dynamic = reasons
        if text:
            spec.static_instruction_text = text
            spec.static_instruction_len = len(text)

    global_node = _kwarg(call, "global_instruction")
    spec.has_global_instruction = global_node is not None and not (
        isinstance(global_node, ast.Constant) and global_node.value is None
    )

    tools_node = _kwarg(call, "tools")
    if tools_node is not None and facts is not None:
        binding = _binding_names(tools_node, facts)
        spec.tools = [name for name in binding.bound if name]
        spec.opaque_tools = [name for name, _ in binding.opaque]
        spec.tools_unresolved = not binding.resolved
        for name, kind in binding.opaque:
            facts.opaque_tools.setdefault(name, kind)
    spec.sub_agents = _list_names(_kwarg(call, "sub_agents"))
    spec.output_schema = _name_of(_kwarg(call, "output_schema"))
    spec.input_schema = _name_of(_kwarg(call, "input_schema"))
    spec.output_key = _literal(_kwarg(call, "output_key"))
    spec.callbacks = [kw for kw in spec.kwargs if kw and "callback" in kw]

    gcc = _kwarg(call, "generate_content_config")
    if isinstance(gcc, ast.Call):
        spec.gcc_forbidden = [kw.arg for kw in gcc.keywords if kw.arg in FORBIDDEN_GCC_FIELDS]
    if _gcc_sets_base_url(gcc, facts):
        spec.gcc_forbidden.append("http_options.base_url")
    spec.gcc_max_output_tokens, spec.gcc_thinking_off = _gcc_token_settings(gcc, facts)
    spec.gcc_sampling, spec.gcc_reasoning = _gcc_sampling_settings(gcc, facts)

    workers = _kwarg(call, "max_parallel_workers")
    if workers is not None:
        spec.max_parallel_workers_set = True
        resolved = _follow_constant(workers, facts)
        value = _literal(resolved)
        if isinstance(resolved, ast.Constant) and resolved.value is None:
            spec.max_parallel_workers = None
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            spec.max_parallel_workers = int(value) if float(value).is_integer() else None
            spec.max_parallel_workers_unread = not float(value).is_integer()
        else:
            spec.max_parallel_workers_unread = True
    parallel = _kwarg(call, "parallel_worker")
    if parallel is not None:
        spec.parallel_worker_set = True
        flag = _literal(_follow_constant(parallel, facts))
        spec.parallel_worker = flag if isinstance(flag, bool) else None

    contents = _kwarg(call, "include_contents")
    if contents is not None:
        literal = _literal(contents)
        if literal is None and facts is not None and isinstance(contents, ast.Name):
            literal = _literal(facts.expr_constants.get(contents.id))
        spec.include_contents = literal if isinstance(literal, str) else _unparse(contents)
    return spec


def _collect_app(var: str, call: ast.Call, facts: ModuleFacts | None = None) -> AppSpec:
    spec = AppSpec(var=var, lineno=call.lineno)
    spec.name = _literal(_kwarg(call, "name"))
    spec.plugins = _list_names(_kwarg(call, "plugins"))
    root = _kwarg(call, "root_agent")
    spec.root_agent = _name_of(root) or _unparse(root)
    spec.kwargs = [kw.arg for kw in call.keywords if kw.arg]

    cache = _kwarg(call, "context_cache_config")
    if cache is not None and not (isinstance(cache, ast.Constant) and cache.value is None):
        spec.context_cache_set = True
        resolved: ast.AST = cache
        seen: set[str] = set()
        expr_constants = facts.expr_constants if facts else {}
        while isinstance(resolved, (ast.Name, ast.Attribute)):
            name = _name_of(resolved)
            if not name or name in seen or name not in expr_constants:
                break
            seen.add(name)
            resolved = expr_constants[name]
        if isinstance(resolved, ast.Constant) and resolved.value is None:
            spec.context_cache_set = False
        elif (
            isinstance(resolved, ast.Call)
            and _name_of(resolved.func) == "ContextCacheConfig"
            and all(kw.arg for kw in resolved.keywords)
            and not resolved.args
        ):
            config: dict[str, Any] = {}
            for keyword in resolved.keywords:
                literal = _literal(keyword.value)
                config[keyword.arg] = literal if literal is not None else _unparse(keyword.value)
            spec.context_cache_config = config
        else:
            spec.context_cache_expr = _unparse(cache)

    compaction = _kwarg(call, "events_compaction_config")
    if compaction is not None and not (
        isinstance(compaction, ast.Constant) and compaction.value is None
    ):
        spec.events_compaction_set = True
        resolved = _follow_constant(compaction, facts)
        if isinstance(resolved, ast.Constant) and resolved.value is None:
            spec.events_compaction_set = False
        elif (
            isinstance(resolved, ast.Call)
            and _name_of(resolved.func) == "EventsCompactionConfig"
            and all(kw.arg for kw in resolved.keywords)
            and not resolved.args
        ):
            config = {}
            for keyword in resolved.keywords:
                value = _follow_constant(keyword.value, facts)
                literal = _literal(value)
                config[keyword.arg] = literal if literal is not None else _unparse(keyword.value)
            spec.events_compaction_config = config
        else:
            spec.events_compaction_expr = _unparse(compaction)
    return spec


def _follow_constant(
    node: ast.AST | None, facts: ModuleFacts | None, _seen: frozenset[str] = frozenset()
) -> ast.AST | None:
    """Follow `NAME` (or `module.NAME`) to the module-level expression it holds."""
    expr_constants = facts.expr_constants if facts else {}
    while isinstance(node, (ast.Name, ast.Attribute)):
        name = _name_of(node)
        if not name or name in _seen or name not in expr_constants:
            break
        _seen = _seen | {name}
        node = expr_constants[name]
    return node


# ---------------------------------------------------------------------------
# skills
# ---------------------------------------------------------------------------


def _resolve_path(
    node: ast.AST | None, file: str | None, facts: ModuleFacts | None, _depth: int = 0
) -> tuple[Path | None, bool]:
    """(path, anchored) for a path expression, when it can be read.

    `anchored` is True when the path is built from `__file__`, so it does not
    depend on the directory the agent is started from. Follows the shapes real
    agents use: `pathlib.Path(__file__).parent / "skills" / "x"`,
    `os.path.join(os.path.dirname(__file__), "skills")`, `.resolve()`,
    `.joinpath(...)`, a module constant holding any of those, and a plain
    string (relative to the working directory at run time).
    """
    if node is None or _depth > 12:
        return None, False
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return Path(node.value), Path(node.value).is_absolute()
    if isinstance(node, ast.Name):
        if node.id == "__file__" and file:
            return Path(file).resolve(), True
        if facts is not None and node.id in facts.expr_constants:
            return _resolve_path(facts.expr_constants[node.id], file, facts, _depth + 1)
        return None, False
    if isinstance(node, ast.Attribute):
        if node.attr == "parent":
            base, anchored = _resolve_path(node.value, file, facts, _depth + 1)
            return (base.parent if base is not None else None), anchored
        if facts is not None and node.attr in facts.expr_constants:
            return _resolve_path(facts.expr_constants[node.attr], file, facts, _depth + 1)
        return None, False
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left, anchored = _resolve_path(node.left, file, facts, _depth + 1)
        right, _ = _resolve_path(node.right, file, facts, _depth + 1)
        if left is None or right is None:
            return None, False
        return left / right, anchored
    if isinstance(node, ast.Call):
        func = node.func
        name = _name_of(func)
        dotted = _dotted(func)
        if (
            name
            in (
                "Path",
                "PurePath",
                "PosixPath",
                "str",
                "fspath",
                "abspath",
                "realpath",
                "normpath",
                "expanduser",
            )
            and node.args
        ):
            if len(node.args) > 1 and name in ("Path", "PurePath", "PosixPath"):
                parts = [_resolve_path(a, file, facts, _depth + 1) for a in node.args]
                if any(p is None for p, _ in parts):
                    return None, False
                joined = parts[0][0]
                for part, _ in parts[1:]:
                    joined = joined / part
                return joined, parts[0][1]
            return _resolve_path(node.args[0], file, facts, _depth + 1)
        if name == "dirname" and node.args:
            base, anchored = _resolve_path(node.args[0], file, facts, _depth + 1)
            return (base.parent if base is not None else None), anchored
        if (name == "join" and dotted.endswith("path.join")) or name == "joinpath":
            args = list(node.args)
            if name == "joinpath" and isinstance(func, ast.Attribute):
                args = [func.value, *args]
            parts = [_resolve_path(a, file, facts, _depth + 1) for a in args]
            if not parts or any(p is None for p, _ in parts):
                return None, False
            joined = parts[0][0]
            for part, _ in parts[1:]:
                joined = joined / part
            return joined, parts[0][1]
        if name in ("resolve", "absolute") and isinstance(func, ast.Attribute):
            return _resolve_path(func.value, file, facts, _depth + 1)
    return None, False


def _locate(path: Path, anchored: bool, file: str | None) -> Path | None:
    """An absolute location for a path read from source, or None when it
    depends on the working directory and no plausible one exists."""
    if anchored or path.is_absolute():
        return path
    if not file:
        return None
    here = Path(file).resolve().parent
    for base in (here, here.parent, here.parent.parent):
        candidate = base / path
        if candidate.exists():
            return candidate
    return None


def _frontmatter_value(node: ast.AST, facts: ModuleFacts) -> Any:
    text = _string_value(node, facts.str_constants)
    if text is not None:
        return text
    literal = _literal(_follow_constant(node, facts))
    if literal is not None or (isinstance(node, ast.Constant) and node.value is None):
        return literal
    if isinstance(node, ast.Dict):
        out: dict[Any, Any] = {}
        for key, value in zip(node.keys, node.values):
            k = _literal(key)
            if isinstance(k, str):
                v = _literal(value)
                out[k] = v if v is not None else UNREADABLE
        return out
    return UNREADABLE


def _resource_counts(node: ast.AST | None, facts: ModuleFacts) -> dict[str, int]:
    node = _follow_constant(node, facts)
    counts = {"references": 0, "assets": 0, "scripts": 0}
    if isinstance(node, ast.Call):
        for keyword in node.keywords:
            if keyword.arg in counts:
                value = _follow_constant(keyword.value, facts)
                if isinstance(value, ast.Dict):
                    counts[keyword.arg] = len(value.keys)
    return counts


def _inline_skill(call: ast.Call, file: str | None, facts: ModuleFacts) -> SkillInfo:
    fm_node = _follow_constant(
        _kwarg(call, "frontmatter") or (call.args[0] if call.args else None), facts
    )
    frontmatter: dict[str, Any] = {}
    if isinstance(fm_node, ast.Call) and all(kw.arg for kw in fm_node.keywords):
        for keyword in fm_node.keywords:
            frontmatter[keyword.arg] = _frontmatter_value(keyword.value, facts)
    elif isinstance(fm_node, ast.Dict):
        value = _frontmatter_value(fm_node, facts)
        frontmatter = value if isinstance(value, dict) else {}
    else:
        frontmatter = {"name": UNREADABLE, "description": UNREADABLE}
    if isinstance(fm_node, ast.Call) and fm_node.args:
        frontmatter.setdefault("name", UNREADABLE)
    instructions_node = _kwarg(call, "instructions")
    if instructions_node is None and len(call.args) > 1:
        instructions_node = call.args[1]
    instructions = (
        _string_value(instructions_node, facts.str_constants)
        if instructions_node is not None
        else None
    )
    unreadable = instructions_node is not None and instructions is None
    return inline_skill(
        frontmatter,
        instructions,
        _resource_counts(_kwarg(call, "resources"), facts),
        file=file,
        lineno=call.lineno,
        unreadable=unreadable,
    )


def _resolve_skills(
    node: ast.AST | None,
    file: str | None,
    facts: ModuleFacts,
    _seen: frozenset[str] = frozenset(),
    _depth: int = 0,
) -> tuple[list[SkillInfo], str | None]:
    """(skills, why the set is not fully known) for a `skills=` expression."""
    if node is None or (isinstance(node, ast.Constant) and node.value is None):
        return [], None
    if _depth > 8:
        return [], "the skills expression nests too deeply to read"
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        found: list[SkillInfo] = []
        reasons: list[str] = []
        for element in node.elts:
            skills, reason = _resolve_skills(element, file, facts, _seen, _depth + 1)
            found.extend(skills)
            if reason:
                reasons.append(reason)
        return found, "; ".join(dict.fromkeys(reasons)) or None
    if isinstance(node, ast.Starred):
        return _resolve_skills(node.value, file, facts, _seen, _depth + 1)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, lr = _resolve_skills(node.left, file, facts, _seen, _depth + 1)
        right, rr = _resolve_skills(node.right, file, facts, _seen, _depth + 1)
        return left + right, "; ".join(r for r in (lr, rr) if r) or None
    if isinstance(node, (ast.Name, ast.Attribute)):
        name = _name_of(node)
        if not name or name in _seen or name not in facts.expr_constants:
            return [], f"`{_unparse(node)}` is not a module-level value this review can read"
        skills, reason = _resolve_skills(
            facts.expr_constants[name], file, facts, _seen | {name}, _depth + 1
        )
        reasons = [reason] if reason else []
        for added in facts.list_mutations.get(name, []):
            more, more_reason = _resolve_skills(added, file, facts, _seen | {name}, _depth + 1)
            skills = skills + more
            if more_reason:
                reasons.append(more_reason)
        return skills, "; ".join(dict.fromkeys(reasons)) or None
    if isinstance(node, ast.Call):
        call_name = _name_of(node.func)
        if call_name in SKILL_CALLS:
            return [_inline_skill(node, file, facts)], None
        if call_name in SKILL_DIR_LOADERS:
            target = (
                _kwarg(node, "skill_dir")
                or _kwarg(node, "skills_dir")
                or (node.args[0] if node.args else None)
            )
            path, anchored = _resolve_path(target, file, facts)
            located = _locate(path, anchored, file) if path is not None else None
            if located is None:
                return (
                    [],
                    f"`{call_name}({_unparse(target)})` takes a path this review cannot resolve",
                )
            if SKILL_DIR_LOADERS[call_name] == "one":
                return [load_skill_dir(located, file=file, lineno=node.lineno)], None
            return load_skills_dir(located, file=file, lineno=node.lineno), None
        if call_name in SKILL_REMOTE_LOADERS or (call_name and "gcs" in call_name.lower()):
            return [
                SkillInfo(name=None, source="gcs", file=file, lineno=node.lineno, unreadable=True)
            ], "skills are loaded from GCS at run time"
        if call_name in ("list", "sorted", "tuple") and node.args:
            return _resolve_skills(node.args[0], file, facts, _seen, _depth + 1)
    return [], f"`{_unparse(node)}` is built at run time"


def _lifecycle_value(node: ast.AST, facts: ModuleFacts) -> Any:
    node = _follow_constant(node, facts)
    if isinstance(node, ast.Attribute) and node.attr in SKILL_LIFECYCLE_MODES:
        return node.attr
    if isinstance(node, ast.Dict):
        out: dict[str, Any] = {}
        for key, value in zip(node.keys, node.values):
            k = _literal(key)
            if isinstance(k, str):
                out[k] = _lifecycle_value(value, facts)
        return out
    literal = _literal(node)
    if literal is not None or (isinstance(node, ast.Constant) and node.value is None):
        return literal
    return _unparse(node)


def _collect_skill_toolset(
    var: str | None, call: ast.Call, file: str | None, facts: ModuleFacts
) -> SkillToolsetSpec:
    spec = SkillToolsetSpec(
        var=var, file=file, lineno=call.lineno, kwargs=[kw.arg for kw in call.keywords if kw.arg]
    )
    skills_node = _kwarg(call, "skills") or (call.args[0] if call.args else None)
    spec.skills, reason = _resolve_skills(skills_node, file, facts)
    registry = _kwarg(call, "registry")
    spec.registry = registry is not None and not (
        isinstance(registry, ast.Constant) and registry.value is None
    )
    reasons = [reason] if reason else []
    if spec.registry:
        spec.skills.append(
            SkillInfo(name=None, source="registry", file=file, lineno=call.lineno, unreadable=True)
        )
        reasons.append("a skill registry adds skills at run time (`search_skills`)")
    if any(kw.arg is None for kw in call.keywords):
        reasons.append("`**kwargs` decides the rest at run time")
    if reasons:
        spec.skills_unresolved = True
        spec.unresolved_reason = "; ".join(dict.fromkeys(reasons))

    mode = _kwarg(call, "discovery_mode")
    if mode is not None:
        resolved = _follow_constant(mode, facts)
        if isinstance(resolved, ast.Attribute) and resolved.attr in ("LAZY", "EAGER"):
            spec.discovery_mode = resolved.attr
        elif isinstance(_literal(resolved), str) and _literal(resolved).upper() in (
            "LAZY",
            "EAGER",
        ):
            spec.discovery_mode = _literal(resolved).upper()
        else:
            spec.discovery_mode = _unparse(mode)

    lifecycle = _kwarg(call, "lifecycle_config")
    if lifecycle is not None and not (
        isinstance(lifecycle, ast.Constant) and lifecycle.value is None
    ):
        resolved = _follow_constant(lifecycle, facts)
        if (
            isinstance(resolved, ast.Call)
            and _name_of(resolved.func) == "SkillLifecycleConfig"
            and all(kw.arg for kw in resolved.keywords)
            and not resolved.args
        ):
            spec.lifecycle_config = {
                kw.arg: _lifecycle_value(kw.value, facts) for kw in resolved.keywords
            }
        else:
            spec.lifecycle_expr = _unparse(lifecycle)

    prefix = _literal(_follow_constant(_kwarg(call, "tool_name_prefix"), facts))
    spec.tool_name_prefix = prefix if isinstance(prefix, str) and prefix else None
    return spec


def _register_skill_tools(facts: ModuleFacts) -> None:
    """A SkillToolset's generated tools are real trajectory names: opaque, not
    unknown, so EVS036 and tool coverage treat `load_skill` like any toolset
    tool."""
    for toolset in facts.skill_toolsets:
        for name in toolset.tool_names:
            facts.opaque_tools.setdefault(name, "skill_toolset")


def _collect_list_mutations(tree: ast.Module, facts: ModuleFacts) -> None:
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr not in ("append", "extend", "insert") or not node.args:
            continue
        owner = node.func.value
        if not isinstance(owner, ast.Name):
            continue
        added = node.args[-1]
        if node.func.attr == "extend":
            facts.list_mutations.setdefault(owner.id, []).append(added)
        else:
            facts.list_mutations.setdefault(owner.id, []).append(
                ast.List(elts=[added], ctx=ast.Load())
            )


# ---------------------------------------------------------------------------
# entry points
# ---------------------------------------------------------------------------


def collect_constants(path: Path | str, facts: ModuleFacts) -> None:
    """Record the module-level names an agent's kwargs refer to.

    Runs over every file before agents are extracted, because an agent in
    `agent.py` routinely takes its instruction from `prompt.py` and its tool
    list from a constant defined beside it.

    Four kinds are recorded: string constants (instructions and `name=`),
    environment-backed constants (`model=`), list constants (`tools=`), and
    tool objects assigned to a name - a `FunctionTool` wrapper, whose bound
    trajectory name is the function it wraps, or a toolset, which is opaque.
    """
    try:
        tree = ast.parse(Path(path).read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return

    def targets_of(node: ast.Assign | ast.AnnAssign) -> list[str]:
        if isinstance(node, ast.AnnAssign):
            return [node.target.id] if isinstance(node.target, ast.Name) else []
        return [t.id for t in node.targets if isinstance(t, ast.Name)]

    for node in tree.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        names = targets_of(node)
        if not names or node.value is None:
            continue
        value = node.value
        for name in names:
            facts.expr_constants[name] = value

        if isinstance(value, (ast.List, ast.Tuple)):
            for name in names:
                facts.list_constants[name] = list(value.elts)

        if isinstance(value, ast.Call):
            call_name = _name_of(value.func)
            if call_name in WRAPPER_TOOL_CALLS:
                wrapped = _wrapped_function(value)
                if wrapped:
                    for name in names:
                        facts.tool_aliases[name] = wrapped
                continue
            if call_name == "AgentTool":
                target = _agent_tool_target(value)
                for name in names:
                    facts.opaque_constants[name] = "agent_tool"
                    if target:
                        facts.agent_tool_targets.setdefault(name, target)
                continue
            if _is_opaque_call(call_name):
                for name in names:
                    facts.opaque_constants[name] = "toolset"
                continue

        if isinstance(value, ast.Name) and value.id in OPAQUE_TOOL_NAMES:
            for name in names:
                facts.opaque_constants[name] = "builtin"

        if isinstance(node, ast.Assign) and _env_lookup(value):
            fallback = _env_fallback(value)
            for name in names:
                facts.env_constants[name] = fallback
            continue

        text = _string_value(value, facts.str_constants)
        if isinstance(text, str) and text:
            for name in names:
                facts.str_constants[name] = text


def extract_file(path: Path | str, facts: ModuleFacts | None = None) -> ModuleFacts:
    """Add one Python file's facts to a (possibly shared) ModuleFacts."""
    facts = facts or ModuleFacts()
    target = Path(path)
    try:
        source = target.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(target))
    except (OSError, UnicodeDecodeError) as exc:
        facts.syntax_errors.append(f"{target}: {exc}")
        return facts
    except SyntaxError as exc:
        facts.syntax_errors.append(f"{target}:{exc.lineno}: {exc.msg}")
        return facts

    facts.files.append(str(target))
    file_key = str(target)
    imports_here = facts.file_imports.setdefault(file_key, set())

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            facts.imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            facts.imports.add(module)
            for alias in node.names:
                facts.imports.add(f"{module}.{alias.name}")
                imports_here.add(f"{module}.{alias.name}")
                if (
                    module.startswith("google.adk.plugins.")
                    and alias.name in PLUGIN_EXPORTS
                    and any(part.startswith("_") for part in module.split("."))
                ):
                    facts.private_plugin_imports.append((file_key, node.lineno, module, alias.name))

    # Pass 1: Pydantic models, so tool parameters can resolve to them.
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            base = _is_pydantic_model(node)
            if base:
                facts.models[node.name] = _collect_model(node, base)

    # Pass 2: tool candidates. Only module-level functions: a class method is
    # reached through an instance, never registered by name, and a nested
    # helper is not reachable at all. Collecting either invents tools that do
    # not exist and drags `self` into their schemas.
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            facts.callables.add(node.name)
            if node.name.startswith("_"):
                continue
            tool = _collect_tool(node, facts.models)
            tool.file = file_key
            tool.decorators = [d for d in (_name_of(dec) for dec in node.decorator_list) if d]
            facts.tool_candidates.setdefault(node.name, []).append(tool)

    _collect_list_mutations(tree, facts)

    # Skill toolsets: every `SkillToolset(...)`, assigned or inline in `tools=`.
    assigned: dict[int, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    assigned[id(node.value)] = target.id
                    break
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _name_of(node.func) in SKILL_TOOLSET_CALLS:
            facts.skill_toolsets.append(
                _collect_skill_toolset(assigned.get(id(node)), node, file_key, facts)
            )

    # Pass 3: agents, apps and state writes.
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            value = node.value
            call_name = _name_of(value) if isinstance(value, ast.Call) else None
            var = None
            for t in node.targets:
                if isinstance(t, ast.Name):
                    var = t.id
                    break
            if isinstance(value, ast.Call) and call_name in AGENT_CALLS:
                agent = _collect_agent(
                    var,
                    value,
                    call_name,
                    facts.str_constants,
                    facts.env_constants,
                    facts=facts,
                )
                agent.file = file_key
                facts.agents.append(agent)
            elif isinstance(value, ast.Call) and call_name == "App" and var:
                app = _collect_app(var, value, facts)
                app.file = file_key
                facts.apps.append(app)
        elif isinstance(node, ast.Return) and isinstance(node.value, ast.Call):
            returned = _name_of(node.value)
            if returned in AGENT_CALLS:
                agent = _collect_agent(
                    None,
                    node.value,
                    returned or "",
                    facts.str_constants,
                    facts.env_constants,
                    facts=facts,
                )
                agent.file = file_key
                facts.agents.append(agent)
            elif returned == "App":
                # A factory: `def build() -> App: return App(name=..., ...)`,
                # then `app = build()`. The App is exported all the same, and
                # its declared name is what the runner falls back to.
                app = _collect_app("app", node.value, facts)
                app.file = file_key
                facts.apps.append(app)

    # Pass 4: exports that hide the agent behind a runtime object, e.g.
    # `root_agent = coordinator_wrapper._agent`. Module level only: an attribute
    # assignment inside a function or a class body is not an export.
    for node in tree.body:
        if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Attribute):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id in EXPORT_NAMES:
                facts.unresolved_exports[target.id] = _unparse(node.value) or "?"

    # `session.state["x"] = ...` bypasses the event history.
    _collect_state_writes(tree, file_key, facts)
    return facts


def _collect_state_writes(tree: ast.Module, file_key: str, facts: ModuleFacts) -> None:
    """Find direct session-state writes, and note which are inside a hook."""

    def walk(node: ast.AST, enclosing: str | None, in_hook: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                walk(child, child.name, in_hook or _is_hook(child))
                continue
            if isinstance(child, ast.Assign):
                for target in child.targets:
                    if not isinstance(target, ast.Subscript):
                        continue
                    text = _unparse(target) or ""
                    if ".state[" in text and text.split(".state[")[0].endswith("session"):
                        facts.state_writes.append(
                            StateWrite(
                                path=file_key,
                                lineno=child.lineno,
                                text=text,
                                enclosing=enclosing,
                                is_hook=in_hook,
                            )
                        )
            walk(child, enclosing, in_hook)

    walk(tree, None, False)


def _resolve_tool_candidates(facts: ModuleFacts) -> None:
    """Pick one definition per tool name.

    Two modules in a repository routinely define `search` or `read`. The one
    that matters is the one the agent's own file imports; last-file-wins picks
    at random and then reports the wrong signature. Anything still ambiguous is
    recorded so the report can say so rather than pretend.
    """
    agent = facts.root_agent()
    agent_files = {a.file for a in facts.agents if a.file}
    if agent and agent.file:
        agent_files = {agent.file} | agent_files
    imported: set[str] = set()
    for agent_file in agent_files:
        imported |= facts.file_imports.get(agent_file or "", set())

    for name, candidates in facts.tool_candidates.items():
        if len(candidates) == 1:
            facts.tools[name] = candidates[0]
            continue
        facts.tool_collisions[name] = sorted(c.file or "?" for c in candidates)
        preferred = None
        for candidate in candidates:
            module = Path(candidate.file or "").stem
            if any(
                dotted.endswith(f".{name}") and f".{module}." in f".{dotted}."
                for dotted in imported
            ):
                preferred = candidate
                break
        if preferred is None:
            # Prefer a definition sitting beside the agent, then the shortest
            # path: a top-level module beats something buried in a subpackage.
            preferred = min(
                candidates, key=lambda c: (c.file not in agent_files, len(Path(c.file or "").parts))
            )
        facts.tools[name] = preferred


def _resolve_agent_tool_names(facts: ModuleFacts) -> None:
    """Swap an `AgentTool(agent=x)` variable for the agent's declared name.

    The trajectory carries `x.name`, not the Python variable, and the agent may
    be built in a file parsed after the one that wraps it.
    """
    by_var = {a.var: a.name for a in facts.agents if a.var and a.name}
    for variable in facts._agent_tool_refs:
        declared = by_var.get(variable)
        if not declared or declared == variable:
            continue
        kind = facts.opaque_tools.pop(variable, "agent_tool")
        facts.opaque_tools[declared] = kind
        if variable in facts.agent_tool_targets:
            facts.agent_tool_targets.setdefault(declared, facts.agent_tool_targets[variable])
        for agent in facts.agents:
            agent.opaque_tools = [declared if t == variable else t for t in agent.opaque_tools]


def resolve_tool(facts: ModuleFacts, name: str) -> ToolBinding:
    """What a trajectory name refers to. The one place EVS036 is decided.

    `unknown` - and only `unknown` - means the agent could never emit this name.
    """
    if not name:
        return ToolBinding(name=name, status="unknown", reason="empty name")

    if name in facts.opaque_tools:
        return ToolBinding(name=name, status="opaque", reason=facts.opaque_tools[name])
    # ADK gives an LlmAgent with `sub_agents` (and its LlmAgent children) the
    # `transfer_to_agent` tool itself; the eval trajectory keeps the call.
    if name == "transfer_to_agent" and any(
        agent.call in LLM_AGENT_CALLS and agent.sub_agents for agent in facts.agents
    ):
        return ToolBinding(
            name=name, status="opaque", reason="added by ADK for an agent with `sub_agents`"
        )

    bound = facts.bound_tool_names
    spec = facts.tools.get(name)
    if name in bound:
        if spec is not None:
            return ToolBinding(name=name, status="defined", spec=spec)
        return ToolBinding(name=name, status="opaque", reason="imported")
    if spec is not None:
        if facts.tools_unresolved:
            return ToolBinding(
                name=name,
                status="unresolved",
                spec=spec,
                reason=(
                    "defined in this project; the tool list is built at runtime, "
                    "so whether it is bound cannot be read"
                ),
            )
        return ToolBinding(name=name, status="defined_not_bound", spec=spec)
    if facts.tools_unresolved:
        return ToolBinding(
            name=name,
            status="unresolved",
            reason="this agent builds its tool list at runtime, so absence proves nothing",
        )
    return ToolBinding(name=name, status="unknown")


def tool_resolver(facts: ModuleFacts):
    """A one-argument resolver, for callers that only have a name to check."""

    def _resolve(name: str) -> ToolBinding:
        return resolve_tool(facts, name)

    return _resolve


def extract_project(paths: Iterable[Path | str]) -> ModuleFacts:
    facts = ModuleFacts()
    files = list(paths)
    for path in files:  # constants first: agent.py may import prompt.py
        collect_constants(path, facts)
    for path in files:
        extract_file(path, facts)
    _resolve_tool_candidates(facts)
    _resolve_agent_tool_names(facts)
    _register_skill_tools(facts)
    for tool in facts.tools.values():
        for name in tool.returned_names:
            text = facts.str_constants.get(name)
            if text:
                tool.large_return_chars = max(tool.large_return_chars, len(text))
    analyze(facts)
    return facts


def extract_module(path: Path | str) -> ModuleFacts:
    """Facts for one agent directory (or file), including review findings."""
    target = Path(path)
    if target.is_file():
        files = [target]
    else:
        files = [
            p
            for p in sorted(target.rglob("*.py"))
            if "__pycache__" not in p.parts and ".venv" not in p.parts
        ]
    return extract_project(files)


# ---------------------------------------------------------------------------
# review rules
# ---------------------------------------------------------------------------


def analyze(facts: ModuleFacts) -> list[Finding]:
    """Findings that follow from the extracted facts. Appended to `facts`."""
    findings: list[Finding] = []

    def add(
        fid: str,
        severity: str,
        message: str,
        *,
        path: str | None = None,
        locator: str | None = None,
        fix: str | None = None,
        source: str | None = None,
    ) -> None:
        findings.append(
            Finding(
                id=fid,
                severity=severity,
                area="agent",
                message=message,
                path=path,
                locator=locator,
                fix=fix,
                source=source,
            )
        )

    bound = facts.bound_tool_names

    for agent in facts.agents:
        where = f"{agent.call}({agent.var or 'inline'})"
        who = f"{agent.call} {agent.name!r}" if agent.name else where
        locator = f"line {agent.lineno}"

        if agent.call in DEPRECATED_AGENT_CALLS:
            add(
                "AGT001",
                "warn",
                f"{agent.call} is superseded by google.adk.workflow.Workflow in ADK 2.x",
                path=agent.file,
                locator=locator,
                fix=(
                    "port to a Workflow graph; keep the shell only where an LlmAgent must be "
                    "able to transfer into the orchestrated block, which Workflow cannot yet do"
                ),
                source=_SRC_WORKFLOW,
            )

        if agent.name and not agent.name.isidentifier():
            add(
                "AGT011",
                "error",
                f"agent name {agent.name!r} is not a valid Python identifier",
                path=agent.file,
                locator=locator,
                fix="use letters, digits and underscores, starting with a letter",
                source=_SRC_BASE_AGENT,
            )
        elif agent.name == "user":
            add(
                "AGT011",
                "error",
                'agent name "user" is reserved and will be rejected',
                path=agent.file,
                locator=locator,
                fix="rename the agent",
                source=_SRC_BASE_AGENT,
            )
        elif (
            "name" not in agent.kwargs
            and agent.call in LLM_AGENT_CALLS
            and not agent.kwargs_unresolved
        ):
            add(
                "AGT012",
                "error",
                f"{where} has no `name`, which is required",
                path=agent.file,
                locator=locator,
                source=_SRC_LLM_AGENT,
            )

        if "global_instruction" in agent.kwargs:
            add(
                "AGT002",
                "warn",
                "`global_instruction` is deprecated",
                path=agent.file,
                locator=locator,
                fix="move it to GlobalInstructionPlugin on the App",
                source=_SRC_LLM_AGENT,
            )

        if agent.static_instruction_dynamic:
            add(
                "AGT060",
                "warn",
                f"{who}: `static_instruction` is not byte-identical between requests "
                f"({'; '.join(agent.static_instruction_dynamic)})",
                path=agent.file,
                locator=locator,
                fix=(
                    "keep `static_instruction` a plain literal (or a module constant holding "
                    "one): it is the cached prefix, so any change invalidates the cache, and "
                    "ADK sends it verbatim, so `{var}` placeholders are never filled there. "
                    "Move the varying part to `instruction=`, which supports placeholders "
                    "and an InstructionProvider and is sent after the static prefix"
                ),
                source=f"{_SRC_LLM_AGENT} (static_instruction); {_SRC_CACHE_DOC}",
            )

        if (
            agent.call in LLM_AGENT_CALLS
            and agent.instruction_len >= LARGE_INSTRUCTION_CHARS
            and not agent.has_static_instruction
            and not any(app.context_cache_set for app in facts.apps)
        ):
            add(
                "AGT061",
                "info",
                f"{who}: the instruction is {agent.instruction_len:,} characters "
                f"(about {agent.instruction_len // 4:,} tokens) and nothing caches it",
                path=agent.file,
                locator=locator,
                fix=(
                    "move the unchanging part into `static_instruction=` and set "
                    "`context_cache_config=ContextCacheConfig(...)` on the App; caching starts "
                    "on a session's second turn and needs a prefix of 2,048 tokens (Gemini 2.5) "
                    "or 4,096 (Gemini 3 and later; ADK lists no separate Gemini 4 floor), so a "
                    "single-turn agent gains nothing"
                ),
                source=f"{_SRC_CACHE_CONFIG}; {_SRC_CACHE_DOC}",
            )

        misplaced = sorted(set(agent.kwargs) & MISPLACED_MODEL_KWARGS)
        if misplaced:
            add(
                "AGT016",
                "error",
                f"{', '.join(misplaced)} passed straight to {agent.call}, which raises at construction",
                path=agent.file,
                locator=locator,
                fix="move them into generate_content_config=types.GenerateContentConfig(...)",
                source=_SRC_LLM_AGENT,
            )

        if agent.call in LLM_AGENT_CALLS:
            if (
                not agent.has_instruction
                and not agent.has_static_instruction
                and not agent.kwargs_unresolved
            ):
                add(
                    "AGT020",
                    "warn",
                    f"{where} has no `instruction`",
                    path=agent.file,
                    locator=locator,
                    fix=(
                        "the instruction is the agent's contract; without it behaviour is "
                        "whatever the model guesses, and nothing is testable"
                    ),
                    source=_SRC_LLM_AGENT,
                )
            grade = classify_model_id(agent.model)
            if agent.model and grade == "deprecated":
                add(
                    "AGT005",
                    "warn",
                    f"{who}: model {agent.model!r} is deprecated",
                    path=agent.file,
                    locator=locator,
                    fix=(
                        "read the id from the environment (MODEL_NAME) and default to an alias "
                        "such as gemini-flash-latest; the id still resolves today, so this is a "
                        "clock running down rather than a break"
                    ),
                    source="adk-recipes/AGENTS.md",
                )
            elif agent.model and grade == "preview":
                add(
                    "AGT006",
                    "warn",
                    f"{who}: model {agent.model!r} is a preview id that will be withdrawn",
                    path=agent.file,
                    locator=locator,
                    fix="prefer an alias id, or read MODEL_NAME",
                    source="adk-recipes/AGENTS.md",
                )
            elif agent.model and grade == "pinned" and not agent.model_from_env:
                add(
                    "AGT004",
                    "warn",
                    f"model {agent.model!r} is hardcoded",
                    path=agent.file,
                    locator=locator,
                    fix="read it from MODEL_NAME so the agent survives a model retirement",
                    source="model policy: skills/agent-review/references/model-policy.md",
                )
            elif (
                agent.model is None
                and not agent.model_from_env
                and "model" not in agent.kwargs
                and not agent.kwargs_unresolved
            ):
                add(
                    "AGT007",
                    "info",
                    f"{who} sets no model, so it inherits one",
                    path=agent.file,
                    locator=locator,
                    fix="fine for a sub-agent; the root agent should be explicit",
                    source=_SRC_LLM_AGENT,
                )

        cap = agent.gcc_max_output_tokens
        thinking_model = agent.model or agent.model_constant
        if (
            agent.call in LLM_AGENT_CALLS
            and cap is not None
            and cap < MIN_THINKING_OUTPUT_TOKENS
            and not agent.gcc_thinking_off
            and is_thinking_model_id(thinking_model)
        ):
            add(
                "AGT084",
                "info",
                f"max_output_tokens={cap} on {thinking_model} is a ceiling, not a thinking "
                "budget: a hard turn spends the cap on reasoning and stops mid-chain, so the "
                "reply is truncated or wrong; easy turns use the same thinking tokens "
                "either way",
                path=agent.file,
                locator=locator,
                fix=(
                    "bound the answer with the instruction or `thinking_config`, not the "
                    f"output size; keep max_output_tokens at least "
                    f"{MIN_THINKING_OUTPUT_TOKENS} on thinking models, or drop it"
                ),
                source=_SRC_THINKING_CAP,
            )

        if agent.gcc_forbidden:
            add(
                "AGT003",
                "error",
                f"generate_content_config carries {', '.join(sorted(agent.gcc_forbidden))}, "
                "which ADK rejects at construction"
                + (
                    " (for the base URL: `Base URL is a transport setting and must be set on "
                    "the model or its client, not via "
                    "LlmAgent.generate_content_config.http_options.base_url.`, 2.9.2 through "
                    "2.14.1)"
                    if "http_options.base_url" in agent.gcc_forbidden
                    else ""
                ),
                path=agent.file,
                locator=locator,
                fix=(
                    "tools go in `tools=`, the system prompt in `instruction=`, a response "
                    "schema in `output_schema=`, and a base URL on the model or its client "
                    "(e.g. `Gemini(model=..., base_url=...)`)"
                ),
                source=_SRC_LLM_AGENT,
            )

        duplicates = {name for name in agent.sub_agents if agent.sub_agents.count(name) > 1}
        if duplicates:
            add(
                "AGT015",
                "warn",
                f"duplicate sub_agent name(s): {', '.join(sorted(duplicates))}",
                path=agent.file,
                locator=locator,
                fix=DUPLICATE_NAME_FIX,
                source=_SRC_BASE_AGENT,
            )

        if agent.output_schema and agent.sub_agents:
            add(
                "AGT021",
                "warn",
                f"{who} sets both `output_schema` and `sub_agents`",
                path=agent.file,
                locator=locator,
                fix=(
                    "structured output competes with delegation: the model is asked to emit "
                    "a fixed schema and to hand the turn to a sub-agent in the same breath, "
                    "so routing becomes unpredictable. Keep the schema on a leaf agent and "
                    "let the parent route, or drop the sub-agents from this one"
                ),
                source=_SRC_LLM_AGENT,
            )

        if agent.output_schema and agent.tools:
            add(
                "AGT019",
                "info",
                f"{where} sets both output_schema and tools; supported in ADK 2.x, but the "
                "model may answer with structured output instead of calling a tool",
                path=agent.file,
                locator=locator,
                fix="if a tool is skipped, check the trajectory before blaming the prompt",
                source=_SRC_LLM_AGENT,
            )

    for name in sorted(bound):
        binding = resolve_tool(facts, name)
        if binding.status == "defined" and binding.spec is not None:
            findings.extend(_tool_findings(binding.spec, facts.models))
        elif binding.status == "opaque" and binding.reason == "imported":
            # A toolset or a built-in tool object is bound on purpose and has no
            # contract to read here, so it is not worth a note; a plain imported
            # function is, because its contract exists somewhere reviewable.
            add(
                "AGT030",
                "info",
                f"tool {name!r} is bound but not defined in this project (imported)",
                fix="static checks cannot see its contract; review it where it is defined",
            )

    for app in facts.apps:
        for problem in cache_config_problems(app.context_cache_config):
            add(
                "AGT062",
                "error",
                f"App {app.name or app.var!r}: ContextCacheConfig {problem}, so building the "
                "App raises a ValidationError",
                path=app.file,
                locator=f"line {app.lineno}",
                fix=(
                    "cache_intervals must be 1..100 (default 10), ttl_seconds > 0 (default "
                    "1800), min_tokens >= 0 (default 0); the only other field is "
                    "create_http_options"
                ),
                source=_SRC_CACHE_CONFIG,
            )

    for app in facts.apps:
        if not app.context_cache_set:
            continue
        agent = (
            next((a for a in facts.agents if a.var and a.var == app.root_agent), None)
            or facts.root_agent()
        )
        if agent is None or agent.call not in LLM_AGENT_CALLS or agent.kwargs_unresolved:
            continue
        if agent.instruction_is_dynamic and not agent.has_static_instruction:
            continue  # the prefix is built at runtime: unknowable
        min_tokens = (app.context_cache_config or {}).get("min_tokens")
        if not isinstance(min_tokens, int) or isinstance(min_tokens, bool):
            min_tokens = 0
        floor = CACHE_FLOOR_TOKENS["Gemini 2.5"]
        estimate = agent.cache_prefix_tokens_estimate
        if estimate >= max(min_tokens, floor):
            continue
        tools = len(agent.tools) + len(agent.opaque_tools)
        add(
            "AGT067",
            "info",
            f"context caching is enabled on App {app.name or app.var!r} with "
            f"min_tokens={min_tokens}, but the static prefix is about {estimate:,} tokens "
            f"({agent.cache_prefix_chars:,} chars of instruction plus {tools} tool "
            f"declaration{'s' if tools != 1 else ''}): ADK only creates a cache once the "
            "previous request reached min_tokens, and the model floor is "
            f"{CACHE_FLOOR_TOKENS['Gemini 2.5']:,} (Gemini 2.5) or "
            f"{CACHE_FLOOR_TOKENS['Gemini 3']:,} (Gemini 3 and later; ADK lists no separate "
            "Gemini 4 floor), so early turns never qualify and "
            "later hits are mostly history, not the prefix",
            path=app.file,
            locator=f"line {app.lineno}",
            fix=(
                "grow the static procedure (it is what the cache is for); lower min_tokens "
                "only if the prefix really is above the model floor; or drop "
                "context_cache_config and rely on the provider's implicit caching. The "
                "break-even in the caching guidance is around 32k tokens of static context"
            ),
            source=f"{_SRC_CACHE_CONFIG}; {_SRC_CACHE_DOC}",
        )

    for app in facts.apps:
        for problem in compaction_config_problems(app.events_compaction_config):
            add(
                "AGT076",
                "error",
                f"App {app.name or app.var!r}: EventsCompactionConfig {problem}, so building "
                "the App raises a ValidationError",
                path=app.file,
                locator=f"line {app.lineno}",
                fix=(
                    "set the sliding window as a pair (compaction_interval > 0 with "
                    "overlap_size >= 0), the token trigger as a pair (token_threshold > 0 with "
                    "event_retention_size >= 0), or both; the only other field is summarizer"
                ),
                source=_SRC_COMPACTION,
            )

    findings.extend(_skill_findings(facts))
    findings.extend(_sub_agent_scope_findings(facts))
    findings.extend(_duplicate_name_findings(facts))

    for file_key, lineno, module, name in facts.private_plugin_imports:
        since = PLUGIN_EXPORTS.get(name, "2.0")
        add(
            "AGT065",
            "warn",
            f"`{name}` is imported from the private module `{module}`",
            path=file_key,
            locator=f"line {lineno}",
            fix=f"import it from the package: `from google.adk.plugins import {name}`; the "
            "package re-exports it lazily and the private module may move"
            + (f". It needs ADK {since} or later" if since != "2.0" else ""),
            source="adk-python: plugins/__init__.py",
        )

    for write in facts.state_writes:
        if write.is_hook:
            # A plugin or callback hook is handed the invocation context exactly
            # so it can set state before the run continues; ADK's own plugins do
            # this, so it is the documented shape rather than a mistake.
            continue
        add(
            "AGT013",
            "warn",
            f"writes session state directly ({write.text})",
            path=write.path,
            locator=f"line {write.lineno}",
            fix=(
                "assign through ctx.state / tool_context.state so the change lands in an event; "
                "a direct write is not persisted and is not replayed"
            ),
            source=_SRC_STATE_DOC,
        )

    if facts.agent_unresolved:
        root = facts.root_agent()
        add(
            "AGT055",
            "info",
            "agent construction is not statically readable "
            f"({facts.agent_unresolved_reason}); model, instruction and tool checks were "
            "skipped, use load_agent.py for the loaded facts",
            path=root.file if root else None,
            locator=f"line {root.lineno}" if root else None,
            fix=(
                "nothing is necessarily wrong: this is a note that the review is partial. "
                "`load_agent.py <project>` imports the agent through ADK's own loader and "
                "reports the resolved name, model, instruction size and tools; an expected "
                "tool call is also treated as unverifiable rather than unknown while this "
                "holds"
            ),
            source="adk-python: cli/utils/agent_loader.py",
        )

    if facts.agents and facts.app is None:
        add(
            "AGT014",
            "info",
            "no `App` is exported",
            fix=(
                "the loader prefers `app = App(name=..., root_agent=root_agent)`, which is also "
                "how plugins, context caching and resumability reach an eval run"
            ),
            source="adk-python: apps/app.py",
        )

    facts.findings.extend(findings)
    return findings


def cache_config_problems(config: dict[str, Any] | None) -> list[str]:
    """What `ContextCacheConfig(**config)` would reject, one phrase each.

    Only literal values are judged; an expression is left alone.
    """
    if not config:
        return []
    problems: list[str] = []
    unknown = sorted(set(config) - set(CACHE_CONFIG_BOUNDS))
    if unknown:
        problems.append(f"has no field(s) {', '.join(unknown)} (extra fields are forbidden)")
    for name, bound in CACHE_CONFIG_BOUNDS.items():
        value = config.get(name)
        if bound is None or isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if bound[0] == "range" and not bound[1] <= value <= bound[2]:
            problems.append(f"{name}={value} is outside {bound[1]}..{bound[2]}")
        elif bound[0] == "gt" and not value > bound[1]:
            problems.append(f"{name}={value} must be greater than {bound[1]}")
        elif bound[0] == "ge" and not value >= bound[1]:
            problems.append(f"{name}={value} must be at least {bound[1]}")
    return problems


def compaction_config_problems(config: dict[str, Any] | None) -> list[str]:
    """What `EventsCompactionConfig(**config)` would reject, one phrase each.

    Only literal values are judged for bounds; the pairing rule (each trigger
    pair set together, at least one trigger) is judged on which keys are given
    a non-None value, since an expression is still a value.
    """
    if config is None:
        return []
    problems: list[str] = []
    unknown = sorted(set(config) - set(COMPACTION_CONFIG_BOUNDS))
    if unknown:
        problems.append(f"has no field(s) {', '.join(unknown)} (extra fields are forbidden)")
    for name, bound in COMPACTION_CONFIG_BOUNDS.items():
        value = config.get(name)
        if bound is None or isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if bound[0] == "gt" and not value > bound[1]:
            problems.append(f"{name}={value} must be greater than {bound[1]}")
        elif bound[0] == "ge" and not value >= bound[1]:
            problems.append(f"{name}={value} must be at least {bound[1]}")
    given = {k for k, v in config.items() if v is not None}
    for first, second in COMPACTION_PAIRS:
        if (first in given) != (second in given):
            problems.append(
                f"sets {first if first in given else second} without "
                f"{second if first in given else first} (they must be set together)"
            )
    if not any(first in given or second in given for first, second in COMPACTION_PAIRS):
        problems.append(
            "configures no trigger (neither compaction_interval/overlap_size nor "
            "token_threshold/event_retention_size)"
        )
    return problems


def _agents_for_toolset(facts: ModuleFacts, toolset: SkillToolsetSpec) -> list[AgentSpec]:
    bound = [
        a for a in facts.agents if a.call in LLM_AGENT_CALLS and toolset.label in a.opaque_tools
    ]
    return bound or [a for a in facts.agents if a.call in LLM_AGENT_CALLS]


def _skill_findings(facts: ModuleFacts) -> list[Finding]:
    """AGT070-AGT073, AGT075 and AGT083: the skills a SkillToolset registers."""
    found: list[Finding] = []

    def add(
        fid: str,
        severity: str,
        message: str,
        *,
        path: str | None,
        locator: str | None,
        fix: str,
        source: str,
    ) -> None:
        found.append(
            Finding(
                id=fid,
                severity=severity,
                area="skill",
                message=message,
                path=path,
                locator=locator,
                fix=fix,
                source=source,
            )
        )

    for toolset in facts.skill_toolsets:
        locator = f"line {toolset.lineno}"
        for skill in toolset.skills:
            if skill.source in ("registry", "gcs"):
                continue
            label = skill.name or (Path(skill.path).name if skill.path else "inline skill")
            where = skill.path if skill.source == "dir" and skill.path else skill.file
            where_locator = None if skill.source == "dir" else f"line {skill.lineno}"
            if skill.problems:
                add(
                    "AGT070",
                    "error",
                    f"skill {label!r} ({skill.source}): {'; '.join(skill.problems)}, so loading "
                    "it raises and the agent never starts",
                    path=where,
                    locator=where_locator,
                    fix=(
                        "frontmatter needs `name` (lowercase kebab-case, at most 64 "
                        "characters, equal to the skill's directory name) and `description` "
                        "(non-empty, at most 1,024 characters). snake_case names are accepted "
                        "only with the experimental SNAKE_CASE_SKILL_NAME feature enabled"
                    ),
                    source=f"{_SRC_SKILL_MODELS} (Frontmatter); adk-python: skills/_utils.py",
                )
            lines = skill.instruction_lines
            tokens = skill.instruction_tokens_estimate
            if lines > MAX_INSTRUCTION_LINES or tokens > MAX_INSTRUCTION_TOKENS:
                add(
                    "AGT071",
                    "warn",
                    f"skill {label!r}: the instructions are {lines:,} lines (about {tokens:,} "
                    f"tokens), past the ~{MAX_INSTRUCTION_LINES} lines / ~{MAX_INSTRUCTION_TOKENS:,} "
                    "tokens a skill body should stay under",
                    path=where,
                    locator=where_locator,
                    fix=(
                        "keep SKILL.md to the procedure and move detail into references/ files; "
                        "the body is sent whole on every `load_skill`, while a reference is "
                        "fetched only when the model asks for it with `load_skill_resource`"
                    ),
                    source=f"{_SRC_SKILL_TOOLSET}; agentskills.io specification",
                )
            if (
                skill.description
                and not skill.problems
                and skill.description_chars < MIN_DESCRIPTION_CHARS
            ):
                add(
                    "AGT073",
                    "info",
                    f"skill {label!r}: the description is {skill.description_chars} characters, "
                    "which rarely says both what the skill does and when to use it",
                    path=where,
                    locator=where_locator,
                    fix=(
                        "the description is the only part of a skill the model sees before "
                        "activating it; name the task, the trigger phrases and what it is not "
                        "for, so activation cases can pass"
                    ),
                    source=f"{_SRC_SKILL_MODELS} (L1 metadata)",
                )
            if skill.instructions:
                for agent in _agents_for_toolset(facts, toolset):
                    share, repeated, total = repeated_share(skill.instructions, agent.spec_text)
                    if repeated and share >= 0.4:
                        add(
                            "AGT072",
                            "info",
                            f"the instruction of agent {agent.name or agent.var!r} already carries "
                            f"{repeated} of skill {label!r}'s {total} distinct line(s) "
                            f"({share:.0%}) verbatim",
                            path=agent.file,
                            locator=f"line {agent.lineno}",
                            fix=(
                                "pick one home for the procedure: in the skill it loads only "
                                "when needed (progressive disclosure), in the instruction it is "
                                "paid for on every request. Leave the instruction a pointer to "
                                "the skill"
                            ),
                            source=_SRC_SKILL_TOOLSET,
                        )
        config = toolset.lifecycle_config or {}
        cap = config.get("max_active_skills")
        if isinstance(cap, int) and not isinstance(cap, bool) and cap < 1:
            add(
                "AGT075",
                "error",
                f"SkillLifecycleConfig(max_active_skills={cap}) raises ValueError "
                "(`max_active_skills` must be at least 1)",
                path=toolset.file,
                locator=locator,
                fix=(
                    "use 1 or more (default 5); the cap counts only BOUNDED skills, so to stop "
                    "skills piling up use BOUNDED with a small cap, or EPHEMERAL"
                ),
                source=f"{_SRC_SKILL_TOOLSET} (SkillLifecycleConfig.__post_init__)",
            )
    found.extend(_skill_overlap_findings(facts))
    return found


_SRC_SKILL_OVERLAP = (
    "adk-python v2.13.0: skills/prompt.py (format_skills_as_xml: name and description "
    "only), tools/skill_toolset.py (list_skills, SkillDiscoveryMode.EAGER); Google Cloud "
    'Blog, "Five rules for evaluating agent skills before they bloat your context '
    'window" (https://cloud.google.com/blog/topics/developers-practitioners/'
    "evaluate-agent-skills-before-they-bloat-your-context-window)"
)


def _skill_overlap_findings(facts: ModuleFacts) -> list[Finding]:
    """AGT083: two skills one agent can load whose descriptions overlap.

    A group is every skill in the SkillToolsets bound to one LLM agent; a
    toolset no agent binds is its own group. Each pair is reported once.
    """
    groups: list[list[SkillInfo]] = []
    bound_labels: set[str] = set()
    for agent in facts.agents:
        if agent.call not in LLM_AGENT_CALLS:
            continue
        toolsets = [t for t in facts.skill_toolsets if t.label in agent.opaque_tools]
        bound_labels.update(t.label for t in toolsets)
        groups.append([s for t in toolsets for s in t.skills])
    groups.extend(list(t.skills) for t in facts.skill_toolsets if t.label not in bound_labels)

    found: list[Finding] = []
    seen: set[tuple[int, int]] = set()
    for group in groups:
        readable = [
            s
            for s in group
            if s.description and not s.problems and s.source not in ("registry", "gcs")
        ]
        for i, first in enumerate(readable):
            for second in readable[i + 1 :]:
                key = tuple(sorted((id(first), id(second))))
                if key in seen or first is second:
                    continue
                seen.add(key)
                hit, jaccard, containment = descriptions_overlap(
                    first.description, second.description
                )
                if not hit:
                    continue
                a = first.name or (Path(first.path).name if first.path else "inline skill")
                b = second.name or (Path(second.path).name if second.path else "inline skill")
                where = first.path if first.source == "dir" and first.path else first.file
                found.append(
                    Finding(
                        id="AGT083",
                        severity="info",
                        area="skill",
                        message=(
                            f"skills {a!r} and {b!r} describe themselves with mostly the "
                            f"same words (Jaccard {jaccard:.2f}, containment "
                            f"{containment:.2f}): the model chooses a skill from "
                            "`list_skills`' name and description alone (or from the same "
                            "list in the system instruction under EAGER discovery), so the "
                            "broader one can take requests meant for the other"
                        ),
                        path=where,
                        locator=None if first.source == "dir" else f"line {first.lineno}",
                        fix=(
                            "say what each does and when, in words the other does not use; add "
                            "an activation case per skill whose prompt must load that skill and "
                            "not its sibling"
                        ),
                        source=_SRC_SKILL_OVERLAP,
                    )
                )
    return found


def skill_lifecycle_findings(
    facts: ModuleFacts,
    *,
    env_enabled: bool | None,
    adk_version: str | None = None,
    path: str | None = None,
) -> list[Finding]:
    """AGT074: a lifecycle config that leans on the experimental flag.

    `SkillLifecycleConfig` itself works without `ADK_ENABLE_SKILL_LIFECYCLE`:
    modes, the BOUNDED cap and the overrides all apply. The flag adds the
    `unload_skill` tool, its paragraph in the system instruction and the pruning
    of released skills' instructions from the request. `env_enabled` is what
    the agent's `.env` says (None when no .env was read).
    """

    found: list[Finding] = []
    for toolset in facts.skill_toolsets:
        config = toolset.lifecycle_config
        if config is None or config.get("enabled") is False:
            continue
        modes = {config.get("default_mode")}
        overrides = config.get("skill_overrides")
        if isinstance(overrides, dict):
            modes |= set(overrides.values())
        uses_release = bool(modes & {"BOUNDED", "EPHEMERAL"}) or bool(overrides)
        if not uses_release or env_enabled:
            continue
        version_note = ""
        if adk_version and not version_at_least(adk_version, SKILL_LIFECYCLE_SINCE):
            version_note = (
                f" The runner is ADK {adk_version}: SkillLifecycleConfig and "
                f"SkillLifecycleMode only exist from {SKILL_LIFECYCLE_SINCE}, so "
                "the import fails there."
            )
        found.append(
            Finding(
                id="AGT074",
                severity="info",
                area="skill",
                message=f"SkillToolset {toolset.label!r} releases skills "
                f"({', '.join(sorted(m for m in modes if m)) or 'skill_overrides'}) but "
                "ADK_ENABLE_SKILL_LIFECYCLE is not set in the agent's .env, so there is no "
                "`unload_skill` tool and released skills' instructions are not pruned from "
                "the request." + version_note,
                path=path or toolset.file,
                locator=f"line {toolset.lineno}",
                fix=(
                    "the modes, the max_active_skills cap and skill_overrides work without the "
                    "flag; set ADK_ENABLE_SKILL_LIFECYCLE=1 if the model should be able to unload "
                    "a skill itself and released instructions should leave the prompt. It is "
                    "experimental (ADK 2.10+)"
                ),
                source=(
                    f"{_SRC_SKILL_TOOLSET}; adk-python: features/_feature_registry.py "
                    "(SKILL_LIFECYCLE)"
                ),
            )
        )
    return found


def _sub_agent_scope_findings(facts: ModuleFacts) -> list[Finding]:
    """AGT078: a transfer target that reads the whole shared history.

    Measured on 2.12.0 (`tools/agent_tool.py`): an `AgentTool` runs its agent in
    a fresh in-memory session holding only the request (state is copied), so it
    is already scoped. A sub-agent reached by transfer runs in the caller's
    session, and with `include_contents='default'` its requests carry the
    conversation so far; 'none' sends only its instruction and the turn's input.
    """
    found: list[Finding] = []
    by_var = {a.var: a for a in facts.agents if a.var}
    reported: set[str] = set()
    for parent in facts.agents:
        # Only an LlmAgent transfers: a Sequential/Parallel/Loop agent runs its
        # children itself, and an AgentTool already gets a fresh session.
        if parent.call not in LLM_AGENT_CALLS:
            continue
        for child_var in parent.sub_agents:
            child = by_var.get(child_var)
            if child is None or child.call not in LLM_AGENT_CALLS or child.kwargs_unresolved:
                continue
            if child.include_contents not in (None, "default") or child_var in reported:
                continue
            reported.add(child_var)
            found.append(
                Finding(
                    id="AGT078",
                    severity="info",
                    area="agent",
                    message=(
                        f"sub-agent {child.name or child_var!r} (a transfer target of "
                        f"{parent.name or parent.var!r}) keeps include_contents='default', so "
                        "each of its requests carries the whole conversation history"
                    ),
                    path=child.file,
                    locator=f"line {child.lineno}",
                    fix=(
                        "if it only needs the handed-over request and state, set "
                        "include_contents='none' (it then sees its instruction and the current "
                        "turn); or call it as an AgentTool, which runs it in a fresh session with "
                        "only the request. Keep 'default' where it genuinely needs the history"
                    ),
                    source=f"{_SRC_LLM_AGENT} (include_contents); adk-python: tools/agent_tool.py",
                )
            )
    return found


DUPLICATE_NAME_FIX = (
    "ADK never raises, but from 2.13 it warns for every clash; `find_agent()` "
    "returns the first match in a depth-first walk, so transfers and "
    "lookups by name reach whichever agent comes first; give every agent "
    "in the tree a unique name"
)


def agent_trees(facts: ModuleFacts) -> list[list[tuple[AgentSpec, tuple[str, ...]]]]:
    """Each agent tree reachable through `sub_agents=` by variable name, as
    (agent, ancestor-variable path) pairs in depth-first order. A root is an
    agent no other agent lists as a sub-agent."""
    by_var: dict[str, AgentSpec] = {}
    for agent in facts.agents:
        if agent.var and agent.var not in by_var:
            by_var[agent.var] = agent
    children = {var for agent in facts.agents for var in agent.sub_agents}
    roots = [a for a in facts.agents if a.var and a.var not in children and a.sub_agents]
    trees: list[list[tuple[AgentSpec, tuple[str, ...]]]] = []
    for root in roots:
        nodes: list[tuple[AgentSpec, tuple[str, ...]]] = []

        def walk(agent: AgentSpec, path: tuple[str, ...], nodes: list = nodes) -> None:
            nodes.append((agent, path))
            for var in agent.sub_agents:
                child = by_var.get(var)
                if child is None or var in path or var == agent.var or len(path) > 32:
                    continue
                walk(child, path + (agent.var or "?",))

        walk(root, ())
        trees.append(nodes)
    return trees


def _duplicate_name_findings(facts: ModuleFacts) -> list[Finding]:
    """AGT015 across the whole tree: cousins and ancestor/descendant clashes.

    Measured on 2.13.0 (6031bb1d7): ADK logs "Found duplicate agent names: `x`.
    All agents in the tree must have unique names. find_agent() returns the
    first match in a depth-first walk." for siblings, cousins and an agent
    whose name reappears below it; 2.12.0 warned for siblings only. Sibling
    clashes by the same variable are reported per agent above; this reports
    distinct agents that share a `name`.
    """
    found: list[Finding] = []
    for nodes in agent_trees(facts):
        seen: dict[str, list[tuple[AgentSpec, tuple[str, ...]]]] = {}
        for agent, path in nodes:
            if agent.name:
                seen.setdefault(agent.name, []).append((agent, path))
        for name, entries in sorted(seen.items()):
            distinct = {id(agent) for agent, _ in entries}
            if len(distinct) < 2:
                continue
            (first, first_path), (second, second_path) = entries[0], entries[1]
            if first.var in second_path or second.var in first_path:
                relation = "an ancestor and its descendant"
            elif first_path and second_path and first_path[-1] == second_path[-1]:
                relation = "siblings"
            else:
                relation = "cousins"
            root = nodes[0][0]
            found.append(
                Finding(
                    id="AGT015",
                    severity="warn",
                    area="agent",
                    message=f"agent name {name!r} is used by {len(distinct)} agents in the tree "
                    f"under {root.name or root.var!r} ({relation}: "
                    + ", ".join(sorted({a.var or "?" for a, _ in entries}))
                    + ")",
                    path=second.file,
                    locator=f"line {second.lineno}",
                    fix=DUPLICATE_NAME_FIX,
                    source=f"{_SRC_BASE_AGENT} (validate_sub_agents_unique_names)",
                )
            )
    return found


def agent_model_ids(facts: ModuleFacts, env_model: str | None = None) -> list[str] | None:
    """The model ids the agent's LLM agents run on, or None when any of them is
    not statically readable. A model read from the environment resolves to
    `env_model` (MODEL_NAME from the agent's .env) when given, else to the
    code's fallback."""
    ids: list[str] = []
    for agent in facts.agents:
        if agent.call not in LLM_AGENT_CALLS:
            continue
        if agent.model_from_env and env_model:
            model = env_model
        else:
            model = agent.model
        if model is None:
            if "model" in agent.kwargs or agent.kwargs_unresolved:
                return None
            continue  # inherits its parent's model
        if model not in ids:
            ids.append(model)
    return ids


#: Tools Gemini runs itself. Each reaches the request as a `types.Tool` with
#: no `function_declarations` (google_search, retrieval, code_execution,
#: url_context ...), which is what the 2.13.0 multi-turn trajectory judge
#: cannot iterate (CFG076). `exit_loop`, `load_memory` and the other ready-made
#: objects in OPAQUE_TOOL_NAMES are ordinary function tools and not listed.
MODEL_BUILTIN_TOOL_NAMES = {
    "google_search",
    "built_in_code_execution",
    "url_context",
    "enterprise_web_search",
    "google_maps_grounding",
}
MODEL_BUILTIN_TOOL_CALLS = {
    "GoogleSearchTool",
    "VertexAiSearchTool",
    "UrlContextTool",
    "BuiltInCodeExecutionTool",
    "EnterpriseWebSearchTool",
    "GoogleMapsGroundingTool",
}


def builtin_model_tools(facts: ModuleFacts) -> list[str]:
    """Built-in (model-executed) tools bound to any agent in the project, plus
    `code_execution` for an agent with `code_executor=BuiltInCodeExecutor()`."""
    found: set[str] = set()
    for agent in facts.agents:
        for name in agent.opaque_tools:
            if name in MODEL_BUILTIN_TOOL_NAMES or name in MODEL_BUILTIN_TOOL_CALLS:
                found.add(name)
    uses_executor = any(name.rsplit(".", 1)[-1] == "BuiltInCodeExecutor" for name in facts.imports)
    if uses_executor and any("code_executor" in agent.kwargs for agent in facts.agents):
        found.add("code_execution")
    return sorted(found)


# ---------------------------------------------------------------------------
# session state keys: who writes them, who reads them (AGT080, EVS075)
# ---------------------------------------------------------------------------

#: State-key prefixes with their own scope; `{user:name}` reads key "user:name".
STATE_PREFIXES = ("app:", "user:", "temp:")
#: The file `adk web` (2.13+) seeds every new session from.
INITIAL_STATE_FILE = "initial_state.json"
_STATE_OWNERS = ("state", "state_delta")


def bare_state_key(key: str) -> str:
    """`user:claimant` -> `claimant`; other keys unchanged."""
    for prefix in STATE_PREFIXES:
        if key.startswith(prefix):
            return key[len(prefix) :]
    return key


def instruction_placeholders(text: str | None) -> list[tuple[str, bool]]:
    """(key, optional) for each state placeholder ADK would fill in `text`.

    Mirrors `utils/instructions_utils.inject_session_state` (2.9.2 and 2.13.0
    alike): `{artifact.x}` is an artifact; a name that is not an identifier,
    optionally behind one `app:`/`user:`/`temp:` prefix (`{a.b}`), is left in
    the text untouched; `{key?}` becomes "" when the key is missing; `{key}`
    raises KeyError("Context variable not found: `key` ...").
    """
    found: list[tuple[str, bool]] = []
    for match in PLACEHOLDER_RE.finditer(text or ""):
        inner = match.group()[1:-1]
        optional = inner.endswith("?")
        key = inner.rstrip("?")
        if key.startswith("artifact."):
            continue
        parts = key.split(":")
        if len(parts) == 1:
            valid = key.isidentifier()
        else:
            valid = len(parts) == 2 and f"{parts[0]}:" in STATE_PREFIXES and parts[1].isidentifier()
        if valid and (key, optional) not in found:
            found.append((key, optional))
    return found


@dataclass
class StateKeys:
    """Literal state keys the agent's source writes and reads."""

    written: dict[str, str] = field(default_factory=dict)  # key -> "file:line how"
    read: set[str] = field(default_factory=set)
    #: A write whose key is not a literal (`state[key] = ...`, `state.update(d)`):
    #: any key may be written, so "never written" cannot be claimed.
    dynamic_writes: list[str] = field(default_factory=list)
    #: The same for reads (`state[key]`, `state.get(name)`, `state.to_dict()`).
    dynamic_reads: list[str] = field(default_factory=list)

    def writes(self, key: str) -> bool:
        return key in self.written or bare_state_key(key) in {
            bare_state_key(k) for k in self.written
        }

    def reads(self, key: str) -> bool:
        bare = bare_state_key(key)
        return key in self.read or bare in {bare_state_key(k) for k in self.read}


def _owner_is_state(node: ast.AST | None) -> bool:
    text = _unparse(node) or ""
    return any(text == owner or text.endswith(f".{owner}") for owner in _STATE_OWNERS)


def _key_literal(node: ast.AST | None, constants: dict[str, str]) -> str | None:
    value = _literal(node)
    if isinstance(value, str):
        return value
    if isinstance(node, ast.Name) and node.id in constants:
        return constants[node.id]
    return None


def collect_state_keys(
    files: Iterable[Path | str], constants: dict[str, str] | None = None
) -> StateKeys:
    """Every literal state key written or read in these Python files.

    Writes: `x.state["k"] = ...` (also `+=`, annotated), `x.state.update({"k":
    ...})` / `update(k=...)`, `x.state.setdefault("k", ...)`, `state_delta=` /
    `state=` keyword dicts (`EventActions`, `create_session`), and
    `output_key="k"` on any call. Reads: `x.state["k"]` loads, `x.state.get("k")`
    / `.pop`, `"k" in x.state`, and any string constant holding a `{k}` /
    `{k?}` placeholder (an instruction, wherever it is defined).
    """
    keys = StateKeys()
    constants = constants or {}
    for path in files:
        try:
            tree = ast.parse(Path(path).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, SyntaxError, ValueError):
            continue
        name = Path(path).name

        def wrote(key: str | None, node: ast.AST, how: str, name: str = name) -> None:
            if key is None:
                keys.dynamic_writes.append(f"{name}:{getattr(node, 'lineno', 0)}")
            else:
                keys.written.setdefault(key, f"{name}:{getattr(node, 'lineno', 0)} {how}")

        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Subscript) and _owner_is_state(target.value):
                        wrote(_key_literal(target.slice, constants), node, "assignment")
            elif (
                isinstance(node, ast.Subscript)
                and isinstance(node.ctx, ast.Load)
                and _owner_is_state(node.value)
            ):
                key = _key_literal(node.slice, constants)
                if key is None:
                    keys.dynamic_reads.append(f"{name}:{node.lineno}")
                else:
                    keys.read.add(key)
            elif (
                isinstance(node, ast.Compare)
                and _owner_is_state(node.comparators[0])
                and any(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops)
            ):
                key = _key_literal(node.left, constants)
                if key is not None:
                    keys.read.add(key)
            elif isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Attribute) and _owner_is_state(func.value):
                    first = node.args[0] if node.args else None
                    if func.attr == "update":
                        if isinstance(first, ast.Dict) and all(k is not None for k in first.keys):
                            for k in first.keys:
                                wrote(_key_literal(k, constants), node, "state.update")
                        elif first is not None:
                            wrote(None, node, "state.update")
                        for kw in node.keywords:
                            wrote(kw.arg, node, "state.update")
                    elif func.attr in ("setdefault", "__setitem__"):
                        wrote(_key_literal(first, constants), node, f"state.{func.attr}")
                    elif func.attr in ("get", "pop", "__getitem__", "__contains__"):
                        key = _key_literal(first, constants)
                        if key is None:
                            keys.dynamic_reads.append(f"{name}:{node.lineno}")
                        else:
                            keys.read.add(key)
                    elif func.attr in ("to_dict", "items", "keys", "values"):
                        keys.dynamic_reads.append(f"{name}:{node.lineno}")
                for kw in node.keywords:
                    if kw.arg == "output_key":
                        key = _key_literal(kw.value, constants)
                        if key:
                            keys.written.setdefault(key, f"{name}:{node.lineno} output_key")
                    elif kw.arg in ("state_delta", "state") and isinstance(kw.value, ast.Dict):
                        for k in kw.value.keys:
                            wrote(
                                _key_literal(k, constants) if k is not None else None, node, kw.arg
                            )
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                for key, _ in instruction_placeholders(node.value):
                    keys.read.add(key)
    return keys


def seeded_state_keys(docs: Iterable[Any], agent_dir: Path | str | None = None) -> set[str]:
    """Keys an evalset's `session_input.state` seeds, plus the keys of the
    agent's `initial_state.json` (read by `adk web` from 2.13)."""
    seeded: set[str] = set()
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        for case in doc.get("eval_cases") or []:
            if not isinstance(case, dict):
                continue
            session_input = case.get("session_input")
            state = session_input.get("state") if isinstance(session_input, dict) else None
            if isinstance(state, dict):
                seeded.update(str(k) for k in state)
    if agent_dir:
        initial = Path(agent_dir) / INITIAL_STATE_FILE
        try:
            data = json.loads(initial.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            data = None
        if isinstance(data, dict):
            seeded.update(str(k) for k in data)
    return seeded


def state_placeholder_findings(
    facts: ModuleFacts, docs: Iterable[Any], agent_dir: Path | str | None = None
) -> list[Finding]:
    """AGT080: an instruction placeholder `{key}` nothing ever puts in state.

    Measured on 2.9.2 and 2.13.0: building the instruction raises
    `KeyError: "Context variable not found: <key> in agent '<name>'."` when a
    required placeholder's key is not in session state. Skipped when any write
    in the agent is not a literal key (it might write anything) and for
    instructions built at runtime.
    """
    keys = collect_state_keys(facts.files, facts.str_constants)
    if keys.dynamic_writes:
        return []
    seeded = seeded_state_keys(list(docs), agent_dir)
    seeded_bare = {bare_state_key(k) for k in seeded}
    found: list[Finding] = []
    reported: set[str] = set()
    for agent in facts.agents:
        if agent.call not in LLM_AGENT_CALLS or agent.instruction_is_dynamic:
            continue
        for key, optional in instruction_placeholders(agent.instruction_text):
            if optional or key in reported or keys.writes(key):
                continue
            if key in seeded or bare_state_key(key) in seeded_bare:
                continue
            reported.add(key)
            found.append(
                Finding(
                    id="AGT080",
                    severity="warn",
                    area="agent",
                    message=(
                        f"placeholder `{{{key}}}` is never written to state: ADK raises "
                        f'KeyError ("Context variable not found: `{key}`") when it builds '
                        f"the instruction of {agent.name or agent.var!r} unless the key is in "
                        f"session state; write it from a tool/callback, seed it, or use "
                        f"`{{{key}?}}`"
                    ),
                    path=agent.file,
                    locator=f"line {agent.lineno}",
                    fix=(
                        f"set it in a before_agent_callback (`callback_context.state[{key!r}] = "
                        "...`), from a tool (`tool_context.state[...]`), with another agent's "
                        "`output_key`, or seed it in every evalset's `session_input.state`; "
                        f"`{{{key}?}}` renders an empty string when it is missing"
                    ),
                    source="adk-python: utils/instructions_utils.py (inject_session_state)",
                )
            )
    return found


def _invocation_count(case: dict[str, Any]) -> int:
    conversation = case.get("conversation")
    return len(conversation) if isinstance(conversation, list) else 0


def compaction_suite_findings(
    facts: ModuleFacts,
    evalset_docs: Iterable[Any],
    *,
    path: str | None = None,
) -> list[Finding]:
    """AGT077: long conversations in the suite and no events compaction.

    Needs the evalsets, so discovery and the linter call it where they have both.
    """
    if not facts.agents or any(app.events_compaction_set for app in facts.apps):
        return []
    long_cases: list[str] = []
    for doc in evalset_docs:
        if not isinstance(doc, dict):
            continue
        for case in doc.get("eval_cases") or []:
            if not isinstance(case, dict):
                continue
            if (
                case.get("conversation_scenario")
                or _invocation_count(case) >= LONG_CONVERSATION_INVOCATIONS
            ):
                long_cases.append(str(case.get("eval_id") or "?"))
    if not long_cases:
        return []
    app = facts.app
    shown = ", ".join(long_cases[:4]) + (" ..." if len(long_cases) > 4 else "")
    return [
        Finding(
            id="AGT077",
            severity="info",
            area="agent",
            message=(
                f"{len(long_cases)} eval case(s) run long conversations ({shown}: "
                f"{LONG_CONVERSATION_INVOCATIONS}+ invocations or a user-simulation scenario) "
                "and no App sets events_compaction_config, so every request re-sends the "
                "full history"
            ),
            path=path or (app.file if app else None),
            locator=f"line {app.lineno}" if app else None,
            fix=(
                "set `App(events_compaction_config=EventsCompactionConfig(compaction_interval=N, "
                "overlap_size=M))` (a sliding-window summary every N invocations), or the token "
                "trigger pair; then compare prompt tokens per invocation before and after with "
                "compare_runs.py"
            ),
            source=f"{_SRC_COMPACTION}; adk-docs: docs/context/compaction.md",
        )
    ]


def _case_requests_more_than_once(case: dict[str, Any]) -> bool:
    """Can this eval case make a second model request in its session?

    Two invocations do; so does a user-simulation scenario; so does one
    invocation that expects a tool call, because the tool result goes back to
    the model in a second request. Only a single turn answered straight away
    is a session with exactly one request.
    """
    if case.get("conversation_scenario"):
        return True
    conversation = case.get("conversation")
    if not isinstance(conversation, list):
        return False
    if len(conversation) > 1:
        return True
    for invocation in conversation:
        data = invocation.get("intermediate_data") if isinstance(invocation, dict) else None
        if isinstance(data, dict) and data.get("tool_uses"):
            return True
    return False


#: Memory tools as they appear in an agent's `opaque_tools`.
MEMORY_TOOL_LABELS = ("load_memory", "preload_memory", "LoadMemoryTool", "PreloadMemoryTool")
_SRC_AGENT_TOOL_MEMORY = (
    "adk-python v2.13.0: tools/agent_tool.py "
    "(`memory_service=InMemoryMemoryService()`, line 275; 2.9.2 line 269); "
    "v2.14.0 4e0ac64e3: tools/agent_tool.py lines 334-344 share the "
    "parent's memory service"
)


def agent_tool_memory_findings(
    facts: ModuleFacts, *, adk_version: str | None = None
) -> list[Finding]:
    """AGT082: memory tools inside an agent that runs as an `AgentTool`.

    Through 2.13.0 `AgentTool.run_async` builds its runner with a fresh
    `InMemoryMemoryService()` whatever the parent's runner holds, so
    `load_memory` / `preload_memory` in the wrapped agent (or anywhere in its
    sub-agent tree) search an empty store. 2.14.0 (4e0ac64e3) passes the
    parent's memory service down. Warn on a runner through 2.13.0; info from
    2.14.0, on an unparsable version, or unprobed (the 2.17 target).
    """
    by_var = {a.var: a for a in facts.agents if a.var}
    by_name: dict[str, AgentSpec] = {}
    for agent in facts.agents:
        if agent.name and agent.name not in by_name:
            by_name[agent.name] = agent

    def memory_tools(agent: AgentSpec, seen: frozenset[int] = frozenset()) -> list[str]:
        if id(agent) in seen:
            return []
        found = [t for t in agent.opaque_tools if t in MEMORY_TOOL_LABELS]
        for child_var in agent.sub_agents:
            child = by_var.get(child_var)
            if child is not None:
                found.extend(memory_tools(child, seen | {id(agent)}))
        return found

    newer = runner_at_least(adk_version, "2.14", unprobed=True)
    runner = (
        f"runner {adk_version}"
        if adk_version is not None
        else "runner not probed, so written for the 2.17 target"
    )

    findings: list[Finding] = []
    reported: set[tuple[int, int]] = set()
    for parent in facts.agents:
        for label in parent.opaque_tools:
            if facts.opaque_tools.get(label) != "agent_tool":
                continue
            target = facts.agent_tool_targets.get(label)
            child = by_var.get(target) if target else None
            if child is None:
                child = by_name.get(label) or by_var.get(label)
            if child is None or child is parent or (id(parent), id(child)) in reported:
                continue
            tools = sorted(set(memory_tools(child)))
            if not tools:
                continue
            reported.add((id(parent), id(child)))
            names = ", ".join(f"`{t}`" for t in tools)
            subject = (
                f"{parent.name or parent.var!r} wraps {child.name or child.var!r} in an "
                f"AgentTool, and that agent binds {names}"
            )
            if newer:
                findings.append(
                    Finding(
                        id="AGT082",
                        severity="info",
                        area="agent",
                        message=(
                            f"{subject}: through ADK 2.13.0 an AgentTool runs its agent with a "
                            "fresh, empty InMemoryMemoryService, so the memory tools find "
                            "nothing; 2.14.0 (`4e0ac64e3`) shares the parent's memory "
                            f"service; {runner}"
                        ),
                        path=child.file,
                        locator=f"line {child.lineno}",
                        fix=(
                            "nothing to change on 2.14.0 or later; pin `google-adk>=2.14`, since "
                            "on 2.13.0 and earlier the lookup comes back empty"
                        ),
                        source=_SRC_AGENT_TOOL_MEMORY,
                    )
                )
                continue
            findings.append(
                Finding(
                    id="AGT082",
                    severity="warn",
                    area="agent",
                    message=(
                        f"{subject}: through ADK 2.13.0 an AgentTool runs its agent with a "
                        "fresh, empty InMemoryMemoryService (`tools/agent_tool.py`), whatever "
                        "memory service the parent's runner has, so these tools search an "
                        f"empty store and find nothing ({runner}); 2.14.0 (`4e0ac64e3`) "
                        "shares the parent's memory service"
                    ),
                    path=child.file,
                    locator=f"line {child.lineno}",
                    fix=(
                        "upgrade to 2.14.0, where the memory service given to the Runner reaches "
                        "the AgentTool; on this runner call the memory tool from the parent and "
                        "pass what it found in the request, or reach the agent by transfer "
                        "(`sub_agents=`) instead of wrapping it"
                    ),
                    source=_SRC_AGENT_TOOL_MEMORY,
                )
            )
    return findings


_SRC_PARALLEL_WORKERS = (
    'adk-python v2.14.1 (`ae1265b13`): agents/llm_agent.py (LlmAgent, extra="forbid": no '
    "max_parallel_workers field); v2.15.0 `5e4f0e18c`: agents/llm_agent.py "
    "(max_parallel_workers = Field(default=None, ge=1), _validate_parallel_worker_config), "
    "docs/guides/workflow/parallel_worker"
)
#: The 2.15.0 commit that adds `LlmAgent.max_parallel_workers`.
PARALLEL_WORKERS_COMMIT = "5e4f0e18c"


def parallel_worker_findings(
    facts: ModuleFacts, *, adk_version: str | None = None
) -> list[Finding]:
    """AGT085: `max_parallel_workers=` on an `LlmAgent` / `Agent`.

    Every release through 2.14.1 has no such field and `LlmAgent` forbids
    extra inputs, so construction raises whatever the value (even None). 2.15.0
    and later (`5e4f0e18c`) add it with `ge=1`, and only together with
    `parallel_worker=True`. `@node(...)` / `Node(...)` accept the kwarg since
    2.4.0 (`199d95481`) and are not agents here, so they are never flagged.
    An unprobed runner is the 2.17 target, which has the field, so it takes the
    newer branch (as the 2.14.0 fixes did when the target moved to 2.14); main's
    version.py reads 2.17.1 too.
    """
    newer = runner_at_least(adk_version, "2.15.0", unprobed=True)

    findings: list[Finding] = []
    for agent in facts.agents:
        if agent.call not in LLM_AGENT_CALLS or not agent.max_parallel_workers_set:
            continue
        who = (
            f"{agent.call} {agent.name!r}"
            if agent.name
            else f"{agent.call}({agent.var or 'inline'})"
        )
        locator = f"line {agent.lineno}"
        if not newer:
            findings.append(
                Finding(
                    id="AGT085",
                    severity="error",
                    area="agent",
                    message=(
                        f"{who}: `max_parallel_workers` is not an LlmAgent field through "
                        "ADK 2.14.1: 2.14.1 (like 2.14.0, 2.13.0 and 2.9.2) raises `ValidationError: "
                        "Extra inputs are not permitted` at construction; 2.15.0 and later "
                        f"(`{PARALLEL_WORKERS_COMMIT}`) add it (>= 1, only with "
                        f"`parallel_worker=True`; runner {adk_version})"
                    ),
                    path=agent.file,
                    locator=locator,
                    fix=(
                        f"upgrade to 2.15.0 (`{PARALLEL_WORKERS_COMMIT}`) or remove the kwarg: "
                        "through 2.14.1 an `LlmAgent` parallel worker cannot be throttled "
                        "(`parallel_worker=True` alone is fine); `@node(parallel_worker=True, "
                        "max_parallel_workers=N)` on a function node has accepted the cap since "
                        "2.4.0"
                    ),
                    source=_SRC_PARALLEL_WORKERS,
                )
            )
            continue
        problems: list[str] = []
        value = agent.max_parallel_workers
        if value is not None and value < 1:
            problems.append(
                f"max_parallel_workers={value}: Input should be greater than or equal to 1"
            )
        # A value below 1 fails `ge=1` before the validator runs; None (unbounded)
        # and an unreadable expression are left alone.
        elif value is not None and (
            not agent.parallel_worker_set or agent.parallel_worker is False
        ):
            problems.append("max_parallel_workers can only be set when parallel_worker is True")
        if not problems:
            continue
        findings.append(
            Finding(
                id="AGT085",
                severity="error",
                area="agent",
                message=(
                    f"{who}: {'; '.join(problems)} (ValidationError at construction on ADK "
                    f"2.15.0 and later, `{PARALLEL_WORKERS_COMMIT}`; runner {adk_version or 'not probed, so written for the 2.17 target'})"
                ),
                path=agent.file,
                locator=locator,
                fix=(
                    "set `parallel_worker=True` and a whole number of at least 1, or pass "
                    "`max_parallel_workers=None` (unbounded) / drop it"
                ),
                source=_SRC_PARALLEL_WORKERS,
            )
        )
    return findings


# -- AGT091: a frozen `Workflow.retry_config` (2.16.0) ---------------------------------

_SRC_WORKFLOW_RETRY = (
    "adk-python f04b5fe42 (2.16.0): workflow/_workflow.py (retry_config Field(frozen=True))"
)
#: The 2.16.0 commit that freezes `Workflow.retry_config`.
WORKFLOW_RETRY_FROZEN_COMMIT = "f04b5fe42"
WORKFLOW_RETRY_FROZEN_SINCE = "2.16.0"
WORKFLOW_RETRY_FIX = (
    "pass it at construction, `Workflow(..., retry_config=RetryConfig(...))`, or wrap: "
    '`node(workflow, retry_config=...)` / `workflow.model_copy(update={"retry_config": ...})`; '
    "from 2.16.0 a static child without its own `retry_config` inherits it and is retried in "
    "place, and a child's own `retry_config` replaces the workflow's for that child (no "
    "fallback to a whole-workflow retry)"
)


def _redeclares_retry_config(node: ast.ClassDef) -> bool:
    """`retry_config: X = ...` / `retry_config = ...` in the class body: an own,
    unfrozen field (2.16.0 accepts assignments to it)."""
    for item in node.body:
        if isinstance(item, ast.AnnAssign):
            targets = [item.target]
        elif isinstance(item, ast.Assign):
            targets = list(item.targets)
        else:
            continue
        if any(isinstance(t, ast.Name) and t.id == "retry_config" for t in targets):
            return True
    return False


def _workflow_classes(trees: dict[str, ast.Module]) -> dict[str, ast.ClassDef]:
    """Project classes that inherit `Workflow` (directly, as `x.Workflow`, or through
    another project class) and keep its frozen `retry_config`."""
    classes: dict[str, list[ast.ClassDef]] = {}
    for tree in trees.values():
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                classes.setdefault(node.name, []).append(node)
    frozen: dict[str, ast.ClassDef] = {}
    unfrozen: set[str] = set()
    changed = True
    while changed:
        changed = False
        for name, defs in classes.items():
            if name in frozen or name in unfrozen or len(defs) != 1:
                continue
            node = defs[0]
            bases = {_name_of(base) for base in node.bases}
            if "Workflow" in bases or bases & set(frozen):
                if _redeclares_retry_config(node):
                    unfrozen.add(name)
                else:
                    frozen[name] = node
                changed = True
            elif bases & unfrozen:
                unfrozen.add(name)
                changed = True
    return frozen


def _retry_config_writes(node: ast.AST) -> list[tuple[ast.AST, ast.expr]]:
    """`<receiver>.retry_config = ...` and `setattr(<receiver>, "retry_config", ...)`
    under `node`, as (statement or call, receiver)."""
    writes: list[tuple[ast.AST, ast.expr]] = []
    for sub in ast.walk(node):
        targets: list[ast.expr] = []
        if isinstance(sub, ast.Assign):
            targets = list(sub.targets)
        elif isinstance(sub, (ast.AnnAssign, ast.AugAssign)):
            targets = [sub.target]
        for target in targets:
            for leaf in ast.walk(target) if isinstance(target, ast.Tuple) else [target]:
                if isinstance(leaf, ast.Attribute) and leaf.attr == "retry_config":
                    writes.append((sub, leaf.value))
        if (
            isinstance(sub, ast.Call)
            and isinstance(sub.func, ast.Name)
            and sub.func.id == "setattr"
            and len(sub.args) >= 2
            and isinstance(sub.args[1], ast.Constant)
            and sub.args[1].value == "retry_config"
        ):
            writes.append((sub, sub.args[0]))
    return writes


def workflow_retry_findings(facts: ModuleFacts, *, adk_version: str | None = None) -> list[Finding]:
    """AGT091: `retry_config` assigned to a Workflow after it is built.

    2.16.0 (`f04b5fe42`) declares `Workflow.retry_config` with
    `Field(frozen=True)`: `wf.retry_config = X` (any X, None too),
    `setattr(wf, "retry_config", X)` or `self.retry_config = X` in a `Workflow`
    subclass (in `model_post_init` that is at construction, so the module fails
    to import) raise `ValidationError ... Field is frozen`. 2.15.1 and earlier
    accept them. Error from 2.16.0, on an unparsable runner or unprobed (the
    2.17 target); info on a probed 2.15.1 or earlier. Never: the constructor
    kwarg, `node(wf, retry_config=...)`, `model_copy(update=...)`,
    `object.__setattr__`, a receiver not known to be a Workflow, or a subclass
    that redeclares `retry_config` as its own (unfrozen) field.
    """
    if not any(name.startswith("google.adk") for name in facts.imports):
        return []
    trees = _parse_files(facts.files)
    if not trees:
        return []
    subclasses = _workflow_classes(trees)
    workflow_calls = {"Workflow", *subclasses}
    frozen_now = runner_at_least(adk_version, WORKFLOW_RETRY_FROZEN_SINCE, unprobed=True)
    runner = adk_version or "not probed, so written for the 2.17 target"

    # name -> per-file bindings: (call or None for anything else, Workflow name or None)
    def bindings(tree: ast.Module) -> dict[str, list[tuple[str | None, str | None]]]:
        found: dict[str, list[tuple[str | None, str | None]]] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                targets, value = node.targets, node.value
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                targets, value = [node.target], node.value
            else:
                continue
            call = _name_of(value) if isinstance(value, ast.Call) else None
            label = None
            if call in workflow_calls and isinstance(value, ast.Call):
                for kw in value.keywords:
                    if kw.arg == "name" and isinstance(kw.value, ast.Constant):
                        label = str(kw.value.value)
            for target in targets:
                if isinstance(target, ast.Name):
                    found.setdefault(target.id, []).append(
                        (call if call in workflow_calls else None, label)
                    )
        return found

    per_file = {file: bindings(tree) for file, tree in trees.items()}
    project: dict[str, list[tuple[str | None, str | None]]] = {}
    for found in per_file.values():
        for name, binds in found.items():
            project.setdefault(name, []).extend(binds)

    def receiver_of(file: str, name: str) -> tuple[str, str | None] | None:
        binds = per_file[file].get(name) or project.get(name) or []
        if not binds or any(call is None for call, _ in binds):
            return None
        call, label = binds[0]
        return call or "Workflow", label

    def finding(file: str, line: int, who: str, where: str, *, post_init: bool) -> Finding:
        if frozen_now:
            message = (
                f"{who}: `retry_config` is assigned after the Workflow is built ({where}); "
                f"from ADK 2.16.0 (`{WORKFLOW_RETRY_FROZEN_COMMIT}`) `Workflow.retry_config` "
                "is frozen and this raises `pydantic.ValidationError: ... Field is frozen "
                f"[type=frozen_field]`"
            )
            if post_init:
                message += " at construction, so the agent module fails to load"
            message += f" (runner {runner})"
            severity = "error"
        else:
            message = (
                f"{who}: `retry_config` is assigned after construction ({where}); ADK "
                f"{adk_version} accepts it, 2.16.0 (`{WORKFLOW_RETRY_FROZEN_COMMIT}`) raises "
                "`ValidationError ... Field is frozen` there, so this breaks on upgrade"
            )
            severity = "info"
        return Finding(
            id="AGT091",
            severity=severity,
            area="agent",
            message=message,
            path=file,
            locator=f"line {line}",
            fix=WORKFLOW_RETRY_FIX,
            source=_SRC_WORKFLOW_RETRY,
        )

    findings: list[Finding] = []
    seen: set[tuple[str, int]] = set()
    for file, tree in trees.items():
        # Inside a frozen Workflow subclass: `self.retry_config = ...`.
        inside: set[int] = set()
        for cls in ast.walk(tree):
            if not isinstance(cls, ast.ClassDef) or subclasses.get(cls.name) is not cls:
                continue
            for method in cls.body:
                if not isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                self_name = method.args.args[0].arg if method.args.args else "self"
                for stmt, receiver in _retry_config_writes(method):
                    inside.add(id(stmt))
                    if not (isinstance(receiver, ast.Name) and receiver.id == self_name):
                        continue
                    key = (file, stmt.lineno)
                    if key in seen:
                        continue
                    seen.add(key)
                    post_init = method.name == "model_post_init"
                    findings.append(
                        finding(
                            file,
                            stmt.lineno,
                            f"class {cls.name}({', '.join(_unparse(b) or '?' for b in cls.bases)})",
                            f"`{self_name}.retry_config` in `{cls.name}.{method.name}`",
                            post_init=post_init,
                        )
                    )
        # A name bound to `Workflow(...)` / `Sub(...)`.
        for stmt, receiver in _retry_config_writes(tree):
            if id(stmt) in inside or not isinstance(receiver, ast.Name):
                continue
            bound = receiver_of(file, receiver.id)
            if bound is None:
                continue
            key = (file, stmt.lineno)
            if key in seen:
                continue
            seen.add(key)
            call, label = bound
            who = f"{call} {label!r}" if label else f"{call}({receiver.id})"
            form = (
                f'`setattr({receiver.id}, "retry_config", ...)`'
                if isinstance(stmt, ast.Call)
                else f"`{receiver.id}.retry_config = ...`"
            )
            findings.append(
                finding(file, stmt.lineno, who, f"{form} at line {stmt.lineno}", post_init=False)
            )
    return sorted(findings, key=lambda f: (f.path or "", int((f.locator or "line 0").split()[-1])))


# -- shared by AGT092-AGT094: names, classes and callbacks across files ----------------

#: The bugs AGT092-AGT095 and AGT097 describe are live through 2.16.1 and fixed in
#: 2.17.0 (2026-12-17, tag `afe0a2529`; every fixing sha checked with `git
#: merge-base --is-ancestor`). An unprobed runner is the 2.17 target (the pin
#: installs 2.17.1) and counts as fixed, as do `main` and any unparsable version.
LIVE_2_16_BUGS_FIXED_SINCE = "2.17.0"


class _Project:
    """Parsed files plus the lookups AGT092-AGT094 share.

    A name is followed only when its meaning is unambiguous: bound once in the
    innermost function around it that binds it, else once at module level, else
    imported and bound once at module level elsewhere in the project.
    """

    def __init__(self, trees: dict[str, ast.Module]):
        self.trees = trees
        self.imports: dict[str, dict[str, tuple[str, str]]] = {}
        self.classes: dict[str, list[tuple[str, ast.ClassDef]]] = {}
        self.functions: dict[str, list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]] = {}
        self.bindings: dict[str, list[tuple[str, ast.expr]]] = {}
        #: Functions per file, for the scope of a name.
        self.scopes: dict[str, list[ast.FunctionDef | ast.AsyncFunctionDef]] = {}
        for file, tree in trees.items():
            imported = self.imports.setdefault(file, {})
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    module = "." * node.level + (node.module or "")
                    for alias in node.names:
                        imported[alias.asname or alias.name] = (module, alias.name)
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        local = alias.asname or alias.name.split(".")[0]
                        imported[local] = (alias.name, "")
                elif isinstance(node, ast.ClassDef):
                    self.classes.setdefault(node.name, []).append((file, node))
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    self.functions.setdefault(node.name, []).append((file, node))
                    self.scopes.setdefault(file, []).append(node)
                elif isinstance(node, ast.Assign):
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            self.bindings.setdefault(target.id, []).append((file, node.value))
                elif (
                    isinstance(node, ast.AnnAssign)
                    and node.value is not None
                    and isinstance(node.target, ast.Name)
                ):
                    self.bindings.setdefault(node.target.id, []).append((file, node.value))

    def enclosing(self, file: str, node: ast.AST) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
        """The functions around a node, innermost first (not the node itself)."""
        line = getattr(node, "lineno", 0)
        around = [
            scope
            for scope in self.scopes.get(file, [])
            if scope is not node and scope.lineno <= line <= (scope.end_lineno or scope.lineno)
        ]
        return sorted(around, key=lambda scope: scope.lineno, reverse=True)

    def _one(self, index: dict[str, list[tuple[str, Any]]], file: str, name: ast.Name) -> Any:
        """The one binding (or function) `name` refers to at its place, or None."""

        def only(items: list[tuple[str, Any]]) -> Any:
            return items[0] if len(items) == 1 else None

        def scope_of(item: tuple[str, Any]) -> Any:
            return next(iter(self.enclosing(*item)), None)

        here = [item for item in index.get(name.id, []) if item[0] == file]
        scoped = [(scope_of(item), item) for item in here]
        for function in self.enclosing(file, name):
            local = [item for scope, item in scoped if scope is function]
            if local:
                return only(local)
            args = function.args
            if name.id in {a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)}:
                return None  # a parameter: the caller decides
        at_module = [item for scope, item in scoped if scope is None]
        if at_module:
            return only(at_module)
        _, original = self.imports.get(file, {}).get(name.id, ("", ""))
        elsewhere = [item for item in index.get(original, []) if item[0] != file]
        return only([item for item in elsewhere if scope_of(item) is None]) if original else None

    def symbol(self, file: str, node: ast.AST | None) -> tuple[str, str, Any]:
        """What a class or function reference is: `("adk", name, None)`,
        `("project", name, (file, ClassDef))` or `("unknown", name, None)`."""
        name = _name_of(node) or ""
        if not isinstance(node, (ast.Name, ast.Attribute)):
            return "unknown", name, None
        imported = self.imports.get(file, {})
        module, original = imported.get(_dotted(node).split(".")[0], ("", ""))
        if module.startswith("google.adk"):
            return "adk", (original or name) if isinstance(node, ast.Name) else name, None
        lookup = original or name if isinstance(node, ast.Name) else name
        found = self.classes.get(lookup, [])
        here = [item for item in found if item[0] == file]
        if len(here or found) == 1:
            return "project", lookup, (here or found)[0]
        # Neither imported nor defined here (a star import): taken at its name,
        # as the older rules do. Imported from anywhere else: not ADK's.
        return ("unknown" if module or found else "adk"), name, None

    def value(self, file: str, node: ast.AST | None) -> tuple[str, ast.AST | None]:
        """Follow `NAME` to the expression bound to it, with the file it is in."""
        seen: set[int] = set()
        while isinstance(node, ast.Name) and id(node) not in seen:
            seen.add(id(node))
            bound = self._one(self.bindings, file, node)
            if bound is None:
                break
            file, node = bound
        return file, node

    def function(self, file: str, node: ast.AST | None) -> Any:
        """The project function a call's `func` names, as (file, def), or None."""
        return self._one(self.functions, file, node) if isinstance(node, ast.Name) else None

    def derives(
        self, file: str, node: ast.AST, roots: Iterable[str], _seen: frozenset = frozenset()
    ):
        """The project classes between a reference and an ADK class in `roots`:
        `[]` for the ADK class itself, None when it does not derive from one."""
        kind, name, found = self.symbol(file, node)
        if kind == "adk":
            return [] if name in roots else None
        if found is None or id(found[1]) in _seen:
            return None
        for base in found[1].bases:
            chain = self.derives(found[0], base, roots, _seen | {id(found[1])})
            if chain is not None:
                return [found, *chain]
        return None


def _none_constant(node: ast.AST | None) -> bool:
    return node is None or (isinstance(node, ast.Constant) and node.value is None)


def _call_label(call: ast.Call, fallback: str) -> str:
    name = _kwarg(call, "name") or _kwarg(call, "app_name")
    literal = _literal(name)
    return f"{fallback} {literal!r}" if isinstance(literal, str) else f"{fallback}(...)"


# -- AGT092: a plugin that ends the callback chain (through 2.16.1) --------------------

PLUGIN_CHAIN_COMMIT = "372c89a1a"
MULTIMODAL_PLUGIN = "MultimodalToolResultsPlugin"
SAVE_FILES_PLUGIN = "SaveFilesAsArtifactsPlugin"
_SRC_PLUGIN_CHAIN = (
    "adk-python v2.16.0, v2.16.1: plugins/multimodal_tool_results_plugin.py, "
    "plugins/save_files_as_artifacts_plugin.py, plugins/plugin_manager.py (_run_callbacks); "
    "fixed by 372c89a1a (2.17.0)"
)
#: ADK plugins that define the two affected callbacks, with the first release
#: that does (read from 2.9.2 to 2.16.1 and main edf3caa80).
ADK_PLUGIN_CALLBACKS: dict[str, dict[str, str]] = {
    "after_tool_callback": {
        "BigQueryAgentAnalyticsPlugin": "2.9",
        "DebugLoggingPlugin": "2.9",
        "LoggingPlugin": "2.9",
        "ModelArmorPlugin": "2.12",
        MULTIMODAL_PLUGIN: "2.9",
        "ReflectAndRetryToolPlugin": "2.9",
    },
    "on_user_message_callback": {
        "BigQueryAgentAnalyticsPlugin": "2.9",
        "DebugLoggingPlugin": "2.9",
        "LoggingPlugin": "2.9",
        SAVE_FILES_PLUGIN: "2.9",
    },
}
#: The other ADK plugins: known to define neither.
ADK_PLUGINS_WITHOUT = frozenset(
    {
        "BasePlugin",
        "AutoTracingPlugin",
        "ContextFilterPlugin",
        "EnsureRetryOptionsPlugin",
        "EnvironmentSimulationPlugin",
        "GlobalInstructionPlugin",
        "GroundingPlugin",
        "ReflectAndRetryModelPlugin",
        "ToolCallIntegrityPlugin",
    }
)
ADK_PLUGINS = ADK_PLUGINS_WITHOUT.union(*ADK_PLUGIN_CALLBACKS.values())
MULTIMODAL_ORDER_FIX = f"list `{MULTIMODAL_PLUGIN}` last in `plugins=[...]`"
MULTIMODAL_AGENT_FIX = (
    "the agent's own `after_tool_callback` stays skipped wherever the plugin is listed: move "
    f"that logic into a plugin listed before `{MULTIMODAL_PLUGIN}`, or list a subclass whose "
    "`after_tool_callback` awaits `super()` and returns None when it got back the same `result` "
    "object"
)
SAVE_FILES_FIX = (
    f"list `{SAVE_FILES_PLUGIN}` last in `plugins=[...]`, or pass `artifact_service=` to the "
    "`Runner` (without one the plugin saves nothing either)"
)
PLUGIN_LIST_CALLS = ("App", "Runner", "InMemoryRunner")


def _callback_owner(
    project: _Project,
    file: str,
    node: ast.AST | None,
    callback: str,
    adk_version: str | None,
    _seen: frozenset = frozenset(),
) -> str | None:
    """The class whose `callback` a plugin class runs: an ADK plugin's name,
    `project:<class>`, "" when it keeps BasePlugin's no-op, None when unreadable."""
    kind, name, found = project.symbol(file, node)
    if kind == "adk":
        since = ADK_PLUGIN_CALLBACKS[callback].get(name)
        if since is not None:
            return name if runner_at_least(adk_version, since, unprobed=True) else ""
        return "" if name in ADK_PLUGINS else None
    if found is None or id(found[1]) in _seen:
        return None
    class_file, cls = found
    for item in cls.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names = {item.name}
        elif isinstance(item, ast.Assign):
            names = {t.id for t in item.targets if isinstance(t, ast.Name)}
        else:
            continue
        if callback in names:
            return f"project:{name}"
    unreadable = False
    for base in cls.bases:
        owner = _callback_owner(project, class_file, base, callback, adk_version, _seen | {id(cls)})
        if owner:
            return owner
        unreadable = unreadable or owner is None
    return None if unreadable else ""


def _agent_after_tool_callbacks(project: _Project) -> list[str]:
    """`claims_agent (agent.py line 12)` for every LLM agent with its own
    `after_tool_callback=` (not None or an empty list)."""
    found: list[str] = []
    for file, tree in project.trees.items():
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call) or _name_of(call.func) not in LLM_AGENT_CALLS:
                continue
            _, value = project.value(file, _kwarg(call, "after_tool_callback"))
            if _none_constant(value) or (
                isinstance(value, (ast.List, ast.Tuple)) and not value.elts
            ):
                continue
            name = _literal(_kwarg(call, "name"))
            who = repr(name) if isinstance(name, str) else "an agent"
            found.append(f"{who} ({Path(file).name} line {call.lineno})")
    return found


def plugin_order_findings(facts: ModuleFacts, *, adk_version: str | None = None) -> list[Finding]:
    """AGT092: a bundled plugin that ends the callback chain with its own input.

    Through 2.16.1 `MultimodalToolResultsPlugin.after_tool_callback` returns the
    tool result itself when there is no `Part` to convert (every ordinary tool
    result), and `SaveFilesAsArtifactsPlugin.on_user_message_callback` returns
    the user message when the runner has no artifact service. `PluginManager`
    stops at the first value that is not None, so the plugins listed after it
    lose that callback, and for tool results so does the agent. `372c89a1a`
    (2.17.0) returns None on both paths.

    Read from a literal `plugins=[...]` of App, Runner or InMemoryRunner (names
    followed). Warn: a later plugin defines `after_tool_callback`, or an agent
    in the project sets its own. Info: the only later plugins are classes that
    cannot be read; `SaveFilesAsArtifactsPlugin` before a plugin that defines
    `on_user_message_callback`, unless an artifact service is certain. Nothing
    from 2.17.0, on an unparsable version (`main`), unprobed (the 2.17 target),
    or when every later plugin is known to leave the callback alone.
    """
    if runner_at_least(adk_version, LIVE_2_16_BUGS_FIXED_SINCE, unprobed=True):
        return []
    if not any(name.startswith("google.adk") for name in facts.imports):
        return []
    project = _Project(_parse_files(facts.files))
    runner = adk_version or "not probed, so written for the 2.17 target"

    sites: list[tuple[str, ast.Call, str]] = []
    runners: list[tuple[str, ast.Call, str]] = []
    for file, tree in project.trees.items():
        for call in ast.walk(tree):
            name = _name_of(call.func) if isinstance(call, ast.Call) else None
            if name in PLUGIN_LIST_CALLS:
                sites.append((file, call, name))
                if name != "App":
                    runners.append((file, call, name))

    def has_artifacts(file: str, call: ast.Call, name: str) -> bool:
        """This runner certainly has an artifact service."""
        if name == "InMemoryRunner":
            return True
        return not _none_constant(project.value(file, _kwarg(call, "artifact_service"))[1])

    agent_callbacks = _agent_after_tool_callbacks(project)
    findings: list[Finding] = []
    seen: set[int] = set()
    for file, call, name in sites:
        list_file, plugins = project.value(file, _kwarg(call, "plugins"))
        if not isinstance(plugins, (ast.List, ast.Tuple)) or id(plugins) in seen:
            continue
        seen.add(id(plugins))
        entries: list[tuple[ast.expr, str, str, ast.AST | None]] = []
        for element in plugins.elts:
            value_file, value = project.value(list_file, element)
            func = value.func if isinstance(value, ast.Call) else None
            label = _name_of(func) if func is not None else _unparse(element)
            entries.append((element, label or "?", value_file, func))
        who = _call_label(call, name)

        def later(
            index: int, callback: str, entries: list = entries
        ) -> tuple[list[str], list[str]]:
            """The plugins after `index` that define `callback`, and the unreadable ones."""
            defined, unreadable = [], []
            for _, label, value_file, func in entries[index + 1 :]:
                owner = _callback_owner(project, value_file, func, callback, adk_version)
                if owner:
                    defined.append(f"`{label}`")
                elif owner is None:
                    unreadable.append(f"`{label}`")
            return defined, unreadable

        def add(
            severity: str, element: ast.expr, message: str, fix: str, path: str = list_file
        ) -> None:
            findings.append(
                Finding(
                    id="AGT092",
                    severity=severity,
                    area="agent",
                    message=f"{message}; `{PLUGIN_CHAIN_COMMIT}` (ADK 2.17.0) fixes it "
                    f"(runner {runner})",
                    path=path,
                    locator=f"line {element.lineno}",
                    fix=fix,
                    source=_SRC_PLUGIN_CHAIN,
                )
            )

        done: set[str] = set()
        for index, (element, label, value_file, func) in enumerate(entries):
            if (
                MULTIMODAL_PLUGIN not in done
                and func is not None
                and _callback_owner(project, value_file, func, "after_tool_callback", adk_version)
                == MULTIMODAL_PLUGIN
            ):
                done.add(MULTIMODAL_PLUGIN)
                defined, unreadable = later(index, "after_tool_callback")
                if not (defined or unreadable or agent_callbacks):
                    continue
                skipped = []
                if defined:
                    skipped.append(f"`after_tool_callback` of {', '.join(defined)} (listed later)")
                if agent_callbacks:
                    skipped.append(
                        f"the agent's own `after_tool_callback` ({', '.join(agent_callbacks)})"
                    )
                if unreadable:
                    skipped.append(
                        f"`after_tool_callback` of {', '.join(unreadable)} if it defines one "
                        "(listed later, class not readable here)"
                    )
                fixes = [MULTIMODAL_ORDER_FIX] if defined or unreadable else []
                if agent_callbacks:
                    fixes.append(MULTIMODAL_AGENT_FIX)
                add(
                    "warn" if defined or agent_callbacks else "info",
                    element,
                    f"{who}: through ADK 2.16.1 `{label}` returns every ordinary tool result (no "
                    "`Part` in it) instead of None, and the first value that is not None ends the "
                    f"plugin chain. Skipped without an error: {'; '.join(skipped)}",
                    "; ".join(fixes),
                )
            if (
                SAVE_FILES_PLUGIN not in done
                and func is not None
                and _callback_owner(
                    project, value_file, func, "on_user_message_callback", adk_version
                )
                == SAVE_FILES_PLUGIN
            ):
                done.add(SAVE_FILES_PLUGIN)
                defined, _ = later(index, "on_user_message_callback")
                used_by = runners if name == "App" else [(file, call, name)]
                if not defined or (used_by and all(has_artifacts(*item) for item in used_by)):
                    continue
                add(
                    "info",
                    element,
                    f"{who}: if the `Runner` has no artifact service, `{label}` returns the user "
                    "message instead of None through ADK 2.16.1, which ends the plugin chain and "
                    f"skips `on_user_message_callback` of {', '.join(defined)} (listed later). "
                    "`InMemoryRunner`, `adk run`, `adk web` and `adk eval` always have one; a "
                    "`Runner(...)` of your own has one only with `artifact_service=`",
                    SAVE_FILES_FIX,
                )
    return findings


# -- AGT093: `Workflow(graph=...)` is taken as given (through 2.16.1) ------------------

WORKFLOW_GRAPH_COMMIT = "2fbd38dfb"
_SRC_WORKFLOW_GRAPH = (
    "adk-python v2.16.0, v2.16.1: workflow/_workflow.py (model_post_init, model_copy, _finalize), "
    "workflow/_graph.py (validate_graph); changed by 2fbd38dfb (2.17.0)"
)
WORKFLOW_GRAPH_FIX = (
    "pass `edges=[...]` instead: it is validated and its terminal nodes are computed on every "
    "version. To keep the graph object, call `graph.validate_graph()` and then pass "
    "`graph=graph`. Branches that each end in a node with output need a `JoinNode`"
)


def _graph_is_validated(project: _Project, file: str, node: ast.AST) -> bool:
    """`validate_graph()` is called on it, or it is another workflow's `.graph`."""

    def validates(tree: ast.AST, names: set[str] | None = None) -> bool:
        return any(
            isinstance(sub, ast.Call)
            and isinstance(sub.func, ast.Attribute)
            and sub.func.attr == "validate_graph"
            and (names is None or _name_of(sub.func.value) in names)
            for sub in ast.walk(tree)
        )

    value_file, value = project.value(file, node)
    if isinstance(node, ast.Name) and value is not None:
        # Where the graph is built: its function, or the whole module.
        scope = next(iter(project.enclosing(value_file, value)), project.trees[value_file])
        original = project.imports.get(file, {}).get(node.id, ("", ""))[1]
        if validates(scope, {node.id, original}):
            return True
    if isinstance(value, ast.Attribute) and value.attr == "graph":
        return True
    if isinstance(value, ast.Call):
        built = project.function(value_file, value.func)
        return built is not None and validates(built[1])
    return False


def workflow_graph_findings(facts: ModuleFacts, *, adk_version: str | None = None) -> list[Finding]:
    """AGT093: a graph handed to a `Workflow` directly.

    Through 2.16.1 `Workflow(graph=g)` and `model_copy(update={"graph": g})`
    skip `validate_graph()`, which is also what computes the terminal nodes. The
    workflow runs, but as a node of another workflow (or through
    `ctx.run_node`) it hands on None instead of its output. `2fbd38dfb`
    (2.17.0) validates the graph there, so an invalid one raises at
    construction and several terminal nodes with output fail at run time.

    Warn when the workflow is seen nested, through 2.16.1; info otherwise, and
    on 2.17.0+, `main` or unprobed (about the validation). Never: `edges=`,
    `graph=None`, a graph on which the project calls `validate_graph()`, or
    another workflow's `.graph`.
    """
    if not any(name.startswith("google.adk") for name in facts.imports):
        return []
    project = _Project(_parse_files(facts.files))
    fixed = runner_at_least(adk_version, LIVE_2_16_BUGS_FIXED_SINCE, unprobed=True)
    runner = adk_version or "not probed, so written for the 2.17 target"

    def workflow_call(file: str, node: ast.AST | None) -> ast.Call | None:
        """`Workflow(...)` or a project subclass that does not validate itself."""
        if not isinstance(node, ast.Call):
            return None
        chain = project.derives(file, node.func, ("Workflow",))
        if chain is None:
            return None
        for _, cls in chain:
            if any(
                isinstance(sub, ast.Attribute) and sub.attr == "validate_graph"
                for sub in ast.walk(cls)
            ):
                return None
        return node

    def copy_source(file: str, node: ast.AST | None, depth: int = 0) -> ast.Call | None:
        """The `Workflow(...)` behind `wf`, `Workflow(...)` or `wf.model_copy(...)`."""
        file, node = project.value(file, node)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "model_copy"
            and depth < 5
        ):
            return copy_source(file, node.func.value, depth + 1)
        return workflow_call(file, node)

    def update_value(file: str, call: ast.Call, key: str) -> tuple[str, ast.AST | None]:
        """The value `model_copy(update={key: ...})` or `update=dict(key=...)` sets."""
        file, update = project.value(file, _kwarg(call, "update"))
        if isinstance(update, ast.Dict):
            for item, value in zip(update.keys, update.values, strict=True):
                if isinstance(item, ast.Constant) and item.value == key:
                    return file, value
        elif isinstance(update, ast.Call) and _name_of(update.func) == "dict":
            return file, _kwarg(update, key)
        return file, None

    # id(call) -> (file, call, label, how); and every expression that holds nodes.
    sites: dict[int, tuple[str, ast.Call, str, str]] = {}
    holders: list[tuple[str, ast.AST, str]] = []
    for file, tree in project.trees.items():
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call):
                continue
            how, graph_file, graph = "", file, None
            label = ""
            if workflow_call(file, call) is not None:
                label = _call_label(call, _name_of(call.func) or "Workflow")
                graph, how = _kwarg(call, "graph"), "`graph=`"
                holders.extend((file, kw.value, label) for kw in call.keywords if kw.arg == "edges")
            elif isinstance(call.func, ast.Attribute) and call.func.attr == "model_copy":
                source = copy_source(file, call.func.value)
                if source is None:
                    continue
                label = _call_label(source, _name_of(source.func) or "Workflow")
                graph_file, graph = update_value(file, call, "graph")
                how = '`model_copy(update={"graph": ...})`'
            elif (
                isinstance(call.func, ast.Attribute) and call.func.attr == "run_node" and call.args
            ):
                holders.append((file, call.args[0], "`run_node(...)`"))
                continue
            if graph is None:
                continue
            holders.append((graph_file, graph, label))
            if _none_constant(project.value(graph_file, graph)[1]):
                continue
            if not _graph_is_validated(project, graph_file, graph):
                sites[id(call)] = (file, call, label, how)
    if not sites:
        return []

    nested: dict[int, str] = {}

    def reach(file: str, expr: ast.AST, holder: str, seen: set[int]) -> None:
        """Mark the sites an `edges=` / `graph=` / `run_node` expression contains."""
        for node in ast.walk(expr):
            if id(node) in sites:
                nested.setdefault(id(node), holder)
            elif isinstance(node, ast.Call):
                built = project.function(file, node.func)
                if built is None or id(built[1]) in seen:
                    continue
                seen.add(id(built[1]))
                for sub in ast.walk(built[1]):
                    if isinstance(sub, ast.Return) and sub.value is not None:
                        reach(built[0], sub.value, holder, seen)
            elif isinstance(node, ast.Name):
                value_file, value = project.value(file, node)
                if value is None or isinstance(value, ast.Name) or id(value) in seen:
                    continue
                seen.add(id(value))
                if id(value) in sites:
                    nested.setdefault(id(value), holder)
                elif workflow_call(value_file, value) is None:
                    reach(value_file, value, holder, seen)

    for file, expr, holder in holders:
        reach(file, expr, holder, set())

    findings: list[Finding] = []
    for key, (file, call, label, how) in sites.items():
        holder = nested.get(key)
        if fixed:
            severity = "info"
            message = (
                f"{label}: {how} is validated like `edges=` from `{WORKFLOW_GRAPH_COMMIT}` (ADK "
                "2.17.0): an unreachable node or an unconditional cycle raises when the "
                "workflow is built, and more than one terminal node with output fails at run time "
                "(`multiple terminal nodes produced output`). Through 2.16.1 neither was checked"
            )
        elif holder:
            severity = "warn"
            message = (
                f"{label}: {how} is taken as given through ADK 2.16.1: never validated, and its "
                f"terminal nodes are not computed, so nested in {holder} this workflow hands on "
                "None instead of its output: the next node works on None, or fails its input "
                "validation when it is typed; "
                f"`{WORKFLOW_GRAPH_COMMIT}` (ADK 2.17.0) validates it"
            )
        else:
            severity = "info"
            message = (
                f"{label}: {how} is taken as given through ADK 2.16.1: never validated, and its "
                "terminal nodes are not computed. On its own it runs; nested in another workflow "
                f"it would hand on None. `{WORKFLOW_GRAPH_COMMIT}` (ADK 2.17.0) validates "
                "it, so an invalid graph then raises when the workflow is built, and more than "
                "one terminal node with output fails at run time"
            )
        findings.append(
            Finding(
                id="AGT093",
                severity=severity,
                area="agent",
                message=f"{message} (runner {runner})",
                path=file,
                locator=f"line {call.lineno}",
                fix=WORKFLOW_GRAPH_FIX,
                source=_SRC_WORKFLOW_GRAPH,
            )
        )
    return findings


# -- AGT094: a results manager without `multi_run_case_summaries` (2.15.0-2.16.1) ------

RESULTS_MANAGER_COMMIT = "0d3e18583"
RESULTS_MANAGER_SINCE = "2.15.0"
RESULTS_MANAGERS = (
    "EvalSetResultsManager",
    "LocalEvalSetResultsManager",
    "GcsEvalSetResultsManager",
)
_SRC_RESULTS_MANAGER = (
    "adk-python v2.15.0-v2.16.1: evaluation/local_eval_service.py (evaluate), "
    "evaluation/eval_set_results_manager.py; fixed by 0d3e18583 (2.17.0)"
)
RESULTS_MANAGER_FIX = (
    "add `multi_run_case_summaries=None` to `save_eval_set_result` (or accept `**kwargs`) and "
    "store it; in a subclass of the local or GCS manager hand it to `super()` when it is not "
    "None. Either signature also works on older releases"
)


def eval_results_manager_findings(
    files: Iterable[str], *, adk_version: str | None = None
) -> list[Finding]:
    """AGT094: `save_eval_set_result` overridden with the three-argument signature.

    From 2.15.0 `LocalEvalService.evaluate` passes `multi_run_case_summaries=`
    whenever a case ran more than once (`AgentEvaluator` runs each twice by
    default) or a `multi_run_config` is set, so such an override raises
    TypeError after every run was paid for, and nothing is saved. `0d3e18583`
    (2.17.0) leaves the keyword out for it.

    `files` is the whole project (:func:`adk_skills.layout.project_python_files`),
    not the agent directory: these classes live in tests or eval helpers. Error
    on 2.15.0-2.16.1, info on 2.17.0+, `main` or unprobed (the summaries are
    dropped), nothing before 2.15.0.
    """
    if not runner_at_least(adk_version, RESULTS_MANAGER_SINCE, unprobed=True):
        return []
    # Parsing a whole project is only worth it when the method is there at all.
    files = list(files)
    for file in files:
        try:
            if "save_eval_set_result" in Path(file).read_text(encoding="utf-8"):
                break
        except (OSError, UnicodeDecodeError):
            continue
    else:
        return []
    project = _Project(_parse_files(files))
    fixed = runner_at_least(adk_version, LIVE_2_16_BUGS_FIXED_SINCE, unprobed=True)
    runner = adk_version or "not probed, so written for the 2.17 target"

    findings: list[Finding] = []
    for file, tree in project.trees.items():
        for cls in ast.walk(tree):
            if not isinstance(cls, ast.ClassDef):
                continue
            method = next(
                (
                    item
                    for item in cls.body
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and item.name == "save_eval_set_result"
                ),
                None,
            )
            if method is None or any(
                _name_of(decorator) == "abstractmethod" for decorator in method.decorator_list
            ):
                continue
            accepted = {arg.arg for arg in (*method.args.args, *method.args.kwonlyargs)}
            if method.args.kwarg is not None or "multi_run_case_summaries" in accepted:
                continue
            if all(project.derives(file, base, RESULTS_MANAGERS) is None for base in cls.bases):
                continue
            bases = ", ".join(_unparse(base) or "?" for base in cls.bases)
            who = f"class {cls.name}({bases}): `save_eval_set_result` takes neither "
            who += "`multi_run_case_summaries` nor `**kwargs`"
            if fixed:
                severity = "info"
                message = (
                    f"{who}; from `{RESULTS_MANAGER_COMMIT}` (ADK 2.17.0) it is called "
                    "without them, so the results are saved and the per-case summaries of a "
                    "multi-run eval are dropped. ADK 2.15.0-2.16.1 raise TypeError there"
                )
            else:
                severity = "error"
                message = (
                    f"{who}; ADK 2.15.0-2.16.1 pass that keyword whenever a case ran more than "
                    "once (`AgentEvaluator` defaults to `num_runs=2`) or a `multi_run_config` is "
                    "set, so the eval ends in `TypeError: ... got an unexpected keyword argument "
                    "'multi_run_case_summaries'` after every run was paid for, with nothing saved; "
                    f"`{RESULTS_MANAGER_COMMIT}` (ADK 2.17.0) fixes it"
                )
            findings.append(
                Finding(
                    id="AGT094",
                    severity=severity,
                    area="agent",
                    message=f"{message} (runner {runner})",
                    path=file,
                    locator=f"line {method.lineno}",
                    fix=RESULTS_MANAGER_FIX,
                    source=_SRC_RESULTS_MANAGER,
                )
            )
    return findings


# -- shared by AGT095-AGT098 ----------------------------------------------------------------


def _imports_adk(project: _Project, file: str) -> bool:
    return any(
        module.startswith("google.adk") for module, _ in project.imports.get(file, {}).values()
    )


def _is_adk_ref(project: _Project, file: str, node: ast.AST | None, names: Iterable[str]) -> bool:
    """`node` names one of ADK's `names` (imported from `google.adk`, or a
    star import), not a project function or class of the same name."""
    kind, name, _ = project.symbol(file, node)
    if kind != "adk" or name not in set(names):
        return False
    if isinstance(node, ast.Name) and node.id not in project.imports.get(file, {}):
        # Not imported here: only a star import could bring it in.
        return node.id not in project.functions and _imports_adk(project, file)
    return True


def _own_nodes(root: ast.AST) -> Iterable[ast.AST]:
    """The nodes under `root`, without descending into nested functions,
    lambdas or classes."""
    stack = list(ast.iter_child_nodes(root))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            stack.extend(ast.iter_child_nodes(node))


# -- AGT095: `auth_config` dropped by `node()` / `build_node()` (through 2.16.1) ----------

NODE_AUTH_COMMIT = "137176d22"
NODE_BUILDERS = ("node", "build_node")
_SRC_NODE_AUTH = (
    "adk-python v2.16.1: workflow/_node.py (node), workflow/utils/_workflow_graph_utils.py "
    "(build_node: auth_config reaches only a FunctionNode it builds from a plain callable); "
    "changed by 137176d22 (2.17.0)"
)
#: ADK tool classes a node can wrap, for project subclasses (ADK's own are any
#: `...Tool` class but `NodeTool`, which unwraps to the node inside).
ADK_TOOL_BASES = (
    "BaseTool",
    "FunctionTool",
    "LongRunningFunctionTool",
    "AgentTool",
    "McpTool",
    "RestApiTool",
)
NODE_AUTH_FIX = (
    "give the function its credentials where it becomes a node: "
    "`@node(auth_config=..., rerun_on_resume=True)` on the function, "
    "`FunctionNode(func=..., auth_config=..., rerun_on_resume=True)`, or "
    "`node(<plain function>, auth_config=..., rerun_on_resume=True)`. An agent or a tool "
    "cannot take one: move the call that needs credentials into a function node, or give "
    "the tool its own auth (`auth_scheme` / `auth_credential`)"
)
_NODE_AUTH_ERRORS = {
    "node": "auth_config is only supported on FunctionNode, got {cls}.",
    "tool": "auth_config is only supported for FunctionNode or callable functions, got {cls}.",
    "function_node": "FunctionNode with auth_config requires rerun_on_resume=True. ...",
}
#: `_rerun_setting` when a call leaves `rerun_on_resume` alone.
_UNSET = "unset"


def _rerun_setting(project: _Project, file: str, call: ast.Call | None) -> Any:
    """What a `node(...)` / `@node(...)` / `FunctionNode(...)` call sets
    `rerun_on_resume` to: True or False, None when unreadable, `_UNSET` when the
    call leaves it alone. A truthy `require_confirmation` turns it on."""
    if call is None:
        return _UNSET
    if any(kw.arg is None for kw in call.keywords):
        return None
    value = _kwarg(call, "rerun_on_resume")
    if value is not None and not _none_constant(value):
        literal = _literal(value)
        return literal if isinstance(literal, bool) else None
    confirm = _kwarg(call, "require_confirmation")
    if confirm is None or _none_constant(confirm) or _literal(confirm) is False:
        return _UNSET
    if _literal(confirm) is True or isinstance(confirm, ast.Lambda):
        return True
    if isinstance(confirm, ast.Name) and project.function(file, confirm) is not None:
        return True
    return None


def _effective(setting: Any, default: Any) -> Any:
    return default if setting == _UNSET else setting


def _own_auth(call: ast.Call | None) -> bool:
    """The call already sets an `auth_config` of its own (or might, via `**`)."""
    if call is None:
        return False
    if any(kw.arg is None for kw in call.keywords):
        return True
    return not _none_constant(_kwarg(call, "auth_config"))


def _node_target(
    project: _Project, file: str, expr: ast.AST | None, depth: int = 0
) -> tuple[str, str, Any, str] | None:
    """What `node(X, ...)` wraps, when it is certain and has no `auth_config` of
    its own: (kind, label, `rerun_on_resume` as True/False/None, class name).
    Kind is "function_node", "node" (an LlmAgent, or a tool already made a node)
    or "tool". None for a plain function (which `build_node` wraps together with
    the config) or anything unresolved."""
    if expr is None or depth > 4:
        return None
    if isinstance(expr, ast.Name):
        found = project.function(file, expr)
        if found is not None:
            function_file, function = found
            for decorator in function.decorator_list:
                call = decorator if isinstance(decorator, ast.Call) else None
                ref = call.func if call is not None else decorator
                if _is_adk_ref(project, function_file, ref, ("node",)):
                    if call is not None and (call.args or _own_auth(call)):
                        return None
                    rerun = _effective(_rerun_setting(project, function_file, call), False)
                    label = f"the `@node` function `{function.name}`"
                    return "function_node", label, rerun, "FunctionNode"
            return None
    value_file, value = project.value(file, expr)
    if not isinstance(value, ast.Call):
        return None
    func = value.func
    label = f"`{_unparse(expr) or '?'}`"
    if _is_adk_ref(project, value_file, func, NODE_BUILDERS):
        inner = value.args[0] if value.args else _kwarg(value, "node_like")
        if inner is None or _own_auth(value):
            return None
        setting = _rerun_setting(project, value_file, value)
        target = _node_target(project, value_file, inner, depth + 1)
        if target is None:
            inner_file, inner_value = project.value(value_file, inner)
            plain = (
                isinstance(inner_value, ast.Name)
                and project.function(inner_file, inner_value) is not None
            )
            if not plain:
                return None
            return "function_node", f"{label} (a FunctionNode)", _effective(setting, False), ""
        kind, _, rerun, cls = target
        if kind == "tool":
            return "node", f"{label} (a tool node)", None, "_ToolNode"
        return kind, label, _effective(setting, rerun), cls
    if _own_auth(value):
        return None
    if project.derives(value_file, func, ("FunctionNode",)) is not None:
        rerun = _effective(_rerun_setting(project, value_file, value), False)
        return "function_node", f"{label} (a FunctionNode)", rerun, ""
    kind, name, _ = project.symbol(value_file, func)
    if project.derives(value_file, func, tuple(LLM_AGENT_CALLS)) is not None:
        cls = "LlmAgent" if kind == "adk" else name
        return "node", f"{label} (an `{_name_of(func)}`)", None, cls
    adk_tool = kind == "adk" and name.endswith("Tool") and name != "NodeTool"
    if adk_tool or (kind != "adk" and project.derives(value_file, func, ADK_TOOL_BASES)):
        article = "an" if str(_name_of(func))[:1] in "AEIOU" else "a"
        return "tool", f"{label} ({article} `{_name_of(func)}`)", None, name
    return None


def node_auth_findings(facts: ModuleFacts, *, adk_version: str | None = None) -> list[Finding]:
    """AGT095: `auth_config` handed to `node()` / `build_node()` for something
    that is already a node.

    Through 2.16.1 `build_node` passes `auth_config` only to the FunctionNode it
    builds around a plain callable. Given an existing `FunctionNode`, an `@node`
    function, an `LlmAgent` or a tool, it drops it without an error, so the node
    runs without asking for credentials (measured on 2.16.1). `137176d22`
    (2.17.0) keeps it on a FunctionNode that reruns on resume and raises
    `WorkflowConfigurationError` for the rest.

    Warn through 2.16.1; error from 2.17.0, unprobed or on an unparsable
    version (`main`), except a FunctionNode whose `rerun_on_resume` is True
    (kept: silent) or unreadable (silent). Never: a plain function (the
    documented way), `@node(auth_config=...)` on a function, or a target this
    reader cannot resolve.
    """
    if not any(name.startswith("google.adk") for name in facts.imports):
        return []
    project = _Project(_parse_files(facts.files))
    fixed = runner_at_least(adk_version, LIVE_2_16_BUGS_FIXED_SINCE, unprobed=True)
    runner = adk_version or "not probed, so written for the 2.17 target"
    findings: list[Finding] = []
    for file, tree in project.trees.items():
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call):
                continue
            auth = _kwarg(call, "auth_config")
            if auth is None or _none_constant(auth):
                continue
            if not _is_adk_ref(project, file, call.func, NODE_BUILDERS):
                continue
            inner = call.args[0] if call.args else _kwarg(call, "node_like")
            target = _node_target(project, file, inner)
            if target is None:
                continue
            kind, label, rerun, cls = target
            builder = _name_of(call.func)
            who = f"`{builder}({_unparse(inner)}, auth_config=...)`"
            if kind == "function_node":
                rerun = _effective(_rerun_setting(project, file, call), rerun)
            if fixed:
                if kind == "function_node" and rerun is not False:
                    continue
                error = _NODE_AUTH_ERRORS[kind].format(cls=cls)
                severity = "error"
                message = (
                    f"{who} wraps {label}; from `{NODE_AUTH_COMMIT}` (ADK 2.17.0) building "
                    f"the workflow raises `WorkflowConfigurationError: {error}`. Through 2.16.1 "
                    "the config was dropped without an error"
                )
            else:
                severity = "warn"
                later = (
                    "keeps it only with `rerun_on_resume=True` and raises "
                    "`WorkflowConfigurationError` otherwise"
                    if kind == "function_node"
                    else "raises `WorkflowConfigurationError` for it"
                )
                message = (
                    f"{who} wraps {label}, not a plain function: through ADK 2.16.1 "
                    "`build_node` hands `auth_config` only to a plain function it wraps "
                    "itself, so here it is dropped without an error and the node runs "
                    "without asking for credentials. "
                    f"`{NODE_AUTH_COMMIT}` (ADK 2.17.0) {later}"
                )
            findings.append(
                Finding(
                    id="AGT095",
                    severity=severity,
                    area="agent",
                    message=f"{message} (runner {runner})",
                    path=file,
                    locator=f"line {call.lineno}",
                    fix=NODE_AUTH_FIX,
                    source=_SRC_NODE_AUTH,
                )
            )
    return sorted(findings, key=lambda f: (f.path or "", int((f.locator or "line 0").split()[-1])))


# -- AGT096: classifiers imported from the wrong module (every version) --------------------

LABS_CLASSIFIERS = "google.adk.labs.classifiers"
#: Classifiers that live in an integration package, never in `labs.classifiers`.
INTEGRATION_CLASSIFIERS = {
    "OpenAIDecisionsClassifier": "google.adk.integrations.openai",
    "TypesafeClassifier": "google.adk.integrations.typesafe",
}
#: The first release whose integration package has the class (read from the wheels).
INTEGRATION_CLASSIFIERS_SINCE = {
    "OpenAIDecisionsClassifier": "2.14.0",
    "TypesafeClassifier": "2.13.0",
}
_SRC_CLASSIFIER_MODULES = (
    "adk-python v2.13.0-v2.16.1 and main: labs/classifiers/__init__.py (no such export; "
    "ImportError measured on 2.13.0, 2.14.1, 2.16.1, main), integrations/openai/__init__.py, "
    "integrations/typesafe/__init__.py"
)


def classifier_import_findings(facts: ModuleFacts) -> list[Finding]:
    """AGT096: `OpenAIDecisionsClassifier` / `TypesafeClassifier` taken from
    `google.adk.labs.classifiers`, which has never exported them (ImportError,
    or AttributeError for `classifiers.X`, on 2.13.0-2.16.1 and main; earlier
    releases have no `labs.classifiers` at all). Error on every version. They
    live in `google.adk.integrations.openai` (from 2.14.0) and
    `google.adk.integrations.typesafe` (from 2.13.0)."""
    findings: list[Finding] = []
    for file, tree in _parse_files(facts.files).items():
        # Local names bound to the labs.classifiers module itself.
        modules: set[str] = set()
        hits: list[tuple[int, str, str]] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 0:
                module = node.module or ""
                for alias in node.names:
                    if module == LABS_CLASSIFIERS and alias.name in INTEGRATION_CLASSIFIERS:
                        hits.append((node.lineno, alias.name, "import"))
                    elif module == "google.adk.labs" and alias.name == "classifiers":
                        modules.add(alias.asname or alias.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == LABS_CLASSIFIERS:
                        modules.add(alias.asname or LABS_CLASSIFIERS)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and node.attr in INTEGRATION_CLASSIFIERS
                and _dotted(node.value) in modules
            ):
                hits.append((node.lineno, node.attr, "attribute"))
        for line, name, how in sorted(set(hits)):
            home = INTEGRATION_CLASSIFIERS[name]
            raised = "ImportError" if how == "import" else "AttributeError"
            findings.append(
                Finding(
                    id="AGT096",
                    severity="error",
                    area="agent",
                    message=(
                        f"`{name}` is taken from `{LABS_CLASSIFIERS}`, which does not export it "
                        f"on any ADK version: this raises `{raised}`, so the agent module does "
                        f"not load. It lives in `{home}` (from ADK "
                        f"{INTEGRATION_CLASSIFIERS_SINCE[name]})"
                    ),
                    path=file,
                    locator=f"line {line}",
                    fix=f"`from {home} import {name}`",
                    source=_SRC_CLASSIFIER_MODULES,
                )
            )
    return findings


# -- AGT097: classifier arguments that exist from 2.17.0 (dropped through 2.16.1) ----------

CLASSIFIER_NODE_COMMIT = "2b46f6625"
DECISIONS_VERTEX_COMMIT = "72988bf4b"
CLASSIFIER_NODE_MAIN_ARGS = ("questions", "route_question", "route_fn", "routes")
DECISIONS_MAIN_ARGS = ("vertexai", "project", "location", "credentials", "api_version")
#: The first releases with `google.adk.labs.classifiers` (`ClassifierNode`) and
#: with `GeminiDecisionsClassifier` (`b4ae4fb8d`), read from the installed wheels.
CLASSIFIERS_SINCE = "2.13.0"
DECISIONS_CLASSIFIER_SINCE = "2.16.0"
_SRC_CLASSIFIER_ARGS = (
    "adk-python v2.13.0-v2.16.1: labs/classifiers/_classifier_node.py, "
    "_gemini_decisions_classifier.py (unknown keyword arguments ignored, measured); "
    "2.17.0: 2b46f6625 (ClassifierNode._validate), 72988bf4b"
)
CLASSIFIER_QUESTIONS_FIX = (
    "through 2.16.1 a `ClassifierNode` asks one question: pass `question=Choice(...)` (or "
    "`Binary(...)`) and route on its labels, or chain one node per question; keep "
    "`questions=` for a runner newer than 2.16.1"
)
CLASSIFIER_EXTRA_FIX = (
    "drop the argument: with `question=` the question's own labels pick the route on every "
    "version. To route with `route_fn` / `routes` / `route_question`, use `questions={...}` "
    "instead of `question=` on a runner newer than 2.16.1"
)
DECISIONS_ARGS_FIX = (
    "through 2.16.1 `GeminiDecisionsClassifier` serves the Gemini Developer API only: drop "
    "these arguments and pass `api_key=` (or set `GOOGLE_API_KEY`); Vertex AI needs a runner "
    "newer than 2.16.1"
)


def classifier_argument_findings(
    facts: ModuleFacts, *, adk_version: str | None = None
) -> list[Finding]:
    """AGT097: `ClassifierNode` / `GeminiDecisionsClassifier` arguments that
    exist only from 2.17.0.

    Measured on 2.13.0-2.16.1: both classes ignore unknown keyword arguments.
    `ClassifierNode(questions=...)` without `question=` then fails `question
    Field required` at construction (error); `question=` together with
    `route_fn=`, `routes=`, `route_question=` or `questions=` builds a node that
    asks `question` and drops the rest (warn).
    `GeminiDecisionsClassifier(vertexai=..., project=..., ...)` drops them and
    still calls the Gemini Developer API with an API key (warn). On 2.16.1 or
    older.

    From 2.17.0, unprobed and on an unparsable version (`main`) only the combination with
    `question=` is reported: `2b46f6625` raises `ValueError` for each of those
    arguments next to `question` (error). Silent otherwise.
    """
    if not any(name.startswith("google.adk") for name in facts.imports):
        return []
    fixed = runner_at_least(adk_version, LIVE_2_16_BUGS_FIXED_SINCE, unprobed=True)
    project = _Project(_parse_files(facts.files))
    runner = adk_version or "not probed, so written for the 2.17 target"
    release = adk_version or "2.17.1"
    findings: list[Finding] = []
    for file, tree in project.trees.items():
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call):
                continue
            given = {kw.arg for kw in call.keywords if kw.arg}
            splat = any(kw.arg is None for kw in call.keywords)
            has_question = "question" in given and not _none_constant(_kwarg(call, "question"))
            node_args = [a for a in CLASSIFIER_NODE_MAIN_ARGS if a in given]
            vertex_args = [a for a in DECISIONS_MAIN_ARGS if a in given]
            if node_args and project.derives(file, call.func, ("ClassifierNode",)) is not None:
                listed = ", ".join(f"`{a}=`" for a in node_args)
                verb = "exists" if len(node_args) == 1 else "exist"
                who = f"`{_name_of(call.func)}(...)` passes {listed}"
                if fixed:
                    if not has_question:
                        continue
                    severity = "error"
                    message = (
                        f"{who} next to `question=`; from `{CLASSIFIER_NODE_COMMIT}` (ADK "
                        "2.17.0) building the node raises `ValidationError` (`Set exactly one of "
                        "question and questions.` / `... only applies to questions`): with "
                        "`question=` the question's own labels pick the route"
                    )
                    fix = CLASSIFIER_EXTRA_FIX
                elif adk_version and not runner_at_least(
                    adk_version, CLASSIFIERS_SINCE, unprobed=True
                ):
                    severity = "warn"
                    message = (
                        f"{who}, which {verb} only from ADK 2.17.0 "
                        f"(`{CLASSIFIER_NODE_COMMIT}`); ADK {release} has no `ClassifierNode` at "
                        f"all (`google.adk.labs.classifiers` first shipped in {CLASSIFIERS_SINCE}), "
                        "so the import fails first"
                    )
                    fix = CLASSIFIER_QUESTIONS_FIX
                elif has_question or splat:
                    severity = "warn"
                    message = (
                        f"{who}, which {verb} only from ADK 2.17.0 "
                        f"(`{CLASSIFIER_NODE_COMMIT}`); ADK {release} drops them without an "
                        "error, so the node asks only `question=` and routes on its labels. "
                        "2.17.0 raises for them next to `question=`"
                    )
                    fix = CLASSIFIER_EXTRA_FIX
                else:
                    severity = "error"
                    message = (
                        f"{who}, which {verb} only from ADK 2.17.0 "
                        f"(`{CLASSIFIER_NODE_COMMIT}`); ADK {release} ignores them and requires "
                        "`question=`, so building the node raises `ValidationError: ... question "
                        "Field required`"
                    )
                    fix = CLASSIFIER_QUESTIONS_FIX
            elif (
                not fixed
                and vertex_args
                and project.derives(file, call.func, ("GeminiDecisionsClassifier",)) is not None
            ):
                listed = ", ".join(f"`{a}=`" for a in vertex_args)
                severity = "warn"
                if adk_version and not runner_at_least(
                    adk_version, DECISIONS_CLASSIFIER_SINCE, unprobed=True
                ):
                    effect = (
                        "has no `GeminiDecisionsClassifier` at all (it first shipped in "
                        f"{DECISIONS_CLASSIFIER_SINCE}), so the import fails first"
                    )
                else:
                    effect = (
                        "drops them without an error and still calls the Gemini Developer API "
                        "with `api_key` or `GOOGLE_API_KEY` / `GEMINI_API_KEY` (without a key it "
                        "raises on the first call), not Vertex AI"
                    )
                message = (
                    f"`{_name_of(call.func)}(...)` passes {listed}, which "
                    f"{'exists' if len(vertex_args) == 1 else 'exist'} only from ADK 2.17.0 "
                    f"(`{DECISIONS_VERTEX_COMMIT}`); ADK {release} {effect}"
                )
                fix = DECISIONS_ARGS_FIX
            else:
                continue
            findings.append(
                Finding(
                    id="AGT097",
                    severity=severity,
                    area="agent",
                    message=f"{message} (runner {runner})",
                    path=file,
                    locator=f"line {call.lineno}",
                    fix=fix,
                    source=_SRC_CLASSIFIER_ARGS,
                )
            )
    return findings


# -- AGT098: a gate that fails open (heuristic, every version) ----------------------------

_SRC_FAIL_OPEN = (
    "adk-python: tools/function_tool.py (check_require_confirmation: a falsy result runs the "
    "tool without asking), flows/llm_flows/functions.py (a before_tool_callback that returns "
    "None lets the tool run)"
)
FAIL_OPEN_CONFIRM_FIX = (
    "return True from the handler, so a failed check asks for confirmation, or let the "
    "exception propagate, which fails the call instead of running the tool"
)
FAIL_OPEN_CALLBACK_FIX = (
    "return the blocking response from the handler too (for example "
    '`{"error": "policy check failed"}`), or re-raise, so a failed check stops the call'
)


def _falsy_return(node: ast.Return) -> bool:
    if node.value is None:
        return True
    return isinstance(node.value, ast.Constant) and node.value.value in (None, False, 0, "")


def _fail_open_handler(
    function: ast.FunctionDef | ast.AsyncFunctionDef, *, falsy: bool, needs_check: bool
) -> ast.ExceptHandler | None:
    """The first `except` handler of `function` that lets a failed check pass.

    It returns None (or, with `falsy`, False / 0 / ""), or ends with neither
    `return` nor `raise` when its `try` is the function's last statement, so
    the function returns None. With `needs_check`, only a `try` whose body
    itself returns a value (the blocking answer) counts.
    """
    for node in _own_nodes(function):
        if not isinstance(node, ast.Try) or node.finalbody:
            continue
        if needs_check and not any(
            isinstance(sub, ast.Return) and not _none_constant(sub.value)
            for stmt in node.body
            for sub in [stmt, *_own_nodes(stmt)]
        ):
            continue
        last = function.body[-1] is node
        for handler in node.handlers:
            inside = [handler, *_own_nodes(handler)]
            returns = [sub for sub in inside if isinstance(sub, ast.Return)]
            if any(isinstance(sub, ast.Raise) for sub in inside):
                continue
            if returns:
                if all(_falsy_return(r) if falsy else _none_constant(r.value) for r in returns):
                    return handler
            elif last:
                return handler
    return None


def fail_open_gate_findings(facts: ModuleFacts) -> list[Finding]:
    """AGT098 (heuristic, info): a confirmation predicate or a
    `before_tool_callback` that lets the tool run when its own check fails.

    A `require_confirmation=` callable that is a project function, whose
    `except` handler returns False / None / 0 / "" (or falls off the end of the
    function): ADK then asks for no confirmation and runs the tool. A
    `before_tool_callback` (an agent's `before_tool_callback=`, or the method of
    a `BasePlugin` subclass) whose `try` body returns a value to block the call
    and whose handler returns None (or falls off the end): the tool runs as if
    the check had passed. A handler that raises anywhere is left alone, and so
    is a callback whose `try` never returns a blocking value (logging, metrics).
    """
    if not any(name.startswith("google.adk") for name in facts.imports):
        return []
    project = _Project(_parse_files(facts.files))
    findings: list[Finding] = []
    seen: set[int] = set()

    def add(file: str, function: Any, handler: ast.ExceptHandler, message: str, fix: str):
        if id(function) in seen:
            return
        seen.add(id(function))
        findings.append(
            Finding(
                id="AGT098",
                severity="info",
                area="tool",
                message=message,
                path=file,
                locator=f"line {handler.lineno}",
                fix=fix,
                source=_SRC_FAIL_OPEN,
            )
        )

    def functions_of(file: str, expr: ast.AST | None) -> list[tuple[str, Any]]:
        value_file, value = project.value(file, expr)
        items = value.elts if isinstance(value, (ast.List, ast.Tuple)) else [value]
        found = []
        for item in items:
            item_file, item = project.value(value_file, item)
            if isinstance(item, ast.Name):
                function = project.function(item_file, item)
                if function is not None:
                    found.append(function)
        return found

    for file, tree in project.trees.items():
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                owner = _unparse(node.func) or "?"
                for keyword in node.keywords:
                    if keyword.arg == "require_confirmation":
                        for function_file, function in functions_of(file, keyword.value):
                            handler = _fail_open_handler(function, falsy=True, needs_check=False)
                            if handler is None:
                                continue
                            add(
                                function_file,
                                function,
                                handler,
                                f"`{function.name}` decides `require_confirmation` for "
                                f"`{owner}(...)` ({Path(file).name} line {node.lineno}), and its "
                                f"`except` handler (line {handler.lineno}) answers no: when the "
                                "check itself fails, ADK asks for no confirmation and runs the "
                                "tool. A gate should fail closed",
                                FAIL_OPEN_CONFIRM_FIX,
                            )
                    elif keyword.arg == "before_tool_callback":
                        for function_file, function in functions_of(file, keyword.value):
                            handler = _fail_open_handler(function, falsy=False, needs_check=True)
                            if handler is None:
                                continue
                            add(
                                function_file,
                                function,
                                handler,
                                f"`{function.name}` is a `before_tool_callback` of "
                                f"`{owner}(...)` whose `try` block returns a response to block "
                                f"the call, and its `except` handler (line {handler.lineno}) "
                                "returns None: when the check itself fails, the tool runs as "
                                "if it had passed",
                                FAIL_OPEN_CALLBACK_FIX,
                            )
            elif isinstance(node, ast.ClassDef):
                if all(project.derives(file, b, ("BasePlugin",)) is None for b in node.bases):
                    continue
                for item in node.body:
                    if (
                        not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                        or item.name != "before_tool_callback"
                    ):
                        continue
                    handler = _fail_open_handler(item, falsy=False, needs_check=True)
                    if handler is None:
                        continue
                    add(
                        file,
                        item,
                        handler,
                        f"plugin `{node.name}`: its `before_tool_callback` returns a response "
                        "to block the call inside a `try`, and the `except` handler (line "
                        f"{handler.lineno}) returns None: when the check itself fails, the "
                        "tool runs as if it had passed, for every agent of the app",
                        FAIL_OPEN_CALLBACK_FIX,
                    )
    return sorted(findings, key=lambda f: (f.path or "", int((f.locator or "line 0").split()[-1])))


_SRC_STREAMING = (
    "adk-python: flows/llm_flows/tools/_agent_tools.py "
    "(mark_live_async_tools_non_blocking, run_live only); tools/function_tool.py "
    "(_run_generator_as_node, 2.12+); adk-docs: docs/live/tools.md"
)


def _agent_is_live(
    agent: AgentSpec, facts: ModuleFacts, env_model: str | None, _seen: frozenset[int] = frozenset()
) -> bool | None:
    """True for a live agent, False for a text one, None when unknowable.

    An agent with no `model=` inherits its parent's, so the parent decides.
    """
    if agent.model_is_cascade:
        return True
    model = (
        env_model if (agent.model_from_env and env_model) else (agent.model or agent.model_constant)
    )
    if model:
        return is_live_model_id(model)
    if "model" in agent.kwargs or agent.kwargs_unresolved or id(agent) in _seen:
        return None
    for parent in facts.agents:
        if agent.var and agent.var in parent.sub_agents:
            return _agent_is_live(parent, facts, env_model, _seen | {id(agent)})
    return None


def streaming_tool_findings(
    facts: ModuleFacts, configs: Iterable[Any] = (), *, env_model: str | None = None
) -> list[Finding]:
    """AGT081: a streaming tool (async generator) reached outside `run_live`.

    ADK marks an async-generator tool NON_BLOCKING, and streams each `yield` as
    a partial response, only when the invocation has a live request queue,
    i.e. under `run_live`. `adk run`, `adk eval` without `live_model_config`
    and text `adk web` all use `run_async`, where 2.12+ runs the generator as a
    workflow node (the second `yield` raises `Output already set`) and 2.9.2
    never iterates it (the model receives the generator object). A text agent
    gets a warning; a live agent an info, unless an eval config next to it
    already sets `live_model_config`.
    """
    findings: list[Finding] = []
    live_eval = any(
        isinstance(doc, dict) and doc.get("live_model_config") is not None for doc in configs
    )
    bound = facts.bound_tool_names
    for agent in facts.agents:
        if agent.call not in LLM_AGENT_CALLS:
            continue
        streaming = []
        for name in agent.tools:
            binding = resolve_tool(facts, name)
            if (
                binding.status == "defined"
                and binding.spec is not None
                and binding.spec.is_streaming
            ):
                streaming.append(binding.spec)
        if not streaming:
            continue
        live = _agent_is_live(agent, facts, env_model)
        if live is None:
            continue
        who = (
            f"{agent.call} {agent.name!r}"
            if agent.name
            else f"{agent.call}({agent.var or 'inline'})"
        )
        model = (
            "CascadeLive(...)"
            if agent.model_is_cascade
            else agent.model or agent.model_constant or "inherited"
        )
        for tool in streaming:
            yields = f"{tool.yield_count} `yield`" + ("s" if tool.yield_count != 1 else "")
            if not live:
                findings.append(
                    Finding(
                        id="AGT081",
                        severity="warn",
                        area="agent",
                        message=(
                            f"{who}: tool {tool.name!r} is a streaming tool (an async generator, "
                            f"{yields}) on a text model ({model}), so it is only ever reached "
                            "through `run_async` (`adk run`, `adk eval` without "
                            "`live_model_config`, text `adk web`); ADK streams an async-generator "
                            "tool only under `run_live`. On ADK 2.12+ a second `yield` aborts the "
                            "run (`ValueError: Output already set`); on 2.9.2 the body never runs "
                            "and the model receives the generator object"
                        ),
                        path=tool.file or agent.file,
                        locator=f"line {tool.lineno}",
                        fix=(
                            "for a text agent make the tool a plain `async def` that returns one "
                            "result; to stream progress, give the agent a Live API model "
                            "(`gemini-3.8-live`, or `CascadeLive(...)`) and run it with `run_live`"
                        ),
                        source=_SRC_STREAMING,
                    )
                )
            elif not live_eval:
                stop = (
                    ""
                    if "stop_streaming" in bound
                    else (
                        "; also bind a `stop_streaming(function_name: str)` tool so the model "
                        "can cancel the stream"
                    )
                )
                findings.append(
                    Finding(
                        id="AGT081",
                        severity="info",
                        area="agent",
                        message=(
                            f"{who}: tool {tool.name!r} is a streaming tool on a live model "
                            f"({model}); it streams only under `run_live`, so evals of this agent "
                            "need `live_model_config` in the eval config, otherwise `adk eval` "
                            "runs it through `run_async`, where a second `yield` aborts the run "
                            "on ADK 2.12+ (`ValueError: Output already set`) and on 2.9.2 the "
                            "body never runs"
                        ),
                        path=tool.file or agent.file,
                        locator=f"line {tool.lineno}",
                        fix='set `"live_model_config": {}` in the eval config that grades this '
                        "agent" + stop,
                        source=_SRC_STREAMING,
                    )
                )
    return findings


def cache_suite_findings(
    facts: ModuleFacts,
    evalset_docs: Iterable[Any],
    *,
    path: str | None = None,
) -> list[Finding]:
    """AGT063: context caching is on, and no eval case can show it working.

    ADK creates no cache on a session's first model request: the first request
    only records a fingerprint, and the cache is built when a later request in
    the same session repeats the prefix (`flows/llm_flows/context/_cache.py`,
    `models/gemini_context_cache_manager.py`). A suite whose every case is one
    turn with no tool call makes one request per session, so `token_usage_v1`
    can never report `cached_tokens` and the efficiency numbers say nothing
    about the cache. Needs both the agent facts and the evalsets, so discovery
    and the linter call it where they have both.
    """
    app = next((a for a in facts.apps if a.context_cache_set), None)
    if app is None:
        return []
    cases = [
        case
        for doc in evalset_docs
        if isinstance(doc, dict)
        for case in (doc.get("eval_cases") or [])
        if isinstance(case, dict)
    ]
    if not cases or any(_case_requests_more_than_once(case) for case in cases):
        return []
    return [
        Finding(
            id="AGT063",
            severity="info",
            area="agent",
            message=(
                f"context caching is enabled on App {app.name or app.var!r}, but all "
                f"{len(cases)} eval case(s) are a single turn with no expected tool call, "
                "so each session makes one model request and the suite cannot show a "
                "cache hit"
            ),
            path=path or app.file,
            locator=f"line {app.lineno}",
            fix=(
                "add a multi-turn case (two or more invocations in `conversation`, or a "
                "`conversation_scenario`): ADK only records a fingerprint on a session's first "
                "request and builds the cache on a later one, and `token_usage_v1` reports "
                "`cached_tokens` once it is reused"
            ),
            source=f"{_SRC_CACHE_CONFIG}; adk-python: flows/llm_flows/context/_cache.py",
        )
    ]


def _tool_findings(tool: ToolSpec, models: dict[str, ModelSpec] | None = None) -> list[Finding]:
    findings: list[Finding] = []
    locator = f"line {tool.lineno}"

    def add(fid: str, severity: str, message: str, fix: str, source: str) -> None:
        findings.append(
            Finding(
                id=fid,
                severity=severity,
                area="tool",
                message=f"tool {tool.name!r}: {message}",
                path=tool.file,
                locator=locator,
                fix=fix,
                source=source,
            )
        )

    if not tool.docstring:
        add(
            "AGT040",
            "error",
            "no docstring",
            "the docstring is the entire description the model gets; say what the tool does, "
            "when to call it, what each argument means and what comes back",
            _SRC_FUNCTION_TOOL,
        )
    else:
        if len(tool.docstring.strip()) < 40:
            add(
                "AGT041",
                "warn",
                "docstring is too short to disambiguate",
                "an ambiguous description is the usual cause of the wrong tool being called",
                _SRC_FUNCTION_DOC,
            )
        if tool.schema_params and not any(
            marker in tool.docstring for marker in ("Args:", "Arguments:", "Parameters:", ":param")
        ):
            add(
                "AGT042",
                "warn",
                "docstring does not document its arguments",
                "add an Args: section; the model fills arguments from this text",
                _SRC_FUNCTION_DOC,
            )

    for param in tool.schema_params:
        if not param.annotation:
            add(
                "AGT043",
                "error",
                f"parameter {param.name!r} has no type annotation",
                "ADK builds the function declaration from the type hints; an unannotated "
                "parameter gives the model nothing to validate against",
                _SRC_FUNCTION_TOOL,
            )

    if tool.raises:
        add(
            "AGT044",
            "warn",
            f"raises {', '.join(sorted(set(tool.raises)))} instead of returning an error",
            'return a dict such as {"status": "error", "error": "..."}; a returned error '
            "becomes an observation the model can react to and correct, while an exception "
            "ends the invocation",
            _SRC_FUNCTION_DOC,
        )

    returns_model = _annotation_is_model(tool.returns, models or {})
    # A streaming tool's annotation is the generator type; its yields are the
    # partial responses, so "not a dict" says nothing useful about it.
    if (
        not tool.returns_dict
        and not returns_model
        and tool.returns
        and not tool.is_streaming
        and not tool.returns.startswith(("str", "Str"))
    ):
        add(
            "AGT045",
            "info",
            f"returns {tool.returns}, not a dict",
            "a dict with a `status` key gives judges and groundedness checks something to read",
            _SRC_FUNCTION_DOC,
        )
    elif tool.returns_dict and tool.dict_keys and "status" not in tool.dict_keys:
        add(
            "AGT046",
            "info",
            "returned dict has no `status` key",
            "a status field makes success and failure explicit for the model and for rubric "
            "and groundedness metrics",
            _SRC_FUNCTION_DOC,
        )

    if tool.large_return_chars > LARGE_TOOL_RETURN_CHARS:
        add(
            "AGT079",
            "warn",
            f"returns a {tool.large_return_chars:,}-character string literal, which lands in "
            "the chat history and is re-sent with every later request",
            "return a short summary plus a reference instead: save the bulk as an artifact "
            "(`tool_context.save_artifact(...)`) and let the agent fetch it with "
            "`load_artifacts` when it needs it, or keep reference text in a skill resource",
            "adk-docs: docs/artifacts/index.md; adk-python: tools/load_artifacts_tool.py",
        )

    if tool.blocking_calls and not tool.is_async:
        add(
            "AGT047",
            "warn",
            f"synchronous blocking call(s): {', '.join(sorted(set(tool.blocking_calls)))}",
            "a sync tool is awaited inline, so a blocking call freezes the whole run; make the "
            "tool async, or move the work off the event loop",
            _SRC_FUNCTION_DOC,
        )

    return findings


def _annotation_is_model(annotation: str | None, models: dict[str, ModelSpec]) -> bool:
    """Is this return annotation a Pydantic model the project defines?

    A model serializes to a JSON object with named fields, which is exactly what
    a judge or a groundedness check needs; asking for a bare dict instead would
    be a downgrade.
    """
    if not annotation:
        return False
    base = annotation.replace("Optional[", "").replace("list[", "").replace("List[", "")
    base = base.rstrip("]").split("|")[0].strip().split(".")[-1]
    return base in models


def tool_param_constraints(tool: ToolSpec, models: dict[str, ModelSpec]) -> dict[str, FieldSpec]:
    """Flatten a tool's argument constraints into the shape an eval case writes.

    A tool that takes a single Pydantic model, ``def submit(req: ClaimRequest)``,
    is called with arguments nested under that parameter name, so the keys here
    are dotted: ``req.claim_id``.
    """
    flat: dict[str, FieldSpec] = {}
    for param in tool.schema_params:
        if param.model and param.model in models:
            for spec in models[param.model].fields:
                flat[f"{param.name}.{spec.name}"] = spec
        else:
            flat[param.name] = FieldSpec(
                name=param.name, annotation=param.annotation, required=not param.has_default
            )
    return flat


# ---------------------------------------------------------------------------
# round 11 (ADK 2.14.0): Enum tool arguments, thoughts under judges, stale
# task markers
# ---------------------------------------------------------------------------

#: Enum bases whose members are not strings: `member == "red"` is False.
PLAIN_ENUM_BASES = frozenset({"Enum", "IntEnum", "Flag", "IntFlag"})
#: Bases that make members render as their value (`str()`, f-strings): fine.
STR_ENUM_BASES = frozenset({"StrEnum"})
#: `str` methods an Enum member does not have (`name` and `value` it does).
_STR_METHODS = frozenset(n for n in dir(str) if not n.startswith("_")) - {"name", "value"}
ENUM_ARGS_COMMIT = "82fe029"
_SRC_ENUM_ARGS = (
    "adk-python v2.14.0: tools/function_tool.py (_preprocess_args converts "
    "Enum-annotated arguments to members whatever FUNCTION_TOOL_ARG_VALIDATION "
    "says; 82fe029, 58332a2)"
)


def _enum_classes(trees: dict[str, ast.Module]) -> dict[str, str]:
    """Enum classes defined anywhere in the project, by name: "plain" (Enum,
    Flag), "int" (IntEnum / IntFlag), "str" (`(str, Enum)`) or
    "strenum" (enum.StrEnum, renders its value). Subclasses of a project enum
    inherit its kind."""
    bases: dict[str, list[str]] = {}
    for tree in trees.values():
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                bases[node.name] = [b for b in (_name_of(base) for base in node.bases) if b]
    kinds: dict[str, str] = {}
    for _ in range(4):  # a short chain of project enums
        for name, names in bases.items():
            if name in kinds:
                continue
            inherited = next((kinds[b] for b in names if b in kinds), None)
            if any(b in STR_ENUM_BASES for b in names) or inherited == "strenum":
                kinds[name] = "strenum"
            elif "str" in names and (inherited or any(b in PLAIN_ENUM_BASES for b in names)):
                kinds[name] = "str"
            elif any(b in ("IntEnum", "IntFlag") for b in names):
                kinds[name] = "int"
            elif any(b in PLAIN_ENUM_BASES for b in names):
                kinds[name] = "plain"
            elif inherited:
                kinds[name] = inherited
    return kinds


def _annotation_class(node: ast.expr | None) -> str | None:
    """`Color`, `enums.Color`, `Optional[Color]`, `Color | None` -> "Color".
    Containers (`list[Color]`) are left out: their elements are members too,
    but string uses of the list are not this check's to read."""
    if node is None:
        return None
    if isinstance(node, (ast.Name, ast.Attribute)):
        return _name_of(node)
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            return _annotation_class(ast.parse(node.value, mode="eval").body)
        except SyntaxError:
            return None
    if isinstance(node, ast.Subscript) and _name_of(node.value) == "Optional":
        return _annotation_class(node.slice)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        sides = [
            s
            for s in (node.left, node.right)
            if not (isinstance(s, ast.Constant) and s.value is None)
        ]
        return _annotation_class(sides[0]) if len(sides) == 1 else None
    return None


def _is_param(node: ast.AST | None, name: str) -> bool:
    return isinstance(node, ast.Name) and node.id == name


def _str_const(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _string_collection(node: ast.AST | None, facts: ModuleFacts) -> bool:
    """A list/tuple/set of string literals or a dict with string keys, inline
    or as a module constant."""
    if isinstance(node, ast.Name) and node.id in facts.expr_constants:
        node = facts.expr_constants[node.id]
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return bool(node.elts) and all(_str_const(e) for e in node.elts)
    if isinstance(node, ast.Dict):
        return bool(node.keys) and all(_str_const(k) for k in node.keys)
    return False


def _enum_param_uses(
    func: ast.AST, param: str, facts: ModuleFacts
) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    """(string uses that break on a member, renderings) of `param` in `func`."""
    breaking: list[tuple[int, str]] = []
    rendering: list[tuple[int, str]] = []
    for node in ast.walk(func):
        if isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            for op, left, right in zip(node.ops, sides, sides[1:]):
                pair = (
                    (left, right)
                    if _is_param(left, param)
                    else ((right, left) if _is_param(right, param) else None)
                )
                if pair is None:
                    continue
                other = pair[1]
                if isinstance(op, (ast.Eq, ast.NotEq, ast.Is, ast.IsNot)) and _str_const(other):
                    breaking.append(
                        (
                            node.lineno,
                            (
                                f"`{param} {'==' if isinstance(op, (ast.Eq, ast.Is)) else '!='} "
                                f"{other.value!r}` is always "
                                f"{'False' if isinstance(op, (ast.Eq, ast.Is)) else 'True'}"
                            ),
                        )
                    )
                elif (
                    isinstance(op, (ast.In, ast.NotIn))
                    and pair[0] is left
                    and _string_collection(right, facts)
                ):
                    breaking.append(
                        (node.lineno, (f"`{param} in` a collection of strings is never true"))
                    )
        elif isinstance(node, ast.Call):
            func_name = _dotted(node.func)
            if (
                func_name in ("json.dumps", "dumps")
                and node.args
                and _is_param(node.args[0], param)
            ):
                breaking.append(
                    (
                        node.lineno,
                        (
                            f"`json.dumps({param})` raises `TypeError: Object "
                            "of type ... is not JSON serializable`"
                        ),
                    )
                )
            elif (
                isinstance(node.func, ast.Attribute)
                and _is_param(node.func.value, param)
                and node.func.attr in _STR_METHODS
            ):
                breaking.append(
                    (
                        node.lineno,
                        (
                            f"`{param}.{node.func.attr}()` raises "
                            f"`AttributeError: ... has no attribute "
                            f"'{node.func.attr}'`"
                        ),
                    )
                )
            elif (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "get"
                and node.args
                and _is_param(node.args[0], param)
                and _string_collection(node.func.value, facts)
            ):
                breaking.append(
                    (
                        node.lineno,
                        (f"`.get({param})` on a dict keyed by strings returns the default"),
                    )
                )
            elif (
                _name_of(node.func) == "str"
                and isinstance(node.func, ast.Name)
                and node.args
                and _is_param(node.args[0], param)
            ):
                rendering.append((node.lineno, f"`str({param})`"))
        elif (
            isinstance(node, ast.Subscript)
            and _is_param(node.slice, param)
            and isinstance(node.ctx, ast.Load)
            and _string_collection(node.value, facts)
        ):
            breaking.append(
                (node.lineno, (f"`[{param}]` on a dict keyed by strings raises `KeyError`"))
            )
        elif isinstance(node, ast.Match) and _is_param(node.subject, param):
            for case in node.cases:
                values = [p for p in ast.walk(case.pattern) if isinstance(p, ast.MatchValue)]
                if any(_str_const(v.value) for v in values):
                    breaking.append(
                        (case.pattern.lineno, (f"`case {_unparse(case.pattern)}:` never matches"))
                    )
                    break
        elif (
            isinstance(node, ast.FormattedValue)
            and _is_param(node.value, param)
            and (node.conversion in (-1, ord("s")))
        ):
            rendering.append((node.lineno, f"f-string `{{{param}}}`"))
    return breaking, rendering


def _reassigned(func: ast.AST, param: str) -> bool:
    for node in ast.walk(func):
        targets: list[ast.AST] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            targets = [node.target]
        if any(_is_param(t, param) for t in targets):
            return True
    return False


def _parse_files(files: Iterable[str]) -> dict[str, ast.Module]:
    trees: dict[str, ast.Module] = {}
    for file in files:
        try:
            trees[file] = ast.parse(Path(file).read_text(encoding="utf-8"), filename=file)
        except (OSError, UnicodeDecodeError, SyntaxError, ValueError):
            continue
    return trees


def enum_tool_arg_findings(
    facts: ModuleFacts, *, adk_version: str | None = None, arg_validation: bool | None = None
) -> list[Finding]:
    """AGT086: an Enum-annotated tool parameter used as if it were a string.

    2.14.0 (`82fe029`, `58332a2`) hands a `FunctionTool` the enum member for an
    Enum-annotated parameter whatever FUNCTION_TOOL_ARG_VALIDATION says; 2.13.0
    and 2.9.2 pass the raw string unless that flag is set. On a plain `Enum`
    (or `Flag`) a comparison with a string literal, a string-keyed
    lookup, a `match` on strings, `json.dumps` or a str method then stops
    working: error from 2.14.0, on an unparsable version or unprobed (the 2.14
    target), and when `.env` sets ADK_ENABLE_FUNCTION_TOOL_ARG_VALIDATION;
    info on 2.13.0 and earlier. `str()` / an f-string of the parameter renders
    `Cls.MEMBER` instead of the value on any Enum but `StrEnum`: info.
    """
    bound = facts.bound_tool_names
    tools = [
        t
        for name, t in sorted(facts.tools.items())
        if t.file and (name in bound or facts.tools_unresolved)
    ]
    if not tools:
        return []
    trees = _parse_files(facts.files)
    kinds = _enum_classes(trees)
    if not kinds:
        return []
    members_now = runner_at_least(adk_version, "2.14", unprobed=True) or bool(arg_validation)
    runner = (
        f"runner {adk_version}"
        if adk_version is not None
        else "runner not probed, so written for the 2.17 target"
    )
    findings: list[Finding] = []
    for tool in tools:
        tree = trees.get(tool.file or "")
        func = next(
            (
                n
                for n in (tree.body if tree else [])
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                and n.name == tool.name
                and n.lineno == tool.lineno
            ),
            None,
        )
        if func is None:
            continue
        for arg in [*func.args.args, *func.args.kwonlyargs]:
            cls = _annotation_class(arg.annotation)
            kind = kinds.get(cls or "")
            # StrEnum renders and compares as its value; IntEnum members are
            # ints whose str() is the number (3.11+), as the raw int was.
            if kind in (None, "strenum", "int") or _reassigned(func, arg.arg):
                continue
            breaking, rendering = _enum_param_uses(func, arg.arg, facts)
            if kind == "str":
                # `(str, Enum)` members are strings: comparisons, lookups, str
                # methods and json.dumps hold; only the rendering changes.
                breaking = []
            subject = (
                f"tool `{tool.name}` parameter `{arg.arg}: {cls}` "
                f"({'a (str, Enum)' if kind == 'str' else 'a plain Enum'})"
            )
            if breaking:
                uses = "; ".join(f"line {line}: {text}" for line, text in breaking)
                if members_now:
                    why = runner
                    if arg_validation and not runner_at_least(adk_version, "2.14", unprobed=True):
                        why = f"{runner}, with ADK_ENABLE_FUNCTION_TOOL_ARG_VALIDATION set in .env"
                    message = (
                        f"{subject}: ADK 2.14.0 passes enum members, not strings "
                        f"(`{ENUM_ARGS_COMMIT}`), so {uses} ({why})"
                    )
                    severity = "error"
                else:
                    message = (
                        f"{subject}: {uses} once the argument is an enum member: "
                        "members already arrive when FUNCTION_TOOL_ARG_VALIDATION is set; "
                        f"2.14.0 makes it unconditional (`{ENUM_ARGS_COMMIT}`); {runner} "
                        "still passes the string"
                    )
                    severity = "info"
                findings.append(
                    Finding(
                        id="AGT086",
                        severity=severity,
                        area="tools",
                        message=message,
                        path=tool.file,
                        locator=f"line {breaking[0][0]}",
                        fix=(
                            f"compare with the member (`{arg.arg} == {cls}.MEMBER`) or use "
                            f"`{arg.arg}.value`, or make {cls} an `enum.StrEnum`; a value the "
                            "model gets wrong still arrives as the raw string on 2.14.0 (logged "
                            '"is not a value of enum ...; passing it through unchanged."), so '
                            "handle that case too"
                        ),
                        source=_SRC_ENUM_ARGS,
                    )
                )
            elif rendering:
                uses = ", ".join(f"{text} (line {line})" for line, text in rendering)
                findings.append(
                    Finding(
                        id="AGT086",
                        severity="info",
                        area="tools",
                        message=(
                            f"{subject}: {uses} renders `{cls}.MEMBER`, not the value, once the "
                            "argument is an enum member (from 2.14.0, `"
                            f"{ENUM_ARGS_COMMIT}`; on 2.13.0 only with "
                            f"FUNCTION_TOOL_ARG_VALIDATION); {runner}"
                        ),
                        path=tool.file,
                        locator=f"line {rendering[0][0]}",
                        fix=(
                            f"render `{arg.arg}.value`, or make {cls} an `enum.StrEnum`, which "
                            "renders its value"
                        ),
                        source=_SRC_ENUM_ARGS,
                    )
                )
    return findings


#: Judge metrics that read the response through `get_text_from_content`,
#: thought parts included, through 2.14.1 (`dd7161f7a`, in 2.15.0, skips them).
THOUGHT_GRADED_METRICS = (
    "final_response_match_v2",
    "rubric_based_final_response_quality_v1",
    "rubric_based_tool_use_quality_v1",
    "rubric_based_multi_turn_trajectory_quality_v1",
    "hallucinations_v1",
    "per_turn_user_simulator_quality_v1",
    "response_evaluation_score",
    "safety_v1",
)
THOUGHTS_COMMIT = "dd7161f7a"
_SRC_THOUGHTS = (
    "adk-python v2.14.1 (`ae1265b13`): evaluation/llm_as_judge_utils.py (get_text_from_content "
    "joins every text part, thought=True included); v2.15.0 dd7161f7a skips "
    "thought parts; response_match_score skips them since 571670d9f (2.14.0)"
)


def _thought_sources(trees: dict[str, ast.Module]) -> list[tuple[str, str, int]]:
    """(what, file, line) for `include_thoughts=True`, `PlanReActPlanner(...)`
    and `RemoteA2aAgent(...)` anywhere in the project."""
    found: list[tuple[str, str, int]] = []
    for file, tree in trees.items():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = _name_of(node.func)
            if name == "PlanReActPlanner":
                found.append(
                    ("`PlanReActPlanner` (its reasoning is marked as thoughts)", file, node.lineno)
                )
            elif name == "RemoteA2aAgent":
                found.append(
                    (
                        ("a `RemoteA2aAgent` (in-progress remote messages are marked as thoughts)"),
                        file,
                        node.lineno,
                    )
                )
            for kw in node.keywords:
                if (
                    kw.arg == "include_thoughts"
                    and isinstance(kw.value, ast.Constant)
                    and kw.value.value is True
                ):
                    found.append(("`include_thoughts=True`", file, node.lineno))
    return sorted(set(found), key=lambda f: (f[1], f[2]))


def thought_grading_findings(
    facts: ModuleFacts, configs: Iterable[Any] | None, *, adk_version: str | None = None
) -> list[Finding]:
    """AGT087: thoughts in the response, graded by an LLM judge.

    `include_thoughts=True`, a `PlanReActPlanner` or a `RemoteA2aAgent` child
    puts `thought=True` parts in the agent's response. Through 2.14.1 the judge
    metrics in THOUGHT_GRADED_METRICS read them as part of the answer; 2.15.0
    and later (`dd7161f7a`) skip them. `configs` are the project's eval
    configs (LoadedConfig objects or config dicts); None means they were not
    looked for, an empty list that there are none. Warn through 2.14.1; info
    from 2.15.0, on an unparsable runner, or unprobed (the 2.17 target has the
    fix); info naming the metrics when the project has no eval config.
    """
    trees = _parse_files(facts.files)
    sources = _thought_sources(trees)
    if not sources:
        return []
    what = "; ".join(sorted({s[0] for s in sources}))
    first = sources[0]
    where = f"{Path(first[1]).name}:{first[2]}"
    if configs is None:
        return []
    graded: list[tuple[str, list[str]]] = []
    any_config = False
    for config in configs:
        doc = getattr(config, "doc", config)
        if getattr(config, "ok", True) is False or not isinstance(doc, dict):
            continue
        criteria = doc.get("criteria")
        if not isinstance(criteria, dict):
            continue
        any_config = True
        metrics = [m for m in THOUGHT_GRADED_METRICS if m in criteria]
        if metrics:
            graded.append((str(getattr(config, "path", "") or "eval config"), metrics))
    fixed = runner_at_least(adk_version, "2.15.0", unprobed=True)
    runner = (
        f"runner {adk_version}"
        if adk_version is not None
        else "runner not probed, so written for the 2.17 target"
    )
    unaffected = (
        "`response_match_score` (skips thoughts from 2.14.0) and the Vertex "
        "`multi_turn_task_success_v1` / `multi_turn_trajectory_quality_v1` / "
        "`multi_turn_tool_use_quality_v1` are unaffected"
    )
    fix = (
        "set `include_thoughts=False` for eval runs (a PlanReActPlanner or a remote A2A "
        "agent cannot opt out: grade those with response_match_score or the Vertex "
        f"multi_turn_* metrics), or upgrade to 2.15.0 (`{THOUGHTS_COMMIT}`)"
    )
    if not graded:
        if any_config:
            return []
        return [
            Finding(
                id="AGT087",
                severity="info",
                area="agent",
                message=(
                    f"{what} ({where}) and no eval config yet: through ADK 2.14.1 the judge "
                    f"metrics ({', '.join(THOUGHT_GRADED_METRICS)}) read the model's thoughts "
                    "as part of the answer, so its reasoning is graded with the reply (fixed "
                    f"in 2.15.0, `{THOUGHTS_COMMIT}`); {unaffected}"
                ),
                path=first[1],
                locator=f"line {first[2]}",
                fix="when you add a config with one of those metrics, " + fix,
                source=_SRC_THOUGHTS,
            )
        ]
    findings: list[Finding] = []
    for path, metrics in graded:
        names = ", ".join(metrics)
        if fixed:
            findings.append(
                Finding(
                    id="AGT087",
                    severity="info",
                    area="agent",
                    message=(
                        f"{what} ({where}) and {Path(path).name} grades with {names}: through "
                        "ADK 2.14.1 these judges read the model's thoughts as part of the "
                        f"answer; 2.15.0 and later (`{THOUGHTS_COMMIT}`) skip thought parts, "
                        f"so nothing is graded twice ({runner})"
                    ),
                    path=first[1],
                    locator=f"line {first[2]}",
                    fix="nothing to change on a runner with the fix; on 2.14.1 or earlier, " + fix,
                    source=_SRC_THOUGHTS,
                )
            )
            continue
        findings.append(
            Finding(
                id="AGT087",
                severity="warn",
                area="agent",
                message=(
                    f"{what} ({where}) and {Path(path).name} grades with {names}: through ADK "
                    "2.14.1 the judge reads the model's thoughts as part of the answer, so its "
                    "reasoning is graded with the reply and can pass or fail the case (fixed "
                    f"in 2.15.0, `{THOUGHTS_COMMIT}`; {runner}); {unaffected}"
                ),
                path=first[1],
                locator=f"line {first[2]}",
                fix=fix,
                source=_SRC_THOUGHTS,
            )
        )
    return findings


#: `TODO(`/`FIXME(`/`XXX(` with a bug-like reference later on the line.
_TASK_MARKER = re.compile(r"\b(?:TODO|FIXME|XXX)\(")
_BUG_REFERENCE = re.compile(
    r"(?<![\w/.])b/\d+|(?<![\w&])#\d+\b|\b[A-Z][A-Z0-9]+-\d+\b"
    r"|https?://\S*(?:/issues?/|/bugs?/|issuetracker\.|crbug\.com|/browse/|show_bug)\S*",
)
#: A bare `TODO:` / `FIXME:` line (bullets and comment marks allowed in front).
_BARE_MARKER = re.compile(r"^[\s>*#/\-]*(?:TODO|FIXME)\s*:", re.MULTILINE)
_SRC_DISTRACTION = (
    'Google Developers Blog, "Agent Distraction" (2026-11-06, '
    "https://developers.googleblog.com/agent-distraction/)"
)
STALE_MARKER_FIX = (
    "resolve or delete; stale task markers in text the agent reads send it on detours"
)


def stale_marker_lines(text: str | None, *, bare: bool) -> list[tuple[int, str]]:
    """(1-based line, stripped line) holding a stale task marker: a `TODO(` /
    `FIXME(` / `XXX(` followed by a bug reference, or (with `bare`) a line that
    starts with `TODO:` / `FIXME:`."""
    hits: list[tuple[int, str]] = []
    for number, line in enumerate((text or "").splitlines(), 1):
        marker = _TASK_MARKER.search(line)
        if (
            marker
            and _BUG_REFERENCE.search(line, marker.start())
            or bare
            and _BARE_MARKER.match(line)
        ):
            hits.append((number, line.strip()))
    return hits


def _locate_line(text: str, files: Iterable[str]) -> tuple[str, int] | None:
    for file in files:
        try:
            lines = Path(file).read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        for number, line in enumerate(lines, 1):
            if text and text in line:
                return file, number
    return None


def stale_marker_findings(facts: ModuleFacts) -> list[Finding]:
    """AGT088: stale task markers in text the agent reads.

    Instruction text (instruction / static_instruction): a `TODO(` / `FIXME(` /
    `XXX(` with a bug reference (`b/123`, `#123`, `PROJ-123`, an issue-tracker
    URL) or a bare `TODO:` / `FIXME:` line. The SKILL.md and `references/*.md`
    of the skills the agent loads: the bug-reference form only (a plain
    placeholder such as "TODO: replace with your team" is left alone). Info:
    the Agent Distraction write-up found such markers pull agents into detours.
    """
    findings: list[Finding] = []
    seen: set[tuple[str | None, int, str]] = set()

    def add(path: str | None, line: int, snippet: str, what: str) -> None:
        key = (path, line, snippet)
        if key in seen:
            return
        seen.add(key)
        findings.append(
            Finding(
                id="AGT088",
                severity="info",
                area="context",
                message=(
                    f"{what} holds a stale task marker: `{snippet[:120]}`; an agent that reads "
                    "it can go looking for the ticket or the code it names instead of doing "
                    "the task (Agent Distraction)"
                ),
                path=path,
                locator=f"line {line}",
                fix=STALE_MARKER_FIX,
                source=_SRC_DISTRACTION,
            )
        )

    for agent in facts.agents:
        for text in (agent.static_instruction_text, agent.instruction_text):
            for _, snippet in stale_marker_lines(text, bare=True):
                spot = _locate_line(snippet, [f for f in [agent.file, *facts.files] if f])
                path, line = spot if spot else (agent.file, agent.lineno)
                add(
                    path,
                    line,
                    snippet,
                    f"the instruction of {agent.name or agent.var or 'an agent'!r}",
                )
    for skill in facts.skills:
        label = f"skill {skill.name or '?'!r}"
        if skill.source == "dir" and skill.path:
            directory = Path(skill.path)
            files = [p for p in (directory / "SKILL.md", directory / "skill.md") if p.is_file()][:1]
            references = directory / "references"
            if references.is_dir():
                files.extend(sorted(p for p in references.rglob("*.md") if p.is_file()))
            for file in files:
                try:
                    text = file.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    continue
                for line, snippet in stale_marker_lines(text, bare=False):
                    add(str(file), line, snippet, f"{label} ({file.relative_to(directory)})")
        elif skill.instructions:
            for _, snippet in stale_marker_lines(skill.instructions, bare=False):
                spot = _locate_line(snippet, [f for f in [skill.file, *facts.files] if f])
                path, line = spot if spot else (skill.file, skill.lineno)
                add(path, line, snippet, f"{label} (inline instructions)")
    return findings


def confirmation_gated_tools(facts: ModuleFacts | None) -> set[str]:
    """Names of the tools built as `FunctionTool(fn, require_confirmation=True)`
    (or `func=fn`) anywhere in the project, for EVS124. A callable or computed
    `require_confirmation` is left out: whether it gates a call is decided at
    run time. Empty when nothing was read."""
    if facts is None:
        return set()
    names: set[str] = set()
    for tree in _parse_files(facts.files).values():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or _name_of(node.func) != "FunctionTool":
                continue
            gate = next(
                (kw.value for kw in node.keywords if kw.arg == "require_confirmation"), None
            )
            if not (isinstance(gate, ast.Constant) and gate.value is True):
                continue
            func = next(
                (kw.value for kw in node.keywords if kw.arg == "func"),
                node.args[0] if node.args else None,
            )
            name = _name_of(func) if isinstance(func, (ast.Name, ast.Attribute)) else None
            if name:
                names.add(name)
    return names


# ---------------------------------------------------------------------------
# round 15 (ADK 2.15.0): MCP prompt arguments no longer come from session state
# ---------------------------------------------------------------------------

#: `889ddd313` (2.15.0, breaking): `McpInstructionProvider` stops filling the
#: prompt's declared arguments from `context.state`; only the new keyword-only
#: `arguments=` (a mapping, or a callable over `ReadonlyContext`) reaches the
#: server, and nothing is sent by default.
MCP_PROMPT_ARGUMENTS_COMMIT = "889ddd313"
MCP_PROMPT_ARGUMENTS_SINCE = "2.15.0"
_SRC_MCP_PROMPT_ARGUMENTS = (
    f"adk-python `{MCP_PROMPT_ARGUMENTS_COMMIT}` (`agents/mcp_instruction_provider.py`)"
)
MCP_PROMPT_ARGUMENTS_MESSAGE = (
    "`McpInstructionProvider` without `arguments=`: from ADK 2.15.0 the provider no longer "
    "fills prompt arguments from `session.state` (`889ddd313`); a prompt that declares "
    "arguments gets none, and ADK raises nothing — the MCP server decides. Pass "
    "`arguments=` (a mapping, or a callable over `ReadonlyContext`) when the prompt "
    "declares any."
)
MCP_PROMPT_ARGUMENTS_FIX = (
    "Add `arguments={...}` or `arguments=lambda ctx: {...}` naming the prompt's declared "
    "arguments; prompts without arguments need nothing."
)


def mcp_prompt_argument_findings(
    facts: ModuleFacts, *, adk_version: str | None = None
) -> list[Finding]:
    """AGT089 (info): `McpInstructionProvider(...)` built without `arguments=`.

    2.9.2 through 2.14.1 list the prompt and fill every declared argument from
    `context.state`, so nothing fires there. From 2.15.0 (`889ddd313`), on an
    unparsable version or unprobed (the 2.17 target) the provider sends no
    arguments unless `arguments=` is passed, and ADK raises nothing: whether a
    prompt that declares arguments fails or renders without them is the MCP
    server's call. A `**kwargs` splat may carry `arguments`, so it is left
    alone. Always an info, also when the module reads `.state[`: the projects
    measured in round 15 use prompts without arguments, which are unaffected.
    """
    if not runner_at_least(adk_version, MCP_PROMPT_ARGUMENTS_SINCE, unprobed=True):
        return []
    findings: list[Finding] = []
    for file, tree in _parse_files(facts.files).items():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = (
                func.id
                if isinstance(func, ast.Name)
                else func.attr
                if isinstance(func, ast.Attribute)
                else None
            )
            if name != "McpInstructionProvider":
                continue
            if any(kw.arg in ("arguments", None) for kw in node.keywords):
                continue
            findings.append(
                Finding(
                    id="AGT089",
                    severity="info",
                    area="tools",
                    message=MCP_PROMPT_ARGUMENTS_MESSAGE,
                    path=file,
                    locator=f"line {node.lineno}",
                    fix=MCP_PROMPT_ARGUMENTS_FIX,
                    source=_SRC_MCP_PROMPT_ARGUMENTS,
                )
            )
    return sorted(findings, key=lambda f: (f.path or "", int((f.locator or "line 0").split()[-1])))


# ---------------------------------------------------------------------------
# round 16 (ADK 2.15.1): Claude sampling settings on anthropic 1.x / 2.x
# ---------------------------------------------------------------------------

#: `debf43da4` (2.15.1; main `1c384506e`): `AnthropicLlm._build_anthropic_kwargs`
#: stops passing `temperature` / `top_p` / `top_k` as `messages.create`
#: keywords, which anthropic 1.0 and later removed. A client on Claude API
#: version 2026-10-21 or later (anthropic 2.x's default header, or any client
#: on SDK 2.x without a dated header, `AsyncAnthropicVertex` included) gets
#: them dropped with a UserWarning; older SDK/API versions get them through
#: `extra_body`.
CLAUDE_SAMPLING_COMMIT = "debf43da4"
CLAUDE_SAMPLING_MAIN_COMMIT = "1c384506e"
CLAUDE_SAMPLING_SINCE = "2.15.1"
CLAUDE_MODEL_CLASSES = ("Claude", "AnthropicLlm")
_SRC_CLAUDE_SAMPLING = (
    f"adk-python `{CLAUDE_SAMPLING_COMMIT}` (2.15.1; main "
    f"`{CLAUDE_SAMPLING_MAIN_COMMIT}`): `models/anthropic_llm.py` "
    "(`_build_anthropic_kwargs`, `_client_rejects_sampling`)"
)
CLAUDE_SAMPLING_REMOVED_WARNING = (
    "Sampling parameters (temperature, top_p, top_k) are ignored because Claude API "
    "version 2026-10-21 removed them."
)
CLAUDE_SAMPLING_THINKING_WARNING = (
    "Sampling parameters (temperature, top_p, top_k) are ignored because thinking/effort "
    "is enabled."
)
CLAUDE_SAMPLING_ERROR_FIX = (
    "upgrade to 2.15.1 or remove the sampling fields (or pin `anthropic<1`); steer Claude "
    "with the instruction, or with `AnthropicGenerateContentConfig(effort=...)`, instead"
)
CLAUDE_SAMPLING_WARN_FIX = (
    "remove the fields (they are ignored) or pin an API version before 2026-10-21 on your "
    "own `AsyncAnthropic` client if the model must sample: `AnthropicLlm(model=..., "
    'client=AsyncAnthropic(default_headers={"anthropic-version": "2023-06-01"}))`; '
    "`Claude` on Vertex AI follows the SDK major only, so it samples only with `anthropic<2`"
)
CLAUDE_SAMPLING_INFO_FIX = (
    "remove the sampling fields: with thinking or effort on, ADK never sends them to Claude"
)


def _claude_model(agent: AgentSpec) -> str | None:
    """How an agent names a Claude model through ADK's own adapter, or None.

    `Claude(...)` / `AnthropicLlm(...)` (with or without an inner id), or a
    bare `claude-...` id with no wrapper, which ADK's registry
    (`claude-.*` -> `Claude`) resolves to the Vertex AI adapter. `LiteLlm`
    (`anthropic/claude-...` or any id) is a different adapter and is skipped,
    as is any other wrapper."""
    if agent.model_wrapper in CLAUDE_MODEL_CLASSES:
        model = agent.model or agent.model_constant
        return f"`{agent.model_wrapper}({model!r})`" if model else f"`{agent.model_wrapper}()`"
    if agent.model_wrapper is not None:
        return None
    model = agent.model or agent.model_constant
    if isinstance(model, str) and model.startswith("claude-"):
        return f"`{model}` (the environment default)" if agent.model_from_env else f"`{model}`"
    return None


def claude_sampling_findings(
    facts: ModuleFacts, *, adk_version: str | None = None
) -> list[Finding]:
    """AGT090: `temperature` / `top_p` / `top_k` on a Claude model.

    2.15.0 and every older 2.x pass them as `messages.create` keywords, which
    anthropic 1.0 and later (a fresh install gets 2.x) no longer accept:
    every request raises `TypeError` (measured on 2.9.2, 2.14.1 and 2.15.0 with
    anthropic 1.17.0, 2.0.0 and 2.14.0) -> error. 2.15.1 (`debf43da4`), main
    and an unprobed runner (the `==2.17.*` pin installs 2.17.1) drop them with
    a UserWarning on API version 2026-10-21 or later, else send them through
    `extra_body` -> warn. With thinking or effort on in the same config every
    version already drops them -> info. A wrapper or config this extractor
    cannot read is left alone.
    """
    fixed = runner_at_least(adk_version, CLAUDE_SAMPLING_SINCE, unprobed=True)
    runner = f"runner {adk_version}" if adk_version else "unprobed: the 2.17 target"
    findings: list[Finding] = []
    for agent in facts.agents:
        if agent.call not in LLM_AGENT_CALLS or not agent.gcc_sampling:
            continue
        model = _claude_model(agent)
        if model is None:
            continue
        who = (
            f"{agent.call} {agent.name!r}"
            if agent.name
            else f"{agent.call}({agent.var or 'inline'})"
        )
        fields = ", ".join(f"`{name}`" for name in agent.gcc_sampling)
        first = agent.gcc_sampling[0]
        head = f"{who}: `generate_content_config` sets {fields} on the Claude model {model}"
        if agent.gcc_reasoning:
            severity, fix = "info", CLAUDE_SAMPLING_INFO_FIX
            message = (
                f"{head} with {agent.gcc_reasoning} also set: every ADK version "
                f"drops them with `UserWarning: {CLAUDE_SAMPLING_THINKING_WARNING}`, "
                "so they do nothing"
            )
        elif not fixed:
            severity, fix = "error", CLAUDE_SAMPLING_ERROR_FIX
            message = (
                f"{head}: on ADK {adk_version}, with anthropic 1.0 or later installed, "
                "which a fresh install gets, every request raises `TypeError: "
                f"AsyncMessages.create() got an unexpected keyword argument '{first}'` "
                f"(2.15.1 fixes it, `{CLAUDE_SAMPLING_COMMIT}`); only anthropic 0.x "
                "still accepts them"
            )
        else:
            severity, fix = "warn", CLAUDE_SAMPLING_WARN_FIX
            message = (
                f"{head}: from ADK 2.15.1 (`{CLAUDE_SAMPLING_COMMIT}`) they are dropped "
                f"with `UserWarning: {CLAUDE_SAMPLING_REMOVED_WARNING}` on anthropic 2.x "
                "or an `anthropic-version` of 2026-10-21 or later, so a `temperature=0` "
                "set for reproducible evals does nothing; on older SDK/API versions "
                f"they are sent through `extra_body` ({runner})"
            )
        findings.append(
            Finding(
                id="AGT090",
                severity=severity,
                area="models",
                message=message,
                path=agent.file,
                locator=f"line {agent.lineno}",
                fix=fix,
                source=_SRC_CLAUDE_SAMPLING,
            )
        )
    return sorted(findings, key=lambda f: (f.path or "", int((f.locator or "line 0").split()[-1])))


# -- shared by AGT099 and SIM035: Gemini names the way ADK reads them ------------------------

#: `_PRE_GEMINI_3_UNNUMBERED_NAME` of adk-python v2.17.1 `utils/_model_name_utils.py`:
#: unnumbered names that predate Gemini 3 and keep counting as older on 2.17.1.
_PRE_GEMINI_3_UNNUMBERED = re.compile(
    r"gemini-(?:(?:pro|ultra)(?:-vision)?|exp-\d+|live-2\.5-.+|robotics-er-1\.5-.+)"
)
#: What `packaging.version.Version` accepts for the part after `gemini-` (a
#: release number, optionally with a pre/post/dev suffix), enough for model ids.
_GEMINI_VERSION = re.compile(
    r"v?(\d+)(?:\.\d+)*(?:[-_.]?(?:a|b|c|rc|alpha|beta|pre|preview)[-_.]?\d*)?"
    r"(?:[-_.]?(?:post|rev|r)[-_.]?\d*)?(?:[-_.]?dev[-_.]?\d*)?",
    re.IGNORECASE,
)
#: The release that counts the unnumbered aliases as current models (`8921b94f3`).
GEMINI_ALIAS_FIX_SINCE = "2.17.1"
GEMINI_ALIAS_COMMIT = "8921b94f3"


def gemini_model_name(model: str) -> str:
    """`extract_model_name` of adk-python v2.17.1: the id without a Vertex AI
    path, a `models/` prefix or a LiteLLM provider prefix."""
    for pattern in (
        r"^projects/[^/]+/locations/[^/]+/publishers/[^/]+/models/(.+)$",
        r"^apigee/(?:[^/]+/)?(?:[^/]+/)?(.+)$",
    ):
        match = re.match(pattern, model)
        if match:
            return match.group(1)
    if model.startswith("models/"):
        return model[len("models/") :]
    if model.startswith("projects/"):
        return model
    if "/" in model:
        name = model.rsplit("/", 1)[1]
        if name.startswith("gemini-"):
            return name
    return model


def gemini_generation(model: str | None) -> str | None:
    """How ADK 2.17.1 places a model id: "pre3" (numbered 1.x / 2.x, or an
    unnumbered name that predates Gemini 3: `gemini-pro`, `gemini-ultra`,
    `gemini-exp-*`, `gemini-live-2.5-*`, `gemini-robotics-er-1.5-*`), "alias"
    (an unnumbered current name such as `gemini-flash-latest`, which 2.17.0 and
    older place before Gemini 3), "current" (numbered 3 or later), or None for
    a model that is not Gemini."""
    if not model or not isinstance(model, str):
        return None
    name = gemini_model_name(model.strip())
    if not name.startswith("gemini-"):
        return None
    version = name[len("gemini-") :].split("-", 1)[0]
    match = _GEMINI_VERSION.fullmatch(version)
    if match:
        return "current" if int(match.group(1)) >= 3 else "pre3"
    if re.match(r"gemini-[a-z]", name) and not _PRE_GEMINI_3_UNNUMBERED.fullmatch(name):
        return "alias"
    return "pre3"


# -- AGT099: a search tool next to transfer targets ----------------------------------------

SEARCH_TOOL_CLASSES = ("GoogleSearchTool", "VertexAiSearchTool", "EnterpriseWebSearchTool")
#: ADK's ready-made instances (`google.adk.tools`), with their class.
SEARCH_TOOL_INSTANCES = {
    "google_search": "GoogleSearchTool",
    "enterprise_web_search": "EnterpriseWebSearchTool",
    "enterprise_web_search_tool": "EnterpriseWebSearchTool",
}
#: Sub-agents in these modes are not transfer targets (`DELEGATED_TASK_MODES`).
DELEGATED_MODES = ("task", "single_turn")
#: Before 2.12.0 (`6d52a23b8`) the check ignored the model: every model raised.
SEARCH_GEMINI3_SINCE = "2.12.0"
SEARCH_GEMINI3_COMMIT = "6d52a23b8"
_SRC_SEARCH_TRANSFER = (
    "adk-python v2.17.1: flows/llm_flows/extensions/_agent_transfer.py "
    "(_get_incompatible_builtin_tool_error, _get_transfer_targets), utils/_model_name_utils.py "
    "(8921b94f3, 2.17.1); 6d52a23b8 (2.12.0); reproduced with a fake model on 2.16.1, "
    "2.17.0 and 2.17.1"
)
SEARCH_TRANSFER_FIX = (
    "pass `bypass_multi_tools_limit=True` to `GoogleSearchTool(...)` / `VertexAiSearchTool(...)` "
    "(ADK then runs the search through a sub-agent call), move an `EnterpriseWebSearchTool` "
    'into a `mode="single_turn"` sub-agent, or use a Gemini 3+ id; for a `-latest` alias, '
    "google-adk 2.17.1 or later is enough"
)
SEARCH_CHILD_FIX = (
    "if the agent should answer on its own, say so with `disallow_transfer_to_parent=True` "
    "(and `disallow_transfer_to_peers=True`); to let it hand back, pass "
    "`bypass_multi_tools_limit=True` to its search tool or use a Gemini 3+ id (for a `-latest` "
    "alias, google-adk 2.17.1 or later)"
)


def _mode_of(call: ast.Call, project: _Project, file: str) -> str | None:
    """`mode=` of an agent call: the literal value, "" when unset, None when unreadable."""
    node = _kwarg(call, "mode")
    if node is None or _none_constant(node):
        return ""
    _, node = project.value(file, node)
    literal = _literal(node)
    if isinstance(literal, str):
        return literal.lower()
    if isinstance(node, ast.Attribute):
        return node.attr.lower()
    return None


def _literal_true(project: _Project, file: str, node: ast.AST | None) -> bool | None:
    """True / False for a readable literal, None for an unreadable expression."""
    if node is None:
        return False
    _, node = project.value(file, node)
    literal = _literal(node)
    return literal if isinstance(literal, bool) else None


def _model_expr_id(
    project: _Project, file: str, node: ast.AST | None, env_model: str | None, _depth: int = 0
) -> tuple[str | None, bool]:
    """(model id, readable) for a `model=` expression: a literal, a module
    constant, `os.getenv("MODEL_NAME", "<default>")` (the agent's MODEL_NAME
    when given), or a wrapper such as `Gemini(model=...)`."""
    if node is None or _depth > 8:
        return None, False
    file, node = project.value(file, node)
    literal = _literal(node)
    if isinstance(literal, str):
        return literal, True
    if isinstance(node, ast.Call):
        if _name_of(node) in ("getenv", "get") and _env_lookup(node):
            return (env_model or _env_fallback(node)), bool(env_model or _env_fallback(node))
        inner = _kwarg(node, "model")
        if inner is None and node.args:
            inner = node.args[0]
        return _model_expr_id(project, file, inner, env_model, _depth + 1)
    if isinstance(node, ast.Subscript) and "environ" in (_unparse(node.value) or ""):
        return (env_model, bool(env_model))
    return None, False


def _search_tools(
    project: _Project, file: str, tools: ast.AST | None
) -> list[tuple[str, ast.AST, str | None]]:
    """The search tools in an agent's `tools=` that clash with transfer:
    (class, element, the tool's own `model=`). A `GoogleSearchTool` /
    `VertexAiSearchTool` with a literal `bypass_multi_tools_limit=True`, or an
    unreadable one, is left out."""
    if tools is None:
        return []
    list_file, value = project.value(file, tools)
    if not isinstance(value, (ast.List, ast.Tuple)):
        return []
    items: list[tuple[str, ast.AST]] = []
    for element in value.elts:
        if isinstance(element, ast.Starred):
            starred_file, starred = project.value(list_file, element.value)
            if isinstance(starred, (ast.List, ast.Tuple)):
                items.extend((starred_file, e) for e in starred.elts)
            continue
        items.append((list_file, element))
    found: list[tuple[str, ast.AST, str | None]] = []
    for item_file, element in items:
        value_file, item = project.value(item_file, element)
        if isinstance(item, (ast.Name, ast.Attribute)):
            if _is_adk_ref(project, value_file, item, SEARCH_TOOL_INSTANCES):
                _, name, _ = project.symbol(value_file, item)
                found.append((SEARCH_TOOL_INSTANCES[name], element, None))
            continue
        if not isinstance(item, ast.Call):
            continue
        cls = next(
            (
                c
                for c in SEARCH_TOOL_CLASSES
                if project.derives(value_file, item.func, (c,)) is not None
            ),
            None,
        )
        if cls is None:
            continue
        if cls != "EnterpriseWebSearchTool":
            bypass = _literal_true(project, value_file, _kwarg(item, "bypass_multi_tools_limit"))
            if bypass is not False:
                continue  # True, or unreadable
        own_model, _ = _model_expr_id(project, value_file, _kwarg(item, "model"), None)
        found.append((cls, element, own_model))
    return found


def search_transfer_findings(
    facts: ModuleFacts, *, adk_version: str | None = None, env_model: str | None = None
) -> list[Finding]:
    """AGT099: a built-in search tool on an `LlmAgent` that also has transfer targets.

    ADK checks, on each turn of an agent with transfer targets, whether the
    model can combine built-in search with function calling (Gemini 3+). If it
    cannot, a `GoogleSearchTool` / `VertexAiSearchTool` without
    `bypass_multi_tools_limit=True` or an `EnterpriseWebSearchTool` makes it
    raise `ValueError` when a sub-agent is a transfer target (shape A, error),
    and silently drop `transfer_to_agent` otherwise, so a search agent under an
    `LlmAgent` cannot hand back (shape B, info). Gemini 1.x/2.x ids and the
    pre-3 unnumbered names: every version. The unnumbered current aliases
    (`gemini-flash-latest`, ...): through 2.17.0, fixed by `8921b94f3` (2.17.1;
    nothing unprobed or on `main`). Gemini 3+: only before 2.12.0
    (`6d52a23b8`), where every model raised. A model that is not Gemini, or
    that cannot be read, is skipped.
    """
    if not any(name.startswith("google.adk") for name in facts.imports):
        return []
    project = _Project(_parse_files(facts.files))
    runner = adk_version or "not probed, so written for the 2.17 target"
    alias_fixed = runner_at_least(adk_version, GEMINI_ALIAS_FIX_SINCE, unprobed=True)
    gemini3_fixed = runner_at_least(adk_version, SEARCH_GEMINI3_SINCE, unprobed=True)

    llm: dict[int, tuple[str, ast.Call]] = {}
    for file, tree in project.trees.items():
        for call in ast.walk(tree):
            if isinstance(call, ast.Call) and (
                project.derives(file, call.func, ("Agent", "LlmAgent")) is not None
            ):
                llm[id(call)] = (file, call)

    #: child call id -> parent call id, and each LLM agent's sub-agents:
    #: (call or None when unresolved, mode).
    parent: dict[int, int] = {}
    children: dict[int, list[tuple[ast.Call | None, str | None, str]]] = {}
    for key, (file, call) in llm.items():
        node = _kwarg(call, "sub_agents")
        if node is None:
            continue
        list_file, value = project.value(file, node)
        if not isinstance(value, (ast.List, ast.Tuple)):
            continue
        entries = []
        for element in value.elts:
            if isinstance(element, ast.Starred):
                continue
            child_file, child = project.value(list_file, element)
            label = _unparse(element) or "?"
            if isinstance(child, ast.Call) and project.function(child_file, child.func) is None:
                name = _literal(_kwarg(child, "name"))
                if isinstance(element, ast.Call) and isinstance(name, str):
                    label = name
                entries.append((child, _mode_of(child, project, child_file), label))
                parent.setdefault(id(child), key)
            else:
                entries.append((None, "", label))  # a factory or an import: mode unknown, default
        children[key] = entries

    def label(call: ast.Call) -> str:
        name = _literal(_kwarg(call, "name"))
        head = _name_of(call.func) or "Agent"
        return f"{head} {name!r}" if isinstance(name, str) else f"{head}(...)"

    def model_of(key: int, depth: int = 0) -> tuple[str | None, bool]:
        file, call = llm[key]
        node = _kwarg(call, "model")
        if node is not None:
            return _model_expr_id(project, file, node, env_model)
        if any(kw.arg is None for kw in call.keywords):
            return None, False
        up = parent.get(key)
        if up is not None and up in llm and depth < 32:
            return model_of(up, depth + 1)
        return None, False  # ADK's default model differs by release

    def verdict(model: str | None) -> str | None:
        """Why the model cannot take search plus function calling here, or None."""
        generation = gemini_generation(model)
        if generation == "pre3":
            return (
                "Gemini models before 3 cannot combine built-in search with function calling, "
                "on every ADK version"
            )
        if generation == "alias" and not alias_fixed:
            return (
                f"through ADK 2.17.0 an unnumbered alias counts as older than Gemini 3; "
                f"2.17.1 (`{GEMINI_ALIAS_COMMIT}`) counts it as current"
            )
        if generation in ("alias", "current") and not gemini3_fixed:
            return (
                f"before ADK {SEARCH_GEMINI3_SINCE} (`{SEARCH_GEMINI3_COMMIT}`) the check "
                "ignores the model, so every model fails it"
            )
        return None

    findings: list[Finding] = []
    flagged: set[int] = set()
    for key, (file, call) in llm.items():
        searches = _search_tools(project, file, _kwarg(call, "tools"))
        if not searches:
            continue
        agent_model, readable = model_of(key)
        targets = [
            entry
            for entry in children.get(key, [])
            if entry[1] is not None and entry[1] not in DELEGATED_MODES
        ]
        for cls, element, own_model in searches:
            model = own_model or agent_model
            if not model or (not own_model and not readable):
                continue
            why = verdict(model)
            if why is None:
                continue
            tool = f"{cls}(...)" if isinstance(element, ast.Call) else (_unparse(element) or cls)
            if targets:
                flagged.add(key)
                names = ", ".join(f"`{entry[2]}`" for entry in targets)
                findings.append(
                    Finding(
                        id="AGT099",
                        severity="error",
                        area="tool",
                        message=(
                            f"{label(call)} has `{tool}` and transfer-target sub-agents "
                            f"({names}) on `{model}`: ADK raises `ValueError: Agent ... has "
                            f"sub-agent transfer targets but is configured with {cls}` on the "
                            f"agent's first turn, before any model call; {why} (runner {runner})"
                        ),
                        path=file,
                        locator=f"line {call.lineno}",
                        fix=SEARCH_TRANSFER_FIX,
                        source=_SRC_SEARCH_TRANSFER,
                    )
                )
                break
            up = parent.get(key)
            if up is None or up not in llm or key in flagged:
                continue
            _, parent_call = llm[up]
            mode = _mode_of(call, project, file)
            if mode is None or mode in DELEGATED_MODES:
                continue
            if (
                _literal_true(project, file, _kwarg(call, "disallow_transfer_to_parent"))
                is not False
            ):
                continue  # True, or unreadable
            findings.append(
                Finding(
                    id="AGT099",
                    severity="info",
                    area="tool",
                    message=(
                        f"{label(call)} has `{tool}` on `{model}` and is a transfer target of "
                        f"{label(parent_call)}: ADK sends it no "
                        "`transfer_to_agent`, without an error, so once the conversation "
                        "reaches it, it cannot hand back to its parent or a sibling; "
                        f"{why} (runner {runner})"
                    ),
                    path=file,
                    locator=f"line {call.lineno}",
                    fix=SEARCH_CHILD_FIX,
                    source=_SRC_SEARCH_TRANSFER,
                )
            )
            break
    return sorted(findings, key=lambda f: (f.path or "", int((f.locator or "line 0").split()[-1])))


# -- AGT100: an agent callback that only sets an event action (through 2.17.1) ---------------

ACTION_ONLY_COMMIT = "9cce97796"
#: Main after 2.17.1 reads 2.17.1 in version.py, so the first release that can
#: carry the fix is 2.17.2; `main` (unparsable) counts as having it.
ACTION_ONLY_FIXED_SINCE = "2.17.2"
AGENT_CALLBACKS = ("before_agent_callback", "after_agent_callback")
ACTION_FIELDS = ("escalate", "transfer_to_agent", "skip_summarization")
_SRC_ACTION_ONLY = (
    "adk-python v2.17.1: agents/base_agent.py (_handle_agent_callbacks: an event only for "
    "content, a state delta or an artifact delta); 9cce97796 (main after 2.17.1); measured "
    "with a LoopAgent on 2.16.1, 2.17.1 and main"
)
ACTION_ONLY_FIX = (
    "also write a state key in the same callback (for example "
    '`callback_context.state["stop_reason"] = "done"`): with a state delta ADK emits the event '
    "and the action with it (measured), or return content; on a runner after 2.17.1 the "
    "action alone is enough"
)
ACTION_ONLY_INFO_FIX = (
    "nothing to change for this runner; to run on 2.17.1 or older as well, also write a state "
    "key in the same callback"
)
_STATE_METHODS = ("update", "setdefault", "pop", "__setitem__", "__delitem__")


def _is_state(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == "state"


def _action_only(function: ast.FunctionDef | ast.AsyncFunctionDef) -> list[tuple[str, int]]:
    """The event actions `function` sets, when it sets nothing else that makes
    ADK emit an event (state, artifacts, returned content); else []."""
    actions: list[tuple[str, int]] = []
    for node in _own_nodes(function):
        if isinstance(node, ast.Return) and not _none_constant(node.value):
            return []
        if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Delete)):
            targets = node.targets if isinstance(node, (ast.Assign, ast.Delete)) else [node.target]
            value = getattr(node, "value", None)
            for target in targets:
                if isinstance(target, ast.Subscript) and _is_state(target.value):
                    return []
                if (
                    isinstance(node, (ast.Assign, ast.AnnAssign))
                    and isinstance(target, ast.Attribute)
                    and target.attr in ACTION_FIELDS
                    and isinstance(target.value, ast.Attribute)
                    and target.value.attr in ("actions", "_event_actions")
                    and not (isinstance(value, ast.Constant) and value.value in (None, False))
                ):
                    actions.append((target.attr, node.lineno))
        elif isinstance(node, ast.Attribute) and node.attr in ("state_delta", "artifact_delta"):
            return []
        elif isinstance(node, ast.Call):
            func = node.func
            if (_name_of(func) or "") in ("save_artifact", "save_artifact_async"):
                return []
            if (
                isinstance(func, ast.Attribute)
                and func.attr in _STATE_METHODS
                and _is_state(func.value)
            ):
                return []
    return actions


def _agent_callback_functions(
    project: _Project,
) -> list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef, str, str]]:
    """Functions bound as `before_agent_callback` / `after_agent_callback`:
    (file, def, which, owner), from an agent keyword (a function or a list of
    them) or a `BasePlugin` subclass method of that name."""
    found: list[tuple[str, Any, str, str]] = []
    seen: set[tuple[int, str]] = set()

    def functions_of(file: str, expr: ast.AST | None) -> list[tuple[str, Any]]:
        value_file, value = project.value(file, expr)
        items = value.elts if isinstance(value, (ast.List, ast.Tuple)) else [value]
        out = []
        for item in items:
            item_file, item = project.value(value_file, item)
            if isinstance(item, ast.Name):
                function = project.function(item_file, item)
                if function is not None:
                    out.append(function)
        return out

    for file, tree in project.trees.items():
        if not _imports_adk(project, file):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for keyword in node.keywords:
                    if keyword.arg not in AGENT_CALLBACKS:
                        continue
                    owner = _call_label(node, _name_of(node.func) or "agent")
                    for function_file, function in functions_of(file, keyword.value):
                        if (id(function), keyword.arg) in seen:
                            continue
                        seen.add((id(function), keyword.arg))
                        found.append((function_file, function, keyword.arg, owner))
            elif isinstance(node, ast.ClassDef):
                if all(project.derives(file, b, ("BasePlugin",)) is None for b in node.bases):
                    continue
                for item in node.body:
                    if (
                        isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                        and item.name in AGENT_CALLBACKS
                        and (id(item), item.name) not in seen
                    ):
                        seen.add((id(item), item.name))
                        found.append((file, item, item.name, f"plugin `{node.name}`"))
    return found


def action_only_callback_findings(
    facts: ModuleFacts, *, adk_version: str | None = None
) -> list[Finding]:
    """AGT100: a before/after agent callback that only sets an event action.

    Through 2.17.1 ADK turns an agent callback into an event only when it
    returned content or changed state or artifacts, so `escalate`,
    `transfer_to_agent` or `skip_summarization` set on their own are dropped
    without an error: a `LoopAgent` runs on to `max_iterations` (measured on
    2.16.1 and 2.17.1; writing a state key as well makes it stop). `9cce97796`
    (main after 2.17.1) emits them. Warn through 2.17.1 and unprobed; info on
    2.17.2+/`main`. A state write through a helper the reader cannot see makes
    this a false positive, so only direct writes count.
    """
    if not any(name.startswith("google.adk") for name in facts.imports):
        return []
    project = _Project(_parse_files(facts.files))
    fixed = runner_at_least(adk_version, ACTION_ONLY_FIXED_SINCE, unprobed=False)
    runner = adk_version or "not probed, so written for the 2.17 target"
    findings: list[Finding] = []
    for file, function, which, owner in _agent_callback_functions(project):
        actions = _action_only(function)
        if not actions:
            continue
        fields = ", ".join(f"`actions.{name}`" for name in dict.fromkeys(a for a, _ in actions))
        if owner.startswith("plugin `"):
            who = f"plugin `{owner[len('plugin `') : -1]}.{function.name}` sets only {fields}"
        else:
            who = f"`{function.name}` ({which} of {owner}) sets only {fields}"
        escalates = any(name == "escalate" for name, _ in actions)
        if fixed:
            severity, fix = "info", ACTION_ONLY_INFO_FIX
            message = (
                f"{who}, without a state write or returned content: from `{ACTION_ONLY_COMMIT}` "
                "(main after 2.17.1) ADK emits such an action as its own event; through ADK "
                "2.17.1 it was dropped"
            )
            if which == "before_agent_callback" and escalates:
                message += (
                    ". An `escalate` from a before-agent callback still lets the agent run once"
                )
        else:
            severity, fix = "warn", ACTION_ONLY_FIX
            message = (
                f"{who}, without a state write or returned content: through ADK 2.17.1 an "
                "agent callback becomes an event only when it returns content or changes state "
                "or artifacts, so the action is dropped without an error"
            )
            if escalates:
                message += (
                    ": an `escalate` meant to end a `LoopAgent` does not, and the loop runs on "
                    "to `max_iterations` (measured on 2.16.1 and 2.17.1: four model calls "
                    "instead of one)"
                )
            message += f". `{ACTION_ONLY_COMMIT}` (main after 2.17.1) emits it"
        findings.append(
            Finding(
                id="AGT100",
                severity=severity,
                area="agent",
                message=f"{message} (runner {runner})",
                path=file,
                locator=f"line {actions[0][1]}",
                fix=fix,
                source=_SRC_ACTION_ONLY,
            )
        )
    return sorted(findings, key=lambda f: (f.path or "", int((f.locator or "line 0").split()[-1])))


# -- AGT101: `RetryConfig(exceptions=...)` that is not a collection --------------------------

RETRY_EXCEPTIONS_COMMIT = "0b1ab1175"
RETRY_EXCEPTIONS_FIXED_SINCE = "2.17.2"
_SRC_RETRY_EXCEPTIONS = (
    "adk-python v2.17.1: workflow/_retry_config.py (_normalize_exceptions iterates the value; "
    "same since 2.9.0); 0b1ab1175 (main after 2.17.1) rejects bare strings and non-collections; "
    "measured on 2.16.1, 2.17.1 and main"
)
RETRY_EXCEPTIONS_FIX = (
    'pass a list: `exceptions=["TimeoutError"]` or `exceptions=[TimeoutError]` (a one-element '
    'tuple needs its comma: `("TimeoutError",)`)'
)
_BUILTIN_EXCEPTIONS = frozenset(
    name
    for name in dir(builtins)
    if isinstance(getattr(builtins, name), type)
    and issubclass(getattr(builtins, name), BaseException)
)


def _exception_class(project: _Project, file: str, node: ast.AST, _depth: int = 0) -> bool:
    """Is a bare name or attribute clearly an exception class? A builtin
    exception, a name ending in `Error` / `Exception`, or a project class that
    derives from one."""
    name = _name_of(node) or ""
    if name in _BUILTIN_EXCEPTIONS or name.endswith(("Error", "Exception")):
        return True
    if not isinstance(node, ast.Name) or _depth > 8:
        return False
    for _, cls in project.classes.get(name, []):
        if any(_exception_class(project, file, base, _depth + 1) for base in cls.bases):
            return True
    return False


def retry_exception_findings(
    facts: ModuleFacts, *, adk_version: str | None = None
) -> list[Finding]:
    """AGT101: `RetryConfig(exceptions=...)` given a string, a class or a dict.

    `RetryConfig` iterates `exceptions`. A string is split into characters
    through 2.17.1, so no exception name matches and the node is never retried
    (warn; `ValidationError` from `0b1ab1175`, main after 2.17.1: error). A
    bare exception class raises `TypeError: 'type' object is not iterable`
    through 2.17.1 and `ValidationError` on main (error on every version). A
    dict works by accident through 2.17.1, its keys being the names (info), and
    is rejected on main (error). A variable or a call is not judged.
    """
    if not any(name.startswith("google.adk") for name in facts.imports):
        return []
    project = _Project(_parse_files(facts.files))
    fixed = runner_at_least(adk_version, RETRY_EXCEPTIONS_FIXED_SINCE, unprobed=False)
    runner = adk_version or "not probed, so written for the 2.17 target"
    findings: list[Finding] = []
    for file, tree in project.trees.items():
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call) or not _is_adk_ref(
                project, file, call.func, ("RetryConfig",)
            ):
                continue
            node = _kwarg(call, "exceptions")
            if node is None:
                continue
            value_file, value = project.value(file, node)
            shown = _unparse(node) or "..."
            if len(shown) > 60:
                shown = shown[:57] + "..."
            who = f"`RetryConfig(exceptions={shown})`"
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                chars = ", ".join(repr(c) for c in value.value[:3])
                if fixed:
                    severity = "error"
                    message = (
                        f"{who} passes a string, not a list: from `{RETRY_EXCEPTIONS_COMMIT}` "
                        "(main after 2.17.1) building it raises `ValidationError`. Through "
                        "ADK 2.17.1 it was split into characters and never matched"
                    )
                else:
                    severity = "warn"
                    message = (
                        f"{who} passes a string, not a list: through ADK 2.17.1 it is split "
                        f"into characters ([{chars}, ...]), so no exception name matches and the "
                        "node is never retried, without an error (measured on 2.16.1 and 2.17.1 with "
                        '`exceptions="TimeoutError"`). '
                        f"`{RETRY_EXCEPTIONS_COMMIT}` (main after 2.17.1) raises `ValidationError`"
                    )
            elif isinstance(value, ast.Dict):
                if fixed:
                    severity = "error"
                    message = (
                        f"{who} passes a dict: from `{RETRY_EXCEPTIONS_COMMIT}` (main after "
                        "2.17.1) building it raises `ValidationError`. Through ADK 2.17.1 "
                        "its keys were taken as the exception names"
                    )
                else:
                    severity = "info"
                    message = (
                        f"{who} passes a dict: through ADK 2.17.1 its keys are taken as the "
                        f"exception names, which works by accident; `{RETRY_EXCEPTIONS_COMMIT}` "
                        "(main after 2.17.1) raises `ValidationError` for it"
                    )
            elif isinstance(value, (ast.Name, ast.Attribute)) and _exception_class(
                project, value_file, value
            ):
                severity = "error"
                message = (
                    f"{who} passes the class itself, not a list: building it raises "
                    "`TypeError: 'type' object is not iterable` through ADK 2.17.1 and "
                    f"`ValidationError` from `{RETRY_EXCEPTIONS_COMMIT}` (main after 2.17.1), "
                    "so the module fails to load"
                )
            else:
                continue
            findings.append(
                Finding(
                    id="AGT101",
                    severity=severity,
                    area="agent",
                    message=f"{message} (runner {runner})",
                    path=file,
                    locator=f"line {call.lineno}",
                    fix=RETRY_EXCEPTIONS_FIX,
                    source=_SRC_RETRY_EXCEPTIONS,
                )
            )
    return sorted(findings, key=lambda f: (f.path or "", int((f.locator or "line 0").split()[-1])))


# -- AGT102: a tool that takes the caller's identity from the model (heuristic) ----------------

CALLER_ID_PARAMS = ("user_id", "account_id", "tenant_id", "customer_id")
_SRC_CALLER_ID = (
    "Bobby Power, Google Cloud Blog, 2026-12-18, 'From 24 hours to 6 seconds: Support agents "
    "with ADK and Cloud SQL' (identity from ToolContext); adk-python: agents/readonly_context.py "
    "(user_id), tools/tool_context.py"
)
CALLER_ID_FIX = (
    "if the value identifies the caller, drop the parameter and read it in the tool from "
    "`tool_context` (`tool_context.user_id`, or a key the app put in `tool_context.state`); if "
    "the tool looks up other people on purpose (an admin or support lookup), keep it and check "
    "inside the tool that the caller may see that record"
)


def caller_id_param_findings(facts: ModuleFacts) -> list[Finding]:
    """AGT102 (heuristic, info): a bound function tool with a parameter named
    `user_id`, `account_id`, `tenant_id` or `customer_id`. The model fills
    every tool argument, so a prompt can name someone else's id. One finding
    per tool."""
    findings: list[Finding] = []
    for name in sorted(facts.bound_tool_names):
        binding = resolve_tool(facts, name)
        if binding.status != "defined" or binding.spec is None:
            continue
        tool = binding.spec
        params = [p.name for p in tool.schema_params if p.name in CALLER_ID_PARAMS]
        if not params:
            continue
        listed = ", ".join(f"`{p}`" for p in params)
        findings.append(
            Finding(
                id="AGT102",
                severity="info",
                area="tool",
                message=(
                    f"tool {tool.name!r} takes {listed} as {'an argument' if len(params) == 1 else 'arguments'}, "
                    "and the model fills every tool argument: a user can ask for someone else's "
                    "record by naming their id, and the tool cannot tell"
                ),
                path=tool.file,
                locator=f"line {tool.lineno}",
                fix=CALLER_ID_FIX,
                source=_SRC_CALLER_ID,
            )
        )
    return findings


# -- CFG081 (eval_config.py): a before_agent_callback that answers ------------------------------

CONTENT_CALLS = ("Content", "ModelContent", "UserContent")


def _returns_content(function: ast.FunctionDef | ast.AsyncFunctionDef) -> int | None:
    """The line of a `return types.Content(...)` (or `ModelContent(...)`, or a
    local name bound to one) in `function`, else None."""
    bound: set[str] = set()
    nodes = list(_own_nodes(function))
    for node in nodes:
        if (
            isinstance(node, ast.Assign)
            and isinstance(node.value, ast.Call)
            and _name_of(node.value.func) in CONTENT_CALLS
        ):
            bound.update(t.id for t in node.targets if isinstance(t, ast.Name))
    for node in sorted((n for n in nodes if isinstance(n, ast.Return)), key=lambda n: n.lineno):
        value = node.value
        if isinstance(value, ast.Call) and _name_of(value.func) in CONTENT_CALLS:
            return node.lineno
        if isinstance(value, ast.Name) and value.id in bound:
            return node.lineno
    return None


def before_agent_reply_callbacks(facts: ModuleFacts) -> list[tuple[str, str, str, int]]:
    """`before_agent_callback`s (agent keyword or plugin method) that can return
    content: (file, function, owner, line of the return)."""
    if not any(name.startswith("google.adk") for name in facts.imports):
        return []
    project = _Project(_parse_files(facts.files))
    found = []
    for file, function, which, owner in _agent_callback_functions(project):
        if which != "before_agent_callback":
            continue
        line = _returns_content(function)
        if line is not None:
            found.append((file, function.name, owner, line))
    return sorted(found)
