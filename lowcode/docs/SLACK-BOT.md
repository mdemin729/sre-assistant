# Slack bot: the agent answers inside Slack

Flow `slack-bot`: a message to the Slack app (a direct message or a mention) starts the
flow; the agent answers in the same thread. Status: the flow and the listener are in
place, not yet exercised with a real message.

## How it works

```
Slack ◄── outbound socket (Socket Mode) ── langflow listeners ── records the event ──► database
                                                                                          │
Slack ◄── chat.postMessage (bot token) ◄── Agent ◄── flow run ◄── dispatcher in the API ◄─┘
```

- Slack cannot call the workbench: it is behind Identity-Aware Proxy. With **Socket
  Mode** the workbench opens the connection to Slack instead, so nothing is exposed.
- The socket is held by a separate process, `langflow listeners`. With
  `LANGFLOW_LISTENERS_MODE=subprocess` the API starts it as a child process.
- The trigger node *Slack: On Message* takes one connection; a connection made from an
  app-level token (`xapp-`) means Socket Mode.
- The agent replies with the tool *Slack: Post Message (as app)*, which uses a second
  connection made from the bot token (`xoxb-`). The reply is not the flow's output.
- Each Slack thread is its own session, so the agent remembers the thread.

## What the owner does in Slack

At <https://api.slack.com/apps>, in the app created for stage 2:

1. **Socket Mode**: enable.
2. **Basic Information > App-Level Tokens**: generate a token with the scope
   `connections:write`. It starts with `xapp-`.
3. **OAuth & Permissions > Bot Token Scopes**: add `app_mentions:read`,
   `channels:history`, `groups:history`, `im:history`, `mpim:history`, `groups:read`,
   `users:read`, `reactions:read` (it already has `chat:write`, `reactions:write`,
   `channels:read`).
4. **Event Subscriptions**: enable, and under *Subscribe to bot events* add
   `app_mention`, `message.im`, `message.channels`, `message.groups`, `message.mpim`.
5. **App Home**: switch on *Messages Tab* and *Allow users to send Slash commands and
   messages from the messages tab*. Without it Slack shows "Sending messages to this
   app has been turned off".
6. **Install App**: reinstall to the workspace (the scopes changed). Copy the *Bot User
   OAuth Token*; it starts with `xoxb-`.

Steps 1-4 and 6 follow Langflow's Slack documentation and its Socket Mode app manifest;
step 5 is a general Slack requirement that Langflow's documentation does not mention.

## What the owner does in Langflow

1. *Settings > Connections > Add connection > Slack*, *How to connect*: **Paste a
   token**. Handle `socket`, paste the `xapp-` token, switch on **Allow background runs**.
2. The same again with handle `bot` and the `xoxb-` token, also with **Allow background
   runs**. (A triggered run has no person at the screen; every connection it uses must
   allow that.)
3. Import `flows/slack-bot.flow.json` if it is not there, open the flow, and switch on
   **Enabled** on the *Slack: On Message* node. Saving alone leaves the trigger "Pending".
4. *Settings > Triggers* shows the state (it should become *Active*) and the events
   received.

Then write to the app in Slack, or mention it in a channel it was invited to.

## Where it runs

- **Locally** (`docker compose up -d`): the listener is on. Free, and enough to try the
  bot while the computer is running.
- **Cloud Run**: `ALWAYS_ON=1 bash scripts/32-deploy.sh`. The socket needs CPU between
  requests, which request-based billing does not give, so this mode uses instance-based
  billing with one instance that never stops: about 110-115 USD per month for 2 vCPU and
  4 GiB at us-central1 list prices. Without `ALWAYS_ON` the service scales to zero and
  the listener is off.

Do not run both against the same Slack app at once: each would receive every event and
answer it.

## Limits

- The trigger hears every conversation the app can see; narrow it with *Channel IDs* or
  *Only when the app is mentioned* on the trigger node. With *Only when the app is
  mentioned* switched on, direct messages no longer start the flow: Slack sends a mention
  event only for channels, and the trigger then ignores plain `message` events without
  logging anything.
- A trigger node is recognised by its namespaced type
  (`ext:slack:SlackOnMessageTriggerComponent@official`). A flow file that carries the short
  type shows "Save the flow to create this trigger" forever; `build-flows.py` writes the
  namespaced one.
- The connections are personal: the trigger must use a connection of the flow's owner.
- Slack allows at most 10 sockets per app.
