# Cloud Scheduler jobs failing or not producing traffic

**Applies to:** the load-generator jobs that call `patient` once a minute.

## Symptoms

- Request count on `patient` drops to zero although nothing was deployed.
- Cloud Scheduler shows the last run of a job as failed.
- Log entries with `resource.type="cloud_scheduler_job"` and `severity=ERROR`.

## Diagnose

1. **Is traffic arriving at all?** Metric `run.googleapis.com/request_count` for
   `service_name="patient"`. Zero traffic means the jobs are not running or are rejected
   before reaching the container.
2. **Read the job logs.**
   ```
   resource.type="cloud_scheduler_job"
   severity>=ERROR
   ```
   The `status` field tells the reason: `PERMISSION_DENIED` / `UNAUTHENTICATED` (the
   job's service account lacks `roles/run.invoker` on the service),
   `DEADLINE_EXCEEDED` (the service is too slow), `UNAVAILABLE` / `INTERNAL` (the
   service returned 5xx).
3. **Is the job paused?** A paused job produces no logs at all.

## Common causes

| Cause | How to recognise it |
|---|---|
| Service returns 5xx | Job status `INTERNAL`; see the runbook *High 5xx error rate* |
| Service is slow | Job status `DEADLINE_EXCEEDED`; see the runbook *High request latency* |
| Missing invoker role | `PERMISSION_DENIED` and HTTP 403 in the service's request logs |
| Job paused | No job logs; state `PAUSED` in the console |

## Mitigate (performed by a human)

- Fix the underlying service problem first; the jobs recover on their own.
- Missing role: grant `roles/run.invoker` on the service to the job's service account.
- Paused job: resume it in the console or with `gcloud scheduler jobs resume`.
