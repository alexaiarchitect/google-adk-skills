"""Rules for sync round 13 (ADK 2.14.1, adk-python main 287c0b0e6, 2026-11-14).

2.14.1 ships only the Agent Engine tracing fix (`87e53990a`), so every
main-only gate moves from 2.14.1 to the 2.14.2 marker and a 2.14.1 runner behaves
like 2.14.0. New: EVS123 (an expected call without `args`, `6e448cf59`),
EVS124 (ADK's confirmation / credential calls in a trajectory, `825a3747e`),
AGT003 for `http_options.base_url`, AGT084 for Gemini 4 ids, and
`multi_run_case_summaries` in result files (`287c0b0e6`).

Round 15: 2.15.0 shipped every one of those gates, so the marker is "2.15.0",
an unprobed runner (the 2.15 target) takes the fixed branch, and any 2.14.x
patch (2.14.2 included; "2.14.9" below) is a release that still lacks them."""

import json
import textwrap
from pathlib import Path

import pytest
from adk_skills.eval_config import (
    PASS_K_SINCE,
    TOOL_PARAMETER_MATCH_SINCE,
    LoadedConfig,
    load_config,
    validate_config,
)
from adk_skills.evalset import (
    ADK_CLIENT_CALLS,
    TRAJECTORY_FIXES_SINCE,
    LoadedEvalSet,
    load_evalset,
    normalize_keys,
    validate_evalset,
)
from adk_skills.metrics import METRIC_CATALOG
from adk_skills.passk import aggregate
from adk_skills.results import parse_result, run_strip
from adk_skills.tools_ast import (
    THINKING_MODEL_PREFIXES,
    confirmation_gated_tools,
    extract_module,
    parallel_worker_findings,
    thought_grading_findings,
    tool_resolver,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
EVALSETS = FIXTURES / "evalsets"
NO_ARGS = EVALSETS / "no_args_key.evalset.json"
NO_ARGS_CLEAN = EVALSETS / "no_args_key_clean.evalset.json"
CONFIRMATION = EVALSETS / "confirmation_calls.evalset.json"
CONFIRMATION_AGENT = FIXTURES / "agents" / "confirmation_agent"
MULTI_RUN = (
    FIXTURES / "results" / "multi_run_summaries" / "app_multi_run_1790500000.evalset_result.json"
)
STILL_BROKEN = ["2.13.0", "2.14.0", "2.14.1", "2.14.9"]
NEWER = ["2.15.0", "main", "2.16.0.dev1", None]


def _ids(findings, fid):
    return [f for f in findings if f.id == fid]


def _sev(findings, fid):
    return [f.severity for f in findings if f.id == fid]


def _evalset(doc, name="x.evalset.json"):
    return LoadedEvalSet(name, normalize_keys(doc), doc, "evalset")


def _case(tools, eval_id="happy_case"):
    return {
        "eval_id": eval_id,
        "conversation": [
            {
                "invocation_id": "inv_1",
                "user_content": {"parts": [{"text": "hi"}], "role": "user"},
                "final_response": {"parts": [{"text": "done"}], "role": "model"},
                "intermediate_data": {"tool_uses": tools},
            }
        ],
    }


def _doc(*cases):
    return {"eval_set_id": "x", "eval_cases": list(cases)}


def _cfg(doc):
    return LoadedConfig("test_config.json", doc)


# -- the marker ---------------------------------------------------------------------


def test_every_former_main_only_gate_is_2_15_0():
    assert PASS_K_SINCE == TOOL_PARAMETER_MATCH_SINCE == TRAJECTORY_FIXES_SINCE == "2.15.0"
    assert METRIC_CATALOG["tool_parameter_match"].since == "2.15.0"
    assert "2.15.0 and later" in METRIC_CATALOG["tool_parameter_match"].when


def _matrix(version):
    """(id, severity) of every round-11/12 gated rule on its fixture."""
    out = []
    facts = extract_module(FIXTURES / "agents" / "parallel_workers_broken")
    out += [(f.id, f.severity) for f in parallel_worker_findings(facts, adk_version=version)]
    thinking = FIXTURES / "agents" / "thinking_judged"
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
    for name in ("per_invocation_rubrics.evalset.json",):
        report = validate_evalset(load_evalset(EVALSETS / name), adk_version=version)
        out += [(f.id, f.severity) for f in report.findings if f.id == "EVS121"]
    return sorted(out)


def test_round_11_and_12_fixtures_on_2_14_1_equal_2_14_0():
    assert _matrix("2.14.1") == _matrix("2.14.0") == _matrix("2.14.9")
    assert _matrix("2.15.0") == _matrix("main") == _matrix(None)
    assert _matrix("2.14.1") != _matrix("2.15.0")


@pytest.mark.parametrize("version", ["2.14.1", "2.14.9"])
def test_still_broken_messages_name_2_14_1(version):
    facts = extract_module(FIXTURES / "agents" / "parallel_workers_broken")
    [error] = parallel_worker_findings(facts, adk_version=version)
    assert "through ADK 2.14.1: 2.14.1 (like 2.14.0, 2.13.0 and 2.9.2)" in error.message
    assert "2.15.0 and later" in error.message and "upgrade to 2.15.0" in error.fix
    assert "--adk-version main" not in error.message
    assert "v2.14.1 (`ae1265b13`)" in error.source
    report = validate_evalset(
        load_evalset(EVALSETS / "per_invocation_rubrics.evalset.json"), adk_version=version
    )
    [warn] = _ids(report.findings, "EVS121")
    assert "through ADK 2.14.1" in warn.message and "fixed in 2.15.0" in warn.message
    report = validate_config(
        load_config(FIXTURES / "eval_configs/tool_parameter_match.json"), adk_version=version
    )
    [cfg] = _ids(report.findings, "CFG079")
    assert "released ADK through 2.14.1" in cfg.message
    assert "also reads 2.14.1" not in cfg.fix and "upgrade to 2.15.0" in cfg.fix


# -- EVS123 ---------------------------------------------------------------------------


@pytest.mark.parametrize("version", STILL_BROKEN)
def test_evs123_warns_through_2_14_1(version):
    findings = _ids(validate_evalset(load_evalset(NO_ARGS), adk_version=version).findings, "EVS123")
    assert [f.severity for f in findings] == ["warn", "warn"]
    first, second = findings
    assert first.locator == "eval_cases[0]" and second.locator == "eval_cases[1]"
    assert "conversation[0].tool_uses[0] get_balance" in first.message
    assert "(`args: null`)" in second.message and "(`args: null`)" not in first.message
    assert (
        "`tool_trajectory_avg_score` compares `args` with `==`: a call the agent records "
        "as `{}` scores 0.0 against `None` under EXACT, IN_ORDER and ANY_ORDER through "
        "2.14.1 (fixed in 2.15.0, `6e448cf59`"
    ) in first.message
    assert first.fix.startswith('write `"args": {}`')
    assert "6e448cf59" in first.source and "ae1265b13" in first.source


@pytest.mark.parametrize("version", NEWER)
def test_evs123_is_info_on_a_newer_runner(version):
    findings = _ids(validate_evalset(load_evalset(NO_ARGS), adk_version=version).findings, "EVS123")
    assert [f.severity for f in findings] == ["info", "info"]
    assert all(
        (version or "written for the 2.15 target") in f.message
        and "2.15.0 and later (`6e448cf59`) score a missing `args`" in f.message
        for f in findings
    )


@pytest.mark.parametrize("version", STILL_BROKEN + NEWER)
def test_evs123_clean_variant_is_silent(version):
    assert not _ids(
        validate_evalset(load_evalset(NO_ARGS_CLEAN), adk_version=version).findings, "EVS123"
    )


@pytest.mark.parametrize(
    "doc, mode",
    [
        ({"criteria": {"tool_trajectory_avg_score": 1.0}}, "compared"),
        (
            {
                "criteria": {
                    "tool_trajectory_avg_score": {"threshold": 1.0, "match_type": "IN_ORDER"}
                }
            },
            "compared",
        ),
        (
            {"criteria": {"tool_trajectory_avg_score": {"threshold": 1.0, "ignore_args": True}}},
            "ignore_args",
        ),
        (
            {"criteria": {"tool_trajectory_avg_score": {"threshold": 1.0, "ignoreArgs": True}}},
            "ignore_args",
        ),
        (
            {
                "criteria": {"tool_trajectory_avg_score": {"threshold": 0.2}},
                "custom_metrics": {"tool_trajectory_avg_score": {"code_config": {"name": "a.b.c"}}},
            },
            "custom",
        ),
        ({"criteria": {"response_match_score": 0.8}}, "absent"),
    ],
)
def test_trajectory_args_mode(doc, mode):
    assert _cfg(doc).trajectory_args_mode() == mode


@pytest.mark.parametrize(
    "mode, needle",
    [
        ("custom", "`custom_metrics` replaces `tool_trajectory_avg_score`"),
        ("ignore_args", "`ignore_args` is on"),
    ],
)
@pytest.mark.parametrize("version", [None, "2.14.1", "main"])
def test_evs123_downgrades_when_args_are_not_compared(mode, needle, version):
    findings = _ids(
        validate_evalset(load_evalset(NO_ARGS), adk_version=version, trajectory_args=mode).findings,
        "EVS123",
    )
    assert [f.severity for f in findings] == ["info", "info"]
    assert all(needle in f.message for f in findings)


def test_evs123_silent_without_a_trajectory_metric():
    report = validate_evalset(load_evalset(NO_ARGS), trajectory_args="absent")
    assert not _ids(report.findings, "EVS123")


def test_evs123_one_finding_per_case_and_camel_case():
    doc = _doc(_case([{"name": f"t{i}"} for i in range(6)]))
    [finding] = _ids(validate_evalset(_evalset(doc)).findings, "EVS123")
    assert finding.message.startswith("6 expected tool call(s) without `args`")
    assert "..." in finding.message
    camel = {
        "eval_set_id": "x",
        "evalCases": [],
        "eval_cases": [
            {
                "evalId": "happy_c",
                "conversation": [
                    {
                        "invocationId": "i",
                        "userContent": {"parts": [{"text": "q"}]},
                        "intermediateData": {"toolUses": [{"name": "get_balance"}]},
                    }
                ],
            }
        ],
    }
    assert _sev(validate_evalset(_evalset(camel), adk_version="2.14.1").findings, "EVS123") == [
        "warn"
    ]


def test_evs123_ignores_framework_calls():
    doc = _doc(
        _case([{"name": "transfer", "args": {"amount": 5}}, {"name": "adk_request_confirmation"}])
    )
    assert not _ids(validate_evalset(_evalset(doc)).findings, "EVS123")


# -- EVS124 ---------------------------------------------------------------------------


@pytest.mark.parametrize("version", STILL_BROKEN + NEWER)
@pytest.mark.parametrize("name", ["adk_request_confirmation", "adk_request_credential"])
def test_evs124_expected_framework_call_is_info_everywhere(version, name):
    doc = _doc(_case([{"name": "transfer", "args": {}}, {"name": name, "args": {}}]))
    [finding] = _ids(validate_evalset(_evalset(doc), adk_version=version).findings, "EVS124")
    assert finding.severity == "info"
    assert f"expected call to `{name}`, which ADK emits itself" in finding.message
    assert (
        "through 2.14.1 the framework call is part of the trajectory and listing it is "
        "what makes EXACT pass; 2.15.0 and later (`825a3747e`) drop it on both sides, "
        "so the entry is ignored, never unmatched"
    ) in finding.message


def test_adk_request_input_is_not_evs124():
    doc = _doc(_case([{"name": "adk_request_input", "args": {}}]))
    assert not _ids(validate_evalset(_evalset(doc)).findings, "EVS124")


def test_confirmation_gated_tools():
    facts = extract_module(CONFIRMATION_AGENT)
    assert confirmation_gated_tools(facts) == {"transfer"}
    assert confirmation_gated_tools(None) == set()


def test_confirmation_gated_tools_forms(tmp_path):
    (tmp_path / "__init__.py").write_text("from . import agent  # noqa: F401\n")
    (tmp_path / "agent.py").write_text(
        textwrap.dedent("""
        from google.adk.agents import Agent
        from google.adk import tools
        from google.adk.tools import FunctionTool

        def a(x: int) -> dict: return {}
        def b(x: int) -> dict: return {}
        def c(x: int) -> dict: return {}
        def d(x: int) -> dict: return {}

        def ask(x: int, tool_context=None) -> bool: return x > 5

        root_agent = Agent(name="r", model="gemini-flash-latest", instruction="x", tools=[
            FunctionTool(a, require_confirmation=True),
            tools.FunctionTool(func=b, require_confirmation=True),
            FunctionTool(c, require_confirmation=ask),
            FunctionTool(d, require_confirmation=False),
        ])
    """)
    )
    assert confirmation_gated_tools(extract_module(tmp_path)) == {"a", "b"}


def _confirmation(version=None, **kwargs):
    return _ids(
        validate_evalset(
            load_evalset(CONFIRMATION),
            adk_version=version,
            confirmation_tools={"transfer"},
            **kwargs,
        ).findings,
        "EVS124",
    )


@pytest.mark.parametrize("version", STILL_BROKEN)
def test_evs124_fixture_warns_through_2_14_1(version):
    listed, missing = _confirmation(version)
    assert (listed.severity, missing.severity) == ("info", "warn")
    assert listed.locator.startswith("eval_cases[0]")
    assert missing.locator == "eval_cases[1].conversation[0].intermediate_data.tool_uses"
    assert (
        "through 2.14.1 the recorded trajectory contains `adk_request_confirmation` "
        "right after the gated call, so an expectation without it scores 0.0 under EXACT "
        "and `tool_call_count_v1` counts it; 2.15.0 and later ignore the call"
    ) in missing.message
    assert "IN_ORDER or ANY_ORDER" in missing.fix
    assert "825a3747e" in missing.source


@pytest.mark.parametrize("version", NEWER)
def test_evs124_fixture_is_info_on_a_newer_runner(version):
    assert [f.severity for f in _confirmation(version)] == ["info", "info"]


@pytest.mark.parametrize(
    "args, match_type, expected",
    [
        ("compared", None, "warn"),
        ("compared", "EXACT", "warn"),
        ("ignore_args", "EXACT", "warn"),
        ("compared", "IN_ORDER", "info"),
        ("compared", "ANY_ORDER", "info"),
        ("compared", "1", "info"),
        ("custom", None, "info"),
        ("absent", None, "info"),
    ],
)
def test_evs124_follows_the_match_type(args, match_type, expected):
    _, missing = _confirmation("2.14.1", trajectory_args=args, trajectory_match_type=match_type)
    assert missing.severity == expected


def test_evs124_mirror_needs_an_agent():
    findings = _ids(validate_evalset(load_evalset(CONFIRMATION)).findings, "EVS124")
    assert [f.severity for f in findings] == ["info"]


def test_framework_calls_are_not_unknown_tools():
    resolver = tool_resolver(extract_module(CONFIRMATION_AGENT))
    report = validate_evalset(load_evalset(CONFIRMATION), tool_resolver=resolver)
    assert not _ids(report.findings, "EVS036")
    assert set(ADK_CLIENT_CALLS) >= {"adk_request_confirmation", "adk_request_credential"}
    doc = _doc(_case([{"name": "tansfer", "args": {}}]))
    assert _sev(validate_evalset(_evalset(doc), tool_resolver=resolver).findings, "EVS036") == [
        "error"
    ]


# -- AGT084 and AGT003 -----------------------------------------------------------------


def _agent(tmp_path, body):
    (tmp_path / "__init__.py").write_text("from . import agent  # noqa: F401\n")
    (tmp_path / "agent.py").write_text(textwrap.dedent(body))
    return extract_module(tmp_path)


@pytest.mark.parametrize("model", ["gemini-4-carbon", "gemini-4-argon"])
def test_agt084_covers_gemini_4(tmp_path, model):
    assert "gemini-4" in THINKING_MODEL_PREFIXES
    facts = _agent(
        tmp_path,
        f"""
        from google.adk.agents import LlmAgent
        from google.genai import types
        root_agent = LlmAgent(name="a", model="{model}", instruction="Answer.",
            generate_content_config=types.GenerateContentConfig(max_output_tokens=256))
    """,
    )
    [finding] = _ids(facts.findings, "AGT084")
    assert finding.severity == "info" and model in finding.message


BASE_URL_MESSAGE = (
    "Base URL is a transport setting and must be set on the model or its "
    "client, not via LlmAgent.generate_content_config.http_options.base_url."
)


@pytest.mark.parametrize(
    "config",
    [
        "types.GenerateContentConfig(http_options=types.HttpOptions(base_url='https://proxy'))",
        "types.GenerateContentConfig(http_options={'base_url': 'https://proxy'})",
        "types.GenerateContentConfig(http_options=types.HttpOptions(baseUrl=os.environ['URL']))",
        "{'http_options': {'base_url': 'https://proxy'}}",
        "CONFIG",
    ],
)
def test_agt003_base_url(tmp_path, config):
    facts = _agent(
        tmp_path,
        f"""
        import os
        from google.adk.agents import LlmAgent
        from google.genai import types
        CONFIG = types.GenerateContentConfig(
            http_options=types.HttpOptions(base_url="https://proxy"))
        root_agent = LlmAgent(name="a", model="gemini-flash-latest", instruction="Answer.",
            generate_content_config={config})
    """,
    )
    [finding] = _ids(facts.findings, "AGT003")
    assert finding.severity == "error"
    assert "http_options.base_url" in finding.message and BASE_URL_MESSAGE in finding.message
    assert "2.9.2 through 2.14.1" in finding.message
    assert "on the model or its client" in finding.fix


@pytest.mark.parametrize(
    "config",
    [
        "types.GenerateContentConfig(http_options=types.HttpOptions(timeout=30))",
        "types.GenerateContentConfig(http_options=types.HttpOptions(base_url=None))",
        "types.GenerateContentConfig(http_options=types.HttpOptions(base_url=''))",
        "types.GenerateContentConfig(temperature=0.2)",
    ],
)
def test_agt003_base_url_silent(tmp_path, config):
    facts = _agent(
        tmp_path,
        f"""
        from google.adk.agents import LlmAgent
        from google.genai import types
        root_agent = LlmAgent(name="a", model="gemini-flash-latest", instruction="Answer.",
            generate_content_config={config})
    """,
    )
    assert not _ids(facts.findings, "AGT003")


def test_agt003_lists_both(tmp_path):
    facts = _agent(
        tmp_path,
        """
        from google.adk.agents import LlmAgent
        from google.genai import types
        root_agent = LlmAgent(name="a", model="gemini-flash-latest", instruction="Answer.",
            generate_content_config=types.GenerateContentConfig(
                system_instruction="x", http_options=types.HttpOptions(base_url="https://p")))
    """,
    )
    [finding] = _ids(facts.findings, "AGT003")
    assert "http_options.base_url, system_instruction" in finding.message


# -- multi_run_case_summaries ------------------------------------------------------------


def test_multi_run_summaries_are_read():
    run = parse_result(MULTI_RUN)
    assert [s.eval_id for s in run.multi_run_summaries] == [
        "edge_receipt_missing",
        "happy_travel_within_policy",
    ]
    edge = run.multi_run_summary("edge_receipt_missing")
    assert edge.status == "FAILED" and edge.num_runs == 4
    assert (
        edge.passed_runs,
        edge.failed_runs,
        edge.crashed_runs,
        edge.not_evaluated_runs,
        edge.decided_runs,
    ) == (1, 1, 1, 1, 2)
    assert edge.pass_rate == 0.5 and edge.max_crashed_runs == 0
    [rule] = edge.cross_run_results
    assert (rule.name, rule.value, rule.threshold, rule.status) == ("pass_rate", 0.5, 0.7, "FAILED")
    assert rule.note == "1 of 2 decided runs passed"
    assert edge.metric_methods["tool_trajectory_avg_score"].name == "mean_of_runs"
    assert edge.metrics[0].name == "tool_trajectory_avg_score"
    groups = run.case_groups()
    assert run_strip(groups["edge_receipt_missing"]) == "PCF-"
    assert run_strip(groups["happy_travel_within_policy"]) == "PFPP"
    summary = run.summary()["multi_run_case_summaries"]
    assert summary[1]["runs"] == "PFPP" and summary[1]["pass_rate"] == 0.75


@pytest.mark.parametrize("value", ["absent", None])
def test_null_or_absent_summaries_change_nothing(tmp_path, value):
    raw = json.loads(MULTI_RUN.read_text())
    if value == "absent":
        del raw["multi_run_case_summaries"]
    else:
        raw["multi_run_case_summaries"] = None
    path = tmp_path / "app_multi_run_1790500001.evalset_result.json"
    path.write_text(json.dumps(raw))
    run = parse_result(path)
    assert run.multi_run_summaries is None
    assert "multi_run_case_summaries" not in run.summary()
    report = aggregate([run])
    assert not any(c.from_adk_summary for c in report.cases)
    assert report.runs_per_case is None


def test_camel_case_summaries(tmp_path):
    path = tmp_path / "app_x_1790500002.evalset_result.json"
    path.write_text(
        json.dumps(
            {
                "evalSetId": "x",
                "evalCaseResults": [],
                "multiRunCaseSummaries": [
                    {
                        "evalId": "c",
                        "finalEvalStatus": 1,
                        "numRuns": 3,
                        "passedRuns": 3,
                        "failedRuns": 0,
                        "passRate": 1.0,
                        "crossRunResults": [
                            {"name": "pass_hat_k", "value": 1.0, "threshold": None, "status": 4}
                        ],
                    }
                ],
            }
        )
    )
    [summary] = parse_result(path).multi_run_summaries
    assert summary.status == "PASSED" and summary.pass_rate == 1.0
    assert summary.cross_run_results[0].status == "INFORMATIONAL"
    assert summary.cross_run_results[0].threshold is None


def test_pass_k_prefers_adks_summary():
    report = aggregate([parse_result(MULTI_RUN)])
    cases = {c.eval_id: c for c in report.cases}
    happy, edge = cases["happy_travel_within_policy"], cases["edge_receipt_missing"]
    assert happy.from_adk_summary and (happy.runs, happy.passes) == (4, 3)
    assert happy.pass_at[1] == pytest.approx(0.75)
    assert (edge.runs, edge.passes, edge.crashed_runs, edge.not_evaluated) == (2, 1, 1, 1)
    assert report.runs_per_case == 4
    assert "missing" not in (report.warning or "")
    data = report.to_dict()
    assert data["runs_per_case"] == 4
    assert data["cases"][0]["source"] == "adk_multi_run_summary"
    assert "ADK multi-run summary" in report.to_md()


def test_hallucinations_not_evaluated_case(tmp_path):
    path = tmp_path / "app_grounding_1790500003.evalset_result.json"
    path.write_text(
        json.dumps(
            {
                "eval_set_id": "grounding",
                "eval_case_results": [
                    {
                        "eval_set_id": "grounding",
                        "eval_id": "happy_policy_answer",
                        "final_eval_status": 3,
                        "overall_eval_metric_results": [
                            {
                                "metric_name": "hallucinations_v1",
                                "threshold": 0.8,
                                "score": None,
                                "eval_status": 3,
                            }
                        ],
                        "eval_metric_result_per_invocation": [],
                    }
                ],
                "multi_run_case_summaries": None,
            }
        )
    )
    run = parse_result(path)
    [case] = run.cases
    assert case.status == "NOT_EVALUATED" and case.not_evaluated
    assert [m.name for m in case.unevaluated_metrics()] == ["hallucinations_v1"]
    assert run.not_evaluated == 1 and run.failed == 0
