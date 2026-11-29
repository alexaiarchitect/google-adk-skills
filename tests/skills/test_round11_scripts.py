"""Scripts for round 11 (ADK 2.14.0): CFG078 in validate_config.py (with
`--num-runs`) and discover.py, AGT086 / AGT087 / AGT088 in lint_agent.py and
discover.py across runner versions, run_evals.py's 2.14.0 passthrough flags
(`--num-runs`, `--parallelism`, `--print-detailed-results`, `file://` storage),
and check_env.py's no-op A2A knob."""

import json
import shutil

import pytest

VALIDATE = "skills/eval-criteria/scripts/validate_config.py"
LINT = "skills/agent-review/scripts/lint_agent.py"
DISCOVER = "skills/adk/scripts/discover.py"
RUN = "skills/eval-run/scripts/run_evals.py"
CHECK_ENV = "skills/adk/scripts/check_env.py"
KEYS = {"id", "severity", "area", "message", "path", "fix", "source"}


def _by_id(result, fid):
    return [f for f in json.loads(result.stdout)["findings"] if f["id"] == fid]


def _version(version):
    return ["--adk-version", version] if version else []


@pytest.fixture
def fake_adk(fixtures, monkeypatch):
    monkeypatch.setenv("ADK_PYTHON", str(fixtures / "bin" / "fake_adk.py"))
    return fixtures / "bin" / "fake_adk.py"


# -- validate_config.py: CFG078 ---------------------------------------------------


@pytest.mark.parametrize(
    "version, severities, code",
    [
        (None, ["info"], 0),
        ("2.13.0", ["warn", "warn"], 0),
        ("2.14.0", ["error", "error"], 1),
        ("2.14.1", ["error", "error"], 1),
        ("2.14.9", ["error", "error"], 1),  # a 2.14.x release: still no pass-k
        ("2.15.0", ["info"], 0),
        ("2.15.1", ["info"], 0),
        ("main", ["info"], 0),
    ],
)
def test_validate_config_pass_k_fixture(run_script, fixtures, version, severities, code):
    result = run_script(
        VALIDATE,
        fixtures / "eval_configs/pass_k_criteria.json",
        "--json",
        "--no-backend",
        "--no-probe",
        *_version(version),
    )
    found = _by_id(result, "CFG078")
    assert [f["severity"] for f in found] == severities
    assert result.returncode == code
    assert all(set(f) >= KEYS for f in found)


@pytest.mark.parametrize("version", ["2.14.0", "main"])
def test_validate_config_bad_pass_k_fixture(run_script, fixtures, version):
    result = run_script(
        VALIDATE,
        fixtures / "eval_configs/pass_k_criteria_bad.json",
        "--json",
        "--no-backend",
        "--no-probe",
        "--adk-version",
        version,
    )
    assert [f["severity"] for f in _by_id(result, "CFG078")] == ["error"] * 3
    assert not _by_id(result, "CFG073")
    assert result.returncode == 1


def test_validate_config_num_runs_beats_the_config(run_script, fixtures):
    config = fixtures / "eval_configs/pass_k_criteria.json"
    args = ["--json", "--no-backend", "--no-probe", "--adk-version", "main"]
    fewer = run_script(VALIDATE, config, *args, "--num-runs", "2")
    errors = [f for f in _by_id(fewer, "CFG078") if f["severity"] == "error"]
    assert len(errors) == 2 and all("`--num_runs`" in f["message"] for f in errors)
    assert fewer.returncode == 1
    assert run_script(VALIDATE, config, *args, "--num-runs", "3").returncode == 0


def test_validate_config_help_lists_the_version_aware_ids(run_script):
    text = " ".join(run_script(VALIDATE, "--help").stdout.split())
    for needle in ("CFG078", "CFG077", "CFG076", "--num-runs", "--adk-version", "2.15 target"):
        assert needle in text, needle


def test_discover_reports_cfg078(run_script, fixtures, tmp_path):
    project = tmp_path / "claims_agent"
    shutil.copytree(fixtures / "agents/flat_good", project)
    shutil.copy(fixtures / "eval_configs/pass_k_criteria_bad.json", project / "test_config.json")
    result = run_script(DISCOVER, project, "--json", "--no-probe")
    assert [f["severity"] for f in _by_id(result, "CFG078")] == ["error"] * 3


# -- lint_agent.py / discover.py: AGT086, AGT087, AGT088 -------------------------


@pytest.mark.parametrize(
    "version, severities",
    [
        (None, ["error", "info"]),
        ("2.13.0", ["info", "info"]),
        ("2.14.0", ["error", "info"]),
        ("main", ["error", "info"]),
    ],
)
def test_lint_agt086(run_script, agent_dir, version, severities):
    result = run_script(
        LINT, agent_dir("enum_tool_args"), "--json", "--no-backend", *_version(version)
    )
    found = sorted(_by_id(result, "AGT086"), key=lambda f: f["locator"])
    assert sorted(f["severity"] for f in found) == sorted(severities)
    assert all(set(f) >= KEYS for f in found)
    route = next(f for f in found if "route_claim" in f["message"])
    assert route["locator"] == "line 51" and "category.value" in route["fix"]
    assert not any("check_category_limit" in f["message"] for f in found)
    assert result.returncode == (0 if version == "2.13.0" else 1)


