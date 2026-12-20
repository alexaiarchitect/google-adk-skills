"""Rules for sync round 20 (ADK 2.16.1, released 2026-12-10).

2.16.1 is 2.16.0 plus three Live / GoogleApiToolset fixes, so the round-19 bugs
(AGT092-AGT094) stay live through it and their gate moves to 2.16.2; main still
reads 2.16.1 in version.py. New: AGT095 (`auth_config` dropped by `node()` /
`build_node()` for something that is already a node, `137176d22`), AGT096
(classifiers taken from `google.adk.labs.classifiers`), AGT097 (classifier
arguments that exist only on main), AGT098 (a gate that fails open, heuristic),
EVS125 (session state named like the answer, heuristic) and EVS126
(`session_input.events`, ignored through 2.16.1, `9101195ae`). EVS042 now sees a
keyword-only parameter without a default and a pydantic `Optional[...]` field
without one.

Round 21: every one of those fixes ships in 2.17.0, so the gate is 2.17.0 and an
unprobed runner (the 2.17 target) takes the fixed branch; the live paths are
pinned to an explicit 2.16.1."""

import json
import textwrap
from pathlib import Path

import pytest
from adk_skills.evalset import (
    LoadedEvalSet,
    answer_key_name,
    load_evalset,
    migrate_legacy,
    validate_evalset,
)
from adk_skills.tools_ast import (
    CLASSIFIER_EXTRA_FIX,
    CLASSIFIER_QUESTIONS_FIX,
    DECISIONS_ARGS_FIX,
    FAIL_OPEN_CALLBACK_FIX,
    FAIL_OPEN_CONFIRM_FIX,
    LIVE_2_16_BUGS_FIXED_SINCE,
    NODE_AUTH_FIX,
    classifier_argument_findings,
    classifier_import_findings,
    eval_results_manager_findings,
    extract_module,
    fail_open_gate_findings,
    node_auth_findings,
    plugin_order_findings,
    tool_param_constraints,
    workflow_graph_findings,
)

PLUGIN_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = PLUGIN_ROOT / "tests" / "fixtures"
AGENTS = FIXTURES / "agents"
EVALSETS = FIXTURES / "evalsets"
#: Runners that have the bugs main fixed after 2.16.1 (None = unprobed).
LIVE = ["2.16.1", "2.16.2", "2.16", "2.16.0", "2.15.1"]
#: Runners that have them fixed: the next patch, a later minor, an unparsable `main`.
FIXED = [None, "2.17.0", "2.17", "2.17.1", "main", "ca937f769"]
OWN = {"node_auth", "classifier_args", "classifier_imports", "fail_open_gate"}


def _project(tmp_path, **files):
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))
    return extract_module(tmp_path)


# -- the gate for the round-19 bugs ---------------------------------------------------------


def test_the_gate_moves_to_2_17_0():
    assert LIVE_2_16_BUGS_FIXED_SINCE == "2.17.0"


@pytest.mark.parametrize("version", ["2.16.1", "2.16.0"])
def test_round_19_bugs_are_reported_on_2_16_1_as_on_2_16_0(version):
    [agt092] = plugin_order_findings(extract_module(AGENTS / "plugin_order"), adk_version=version)
    assert agt092.severity == "warn" and "through ADK 2.16.1" in agt092.message
    assert "`372c89a1a` (ADK 2.17.0)" in agt092.message
    agt093 = workflow_graph_findings(
        extract_module(AGENTS / "workflow_graph_nested"), adk_version=version
    )
    assert [f.severity for f in agt093] == ["warn", "warn", "info"]
    assert "taken as given through ADK 2.16.1" in agt093[0].message
    files = [str(p) for p in (AGENTS / "results_manager").rglob("*.py")]
    agt094 = eval_results_manager_findings(files, adk_version=version)
    assert [f.severity for f in agt094] == ["error", "error"]
    assert "ADK 2.15.0-2.16.1 pass that keyword" in agt094[0].message


