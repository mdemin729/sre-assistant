"""The Slack bot process: the `slack_assistant` agent, put into Slack.

Run:  uv run --directory agent python -m slack_bot

Everything the bot does is in the `SlackBot` component (agent/adk_components/slack);
this file only says which agent answers and which connection is the Slack app.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# Project and region for the model (the same file `adk web` reads for this agent).
load_dotenv(Path(__file__).parent.parent / "slack_assistant" / ".env")

from adk_components import Connections, SlackBot  # noqa: E402 - must come after load_dotenv
from slack_assistant.agent import root_agent  # noqa: E402

if __name__ == "__main__":
    # agent/connections.yaml, unless the environment names another file.
    connections = Connections.from_file(os.environ.get("ADK_CONNECTIONS", Path(__file__).parent.parent / "connections.yaml"))
    SlackBot(agent=root_agent, connection=connections["slack/main"]).run()
