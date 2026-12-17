"""Slack assistant: the agent behind the Slack bot.

A coordinator with two specialists:
  * repo_assistant - the knowledge base: git repositories (agent/repo_assistant),
  * data_analyst   - numbers from BigQuery (bigquery_agent.py).

The specialists are attached as tools (AgentTool), not as sub-agents: the coordinator
calls one like a function, gets its answer back and writes the reply itself. With
sub-agents ADK would instead hand the whole conversation over to the specialist, and a
follow-up question on the other topic would have to find its way back. One question
may also need both specialists; as tools that is just two calls.

Slack itself is not here: `agent/slack_bot` receives the messages and runs this agent.
That keeps the agent testable without Slack (`adk web`, choose `slack_assistant`).
"""

from google.adk.agents import Agent
from google.adk.models import Gemini
from google.adk.tools.agent_tool import AgentTool

from repo_assistant.agent import build_agent as build_repo_assistant

from .bigquery_agent import build_agent as build_data_analyst

MODEL = Gemini(
    model="gemini-3.5-flash-lite",
    client_kwargs={"enterprise": True, "location": "global"},
)

INSTRUCTION = """\
You are a team assistant that people talk to in Slack. You have two specialists, which
you call as tools:

- `repo_assistant`: knows the team's git repositories - source code, configuration,
  documentation. Ask it anything about how a project works or where something is.
- `data_analyst`: queries the BigQuery dataset of the online shop. Ask it anything that
  needs numbers: counts, revenue, top products, trends.

How to work:
1. Decide which specialist the question belongs to and call it with a complete,
   self-contained request: the specialist does not see the conversation, so include
   the details from earlier messages that it needs (which repository, which period).
2. If a question needs both, call both and combine the answers.
3. Never answer questions about the code or the data from your own memory: the
   specialists are the only source. Greetings and questions about what you can do you
   answer yourself.
4. If a specialist reports that it could not find something, say so; do not fill the
   gap with a guess.

How to answer:
- Short and direct, the way a colleague answers in chat. Keep the specialist's
  evidence: file paths with line numbers, the figures and how they were computed.
- Plain Markdown: **bold**, `code`, code blocks, simple lists. No tables, no headings.
- Answer in the language the user writes in.
"""

root_agent = Agent(
    name="slack_assistant",
    model=MODEL,
    description="Team assistant for Slack: answers from git repositories and from BigQuery.",
    instruction=INSTRUCTION,
    tools=[AgentTool(agent=build_repo_assistant()), AgentTool(agent=build_data_analyst())],
)
