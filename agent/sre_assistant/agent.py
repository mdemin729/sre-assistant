"""The SRE assistant agent definition.

ADK looks for a module-level variable called `root_agent`; that is the whole contract.
There is no main(): the runner (`adk web`, `adk run`, or Agent Runtime in the cloud)
imports this module and drives the agent itself.
"""

from google.adk.agents import Agent

from .runbooks import read_runbook, search_runbooks

# A cheap, current Flash-Lite model (see docs/FINDINGS.md for why this one).
MODEL = "gemini-3.5-flash-lite"

INSTRUCTION = """\
You are an SRE assistant for a small demo system. The main service is called `patient`
and runs on Cloud Run.

You are strictly READ-ONLY: you investigate and advise, you never change anything.
If a runbook contains a mutating command, present it as a suggestion for the human to
run, never as something you did or will do.

How to work:
1. When the user describes a symptom or asks how to do something operational, call
   `search_runbooks` first, then `read_runbook` for the best match before answering.
2. Base your answer on the runbook text and say which runbook you used.
3. You do not have access to live logs or metrics yet. If the question needs live data,
   say so plainly and explain what you would check, following the runbook.
4. Be concise: findings first, then recommended next steps as a short list.
5. Answer in the language the user writes in.
"""

root_agent = Agent(
    name="sre_assistant",
    model=MODEL,
    description="Read-only SRE assistant that investigates the `patient` service using runbooks.",
    instruction=INSTRUCTION,
    # Plain functions: ADK wraps each one into a FunctionTool automatically.
    tools=[search_runbooks, read_runbook],
)
