"""Asks the deployed agent a question through the Agent Platform SDK (Python).

    uv run --directory agent python ../scripts/ask_sdk.py "What should I check when 5xx spikes?"

The same thing `scripts/ask.sh` does over REST, but via the SDK: this is what the web
chat backend will use. Credentials come from Application Default Credentials.
"""

import asyncio
import subprocess
import sys

import agentplatform

REGION = "us-central1"
DISPLAY_NAME = "sre-assistant"


def gcloud(*args: str) -> str:
    # shell=True so that Windows finds gcloud.cmd.
    return subprocess.run("gcloud " + " ".join(args), shell=True, capture_output=True, text=True).stdout.strip()


async def main(question: str) -> None:
    project = gcloud("config", "get-value", "project")
    user_id = gcloud("config", "get-value", "account")

    client = agentplatform.Client(project=project, location=REGION)

    # Find the agent by display name instead of hard-coding its numeric ID.
    runtimes = [r for r in client.runtimes.list() if r.api_resource.display_name == DISPLAY_NAME]
    if len(runtimes) != 1:
        sys.exit(f"Expected exactly one agent named {DISPLAY_NAME!r}, found {len(runtimes)}")
    # list() returns bare resources; get() additionally attaches the callable methods.
    app = client.runtimes.get(name=runtimes[0].api_resource.name)
    print(f">> agent={app.api_resource.name}")

    # The methods below are not defined in the SDK: they are generated at run time from
    # the list of methods the deployed app declares (see "API URLs" in the console).
    session = await app.async_create_session(user_id=user_id)
    print(f">> user={user_id} session={session['id']}")

    # An async generator: events arrive one by one as the agent works (like a Java Flow/Publisher).
    async for event in app.async_stream_query(user_id=user_id, session_id=session["id"], message=question):
        for part in (event.get("content") or {}).get("parts", []):
            if "function_call" in part:
                print(f"[tool call] {part['function_call']['name']}({part['function_call'].get('args', {})})")
            elif "function_response" in part:
                print(f"[tool result] {part['function_response']['name']}")
            elif part.get("text"):
                print(part["text"])


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "What runbooks do you have?"))
