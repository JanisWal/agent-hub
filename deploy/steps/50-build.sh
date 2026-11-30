#!/usr/bin/env bash
# Build the images: the services (compose.yml) and the images of the AI runs (images.list). On a Raspberry Pi this
# takes a while (the first time half an hour or more).
set -euo pipefail
. "$STEPS/lib.sh"
say "Images bauen (das dauert eine Weile)"
network=$(place HUB_WEB_NETWORK web)
docker network inspect "$network" > /dev/null 2>&1 || docker network create "$network" > /dev/null
compose build --quiet
# A network keeps the options it was made with. The agents' network of an earlier version lets runs reach the server:
# it is removed here (egress with it) and made anew when the hub starts. Transition code from 30.11.2026, goes with
# 0.1.1000.
if mode=$(docker network inspect agent-hub-agents --format '{{index .Options "com.docker.network.bridge.gateway_mode_ipv4"}}' 2> /dev/null) \
    && [ "$mode" != isolated ]; then
  note "Netz der KI-Läufe wird neu angelegt"
  docker ps -aq --filter network=agent-hub-agents --filter "name=^agent-" | xargs -r docker rm -f > /dev/null
  compose rm -sf egress > /dev/null
  docker network rm agent-hub-agents > /dev/null
fi
while read -r tag dockerfile context; do
  case "$tag" in ''|'#'*) continue ;; esac
  note "$tag"
  docker build --quiet -t "$tag" -f "$APP/$dockerfile" "$APP/$context" > /dev/null
done < "$STEPS/images.list"
