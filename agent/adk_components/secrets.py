"""A reference to a secret: components are configured with these, never with values.

A component setting such as `app_token=Secret("slack-bot-app-token")` holds the NAME of
a secret in Secret Manager. The value is read at the moment it is needed, with
Application Default Credentials: your own gcloud login on a laptop, the service account
of the service in Cloud Run. So the same composition file runs in both places, it can
be committed to git, and the only thing a deployment has to add is the IAM role
`roles/secretmanager.secretAccessor` on the secrets it names.

Reading goes through ADK's own `SecretManagerClient` (google.adk.integrations).
"""

import os
import threading
import time

import google.auth
from pydantic import BaseModel, ConfigDict, model_validator

# A value is kept in memory for this long, then read again: a rotated token is picked
# up without a restart, and a burst of git calls does not turn into a burst of API calls.
CACHE_SECONDS = 600


class SecretError(Exception):
    """The secret could not be read. The message never contains the value."""


class Secret(BaseModel):
    """Where a secret value comes from.

    Secret("slack-bot-app-token")                  latest version, current project
    Secret("gitlab-token", project="shared-prj")   a secret of another project
    Secret("gitlab-token", version="3")            a pinned version
    Secret(env="GITLAB_READER_TOKEN")              an environment variable only (tests)
    Secret("gitlab-token", env="GITLAB_TOKEN")     the variable if it is set, else the secret

    In YAML or JSON a plain string is accepted as the secret name.
    """

    model_config = ConfigDict(frozen=True)

    name: str | None = None
    project: str | None = None
    version: str = "latest"
    env: str | None = None

    def __init__(self, name: str | None = None, **settings) -> None:
        # Lets the name be passed without a keyword, as in the examples above.
        super().__init__(name=name, **settings)

    @model_validator(mode="before")
    @classmethod
    def _from_string(cls, data):
        return {"name": data} if isinstance(data, str) else data

    @model_validator(mode="after")
    def _has_a_source(self):
        if not self.name and not self.env:
            raise ValueError("A Secret needs a secret name or the name of an environment variable")
        return self

    def describe(self) -> str:
        """For log and error messages: the reference, never the value."""
        if not self.name:
            return f"environment variable {self.env}"
        return f"secret '{self.name}'" + (f" (or environment variable {self.env})" if self.env else "")

    def resource_name(self) -> str:
        if self.name.startswith("projects/"):
            return self.name if "/versions/" in self.name else f"{self.name}/versions/{self.version}"
        project = self.project or os.environ.get("GOOGLE_CLOUD_PROJECT") or google.auth.default()[1]
        if not project:
            raise SecretError(f"Cannot tell which project {self.describe()} is in: set GOOGLE_CLOUD_PROJECT")
        return f"projects/{project}/secrets/{self.name}/versions/{self.version}"

    def value(self) -> str:
        if self.env and os.environ.get(self.env):
            return os.environ[self.env]
        if not self.name:
            raise SecretError(f"The environment variable {self.env} is not set")
        resource = self.resource_name()
        with _guard:
            cached = _cache.get(resource)
            if cached and time.monotonic() - cached[1] < CACHE_SECONDS:
                return cached[0]
        try:
            value = _client().get_secret(resource).strip()
        except Exception as exc:  # noqa: BLE001 - any failure means "no secret", say which one
            raise SecretError(
                f"Cannot read {self.describe()} ({resource}): {type(exc).__name__}: {exc}. "
                "Check that it exists and that this identity has roles/secretmanager.secretAccessor on it."
            ) from exc
        with _guard:
            _cache[resource] = (value, time.monotonic())
        return value


_cache: dict[str, tuple[str, float]] = {}
_guard = threading.Lock()
_shared_client = None


def _client():
    """One Secret Manager client per process, created on first use."""
    global _shared_client  # noqa: PLW0603
    if _shared_client is None:
        from google.adk.integrations.secret_manager import SecretManagerClient

        _shared_client = SecretManagerClient()
    return _shared_client
