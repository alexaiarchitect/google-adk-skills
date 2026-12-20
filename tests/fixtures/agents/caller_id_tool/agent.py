"""Support desk (fixture: tools that take the caller's id from the model, AGT102).

`order_history` takes `customer_id`, `refund_status` takes `account_id` and
`tenant_id`, and `update_contact` (wrapped in a FunctionTool) takes
`user_id`. The model fills every one of them, so a user can name someone
else's id. One info per tool.
"""

from google.adk.agents import LlmAgent
from google.adk.tools import FunctionTool


def order_history(customer_id: str, limit: int = 10) -> dict:
    """Lists a customer's most recent orders."""
    return {"customer_id": customer_id, "orders": []}


def refund_status(account_id: str, tenant_id: str, refund_id: str) -> dict:
    """Reports where a refund stands."""
    return {"refund_id": refund_id, "status": "pending"}


def update_contact(user_id: str, email: str) -> dict:
    """Changes the email address on file."""
    return {"status": "updated"}


root_agent = LlmAgent(
    name="support_desk",
    model="gemini-flash-latest",
    instruction="Help the signed-in customer with orders, refunds and contact details.",
    tools=[order_history, refund_status, FunctionTool(func=update_contact)],
)
