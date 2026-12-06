"""Invoice workflow (fixture: every way to hand over a graph that works).

`edges=`, `graph=None`, a graph the module validates itself, the graph of
another workflow and a `model_copy` that replaces something else all give the
next node its input on ADK 2.16.0: no AGT093 on any version.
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


checked = Graph.from_edge_items([(START, normalize_invoice)])
checked.validate_graph()

by_edges = Workflow(name="by_edges", edges=[(START, normalize_invoice)], graph=None)
by_graph = Workflow(name="by_graph", graph=checked)
borrowed = Workflow(name="borrowed", graph=by_edges.graph)
renamed = by_edges.model_copy(update={"name": "renamed"})

root_agent = Workflow(
    name="invoice_intake",
    edges=[(START, by_edges, by_graph, borrowed, renamed, label_invoice)],
)
