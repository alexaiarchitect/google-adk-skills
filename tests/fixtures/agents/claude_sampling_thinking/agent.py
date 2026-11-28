"""Expense claim agent on Claude (fixture: sampling next to thinking, AGT090 info).

The root agent uses `AnthropicLlm` (the Anthropic API adapter) with
`AnthropicGenerateContentConfig(temperature=0.1, effort="low")`; the audit agent
uses `Claude()` with `temperature=0.3` and adaptive thinking
(`thinking_budget=-1`). With thinking or effort on, every ADK version drops the
sampling settings with `Sampling parameters (temperature, top_p, top_k) are
ignored because thinking/effort is enabled.`, so they do nothing (AGT090 info
on every version). Importing it needs `anthropic`.
"""

from typing import Any

from google.adk.agents import Agent
from google.adk.models import AnthropicGenerateContentConfig, Claude
from google.adk.models.anthropic_llm import AnthropicLlm
from google.genai import types


def audit_claim(claim_id: str) -> dict[str, Any]:
    """Check a submitted claim for duplicate receipts.

    Args:
        claim_id: The claim reference, e.g. CLM-000123.

    Returns:
        A dict with `status` and `duplicates` (a list of claim ids).
    """
    return {"status": "ok", "claim_id": claim_id, "duplicates": []}


audit_agent = Agent(
    name="audit_agent",
    model=Claude(),
    description="Audits submitted claims for duplicate receipts.",
    instruction="Call audit_claim for the claim and report any duplicates.",
    tools=[audit_claim],
    generate_content_config=types.GenerateContentConfig(
        temperature=0.3,
        thinking_config=types.ThinkingConfig(thinking_budget=-1),
    ),
)

root_agent = Agent(
    name="claims_agent",
    model=AnthropicLlm(model="claude-opus-4-7"),
    description="Routes expense claims to the audit agent.",
    instruction="Send every submitted claim to audit_agent and summarise its answer.",
    sub_agents=[audit_agent],
    generate_content_config=AnthropicGenerateContentConfig(temperature=0.1, effort="low"),
)
