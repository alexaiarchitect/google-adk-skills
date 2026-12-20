"""Claims review loop (fixture: agent callbacks that only set an action, AGT100).

`stop_when_approved` escalates from an `after_agent_callback` to end the loop,
`route_vip` sets `transfer_to_agent` in a `before_agent_callback`, and
`AuditPlugin.after_agent_callback` sets `skip_summarization`. None writes
state or returns content, so through ADK 2.17.1 each action is dropped without
an error and the `LoopAgent` runs to `max_iterations` (warn); main after 2.17.1
(`9cce97796`) emits them (info).
"""

from google.adk.agents import LlmAgent, LoopAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.apps import App
from google.adk.plugins.base_plugin import BasePlugin


def stop_when_approved(callback_context: CallbackContext):
    if callback_context.state.get("decision") == "approved":
        callback_context.actions.escalate = True
    return None


def route_vip(callback_context: CallbackContext):
    if callback_context.state.get("tier") == "vip":
        callback_context.actions.transfer_to_agent = "vip_desk"


class AuditPlugin(BasePlugin):
    async def after_agent_callback(self, *, agent, callback_context):
        callback_context.actions.skip_summarization = True
        return None


reviewer = LlmAgent(
    name="reviewer",
    model="gemini-flash-latest",
    instruction="Review the claim and set a decision.",
    output_key="decision",
    before_agent_callback=[route_vip],
    after_agent_callback=stop_when_approved,
)

root_agent = LoopAgent(name="review_loop", sub_agents=[reviewer], max_iterations=4)

app = App(name="action_callback", root_agent=root_agent, plugins=[AuditPlugin(name="audit")])
