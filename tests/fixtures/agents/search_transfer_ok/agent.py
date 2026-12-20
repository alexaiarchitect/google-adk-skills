"""Travel desk (fixture: search tools that sit well with sub-agents, no AGT099).

`bypass_multi_tools_limit=True`, sub-agents in `task` / `single_turn` mode, a
Gemini 3 model, a tool-level Gemini 3 `model=`, a model that is not Gemini, a
model the reader cannot resolve, a search sub-agent that does not hand back
(`disallow_transfer_to_parent=True`) and one under a SequentialAgent: none
raises or loses `transfer_to_agent` on ADK 2.12.0 or later.
"""

from google.adk.agents import LlmAgent, SequentialAgent
from google.adk.models.lite_llm import LiteLlm
from google.adk.tools import google_search
from google.adk.tools.google_search_tool import GoogleSearchTool

from .settings import pick_model

helper = LlmAgent(name="helper", model="gemini-2.5-flash", instruction="Help.")

bypassed = LlmAgent(
    name="bypassed",
    model="gemini-2.5-flash",
    instruction="Search, then delegate.",
    tools=[GoogleSearchTool(bypass_multi_tools_limit=True)],
    sub_agents=[helper],
)

delegating = LlmAgent(
    name="delegating",
    model="gemini-2.5-flash",
    instruction="Search; the sub-agents run as tasks.",
    tools=[google_search],
    sub_agents=[
        LlmAgent(name="task_helper", mode="task", instruction="Do the task."),
        LlmAgent(name="one_shot", mode="single_turn", instruction="Answer once."),
    ],
)

current = LlmAgent(
    name="current",
    model="gemini-3-flash-preview",
    instruction="Search and delegate.",
    tools=[google_search],
    sub_agents=[LlmAgent(name="current_helper", instruction="Help.")],
)

tool_model = LlmAgent(
    name="tool_model",
    model="gemini-2.5-flash",
    instruction="Search with a newer model.",
    tools=[GoogleSearchTool(model="gemini-3-flash-preview")],
    sub_agents=[LlmAgent(name="tool_model_helper", instruction="Help.")],
)

other_vendor = LlmAgent(
    name="other_vendor",
    model=LiteLlm(model="openai/gpt-5-mini"),
    instruction="Search and delegate.",
    tools=[google_search],
    sub_agents=[LlmAgent(name="vendor_helper", instruction="Help.")],
)

unknown = LlmAgent(
    name="unknown",
    model=pick_model(),
    instruction="Search and delegate.",
    tools=[google_search],
    sub_agents=[LlmAgent(name="unknown_helper", instruction="Help.")],
)

answers_alone = LlmAgent(
    name="answers_alone",
    instruction="Search and answer; never hand back.",
    tools=[google_search],
    disallow_transfer_to_parent=True,
)

front_desk = LlmAgent(
    name="front_desk",
    model="gemini-2.5-flash",
    instruction="Route.",
    sub_agents=[answers_alone],
)

pipeline = SequentialAgent(
    name="pipeline",
    sub_agents=[
        LlmAgent(
            name="pipeline_search",
            model="gemini-2.5-flash",
            instruction="Search.",
            tools=[google_search],
        )
    ],
)

root_agent = front_desk
