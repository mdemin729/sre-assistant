#!/usr/bin/env bash
# Shared variables for all scripts. Usage:  source "$(dirname "$0")/env.sh"
# There are no secrets here and there must never be.

set -euo pipefail

# On Windows a bare `bash` typed in PowerShell is usually WSL: a separate Linux machine
# with its own, empty gcloud configuration. Fail with a clear message instead of a
# confusing "no project set".
if grep -qi microsoft /proc/version 2>/dev/null; then
  echo "This is WSL bash, which does not share gcloud settings with Windows." >&2
  echo "From PowerShell run:  scripts\\sh <script.sh> [args]   (it uses Git Bash)" >&2
  exit 1
fi

# The project comes from the active gcloud configuration so it is not hard-coded in git.
# Override with the PROJECT_ID environment variable.
PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null)}"
if [[ -z "${PROJECT_ID}" || "${PROJECT_ID}" == "(unset)" ]]; then
  echo "No project set: run 'gcloud config set project <ID>' or export PROJECT_ID" >&2
  exit 1
fi

# us-central1 supports Agent Runtime, Sessions and Memory Bank (see the locations page).
REGION="${REGION:-us-central1}"

PROJECT_NUMBER="$(gcloud projects describe "${PROJECT_ID}" --format='value(projectNumber)')"

export PROJECT_ID REGION PROJECT_NUMBER
# QUIET=1 suppresses the banner (used by helper scripts whose output is captured).
[[ -n "${QUIET:-}" ]] || echo ">> project=${PROJECT_ID} (${PROJECT_NUMBER}), region=${REGION}" >&2
