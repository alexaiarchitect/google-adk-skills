"""Scripts for sync round 12 (adk-python main efc7717bf, 2026-11-10): CFG079
(`tool_parameter_match`, main after 2.14.0 only) in validate_config.py,
validate_sim_config.py's shared checks and discover.py across runner versions,
the `register_arg_matcher` downgrade through `--agent-dir`, metric_info.py's
catalog entry, and summarize_results.py on a main-shaped result file
(`session_details` on every case, empty `user_id`)."""

import json
import shutil

import pytest

VALIDATE = "skills/eval-criteria/scripts/validate_config.py"
DISCOVER = "skills/adk/scripts/discover.py"
METRIC_INFO = "skills/eval-criteria/scripts/metric_info.py"
SUMMARIZE = "skills/eval-analyze/scripts/summarize_results.py"
KEYS = {"id", "severity", "area", "message", "path", "fix", "source"}


def _by_id(result, fid):
    return [f for f in json.loads(result.stdout)["findings"] if f["id"] == fid]


def _version(version):
    return ["--adk-version", version] if version else []


def _validate(run_script, path, version, *extra):
    return run_script(
        VALIDATE, path, "--json", "--no-backend", "--no-probe", *_version(version), *extra
    )


# -- validate_config.py: the matrix ------------------------------------------------


@pytest.mark.parametrize(
    "version, severities, code",
    [
        ("2.13.0", ["error"], 1),
        ("2.14.0", ["error"], 1),
        ("2.14.1", ["error"], 1),
        ("2.14.9", ["error"], 1),  # a 2.14.x release, not a marker
        ("2.15.0", ["info"], 0),
        ("main", ["info"], 0),
        (None, ["info"], 0),
    ],
)
def test_good_fixture(run_script, fixtures, version, severities, code):
    result = _validate(run_script, fixtures / "eval_configs/tool_parameter_match.json", version)
    found = _by_id(result, "CFG079")
    assert [f["severity"] for f in found] == severities
    assert result.returncode == code
    assert not _by_id(result, "CFG010")
    assert all(set(f) >= KEYS for f in found)


@pytest.mark.parametrize(
    "version, severities",
    [
        ("2.13.0", ["error"]),
        ("2.14.0", ["error"]),
        ("2.14.1", ["error"]),
        ("2.14.9", ["error"]),
        ("2.15.0", ["error"] * 3),
        ("main", ["error"] * 3),
        (None, ["error"] * 3),
    ],
)
def test_bad_fixture(run_script, fixtures, version, severities):
    result = _validate(run_script, fixtures / "eval_configs/tool_parameter_match_bad.json", version)
    assert [f["severity"] for f in _by_id(result, "CFG079")] == severities
    assert [f["severity"] for f in _by_id(result, "CFG011")] == ["error"]
    assert not _by_id(result, "CFG010")
    assert result.returncode == 1


def test_release_message_and_fix(run_script, fixtures):
    result = _validate(run_script, fixtures / "eval_configs/tool_parameter_match.json", "2.14.0")
    [finding] = _by_id(result, "CFG079")
    assert "`tool_parameter_match not found in registry.`" in finding["message"]
    assert "NOT_EVALUATED" in finding["message"] and "`04ba41209`" in finding["message"]
    assert "tool_trajectory_avg_score" in finding["fix"]


def test_markdown_names_the_new_id(run_script, fixtures):
    result = run_script(
        VALIDATE,
        fixtures / "eval_configs/tool_parameter_match_bad.json",
        "--no-backend",
        "--no-probe",
        "--adk-version",
        "main",
    )
    assert "CFG079" in result.stdout and "ToolParameterMatchCriterion" in result.stdout


def test_help_documents_cfg079(run_script):
    text = run_script(VALIDATE, "--help").stdout
    assert "CFG079" in text and "register_arg_matcher" in text


# -- register_arg_matcher via --agent-dir ------------------------------------------


def _custom_config(tmp_path):
    path = tmp_path / "test_config.json"
    path.write_text(
        json.dumps(
            {
                "criteria": {
                    "tool_parameter_match": {
                        "threshold": 0.8,
                        "match_type": "ANY_ORDER",
                        "args_matcher": {"per_arg_matchers": {"date": {"type": "iso_date"}}},
                    }
                }
            }
        )
    )
    return path


@pytest.mark.parametrize("registers, severity, code", [(True, "info", 0), (False, "error", 1)])
def test_custom_matcher_follows_the_agent(
    run_script, fixtures, tmp_path, registers, severity, code
):
    agent = tmp_path / "claims_agent"
    shutil.copytree(fixtures / "agents/flat_good", agent)
    if registers:
        (agent / "matchers.py").write_text(
            "from google.adk.tools.tool_args_matcher import register_arg_matcher\n\n"
            "@register_arg_matcher\nclass IsoDate:\n    type = 'iso_date'\n"
        )
    result = _validate(run_script, _custom_config(tmp_path), "main", "--agent-dir", agent)
    assert [f["severity"] for f in _by_id(result, "CFG079")] == [severity]
    assert result.returncode == code


# -- discover.py --------------------------------------------------------------------


@pytest.mark.parametrize(
    "fixture, severities",
    [
        ("tool_parameter_match.json", ["info"]),  # unprobed: the 2.16 target
        ("tool_parameter_match_bad.json", ["error"] * 3),
    ],
)
def test_discover_reports_cfg079_unprobed(run_script, fixtures, tmp_path, fixture, severities):
    project = tmp_path / "claims_agent"
    shutil.copytree(fixtures / "agents/flat_good", project)
    for old in project.glob("*config.json"):
        old.unlink()
    shutil.copy(fixtures / "eval_configs" / fixture, project / "test_config.json")
    result = run_script(DISCOVER, project, "--json", "--no-probe")
    assert [f["severity"] for f in _by_id(result, "CFG079")] == severities
    assert not _by_id(result, "CFG010")


# -- metric_info.py ------------------------------------------------------------------


def test_metric_info_describes_the_metric(run_script):
    text = run_script(METRIC_INFO, "tool_parameter_match").stdout
    assert "ADK 2.15.0 and later" in text and "not found in registry." in text
    assert "ToolParameterMatchCriterion" in text and "ANY_ORDER" in text
    payload = json.loads(run_script(METRIC_INFO, "tool_parameter_match", "--json").stdout)
    assert payload["since"] == "2.15.0" and payload["cost"] == "free"
    assert payload["reference_kind"] == "trajectory"
    assert payload["extra_fields"] == ["match_type", "args_matcher"]


def test_metric_info_pr_tier_lists_it(run_script):
    payload = json.loads(run_script(METRIC_INFO, "--tier", "pr", "--json").stdout)
    assert "tool_parameter_match" in [m["name"] for m in payload["metrics"]]


# -- summarize_results.py on a main-shaped file ---------------------------------------


def test_summarize_reads_main_shaped_results(run_script, fixtures, tmp_path):
    name = "app_expense_claims_1730000000.evalset_result.json"
    source = fixtures / "eval_history" / name
    raw = json.loads(source.read_text())
    for index, case in enumerate(raw["eval_case_results"]):
        case["user_id"] = ""
        case["session_details"] = {
            "id": f"s{index}",
            "app_name": "claims_agent",
            "user_id": "",
            "state": {},
            "events": [],
        }
    shaped = tmp_path / name
    shaped.write_text(json.dumps(raw))

    def load(path):
        result = run_script(SUMMARIZE, path, "--json")
        payload = json.loads(result.stdout)
        for entry in payload:
            entry["run"].pop("path", None)
        return result.returncode, payload

    assert load(shaped) == load(source)
