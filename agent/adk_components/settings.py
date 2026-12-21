"""Settings of a flow, layered the way Spring Boot layers its configuration.

    config/
      default.yaml     everything the environments share
      dev.yaml         only what differs in the "dev" profile
      prod.yaml

    settings = Settings.load("config")            # profile from ADK_PROFILE, if set
    settings = Settings.load("config", "dev")     # or named in code (tests)

Where a value comes from, highest priority first:

  1. keyword arguments of `Settings.load(...)`           (tests)
  2. environment variables `FLOW_...`                    (a deployment)
  3. config/<profile>.yaml                               (the profile)
  4. config/default.yaml
  5. the defaults written in the classes below

The files are merged key by key at every depth, so a profile file repeats only the keys
it changes. That is why repositories and connections are mappings by name, not lists:

    # default.yaml                                 # dev.yaml
    repositories:                                  repositories:
      shop-app:                                      shop-app:
        url: https://gitlab.com/acme/shop.git          ref: test
        connection: gitlab/main                    connections:
    connections:                                     gitlab/main:
      gitlab/main:                                     token: gitlab-dev-read-token
        type: git_host
        host: gitlab.com
        token: gitlab-read-token

A connection keeps its NAME in every profile; only what it points at changes, so the
code of a flow never mentions an environment.

An environment variable addresses a nested key with two underscores:
FLOW_BIGQUERY__DATASET=acme-test.sales, FLOW_REPOSITORIES__SHOP-APP__REF=hotfix.
Use them for single values; anything structured belongs in a profile file. Two things
to know: variable names are matched without regard to case, and a variable whose first
part matches no setting (FLOW_BIGQUERRY__...) is ignored, while a misspelt key deeper
down, or anywhere in a file, is an error.

No secret values are ever in these files, only names of secrets (`Secret`).

The reading and merging is done by the pydantic-settings library (`BaseSettings`): the
closest Python counterpart of Spring's @ConfigurationProperties.
"""

import os
import re
from pathlib import Path
from typing import Literal, TypeVar
from urllib.parse import urlsplit

from google.adk.sessions import BaseSessionService, InMemorySessionService
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict, YamlConfigSettingsSource

from .connections import AnyConnection, C, Connections, GitHostConnection

PROFILE_VARIABLE = "ADK_PROFILE"

S = TypeVar("S", bound="Settings")


class _Section(BaseModel):
    # A misspelt key in a file is an error, not a silently ignored line.
    model_config = ConfigDict(extra="forbid")


class RepositorySettings(_Section):
    """One repository of the git knowledge base; its name is the key in the mapping."""

    url: str
    ref: str | None = None  # branch or tag; None means the remote's default branch
    description: str = ""
    # Name of a git_host connection for the host in `url`. A token serves its whole
    # host, so with None the repository is cloned anonymously only if no other
    # repository names a connection for the same host.
    connection: str | None = None


class GitSettings(_Section):
    cache_dir: Path | None = None  # where the clones live
    allow_http: bool = False  # for tests against a local git server only


class BigQuerySettings(_Section):
    dataset: str  # "project.dataset"
    about: str = ""  # tells the model what the data is
    charts: bool = False  # the analyst may also draw charts of its results


