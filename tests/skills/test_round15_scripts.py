"""Scripts for sync round 15 (ADK 2.15.0): AGT089 in lint_agent.py and
discover.py, CFG078's informational message in validate_config.py, the
EVAL.yaml types and threshold in validate_eval_yaml.py (adk-recipes
`9472726a7`), the 2.16 target in check_env.py / metric_info.py, and the
--print-detailed-results note in run_evals.py."""

import json
import shutil

import pytest

LINT = "skills/agent-review/scripts/lint_agent.py"
DISCOVER = "skills/adk/scripts/discover.py"
VALIDATE_CONFIG = "skills/eval-criteria/scripts/validate_config.py"
VALIDATE_EVAL_YAML = "skills/eval-review/scripts/validate_eval_yaml.py"
METRIC_INFO = "skills/eval-criteria/scripts/metric_info.py"
RUN = "skills/eval-run/scripts/run_evals.py"
CHECK_ENV = "skills/adk/scripts/check_env.py"
KEYS = {"id", "severity", "area", "message", "path", "fix", "source"}
#: The round-13 marker, now a plain 2.14.x patch (kept out of the literal grep).
FORMER_MARKER = "2.14" + ".2"


def _by_id(result, fid):
    return [f for f in json.loads(result.stdout)["findings"] if f["id"] == fid]


def _version(version):
    return ["--adk-version", version] if version else []


# -- AGT089 ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "version, expected",
    [
        ("2.14.1", []),
        (FORMER_MARKER, []),
        ("2.15.0", ["info"]),
        ("main", ["info"]),
        (None, ["info"]),
    ],
)
@pytest.mark.parametrize("fixture", ["mcp_prompt_no_args", "mcp_prompt_state_read"])
def test_lint_agt089_matrix(run_script, agent_dir, fixture, version, expected):
    result = run_script(LINT, agent_dir(fixture), "--json", "--no-backend", *_version(version))
    found = _by_id(result, "AGT089")
    assert [f["severity"] for f in found] == expected
    for finding in found:
        assert set(finding) >= KEYS and finding["area"] == "tools"
        assert "`889ddd313`" in finding["message"]
        assert finding["source"] == (
            "adk-python `889ddd313` (`agents/mcp_instruction_provider.py`)"
        )


@pytest.mark.parametrize("version", ["2.14.1", "2.15.0", "main", None])
def test_lint_agt089_explicit_arguments(run_script, agent_dir, version):
    result = run_script(
        LINT, agent_dir("mcp_prompt_with_args"), "--json", "--no-backend", *_version(version)
    )
    assert not _by_id(result, "AGT089")


def test_discover_reports_agt089_unprobed(run_script, agent_dir):
    result = run_script(DISCOVER, agent_dir("mcp_prompt_no_args"), "--json", "--no-probe")
    assert [f["severity"] for f in _by_id(result, "AGT089")] == ["info"]


def test_lint_help_names_agt089_and_2_16(run_script):
    text = " ".join(run_script(LINT, "--help").stdout.split())
    for needle in ("AGT089", "McpInstructionProvider", "889ddd313", "2.16 target", "2.15.0"):
        assert needle in text, needle


# -- CFG078 ------------------------------------------------------------------------------


@pytest.mark.parametrize("version", ["2.15.0", None])
def test_validate_config_pass_k_info_text(run_script, fixtures, version):
    result = run_script(
        VALIDATE_CONFIG,
        fixtures / "eval_configs/pass_k_criteria.json",
        "--json",
        "--no-backend",
        "--no-probe",
        *_version(version),
    )
    [info] = _by_id(result, "CFG078")
    assert info["severity"] == "info" and result.returncode == 0
    assert (
        "`adk eval` prints it by default from 2.15.0 (no `--print_detailed_results` "
        "needed): per case in the multi-run table (`pass^3=0.83`)"
    ) in info["message"]


