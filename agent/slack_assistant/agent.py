"""Slack assistant: the agent behind the Slack bot.

A flow assembled from `adk_components` (see agent/README.md):

    coordinator
      |- repository_expert  - the knowledge base: git repositories
      |- bigquery_analyst   - numbers from BigQuery
      |- ask_engineer       - a tool: the coding agent in the workspace VM (when configured)

Slack itself is not here: `agent/slack_bot` puts this agent into Slack. That keeps the
agent testable without Slack (`adk web`, choose `slack_assistant`).
"""

from adk_components import bigquery_analyst, coordinator, repository_expert, workspace_engineer
from adk_components.workspace import INSTRUCTION as ENGINEER_INSTRUCTION
from repo_assistant.agent import repositories, settings  # the same knowledge base, the same clones

# The engineer exists only where a workspace is configured (workspace.url in agent/config,
# FLOW_WORKSPACE__URL in Cloud Run): a laptop run has none.
engineer = settings.workspace.url and workspace_engineer(
    settings.workspace.url,
    audience=settings.workspace.audience,
    timeout=settings.workspace.timeout_seconds,
)

root_agent = coordinator(
    name="slack_assistant",
    role="a team assistant that people talk to in Slack",
    description="Team assistant for Slack: answers from git repositories and from BigQuery.",
    specialists=[
        repository_expert(repositories),
        bigquery_analyst(
            # Which dataset is a setting (agent/config), so a profile can point at test data.
            dataset=settings.bigquery.dataset,
            about=settings.bigquery.about,
            charts=settings.bigquery.charts,
        ),
    ],
    tools=[engineer] if engineer else None,
    extra_instruction=ENGINEER_INSTRUCTION if engineer else "",
)
