# Accounts and OAuth apps for stage 2 (Slack, Jira, Google Docs)

These steps create accounts and app registrations, so only the owner can do them.
Client secrets never go into the repository or into chat: they are typed into Langflow
(**Settings > Connections > Manage providers**), which stores them encrypted in its
database.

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
   `http://localhost:7861/api/v1/connections/oauth/jira/callback`
   (add the Cloud Run one after stage 4).
6. *Settings*: the Client ID and Secret are here.

In Langflow the registration needs: provider `jira`, the client id and secret, the
redirect URL from step 5, the four scopes (`offline_access`, `read:jira-user`,
`read:jira-work`, `write:jira-work`) and tenant = the Cloud ID.

Nodes: *Search Issues*, *Read Issue*, *Create Issue*, *Update Issue*, *Transition
Issue*. If Jira turns out to be unusable, GitHub Issues is the replacement (built-in
GitHub bundle, through a GitHub App).

## Google Docs

No OAuth client is planned. Langflow's built-in Drive nodes ask for the `drive.file`
scope, which only reaches files created by the app or picked through it, not existing
documents. Instead stage 2 adds an own node that reads a document as the service
account of the workbench:

1. The service account of the workbench exists (stage 4):
   `lowcode-langflow@sre-agent-517521.iam.gserviceaccount.com`.
2. The owner shares the demo documents, or a folder, with the service account's e-mail
   address as *Viewer*.

Locally the node will impersonate that service account from the owner's ADC, so there
is still no key file. This approach is not tested yet.