def test_validate_config_accepts_2_14_1(run_script, fixtures):
    result = run_script(
        VALIDATE_CONFIG,
        fixtures / "eval_configs/pass_k_criteria.json",
        "--json",
        "--no-backend",
        "--no-probe",
        "--adk-version",
        "2.14.1",
    )
    assert [f["severity"] for f in _by_id(result, "CFG078")] == ["error", "error"]
    assert result.returncode == 1


def test_dry_run_detailed_note(run_script, agent_dir):
    result = run_script(RUN, agent_dir("recipes_good"), "--dry-run", "--print-detailed-results")
    assert result.returncode == 0, result.stderr
    text = " ".join(result.stderr.split())
    assert (
        "--print_detailed_results prints per-metric detail (every version); from 2.15.0 "
        "the cross-run values (pass@k / pass^k) print in the multi-run table without it"
    ) in text


# -- EVAL.yaml ---------------------------------------------------------------------------


def _eval_yaml(tmp_path, body):
    skill = tmp_path / "plugins" / "claims" / "skills" / "claim-lookup"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: claim-lookup\n---\nUse lookup_claim.\n")
    (skill / "EVAL.yaml").write_text(body)
    return skill / "EVAL.yaml"


CASES = """cases:
- id: lookup_json
  prompt: "Return claim C-1 as JSON."
  rubric:
    - "The response MUST be valid JSON with the claim id."
  assertions:
    - type: json_valid
    - type: regex_match
      pattern: "C-1"
    - type: status_code
      value: 200
"""


def test_new_assertion_types_are_clean(run_script, tmp_path):
    path = _eval_yaml(tmp_path, CASES)
    result = run_script(VALIDATE_EVAL_YAML, path, "--json")
    assert result.returncode == 0, result.stdout
    assert not [
        f
        for f in json.loads(result.stdout)["findings"]
        if f["id"] in ("EVY008", "EVY009", "EVY011")
    ]


@pytest.mark.parametrize(
    "threshold, severity, code",
    [
        ("0.85", None, 0),
        ('"90%"', None, 0),
        ("0.5", "warn", 0),
        ("1.5", "error", 1),
        ("high", "error", 1),
    ],
)
def test_threshold(run_script, tmp_path, threshold, severity, code):
    path = _eval_yaml(tmp_path, f"threshold: {threshold}\n" + CASES)
    result = run_script(VALIDATE_EVAL_YAML, path, "--json")
    found = _by_id(result, "EVY011")
    assert [f["severity"] for f in found] == ([severity] if severity else [])
    assert result.returncode == code


def test_help_lists_the_thirteen_types(run_script):
    text = " ".join(run_script(VALIDATE_EVAL_YAML, "--help").stdout.split())
    for needle in (
        "regex_match",
        "json_valid",
        "status_code",
        "EVY011",
        "EVY012",
        "9472726a7",
        "run_plugin_eval.py",
    ):
        assert needle in text, needle


# -- the 2.16 target in other scripts ------------------------------------------------------


def test_metric_info_tool_parameter_match(run_script):
    text = run_script(METRIC_INFO, "tool_parameter_match").stdout
    assert "**ADK 2.15.0 and later.** No release through 2.14.1 registers it" in text
    assert "google-adk[eval]==2.16.*" in text
    payload = json.loads(run_script(METRIC_INFO, "tool_parameter_match", "--json").stdout)
    assert payload["since"] == "2.15.0"


def test_check_env_older_major_names_the_2_16_target(
    run_script, agent_dir, fixtures, monkeypatch, tmp_path
):
    monkeypatch.setenv("ADK_PYTHON", str(fixtures / "bin" / "fake_adk.py"))
    monkeypatch.setenv("FAKE_ADK_VERSION", "1.18.0")
    project = tmp_path / "flat_good"
    shutil.copytree(agent_dir("flat_good"), project)
    result = run_script(CHECK_ENV, project, "--json")
    assert "these skills target 2.16 (2.x)" in result.stdout
