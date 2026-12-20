"""Rules for sync round 19: three bugs that exist in ADK 2.16.0 and are fixed
on main after it (edf3caa80), each reproduced on a real install, and the
two-part version comparison. Round 20 found all three still live in 2.16.1, so
the gate moved to 2.16.2; round 21 found all three fixed in 2.17.0, so the gate
is 2.17.0 and an unprobed runner (the 2.17 target) counts as fixed.

AGT092, a plugin order that silently skips callbacks (`372c89a1a`); AGT093, a
graph handed to a `Workflow` without validation (`2fbd38dfb`); AGT094, an
`EvalSetResultsManager` subclass with the three-argument `save_eval_set_result`
(`0d3e18583`, 2.15.0-2.16.1). `2.16` compares equal to `2.16.0`."""

import json
import textwrap
from pathlib import Path

import pytest
from adk_skills.env import (
    pinned_adk_version,
    runner_at_least,
    tabulate_is_old,
    version_at_least,
)
from adk_skills.layout import detect_layout, project_python_files
from adk_skills.tools_ast import (
    LIVE_2_16_BUGS_FIXED_SINCE,
    MULTIMODAL_AGENT_FIX,
    MULTIMODAL_ORDER_FIX,
    RESULTS_MANAGER_FIX,
    SAVE_FILES_FIX,
    WORKFLOW_GRAPH_FIX,
    eval_results_manager_findings,
    extract_module,
    plugin_order_findings,
    workflow_graph_findings,
    workflow_retry_findings,
)

PLUGIN_ROOT = Path(__file__).resolve().parents[2]
AGENTS = PLUGIN_ROOT / "tests" / "fixtures" / "agents"
#: Runners with the bugs (round 21: unprobed is the 2.17 target, which has the fixes).
BUGGY = ["2.16.1", "2.16.2", "2.16", "2.16.0", "2.15.1", "2.15.0", "2.15"]
OLD = ["2.14.1", "2.9.2"]
FIXED = [None, "2.17.0", "2.17", "2.17.1", "main", "2.16.0.dev1", "edf3caa80"]
OWN = {"plugin_order", "plugin_order_save_files", "workflow_graph_nested", "results_manager"}


def _project(tmp_path, **files):
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))
    return extract_module(tmp_path)


# -- two-part versions ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "version, minimum, expected",
    [
        ("2.16", "2.16.0", True),
        ("2.16.0", "2.16", True),
        ("2.16", "2.16", True),
        ("2.15", "2.15.1", False),
        ("2.15.1", "2.15", True),
        ("2.16", "2.16.1", False),
        ("2.9", "2.10.0", False),
        ("2.10", "2.9.2", True),
        ("3", "2.16.0", True),
        ("2", "2.0.0", True),
        ("2.10.0rc1", "2.10", True),
    ],
)
def test_two_part_versions_equal_their_dot_zero(version, minimum, expected):
    assert version_at_least(version, minimum) is expected
    if version.replace(".", "").isdigit() and "." in version:
        for unprobed in (True, False):
            assert runner_at_least(version, minimum, unprobed=unprobed) is expected


def test_unparsable_and_unprobed_versions_are_unchanged():
    for minimum in ("2.16", "2.16.0"):
        for version in (None, "", "main", "edf3caa80"):
            assert version_at_least(version, minimum) is False
        for version in (None, "", "  "):
            assert runner_at_least(version, minimum, unprobed=True) is True
            assert runner_at_least(version, minimum, unprobed=False) is False
        for version in ("main", "edf3caa80", "2.9.0.dev1"):
            assert runner_at_least(version, minimum, unprobed=False) is True


@pytest.mark.parametrize(
    "version, old",
    [
        ("0.10", False),
        ("0.10.0", False),
        ("0.9", True),
        ("0.9.0", True),
        ("1", False),
        ("x", False),
    ],
)
def test_tabulate_comparison_is_unchanged(version, old):
    assert tabulate_is_old(version) is old


