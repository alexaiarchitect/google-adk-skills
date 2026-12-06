"""Invoice workflow (fixture: graphs handed to a Workflow without validation).

Through ADK 2.16.0 nothing validates a graph passed with `graph=` or
`model_copy(update={"graph": ...})`, which is also what finds the terminal
nodes: `normalize` hands None to `tidy`, whose `str` input then fails validation,
so the run stops there (AGT093 warning for the two nested workflows, info for
the one that stands alone; info for all three on `main`, which has 2fbd38dfb).
"""

from google.adk import Workflow
from google.adk.workflow import START
from google.adk.workflow._graph import Graph


def normalize_invoice(node_input: str) -> str:
    """Collapses whitespace in a pasted invoice line."""
    return " ".join(node_input.split())


def label_invoice(node_input: str) -> str:
    """Puts a label in front of the line."""
    return f"invoice: {node_input}"


normalize = Workflow(
    name="normalize",
    graph=Graph.from_edge_items([(START, normalize_invoice)]),
)
tidy = Workflow(name="tidy").model_copy(
    update={"graph": Graph.from_edge_items([(START, normalize_invoice)])}
)
standalone = Workflow(name="standalone", graph=Graph.from_edge_items([(START, label_invoice)]))

root_agent = Workflow(name="invoice_intake", edges=[(START, normalize, tidy, label_invoice)])
