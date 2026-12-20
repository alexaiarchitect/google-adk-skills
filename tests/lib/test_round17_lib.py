"""Rules for sync round 17 (no new ADK release; main `a7a1f24f5` reads 2.15.1).

New: ENV016, `AgentEvaluator`'s detail table with tabulate older than 0.10.
`_print_details` (`evaluation/agent_evaluator.py`, `maxcolwidths=25`) hands
tabulate a column of `None` cells, and tabulate 0.9.0 raises `TypeError:
NoneType takes no arguments`. From 2.10.0 (`2d428ead3`) every run has such a
column (the efficiency metrics have no threshold); on 2.9.x only a metric that
scores no invocation does. `0cbbe7ca4` fixes it (main then, released in
2.16.0). The runner probe now also reports the installed tabulate and whether
the source carries the fix.
"""

import sys
from pathlib import Path

import pytest
from adk_skills.discover import Discovery
from adk_skills.env import (
    _RUNNER_PROBE,
    DETAIL_TABLE_EVERY_RUN_SINCE,
    DETAIL_TABLE_FIX_SINCE,
    ENV016_SOURCE,
    TABULATE_FIXED,
    RunnerSpec,
    _has_adk,
    _probe_runner,
    detail_table_crash_finding,
    parse_runner_probe,
    resolve_runner,
    tabulate_is_old,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
FAKE = FIXTURES / "bin" / "fake_adk.py"
TYPE_ERROR = "`TypeError: NoneType takes no arguments`"


def _runner(version="2.15.1", tabulate="0.9.0", fixed=False, kind="venv", verified=True):
    return RunnerSpec(
        kind=kind,
        argv=["/p/.venv/bin/python"],
        source="/p/.venv/bin/python",
        adk_version=version,
        verified=verified,
        tabulate_version=tabulate,
        detail_table_fixed=fixed,
    )


# -- the probe parser ----------------------------------------------------------------------


def test_parse_three_lines():
    probe = parse_runner_probe("2.15.1\ntabulate=0.9.0\ndetail_fix=0\n")
    assert (probe.adk_version, probe.tabulate_version, probe.detail_table_fixed) == (
        "2.15.1",
        "0.9.0",
        False,
    )
    assert parse_runner_probe("2.15.1\ntabulate=0.10.0\ndetail_fix=1").detail_table_fixed is True


def test_parse_tolerates_a_one_line_answer():
    probe = parse_runner_probe("2.15.1\n")
    assert (probe.adk_version, probe.tabulate_version, probe.detail_table_fixed) == (
        "2.15.1",
        None,
        None,
    )


def test_parse_empty_values_mean_unknown():
    probe = parse_runner_probe("2.13.0\ntabulate=\ndetail_fix=\n")
    assert (probe.adk_version, probe.tabulate_version, probe.detail_table_fixed) == (
        "2.13.0",
        None,
        None,
    )


def test_parse_skips_a_stray_print_before_the_version():
    probe = parse_runner_probe("hello from an import\n2.15.1\ntabulate=0.10.0\ndetail_fix=0\n")
    assert probe.adk_version == "2.15.1" and probe.tabulate_version == "0.10.0"
    assert parse_runner_probe("").adk_version is None


def test_probe_code_is_one_interpreter_start_and_compiles():
    compile(_RUNNER_PROBE, "<probe>", "exec")
    assert _RUNNER_PROBE.splitlines()[1] == "print(a.version.__version__)"
    assert "threshold if threshold is not None else" in _RUNNER_PROBE


def _fake_adk_package(root: Path, *, fixed: bool, tabulate: str | None) -> Path:
    """A `google.adk` with a version and an `agent_evaluator.py`, and optionally a
    tabulate dist-info, ahead of everything else on PYTHONPATH."""
    adk = root / "google" / "adk"
    (adk / "evaluation").mkdir(parents=True)
    (adk / "__init__.py").write_text("from . import version\n")
    (adk / "version.py").write_text('__version__ = "2.15.1"\n')
    line = (
        '"threshold": threshold if threshold is not None else "",'
        if fixed
        else '"threshold": threshold,'
    )
    (adk / "evaluation" / "agent_evaluator.py").write_text(f"# {line}\n")
    if tabulate:
        info = root / f"tabulate-{tabulate}.dist-info"
        info.mkdir()
        (info / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: tabulate\nVersion: {tabulate}\n"
        )
    return root


@pytest.mark.parametrize("fixed", [False, True])
def test_the_real_probe_reads_tabulate_and_the_marker(tmp_path, monkeypatch, fixed):
    root = _fake_adk_package(tmp_path, fixed=fixed, tabulate="0.9.0")
    monkeypatch.setenv("PYTHONPATH", str(root))
    probe = _probe_runner([sys.executable])
    assert probe is not None
    assert probe.adk_version == "2.15.1"
    assert probe.tabulate_version == "0.9.0", "a PYTHONPATH shadow counts"
    assert probe.detail_table_fixed is fixed
    assert _has_adk([sys.executable]) == "2.15.1", "callers of _has_adk still get the version"


def test_the_real_probe_survives_a_missing_source_file(tmp_path, monkeypatch):
    root = _fake_adk_package(tmp_path, fixed=False, tabulate="0.9.0")
    (root / "google" / "adk" / "evaluation" / "agent_evaluator.py").unlink()
    monkeypatch.setenv("PYTHONPATH", str(root))
    probe = _probe_runner([sys.executable])
    assert probe.adk_version == "2.15.1" and probe.detail_table_fixed is None


def test_the_fake_runner_reports_tabulate_and_the_fix(monkeypatch):
    monkeypatch.setenv("ADK_PYTHON", str(FAKE))
    monkeypatch.delenv("FAKE_TABULATE", raising=False)
    monkeypatch.delenv("FAKE_DETAIL_FIX", raising=False)
    runner = resolve_runner(FIXTURES / "agents" / "flat_good")
    assert (runner.adk_version, runner.tabulate_version, runner.detail_table_fixed) == (
        "2.17.1",
        "0.10.0",
        True,
    ), "defaults keep every earlier expectation silent; 2.16.0 and later carry the fix"
    data = runner.to_dict()
    assert data["tabulate_version"] == "0.10.0" and data["detail_table_fixed"] is True
    monkeypatch.setenv("FAKE_ADK_VERSION", "2.15.1")
    runner = resolve_runner(FIXTURES / "agents" / "flat_good")
    assert runner.detail_table_fixed is False, "the fake's fix default follows its version"
    monkeypatch.setenv("FAKE_ADK_VERSION", "main")
    assert resolve_runner(FIXTURES / "agents" / "flat_good").detail_table_fixed is True
    monkeypatch.setenv("FAKE_ADK_VERSION", "2.15.1")
    monkeypatch.setenv("FAKE_TABULATE", "0.9.0")
    monkeypatch.setenv("FAKE_DETAIL_FIX", "1")
    runner = resolve_runner(FIXTURES / "agents" / "flat_good")
    assert (runner.tabulate_version, runner.detail_table_fixed) == ("0.9.0", True)
    monkeypatch.setenv("FAKE_TABULATE", "")
    assert resolve_runner(FIXTURES / "agents" / "flat_good").tabulate_version is None


def test_the_unprobed_runner_knows_nothing(monkeypatch):
    monkeypatch.setenv("ADK_PYTHON", str(FAKE))
    runner = resolve_runner(FIXTURES / "agents" / "flat_good", probe=False)
    assert runner.tabulate_version is None and runner.detail_table_fixed is None


# -- tabulate versions ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "version, old",
    [
        ("0.9.0", True),
        ("0.9", True),
        ("0.8.10", True),
        ("0.10.0", False),
        ("0.10", False),
        ("0.11.2", False),
        ("1.0", False),
        (None, False),
        ("", False),
        ("dev", False),
    ],
)
def test_tabulate_is_old(version, old):
    assert tabulate_is_old(version) is old


