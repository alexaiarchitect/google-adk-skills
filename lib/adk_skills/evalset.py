"""Load, normalize, validate and migrate ADK evalset files.

Strictness is **not** uniform across ADK's eval models, and every difference
below was read off the live 2.9.2 and 2.10.0 models rather than assumed:

============================  ==================  ========================
model                         camelCase aliases   unknown keys
============================  ==================  ========================
``EvalSet`` (top level)       **no**              ignored
``EvalCase``                  yes                 allowed (kept)
``SessionInput``              yes                 allowed (kept)
``Invocation``                yes                 **rejected**
``IntermediateData``          yes                 **rejected**
``InvocationEvents``          yes                 **rejected**
``InvocationEvent``           yes                 ignored (2.10; 2.9 rejected)
``ConversationScenario``      yes                 **rejected**
``Rubric``                    yes                 **rejected**
============================  ==================  ========================

So ``evalSetId``/``evalCases`` at the top level do not parse at all - the
document loads with both required fields missing - while the same camelCase
convention one level down is fine. The canonical shape (snake_case, which is
what the CLI and docs use) is::

    {
      "eval_set_id": "expense_claims",          # ^[a-zA-Z0-9_]+$ when saved
      "name": "Expense claims",
      "description": "...",
      "eval_cases": [
        {
          "eval_id": "happy_claim_within_policy",
          "conversation": [                      # XOR conversation_scenario
            {
              "invocation_id": "inv_1",
              "user_content": {"parts": [{"text": "..."}], "role": "user"},
              "final_response": {"parts": [{"text": "..."}], "role": "model"},
              "intermediate_data": {
                "tool_uses": [{"name": "lookup_policy", "args": {...}}],
                "tool_responses": [],
                "intermediate_responses": []
              }
            }
          ],
          "session_input": {"app_name": "app", "user_id": "evaluator", "state": {}},
          "rubrics": [...]                       # filtered by `type`
        }
      ]
    }

A legacy shape also still loads: a top-level JSON *list* of
``{name, data: [{query, expected_tool_use: [{tool_name, tool_input}], reference}],
initial_session}``. ADK converts it on read and assigns a random eval set id.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Any

from .report import GapReport

#: `local_eval_sets_manager` enforces this when writing an eval set.
EVAL_SET_ID_RE = re.compile(r"^[a-zA-Z0-9_]+$")

#: Subtrees whose keys belong to the user's tools or state, never to ADK.
#: `per_arg_matchers` (an eval config's `tool_parameter_match.args_matcher`) is
#: keyed by the tool's own argument names.
OPAQUE_KEYS = frozenset(
    {
        "args",
        "state",
        "response",
        "final_session_state",
        "metadata",
        "labels",
        "environment_data",
        "custom_metadata",
        "per_arg_matchers",
    }
)

#: Structural fields, snake_case. `EvalSet` is a plain BaseModel, so extras are
#: dropped silently: a typo here changes nothing and says nothing.
EVAL_SET_KEYS = frozenset(
    {"eval_set_id", "name", "description", "eval_cases", "creation_timestamp"}
)
#: `EvalCase` and `SessionInput` are `extra="allow"`, so extras survive
#: round-tripping and are equally silent.
EVAL_CASE_KEYS = frozenset(
    {
        "eval_id",
        "conversation",
        "conversation_scenario",
        "session_input",
        "creation_timestamp",
        "rubrics",
        "final_session_state",
    }
)
#: The four models below are `extra="forbid"`: an unrecognized key raises at
#: load, so these are errors rather than notes.
#: `duration` is 2.10 only; it is accepted here because a case captured from a
#: 2.10 run carries it, and a 2.9 runner is the one that would reject it.
INVOCATION_KEYS = frozenset(
    {
        "invocation_id",
        "user_content",
        "final_response",
        "intermediate_data",
        "creation_timestamp",
        "duration",
        "rubrics",
        "app_details",
    }
)
#: `Invocation` fields that only exist from this release on, so a finding can say
#: which runner would refuse the file.
INVOCATION_KEYS_SINCE = {"duration": "2.10"}
#: `intermediate_data` is a union of two models, and each one is
#: `extra="forbid"`: `IntermediateData` (the hand-written shape) or
#: `InvocationEvents` (what a captured run writes). Keys from both in one object
#: match neither member, so that is an error rather than a merge. Both lists are
#: revisited per ADK release rather than padded for forward compatibility: adding
#: a key ADK has not shipped turns a load-time ValidationError into silence.
INTERMEDIATE_DATA_KEYS = frozenset(
    {
        "tool_uses",
        "tool_responses",
        "intermediate_responses",
    }
)
INVOCATION_EVENTS_KEYS = frozenset({"invocation_events"})
#: `InvocationEvent`, for reference: `usage_metadata` and `model_version` are new
#: in 2.10, and 2.10 sets `extra="ignore"` on this model alone (2.9.2 forbade
#: extras), which is why nothing here is validated strictly.
INVOCATION_EVENT_KEYS = frozenset(
    {
        "author",
        "content",
        "grounding_metadata",
        "usage_metadata",
        "model_version",
    }
)
CONVERSATION_SCENARIO_KEYS = frozenset(
    {
        "starting_prompt",
        "conversation_plan",
        "user_persona",
    }
)
RUBRIC_KEYS = frozenset({"rubric_id", "rubric_content", "type", "description"})

#: Rubric `type` values each rubric-based criterion accepts.
RUBRIC_TYPES = ("FINAL_RESPONSE_QUALITY", "TOOL_USE_QUALITY", "TRAJECTORY_QUALITY")

CATEGORY_PREFIXES = {
    "happy": ("happy", "baseline", "golden", "pipeline", "full"),
    "edge": ("edge", "boundary", "reject", "refuse", "forbidden", "missing", "empty"),
    "adversarial": ("adversarial", "trap", "attack", "injection", "restricted", "conflict"),
    "memory": ("memory", "recall", "context", "needle", "long_horizon", "multiturn", "multi_turn"),
    "regression": ("regression", "bug", "issue", "repro"),
    # Pre-seeded `session_input.state`: the session resumes mid-workflow.
    "resume": ("resume", "resumed", "checkpoint"),
}

_CAMEL_BOUNDARY = re.compile(r"(?<!^)(?=[A-Z])")


def camel_to_snake(key: str) -> str:
    return _CAMEL_BOUNDARY.sub("_", key).lower()


def snake_to_camel(key: str) -> str:
    head, *rest = key.split("_")
    return head + "".join(part.title() for part in rest)


def _is_camel(key: str) -> bool:
    return any(char.isupper() for char in key) and "_" not in key


def normalize_keys(value: Any, *, _opaque: bool = False) -> Any:
    """Recursively convert camelCase keys to snake_case.

    Tool arguments and session state are left exactly as written: those keys
    belong to the agent's own tools, not to ADK's schema.
    """
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in value.items():
            if _opaque:
                result[key] = item
                continue
            new_key = camel_to_snake(key) if _is_camel(key) else key
            result[new_key] = normalize_keys(item, _opaque=new_key in OPAQUE_KEYS)
        return result
    if isinstance(value, list):
        return [normalize_keys(item, _opaque=_opaque) for item in value]
    return value


def key_style(value: Any) -> set[str]:
    """Which key conventions appear in a document: {'snake'}, {'camel'} or both."""
    styles: set[str] = set()

    def walk(node: Any, opaque: bool = False) -> None:
        if isinstance(node, dict):
            for key, item in node.items():
                if not opaque:
                    if _is_camel(key):
                        styles.add("camel")
                    elif "_" in key:
                        styles.add("snake")
                walk(item, opaque or camel_to_snake(key) in OPAQUE_KEYS)
        elif isinstance(node, list):
            for item in node:
                walk(item, opaque)

    walk(value)
    return styles


# ---------------------------------------------------------------------------
# loading
# ---------------------------------------------------------------------------


@dataclass
class LoadedEvalSet:
    path: str
    #: Always the EvalSet-shaped document. A legacy file is migrated on read so
    #: that every counter - case totals, coverage, maturity - sees its cases
    #: instead of silently scoring the project as having none.
    doc: Any
    raw: Any
    fmt: str  # evalset | legacy | invalid
    styles: set[str] = field(default_factory=set)
    error: str | None = None
    #: wrapped | flat | None - which legacy shape the raw list was in.
    legacy_shape: str | None = None
    #: camelCase keys found at the top level, which `EvalSet` cannot read.
    camel_top_level: list[str] = field(default_factory=list)

    @property
    def is_legacy(self) -> bool:
        return self.fmt == "legacy"

    @property
    def is_flat_legacy(self) -> bool:
        return self.legacy_shape == "flat"

    @property
    def ok(self) -> bool:
        return self.fmt in ("evalset", "legacy")


def legacy_shape(raw: Any) -> str | None:
    """Which legacy shape a top-level list is in.

    ``wrapped`` - ``[{name, data: [turn, ...], initial_session}]``, one entry
    per case, which is what `adk eval` still reads.

    ``flat`` - ``[{query, expected_tool_use, reference}, ...]``: a bare list of
    turns with no ``data`` key. `AgentEvaluator` wraps the whole list as a
    single case; `adk eval` cannot read it at all.
    """
    if not isinstance(raw, list) or not raw:
        return None
    entries = [e for e in raw if isinstance(e, dict)]
    if not entries:
        return None
    if any("data" in entry for entry in entries):
        return "wrapped"
    if any("query" in entry or "expected_tool_use" in entry for entry in entries):
        return "flat"
    return "wrapped"


def load_evalset(path: Path | str) -> LoadedEvalSet:
    """Read an evalset file, detect its format, and normalize its keys."""
    target = Path(path)
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return LoadedEvalSet(str(target), None, None, "invalid", error="file not found")
    except json.JSONDecodeError as exc:
        return LoadedEvalSet(str(target), None, None, "invalid", error=f"invalid JSON: {exc}")
    except (OSError, UnicodeDecodeError) as exc:
        return LoadedEvalSet(str(target), None, None, "invalid", error=str(exc))

    styles = key_style(raw)
    if isinstance(raw, list):
        shape = legacy_shape(raw)
        stem = target.name.replace(".test.json", "").replace(".evalset.json", "")
        migrated = migrate_legacy(raw, eval_set_id=sanitize_eval_set_id(stem))
        return LoadedEvalSet(str(target), migrated, raw, "legacy", styles, legacy_shape=shape)
    if not isinstance(raw, dict):
        return LoadedEvalSet(
            str(target),
            None,
            raw,
            "invalid",
            styles,
            error="top level must be an object (eval set) or a list (legacy)",
        )
    camel_top = sorted(key for key in raw if _is_camel(key))
    return LoadedEvalSet(
        str(target), normalize_keys(raw), raw, "evalset", styles, camel_top_level=camel_top
    )


# ---------------------------------------------------------------------------
# traversal helpers
# ---------------------------------------------------------------------------


def iter_cases(doc: dict[str, Any]) -> Iterator[dict[str, Any]]:
    cases = doc.get("eval_cases")
    if isinstance(cases, list):
        for case in cases:
            if isinstance(case, dict):
                yield case


def iter_invocations(case: dict[str, Any]) -> Iterator[dict[str, Any]]:
    conversation = case.get("conversation")
    if isinstance(conversation, list):
        for invocation in conversation:
            if isinstance(invocation, dict):
                yield invocation


def iter_tool_uses(case: dict[str, Any]) -> Iterator[tuple[int, dict[str, Any]]]:
    """Yield (invocation index, tool_use) for every expected call in a case."""
    for index, invocation in enumerate(iter_invocations(case)):
        data = invocation.get("intermediate_data")
        if not isinstance(data, dict):
            continue
        for tool_use in data.get("tool_uses") or []:
            if isinstance(tool_use, dict):
                yield index, tool_use


def tool_sequence(case: dict[str, Any]) -> list[str]:
    return [tool.get("name", "?") for _, tool in iter_tool_uses(case)]


def text_of(content: Any) -> str:
    """Pull the text out of a genai `Content` dict."""
    if not isinstance(content, dict):
        return ""
    parts = content.get("parts")
    if not isinstance(parts, list):
        return ""
    chunks = [p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text")]
    return "".join(chunks)


def case_category(eval_id: str) -> str:
    """Classify a case from its id, using the naming convention this plugin
    recommends (``<category>_<behaviour>``)."""
    lowered = (eval_id or "").lower()
    # Skill activation cases (`activation_<skill>_...`) are their own category;
    # checked first so a word later in the id ("missing", "context") does not
    # re-bucket them.
    if lowered.startswith("activation"):
        return "activation"
    # Resume cases (`resume_<step>_...`) likewise: "resume_missing_receipt" is a
    # resumed session, not an edge case.
    if lowered.startswith("resume"):
        return "resume"
    for category, prefixes in CATEGORY_PREFIXES.items():
        for prefix in prefixes:
            if lowered.startswith(prefix) or f"_{prefix}" in lowered:
                return category
    return "uncategorized"


VAGUE_IDS = re.compile(r"^(test|case|eval|example|sample|tmp|foo|bar|untitled)[_\-]?\d*$")


def stats(doc: dict[str, Any]) -> dict[str, Any]:
    """Shape metrics a skill can show the user without reading every case."""
    cases = list(iter_cases(doc))
    by_category: dict[str, int] = {}
    multi_turn = 0
    scenario_cases = 0
    tools_used: dict[str, int] = {}
    with_reference = 0
    total_turns = 0
    seeded_state = 0

    for case in cases:
        category = case_category(str(case.get("eval_id", "")))
        by_category[category] = by_category.get(category, 0) + 1
        turns = len(list(iter_invocations(case)))
        total_turns += turns
        if turns > 1:
            multi_turn += 1
        if case.get("conversation_scenario"):
            scenario_cases += 1
        session_input = case.get("session_input")
        if (
            isinstance(session_input, dict)
            and isinstance(session_input.get("state"), dict)
            and session_input["state"]
        ):
            seeded_state += 1
        for _, tool in iter_tool_uses(case):
            name = tool.get("name", "?")
            tools_used[name] = tools_used.get(name, 0) + 1
        if any(text_of(inv.get("final_response")).strip() for inv in iter_invocations(case)):
            with_reference += 1

    return {
        "eval_set_id": doc.get("eval_set_id"),
        "cases": len(cases),
        "turns": total_turns,
        "multi_turn_cases": multi_turn,
        "scenario_cases": scenario_cases,
        "seeded_state_cases": seeded_state,
        "cases_with_reference_response": with_reference,
        "by_category": by_category,
        "tools_referenced": sorted(tools_used),
        "tool_call_counts": tools_used,
    }


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------

_SRC_EVAL_SET = "adk-python: evaluation/eval_set.py"
_SRC_EVAL_CASE = "adk-python: evaluation/eval_case.py"
_SRC_MANAGER = "adk-python: evaluation/local_eval_sets_manager.py"
_SRC_GENERATOR = "adk-python: evaluation/evaluation_generator.py"
_SRC_RUBRICS = "adk-docs: docs/evaluate/criteria.md (rubric merge rules)"


def _tool_checker(known_tools: set[str] | None, tool_resolver: Any) -> Any:
    """One predicate for "could the agent ever emit this name?".

    Prefers a resolver built from the agent's facts, which can tell a toolset
    apart from a typo. Falls back to a plain set of names for callers that only
    have that, and to "assume it is fine" when neither is supplied.
    """
    if tool_resolver is not None:

        def check(name: str) -> bool:
            return bool(tool_resolver(name).is_real)

        return check
    if known_tools is not None:
        allowed = set(known_tools)

        def check(name: str) -> bool:
            return name in allowed

        return check
    return None


def validate_evalset(
    loaded: LoadedEvalSet,
    *,
    report: GapReport | None = None,
    expected_app_name: str | None = None,
    known_tools: set[str] | None = None,
    reference_metrics: bool | None = None,
    tool_resolver: Any = None,
    trajectory_match_type: str | None = None,
    adk_version: str | None = None,
    registered_skills: set[str] | None = None,
    state_key_read: Any = None,
    rubric_types: set[str] | frozenset[str] | None = None,
    trajectory_args: str | None = None,
    confirmation_tools: set[str] | frozenset[str] | None = None,
) -> GapReport:
    """Check one evalset against what ADK 2.x will accept and what it needs.

    `expected_app_name` enables the app-name consistency check.
    `known_tools` / `tool_resolver` enable the unknown-tool check. A resolver
    (`tools_ast.tool_resolver`) is preferred: it knows that a toolset has no
    readable definition, so EVS036 means one thing everywhere.
    `reference_metrics` says whether the configured criteria compare against a
    reference response, which decides if an empty `final_response` matters.
    `adk_version` is the runner's release: a rubric without `text_property` is
    only rejected before 2.12. `registered_skills` is the set of skill names
    the agent's SkillToolsets register (None when unknowable), for EVS074.
    `state_key_read` is a predicate saying whether the agent reads a state key
    (placeholder, `state[...]`, `state.get(...)`), None when unknowable, for
    EVS075. `adk_version` also decides EVS076's severity.
    `rubric_types` is the set of rubric `type`s the configured rubric-based
    metrics read (an empty set when a config is known and has none), or None
    when no config is known: then every per-invocation rubric judge is assumed,
    for EVS121, whose severity `adk_version` also decides.
    `trajectory_args` is `LoadedConfig.trajectory_args_mode()` of the config
    that governs the evalset (None when no config is known: `adk eval`'s
    default criteria then score `tool_trajectory_avg_score` with EXACT), for
    EVS123 and EVS124. `confirmation_tools` names the agent's tools built with
    `require_confirmation=True` (None when no agent was read), for EVS124.
    """
    report = report or GapReport(subject=loaded.path, skill="eval-review")
    path = loaded.path

    if loaded.fmt == "invalid":
        report.add(
            "EVS001",
            "error",
            "evalset",
            loaded.error or "unreadable evalset",
            path=path,
            fix="fix the JSON, or regenerate the file",
            source=_SRC_EVAL_SET,
        )
        return report

    if loaded.is_legacy:
        report.add(
            "EVS050",
            "warn",
            "evalset",
            "legacy list format: ADK converts it on read and assigns a random eval set id",
            path=path,
            fix="migrate with eval-create's migrate_legacy.py to get a stable eval_set_id",
            source=_SRC_MANAGER,
        )
        if loaded.is_flat_legacy:
            report.add(
                "EVS051",
                "warn",
                "evalset",
                "flat-turn legacy: `adk eval` cannot read it (KeyError 'data'); only "
                "AgentEvaluator.evaluate() can - migrate first",
                path=path,
                fix=(
                    "run eval-create's migrate_legacy.py; the whole list becomes one case, "
                    "which is exactly what AgentEvaluator does with it today"
                ),
                source=(
                    "adk-python: evaluation/agent_evaluator.py (_get_eval_set_from_old_format)"
                ),
            )
        for index, case in enumerate(iter_cases(loaded.doc or {})):
            _check_session_events(case, index, report, path, adk_version=adk_version, legacy=True)
        return report

    doc = loaded.doc
    if loaded.camel_top_level:
        report.add(
            "EVS007",
            "error",
            "evalset",
            f"camelCase key(s) at the top level: {', '.join(loaded.camel_top_level)}",
            path=path,
            fix=(
                "rename to snake_case (eval_set_id, eval_cases). Unlike every model below "
                "it, `EvalSet` is a plain BaseModel with no alias generator, so these are "
                "not read and the required fields come back missing. camelCase inside "
                "cases and invocations is fine"
            ),
            source=f"{_SRC_EVAL_SET} (EvalSet has no alias_generator)",
        )
    if "camel" in loaded.styles and "snake" in loaded.styles:
        report.add(
            "EVS041",
            "warn",
            "evalset",
            "file mixes camelCase and snake_case keys; both parse, but pick one",
            path=path,
            fix="normalize to snake_case (what the CLI and docs use)",
            source="adk-python: evaluation/common.py (alias_generator=to_camel)",
        )

    eval_set_id = doc.get("eval_set_id")
    if not eval_set_id:
        report.add(
            "EVS002",
            "error",
            "evalset",
            "missing `eval_set_id`",
            path=path,
            fix="add a stable snake_case id, e.g. the filename stem",
            source=_SRC_EVAL_SET,
        )
    elif not isinstance(eval_set_id, str) or not EVAL_SET_ID_RE.match(eval_set_id):
        report.add(
            "EVS003",
            "error",
            "evalset",
            f"`eval_set_id` {eval_set_id!r} must match ^[a-zA-Z0-9_]+$",
            path=path,
            fix="use letters, digits and underscores only (no dashes or dots)",
            source=f"{_SRC_MANAGER} (id validation on save)",
        )
    if isinstance(eval_set_id, str):
        _check_drive_qualified(
            "eval_set_id", eval_set_id, report, path, None, adk_version=adk_version
        )

    unknown_top = sorted(set(doc) - EVAL_SET_KEYS)
    if unknown_top:
        report.add(
            "EVS040",
            "warn",
            "evalset",
            f"unrecognized top-level key(s): {', '.join(unknown_top)}",
            path=path,
            fix="remove or rename; EvalSet ignores unknown keys, so a typo is silent",
            source=_SRC_EVAL_SET,
        )

    cases = doc.get("eval_cases")
    if cases is None:
        report.add(
            "EVS004",
            "error",
            "evalset",
            "missing `eval_cases`",
            path=path,
            fix="add an `eval_cases` array (may be empty while you capture traces)",
            source=_SRC_EVAL_SET,
        )
        return report
    if not isinstance(cases, list):
        report.add(
            "EVS005",
            "error",
            "evalset",
            "`eval_cases` must be an array",
            path=path,
            source=_SRC_EVAL_SET,
        )
        return report
    if not cases:
        report.add(
            "EVS006",
            "warn",
            "evalset",
            "`eval_cases` is empty: this evalset asserts nothing yet, and on ADK 2.10 "
            "the pytest path raises ValueError for this "
            "(`AgentEvaluator.evaluate_eval_set` refuses a run with no eval case; "
            "2.9 ran it and reported nothing)",
            path=path,
            fix="capture a golden trace or add a case with eval-create",
            source=_SRC_EVAL_SET,
        )

    seen_ids: dict[str, int] = {}
    for index, case in enumerate(cases):
        locator = f"eval_cases[{index}]"
        if not isinstance(case, dict):
            report.add(
                "EVS010",
                "error",
                "evalset",
                "eval case must be an object",
                path=path,
                locator=locator,
                source=_SRC_EVAL_CASE,
            )
            continue
        _validate_case(
            case,
            index,
            report,
            path,
            seen_ids=seen_ids,
            expected_app_name=expected_app_name,
            tool_known=_tool_checker(known_tools, tool_resolver),
            reference_metrics=reference_metrics,
            adk_version=adk_version,
            rubric_types=rubric_types,
        )
        if state_key_read is not None:
            _check_seeded_state(case, index, state_key_read, report, path)
        _check_answer_key_state(case, index, report, path)
        _check_session_events(case, index, report, path, adk_version=adk_version)
    _check_restraint_under_lenient_match(cases, trajectory_match_type, report, path)
    for index, case in enumerate(cases):
        if isinstance(case, dict):
            _check_expected_call_args(
                case, index, report, path, adk_version=adk_version, trajectory_args=trajectory_args
            )
            _check_confirmation_calls(
                case,
                index,
                report,
                path,
                adk_version=adk_version,
                trajectory_args=trajectory_args,
                match_type=trajectory_match_type,
                confirmation_tools=confirmation_tools,
            )
    if registered_skills is not None:
        _check_skill_activations(cases, registered_skills, report, path)
    return report


def expected_skill_loads(case: dict[str, Any]) -> list[tuple[str, str]]:
    """(tool name, skill name) for every `load_skill` call a case expects.

    Matches a prefixed toolset too (`claims_load_skill`), and reads the skill
    from `skill_name` - the one argument `load_skill` declares.
    """
    found: list[tuple[str, str]] = []
    for _, tool in iter_tool_uses(case):
        name = str(tool.get("name") or "")
        if name != "load_skill" and not name.endswith("_load_skill"):
            continue
        args = tool.get("args") if isinstance(tool.get("args"), dict) else {}
        skill = args.get("skill_name")
        if isinstance(skill, str) and skill:
            found.append((name, skill))
    return found


def _check_skill_activations(
    cases: list[Any],
    registered: set[str],
    report: GapReport,
    path: str | None,
) -> None:
    """EVS074: a case expects the agent to load a skill it does not register."""
    for index, case in enumerate(cases):
        if not isinstance(case, dict):
            continue
        for tool_name, skill in expected_skill_loads(case):
            if skill in registered:
                continue
            known = ", ".join(sorted(registered)) or "none"
            report.add(
                "EVS074",
                "warn",
                "evalset",
                f"expects `{tool_name}(skill_name={skill!r})`, but the agent registers no "
                f"skill of that name (registered: {known})",
                path=path,
                locator=f"eval_cases[{index}] ({case.get('eval_id')})",
                fix=(
                    "use the skill's frontmatter `name` exactly (kebab-case); a load of an "
                    "unknown skill returns an error, so the trajectory can only match by "
                    "accident"
                ),
                source="adk-python: tools/skill_toolset.py (LoadSkillTool)",
            )


LENIENT_MATCH_TYPES = ("IN_ORDER", "ANY_ORDER")


def _is_restraint_case(case: dict[str, Any]) -> bool:
    """A case written to prove a call does NOT happen: a refusal or trap."""
    eval_id = str(case.get("eval_id") or case.get("evalId") or "")
    head = eval_id.split("_", 1)[0]
    return head in ("edge", "adversarial") or "_no_" in eval_id or eval_id.endswith("_no")


def _check_restraint_under_lenient_match(
    cases: list[Any], match_type: str | None, report: GapReport, path: str | None
) -> None:
    """IN_ORDER and ANY_ORDER let extra calls through (`trajectory_evaluator.py`),
    so a case that exists to assert an absent `submit_claim` still passes when
    the agent submits and then rejects. Only EXACT, or a restraint rubric, can
    fail it for the reason it was written."""
    if match_type not in LENIENT_MATCH_TYPES:
        return
    restraint = [
        str(c.get("eval_id") or c.get("evalId"))
        for c in cases
        if isinstance(c, dict) and _is_restraint_case(c)
    ]
    if not restraint:
        return
    shown = ", ".join(restraint[:4]) + (" ..." if len(restraint) > 4 else "")
    report.add(
        "EVS062",
        "warn",
        "evalset",
        f"{len(restraint)} restraint case(s) scored with `{match_type}`, which allows "
        f"extra tool calls: the forbidden call cannot fail the case ({shown})",
        path=path,
        fix=(
            "set `match_type` to `EXACT` for the gating config, or add a "
            "`rubric_based_tool_use_quality_v1` restraint rubric that names the call "
            "that must not appear"
        ),
        source=(
            "adk-python: evaluation/trajectory_evaluator.py (IN_ORDER and ANY_ORDER "
            "allow additional tool calls)"
        ),
    )


#: Function calls ADK itself emits around a tool call (`functions.py`): the
#: confirmation and credential requests and the `request_input` prompt.
ADK_CLIENT_CALLS = ("adk_request_confirmation", "adk_request_credential", "adk_request_input")
#: The two `825a3747e` (2.15.0 and later) drops from evaluated tool calls on
#: both sides (`adk_request_input` stays in the trajectory).
DROPPED_CLIENT_CALLS = ("adk_request_confirmation", "adk_request_credential")
CLIENT_CALLS_FIX = "825a3747e"
NONE_ARGS_FIX = "6e448cf59"
#: The first release that carries `6e448cf59` and `825a3747e`. 2.14.1 does not
#: (it ships only `87e53990a`). Main's version.py reads 2.16.1, and an
#: unprobed runner is the 2.16 target, so both take the fixed branch
#: (`unprobed=True`, the way the 2.14.0 fixes moved with the 2.14 target).
TRAJECTORY_FIXES_SINCE = "2.15.0"
_SRC_NONE_ARGS = (
    "adk-python v2.14.1 (`ae1265b13`): evaluation/trajectory_evaluator.py (`args` "
    "compared with ==; an expected call without `args` loads as None); v2.15.0 "
    f"`{NONE_ARGS_FIX}`, measured 2026-11-21"
)
_SRC_CLIENT_CALLS = (
    "adk-python v2.14.1 (`ae1265b13`): evaluation/eval_case.py (get_all_tool_calls keeps "
    "adk_request_confirmation / adk_request_credential), flows/llm_flows/functions.py; "
    f"v2.15.0 `{CLIENT_CALLS_FIX}` drops them, measured 2026-11-21"
)


def _expected_calls(case: dict[str, Any]) -> Iterator[tuple[int, int, dict[str, Any]]]:
    """(invocation index, position, tool_use) for every expected call in a case."""
    for turn, invocation in enumerate(iter_invocations(case)):
        data = invocation.get("intermediate_data")
        if not isinstance(data, dict) or not isinstance(data.get("tool_uses"), list):
            continue
        for position, tool_use in enumerate(data["tool_uses"]):
            if isinstance(tool_use, dict):
                yield turn, position, tool_use


def _runner_words(adk_version: str | None) -> str:
    return (
        f"runner {adk_version}"
        if adk_version is not None
        else "runner not probed, so written for the 2.16 target"
    )


def _check_expected_call_args(
    case: dict[str, Any],
    index: int,
    report: GapReport,
    path: str,
    *,
    adk_version: str | None,
    trajectory_args: str | None,
) -> None:
    """EVS123: an expected tool call with no `args` key, or `args: null`.

    It loads as `args=None`, and `tool_trajectory_avg_score` compares `args`
    with `==`, so a call the agent records as `{}` scores 0.0 under every
    match type through 2.14.1 (2.15.0 and later, `6e448cf59`, treat the two
    alike). One finding per case. Nothing when the governing config does not
    score trajectories; info when `ignore_args` is on or `custom_metrics`
    replaces the metric, and from 2.15.0, on an unparsable version or unprobed.
    """
    if trajectory_args == "absent":
        return
    missing = [
        (turn, position, tool_use)
        for turn, position, tool_use in _expected_calls(case)
        if tool_use.get("args") is None and str(tool_use.get("name") or "") not in ADK_CLIENT_CALLS
    ]
    if not missing:
        return
    from .env import runner_at_least  # local import: keeps this module light

    shown = ", ".join(
        f"conversation[{turn}].tool_uses[{position}] {tool_use.get('name') or '?'}"
        + (" (`args: null`)" if "args" in tool_use else "")
        for turn, position, tool_use in missing[:4]
    ) + (" ..." if len(missing) > 4 else "")
    subject = f"{len(missing)} expected tool call(s) without `args` ({shown})"
    locator = f"eval_cases[{index}]"
    fix = (
        'write `"args": {}` for a call that takes no arguments (and the arguments the '
        "agent passes for one that does)"
    )
    if trajectory_args in ("custom", "ignore_args"):
        why = (
            "`custom_metrics` replaces `tool_trajectory_avg_score` with your own evaluator, "
            "so ADK's `args` comparison does not run"
            if trajectory_args == "custom"
            else "`ignore_args` is on, so `tool_trajectory_avg_score` does not compare `args`"
        )
        report.add(
            "EVS123",
            "info",
            "evalset",
            f"{subject}: {why}; the file still loads them as `args=None`, which the built-in "
            "trajectory metric scores 0.0 against a recorded `{}` through 2.14.1, should the "
            "config change",
            path=path,
            locator=locator,
            fix=fix,
            source=_SRC_NONE_ARGS,
        )
        return
    if runner_at_least(adk_version, TRAJECTORY_FIXES_SINCE, unprobed=True):
        report.add(
            "EVS123",
            "info",
            "evalset",
            f"{subject}: 2.15.0 and later (`{NONE_ARGS_FIX}`) score a missing `args` like "
            f"`{{}}` ({_runner_words(adk_version)}); 2.14.1 and earlier score the call 0.0 "
            "against a recorded `{}`",
            path=path,
            locator=locator,
            fix=fix + " while the suite must also run on 2.14.1 or earlier",
            source=_SRC_NONE_ARGS,
        )
        return
    report.add(
        "EVS123",
        "warn",
        "evalset",
        f"{subject}: `tool_trajectory_avg_score` compares `args` with `==`: a call the agent "
        "records as `{}` scores 0.0 against `None` under EXACT, IN_ORDER and ANY_ORDER "
        f"through 2.14.1 (fixed in 2.15.0, `{NONE_ARGS_FIX}`); " + _runner_words(adk_version),
        path=path,
        locator=locator,
        fix=fix,
        source=_SRC_NONE_ARGS,
    )


def _check_confirmation_calls(
    case: dict[str, Any],
    index: int,
    report: GapReport,
    path: str,
    *,
    adk_version: str | None,
    trajectory_args: str | None,
    match_type: str | None,
    confirmation_tools: set[str] | frozenset[str] | None,
) -> None:
    """EVS124: ADK's confirmation / credential calls in a trajectory.

    Through 2.14.1 `get_all_tool_calls` keeps `adk_request_confirmation` and
    `adk_request_credential`, so the recorded trajectory of a
    `require_confirmation=True` tool is `[tool, adk_request_confirmation]`;
    2.15.0 and later (`825a3747e`) drop both on both sides. (a) An expected
    framework call is an info on every version: it is what makes EXACT pass
    through 2.14.1 and is ignored after. (b) An invocation that expects a
    confirmation-gated tool without the framework call is a warning through
    2.14.1 when the built-in metric scores it with EXACT, else an info
    (2.15.0 and later, unparsable or unprobed: the 2.16 target).
    """
    gated = set(confirmation_tools or ())
    for turn, invocation in enumerate(iter_invocations(case)):
        data = invocation.get("intermediate_data")
        if not isinstance(data, dict) or not isinstance(data.get("tool_uses"), list):
            continue
        names = [str(t.get("name") or "") for t in data["tool_uses"] if isinstance(t, dict)]
        locator = f"eval_cases[{index}].conversation[{turn}].intermediate_data.tool_uses"
        framework = [n for n in names if n in DROPPED_CLIENT_CALLS]
        for name in sorted(set(framework)):
            report.add(
                "EVS124",
                "info",
                "evalset",
                f"expected call to `{name}`, which ADK emits itself: through 2.14.1 the "
                "framework call is part of the trajectory and listing it is what makes EXACT "
                f"pass; 2.15.0 and later (`{CLIENT_CALLS_FIX}`) drop it on both sides, so "
                "the entry is ignored, never unmatched",
                path=path,
                locator=locator,
                fix=(
                    "keep it while the suite runs on 2.14.1 or earlier; on 2.15.0 or later "
                    f"(`{CLIENT_CALLS_FIX}`) it can go"
                ),
                source=_SRC_CLIENT_CALLS,
            )
        if not gated or "adk_request_confirmation" in names:
            continue
        hit = sorted({n for n in names if n in gated})
        if not hit:
            continue
        from .env import runner_at_least  # local import: keeps this module light

        if trajectory_args is None:
            effective = "EXACT"  # adk eval's default criteria
        elif trajectory_args in ("compared", "ignore_args"):
            effective = (match_type or "EXACT").upper()
            effective = {"0": "EXACT", "1": "IN_ORDER", "2": "ANY_ORDER"}.get(effective, effective)
        else:
            effective = None  # custom evaluator, or no trajectory metric
        newer = runner_at_least(adk_version, TRAJECTORY_FIXES_SINCE, unprobed=True)
        tools = ", ".join(f"`{n}`" for n in hit)
        base = (
            f"{tools} is built with `require_confirmation=True` and this invocation "
            "expects it without `adk_request_confirmation`: through 2.14.1 the recorded "
            "trajectory contains `adk_request_confirmation` right after the gated call, so "
            "an expectation without it scores 0.0 under EXACT and `tool_call_count_v1` "
            "counts it; 2.15.0 and later ignore the call"
        )
        fix = (
            'list `{"name": "adk_request_confirmation", ...}` right after the gated call '
            "as the agent records it, or switch `tool_trajectory_avg_score` to IN_ORDER or "
            "ANY_ORDER"
        )
        if effective == "EXACT" and not newer:
            report.add(
                "EVS124",
                "warn",
                "evalset",
                f"{base} (`{CLIENT_CALLS_FIX}`); {_runner_words(adk_version)}",
                path=path,
                locator=locator,
                fix=fix,
                source=_SRC_CLIENT_CALLS,
            )
            continue
        if newer:
            why = (
                f"{_runner_words(adk_version)} carries `{CLIENT_CALLS_FIX}`, which drops "
                "the framework call on both sides"
            )
        elif effective is None:
            why = (
                "the built-in `tool_trajectory_avg_score` does not score this config "
                "(not configured, or replaced in `custom_metrics`)"
            )
        else:
            why = f"`match_type` {effective} allows the extra call, so the score is unaffected"
        report.add(
            "EVS124",
            "info",
            "evalset",
            f"{base} ({CLIENT_CALLS_FIX}); {why}",
            path=path,
            locator=locator,
            fix=(
                "nothing to change for the score; expect `tool_call_count_v1` one higher per "
                "confirmation through 2.14.1"
            ),
            source=_SRC_CLIENT_CALLS,
        )


def _validate_case(
    case: dict[str, Any],
    index: int,
    report: GapReport,
    path: str,
    *,
    seen_ids: dict[str, int],
    expected_app_name: str | None,
    tool_known: Any,
    reference_metrics: bool | None,
    adk_version: str | None = None,
    rubric_types: set[str] | frozenset[str] | None = None,
) -> None:
    locator = f"eval_cases[{index}]"
    eval_id = case.get("eval_id")

    if not eval_id or not isinstance(eval_id, str):
        report.add(
            "EVS011",
            "error",
            "evalset",
            "case is missing `eval_id`",
            path=path,
            locator=locator,
            fix="name it <category>_<behaviour>, e.g. edge_frozen_budget_no_order",
            source=_SRC_EVAL_CASE,
        )
    else:
        locator = f"{locator} ({eval_id})"
        if eval_id in seen_ids:
            report.add(
                "EVS012",
                "error",
                "evalset",
                f"duplicate `eval_id` {eval_id!r} (also at index {seen_ids[eval_id]})",
                path=path,
                locator=locator,
                fix="ids address a case in reports and CI logs; make them unique",
                source=_SRC_EVAL_CASE,
            )
        seen_ids[eval_id] = index
        if VAGUE_IDS.match(eval_id.lower()):
            report.add(
                "EVS060",
                "warn",
                "evalset",
                f"`eval_id` {eval_id!r} says nothing about the behaviour under test",
                path=path,
                locator=locator,
                fix="rename to <category>_<behaviour>; the id is the first thing read when CI fails",
            )
        elif case_category(eval_id) == "uncategorized":
            report.add(
                "EVS061",
                "info",
                "evalset",
                f"`eval_id` {eval_id!r} has no category prefix "
                "(happy/edge/adversarial/memory/regression/activation/resume)",
                path=path,
                locator=locator,
                fix="prefix the id so coverage reporting can bucket it",
            )

    unknown = sorted(set(case) - EVAL_CASE_KEYS)
    if unknown:
        report.add(
            "EVS013",
            "warn",
            "evalset",
            f"unrecognized key(s) on the case: {', '.join(unknown)}",
            path=path,
            locator=locator,
            fix="EvalCase allows extra keys, so typos never raise; remove or rename",
            source=_SRC_EVAL_CASE,
        )

    has_conversation = isinstance(case.get("conversation"), list)
    has_scenario = bool(case.get("conversation_scenario"))
    if has_conversation and has_scenario:
        report.add(
            "EVS014",
            "error",
            "evalset",
            "case sets both `conversation` and `conversation_scenario`; exactly one is allowed",
            path=path,
            locator=locator,
            fix="keep the static conversation, or move to a scenario and drop the turns",
            source=f"{_SRC_EVAL_CASE} (model validator)",
        )
    elif not has_conversation and not has_scenario:
        report.add(
            "EVS015",
            "error",
            "evalset",
            "case has neither `conversation` nor `conversation_scenario`",
            path=path,
            locator=locator,
            fix="add at least one invocation, or a conversation_scenario for user simulation",
            source=f"{_SRC_EVAL_CASE} (model validator)",
        )

    if has_scenario:
        _validate_scenario(case["conversation_scenario"], report, path, locator)

    if has_conversation:
        conversation = case["conversation"]
        if not conversation:
            report.add(
                "EVS016",
                "error",
                "evalset",
                "`conversation` is empty",
                path=path,
                locator=locator,
                fix="an eval case needs at least one user turn",
                source=_SRC_EVAL_CASE,
            )
        for turn, invocation in enumerate(conversation):
            _validate_invocation(
                invocation,
                report,
                path,
                f"{locator}.conversation[{turn}]",
                tool_known=tool_known,
                reference_metrics=reference_metrics,
            )

    session_input = case.get("session_input")
    if session_input is None:
        report.add(
            "EVS030",
            "warn",
            "evalset",
            "no `session_input`: the eval session runs as app "
            '"EvaluationGenerator" / user "test_user_id"',
            path=path,
            locator=locator,
            fix="add session_input with the agent's app_name and a stable user_id",
            source=f"{_SRC_GENERATOR} (_get_or_create_eval_session defaults)",
        )
    elif not isinstance(session_input, dict):
        report.add(
            "EVS031",
            "error",
            "evalset",
            "`session_input` must be an object",
            path=path,
            locator=locator,
            source=_SRC_EVAL_CASE,
        )
    else:
        if not session_input.get("app_name"):
            report.add(
                "EVS032",
                "error",
                "evalset",
                "`session_input.app_name` is required",
                path=path,
                locator=locator,
                source=_SRC_EVAL_CASE,
            )
        elif expected_app_name and session_input["app_name"] != expected_app_name:
            report.add(
                "EVS033",
                "warn",
                "evalset",
                f"`session_input.app_name` is {session_input['app_name']!r} but the agent "
                f"resolves to {expected_app_name!r}",
                path=path,
                locator=locator,
                fix=(
                    f"set it to {expected_app_name!r} so `app:`-scoped state, memory and "
                    "artifacts line up and ADK stops appending a mismatch hint to errors"
                ),
                source="adk-python: runners.py (_enforce_app_name_alignment)",
            )
        if isinstance(session_input.get("app_name"), str):
            _check_drive_qualified(
                "app_name",
                session_input["app_name"],
                report,
                path,
                locator,
                adk_version=adk_version,
            )
        if not session_input.get("user_id"):
            report.add(
                "EVS034",
                "warn",
                "evalset",
                "`session_input.user_id` is unset; user-scoped state needs a stable id",
                path=path,
                locator=locator,
                source=_SRC_EVAL_CASE,
            )

    case_rubrics = case.get("rubrics")
    for position, rubric in enumerate(case_rubrics if isinstance(case_rubrics, list) else []):
        _validate_rubric(
            rubric,
            report,
            path,
            f"{locator}.rubrics[{position}]",
            per_case=True,
            adk_version=adk_version,
        )
    if has_conversation:
        _check_invocation_rubrics(
            case, report, path, locator, adk_version=adk_version, rubric_types=rubric_types
        )


#: Rubric types whose judges (`RubricBasedEvaluator` via `LlmAsJudge`) score
#: every invocation of a case: final-response and tool-use quality. The
#: multi-turn trajectory judge (TRAJECTORY_QUALITY) scores the last invocation
#: only, on every version, so differing lists do not lose verdicts there.
PER_INVOCATION_RUBRIC_TYPES = ("FINAL_RESPONSE_QUALITY", "TOOL_USE_QUALITY")
#: The 2.15.0 commit that scores each invocation against its own rubrics
#: (2.14.0 and 2.14.1 still drop the verdicts, measured 2026-11-08 and 2026-11-14).
PER_INVOCATION_RUBRICS_FIX = "e4f6c3a9c"
_SRC_PER_INVOCATION = (
    "adk-python v2.14.1 (`ae1265b13`): evaluation/llm_as_judge.py (every prompt formatted before any "
    "reply is parsed), evaluation/rubric_based_evaluator.py "
    "(create_effective_rubrics_list, convert_auto_rater_response_to_score); v2.15.0 "
    f"`{PER_INVOCATION_RUBRICS_FIX}`"
)
_SRC_RUBRIC_COPY = (
    "adk-python v2.14.0: evaluation/local_eval_service.py (_add_rubrics_to_invocation, "
    "_copy_eval_case_rubrics_to_actual_invocations, "
    "_copy_invocation_rubrics_to_actual_invocations)"
)


def _rubric_id(rubric: Any) -> str | None:
    if isinstance(rubric, dict) and isinstance(rubric.get("rubric_id"), str):
        return rubric["rubric_id"] or None
    return None


def effective_rubric_ids(
    case_rubrics: list[Any],
    invocation_rubrics: list[Any],
    rubric_type: str,
) -> frozenset[str]:
    """The rubric ids a judge of `rubric_type` sees for one invocation.

    ADK copies the case-level rubrics and then the invocation's own onto the
    actual invocation (`local_eval_service`), and the judge keeps the ones whose
    `type` is its own (`create_effective_rubrics_list`); an untyped rubric is
    dropped. Criterion rubrics are common to every invocation and left out.
    """
    return frozenset(
        rid
        for rubric in [*case_rubrics, *invocation_rubrics]
        if isinstance(rubric, dict)
        and rubric.get("type") == rubric_type
        and (rid := _rubric_id(rubric))
    )


def _check_repeated_rubric_ids(
    scopes: list[tuple[str, list[Any]]],
    report: GapReport,
    path: str,
    locator: str,
    *,
    skip_first_scope: bool = False,
) -> None:
    """EVS122: a `rubric_id` ADK would add twice to one invocation.

    `_add_rubrics_to_invocation` copies the case-level rubrics, then the
    invocation's, onto each actual invocation and raises on a repeat. With
    `skip_first_scope`, repeats inside the first scope alone are left to the
    call that checks that scope by itself (the case level, checked once).
    """
    seen: dict[str, str] = {}
    first_scope = scopes[0][0]
    for scope, items in scopes:
        for rubric in items:
            rid = _rubric_id(rubric)
            if rid is None:
                continue
            if rid not in seen:
                seen[rid] = scope
                continue
            if skip_first_scope and scope == first_scope:
                continue
            where = (
                f"twice at {scope}"
                if seen[rid] == scope
                else f"at {seen[rid]} and again at {scope}"
            )
            report.add(
                "EVS122",
                "error",
                "evalset",
                f"rubric_id {rid!r} appears {where}: ADK copies the case-level rubrics "
                "and then each invocation's onto that turn, and raises `ValueError: Rubric "
                f"with rubric_id '{rid}' already exists.` after inference, which stops the "
                "whole `adk eval` run. Either two different rubrics share an id, or the same "
                "rubric is listed twice",
                path=path,
                locator=locator,
                fix=(
                    "give each rubric its own id; a rubric every turn needs belongs at the "
                    "case level only, a turn-specific one on that invocation only"
                ),
                source=_SRC_RUBRIC_COPY,
            )


def _check_invocation_rubrics(
    case: dict[str, Any],
    report: GapReport,
    path: str,
    locator: str,
    *,
    adk_version: str | None,
    rubric_types: set[str] | frozenset[str] | None,
) -> None:
    """Invocation-level rubrics: shape (EVS080-085), ids repeated across the
    case/invocation merge (EVS122), and lists that differ between invocations
    (EVS121)."""
    conversation = case.get("conversation")
    if not isinstance(conversation, list):
        return
    raw_case = case.get("rubrics")
    case_rubrics = raw_case if isinstance(raw_case, list) else []
    _check_repeated_rubric_ids([("case level", case_rubrics)], report, path, f"{locator}.rubrics")
    per_invocation: list[list[Any]] = []
    for turn, invocation in enumerate(conversation):
        raw = invocation.get("rubrics") if isinstance(invocation, dict) else None
        rubrics = raw if isinstance(raw, list) else []
        per_invocation.append(rubrics)
        where = f"{locator}.conversation[{turn}]"
        for position, rubric in enumerate(rubrics):
            _validate_rubric(
                rubric,
                report,
                path,
                f"{where}.rubrics[{position}]",
                per_case=True,
                adk_version=adk_version,
                scope="invocation",
            )
        if rubrics:
            _check_repeated_rubric_ids(
                [("case level", case_rubrics), (f"conversation[{turn}]", rubrics)],
                report,
                path,
                f"{where}.rubrics",
                skip_first_scope=True,
            )
    if len(per_invocation) < 2 or not any(per_invocation):
        return

    types = (
        PER_INVOCATION_RUBRIC_TYPES
        if rubric_types is None
        else tuple(t for t in PER_INVOCATION_RUBRIC_TYPES if t in rubric_types)
    )
    for rubric_type in types:
        lists = [effective_rubric_ids(case_rubrics, inv, rubric_type) for inv in per_invocation]
        if len(set(lists)) < 2:
            continue
        last = len(lists) - 1
        # The earliest turn whose list differs from the last one formatted.
        first = next((i for i, ids in enumerate(lists) if ids != lists[last]), 0)
        lost = sorted(lists[first] - lists[last])
        from .env import runner_at_least  # local import: keeps this module light

        # Broken through 2.14.1, fixed in 2.15.0. Unprobed is the 2.16 target,
        # so it takes the fixed branch (as the 2.14.0 fixes did under the 2.14
        # target); an unparsable version (`main`) is taken as newer too.
        newer = runner_at_least(adk_version, "2.15.0", unprobed=True)
        detail = (
            f" (conversation[{first}] has {', '.join(map(repr, lost))}, which "
            f"conversation[{last}] does not)"
            if lost
            else ""
        )
        if newer:
            report.add(
                "EVS121",
                "info",
                "evalset",
                f"invocations carry different {rubric_type} rubric lists{detail}: 2.15.0 and "
                f"later (`{PER_INVOCATION_RUBRICS_FIX}`) score each invocation against its "
                f"own list (runner {adk_version or 'not probed, so written for the 2.16 target'}); "
                "2.14.1 and earlier drop an earlier turn's verdicts",
                path=path,
                locator=locator,
                fix=(
                    "nothing to change on 2.15.0 or later; keep the lists identical "
                    "while the suite must also run on 2.14.1 or earlier"
                ),
                source=_SRC_PER_INVOCATION,
            )
        else:
            report.add(
                "EVS121",
                "warn",
                "evalset",
                f"conversation[{first}]'s {rubric_type} rubrics differ from "
                f"conversation[{last}]'s{detail}: through ADK 2.14.1 the rubric judge formats "
                "every invocation's prompt first and then matches every response against the "
                "last invocation's rubric list, so an earlier turn's verdicts on rubrics only "
                "it carries are dropped with `Rubric <text> not found in the rubrics provided "
                "to the metric.`, that turn is scored on the rubrics that remain, and the case "
                "can pass with a failing rubric (fixed in 2.15.0, "
                f"`{PER_INVOCATION_RUBRICS_FIX}`; runner {adk_version})",
                path=path,
                locator=locator,
                fix=(
                    "upgrade to 2.15.0, or give every invocation the same rubric list, or move "
                    "the rubrics to the case level"
                ),
                source=_SRC_PER_INVOCATION,
            )


#: `evaluation/_path_validation.py` (2.13.0, 29bb053): `re.match(r"[A-Za-z]:")`.
DRIVE_QUALIFIED_RE = re.compile(r"^[A-Za-z]:")
#: The release that rejects a drive-qualified id when it saves results.
DRIVE_QUALIFIED_SINCE = "2.13"


def _check_drive_qualified(
    field_name: str,
    value: str,
    report: GapReport,
    path: str,
    locator: str | None,
    *,
    adk_version: str | None,
) -> None:
    """EVS076: an id starting with a letter and a colon (`c:pass`).

    ADK 2.13 validates `eval_set_id` and `app_name` as path segments when it
    saves results: `/` and `\\` were refused already on 2.9 ("must not contain
    path separators", which EVS003 covers for `eval_set_id`), and 2.13 adds
    "must not be drive-qualified". Through `adk eval` that raises after
    inference and scoring, so the run is paid for and still exits 1.
    """
    if not DRIVE_QUALIFIED_RE.match(value):
        return
    from .env import version_at_least  # local import: keeps this module light

    on_213 = version_at_least(adk_version, DRIVE_QUALIFIED_SINCE)
    report.add(
        "EVS076",
        "error" if on_213 else "warn",
        "evalset",
        f"`{field_name}` {value!r} is drive-qualified: ADK 2.13 raises ValueError "
        f"\"{field_name} '{value}' must not be drive-qualified.\" when saving results after "
        "inference, so the run fails after the model calls are spent"
        + ("" if on_213 else " (accepted through 2.12.0)"),
        path=path,
        locator=locator,
        fix=(
            "drop the `<letter>:` prefix (a colon later in the id is allowed); `/` and `\\` "
            'were already refused on 2.9 ("must not contain path separators", EVS003 for '
            "eval_set_id)"
        ),
        source="adk-python 2.13.0: evaluation/_path_validation.py (validate_path_segment)",
    )


#: EVS125: state key names that read like the answer key, as whole tokens
#: (split on `_`, `-`, `.`, `:`, spaces and camelCase, any case). A prefix such as
#: `expected` or `gold` counts only before an answer word, so `expected_delivery_date`
#: and `gold_member` (ordinary inputs) do not match.
ANSWER_KEY_PAIRS = (("ground", "truth"), ("answer", "key"))
ANSWER_KEY_TOKENS = frozenset({"groundtruth", "answerkey"})
ANSWER_KEY_PREFIXES = frozenset({"expected", "correct", "gold", "golden", "reference", "true"})
ANSWER_WORDS = frozenset(
    {
        "answer",
        "answers",
        "output",
        "outputs",
        "response",
        "responses",
        "reply",
        "result",
        "results",
        "label",
        "labels",
        "outcome",
        "outcomes",
        "verdict",
        "decision",
        "class",
        "category",
        "intent",
        "route",
        "trajectory",
        "tool",
        "tools",
        "action",
        "actions",
    }
)
_KEY_TOKEN = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
_SRC_ANSWER_KEY = (
    "adk-python: evaluation/evaluation_generator.py (session_input.state seeds the eval "
    "session); utils/instructions_utils.py ({key} placeholders); adk-docs: docs/sessions/state.md"
)


def answer_key_name(key: str) -> bool:
    """Does a state key's name read like the expected answer (`ground_truth`,
    `expected_answer`, `answer_key`, `correct_label`, `gold_output`)?"""
    bare = key.split(":", 1)[1] if key.split(":", 1)[0] in ("app", "user", "temp") else key
    tokens = [token.lower() for token in _KEY_TOKEN.findall(bare)]
    if any(token in ANSWER_KEY_TOKENS for token in tokens):
        return True
    pairs = set(pairwise(tokens))
    if any(pair in pairs for pair in ANSWER_KEY_PAIRS):
        return True
    return any(first in ANSWER_KEY_PREFIXES and second in ANSWER_WORDS for first, second in pairs)


def _answer_keys(value: Any, prefix: str = "", depth: int = 0) -> list[str]:
    """Answer-key names among a state dict's keys, nested dicts included."""
    if not isinstance(value, dict) or depth > 3:
        return []
    found: list[str] = []
    for key, inner in value.items():
        dotted = f"{prefix}{key}"
        if answer_key_name(str(key)):
            found.append(dotted)
        found.extend(_answer_keys(inner, f"{dotted}.", depth + 1))
    return found


