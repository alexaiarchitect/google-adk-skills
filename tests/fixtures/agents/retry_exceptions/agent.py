"""Invoice import workflow (fixture: `RetryConfig(exceptions=...)` that is not
a list, AGT101).

A string (line 31) and a parenthesised string (line 32), which ADK splits into
characters through 2.17.1 so nothing is retried; a bare class (line 34) and a
project exception class (line 37), which raise TypeError at import; and a dict
(line 38), whose keys happen to work through 2.17.1. Main after 2.17.1
(`0b1ab1175`) rejects all five with ValidationError.
"""

from google.adk import Workflow
from google.adk.workflow import START, RetryConfig, node


class QuotaExhausted(RuntimeError):
    """The upstream API ran out of quota."""


def fetch_invoices(node_input: str) -> list:
    return []


def parse_invoices(node_input: list) -> list:
    return node_input


def store_invoices(node_input: list) -> str:
    return "stored"


fetch = node(fetch_invoices, retry_config=RetryConfig(max_attempts=3, exceptions="TimeoutError"))
parse = node(parse_invoices, retry_config=RetryConfig(exceptions=("ValueError")))

STORE_RETRY = RetryConfig(exceptions=ConnectionError)
store = node(store_invoices, retry_config=STORE_RETRY)

QUOTA_RETRY = RetryConfig(exceptions=QuotaExhausted, max_attempts=5)
LEGACY_RETRY = RetryConfig(exceptions={"TimeoutError": 1, "ConnectionError": 1})

root_agent = Workflow(
    name="invoice_import",
    edges=[(START, fetch, parse, store)],
    retry_config=LEGACY_RETRY,
)
