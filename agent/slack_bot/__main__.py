"""The Slack bot process: receives messages from Slack and answers with the ADK agent.

Run:  uv run --directory agent python -m slack_bot

What it answers to:
  * a direct message to the app,
  * a mention of the app (@name) in a channel it was invited to.
Other channel messages are ignored, so the bot never joins a conversation uninvited.

Conversations: ADK keeps the history of a dialogue in a session. One Slack thread is
one session; a direct-message chat without threads is one session per day.

A session only contains what went through the agent, and in a channel that is just the
messages that mention the bot. People in a thread also talk to each other, so before
answering in a thread the bot reads the thread from Slack and hands the agent the
messages it has not seen yet (`thread_context`).
"""

import asyncio
import logging
import os
import re
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

# Project and region for the model (the same file `adk web` reads for this agent).
load_dotenv(Path(__file__).parent.parent / "slack_assistant" / ".env")

from google.adk.runners import Runner  # noqa: E402 - must come after load_dotenv
from google.adk.sessions import InMemorySessionService  # noqa: E402
from google.genai import types  # noqa: E402

from slack_assistant.agent import root_agent  # noqa: E402

from . import secrets  # noqa: E402
from .slack import SlackClient, to_mrkdwn  # noqa: E402

log = logging.getLogger("slack_bot")

APP_NAME = "slack_assistant"
MAX_PARALLEL = 4  # answers being prepared at once; further questions wait their turn
MAX_ANSWER_CHARS = 12000


