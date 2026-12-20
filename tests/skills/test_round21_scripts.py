"""Scripts for sync round 21: AGT099-AGT102 in lint_agent.py and discover.py,
SIM035 and CFG081 in validate_config.py / validate_sim_config.py, and the 2.17
target in the help texts."""

import json
import shutil

import pytest

LINT = "skills/agent-review/scripts/lint_agent.py"
DISCOVER = "skills/adk/scripts/discover.py"
VALIDATE_CONFIG = "skills/eval-criteria/scripts/validate_config.py"
VALIDATE_SIM = "skills/eval-simulation/scripts/validate_sim_config.py"
COMPARE = "skills/eval-analyze/scripts/compare_runs.py"
KEYS = {"id", "severity", "area", "message", "path", "fix", "source"}
VERSIONS = [None, "2.16.1", "2.17.0", "2.17.1", "main"]


def _by_id(result, fid):
    return [f for f in json.loads(result.stdout)["findings"] if f["id"] == fid]


def _version(version):
    return ["--adk-version", version] if version else []


def _lint(run_script, path, version=None, *extra):
    return run_script(LINT, path, "--json", "--no-backend", *_version(version), *extra)


# -- lint_agent.py ------------------------------------------------------------------------------

MATRIX = [
    # fixture, id, unprobed, 2.16.1, 2.17.0, 2.17.1, main
    (
        "search_transfer",
        "AGT099",
        ["error", "error", "info"],
        ["error", "error", "error", "info"],
        ["error", "error", "error", "info"],
        ["error", "error", "info"],
        ["error", "error", "info"],
    ),
    ("search_transfer_ok", "AGT099", [], [], [], [], []),
    ("action_callback", "AGT100", *[["warn"] * 3] * 4, ["info"] * 3),
    ("action_callback_ok", "AGT100", [], [], [], [], []),
    (
        "retry_exceptions",
        "AGT101",
        *[["warn", "warn", "error", "error", "info"]] * 4,
        ["error"] * 5,
    ),
    ("retry_exceptions_ok", "AGT101", [], [], [], [], []),
    ("caller_id_tool", "AGT102", *[["info"] * 3] * 5),
    ("caller_id_tool_ok", "AGT102", [], [], [], [], []),
]


@pytest.mark.parametrize("column, version", list(enumerate(VERSIONS)))
@pytest.mark.parametrize("row", MATRIX, ids=lambda row: f"{row[0]}-{row[1]}")
def test_lint_matrix(run_script, agent_dir, row, column, version):
    fixture, fid, *bands = row
    result = _lint(run_script, agent_dir(fixture), version)
    found = _by_id(result, fid)
    assert [f["severity"] for f in found] == bands[column], result.stdout
    for finding in found:
        assert set(finding) >= KEYS and finding["locator"].startswith("line ")
    errors = [f for f in json.loads(result.stdout)["findings"] if f["severity"] == "error"]
    assert result.returncode == (1 if errors else 0)


def test_lint_strict_fails_on_the_agt100_warning(run_script, agent_dir):
    assert _lint(run_script, agent_dir("action_callback"), "2.17.1", "--strict").returncode == 1
    on_main = _lint(run_script, agent_dir("action_callback"), "main", "--strict")
    assert {f["severity"] for f in _by_id(on_main, "AGT100")} == {"info"}


def test_lint_reads_model_name_from_the_agents_env(run_script, agent_dir, tmp_path):
    project = tmp_path / "search_transfer"
    shutil.copytree(agent_dir("search_transfer"), project)
    (project / ".env").write_text("MODEL_NAME=gemini-2.5-flash\n")
    found = _by_id(_lint(run_script, project), "AGT099")
    assert [f["severity"] for f in found] == ["error", "error", "error", "info"]
    assert "on `gemini-2.5-flash`" in found[0]["message"]


def test_lint_help_names_the_rules(run_script):
    text = " ".join(run_script(LINT, "--help").stdout.split())
    for needle in (
        "AGT099",
        "bypass_multi_tools_limit=True",
        "8921b94f3",
        "AGT100",
        "9cce97796",
        "AGT101",
        "0b1ab1175",
        "AGT102",
        "tool_context",
        "2.17 target",
        "2.17 = 2.17.0",
        "installs as 2.17.1",
    ):
        assert needle in text, needle