def test_the_lowest_pin_is_unchanged():
    assert pinned_adk_version("google-adk==2.16.*", "google-adk>=2.15.1") == "2.15.1"
    assert pinned_adk_version("google-adk>=2.15.1", "google-adk~=2.15") == "2.15"


def test_agt091_follows_a_two_part_version():
    facts = extract_module(AGENTS / "workflow_retry_assigned")
    assert [f.severity for f in workflow_retry_findings(facts, adk_version="2.16")] == ["error"]
    assert [f.severity for f in workflow_retry_findings(facts, adk_version="2.15")] == ["info"]


# -- AGT092 -----------------------------------------------------------------------------------


def _agt092(path, version=None):
    return plugin_order_findings(extract_module(path), adk_version=version)


@pytest.mark.parametrize("version", [*BUGGY, *OLD])
def test_agt092_warns_about_the_plugin_and_the_agent(version):
    [finding] = _agt092(AGENTS / "plugin_order", version)
    assert finding.id == "AGT092" and finding.severity == "warn" and finding.area == "agent"
    assert finding.path.endswith("agent.py") and finding.locator == "line 55"
    assert finding.message.startswith(
        "App 'plugin_order': through ADK 2.16.1 `MultimodalToolResultsPlugin` returns every "
        "ordinary tool result"
    )
    assert "`after_tool_callback` of `AuditPlugin` (listed later)" in finding.message
    assert "('receipt_reader' (agent.py line 43))" in finding.message
    runner = version or "not probed, so written for the 2.17 target"
    assert finding.message.endswith(f"`372c89a1a` (ADK 2.17.0) fixes it (runner {runner})")
    assert finding.fix == f"{MULTIMODAL_ORDER_FIX}; {MULTIMODAL_AGENT_FIX}"


@pytest.mark.parametrize("version", [*BUGGY, *OLD])
def test_agt092_info_for_save_files_without_an_artifact_service(version):
    [finding] = _agt092(AGENTS / "plugin_order_save_files", version)
    assert finding.severity == "info" and finding.locator == "line 28"
    assert "if the `Runner` has no artifact service" in finding.message
    assert "`on_user_message_callback` of `LoggingPlugin`" in finding.message
    assert finding.fix == SAVE_FILES_FIX


@pytest.mark.parametrize("version", FIXED)
@pytest.mark.parametrize("fixture", ["plugin_order", "plugin_order_save_files"])
def test_agt092_silent_with_the_fix(fixture, version):
    assert _agt092(AGENTS / fixture, version) == []


@pytest.mark.parametrize("version", [*BUGGY, *OLD, *FIXED])
def test_agt092_ok_fixture_is_silent(version):
    assert _agt092(AGENTS / "plugin_order_ok", version) == []


PLUGIN_HEAD = """\
from google.adk.agents import LlmAgent
from google.adk.apps import App
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.plugins.logging_plugin import LoggingPlugin
from google.adk.plugins.multimodal_tool_results_plugin import MultimodalToolResultsPlugin
from google.adk.plugins.save_files_as_artifacts_plugin import SaveFilesAsArtifactsPlugin
from google.adk.runners import InMemoryRunner, Runner


class Audit(BasePlugin):
    async def after_tool_callback(self, **kwargs):
        return None


class Counter(BasePlugin):
    async def before_model_callback(self, **kwargs):
        return None


root_agent = LlmAgent(name="a", model="gemini-flash-latest", instruction="Answer.")
"""


def _plugins(tmp_path, body, version="2.16.1", **more):
    facts = _project(tmp_path, **{"agent.py": PLUGIN_HEAD + textwrap.dedent(body), **more})
    return plugin_order_findings(facts, adk_version=version)


