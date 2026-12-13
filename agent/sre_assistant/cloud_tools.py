"""Read-only access to Cloud Logging and Cloud Monitoring through Google's remote MCP servers.

Nothing here talks to the Logging or Monitoring APIs directly. Google hosts an MCP
server per product (https://logging.googleapis.com/mcp, .../monitoring...); ADK's
`McpToolset` connects to it, downloads the list of tools and exposes each one to the
model as if it were a local function.

Authentication is plain Google OAuth: every request carries a bearer token of whoever
the agent is running as.
  * locally         -> your own user (Application Default Credentials from gcloud)
  * in Agent Runtime -> the agent's own identity (Agent Identity)
What that identity is allowed to read is decided by IAM, not by this code
(see docs/IAM.md).
"""

import os

import google.auth
import google.auth.transport.requests
from google.auth.transport import mtls
from google.adk.agents.readonly_context import ReadonlyContext
from google.adk.tools.mcp_tool import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StreamableHTTPConnectionParams

# Agent Runtime sets GOOGLE_CLOUD_PROJECT; locally it comes from the .env file.
PROJECT_ID = os.environ.get("GOOGLE_CLOUD_PROJECT", "")

# Credentials are created lazily and reused: the object caches the access token and
# knows how to refresh it. (Module-level singleton, like a lazily initialised static.)
_credentials = None


def _auth_headers(context: ReadonlyContext) -> dict[str, str]:
    """Called by ADK before each MCP request; returns the HTTP headers to send.

    Access tokens live for about an hour, so a fixed `Authorization` header set at
    start-up would stop working. This callback hands out a fresh token every time.
    """
    global _credentials
    if _credentials is None:
        _credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    if not _credentials.valid:
        _credentials.refresh(google.auth.transport.requests.Request())
    headers = {"Authorization": f"Bearer {_credentials.token}"}
    # User credentials (local runs) must say which project pays for the API calls.
    # The agent's own identity in the cloud needs no such header, and sending it would
    # require an extra role (serviceusage.serviceUsageConsumer).
    if getattr(_credentials, "quota_project_id", None):
        headers["x-goog-user-project"] = _credentials.quota_project_id
    return headers


def _mcp_url(service: str) -> str:
    """Returns the MCP endpoint of a Google service, e.g. "logging".

    With Agent Identity the access token is bound to the agent's X.509 certificate: it
    is useless if stolen, but it is only accepted over mutual TLS, and Google serves
    mTLS on a separate host name (`logging.mtls.googleapis.com`). On the plain host the
    same token is rejected with 401.

    `should_use_client_cert()` is true inside Agent Runtime (which provides the
    certificate; ADK presents it automatically) and false on a developer machine.
    """
    host = f"{service}.mtls.googleapis.com" if mtls.should_use_client_cert() else f"{service}.googleapis.com"
    return f"https://{host}/mcp"


def _google_mcp_toolset(url: str, tools: list[str]) -> McpToolset:
    return McpToolset(
        connection_params=StreamableHTTPConnectionParams(url=url, timeout=30, sse_read_timeout=120),
        header_provider=_auth_headers,
        # Expose only the tools the agent needs: fewer tools means fewer wrong tool
        # choices by the model and a smaller prompt. All of them are read-only.
        tool_filter=tools,
    )


logging_tools = _google_mcp_toolset(
    _mcp_url("logging"),
    ["list_log_entries", "list_log_names"],
)

monitoring_tools = _google_mcp_toolset(
    _mcp_url("monitoring"),
    ["list_timeseries", "list_metric_descriptors", "list_alert_policies", "list_alerts"],
)