def _check_answer_key_state(case: dict[str, Any], index: int, report: GapReport, path: str) -> None:
    """EVS125 (heuristic, info): `session_input.state` seeds keys named like the
    answer. The agent reads session state (tools, callbacks, `{key}`
    placeholders), so the case can pass by reading the answer."""
    session_input = case.get("session_input")
    state = session_input.get("state") if isinstance(session_input, dict) else None
    keys = _answer_keys(state)
    if not keys:
        return
    eval_id = case.get("eval_id")
    locator = f"eval_cases[{index}]" + (f" ({eval_id})" if isinstance(eval_id, str) else "")
    report.add(
        "EVS125",
        "info",
        "evalset",
        f"`session_input.state` seeds {', '.join(repr(k) for k in keys)}, named like the "
        "answer this case checks for. The agent can read session state (a tool, a callback or "
        "a `{key}` instruction placeholder), so the case may pass because the answer was "
        "handed in rather than worked out",
        path=path,
        locator=f"{locator}.session_input.state",
        fix=(
            "keep the expected value only in what the judge compares (`final_response`, "
            "`intermediate_data.tool_uses`, rubrics), never in the session; rename the key if it "
            "is an ordinary input"
        ),
        source=_SRC_ANSWER_KEY,
    )


#: `SessionInput.events` (main after 2.16.1): events that seed the eval session.
SESSION_EVENTS_COMMIT = "9101195ae"
#: Main after 2.16.1 still reads 2.16.1 in version.py, so the first release that can
#: carry it is 2.16.2; `main` (unparsable) counts as having it.
SESSION_EVENTS_SINCE = "2.16.2"
_SRC_SESSION_EVENTS = (
    "adk-python v2.16.1: evaluation/eval_case.py (SessionInput: app_name, user_id, "
    "session_id, state; extra keys kept and ignored), evaluation/evaluation_generator.py "
    "(_get_or_create_eval_session), evaluation/local_eval_sets_manager.py (legacy loader); "
    "9101195ae (main after 2.16.1); measured on 2.9.2, 2.14.1, 2.16.1 and main"
)


