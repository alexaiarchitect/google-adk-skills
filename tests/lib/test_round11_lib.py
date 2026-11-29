"""Rules for the move to ADK 2.14.0 (round 11): pass-k cross-run criteria
(CFG078), Enum-annotated tool parameters (AGT086), thoughts graded by an LLM
judge (AGT087), stale task markers in text the agent reads (AGT088), and the
gates that moved with the release (AGT082, CFG076, CFG077 fixed in 2.14.0;
EVS121, AGT085 still broken on 2.14.0)."""

import textwrap
from pathlib import Path

import pytest
from adk_skills import ADK_TARGET
from adk_skills.env import NOOP_KNOBS, OPTIONAL_KNOBS, runner_at_least, version_is_parsable
from adk_skills.eval_config import LoadedConfig, load_config, validate_config
from adk_skills.evalset import load_evalset, validate_evalset
from adk_skills.tools_ast import (
    THOUGHT_GRADED_METRICS,
    agent_tool_memory_findings,
    enum_tool_arg_findings,
    extract_module,
    parallel_worker_findings,
    stale_marker_findings,
    stale_marker_lines,
    thought_grading_findings,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
NEW_IDS = {"AGT086", "AGT087", "AGT088", "CFG078"}


def _ids(findings, fid):
    return [f for f in findings if f.id == fid]


# -- version helpers ------------------------------------------------------------


def test_the_target_is_2_14():
    assert ADK_TARGET == "2.15"


@pytest.mark.parametrize(
    "version, parsable",
    [
        ("2.14", True),
        ("2.14.0", True),
        (" 2.13.0 ", True),
        ("main", False),
        ("2.15.0.dev1", False),
        ("", False),
        (None, False),
    ],
)
def test_version_is_parsable(version, parsable):
    assert version_is_parsable(version) is parsable


@pytest.mark.parametrize(
    "version, minimum, unprobed, expected",
    [
        (None, "2.14", True, True),
        (None, "2.14.1", False, False),
        ("", "2.14", True, True),
        ("2.13.0", "2.14", True, False),
        ("2.14.0", "2.14", False, True),
        ("2.14.0", "2.14.1", True, False),
        ("2.14.1", "2.14.1", False, True),
        ("main", "2.14.1", False, True),
        ("2.15.0.dev1", "2.14.1", False, True),
    ],
)
def test_runner_at_least(version, minimum, unprobed, expected):
    assert runner_at_least(version, minimum, unprobed=unprobed) is expected


def test_a2a_suppress_knob_is_a_known_no_op():
    assert "ADK_SUPPRESS_A2A_EXPERIMENTAL_FEATURE_WARNINGS" in NOOP_KNOBS
    assert "no-op from 2.14.0" in OPTIONAL_KNOBS["ADK_SUPPRESS_A2A_EXPERIMENTAL_FEATURE_WARNINGS"]
    text = OPTIONAL_KNOBS["ADK_SUPPRESS_EXPERIMENTAL_FEATURE_WARNINGS"]
    assert "dropped in 2.14.0" in text and "48" in text and "LlmAgentConfig" in text
    assert "main after" not in text


# -- CFG078 ---------------------------------------------------------------------

CRITERIA = {"tool_trajectory_avg_score": 1.0}


def _cfg(entries, *, num_runs=3, version=None, cli_runs=None):
    multi = {"cross_run_criteria": entries}
    if num_runs is not None:
        multi["num_runs"] = num_runs
    report = validate_config(
        LoadedConfig("cfg.json", {"criteria": CRITERIA, "multi_run_config": multi}),
        adk_version=version,
        num_runs=cli_runs,
    )
    return report.findings


@pytest.mark.parametrize("version", ["2.9.2", "2.13.0", "2.13"])
def test_pass_k_is_ignored_through_2_13(version):
    [finding] = _ids(
        _cfg([{"method": "pass_at_k", "k": 2, "threshold": 0.8}], version=version), "CFG078"
    )
    assert finding.severity == "warn"
    assert "ignores `multi_run_config` entirely" in finding.message
    assert f"runner {version}" in finding.message and "5c7a8297e" in finding.message
    assert finding.locator == "multi_run_config.cross_run_criteria[0]"


@pytest.mark.parametrize(
    "entry, quoted",
    [
        (
            {"method": "pass_at_k", "k": 3, "threshold": 0.9},
            "`multi_run_config.cross_run_criteria.0.k  Extra inputs are not permitted`",
        ),
        (
            {"method": "pass_at_k", "k": 3},
            (
                "`2 validation errors for EvalConfig`: `multi_run_config.cross_run_criteria.0.threshold  "
                "Field required` and `multi_run_config.cross_run_criteria.0.k  Extra inputs are not "
                "permitted`"
            ),
        ),
        (
            {"method": "pass_hat_k", "threshold": 0.9},
            (
                "Unknown method: 'pass_hat_k'. Built-in methods: ['mean_of_runs', "
                "'mean_over_invocations', 'min_over_runs', 'pass_rate']."
            ),
        ),
        (
            {"method": "pass_at_k"},
            "`multi_run_config.cross_run_criteria.0.threshold  Field required`",
        ),
    ],
)
@pytest.mark.parametrize("version", ["2.14.0", "2.14", "2.14.1", "2.14.9"])
def test_pass_k_fails_the_whole_config_on_2_14_0(entry, quoted, version):
    # Any 2.14.x patch (2.14.2 is no marker any more) still lacks pass-k.
    [finding] = _ids(_cfg([entry], version=version), "CFG078")
    assert finding.severity == "error"
    assert "the whole eval config fails to load" in finding.message
    assert quoted in finding.message
    assert f"runner {version}" in finding.message
    assert "upgrade to 2.15.0" in finding.fix
    assert set(finding.to_dict()) >= {"id", "severity", "area", "message", "path", "fix", "source"}


@pytest.mark.parametrize("version", ["main", "2.15.0", "2.15.1", None])
def test_pass_k_on_a_newer_runner(version):
    findings = _cfg(
        [{"method": "pass_at_k", "k": 3, "threshold": 0.8}, {"method": "pass_hat_k", "k": 2}],
        num_runs=3,
        version=version,
    )
    [info] = _ids(findings, "CFG078")
    assert info.severity == "info" and info.locator.endswith("[1]")
    assert "informational, never fails the case" in info.message
    assert "prints it by default from 2.15.0 (no `--print_detailed_results` needed)" in info.message
    assert not _ids(findings, "CFG073")


@pytest.mark.parametrize(
    "entry, needle",
    [
        ({"method": "pass_at_k", "threshold": 0.8}, "PassKMultiRunCriterion.k  Field required"),
        (
            {"method": "pass_at_k", "k": 0, "threshold": 0.8},
            "PassKMultiRunCriterion.k  Input should be greater than or equal to 1",
        ),
        ({"method": "pass_at_k", "k": "2", "threshold": 0.8}, "greater than or equal to 1"),
        ({"method": "pass_hat_k", "k": 5, "threshold": 0.8}, "refuses it before inference"),
        ({"method": "pass_hat_k", "k": 2, "threshold": 1.5}, "between 0 and 1"),
    ],
)
def test_pass_k_errors_on_a_newer_runner(entry, needle):
    [finding] = _ids(_cfg([entry], num_runs=3, version="main"), "CFG078")
    assert finding.severity == "error" and needle in finding.message


def test_the_command_line_run_count_beats_num_runs():
    entry = [{"method": "pass_at_k", "k": 4, "threshold": 0.8}]
    [error] = _ids(_cfg(entry, num_runs=5, version="main", cli_runs=2), "CFG078")
    assert "runs 2 time(s) (`--num_runs`)" in error.message
    assert not _ids(_cfg(entry, num_runs=2, version="main", cli_runs=5), "CFG078")


def test_without_num_runs_each_case_runs_once():
    [error] = _ids(
        _cfg([{"method": "pass_at_k", "k": 2, "threshold": 0.5}], num_runs=None, version="main"),
        "CFG078",
    )
    assert "the default of one run" in error.message
    assert not _ids(
        _cfg([{"method": "pass_at_k", "k": 1, "threshold": 0.5}], num_runs=None, version="main"),
        "CFG078",
    )


def test_pass_rate_entries_keep_their_cfg073_rules():
    findings = _cfg(
        [{"method": "pass_rate"}, {"method": "pass_at_k", "k": 2, "threshold": 0.5}], version="main"
    )
    [cfg073] = _ids(findings, "CFG073")
    assert "threshold" in cfg073.message and cfg073.locator.endswith("[0]")
    assert not _ids(findings, "CFG078")


def test_fixtures(fixtures):
    good = load_config(fixtures / "eval_configs" / "pass_k_criteria.json")
    bad = load_config(fixtures / "eval_configs" / "pass_k_criteria_bad.json")
    assert [
        f.severity for f in _ids(validate_config(good, adk_version="main").findings, "CFG078")
    ] == ["info"]
    assert [
        f.severity for f in _ids(validate_config(good, adk_version="2.14.0").findings, "CFG078")
    ] == ["error", "error"]
    assert [
        f.severity for f in _ids(validate_config(good, adk_version="2.13.0").findings, "CFG078")
    ] == ["warn", "warn"]
    errors = _ids(validate_config(bad, adk_version="main").findings, "CFG078")
    assert [f.severity for f in errors] == ["error"] * 3
    assert [f.locator[-3:] for f in errors] == ["[0]", "[1]", "[2]"]
    assert not _ids(validate_config(bad, adk_version="main").findings, "CFG073")


# -- AGT086 ---------------------------------------------------------------------


def _agent(tmp_path, body, extra_files=None):
    (tmp_path / "__init__.py").write_text("from . import agent  # noqa: F401\n")
    (tmp_path / "agent.py").write_text(textwrap.dedent(body))
    for name, text in (extra_files or {}).items():
        (tmp_path / name).write_text(textwrap.dedent(text))
    return extract_module(tmp_path)


ENUM_HEADER = """
from enum import Enum, IntEnum, StrEnum
import json
from typing import Optional
from google.adk.agents import Agent


class Color(Enum):
    RED = "red"
    BLUE = "blue"

LABELS = {"red": "Red", "blue": "Blue"}
"""


def _tool(body, annotation="Color"):
    return (
        ENUM_HEADER
        + f'''

def paint(color: {annotation}) -> dict:
    """Paint the claim folder."""
{textwrap.indent(textwrap.dedent(body), "    ")}

root_agent = Agent(name="painter", instruction="Paint.", tools=[paint])
'''
    )


@pytest.mark.parametrize(
    "body, needle",
    [
        ('return {"ok": color == "red"}', "`color == 'red'` is always False"),
        ('return {"ok": color != "red"}', "`color != 'red'` is always True"),
        ('return {"ok": color in ("red", "blue")}', "a collection of strings is never true"),
        ('return {"ok": color in LABELS}', "a collection of strings is never true"),
        ('return {"text": json.dumps(color)}', "json.dumps(color)"),
        ('return {"text": color.upper()}', "AttributeError"),
        ('return {"text": LABELS[color]}', "KeyError"),
        ('return {"text": LABELS.get(color)}', "returns the default"),
        (
            'match color:\n    case "red":\n        return {}\n    case _:\n        return {}',
            "never matches",
        ),
    ],
)
@pytest.mark.parametrize(
    "version, severity",
    [
        (None, "error"),
        ("2.14.0", "error"),
        ("main", "error"),
        ("2.13.0", "info"),
        ("2.9.2", "info"),
    ],
)
def test_string_uses_of_a_plain_enum(tmp_path, body, needle, version, severity):
    facts = _agent(tmp_path, _tool(body))
    [finding] = enum_tool_arg_findings(facts, adk_version=version)
    assert finding.id == "AGT086" and finding.severity == severity
    assert needle in finding.message and "82fe029" in finding.message
    assert finding.locator.startswith("line ") and finding.path.endswith("agent.py")
    assert "Color.MEMBER" in finding.fix and "StrEnum" in finding.fix


def test_the_arg_validation_flag_makes_2_13_convert(tmp_path):
    facts = _agent(tmp_path, _tool('return {"ok": color == "red"}'))
    [finding] = enum_tool_arg_findings(facts, adk_version="2.13.0", arg_validation=True)
    assert finding.severity == "error"
    assert "ADK_ENABLE_FUNCTION_TOOL_ARG_VALIDATION" in finding.message


@pytest.mark.parametrize("annotation", ["Optional[Color]", "Color | None", "'Color'"])
def test_optional_annotations_count(tmp_path, annotation):
    facts = _agent(tmp_path, _tool('return {"ok": color == "red"}', annotation))
    assert [f.severity for f in enum_tool_arg_findings(facts)] == ["error"]


@pytest.mark.parametrize(
    "body",
    [
        'return {"ok": color == Color.RED}',
        'return {"ok": color.value == "red"}',
        'return {"text": LABELS[color.value]}',
        'color = Color(color)\nreturn {"ok": color == "red"}',
        'return {"name": color.name}',
    ],
)
def test_member_aware_code_is_silent(tmp_path, body):
    assert enum_tool_arg_findings(_agent(tmp_path, _tool(body))) == []


def test_int_and_str_enums(tmp_path):
    body = (
        ENUM_HEADER
        + '''

class Level(IntEnum):
    LOW = 1

class Shade(StrEnum):
    DARK = "dark"

def grade(level: Level, shade: Shade) -> dict:
    """Grade a claim."""
    return {"ok": level == 1 and shade == "dark", "text": f"{level} {shade}"}

root_agent = Agent(name="grader", instruction="Grade.", tools=[grade])
'''
    )
    assert enum_tool_arg_findings(_agent(tmp_path, body)) == []


def test_str_mixin_only_reports_rendering(tmp_path):
    body = (
        ENUM_HEADER
        + '''

class Size(str, Enum):
    S = "s"

def fit(size: Size) -> dict:
    """Fit a claim."""
    return {"ok": size == "s", "text": json.dumps(size), "label": str(size)}

root_agent = Agent(name="fitter", instruction="Fit.", tools=[fit])
'''
    )
    [finding] = enum_tool_arg_findings(_agent(tmp_path, body))
    assert finding.severity == "info" and "`str(size)`" in finding.message
    assert "renders `Size.MEMBER`" in finding.message and "size.value" in finding.fix


def test_enum_imported_from_a_sibling_module(tmp_path):
    body = '''
from google.adk.agents import Agent
from .enums import Category


def route(category: Category) -> dict:
    """Route a claim."""
    return {"queue": "travel" if category == "travel" else "general"}

root_agent = Agent(name="router", instruction="Route.", tools=[route])
'''
    enums = """
import enum

class Category(enum.Enum):
    TRAVEL = "travel"
"""
    facts = _agent(tmp_path, body, {"enums.py": enums})
    [finding] = enum_tool_arg_findings(facts)
    assert finding.severity == "error" and "category: Category" in finding.message


def test_unbound_functions_are_not_tools(tmp_path):
    body = (
        ENUM_HEADER
        + """

def helper(color: Color) -> bool:
    return color == "red"

root_agent = Agent(name="painter", instruction="Paint.")
"""
    )
    assert enum_tool_arg_findings(_agent(tmp_path, body)) == []


def test_enum_fixture():
    facts = extract_module(FIXTURES / "agents" / "enum_tool_args")
    findings = enum_tool_arg_findings(facts)
    assert sorted((f.severity, f.message.split("`")[1]) for f in findings) == [
        ("error", "route_claim"),
        ("info", "describe_priority"),
    ]
    error = next(f for f in findings if f.severity == "error")
    assert "`category == 'travel'` is always False" in error.message
    older = enum_tool_arg_findings(facts, adk_version="2.13.0")
    assert {f.severity for f in older} == {"info"}


# -- AGT087 ---------------------------------------------------------------------


def test_thinking_fixture_matrix():
    facts = extract_module(FIXTURES / "agents" / "thinking_judged")
    config = load_config(FIXTURES / "agents" / "thinking_judged" / "tests/eval/test_config.json")
    for version, severity in (
        (None, "info"),
        ("2.13.0", "warn"),
        ("2.14.0", "warn"),
        ("2.14.1", "warn"),
        ("2.14.9", "warn"),
        ("2.15.0", "info"),
        ("main", "info"),
    ):
        [finding] = thought_grading_findings(facts, [config], adk_version=version)
        assert finding.id == "AGT087" and finding.severity == severity, version
        assert "final_response_match_v2" in finding.message and "dd7161f7a" in finding.message
        assert finding.path.endswith("agent.py") and finding.locator.startswith("line ")
    [warn] = thought_grading_findings(facts, [config], adk_version="2.14.1")
    assert "include_thoughts=False" in warn.fix
    assert "response_match_score" in warn.message


def test_no_config_is_an_info_and_unknown_configs_are_silent():
    facts = extract_module(FIXTURES / "agents" / "thinking_judged")
    [info] = thought_grading_findings(facts, [])
    assert info.severity == "info" and "no eval config yet" in info.message
    assert all(m in info.message for m in THOUGHT_GRADED_METRICS)
    assert thought_grading_findings(facts, None) == []
    trajectory_only = {"criteria": {"tool_trajectory_avg_score": 1.0, "response_match_score": 0.7}}
    assert thought_grading_findings(facts, [trajectory_only]) == []


@pytest.mark.parametrize(
    "source, label",
    [
        ("planner=PlanReActPlanner()", "PlanReActPlanner"),
        (
            "sub_agents=[RemoteA2aAgent(name='r', agent_card='http://x/card.json')]",
            "RemoteA2aAgent",
        ),
        (
            (
                "generate_content_config=types.GenerateContentConfig(thinking_config="
                "types.ThinkingConfig(include_thoughts=True))"
            ),
            "include_thoughts=True",
        ),
    ],
)
def test_every_thought_source(tmp_path, source, label):
    facts = _agent(
        tmp_path,
        f"""
from google.adk.agents import Agent
from google.adk.agents.remote_a2a_agent import RemoteA2aAgent
from google.adk.planners import PlanReActPlanner
from google.genai import types

root_agent = Agent(name="a", instruction="Answer.", {source})
""",
    )
    [finding] = thought_grading_findings(
        facts,
        [{"criteria": {"rubric_based_final_response_quality_v1": {"threshold": 0.8}}}],
        adk_version="2.14.1",
    )
    assert finding.severity == "warn" and label in finding.message


def test_thoughts_off_is_silent(tmp_path):
    facts = _agent(
        tmp_path,
        """
from google.adk.agents import Agent
from google.adk.planners import BuiltInPlanner
from google.genai import types

root_agent = Agent(name="a", instruction="Answer.", planner=BuiltInPlanner(
    thinking_config=types.ThinkingConfig(include_thoughts=False)))
""",
    )
    assert thought_grading_findings(facts, [{"criteria": {"safety_v1": 0.8}}]) == []


# -- AGT088 ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "line, bare, hit",
    [
        ("TODO(b/4821337): drop this", False, True),
        ("FIXME(alex): see #4211 first", False, True),
        ("XXX(FIN-2291) confirm", False, True),
        ("TODO(alex): https://github.com/acme/claims/issues/12", False, True),
        ("TODO(alex): tidy this up", False, False),
        ("see https://github.com/x/y/blob/4485379a/TODO(file).md", False, False),
        ("TODO: Replace with your team name", False, False),
        ("TODO: Replace with your team name", True, True),
        ("  - FIXME: the 2024 limit", True, True),
        ("Do not leave TODO: markers in replies.", True, False),
    ],
)
def test_stale_marker_lines(line, bare, hit):
    assert bool(stale_marker_lines(line, bare=bare)) is hit


