#!/usr/bin/env bash
# Build the images: the services (compose.yml) and the images of the AI runs (images.list). On a Raspberry Pi this
# takes a while (the first time half an hour or more).
set -euo pipefail
. "$STEPS/lib.sh"
say "Images bauen (das dauert eine Weile)"
network=$(place HUB_WEB_NETWORK web)
docker network inspect "$network" > /dev/null 2>&1 || docker network create "$network" > /dev/null
compose build --quiet
# Earlier versions had one network for all AI runs; every job has its own now (runner/jobnet.py). The old one goes
# (egress with it, it comes back at the start). Transition code from 30.11.2026, goes with 0.1.1000.
if docker network inspect agent-hub-agents > /dev/null 2>&1; then
  note "Das gemeinsame Netz der KI-Läufe wird entfernt"
  docker ps -aq --filter network=agent-hub-agents --filter "name=^agent-" | xargs -r docker rm -f > /dev/null
  compose rm -sf egress > /dev/null
  docker network rm agent-hub-agents > /dev/null
fi
while read -r tag dockerfile context; do
  case "$tag" in ''|'#'*) continue ;; esac
  note "$tag"
  docker build --quiet --pull=false -t "$tag" -f "$APP/$dockerfile" "$APP/$context" > /dev/null
done < "$STEPS/images.list"
