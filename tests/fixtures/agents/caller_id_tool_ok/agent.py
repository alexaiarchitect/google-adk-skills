"""Support desk (fixture: tools that read the caller from `tool_context`, no AGT102).

`order_history` reads `tool_context.user_id`, `refund_status` takes ids that
name records rather than people, and `_owner_of` takes a `customer_id` but is
a helper, not a tool. `user_identifier` is a different name.
"""

from google.adk.agents import LlmAgent
from google.adk.tools import ToolContext


def _owner_of(customer_id: str) -> str:
    return customer_id


def order_history(limit: int, tool_context: ToolContext) -> dict:
    """Lists the signed-in customer's most recent orders."""
    return {"customer_id": _owner_of(tool_context.user_id), "orders": []}


def refund_status(order_id: str, refund_id: str) -> dict:
    """Reports where a refund on one of the customer's orders stands."""
    return {"order_id": order_id, "refund_id": refund_id, "status": "pending"}


def greet(user_identifier: str) -> str:
    """Greets the customer by the handle they chose."""
    return f"Hello {user_identifier}"


root_agent = LlmAgent(
    name="support_desk",
    model="gemini-flash-latest",
    instruction="Help the signed-in customer with orders and refunds.",
    tools=[order_history, refund_status, greet],
)
