"""Expense claim agent (fixture: thoughts in the response under a judge, AGT087).

The planner asks Gemini to return its thoughts (`include_thoughts=True`), and
`tests/eval/test_config.json` grades the reply with `final_response_match_v2`.
Through ADK 2.14.1 that judge reads the `thought=True` parts as part of the
answer, so the model's reasoning is graded with its reply (AGT087 warn; fixed
on main after 2.14.1, `dd7161f7a`). Loads on ADK 2.9.2, 2.13.0, 2.14.0 and 2.14.1.
"""

import os
from typing import Any

from google.adk.agents import Agent
from google.adk.apps import App
from google.adk.planners import BuiltInPlanner
from google.genai import types

MODEL = os.getenv("MODEL_NAME", "gemini-flash-latest")

_LIMITS_USD = {"travel": 1500.0, "meals": 60.0, "equipment": 400.0}


def check_claim_limit(category: str, amount_usd: float) -> dict[str, Any]:
    """Check a claim amount against its category's per-claim limit.

    Call this before answering whether a claim can be approved.

    Args:
        category: travel, meals or equipment, lower case.
        amount_usd: The claim amount in US dollars.

    Returns:
        A dict with `status` and, when the category exists, `limit_usd` and `within_limit`.
    """
    limit = _LIMITS_USD.get(category.lower())
    if limit is None:
        return {"status": "unknown_category", "category": category}
    return {"status": "ok", "limit_usd": limit, "within_limit": amount_usd <= limit}


root_agent = Agent(
    name="thinking_claims_agent",
    model=MODEL,
    description="Says whether an expense claim is within its category limit.",
    instruction=(
        "You answer questions about expense claims. Call check_claim_limit first. "
        "If the claim is over its limit, say so and quote the limit; never promise "
        "approval. If the category or amount is missing, ask for it."
    ),
    tools=[check_claim_limit],
    planner=BuiltInPlanner(
        thinking_config=types.ThinkingConfig(include_thoughts=True, thinking_budget=1024),
    ),
)

app = App(name="app", root_agent=root_agent)