# -- discover.py --------------------------------------------------------------------------------


def test_discover_reports_them(run_script, agent_dir, fixtures, monkeypatch):
    cases = {
        "search_transfer": "AGT099",
        "action_callback": "AGT100",
        "retry_exceptions": "AGT101",
        "caller_id_tool": "AGT102",
    }
    for fixture, fid in cases.items():
        result = run_script(DISCOVER, agent_dir(fixture), "--json", "--no-probe")
        assert _by_id(result, fid), fixture
    monkeypatch.setenv("ADK_PYTHON", str(fixtures / "bin" / "fake_adk.py"))
    monkeypatch.setenv("FAKE_ADK_VERSION", "2.16.1")
    result = run_script(DISCOVER, agent_dir("search_transfer"), "--json")
    assert [f["severity"] for f in _by_id(result, "AGT099")] == ["error"] * 3 + ["info"]
    assert "(runner 2.16.1)" in _by_id(result, "AGT099")[0]["message"]
    monkeypatch.delenv("FAKE_ADK_VERSION", raising=False)
    result = run_script(DISCOVER, agent_dir("search_transfer"), "--json")
    assert [f["severity"] for f in _by_id(result, "AGT099")] == ["error", "error", "info"]
    result = run_script(DISCOVER, agent_dir("action_callback"), "--json")
    assert [f["severity"] for f in _by_id(result, "AGT100")] == ["warn"] * 3
    monkeypatch.setenv("FAKE_ADK_VERSION", "main")
    result = run_script(DISCOVER, agent_dir("action_callback"), "--json")
    assert [f["severity"] for f in _by_id(result, "AGT100")] == ["info"] * 3
    result = run_script(DISCOVER, agent_dir("retry_exceptions"), "--json")
    assert [f["severity"] for f in _by_id(result, "AGT101")] == ["error"] * 5


def test_discover_reports_cfg081_with_the_probed_runner(
    run_script, agent_dir, fixtures, monkeypatch
):
    monkeypatch.setenv("ADK_PYTHON", str(fixtures / "bin" / "fake_adk.py"))
    monkeypatch.setenv("FAKE_ADK_VERSION", "2.17.1")
    result = run_script(DISCOVER, agent_dir("callback_reply"), "--json")
    assert [f["severity"] for f in _by_id(result, "CFG081")] == ["info"]
    monkeypatch.setenv("FAKE_ADK_VERSION", "main")
    result = run_script(DISCOVER, agent_dir("callback_reply"), "--json")
    assert _by_id(result, "CFG081") == []


# -- validate_config.py / validate_sim_config.py ------------------------------------------------


@pytest.mark.parametrize(
    "version, count",
    [
        (None, 1),
        ("2.9.2", 0),
        ("2.10.0", 1),
        ("2.16.1", 1),
        ("2.17.1", 1),
        ("2.17.2", 0),
        ("main", 0),
    ],
)
def test_validate_config_cfg081(run_script, agent_dir, version, count):
    config = agent_dir("callback_reply") / "test_config.json"
    result = run_script(
        VALIDATE_CONFIG, config, "--json", "--no-backend", "--no-probe", *_version(version)
    )
    found = _by_id(result, "CFG081")
    assert [f["severity"] for f in found] == ["info"] * count
    ok = agent_dir("callback_reply_ok") / "test_config.json"
    result = run_script(
        VALIDATE_CONFIG, ok, "--json", "--no-backend", "--no-probe", *_version(version)
    )
    assert _by_id(result, "CFG081") == []


def test_validate_config_cfg081_needs_the_agent(run_script, agent_dir, tmp_path):
    config = tmp_path / "test_config.json"
    shutil.copy(agent_dir("callback_reply") / "test_config.json", config)
    result = run_script(VALIDATE_CONFIG, config, "--json", "--no-backend", "--no-probe")
    assert _by_id(result, "CFG081") == []
    result = run_script(
        VALIDATE_CONFIG,
        config,
        "--json",
        "--no-backend",
        "--no-probe",
        "--agent-dir",
        agent_dir("callback_reply"),
    )
    assert len(_by_id(result, "CFG081")) == 1