def _check_session_events(
    case: dict[str, Any],
    index: int,
    report: GapReport,
    path: str,
    *,
    adk_version: str | None = None,
    legacy: bool = False,
) -> None:
    """EVS126: a case seeds its session with `session_input.events` (legacy
    `initial_session.events`). Through 2.16.1 and unprobed (warn) ADK keeps the
    key as an unknown extra and ignores it, and the legacy loader drops it, so
    the session starts empty. From 2.16.2 or on `main` (info) `9101195ae`
    appends them to the eval session."""
    from .env import runner_at_least  # local import: keeps this module light

    session_input = case.get("session_input")
    events = session_input.get("events") if isinstance(session_input, dict) else None
    if not isinstance(events, list) or not events:
        return
    eval_id = case.get("eval_id")
    if legacy:
        field_name = "initial_session.events"
        locator = f"[{index}]" + (f" ({eval_id})" if isinstance(eval_id, str) else "")
    else:
        field_name = "session_input.events"
        locator = f"eval_cases[{index}]" + (f" ({eval_id})" if isinstance(eval_id, str) else "")
    count = f"{len(events)} event{'s' if len(events) != 1 else ''}"
    runner = adk_version or "not probed, so written for the 2.16 target"
    if runner_at_least(adk_version, SESSION_EVENTS_SINCE, unprobed=False):
        severity = "info"
        message = (
            f"`{field_name}` seeds the eval session with {count} (`{SESSION_EVENTS_COMMIT}`, "
            "main after 2.16.1): they are appended as restored events, `partial` ones are "
            "dropped, and nothing is seeded when a pinned `session_id` names a session that "
            "already exists. ADK 2.16.1 and older ignore the field and start from an empty "
            f"session (runner {runner})"
        )
        fix = (
            "keep the case on a runner newer than 2.16.1; to run it on 2.16.1 as well, seed the "
            "state the events leave behind through `session_input.state`"
        )
    else:
        severity = "warn"
        ignored = (
            "the legacy loader drops it"
            if legacy
            else "`SessionInput` has no `events` field and keeps it as an unknown key"
        )
        message = (
            f"`{field_name}` holds {count}, and through ADK 2.16.1 {ignored} without an error: "
            "the eval session starts empty, without those earlier turns or the state their "
            "`state_delta` would set, so the case tests a fresh conversation. "
            f"`{SESSION_EVENTS_COMMIT}` (main after 2.16.1) seeds them (runner {runner})"
        )
        fix = (
            "through 2.16.1 put the state the events would leave in `session_input.state`, or "
            "replay the earlier turns as invocations in `conversation`; keep `events` only for a "
            "runner newer than 2.16.1"
        )
    report.add(
        "EVS126",
        severity,
        "evalset",
        message,
        path=path,
        locator=f"{locator}.{field_name}",
        fix=fix,
        source=_SRC_SESSION_EVENTS,
    )