class SessionSettings(_Section):
    """Where dialogues (ADK sessions) are kept. See `Settings.session_service`.

    memory          in this process; a restart forgets them. For tests.
    sqlite          a local file: survives restarts of a process on one machine. What
                    `adk web` does too. Useless on Cloud Run, whose file system is memory.
    agent_platform  the managed Sessions service of Agent Platform: survives redeploys.
                    Needs an Agent Runtime instance to hold the sessions (an empty one
                    will do, see scripts/session-store-id.sh).
    """

    store: Literal["memory", "sqlite", "agent_platform"] = "memory"
    # sqlite: the file. A relative path is relative to the folder that holds config/.
    path: Path = Path(".adk/sessions.db")
    # agent_platform: the instance, as its numeric id or its full resource name
    # (projects/<project>/locations/<region>/reasoningEngines/<id>). With the id alone
    # the project and region come from GOOGLE_CLOUD_PROJECT and GOOGLE_CLOUD_LOCATION.
    agent_engine: str | None = None
    # agent_platform: a session is deleted this many days after it was created (the
    # service's own default is 365). The other stores keep sessions until deleted.
    # None leaves the lifetime to the service.
    ttl_days: int | None = Field(default=30, gt=0)

    @model_validator(mode="after")
    def _agent_engine_is_given(self):
        if self.store == "agent_platform":
            if not self.agent_engine:
                raise ValueError("store 'agent_platform' needs agent_engine (FLOW_SESSIONS__AGENT_ENGINE)")
            if not re.fullmatch(_ENGINE_NAME, self.agent_engine):
                raise ValueError(
                    f"agent_engine '{self.agent_engine}' is neither a numeric id nor "
                    "projects/<project>/locations/<region>/reasoningEngines/<id>"
                )
        return self


_ENGINE_NAME = r"(?:projects/(?P<project>[^/]+)/locations/(?P<location>[^/]+)/reasoningEngines/)?(?P<id>\d+)"


class TelemetrySettings(_Section):
    # Send ADK's spans to Cloud Trace (adk_components.export_traces_to_cloud). Off by
    # default: a laptop run should not write into the project's traces unasked.
    traces: bool = False


class WorkspaceSettings(_Section):
    # Where the workspace runner listens (adk_components.workspace_engineer), e.g.
    # http://10.128.0.2:8080. Empty: the agent has no engineer to hand tasks to.
    url: str | None = None
    audience: str = "workspace-runner"
    # A little more than the runner's own limit (workspace/blueprint.yaml, limits).
    timeout_seconds: int = Field(default=660, gt=0)


