"""Scripts for sync round 16 (ADK 2.15.1): AGT090 in lint_agent.py and
discover.py, and the fake runner reporting the target (2.16.0 since round 18, 2.16.1 since
round 20)."""

import json

import pytest

LINT = "skills/agent-review/scripts/lint_agent.py"
DISCOVER = "skills/adk/scripts/discover.py"
KEYS = {"id", "severity", "area", "message", "path", "fix", "source"}
SOURCE = (
    "adk-python `debf43da4` (2.15.1; main `1c384506e`): `models/anthropic_llm.py` "
    "(`_build_anthropic_kwargs`, `_client_rejects_sampling`)"
)


def _by_id(result, fid):
    return [f for f in json.loads(result.stdout)["findings"] if f["id"] == fid]


def _version(version):
    return ["--adk-version", version] if version else []


@pytest.mark.parametrize(
    "version, expected",
    [
        ("2.14.1", ["error", "error"]),
        ("2.15.0", ["error", "error"]),
        ("2.15.1", ["warn", "warn"]),
        ("main", ["warn", "warn"]),
        (None, ["warn", "warn"]),
    ],
)
def test_lint_agt090_matrix(run_script, agent_dir, version, expected):
    result = run_script(
        LINT, agent_dir("claude_sampling_set"), "--json", "--no-backend", *_version(version)
    )
    found = _by_id(result, "AGT090")
    assert [f["severity"] for f in found] == expected
    for finding in found:
        assert set(finding) >= KEYS and finding["area"] == "models"
        assert finding["source"] == SOURCE
        if expected[0] == "error":
            assert (
                "TypeError: AsyncMessages.create() got an unexpected keyword argument"
                in finding["message"]
            )
            assert finding["fix"].startswith("upgrade to 2.15.1")
        else:
            assert "Claude API version 2026-10-21 removed them." in finding["message"]
            assert finding["fix"].startswith("remove the fields (they are ignored)")
    assert result.returncode == (1 if expected[0] == "error" else 0)


@pytest.mark.parametrize("version", ["2.14.1", "2.15.0", "2.15.1", "main", None])
def test_lint_agt090_thinking_is_info(run_script, agent_dir, version):
    result = run_script(
        LINT, agent_dir("claude_sampling_thinking"), "--json", "--no-backend", *_version(version)
    )
    found = _by_id(result, "AGT090")
    assert [f["severity"] for f in found] == ["info", "info"]
    assert all("thinking/effort is enabled." in f["message"] for f in found)


@pytest.mark.parametrize("fixture", ["claude_litellm_sampling", "claude_no_sampling"])
@pytest.mark.parametrize("version", ["2.14.1", "2.15.0", "2.15.1", "main", None])
def test_lint_agt090_silent(run_script, agent_dir, fixture, version):
    result = run_script(LINT, agent_dir(fixture), "--json", "--no-backend", *_version(version))
    assert not _by_id(result, "AGT090")


def test_discover_reports_agt090_unprobed(run_script, agent_dir):
    result = run_script(DISCOVER, agent_dir("claude_sampling_set"), "--json", "--no-probe")
    assert [f["severity"] for f in _by_id(result, "AGT090")] == ["warn", "warn"]


def test_lint_help_names_agt090(run_script):
    text = " ".join(run_script(LINT, "--help").stdout.split())
    for needle in ("AGT090", "AnthropicLlm", "debf43da4", "2.15.1", "TypeError"):
        assert needle in text, needle


def test_fake_runner_reports_the_target(fixtures, monkeypatch, run_script, agent_dir, tmp_path):
    import shutil

    monkeypatch.setenv("ADK_PYTHON", str(fixtures / "bin" / "fake_adk.py"))
    monkeypatch.delenv("FAKE_ADK_VERSION", raising=False)
    project = tmp_path / "flat_good"
    shutil.copytree(agent_dir("flat_good"), project)
    result = run_script("skills/adk/scripts/check_env.py", project, "--json")
    assert json.loads(result.stdout)["runner"]["adk_version"] == "2.16.1"