def test_stale_marker_fixture():
    findings = stale_marker_findings(extract_module(FIXTURES / "agents" / "stale_markers"))
    assert [(Path(f.path).name, f.locator) for f in findings] == [
        ("agent.py", "line 24"),
        ("agent.py", "line 25"),
        ("limits.md", "line 9"),
    ]
    assert {f.severity for f in findings} == {"info"}
    assert all(
        f.fix == "resolve or delete; stale task markers in text the agent reads send it on detours"
        for f in findings
    )
    assert "Agent Distraction" in findings[0].source
    assert not any("finance-ops" in f.message for f in findings), "plain TODO in SKILL.md"


def test_inline_instruction_marker(tmp_path):
    facts = _agent(
        tmp_path,
        """
from google.adk.agents import Agent

root_agent = Agent(name="a", instruction="Answer claims. TODO(CLAIMS-77): add refunds.")
""",
    )
    [finding] = stale_marker_findings(facts)
    assert finding.locator == "line 4" and "CLAIMS-77" in finding.message


# -- moved gates ------------------------------------------------------------------


def test_agt082_is_fixed_in_2_14():
    facts = extract_module(FIXTURES / "agents" / "agent_tool_memory")
    assert [f.severity for f in agent_tool_memory_findings(facts)] == ["info"]
    assert [f.severity for f in agent_tool_memory_findings(facts, adk_version="2.13.0")] == ["warn"]
    [info] = agent_tool_memory_findings(facts, adk_version="2.14.0")
    assert "2.14.0 (`4e0ac64e3`) shares the parent's memory service" in info.message


