"""Invoice intake workflow (fixture: `retry_config` set after construction).

`root_agent.retry_config = ...` works through ADK 2.15.1. From 2.16.0
(`f04b5fe42`) `Workflow.retry_config` is frozen, so the assignment raises
`pydantic.ValidationError: ... Field is frozen` when the module is imported
(AGT091: error from 2.16.0, on `main` or unprobed; info on 2.15.1 and earlier).
"""

from google.adk import Workflow
from google.adk.workflow import START, RetryConfig


def normalize_invoice(node_input: str) -> str:
    """Collapses whitespace in a pasted invoice line."""
    return " ".join(node_input.split())


root_agent = Workflow(name="invoice_intake", edges=[(START, normalize_invoice)])
root_agent.retry_config = RetryConfig(max_attempts=3)
