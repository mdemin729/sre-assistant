#!/usr/bin/env bash
# Switches fault injection of the local patient service (the oss/ stack).
#   scripts/fault.sh errors | latency | off      (no argument: show the current mode)
set -euo pipefail
URL="${PATIENT_URL:-http://localhost:8081}"
if [[ $# -eq 0 ]]; then curl -sS "${URL}/fault"; echo; exit 0; fi
curl -sS -X POST -d '' "${URL}/fault?mode=$1"; echo
