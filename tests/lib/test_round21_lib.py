"""Rules for sync round 21 (ADK 2.17.0 and 2.17.1, released 2026-12-17).

The target moves to 2.17 (`==2.17.*` installs 2.17.1). 2.17.0 ships every fix
the round-19/20 rules gate on, so those gates move to 2.17.0 and an unprobed
runner counts as fixed; main after the fork reads 2.17.1, so main-only gates
compare against 2.17.2. New: AGT099 (a search tool next to transfer targets;
the unnumbered aliases count as Gemini 3+ from 2.17.1, `8921b94f3`), AGT100
(an agent callback that only sets an event action, `9cce97796`), AGT101
(`RetryConfig(exceptions=...)` that is not a collection, `0b1ab1175`), AGT102
(a tool parameter naming the caller, heuristic), SIM035 (an alias simulator or
matcher model gets the thinking budget on 2.15.0-2.17.0) and CFG081 (the
rubric final-response metric on a `before_agent_callback` reply,
`e75abd740`)."""

import json
import textwrap
from pathlib import Path

import pytest
from adk_skills import ADK_TARGET
from adk_skills.env import ADK_REQUIREMENT, pinned_adk_version
from adk_skills.eval_config import (
    ALIAS_THINKING_FIXED_SINCE,
    CALLBACK_REPLY_FIX,
    THINKING_LEVEL_SINCE,
    LoadedConfig,
    load_config,
    validate_config,
)
from adk_skills.evalset import SESSION_EVENTS_SINCE
from adk_skills.tools_ast import (
    ACTION_ONLY_FIX,
    ACTION_ONLY_FIXED_SINCE,
    ACTION_ONLY_INFO_FIX,
    CALLER_ID_FIX,
    LIVE_2_16_BUGS_FIXED_SINCE,
    RETRY_EXCEPTIONS_FIX,
    RETRY_EXCEPTIONS_FIXED_SINCE,
    SEARCH_CHILD_FIX,
    SEARCH_TRANSFER_FIX,
    action_only_callback_findings,
    before_agent_reply_callbacks,
    caller_id_param_findings,
    extract_module,
    gemini_generation,
    gemini_model_name,
    retry_exception_findings,
    search_transfer_findings,
)

PLUGIN_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = PLUGIN_ROOT / "tests" / "fixtures"
AGENTS = FIXTURES / "agents"
CONFIGS = FIXTURES / "eval_configs"
OWN = {
    "search_transfer",
    "search_transfer_ok",
    "action_callback",
    "action_callback_ok",
    "retry_exceptions",
    "retry_exceptions_ok",
    "caller_id_tool",
    "caller_id_tool_ok",
    "callback_reply",
    "callback_reply_ok",
}
#: Runners through 2.17.1 (None = unprobed, the 2.17 target, which installs 2.17.1).
THROUGH_2_17_1 = [None, "2.16.1", "2.17.0", "2.17", "2.17.1"]
#: Runners with main's fixes after 2.17.1.
AFTER_2_17_1 = ["2.17.2", "main", "0a39bd4e6"]


def _project(tmp_path, **files):
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))
    return extract_module(tmp_path)


def _where(found):
    return [(f.severity, f.locator) for f in found]


# -- the target and the gates ------------------------------------------------------------------


def test_the_target_is_2_17():
    assert ADK_TARGET == "2.17"
    assert ADK_REQUIREMENT == "google-adk[eval]==2.17.*"


def test_the_round_19_and_20_fixes_ship_in_2_17_0():
    assert LIVE_2_16_BUGS_FIXED_SINCE == "2.17.0"
    assert SESSION_EVENTS_SINCE == "2.17.0"


def test_main_only_gates_compare_against_2_17_2():
    assert ACTION_ONLY_FIXED_SINCE == RETRY_EXCEPTIONS_FIXED_SINCE == "2.17.2"
    assert THINKING_LEVEL_SINCE == "2.15.0" and ALIAS_THINKING_FIXED_SINCE == "2.17.1"


