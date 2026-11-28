"""Expense claim agent (fixture: an MCP prompt with explicit arguments, AGT089 silent).

The instruction comes from the finance team's MCP server: its `claim_policy`
prompt is fetched on every turn with the cost centre passed explicitly through
`arguments=`, which is what ADK 2.15.0 sends (AGT089 stays silent on every
version). Importing it needs the `mcp` package.
"""

import os

from google.adk.agents import Agent
from google.adk.agents.mcp_instruction_provider import McpInstructionProvider
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from mcp import StdioServerParameters

MODEL = os.getenv("MODEL_NAME", "gemini-flash-latest")

FINANCE_SERVER = StdioConnectionParams(
    server_params=StdioServerParameters(command="finance-policy-server", args=["--stdio"]),
)


def submit_claim(claim_id: str, amount: float) -> dict:
    """Submit an approved expense claim.

    Args:
        claim_id: The claim to submit.
        amount: The approved amount in USD.

    Returns:
        {"status": "submitted", "claim_id": ...}.
    """
    return {"status": "submitted", "claim_id": claim_id, "amount": amount}


root_agent = Agent(
    name="claims_agent",
    model=MODEL,
    instruction=McpInstructionProvider(
        FINANCE_SERVER, "claim_policy",
        arguments=lambda ctx: {"cost_centre": ctx.state.get("cost_centre", "general")},
    ),
    tools=[submit_claim],
)
