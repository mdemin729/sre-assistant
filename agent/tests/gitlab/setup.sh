#!/usr/bin/env bash
# Starts the test GitLab and fills it. Idempotent: run it again at any time.
#
# What it creates:
#   group  demo (private)
#   demo/pricing-lib   private project, a small Python library
#   demo/shop-app      private project that includes pricing-lib as a git submodule
#   user   agent-reader, Reporter in the group, with a read_repository access token
#
# The generated password and tokens go to .env next to this file (git-ignored).
# They are valid for this local container only.
set -euo pipefail
cd "$(dirname "$0")"

URL=http://localhost:8939
API=${URL}/api/v4

if [[ ! -f .env ]]; then
  echo "GITLAB_ROOT_PASSWORD=$(openssl rand -hex 16)" > .env
fi
set -a; source .env; set +a

docker compose up -d

echo ">> waiting for GitLab (the first start takes several minutes)"
# The image's own health check turns "healthy" only when GitLab has finished configuring
# itself; the sign-in page alone answers earlier than that.
until [[ "$(docker inspect --format '{{.State.Health.Status}}' "$(docker compose ps -q gitlab)")" == healthy ]] \
   && [[ "$(curl -s -o /dev/null -w '%{http_code}' ${URL}/users/sign_in)" == 200 ]]; do sleep 10; done

# rails: runs a line of Ruby inside GitLab. Used once, to get the first admin token;
# everything after that goes through the REST API.
api_ok() { [[ -n "${1:-}" && "$(curl -s -o /dev/null -w '%{http_code}' -H "PRIVATE-TOKEN: $1" ${API}/user)" == 200 ]]; }

if ! api_ok "${GITLAB_ADMIN_TOKEN:-}"; then
  echo ">> creating an admin token for seeding"
  GITLAB_ADMIN_TOKEN=$(docker compose exec -T gitlab gitlab-rails runner \
    "t = User.find_by_username('root').personal_access_tokens.create!(name: 'seed-' + Time.now.to_i.to_s, scopes: ['api', 'write_repository'], expires_at: 30.days.from_now); puts t.token" | tail -n 1 | tr -d '\r')
  sed -i '/^GITLAB_ADMIN_TOKEN=/d' .env
  echo "GITLAB_ADMIN_TOKEN=${GITLAB_ADMIN_TOKEN}" >> .env
fi
export GITLAB_ADMIN_TOKEN

# call: a lookup (an absent object is not an error, it gives an empty id below).
# create: a change; any HTTP error stops the script.
call() { curl -s -H "PRIVATE-TOKEN: ${GITLAB_ADMIN_TOKEN}" "$@"; }
create() { curl -sS --fail-with-body -H "PRIVATE-TOKEN: ${GITLAB_ADMIN_TOKEN}" -X POST "$@"; }
field() { python -c "import sys,json; d=json.load(sys.stdin); d=d[0] if isinstance(d,list) and d else d; print(d.get('$1','') if isinstance(d,dict) else '')"; }

GROUP_ID=$(call "${API}/groups/demo" | field id)
if [[ -z "${GROUP_ID}" ]]; then
  GROUP_ID=$(create "${API}/groups" -d name=demo -d path=demo -d visibility=private | field id)
  echo ">> group demo created"
fi

for project in pricing-lib shop-app; do
  if [[ -z "$(call "${API}/projects/demo%2F${project}" | field id)" ]]; then
    create "${API}/projects" -d name=${project} -d namespace_id=${GROUP_ID} -d visibility=private > /dev/null
    echo ">> project demo/${project} created"
  fi
done

USER_ID=$(call "${API}/users?username=agent-reader" | field id)
if [[ -z "${USER_ID}" ]]; then
  USER_ID=$(create "${API}/users" -d username=agent-reader -d name="Agent Reader" \
    -d email=agent-reader@example.com -d password="$(openssl rand -hex 16)" -d skip_confirmation=true | field id)
  create "${API}/groups/${GROUP_ID}/members" -d user_id=${USER_ID} -d access_level=20 > /dev/null   # 20 = Reporter
  echo ">> user agent-reader created (Reporter in demo)"
  # A new user means a new GitLab (the volumes were removed): a token left in .env
  # from the previous one is worthless.
  GITLAB_READER_TOKEN=""
  sed -i '/^GITLAB_READER_TOKEN=/d' .env
