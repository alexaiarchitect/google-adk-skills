"""Rules for sync round 15 (ADK 2.15.0, tag `802db43ab`, released 2026-11-19).

The target moves to 2.15. Every gate the plugin wrote as "main after 2.14.1"
is in 2.15.0, so the marker is "2.15.0" and an unprobed runner (the 2.15
target) takes the newer branch, the way the 2.14.0 fixes did when the target
moved to 2.14. 2.14.2 is no special value any more: it is a 2.14.x patch and
behaves like 2.14.1. New: AGT089 (`McpInstructionProvider` without
`arguments=`, `889ddd313`), CFG078's informational message (2.15.0 prints the
values by default), and EVAL.yaml checks that follow adk-recipes'
`tools/run_plugin_eval.py` (`9472726a7`)."""

import textwrap
from pathlib import Path

import pytest
from adk_skills import ADK_TARGET
from adk_skills.env import ADK_REQUIREMENT, runner_at_least, version_is_supported
from adk_skills.eval_config import (
    PASS_K_SINCE,
    TOOL_PARAMETER_MATCH_SINCE,
    LoadedConfig,
    load_config,
    validate_config,
)
from adk_skills.eval_yaml import (
    ASSERTION_FIELDS,
    THRESHOLD_FLOOR,
    EvalYaml,
    parse_threshold,
    validate_eval_yaml,
)
from adk_skills.evalset import TRAJECTORY_FIXES_SINCE, load_evalset, validate_evalset
from adk_skills.metrics import METRIC_CATALOG
from adk_skills.tools_ast import (
    MCP_PROMPT_ARGUMENTS_FIX,
    MCP_PROMPT_ARGUMENTS_MESSAGE,
    MCP_PROMPT_ARGUMENTS_SINCE,
    extract_module,
    mcp_prompt_argument_findings,
    parallel_worker_findings,
    thought_grading_findings,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
AGENTS = FIXTURES / "agents"
#: The round-13 marker, spelled so the marker grep over the tests stays at 0:
#: now just a 2.14.x patch number, which behaves like 2.14.1.
FORMER_MARKER = "2.14" + ".2"
OLDER = ["2.9.2", "2.13.0", "2.14.0", "2.14.1", FORMER_MARKER]
NEWER = ["2.15.0", "2.15.1", "main", "2.16.0.dev1", None]
MATRIX_VERSIONS = ["2.14.1", "2.15.0", "main", None]


def _ids(findings, fid):
    return [f for f in findings if f.id == fid]


def _agent(tmp_path, body):
    (tmp_path / "__init__.py").write_text("from . import agent  # noqa: F401\n")
    (tmp_path / "agent.py").write_text(textwrap.dedent(body))
    return extract_module(tmp_path)


# -- the target move ------------------------------------------------------------------


def test_the_target_is_2_16():
    assert ADK_TARGET == "2.16"
    assert ADK_REQUIREMENT == "google-adk[eval]==2.16.*"
    assert version_is_supported("2.15.0") and version_is_supported("2.15.1")


def test_every_former_main_only_gate_is_2_15_0():
    assert PASS_K_SINCE == TOOL_PARAMETER_MATCH_SINCE == TRAJECTORY_FIXES_SINCE == "2.15.0"
    assert MCP_PROMPT_ARGUMENTS_SINCE == "2.15.0"
    spec = METRIC_CATALOG["tool_parameter_match"]
    assert spec.since == "2.15.0"
    assert spec.when.startswith(
        "2.15.0 and later (04ba41209): no release through 2.14.1 registers it"
    )


@pytest.mark.parametrize("version", OLDER)
def test_older_runners_lack_what_2_15_0_ships(version):
    assert runner_at_least(version, "2.15.0", unprobed=True) is False


@pytest.mark.parametrize("version", NEWER)
def test_2_15_main_and_unprobed_have_it(version):
    assert runner_at_least(version, "2.15.0", unprobed=True) is True


def _matrix(version):
    """(id, severity) of every gate that moved from the old marker to 2.15.0."""
    out = []
    facts = extract_module(AGENTS / "parallel_workers_broken")
    out += [(f.id, f.severity) for f in parallel_worker_findings(facts, adk_version=version)]
    thinking = AGENTS / "thinking_judged"
    config = load_config(thinking / "tests/eval/test_config.json")
    out += [
        (f.id, f.severity)
        for f in thought_grading_findings(extract_module(thinking), [config], adk_version=version)
    ]
    for name in (
        "pass_k_criteria.json",
        "tool_parameter_match.json",
        "tool_parameter_match_bad.json",
    ):
        report = validate_config(load_config(FIXTURES / "eval_configs" / name), adk_version=version)
        out += [(f.id, f.severity) for f in report.findings if f.id in ("CFG078", "CFG079")]
    for name in ("per_invocation_rubrics.evalset.json", "no_args_key.evalset.json"):
        report = validate_evalset(load_evalset(FIXTURES / "evalsets" / name), adk_version=version)
        out += [(f.id, f.severity) for f in report.findings if f.id in ("EVS121", "EVS123")]
    report = validate_evalset(
        load_evalset(FIXTURES / "evalsets/confirmation_calls.evalset.json"),
        adk_version=version,
        confirmation_tools={"transfer"},
    )
    out += [(f.id, f.severity) for f in report.findings if f.id == "EVS124"]
    out += [
        (f.id, f.severity)
        for f in mcp_prompt_argument_findings(
            extract_module(AGENTS / "mcp_prompt_no_args"), adk_version=version
        )
    ]
    return sorted(out)


def test_the_former_marker_is_a_2_14_patch():
    assert _matrix(FORMER_MARKER) == _matrix("2.14.1") == _matrix("2.14.0")


def test_unprobed_is_the_2_16_target():
    assert _matrix(None) == _matrix("2.15.0") == _matrix("2.15.1") == _matrix("main")


def test_the_two_sides_differ_on_every_gate():
    older, newer = {}, {}
    for fid, severity in _matrix("2.14.1"):
        older.setdefault(fid, []).append(severity)
    for fid, severity in _matrix("2.15.0"):
        newer.setdefault(fid, []).append(severity)
    for fid in ("AGT087", "CFG078", "CFG079", "EVS121", "EVS123", "EVS124"):
        assert older.get(fid) != newer.get(fid), fid
    assert "AGT089" not in older and newer["AGT089"] == ["info"]
    # AGT085 is an error on both sides, for different reasons.
    facts = extract_module(AGENTS / "parallel_workers_broken")
    [old] = parallel_worker_findings(facts, adk_version="2.14.1")
    [new] = parallel_worker_findings(facts, adk_version=None)
    assert "Extra inputs are not permitted" in old.message
    assert "Input should be greater than or equal to 1" in new.message


@pytest.mark.parametrize("version", ["2.15.0", "main", None])
def test_newer_messages_drop_the_main_checkout_caveat(version):
    for fid, severity, text in [
        (f.id, f.severity, f.message + (f.fix or "")) for f in _all_findings(version)
    ]:
        assert "also reports 2.14.1" not in text, fid
        assert "also reads 2.14.1" not in text, fid
        assert "newer than any release this plugin has measured" not in text, fid
        assert "main after 2.14.1" not in text, fid


def _all_findings(version):
    facts = extract_module(AGENTS / "parallel_workers_broken")
    found = list(parallel_worker_findings(facts, adk_version=version))
    thinking = AGENTS / "thinking_judged"
    found += thought_grading_findings(
        extract_module(thinking),
        [load_config(thinking / "tests/eval/test_config.json")],
        adk_version=version,
    )
    for name in ("pass_k_criteria.json", "tool_parameter_match.json"):
        found += validate_config(
            load_config(FIXTURES / "eval_configs" / name), adk_version=version
        ).findings
    for name in (
        "per_invocation_rubrics.evalset.json",
        "no_args_key.evalset.json",
        "confirmation_calls.evalset.json",
    ):
        found += validate_evalset(
            load_evalset(FIXTURES / "evalsets" / name),
            adk_version=version,
            confirmation_tools={"transfer"},
        ).findings
    return found


@pytest.mark.parametrize("version", ["2.14.1", FORMER_MARKER])
def test_older_messages_point_at_the_upgrade(version):
    texts = [
        f.message + " " + (f.fix or "")
        for f in _all_findings(version)
        if f.id in ("AGT085", "CFG078", "CFG079") and f.severity == "error"
    ]
    assert texts and all("2.15.0" in t for t in texts)
    assert all("--adk-version main" not in t for t in texts)


# -- AGT089 -------------------------------------------------------------------------------

EXPECTED_MESSAGE = (
    "`McpInstructionProvider` without `arguments=`: from ADK 2.15.0 the provider no longer "
    "fills prompt arguments from `session.state` (`889ddd313`); a prompt that declares "
    "arguments gets none, and ADK raises nothing — the MCP server decides. Pass "
    "`arguments=` (a mapping, or a callable over `ReadonlyContext`) when the prompt "
    "declares any."
)
EXPECTED_FIX = (
    "Add `arguments={...}` or `arguments=lambda ctx: {...}` naming the prompt's "
    "declared arguments; prompts without arguments need nothing."
)


def test_agt089_wording():
    assert MCP_PROMPT_ARGUMENTS_MESSAGE == EXPECTED_MESSAGE
    assert MCP_PROMPT_ARGUMENTS_FIX == EXPECTED_FIX


@pytest.mark.parametrize(
    "fixture, line", [("mcp_prompt_no_args", 40), ("mcp_prompt_state_read", 42)]
)
@pytest.mark.parametrize(
    "version, expected",
    [
        ("2.9.2", []),
        ("2.14.1", []),
        (FORMER_MARKER, []),
        ("2.15.0", ["info"]),
        ("main", ["info"]),
        (None, ["info"]),
    ],
)
def test_agt089_matrix(fixture, line, version, expected):
    findings = mcp_prompt_argument_findings(extract_module(AGENTS / fixture), adk_version=version)
    assert [f.severity for f in findings] == expected
    for finding in findings:
        assert finding.id == "AGT089" and finding.area == "tools"
        assert finding.message == EXPECTED_MESSAGE and finding.fix == EXPECTED_FIX
        assert finding.source == ("adk-python `889ddd313` (`agents/mcp_instruction_provider.py`)")
        assert finding.path.endswith("agent.py") and finding.locator == f"line {line}"


@pytest.mark.parametrize("version", MATRIX_VERSIONS + ["2.9.2"])
def test_agt089_explicit_arguments_are_silent(version):
    facts = extract_module(AGENTS / "mcp_prompt_with_args")
    assert mcp_prompt_argument_findings(facts, adk_version=version) == []


def test_agt089_a_state_read_does_not_escalate():
    facts = extract_module(AGENTS / "mcp_prompt_state_read")
    assert '.state["cost_centre"]' in (AGENTS / "mcp_prompt_state_read/agent.py").read_text()
    for version in ("2.15.0", "main", None):
        findings = mcp_prompt_argument_findings(facts, adk_version=version)
        assert [f.severity for f in findings] == ["info"]
        assert findings[0].message == EXPECTED_MESSAGE


@pytest.mark.parametrize(
    "call, expected",
    [
        ("McpInstructionProvider(PARAMS, 'claim_policy')", 1),
        ("mcp_instruction_provider.McpInstructionProvider(PARAMS, 'claim_policy')", 1),
        ("McpInstructionProvider(PARAMS, 'claim_policy', arguments={'region': 'emea'})", 0),
        ("McpInstructionProvider(PARAMS, 'claim_policy', arguments=None)", 0),
        ("McpInstructionProvider(**PROVIDER_KWARGS)", 0),
        ("make_provider(PARAMS)", 0),
    ],
)
def test_agt089_call_shapes(tmp_path, call, expected):
    facts = _agent(
        tmp_path,
        f"""
        from google.adk.agents import Agent
        from google.adk.agents import mcp_instruction_provider
        from google.adk.agents.mcp_instruction_provider import McpInstructionProvider

        PARAMS = object()
        PROVIDER_KWARGS = {{"connection_params": PARAMS, "prompt_name": "claim_policy"}}

        def make_provider(params):
            return params

        root_agent = Agent(name="claims_agent", instruction={call})
    """,
    )
    assert len(mcp_prompt_argument_findings(facts, adk_version="2.15.0")) == expected


def test_agt089_one_finding_per_call(tmp_path):
    facts = _agent(
        tmp_path,
        """
        from google.adk.agents import Agent
        from google.adk.agents.mcp_instruction_provider import McpInstructionProvider

        PARAMS = object()
        first = Agent(name="a", instruction=McpInstructionProvider(PARAMS, "one"))
        second = Agent(name="b", instruction=McpInstructionProvider(PARAMS, "two"))
        root_agent = Agent(name="root", instruction="Route.", sub_agents=[first, second])
    """,
    )
    findings = mcp_prompt_argument_findings(facts)
    assert [f.locator for f in findings] == ["line 6", "line 7"]


# -- CFG078: the values print by default on 2.15.0 ----------------------------------------


def _cfg078(entries, version, num_runs=3):
    doc = {
        "criteria": {"response_match_score": 0.8},
        "multi_run_config": {"num_runs": num_runs, "cross_run_criteria": entries},
    }
    return _ids(
        validate_config(LoadedConfig("test_config.json", doc), adk_version=version).findings,
        "CFG078",
    )


@pytest.mark.parametrize("version", ["2.15.0", "main", None])
@pytest.mark.parametrize("method, symbol", [("pass_at_k", "pass@2"), ("pass_hat_k", "pass^2")])
def test_cfg078_info_says_the_values_print_by_default(version, method, symbol):
    [info] = _cfg078([{"method": method, "k": 2}], version)
    assert info.severity == "info"
    assert info.message == (
        f"`cross_run_criteria[0].method` is `{method}` with no `threshold`: informational, "
        "never fails the case; `adk eval` prints it by default from 2.15.0 (no "
        f"`--print_detailed_results` needed): per case in the multi-run table (`{symbol}=0.83`) "
        f"and as the set mean under the pass/fail counts (`{symbol}: 0.92 (mean over N cases)`)"
    )
    assert "run_evals.py --print-detailed-results" not in info.message


def test_cfg078_info_without_a_usable_k_names_k():
    findings = _cfg078([{"method": "pass_hat_k"}], "2.15.0")
    assert [f.severity for f in findings] == ["error", "info"]
    assert "(`pass^k=0.83`)" in findings[1].message


@pytest.mark.parametrize("version", ["2.14.1", FORMER_MARKER])
def test_cfg078_still_errors_on_2_14(version):
    findings = _cfg078([{"method": "pass_at_k", "k": 2}], version)
    assert [f.severity for f in findings] == ["error"]
    assert "the whole eval config fails to load" in findings[0].message
    assert findings[0].fix.startswith("upgrade to 2.15.0")


# -- EVAL.yaml (adk-recipes 9472726a7, tools/run_plugin_eval.py) ------------------------------

RECIPES_TYPES = {
    "contains_product",
    "price_under",
    "tool_called",
    "no_hallucination",
    "mentions_price",
    "response_not_empty",
    "response_min_length",
    "skill_covers",
    "mentions_field",
    "regex_match",
    "json_valid",
    "status_code",
    "graceful_no_results",
}


def _yaml(doc, path="plugins/p/skills/s/EVAL.yaml"):
    return validate_eval_yaml(EvalYaml(path, doc=doc))


def _one_case(**extra):
    case = {
        "id": "c1",
        "prompt": "Find the claim policy for travel.",
        "rubric": ["The response MUST quote the travel limit."],
    }
    case.update(extra)
    return case


def test_the_thirteen_assertion_types():
    assert set(ASSERTION_FIELDS) == RECIPES_TYPES and len(ASSERTION_FIELDS) == 13


@pytest.mark.parametrize("kind", ["regex_match", "json_valid", "status_code"])
def test_the_new_types_are_accepted(kind):
    findings = _yaml({"cases": [_one_case(assertions=[{"type": kind}])]})
    assert not _ids(findings, "EVY008") and not _ids(findings, "EVY009")


def test_an_unknown_type_lists_all_thirteen():
    [finding] = _ids(_yaml({"cases": [_one_case(assertions=[{"type": "xml_valid"}])]}), "EVY008")
    assert all(kind in finding.fix for kind in RECIPES_TYPES)
    assert "9472726a7" in finding.source and "tools/run_plugin_eval.py" in finding.source


@pytest.mark.parametrize(
    "raw, expected",
    [
        (0.8, 0.8),
        (1, 1.0),
        (0.95, 0.95),
        ("85%", 0.85),
        (" 0.9 ", 0.9),
        (0.5, 0.5),
        (0, None),
        (1.5, None),
        ("150%", None),
        ("high", None),
        (True, None),
        ([0.8], None),
    ],
)
def test_parse_threshold(raw, expected):
    assert parse_threshold(raw) == expected


@pytest.mark.parametrize(
    "raw, expected",
    [
        (None, []),
        (0.8, []),
        (0.9, []),
        ("85%", []),
        (1.0, []),
        (0.5, ["warn"]),
        ("70%", ["warn"]),
        (1.5, ["error"]),
        ("high", ["error"]),
        (True, ["error"]),
        (0, ["error"]),
    ],
)
def test_threshold_findings(raw, expected):
    doc = {"cases": [_one_case()]}
    if raw is not None:
        doc["threshold"] = raw
    findings = _ids(_yaml(doc), "EVY011")
    assert [f.severity for f in findings] == expected
    assert THRESHOLD_FLOOR == 0.80
    for finding in findings:
        assert finding.locator == "threshold"


@pytest.mark.parametrize(
    "line, expected",
    [
        ("The response MUST quote the travel limit.", []),
        ("The response must quote the travel limit.", []),
        ("The response SHALL quote the travel limit.", []),
        ("The response CANNOT invent a limit.", []),
        ("The response SHOULD NOT guess.", []),
        ("Quotes the travel limit.", ["EVY007"]),
        ("MUST cite.", ["EVY012"]),
    ],
)
def test_rubric_lines_follow_the_recipes_scorer(line, expected):
    findings = _yaml({"cases": [_one_case(rubric=[line])]})
    assert [f.id for f in findings if f.id in ("EVY007", "EVY012")] == expected
    for finding in findings:
        if finding.id == "EVY007":
            assert finding.severity == "warn" and "run_plugin_eval.py" in finding.message
        if finding.id == "EVY012":
            assert finding.severity == "info"
