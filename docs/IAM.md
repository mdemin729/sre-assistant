# Granted IAM roles

Every role granted by this project's scripts is recorded here: to whom, what, why, and
by which script.

| Principal | Role | Scope | Why | Script |
|---|---|---|---|---|
| `run-builder@…` (service account) | `roles/run.builder` | project | Identity for Cloud Build when deploying Cloud Run from source: read uploaded sources, write build logs, push the image. Used instead of granting roles to the default Compute Engine account. | `05-setup-build-sa.sh` |
| `patient-run@…` (service account) | _none_ | — | Runtime identity of the `patient` service. It only writes to stdout, so it needs no roles. | `10-deploy-patient.sh` |
| `patient-invoker@…` (service account) | `roles/run.invoker` | the `patient` Cloud Run service only | Lets Cloud Scheduler jobs call the private `patient` service with an OIDC token. | `11-setup-load.sh` |

## What the human running the scripts needs

Per the quickstart: `roles/aiplatform.user` and `roles/storage.admin` on the project,
plus `roles/serviceusage.serviceUsageAdmin` to enable APIs. A project owner already has
all of these.

## Identities that exist without us granting anything

| Principal | Role | Where it comes from |
|---|---|---|
| `service-551808408166@gcp-sa-aiplatform-re.iam.gserviceaccount.com` | `roles/aiplatform.reasoningEngineServiceAgent` | Default identity of every agent in Agent Runtime (stage 2). Created and granted by Google. Shared by all agents in the project; to be replaced by a dedicated identity in stage 4. |