fi

if [[ -z "${GITLAB_READER_TOKEN:-}" ]]; then
  # read_repository: the token can clone and fetch, nothing else (not even the API).
  GITLAB_READER_TOKEN=$(create "${API}/users/${USER_ID}/personal_access_tokens" \
    -d name=repo-assistant -d "scopes[]=read_repository" -d expires_at="$(date -d '+30 days' +%F)" | field token)
  echo "GITLAB_READER_TOKEN=${GITLAB_READER_TOKEN}" >> .env
  echo ">> read-only token for agent-reader created"
fi

# --- Repository content -----------------------------------------------------------------
# Pushed with the admin token, which git gets from the environment through a one-line
# credential helper (the same technique the agent uses for its read-only token).
push() {  # push <directory> <project>
  git -C "$1" -c credential.helper= \
    -c credential.helper='!f() { test "$1" = get && printf "username=root\npassword=%s\n" "$GITLAB_ADMIN_TOKEN"; }; f' \
    push -q "${URL}/demo/$2.git" HEAD:main
}
commit() { git -C "$1" -c user.name=seed -c user.email=seed@example.com commit -q -m "$2"; }

if [[ -z "$(call "${API}/projects/demo%2Fshop-app/repository/commits" | field id)" ]]; then
  work=$(mktemp -d)
  mkdir -p "${work}/lib/pricing" "${work}/app/shop"

  cat > "${work}/lib/pricing/discounts.py" <<'PY'
"""Discount rules shared by all shops."""

# Loyalty tier -> discount rate. Changing these numbers changes prices everywhere.
LOYALTY_DISCOUNTS = {"bronze": 0.03, "silver": 0.075, "gold": 0.175}


def loyalty_discount(tier: str) -> float:
    """Returns the discount rate for a loyalty tier; unknown tiers get nothing."""
    return LOYALTY_DISCOUNTS.get(tier, 0.0)
PY
  printf '# pricing-lib\n\nShared pricing rules. Included into shops as a git submodule.\n' > "${work}/lib/README.md"
  git -C "${work}/lib" init -q -b main && git -C "${work}/lib" add -A && commit "${work}/lib" "Pricing rules"
  push "${work}/lib" pricing-lib

  cat > "${work}/app/shop/checkout.py" <<'PY'
"""Checkout: computes what a customer pays."""

from vendor.pricing_lib.pricing.discounts import loyalty_discount

FREE_SHIPPING_FROM = 120.0
SHIPPING_FEE = 6.5


def total(cart_sum: float, tier: str) -> float:
    discounted = cart_sum * (1 - loyalty_discount(tier))
    shipping = 0.0 if discounted >= FREE_SHIPPING_FROM else SHIPPING_FEE
    return round(discounted + shipping, 2)
PY
  printf '# shop-app\n\nDemo shop. The discount rules live in the pricing-lib submodule.\n' > "${work}/app/README.md"
  printf '[submodule "vendor/pricing-lib"]\n\tpath = vendor/pricing-lib\n\turl = %s/demo/pricing-lib.git\n' "${URL}" > "${work}/app/.gitmodules"
  git -C "${work}/app" init -q -b main && git -C "${work}/app" add -A
  # Registers the submodule at the library's commit without cloning it here:
  # mode 160000 is how git records "another repository at this commit".
  git -C "${work}/app" update-index --add --cacheinfo "160000,$(git -C "${work}/lib" rev-parse HEAD),vendor/pricing-lib"
  commit "${work}/app" "Shop with pricing-lib as a submodule"
  push "${work}/app" shop-app
  rm -rf "${work}"
  echo ">> repositories pushed"
fi

echo
echo "GitLab: ${URL}  (user root, password GITLAB_ROOT_PASSWORD in agent/tests/gitlab/.env)"
echo "Run the test: bash agent/tests/gitlab/test.sh"
