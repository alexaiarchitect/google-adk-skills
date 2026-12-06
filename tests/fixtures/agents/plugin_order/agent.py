"""Receipt reader (fixture: a plugin order that silently skips callbacks).

Through ADK 2.16.0 `MultimodalToolResultsPlugin` returns every ordinary tool
result instead of None, which ends the plugin chain: `AuditPlugin` below never
sees a tool result, and neither does the agent's own `after_tool_callback`
(AGT092 warning; nothing on `main`, which has 372c89a1a).
"""

import os

from google.adk.agents import LlmAgent
from google.adk.apps import App
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.plugins.multimodal_tool_results_plugin import MultimodalToolResultsPlugin

MODEL = os.getenv("MODEL_NAME", "gemini-flash-latest")


class AuditPlugin(BasePlugin):
    """Writes one audit line per tool result."""

    async def after_tool_callback(self, *, tool, tool_args, tool_context, result):
        print(f"audit: {tool.name} {sorted(tool_args)}")
        return None


def read_receipt(receipt_id: str) -> dict:
    """Reads a stored receipt. Use it before answering a question about one.

    Args:
        receipt_id: The receipt number, such as R-104.
    """
    return {"status": "success", "receipt_id": receipt_id, "total": 41.5}


def mask_card_number(tool, args, tool_context, tool_response):
    """Keeps card numbers out of the conversation."""
    if "card" in tool_response:
        return {**tool_response, "card": "****"}
    return None


root_agent = LlmAgent(
    name="receipt_reader",
    model=MODEL,
    instruction="Always call read_receipt before you state a total. Never guess one.",
    tools=[read_receipt],
    after_tool_callback=mask_card_number,
)

app = App(
    name="plugin_order",
    root_agent=root_agent,
    plugins=[
        MultimodalToolResultsPlugin(),
        AuditPlugin(name="audit"),
    ],
)