@pytest.mark.parametrize("version", ["2.17.0", None])
def test_round_19_bugs_count_as_fixed_from_2_17_0(version):
    assert plugin_order_findings(extract_module(AGENTS / "plugin_order"), adk_version=version) == []
    found = workflow_graph_findings(
        extract_module(AGENTS / "workflow_graph_nested"), adk_version=version
    )
    assert [f.severity for f in found] == ["info"] * 3
    assert "(ADK 2.17.0)" in found[0].message


def test_the_fake_runner_reports_2_17_1():
    text = (FIXTURES / "bin" / "fake_adk.py").read_text(encoding="utf-8")
    assert 'os.environ.get("FAKE_ADK_VERSION", "2.17.1")' in text


# -- AGT095 -----------------------------------------------------------------------------------


def _agt095(path, version=None):
    return node_auth_findings(extract_module(path), adk_version=version)


@pytest.mark.parametrize("version", [*LIVE, "2.9.2"])
def test_agt095_warns_through_2_16_1(version):
    found = _agt095(AGENTS / "node_auth", version)
    assert [(f.severity, f.locator) for f in found] == [
        ("warn", "line 50"),
        ("warn", "line 51"),
        ("warn", "line 52"),
        ("warn", "line 53"),
    ]
    runner = version or "not probed, so written for the 2.17 target"
    for finding in found:
        assert finding.id == "AGT095" and finding.area == "agent" and finding.fix == NODE_AUTH_FIX
        assert "dropped without an error" in finding.message
        assert "runs without asking for credentials" in finding.message
        assert "`137176d22` (ADK 2.17.0)" in finding.message
        assert finding.message.endswith(f"(runner {runner})")
    assert found[0].message.startswith(
        "`node(export_node, auth_config=...)` wraps `export_node` (a FunctionNode)"
    )
    assert "the `@node` function `sign_export`" in found[1].message
    assert "`reviewer` (an `LlmAgent`)" in found[2].message
    assert found[3].message.startswith("`build_node(rate_tool, auth_config=...)`")
    assert "keeps it only with `rerun_on_resume=True`" in found[0].message
    assert "raises `WorkflowConfigurationError` for it" in found[2].message


@pytest.mark.parametrize("version", FIXED)
def test_agt095_errors_where_main_raises(version):
    found = _agt095(AGENTS / "node_auth", version)
    assert [(f.severity, f.locator) for f in found] == [
        ("error", "line 50"),
        ("error", "line 52"),
        ("error", "line 53"),
    ], "the @node function reruns on resume, so main keeps its config"
    assert "FunctionNode with auth_config requires rerun_on_resume=True" in found[0].message
    assert "auth_config is only supported on FunctionNode, got LlmAgent." in found[1].message
    assert (
        "auth_config is only supported for FunctionNode or callable functions, got FunctionTool."
        in found[2].message
    )


@pytest.mark.parametrize("version", [*LIVE, *FIXED])
def test_agt095_ok_fixture_is_silent(version):
    assert _agt095(AGENTS / "node_auth_ok", version) == []


_NODE_HEADER = """\
from google.adk.agents import LlmAgent
from google.adk.workflow import FunctionNode, node

cfg = object()


def step(node_input: str) -> str:
    return node_input
"""