def _check_seeded_state(
    case: dict[str, Any], index: int, state_key_read: Any, report: GapReport, path: str
) -> None:
    """EVS075: a case seeds a state key the agent never reads."""
    session_input = case.get("session_input")
    state = session_input.get("state") if isinstance(session_input, dict) else None
    if not isinstance(state, dict) or not state:
        return
    unread = sorted(str(key) for key in state if not state_key_read(str(key)))
    if not unread:
        return
    eval_id = case.get("eval_id")
    locator = f"eval_cases[{index}]" + (f" ({eval_id})" if isinstance(eval_id, str) else "")
    report.add(
        "EVS075",
        "info",
        "evalset",
        f"`session_input.state` seeds {', '.join(repr(k) for k in unread)}, which nothing "
        "in the agent reads (no `{key}`/`{key?}` instruction placeholder, no "
        "`state[...]`/`state.get(...)` with that key)",
        path=path,
        locator=f"{locator}.session_input.state",
        fix=(
            "check the key's spelling against the agent's state keys; a seeded key nobody "
            "reads cannot simulate a resumed session, so the case may not test what its id "
            "says"
        ),
        source="adk-python: utils/instructions_utils.py; adk-docs: docs/sessions/state.md",
    )


def _validate_scenario(scenario: Any, report: GapReport, path: str, locator: str) -> None:
    if not isinstance(scenario, dict):
        report.add(
            "EVS090",
            "error",
            "evalset",
            "`conversation_scenario` must be an object",
            path=path,
            locator=locator,
            source="adk-python: evaluation/conversation_scenarios.py",
        )
        return
    if not scenario.get("starting_prompt"):
        report.add(
            "EVS091",
            "error",
            "evalset",
            "`conversation_scenario.starting_prompt` is required",
            path=path,
            locator=locator,
            source="adk-python: evaluation/conversation_scenarios.py",
        )
    if not scenario.get("conversation_plan"):
        report.add(
            "EVS092",
            "error",
            "evalset",
            "`conversation_scenario.conversation_plan` is required: it is what the "
            "simulated user follows",
            path=path,
            locator=locator,
            source="adk-python: evaluation/conversation_scenarios.py",
        )
    unknown = sorted(set(scenario) - CONVERSATION_SCENARIO_KEYS)
    if unknown:
        report.add(
            "EVS093",
            "error",
            "evalset",
            f"unrecognized key(s) on the conversation_scenario: {', '.join(unknown)}",
            path=path,
            locator=locator,
            fix=(
                f'`ConversationScenario` is extra="forbid" and accepts only '
                f"{', '.join(sorted(CONVERSATION_SCENARIO_KEYS))}"
            ),
            source=('adk-python: evaluation/conversation_scenarios.py (extra="forbid")'),
        )


