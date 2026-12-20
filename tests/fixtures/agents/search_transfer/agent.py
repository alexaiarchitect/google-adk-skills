"""Travel desk (fixture: a search tool next to transfer targets, AGT099).

`concierge` runs on the plugin's default model, `gemini-flash-latest`, with
`google_search` and a transfer-target sub-agent: ADK raises ValueError on its
first turn through 2.17.0 (the alias counts as older than Gemini 3) and runs
from 2.17.1. `fare_research` (Vertex AI Search on `gemini-2.5-flash`) and
`corporate_desk` (Enterprise web search on `gemini-pro`) raise on every
version. `visa_checker` is a search agent under an LlmAgent: it inherits
`gemini-2.5-flash` and gets no `transfer_to_agent`, so it cannot hand back
(info). `itinerary` runs on Gemini 3, which ADK before 2.12.0 also refused.
"""

import os

from google.adk.agents import LlmAgent
from google.adk.tools import VertexAiSearchTool, google_search
from google.adk.tools.enterprise_search_tool import EnterpriseWebSearchTool
from google.adk.tools.google_search_tool import GoogleSearchTool

MODEL = os.getenv("MODEL_NAME", "gemini-flash-latest")


def book_hotel(city: str, nights: int) -> dict:
    """Books a hotel room in a city for a number of nights."""
    return {"status": "booked", "city": city, "nights": nights}


booking = LlmAgent(
    name="booking",
    model=MODEL,
    instruction="Book what the traveller confirmed.",
    tools=[book_hotel],
)

concierge = LlmAgent(
    name="concierge",
    model=MODEL,
    instruction="Answer travel questions; hand bookings to the booking agent.",
    tools=[google_search],
    sub_agents=[booking],
)

fare_summary = LlmAgent(name="fare_summary", model="gemini-2.5-flash", instruction="Summarise.")

fare_research = LlmAgent(
    name="fare_research",
    model="gemini-2.5-flash",
    instruction="Find fares in the fare archive.",
    tools=[VertexAiSearchTool(data_store_id="projects/p/locations/global/dataStores/fares")],
    sub_agents=[fare_summary],
)

corporate_desk = LlmAgent(
    name="corporate_desk",
    model="gemini-pro",
    instruction="Answer from the corporate travel policy.",
    tools=[EnterpriseWebSearchTool()],
    sub_agents=[LlmAgent(name="policy_clerk", instruction="Quote the policy.")],
)

visa_checker = LlmAgent(
    name="visa_checker",
    instruction="Look up visa rules for the destination.",
    tools=[GoogleSearchTool()],
)

triage = LlmAgent(
    name="triage",
    model="gemini-2.5-flash",
    instruction="Route the traveller to the right desk.",
    sub_agents=[visa_checker],
)

itinerary = LlmAgent(
    name="itinerary",
    model="gemini-3-flash-preview",
    instruction="Plan the trip.",
    tools=[google_search],
    sub_agents=[LlmAgent(name="packer", instruction="Suggest what to pack.")],
)

root_agent = concierge
