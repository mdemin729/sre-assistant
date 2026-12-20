"""SlackBot: puts any ADK agent into Slack.

    SlackBot(
        agent=my_agent,
        connection=SlackConnection(
            app_token=Secret("slack-bot-app-token"),   # xapp-..., Socket Mode
            bot_token=Secret("slack-bot-bot-token"),   # xoxb-..., Web API
        ),
    ).run()

`connection` may also be the name of a connection in the registry ("slack/main", see
adk_components.connections); `app_token=` and `bot_token=` remain as the short form.

What it answers to:
  * a direct message to the app,
  * a mention of the app (@name) in a channel it was invited to.
Other channel messages are ignored, so the bot never joins a conversation uninvited.

Conversations: ADK keeps the history of a dialogue in a session. One Slack thread is
one session, shared by everybody who writes in it; a direct-message chat without
threads is one session per day. Where sessions are kept is the `session_service`
argument (`Settings.session_service()`): with a lasting store a dialogue survives a
restart of the bot.

A session only contains what went through the agent, and in a channel that is just the
messages that mention the bot. People in a thread also talk to each other, so before
answering in a thread the bot reads the thread from Slack and hands the agent the
messages it has not seen yet (`thread_context`).

Why not ADK's own `google.adk.integrations.slack.SlackRunner`: it covers the transport
(Socket Mode through the slack-bolt package) but answers every reply in every thread
it can see, mention or not, posts the model's Markdown unconverted, and does not read
thread history. See docs/FINDINGS.md.

Pictures: an agent can produce files, which ADK calls artifacts (a chart drawn by
`chart_maker`, for one). The bot posts the pictures made while answering inside its
reply, under the text. That needs the bot token scope files:write; without it the
answer still arrives, with a line saying that the picture could not be attached.
"""

import asyncio
import logging
import os
import re
import weakref
from datetime import date

from google.adk.agents.base_agent import BaseAgent
from google.adk.artifacts import BaseArtifactService, InMemoryArtifactService
from google.adk.runners import Runner
from google.adk.sessions import BaseSessionService, InMemorySessionService
from google.adk.sessions.base_session_service import GetSessionConfig
from google.genai import types

from ..connections import SlackConnection, resolve
from ..secrets import Secret
from .client import SlackClient, to_mrkdwn

log = logging.getLogger("adk_components.slack")

MAX_ANSWER_CHARS = 12000
MAX_PICTURES = 5  # per answer
# What Slack shows as a picture inside a message.
PICTURE_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif"}
# Session state key: timestamp of the newest thread message the agent already knows.
KNOWN_UNTIL = "slack_known_until"


def session_key(channel: str, anchor: str) -> tuple[str, str]:
    """The (user id, session id) a conversation is stored under.

    `anchor` is the thread timestamp, or the date for a direct-message chat.

    The id is cut to what the strictest store accepts: Agent Platform Sessions takes
    lowercase letters, digits and hyphens, starting with a letter, 63 characters at
    most. A Slack timestamp ("1797478636.319439") has a dot, a channel id is uppercase.

    The owner of the session is the channel, not the person: several people write in
    one thread, and a session belongs to exactly one user id. The "slack-" prefix lets
    an IAM condition limit the bot to its own sessions (docs/IAM.md).
    """
    session_id = re.sub(r"[^a-z0-9]+", "-", f"slack-{channel}-{anchor}".lower()).strip("-")
    if len(session_id) > 63:
        raise ValueError(f"Session id '{session_id}' is longer than 63 characters")
    return f"slack-{channel}", session_id


def configure_logging() -> None:
    """The log format of the bot. `SlackBot.run` calls it; a start script calls it
    earlier if something before `run` should already be logged (the trace export)."""
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # it logs every request URL otherwise


