"""Expense claim agent on Claude through LiteLLM (fixture: AGT090 stays silent).

`LiteLlm(model="anthropic/claude-sonnet-4-6")` is LiteLLM's adapter, not ADK's
`AnthropicLlm`, so the round-16 measurements of `temperature` on anthropic
1.x / 2.x do not apply and AGT090 does not fire. The Gemini sub-agent sets
`temperature` too, which is fine. Importing it needs `litellm`.
"""

import os
from typing import Any

from google.adk.agents import Agent
from google.adk.models.lite_llm import LiteLlm
from google.genai import types

GEMINI_MODEL = os.getenv("MODEL_NAME", "gemini-flash-latest")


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


policy_agent = Agent(
    name="policy_agent",
    model=GEMINI_MODEL,
    description="Answers questions about the expense policy.",
    instruction="Answer policy questions with lookup_policy. Quote the limit you found.",
    tools=[lookup_policy],
    generate_content_config=types.GenerateContentConfig(temperature=0.2),
)

root_agent = Agent(
    name="claims_agent",
    model=LiteLlm(model="anthropic/claude-sonnet-4-6"),
    description="Answers expense claim questions.",
    instruction="Ask policy_agent for limits and answer the claimant in two sentences.",
    sub_agents=[policy_agent],
    generate_content_config=types.GenerateContentConfig(temperature=0.0, top_k=20),
)
