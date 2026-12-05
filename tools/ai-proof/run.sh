# The whole way, throwaway: run container -> devgate -> web -> broker -> a real SSH server. Everything is removed again.
set -euo pipefail
R=/opt/agent-hub/workspaces/agent-hub; D=~/hub-test-aiproof; P=~/aiproof
[ -d $D ] || git -C $R worktree add -q --detach $D main
git -C $D checkout -q --detach ai-console
W=$(mktemp -d -p "$HOME"); DATA=$(mktemp -d -p "$HOME"); chmod 755 $W; chmod 777 $DATA
cleanup() {
  docker rm -f aip-sshd aip-broker aip-web aip-devgate >/dev/null 2>&1 || true
  docker network rm aip-job aip-dg aip-dev >/dev/null 2>&1 || true
  docker rmi aip-web aip-broker aip-runner aip-base >/dev/null 2>&1 || true
  docker run --rm -v "$DATA:/d" alpine sh -c 'rm -rf /d/* /d/.[!.]*' >/dev/null 2>&1 || true
  rm -rf "$W" "$DATA" 2>/dev/null || true
}
trap cleanup EXIT
echo "== images"
docker build -q -t aip-web $D/web >/dev/null
docker build -q -t aip-broker -f $D/broker/Dockerfile $D >/dev/null
docker build -q -t aip-runner -f $D/runner/Dockerfile.runner $D >/dev/null
docker build -q --pull=false -t aip-base -f $D/runner/Dockerfile.base $D/runner >/dev/null
echo "== keys"
ssh-keygen -q -t ed25519 -N "" -f $W/id; chmod 644 $W/id $W/id.pub
read -r IDENTITY PUBLIC < <(docker run --rm --entrypoint python aip-broker -c 'import pyrage; i = pyrage.x25519.Identity.generate(); print(i, i.to_public())')
BTOKEN=$(head -c 24 /dev/urandom | base64 | tr -d '/+='); RTOKEN=$(head -c 24 /dev/urandom | base64 | tr -d '/+=')
RHASH=$(printf %s "$RTOKEN" | sha256sum | cut -d' ' -f1)
docker network create --internal aip-job >/dev/null; docker network create --internal aip-dg >/dev/null; docker network create aip-dev >/dev/null
echo "== a real SSH server (Debian, user pi without sudo)"
docker run -d --name aip-sshd --network aip-dev --network-alias sshd-target -v $W/id.pub:/k.pub:ro debian:trixie-slim bash -c \
  'apt-get update -qq >/dev/null && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq openssh-server python3 sudo >/dev/null 2>&1 && mkdir -p /run/sshd && ssh-keygen -A >/dev/null && useradd -m -s /bin/bash pi && usermod -p "*" pi && install -d -o pi -g pi -m 700 /home/pi/.ssh && install -o pi -g pi -m 600 /k.pub /home/pi/.ssh/authorized_keys && exec /usr/sbin/sshd -D -e -o UsePAM=no' >/dev/null
for i in $(seq 1 90); do sleep 3; docker logs aip-sshd 2>&1 | grep -q "Server listening" && break; done
docker logs aip-sshd 2>&1 | grep -c "Server listening" >/dev/null
echo "== broker, web, devgate"
docker run -d --name aip-broker --network aip-dev --network-alias broker -e HOME=/tmp -e HUB_BROKER_TOKEN="$BTOKEN" -e HUB_VAULT_IDENTITY="$IDENTITY" -v $P/broker_wrap.py:/app/wrap.py:ro -w /app --entrypoint python aip-broker -u wrap.py >/dev/null
docker run -d --name aip-web --network aip-dev --network-alias web -u "$(id -u):$(id -g)" -e HUB_DB=/data/hub.db -e HUB_VAULT_PUBLIC="$PUBLIC" -e HUB_BROKER_URL=broker:7000 -e HUB_BROKER_TOKEN="$BTOKEN" -e HUB_RUNNER_TOKEN_HASH="$RHASH" -e PROOF_RUNNER_TOKEN="$RTOKEN" -v $DATA:/data -v $W/id:/keys/id:ro -v $P:/proof:ro aip-web >/dev/null
docker network connect --alias web aip-dg aip-web
docker run -d --name aip-devgate --network aip-dg -u 65534:65534 --read-only --cap-drop ALL --security-opt no-new-privileges:true aip-runner python -u -m runner.devgate >/dev/null
docker network connect --alias devgate aip-job aip-devgate
for i in $(seq 1 40); do sleep 3; docker exec aip-web python -c 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=3)' 2>/dev/null && break; done
for i in $(seq 1 30); do docker logs aip-broker 2>&1 | grep -q listening && break; sleep 2; done
echo "== seed"
docker exec -w /app -e PYTHONPATH=/app aip-web python /proof/seed.py
TICKET=$(docker exec aip-web python /proof/claim.py)
echo "ticket for the run: ${TICKET:0:7}... (${#TICKET} characters)"
docker exec aip-web grep -c "hub-device run" /data/prompt.txt | sed 's/^/the package tells the AI about the tool: lines /'
echo "== inside the run (the image of an AI run, its own network with devgate only)"
docker run --rm --network aip-job --read-only --tmpfs /tmp -u 10001:10001 --cap-drop ALL --security-opt no-new-privileges:true -e HOME=/tmp -e HUB_DEVICE_URL=http://devgate:3134 -e HUB_DEVICE_TICKET="$TICKET" -v $P/inrun.sh:/inrun.sh:ro --entrypoint bash aip-base /inrun.sh
echo; echo "== the device's protocol in the hub"
docker exec -w /app -e PYTHONPATH=/app aip-web python -c '
from app import db, devices
with db.connect() as c: d = c.execute("SELECT d.id, p.user_id FROM devices d JOIN projects p ON p.id = d.project_id").fetchone()
for e in reversed(devices.history(d["user_id"], d["id"])):
    if e.action.startswith("ai_"): print(e.origin, e.action, "|", e.result, "|", e.detail[:70])'
echo "== on the device"
docker exec aip-sshd sh -c 'ls -l /home/pi/projekt/calc.py; ls -A /home/pi/projekt'
echo PROOF-END
