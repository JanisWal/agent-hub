#!/usr/bin/env bash
# Den Server in das Netz des Owners bringen, damit der Hub Geräte von Nutzern über Tailscale oder Headscale erreicht.
# Einmal im Ordner des Hubs auf dem Server ausführen:
#
#   Tailscale:  sudo bash app/deploy/tailnet.sh
#   Headscale:  sudo bash app/deploy/tailnet.sh --login-server https://headscale.example.org --auth-key <Schlüssel>
#
# Installiert Tailscale aus der offiziellen Paketquelle (Debian, Raspberry Pi OS, Ubuntu), falls es fehlt, und meldet
# den Server mit dem Tag tag:hub an. Ohne --auth-key zeigt Tailscale eine Adresse zum Anmelden im Browser.
# Läuft Tailscale schon mit anderen Einstellungen (zum Beispiel Routen), nennt Tailscale den vollständigen Befehl:
# diese Einstellungen dann mit angeben.
set -euo pipefail

LOGIN_SERVER=""
AUTH_KEY=""
while [ $# -gt 0 ]; do
  case "$1" in
    --login-server) LOGIN_SERVER=${2:?}; shift 2 ;;
    --auth-key) AUTH_KEY=${2:?}; shift 2 ;;
    -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
    *) echo "Unbekannte Option: $1" >&2; exit 2 ;;
  esac
done
[ "$(id -u)" = 0 ] || { echo "Bitte mit sudo starten." >&2; exit 1; }
# Only a plain https address of a host (the hub checks the same, tailnet.server_ok), and a key without spaces.
if [ -n "$LOGIN_SERVER" ] && ! [[ "$LOGIN_SERVER" =~ ^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?/?$ ]]; then
  echo "--login-server braucht eine Adresse wie https://headscale.example.org" >&2; exit 2
fi
if [ -n "$AUTH_KEY" ] && ! [[ "$AUTH_KEY" =~ ^[A-Za-z0-9_-]{16,200}$ ]]; then
  echo "--auth-key sieht nicht wie ein Schlüssel aus" >&2; exit 2
fi

if ! command -v tailscale > /dev/null 2>&1; then
  . /etc/os-release
  case "${ID:-}" in
    debian|raspbian|ubuntu) repo=$ID ;;
    *) echo "Tailscale fehlt. Auf diesem System (${PRETTY_NAME:-unbekannt}) bitte Tailscale selbst installieren." >&2; exit 1 ;;
  esac
  echo "Installiere Tailscale aus der offiziellen Paketquelle …"
  apt-get update -qq
  apt-get install -y -qq ca-certificates curl
  install -m 0755 -d /usr/share/keyrings
  curl -fsSL "https://pkgs.tailscale.com/stable/$repo/${VERSION_CODENAME:?}.noarmor.gpg" -o /usr/share/keyrings/tailscale-archive-keyring.gpg
  chmod a+r /usr/share/keyrings/tailscale-archive-keyring.gpg
  echo "deb [signed-by=/usr/share/keyrings/tailscale-archive-keyring.gpg] https://pkgs.tailscale.com/stable/$repo $VERSION_CODENAME main" \
    > /etc/apt/sources.list.d/tailscale.list
  apt-get update -qq
  apt-get install -y -qq tailscale
  systemctl enable --now tailscaled > /dev/null 2>&1 || true
fi

args=(--advertise-tags=tag:hub)
[ -z "$LOGIN_SERVER" ] || args+=("--login-server=${LOGIN_SERVER%/}")
keyfile=""
if [ -n "$AUTH_KEY" ]; then
  # The key goes in a file only root can read, so it never shows in the list of processes.
  keyfile=$(mktemp)
  trap 'rm -f "$keyfile"' EXIT
  chmod 600 "$keyfile"
  printf '%s' "$AUTH_KEY" > "$keyfile"
  args+=("--auth-key=file:$keyfile")
fi
tailscale up "${args[@]}"
address=$(tailscale ip -4 2> /dev/null | head -1)
[ -n "$address" ] || { echo "Der Server hat keine Adresse im Netz bekommen. Anmeldung und Regeln prüfen." >&2; exit 1; }
echo "Fertig: Der Server ist im Netz als $address. In der Verwaltung des Hubs geht es weiter."
