"""Expense assistant (fixture: a before_agent_callback that answers, CFG081).

`block_after_hours` returns a refusal as `types.Content` before the agent runs.
Its config grades `rubric_based_final_response_quality_v1`, which from ADK
2.10.0 through 2.17.1 cannot score such a reply: the case comes back
NOT_EVALUATED. Main after 2.17.1 (`e75abd740`) scores it.
"""

from google.adk.agents import LlmAgent
from google.adk.agents.callback_context import CallbackContext
from google.genai import types


def block_after_hours(callback_context: CallbackContext):
    if callback_context.state.get("after_hours"):
        return types.Content(
            role="model", parts=[types.Part(text="Claims open again at 8:00.")]
        )
    return None


root_agent = LlmAgent(
    name="expense_assistant",
    model="gemini-flash-latest",
    instruction="Help employees file expense claims.",
    before_agent_callback=block_after_hours,
)
