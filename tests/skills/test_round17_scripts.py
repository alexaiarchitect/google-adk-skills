"""Scripts for sync round 17: ENV016 (tabulate < 0.10 under `AgentEvaluator`'s
detail table) in discover.py, run_pytest_eval.py and check_env.py, never in
run_evals.py (`adk eval` has not used tabulate for its detail output since
2.12.0 and drops all-`None` columns before that); the templates' tabulate pin."""

import json

import pytest

DISCOVER = "skills/adk/scripts/discover.py"
PYTEST_EVAL = "skills/eval-run/scripts/run_pytest_eval.py"
RUN = "skills/eval-run/scripts/run_evals.py"
CHECK_ENV = "skills/adk/scripts/check_env.py"
KEYS = {"id", "severity", "area", "message", "path", "fix", "source"}


@pytest.fixture
def fake(fixtures, monkeypatch):
    monkeypatch.setenv("ADK_PYTHON", str(fixtures / "bin" / "fake_adk.py"))
    for name in (
        "FAKE_TABULATE",
        "FAKE_DETAIL_FIX",
        "FAKE_ADK_PYTEST_TABULATE_CRASH",
        "FAKE_ADK_PYTEST_RETURNCODE",
    ):
        monkeypatch.delenv(name, raising=False)
    # ENV016 fires only before 2.16.0; the fake's default (2.16.0) has the fix.
    monkeypatch.setenv("FAKE_ADK_VERSION", "2.15.1")
    return monkeypatch


def _env016(result):
    return [f for f in json.loads(result.stdout)["findings"] if f["id"] == "ENV016"]


@pytest.mark.parametrize(
    "agent, env, expected",
    [
        ("recipes_good", {"FAKE_TABULATE": "0.9.0"}, ["warn"]),
        ("recipes_good", {"FAKE_TABULATE": "0.9.0", "FAKE_DETAIL_FIX": "1"}, []),
        ("recipes_good", {"FAKE_TABULATE": "0.9.0", "FAKE_ADK_VERSION": "2.9.2"}, ["info"]),
        ("flat_good", {"FAKE_TABULATE": "0.9.0"}, ["info"]),
        ("recipes_good", {}, []),
        ("recipes_good", {"FAKE_TABULATE": "0.10.0"}, []),
        ("recipes_good", {"FAKE_TABULATE": ""}, []),
        ("recipes_good", {"FAKE_TABULATE": "0.9.0", "FAKE_ADK_VERSION": "main"}, []),
        ("recipes_good", {"FAKE_TABULATE": "0.9.0", "FAKE_ADK_VERSION": "2.16.0"}, []),
        (
            "recipes_good",
            {"FAKE_TABULATE": "0.9.0", "FAKE_ADK_VERSION": "2.16.0", "FAKE_DETAIL_FIX": "0"},
            [],
        ),
    ],
    ids=[
        "warn",
        "fix",
        "2.9.2-info",
        "no-pytest-info",
        "default",
        "0.10",
        "absent",
        "main",
        "2.16.0",
        "2.16.0-no-marker",
    ],
)
def test_discover_env016_matrix(run_script, agent_dir, fake, agent, env, expected):
    for key, value in env.items():
        fake.setenv(key, value)
    result = run_script(DISCOVER, agent_dir(agent), "--json")
    found = _env016(result)
    assert [f["severity"] for f in found] == expected, result.stderr
    for finding in found:
        assert set(finding) >= KEYS - {"path"} and finding["area"] == "environment"
        assert "`TypeError: NoneType takes no arguments`" in finding["message"]
        assert finding["fix"].startswith(
            "pip install 'tabulate>=0.10' (0.10.0 was released 2026-03-04) in the runner's environment"
        )
        assert "`0cbbe7ca4`" in finding["fix"]
    if expected == ["warn"]:
        assert found[0]["path"].endswith("test_eval.py")


def test_discover_no_probe_is_silent(run_script, agent_dir, fake):
    fake.setenv("FAKE_TABULATE", "0.9.0")
    assert _env016(run_script(DISCOVER, agent_dir("recipes_good"), "--json", "--no-probe")) == []