@pytest.mark.parametrize(
    "version, count",
    [
        (None, 0),
        ("2.14.1", 0),
        ("2.15.0", 3),
        ("2.16.1", 3),
        ("2.17.0", 3),
        ("2.17.1", 0),
        ("main", 0),
    ],
)
def test_validate_config_sim035(run_script, fixtures, version, count):
    path = fixtures / "eval_configs" / "alias_thinking.json"
    result = run_script(
        VALIDATE_CONFIG, path, "--json", "--no-backend", "--no-probe", *_version(version)
    )
    assert [f["severity"] for f in _by_id(result, "SIM035")] == ["info"] * count
    ok = fixtures / "eval_configs" / "alias_thinking_ok.json"
    result = run_script(
        VALIDATE_CONFIG, ok, "--json", "--no-backend", "--no-probe", *_version(version)
    )
    assert _by_id(result, "SIM035") == []


def test_validate_sim_config_sim035(run_script, fixtures):
    path = fixtures / "eval_configs" / "alias_thinking.json"
    result = run_script(VALIDATE_SIM, path, "--json", "--adk-version", "2.17.0")
    assert len(_by_id(result, "SIM035")) == 3
    result = run_script(VALIDATE_SIM, path, "--json")
    assert _by_id(result, "SIM035") == []


def test_validate_config_with_the_probed_runner(run_script, fixtures, monkeypatch):
    monkeypatch.setenv("ADK_PYTHON", str(fixtures / "bin" / "fake_adk.py"))
    path = fixtures / "eval_configs" / "alias_thinking.json"
    monkeypatch.setenv("FAKE_ADK_VERSION", "2.17.0")
    result = run_script(VALIDATE_CONFIG, path, "--json", "--no-backend")
    assert len(_by_id(result, "SIM035")) == 3
    monkeypatch.delenv("FAKE_ADK_VERSION", raising=False)
    result = run_script(VALIDATE_CONFIG, path, "--json", "--no-backend")
    assert _by_id(result, "SIM035") == [], "the default runner is 2.17.1"


def test_help_texts_name_sim035_and_cfg081(run_script):
    config_help = " ".join(run_script(VALIDATE_CONFIG, "--help").stdout.split())
    for needle in ("CFG081", "e75abd740", "SIM035", "8921b94f3", "2.17 target"):
        assert needle in config_help, needle
    sim_help = " ".join(run_script(VALIDATE_SIM, "--help").stdout.split())
    assert "SIM035" in sim_help and "simulation_model=" in sim_help


# -- compare_runs.py already names cases that only one run has ----------------------------------


def _result_file(path, eval_set_id, cases):
    path.write_text(
        json.dumps(
            {
                "eval_set_result_id": f"{eval_set_id}_1",
                "eval_set_id": eval_set_id,
                "eval_case_results": [
                    {
                        "eval_set_file": eval_set_id,
                        "eval_id": eval_id,
                        "final_eval_status": status,
                        "overall_eval_metric_results": [],
                        "eval_metric_result_per_invocation": [],
                        "session_id": "s",
                    }
                    for eval_id, status in cases
                ],
                "creation_timestamp": 1.0,
            }
        )
    )
    return path


def test_compare_runs_lists_cases_in_only_one_run(run_script, tmp_path):
    baseline = _result_file(tmp_path / "a.evalset_result.json", "s", [("a", 1), ("b", 1)])
    candidate = _result_file(tmp_path / "b.evalset_result.json", "s", [("b", 1), ("c", 1)])
    payload = json.loads(run_script(COMPARE, baseline, candidate, "--json").stdout)
    assert payload["added_cases"] == ["c"] and payload["removed_cases"] == ["a"]
    text = run_script(COMPARE, baseline, candidate).stdout
    assert "## Cases in only one run" in text
    assert "`c`: new in the candidate" in text and "`a`: missing from the candidate" in text
