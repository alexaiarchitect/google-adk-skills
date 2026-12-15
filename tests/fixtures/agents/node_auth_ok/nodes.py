"""Builds a node elsewhere; the reader does not follow a call's result."""

from google.adk.workflow import FunctionNode


def _noop(node_input: str) -> str:
    return node_input


def make_node():
    return FunctionNode(func=_noop, name="noop", rerun_on_resume=True)