def test_run_pytest_eval_warns_before_running(run_script, tmp_agent, fake):
    fake.setenv("FAKE_TABULATE", "0.9.0")
    result = run_script(PYTEST_EVAL, tmp_agent("recipes_good"))
    assert result.returncode == 0, result.combined
    assert (
        "warning: ENV016 tabulate 0.9.0 in the runner's environment (ADK 2.15.1)" in result.stderr
    )
    assert "  fix: pip install 'tabulate>=0.10'" in result.stderr


def test_run_pytest_eval_notes_on_2_9(run_script, tmp_agent, fake):
    fake.setenv("FAKE_TABULATE", "0.9.0")
    fake.setenv("FAKE_ADK_VERSION", "2.9.2")
    result = run_script(PYTEST_EVAL, tmp_agent("recipes_good"))
    assert "note: ENV016 tabulate 0.9.0" in result.stderr
    assert "warning: ENV016" not in result.stderr


@pytest.mark.parametrize("env", [{}, {"FAKE_TABULATE": "0.9.0", "FAKE_DETAIL_FIX": "1"}])
def test_run_pytest_eval_silent(run_script, tmp_agent, fake, env):
    for key, value in env.items():
        fake.setenv(key, value)
    result = run_script(PYTEST_EVAL, tmp_agent("recipes_good"))
    assert result.returncode == 0 and "ENV016" not in result.combined


def test_run_pytest_eval_diagnoses_the_crash_and_keeps_pytest_exit_code(
    run_script, tmp_agent, fake
):
    fake.setenv("FAKE_ADK_PYTEST_TABULATE_CRASH", "1")
    fake.setenv("FAKE_ADK_PYTEST_RETURNCODE", "1")
    result = run_script(PYTEST_EVAL, tmp_agent("recipes_good"))
    assert result.returncode == 1
    assert (
        "note: ENV016 the `TypeError: NoneType takes no arguments` above comes from "
        "tabulate < 0.10" in result.stderr
    )


@pytest.mark.parametrize(
    "extra", [["--dry-run"], ["--dry-run", "--detailed"], ["--dry-run", "--print-detailed-results"]]
)
def test_run_evals_never_mentions_env016(run_script, agent_dir, fake, extra):
    fake.setenv("FAKE_TABULATE", "0.9.0")
    result = run_script(RUN, agent_dir("recipes_good"), *extra)
    assert result.returncode == 0, result.combined
    assert "ENV016" not in result.combined and "tabulate" not in result.combined


def test_check_env_reports_tabulate(run_script, agent_dir, fake):
    fake.setenv("FAKE_TABULATE", "0.9.0")
    payload = json.loads(run_script(CHECK_ENV, agent_dir("recipes_good"), "--json").stdout)
    assert payload["runner"]["tabulate_version"] == "0.9.0"
    assert payload["runner"]["detail_table_fixed"] is False
    assert any(n.startswith("ENV016 tabulate 0.9.0") for n in payload["notes"])
    fake.setenv("FAKE_TABULATE", "0.10.0")
    payload = json.loads(run_script(CHECK_ENV, agent_dir("recipes_good"), "--json").stdout)
    assert not any("ENV016" in n for n in payload["notes"])


# -- templates ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "template",
    [
        "skills/eval-run/assets/templates/test_eval.py.tmpl",
        "skills/agent-create/assets/templates/recipes/tests/eval/test_eval.py.tmpl",
    ],
)
def test_test_eval_template_keeps_the_table_and_names_tabulate(plugin_root, template):
    text = (plugin_root / template).read_text(encoding="utf-8")
    assert "print_detailed_results=True," in text
    assert (
        "# Needs tabulate>=0.10 on ADK 2.10.0-2.15.1, or this table raises TypeError "
        "(ENV016)." in text
    )


def test_recipes_dependencies_pin_tabulate(plugin_root):
    base = plugin_root / "skills/agent-create/assets/templates/recipes"
    assert '"tabulate>=0.10",' in (base / "pyproject.toml.tmpl").read_text(encoding="utf-8")
    assert '"google-adk[eval]>=2.17.1,<3" "tabulate>=0.10" pytest' in (
        base / "README.md.tmpl"
    ).read_text(encoding="utf-8")
