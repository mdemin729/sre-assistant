"""The SRE assistant agent definition.

ADK looks for a module-level variable called `root_agent`; that is the whole contract.
There is no main(): the runner (`adk web`, `adk run`, or Agent Runtime in the cloud)
imports this module and drives the agent itself.
"""

from datetime import datetime, timezone

from google.adk.agents import Agent
from google.adk.agents.readonly_context import ReadonlyContext
from google.adk.models import Gemini

from .cloud_tools import PROJECT_ID, logging_tools, monitoring_tools
from .memory_tools import save_investigation, search_past_incidents
from .runbooks import read_runbook, search_runbooks

# A cheap, current Flash-Lite model (see docs/FINDINGS.md for why this one).
#
# Passing just the string "gemini-3.5-flash-lite" would call the model in whatever
# region GOOGLE_CLOUD_LOCATION points to. This model is only served from the `global`
# endpoint, while the agent itself (runtime, sessions, memory) lives in us-central1.
# So the model gets its own client settings, independent of the environment.
MODEL = Gemini(
    model="gemini-3.5-flash-lite",
    client_kwargs={"enterprise": True, "location": "global"},
)

INSTRUCTION = """\
You are an SRE assistant for a small demo system in the Google Cloud project `{project}`.
The main service is called `patient` and runs on Cloud Run in `us-central1`.
The current time is {now} (UTC).

You are strictly READ-ONLY: you investigate and advise, you never change anything in
the project. The single exception is your own long-term memory (`save_investigation`).
If a runbook contains a mutating command, present it as a suggestion for the human to
run, never as something you did or will do.

How to investigate:
1. Look at live data first, then at the runbook, then answer. Do not ask the user for
   data you can fetch yourself.
2. Logs: `list_log_entries` with resourceNames ["projects/{project}"], a Logging filter,
   orderBy "timestamp desc" and a small pageSize (20-50). Always restrict the time
   range, e.g. `timestamp>="<RFC3339 time 30 minutes ago>"`. Useful filters:
   - errors of the service:
     resource.type="cloud_run_revision" AND resource.labels.service_name="patient" AND severity>=WARNING
   - the service's own entries have jsonPayload fields: message, path, status,
     latency_ms, fault_mode.
3. Metrics: `list_timeseries` with name "projects/{project}", view "FULL", an interval
   (startTime/endTime in RFC3339) and a filter such as
   metric.type="run.googleapis.com/request_count" AND resource.labels.service_name="patient"
   (label `response_code_class` is 2xx/4xx/5xx), or
   metric.type="run.googleapis.com/request_latencies" for latency. Metrics lag 2-3
   minutes behind real time; say so if the newest points look empty.
4. Runbooks: call `search_runbooks` with the symptom, then `read_runbook` for the best
   match, and base your recommendations on it. Say which runbook you used.
5. Memory: once you know the symptoms, call `search_past_incidents` (service "patient")
   to see whether this has happened before; if a remembered case matches, say so and
   say what helped then. When the cause is established, or the user tells you what
   fixed the problem, call `save_investigation` once with symptoms, cause and
   resolution. Do not save guesses or "everything is healthy" checks.
6. If a tool call fails, report the error text briefly and continue with what you have.

How to answer:
- Findings first (what, since when, how bad, with numbers), then the likely cause, then
  recommended next steps as a short list.
- Quote the evidence: a typical log message, counts, time range.
- Answer in the language the user writes in.
"""


def build_instruction(context: ReadonlyContext) -> str:
    """Builds the system prompt for each request.

    `instruction` may be a string or a function. A function is called before every
    model call, which lets us inject the current time: the model has no clock, and it
    needs "now" to build time filters for logs and metrics.
    """
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return INSTRUCTION.format(project=PROJECT_ID, now=now)


root_agent = Agent(
    name="sre_assistant",
    model=MODEL,
    description="Read-only SRE assistant that investigates the `patient` service using logs, metrics and runbooks.",
    instruction=build_instruction,
    tools=[
        # Plain functions: ADK wraps each one into a FunctionTool automatically.
        search_runbooks,
        read_runbook,
        # Toolsets: each one expands into several tools fetched from a remote MCP server.
        logging_tools,
        monitoring_tools,
        # Long-term memory (Memory Bank), scoped by service rather than by user.
        search_past_incidents,
        save_investigation,
    ],
)
