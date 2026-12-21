#!/bin/bash
# Startup script of the workspace VM: runs as root at every boot (Compute Engine does
# that with the `startup-script` metadata value). It makes the machine what the bundle
# in the bucket says, and is safe to run again:
#
#   1. base packages, the users `agent` and `runner`, OpenCode in the pinned version;
#   2. the bundle (blueprint.yaml, home/, runner/, vm/) from the bucket into /opt/workspace;
#   3. runner/blueprint.py apply: tools, repositories, skills, knowledge;
#   4. the runner as a systemd service of the user `runner`, which may start the agent
#      as the user `agent` through one helper and sudo, and do nothing else as anyone.
#
# If a step fails the script stops, and the runner of the previous boot keeps serving
# with what it had. Output goes to the serial console:
#   gcloud compute instances get-serial-port-output workspace --zone us-central1-a
set -euo pipefail

md() { curl -sf -H 'Metadata-Flavor: Google' "http://metadata.google.internal/computeMetadata/v1/$1"; }

PROJECT="$(md project/project-id)"
BUCKET="$(md instance/attributes/bundle-bucket)"
CALLERS="$(md instance/attributes/runner-callers)"
AUDIENCE="$(md instance/attributes/runner-audience)"
OPENCODE_VERSION="$(md instance/attributes/opencode-version)"

echo "workspace: base packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q --no-install-recommends git ca-certificates curl python3 python3-yaml nodejs npm sudo procps

id agent >/dev/null 2>&1 || useradd --create-home --shell /bin/bash agent
id runner >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin runner

# OpenCode is pinned: its command line and configuration format are what runner.py and
# blueprint.py were written against (1.x; the documentation already describes 2.x).
if [[ "$(opencode --version 2>/dev/null || true)" != "${OPENCODE_VERSION}" ]]; then
  echo "workspace: installing opencode-ai@${OPENCODE_VERSION}"
  npm install -g --no-fund --no-audit "opencode-ai@${OPENCODE_VERSION}"
fi

echo "workspace: bundle from gs://${BUCKET}/bundle.tgz"
# The machine's own identity, from the metadata server: no key, nothing on disk.
TOKEN="$(md instance/service-accounts/default/token | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')"
curl -sf -H "Authorization: Bearer ${TOKEN}" -o /tmp/bundle.tgz \
  "https://storage.googleapis.com/storage/v1/b/${BUCKET}/o/bundle.tgz?alt=media"
unset TOKEN
rm -rf /opt/workspace.new && mkdir -p /opt/workspace.new
tar -xzf /tmp/bundle.tgz -C /opt/workspace.new
rm -rf /opt/workspace && mv /opt/workspace.new /opt/workspace

echo "workspace: applying the blueprint"
python3 /opt/workspace/runner/blueprint.py apply /opt/workspace/blueprint.yaml

# The helper and the rule that lets the runner use it: the only way from one user to
# the other. Written whole each boot, and checked before it replaces the old rule (a
# broken file in sudoers.d would break sudo for everyone).
install -o root -g root -m 0755 /opt/workspace/vm/workspace-agent /usr/local/bin/workspace-agent
echo 'runner ALL=(agent) NOPASSWD: /usr/local/bin/workspace-agent' > /etc/sudoers.d/workspace-runner.new
chmod 0440 /etc/sudoers.d/workspace-runner.new
visudo -c -q -f /etc/sudoers.d/workspace-runner.new
mv /etc/sudoers.d/workspace-runner.new /etc/sudoers.d/workspace-runner

# What the agent's processes see (read by the helper).
cat > /etc/workspace-agent.env <<ENV
HOME=/home/agent
USER=agent
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
GOOGLE_CLOUD_PROJECT=${PROJECT}
GOOGLE_CLOUD_LOCATION=global
ENV

cat > /etc/workspace-runner.env <<ENV
RUNNER_PORT=8080
RUNNER_CALLERS=${CALLERS}
RUNNER_AUDIENCE=${AUDIENCE}
RUNNER_STATE=/var/lib/workspace-runner
ENV

cat > /etc/systemd/system/workspace-runner.service <<'UNIT'
[Unit]
Description=Workspace runner: hands requests to the agent
After=network-online.target
Wants=network-online.target

[Service]
User=runner
EnvironmentFile=/etc/workspace-runner.env
WorkingDirectory=/var/lib/workspace-runner
ExecStart=/usr/bin/python3 -u /opt/workspace/runner/runner.py
Restart=always
RestartSec=5
# Also to the serial console, which Compute Engine copies to Cloud Logging.
StandardOutput=journal+console
StandardError=journal+console

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable workspace-runner >/dev/null 2>&1
systemctl restart workspace-runner

# One question to the agent, as the runner would ask it: proves that OpenCode starts,
# that the machine's identity reaches the model, and that the model named in the
# blueprint exists. A fraction of a cent per boot; a failure is reported, not fatal.
if SELF_TEST="$(echo 'Reply with the single word: pong' \
    | timeout 120 runuser -u runner -- sudo -n -u agent /usr/local/bin/workspace-agent run 2>&1)" \
    && grep -q '"reason":"stop"' <<<"${SELF_TEST}"; then
  echo "workspace: agent self-test passed"
else
  echo "workspace: AGENT SELF-TEST FAILED: ${SELF_TEST: -600}"
fi
echo "workspace: ready"