def _validate_invocation(
    invocation: Any,
    report: GapReport,
    path: str,
    locator: str,
    *,
    tool_known: Any,
    reference_metrics: bool | None,
) -> None:
    if not isinstance(invocation, dict):
        report.add(
            "EVS020",
            "error",
            "evalset",
            "invocation must be an object",
            path=path,
            locator=locator,
            source=_SRC_EVAL_CASE,
        )
        return

    since = sorted(
        (key, release) for key, release in INVOCATION_KEYS_SINCE.items() if key in invocation
    )
    if since and not any(f.id == "EVS049" for f in report.findings):
        fields = ", ".join(f"`{key}` (ADK {release}+)" for key, release in since)
        report.add(
            "EVS049",
            "info",
            "evalset",
            f"this case was captured on a newer ADK: {fields}",
            path=path,
            locator=locator,
            fix=(
                "fine on the release that wrote it, and nothing to remove. Measured on the "
                'wheels: ADK 2.9.2 refuses the file (`Invocation` is extra="forbid", so '
                "`duration` is an extra input), while 2.10 reads it. Strip the field if the "
                "suite has to run on 2.9 as well"
            ),
            source=f"{_SRC_EVAL_CASE} (Invocation.duration, new in 2.10)",
        )

    unknown = sorted(set(invocation) - INVOCATION_KEYS)
    if unknown:
        report.add(
            "EVS021",
            "error",
            "evalset",
            f"unrecognized key(s) on the invocation: {', '.join(unknown)}",
            path=path,
            locator=locator,
            fix=(
                '`Invocation` is extra="forbid", so this raises a ValidationError '
                "when the file is read; remove or rename the key"
            ),
            source=f'{_SRC_EVAL_CASE} (Invocation, extra="forbid")',
        )

    user_content = invocation.get("user_content")
    if not user_content:
        report.add(
            "EVS022",
            "error",
            "evalset",
            "invocation is missing `user_content`",
            path=path,
            locator=locator,
            source=_SRC_EVAL_CASE,
        )
    else:
        if not text_of(user_content).strip() and not _has_non_text_part(user_content):
            report.add(
                "EVS023",
                "error",
                "evalset",
                "`user_content` carries no text and no other part",
                path=path,
                locator=locator,
                fix='add parts: [{"text": "..."}]',
                source=_SRC_EVAL_CASE,
            )
        role = user_content.get("role") if isinstance(user_content, dict) else None
        if role not in (None, "user"):
            report.add(
                "EVS024",
                "warn",
                "evalset",
                f'`user_content.role` is {role!r}; the user turn should be "user"',
                path=path,
                locator=locator,
                source=_SRC_EVAL_CASE,
            )

    final_response = invocation.get("final_response")
    has_reference = bool(text_of(final_response).strip())
    if not has_reference:
        if reference_metrics:
            report.add(
                "EVS025",
                "error",
                "evalset",
                "no `final_response` text, but the criteria compare against a reference "
                "response (response_match_score / final_response_match_v2)",
                path=path,
                locator=locator,
                fix=(
                    "add the expected answer, or drop the reference-based metric "
                    "(set response_match_score to 0.0 for trajectory-only cases)"
                ),
                source="adk-docs: docs/evaluate/criteria.md",
            )
        else:
            report.add(
                "EVS026",
                "info",
                "evalset",
                "no `final_response` text: this case asserts trajectory only",
                path=path,
                locator=locator,
            )

    data = invocation.get("intermediate_data")
    if data is not None and not isinstance(data, dict):
        report.add(
            "EVS027",
            "error",
            "evalset",
            "`intermediate_data` must be an object",
            path=path,
            locator=locator,
            source=_SRC_EVAL_CASE,
        )
        return
    if isinstance(data, dict):
        # `intermediate_data` is a union: the hand-written `IntermediateData`
        # shape, or the `InvocationEvents` shape a captured run writes. Keys from
        # both at once match neither member, so pydantic rejects the whole file.
        both = sorted(set(data) & INTERMEDIATE_DATA_KEYS)
        if set(data) & INVOCATION_EVENTS_KEYS and both:
            report.add(
                "EVS047",
                "error",
                "evalset",
                "`intermediate_data` mixes the two shapes it can take: "
                f"`invocation_events` together with {', '.join(both)}",
                path=path,
                locator=locator,
                fix=(
                    'pick one - `{"tool_uses": [...]}` for a hand-written case, or '
                    '`{"invocation_events": [...]}` for a captured run. Both models are '
                    'extra="forbid", so a mixed object matches neither and the file '
                    "raises at load"
                ),
                source=f"{_SRC_EVAL_CASE} (IntermediateDataType union)",
            )
        else:
            allowed = (
                INVOCATION_EVENTS_KEYS
                if set(data) & INVOCATION_EVENTS_KEYS
                else INTERMEDIATE_DATA_KEYS
            )
            unknown_data = sorted(set(data) - allowed)
            if unknown_data:
                model = (
                    "InvocationEvents" if allowed is INVOCATION_EVENTS_KEYS else "IntermediateData"
                )
                report.add(
                    "EVS047",
                    "error",
                    "evalset",
                    f"unrecognized key(s) in `intermediate_data`: {', '.join(unknown_data)}",
                    path=path,
                    locator=locator,
                    fix=(
                        f'`{model}` is extra="forbid" and accepts only {", ".join(sorted(allowed))}'
                    ),
                    source=f'{_SRC_EVAL_CASE} ({model}, extra="forbid")',
                )
        tool_uses = data.get("tool_uses")
        if tool_uses is not None and not isinstance(tool_uses, list):
            report.add(
                "EVS028",
                "error",
                "evalset",
                "`intermediate_data.tool_uses` must be an array",
                path=path,
                locator=locator,
                source=_SRC_EVAL_CASE,
            )
            return
        for position, tool_use in enumerate(tool_uses or []):
            tool_locator = f"{locator}.tool_uses[{position}]"
            if not isinstance(tool_use, dict):
                report.add(
                    "EVS029",
                    "error",
                    "evalset",
                    "tool use must be an object",
                    path=path,
                    locator=tool_locator,
                    source=_SRC_EVAL_CASE,
                )
                continue
            name = tool_use.get("name")
            if not name:
                report.add(
                    "EVS035",
                    "error",
                    "evalset",
                    "tool use is missing `name`",
                    path=path,
                    locator=tool_locator,
                    source=_SRC_EVAL_CASE,
                )
            elif (
                tool_known is not None
                and not tool_known(str(name))
                and str(name) not in ADK_CLIENT_CALLS
            ):
                report.add(
                    "EVS036",
                    "error",
                    "evalset",
                    f"expected call to {name!r}, which the agent does not define",
                    path=path,
                    locator=tool_locator,
                    fix="fix the spelling, or add the tool; a name that never fires can never match",
                    source="adk-python: evaluation/trajectory_evaluator.py",
                )
            args = tool_use.get("args")
            if args is not None and not isinstance(args, dict):
                report.add(
                    "EVS037",
                    "error",
                    "evalset",
                    "`args` must be an object",
                    path=path,
                    locator=tool_locator,
                    source=_SRC_EVAL_CASE,
                )

        _validate_tool_responses(data, tool_uses, report, path, locator)
        _validate_intermediate_responses(data, report, path, locator)


