"""Scripts for sync round 13 (ADK 2.14.1, adk-python main 287c0b0e6, 2026-11-14):
EVS123 / EVS124 in validate_evalset.py and discover.py across runner versions,
the version marker (2.14.2 then, 2.15.0 since round 15) in lint_agent.py /
validate_config.py, AGT003 and AGT084 in
lint_agent.py, summarize_results.py and pass_at_k.py on a result file that
carries `multi_run_case_summaries`, and run_evals.py's dry-run note."""

import json
import shutil

import pytest

VALIDATE_EVALSET = "skills/eval-review/scripts/validate_evalset.py"
VALIDATE_CONFIG = "skills/eval-criteria/scripts/validate_config.py"
LINT = "skills/agent-review/scripts/lint_agent.py"
DISCOVER = "skills/adk/scripts/discover.py"
SUMMARIZE = "skills/eval-analyze/scripts/summarize_results.py"
PASS_AT_K = "skills/eval-analyze/scripts/pass_at_k.py"
RUN = "skills/eval-run/scripts/run_evals.py"
KEYS = {"id", "severity", "area", "message", "path", "fix", "source"}
# Round 15: unprobed is the 2.15 target (fixed); any 2.14.x patch ("2.14.9") is not.
MATRIX = [
    (None, "info"),
    ("2.13.0", "warn"),
    ("2.14.0", "warn"),
    ("2.14.1", "warn"),
    ("2.14.9", "warn"),
    ("2.15.0", "info"),
    ("main", "info"),
]


def _findings(result, fid):
    return [f for f in json.loads(result.stdout)["findings"] if f["id"] == fid]


def _version(version):
    return ["--adk-version", version] if version else []


def _multi_run(fixtures):
    return (
        fixtures
        / "results"
        / "multi_run_summaries"
        / "app_multi_run_1790500000.evalset_result.json"
    )


# -- validate_evalset.py: EVS123 ---------------------------------------------------------


@pytest.mark.parametrize("version, severity", MATRIX)
def test_evs123_matrix(run_script, fixtures, version, severity):
    result = run_script(
        VALIDATE_EVALSET,
        fixtures / "evalsets/no_args_key.evalset.json",
        "--json",
        *_version(version),
    )
    found = _findings(result, "EVS123")
    assert [f["severity"] for f in found] == [severity, severity]
    assert all(set(f) >= KEYS for f in found)
    assert result.returncode == 0
    assert json.loads(result.stdout)["discovered"]["trajectory_args"] is None


def test_evs123_strict_fails(run_script, fixtures):
    result = run_script(
        VALIDATE_EVALSET,
        fixtures / "evalsets/no_args_key.evalset.json",
        "--json",
        "--strict",
        "--adk-version",
        "2.14.1",
    )
    assert result.returncode == 1


@pytest.mark.parametrize("version", [None, "2.14.1", "main"])
def test_evs123_clean_variant(run_script, fixtures, version):
    result = run_script(
        VALIDATE_EVALSET,
        fixtures / "evalsets/no_args_key_clean.evalset.json",
        "--json",
        *_version(version),
    )
    assert not _findings(result, "EVS123")


@pytest.mark.parametrize(
    "config, severity",
    [
        (
            {
                "criteria": {"tool_trajectory_avg_score": {"threshold": 0.2}},
                "custom_metrics": {
                    "tool_trajectory_avg_score": {
                        "code_config": {
                            "name": "eval.custom_metrics.name_only_trajectory_evaluator"
                        }
                    }
                },
            },
            ["info", "info"],
        ),
        (
            {"criteria": {"tool_trajectory_avg_score": {"threshold": 1.0, "ignore_args": True}}},
            ["info", "info"],
        ),
        (
            {
                "criteria": {
                    "tool_trajectory_avg_score": {"threshold": 1.0, "match_type": "ANY_ORDER"}
                }
            },
            ["warn", "warn"],
        ),
        ({"criteria": {"response_match_score": 0.8}}, []),
    ],
)
def test_evs123_follows_the_config(run_script, fixtures, tmp_path, config, severity):
    path = tmp_path / "test_config.json"
    path.write_text(json.dumps(config))
    result = run_script(
        VALIDATE_EVALSET,
        fixtures / "evalsets/no_args_key.evalset.json",
        "--json",
        "--config",
        path,
        "--adk-version",
        "2.14.1",
    )
    assert [f["severity"] for f in _findings(result, "EVS123")] == severity