@pytest.mark.parametrize(
    "body, live, fixed",
    [
        # a plain function is the documented way: never
        ("n = node(step, auth_config=cfg)\n", [], []),
        ("n = node(step, auth_config=cfg, rerun_on_resume=True)\n", [], []),
        # a FunctionNode that reruns on resume keeps it on main
        (
            "n = node(FunctionNode(func=step, rerun_on_resume=True), auth_config=cfg)\n",
            ["warn"],
            [],
        ),
        (
            "f = FunctionNode(func=step)\nn = node(f, auth_config=cfg, rerun_on_resume=True)\n",
            ["warn"],
            [],
        ),
        (
            "f = FunctionNode(func=step)\nn = node(f, auth_config=cfg, rerun_on_resume=False)\n",
            ["warn"],
            ["error"],
        ),
        (
            "f = FunctionNode(func=step, rerun_on_resume=flag())\nn = node(f, auth_config=cfg)\n",
            ["warn"],
            [],
        ),
        # the node already has its own config: left alone
        (
            (
                "f = FunctionNode(func=step, auth_config=cfg, rerun_on_resume=True)\n"
                "n = node(f, auth_config=cfg)\n"
            ),
            [],
            [],
        ),
        ("n = node(FunctionNode(func=step), auth_config=None)\n", [], []),
        # an agent, also behind node(), and a project subclass
        (
            "a = LlmAgent(name='a', model='m')\nn = node(node(a), auth_config=cfg)\n",
            ["warn"],
            ["error"],
        ),
        (
            "class Mine(LlmAgent):\n    pass\n\nn = node(Mine(name='a'), auth_config=cfg)\n",
            ["warn"],
            ["error"],
        ),
        # node() of a plain function is a FunctionNode
        ("f = node(step)\nn = node(f, auth_config=cfg)\n", ["warn"], ["error"]),
        ("f = node(step, require_confirmation=True)\nn = node(f, auth_config=cfg)\n", ["warn"], []),
        # unresolved: a parameter, a call result, an unknown class
        ("def build(x):\n    return node(x, auth_config=cfg)\n", [], []),
        ("n = node(make(), auth_config=cfg)\n", [], []),
        ("from mylib import Thing\nn = node(Thing(), auth_config=cfg)\n", [], []),
    ],
)
def test_agt095_shapes(tmp_path, body, live, fixed):
    facts = _project(tmp_path, **{"agent.py": _NODE_HEADER + body})
    assert [f.severity for f in node_auth_findings(facts, adk_version="2.16.1")] == live
    assert [f.severity for f in node_auth_findings(facts, adk_version="main")] == fixed


def test_agt095_error_names_the_subclass(tmp_path):
    body = "class Mine(LlmAgent):\n    pass\n\nn = node(Mine(name='a'), auth_config=cfg)\n"
    facts = _project(tmp_path, **{"agent.py": _NODE_HEADER + body})
    [finding] = node_auth_findings(facts, adk_version="main")
    assert "got Mine." in finding.message


def test_agt095_ignores_a_project_node_function(tmp_path):
    facts = _project(
        tmp_path,
        **{
            "agent.py": """\
            from google.adk.agents import LlmAgent

            def node(x, auth_config=None):
                return x

            a = LlmAgent(name="a", model="m")
            n = node(a, auth_config=object())
            """
        },
    )
    assert node_auth_findings(facts) == []
    assert node_auth_findings(facts, adk_version="2.16.1") == []


# -- AGT096 -----------------------------------------------------------------------------------


def test_agt096_reports_the_import_and_the_attribute():
    found = classifier_import_findings(extract_module(AGENTS / "classifier_imports"))
    assert [(f.id, f.severity, f.locator) for f in found] == [
        ("AGT096", "error", "line 12"),
        ("AGT096", "error", "line 21"),
    ]
    first, second = found
    assert "raises `ImportError`" in first.message
    assert "`google.adk.integrations.openai` (from ADK 2.14.0)" in first.message
    assert first.fix == "`from google.adk.integrations.openai import OpenAIDecisionsClassifier`"
    assert "raises `AttributeError`" in second.message
    assert "`google.adk.integrations.typesafe` (from ADK 2.13.0)" in second.message


