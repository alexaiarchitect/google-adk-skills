"""Rules for sync round 18 (ADK 2.16.0, tag `90c839560`, released 2026-12-03).

The target moves to 2.16 (`==2.16.*` installs 2.16.0; main after the fork also
reads 2.16.0, so a main-only gate would compare against 2.16.1). New:
AGT091, `retry_config` assigned to a `Workflow` after it is built
(`f04b5fe42` freezes the field: error from 2.16.0, on main or unprobed; info on
2.15.1 and earlier); CFG080, `final_response_match_v2` on a probed or given
runner through 2.15.1, which discards capitalised or multi-word judge labels
(`f9c5331fb`; info only, silent from 2.16.0, on main and unprobed). Bug fix:
an expected `transfer_to_agent` is not EVS036 when an LlmAgent has
`sub_agents` (ADK adds the tool itself)."""

import json
import textwrap
from pathlib import Path

import pytest
from adk_skills import ADK_TARGET
from adk_skills.env import ADK_REQUIREMENT, DETAIL_TABLE_FIX_SINCE, ENV016_FIX, ENV016_SOURCE
from adk_skills.eval_config import (
    JUDGE_LABELS_SINCE,
    LoadedConfig,
    validate_config,
)
from adk_skills.evalset import load_evalset, validate_evalset
from adk_skills.metrics import METRIC_CATALOG
from adk_skills.tools_ast import (
    WORKFLOW_RETRY_FIX,
    WORKFLOW_RETRY_FROZEN_SINCE,
    extract_module,
    resolve_tool,
    tool_resolver,
    workflow_retry_findings,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
AGENTS = FIXTURES / "agents"
OWN = {"workflow_retry_assigned", "workflow_retry_post_init"}
NEWER = [None, "2.16.0", "2.16.1", "main", "2.16.0.dev1"]
OLDER = ["2.15.1", "2.15.0", "2.14.1", "2.9.2"]
SOURCE = "adk-python f04b5fe42 (2.16.0): workflow/_workflow.py (retry_config Field(frozen=True))"


# -- the target -------------------------------------------------------------------------------


def test_the_target_is_2_16():
    assert ADK_TARGET == "2.16"
    assert ADK_REQUIREMENT == "google-adk[eval]==2.16.*"
    assert WORKFLOW_RETRY_FROZEN_SINCE == "2.16.0" == JUDGE_LABELS_SINCE


def test_env016_names_the_release_with_the_fix():
    assert DETAIL_TABLE_FIX_SINCE == "2.16.0"
    assert ENV016_FIX.endswith("until the runner is 2.16.0 (`0cbbe7ca4`)")
    assert "(2.16.0)" in ENV016_SOURCE and "main after" not in ENV016_SOURCE


# -- AGT091 -----------------------------------------------------------------------------------


def _agt091(path, version=None):
    return workflow_retry_findings(extract_module(path), adk_version=version)


@pytest.mark.parametrize("version", NEWER)
def test_agt091_error_after_construction(version):
    [finding] = _agt091(AGENTS / "workflow_retry_assigned", version)
    assert finding.id == "AGT091" and finding.severity == "error" and finding.area == "agent"
    assert finding.locator == "line 19" and finding.path.endswith("agent.py")
    message = finding.message
    assert message.startswith(
        "Workflow 'invoice_intake': `retry_config` is assigned after the Workflow is built "
        "(`root_agent.retry_config = ...` at line 19); from ADK 2.16.0 (`f04b5fe42`)"
    )
    assert "Field is frozen [type=frozen_field]" in message
    assert "fails to load" not in message
    runner = version or "not probed, so written for the 2.16 target"
    assert message.endswith(f"(runner {runner})")
    assert finding.fix == WORKFLOW_RETRY_FIX and finding.source == SOURCE
    assert "`node(workflow, retry_config=...)`" in finding.fix
    assert "model_copy(update=" in finding.fix and "retried in place" in finding.fix


@pytest.mark.parametrize("version", NEWER)
def test_agt091_error_in_model_post_init(version):
    [finding] = _agt091(AGENTS / "workflow_retry_post_init", version)
    assert finding.severity == "error" and finding.locator == "line 23"
    assert finding.message.startswith(
        "class RetryingWorkflow(Workflow): `retry_config` is assigned after the Workflow is "
        "built (`self.retry_config` in `RetryingWorkflow.model_post_init`)"
    )
    assert "at construction, so the agent module fails to load" in finding.message


@pytest.mark.parametrize("version", OLDER)
@pytest.mark.parametrize("fixture", sorted(OWN))
def test_agt091_info_before_2_16(fixture, version):
    [finding] = _agt091(AGENTS / fixture, version)
    assert finding.severity == "info"
    assert f"ADK {version} accepts it, 2.16.0 (`f04b5fe42`) raises" in finding.message
    assert finding.message.endswith("so this breaks on upgrade")


@pytest.mark.parametrize("version", [*NEWER, *OLDER])
def test_agt091_ok_fixture_is_silent(version):
    assert _agt091(AGENTS / "workflow_retry_ok", version) == []


@pytest.mark.parametrize(
    "name",
    sorted(p.name for p in AGENTS.iterdir() if p.is_dir() and p.name not in OWN),
)
def test_other_agent_fixtures_have_no_agt091(name):
    assert workflow_retry_findings(extract_module(AGENTS / name)) == []


def _project(tmp_path, **files):
    for name, text in files.items():
        (tmp_path / name).write_text(textwrap.dedent(text))
    return extract_module(tmp_path)


HEAD = """\
from google.adk import Workflow
from google.adk.workflow import START, RetryConfig


def step(node_input: str) -> str:
    return node_input
"""


def test_agt091_setattr_and_annotated_binding(tmp_path):
    facts = _project(
        tmp_path,
        **{
            "agent.py": HEAD
            + """
wf: Workflow = Workflow(edges=[(START, step)])
setattr(wf, "retry_config", None)
root_agent = Workflow(name="root", edges=[(START, step)])
root_agent.retry_config = None
"""
        },
    )
    found = workflow_retry_findings(facts)
    assert [(f.severity, f.locator) for f in found] == [("error", "line 9"), ("error", "line 11")]
    assert '`setattr(wf, "retry_config", ...)`' in found[0].message
    assert found[0].message.startswith("Workflow(wf): ")
    assert found[1].message.startswith("Workflow 'root': ")


def test_agt091_follows_subclasses_across_files(tmp_path):
    facts = _project(
        tmp_path,
        **{
            "base.py": HEAD
            + """
class Base(Workflow):
    pass


class Retrying(Base):
    def configure(self):
        setattr(self, "retry_config", RetryConfig(max_attempts=2))
""",
            "agent.py": """\
from google.adk.workflow import START, RetryConfig

from .base import Retrying, step

root_agent = Retrying(name="root", edges=[(START, step)])
root_agent.retry_config = RetryConfig(max_attempts=3)
""",
        },
    )
    found = workflow_retry_findings(facts, adk_version="2.16.0")
    assert sorted((Path(f.path).name, f.locator) for f in found) == [
        ("agent.py", "line 6"),
        ("base.py", "line 14"),
    ]
    by_file = {Path(f.path).name: f for f in found}
    assert by_file["agent.py"].message.startswith("Retrying 'root': ")
    assert by_file["base.py"].message.startswith("class Retrying(Base): ")
    assert "fails to load" not in by_file["base.py"].message


def test_agt091_never_list(tmp_path):
    facts = _project(
        tmp_path,
        **{
            "agent.py": HEAD
            + """
class Own(Workflow):
    retry_config: RetryConfig | None = None

    def model_post_init(self, context):
        self.retry_config = RetryConfig(max_attempts=2)


class OwnChild(Own):
    def model_post_init(self, context):
        self.retry_config = None


class Unrelated:
    def model_post_init(self, context):
        self.retry_config = None


wf = Workflow(edges=[(START, step)], retry_config=RetryConfig(max_attempts=2))
object.__setattr__(wf, "retry_config", None)
copy = wf.model_copy(update={"retry_config": None})
other = Unrelated()
other.retry_config = None
holder.workflow.retry_config = None
""",
            "other.py": """\
from google.adk import Agent

wf = Agent(name="a", model="gemini-flash-latest", instruction="Answer.")
wf.retry_config = None
""",
        },
    )
    assert workflow_retry_findings(facts) == []


def test_agt091_needs_an_adk_project(tmp_path):
    facts = _project(
        tmp_path,
        **{
            "flow.py": """\
from workflows import Workflow

wf = Workflow()
wf.retry_config = None
"""
        },
    )
    assert workflow_retry_findings(facts) == []


# -- CFG080 -----------------------------------------------------------------------------------


def _cfg080(config, version):
    loaded = LoadedConfig("test_config.json", config, fmt="config")
    return [f for f in validate_config(loaded, adk_version=version).findings if f.id == "CFG080"]


V2_FORMS = [
    {"criteria": {"final_response_match_v2": 0.8}},
    {
        "criteria": {
            "final_response_match_v2": {
                "threshold": 0.8,
                "judge_model_options": {"judge_model": "gemini-flash-latest", "num_samples": 5},
            }
        }
    },
]


@pytest.mark.parametrize("version", ["2.15.1", "2.14.1", "2.9.2", " 2.15.0 "])
@pytest.mark.parametrize("config", V2_FORMS, ids=["number", "object"])
def test_cfg080_info_through_2_15_1(config, version):
    [finding] = _cfg080(config, version)
    assert finding.severity == "info" and finding.area == "config"
    assert finding.locator == "criteria.final_response_match_v2"
    assert finding.message.startswith(f"final_response_match_v2 on ADK {version.strip()}: ")
    assert '("Valid", "Invalid", "True")' in finding.message
    assert '("partially valid") is read as not found and discarded' in finding.message
    assert 'one "valid" among four "Invalid" passes' in finding.message
    assert finding.message.endswith("2.16.0 (`f9c5331fb`) reads these labels")
    assert finding.fix == (
        "upgrade the runner to 2.16.0; until then read per-invocation NOT_EVALUATED entries "
        "in the result file before trusting the score, and keep "
        "judge_model_options.num_samples odd"
    )
    assert finding.source.startswith("adk-python f9c5331fb (2.16.0)")


@pytest.mark.parametrize("version", ["2.16.0", "2.16.1", "main", "2.16.0.dev1", None])
@pytest.mark.parametrize("config", V2_FORMS, ids=["number", "object"])
def test_cfg080_silent_from_2_16_main_and_unprobed(config, version):
    assert _cfg080(config, version) == []


@pytest.mark.parametrize("version", ["2.15.1", "2.9.2"])
def test_cfg080_only_for_final_response_match_v2(version):
    config = {"criteria": {"response_match_score": 0.7, "tool_trajectory_avg_score": 1.0}}
    assert _cfg080(config, version) == []


def test_metric_text_names_the_label_caveat():
    when = METRIC_CATALOG["final_response_match_v2"].when
    assert "Through ADK 2.15.1 a judge label that is capitalised or several words" in when
    assert "`f9c5331fb`" in when and "CFG080" in when


# -- EVS036: transfer_to_agent from sub_agents ------------------------------------------------


def test_transfer_to_agent_is_opaque_with_sub_agents():
    facts = extract_module(AGENTS / "transfer_router")
    binding = resolve_tool(facts, "transfer_to_agent")
    assert binding.status == "opaque"
    assert binding.reason == "added by ADK for an agent with `sub_agents`"
    assert resolve_tool(facts, "refund_order").status == "unknown"


def test_transfer_router_evalset_has_no_evs036():
    facts = extract_module(AGENTS / "transfer_router")
    report = validate_evalset(
        load_evalset(FIXTURES / "evalsets" / "transfer_router.evalset.json"),
        tool_resolver=tool_resolver(facts),
    )
    ids = [(f.id, f.severity, f.locator) for f in report.findings]
    assert not [i for i in ids if i[0] == "EVS036"], ids
    evs110 = [i for i in ids if i[0] == "EVS110"]
    assert evs110 == [
        ("EVS110", "info", "eval_cases[1] (edge_transfer_response_missing).conversation[0]")
    ]


@pytest.mark.parametrize(
    "source",
    [
        # a single LlmAgent: nothing adds the tool
        """\
        from google.adk import Agent

        root_agent = Agent(name="solo", model="gemini-flash-latest", instruction="Answer.")
        """,
        # a SequentialAgent parent: its children cannot transfer
        """\
        from google.adk.agents import LlmAgent, SequentialAgent

        a = LlmAgent(name="a", model="gemini-flash-latest", instruction="Answer.")
        root_agent = SequentialAgent(name="pipeline", sub_agents=[a])
        """,
    ],
    ids=["single-agent", "sequential-parent"],
)
def test_transfer_to_agent_stays_unknown_without_an_llm_parent(tmp_path, source):
    (tmp_path / "agent.py").write_text(textwrap.dedent(source))
    facts = extract_module(tmp_path)
    assert resolve_tool(facts, "transfer_to_agent").status == "unknown"


def test_transfer_router_evalset_is_valid_json():
    doc = json.loads((FIXTURES / "evalsets" / "transfer_router.evalset.json").read_text())
    assert [case["eval_id"] for case in doc["eval_cases"]] == [
        "happy_transfer_paired",
        "edge_transfer_response_missing",
    ]