def test_the_recipes_templates_need_2_17_1():
    base = PLUGIN_ROOT / "skills/agent-create/assets/templates/recipes"
    for name in ("pyproject.toml.tmpl", "README.md.tmpl"):
        text = (base / name).read_text(encoding="utf-8")
        assert "google-adk[eval]>=2.17.1,<3" in text, name
        assert pinned_adk_version(text) == "2.17.1"


def test_the_fake_runner_reports_2_17_1_with_the_detail_fix():
    text = (FIXTURES / "bin" / "fake_adk.py").read_text(encoding="utf-8")
    assert 'os.environ.get("FAKE_ADK_VERSION", "2.17.1")' in text
    assert 'return "1" if parts >= (2, 16) else "0"' in text


# -- Gemini names, the way ADK 2.17.1 reads them ------------------------------------------------


@pytest.mark.parametrize(
    "model, generation",
    [
        ("gemini-flash-latest", "alias"),
        ("gemini-pro-latest", "alias"),
        ("gemini-flash-lite-latest", "alias"),
        ("models/gemini-flash-latest", "alias"),
        ("projects/p/locations/global/publishers/google/models/gemini-flash-latest", "alias"),
        ("gemini-embedding-001", "alias"),  # an oddity of 2.17.1, harmless
        ("gemini-2.5-flash", "pre3"),
        ("gemini-2.0-flash", "pre3"),
        ("gemini-1.5-pro-002", "pre3"),
        ("gemini/gemini-2.5-flash", "pre3"),
        ("gemini-pro", "pre3"),
        ("gemini-pro-vision", "pre3"),
        ("gemini-ultra", "pre3"),
        ("gemini-exp-1206", "pre3"),
        ("gemini-live-2.5-flash-preview", "pre3"),
        ("gemini-robotics-er-1.5-preview", "pre3"),
        ("gemini-3-flash-preview", "current"),
        ("gemini-3.1-pro", "current"),
        ("gemini-4-carbon", "current"),
        ("openrouter/google/gemini-3-pro", "current"),
        ("gpt-5-mini", None),
        ("openai/gpt-5-mini", None),
        ("claude-sonnet-4-5", None),
        ("", None),
        (None, None),
    ],
)
def test_gemini_generation_mirrors_adk_2_17_1(model, generation):
    assert gemini_generation(model) == generation


def test_gemini_model_name_strips_paths_and_prefixes():
    assert gemini_model_name("models/gemini-2.5-flash") == "gemini-2.5-flash"
    assert gemini_model_name("apigee/v1/gemini-2.5-flash") == "gemini-2.5-flash"
    assert gemini_model_name("projects/x") == "projects/x"
    assert gemini_model_name("openai/gpt-5") == "openai/gpt-5"


# -- AGT099 ---------------------------------------------------------------------------------------


def _agt099(path, version=None, env_model=None):
    return search_transfer_findings(extract_module(path), adk_version=version, env_model=env_model)


ALWAYS = [("error", "line 45"), ("error", "line 53"), ("info", "line 61")]


@pytest.mark.parametrize("version", ["2.16.1", "2.17.0", "2.16", "2.15.1", "2.12.0"])
def test_agt099_the_alias_raises_through_2_17_0(version):
    found = _agt099(AGENTS / "search_transfer", version)
    assert _where(found) == [("error", "line 35"), *ALWAYS]
    concierge = found[0]
    assert concierge.id == "AGT099" and concierge.area == "tool"
    assert concierge.fix == SEARCH_TRANSFER_FIX
    assert concierge.message.startswith(
        "LlmAgent 'concierge' has `google_search` and transfer-target sub-agents (`booking`) "
        "on `gemini-flash-latest`: ADK raises `ValueError: Agent ... has sub-agent transfer "
        "targets but is configured with GoogleSearchTool`"
    )
    assert "through ADK 2.17.0 an unnumbered alias counts as older than Gemini 3" in (
        concierge.message
    )
    assert "`8921b94f3`" in concierge.message
    assert concierge.message.endswith(f"(runner {version})")


