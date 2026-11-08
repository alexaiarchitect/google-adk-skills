"""Expense claim agent (fixture: stale task markers the agent reads, AGT088).

The instruction still carries a `TODO(b/4821337)` note and a bare `FIXME:`
line from an old migration, and the `claim-policy` skill's reference file has
a `TODO(FIN-2291)` pointing at a ticket. None of it is a task for the agent;
each is a reason for it to go looking (AGT088 info, three findings). Loads on
ADK 2.9.2, 2.13.0 and 2.14.0.
"""

import os
from pathlib import Path
from typing import Any

from google.adk.agents import Agent
from google.adk.skills import load_skill_from_dir
from google.adk.tools.skill_toolset import SkillToolset

MODEL = os.getenv("MODEL_NAME", "gemini-flash-latest")

INSTRUCTION = """You process expense claims.

Always call check_claim_limit before submit_claim, and never submit a claim
that is over its limit; return it with the limit quoted instead.
TODO(b/4821337): drop the equipment rule once the new policy ships.
FIXME: the meals limit below is the 2024 one.
If the claim id, category or amount is missing, ask for it.
"""

_LIMITS_USD = {"travel": 1500.0, "meals": 60.0, "equipment": 400.0}


def check_claim_limit(category: str, amount_usd: float) -> dict[str, Any]:
    """Check a claim amount against its category's per-claim limit.

    Call this before submit_claim for every claim.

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


def submit_claim(claim_id: str, amount_usd: float) -> dict[str, Any]:
    """Submit a claim for payment.

    Only call this when check_claim_limit reports the claim is within its limit.

    Args:
        claim_id: The claim reference, e.g. CLM-000123.
        amount_usd: The claim amount in US dollars.

    Returns:
        A dict with `status` "submitted" and the `claim_id`.
    """
    return {"status": "submitted", "claim_id": claim_id, "amount_usd": amount_usd}


policy_skill = load_skill_from_dir(Path(__file__).parent / "skills" / "claim-policy")

root_agent = Agent(
    name="marked_claims_agent",
    model=MODEL,
    description="Checks an expense claim against its limit and submits it.",
    instruction=INSTRUCTION,
    tools=[check_claim_limit, submit_claim, SkillToolset(skills=[policy_skill])],
)
