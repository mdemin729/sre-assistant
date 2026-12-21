"""Checks of the workspace's own code: the blueprint and the runner. No cloud, no model.

    python workspace/tests/test_workspace.py        (needs PyYAML: `cd agent && uv run python ../workspace/tests/test_workspace.py`)
"""

import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "runner"))

import blueprint  # noqa: E402
import runner as runner_module  # noqa: E402
from runner import Refused, Runner  # noqa: E402

FAKE = (sys.executable, str(HERE / "fake_opencode.py"))


def check(condition, message):
    if not condition:
        raise AssertionError(message)
    print("ok:", message)


def refused(call, status):
    try:
        call()
    except Refused as exc:
        return exc.status == status
    return False


def test_blueprint(tmp: Path):
    real = blueprint.load(HERE.parent / "blueprint.yaml")
    check(real["repositories"][0]["name"] == "sre-assistant", "the repository folder is named after the URL")
    check(real["limits"]["parallel"] == 2 and real["model"].startswith("google-vertex/"), "the shipped blueprint loads")
    config = blueprint.opencode_config(real)
    check(config["autoupdate"] is False and config["share"] == "disabled", "OpenCode neither updates itself nor shares")
    check("## sre-assistant" in blueprint.knowledge_text(real), "knowledge becomes sections of AGENTS.md")

    def bad(text):
        path = tmp / "bad.yaml"
        path.write_text(text, encoding="utf-8")
        try:
            blueprint.load(path)
        except blueprint.BlueprintError:
            return True
        return False

    model = "agent: {model: a/b}\n"
    check(bad("repositories: []"), "a blueprint without a model is refused")
    check(bad(model + "surprise: 1"), "an unknown section is refused")
    check(bad(model + "limits: {daily_usd: 0}"), "a limit of zero is refused")
    check(bad(model + "repositories: [{url: 'https://user:pw@github.com/a/b.git'}]"), "credentials in a URL are refused")
    check(bad(model + "repositories: [{url: 'git@github.com:a/b.git'}]"), "a URL that is not https is refused")
    check(bad(model + "repositories: [{url: 'https://h/a/x.git'}, {url: 'https://h/b/x.git'}]"), "two repositories in one folder are refused")
    check(bad(model + "repositories: [{url: 'https://h/a/x.git', name: '../x'}]"), "a folder name that leaves ~/repos is refused")
    check(bad(model + "initialize: [a, b]"), "initialize that is not text is refused")


def test_runner(tmp: Path):
    runner = Runner(state=tmp / "state", workdir=tmp, command=FAKE,
                    limits={"request_usd": 0.5, "daily_usd": 2.0, "timeout_seconds": 2, "parallel": 2})
    first = runner.ask("slack-c1-1", "why is it red?")
    check(first["answer"] == "answer to: why is it red? (session ses_new)" and first["stopped"] is None,
          "the answer is the text of the last step, not the remarks before it")
    check(first["steps"] == 2 and first["commands"] == ["bash: rg TODO"] and first["cost_usd"] == 0.03,
          "steps, commands and cost are reported")
    (tmp / "state" / "sessions.json").write_text(json.dumps({"slack-c1-1": "ses_kept"}))
    again = Runner(state=tmp / "state", workdir=tmp, command=FAKE).ask("slack-c1-1", "and now?")
    check("(session ses_kept)" in again["answer"], "a new runner continues the session stored for the key")
    check(runner.ask("slack-c1-2", "--session ses_other")["answer"].startswith("answer to: --session"),
          "a text that looks like an option is only text")

    slow = runner.ask("slack-c1-3", "slow")
    check(slow["stopped"] == "timeout" and slow["answer"] == "still looking", "a request that takes too long is stopped")
    costly = runner.ask("slack-c1-4", "costly")
    check(costly["stopped"] == "cost" and 0.5 < costly["cost_usd"] <= 0.8, "a request that costs too much is stopped")
    broken = runner.ask("slack-c1-5", "broken")
    check(broken["stopped"] == "error" and broken["error"] == "model said no", "an error of the agent is reported")

    (tmp / "state" / "sessions.json").write_text(json.dumps({"slack-c1-6": "ses_lost", "slack-c1-8": "ses_kept"}))
    lost = runner.ask("slack-c1-6", "hello")
    check(lost["stopped"] is None and lost["session"] == "ses_new", "a session OpenCode lost is replaced by a new one")
    down = runner.ask("slack-c1-8", "unavailable")
    kept = json.loads((tmp / "state" / "sessions.json").read_text())["slack-c1-8"]
    check(down["stopped"] == "error" and down["error"] == "503 try again" and kept == "ses_kept",
          "an error of the model does not cost a conversation its session")
    (tmp / "state" / "sessions.json").write_text(json.dumps({"slack-c1-9": "--model x"}))
    check("(session ses_new)" in runner.ask("slack-c1-9", "hi")["answer"], "a stored session id that is not one is not used")

    check(0.6 < runner.spent_today() < 1.0, "what the requests cost is added up for the day")
    (tmp / "state" / "spend.json").write_text(json.dumps({"date": runner_module._today(), "usd": 5.0}))
    check(refused(lambda: runner.ask("slack-c1-7", "hi"), 429), "no request starts after the day's budget is spent")
    (tmp / "state" / "spend.json").write_text(json.dumps({"date": "2020-01-01", "usd": 5.0}))
    check(runner.ask("slack-c1-7", "hi")["stopped"] is None, "yesterday's spending does not count today")
    check(refused(lambda: runner.ask("../etc", "hi"), 400) and refused(lambda: runner.ask("ok", " "), 400),
          "a bad key and an empty text are refused")