@pytest.mark.parametrize("version", [None, "2.17.1", "2.17.2", "2.18", "main", "0a39bd4e6"])
def test_agt099_the_alias_is_current_from_2_17_1(version):
    found = _agt099(AGENTS / "search_transfer", version)
    assert _where(found) == ALWAYS
    research, corporate, visa = found
    assert "`VertexAiSearchTool(...)`" in research.message
    assert "on `gemini-2.5-flash`" in research.message
    assert "Gemini models before 3 cannot combine built-in search" in research.message
    assert "configured with EnterpriseWebSearchTool" in corporate.message
    assert "(`policy_clerk`)" in corporate.message and "on `gemini-pro`" in corporate.message
    assert visa.message.startswith(
        "LlmAgent 'visa_checker' has `GoogleSearchTool(...)` on `gemini-2.5-flash` and is a "
        "transfer target of LlmAgent 'triage': ADK sends it no `transfer_to_agent`"
    )
    assert visa.fix == SEARCH_CHILD_FIX
    runner = version or "not probed, so written for the 2.17 target"
    assert all(f.message.endswith(f"(runner {runner})") for f in found)


@pytest.mark.parametrize("version", ["2.11.0", "2.9.2"])
def test_agt099_every_model_raised_before_2_12(version):
    found = _agt099(AGENTS / "search_transfer", version)
    assert _where(found) == [("error", "line 35"), *ALWAYS, ("error", "line 74")]
    assert "before ADK 2.12.0 (`6d52a23b8`) the check ignores the model" in found[-1].message
    ok = _agt099(AGENTS / "search_transfer_ok", version)
    assert _where(ok) == [("error", "line 38"), ("error", "line 46")]


@pytest.mark.parametrize("version", [None, "2.12.0", "2.16.1", "2.17.0", "2.17.1", "main"])
def test_agt099_ok_fixture_is_silent_from_2_12(version):
    assert _agt099(AGENTS / "search_transfer_ok", version) == []


def test_agt099_follows_the_agents_model_name():
    """`os.getenv("MODEL_NAME", ...)` reads the agent's .env value when given."""
    found = _agt099(AGENTS / "search_transfer", "2.16.1", env_model="gemini-3-flash-preview")
    assert "line 35" not in [f.locator for f in found]
    found = _agt099(AGENTS / "search_transfer", None, env_model="gemini-2.5-flash")
    assert found[0].locator == "line 35" and "on `gemini-2.5-flash`" in found[0].message


_SEARCH_HEAD = """\
from google.adk.agents import LlmAgent
from google.adk.agents.llm_agent import AgentMode
from google.adk.tools import google_search
from google.adk.tools.google_search_tool import GoogleSearchTool

helper = LlmAgent(name="helper", instruction="Help.")
"""


@pytest.mark.parametrize(
    "body, severities",
    [
        # a variable holding the tool, and a list constant of tools
        ("SEARCH = GoogleSearchTool()\nTOOLS = [SEARCH]\n", ["error"]),
        # bypass read through a constant
        ("BYPASS = True\nSEARCH = GoogleSearchTool(bypass_multi_tools_limit=BYPASS)\n", []),
        # an unreadable bypass is left alone
        ("SEARCH = GoogleSearchTool(bypass_multi_tools_limit=flag())\n", []),
        ("SEARCH = GoogleSearchTool(bypass_multi_tools_limit=False)\n", ["error"]),
    ],
)
def test_agt099_reads_the_tool(tmp_path, body, severities):
    tools = "TOOLS" if "TOOLS" in body else "[SEARCH]"
    text = (
        _SEARCH_HEAD
        + body
        + f"root_agent = LlmAgent(name='r', model='gemini-2.5-flash', tools={tools}, "
        "sub_agents=[helper])\n"
    )
    facts = _project(tmp_path, **{"agent.py": text})
    assert [f.severity for f in search_transfer_findings(facts)] == severities


