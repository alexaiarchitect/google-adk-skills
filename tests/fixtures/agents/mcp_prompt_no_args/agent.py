"""Expense claim agent (fixture: an MCP prompt as the instruction, AGT089).

The instruction comes from the finance team's MCP server: its `claim_policy`
prompt is fetched on every turn. The provider is built without `arguments=`,
so from ADK 2.15.0 the server receives no prompt arguments (AGT089 info);
2.9.2 through 2.14.1 filled any declared argument from session state and stay
silent. Importing it needs the `mcp` package.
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
    instruction=McpInstructionProvider(FINANCE_SERVER, "claim_policy"),
    tools=[submit_claim],
)
