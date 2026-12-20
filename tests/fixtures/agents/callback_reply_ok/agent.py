"""Expense assistant (fixture: callbacks that never answer for the agent, no CFG081).

`note_visit` only writes state, `polish_reply` is an `after_agent_callback`
(the agent ran, so its details are captured), and `screen_prompt` answers from
`before_model_callback`, where the agent's details are captured as well.
"""

from google.adk.agents import LlmAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_response import LlmResponse
from google.genai import types


def note_visit(callback_context: CallbackContext):
    callback_context.state["visits"] = callback_context.state.get("visits", 0) + 1
    return None


def polish_reply(callback_context: CallbackContext):
    return types.Content(role="model", parts=[types.Part(text="Anything else?")])


def screen_prompt(callback_context: CallbackContext, llm_request):
    if "salary" in str(llm_request.contents):
        return LlmResponse(
            content=types.Content(role="model", parts=[types.Part(text="I cannot help with that.")])
        )
    return None


root_agent = LlmAgent(
    name="expense_assistant",
    model="gemini-flash-latest",
    instruction="Help employees file expense claims.",
    before_agent_callback=note_visit,
    after_agent_callback=polish_reply,
    before_model_callback=screen_prompt,
)