@pytest.mark.parametrize(
    "plugins, severities",
    [
        ("[MultimodalToolResultsPlugin(), Audit('x')]", ["warn"]),
        ("[MultimodalToolResultsPlugin(), Counter('c'), Audit('x')]", ["warn"]),
        ("[MultimodalToolResultsPlugin(), LoggingPlugin()]", ["warn"]),
        ("(MultimodalToolResultsPlugin(), LoggingPlugin())", ["warn"]),
        ("[MultimodalToolResultsPlugin(), build_plugin()]", ["info"]),
        ("[MultimodalToolResultsPlugin(), *extra]", ["info"]),
        ("[MultimodalToolResultsPlugin(), Counter('c')]", []),
        ("[Audit('x'), MultimodalToolResultsPlugin()]", []),
        ("[MultimodalToolResultsPlugin()]", []),
        ("[Audit('x'), LoggingPlugin()]", []),
        ("build_plugins()", []),
        ("[]", []),
    ],
)
def test_agt092_reads_the_order(tmp_path, plugins, severities):
    found = _plugins(tmp_path, f"app = App(name='x', root_agent=root_agent, plugins={plugins})\n")
    assert [f.severity for f in found] == severities
    for finding in found:
        assert finding.fix == MULTIMODAL_ORDER_FIX, "no agent callback, so only the order matters"


def test_agt092_an_unreadable_plugin_is_worded_conditionally(tmp_path):
    [finding] = _plugins(
        tmp_path,
        "app = App(name='x', root_agent=root_agent,"
        " plugins=[MultimodalToolResultsPlugin(), build_plugin()])\n",
    )
    assert "`after_tool_callback` of `build_plugin` if it defines one" in finding.message


def test_agt092_agent_callback_with_the_plugin_last(tmp_path):
    body = """
    worker = LlmAgent(
        name="worker",
        model="gemini-flash-latest",
        instruction="Work.",
        after_tool_callback=[redact],
    )
    app = App(name="x", root_agent=root_agent, plugins=[Audit("x"), MultimodalToolResultsPlugin()])
    """
    [finding] = _plugins(tmp_path, body)
    assert finding.severity == "warn" and "'worker' (agent.py line" in finding.message
    assert finding.fix == MULTIMODAL_AGENT_FIX, "moving the plugin would not help"


@pytest.mark.parametrize("value", ["None", "[]"])
def test_agt092_an_empty_agent_callback_does_not_count(tmp_path, value):
    body = f"""
    worker = LlmAgent(name="w", model="gemini-flash-latest", after_tool_callback={value})
    app = App(name="x", root_agent=root_agent, plugins=[MultimodalToolResultsPlugin()])
    """
    assert _plugins(tmp_path, body) == []


def test_agt092_follows_names_runners_and_files(tmp_path):
    plugins = """\
    from google.adk.plugins import BasePlugin
    from google.adk.plugins.multimodal_tool_results_plugin import (
        MultimodalToolResultsPlugin as Media,
    )


    class Base(BasePlugin):
        async def after_tool_callback(self, **kwargs):
            return None


    class Tracker(Base):
        pass


    media = Media()
    PLUGINS = [media, Tracker(name="t")]
    """
    body = """
    from .wiring import PLUGINS

    app = App(name="x", root_agent=root_agent, plugins=PLUGINS)


    def serve():
        return InMemoryRunner(agent=root_agent, plugins=PLUGINS)
    """
    [finding] = _plugins(tmp_path, body, **{"wiring.py": plugins})
    assert Path(finding.path).name == "wiring.py", "the shared list is reported once"
    assert "`after_tool_callback` of `Tracker`" in finding.message


def test_agt092_keeps_function_scopes_apart(tmp_path):
    body = """
    def good():
        plugins = [Audit("x"), MultimodalToolResultsPlugin()]
        return App(name="good", root_agent=root_agent, plugins=plugins)


    def bad():
        plugins = [MultimodalToolResultsPlugin(), Audit("x")]
        return App(name="bad", root_agent=root_agent, plugins=plugins)


    def given(plugins):
        return App(name="given", root_agent=root_agent, plugins=plugins)
    """
    [finding] = _plugins(tmp_path, body)
    assert finding.message.startswith("App 'bad': ")


