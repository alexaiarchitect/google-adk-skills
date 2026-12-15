"""Support triage (fixture: classifiers taken from the wrong module, AGT096).

`google.adk.labs.classifiers` has never exported `OpenAIDecisionsClassifier`
or `TypesafeClassifier`: the import on line 12 raises ImportError and the
attribute on line 21 AttributeError, on every ADK version. They live in
`google.adk.integrations.openai` and `google.adk.integrations.typesafe`; the
import on line 13 is right and is not reported.
"""

from google.adk import Workflow
from google.adk.labs import classifiers
from google.adk.labs.classifiers import Binary, ClassifierNode, OpenAIDecisionsClassifier
from google.adk.integrations.typesafe import TypesafeClassifier
from google.adk.workflow import START

urgent = Binary(instructions="Does the customer say the problem blocks their work?")

openai_node = ClassifierNode(
    name="openai_triage", classifier=OpenAIDecisionsClassifier(), question=urgent
)
legacy = classifiers.TypesafeClassifier()
typesafe_node = ClassifierNode(name="typesafe_triage", classifier=TypesafeClassifier(), question=urgent)

root_agent = Workflow(name="support_triage", edges=[(START, openai_node)])
