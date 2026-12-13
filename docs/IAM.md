# Granted IAM roles

Every role granted by this project's scripts is recorded here: to whom, what, why, and
by which script.

| Principal | Role | Scope | Why | Script |
|---|---|---|---|---|
| _nothing granted by scripts yet_ | | | | |

## What the human running the scripts needs

Per the quickstart: `roles/aiplatform.user` and `roles/storage.admin` on the project,
plus `roles/serviceusage.serviceUsageAdmin` to enable APIs. A project owner already has
all of these.

## Identities that exist without us granting anything

| Principal | Role | Where it comes from |
|---|---|---|
| `service-551808408166@gcp-sa-aiplatform-re.iam.gserviceaccount.com` | `roles/aiplatform.reasoningEngineServiceAgent` | Default identity of every agent in Agent Runtime (stage 2). Created and granted by Google. Shared by all agents in the project; to be replaced by a dedicated identity in stage 4. |
