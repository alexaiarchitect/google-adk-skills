"""Opening-hours agent (fixture: the project around a custom results manager)."""

import os

from google.adk.agents import LlmAgent
from google.adk.apps import App

MODEL = os.getenv("MODEL_NAME", "gemini-flash-latest")


def opening_hours(branch: str) -> dict:
    """Looks up the opening hours of a branch. Use it for any question about hours.

    Args:
        branch: The branch name, such as "harbour".
    """
    return {"status": "success", "branch": branch, "hours": "09:00-17:00"}


root_agent = LlmAgent(
    name="opening_hours_agent",
    model=MODEL,
    instruction="Always call opening_hours before you state a time. Never guess one.",
    tools=[opening_hours],
)

app = App(name="app", root_agent=root_agent)
