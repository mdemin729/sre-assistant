"""Checks of where the Slack bot keeps its dialogues (ADK sessions).

    cd agent && PYTHONPATH=. uv run python tests/sessions/test_sessions.py
    ... tests/sessions/test_sessions.py --cloud <agent engine id>     # opt-in, see below

No Slack and no model: Slack is a fake that records what is posted, and the agent is
`Counter`, which answers with the number of user messages in its session. So an answer
shows directly what history the agent had.

The same scenario runs against each store:
  memory   in this process: a new bot object has forgotten everything
  sqlite   in a temporary file: a NEW PROCESS continues the dialogue ("restart")
  cloud    the managed Sessions service, only with --cloud: the same restart check
           against the real service, which has no emulator. Creates one session in the
           given Agent Runtime instance and deletes it at the end. Needs ADC with
           permission to use sessions there (roles/aiplatform.sessionUser).

The steps of the scenario run as child processes (`--step`), which is what makes the
restart real: nothing but the store connects them.
"""

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from adk_components import Settings, SlackBot, SlackConnection
from adk_components.slack.bot import KNOWN_UNTIL, session_key
from google.adk.agents import BaseAgent
from google.adk.events import Event, EventActions
from google.genai import types

CONFIG = Path(__file__).parent / "config"
CHANNEL, BOT = "C0TEST", "UBOT"


def check(name: str, condition: bool, detail: object = "") -> None:
    print(("PASS  " if condition else "FAIL  ") + name + (f"  {detail}" if detail and not condition else ""))
    if not condition:
        sys.exit(1)


class Counter(BaseAgent):
    """Answers "n=<user messages in the session>"; slow enough for answers to overlap."""

    async def _run_async_impl(self, ctx):
        await asyncio.sleep(0.05)
        count = sum(1 for event in ctx.session.events if event.author == "user")
        answer = types.Content(role="model", parts=[types.Part(text=f"n={count}")])
        yield Event(author=self.name, invocation_id=ctx.invocation_id, content=answer)


class Painter(BaseAgent):
    """Saves a picture as an artifact, the way ADK does for a chart, and says "done"."""

    async def _run_async_impl(self, ctx):
        picture = types.Part.from_bytes(data=b"\x89PNG fake", mime_type="image/png")
        version = await ctx.artifact_service.save_artifact(
            app_name=ctx.app_name, user_id=ctx.user_id, session_id=ctx.session.id, filename="made.png", artifact=picture
        )
        yield Event(author=self.name, invocation_id=ctx.invocation_id, actions=EventActions(artifact_delta={"made.png": version}))
        yield Event(author=self.name, invocation_id=ctx.invocation_id, content=types.Content(role="model", parts=[types.Part(text="done")]))


async def pictures() -> None:
    """A picture made by the agent is posted inside the answer; the fallbacks."""
    connection = SlackConnection(app_token={"env": "UNUSED"}, bot_token={"env": "UNUSED"})

    async def run(**fake) -> FakeSlack:
        bot = SlackBot(Painter(name="painter"), connection=connection)
        bot.slack, bot.bot_user_id = FakeSlack([]), BOT
        for name, value in fake.items():
            setattr(bot.slack, name, value)
        await bot.on_event(mention("U1", f"{int(time.time())}.000001", None))
        left = await bot.artifacts.list_artifact_keys(app_name=bot.app_name, user_id=f"slack-{CHANNEL}", session_id=None)
        check("pictures: nothing is left in the artifact store", not left, left)
        return bot.slack

    slack = await run()
    check("pictures: uploaded privately and shown inside the answer", slack.images == [("F1", "Chart attached to the answer")] and slack.uploads[0][2] is None, (slack.images, slack.uploads))
    check("pictures: the answer text is posted once", slack.posted == ["done"], slack.posted)
    slack = await run(refuse_blocks=True)
    check("pictures: if Slack refuses the blocks, text first and the file as an attachment", slack.posted == ["done"] and slack.uploads[-1][2] == CHANNEL, (slack.posted, slack.uploads))
    slack = await run(refuse_uploads=True)
    check("pictures: without the upload permission the answer still arrives, with a note", slack.posted[0] == "done" and "missing_scope" in slack.posted[1], slack.posted)