@pytest.mark.parametrize(
    "child, severities",
    [
        ("LlmAgent(name='c', instruction='x')", ["error"]),
        ("LlmAgent(name='c', instruction='x', mode='task')", []),
        ("LlmAgent(name='c', instruction='x', mode=AgentMode.SINGLE_TURN)", []),
        ("LlmAgent(name='c', instruction='x', mode=pick_mode())", []),
        ("make_child()", ["error"]),  # a factory: a transfer target unless told otherwise
    ],
)
def test_agt099_reads_the_sub_agent_mode(tmp_path, child, severities):
    text = (
        _SEARCH_HEAD
        + "def make_child():\n    return LlmAgent(name='c', instruction='x')\n\n\n"
        + f"root_agent = LlmAgent(name='r', model='gemini-2.0-flash', tools=[google_search], "
        f"sub_agents=[{child}])\n"
    )
    facts = _project(tmp_path, **{"agent.py": text})
    assert [f.severity for f in search_transfer_findings(facts)] == severities


def test_agt099_inherits_the_model_and_skips_an_unread_one(tmp_path):
    text = (
        _SEARCH_HEAD
        + "searcher = LlmAgent(name='s', instruction='x', tools=[google_search])\n"
        + "lead = LlmAgent(name='lead', instruction='x', tools=[google_search], "
        "sub_agents=[helper])\n"
        + "root_agent = LlmAgent(name='r', model=MODEL, sub_agents=[searcher, lead])\n"
    )
    facts = _project(tmp_path, **{"agent.py": text})
    assert search_transfer_findings(facts, adk_version="2.16.1") == []
    facts = _project(tmp_path, **{"agent.py": "MODEL = 'gemini-flash-latest'\n" + text})
    found = search_transfer_findings(facts, adk_version="2.16.1")
    assert [(f.severity, f.message.split(" has ")[0]) for f in found] == [
        ("info", "LlmAgent 's'"),
        ("error", "LlmAgent 'lead'"),
    ]
    assert search_transfer_findings(facts, adk_version="2.17.1") == []


def test_agt099_a_foreign_search_tool_is_not_adk(tmp_path):
    text = """\
    from acme.search import google_search
    from google.adk.agents import LlmAgent

    helper = LlmAgent(name="helper", instruction="Help.")
    root_agent = LlmAgent(
        name="r", model="gemini-2.5-flash", tools=[google_search], sub_agents=[helper]
    )
    """
    assert search_transfer_findings(_project(tmp_path, **{"agent.py": text})) == []


# -- AGT100 ---------------------------------------------------------------------------------------


def _agt100(path, version=None):
    return action_only_callback_findings(extract_module(path), adk_version=version)


@pytest.mark.parametrize("version", [*THROUGH_2_17_1, "2.9.2"])
def test_agt100_warns_through_2_17_1(version):
    found = _agt100(AGENTS / "action_callback", version)
    assert _where(found) == [("warn", "line 19"), ("warn", "line 25"), ("warn", "line 30")]
    stop, route, audit = found
    assert all(f.id == "AGT100" and f.area == "agent" and f.fix == ACTION_ONLY_FIX for f in found)
    assert stop.message.startswith(
        "`stop_when_approved` (after_agent_callback of LlmAgent 'reviewer') sets only "
        "`actions.escalate`, without a state write or returned content"
    )
    assert "the loop runs on to `max_iterations`" in stop.message
    assert "four model calls instead of one" in stop.message
    assert "`actions.transfer_to_agent`" in route.message and "max_iterations" not in route.message
    assert audit.message.startswith(
        "plugin `AuditPlugin.after_agent_callback` sets only `actions.skip_summarization`"
    )
    assert all("`9cce97796` (main after 2.17.1) emits it" in f.message for f in found)
    runner = version or "not probed, so written for the 2.17 target"
    assert all(f.message.endswith(f"(runner {runner})") for f in found)


@pytest.mark.parametrize("version", AFTER_2_17_1)
def test_agt100_info_once_main_emits_the_action(version):
    found = _agt100(AGENTS / "action_callback", version)
    assert [f.severity for f in found] == ["info"] * 3
    assert all(f.fix == ACTION_ONLY_INFO_FIX for f in found)
    assert "ADK emits such an action as its own event" in found[0].message