class SlackBot:
    def __init__(
        self,
        agent: BaseAgent,
        *,
        connection: SlackConnection | dict | str | None = None,
        app_token: Secret | None = None,
        bot_token: Secret | None = None,
        app_name: str | None = None,
        session_service: BaseSessionService | None = None,
        artifact_service: BaseArtifactService | None = None,
        read_threads: bool = True,
        max_parallel: int = 4,
        working_reaction: str | None = "eyes",
    ) -> None:
        """
        Args:
            agent: the agent that answers; any ADK agent.
            connection: the Slack app to run as: a SlackConnection, its settings as a
                dict, or its name in the connections registry. Its app-level token
                (xapp-...) needs the scope connections:write; its bot token (xoxb-...)
                needs app_mentions:read, chat:write, im:history, reactions:write and,
                for `read_threads`, channels:history / groups:history.
            app_token, bot_token: the short form of `connection`: the two Secret
                references given directly.
            app_name: name the sessions are stored under; the agent's name by default.
            session_service: where dialogues are kept; `Settings.session_service()`
                builds one from the settings. By default the memory of this process:
                a restart forgets them (the thread in Slack then serves as the
                history, see `thread_context`).
            artifact_service: where files made by the agent are kept until they are
                posted. By default the memory of this process, which is enough: a
                picture is posted right after it is made and then dropped.
            read_threads: read unseen thread messages from Slack before answering.
            max_parallel: answers being prepared at once; further questions wait.
            working_reaction: emoji put on a message while it is being answered; None for none.
        """
        if connection is not None:
            if app_token or bot_token:
                raise TypeError("Give either connection= or app_token= and bot_token=, not both")
            self.connection = resolve(connection, SlackConnection)
        else:
            for label, token in (("app_token", app_token), ("bot_token", bot_token)):
                if not isinstance(token, Secret):
                    # A plain string here would be a token typed into a source file.
                    raise TypeError(f'{label} must be a Secret reference, e.g. Secret("slack-bot-{label.replace("_", "-")}")')
            self.connection = SlackConnection(app_token=app_token, bot_token=bot_token)
        self.app_name = app_name or agent.name
        self.sessions = session_service or InMemorySessionService()
        self.artifacts = artifact_service or InMemoryArtifactService()
        self.runner = Runner(
            agent=agent, app_name=self.app_name, session_service=self.sessions, artifact_service=self.artifacts
        )
        self.read_threads = read_threads
        self.working_reaction = working_reaction
        self.limit = asyncio.Semaphore(max_parallel)
        self.slack: SlackClient | None = None
        self.bot_user_id = ""
        self.seen: list[str] = []  # recent event ids: Slack may deliver an event twice
        # One lock per session: two messages in one thread are answered one after the
        # other. In parallel they would both append to the same session, which a
        # lasting store either refuses (StaleSessionError) or stores interleaved.
        # Weak values: a lock disappears once nobody holds or awaits it.
        self.locks: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()

    # --- running ----------------------------------------------------------------------

    def run(self) -> None:
        """Runs the bot until the process is stopped."""
        configure_logging()
        asyncio.run(self.serve())

    async def serve(self) -> None:
        if os.environ.get("PORT"):  # set by Cloud Run
            await serve_health(int(os.environ["PORT"]))
        # The tokens are read here, at start: a missing secret stops the bot at once,
        # with a message that names it.
        self.slack = SlackClient(self.connection.app_token.value(), self.connection.bot_token.value())
        identity = await self.slack.whoami()
        self.bot_user_id = identity["user_id"]
        log.info("bot user %s (%s) in workspace %s", identity["user"], identity["user_id"], identity["team"])
        await self.slack.listen(self.on_event)

    # --- one event ----------------------------------------------------------------------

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
            anchor, reply_in = thread, thread
        elif is_direct:
            anchor, reply_in = date.today().isoformat(), None
        else:  # a mention in a channel: answer in a thread under it
            anchor, reply_in = ts, ts
        owner, session_id = session_key(channel, anchor)
        if not is_direct:
            # The session is shared by the thread, so say who is writing.
            text = f"user {user}: {text}"

        log.info("question from %s in %s (session %s)", user, channel, session_id)
        if self.working_reaction:
            try:
                await self.slack.add_reaction(channel, ts, self.working_reaction)  # "seen, working on it"
            except Exception as exc:  # noqa: BLE001 - a missing reaction is not worth failing for
                log.debug("reaction failed: %s", exc)

        lock = self.locks.get(session_id)
        if lock is None:
            self.locks[session_id] = lock = asyncio.Lock()
        pictures: list[tuple[str, bytes]] = []
        async with lock, self.limit:
            try:
                known = await self.open_session(owner, session_id)
                context, read_until = "", "0"
                if thread and self.read_threads:
                    context, read_until = await self.thread_context(known, channel, thread, ts)
                # The mark moves to the newest message the agent now knows: this one,
                # or a later one that was already in the thread when it was read (a
                # question can wait in the queue). It never moves back.
                mark = max(known, ts, read_until, key=float)
                answer, pictures = await self.ask(owner, session_id, context + text, known_until=mark)
            except Exception:  # noqa: BLE001 - tell the person instead of staying silent
                log.exception("agent failed")
                answer = "Sorry, I could not answer this: an internal error occurred."
        await self.reply(channel, to_mrkdwn(answer)[:MAX_ANSWER_CHARS], reply_in, pictures)
        log.info("answered in %s (%d characters, %d picture(s))", channel, len(answer), len(pictures))

    async def reply(self, channel: str, text: str, thread: str | None, pictures: list[tuple[str, bytes]]) -> None:
        """Posts the answer; pictures go inside the message, under the text.

        If Slack does not take them that way, the text is posted alone and the
        pictures follow as ordinary attachments; if that fails too, a line says so.
        The answer itself is never lost to a problem with a picture.
        """
        if not pictures:
            await self.slack.post_message(channel, text, thread)
            return
        try:
            images = [(await self.slack.upload_file(name, data), "Chart attached to the answer") for name, data in pictures]
            await self.slack.post_message(channel, text, thread, images=images)
            return
        except Exception as exc:  # noqa: BLE001 - fall back to attachments
            log.warning("could not post the picture(s) inside the message: %s", exc)
        await self.slack.post_message(channel, text, thread)
        try:
            for name, data in pictures:
                await self.slack.upload_file(name, data, channel=channel, thread_ts=thread)
        except Exception as exc:  # noqa: BLE001 - tell the person why there is no picture
            log.warning("could not attach the picture(s): %s", exc)
            await self.slack.post_message(channel, f"_(The picture could not be attached: {exc})_", thread)

    async def open_session(self, owner: str, session_id: str) -> str:
        """Makes sure the session exists; returns the timestamp of the newest thread
        message the agent already knows ("0": none).

        That mark is kept in the session's state, so it lives exactly as long as the
        history it describes: in a lasting store both survive a restart, in memory
        both are gone and the thread is read from Slack again.
        """
        key = {"app_name": self.app_name, "user_id": owner, "session_id": session_id}
        # Only the state is needed here, not the events (the Runner reads those itself).
        session = await self.sessions.get_session(**key, config=GetSessionConfig(num_recent_events=0))
        if session is None:
            session = await self.sessions.create_session(**key)
        return session.state.get(KNOWN_UNTIL, "0")

    async def thread_context(self, known: str, channel: str, thread: str, current_ts: str) -> tuple[str, str]:
        """Thread messages the agent has not seen, as a text block to put before the
        question, and the timestamp of the newest message read ("0": none).

        `known` is the mark from `open_session`. With a new or forgotten session it is
        "0" and the whole thread is handed over once: the thread in Slack doubles as
        the lasting history.
        """
        try:
            messages = await self.slack.thread_messages(channel, thread)
        except Exception as exc:  # noqa: BLE001 - answer without context rather than not at all
            log.warning("could not read the thread: %s", exc)
            return "", "0"
        lines = []
        newest = "0"
        for message in messages:
            ts = message.get("ts", "0")
            newest = max(newest, ts, key=float)
            # Slack timestamps are decimal strings like "1797478636.319439".
            if float(ts) <= float(known) or ts == current_ts:
                continue
            mine = message.get("user") == self.bot_user_id
            if mine and known != "0":
                continue  # our own answers since then are already in the session
            author = "you (the assistant)" if mine else f"user {message.get('user') or message.get('username') or 'unknown'}"
            lines.append(f"{author}: {(message.get('text') or '').strip()[:2000]}")
        log.info("thread context: %d unseen message(s) of %d", len(lines), len(messages))
        if not lines:
            return "", newest
        # Numbered and explicitly ordered: without that the model takes "my previous
        # question" to mean any earlier question, not the last one.
        numbered = "\n".join(f"{i}. {line}" for i, line in enumerate(lines, 1))
        text = (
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
        return text, newest

    async def ask(self, owner: str, session_id: str, text: str, known_until: str) -> tuple[str, list[tuple[str, bytes]]]:
        """Runs the agent for one message; returns its final text and the pictures it
        made on the way, as (file name, bytes)."""
        message = types.Content(role="user", parts=[types.Part(text=text)])
        answer = ""
        made: list[str] = []  # names of the artifacts saved during this run
        # state_delta is stored together with the message, in one event: the mark moves
        # exactly when the message enters the history.
        run = self.runner.run_async(
            user_id=owner, session_id=session_id, new_message=message, state_delta={KNOWN_UNTIL: known_until}
        )
        # The runner yields events as the agent works (tool calls, partial text); only
        # the final response is what the user should see.
        async for event in run:
            # An event lists the artifacts saved with it, also those saved by an agent
            # that was called as a tool several levels down.
            if event.actions and event.actions.artifact_delta:
                made += [name for name in event.actions.artifact_delta if name not in made]
            if event.is_final_response() and event.content:
                answer += "".join(part.text or "" for part in event.content.parts or [])
        return answer.strip() or "I have no answer to that.", await self.take_pictures(owner, session_id, made)

    async def take_pictures(self, owner: str, session_id: str, names: list[str]) -> list[tuple[str, bytes]]:
        """Reads the pictures among these artifacts and removes them from the store:
        once posted, Slack keeps them."""
        key = {"app_name": self.app_name, "user_id": owner, "session_id": session_id}
        pictures = []
        for name in names:
            try:
                part = await self.artifacts.load_artifact(**key, filename=name)
                blob = part.inline_data if part else None
                # The same picture can be saved twice (shown and written to a file).
                new = blob and blob.data and all(blob.data != data for _, data in pictures)
                if new and blob.mime_type in PICTURE_TYPES and len(pictures) < MAX_PICTURES:
                    pictures.append((f"chart-{len(pictures) + 1}.{PICTURE_TYPES[blob.mime_type]}", blob.data))
                await self.artifacts.delete_artifact(**key, filename=name)
            except Exception as exc:  # noqa: BLE001 - an answer without its picture beats no answer
                log.warning("could not read the artifact %s: %s", name, exc)
        return pictures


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