class FakeSlack:
    def __init__(self, thread: list[dict]) -> None:
        self.thread, self.posted = thread, []
        self.images, self.uploads, self.refuse_blocks, self.refuse_uploads = [], [], False, False

    async def add_reaction(self, channel, ts, name) -> None:
        pass

    async def thread_messages(self, channel, thread) -> list[dict]:
        return self.thread

    async def post_message(self, channel, text, thread_ts, images=None) -> None:
        if images and self.refuse_blocks:
            raise RuntimeError("invalid_blocks")
        self.posted.append(text)
        self.images += images or []

    async def upload_file(self, filename, data, title="", channel=None, thread_ts=None) -> str:
        if self.refuse_uploads:
            raise RuntimeError("missing_scope")
        self.uploads.append((filename, len(data), channel))
        return f"F{len(self.uploads)}"


def new_bot(thread: list[dict]) -> SlackBot:
    """A bot as after a start of the process: settings read, a fresh session service."""
    settings = Settings.load(CONFIG)
    tokens = SlackConnection(app_token={"env": "UNUSED"}, bot_token={"env": "UNUSED"})  # never read: no serve()
    bot = SlackBot(Counter(name="counter"), connection=tokens, session_service=settings.session_service())
    bot.slack, bot.bot_user_id = FakeSlack(thread), BOT
    return bot


def mention(user: str, ts: str, thread: str | None) -> dict:
    event = {"type": "app_mention", "channel": CHANNEL, "user": user, "ts": ts, "text": f"<@{BOT}> question at {ts}"}
    return {"event_id": f"Ev{ts}", "event": event | ({"thread_ts": thread} if thread else {})}


async def last_user_text(bot: SlackBot, root: str) -> str:
    """What the agent was given for the latest message, thread context included."""
    owner, session_id = session_key(CHANNEL, root)
    session = await bot.sessions.get_session(app_name=bot.app_name, user_id=owner, session_id=session_id)
    texts = [event.content.parts[0].text for event in session.events if event.author == "user" and event.content]
    return texts[-1]


async def step(name: str, root: str) -> dict:
    """One part of the scenario; `root` is the timestamp of the message that starts the thread."""
    base = int(float(root))
    at = lambda seconds: f"{base + seconds}.000001"  # noqa: E731
    said = lambda user, seconds: {"user": user, "ts": at(seconds), "text": f"{user} at {seconds}"}  # noqa: E731
    owner, session_id = session_key(CHANNEL, root)

    if name == "first":
        # U1 mentions the bot in the channel; then U2 chats in the thread and mentions it too.
        bot = new_bot([])
        await bot.on_event(mention("U1", root, None))
        bot.slack.thread = [said("U1", 0), said(BOT, 1), said("U2", 2), said("U2", 3)]
        await bot.on_event(mention("U2", at(3), root))
        return {"answers": bot.slack.posted, "text": await last_user_text(bot, root)}
    if name == "second":
        # After a "restart": U1 writes in the same thread again.
        bot = new_bot([said("U1", 0), said(BOT, 1), said("U2", 2), said("U2", 3), said(BOT, 4), said("U1", 5)])
        await bot.on_event(mention("U1", at(5), root))
        return {"answers": bot.slack.posted, "text": await last_user_text(bot, root)}
    if name == "parallel":
        # Five people write in the thread at the same moment.
        bot = new_bot([])
        await asyncio.gather(*(bot.on_event(mention(f"U{i}", at(10 + i), root)) for i in range(5)))
        session = await bot.sessions.get_session(app_name=bot.app_name, user_id=owner, session_id=session_id)
        return {"answers": sorted(bot.slack.posted), "state": session.state.get(KNOWN_UNTIL)}
    if name == "late":
        # A question that is answered late: by then somebody has written after it. That
        # message is handed over once, with this question, and not again with the next.
        bot = new_bot([said("U3", 30), said("U3", 31)])
        await bot.on_event(mention("U3", at(30), root))
        session = await bot.sessions.get_session(app_name=bot.app_name, user_id=owner, session_id=session_id)
        mark, first_text = session.state.get(KNOWN_UNTIL), await last_user_text(bot, root)
        bot.slack.thread = [said("U3", 30), said("U3", 31), said("U3", 32)]
        await bot.on_event(mention("U3", at(32), root))
        return {"mark": mark, "expected": at(31), "first": first_text, "next": await last_user_text(bot, root)}
    if name == "cleanup":
        bot = new_bot([])
        await bot.sessions.delete_session(app_name=bot.app_name, user_id=owner, session_id=session_id)
        gone = await bot.sessions.get_session(app_name=bot.app_name, user_id=owner, session_id=session_id)
        return {"gone": gone is None}
    raise SystemExit(f"unknown step {name}")


def run_step(name: str, root: str, env: dict) -> dict:
    """Runs a step in a new process and returns what it printed as its last line."""
    done = subprocess.run(  # noqa: S603 - this very script
        [sys.executable, __file__, "--step", name, root], env={**os.environ, **env}, capture_output=True, text=True, check=False
    )
    if done.returncode:
        check(f"step '{name}' ran", False, done.stderr[-1500:])
    return json.loads(done.stdout.strip().splitlines()[-1])


