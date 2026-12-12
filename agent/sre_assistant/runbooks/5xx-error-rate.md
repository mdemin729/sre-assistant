# High 5xx error rate on a Cloud Run service

**Applies to:** `patient` (Cloud Run). **Severity:** page if > 5% of requests fail for 5 minutes.

## Symptoms

- The share of HTTP 5xx responses rises above the normal baseline (close to 0%).
- Log entries with `severity=ERROR` and `httpRequest.status >= 500`.
- Cloud Scheduler jobs that call the service report failures.

## Diagnose

1. **Confirm the spike in metrics.** Metric `run.googleapis.com/request_count`, grouped
   by `response_code_class`, filtered by `service_name="patient"`. Compare `5xx` with
   the total over the last 15–30 minutes and note when it started.
2. **Read the errors in logs.**
   ```
   resource.type="cloud_run_revision"
   resource.labels.service_name="patient"
   severity>=ERROR
   ```
   Look at the `message` and `fault_mode` fields of the JSON payload. Are all errors the
   same, or are there several kinds?
3. **Which endpoints are failing?** Group by `httpRequest.requestUrl` (or the `path`
   field). One endpoint failing points to a code path; all endpoints failing points to
   the instance or a dependency.
4. **Correlate with changes.** Was a new revision deployed just before the spike
   (`resource.labels.revision_name` changes)? Was fault injection turned on (a log entry
   `fault mode changed`)?

## Common causes

| Cause | How to recognise it |
|---|---|
| Fault injection left on | Log line `fault mode changed` with `mode=errors`; errors carry `fault_mode=errors` |
| Bad revision | Errors start exactly at a revision change |
| Dependency failure | Error messages mention timeouts or connection errors to another service |
| Resource exhaustion | `Memory limit exceeded` or container restarts in logs |

## Mitigate (performed by a human)

- Fault injection: `scripts/fault.sh off`.
- Bad revision: roll back, see the runbook *Roll back a Cloud Run revision*.
- Dependency: check the dependency's status; consider failing fast.

## After the incident

Record symptoms, root cause and what fixed it, so similar incidents are recognised faster.
