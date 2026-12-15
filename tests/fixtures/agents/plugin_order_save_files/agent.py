"""Upload desk (fixture: SaveFilesAsArtifactsPlugin ahead of a logging plugin).

`build_runner` gives the Runner no artifact service. Through ADK 2.16.1 the
plugin then returns the user message instead of None, so `LoggingPlugin` never
logs it (AGT092 info; nothing on `main`, which has 372c89a1a).
"""

import os

from google.adk.agents import LlmAgent
from google.adk.apps import App
from google.adk.plugins.logging_plugin import LoggingPlugin
from google.adk.plugins.save_files_as_artifacts_plugin import SaveFilesAsArtifactsPlugin
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService

MODEL = os.getenv("MODEL_NAME", "gemini-flash-latest")

root_agent = LlmAgent(
    name="upload_desk",
    model=MODEL,
    instruction="Say which files the user uploaded. Never invent a file name.",
)

app = App(
    name="plugin_order_save_files",
    root_agent=root_agent,
    plugins=[SaveFilesAsArtifactsPlugin(), LoggingPlugin()],
)


def build_runner() -> Runner:
    """The service entry point: no artifact service."""
    return Runner(app=app, session_service=InMemorySessionService())
