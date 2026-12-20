"""Scripts for sync round 20: AGT095-AGT098 in lint_agent.py and discover.py,
EVS125 / EVS126 in validate_evalset.py and discovery, the EVS042 fix in
crosscheck_tools.py, the round-19 gate at 2.16.1, and the legacy migration
keeping seeded events. Round 21: those fixes ship in 2.17.0, so an unprobed run
takes the fixed branch and the live paths are pinned to 2.16.1."""

import json
import shutil
import textwrap

import pytest

LINT = "skills/agent-review/scripts/lint_agent.py"
DISCOVER = "skills/adk/scripts/discover.py"
VALIDATE = "skills/eval-review/scripts/validate_evalset.py"
CROSSCHECK = "skills/eval-review/scripts/crosscheck_tools.py"
MIGRATE = "skills/eval-create/scripts/migrate_legacy.py"
KEYS = {"id", "severity", "area", "message", "path", "fix", "source"}


def _by_id(result, fid):
    payload = json.loads(result.stdout)
    found = list(payload.get("findings") or [])
    for evalset in payload.get("evalsets") or []:
        found.extend(evalset.get("findings") or [])
    return [f for f in found if f["id"] == fid]


def _version(version):
    return ["--adk-version", version] if version else []


def _lint(run_script, path, version=None, *extra):
    return run_script(LINT, path, "--json", "--no-backend", *_version(version), *extra)


# -- the new AGT rules --------------------------------------------------------------------------

MATRIX = [
    # fixture, id, unprobed, 2.16.1, 2.17.0, main
    ("node_auth", "AGT095", ["error"] * 3, ["warn"] * 4, ["error"] * 3, ["error"] * 3),
    ("node_auth_ok", "AGT095", [], [], [], []),
    ("classifier_imports", "AGT096", *[["error"] * 2] * 4),
    ("classifier_args", "AGT097", ["error"], ["warn", "error", "warn"], ["error"], ["error"]),
    ("fail_open_gate", "AGT098", *[["info"] * 3] * 4),
    ("plugin_order", "AGT092", [], ["warn"], [], []),
    ("results_manager", "AGT094", ["info"] * 2, ["error"] * 2, ["info"] * 2, ["info"] * 2),
]


@pytest.mark.parametrize("column, version", list(enumerate([None, "2.16.1", "2.17.0", "main"])))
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


def test_lint_strict_fails_on_the_agt095_warning(run_script, agent_dir):
    result = _lint(run_script, agent_dir("node_auth"), "2.16.1", "--strict")
    assert result.returncode == 1
    assert _lint(run_script, agent_dir("node_auth"), "2.16.1").returncode == 0


def test_discover_reports_them(run_script, agent_dir, fixtures, monkeypatch):
    cases = {
        "node_auth": "AGT095",
        "classifier_imports": "AGT096",
        "classifier_args": "AGT097",
        "fail_open_gate": "AGT098",
    }
    for fixture, fid in cases.items():
        result = run_script(DISCOVER, agent_dir(fixture), "--json", "--no-probe")
        assert _by_id(result, fid), fixture
    monkeypatch.setenv("ADK_PYTHON", str(fixtures / "bin" / "fake_adk.py"))
    monkeypatch.setenv("FAKE_ADK_VERSION", "2.16.1")
    result = run_script(DISCOVER, agent_dir("node_auth"), "--json")
    assert [f["severity"] for f in _by_id(result, "AGT095")] == ["warn"] * 4
    assert "(runner 2.16.1)" in _by_id(result, "AGT095")[0]["message"]
    monkeypatch.delenv("FAKE_ADK_VERSION", raising=False)
    result = run_script(DISCOVER, agent_dir("node_auth"), "--json")
    assert [f["severity"] for f in _by_id(result, "AGT095")] == ["error"] * 3
    assert "(runner 2.17.1)" in _by_id(result, "AGT095")[0]["message"]
    monkeypatch.setenv("FAKE_ADK_VERSION", "main")
    result = run_script(DISCOVER, agent_dir("node_auth"), "--json")
    assert [f["severity"] for f in _by_id(result, "AGT095")] == ["error"] * 3
    assert [f["severity"] for f in _by_id(result, "AGT097")] == []
    result = run_script(DISCOVER, agent_dir("classifier_args"), "--json")
    assert [f["severity"] for f in _by_id(result, "AGT097")] == ["error"]


def test_lint_help_names_the_rules(run_script):
    text = " ".join(run_script(LINT, "--help").stdout.split())
    for needle in (
        "AGT095",
        "137176d22",
        "AGT096",
        "AGT097",
        "AGT098",
        "through 2.16.1",
        "2.16.1",
    ):
        assert needle in text, needle
    assert "2.16.0 bugs fixed on main" not in text


# -- EVS125 / EVS126 ----------------------------------------------------------------------------


def test_validate_reports_the_answer_key(run_script, fixtures):
    result = run_script(VALIDATE, fixtures / "evalsets" / "answer_key_state.evalset.json", "--json")
    [finding] = _by_id(result, "EVS125")
    assert finding["severity"] == "info" and "'ground_truth'" in finding["message"]
    assert "expected_delivery_date" not in finding["message"]