def test_agt092_subclasses_of_the_multimodal_plugin(tmp_path):
    body = """
    class Renamed(MultimodalToolResultsPlugin):
        pass


    class Quiet(MultimodalToolResultsPlugin):
        async def after_tool_callback(self, **kwargs):
            out = await super().after_tool_callback(**kwargs)
            return None if out is kwargs["result"] else out


    first = App(name="first", root_agent=root_agent, plugins=[Renamed(), Audit("x")])
    second = App(name="second", root_agent=root_agent, plugins=[Quiet(), Audit("x")])
    """
    [finding] = _plugins(tmp_path, body)
    assert finding.message.startswith("App 'first': ") and "`Renamed` returns" in finding.message


def test_agt092_a_foreign_class_of_the_same_name_is_not_adk(tmp_path):
    facts = _project(
        tmp_path,
        **{
            "agent.py": """\
            from acme.plugins import LoggingPlugin, MultimodalToolResultsPlugin
            from google.adk.apps import App

            app = App(name="x", plugins=[MultimodalToolResultsPlugin(), LoggingPlugin()])
            """
        },
    )
    assert plugin_order_findings(facts, adk_version="2.16.1") == []


def test_agt092_model_armor_defines_the_callback_from_2_12(tmp_path):
    body = """
    from google.adk.integrations.model_armor import ModelArmorPlugin

    app = App(name="x", root_agent=root_agent, plugins=[MultimodalToolResultsPlugin(), ModelArmorPlugin()])
    """
    facts = _project(tmp_path, **{"agent.py": PLUGIN_HEAD + textwrap.dedent(body)})
    for version, severities in (("2.16.1", ["warn"]), ("2.12", ["warn"]), ("2.11.0", [])):
        found = plugin_order_findings(facts, adk_version=version)
        assert [f.severity for f in found] == severities, version


@pytest.mark.parametrize(
    "runner, count",
    [
        ("", 1),  # nothing says how the App runs
        ("Runner(app=app, session_service=s)", 1),
        ("Runner(app=app, session_service=s, artifact_service=None)", 1),
        ("Runner(app=app, session_service=s, artifact_service=store)", 0),
        ("InMemoryRunner(app=app)", 0),
    ],
)
def test_agt092_save_files_follows_the_artifact_service(tmp_path, runner, count):
    body = (
        "app = App(name='x', root_agent=root_agent,"
        " plugins=[SaveFilesAsArtifactsPlugin(), LoggingPlugin()])\n"
    )
    found = _plugins(tmp_path, body + (f"runner = {runner}\n" if runner else ""))
    assert [f.severity for f in found] == ["info"] * count


def test_agt092_save_files_never_flags_other_callbacks(tmp_path):
    for plugin in ("Audit('x')", "Counter('c')", "build_plugin()", "MultimodalToolResultsPlugin()"):
        body = f"app = App(name='x', plugins=[SaveFilesAsArtifactsPlugin(), {plugin}])\n"
        assert _plugins(tmp_path, body) == [], plugin


# -- AGT093 -----------------------------------------------------------------------------------


def _agt093(path, version=None):
    return workflow_graph_findings(extract_module(path), adk_version=version)


@pytest.mark.parametrize("version", [*BUGGY, *OLD])
def test_agt093_warns_when_nested(version):
    found = _agt093(AGENTS / "workflow_graph_nested", version)
    assert [(f.severity, f.locator) for f in found] == [
        ("warn", "line 25"),
        ("warn", "line 29"),
        ("info", "line 32"),
    ]
    for finding in found:
        assert finding.id == "AGT093" and finding.area == "agent"
        assert finding.fix == WORKFLOW_GRAPH_FIX and "`2fbd38dfb`" in finding.message
        runner = version or "not probed, so written for the 2.17 target"
        assert finding.message.endswith(f"(runner {runner})")
    assert found[0].message.startswith("Workflow 'normalize': `graph=` is taken as given")
    assert "nested in Workflow 'invoice_intake' this workflow hands on None" in found[0].message
    assert "fails its input validation when it is typed" in found[0].message
    assert found[1].message.startswith(
        "Workflow 'tidy': `model_copy(update={\"graph\": ...})` is taken as given"
    )
    assert "On its own it runs" in found[2].message


