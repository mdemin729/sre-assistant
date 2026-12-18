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
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ConfigDict, model_validator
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
    connection: str | None = None  # name of a git_host connection; None clones anonymously


class GitSettings(_Section):
    cache_dir: Path | None = None  # where the clones live
    allow_http: bool = False  # for tests against a local git server only


class BigQuerySettings(_Section):
    dataset: str  # "project.dataset"
    about: str = ""  # tells the model what the data is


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

    @model_validator(mode="after")
    def _repository_connections_exist(self):
        # Fails when the settings are loaded, not on the first question to the agent.
        for name, repository in self.repositories.items():
            if repository.connection:
                try:
                    self.connection(repository.connection, GitHostConnection)
                except Exception as exc:
                    raise ValueError(f"Repository '{name}': {exc}") from exc
        return self

    # --- loading -----------------------------------------------------------------------

    @classmethod
    def load(cls: type[S], config_dir: str | Path, profile: str | None = None, **overrides) -> S:
        """Reads <config_dir>/default.yaml and, on top of it, <config_dir>/<profile>.yaml.

        The profile is the argument, else the environment variable ADK_PROFILE, else
        none. The connections of the result become the default registry: components
        given a connection by name ("slack/main") find it there.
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
