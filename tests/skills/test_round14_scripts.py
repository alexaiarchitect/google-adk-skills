"""Scripts for sync round 14 (adk-python main 13b6ae89c, 2026-11-17): the mean of
each cross-run criterion over the eval set in summarize_results.py and
pass_at_k.py (`b64b540c1`), `cost_tier` for a `semantic` argument matcher in
validate_config.py, and run_evals.py's note and --help."""

import json

import pytest

VALIDATE_CONFIG = "skills/eval-criteria/scripts/validate_config.py"
SUMMARIZE = "skills/eval-analyze/scripts/summarize_results.py"
PASS_AT_K = "skills/eval-analyze/scripts/pass_at_k.py"
RUN = "skills/eval-run/scripts/run_evals.py"
READING = (
    "Reading the pair: with the same mean pass rate, a lower mean pass^k means the failures "
    "are concentrated in a few cases rather than spread across all of them."
)


def _means(fixtures):
    return (
        fixtures
        / "results"
        / "multi_run_summaries"
        / "app_multi_run_means_1790600000.evalset_result.json"
    )


def _four_run(fixtures):
    return (
        fixtures
        / "results"
        / "multi_run_summaries"
        / "app_multi_run_1790500000.evalset_result.json"
    )


# -- summarize_results.py ---------------------------------------------------------------------


def test_summarize_prints_adks_means_under_the_counts(run_script, fixtures):
    result = run_script(SUMMARIZE, _means(fixtures))
    text = result.stdout
    section = text.index("## Across runs (ADK's multi-run summary)")
    counts = text.index("`multi_run_means` across runs: 2 passed, 1 failed of 3 case(s)")
    first = text.index("- pass_rate: 0.83 (mean over 2 of 3 cases)\n")
    second = text.index("- pass^2: 0.33 (mean over 1 of 3 cases)\n")
    table = text.index("| case | status | runs |")
    assert section < counts < first < second < table
    assert "report-only, the exit code does not change" in text
    assert "do not persist them" in text
    assert text.count(READING) == 1
    assert result.returncode == 1  # edge_receipt_missing FAILED in ADK's verdict


def test_summarize_four_run_fixture_mean(run_script, fixtures):
    text = run_script(SUMMARIZE, _four_run(fixtures)).stdout
    assert "- pass_rate: 0.62 (mean over 2 cases)\n" in text


def test_summarize_means_do_not_change_the_exit_code(run_script, fixtures, tmp_path):
    raw = json.loads(_means(fixtures).read_text())
    for summary in raw["multi_run_case_summaries"]:
        summary.pop("cross_run_results", None)
    path = tmp_path / "app_multi_run_means_1790600002.evalset_result.json"
    path.write_text(json.dumps(raw))
    without = run_script(SUMMARIZE, path)
    assert "mean over" not in without.stdout and READING not in without.stdout
    assert without.returncode == run_script(SUMMARIZE, _means(fixtures)).returncode


def test_summarize_no_value_line(run_script, fixtures, tmp_path):
    raw = json.loads(_means(fixtures).read_text())
    for summary in raw["multi_run_case_summaries"]:
        for rule in summary.get("cross_run_results", []):
            rule["value"] = None
    path = tmp_path / "app_multi_run_means_1790600003.evalset_result.json"
    path.write_text(json.dumps(raw))
    text = run_script(SUMMARIZE, path).stdout
    assert "- pass_rate: n/a (no case had a value)\n" in text
    assert "- pass^2: n/a (no case had a value)\n" in text


def test_summarize_json_carries_the_means(run_script, fixtures):
    [run] = run_script(SUMMARIZE, _means(fixtures), "--json").json()
    assert [m["line"] for m in run["run"]["cross_run_means"]] == [
        "pass_rate: 0.83 (mean over 2 of 3 cases)",
        "pass^2: 0.33 (mean over 1 of 3 cases)",
    ]
    assert run["run"]["cross_run_means"][1] == {
        "name": "pass^2",
        "mean": pytest.approx(1 / 3),
        "num_cases_with_value": 1,
        "num_cases": 3,
        "line": "pass^2: 0.33 (mean over 1 of 3 cases)",
    }


def test_summarize_without_summaries_has_no_means(run_script, fixtures, tmp_path):
    raw = json.loads(_means(fixtures).read_text())
    raw["multi_run_case_summaries"] = None
    path = tmp_path / "app_multi_run_means_1790600004.evalset_result.json"
    path.write_text(json.dumps(raw))
    result = run_script(SUMMARIZE, path)
    assert "Across runs" not in result.stdout and "mean over" not in result.stdout
    [run] = run_script(SUMMARIZE, path, "--json").json()
    assert "cross_run_means" not in run["run"]


# -- pass_at_k.py -------------------------------------------------------------------------------


def test_pass_at_k_computes_the_means_itself(run_script, fixtures):
    result = run_script(PASS_AT_K, fixtures / "eval_history", "--evalset", "reliability")
    text = result.stdout
    assert (
        "Mean over the eval set's 2 case(s), per criterion (computed by this plugin from "
        "5 result files; ADK 2.15.0 and later print the same line; report-only, the exit code does "
        "not change):"
    ) in text
    for line in (
        "- pass_rate: 0.70 (mean over 2 cases)",
        "- pass@3: 0.95 (mean over 2 cases)",
        "- pass@5: 1.00 (mean over 2 cases)",
        "- pass^3: 0.50 (mean over 2 cases)",
        "- pass^5: 0.50 (mean over 2 cases)",
    ):
        assert line + "\n" in text
    assert text.count(READING) == 1
    assert result.returncode == 1  # unchanged: a case is unreliable