def test_queue_and_control(tmp: Path):
    log = tmp / "control.log"
    os.environ["FAKE_CONTROL_LOG"] = str(log)
    control = (sys.executable, str(HERE / "fake_control.py"))
    runner = Runner(state=tmp / "queue", workdir=tmp, command=FAKE, control=control, queue_seconds=0.3,
                    limits={"timeout_seconds": 3, "parallel": 1})
    results = {}
    slow = threading.Thread(target=lambda: results.update(slow=runner.ask("slack-c3-1", "slow")))
    slow.start()
    while runner._running == 0:        # until the agent is working on it
        threading.Event().wait(0.05)
    check(refused(lambda: runner.ask("slack-c3-1", "next"), 503), "a second request of a busy conversation is refused, not queued for minutes")
    check(refused(lambda: runner.ask("slack-c3-2", "other"), 503), "a request is refused when every slot is taken")
    slow.join()
    asked = log.read_text().split()
    check(results["slow"]["stopped"] == "timeout" and asked[0] == "kill", "a request that is stopped is ended through the helper")
    check(asked[-1] == "sweep", "when nothing is being answered, what the agent left running is swept away")
    check(runner.ask("slack-c3-2", "other")["stopped"] is None, "the slot is free again afterwards")


def test_http(tmp: Path):
    runner = Runner(state=tmp / "http", workdir=tmp, command=FAKE)
    callers = lambda header: "bot@example" if header == "Bearer good" else None  # noqa: E731
    server = ThreadingHTTPServer(("127.0.0.1", 0), runner_module.handler(runner, callers))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"

    def post(path, body, token="good"):
        request = urllib.request.Request(base + path, data=body, method="POST",
                                         headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    status, body = post("/v1/sessions/slack-c2-1/messages", json.dumps({"text": "ping"}).encode())
    check(status == 200 and body["answer"].startswith("answer to: ping"), "a request over HTTP is answered")
    check(post("/v1/sessions/slack-c2-1/messages", b'{"text": "ping"}', token="bad")[0] == 401, "a caller without a good token gets 401")
    check(post("/v1/sessions/slack-c2-1/messages", b"not json")[0] == 400, "a body that is not JSON gets 400")
    check(post("/v1/sessions/UPPER/messages", b'{"text": "x"}')[0] == 400, "a bad key gets 400")
    check(post("/v1/other", b"{}")[0] == 404, "another path gets 404")
    with urllib.request.urlopen(base + "/healthz", timeout=10) as response:
        check(response.status == 200, "the health check needs no token")
    server.shutdown()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        test_blueprint(Path(folder))
        test_runner(Path(folder))
        test_queue_and_control(Path(folder))
        test_http(Path(folder))
    print("ALL CHECKS PASSED")