def test_evs123_config_next_to_a_test_json(run_script, fixtures, tmp_path):
    """The recipe shape: an EvalSet-format `.test.json` beside a test_config.json
    that overrides the trajectory metric in `custom_metrics`."""
    data = tmp_path / "eval" / "data"
    data.mkdir(parents=True)
    doc = json.loads((fixtures / "evalsets/no_args_key.evalset.json").read_text())
    (data / "payments.test.json").write_text(json.dumps(doc))
    (data / "test_config.json").write_text(
        json.dumps(
            {
                "criteria": {"tool_trajectory_avg_score": {"threshold": 0.2}},
                "custom_metrics": {"tool_trajectory_avg_score": {"code_config": {"name": "a.b.c"}}},
            }
        )
    )
    result = run_script(VALIDATE_EVALSET, data / "payments.test.json", "--json")
    found = _findings(result, "EVS123")
    assert [f["severity"] for f in found] == ["info", "info"]
    assert json.loads(result.stdout)["discovered"]["trajectory_args"] == "custom"


# -- validate_evalset.py: EVS124 ---------------------------------------------------------


@pytest.mark.parametrize("version, severity", MATRIX)
def test_evs124_matrix(run_script, fixtures, agent_dir, version, severity):
    result = run_script(
        VALIDATE_EVALSET,
        fixtures / "evalsets/confirmation_calls.evalset.json",
        "--json",
        "--agent-dir",
        agent_dir("confirmation_agent"),
        *_version(version),
    )
    assert [f["severity"] for f in _findings(result, "EVS124")] == ["info", severity]
    assert not _findings(result, "EVS036")
    payload = json.loads(result.stdout)
    assert payload["discovered"]["confirmation_tools"] == ["transfer"]
    assert result.returncode == 0


def test_evs124_without_an_agent(run_script, fixtures):
    result = run_script(
        VALIDATE_EVALSET, fixtures / "evalsets/confirmation_calls.evalset.json", "--json"
    )
    assert [f["severity"] for f in _findings(result, "EVS124")] == ["info"]
    assert json.loads(result.stdout)["discovered"]["confirmation_tools"] is None


@pytest.mark.parametrize(
    "match_type, severity", [("EXACT", "warn"), ("IN_ORDER", "info"), ("ANY_ORDER", "info")]
)
def test_evs124_match_type(run_script, fixtures, agent_dir, tmp_path, match_type, severity):
    path = tmp_path / "test_config.json"
    path.write_text(
        json.dumps(
            {
                "criteria": {
                    "tool_trajectory_avg_score": {"threshold": 1.0, "match_type": match_type}
                }
            }
        )
    )
    result = run_script(
        VALIDATE_EVALSET,
        fixtures / "evalsets/confirmation_calls.evalset.json",
        "--json",
        "--agent-dir",
        agent_dir("confirmation_agent"),
        "--config",
        path,
        "--adk-version",
        "2.14.1",
    )
    assert [f["severity"] for f in _findings(result, "EVS124")] == ["info", severity]


# -- discover.py ---------------------------------------------------------------------------


def test_discover_reports_evs123_and_evs124(run_script, fixtures, agent_dir, tmp_path):
    project = tmp_path / "payments"
    shutil.copytree(agent_dir("confirmation_agent"), project)
    for name in ("confirmation_calls", "no_args_key"):
        shutil.copy(fixtures / f"evalsets/{name}.evalset.json", project)
    result = run_script(DISCOVER, project, "--json", "--no-probe")
    # unprobed: the 2.15 target carries 825a3747e and 6e448cf59
    assert [f["severity"] for f in _findings(result, "EVS124")] == ["info", "info"]
    assert [f["severity"] for f in _findings(result, "EVS123")] == ["info", "info"]
    assert not _findings(result, "EVS036")


