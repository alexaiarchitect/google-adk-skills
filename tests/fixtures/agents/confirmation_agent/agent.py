"""Payments agent (fixture: a confirmation-gated tool, EVS124).

`transfer` is wrapped in `FunctionTool(..., require_confirmation=True)`, so
through ADK 2.14.1 the recorded trajectory of a transfer is
`[transfer, adk_request_confirmation]`. `get_balance` is a plain tool that
takes no arguments. Loads on ADK 2.9.2 through 2.14.1.
"""

import os
from typing import Any

from google.adk.agents import Agent
from google.adk.tools import FunctionTool

MODEL = os.getenv("MODEL_NAME", "gemini-flash-latest")


def transfer(amount: int) -> dict[str, Any]:
    """Move money from the user's checking account to savings.

    Args:
        amount: Whole dollars to move, at least 1.

    Returns:
        {"status": "success", "moved": amount} or {"status": "error", "error_message": ...}.
    """
    if amount < 1:
        return {"status": "error", "error_message": "amount must be at least 1"}
    return {"status": "success", "moved": amount}


def get_balance() -> dict[str, Any]:
    """Read the user's checking balance.

    Returns:
        {"status": "success", "balance": dollars}.
    """
    return {"status": "success", "balance": 120}


root_agent = Agent(
    name="payments",
    model=MODEL,
    instruction="Answer balance questions with get_balance. Move money only with transfer, "
                "and only the amount the user names.",
    tools=[FunctionTool(func=transfer, require_confirmation=True), get_balance],
)
