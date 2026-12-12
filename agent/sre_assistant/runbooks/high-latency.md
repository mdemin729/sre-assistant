# High request latency on a Cloud Run service

**Applies to:** `patient` (Cloud Run). **Severity:** ticket if p95 > 1 s for 10 minutes; page if p95 > 3 s.

## Symptoms

- p95/p99 latency grows while the error rate may stay normal.
- Clients (Cloud Scheduler jobs, the web chat) time out.
- Log entries show large `latency_ms` values.

## Diagnose

1. **Confirm in metrics.** Metric `run.googleapis.com/request_latencies` (distribution),
   filtered by `service_name="patient"`; look at the 50th, 95th and 99th percentiles.
   A rising p50 means everything is slow; only p99 rising means a slow minority.
2. **Find the slow requests in logs.**
   ```
   resource.type="cloud_run_revision"
   resource.labels.service_name="patient"
   jsonPayload.latency_ms>1000
   ```
   Which `path` values are slow? Note that `/slow` is slow by design (about 1–2 s) and
   should be excluded when judging the service.
3. **Cold starts or saturation?** Metric `run.googleapis.com/container/instance_count`
   and `.../container/startup_latencies`. Latency spikes that coincide with instances
   starting from zero are cold starts. Check `.../container/cpu/utilizations` and
   `.../container/max_request_concurrencies` for saturation.
4. **Correlate with changes.** A new revision, or a log entry `fault mode changed` with
   `mode=latency`.

## Common causes

| Cause | How to recognise it |
|---|---|
| Fault injection left on | Log line `fault mode changed` with `mode=latency`; slow entries carry `fault_mode=latency` |
| Cold starts (scale to zero) | Slow first request after idle; startup latency metric spikes |
| CPU saturation | CPU utilisation near 100%, concurrency at the limit |
| Slow dependency | Latency concentrated in handlers that call another service |

## Mitigate (performed by a human)

- Fault injection: `scripts/fault.sh off`.
- Cold starts: set a minimum of one instance (has a standing cost).
- Saturation: raise CPU or max instances, or lower concurrency.
- Bad revision: roll back, see the runbook *Roll back a Cloud Run revision*.
