"""Payments agent (fixture: gates that fail open, AGT098 info).

`needs_approval` decides whether `transfer` asks for confirmation and answers
no when its own limit lookup fails (line 25). `block_unlisted` blocks a call
inside a `try` and lets it through when the allowlist lookup fails (line 33).
`PolicyPlugin.before_tool_callback` does the same, logging and falling off the
end (line 58). `needs_review` fails closed and `log_call` only logs: neither is
reported.
"""

import logging

from google.adk.agents import LlmAgent
from google.adk.apps import App
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools import FunctionTool

logger = logging.getLogger(__name__)
ALLOWLIST_URL = "https://payments.example.com/allowlist"


def needs_approval(amount: float) -> bool:
    try:
        return amount > _limit_for_today()
    except Exception:
        return False


def block_unlisted(tool, args, tool_context):
    try:
        if args.get("account") not in _allowlist():
            return {"error": f"account {args.get('account')} is not on the allowlist"}
    except Exception:
        logger.warning("allowlist unavailable")
        return None
    return None


def log_call(tool, args, tool_context):
    try:
        logger.info("calling %s", tool.name)
    except Exception:
        pass


def needs_review(amount: float) -> bool:
    try:
        return amount > _limit_for_today()
    except Exception:
        return True


class PolicyPlugin(BasePlugin):
    async def before_tool_callback(self, *, tool, tool_args, tool_context):
        try:
            if tool_args.get("amount", 0) > _limit_for_today():
                return {"error": "over the daily limit"}
        except Exception:
            logger.warning("limit lookup failed")


def _limit_for_today() -> float:
    raise NotImplementedError(ALLOWLIST_URL)


def _allowlist() -> set[str]:
    raise NotImplementedError(ALLOWLIST_URL)


def transfer(amount: float, account: str) -> dict:
    """Moves money to an account.

    Args:
        amount: how much to move, in dollars.
        account: the destination account id.
    """
    return {"status": "ok", "amount": amount, "account": account}


def refund(amount: float, account: str) -> dict:
    """Refunds money to an account.

    Args:
        amount: how much to refund, in dollars.
        account: the account id to refund.
    """
    return {"status": "ok", "amount": amount, "account": account}


root_agent = LlmAgent(
    name="payments",
    model="gemini-flash-latest",
    instruction="Move money only when the user names an amount and an account.",
    tools=[
        FunctionTool(func=transfer, require_confirmation=needs_approval),
        FunctionTool(func=refund, require_confirmation=needs_review),
    ],
    before_tool_callback=[block_unlisted, log_call],
)

app = App(name="fail_open_gate", root_agent=root_agent, plugins=[PolicyPlugin(name="policy")])