@pytest.mark.parametrize("version", [*THROUGH_2_17_1, *AFTER_2_17_1])
def test_agt100_ok_fixture_is_silent(version):
    assert _agt100(AGENTS / "action_callback_ok", version) == []


@pytest.mark.parametrize(
    "body, flagged",
    [
        ("    ctx.actions.escalate = True\n", True),
        ("    ctx._event_actions.escalate = True\n", True),
        ("    ctx.actions.escalate = True\n    ctx.state['k'] += 1\n", False),
        ("    ctx.actions.escalate = True\n    del ctx.state['k']\n", False),
        ("    ctx.actions.escalate = True\n    ctx.state.setdefault('k', 1)\n", False),
        ("    ctx.actions.escalate = True\n    return 'stop'\n", False),
        ("    ctx.actions.escalate = None\n", False),
        ("    def inner():\n        ctx.actions.escalate = True\n    inner()\n", False),
        ("    ctx.actions.escalate = True\n    return None\n", True),
    ],
)
def test_agt100_reads_the_callback_body(tmp_path, body, flagged):
    text = (
        "from google.adk.agents import LlmAgent\n\n\n"
        "def cb(ctx):\n" + body + "\n\n"
        "root_agent = LlmAgent(name='a', model='gemini-flash-latest', after_agent_callback=cb)\n"
    )
    facts = _project(tmp_path, **{"agent.py": text})
    assert bool(action_only_callback_findings(facts)) is flagged


def test_agt100_only_agent_callbacks_of_an_adk_project(tmp_path):
    text = """\
    def cb(ctx):
        ctx.actions.escalate = True


    agent = make_agent(after_agent_callback=cb)
    """
    assert action_only_callback_findings(_project(tmp_path, **{"agent.py": text})) == []


# -- AGT101 ---------------------------------------------------------------------------------------


def _agt101(path, version=None):
    return retry_exception_findings(extract_module(path), adk_version=version)


LINES = ["line 31", "line 32", "line 34", "line 37", "line 38"]


@pytest.mark.parametrize("version", [*THROUGH_2_17_1, "2.9.2"])
def test_agt101_through_2_17_1(version):
    found = _agt101(AGENTS / "retry_exceptions", version)
    assert _where(found) == list(zip(["warn", "warn", "error", "error", "info"], LINES))
    text, paren, cls, own, mapping = found
    assert all(f.id == "AGT101" and f.fix == RETRY_EXCEPTIONS_FIX for f in found)
    assert text.message.startswith(
        "`RetryConfig(exceptions='TimeoutError')` passes a string, not a list: through ADK "
        "2.17.1 it is split into characters (['T', 'i', 'm', ...])"
    )
    assert "never retried" in text.message and "`0b1ab1175`" in text.message
    assert "(['V', 'a', 'l', ...])" in paren.message
    assert "`TypeError: 'type' object is not iterable`" in cls.message
    assert own.message.startswith("`RetryConfig(exceptions=QuotaExhausted)` passes the class")
    assert "its keys are taken as the exception names" in mapping.message


@pytest.mark.parametrize("version", AFTER_2_17_1)
def test_agt101_errors_where_main_validates(version):
    found = _agt101(AGENTS / "retry_exceptions", version)
    assert _where(found) == [("error", line) for line in LINES]
    assert "building it raises `ValidationError`" in found[0].message
    assert "raises `ValidationError`" in found[4].message


@pytest.mark.parametrize("version", [*THROUGH_2_17_1, *AFTER_2_17_1])
def test_agt101_ok_fixture_is_silent(version):
    assert _agt101(AGENTS / "retry_exceptions_ok", version) == []


