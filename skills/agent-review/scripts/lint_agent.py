#!/usr/bin/env python3
"""Review an ADK agent's source without running it.

Everything here is read from the syntax tree, so a broken dependency, a missing
virtualenv or a side effect at import time cannot affect the review, and it works
on a project you cannot yet run.

Fourteen dimensions:

1. loader and naming — will ADK find and accept this agent
2. model policy — deprecated ids, preview ids, hardcoded ids; a
   `generate_content_config` `max_output_tokens` under 1,024 on a thinking model
   (Gemini 2.5+, 3.x, the `-latest` aliases) that does not turn thinking off (AGT084);
   thoughts in the response (`include_thoughts=True`, a `PlanReActPlanner`, a
   `RemoteA2aAgent`) while an eval config grades it with an LLM judge
   (`final_response_match_v2`, `rubric_based_*`, `hallucinations_v1`,
   `per_turn_user_simulator_quality_v1`, `response_evaluation_score`,
   `safety_v1`) (AGT087: warn through 2.14.1, where the judge reads the thoughts
   as part of the answer; info from 2.15.0 or unprobed, and info when the
   project has no eval config yet); `temperature` / `top_p` / `top_k` in the
   `generate_content_config` of a Claude model (`model="claude-..."`,
   `Claude(...)`, `AnthropicLlm(...)`; not `LiteLlm`) (AGT090: error on 2.15.0
   and older, where anthropic 1.0+ raises `TypeError` on every request; warn
   from 2.15.1, on `main` or unprobed, where they are dropped with a
   UserWarning on anthropic 2.x, `debf43da4`; info when thinking or effort is
   also on, which drops them on every version)
3. agent configuration — the kwargs that raise at construction, including
   `max_parallel_workers=` on an LlmAgent/Agent (AGT085: error through 2.14.1,
   where the field does not exist; from 2.15.0, on `main` or unprobed, an error
   only for a value below 1 or a missing `parallel_worker=True`);
   `retry_config` assigned to a `Workflow` after it is built (`wf.retry_config =
   ...`, `setattr`, or `self.retry_config = ...` in a `Workflow` subclass,
   e.g. in `model_post_init`) (AGT091: error from 2.16.0, on `main` or
   unprobed, where the field is frozen and pydantic raises `ValidationError`,
   `f04b5fe42`; info on 2.15.1 or earlier, where it works until the upgrade);
   a graph handed to a `Workflow` (`graph=`, `model_copy(update={"graph":
   ...})`) without `validate_graph()` (AGT093: through 2.16.1 a warning when
   the workflow is nested in another one, which then gets None instead of its
   output, else an info; from 2.17.0, on `main` or unprobed, `2fbd38dfb`, an
   info about the validation); `node(X, auth_config=...)` /
   `build_node(X, ...)` where X is already a node (a `FunctionNode`, an `@node`
   function, an `LlmAgent`) or a tool (AGT095: warn through 2.16.1, where the
   config is dropped; error from 2.17.0, on `main` or unprobed, `137176d22`,
   where it raises, except a FunctionNode with `rerun_on_resume=True`; a plain
   function is never flagged); `OpenAIDecisionsClassifier` /
   `TypesafeClassifier` from `google.adk.labs.classifiers` (AGT096: error on
   every version, ImportError); `ClassifierNode(questions=, route_question=,
   route_fn=, routes=)` and `GeminiDecisionsClassifier(vertexai=, project=,
   location=, credentials=, api_version=)` (AGT097, 2.17.0 arguments: through
   2.16.1 an error for `questions=` without `question=`, else a warning, the
   arguments being dropped; from 2.17.0, on `main` or unprobed an error only
   for those arguments next to `question=`, which raises there); a
   `before_agent_callback` / `after_agent_callback` (agent keyword, list, or
   `BasePlugin` method) that only sets `actions.escalate`,
   `actions.transfer_to_agent` or `actions.skip_summarization`, with no state
   write and no returned content (AGT100: warn through 2.17.1 or unprobed,
   where the action is dropped and a `LoopAgent` runs to `max_iterations`;
   info from 2.17.2 or on `main`, `9cce97796`); `RetryConfig(exceptions=...)`
   given a string (AGT101: warn through 2.17.1 or unprobed, split into
   characters and never retried; error from 2.17.2 or on `main`,
   `0b1ab1175`), a bare exception class (error on every version) or a dict
   (info through 2.17.1 or unprobed, error from 2.17.2 or on `main`)
4. tool contracts — docstrings, type hints, return shapes, raising versus
   returning; an Enum-annotated parameter used as a string (AGT086: compared
   with a string literal, looked up in a string-keyed dict, matched against
   string cases, `json.dumps`-ed or given a str method on a plain `Enum`: error
   from 2.14.0 or unprobed, where the tool receives the member; info on 2.13.0
   and earlier; `str()` / an f-string of any non-StrEnum member: info); an
   `McpInstructionProvider(...)` without `arguments=` (AGT089 info from 2.15.0
   or unprobed, where the provider no longer fills prompt arguments from
   `session.state`, `889ddd313`; nothing on 2.14.1 or earlier); a gate that
   fails open (AGT098, heuristic info, every version): a `require_confirmation=`
   function whose `except` handler answers False / None, or a
   `before_tool_callback` (agent or plugin) whose `try` returns a blocking
   response and whose handler returns None; `google_search` /
   `GoogleSearchTool(...)` / `VertexAiSearchTool(...)` without
   `bypass_multi_tools_limit=True`, or `EnterpriseWebSearchTool`, on an
   `LlmAgent` with transfer-target sub-agents (AGT099: error, ADK raises
   ValueError on the first turn, on every version for a Gemini 1.x/2.x id or
   `gemini-pro` / `gemini-exp-*` / `gemini-live-2.5-*`, and for a `-latest`
   alias on 2.17.0 or earlier; nothing for the aliases on 2.17.1, `main` or
   unprobed, `8921b94f3`, nor for Gemini 3+ from 2.12.0; info for such a search
   agent that is a transfer target of an `LlmAgent` and gets no
   `transfer_to_agent`); a tool parameter named `user_id`, `account_id`,
   `tenant_id` or `customer_id` (AGT102, heuristic info, every version: the
   model fills it, so read the caller from `tool_context`)
5. state — writes that never persist
6. App wiring — plugins, caching, resumability reach a run through an App;
   a cached prefix that changes per request (AGT060), a large uncached
   instruction (AGT061), an out-of-range ContextCacheConfig (AGT062), caching
   with eval cases that each make one model request (AGT063), a cached prefix
   too small to engage (AGT067), private plugin imports (AGT065); a plugin
   order that silently skips callbacks (AGT092, through 2.16.1; nothing from
   2.17.0, on `main` or unprobed, `372c89a1a`): `MultimodalToolResultsPlugin` before a
   plugin with `after_tool_callback`, or with an agent that sets its own (warn;
   info when the later plugin cannot be read), `SaveFilesAsArtifactsPlugin`
   before a plugin with `on_user_message_callback` (info: only without an
   artifact service)
7. ADK 2.x drift — deprecated workflow shells, `global_instruction`, YAML config
8. environment — backend configured, model id available
9. eval readiness — does the instruction have branches a case can cover; an
   `EvalSetResultsManager` subclass whose `save_eval_set_result` takes neither
   `multi_run_case_summaries` nor `**kwargs` (AGT094: error on 2.15.0-2.16.1,
   where a multi-run eval ends in `TypeError` after its last run; info from
   2.17.0, on `main` or unprobed, `0d3e18583`; nothing before 2.15.0). This one reads every
   Python file of the project, `tests/` included, not only the agent package
10. blocking calls — synchronous work that freezes the event loop
11. skills — what a `SkillToolset` registers (inline `models.Skill`,
    `load_skill_from_dir`, `load_skills_from_dir`): frontmatter ADK rejects
    (AGT070), an oversized body (AGT071), an instruction that repeats a skill
    (AGT072), a description too short to activate on (AGT073), lifecycle modes
    without ADK_ENABLE_SKILL_LIFECYCLE (AGT074), max_active_skills < 1 (AGT075),
    two skills on one agent whose descriptions use mostly the same words
    (AGT083: Jaccard >= 0.5 or containment >= 0.8, shorter one >= 4 words)
12. context — an EventsCompactionConfig ADK rejects (AGT076), long eval
    conversations with no compaction (AGT077), a transfer target that reads the
    whole history (AGT078), a tool returning a large inline blob (AGT079),
    memory tools (`load_memory`, `preload_memory`) in an agent wrapped as an
    `AgentTool` (AGT082: through 2.13.0 the AgentTool gets a fresh, empty memory
    service; warn with `--adk-version` 2.13.0 or earlier, info from 2.14.0 or
    unprobed), stale task markers in text the agent reads (AGT088 info: a
    `TODO(` / `FIXME(` / `XXX(` with a bug reference or a bare `TODO:` /
    `FIXME:` line in an instruction, a bug-referencing marker in a loaded
    skill's SKILL.md or references)
13. state keys — an instruction placeholder `{key}` that no tool, callback,
    `output_key`, evalset `session_input.state` or `initial_state.json` ever
    writes (AGT080: ADK raises KeyError when it builds the instruction); agent
    names shared anywhere in the tree (AGT015: ADK 2.13 warns for siblings,
    cousins and ancestor/descendant clashes)
14. streaming tools — an `async def` tool with `yield` reached outside
    `run_live` (AGT081): warn on a text model (2.12+ aborts on the second
    `yield`, 2.9.2 never runs the body), info on a live model whose evals have
    no `live_model_config`

Report only. It never edits.

    lint_agent.py <agent-dir> [--format json|md] [--strict] [--adk-version V]

Version-aware ids: AGT074, AGT082, AGT085, AGT086, AGT087, AGT089, AGT090, AGT091,
AGT092, AGT093, AGT094, AGT095, AGT097, AGT099, AGT100, AGT101. A two-part version is its `.0` release
(2.17 = 2.17.0). Without `--adk-version` the review is written for the 2.17
target, which the `==2.17.*` pin installs as 2.17.1. A git build of main also
reports 2.17.1 and is reviewed like the release; pass `--adk-version main` for
what main has fixed after 2.17.1.

Exit codes: 0 clean, 1 findings, 2 no agent found.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from adk_skills.coverage import branch_count, extract_sop_rules
from adk_skills.env import classify_model_id, detect_backend, dotenv_flag, dotenv_value
from adk_skills.eval_config import load_config
from adk_skills.evalset import load_evalset
from adk_skills.layout import detect_layout, project_python_files
from adk_skills.report import EXIT_FINDINGS, EXIT_OK, EXIT_USAGE, GapReport
from adk_skills.tools_ast import (
    LLM_AGENT_CALLS,
    action_only_callback_findings,
    agent_tool_memory_findings,
    cache_suite_findings,
    caller_id_param_findings,
    classifier_argument_findings,
    classifier_import_findings,
    claude_sampling_findings,
    compaction_suite_findings,
    enum_tool_arg_findings,
    eval_results_manager_findings,
    extract_module,
    fail_open_gate_findings,
    mcp_prompt_argument_findings,
    node_auth_findings,
    parallel_worker_findings,
    plugin_order_findings,
    retry_exception_findings,
    search_transfer_findings,
    skill_lifecycle_findings,
    stale_marker_findings,
    state_placeholder_findings,
    streaming_tool_findings,
    thought_grading_findings,
    workflow_graph_findings,
    workflow_retry_findings,
)


def _cache_config(facts) -> dict | None:
    """The exported App's ContextCacheConfig kwargs; `{}` for an unreadable one."""
    app = next((a for a in facts.apps if a.context_cache_set), None)
    if app is None:
        return None
    return dict(app.context_cache_config or {})