@pytest.mark.parametrize("version", FIXED)
def test_agt093_info_about_the_validation_on_main(version):
    found = _agt093(AGENTS / "workflow_graph_nested", version)
    assert [f.severity for f in found] == ["info"] * 3
    for finding in found:
        assert "is validated like `edges=`" in finding.message
        assert "hands on None" not in finding.message


@pytest.mark.parametrize("version", [*BUGGY, *OLD, *FIXED])
def test_agt093_ok_fixture_is_silent(version):
    assert _agt093(AGENTS / "workflow_graph_ok", version) == []


GRAPH_HEAD = """\
from google.adk import Workflow
from google.adk.workflow import START, node
from google.adk.workflow._graph import Graph


def step(node_input: str) -> str:
    return node_input


"""


def _graphs(tmp_path, body, version="2.16.1", **more):
    facts = _project(tmp_path, **{"agent.py": GRAPH_HEAD + textwrap.dedent(body), **more})
    return [f.severity for f in workflow_graph_findings(facts, adk_version=version)]


@pytest.mark.parametrize(
    "body",
    [
        # inline in the outer edges
        "root_agent = Workflow(name='o', edges=[(START, Workflow(name='i', graph=g()), step)])\n",
        # through node(...) and an edge list constant
        (
            "inner = Workflow(name='i', graph=g())\nwrapped = node(inner, name='w')\n"
            "EDGES = [(START, wrapped, step)]\nroot_agent = Workflow(name='o', edges=EDGES)\n"
        ),
        # through a factory
        (
            "def build():\n    return Workflow(name='i', graph=g())\n\n"
            "root_agent = Workflow(name='o', edges=[(START, build(), step)])\n"
        ),
        # called dynamically
        (
            "inner = Workflow(name='i', graph=g())\n\n"
            "async def call(ctx, node_input):\n    return await ctx.run_node(inner, node_input)\n"
        ),
        # a project subclass, and dict(graph=...)
        (
            "class Flow(Workflow):\n    pass\n\ninner = Flow(name='i', graph=g())\n"
            "root_agent = Workflow(name='o', edges=[(START, inner, step)])\n"
        ),
        (
            "base = Workflow(name='i')\ninner = base.model_copy(update=dict(graph=g()))\n"
            "root_agent = Workflow(name='o', edges=[(START, inner, step)])\n"
        ),
    ],
    ids=["inline", "node", "factory", "run_node", "subclass", "dict_update"],
)
def test_agt093_sees_the_nesting(tmp_path, body):
    assert _graphs(tmp_path, body) == ["warn"]
    assert _graphs(tmp_path, body, "main") == ["info"]


def test_agt093_keeps_function_scopes_apart(tmp_path):
    body = """
    def broken():
        g = Graph.from_edge_items([(START, step)])
        inner = Workflow(name="broken", graph=g)
        return Workflow(name="o", edges=[(START, inner, step)])


    def checked():
        g = Graph.from_edge_items([(START, step)])
        g.validate_graph()
        inner = Workflow(name="checked", graph=g)
        return Workflow(name="o", edges=[(START, inner, step)])


    def alone(inner):
        wf = Workflow(name="alone", graph=Graph.from_edge_items([(START, step)]))
        return Workflow(name="o", edges=[(START, inner, step)])
    """
    facts = _project(tmp_path, **{"agent.py": GRAPH_HEAD + textwrap.dedent(body)})
    found = workflow_graph_findings(facts, adk_version="2.16.1")
    assert [(f.severity, f.message.split(":")[0]) for f in found] == [
        ("warn", "Workflow 'broken'"),
        ("info", "Workflow 'alone'"),
    ]