@pytest.mark.parametrize(
    "version, severity",
    [
        (None, "info"),
        ("2.13.0", "warn"),
        ("2.14.0", "warn"),
        ("2.14.1", "warn"),
        ("2.14.9", "warn"),
        ("2.15.0", "info"),
        ("main", "info"),
    ],
)
def test_lint_agt087(run_script, agent_dir, version, severity):
    result = run_script(
        LINT, agent_dir("thinking_judged"), "--json", "--no-backend", *_version(version)
    )
    [finding] = _by_id(result, "AGT087")
    assert finding["severity"] == severity and set(finding) >= KEYS
    assert "test_config.json" in finding["message"] and "dd7161f7a" in finding["message"]


@pytest.mark.parametrize("version", [None, "2.13.0", "main"])
def test_lint_agt088(run_script, agent_dir, version):
    result = run_script(
        LINT, agent_dir("stale_markers"), "--json", "--no-backend", *_version(version)
    )
    found = _by_id(result, "AGT088")
    assert [f["locator"] for f in found] == ["line 24", "line 25", "line 9"]
    assert {f["severity"] for f in found} == {"info"}
    assert found[2]["path"].endswith("references/limits.md")
    assert result.returncode == 0


def test_lint_help_lists_the_new_ids(run_script):
    text = " ".join(run_script(LINT, "--help").stdout.split())
    assert "Fourteen dimensions:" in text
    for needle in ("AGT086", "AGT087", "AGT088", "include_thoughts=True", "StrEnum", "2.15 target"):
        assert needle in text, needle


@pytest.mark.parametrize(
    "name, fid, severities",
    [
        ("enum_tool_args", "AGT086", ["error", "info"]),
        ("thinking_judged", "AGT087", ["info"]),  # unprobed: the 2.15 target has dd7161f7a
        ("stale_markers", "AGT088", ["info", "info", "info"]),
    ],
)
def test_discover_surfaces_the_new_ids(run_script, agent_dir, name, fid, severities):
    result = run_script(DISCOVER, agent_dir(name), "--json", "--no-probe")
    assert sorted(f["severity"] for f in _by_id(result, fid)) == sorted(severities)


def test_discover_follows_the_probed_runner(run_script, agent_dir, fake_adk, monkeypatch):
    monkeypatch.setenv("FAKE_ADK_VERSION", "2.13.0")
    older = run_script(DISCOVER, agent_dir("enum_tool_args"), "--json")
    assert {f["severity"] for f in _by_id(older, "AGT086")} == {"info"}
    monkeypatch.setenv("FAKE_ADK_VERSION", "2.14.0")
    target = run_script(DISCOVER, agent_dir("enum_tool_args"), "--json")
    assert "error" in {f["severity"] for f in _by_id(target, "AGT086")}
    memory = run_script(DISCOVER, agent_dir("agent_tool_memory"), "--json")
    assert [f["severity"] for f in _by_id(memory, "AGT082")] == ["info"]


def test_the_arg_validation_flag_in_dotenv(run_script, agent_dir, tmp_path):
    project = tmp_path / "enum_tool_args"
    shutil.copytree(agent_dir("enum_tool_args"), project)
    dotenv = project / ("." + "env")
    dotenv.write_text("ADK_ENABLE_FUNCTION_TOOL_ARG_VALIDATION=1\n")
    result = run_script(LINT, project, "--json", "--no-backend", "--adk-version", "2.13.0")
    assert "error" in {f["severity"] for f in _by_id(result, "AGT086")}


@pytest.mark.parametrize(
    "name",
    [
        "flat_good",
        "recipes_good",
        "skilled_agent",
        "search_agent",
        "agent_tool_memory",
        "live_agent",
        "cached_agent",
        "wrapped_tools",
    ],
)
def test_other_fixtures_stay_clean(run_script, agent_dir, name):
    result = run_script(LINT, agent_dir(name), "--json", "--no-backend")
    assert not [
        f
        for f in json.loads(result.stdout)["findings"]
        if f["id"] in ("AGT086", "AGT087", "AGT088")
    ]


# -- run_evals.py -------------------------------------------------------------------


def test_dry_run_names_the_2_14_flags(run_script, agent_dir):
    result = run_script(
        RUN,
        agent_dir("recipes_good"),
        "--dry-run",
        "--num-runs",
        "3",
        "--parallelism",
        "2",
        "--print-detailed-results",
    )
    assert result.returncode == 0, result.stderr
    for line in result.stdout.strip().splitlines():
        assert "--num_runs=3" in line and "--parallelism=2" in line
        assert "--print_detailed_results" in line
    text = " ".join(result.stderr.split())
    assert "`adk eval --num_runs N` (--num-runs N here, 2.14.0 and later)" in text
    assert "fixed in 2.14.0 (`94eb6c4fc`)" in text
    assert "main after 2.13.0" not in text


