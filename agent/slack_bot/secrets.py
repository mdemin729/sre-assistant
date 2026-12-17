"""Where the Slack tokens come from.

Never from a file. In Cloud Run they arrive as environment variables that the platform
fills from Secret Manager. Locally the variables are not set, and the bot reads the same
secrets from Secret Manager itself, with your own gcloud login (Application Default
Credentials). Either way the only place a token is stored is Secret Manager.
"""

import base64
import os

import google.auth
from google.auth.transport.requests import AuthorizedSession

# environment variable -> secret name
SECRETS = {"SLACK_APP_TOKEN": "slack-bot-app-token", "SLACK_BOT_TOKEN": "slack-bot-bot-token"}


def load(variable: str) -> str:
    if os.environ.get(variable):
        return os.environ[variable]
    credentials, default_project = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    project = os.environ.get("GOOGLE_CLOUD_PROJECT", default_project)
    url = f"https://secretmanager.googleapis.com/v1/projects/{project}/secrets/{SECRETS[variable]}/versions/latest:access"
    response = AuthorizedSession(credentials).get(url, timeout=30)
    if response.status_code != 200:
        raise RuntimeError(
            f"Cannot read secret {SECRETS[variable]} in project {project} (HTTP {response.status_code}). "
            "Create it with scripts/50-slack-bot-secrets.sh."
        )
    return base64.b64decode(response.json()["payload"]["data"]).decode().strip()
