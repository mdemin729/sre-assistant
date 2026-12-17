"""Runs an agent from a script: no UI, no server. One question in, the answer out.

    cd agent
    uv run python examples/ask.py "Which file defines sayTime?"
    uv run python examples/ask.py --agent examples.data_analyst "How many users are from Brasil?"

This is what `adk web`, `adk run` and the SlackBot component do inside: a `Runner`
drives the agent, a session service keeps the dialogue.
"""

import argparse
import asyncio
import importlib
import sys
from pathlib import Path

from dotenv import load_dotenv

AGENT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(AGENT_DIR))  # so that adk_components and the agent packages import
load_dotenv(Path(__file__).parent / ".env")  # project and region; before the agents are imported

from google.adk.runners import Runner  # noqa: E402
from google.adk.sessions import InMemorySessionService  # noqa: E402
from google.genai import types  # noqa: E402


async def ask(agent, question: str) -> str:
    sessions = InMemorySessionService()
    runner = Runner(agent=agent, app_name="ask", session_service=sessions)
    await sessions.create_session(app_name="ask", user_id="me", session_id="one")
    message = types.Content(role="user", parts=[types.Part(text=question)])
    answer = ""
    # The runner yields events while the agent works; tool calls are printed as progress.
    async for event in runner.run_async(user_id="me", session_id="one", new_message=message):
        for call in event.get_function_calls():
            print(f"  [{event.author}] {call.name}({', '.join(f'{k}={v!r}' for k, v in (call.args or {}).items())})", file=sys.stderr)
        if event.is_final_response() and event.content:
            answer = "".join(part.text or "" for part in event.content.parts or [])
    return answer


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent", default="examples.own_agent", help="package that has agent.root_agent")
    parser.add_argument("question")
    args = parser.parse_args()
    root_agent = importlib.import_module(f"{args.agent}.agent").root_agent
    print(asyncio.run(ask(root_agent, args.question)))
