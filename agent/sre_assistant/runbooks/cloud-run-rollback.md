# Roll back a Cloud Run revision

**Applies to:** any Cloud Run service, including `patient`. Use when a new revision
causes errors or latency and the previous revision was healthy.

A rollback only moves traffic; it does not delete the bad revision and it is itself
reversible. **All commands below are run by a human, never by the assistant.**

## Before rolling back

1. Confirm the problem started with the new revision: in logs, compare
   `resource.labels.revision_name` for failing and healthy requests.
2. Identify the last healthy revision.

## Steps

1. List revisions, newest first, with their traffic share:
   ```
   gcloud run revisions list --service=patient --region=us-central1
   ```
2. Send all traffic to the last healthy revision:
   ```
   gcloud run services update-traffic patient --region=us-central1 \
       --to-revisions=patient-00007-abc=100
   ```
3. Verify: the 5xx share and latency return to baseline within a couple of minutes, and
   new log entries carry the old `revision_name`.

## Gradual alternative

Split traffic to confirm the diagnosis before a full rollback:
```
gcloud run services update-traffic patient --region=us-central1 \
    --to-revisions=patient-00007-abc=50,patient-00008-xyz=50
```

## After the rollback

- The service is now pinned to a revision: new deploys will not receive traffic until
  you run `gcloud run services update-traffic patient --to-latest`.
- Open a ticket for the bad revision and record the incident.