def _validate_tool_responses(
    data: dict[str, Any], tool_uses: Any, report: GapReport, path: str, locator: str
) -> None:
    responses = data.get("tool_responses")
    if responses is None:
        return
    if not isinstance(responses, list):
        report.add(
            "EVS048",
            "error",
            "evalset",
            "`intermediate_data.tool_responses` must be an array",
            path=path,
            locator=locator,
            source=_SRC_EVAL_CASE,
        )
        return
    expected = len(tool_uses) if isinstance(tool_uses, list) else 0
    if expected and len(responses) != expected:
        report.add(
            "EVS110",
            "info",
            "evalset",
            f"{len(responses)} tool_responses for {expected} tool_uses",
            path=path,
            locator=locator,
            fix=(
                "responses pair positionally with calls; an unequal count usually means a "
                "call was added without its recorded result, and nothing reads the orphan"
            ),
            source=_SRC_EVAL_CASE,
        )


def _validate_intermediate_responses(
    data: dict[str, Any], report: GapReport, path: str, locator: str
) -> None:
    """Each entry is a `[author, parts]` pair, not an object.

    `IntermediateData.intermediate_responses` is typed
    `list[tuple[str, list[Part]]]`, so a dict here fails validation at load.
    """
    entries = data.get("intermediate_responses")
    if entries is None:
        return
    if not isinstance(entries, list):
        report.add(
            "EVS111",
            "error",
            "evalset",
            "`intermediate_data.intermediate_responses` must be an array",
            path=path,
            locator=locator,
            source=_SRC_EVAL_CASE,
        )
        return
    for position, entry in enumerate(entries):
        where = f"{locator}.intermediate_responses[{position}]"
        if not isinstance(entry, (list, tuple)) or len(entry) != 2:
            report.add(
                "EVS111",
                "error",
                "evalset",
                "intermediate response must be a two-element [author, parts] pair",
                path=path,
                locator=where,
                fix='write ["sub_agent_name", [{"text": "..."}]]',
                source=_SRC_EVAL_CASE,
            )
            continue
        author, parts = entry
        if not isinstance(author, str) or not author:
            report.add(
                "EVS111",
                "error",
                "evalset",
                "intermediate response author must be a non-empty string",
                path=path,
                locator=where,
                source=_SRC_EVAL_CASE,
            )
        if not isinstance(parts, list):
            report.add(
                "EVS111",
                "error",
                "evalset",
                "intermediate response parts must be an array of content parts",
                path=path,
                locator=where,
                source=_SRC_EVAL_CASE,
            )