@pytest.mark.parametrize(
    "source, count",
    [
        ("import google.adk.labs.classifiers as c\nx = c.OpenAIDecisionsClassifier\n", 1),
        (
            (
                "import google.adk.labs.classifiers\n"
                "x = google.adk.labs.classifiers.TypesafeClassifier\n"
            ),
            1,
        ),
        ("from google.adk.labs.classifiers import TypesafeClassifier as T\n", 1),
        ("from google.adk.labs.classifiers import GeminiDecisionsClassifier, LlmClassifier\n", 0),
        ("from google.adk.integrations.openai import OpenAIDecisionsClassifier\n", 0),
        ("from .labs.classifiers import TypesafeClassifier\n", 0),
        ("from mylib import classifiers\nx = classifiers.TypesafeClassifier\n", 0),
    ],
)
def test_agt096_shapes(tmp_path, source, count):
    facts = _project(tmp_path, **{"agent.py": source})
    assert len(classifier_import_findings(facts)) == count


# -- AGT097 -----------------------------------------------------------------------------------


def _agt097(path, version=None):
    return classifier_argument_findings(extract_module(path), adk_version=version)


@pytest.mark.parametrize("version", ["2.16.1", "2.16.0"])
def test_agt097_through_2_16_1(version):
    found = _agt097(AGENTS / "classifier_args", version)
    assert [(f.severity, f.locator) for f in found] == [
        ("warn", "line 17"),
        ("error", "line 26"),
        ("warn", "line 32"),
    ]
    decisions, triage, routed = found
    assert all(f.id == "AGT097" and f.area == "agent" for f in found)
    assert decisions.message.startswith(
        "`GeminiDecisionsClassifier(...)` passes `vertexai=`, `project=`, `location=`, which "
        "exist only from ADK 2.17.0 (`72988bf4b`)"
    )
    assert "still calls the Gemini Developer API" in decisions.message
    assert decisions.fix == DECISIONS_ARGS_FIX
    assert "question Field required" in triage.message and "`2b46f6625`" in triage.message
    assert triage.fix == CLASSIFIER_QUESTIONS_FIX
    assert "which exists only from ADK 2.17.0" in routed.message
    assert "asks only `question=`" in routed.message and routed.fix == CLASSIFIER_EXTRA_FIX
    runner = version or "not probed, so written for the 2.17 target"
    assert all(f.message.endswith(f"(runner {runner})") for f in found)


def test_agt097_on_releases_without_the_classes():
    found = _agt097(AGENTS / "classifier_args", "2.15.0")
    assert [f.severity for f in found] == ["warn", "error", "warn"]
    assert "has no `GeminiDecisionsClassifier` at all" in found[0].message
    found = _agt097(AGENTS / "classifier_args", "2.12.0")
    assert [f.severity for f in found] == ["warn", "warn", "warn"]
    assert "first shipped in 2.13.0" in found[1].message


@pytest.mark.parametrize("version", FIXED)
def test_agt097_on_main_reports_only_what_raises(version):
    [finding] = _agt097(AGENTS / "classifier_args", version)
    assert (finding.severity, finding.locator) == ("error", "line 32")
    assert (
        "next to `question=`" in finding.message and "raises `ValidationError`" in finding.message
    )


_CLASSIFIER_HEADER = """\
from google.adk.labs.classifiers import ClassifierNode, GeminiDecisionsClassifier

q = object()
c = object()
"""


@pytest.mark.parametrize(
    "body, live, fixed",
    [
        ("n = ClassifierNode(name='n', classifier=c, question=q)\n", [], []),
        (
            "n = ClassifierNode(name='n', classifier=c, question=q, questions={'a': q})\n",
            ["warn"],
            ["error"],
        ),
        (
            "n = ClassifierNode(name='n', classifier=c, question=q, routes=['a'])\n",
            ["warn"],
            ["error"],
        ),
        (
            "n = ClassifierNode(name='n', classifier=c, question=None, questions={'a': q})\n",
            ["error"],
            [],
        ),
        (
            "n = ClassifierNode(name='n', classifier=c, questions={'a': q}, route_fn=f)\n",
            ["error"],
            [],
        ),
        ("n = ClassifierNode(name='n', classifier=c, routes=['a'], **extra)\n", ["warn"], []),
        ("g = GeminiDecisionsClassifier(api_key='k')\n", [], []),
        ("g = GeminiDecisionsClassifier(credentials=creds)\n", ["warn"], []),
        ("n = OtherNode(questions={'a': q})\n", [], []),
    ],
)
def test_agt097_shapes(tmp_path, body, live, fixed):
    facts = _project(tmp_path, **{"agent.py": _CLASSIFIER_HEADER + body})
    assert [f.severity for f in classifier_argument_findings(facts, adk_version="2.16.1")] == live
    assert [f.severity for f in classifier_argument_findings(facts, adk_version="main")] == fixed


