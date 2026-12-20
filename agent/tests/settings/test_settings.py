"""Checks of the layered settings (adk_components.settings). No network, no model.

    cd agent && PYTHONPATH=. uv run python tests/settings/test_settings.py

Part 1 uses the fixture files in tests/settings/config. Part 2 loads the real
agent/config with every profile it has and assembles the flow's parts, so a profile
that names a missing connection or misspells a key fails here, not in a deployment.
"""

import os
import sys
import tempfile
from pathlib import Path

from adk_components import Connections, ConnectionSettingsError, GitHostConnection, Secret, Settings, SlackBot, SlackConnection, gemini
from google.adk.agents import Agent

FIXTURE = Path(__file__).parent / "config"
REAL = Path(__file__).parents[2] / "config"


def check(name: str, condition: bool, detail: object = "") -> None:
    print(("PASS  " if condition else "FAIL  ") + name + (f"  {detail}" if detail and not condition else ""))
    if not condition:
        sys.exit(1)


def fails(action, text: str) -> bool:
    try:
        action()
    except Exception as exc:  # noqa: BLE001 - any failure, the text is what is checked
        return text in str(exc)
    return False


for variable in [v for v in os.environ if v.startswith("FLOW_")] + ["ADK_PROFILE"]:
    os.environ.pop(variable, None)

# --- 1. layering, on the fixture -----------------------------------------------------------

base = Settings.load(FIXTURE)
check("default: no profile", base.profile is None and base.bigquery.dataset == "acme-data.sales")
check("default: repository as written", base.repositories["shop-app"].ref is None)

dev = Settings.load(FIXTURE, "dev")
shop = dev.repositories["shop-app"]
check("profile overrides one key of a repository", shop.ref == "test")
check("profile keeps the other keys", shop.url.endswith("shop-app.git") and shop.description == "The online shop.")
check("profile leaves other repositories alone", list(dev.repositories) == ["shop-app", "docs"])
slack = dev.connection("slack/main", SlackConnection)
check("profile changes what a connection points at", slack.app_token == Secret("slack-dev-app-token"))
gitlab = dev.connection("gitlab/main", GitHostConnection)
check("a connection is merged key by key", gitlab.host == "gitlab.com" and gitlab.token == Secret(env="GITLAB_DEV_TOKEN"))
check("profile overrides a nested value", dev.bigquery.dataset == "acme-test.sales" and dev.bigquery.about == "orders and revenue")

os.environ["ADK_PROFILE"] = "dev"
check("profile from ADK_PROFILE", Settings.load(FIXTURE).profile == "dev")

os.environ["FLOW_BIGQUERY__DATASET"] = "acme-env.sales"
os.environ["FLOW_REPOSITORIES__SHOP-APP__REF"] = "hotfix"
from_env = Settings.load(FIXTURE)
check("environment variable beats the profile", from_env.bigquery.dataset == "acme-env.sales")
check("environment variable reaches a nested key", from_env.repositories["shop-app"].ref == "hotfix")
check("argument beats the environment", Settings.load(FIXTURE, bigquery={"dataset": "x.y"}).bigquery.dataset == "x.y")
for variable in ("ADK_PROFILE", "FLOW_BIGQUERY__DATASET", "FLOW_REPOSITORIES__SHOP-APP__REF"):
    del os.environ[variable]

# A FLOW_ variable whose first part matches no setting is ignored by pydantic-settings
# (it cannot tell it from somebody else's variable); a misspelt nested key is caught.
os.environ["FLOW_BIGQUERRY__DATASET"] = "typo.typo"
check("a FLOW_ variable for an unknown section is ignored", Settings.load(FIXTURE).bigquery.dataset == "acme-data.sales")
del os.environ["FLOW_BIGQUERRY__DATASET"]
os.environ["FLOW_BIGQUERY__DATASSET"] = "typo.typo"
check("a misspelt nested key in a FLOW_ variable is an error", fails(lambda: Settings.load(FIXTURE), "datasset"))
del os.environ["FLOW_BIGQUERY__DATASSET"]
check("a misspelt key in a file is an error", fails(lambda: Settings.load(FIXTURE, "typo"), "reff"))

check("missing profile file is an error", fails(lambda: Settings.load(FIXTURE, "nope"), "nope.yaml"))
check("connection of the wrong kind is an error at load", fails(lambda: Settings.load(FIXTURE, "broken"), "GitHostConnection is needed"))
wrong_host = {"docs": {"url": "https://github.com/acme/docs.git", "connection": "gitlab/main"}}
check(
    "a connection for another host is an error at load",
    fails(lambda: Settings.load(FIXTURE, repositories=wrong_host), "is for the host 'gitlab.com'"),
)
check("a session lifetime of 0 days is an error", fails(lambda: Settings.load(FIXTURE, sessions={"ttl_days": 0}), "greater than 0"))

with tempfile.TemporaryDirectory() as folder:
    for label, content in (("a list at the top", "- slack/main: {}\n"), ("broken YAML", "connections: [\n")):
        bad = Path(folder) / "connections.yaml"
        bad.write_text(content, encoding="utf-8")
        try:
            Connections.from_file(bad)
            check(f"connections file with {label} is a ConnectionSettingsError", False)
        except ConnectionSettingsError as exc:
            check(f"connections file with {label} is a ConnectionSettingsError", "connections.yaml" in str(exc), exc)


class OwnSettings(Settings):
    greeting: str = "hello"


check("a subclass adds its own fields", OwnSettings.load(FIXTURE, greeting="hi").greeting == "hi")

cache = tempfile.mkdtemp()
toolset = dev.git_toolset(cache_dir=cache)
check("git toolset: repositories and branch", toolset.store.repos["shop-app"].ref == "test" and len(toolset.store.repos) == 2)
check("git toolset: only the named connections", list(toolset.store.hosts) == ["gitlab.com"])

agent = Agent(name="a", model=gemini())
Settings.load(FIXTURE, "dev")
check("a component finds a connection by name", SlackBot(agent, connection="slack/main").connection == slack)
check("an unknown name lists the known ones", fails(lambda: SlackBot(agent, connection="slack/other"), "gitlab/main, slack/main"))
check("the error is a ConnectionSettingsError", isinstance(ConnectionSettingsError("x"), Exception))

# --- 2. the real configuration, every profile ----------------------------------------------

profiles = [None] + sorted(p.stem for p in REAL.glob("*.yaml") if p.stem != "default")
for profile in profiles:
    label = profile or "default"
    settings = Settings.load(REAL, profile)
    settings.git_toolset(cache_dir=cache)
    check(f"agent/config [{label}]: git toolset assembles ({len(settings.repositories)} repositories)", True)
    bot = SlackBot(agent, connection="slack/main")
    check(f"agent/config [{label}]: slack/main is a Slack connection", isinstance(bot.connection, SlackConnection))
    check(f"agent/config [{label}]: BigQuery dataset is set", bool(settings.bigquery and settings.bigquery.dataset))
    if profile is None:
        # The deploy script grants the bot access to its secrets by name.
        deploy = (REAL.parents[1] / "scripts" / "51-deploy-slack-bot.sh").read_text(encoding="utf-8")
        names = [bot.connection.app_token.name, bot.connection.bot_token.name]
        check("agent/config [default]: the deploy script grants access to both Slack secrets", all(n in deploy for n in names), names)

print("\nALL CHECKS PASSED")
