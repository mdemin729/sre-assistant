# Accounts and OAuth apps for stage 2 (Slack, Jira, Google Docs)

These steps create accounts and app registrations, so only the owner can do them.
Client secrets never go into the repository or into chat. The owner types them into
`scripts/34-oauth-registrations.sh`, which stores them in Secret Manager
(`lowcode-oauth-registrations`); the Cloud Run service reads them at start as
`LANGFLOW_CONNECTION_OAUTH_REGISTRATIONS`. (Langflow's own screen for this,
*Settings > Connections > Manage providers*, is only shown to a Langflow superuser, and
a person who signs in through IAP is not one.)

## The whole procedure

1. Create the Slack app and the Jira OAuth app as described below. Both need the
   callback URL of the cloud service.
2. `bash scripts/34-oauth-registrations.sh` in an interactive terminal: paste the client
   id and secret of each app.
3. `bash scripts/32-deploy.sh`: the service picks the registrations up at start.
4. In Langflow: *Settings > Connections > Add connection*, choose the provider, give the
   connection a handle, *Continue*, and approve the consent screen of Slack or Atlassian.
5. In a flow: drag a Slack or Jira node from the palette, pick the connection in the
   node, switch on *Tool Mode* and wire it to an Agent.

The scopes and callback paths below are the ones Langflow 1.14 checks; they were read
from its source (`capabilities.v1.json` of each bundle and
`services/connection/oauth/config.py`). The provider-side click paths are from the
providers' documentation and may have moved.

Langflow accepts a callback only at
`<langflow address>/api/v1/connections/oauth/<provider>/callback`, over HTTPS, or over
plain HTTP on localhost.

## Slack (Free plan is enough)

The Free plan allows 10 app installations and keeps 90 days of history. An app that is
installed only in its own workspace is not subject to the strict rate limits introduced
in 2025 for unlisted distributed apps.

1. Create a workspace: <https://slack.com/get-started> -> *Create a new workspace*.
   Create a channel, e.g. `#demo`, and post a few messages for the demo.
2. Create the app: <https://api.slack.com/apps> -> *Create New App* -> *From a
   manifest* -> pick the workspace -> paste:

   ```yaml
   display_information:
     name: Langflow Workbench
   features:
     bot_user:
       display_name: langflow
   oauth_config:
     scopes:
       user:
         - search:read
         - channels:history
         - groups:history
         - im:history
         - mpim:history
         - chat:write
         - canvases:write
       bot:
         - chat:write
         - reactions:write
         - channels:read
   settings:
     org_deploy_enabled: false
     socket_mode_enabled: false
   ```

3. *Basic Information* -> *App Credentials*: this is where the Client ID and Client
   Secret are. Leave them there for now.
4. The redirect URL is added later. Slack is expected to refuse a plain-HTTP redirect
   URL, so the Slack connection is made after stage 4, when Langflow has an HTTPS
   address on Cloud Run. Then: *OAuth & Permissions* -> *Redirect URLs* ->
   `https://lowcode-imhjuenyhq-uc.a.run.app/api/v1/connections/oauth/slack/callback`.

What the nodes do: *Search*, *Read Thread*, *Send Message*, *Create Canvas* act as the
signed-in user; *Post Message*, *Add Reaction*, *List Channel Members* act as the bot
(invite it to the channel with `/invite @langflow`).

If Slack turns out to be unusable: Slack's Developer Program gives free sandboxes
(<https://api.slack.com/developer-program>); outside Slack, Langflow 1.14 also ships
Discord and Telegram bundles.

## Jira (Free plan is enough)

Jira Cloud Free: up to 10 users, 2 GB, REST API included. Atlassian may deactivate an
inactive free site.

1. Create a site: <https://www.atlassian.com/software/jira/free>. Note the address
   `https://<site>.atlassian.net`. Create a project (key e.g. `DEMO`) and a few issues.
2. Find the Cloud ID: open `https://<site>.atlassian.net/_edge/tenant_info` in the
   browser; the value of `cloudId`. It is an identifier, not a secret: it goes into
   `lowcode/.env` as `LANGFLOW_JIRA_CLOUD_ID` (Langflow binds the Jira connection to
   exactly one site).
3. Create the OAuth app: <https://developer.atlassian.com/console/myapps/> -> *Create*
   -> *OAuth 2.0 integration*.
4. *Permissions* -> *Jira API* -> *Add*, then *Configure* and enable exactly these
   classic scopes: `read:jira-work`, `write:jira-work`, `read:jira-user`.
   (Langflow also requests `offline_access`; it is not configured in the console.)
5. *Authorization* -> *OAuth 2.0 (3LO)* -> *Add* -> callback URL
   `https://lowcode-imhjuenyhq-uc.a.run.app/api/v1/connections/oauth/jira/callback`
6. *Settings*: the Client ID and Secret are here.

Nodes: *Search Issues*, *Read Issue*, *Create Issue*, *Update Issue*, *Transition
Issue*. If Jira turns out to be unusable, GitHub Issues is the replacement (built-in
GitHub bundle, through a GitHub App).

## Google Docs

No OAuth client is needed. Langflow's built-in Drive nodes ask for the `drive.file`
scope, which only reaches files created by the app or picked through it, not existing
documents. The workbench has its own nodes, *Google Docs: List Shared Documents* and
*Google Docs: Read Document*, which read as the service account of the workbench:

Share each demo document (or a folder) with
`lowcode-langflow@sre-agent-517521.iam.gserviceaccount.com` as *Viewer*, with the normal
Share dialog. That is the whole setup; the owners of the documents decide what the
agents may read.

These nodes work on Cloud Run only: the gcloud credentials of a developer machine do
not carry the Drive scope.