# -- AGT098 -----------------------------------------------------------------------------------


def test_agt098_finds_the_three_fail_open_gates():
    found = fail_open_gate_findings(extract_module(AGENTS / "fail_open_gate"))
    assert [(f.id, f.severity, f.area, f.locator) for f in found] == [
        ("AGT098", "info", "tool", "line 25"),
        ("AGT098", "info", "tool", "line 33"),
        ("AGT098", "info", "tool", "line 58"),
    ]
    predicate, callback, plugin = found
    assert predicate.message.startswith("`needs_approval` decides `require_confirmation`")
    assert "runs the tool" in predicate.message and predicate.fix == FAIL_OPEN_CONFIRM_FIX
    assert callback.message.startswith("`block_unlisted` is a `before_tool_callback`")
    assert callback.fix == FAIL_OPEN_CALLBACK_FIX
    assert plugin.message.startswith("plugin `PolicyPlugin`: its `before_tool_callback`")


_GATE_HEADER = """\
from google.adk.agents import LlmAgent
from google.adk.tools import FunctionTool


def transfer(amount: float) -> dict:
    return {"ok": True}
"""


@pytest.mark.parametrize(
    "body, count",
    [
        # predicate: falls off the end after the handler
        (
            (
                "def gate(amount):\n    try:\n        return amount > limit()\n"
                "    except Exception:\n        log()\n\n"
                "t = FunctionTool(func=transfer, require_confirmation=gate)\n"
            ),
            1,
        ),
        # predicate: the handler returns 0
        (
            (
                "def gate(amount):\n    try:\n        return amount > limit()\n"
                "    except ValueError:\n        return 0\n\n"
                "t = FunctionTool(func=transfer, require_confirmation=gate)\n"
            ),
            1,
        ),
        # predicate: fails closed, re-raises, or the code after the try decides
        (
            (
                "def gate(amount):\n    try:\n        return amount > limit()\n"
                "    except Exception:\n        return True\n\n"
                "t = FunctionTool(func=transfer, require_confirmation=gate)\n"
            ),
            0,
        ),
        (
            (
                "def gate(amount):\n    try:\n        return amount > limit()\n"
                "    except Exception:\n        log()\n        raise\n\n"
                "t = FunctionTool(func=transfer, require_confirmation=gate)\n"
            ),
            0,
        ),
        (
            (
                "def gate(amount):\n    try:\n        x = limit()\n    except Exception:\n"
                "        x = 0\n    return amount > x\n\n"
                "t = FunctionTool(func=transfer, require_confirmation=gate)\n"
            ),
            0,
        ),
        ("t = FunctionTool(func=transfer, require_confirmation=True)\n", 0),
        # callback through a module constant list
        (
            (
                "def guard(tool, args, tool_context):\n    try:\n        if bad(args):\n"
                "            return {'error': 'no'}\n    except Exception:\n        pass\n\n"
                "CALLBACKS = [guard]\n"
                "a = LlmAgent(name='a', model='m', before_tool_callback=CALLBACKS)\n"
            ),
            1,
        ),
        # callback: the handler blocks too, or the try only logs
        (
            (
                "def guard(tool, args, tool_context):\n    try:\n        if bad(args):\n"
                "            return {'error': 'no'}\n    except Exception:\n"
                "        return {'error': 'check failed'}\n\n"
                "a = LlmAgent(name='a', model='m', before_tool_callback=guard)\n"
            ),
            0,
        ),
        (
            (
                "def guard(tool, args, tool_context):\n    try:\n        audit(args)\n"
                "    except Exception:\n        return None\n\n"
                "a = LlmAgent(name='a', model='m', before_tool_callback=guard)\n"
            ),
            0,
        ),
        # callback: the handler falls through to more checks
        (
            (
                "def guard(tool, args, tool_context):\n    try:\n        if bad(args):\n"
                "            return {'error': 'no'}\n    except Exception:\n        log()\n"
                "    return {'error': 'unchecked'}\n\n"
                "a = LlmAgent(name='a', model='m', before_tool_callback=guard)\n"
            ),
            0,
        ),
    ],
)
def test_agt098_shapes(tmp_path, body, count):
    facts = _project(tmp_path, **{"agent.py": _GATE_HEADER + body})
    assert len(fail_open_gate_findings(facts)) == count