def _compaction_config(facts) -> dict | None:
    """The exported App's EventsCompactionConfig kwargs; `{}` for an unreadable one."""
    app = next((a for a in facts.apps if a.events_compaction_set), None)
    if app is None:
        return None
    return dict(app.events_compaction_config or {})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("path", nargs="?", default=".", help="agent directory or project root")
    parser.add_argument("--format", choices=("json", "md"), default="md")
    parser.add_argument("--json", action="store_const", const="json", dest="format")
    parser.add_argument("--strict", action="store_true", help="treat warnings as failures")
    parser.add_argument("--no-backend", action="store_true", help="skip the .env checks")
    parser.add_argument(
        "--adk-version",
        help=(
            "the ADK release the agent runs on, when known (e.g. 2.9.2, "
            "2.13.0, 2.14.1, 2.15.0, 2.15.1, 2.16.1, 2.17.0, 2.17.1, main); AGT074 then says when SkillLifecycleConfig "
            "does not exist yet, 2.13.0 or earlier turns AGT082 into a warning "
            "and AGT086 into an info, and 2.15.0 or later (or main, or no "
            "version: the 2.17 target) relaxes AGT085, turns AGT087 into an "
            "info and enables AGT089; 2.14.1 or earlier keeps AGT085's error "
            "and AGT087's warning and silences AGT089; AGT090 is an error "
            "on 2.15.0 or earlier and a warning from 2.15.1 (or main, or "
            "no version); AGT091 is an error from 2.16.0 (or main, or no "
            "version) and an info on 2.15.1 or earlier; AGT092, AGT093, "
            "AGT094 and AGT095 describe bugs live through 2.16.1 and fixed in 2.17.0: "
            "2.17.0 (or main, or no version) silences AGT092, turns AGT093 and AGT094 "
            "into an info and AGT095 into an error, and AGT094 starts at 2.15.0; AGT097 "
            "reports 2.17.0 classifier arguments through 2.16.1, and from 2.17.0 (or "
            "main, or no version) only those that raise next to question=; AGT099 "
            "(search tool next to transfer targets) is an error for a -latest alias "
            "only on 2.17.0 or earlier; AGT100 is a warning through 2.17.1 (or no "
            "version) and an info from 2.17.2 or main; AGT101 string exceptions warn "
            "through 2.17.1 (or no version) and are an error from 2.17.2 or main"
        ),
    )
    args = parser.parse_args(argv)

    target = Path(args.path)
    if not target.exists():
        print(f"error: {target} does not exist", file=sys.stderr)
        return EXIT_USAGE

    layout = detect_layout(target)
    if not layout.agent_dir:
        message = f"error: no ADK agent under {target}"
        if layout.sibling_agents:
            message += f"; found {len(layout.sibling_agents)} agents, pick one"
        else:
            message += " (expected agent.py, a loadable __init__.py, <name>.py or root_agent.yaml)"
        print(message, file=sys.stderr)
        return EXIT_USAGE

    report = GapReport(subject=str(target), skill="agent-review")

    if layout.style == "yaml":
        report.add(
            "AGT050",
            "warn",
            "agent",
            "this is a YAML config agent: the feature flag is stable from 2.13; the "
            "YAML loader prints an [EXPERIMENTAL] warning through 2.13.0 (2.14.0 drops "
            "it) and the config classes are deprecated (`LlmAgentConfig is deprecated` "
            "is a DeprecationWarning on 2.14.0 too)",
            path=layout.agent_module_file,
            fix=(
                "migrate to a Python agent; `adk create` still offers YAML, but the "
                "config classes behind it are deprecated (AgentConfig, LlmAgentConfig). "
                "ADK_SUPPRESS_EXPERIMENTAL_FEATURE_WARNINGS=1 silences the loader "
                "warning through 2.13.0; nothing silences the DeprecationWarning"
            ),
            source="adk-python: agents/config_agent_utils.py",
        )
        report.discovered = {"layout": layout.style, "agent_dir": layout.agent_dir}
        print(report.render(args.format))
        return EXIT_FINDINGS

    facts = extract_module(layout.agent_dir)
    agent = facts.root_agent()

    report.extend(facts.findings)
    for error in facts.syntax_errors:
        report.add("AGT000", "error", "agent", f"could not parse: {error}")

    # 1. loader and naming
    exports = layout.exports
    if exports and not exports.loadable:
        report.add(
            "AGT051",
            "error",
            "agent",
            "nothing loadable is exported: ADK looks for `app`, then `root_agent`, "
            "then `get_agent_async`",
            path=layout.agent_module_file,
            source="adk-python: cli/utils/agent_loader.py",
        )
    mismatch = layout.app_name_mismatch()
    if mismatch:
        declared, directory = mismatch
        report.add(
            "ENV013",
            "warn",
            "agent",
            f'App(name="{declared}") does not match the agent directory "{directory}"',
            path=layout.agent_module_file,
            fix=(
                f'`app:` state, memory and the results file all use "{directory}"; '
                "rename one so the two agree"
            ),
            source="adk-python: runners.py",
        )
    name_finding = layout.app_dir_name_finding() if layout.is_agent else None
    if name_finding:
        report.add(**name_finding)

    # 9. eval readiness
    rules = extract_sop_rules(agent.spec_text if agent else None, facts.bound_tool_names)
    branches = branch_count(rules)
    dynamic = bool(agent and getattr(agent, "instruction_is_dynamic", False))
    llm_root = bool(agent and agent.call in LLM_AGENT_CALLS)
    if dynamic:
        report.add(
            "AGT054",
            "info",
            "agent",
            "the instruction is built at runtime (an InstructionProvider); rule "
            "coverage cannot be read statically",
            path=agent.file,
        )
    elif llm_root and (agent.has_instruction or agent.has_static_instruction) and not rules:
        report.add(
            "AGT052",
            "warn",
            "agent",
            "the instruction contains no testable rule",
            path=agent.file,
            fix=(
                "state the order of operations and the refusals explicitly; each one "
                "becomes an eval case and a restraint rubric"
            ),
        )
    elif llm_root and branches == 0 and rules:
        report.add(
            "AGT053",
            "info",
            "agent",
            "the instruction has no conditional or prohibition, so there is only one path to test",
            path=agent.file,
            fix="if the agent should ever refuse, say so in the instruction",
        )

    # 3. agent configuration: max_parallel_workers is not an LlmAgent field through 2.14.1
    report.extend(parallel_worker_findings(facts, adk_version=args.adk_version))
    # 3. agent configuration: Workflow.retry_config is frozen from 2.16.0
    report.extend(workflow_retry_findings(facts, adk_version=args.adk_version))
    # 3. agent configuration: Workflow(graph=...) is never validated through 2.16.1
    report.extend(workflow_graph_findings(facts, adk_version=args.adk_version))
    # 6. App wiring: a plugin that ends the callback chain through 2.16.1
    report.extend(plugin_order_findings(facts, adk_version=args.adk_version))
    # 3. agent configuration: auth_config on node()/build_node() of a node, dropped through 2.16.1
    report.extend(node_auth_findings(facts, adk_version=args.adk_version))
    # 3. agent configuration: classifiers from the wrong module, main-only classifier arguments
    report.extend(classifier_import_findings(facts))
    report.extend(classifier_argument_findings(facts, adk_version=args.adk_version))
    # 4. tool contracts: a confirmation predicate or before_tool_callback that fails open
    report.extend(fail_open_gate_findings(facts))
    # 4. tool contracts: a search tool next to transfer targets on a pre-Gemini-3 model
    report.extend(
        search_transfer_findings(
            facts,
            adk_version=args.adk_version,
            env_model=dotenv_value(layout.agent_dir, "MODEL_NAME"),
        )
    )
    # 3. agent configuration: an agent callback that only sets an event action
    report.extend(action_only_callback_findings(facts, adk_version=args.adk_version))
    # 3. agent configuration: RetryConfig(exceptions=...) that is not a collection
    report.extend(retry_exception_findings(facts, adk_version=args.adk_version))
    # 4. tool contracts: a tool parameter that names the caller (heuristic)
    report.extend(caller_id_param_findings(facts))
    # 9. eval readiness: three-argument results managers (in tests/ as a rule)
    report.extend(
        eval_results_manager_findings(project_python_files(layout), adk_version=args.adk_version)
    )
    # 4. tool contracts: Enum-annotated parameters arrive as members from 2.14.0
    report.extend(
        enum_tool_arg_findings(
            facts,
            adk_version=args.adk_version,
            arg_validation=dotenv_flag(layout.agent_dir, "ADK_ENABLE_FUNCTION_TOOL_ARG_VALIDATION"),
        )
    )
    # 6. caching against the suite: a cache only shows up from turn two
    docs = [load_evalset(path).doc for path in layout.evalsets]
    report.extend(cache_suite_findings(facts, docs))
    # 12. context: long conversations want compaction
    report.extend(compaction_suite_findings(facts, docs))
    # 12. context: memory tools inside an AgentTool search an empty store through 2.13.0
    report.extend(agent_tool_memory_findings(facts, adk_version=args.adk_version))
    # 12. context: stale task markers in instructions and loaded skills
    report.extend(stale_marker_findings(facts))
    # 4. tool contracts: MCP prompt arguments no longer come from session state from 2.15.0
    report.extend(mcp_prompt_argument_findings(facts, adk_version=args.adk_version))
    # 2. models: Claude sampling settings raise (<= 2.15.0) or are dropped (2.15.1+)
    report.extend(claude_sampling_findings(facts, adk_version=args.adk_version))
    # 13. state keys: a required placeholder nothing writes raises KeyError
    report.extend(state_placeholder_findings(facts, docs, layout.agent_dir))
    # 11. skills: lifecycle modes lean on an experimental flag for unload_skill
    report.extend(
        skill_lifecycle_findings(
            facts,
            env_enabled=dotenv_flag(layout.agent_dir, "ADK_ENABLE_SKILL_LIFECYCLE"),
            adk_version=args.adk_version,
        )
    )

    # 14. streaming tools: an async generator streams only under run_live
    loaded_configs = [load_config(path) for path in layout.configs]
    configs = [loaded.doc for loaded in loaded_configs]
    report.extend(
        streaming_tool_findings(
            facts, configs, env_model=dotenv_value(layout.agent_dir, "MODEL_NAME")
        )
    )
    # 2. model policy: thoughts in the response, graded by an LLM judge through 2.14.1
    report.extend(thought_grading_findings(facts, loaded_configs, adk_version=args.adk_version))

    if not layout.evalsets:
        report.add_gap(
            "GAP-EVALSET",
            "No evalset",
            "nothing states what this agent is supposed to do",
            "write the first cases with /adk:eval-create",
        )

    # 8. environment
    backend = None
    if not args.no_backend:
        backend = detect_backend(layout.agent_dir)
        if backend.backend == "unknown":
            report.add(
                "ENV003",
                "warn",
                "environment",
                "no GenAI backend configured for this agent",
                fix=(
                    "set GOOGLE_GENAI_USE_VERTEXAI=TRUE with GOOGLE_CLOUD_PROJECT and "
                    "GOOGLE_CLOUD_LOCATION in the agent's .env, or GOOGLE_API_KEY; an AnthropicLlm "
                    "model reads ANTHROPIC_API_KEY, Claude on Vertex AI needs "
                    "GOOGLE_CLOUD_PROJECT and GOOGLE_CLOUD_LOCATION"
                ),
            )
        elif backend.missing:
            report.add(
                "ENV004",
                "error",
                "environment",
                f"backend is {backend.backend} but missing: {', '.join(backend.missing)}",
                fix="add the missing variables to the agent's .env",
            )
        if agent and agent.model_from_env and not backend.model_name:
            report.add(
                "ENV006",
                "info",
                "environment",
                "the agent reads its model from the environment, and MODEL_NAME is not "
                "set here, so the code default applies",
                fix="set MODEL_NAME in .env to be explicit",
            )

    report.discovered = {
        "layout": layout.style,
        "agent_dir": layout.agent_dir,
        "export": exports.preferred_export if exports else None,
        "agent": agent.name if agent else None,
        "agent_type": agent.call if agent else None,
        # A null `agent`, `model` or empty `tools` means one of two very
        # different things: absent, or unreadable. This says which.
        "agent_unresolved": facts.agent_unresolved,
        "agent_unresolved_reason": facts.agent_unresolved_reason,
        "model": agent.model if agent else None,
        "model_policy": classify_model_id(agent.model) if agent else "unknown",
        "model_from_env": agent.model_from_env if agent else None,
        "tools": sorted(facts.bound_tool_names),
        "tools_unresolved": facts.tools_unresolved,
        "tools_defined_here": sorted(set(facts.tools) & facts.bound_tool_names),
        "opaque_tools": dict(sorted(facts.opaque_tools.items())),
        "pydantic_models": sorted(facts.models),
        "static_instruction_chars": agent.static_instruction_len if agent else 0,
        "static_instruction_dynamic": bool(agent and agent.static_instruction_dynamic),
        "cache_prefix_tokens_estimate": agent.cache_prefix_tokens_estimate if agent else 0,
        "app_exported": facts.app is not None,
        "plugins": facts.app.plugins if facts.app else [],
        "context_cache_config": _cache_config(facts),
        "events_compaction_config": _compaction_config(facts),
        "skills": [skill.to_dict() for skill in facts.skills],
        "skill_toolsets": [
            {
                "var": t.label,
                "discovery_mode": t.discovery_mode or "LAZY",
                "lifecycle_config": t.lifecycle_config,
                "registry": t.registry,
                "skills_unresolved": t.skills_unresolved,
                "unresolved_reason": t.unresolved_reason,
                "tools": t.tool_names,
            }
            for t in facts.skill_toolsets
        ],
        "sop_rules": len(rules),
        "branches": branches,
        "evalsets": len(layout.evalsets),
        "backend": backend.backend if backend else "not checked",
    }

    print(report.render(args.format))
    if report.has_errors():
        return EXIT_FINDINGS
    if args.strict and report.count("warn"):
        return EXIT_FINDINGS
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