def _has_non_text_part(content: Any) -> bool:
    if not isinstance(content, dict):
        return False
    for part in content.get("parts") or []:
        if isinstance(part, dict) and set(part) - {"text"}:
            return True
    return False


def missing_text_property_finding(
    finding_id: str,
    area: str,
    *,
    adk_version: str | None,
) -> tuple[str, str, str]:
    """(severity, message, fix) for a rubric with no `text_property`.

    `RubricContent.text_property` is required up to ADK 2.11 and defaults to
    None from 2.12 (7d8c950): the file validates there, but the judge has no
    property to answer. So it is an error only on a runner known to be older.
    """
    from .env import version_at_least  # local import: keeps this module light

    if adk_version and not version_at_least(adk_version, "2.12"):
        return (
            "error",
            (
                f"rubric needs `rubric_content.text_property`: ADK {adk_version} requires it "
                "and rejects the file"
            ),
            (
                "add the one yes/no property the judge should answer; ADK 2.12 made the field "
                "optional, earlier releases do not accept a rubric without it"
            ),
        )
    return (
        "warn",
        (
            "rubric has no `rubric_content.text_property`: ADK 2.12 accepts it (default None), "
            "but the judge has no property to answer, and 2.9-2.11 reject the file"
        ),
        (
            "add the one yes/no property the judge should answer; generated rubrics always "
            "carry it so the suite stays portable to 2.9"
        ),
    )