def test_agt098_needs_an_adk_import(tmp_path):
    facts = _project(
        tmp_path,
        **{
            "agent.py": "def gate(a):\n    try:\n        return a > 1\n"
            "    except Exception:\n        return False\n\n"
            "t = Tool(require_confirmation=gate)\n"
        },
    )
    assert fail_open_gate_findings(facts) == []


# -- AGT095-AGT098 elsewhere ------------------------------------------------------------------


@pytest.mark.parametrize(
    "name", sorted(p.name for p in AGENTS.iterdir() if p.is_dir() and p.name not in OWN)
)
def test_other_agent_fixtures_have_none_of_them(name):
    facts = extract_module(AGENTS / name)
    assert node_auth_findings(facts) == []
    assert node_auth_findings(facts, adk_version="2.16.1") == []
    assert classifier_import_findings(facts) == []
    assert classifier_argument_findings(facts) == []
    assert classifier_argument_findings(facts, adk_version="2.16.1") == []
    assert fail_open_gate_findings(facts) == []


# -- EVS042: two required shapes ------------------------------------------------------------


def test_evs042_sees_keyword_only_and_optional_fields(tmp_path):
    facts = _project(
        tmp_path,
        **{
            "agent.py": """\
            from typing import Annotated, ClassVar, Optional

            from google.adk.agents import LlmAgent
            from pydantic import BaseModel, Field


            class Req(BaseModel):
                order_id: str
                note: Optional[str]
                memo: str | None
                tag: Optional[str] = None
                ref: Optional[str] = Field(default=None)
                items: Optional[list[str]] = Field(default_factory=list)
                code: Optional[str] = Field(...)
                unit: Optional[str] = Field(default=...)
                size: Optional[str] = ...
                label: Optional[str] = Field(None, description="label")
                extra: Annotated[Optional[str], Field(default=None)]
                hint: Annotated[str, Field(description="a hint")]
                kind: ClassVar[Optional[str]]
                _cache: Optional[dict]


            def kw_only(order_id: str, *, region: str, rush: bool = False) -> dict:
                \"\"\"Ships an order.\"\"\"
                return {}


            def submit(req: Req) -> dict:
                \"\"\"Submits a request.\"\"\"
                return {}


            root_agent = LlmAgent(name="a", model="m", tools=[kw_only, submit])
            """
        },
    )
    kw = tool_param_constraints(facts.tools["kw_only"], facts.models)
    assert {k: v.required for k, v in kw.items()} == {
        "order_id": True,
        "region": True,
        "rush": False,
    }
    req = tool_param_constraints(facts.tools["submit"], facts.models)
    assert {k: v.required for k, v in req.items()} == {
        "req.order_id": True,
        "req.note": True,
        "req.memo": True,
        "req.tag": False,
        "req.ref": False,
        "req.items": False,
        "req.code": True,
        "req.unit": True,
        "req.size": True,
        "req.label": False,
        "req.extra": False,
        "req.hint": True,
        "req.kind": False,
        "req._cache": False,
    }


