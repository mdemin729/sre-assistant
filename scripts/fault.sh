#!/usr/bin/env bash
# Switches fault injection in the patient service, or shows the current mode.
#
#   scripts/fault.sh errors    ~80% of /ok and /slow requests return 500
#   scripts/fault.sh latency   every /ok and /slow request takes 2-4 s longer
#   scripts/fault.sh off       back to normal
#   scripts/fault.sh           show the current mode
#
# The patient is private: the call is authenticated with your own identity token
# (you need roles/run.invoker on the service; a project owner has it).

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
QUIET=1 source "${SCRIPT_DIR}/env.sh"

MODE="${1:-}"
URL="$(gcloud run services describe patient --project="${PROJECT_ID}" --region="${REGION}" --format='value(status.url)')"
TOKEN="$(gcloud auth print-identity-token)"

if [[ -z "${MODE}" ]]; then
  curl -sS -H "Authorization: Bearer ${TOKEN}" "${URL}/fault"
else
  case "${MODE}" in
    errors|latency|off) ;;
    *) echo "usage: fault.sh [errors|latency|off]" >&2; exit 2 ;;
  esac
  # -d '' makes curl send Content-Length: 0, which the Google front end requires for POST.
  curl -sS -X POST -d '' -H "Authorization: Bearer ${TOKEN}" "${URL}/fault?mode=${MODE}"
fi
echo