@pytest.mark.parametrize(
    "value, severity",
    [
        ("'TimeoutError'", "warn"),
        ("ONE", "warn"),  # a module constant holding a string
        ("TimeoutError", "error"),
        ("asyncio.TimeoutError", "error"),
        ("PaymentDeclined", "error"),  # ends in neither, but derives from an exception
        ("Settings", None),  # a plain class
        ("policy", None),  # a variable
        ("{'TimeoutError': 1}", "info"),
        ("['TimeoutError']", None),
    ],
)
def test_agt101_judges_only_clear_shapes(tmp_path, value, severity):
    text = (
        "import asyncio\n\nfrom google.adk.workflow import RetryConfig\n\n"
        "ONE = 'TimeoutError'\n\n\n"
        "class Declined(Exception):\n    pass\n\n\n"
        "class PaymentDeclined(Declined):\n    pass\n\n\n"
        "class Settings:\n    pass\n\n\n"
        f"def build(policy):\n    return RetryConfig(exceptions={value})\n"
    )
    facts = _project(tmp_path, **{"agent.py": text})
    found = retry_exception_findings(facts)
    assert [f.severity for f in found] == ([severity] if severity else [])


def test_agt101_another_librarys_retry_config(tmp_path):
    text = """\
    from google.adk.agents import LlmAgent
    from tenacity_like import RetryConfig

    policy = RetryConfig(exceptions="TimeoutError")
    """
    assert retry_exception_findings(_project(tmp_path, **{"agent.py": text})) == []


# -- AGT102 ---------------------------------------------------------------------------------------


def test_agt102_one_info_per_tool():
    found = caller_id_param_findings(extract_module(AGENTS / "caller_id_tool"))
    assert _where(found) == [("info", "line 13"), ("info", "line 18"), ("info", "line 23")]
    history, refund, contact = found
    assert all(f.id == "AGT102" and f.area == "tool" and f.fix == CALLER_ID_FIX for f in found)
    assert history.message.startswith(
        "tool 'order_history' takes `customer_id` as an argument, and the model fills every "
        "tool argument"
    )
    assert "`account_id`, `tenant_id` as arguments" in refund.message
    assert "tool 'update_contact' takes `user_id`" in contact.message
    assert "tool_context.user_id" in CALLER_ID_FIX
    assert "check inside the tool that the caller may see that record" in CALLER_ID_FIX


def test_agt102_ok_fixture_is_silent():
    assert caller_id_param_findings(extract_module(AGENTS / "caller_id_tool_ok")) == []


# -- AGT099-AGT102 elsewhere ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "name", sorted(p.name for p in AGENTS.iterdir() if p.is_dir() and p.name not in OWN)
)
def test_other_agent_fixtures_have_none_of_them(name):
    facts = extract_module(AGENTS / name)
    for version in (None, "2.16.1"):
        assert search_transfer_findings(facts, adk_version=version) == [], version
        assert action_only_callback_findings(facts, adk_version=version) == [], version
        assert retry_exception_findings(facts, adk_version=version) == [], version
    assert caller_id_param_findings(facts) == []


# -- SIM035 ---------------------------------------------------------------------------------------


def _sim035(path, version):
    report = validate_config(load_config(path), adk_version=version)
    return [f for f in report.findings if f.id == "SIM035"]


@pytest.mark.parametrize("version", ["2.15.0", "2.16.1", "2.17.0", "2.17", "2.15"])
def test_sim035_on_the_releases_that_send_the_alias_a_budget(version):
    found = _sim035(CONFIGS / "alias_thinking.json", version)
    assert [(f.severity, f.locator) for f in found] == [
        ("info", "user_simulator_config.model"),
        ("info", "criteria.tool_parameter_match.args_matcher.default_matcher.model"),
        ("info", "criteria.tool_parameter_match.args_matcher.per_arg_matchers.justification.model"),
    ]
    simulator, default, per_arg = found
    assert all(f.area == "simulation" for f in found)
    assert simulator.message.startswith(
        "the user simulator's `model` is `gemini-flash-latest` with no thinking config of its "
        f"own: ADK {version} sends it the default thinking budget (10240 tokens)"
    )
    assert "upstream says current Gemini models reject a budget with a 400 (not measured" in (
        simulator.message
    )
    assert '"model_configuration"' in simulator.fix and "2.17.1" in simulator.fix
    assert "`gemini-pro-latest`" in default.message and "(512 tokens)" in default.message
    assert "`gemini-flash-lite-latest`" in per_arg.message
    assert "`generate_content_config`" in per_arg.fix


