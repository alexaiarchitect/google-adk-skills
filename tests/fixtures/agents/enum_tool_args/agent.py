"""Expense claim agent (fixture: Enum-annotated tool parameters, AGT086).

`route_claim` takes a plain `Enum` and compares it with a string literal, so
from ADK 2.14.0, which passes the enum member, `category == "travel"` is always
False and every claim lands in the default queue (AGT086 error; info on
2.13.0). `describe_priority` takes a `(str, Enum)` and renders it in an
f-string, which prints `Priority.HIGH` instead of `high` (AGT086 info).
`check_category_limit` uses `.value` and must stay silent. Loads on ADK 2.9.2,
2.13.0 and 2.14.0.
"""

import os
from enum import Enum
from typing import Any

from google.adk.agents import Agent

MODEL = os.getenv("MODEL_NAME", "gemini-flash-latest")


class Category(Enum):
    """Spend categories a claim can belong to."""

    TRAVEL = "travel"
    MEALS = "meals"
    EQUIPMENT = "equipment"


class Priority(str, Enum):
    """How quickly a claim should be reviewed."""

    LOW = "low"
    HIGH = "high"


_LIMITS_USD = {"travel": 1500.0, "meals": 60.0, "equipment": 400.0}


def route_claim(claim_id: str, category: Category) -> dict[str, Any]:
    """Pick the review queue for a claim.

    Call this once per claim, before check_category_limit.

    Args:
        claim_id: The claim reference, e.g. CLM-000123.
        category: The claim's spend category.

    Returns:
        A dict with `status` and the `queue` the claim was routed to.
    """
    if category == "travel":
        queue = "travel-desk"
    else:
        queue = "general"
    return {"status": "ok", "claim_id": claim_id, "queue": queue}


def describe_priority(claim_id: str, priority: Priority) -> dict[str, Any]:
    """Say how quickly a claim will be reviewed.

    Call this when the claimant asks when their claim will be looked at.

    Args:
        claim_id: The claim reference, e.g. CLM-000123.
        priority: The review priority.

    Returns:
        A dict with `status` and a one-line `summary`.
    """
    return {"status": "ok", "summary": f"Claim {claim_id} is queued at {priority} priority."}


def check_category_limit(category: Category, amount_usd: float) -> dict[str, Any]:
    """Check a claim amount against its category's per-claim limit.

    Call this before telling the claimant whether the claim can be approved.

    Args:
        category: The claim's spend category.
        amount_usd: The claim amount in US dollars.

    Returns:
        A dict with `status`, `limit_usd` and `within_limit`.
    """
    limit = _LIMITS_USD[category.value]
    return {"status": "ok", "limit_usd": limit, "within_limit": amount_usd <= limit}


root_agent = Agent(
    name="enum_claims_agent",
    model=MODEL,
    description="Routes expense claims and checks them against category limits.",
    instruction=(
        "You triage expense claims. Call route_claim first, then check_category_limit. "
        "If the claim is over its limit, say so and quote the limit; never promise "
        "approval. If the claimant asks when the claim will be reviewed, call "
        "describe_priority."
    ),
    tools=[route_claim, describe_priority, check_category_limit],
)
