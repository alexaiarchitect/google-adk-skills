"""Expense claim agent (fixture: an MCP prompt without arguments next to a
session-state read, AGT089).

The `claim_policy` prompt is fetched without `arguments=` while a tool in the
same module reads `tool_context.state["cost_centre"]`. The state read says
nothing about what the prompt declares, so AGT089 stays an info from ADK
2.15.0 (and silent through 2.14.1); it is not escalated. Importing it needs
the `mcp` package.
"""

import os

from google.adk.agents import Agent
from google.adk.agents.mcp_instruction_provider import McpInstructionProvider
from google.adk.tools import ToolContext
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from mcp import StdioServerParameters

MODEL = os.getenv("MODEL_NAME", "gemini-flash-latest")

FINANCE_SERVER = StdioConnectionParams(
    server_params=StdioServerParameters(command="finance-policy-server", args=["--stdio"]),
)


def check_cost_centre_budget(amount: float, tool_context: ToolContext) -> dict:
    """Check whether the claimant's cost centre has budget left for a claim.

    Args:
        amount: The claimed amount in USD.

    Returns:
        {"cost_centre": ..., "within_budget": bool}.
    """
    cost_centre = tool_context.state["cost_centre"]
    return {"cost_centre": cost_centre, "within_budget": amount <= 500.0}


root_agent = Agent(
    name="claims_agent",
    model=MODEL,
    instruction=McpInstructionProvider(
        connection_params=FINANCE_SERVER, prompt_name="claim_policy"),
    tools=[check_cost_centre_budget],
)