class Settings(BaseSettings):
    """The settings the components of this library need. A flow with settings of its
    own subclasses this and adds fields; they are layered the same way."""

    model_config = SettingsConfigDict(env_prefix="FLOW_", env_nested_delimiter="__", extra="forbid")

    # The profile these settings were loaded with; None means default.yaml alone.
    profile: str | None = None
    connections: dict[str, AnyConnection] = {}
    repositories: dict[str, RepositorySettings] = {}
    git: GitSettings = GitSettings()
    bigquery: BigQuerySettings | None = None
    sessions: SessionSettings = SessionSettings()
    telemetry: TelemetrySettings = TelemetrySettings()
    workspace: WorkspaceSettings = WorkspaceSettings()

    # The folder that holds config/: relative paths in the settings start there.
    _base_dir: Path = PrivateAttr(default_factory=Path.cwd)

    @model_validator(mode="after")
    def _repository_connections_exist(self):
        # Fails when the settings are loaded, not on the first question to the agent.
        for name, repository in self.repositories.items():
            if repository.connection:
                try:
                    connection = self.connection(repository.connection, GitHostConnection)
                except Exception as exc:
                    raise ValueError(f"Repository '{name}': {exc}") from exc
                # A token is matched to a repository by host (port included), so a
                # connection for another host would silently never be used.
                host = urlsplit(repository.url).netloc
                if connection.host != host:
                    raise ValueError(
                        f"Repository '{name}' is on the host '{host}', but its connection "
                        f"'{repository.connection}' is for the host '{connection.host}'"
                    )
        return self

    # --- loading -----------------------------------------------------------------------

    @classmethod
    def load(cls: type[S], config_dir: str | Path, profile: str | None = None, **overrides) -> S:
        """Reads <config_dir>/default.yaml and, on top of it, <config_dir>/<profile>.yaml.

        The profile is the argument, else the environment variable ADK_PROFILE, else
        none. The connections of the result become the default registry: components
        given a connection by name ("slack/main") find it there.

        A process has one default registry, so the settings loaded LAST decide what a
        name means for components created after that; replacing a registry that had
        other connections is logged as a warning. A process that loads several
        configurations should pass connection objects (`settings.connection(...)`)
        instead of names.
        """
        config_dir = Path(config_dir)
        profile = profile or os.environ.get(PROFILE_VARIABLE) or None
        files = [config_dir / "default.yaml"]
        if profile:
            files.append(config_dir / f"{profile}.yaml")
        for file in files:
            if not file.is_file():  # pydantic-settings would skip a missing file silently
                raise FileNotFoundError(f"Settings file {file} does not exist (profile: {profile or 'none'})")

        # pydantic-settings asks the class which sources to read and in which order
        # (first wins). The files are not known before `load` is called, hence a
        # subclass made here, under the same name so that error messages read well.
        def sources(
            _cls, settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings
        ) -> tuple[PydanticBaseSettingsSource, ...]:
            # Later files override earlier ones; deep_merge merges nested mappings.
            yaml_files = YamlConfigSettingsSource(settings_cls, yaml_file=files, yaml_file_encoding="utf-8", deep_merge=True)
            return init_settings, env_settings, yaml_files

        layered = type(cls.__name__, (cls,), {"settings_customise_sources": classmethod(sources)})
        settings = layered(profile=profile, **overrides)
        settings._base_dir = config_dir.resolve().parent
        settings.registry().use_as_default()
        return settings

    # --- what a flow takes from the settings ---------------------------------------------

    def registry(self) -> Connections:
        source = f"settings (profile: {self.profile or 'default'})"
        return Connections(dict(self.connections), source=source)

    def connection(self, name: str, kind: type[C]) -> C:
        """The connection with this name, checked to be of the kind needed."""
        return self.registry().get(name, kind)

    def git_toolset(self, **overrides):
        """A GitRepositoryToolset over `repositories`, with the connections they name."""
        from .git import GitRepositoryToolset  # imported here: git imports this package's other modules

        names = sorted({r.connection for r in self.repositories.values() if r.connection})
        arguments = {
            "repositories": [
                {"name": name, "url": r.url, "ref": r.ref, "description": r.description} for name, r in self.repositories.items()
            ],
            "connections": [self.connection(name, GitHostConnection) for name in names],
            "cache_dir": self.git.cache_dir,
            "allow_http": self.git.allow_http,
        }
        return GitRepositoryToolset(**{**arguments, **overrides})

    def session_service(self) -> BaseSessionService:
        """The ADK session service the `sessions` section describes.

        All three are implementations of one ADK interface (like a Spring Data
        repository with several back ends), so a flow never knows which one it has.
        """
        sessions = self.sessions
        if sessions.store == "memory":
            return InMemorySessionService()
        if sessions.store == "sqlite":
            from google.adk.sessions.sqlite_session_service import SqliteSessionService

            path = sessions.path if sessions.path.is_absolute() else self._base_dir / sessions.path
            path.parent.mkdir(parents=True, exist_ok=True)
            return SqliteSessionService(db_path=str(path))

        # Imported here: it needs the google-cloud-agentplatform package, which the
        # other two stores do not.
        from google.adk.sessions import VertexAiSessionService

        ttl = f"{sessions.ttl_days * 86400}s" if sessions.ttl_days else None

        class ExpiringSessions(VertexAiSessionService):
            # The service takes the lifetime per session, at creation. Set here, it
            # also covers sessions that ADK's Runner creates by itself.
            async def create_session(self, **kwargs):
                if ttl and "ttl" not in kwargs and "expire_time" not in kwargs:
                    kwargs["ttl"] = ttl
                return await super().create_session(**kwargs)

        engine = re.fullmatch(_ENGINE_NAME, sessions.agent_engine)
        # With agent_engine_id given, the app name of a session can be anything;
        # without it ADK would demand that the app name is the instance id.
        return ExpiringSessions(project=engine["project"], location=engine["location"], agent_engine_id=engine["id"])
