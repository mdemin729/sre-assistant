# IAM of the Langflow workbench

Everything is granted by `scripts/30-cloud-infra.sh` and `scripts/33-enable-iap.sh`.
There are no service account keys; the runtime identity is attached to the Cloud Run
service.

## Runtime service account `lowcode-langflow@<project>.iam.gserviceaccount.com`

One identity for the three containers of the service (Langflow, LiteLLM, collector).

| Role | Level | Why |
|---|---|---|
| `roles/aiplatform.user` | project | LiteLLM calls Gemini on Vertex AI; the memory nodes call Memory Bank |
| `roles/bigquery.jobUser` | project | The BigQuery nodes run query jobs billed to this project. Public datasets need no data role; a private dataset needs `roles/bigquery.dataViewer` on that dataset |
| `roles/cloudsql.client` | project | Connect to the Langflow database through the Cloud Run socket |
| `roles/telemetry.writer` | project | The collector writes traces, metrics and logs to the Telemetry API |
| `roles/monitoring.metricWriter` | project | OTLP metrics are stored in Cloud Monitoring |
| `roles/logging.logWriter` | project | Container logs |
| `roles/serviceusage.serviceUsageConsumer` | project | The nodes name this project as quota project in API calls |
| `roles/secretmanager.secretAccessor` | each `lowcode-*` secret | Read its own five secrets, nothing else |

Broader than strictly needed: `aiplatform.user` covers all of Vertex AI, not just one
model and one Memory Bank instance. Acceptable for a demo project; a production setup
would use a custom role.

## Identity-Aware Proxy

| Principal | Role | Level | Why |
|---|---|---|---|
| `service-<project number>@gcp-sa-iap.iam.gserviceaccount.com` | `roles/run.invoker` | the Cloud Run service | IAP forwards authenticated requests as its service agent |
| each allowed person or group | `roles/iap.httpsResourceAccessor` | the IAP resource of the service | Who may open the workbench |

The service has no `allUsers` invoker: without IAP it is reachable only by principals
with `run.invoker`.

## Data sources

| Source | How access is given |
|---|---|
| Google Docs | Share the document or folder with the runtime service account as Viewer |
| Slack, Jira | OAuth consent of the signed-in person, through Langflow Connections |
| GitHub | Public repositories need nothing |
