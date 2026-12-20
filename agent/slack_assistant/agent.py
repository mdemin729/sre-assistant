"""Slack assistant: the agent behind the Slack bot.

A flow assembled from `adk_components` (see agent/README.md):

    coordinator
      |- repository_expert  - the knowledge base: git repositories
      |- bigquery_analyst   - numbers from BigQuery

Slack itself is not here: `agent/slack_bot` puts this agent into Slack. That keeps the
agent testable without Slack (`adk web`, choose `slack_assistant`).
"""

from adk_components import bigquery_analyst, coordinator, repository_expert
from repo_assistant.agent import repositories, settings  # the same knowledge base, the same clones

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
)