def test_agt093_follows_imports(tmp_path):
    inner = (
        GRAPH_HEAD + "inner = Workflow(name='i', graph=Graph.from_edge_items([(START, step)]))\n"
    )
    body = """
    from .inner import inner

    root_agent = Workflow(name="o", edges=[(START, inner, step)])
    """
    assert _graphs(tmp_path, body, **{"inner.py": inner}) == ["warn"]


@pytest.mark.parametrize(
    "body",
    [
        "wf = Workflow(name='w', graph=None, edges=[(START, step)])\n",
        "GRAPH = None\nwf = Workflow(name='w', graph=GRAPH)\n",
        (
            "g = Graph.from_edge_items([(START, step)])\ng.validate_graph()\n"
            "wf = Workflow(name='w', graph=g)\n"
        ),
        (
            "def build():\n    g = Graph.from_edge_items([])\n    g.validate_graph()\n    return g\n\n"
            "wf = Workflow(name='w', graph=build())\n"
        ),
        (
            "class Checked(Workflow):\n    def model_post_init(self, context):\n"
            "        super().model_post_init(context)\n        self.graph.validate_graph()\n\n"
            "wf = Checked(name='w', graph=make())\n"
        ),
        "a = Workflow(name='a', edges=[(START, step)])\nwf = Workflow(name='w', graph=a.graph)\n",
        "a = Workflow(name='a', edges=[(START, step)])\nb = a.model_copy(update={'graph': None})\n",
        "record = load()\nother = record.model_copy(update={'graph': make()})\n",
        "agent = LangGraphAgent(name='l', graph=make())\n",
    ],
    ids=[
        "none",
        "none_constant",
        "validated",
        "validated_in_factory",
        "validating_subclass",
        "borrowed",
        "copy_none",
        "not_a_workflow_copy",
        "langgraph",
    ],
)
def test_agt093_never_list(tmp_path, body):
    for version in (None, "2.16.1", "main"):
        assert _graphs(tmp_path, body, version) == []


def test_agt093_another_librarys_workflow(tmp_path):
    facts = _project(
        tmp_path,
        **{
            "agent.py": """\
            from google.adk.agents import LlmAgent
            from workflows import Workflow

            wf = Workflow(name="w", graph=make())
            """
        },
    )
    assert workflow_graph_findings(facts, adk_version="2.16.1") == []
    assert workflow_graph_findings(facts) == []


# -- AGT094 -----------------------------------------------------------------------------------


def _agt094(path, version="2.16.1"):
    files = project_python_files(detect_layout(path))
    return eval_results_manager_findings(files, adk_version=version)


@pytest.mark.parametrize("version", BUGGY)
def test_agt094_error_from_2_15(version):
    found = _agt094(AGENTS / "results_manager", version)
    assert [(Path(f.path).name, f.severity, f.locator) for f in found] == [
        ("results_store.py", "error", "line 20"),
        ("results_store.py", "error", "line 35"),
    ]
    first, second = found
    assert first.id == "AGT094" and first.area == "agent" and first.fix == RESULTS_MANAGER_FIX
    assert first.message.startswith("class MemoryResults(EvalSetResultsManager): ")
    assert second.message.startswith("class CountingResults(LocalEvalSetResultsManager): ")
    assert "TypeError" in first.message and "num_runs=2" in first.message
    assert "`0d3e18583` (ADK 2.17.0) fixes it" in first.message


@pytest.mark.parametrize("version", FIXED)
def test_agt094_info_on_main(version):
    found = _agt094(AGENTS / "results_manager", version)
    assert [f.severity for f in found] == ["info", "info"]
    assert all("are dropped" in f.message for f in found)


@pytest.mark.parametrize("version", [*OLD, "2.14"])
def test_agt094_silent_before_2_15(version):
    assert _agt094(AGENTS / "results_manager", version) == []


