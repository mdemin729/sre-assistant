"""A minimal Slack client: Socket Mode for receiving events, Web API for answering.

Written against Slack's HTTP and WebSocket protocol directly (httpx and websockets,
both already dependencies of ADK) instead of adding Slack's SDK: the project keeps to
Google's libraries, and the part of the protocol needed here is small.

Socket Mode in one paragraph: the bot asks Slack for a one-time WebSocket address
(`apps.connections.open`, authorised by the app-level token `xapp-...`), connects to
it, and Slack pushes events through that connection. The connection is outbound, so the
bot needs no public URL and can sit behind a firewall or in a private Cloud Run service.
Every event must be acknowledged within 3 seconds, otherwise Slack sends it again.
"""

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable

import httpx
import websockets

log = logging.getLogger("adk_components.slack")

API = "https://slack.com/api/"


class SlackError(Exception):
    pass


class SlackClient:
    def __init__(self, app_token: str, bot_token: str) -> None:
        self._app_token = app_token
        self._bot_token = bot_token
        self._http = httpx.AsyncClient(timeout=30)

    async def _call(self, method: str, token: str, payload: dict | None = None) -> dict:
        response = await self._http.post(API + method, headers={"Authorization": f"Bearer {token}"}, json=payload or {})
        data = response.json()
        # Slack answers 200 even for failures; the real outcome is the "ok" field.
        if not data.get("ok"):
            raise SlackError(f"{method}: {data.get('error')}")
        return data

    async def whoami(self) -> dict:
        """Identity of the bot user: needed to recognise the bot's own messages."""
        return await self._call("auth.test", self._bot_token)

    async def post_message(self, channel: str, text: str, thread_ts: str | None = None) -> None:
        payload = {"channel": channel, "text": text, "unfurl_links": False}
        if thread_ts:
            payload["thread_ts"] = thread_ts
        await self._call("chat.postMessage", self._bot_token, payload)

    async def thread_messages(self, channel: str, thread_ts: str, limit: int = 50) -> list[dict]:
        """All messages of a thread, oldest first (needs the *:history scopes)."""
        # This method takes form fields, not a JSON body, unlike the posting methods.
        response = await self._http.post(
            API + "conversations.replies",
            headers={"Authorization": f"Bearer {self._bot_token}"},
            data={"channel": channel, "ts": thread_ts, "limit": str(limit)},
        )
        data = response.json()
        if not data.get("ok"):
            raise SlackError(f"conversations.replies: {data.get('error')}")
        return data.get("messages", [])

    async def add_reaction(self, channel: str, ts: str, emoji: str) -> None:
        await self._call("reactions.add", self._bot_token, {"channel": channel, "timestamp": ts, "name": emoji})

    async def listen(self, on_event: Callable[[dict], Awaitable[None]]) -> None:
        """Receives events forever, reconnecting when the connection drops.

        Slack closes each connection after a while by design (it announces that with a
        "disconnect" frame), so reconnecting is the normal path, not an error path.
        """
        delay = 1
        while True:
            try:
                url = (await self._call("apps.connections.open", self._app_token))["url"]
                async with websockets.connect(url, ping_interval=20) as socket:
                    log.info("connected to Slack")
                    delay = 1
                    async for raw in socket:
                        frame = json.loads(raw)
                        if frame.get("envelope_id"):
                            # Acknowledge first, work later: the answer of an agent takes
                            # far longer than the 3 seconds Slack waits.
                            await socket.send(json.dumps({"envelope_id": frame["envelope_id"]}))
                        if frame.get("type") == "events_api":
                            # A task per event: a slow answer must not block the socket.
                            asyncio.create_task(_guarded(on_event, frame["payload"]))
                        elif frame.get("type") == "disconnect":
                            log.info("Slack asked to reconnect (%s)", frame.get("reason"))
                            break
            except SlackError as exc:
                if "invalid_auth" in str(exc) or "not_allowed_token_type" in str(exc):
                    raise  # a wrong token will not fix itself
                log.warning("Slack API error: %s", exc)
            except (OSError, websockets.WebSocketException, httpx.HTTPError) as exc:
                log.warning("connection lost: %s", exc)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)


async def _guarded(handler: Callable[[dict], Awaitable[None]], payload: dict) -> None:
    try:
        await handler(payload)
    except Exception:  # noqa: BLE001 - one failed event must not take the bot down
        log.exception("event handler failed")


def to_mrkdwn(markdown: str) -> str:
    """Converts the model's Markdown into Slack's own dialect ("mrkdwn").

    They differ in small ways: bold is *one asterisk*, links are <url|text>, and there
    are no headings. Code blocks are left untouched.
    """
    parts = re.split(r"(```.*?```)", markdown, flags=re.DOTALL)
    for i in range(0, len(parts), 2):  # even items are outside code blocks
        text = parts[i]
        text = re.sub(r"\*\*(.+?)\*\*", r"*\1*", text)
        text = re.sub(r"^#{1,6}\s+(.+)$", r"*\1*", text, flags=re.MULTILINE)
        text = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"<\2|\1>", text)
        text = re.sub(r"^(\s*)[*-]\s+", r"\1• ", text, flags=re.MULTILINE)
        parts[i] = text
    # Slack shows the language tag of a fenced block as text; drop it.
    return re.sub(r"```[a-zA-Z0-9_+-]*\n", "```\n", "".join(parts))