# -- the version marker in the other scripts ---------------------------------------------


@pytest.mark.parametrize(
    "version, needle",
    [
        ("2.14.1", "Extra inputs are not permitted"),
        ("2.14.9", "Extra inputs are not permitted"),
        ("2.15.0", "Input should be greater than or equal to 1"),
    ],
)
def test_lint_agt085_on_2_14_1(run_script, agent_dir, version, needle):
    result = run_script(
        LINT,
        "--json",
        "--no-backend",
        "--adk-version",
        version,
        agent_dir("parallel_workers_broken"),
    )
    found = _findings(result, "AGT085")
    assert found and all(needle in f["message"] for f in found)


@pytest.mark.parametrize("version, code", [("2.14.1", 1), ("2.14.9", 1), ("2.15.0", 0)])
def test_validate_config_cfg078_on_2_14_1(run_script, fixtures, version, code):
    result = run_script(
        VALIDATE_CONFIG,
        fixtures / "eval_configs/pass_k_criteria.json",
        "--json",
        "--no-backend",
        "--no-probe",
        "--adk-version",
        version,
    )
    assert result.returncode == code


# -- lint_agent.py: AGT003 and AGT084 -----------------------------------------------------


def test_lint_base_url_and_gemini_4(run_script, tmp_path):
    agent = tmp_path / "proxy_agent"
    agent.mkdir()
    (agent / "__init__.py").write_text("from . import agent  # noqa: F401\n")
    (agent / "agent.py").write_text(
        "from google.adk.agents import LlmAgent\nfrom google.genai import types\n\n"
        "root_agent = LlmAgent(name='proxy_agent', model='gemini-4-carbon', "
        "instruction='Answer briefly.', generate_content_config=types.GenerateContentConfig("
        "max_output_tokens=256, http_options=types.HttpOptions(base_url='https://proxy')))\n"
    )
    result = run_script(LINT, "--json", "--no-backend", agent)
    [agt003] = _findings(result, "AGT003")
    assert agt003["severity"] == "error"
    assert (
        "Base URL is a transport setting and must be set on the model or its client, not "
        "via LlmAgent.generate_content_config.http_options.base_url."
    ) in agt003["message"]
    [agt084] = _findings(result, "AGT084")
    assert agt084["severity"] == "info" and "gemini-4-carbon" in agt084["message"]
    assert result.returncode == 1


# -- summarize_results.py and pass_at_k.py on multi_run_case_summaries -------------------


def test_summarize_shows_adks_summary(run_script, fixtures):
    result = run_script(SUMMARIZE, _multi_run(fixtures))
    assert result.returncode == 1
    text = result.stdout
    assert "## Across runs (ADK's multi-run summary)" in text
    assert "| `edge_receipt_missing` | FAILED | `PCF-` | 1/2 | 50% | 1 (max 0) | 1 |" in text
    assert "| `happy_travel_within_policy` | PASSED | `PFPP` | 3/4 | 75% | 0 (max 1) | 0 |" in text
    assert "- cross-run `pass_rate` 0.75 vs 0.7 -> PASSED (3 of 4 decided runs passed)" in text
    assert "`tool_trajectory_avg_score` by `mean_of_runs` 0.5 vs 1 -> FAILED" in text
    assert "Per-case means" not in text


def test_summarize_json_carries_the_summaries(run_script, fixtures):
    payload = json.loads(run_script(SUMMARIZE, _multi_run(fixtures), "--json").stdout)
    [run] = payload
    summaries = run["run"]["multi_run_case_summaries"]
    assert [s["eval_id"] for s in summaries] == [
        "edge_receipt_missing",
        "happy_travel_within_policy",
    ]
    assert summaries[0]["runs"] == "PCF-" and summaries[0]["decided_runs"] == 2
    assert summaries[1]["cross_run_results"][0]["note"] == "3 of 4 decided runs passed"


