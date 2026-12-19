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

from adk_components import SlackBot  # noqa: E402 - must come after load_dotenv
from slack_assistant.agent import root_agent, settings  # noqa: E402

if __name__ == "__main__":
    # Importing the agent loaded the settings, so the name is known to the registry.
    # Where the dialogues are kept is the `sessions` section of the settings.
    SlackBot(agent=root_agent, connection="slack/main", session_service=settings.session_service()).run()
