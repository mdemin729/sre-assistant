"""The Slack bot process: the `slack_assistant` agent, put into Slack.

Run:  uv run --directory agent python -m slack_bot

Everything the bot does is in the `SlackBot` component (agent/adk_components/slack);
this file only says which agent answers and which connection is the Slack app. What
"slack/main" is comes from agent/config, per profile (ADK_PROFILE).
"""

from pathlib import Path

from dotenv import load_dotenv

# Project and region for the model (the same file `adk web` reads for this agent).
load_dotenv(Path(__file__).parent.parent / "slack_assistant" / ".env")

from adk_components import SlackBot, export_traces_to_cloud  # noqa: E402 - must come after load_dotenv
from adk_components.slack.bot import configure_logging  # noqa: E402
from slack_assistant.agent import root_agent, settings  # noqa: E402

if __name__ == "__main__":
    # Importing the agent loaded the settings, so the name is known to the registry.
    # Where the dialogues are kept is the `sessions` section of the settings.
    configure_logging()  # before the first log line below
    if settings.telemetry.traces:  # in Cloud Run: FLOW_TELEMETRY__TRACES=true
        export_traces_to_cloud("slack-bot")
    SlackBot(agent=root_agent, connection="slack/main", session_service=settings.session_service()).run()