def test_summarize_exit_code_follows_adks_verdict(run_script, fixtures, tmp_path):
    raw = json.loads(_multi_run(fixtures).read_text())
    raw["multi_run_case_summaries"] = [
        s for s in raw["multi_run_case_summaries"] if s["eval_id"] == "happy_travel_within_policy"
    ]
    raw["eval_case_results"] = [
        c for c in raw["eval_case_results"] if c["eval_id"] == "happy_travel_within_policy"
    ]
    path = tmp_path / "app_multi_run_1790500010.evalset_result.json"
    path.write_text(json.dumps(raw))
    # One of the four runs failed, but ADK's cross-run verdict passed the case.
    assert run_script(SUMMARIZE, path).returncode == 0
    raw["multi_run_case_summaries"] = None
    path.write_text(json.dumps(raw))
    result = run_script(SUMMARIZE, path)
    assert result.returncode == 1 and "Across runs" not in result.stdout
    assert "Per-case means: `compare_runs.py`" in result.stdout


def test_summarize_null_summaries_is_unchanged(run_script, fixtures, tmp_path):
    raw = json.loads(_multi_run(fixtures).read_text())
    raw["multi_run_case_summaries"] = None
    with_null = tmp_path / "app_multi_run_1790500011.evalset_result.json"
    with_null.write_text(json.dumps(raw))
    del raw["multi_run_case_summaries"]
    absent = tmp_path / "app_multi_run_1790500012.evalset_result.json"
    absent.write_text(json.dumps(raw))
    one = run_script(SUMMARIZE, with_null, "--json").json()
    two = run_script(SUMMARIZE, absent, "--json").json()
    for payload in (one, two):
        payload[0]["run"].pop("path")
    assert one == two
    assert "multi_run_case_summaries" not in one[0]["run"]


def test_summarize_hallucinations_not_evaluated(run_script, tmp_path):
    path = tmp_path / "app_grounding_1790500020.evalset_result.json"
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
    result = run_script(SUMMARIZE, path)
    assert result.returncode == 3
    assert "## [SKIP] `happy_policy_answer`" in result.stdout
    assert "`hallucinations_v1` - vs 0.8 -> NOT_EVALUATED" in result.stdout
    assert "**Never scored.**" in result.stdout
    [run] = run_script(SUMMARIZE, path, "--json").json()
    assert run["cases"][0]["unevaluated_metrics"] == ["hallucinations_v1"]


def test_pass_at_k_prefers_adks_summary(run_script, fixtures):
    result = run_script(PASS_AT_K, _multi_run(fixtures).parent, "--evalset", "multi_run", "--json")
    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert payload["runs"] == 1 and payload["runs_per_case"] == 4
    cases = {c["eval_id"]: c for c in payload["cases"]}
    assert cases["happy_travel_within_policy"]["pass_at"]["1"] == 0.75
    assert cases["edge_receipt_missing"]["runs"] == 2
    assert cases["edge_receipt_missing"]["crashed_runs"] == 1
    assert cases["edge_receipt_missing"]["not_evaluated"] == 1
    assert cases["edge_receipt_missing"]["source"] == "adk_multi_run_summary"
    assert "case(s) missing" not in (payload["warning"] or "")
    text = run_script(PASS_AT_K, _multi_run(fixtures).parent, "--evalset", "multi_run").stdout
    assert "Reliability over 4 run(s) per case (1 result file(s), ADK multi-run summary)" in text
    assert "- `edge_receipt_missing`: 1 crashed, 1 not evaluated; `pass_rate` 0.5 -> FAILED" in text


def test_pass_at_k_without_summaries_is_unchanged(run_script, fixtures):
    payload = json.loads(
        run_script(
            PASS_AT_K, fixtures / "eval_history", "--evalset", "reliability", "--json"
        ).stdout
    )
    assert "runs_per_case" not in payload
    assert all("source" not in case for case in payload["cases"])


# -- run_evals.py ---------------------------------------------------------------------------


def test_dry_run_mentions_mains_summary_table(run_script, agent_dir):
    result = run_script(RUN, agent_dir("recipes_good"), "--dry-run", "--num-runs", "3")
    assert result.returncode == 0, result.stderr
    text = " ".join(result.stderr.split())
    assert "2.15.0 and later (`287c0b0e6`) also print a case-by-run summary table" in text
    assert "persist it as multi_run_case_summaries" in text
