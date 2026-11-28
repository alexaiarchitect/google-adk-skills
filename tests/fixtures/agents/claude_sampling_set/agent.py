"""Expense claim agent on Claude (fixture: sampling settings, AGT090).

The root agent reads `MODEL_NAME` with a `claude-sonnet-4-6` default, which
ADK's registry resolves to the `Claude` (Vertex AI) adapter, and sets
`temperature=0.0` and `top_p=0.9` for reproducible evals. The policy agent
builds `Claude(model=...)` and takes `top_k` from a module-level dict.

On ADK 2.15.0 and older, with anthropic 1.0 or later installed, every request
raises `TypeError: AsyncMessages.create() got an unexpected keyword argument
'temperature'` (AGT090 error). From 2.15.1 the settings are dropped with a
UserWarning on anthropic 2.x (AGT090 warn). Importing it needs `anthropic`.
"""

import os
from typing import Any

from google.adk.agents import Agent
from google.adk.models import Claude
from google.genai import types

MODEL = os.getenv("MODEL_NAME", "claude-sonnet-4-6")

POLICY_SAMPLING = {"top_k": 40}


def lookup_policy(category: str) -> dict[str, Any]:
    """Look up the expense policy for a category.

    Args:
        category: travel, meals or equipment, lower case.

    Returns:
        A dict with `status` and, when the category exists, `limit_usd`.
    """
    limits = {"travel": 1500.0, "meals": 60.0, "equipment": 400.0}
    limit = limits.get(category.lower())
    if limit is None:
        return {"status": "unknown_category", "category": category}
    return {"status": "ok", "limit_usd": limit}


def submit_claim(claim_id: str, amount_usd: float) -> dict[str, Any]:
    """Submit a claim for payment.

    Args:
        claim_id: The claim reference, e.g. CLM-000123.
        amount_usd: The claim amount in US dollars.

    Returns:
        A dict with `status` "submitted" and the `claim_id`.
    """
    return {"status": "submitted", "claim_id": claim_id, "amount_usd": amount_usd}


policy_agent = Agent(
    name="policy_agent",
    model=Claude(model="claude-sonnet-4-6"),
    description="Answers questions about the expense policy.",
    instruction="Answer policy questions with lookup_policy. Quote the limit you found.",
    tools=[lookup_policy],
    generate_content_config=POLICY_SAMPLING,
)

root_agent = Agent(
    name="claims_agent",
    model=MODEL,
    description="Submits expense claims that are within policy.",
    instruction=(
        "You process expense claims. Ask policy_agent for the category limit, then "
        "call submit_claim only when the claim is within it. If the claim id or "
        "amount is missing, ask for it."
    ),
    tools=[submit_claim],
    sub_agents=[policy_agent],
    generate_content_config=types.GenerateContentConfig(temperature=0.0, top_p=0.9),
)
