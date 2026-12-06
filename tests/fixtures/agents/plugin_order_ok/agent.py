"""Receipt reader (fixture: plugin orders that skip nothing on ADK 2.16.0).

`MultimodalToolResultsPlugin` comes last and no agent has its own
`after_tool_callback`; the plugins after it in the second list never touch tool
results; `SaveFilesAsArtifactsPlugin` comes first but the runner has an artifact
service: no AGT092 on any version.
"""

import os

from google.adk.agents import LlmAgent
from google.adk.apps import App
from google.adk.artifacts import InMemoryArtifactService
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.plugins.context_filter_plugin import ContextFilterPlugin
from google.adk.plugins.logging_plugin import LoggingPlugin
from google.adk.plugins.multimodal_tool_results_plugin import MultimodalToolResultsPlugin
from google.adk.plugins.save_files_as_artifacts_plugin import SaveFilesAsArtifactsPlugin
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService

MODEL = os.getenv("MODEL_NAME", "gemini-flash-latest")


class TurnCounterPlugin(BasePlugin):
    """Counts model calls and leaves tool results alone."""

    async def before_model_callback(self, *, callback_context, llm_request):
        callback_context.state["turns"] = callback_context.state.get("turns", 0) + 1
        return None


def read_receipt(receipt_id: str) -> dict:
    """Reads a stored receipt. Use it before answering a question about one.

    Args:
        receipt_id: The receipt number, such as R-104.
    """
    return {"status": "success", "receipt_id": receipt_id, "total": 41.5}


root_agent = LlmAgent(
    name="receipt_reader",
    model=MODEL,
    instruction="Always call read_receipt before you state a total. Never guess one.",
    tools=[read_receipt],
)

app = App(
    name="plugin_order_ok",
    root_agent=root_agent,
    plugins=[SaveFilesAsArtifactsPlugin(), LoggingPlugin(), MultimodalToolResultsPlugin()],
)

filtered_app = App(
    name="plugin_order_ok",
    root_agent=root_agent,
    plugins=[
        MultimodalToolResultsPlugin(),
        ContextFilterPlugin(num_invocations_to_keep=5),
        TurnCounterPlugin(name="turns"),
    ],
)


def build_runner() -> Runner:
    """The service entry point: a runner with an artifact service."""
    return Runner(
        app=app,
        session_service=InMemorySessionService(),
        artifact_service=InMemoryArtifactService(),
    )