def _validate_rubric(
    rubric: Any,
    report: GapReport,
    path: str,
    locator: str,
    *,
    per_case: bool,
    adk_version: str | None = None,
    scope: str = "case",
) -> None:
    if not isinstance(rubric, dict):
        report.add(
            "EVS080",
            "error",
            "evalset",
            "rubric must be an object",
            path=path,
            locator=locator,
            source=_SRC_RUBRICS,
        )
        return
    if not rubric.get("rubric_id"):
        report.add(
            "EVS081",
            "error",
            "evalset",
            "rubric is missing `rubric_id`",
            path=path,
            locator=locator,
            source=_SRC_RUBRICS,
        )
    content = rubric.get("rubric_content")
    if not isinstance(content, dict):
        report.add(
            "EVS082",
            "error",
            "evalset",
            "rubric needs a `rubric_content` object",
            path=path,
            locator=locator,
            source=_SRC_RUBRICS,
        )
    elif not content.get("text_property"):
        severity, message, fix = missing_text_property_finding(
            "EVS082", "evalset", adk_version=adk_version
        )
        report.add(
            "EVS082",
            severity,
            "evalset",
            message,
            path=path,
            locator=locator,
            fix=fix,
            source=f"{_SRC_RUBRICS} (RubricContent.text_property)",
        )
    unknown = sorted(set(rubric) - RUBRIC_KEYS)
    if unknown:
        report.add(
            "EVS085",
            "error",
            "evalset",
            f"unrecognized key(s) on the rubric: {', '.join(unknown)}",
            path=path,
            locator=locator,
            fix=(f'`Rubric` is extra="forbid" and accepts only {", ".join(sorted(RUBRIC_KEYS))}'),
            source=f'{_SRC_RUBRICS} (Rubric, extra="forbid")',
        )
    if per_case:
        rubric_type = rubric.get("type")
        if not rubric_type:
            report.add(
                "EVS083",
                "warn",
                "evalset",
                f"per-{scope} rubric has no `type`, so no criterion will pick it up",
                path=path,
                locator=locator,
                fix=f"set type to one of {', '.join(RUBRIC_TYPES)}",
                source=_SRC_RUBRICS,
            )
        elif rubric_type not in RUBRIC_TYPES:
            report.add(
                "EVS084",
                "error",
                "evalset",
                f"rubric `type` {rubric_type!r} is not one of {', '.join(RUBRIC_TYPES)}",
                path=path,
                locator=locator,
                source=_SRC_RUBRICS,
            )


# ---------------------------------------------------------------------------
# legacy migration
# ---------------------------------------------------------------------------


def _legacy_turn(name: str, turn: int, item: dict[str, Any]) -> dict[str, Any]:
    tool_uses = [
        {"name": old.get("tool_name"), "args": old.get("tool_input") or {}}
        for old in item.get("expected_tool_use") or []
        if isinstance(old, dict)
    ]
    intermediate = [
        [resp.get("author"), [{"text": resp.get("text", "")}]]
        for resp in item.get("expected_intermediate_agent_responses") or []
        if isinstance(resp, dict)
    ]
    return {
        "invocation_id": f"{name}_turn_{turn + 1}",
        "user_content": {"parts": [{"text": item.get("query", "")}], "role": "user"},
        "final_response": {
            "parts": [{"text": item.get("reference", "")}],
            "role": "model",
        },
        "intermediate_data": {
            "tool_uses": tool_uses,
            "intermediate_responses": intermediate,
        },
    }


def migrate_legacy(
    legacy: list[dict[str, Any]],
    *,
    eval_set_id: str,
    app_name: str | None = None,
    user_id: str = "evaluator",
) -> dict[str, Any]:
    """Convert either legacy list format to the EvalSet schema.

    Mirrors `convert_eval_set_to_pydantic_schema`, but keeps ids stable and
    readable instead of generating UUIDs: an evalset is a specification under
    version control, and a stable diff matters more than a unique id.

    Two shapes exist in the wild. The **wrapped** one is a list of cases, each
    with its own ``data`` array of turns. The **flat** one is a bare list of
    turns; `AgentEvaluator._get_eval_set_from_old_format` takes the whole list
    as one case's ``data``, so that is what happens here - splitting it per
    turn would invent cases that never shared a session and quietly change what
    the file asserts.
    """
    if not isinstance(legacy, list):
        legacy = []
    shape = legacy_shape(legacy)
    entries: list[dict[str, Any]]
    if shape == "flat":
        entries = [
            {
                "name": eval_set_id,
                "data": [item for item in legacy if isinstance(item, dict)],
                "initial_session": {},
            }
        ]
    else:
        entries = [entry for entry in legacy if isinstance(entry, dict)]

    cases: list[dict[str, Any]] = []
    for position, entry in enumerate(entries):
        name = entry.get("name") or f"case_{position + 1}"
        initial = entry.get("initial_session") or entry.get("initial_state") or {}
        if not isinstance(initial, dict):
            initial = {}
        conversation = [
            _legacy_turn(name, turn, item)
            for turn, item in enumerate(entry.get("data") or [])
            if isinstance(item, dict)
        ]
        session_input: dict[str, Any] = {
            "app_name": initial.get("app_name") or app_name or eval_set_id,
            "user_id": initial.get("user_id") or user_id,
            "state": initial.get("state") or {},
        }
        # Seeded events are kept (main after 2.16.1 reads them as
        # `session_input.events`, `9101195ae`; 2.16.1 and older ignore them either
        # way): dropping them would lose the case's earlier turns without a word.
        events = initial.get("events")
        if isinstance(events, list) and events:
            session_input["events"] = events
        cases.append(
            {
                "eval_id": name,
                "conversation": conversation,
                "session_input": session_input,
            }
        )

    return {
        "eval_set_id": eval_set_id,
        "name": eval_set_id.replace("_", " ").strip().title(),
        "description": "Migrated from the legacy ADK eval file format.",
        "eval_cases": cases,
    }


def sanitize_eval_set_id(raw: str) -> str:
    """Turn a filename stem into a legal `eval_set_id`."""
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", raw).strip("_")
    if not cleaned:
        cleaned = "eval_set"
    if not cleaned[0].isalpha():
        cleaned = f"s_{cleaned}"
    return cleaned