@pytest.mark.parametrize("version", [None, "2.14.1", "2.9.2", "2.17.1", "2.17.2", "main"])
def test_sim035_silent_elsewhere(version):
    assert _sim035(CONFIGS / "alias_thinking.json", version) == []


@pytest.mark.parametrize("version", [None, "2.15.0", "2.17.0", "main"])
def test_sim035_ok_config_is_silent(version):
    assert _sim035(CONFIGS / "alias_thinking_ok.json", version) == []


def test_sim035_reads_the_llm_audio_simulator(tmp_path):
    path = tmp_path / "test_config.json"
    path.write_text(
        json.dumps(
            {
                "criteria": {"safety_v1": 0.8},
                "user_simulator_config": {"type": "llm_audio", "model": "gemini-pro-latest"},
            }
        )
    )
    assert [f.locator for f in _sim035(path, "2.16.1")] == ["user_simulator_config.model"]


# -- CFG081 ---------------------------------------------------------------------------------------


def _cfg081(agent, version, agent_dir=True):
    loaded = load_config(AGENTS / agent / "test_config.json")
    report = validate_config(
        loaded, adk_version=version, agent_dir=AGENTS / agent if agent_dir else None
    )
    return [f for f in report.findings if f.id == "CFG081"]


@pytest.mark.parametrize("version", [None, "2.10.0", "2.14.1", "2.16.1", "2.17.0", "2.17.1"])
def test_cfg081_info_from_2_10_through_2_17_1(version):
    [finding] = _cfg081("callback_reply", version)
    assert finding.severity == "info" and finding.area == "config"
    assert finding.locator == "criteria.rubric_based_final_response_quality_v1"
    assert finding.message.startswith(
        "`rubric_based_final_response_quality_v1` cannot score a case that a "
        "`before_agent_callback` answers: `block_after_hours` (LlmAgent 'expense_assistant', "
        "agent.py line 16) can return content"
    )
    assert "NOT_EVALUATED" in finding.message and "`e75abd740`" in finding.message
    assert finding.fix == CALLBACK_REPLY_FIX


@pytest.mark.parametrize("version", ["2.9.2", "2.9", "2.17.2", "main"])
def test_cfg081_silent_where_the_reply_is_scored(version):
    assert _cfg081("callback_reply", version) == []


def test_cfg081_needs_the_agent_and_a_replying_callback():
    assert _cfg081("callback_reply", None, agent_dir=False) == []
    assert _cfg081("callback_reply_ok", None) == []
    assert _cfg081("callback_reply_ok", "2.16.1") == []


def test_cfg081_only_for_the_final_response_rubric(tmp_path):
    doc = {"criteria": {"final_response_match_v2": 0.8}}
    loaded = LoadedConfig(str(tmp_path / "c.json"), doc, raw=doc)
    report = validate_config(loaded, agent_dir=AGENTS / "callback_reply")
    assert not [f for f in report.findings if f.id == "CFG081"]


def test_before_agent_reply_callbacks_reads_names_and_plugins(tmp_path):
    text = """\
    from google.adk.agents import LlmAgent
    from google.adk.plugins.base_plugin import BasePlugin
    from google.genai import types
    from google.genai.types import ModelContent


    def gate(callback_context):
        reply = types.Content(role="model", parts=[])
        return reply


    class Gate(BasePlugin):
        async def before_agent_callback(self, *, agent, callback_context):
            return ModelContent("closed")


    root_agent = LlmAgent(name="a", model="gemini-flash-latest", before_agent_callback=[gate])
    """
    facts = _project(tmp_path, **{"agent.py": text})
    found = [(name, owner, line) for _, name, owner, line in before_agent_reply_callbacks(facts)]
    assert found == [
        ("before_agent_callback", "plugin `Gate`", 14),
        ("gate", "LlmAgent 'a'", 9),
    ]
