"""Claims review loop (fixture: agent callbacks whose action reaches the run,
no AGT100).

Each callback that sets an action also writes state (an item, `update`, a
`state_delta`), saves an artifact or returns content, which makes ADK emit the
event on every version. `reset_flag` sets `escalate = False`, a no-op, and
`guard_model` is a `before_model_callback`, which this rule does not cover.
"""

from google.adk.agents import LlmAgent, LoopAgent
from google.adk.agents.callback_context import CallbackContext
from google.genai import types


def stop_with_state(callback_context: CallbackContext):
    callback_context.actions.escalate = True
    callback_context.state["stop_reason"] = "approved"


def stop_with_update(callback_context: CallbackContext):
    callback_context.actions.escalate = True
    callback_context.state.update({"stop_reason": "approved"})


def stop_with_delta(callback_context: CallbackContext):
    callback_context.actions.escalate = True
    callback_context.actions.state_delta["stop_reason"] = "approved"


async def stop_with_artifact(callback_context: CallbackContext):
    callback_context.actions.escalate = True
    await callback_context.save_artifact("decision.txt", types.Part(text="approved"))


def refuse(callback_context: CallbackContext):
    callback_context.actions.escalate = True
    return types.Content(role="model", parts=[types.Part(text="Claim closed.")])


def reset_flag(callback_context: CallbackContext):
    callback_context.actions.escalate = False


def guard_model(callback_context: CallbackContext, llm_request):
    callback_context.actions.escalate = True


reviewer = LlmAgent(
    name="reviewer",
    model="gemini-flash-latest",
    instruction="Review the claim.",
    before_agent_callback=[refuse, reset_flag],
    after_agent_callback=[stop_with_state, stop_with_update, stop_with_delta, stop_with_artifact],
    before_model_callback=guard_model,
)

root_agent = LoopAgent(name="review_loop", sub_agents=[reviewer], max_iterations=4)
