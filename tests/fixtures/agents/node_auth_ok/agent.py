"""Payroll export workflow (fixture: `auth_config` where ADK keeps it, AGT095
silent on every version).

A plain function wrapped by `node(..., auth_config=..., rerun_on_resume=True)`,
the `@node(auth_config=..., rerun_on_resume=True)` decorator, a `FunctionNode`
built with its own `auth_config`, `auth_config=None`, and a `node()` of a name
this reader cannot resolve. Imports on 2.16.1 and on main.
"""

from fastapi.openapi.models import APIKey, APIKeyIn
from google.adk import Workflow
from google.adk.auth.auth_credential import AuthCredential, AuthCredentialTypes
from google.adk.auth.auth_tool import AuthConfig
from google.adk.workflow import START, FunctionNode, node

from .nodes import make_node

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


@node(auth_config=payroll_auth, rerun_on_resume=True)
def sign_export(node_input: str) -> str:
    """Signs an exported payroll file."""
    return f"signed {node_input}"


def archive_export(node_input: str) -> str:
    """Archives the signed file."""
    return f"archived {node_input}"


exporting = node(export_payroll, auth_config=payroll_auth, rerun_on_resume=True)
archiving = FunctionNode(func=archive_export, auth_config=payroll_auth, rerun_on_resume=True)
renamed = node(archiving, name="archive", auth_config=None)
external = node(make_node(), auth_config=payroll_auth)

root_agent = Workflow(name="payroll_export", edges=[(START, exporting, sign_export, renamed)])
