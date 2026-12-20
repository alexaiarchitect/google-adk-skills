"""Invoice import workflow (fixture: `RetryConfig(exceptions=...)` given a
collection, or a value this reader does not judge; no AGT101).
"""

from google.adk import Workflow
from google.adk.workflow import START, RetryConfig, node

from .errors import retryable_errors

RETRYABLE = ["TimeoutError", "ConnectionError"]


def fetch_invoices(node_input: str) -> list:
    return []


def build_retry(on):
    return RetryConfig(exceptions=on)


fetch = node(fetch_invoices, retry_config=RetryConfig(exceptions=["TimeoutError"]))
LISTED = RetryConfig(exceptions=[TimeoutError, ConnectionError])
TUPLE = RetryConfig(exceptions=("TimeoutError",))
SET = RetryConfig(exceptions={"TimeoutError"})
EVERY = RetryConfig(exceptions=None)
NAMED = RetryConfig(exceptions=RETRYABLE)
CALLED = RetryConfig(exceptions=retryable_errors())

root_agent = Workflow(name="invoice_import", edges=[(START, fetch)], retry_config=LISTED)