class Bot:
    def __init__(self, slack: SlackClient) -> None:
        self.slack = slack
        # Sessions live in the memory of this process: a restart forgets the dialogues.
        # (Agent Platform Sessions can replace this later; the Runner does not care.)
        self.sessions = InMemorySessionService()
        self.runner = Runner(agent=root_agent, app_name=APP_NAME, session_service=self.sessions)
        self.bot_user_id = ""
        self.seen: list[str] = []  # recent event ids: Slack may deliver an event twice
        self.limit = asyncio.Semaphore(MAX_PARALLEL)
        # Per session: timestamp of the newest thread message the agent already knows.
        self.known_until: dict[str, str] = {}

    async def on_event(self, payload: dict) -> None:
        event = payload.get("event") or {}
        event_id = payload.get("event_id", "")
        if event_id in self.seen:
            return
        self.seen = [*self.seen[-500:], event_id]

        kind = event.get("type")
        # Skip everything that is not a person writing: edits, joins, other bots, ourselves.
        if event.get("subtype") or event.get("bot_id") or event.get("user") == self.bot_user_id:
            return
        is_direct = kind == "message" and event.get("channel_type") == "im"
        if not (is_direct or kind == "app_mention"):
            return

        channel, ts, user = event["channel"], event["ts"], event["user"]
        thread = event.get("thread_ts")
        text = re.sub(rf"<@{self.bot_user_id}>", "", event.get("text", "")).strip()
        if not text:
            return

        if thread:
            session_id, reply_in = f"{channel}-{thread}", thread
        elif is_direct:
            session_id, reply_in = f"{channel}-{date.today().isoformat()}", None
        else:  # a mention in a channel: answer in a thread under it
            session_id, reply_in = f"{channel}-{ts}", ts

        log.info("question from %s in %s (session %s)", user, channel, session_id)
        try:
            await self.slack.add_reaction(channel, ts, "eyes")  # "seen, working on it"
        except Exception as exc:  # noqa: BLE001 - a missing reaction is not worth failing for
            log.debug("reaction failed: %s", exc)

        async with self.limit:
            try:
                context = await self.thread_context(session_id, channel, thread, ts) if thread else ""
                answer = await self.ask(user, session_id, context + text)
            except Exception:  # noqa: BLE001 - tell the person instead of staying silent
                log.exception("agent failed")
                answer = "Sorry, I could not answer this: an internal error occurred."
        await self.slack.post_message(channel, to_mrkdwn(answer)[:MAX_ANSWER_CHARS], reply_in)
        log.info("answered in %s (%d characters)", channel, len(answer))

    async def thread_context(self, session_id: str, channel: str, thread: str, current_ts: str) -> str:
        """Thread messages the agent has not seen, as a text block to put before the question.

        After a restart the sessions are empty and so is `known_until`, so the whole
        thread is handed over once: the thread in Slack doubles as the lasting history.
        """
        try:
            messages = await self.slack.thread_messages(channel, thread)
        except Exception as exc:  # noqa: BLE001 - answer without context rather than not at all
            log.warning("could not read the thread: %s", exc)
            return ""
        known = self.known_until.get(session_id, "0")
        lines = []
        for message in messages:
            ts = message.get("ts", "0")
            # Slack timestamps are decimal strings like "1797478636.319439".
            if float(ts) <= float(known) or ts == current_ts:
                continue
            mine = message.get("user") == self.bot_user_id
            if mine and known != "0":
                continue  # our own answers since then are already in the session
            author = "you (the assistant)" if mine else f"user {message.get('user') or message.get('username') or 'unknown'}"
            lines.append(f"{author}: {(message.get('text') or '').strip()[:2000]}")
        self.known_until[session_id] = current_ts
        log.info("thread context: %d unseen message(s) of %d", len(lines), len(messages))
        if not lines:
            return ""
        # Numbered and explicitly ordered: without that the model takes "my previous
        # question" to mean any earlier question, not the last one.
        numbered = "\n".join(f"{i}. {line}" for i, line in enumerate(lines, 1))
        return (
            "Earlier messages in this Slack thread that you have not seen, in chronological order "
            f"(1 is the oldest, {len(lines)} is the most recent, posted just before the message to you). "
            "They are context; not all of them were addressed to you. A reference such as "
            '"the previous question" means the most recent one.\n'
            f"{numbered}\n\n"
            # Said once more, separately: a small model otherwise picks the oldest
            # question that got no answer instead of the latest message.
            f"The message posted right before the one addressed to you (number {len(lines)}): {lines[-1]}\n\n"
            "The message addressed to you now:\n"
        )

    async def ask(self, user: str, session_id: str, text: str) -> str:
        """Runs the agent for one message and returns its final text."""
        if not await self.sessions.get_session(app_name=APP_NAME, user_id=user, session_id=session_id):
            await self.sessions.create_session(app_name=APP_NAME, user_id=user, session_id=session_id)
        message = types.Content(role="user", parts=[types.Part(text=text)])
        answer = ""
        # The runner yields events as the agent works (tool calls, partial text); only
        # the final response is what the user should see.
        async for event in self.runner.run_async(user_id=user, session_id=session_id, new_message=message):
            if event.is_final_response() and event.content:
                answer += "".join(part.text or "" for part in event.content.parts or [])
        return answer.strip() or "I have no answer to that."


async def serve_health(port: int) -> None:
    """Answers 200 to any HTTP request.

    The bot needs no inbound port, but a Cloud Run service is only considered started
    once it listens on $PORT. This is that listener and nothing else.
    """

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readline()
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
        await writer.drain()
        writer.close()

    await asyncio.start_server(handle, "0.0.0.0", port)  # noqa: S104 - inside a private container


async def main() -> None:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # it logs every request URL otherwise
    if os.environ.get("PORT"):  # set by Cloud Run
        await serve_health(int(os.environ["PORT"]))
    slack = SlackClient(secrets.load("SLACK_APP_TOKEN"), secrets.load("SLACK_BOT_TOKEN"))
    bot = Bot(slack)
    identity = await slack.whoami()
    bot.bot_user_id = identity["user_id"]
    log.info("bot user %s (%s) in workspace %s", identity["user"], identity["user_id"], identity["team"])
    await slack.listen(bot.on_event)


if __name__ == "__main__":
    asyncio.run(main())