def test_agt094_is_outside_the_agent_package():
    layout = detect_layout(AGENTS / "results_manager")
    assert not any("results_store" in f for f in extract_module(layout.agent_dir).files)
    assert any(f.endswith("tests/eval/results_store.py") for f in project_python_files(layout))


@pytest.mark.parametrize(
    "signature, flagged",
    [
        ("self, app_name, eval_set_id, eval_case_results", True),
        ("self, app_name, eval_set_id, eval_case_results, *args", True),
        ("self, app_name, eval_set_id, eval_case_results, multi_run_case_summaries, /", True),
        ("self, app_name, eval_set_id, eval_case_results, *, multi_run_case_summaries=None", False),
        ("self, app_name, eval_set_id, eval_case_results, multi_run_case_summaries=None", False),
        ("self, *args, **kwargs", False),
    ],
)
def test_agt094_reads_the_signature(tmp_path, signature, flagged):
    path = tmp_path / "store.py"
    path.write_text(
        "from google.adk.evaluation import eval_set_results_manager as m\n\n\n"
        "class Store(m.EvalSetResultsManager):\n"
        f"    def save_eval_set_result({signature}):\n        pass\n"
    )
    found = eval_results_manager_findings([str(path)], adk_version="2.16.1")
    assert [f.severity for f in found] == (["error"] if flagged else [])


def test_agt094_follows_bases_and_ignores_others(tmp_path):
    (tmp_path / "base.py").write_text(
        "from abc import abstractmethod\n"
        "from google.adk.evaluation.gcs_eval_set_results_manager import GcsEvalSetResultsManager\n"
        "class Base(GcsEvalSetResultsManager):\n"
        "    @abstractmethod\n"
        "    def save_eval_set_result(self, app_name, eval_set_id, eval_case_results): ...\n"
    )
    (tmp_path / "store.py").write_text(
        "from base import Base\n"
        "class Store(Base):\n"
        "    def save_eval_set_result(self, app_name, eval_set_id, eval_case_results): ...\n"
        "class Unrelated:\n"
        "    def save_eval_set_result(self, app_name, eval_set_id, eval_case_results): ...\n"
        "class Inherits(Base):\n"
        "    pass\n"
    )
    (tmp_path / "broken.py").write_text("def save_eval_set_result(:\n")
    files = sorted(str(p) for p in tmp_path.glob("*.py"))
    [finding] = eval_results_manager_findings(files, adk_version="2.16.1")
    assert finding.message.startswith("class Store(Base): ") and finding.locator == "line 3"


# -- no new findings elsewhere ----------------------------------------------------------------


def test_the_three_fixes_share_one_gate():
    assert LIVE_2_16_BUGS_FIXED_SINCE == "2.17.0"


@pytest.mark.parametrize(
    "name", sorted(p.name for p in AGENTS.iterdir() if p.is_dir() and p.name not in OWN)
)
def test_other_agent_fixtures_have_none_of_them(name):
    facts = extract_module(AGENTS / name)
    assert plugin_order_findings(facts, adk_version="2.16.1") == []
    assert workflow_graph_findings(facts, adk_version="2.16.1") == []
    assert _agt094(AGENTS / name) == []


# -- config templates: a rubric about earlier turns needs a judge that sees them --------


@pytest.mark.parametrize(
    "path",
    [
        "skills/eval-simulation/assets/templates/user_simulator_config.json",
        "skills/eval-criteria/assets/templates/configs/user_simulation.json",
    ],
)
def test_cross_turn_rubrics_use_the_multi_turn_judge(path):
    """`rubric_based_final_response_quality_v1` is shown one invocation at a time."""
    criteria = json.loads((PLUGIN_ROOT / path).read_text(encoding="utf-8"))["criteria"]
    metrics = {
        metric
        for metric, criterion in criteria.items()
        for rubric in criterion.get("rubrics", [])
        if "earlier in the conversation" in rubric["rubric_content"]["text_property"]
    }
    assert metrics == {"rubric_based_multi_turn_trajectory_quality_v1"}
