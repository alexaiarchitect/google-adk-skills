"""Order-desk router (fixture: `transfer_to_agent` comes from `sub_agents=`).

`order_desk` binds no tools and hands billing questions to `billing` through
`sub_agents=`. ADK adds `transfer_to_agent` to both LlmAgents itself, and an
`adk eval` trajectory records the call with an empty `{}` response, so an
evalset that expects it is not naming an unknown tool (no EVS036).
"""

import os

from google.adk.agents import LlmAgent

MODEL = os.getenv("MODEL_NAME", "gemini-flash-latest")


def lookup_order(order_id: str) -> dict:
    """Looks up one order by its id.

    Args:
        order_id: The order number the customer gave.

    Returns:
        A dict with `status` and the order's `order_id`, or `status: "error"`
        and a `message` when the id is unknown.
    """
    if not order_id.isdigit():
        return {"status": "error", "message": f"unknown order id {order_id!r}"}
    return {"status": "success", "order_id": order_id}


billing = LlmAgent(
    name="billing",
    model=MODEL,
    description="Answers billing and order-status questions.",
    instruction=(
        "Look up the order with lookup_order. If the lookup fails, ask the "
        "customer to check the order number; never guess a status."
    ),
    tools=[lookup_order],
)

root_agent = LlmAgent(
    name="order_desk",
    model=MODEL,
    description="Routes customer questions.",
    instruction=(
        "If the question is about an order or a bill, transfer to billing. "
        "Otherwise answer briefly and do not transfer."
    ),
    sub_agents=[billing],
)
