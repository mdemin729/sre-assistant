"""Checks of the `ask_engineer` tool against a runner played by httpx.MockTransport.

    cd agent && uv run python tests/workspace/test_workspace_tool.py
"""

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from adk_components import Settings, workspace_engineer  # noqa: E402
from adk_components.workspace import session_key  # noqa: E402

seen: list[httpx.Request] = []


def runner(request: httpx.Request) -> httpx.Response:
    seen.append(request)
    text = json.loads(request.content)["text"]
    if text == "busy":
        return httpx.Response(429, json={"error": "today's budget of $10.00 is spent"})
    if text == "long":
        return httpx.Response(200, json={"answer": "half", "commands": [], "stopped": "timeout", "steps": 9, "cost_usd": 0.4})
    if text == "bad":
        return httpx.Response(200, json={"answer": "", "commands": [], "stopped": "error", "error": "model said no"})
    return httpx.Response(200, json={"answer": "42", "commands": ["bash: rg x"], "stopped": None, "steps": 2, "cost_usd": 0.1})


def check(condition, message):
    if not condition:
        raise AssertionError(message)
    print("ok:", message)


async def main():
    ask = workspace_engineer("http://runner:8080/", identity=lambda audience: f"token-for-{audience}",
                             transport=httpx.MockTransport(runner))
    context = SimpleNamespace(session=SimpleNamespace(id="slack-C0CSZ8K6C9Z-1797780535.560969"))

    answer = await ask("why?", context)
    check(answer == {"answer": "42", "commands": ["bash: rg x"]}, "the engineer's answer and commands come back")
    check(seen[-1].url.path == "/v1/sessions/slack-c0csz8k6c9z-1797780535-560969/messages",
          "the ADK session id, made lower-case, is the key of the engineer's session")
    check(seen[-1].headers["authorization"] == "Bearer token-for-workspace-runner", "the ID token is for the runner's audience")
    check("note" in await ask("long", context), "a request that was cut short says so")
    check((await ask("busy", context))["error"].endswith("is spent"), "a refusal of the runner is passed on")
    check("model said no" in (await ask("bad", context))["error"], "a failure of the engineer is passed on")

    def offline(request):
        raise httpx.ConnectError("no route")

    lost = workspace_engineer("http://runner:8080", identity=lambda a: "t", transport=httpx.MockTransport(offline))
    check("could not be reached" in (await lost("x", context))["error"], "an unreachable runner is an answer, not an exception")
    check(session_key("A_b/c" * 40) == ("a-b-c" * 40)[:80].strip("-") and session_key("!!") == "session", "any session id becomes a valid key")

    check(Settings().workspace.url is None, "without a setting there is no workspace")
    check(Settings(workspace={"url": "http://10.0.0.2:8080"}).workspace.timeout_seconds == 660, "the timeout has a default")


if __name__ == "__main__":
    asyncio.run(main())
    print("ALL CHECKS PASSED")
