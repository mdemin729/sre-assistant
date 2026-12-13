#!/usr/bin/env bash
# Stage 7. Turns on Data Access audit logs for the services the agent story touches.
# Idempotent.
#
# Admin Activity audit logs (create/update/delete of resources, memory writes) are
# always on. Data Access logs ("who read or called what") are OFF by default and are
# what answers "who called the agent" and "what did the agent read":
#
#   aiplatform.googleapis.com  agent queries, sessions, memory retrieval, model calls
#   logging.googleapis.com     log reads, including those through the Logging MCP server
#   monitoring.googleapis.com  metric reads, including the Monitoring MCP server
#   mcp.googleapis.com         "Google Cloud MCP servers" (tool calls)
#
# Cost: Data Access logs count towards the Cloud Logging ingestion volume. At demo
# volume this is a few MiB; on a busy project it can be large, enable selectively.
#
# The audit configuration is part of the project's IAM policy, so this is a
# read-modify-write of that policy; the etag in it guards against concurrent edits.

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
source "${SCRIPT_DIR}/env.sh"

SERVICES="aiplatform.googleapis.com logging.googleapis.com monitoring.googleapis.com mcp.googleapis.com"

POLICY_FILE="$(mktemp)"
trap 'rm -f "${POLICY_FILE}"' EXIT
gcloud projects get-iam-policy "${PROJECT_ID}" --format=json > "${POLICY_FILE}"

python - "${POLICY_FILE}" ${SERVICES} <<'PY'
import json, sys
path, services = sys.argv[1], sys.argv[2:]
policy = json.load(open(path))
configs = policy.setdefault("auditConfigs", [])
for service in services:
    config = next((c for c in configs if c["service"] == service), None)
    if config is None:
        config = {"service": service, "auditLogConfigs": []}
        configs.append(config)
    have = {c["logType"] for c in config["auditLogConfigs"]}
    for log_type in ("ADMIN_READ", "DATA_READ", "DATA_WRITE"):
        if log_type not in have:
            config["auditLogConfigs"].append({"logType": log_type})
json.dump(policy, open(path, "w"))
PY

# On Windows gcloud is a native program and needs a Windows-style path.
if command -v cygpath >/dev/null; then POLICY_ARG="$(cygpath -w "${POLICY_FILE}")"; else POLICY_ARG="${POLICY_FILE}"; fi
gcloud projects set-iam-policy "${PROJECT_ID}" "${POLICY_ARG}" --format=json \
  | python -c 'import json,sys; [print(">>", c["service"], [l["logType"] for l in c["auditLogConfigs"]]) for c in json.load(sys.stdin).get("auditConfigs", [])]'