@pytest.mark.parametrize(
    "version, severity", [(None, "info"), ("2.16.1", "warn"), ("2.17.0", "info"), ("main", "info")]
)
def test_validate_reports_seeded_events(run_script, fixtures, version, severity):
    path = fixtures / "evalsets" / "session_events.evalset.json"
    result = run_script(VALIDATE, path, "--json", *_version(version))
    assert [f["severity"] for f in _by_id(result, "EVS126")] == [severity] * 2
    legacy = fixtures / "evalsets" / "session_events_legacy.test.json"
    result = run_script(VALIDATE, legacy, "--json", *_version(version))
    assert [f["severity"] for f in _by_id(result, "EVS126")] == [severity]


def test_discover_reports_seeded_events_with_the_probed_runner(
    run_script, agent_dir, fixtures, tmp_path, monkeypatch
):
    project = tmp_path / "flat_good"
    shutil.copytree(agent_dir("flat_good"), project)
    shutil.copy(fixtures / "evalsets" / "session_events.evalset.json", project)
    monkeypatch.setenv("ADK_PYTHON", str(fixtures / "bin" / "fake_adk.py"))
    monkeypatch.setenv("FAKE_ADK_VERSION", "2.16.1")
    result = run_script(DISCOVER, project, "--json")
    assert [f["severity"] for f in _by_id(result, "EVS126")] == ["warn", "warn"]
    monkeypatch.delenv("FAKE_ADK_VERSION", raising=False)
    result = run_script(DISCOVER, project, "--json")
    assert [f["severity"] for f in _by_id(result, "EVS126")] == ["info", "info"]
    monkeypatch.setenv("FAKE_ADK_VERSION", "main")
    result = run_script(DISCOVER, project, "--json")
    assert [f["severity"] for f in _by_id(result, "EVS126")] == ["info", "info"]


def test_migration_keeps_seeded_events_and_says_so(run_script, fixtures, tmp_path):
    source = tmp_path / "returns.test.json"
    shutil.copy(fixtures / "evalsets" / "session_events_legacy.test.json", source)
    result = run_script(MIGRATE, source, "--json", "--app-name", "orders")
    payload = json.loads(result.stdout)
    assert result.returncode == 0
    [note] = payload["notes"]
    assert "carried `initial_session.events` over as `session_input.events`" in note
    assert "'resume_return_legacy'" in note
    written = json.loads((tmp_path / "returns.evalset.json").read_text(encoding="utf-8"))
    assert len(written["eval_cases"][0]["session_input"]["events"]) == 2
    assert [f["id"] for f in payload["validation"]["findings"]] == ["EVS126"]
    text = run_script(MIGRATE, source, "--dry-run", "--app-name", "orders").stdout
    assert "note: carried `initial_session.events`" in text


# -- EVS042 ------------------------------------------------------------------------------------


def test_crosscheck_flags_both_required_shapes(run_script, tmp_path):
    agent = tmp_path / "orders"
    agent.mkdir()
    (agent / "__init__.py").write_text("from . import agent  # noqa: F401\n")
    (agent / "agent.py").write_text(
        textwrap.dedent(
            '''\
            from typing import Optional

            from google.adk.agents import LlmAgent
            from pydantic import BaseModel, Field


            class Req(BaseModel):
                order_id: str
                note: Optional[str]
                tag: Optional[str] = Field(default=None)


            def kw_only(order_id: str, *, region: str, rush: bool = False) -> dict:
                """Ships an order to a region."""
                return {}


            def submit(req: Req) -> dict:
                """Submits a request for an order."""
                return {}


            root_agent = LlmAgent(
                name="orders", model="gemini-flash-latest", instruction="Ship.", tools=[kw_only, submit]
            )
            '''
        )
    )
    turn = {
        "invocation_id": "i1",
        "user_content": {"role": "user", "parts": [{"text": "ship 42"}]},
        "final_response": {"role": "model", "parts": [{"text": "done"}]},
        "intermediate_data": {
            "tool_uses": [
                {"name": "kw_only", "args": {"order_id": "42"}},
                {"name": "submit", "args": {"req": {"order_id": "42"}}},
            ],
            "intermediate_responses": [],
        },
    }
    evalset = agent / "orders.evalset.json"
    evalset.write_text(
        json.dumps(
            {
                "eval_set_id": "orders",
                "eval_cases": [
                    {
                        "eval_id": "happy_ship",
                        "conversation": [turn],
                        "session_input": {"app_name": "orders", "user_id": "u", "state": {}},
                    }
                ],
            }
        )
    )
    result = run_script(CROSSCHECK, evalset, "--agent-dir", agent, "--json")
    messages = sorted(f["message"] for f in _by_id(result, "EVS042"))
    assert messages == [
        "'kw_only' requires 'region', which this call omits",
        "'submit' requires 'req.note', which this call omits",
    ]
