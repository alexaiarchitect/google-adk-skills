"""Rules for sync round 16 (ADK 2.15.1, tag `4798b7fe4`, released 2026-11-24).

2.15.1 is 2.15.0 plus four fixes. The target was 2.15 then (`==2.15.*` installed
2.15.1; 2.16 since round 18), so an unprobed runner takes the 2.15.1 branch. New: AGT090, Claude
sampling settings (`temperature` / `top_p` / `top_k`) in an agent's
`generate_content_config` (`debf43da4`, main `1c384506e`,
`models/anthropic_llm.py`): error on 2.15.0 and older, where anthropic 1.0+
raises `TypeError` on every request; warn from 2.15.1, on main or unprobed,
where they are dropped with a UserWarning on anthropic 2.x; info when thinking
or effort is also on (dropped on every version)."""

import textwrap
from pathlib import Path

import pytest
from adk_skills import ADK_TARGET
from adk_skills.env import runner_at_least, version_at_least
from adk_skills.tools_ast import (
    CLAUDE_SAMPLING_ERROR_FIX,
    CLAUDE_SAMPLING_INFO_FIX,
    CLAUDE_SAMPLING_SINCE,
    CLAUDE_SAMPLING_WARN_FIX,
    claude_sampling_findings,
    extract_module,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
AGENTS = FIXTURES / "agents"
OLDER = ["2.9.2", "2.14.1", "2.15.0"]
NEWER = ["2.15.1", "main", "2.16.0.dev1", None]
SOURCE = (
    "adk-python `debf43da4` (2.15.1; main `1c384506e`): `models/anthropic_llm.py` "
    "(`_build_anthropic_kwargs`, `_client_rejects_sampling`)"
)
REMOVED = (
    "`UserWarning: Sampling parameters (temperature, top_p, top_k) are ignored because "
    "Claude API version 2026-10-21 removed them.`"
)
THINKING = (
    "`UserWarning: Sampling parameters (temperature, top_p, top_k) are ignored because "
    "thinking/effort is enabled.`"
)


def _agent(tmp_path, body):
    (tmp_path / "__init__.py").write_text("from . import agent  # noqa: F401\n")
    (tmp_path / "agent.py").write_text(textwrap.dedent(body))
    return extract_module(tmp_path)


def _findings(fixture, version):
    return claude_sampling_findings(extract_module(AGENTS / fixture), adk_version=version)


# -- the gate ---------------------------------------------------------------------------


def test_the_target_is_2_16_and_the_gate_is_2_15_1():
    assert ADK_TARGET == "2.16"
    assert CLAUDE_SAMPLING_SINCE == "2.15.1"


def test_versions_compare_three_components():
    assert version_at_least("2.15.1", "2.15.1") and not version_at_least("2.15.0", "2.15.1")
    assert version_at_least("2.15.10", "2.15.1") and not version_at_least("2.9.9", "2.15.1")


@pytest.mark.parametrize("version", OLDER)
def test_older_runners_lack_the_fix(version):
    assert runner_at_least(version, CLAUDE_SAMPLING_SINCE, unprobed=True) is False


@pytest.mark.parametrize("version", NEWER)
def test_2_15_1_main_and_unprobed_have_it(version):
    assert runner_at_least(version, CLAUDE_SAMPLING_SINCE, unprobed=True) is True


# -- AGT090 on the fixtures -------------------------------------------------------------


@pytest.mark.parametrize("version", OLDER)
def test_agt090_error_on_2_15_0_and_older(version):
    findings = _findings("claude_sampling_set", version)
    assert [(f.severity, f.locator) for f in findings] == [
        ("error", "line 55"),
        ("error", "line 64"),
    ]
    policy, root = findings
    assert policy.message == (
        "Agent 'policy_agent': `generate_content_config` sets `top_k` on the Claude model "
        f"`Claude('claude-sonnet-4-6')`: on ADK {version}, with anthropic 1.0 or later "
        "installed, which a fresh install gets, every request raises `TypeError: "
        "AsyncMessages.create() got an unexpected keyword argument 'top_k'` (2.15.1 fixes "
        "it, `debf43da4`); only anthropic 0.x still accepts them"
    )
    assert (
        "sets `temperature`, `top_p` on the Claude model `claude-sonnet-4-6` (the "
        "environment default)" in root.message
    )
    assert "unexpected keyword argument 'temperature'" in root.message
    for finding in findings:
        assert finding.id == "AGT090" and finding.area == "models"
        assert finding.fix == CLAUDE_SAMPLING_ERROR_FIX and finding.source == SOURCE
        assert finding.path.endswith("agent.py")


@pytest.mark.parametrize(
    "version, runner",
    [
        ("2.15.1", "runner 2.15.1"),
        ("main", "runner main"),
        (None, "unprobed: the 2.16 target"),
    ],
)
def test_agt090_warn_on_2_15_1_main_and_unprobed(version, runner):
    findings = _findings("claude_sampling_set", version)
    assert [f.severity for f in findings] == ["warn", "warn"]
    for finding in findings:
        assert REMOVED in finding.message
        assert "so a `temperature=0` set for reproducible evals does nothing" in finding.message
        assert "sent through `extra_body`" in finding.message
        assert finding.message.endswith(f"({runner})")
        assert finding.fix == CLAUDE_SAMPLING_WARN_FIX and finding.source == SOURCE


@pytest.mark.parametrize("version", OLDER + NEWER)
def test_agt090_info_when_thinking_or_effort_is_on(version):
    findings = _findings("claude_sampling_thinking", version)
    assert [(f.severity, f.locator) for f in findings] == [("info", "line 32"), ("info", "line 44")]
    audit, root = findings
    assert "`Claude()` with `thinking_budget=-1` also set" in audit.message
    assert "`AnthropicLlm('claude-opus-4-7')` with `effort` also set" in root.message
    for finding in findings:
        assert THINKING in finding.message
        assert finding.fix == CLAUDE_SAMPLING_INFO_FIX


@pytest.mark.parametrize("fixture", ["claude_litellm_sampling", "claude_no_sampling"])
@pytest.mark.parametrize("version", OLDER + NEWER)
def test_agt090_silent_fixtures(fixture, version):
    assert _findings(fixture, version) == []


def test_agt090_wording():
    assert CLAUDE_SAMPLING_ERROR_FIX.startswith(
        "upgrade to 2.15.1 or remove the sampling fields (or pin `anthropic<1`)"
    )
    assert CLAUDE_SAMPLING_WARN_FIX.startswith(
        "remove the fields (they are ignored) or pin an API version before 2026-10-21 on "
        "your own `AsyncAnthropic` client if the model must sample"
    )


# -- shapes -----------------------------------------------------------------------------

HEADER = """
    import os
    from google.adk.agents import Agent, LlmAgent
    from google.adk.models import AnthropicGenerateContentConfig, Claude
    from google.adk.models.anthropic_llm import AnthropicLlm
    from google.adk.models.lite_llm import LiteLlm
    from google.genai import types

    CLAUDE_ID = "claude-sonnet-4-6"
    CLAUDE = Claude(model=CLAUDE_ID)
    SAMPLING = types.GenerateContentConfig(temperature=0.2)
    NOTHING = None
"""


@pytest.mark.parametrize(
    "model, config, expected",
    [
        ('"claude-sonnet-4-6"', "types.GenerateContentConfig(temperature=0.2)", ["error"]),
        ("CLAUDE_ID", "SAMPLING", ["error"]),
        ("CLAUDE", "{'top_p': 0.5}", ["error"]),
        ('os.getenv("MODEL_NAME", "claude-sonnet-4-6")', "SAMPLING", ["error"]),
        ("AnthropicLlm()", "AnthropicGenerateContentConfig(top_k=5)", ["error"]),
        (
            'AnthropicLlm(model="claude-opus-4-7")',
            "types.GenerateContentConfig(top_p=0.9)",
            ["error"],
        ),
        ('Claude("claude-sonnet-4-6")', "types.GenerateContentConfig(temperature=NOTHING)", []),
        ('"claude-sonnet-4-6"', "types.GenerateContentConfig(temperature=None)", []),
        ('"claude-sonnet-4-6"', "types.GenerateContentConfig(max_output_tokens=512)", []),
        (
            '"claude-sonnet-4-6"',
            (
                "types.GenerateContentConfig(temperature=0.2, "
                "thinking_config=types.ThinkingConfig(thinking_budget=2048))"
            ),
            ["info"],
        ),
        (
            '"claude-sonnet-4-6"',
            (
                "types.GenerateContentConfig(temperature=0.2, "
                "thinking_config=types.ThinkingConfig(thinking_budget=0))"
            ),
            ["error"],
        ),
        (
            '"claude-sonnet-4-6"',
            "AnthropicGenerateContentConfig(temperature=0.2, effort=None)",
            ["error"],
        ),
        ('LiteLlm(model="anthropic/claude-sonnet-4-6")', "SAMPLING", []),
        ('LiteLlm(model="claude-sonnet-4-6")', "SAMPLING", []),
        ('"anthropic/claude-sonnet-4-6"', "SAMPLING", []),
        ('"gemini-flash-latest"', "SAMPLING", []),
        ('os.getenv("MODEL_NAME", "gemini-flash-latest")', "SAMPLING", []),
        ("make_model()", "SAMPLING", []),
    ],
)
def test_agt090_shapes(tmp_path, model, config, expected):
    facts = _agent(
        tmp_path,
        HEADER
        + f"""
    def make_model():
        return CLAUDE

    root_agent = LlmAgent(name="claims_agent", model={model}, instruction="Help.",
                          generate_content_config={config})
    """,
    )
    assert [f.severity for f in claude_sampling_findings(facts, adk_version="2.15.0")] == expected
    newer = ["warn" if s == "error" else s for s in expected]
    assert [f.severity for f in claude_sampling_findings(facts)] == newer


def test_agt090_names_the_first_field_set(tmp_path):
    facts = _agent(
        tmp_path,
        HEADER
        + """
    root_agent = Agent(name="a", model=CLAUDE,
                       generate_content_config=types.GenerateContentConfig(top_k=3, top_p=0.5))
    """,
    )
    (finding,) = claude_sampling_findings(facts, adk_version="2.14.1")
    assert "sets `top_p`, `top_k`" in finding.message
    assert "unexpected keyword argument 'top_p'" in finding.message