def scenario(store: str, env: dict, lasting: bool) -> None:
    root = f"{int(time.time())}.000001"  # a new thread per run: the cloud store keeps sessions
    try:
        first = run_step("first", root, env)
        check(f"{store}: two people in one thread share one session", first["answers"] == ["n=1", "n=2"], first)
        check(f"{store}: the author is named to the agent", "user U2: question" in first["text"], first["text"])
        check(
            f"{store}: unseen thread messages are handed over, seen ones are not",
            "1. user U2: U2 at 2" in first["text"] and "U1 at 0" not in first["text"],
            first["text"],
        )
        second = run_step("second", root, env)
        if lasting:
            check(f"{store}: a new process continues the dialogue", second["answers"] == ["n=3"], second)
            check(
                f"{store}: after the restart the thread is not handed over again",
                "Earlier messages" not in second["text"],
                second["text"],
            )
        else:
            check(f"{store}: a new process starts from nothing", second["answers"] == ["n=1"], second)
            check(f"{store}: and reads the whole thread from Slack", "user U1: U1 at 0" in second["text"], second["text"])
        parallel = run_step("parallel", root, env)
        start = 4 if lasting else 1
        check(
            f"{store}: messages at the same moment are answered one after another",
            parallel["answers"] == [f"n={start + i}" for i in range(5)],
            parallel,
        )
        check(f"{store}: the mark of what is known is in the session state", bool(parallel["state"]), parallel)
        late = run_step("late", root, env)
        check(f"{store}: the mark is the newest message read, not the question", late["mark"] == late["expected"], late)
        check(
            f"{store}: a message written after the question is handed over once",
            "U3 at 31" in late["first"] and "U3 at 31" not in late["next"],
            late,
        )
    finally:
        if lasting:
            check(f"{store}: the test session is deleted", run_step("cleanup", root, env)["gone"])


if __name__ == "__main__":
    if sys.argv[1:2] == ["--step"]:
        print(json.dumps(asyncio.run(step(sys.argv[2], sys.argv[3]))))
        sys.exit(0)

    for variable in [v for v in os.environ if v.startswith("FLOW_")] + ["ADK_PROFILE"]:
        os.environ.pop(variable, None)

    # --- the session id every store accepts -------------------------------------------------
    owner, session_id = session_key("C0AB12CDE", "1797478636.319439")
    check("session id: lowercase letters, digits and hyphens", session_id == "slack-c0ab12cde-1797478636-319439", session_id)
    check("session owner is the channel", owner == "slack-C0AB12CDE", owner)
    check("a direct-message chat is one session per day", session_key("D0XY", "2026-12-18")[1] == "slack-d0xy-2026-12-18")

    # --- the settings choose the store --------------------------------------------------------
    name = lambda **overrides: type(Settings.load(CONFIG, **overrides).session_service()).__name__  # noqa: E731
    with tempfile.TemporaryDirectory() as folder:
        database = str(Path(folder) / "sessions.db")
        check("store memory", name() == "InMemorySessionService")
        check("store sqlite", name(sessions={"store": "sqlite", "path": database}) == "SqliteSessionService")
        engine = "projects/p/locations/us-central1/reasoningEngines/123"
        check("store agent_platform", name(sessions={"store": "agent_platform", "agent_engine": engine}) == "ExpiringSessions")
        try:
            Settings.load(CONFIG, sessions={"store": "agent_platform"})
            check("agent_platform without an instance is an error", False)
        except ValueError as exc:
            check("agent_platform without an instance is an error", "needs agent_engine" in str(exc), exc)

        # --- the scenario, per store ------------------------------------------------------------
        scenario("memory", {"FLOW_SESSIONS__STORE": "memory"}, lasting=False)
        scenario("sqlite", {"FLOW_SESSIONS__STORE": "sqlite", "FLOW_SESSIONS__PATH": database}, lasting=True)

    asyncio.run(pictures())

    if sys.argv[1:2] == ["--cloud"]:
        cloud = {"FLOW_SESSIONS__STORE": "agent_platform", "FLOW_SESSIONS__AGENT_ENGINE": sys.argv[2], "FLOW_SESSIONS__TTL_DAYS": "1"}
        scenario("cloud", cloud, lasting=True)
    else:
        print("SKIP  cloud: the managed Sessions service is checked only with --cloud <agent engine id>")
    print("ALL CHECKS PASSED")
