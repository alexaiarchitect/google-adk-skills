"""Round 14 (2026-11-17): the mean of each cross-run criterion over an eval set
(`adk eval` 2.15.0 and later print it, `b64b540c1`, and never persist it),
`cost_tier` for a `semantic` argument matcher, and the cache-floor wording."""

from __future__ import annotations

import json
import textwrap
from pathlib import Path

import pytest
from adk_skills import metrics as m
from adk_skills.eval_config import load_config
from adk_skills.passk import aggregate
from adk_skills.results import (
    CROSS_RUN_MEANS_READING,
    CrossRunCriterionSummary,
    MethodResult,
    find_result_files,
    format_cross_run_criterion,
    group_runs,
    parse_result,
    summarize_cross_run_criteria,
)
from adk_skills.tools_ast import (
    CACHE_FLOOR_TOKENS,
    extract_module,
    is_thinking_model_id,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
SUMMARIES = FIXTURES / "results" / "multi_run_summaries"
MEANS = SUMMARIES / "app_multi_run_means_1790600000.evalset_result.json"
FOUR_RUN = SUMMARIES / "app_multi_run_1790500000.evalset_result.json"
TOOLS_AST = Path(__file__).resolve().parents[2] / "lib" / "adk_skills" / "tools_ast.py"


def _case(*results):
    """A case's `cross_run_results`, as (name, value) pairs."""
    return {"cross_run_results": [{"name": n, "value": v} for n, v in results]}


def _lines(cases):
    return [s.line for s in summarize_cross_run_criteria(cases)]


# -- cross-run means: ADK's exact lines ----------------------------------------------------


def test_mean_over_every_case():
    assert _lines(
        [_case(("pass_rate", 0.5), ("pass^2", 0.0)), _case(("pass_rate", 1.0), ("pass^2", 1.0))]
    ) == ["pass_rate: 0.75 (mean over 2 cases)", "pass^2: 0.50 (mean over 2 cases)"]


def test_a_none_value_is_left_out_and_said_so():
    assert _lines([_case(("pass^2", 1.0)), _case(("pass^2", None))]) == [
        "pass^2: 1.00 (mean over 1 of 2 cases)"
    ]


def test_a_case_without_cross_run_results_counts_in_the_total():
    assert _lines([_case(("pass_rate", 1.0)), {"cross_run_results": []}]) == [
        "pass_rate: 1.00 (mean over 1 of 2 cases)"
    ]
    assert _lines([_case(("pass_rate", 1.0)), {}]) == ["pass_rate: 1.00 (mean over 1 of 2 cases)"]


def test_single_case_is_singular():
    assert _lines([_case(("pass_rate", 2 / 3))]) == ["pass_rate: 0.67 (mean over 1 case)"]


def test_no_case_had_a_value():
    assert _lines([_case(("pass_rate", None)), _case(("pass_rate", None))]) == [
        "pass_rate: n/a (no case had a value)"
    ]


def test_nothing_when_no_case_has_cross_run_results():
    assert summarize_cross_run_criteria([{}, {"cross_run_results": []}]) == []
    assert summarize_cross_run_criteria([]) == []


def test_eleven_of_twelve():
    cases = [_case(("pass^3", 0.41))] * 11 + [_case(("pass^3", None))]
    assert _lines(cases) == ["pass^3: 0.41 (mean over 11 of 12 cases)"]


def test_config_order_is_kept():
    cases = [_case(("pass^3", 0.2), ("pass_rate", 0.9), ("pass@3", 1.0))] * 2
    assert [s.name for s in summarize_cross_run_criteria(cases)] == [
        "pass^3",
        "pass_rate",
        "pass@3",
    ]


def test_method_results_and_dataclass():
    cases = [
        [MethodResult("pass_rate", 0.5, 0.7, "FAILED")],
        [MethodResult("pass_rate", 1.0, 0.7, "PASSED")],
    ]
    [summary] = summarize_cross_run_criteria(cases)
    assert summary == CrossRunCriterionSummary("pass_rate", 0.75, 2, 2)
    assert format_cross_run_criterion(summary) == "pass_rate: 0.75 (mean over 2 cases)"
    assert summary.to_dict() == {
        "name": "pass_rate",
        "mean": 0.75,
        "num_cases_with_value": 2,
        "num_cases": 2,
        "line": "pass_rate: 0.75 (mean over 2 cases)",
    }


def test_reading_sentence():
    assert CROSS_RUN_MEANS_READING == (
        "Reading the pair: with the same mean pass rate, a lower mean pass^k means the failures "
        "are concentrated in a few cases rather than spread across all of them."
    )


# -- the fixture -----------------------------------------------------------------------------


def test_means_fixture_from_adks_summaries():
    run = parse_result(MEANS)
    assert [s.eval_id for s in run.multi_run_summaries] == [
        "edge_receipt_missing",
        "happy_policy_lookup_once",
        "happy_travel_within_policy",
    ]
    assert run.multi_run_summary("happy_policy_lookup_once").cross_run_results == []
    assert _lines(run.multi_run_summaries) == [
        "pass_rate: 0.83 (mean over 2 of 3 cases)",
        "pass^2: 0.33 (mean over 1 of 3 cases)",
    ]
    means = run.summary()["cross_run_means"]
    assert [x["line"] for x in means] == _lines(run.multi_run_summaries)


def test_four_run_fixture_mean():
    assert _lines(parse_result(FOUR_RUN).multi_run_summaries) == [
        "pass_rate: 0.62 (mean over 2 cases)"
    ]


def test_summary_without_multi_run_summaries_has_no_means(tmp_path):
    raw = json.loads(MEANS.read_text())
    raw["multi_run_case_summaries"] = None
    path = tmp_path / "app_multi_run_means_1790600001.evalset_result.json"
    path.write_text(json.dumps(raw))
    assert "cross_run_means" not in parse_result(path).summary()


# -- pass_at_k: the plugin's own means --------------------------------------------------------


def test_plugin_means_from_its_own_counts():
    runs = group_runs(find_result_files(FIXTURES / "eval_history"), eval_set_id="reliability")
    report = aggregate(runs, ks=(1, 3, 5))
    assert report.cross_run_means_source == "plugin"
    assert [s.line for s in report.cross_run_means()] == [
        "pass_rate: 0.70 (mean over 2 cases)",
        "pass@3: 0.95 (mean over 2 cases)",
        "pass@5: 1.00 (mean over 2 cases)",
        "pass^3: 0.50 (mean over 2 cases)",
        "pass^5: 0.50 (mean over 2 cases)",
    ]
    assert report.cross_run_means_label() == (
        "computed by this plugin from 5 result files; ADK 2.15.0 and later print the same line"
    )
    payload = report.to_dict()["cross_run_means"]
    assert payload["source"] == "plugin"
    assert payload["criteria"][0]["line"] == "pass_rate: 0.70 (mean over 2 cases)"
    md = report.to_md()
    assert "- pass^5: 0.50 (mean over 2 cases)" in md
    assert md.count(CROSS_RUN_MEANS_READING) == 1


def test_plugin_values_follow_adks_none_rule():
    runs = group_runs(find_result_files(FIXTURES / "eval_history"), eval_set_id="reliability")
    report = aggregate(runs, ks=(1, 6))
    assert [s.line for s in report.cross_run_means()] == [
        "pass_rate: 0.70 (mean over 2 cases)",
        "pass@6: n/a (no case had a value)",
        "pass^6: n/a (no case had a value)",
    ]


def test_one_file_with_adks_results_uses_them():
    report = aggregate([parse_result(MEANS)], ks=(1, 2))
    assert report.cross_run_means_source == "adk"
    assert [s.line for s in report.cross_run_means()] == [
        "pass_rate: 0.83 (mean over 2 of 3 cases)",
        "pass^2: 0.33 (mean over 1 of 3 cases)",
    ]
    assert "do not persist them" in report.cross_run_means_label()
    # The plugin's own values would count the run-once case too.
    by_id = {c.eval_id: c for c in report.cases}
    assert by_id["edge_receipt_missing"].decided == 1
    assert by_id["edge_receipt_missing"].cross_run_values([2])[1] == {
        "name": "pass@2",
        "value": None,
    }


# -- cost_tier: a semantic matcher calls a model ----------------------------------------------


@pytest.mark.parametrize(
    "criterion, path",
    [
        ({"threshold": 0.8, "match_type": "semantic"}, "tool_parameter_match.match_type"),
        (
            {"args_matcher": {"default_matcher": {"type": "semantic"}}},
            "tool_parameter_match.args_matcher.default_matcher",
        ),
        (
            {
                "args_matcher": {
                    "per_arg_matchers": {
                        "x": {"type": "exact"},
                        "reason": {"type": "semantic", "model": "m"},
                    }
                }
            },
            "tool_parameter_match.args_matcher.per_arg_matchers.reason",
        ),
        (
            {"argsMatcher": {"perArgMatchers": {"reason": {"type": "SEMANTIC"}}}},
            "tool_parameter_match.args_matcher.per_arg_matchers.reason",
        ),
    ],
)
def test_semantic_matcher_is_judge(criterion, path):
    criteria = {"tool_trajectory_avg_score": 1.0, "tool_parameter_match": criterion}
    assert m.semantic_matcher_paths(criteria) == [path]
    assert m.cost_tier(criteria) == "judge"
    assert m.cost_tier(list(criteria), criteria) == "judge"
    # Names alone cannot see the matcher: the old call is unchanged.
    assert m.cost_tier(list(criteria)) == "free"
    reason = m.cost_tier_reason(criteria)
    assert reason.startswith("judge: `tool_parameter_match` uses a `semantic` matcher")
    assert f"`{path}`" in reason


@pytest.mark.parametrize(
    "criterion",
    [
        {"threshold": 0.8},
        {
            "match_type": "ANY_ORDER",
            "args_matcher": {
                "default_matcher": {"type": "casefold"},
                "per_arg_matchers": {"amount": {"type": "numeric", "tolerance": 0.01}},
            },
        },
        {"args_matcher": None},
        0.8,
    ],
)
def test_deterministic_matchers_stay_free(criterion):
    criteria = {"tool_parameter_match": criterion}
    assert m.semantic_matcher_paths(criteria) == []
    assert m.cost_tier(criteria) == "free"
    assert m.cost_tier_reason(criteria) == (
        "free: every configured metric is deterministic (no model calls)"
    )


def test_semantic_only_on_tool_parameter_match():
    assert m.cost_tier({"tool_trajectory_avg_score": {"match_type": "semantic"}}) == "free"


def test_tiers_order_free_judge_vertex():
    semantic = {"args_matcher": {"default_matcher": {"type": "semantic"}}}
    assert m.cost_tier({"tool_parameter_match": semantic, "safety_v1": 0.8}) == "vertex"
    assert m.cost_tier_reason({"safety_v1": 0.8}).startswith("vertex: `safety_v1`")
    both = {"tool_parameter_match": semantic, "hallucinations_v1": 0.8}
    assert m.cost_tier(both) == "judge"
    reason = m.cost_tier_reason(both)
    assert "`hallucinations_v1` calls a judge model" in reason
    assert "`semantic` matcher" in reason


def test_loaded_config_cost(tmp_path):
    loaded = load_config(FIXTURES / "eval_configs" / "tool_parameter_match_semantic.json")
    assert loaded.cost() == loaded.cost_tier() == "judge"
    assert "per_arg_matchers.justification" in loaded.cost_tier_reason()
    plain = load_config(FIXTURES / "eval_configs" / "tool_parameter_match.json")
    assert plain.cost() == "free"


# -- cache floors and thinking ids ------------------------------------------------------------

LATER = "4,096 (Gemini 3 and later; ADK lists no separate Gemini 4 floor)"


def test_cache_floor_values_unchanged():
    assert CACHE_FLOOR_TOKENS == {"Gemini 2.5": 2048, "Gemini 3": 4096}


def test_cache_floor_comment_and_thinking_examples():
    source = TOOLS_AST.read_text()
    assert "4,096 on Gemini 3 and later" in source
    assert "ADK lists no separate Gemini 4" in source
    assert "`gemini-4-hydrogen`" in source
    assert "4,096-token (Gemini 3)" not in source
    assert is_thinking_model_id("gemini-4-hydrogen")


def test_agt061_fix_names_gemini_3_and_later(tmp_path):
    agent = tmp_path / "agent_pkg"
    agent.mkdir()
    (agent / "__init__.py").write_text("from . import agent  # noqa: F401\n")
    large = "Step: always check the policy before acting on a claim. " * 160
    (agent / "agent.py").write_text(
        textwrap.dedent(f'''
        from google.adk.agents import Agent
        from google.adk.apps import App
        PROCEDURE = """{large}"""
        root_agent = Agent(name="a", model="gemini-flash-latest", instruction=PROCEDURE)
        app = App(name="agent_pkg", root_agent=root_agent)
    ''')
    )
    finding = next(f for f in extract_module(agent).findings if f.id == "AGT061")
    assert (
        "needs a prefix of 2,048 tokens (Gemini 2.5) or "
        + LATER
        + ", so a single-turn agent gains nothing"
    ) in finding.fix


def test_agt067_names_gemini_3_and_later():
    finding = next(
        f
        for f in extract_module(FIXTURES / "agents" / "cached_agent_broken").findings
        if f.id == "AGT067"
    )
    assert "the model floor is 2,048 (Gemini 2.5) or " + LATER in finding.message


def test_reading_sentence_needs_a_pass_k_mean():
    from adk_skills.results import cross_run_means_reading

    rate = CrossRunCriterionSummary(
        name="pass_rate", mean=0.62, num_cases_with_value=2, num_cases=2
    )
    hat = CrossRunCriterionSummary(name="pass^2", mean=0.33, num_cases_with_value=1, num_cases=3)
    at = CrossRunCriterionSummary(name="pass@3", mean=0.95, num_cases_with_value=2, num_cases=2)
    assert cross_run_means_reading([rate]) is None
    assert cross_run_means_reading([]) is None
    assert cross_run_means_reading([rate, hat]) == CROSS_RUN_MEANS_READING
    assert cross_run_means_reading([at]) == CROSS_RUN_MEANS_READING
