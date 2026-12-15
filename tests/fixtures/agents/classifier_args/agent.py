"""Support triage (fixture: classifier arguments that exist only on main, AGT097).

Through ADK 2.16.1 `ClassifierNode` and `GeminiDecisionsClassifier` ignore
keyword arguments they do not know. `decisions` drops `vertexai`, `project` and
`location` and still calls the Gemini Developer API (warn); `triage` has
`questions=` but no `question=`, so building it raises `question Field required`
(error); `routed` drops `route_fn` and asks only `question` (warn). On `main`
(`2b46f6625`, `72988bf4b`) the first two are fine and `routed` raises (error).
`plain` and `simple` are fine everywhere. Raises at import on 2.16.1 and on
main, on purpose.
"""

from google.adk import Workflow
from google.adk.labs.classifiers import Binary, Choice, ClassifierNode, GeminiDecisionsClassifier
from google.adk.workflow import START

decisions = GeminiDecisionsClassifier(vertexai=True, project="acme-support", location="global")
plain = GeminiDecisionsClassifier()

department = Choice(
    instructions="Which team should handle this ticket?",
    criteria={"billing": None, "technical": None},
)
urgent = Binary(instructions="Does the customer say the problem blocks their work?")

triage = ClassifierNode(
    name="triage",
    classifier=decisions,
    questions={"department": department, "urgent": urgent},
    route_question="department",
)
routed = ClassifierNode(
    name="routed",
    classifier=plain,
    question=department,
    route_fn=lambda answers: "billing",
)
simple = ClassifierNode(name="simple", classifier=plain, question=urgent)

root_agent = Workflow(name="support_triage", edges=[(START, simple)])
