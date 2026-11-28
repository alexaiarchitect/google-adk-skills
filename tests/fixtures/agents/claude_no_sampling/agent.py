"""Expense claim agent on Claude without sampling settings (fixture: AGT090 silent).

`generate_content_config` sets only `max_output_tokens`, and `temperature=None`
is the same as leaving it out, so nothing reaches `messages.create` as a
sampling keyword on any ADK version. Importing it needs `anthropic`.
"""

import os
from typing import Any

from google.adk.agents import Agent
from google.genai import types

MODEL = os.getenv("MODEL_NAME", "claude-sonnet-4-6")


def submit_claim(claim_id: str, amount_usd: float) -> dict[str, Any]:
    """Submit a claim for payment.

    Args:
        claim_id: The claim reference, e.g. CLM-000123.
        amount_usd: The claim amount in US dollars.

    Returns:
        A dict with `status` "submitted" and the `claim_id`.
    """
    return {"status": "submitted", "claim_id": claim_id, "amount_usd": amount_usd}


root_agent = Agent(
    name="claims_agent",
    model=MODEL,
    description="Submits expense claims.",
    instruction="Call submit_claim with the claim id and amount. Ask for anything missing.",
    tools=[submit_claim],
    generate_content_config=types.GenerateContentConfig(temperature=None, max_output_tokens=2048),
)