def test_pass_at_k_json_means_at_the_k_asked(run_script, fixtures):
    payload = run_script(
        PASS_AT_K, fixtures / "eval_history", "--evalset", "reliability", "--k", "1,2", "--json"
    ).json()
    means = payload["cross_run_means"]
    assert means["source"] == "plugin"
    assert means["label"] == (
        "computed by this plugin from 5 result files; ADK 2.15.0 and later print the same line"
    )
    assert [m["line"] for m in means["criteria"]] == [
        "pass_rate: 0.70 (mean over 2 cases)",
        "pass@2: 0.85 (mean over 2 cases)",
        "pass^2: 0.55 (mean over 2 cases)",
    ]


def test_pass_at_k_uses_adks_results_from_one_file(run_script, fixtures):
    result = run_script(
        PASS_AT_K, _means(fixtures).parent, "--evalset", "multi_run_means", "--k", "1,2"
    )
    assert "from ADK's per-case `cross_run_results`" in result.stdout
    assert "- pass_rate: 0.83 (mean over 2 of 3 cases)\n" in result.stdout
    assert "- pass^2: 0.33 (mean over 1 of 3 cases)\n" in result.stdout


def test_pass_at_k_needs_evalset_with_two_sets(run_script, fixtures):
    result = run_script(PASS_AT_K, _means(fixtures).parent)
    assert result.returncode == 2 and "multi_run, multi_run_means" in result.stderr


# -- validate_config.py: cost_tier ----------------------------------------------------------------


def test_validate_config_semantic_matcher_is_judge(run_script, fixtures):
    payload = run_script(
        VALIDATE_CONFIG,
        fixtures / "eval_configs/tool_parameter_match_semantic.json",
        "--json",
        "--no-probe",
        "--adk-version",
        "main",
    ).json()
    assert payload["discovered"]["cost_tier"] == "judge"
    assert payload["discovered"]["cost_tier_reason"] == (
        "judge: `tool_parameter_match` uses a `semantic` matcher "
        "(`tool_parameter_match.args_matcher.per_arg_matchers.justification`), which asks a "
        "model whether two argument values mean the same thing (equal values score 1.0 "
        "without a call)"
    )


def test_validate_config_deterministic_matchers_stay_free(run_script, fixtures):
    payload = run_script(
        VALIDATE_CONFIG,
        fixtures / "eval_configs/tool_parameter_match.json",
        "--json",
        "--no-probe",
        "--adk-version",
        "main",
    ).json()
    assert payload["discovered"]["cost_tier"] == "free"
    assert payload["discovered"]["cost_tier_reason"].startswith("free:")
    # CFG079's text is unchanged.
    messages = [f["message"] for f in payload["findings"] if f["id"] == "CFG079"]
    assert (
        "`tool_parameter_match` with match_type unset (IN_ORDER) pairs calls by name "
        "alone, so a retried call is scored on its first attempt; use ANY_ORDER when "
        "retries are legitimate"
    ) in messages


@pytest.mark.parametrize("matcher_at", ["default", "per_arg", "match_type"])
def test_validate_config_semantic_variants(run_script, tmp_path, matcher_at):
    criterion = {"threshold": 0.8}
    if matcher_at == "default":
        criterion["args_matcher"] = {"default_matcher": {"type": "semantic"}}
    elif matcher_at == "per_arg":
        criterion["args_matcher"] = {"per_arg_matchers": {"note": {"type": "semantic"}}}
    else:
        criterion["match_type"] = "semantic"
    path = tmp_path / "test_config.json"
    path.write_text(json.dumps({"criteria": {"tool_parameter_match": criterion}}))
    payload = run_script(
        VALIDATE_CONFIG, path, "--json", "--no-probe", "--adk-version", "main"
    ).json()
    assert payload["discovered"]["cost_tier"] == "judge"


# -- run_evals.py -------------------------------------------------------------------------------

SENTENCE = (
    "From 2.15.0 (`b64b540c1`) `adk eval` also prints each cross-run "
    "criterion's mean over the eval set (report-only) when cross_run_criteria is "
    "configured"
)


def test_dry_run_note_mentions_the_means(run_script, agent_dir):
    result = run_script(RUN, agent_dir("recipes_good"), "--dry-run", "--num-runs", "3")
    assert result.returncode == 0, result.stderr
    assert SENTENCE in " ".join(result.stderr.split())


def test_help_mentions_the_means(run_script):
    text = " ".join(run_script(RUN, "--help").stdout.split())
    assert (
        "From 2.15.0 adk eval also prints each cross-run criterion's mean over "
        "the eval set (report-only) when cross_run_criteria is configured"
    ) in text


def test_check_env_cost_tier_sees_the_semantic_matcher(run_script, agent_dir, fixtures):
    payload = run_script(
        "skills/adk/scripts/check_env.py",
        agent_dir("recipes_good"),
        "--config",
        fixtures / "eval_configs/tool_parameter_match_semantic.json",
        "--json",
        "--no-probe",
    ).json()
    assert payload["cost_tier"] == "judge"