def test_gates():
    assert TABULATE_FIXED == "0.10"
    assert DETAIL_TABLE_EVERY_RUN_SINCE == "2.10.0"
    assert DETAIL_TABLE_FIX_SINCE == "2.16.0"


# -- ENV016 severities ------------------------------------------------------------------------


@pytest.mark.parametrize("version", ["2.10.0", "2.13.0", "2.14.1", "2.15.0", "2.15.1"])
def test_warn_on_2_10_through_2_15_1_with_a_pytest_suite(version):
    finding = detail_table_crash_finding(
        _runner(version), has_pytest_evals=True, path="tests/eval/test_eval.py"
    )
    assert finding["id"] == "ENV016" and finding["severity"] == "warn"
    assert finding["area"] == "environment" and finding["path"] == "tests/eval/test_eval.py"
    message = finding["message"]
    assert message.startswith(f"tabulate 0.9.0 in the runner's environment (ADK {version}): ")
    assert TYPE_ERROR in message
    assert "`AssertionError`" in message and "`output_file` CSV is not written" in message
    assert "on every run since 2.10.0 (`2d428ead3`)" in message
    assert message.endswith("`adk eval` is not affected")
    assert finding["fix"] == (
        "pip install 'tabulate>=0.10' (0.10.0 was released 2026-03-04) in the runner's environment: "
        "`/p/.venv/bin/python -m pip install 'tabulate>=0.10'`, or pass "
        "`print_detailed_results=False` to `AgentEvaluator.evaluate` / `evaluate_eval_set` "
        "until the runner is 2.16.0 (`0cbbe7ca4`)"
    )
    assert finding["source"] == ENV016_SOURCE


