#!/usr/bin/env bash
# Integration test: the git components (agent/adk_components) read private repositories
# of the local GitLab with a read-only token. Needs setup.sh to have run.
#   bash agent/tests/gitlab/test.sh           the store and the tools (no model calls)
#   bash agent/tests/gitlab/test.sh --ask     also asks the agent a question (uses Gemini)
#   bash agent/tests/gitlab/test.sh --secret-manager
#       the token is read from Secret Manager instead of an environment variable: the
#       test stores it as a temporary secret in the current gcloud project and deletes
#       the secret at the end. (The token only opens the GitLab container on localhost.)
set -euo pipefail
cd "$(dirname "$0")"
set -a; source .env; set +a

cache=$(mktemp -d)                                 # a fresh cache: every run really clones
export TEST_CACHE="$(cd "${cache}" && (pwd -W 2>/dev/null || pwd))"
cleanup() { rm -rf "${cache}"; }
trap cleanup EXIT
export ADK_CONNECTIONS="$(pwd -W 2>/dev/null || pwd)/connections.yaml"   # repos.json names "gitlab/local"
unset GITLAB_ADMIN_TOKEN GITLAB_ROOT_PASSWORD      # the agent gets the read-only token only

if [[ " $* " == *" --secret-manager "* ]]; then
  export TEST_TOKEN_SECRET="adk-components-test-gitlab-token"
  export GOOGLE_CLOUD_PROJECT="$(gcloud config get-value project 2>/dev/null)"
  cleanup() { rm -rf "${cache}"; gcloud secrets delete "${TEST_TOKEN_SECRET}" --quiet >/dev/null 2>&1 || true; }
  gcloud secrets create "${TEST_TOKEN_SECRET}" --replication-policy=automatic >/dev/null 2>&1 || true
  printf '%s' "${GITLAB_READER_TOKEN}" | gcloud secrets versions add "${TEST_TOKEN_SECRET}" --data-file=- >/dev/null
  echo "token stored as temporary secret ${TEST_TOKEN_SECRET} in ${GOOGLE_CLOUD_PROJECT}"
fi

cd ../..
PYTHONPATH=. PYTHONIOENCODING=utf-8 uv run python tests/gitlab/test_private.py "$@"
