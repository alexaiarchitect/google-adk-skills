"""Invoice intake workflow (fixture: every supported way to give a retry policy).

The constructor kwarg, `node(workflow, retry_config=...)`, `model_copy(update=...)`,
assignments on a `FunctionNode` and on an `LlmAgent`, and a subclass that
declares its own `retry_config` field all work on ADK 2.16.0: no AGT091.
"""

import os

from google.adk import Agent, Workflow
from google.adk.workflow import START, FunctionNode, RetryConfig, node

MODEL = os.getenv("MODEL_NAME", "gemini-flash-latest")


def normalize_invoice(node_input: str) -> str:
    """Collapses whitespace in a pasted invoice line."""
    return " ".join(node_input.split())


class OwnRetryWorkflow(Workflow):
    retry_config: RetryConfig | None = None

    def model_post_init(self, context) -> None:
        super().model_post_init(context)
        self.retry_config = RetryConfig(max_attempts=2)


normalize_step = FunctionNode(func=normalize_invoice)
normalize_step.retry_config = RetryConfig(max_attempts=2)

checker = Agent(
    name="invoice_checker",
    model=MODEL,
    instruction="Say whether the invoice line names a supplier and an amount.",
)
checker.retry_config = RetryConfig(max_attempts=2)

base = Workflow(
    name="invoice_intake",
    edges=[(START, normalize_step)],
    retry_config=RetryConfig(max_attempts=3),
)
wrapped = node(base, retry_config=RetryConfig(max_attempts=4))
copied = base.model_copy(update={"retry_config": RetryConfig(max_attempts=5)})
own = OwnRetryWorkflow(name="own_retry", edges=[(START, normalize_invoice)])

root_agent = base
