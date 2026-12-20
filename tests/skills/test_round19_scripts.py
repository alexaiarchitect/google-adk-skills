"""Scripts for sync round 19: AGT092, AGT093 and AGT094 in lint_agent.py and
discover.py, and `--adk-version 2.16` read as 2.16.0. Round 21: all three are
fixed in 2.17.0, so an unprobed run (the 2.17 target) takes the fixed branch."""

import json

import pytest

LINT = "skills/agent-review/scripts/lint_agent.py"
DISCOVER = "skills/adk/scripts/discover.py"
VALIDATE_CONFIG = "skills/eval-criteria/scripts/validate_config.py"
KEYS = {"id", "severity", "area", "message", "path", "fix", "source"}


def _by_id(result, fid):
    return [f for f in json.loads(result.stdout)["findings"] if f["id"] == fid]


def _version(version):
    return ["--adk-version", version] if version else []


def _lint(run_script, path, version=None, *extra):
    return run_script(LINT, path, "--json", "--no-backend", *_version(version), *extra)


# -- a two-part version -------------------------------------------------------------------------


@pytest.mark.parametrize("version", ["2.16", "2.16.0"])
def test_lint_reads_2_16_as_2_16_0(run_script, agent_dir, version):
    result = _lint(run_script, agent_dir("workflow_retry_assigned"), version)
    assert [f["severity"] for f in _by_id(result, "AGT091")] == ["error"]
    assert result.returncode == 1


def test_validate_config_reads_2_16_as_2_16_0(run_script, tmp_path):
    config = tmp_path / "test_config.json"
    config.write_text(json.dumps({"criteria": {"final_response_match_v2": 0.8}}))
    for version, count in (("2.16", 0), ("2.15", 1)):
        result = run_script(
            VALIDATE_CONFIG, config, "--json", "--no-backend", "--adk-version", version
        )
        assert len(_by_id(result, "CFG080")) == count, version


# -- the three rules ----------------------------------------------------------------------------

MATRIX = [
    # fixture, id, unprobed, 2.16, 2.15.0, 2.14.1, main
    ("plugin_order", "AGT092", [], ["warn"], ["warn"], ["warn"], []),
    ("plugin_order_save_files", "AGT092", [], ["info"], ["info"], ["info"], []),
    ("plugin_order_ok", "AGT092", [], [], [], [], []),
    (
        "workflow_graph_nested",
        "AGT093",
        ["info"] * 3,
        *[["warn", "warn", "info"]] * 3,
        ["info"] * 3,
    ),
    ("workflow_graph_ok", "AGT093", [], [], [], [], []),
    ("results_manager", "AGT094", ["info"] * 2, *[["error"] * 2] * 2, [], ["info"] * 2),
]


@pytest.mark.parametrize(
    "column, version", list(enumerate([None, "2.16", "2.15.0", "2.14.1", "main"]))
)
@pytest.mark.parametrize("row", MATRIX, ids=lambda row: row[0])
def test_lint_matrix(run_script, agent_dir, row, column, version):
    fixture, fid, *bands = row
    result = _lint(run_script, agent_dir(fixture), version)
    found = _by_id(result, fid)
    assert [f["severity"] for f in found] == bands[column], result.stdout
    for finding in found:
        assert set(finding) >= KEYS and finding["area"] == "agent"
        assert finding["locator"].startswith("line ")
    assert result.returncode == (1 if "error" in bands[column] else 0)


def test_lint_strict_fails_on_the_warning(run_script, agent_dir):
    assert _lint(run_script, agent_dir("plugin_order"), "2.16.1", "--strict").returncode == 1
    assert _lint(run_script, agent_dir("plugin_order"), None, "--strict").returncode == 0
    assert _lint(run_script, agent_dir("plugin_order"), "main", "--strict").returncode == 0


def test_lint_reads_tests_from_the_agent_package_too(run_script, agent_dir):
    """`lint_agent.py <project>/app` still sees `<project>/tests`."""
    result = _lint(run_script, agent_dir("results_manager") / "app")
    assert len(_by_id(result, "AGT094")) == 2


def test_discover_reports_them(run_script, agent_dir, fixtures, monkeypatch):
    cases = {
        "plugin_order": "AGT092",
        "workflow_graph_nested": "AGT093",
        "results_manager": "AGT094",
    }
    monkeypatch.setenv("ADK_PYTHON", str(fixtures / "bin" / "fake_adk.py"))
    monkeypatch.setenv("FAKE_ADK_VERSION", "2.16.1")
    for fixture, fid in cases.items():
        result = run_script(DISCOVER, agent_dir(fixture), "--json")
        assert "warn" in {f["severity"] for f in _by_id(result, fid)} or fid == "AGT094", fixture
        assert _by_id(result, fid), fixture
    monkeypatch.setenv("FAKE_ADK_VERSION", "2.14.1")
    result = run_script(DISCOVER, agent_dir("results_manager"), "--json")
    assert not _by_id(result, "AGT094")
    monkeypatch.setenv("FAKE_ADK_VERSION", "main")
    assert not _by_id(run_script(DISCOVER, agent_dir("plugin_order"), "--json"), "AGT092")


def test_lint_help_names_the_rules(run_script):
    text = " ".join(run_script(LINT, "--help").stdout.split())
    for needle in (
        "AGT092",
        "372c89a1a",
        "AGT093",
        "2fbd38dfb",
        "AGT094",
        "0d3e18583",
        "2.17 = 2.17.0",
    ):
        assert needle in text, needle
