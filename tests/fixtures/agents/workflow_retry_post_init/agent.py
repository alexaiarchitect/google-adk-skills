"""Invoice intake workflow (fixture: a subclass that sets `retry_config` itself).

`RetryingWorkflow.model_post_init` assigns `self.retry_config`. ADK 2.15.1 and
earlier accept it; from 2.16.0 (`f04b5fe42`) the field is frozen and the
assignment raises `ValidationError` while `root_agent` is being built, so the
module fails to load (AGT091: error from 2.16.0, on `main` or unprobed; info on
2.15.1 and earlier).
"""

from typing import Any

from google.adk.workflow import START, RetryConfig, Workflow


def normalize_invoice(node_input: str) -> str:
    """Collapses whitespace in a pasted invoice line."""
    return " ".join(node_input.split())


class RetryingWorkflow(Workflow):
    def model_post_init(self, context: Any) -> None:
        super().model_post_init(context)
        self.retry_config = RetryConfig(max_attempts=3)


root_agent = RetryingWorkflow(name="invoice_intake", edges=[(START, normalize_invoice)])
