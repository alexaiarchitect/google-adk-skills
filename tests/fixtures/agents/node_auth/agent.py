"""Payroll export workflow (fixture: `auth_config` given to `node()` /
`build_node()` for something that is already a node, AGT095).

Through ADK 2.16.1 `build_node` hands `auth_config` only to a plain function it
wraps itself, so each of the four below is dropped without an error and the
node runs without asking for credentials (warn). On `main` (`137176d22`) the
FunctionNode, the agent and the tool raise WorkflowConfigurationError when the
module is built (error), and the `@node` function that reruns on resume keeps
its config (silent). Imports on 2.16.1; raises at import on main, on purpose.
"""

from fastapi.openapi.models import APIKey, APIKeyIn
from google.adk import Workflow
from google.adk.agents import LlmAgent
from google.adk.auth.auth_credential import AuthCredential, AuthCredentialTypes
from google.adk.auth.auth_tool import AuthConfig
from google.adk.tools import FunctionTool
from google.adk.workflow import START, FunctionNode, node
from google.adk.workflow.utils._workflow_graph_utils import build_node

payroll_auth = AuthConfig(
    auth_scheme=APIKey(**{"in": APIKeyIn.header, "name": "X-Api-Key"}),
    raw_auth_credential=AuthCredential(
        auth_type=AuthCredentialTypes.API_KEY, api_key="placeholder"
    ),
    credential_key="payroll_api_key",
)


def export_payroll(node_input: str) -> str:
    """Exports the payroll run named in the input."""
    return f"exported {node_input}"


@node(rerun_on_resume=True)
def sign_export(node_input: str) -> str:
    """Signs an exported payroll file."""
    return f"signed {node_input}"


def lookup_rate(employee_id: str) -> dict:
    """Looks up an employee's pay rate."""
    return {"employee_id": employee_id, "rate": 42}


export_node = FunctionNode(func=export_payroll)
reviewer = LlmAgent(name="reviewer", model="gemini-flash-latest", instruction="Review the export.")
rate_tool = FunctionTool(func=lookup_rate)

exporting = node(export_node, auth_config=payroll_auth)
signing = node(sign_export, auth_config=payroll_auth)
reviewing = node(reviewer, auth_config=payroll_auth)
rating = build_node(rate_tool, auth_config=payroll_auth)

root_agent = Workflow(
    name="payroll_export", edges=[(START, exporting, signing, reviewing, rating)]
)