def test_running_the_suite_always_warns():
    finding = detail_table_crash_finding(_runner(), has_pytest_evals=False, running=True)
    assert finding["severity"] == "warn"


def test_info_without_a_pytest_suite():
    finding = detail_table_crash_finding(_runner(), has_pytest_evals=False)
    assert finding["severity"] == "info"
    assert "no pytest eval suite yet" in finding["message"]


@pytest.mark.parametrize("running", [False, True])
def test_info_on_2_9(running):
    finding = detail_table_crash_finding(_runner("2.9.2"), has_pytest_evals=True, running=running)
    assert finding["severity"] == "info"
    assert "when a metric produces no score for any invocation" in finding["message"]
    assert "from 2.10.0 (`2d428ead3`) every run hits it" in finding["message"]


@pytest.mark.parametrize(
    "runner",
    [
        _runner(tabulate="0.10.0"),
        _runner(tabulate=None),
        _runner(fixed=True),
        _runner(version="main"),
        _runner(version="2.16.0"),
        _runner(version="2.16.1"),
        _runner(version="2.16.0.dev1"),
        _runner(verified=False),
        _runner(kind="uv"),
        _runner(version=None),
        None,
    ],
    ids=[
        "tabulate-0.10",
        "no-tabulate",
        "fix-present",
        "main",
        "2.16.0",
        "2.16.1",
        "dev",
        "unprobed",
        "uv",
        "no-version",
        "no-runner",
    ],
)
def test_silent(runner):
    assert detail_table_crash_finding(runner, has_pytest_evals=True, running=True) is None


def test_unknown_marker_falls_back_to_the_version():
    assert (
        detail_table_crash_finding(_runner(fixed=None), has_pytest_evals=True)["severity"] == "warn"
    )
    assert detail_table_crash_finding(_runner("main", fixed=None), has_pytest_evals=True) is None


def test_no_runner_argv_drops_the_command():
    runner = _runner()
    runner.argv = []
    finding = detail_table_crash_finding(runner, has_pytest_evals=True)
    assert finding["fix"].startswith(
        "pip install 'tabulate>=0.10' (0.10.0 was released 2026-03-04) in the runner's environment, or pass"
    )


# -- discovery ----------------------------------------------------------------------------------


@pytest.fixture
def fake_env(monkeypatch):
    monkeypatch.setenv("ADK_PYTHON", str(FAKE))
    for name in ("FAKE_TABULATE", "FAKE_DETAIL_FIX"):
        monkeypatch.delenv(name, raising=False)
    # ENV016 fires only before 2.16.0; the fake's default (2.16.0) has the fix.
    monkeypatch.setenv("FAKE_ADK_VERSION", "2.15.1")
    return monkeypatch


def _env016(agent):
    report = Discovery(FIXTURES / "agents" / agent, focus=("env", "layout")).report()
    return [f for f in report.findings if f.id == "ENV016"]


def test_discovery_warns_on_a_pytest_project(fake_env):
    fake_env.setenv("FAKE_TABULATE", "0.9.0")
    found = _env016("recipes_good")
    assert [f.severity for f in found] == ["warn"]
    assert found[0].path.endswith("test_eval.py")


def test_discovery_info_without_pytest_files(fake_env):
    fake_env.setenv("FAKE_TABULATE", "0.9.0")
    assert [f.severity for f in _env016("flat_good")] == ["info"]


def test_discovery_info_on_2_9(fake_env):
    fake_env.setenv("FAKE_TABULATE", "0.9.0")
    fake_env.setenv("FAKE_ADK_VERSION", "2.9.2")
    assert [f.severity for f in _env016("recipes_good")] == ["info"]


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"FAKE_TABULATE": "0.9.0", "FAKE_DETAIL_FIX": "1"},
        {"FAKE_TABULATE": "0.9.0", "FAKE_ADK_VERSION": "main"},
        {"FAKE_TABULATE": ""},
    ],
    ids=["defaults", "fix", "main", "no-tabulate"],
)
def test_discovery_silent(fake_env, env):
    for key, value in env.items():
        fake_env.setenv(key, value)
    assert _env016("recipes_good") == []


@pytest.mark.parametrize("fix", ["", "0"], ids=["fake-default", "no-marker"])
def test_discovery_silent_on_2_16_0(fake_env, fix):
    fake_env.setenv("FAKE_TABULATE", "0.9.0")
    fake_env.setenv("FAKE_ADK_VERSION", "2.16.0")
    if fix:
        fake_env.setenv("FAKE_DETAIL_FIX", fix)
    assert _env016("recipes_good") == []


def test_discovery_unprobed_is_silent(fake_env):
    fake_env.setenv("FAKE_TABULATE", "0.9.0")
    report = Discovery(
        FIXTURES / "agents" / "recipes_good", focus=("env",), probe_runner=False
    ).report()
    assert not [f for f in report.findings if f.id == "ENV016"]
