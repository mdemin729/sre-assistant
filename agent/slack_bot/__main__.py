"""The Slack bot process: the `slack_assistant` agent, put into Slack.

Run:  uv run --directory agent python -m slack_bot

Everything the bot does is in the `SlackBot` component (agent/adk_components/slack);
this file only says which agent answers and which secrets hold the tokens.
"""

from pathlib import Path

from dotenv import load_dotenv

# Project and region for the model (the same file `adk web` reads for this agent).
load_dotenv(Path(__file__).parent.parent / "slack_assistant" / ".env")

from adk_components import Secret, SlackBot  # noqa: E402 - must come after load_dotenv
from slack_assistant.agent import root_agent  # noqa: E402

if __name__ == "__main__":
    SlackBot(
        agent=root_agent,
        # Names of secrets in Secret Manager (created by scripts/50-slack-bot-secrets.sh).
        app_token=Secret("slack-bot-app-token"),
        bot_token=Secret("slack-bot-bot-token"),
    ).run()
