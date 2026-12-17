#!/usr/bin/env bash
# Integration test: the repository assistant reads private repositories of the local
# GitLab with a read-only token. Needs setup.sh to have run.
#   bash agent/tests/gitlab/test.sh           the store and the tools (no model calls)
#   bash agent/tests/gitlab/test.sh --ask     also asks the agent a question (uses Gemini)
set -euo pipefail
cd "$(dirname "$0")"
set -a; source .env; set +a

export REPO_ASSISTANT_ALLOW_HTTP=1                 # the test GitLab has no TLS
export REPO_ASSISTANT_CONFIG="$(pwd -W 2>/dev/null || pwd)/repos.json"
cache=$(mktemp -d)                                 # a fresh cache: every run really clones
export REPO_ASSISTANT_CACHE="$(cd "${cache}" && (pwd -W 2>/dev/null || pwd))"
trap 'rm -rf "${cache}"' EXIT
unset GITLAB_ADMIN_TOKEN GITLAB_ROOT_PASSWORD      # the agent gets the read-only token only

cd ../..
PYTHONPATH=. PYTHONIOENCODING=utf-8 uv run python tests/gitlab/test_private.py "$@"
