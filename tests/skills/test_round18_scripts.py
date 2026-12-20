"""Scripts for sync round 18 (ADK 2.16.0): AGT091 in lint_agent.py and
discover.py, CFG080 in validate_config.py and validate_sim_config.py, the
`final_response_match_v2` caveat in metric_info.py, `transfer_to_agent` from
`sub_agents=` in validate_evalset.py, and the 2.17 target in the templates."""

import json

import pytest

LINT = "skills/agent-review/scripts/lint_agent.py"
DISCOVER = "skills/adk/scripts/discover.py"
VALIDATE_CONFIG = "skills/eval-criteria/scripts/validate_config.py"
VALIDATE_SIM = "skills/eval-simulation/scripts/validate_sim_config.py"
VALIDATE_EVALSET = "skills/eval-review/scripts/validate_evalset.py"
METRIC_INFO = "skills/eval-criteria/scripts/metric_info.py"
KEYS = {"id", "severity", "area", "message", "path", "fix", "source"}


def _by_id(result, fid):
    return [f for f in json.loads(result.stdout)["findings"] if f["id"] == fid]


def _version(version):
    return ["--adk-version", version] if version else []


# -- AGT091 -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "version, severity",
    [
        (None, "error"),
        ("2.16.0", "error"),
        ("main", "error"),
        ("2.15.1", "info"),
        ("2.14.1", "info"),
    ],
)
@pytest.mark.parametrize(
    "fixture, line",
    [("workflow_retry_assigned", "line 19"), ("workflow_retry_post_init", "line 23")],
)
def test_lint_agt091_matrix(run_script, agent_dir, fixture, line, version, severity):
    result = run_script(LINT, agent_dir(fixture), "--json", "--no-backend", *_version(version))
    [finding] = _by_id(result, "AGT091")
    assert set(finding) >= KEYS and finding["area"] == "agent"
    assert finding["severity"] == severity and finding["locator"] == line
    assert "`f04b5fe42`" in finding["message"]
    assert finding["fix"].startswith("pass it at construction, `Workflow(..., retry_config=")
    if severity == "error":
        assert result.returncode == 1


@pytest.mark.parametrize("version", [None, "2.16.0", "main", "2.15.1"])
def test_lint_agt091_ok_fixture(run_script, agent_dir, version):
    result = run_script(
        LINT, agent_dir("workflow_retry_ok"), "--json", "--no-backend", *_version(version)
    )
    assert not _by_id(result, "AGT091")


def test_discover_reports_agt091(run_script, agent_dir, fixtures, monkeypatch):
    result = run_script(DISCOVER, agent_dir("workflow_retry_post_init"), "--json", "--no-probe")
    assert [f["severity"] for f in _by_id(result, "AGT091")] == ["error"]
    monkeypatch.setenv("ADK_PYTHON", str(fixtures / "bin" / "fake_adk.py"))
    monkeypatch.setenv("FAKE_ADK_VERSION", "2.15.1")
    result = run_script(DISCOVER, agent_dir("workflow_retry_assigned"), "--json")
    assert [f["severity"] for f in _by_id(result, "AGT091")] == ["info"]
    monkeypatch.delenv("FAKE_ADK_VERSION")
    result = run_script(DISCOVER, agent_dir("workflow_retry_assigned"), "--json")
    assert [f["severity"] for f in _by_id(result, "AGT091")] == ["error"], "the fake is 2.16.0"


def test_lint_help_names_agt091(run_script):
    text = " ".join(run_script(LINT, "--help").stdout.split())
    for needle in ("AGT091", "retry_config", "f04b5fe42", "model_post_init", "2.17 target"):
        assert needle in text, needle


# -- CFG080 -----------------------------------------------------------------------------------


@pytest.fixture
def v2_config(tmp_path):
    path = tmp_path / "test_config.json"
    path.write_text(json.dumps({"criteria": {"final_response_match_v2": 0.8}}))
    return path