# -- EVS125 -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "key, expected",
    [
        ("ground_truth", True),
        ("GroundTruth", True),
        ("groundtruth", True),
        ("answer_key", True),
        ("answerKey", True),
        ("user:expected_answer", True),
        ("EXPECTED_OUTPUT", True),
        ("expectedToolCalls", True),
        ("correct_answer", True),
        ("gold_label", True),
        ("temp:true_label", True),
        ("reference_response", True),
        ("expected", False),
        ("expected_delivery_date", False),
        ("gold_member", False),
        ("is_fraud", False),
        ("label", False),
        ("truth", False),
        ("background_check", False),
        ("answer", False),
    ],
)
def test_evs125_names(key, expected):
    assert answer_key_name(key) is expected


def test_evs125_one_finding_per_case_with_nested_keys():
    loaded = load_evalset(EVALSETS / "answer_key_state.evalset.json")
    found = [f for f in validate_evalset(loaded).findings if f.id == "EVS125"]
    assert len(found) == 1
    [finding] = found
    assert finding.severity == "info" and finding.area == "evalset"
    assert finding.locator == (
        "eval_cases[0] (adversarial_fraud_answer_in_state).session_input.state"
    )
    assert "'ground_truth', 'user:expectedAnswer', 'review.gold_label'" in finding.message


# -- EVS126 -----------------------------------------------------------------------------------


def _evs126(path, version=None):
    report = validate_evalset(load_evalset(path), adk_version=version)
    return [f for f in report.findings if f.id == "EVS126"]


@pytest.mark.parametrize("version", ["2.16.1", "2.9.2"])
def test_evs126_warns_through_2_16_1(version):
    found = _evs126(EVALSETS / "session_events.evalset.json", version)
    assert [(f.severity, f.locator) for f in found] == [
        ("warn", "eval_cases[0] (resume_return_seeded).session_input.events"),
        ("warn", "eval_cases[1] (resume_return_camel).session_input.events"),
    ]
    assert "holds 2 events" in found[0].message and "holds 1 event," in found[1].message
    assert "the eval session starts empty" in found[0].message
    assert "`9101195ae` (ADK 2.17.0)" in found[0].message


@pytest.mark.parametrize("version", FIXED)
def test_evs126_info_from_2_17_0(version):
    found = _evs126(EVALSETS / "session_events.evalset.json", version)
    assert [f.severity for f in found] == ["info", "info"]
    assert "seeds the eval session with 2 events" in found[0].message
    assert "`partial` ones are dropped" in found[0].message


def test_evs126_reads_the_legacy_field():
    [finding] = _evs126(EVALSETS / "session_events_legacy.test.json", "2.16.1")
    assert finding.severity == "warn"
    assert finding.locator == "[0] (resume_return_legacy).initial_session.events"
    assert "the legacy loader drops it" in finding.message
    [finding] = _evs126(EVALSETS / "session_events_legacy.test.json", "main")
    assert finding.severity == "info"


def test_evs126_ignores_empty_and_malformed_events():
    doc = {
        "eval_set_id": "s",
        "eval_cases": [
            {"eval_id": f"case_{i}", "conversation": [], "session_input": {"events": value}}
            for i, value in enumerate(([], None, {"a": 1}, "x"))
        ],
    }
    report = validate_evalset(LoadedEvalSet("inline.evalset.json", doc, doc, "evalset"))
    assert not [f for f in report.findings if f.id == "EVS126"]


def test_the_legacy_migration_keeps_seeded_events():
    raw = json.loads((EVALSETS / "session_events_legacy.test.json").read_text(encoding="utf-8"))
    migrated = migrate_legacy(raw, eval_set_id="s")
    session_input = migrated["eval_cases"][0]["session_input"]
    assert session_input["events"] == raw[0]["initial_session"]["events"]
    assert len(session_input["events"]) == 2
    plain = migrate_legacy(
        [{"name": "c", "data": [], "initial_session": {"events": []}}], eval_set_id="s"
    )
    assert "events" not in plain["eval_cases"][0]["session_input"]