def test_agt085_and_evs121_still_apply_to_2_14_0():
    facts = extract_module(FIXTURES / "agents" / "parallel_workers_broken")
    [error] = parallel_worker_findings(facts, adk_version="2.14.0")
    assert "Extra inputs are not permitted" in error.message and "2.14.0" in error.message
    evalset = load_evalset(FIXTURES / "evalsets" / "per_invocation_rubrics.evalset.json")
    [warn] = _ids(validate_evalset(evalset, adk_version="2.14.0").findings, "EVS121")
    assert warn.severity == "warn" and "through ADK 2.14.1" in warn.message
    [info] = _ids(validate_evalset(evalset, adk_version="main").findings, "EVS121")
    assert info.severity == "info"


@pytest.mark.parametrize("name, fid", [("parallelism.json", "CFG077")])
def test_cfg077_unprobed_is_the_2_14_target(fixtures, name, fid):
    report = validate_config(load_config(fixtures / "eval_configs" / name))
    [finding] = _ids(report.findings, fid)
    assert finding.severity == "info" and "written for the 2.15 target" in finding.message


# -- every other fixture stays clean ----------------------------------------------

OWN = {"enum_tool_args", "thinking_judged", "stale_markers"}


@pytest.mark.parametrize(
    "name",
    sorted(p.name for p in (FIXTURES / "agents").iterdir() if p.is_dir() and p.name not in OWN),
)
def test_other_agent_fixtures_have_no_new_findings(name):
    facts = extract_module(FIXTURES / "agents" / name)
    found = (
        enum_tool_arg_findings(facts)
        + stale_marker_findings(facts)
        + thought_grading_findings(facts, [])
    )
    assert found == [], [f.message for f in found]


@pytest.mark.parametrize(
    "path",
    sorted(
        p for p in (FIXTURES / "eval_configs").glob("*.json") if not p.name.startswith("pass_k")
    ),
    ids=lambda p: p.name,
)
def test_other_config_fixtures_have_no_cfg078(path):
    for version in (None, "2.13.0", "main"):
        assert not _ids(validate_config(load_config(path), adk_version=version).findings, "CFG078")


def test_fixtures_and_templates_have_no_stale_markers(plugin_root):
    """What an agent built or reviewed with this plugin reads: the fixtures and
    every template. (The plugin's own docs describe the rule and may quote it.)"""
    hits = []
    paths = [
        *(plugin_root / "tests/fixtures").rglob("*"),
        *plugin_root.glob("skills/*/assets/**/*"),
    ]
    for path in paths:
        if (
            not path.is_file()
            or path.suffix not in (".md", ".py", ".tmpl", ".json", ".yaml")
            or "__pycache__" in path.parts
            or "stale_markers" in path.parts
            or path == plugin_root / "tests/fixtures/README.md"
        ):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        hits += [f"{path}:{n}" for n, _ in stale_marker_lines(text, bare=False)]
    assert hits == []