@pytest.mark.parametrize(
    "version, expected",
    [("2.15.1", ["info"]), ("2.14.1", ["info"]), ("2.16.0", []), ("main", [])],
)
def test_validate_config_cfg080(run_script, v2_config, version, expected):
    result = run_script(
        VALIDATE_CONFIG, v2_config, "--json", "--no-backend", "--adk-version", version
    )
    found = _by_id(result, "CFG080")
    assert [f["severity"] for f in found] == expected
    for finding in found:
        assert set(finding) >= KEYS and finding["locator"] == "criteria.final_response_match_v2"
        assert "discarded" in finding["message"]


def test_validate_config_cfg080_silent_unprobed(run_script, v2_config):
    result = run_script(VALIDATE_CONFIG, v2_config, "--json", "--no-backend", "--no-probe")
    assert not _by_id(result, "CFG080")


def test_validate_config_cfg080_follows_the_probed_runner(
    run_script, v2_config, fixtures, monkeypatch
):
    monkeypatch.setenv("ADK_PYTHON", str(fixtures / "bin" / "fake_adk.py"))
    monkeypatch.delenv("FAKE_ADK_VERSION", raising=False)
    assert not _by_id(run_script(VALIDATE_CONFIG, v2_config, "--json", "--no-backend"), "CFG080")
    monkeypatch.setenv("FAKE_ADK_VERSION", "2.15.1")
    result = run_script(VALIDATE_CONFIG, v2_config, "--json", "--no-backend")
    assert [f["severity"] for f in _by_id(result, "CFG080")] == ["info"]


def test_validate_sim_config_passes_the_version(run_script, tmp_path):
    config = tmp_path / "test_config.json"
    config.write_text(json.dumps({"criteria": {"final_response_match_v2": 0.8}}))
    result = run_script(
        VALIDATE_SIM, tmp_path, "--config", config, "--json", "--adk-version", "2.15.1"
    )
    assert [f["severity"] for f in _by_id(result, "CFG080")] == ["info"], result.combined


def test_validate_config_help_names_cfg080(run_script):
    text = " ".join(run_script(VALIDATE_CONFIG, "--help").stdout.split())
    assert "CFG080" in text and "f9c5331fb" in text


def test_metric_info_names_the_label_caveat(run_script):
    text = run_script(METRIC_INFO, "final_response_match_v2").stdout
    assert "Through ADK 2.15.1 a judge label that is capitalised or several words" in text
    assert "CFG080" in text


# -- EVS036 and transfer_to_agent ---------------------------------------------------------------


def test_validate_evalset_accepts_transfer_from_sub_agents(run_script, fixtures, agent_dir):
    result = run_script(
        VALIDATE_EVALSET,
        fixtures / "evalsets" / "transfer_router.evalset.json",
        "--agent-dir",
        agent_dir("transfer_router"),
        "--json",
    )
    assert not _by_id(result, "EVS036"), result.stdout
    [missing] = _by_id(result, "EVS110")
    assert missing["severity"] == "info"
    assert missing["locator"].startswith("eval_cases[1] (edge_transfer_response_missing)")


def test_validate_evalset_still_flags_an_unknown_tool(run_script, fixtures, agent_dir, tmp_path):
    doc = json.loads((fixtures / "evalsets" / "transfer_router.evalset.json").read_text())
    doc["eval_cases"][0]["conversation"][0]["intermediate_data"]["tool_uses"][1]["name"] = (
        "refund_order"
    )
    path = tmp_path / "unknown.evalset.json"
    path.write_text(json.dumps(doc))
    result = run_script(
        VALIDATE_EVALSET, path, "--agent-dir", agent_dir("transfer_router"), "--json"
    )
    found = _by_id(result, "EVS036")
    assert [f["severity"] for f in found] == ["error"]
    assert "'refund_order'" in found[0]["message"]


# -- the 2.17 target in the templates -----------------------------------------------------------


def test_recipes_templates_pin_2_16(plugin_root):
    base = plugin_root / "skills/agent-create/assets/templates/recipes"
    assert '"google-adk[eval]>=2.17.1,<3",' in (base / "pyproject.toml.tmpl").read_text()
    assert '"google-adk[eval]>=2.17.1,<3"' in (base / "README.md.tmpl").read_text()