def test_detailed_stays_an_alias(run_script, agent_dir):
    result = run_script(RUN, agent_dir("recipes_good"), "--dry-run", "--detailed")
    assert "--print_detailed_results" in result.stdout


def test_dry_run_refuses_new_flags_below_a_2_14_pin(run_script, agent_dir, tmp_path):
    project = tmp_path / "claims"
    shutil.copytree(agent_dir("recipes_good"), project)
    (project / "pyproject.toml").write_text(
        '[project]\nname = "claims"\nversion = "0.1.0"\n'
        'dependencies = ["google-adk[eval]>=2.13,<3"]\n'
    )
    result = run_script(RUN, project, "--dry-run", "--num-runs", "3")
    assert result.returncode == 2
    assert (
        "--num-runs needs ADK 2.14.0 or later and the project pins google-adk 2.13" in result.stderr
    )
    assert "use --runs N" in result.stderr
    assert run_script(RUN, project, "--dry-run", "--runs", "2").returncode == 0


@pytest.mark.parametrize(
    "flags, needle",
    [
        (("--num-runs", "3"), "`adk eval --num_runs` is new in 2.14.0"),
        (("--parallelism", "2"), "`adk eval --parallelism` is new in 2.14.0"),
        (("--storage", "file:///tmp/evals"), "a file:// storage URI is new in 2.14.0"),
    ],
)
def test_a_2_13_runner_refuses_the_new_flags(
    run_script, tmp_agent, fake_adk, monkeypatch, flags, needle
):
    monkeypatch.setenv("FAKE_ADK_VERSION", "2.13.0")
    agent = tmp_agent("recipes_good")
    result = run_script(RUN, agent, *flags, "--json")
    assert result.returncode == 2
    assert "the runner is ADK 2.13.0" in result.stderr and needle in result.stderr


def test_a_2_13_runner_keeps_detailed_results_and_gs_storage(
    run_script, tmp_agent, fake_adk, monkeypatch, tmp_path
):
    monkeypatch.setenv("FAKE_ADK_VERSION", "2.13.0")
    args_file = tmp_path / "args.json"
    monkeypatch.setenv("FAKE_ADK_ARGS_FILE", str(args_file))
    agent = tmp_agent("recipes_good")
    evalset = agent / "tests/eval/evalsets/happy.evalset.json"
    result = run_script(
        RUN,
        agent,
        "--evalset",
        evalset,
        "--print-detailed-results",
        "--storage",
        "gs://bucket/evals",
        "--json",
    )
    assert result.returncode == 0, result.stderr
    args = json.loads(args_file.read_text())
    assert "--print_detailed_results" in args and "--eval_storage_uri=gs://bucket/evals" in args


def test_a_2_14_runner_gets_the_flags(run_script, tmp_agent, fake_adk, monkeypatch, tmp_path):
    args_file = tmp_path / "args.json"
    monkeypatch.setenv("FAKE_ADK_ARGS_FILE", str(args_file))
    agent = tmp_agent("recipes_good")
    evalset = agent / "tests/eval/evalsets/happy.evalset.json"
    result = run_script(
        RUN, agent, "--evalset", evalset, "--num-runs", "3", "--parallelism", "2", "--json"
    )
    assert result.returncode == 0, result.stderr
    args = json.loads(args_file.read_text())
    assert "--num_runs=3" in args and "--parallelism=2" in args


@pytest.mark.parametrize("flag", ["--num-runs", "--parallelism"])
def test_values_below_one_are_refused(run_script, agent_dir, flag):
    result = run_script(RUN, agent_dir("recipes_good"), "--dry-run", flag, "0")
    assert result.returncode == 2 and "must be at least 1" in result.stderr


def test_run_evals_help_names_the_flags(run_script):
    text = " ".join(run_script(RUN, "--help").stdout.split())
    for needle in (
        "--num-runs",
        "--parallelism",
        "--print-detailed-results",
        "file://",
        "ADK_EVAL_STORAGE_URI",
        "through 2.13.0",
        "New in ADK 2.14.0",
    ):
        assert needle in text, needle


# -- check_env.py -------------------------------------------------------------------


def test_check_env_does_not_suggest_the_a2a_knob(run_script, agent_dir, fake_adk):
    text = run_script(CHECK_ENV, agent_dir("flat_good")).stdout
    [line] = [ln for ln in text.splitlines() if "optional knobs (unset)" in ln]
    assert "ADK_SUPPRESS_EXPERIMENTAL_FEATURE_WARNINGS" in line
    assert "ADK_SUPPRESS_A2A_EXPERIMENTAL_FEATURE_WARNINGS" not in line


def test_check_env_reports_the_a2a_knob_as_a_no_op(run_script, agent_dir, fake_adk, monkeypatch):
    monkeypatch.setenv("ADK_SUPPRESS_A2A_EXPERIMENTAL_FEATURE_WARNINGS", "1")
    payload = json.loads(run_script(CHECK_ENV, agent_dir("flat_good"), "--json").stdout)
    assert "ADK_SUPPRESS_A2A_EXPERIMENTAL_FEATURE_WARNINGS" in payload["knobs"]
    assert any("no-op from 2.14.0" in note for note in payload["notes"])
