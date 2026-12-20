"""Connections: the settings of one external system, as one named object.

A connection answers "how do we reach Slack / this git host": the references to its
secrets plus the settings that are not secret (host, user name). Components take a
connection instead of loose token parameters, so two components that talk to the same
system share one object:

    slack  = SlackConnection(app_token=Secret("slack-bot-app-token"), bot_token=Secret("slack-bot-bot-token"))
    gitlab = GitHostConnection("gitlab.com", token=Secret("gitlab-read-token"))

    SlackBot(agent=assistant, connection=slack)
    GitRepositoryToolset(repositories=[...], connections=[gitlab])

A connection holds no secret values, only `Secret` references, so it can be written in
code or in a file that is committed to git.

The registry (`Connections`) gives connections names, so a flow says WHICH connection
it wants and the environment says what that is:

    connections = Connections.from_file("connections.yaml")
    SlackBot(agent=assistant, connection=connections["slack/main"])

connections.yaml (the same mapping is the `connections` section of the settings):

    connections:
      slack/main:
        type: slack
        app_token: slack-bot-app-token        # names of secrets in Secret Manager
        bot_token: slack-bot-bot-token
      gitlab/main:
        type: git_host
        host: gitlab.com
        token: gitlab-read-token

A component also accepts just the name (`connection="slack/main"`); it is then looked
up in the default registry. Normally that is the `connections` section of the flow's
settings (`Settings.load`, see settings.py), where a profile per environment says what
each name points at; `Connections.from_file(...).use_as_default()` sets it by hand.

What a connection deliberately is NOT: a store of OAuth tokens of end users. That is
the job of Google's own mechanisms (ADK's auth classes, Agent Identity auth providers);
see docs/FINDINGS.md.
"""

import logging
from pathlib import Path
from typing import Annotated, Literal, TypeVar

import yaml
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from .secrets import Secret

log = logging.getLogger("adk_components.connections")


class ConnectionSettingsError(Exception):
    """A connection is missing, of the wrong kind, or its settings are invalid."""


class Connection(BaseModel):
    """Base of all connections. Immutable, and unknown settings are an error (a typo
    in a file must not be silently ignored)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    def describe(self) -> str:
        """For log and error messages. Never contains a secret value."""
        return self.type  # every subclass has this field


class SlackConnection(Connection):
    """A Slack app, reached through Socket Mode (events) and the Web API (answers)."""

    type: Literal["slack"] = "slack"
    # App-level token (xapp-..., scope connections:write): opens the Socket Mode connection.
    app_token: Secret
    # Bot token (xoxb-...): calls the Web API as the bot user.
    bot_token: Secret

    def describe(self) -> str:
        return f"Slack app ({self.app_token.describe()}, {self.bot_token.describe()})"


class GitHostConnection(Connection):
    """Read access to the repositories of one git host over HTTPS."""

    type: Literal["git_host"] = "git_host"
    # Host as it appears in repository URLs; a port is part of it ("git.acme.io:8443").
    host: str
    # Access token; a read-only one is enough. Serves submodules on the same host too.
    token: Secret
    # User name sent with the token. None picks the one the host documents:
    # "x-access-token" for GitHub, "oauth2" otherwise (GitLab accepts any).
    username: str | None = Field(default=None, pattern=r"^[A-Za-z0-9._-]+$")

    def __init__(self, host: str | None = None, **settings) -> None:
        # Lets the host be passed without a keyword, as in the example above.
        if host is not None:
            settings["host"] = host
        super().__init__(**settings)

    def user(self) -> str:
        return self.username or ("x-access-token" if "github" in self.host else "oauth2")

    def describe(self) -> str:
        return f"git host {self.host} ({self.token.describe()})"


# The kinds a file may contain. pydantic picks the class by the `type` field.
AnyConnection = Annotated[SlackConnection | GitHostConnection, Field(discriminator="type")]
_AnyConnection = TypeAdapter(AnyConnection)

C = TypeVar("C", bound=Connection)


class Connections:
    """A named set of connections: what `connections.yaml` is in memory."""

    def __init__(self, connections: dict[str, Connection | dict], *, source: str = "code") -> None:
        self.source = source  # where it was read from, for error messages
        self._items: dict[str, Connection] = {}
        for name, item in connections.items():
            if isinstance(item, Connection):
                self._items[name] = item
                continue
            try:
                self._items[name] = _AnyConnection.validate_python(item)
            except ValidationError as exc:
                raise ConnectionSettingsError(f"Connection '{name}' in {source} is not valid: {exc}") from exc

    @classmethod
    def from_file(cls, path: str | Path) -> "Connections":
        """Reads a YAML or JSON file with one top-level key, `connections`."""
        path = Path(path)
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError) as exc:
            raise ConnectionSettingsError(f"Cannot read the connections file {path}: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("connections"), dict):
            raise ConnectionSettingsError(f"{path} must have a top-level 'connections' mapping of name to settings")
        return cls(data["connections"], source=str(path))

    @classmethod
    def default(cls) -> "Connections":
        """The registry that names are looked up in; see `use_as_default`."""
        if _default is None:
            raise ConnectionSettingsError(
                "A connection was referred to by name, but no registry is in use. "
                "Load the settings first (Settings.load), or pass a connection object."
            )
        return _default

    def use_as_default(self) -> "Connections":
        """Makes this the registry of the process. `Settings.load` calls it."""
        global _default  # noqa: PLW0603
        if _default is not None and _default._items != self._items:
            # Not an error (tests load one configuration after another), but a name
            # now means something else than a moment ago, which is worth a line.
            log.warning(
                "The default connections registry changes from %s (%s) to %s (%s)",
                _default.source,
                ", ".join(_default.names()) or "none",
                self.source,
                ", ".join(self.names()) or "none",
            )
        _default = self
        return self

    def names(self) -> list[str]:
        return sorted(self._items)

    def __contains__(self, name: str) -> bool:
        return name in self._items

    def __getitem__(self, name: str) -> Connection:
        if name not in self._items:
            known = ", ".join(self.names()) or "none"
            raise ConnectionSettingsError(f"No connection named '{name}' in {self.source}. Known connections: {known}")
        return self._items[name]

    def get(self, name: str, kind: type[C]) -> C:
        """The connection with this name, checked to be of the kind the caller needs."""
        item = self[name]
        if not isinstance(item, kind):
            raise ConnectionSettingsError(
                f"Connection '{name}' in {self.source} is a {type(item).__name__}, but a {kind.__name__} is needed here"
            )
        return item


_default: Connections | None = None


def resolve(value: "Connection | dict | str", kind: type[C]) -> C:
    """What components call on their `connection` setting. Accepts an object, its
    settings as a dict (from JSON or YAML), or a name in the default registry."""
    if isinstance(value, kind):
        return value
    if isinstance(value, str):
        return Connections.default().get(value, kind)
    if isinstance(value, dict):
        try:
            return kind.model_validate(value)
        except ValidationError as exc:
            raise ConnectionSettingsError(f"Not a valid {kind.__name__}: {exc}") from exc
    raise ConnectionSettingsError(f"Expected a {kind.__name__}, its settings or its name, got {type(value).__name__}")
