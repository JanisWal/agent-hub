# tools/ui-preview.sh: starts a throwaway hub with every state (tools/ui-seed.py) on a server; tools/ui-crawl.py walks every GET route as owner, admin, member and anonymous (run it inside that container, docker cp it in).
# bash prevui.sh <branch> <port> [de|en]: the full-state preview hub of a branch on 127.0.0.1:<port>
set -e
B=$1; P=$2; L=${3:-de}
R=/opt/agent-hub/workspaces/agent-hub
W=$HOME/hub-prev-ui
[ -d "$W" ] || git -C $R worktree add -q --detach "$W" main
git -C $W checkout -q --detach "$B"
docker rm -f hub-preview-$P >/dev/null 2>&1 || true
D=$(mktemp -d -p "$HOME"); chmod 777 "$D"
cd $R
docker compose run -d --no-deps --name hub-preview-$P -u "$(id -u):$(id -g)" -p 127.0.0.1:$P:8000 -v $W/web/app:/app/app -v $W/web/tests:/app/tests:ro -v $HOME/seed-ui.py:/app/seed-ui.py:ro -v "$D:/data" web python -W ignore seed-ui.py $L
echo "$D" > $HOME/.prevui-$P
