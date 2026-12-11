#!/bin/bash
#
# ISO Harbor – Unraid one-liner installer
#
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/gottschalkfelix4-source/iso-harbor/main/unraid/install.sh | bash
#
# Optional environment variables:
#   PORT=8090 DATA_DIR=/mnt/user/appdata/iso-harbor CONTAINER_NAME=iso-harbor
#   PUID=99 PGID=100 ADMIN_PASSWORD=... GITHUB_TOKEN=...
#   SYNC_INTERVAL_HOURS=6 DOWNLOAD_WORKERS=2 MIN_FREE_GB=10
#   REQUIRE_CHECKSUM=true SECURE_COOKIES=false PUBLIC_URL=...
#
# The data directory is never deleted. The script only replaces the container.

set -euo pipefail

IMAGE="${IMAGE:-ghcr.io/gottschalkfelix4-source/iso-harbor:latest}"
CONTAINER_NAME="${CONTAINER_NAME:-iso-harbor}"
DATA_DIR="${DATA_DIR:-/mnt/user/appdata/iso-harbor}"
PORT="${PORT:-8080}"
PUID="${PUID:-99}"
PGID="${PGID:-100}"

green() { printf '\033[1;32m%s\033[0m\n' "$*"; }
yellow() { printf '\033[1;33m%s\033[0m\n' "$*"; }
red() { printf '\033[1;31m%s\033[0m\n' "$*"; }

if ! command -v docker >/dev/null 2>&1; then
    red "Docker wurde nicht gefunden. Bitte im Unraid-Terminal ausführen."
    exit 1
fi

if [ "$(id -u)" -ne 0 ]; then
    red "Bitte als root im Unraid-Terminal ausführen."
    exit 1
fi

echo
green "ISO Harbor – Unraid Installation"
echo "  Image:     $IMAGE"
echo "  Container: $CONTAINER_NAME"
echo "  Daten:     $DATA_DIR"
echo "  WebUI:     http://<UNRAID-IP>:$PORT"
echo

mkdir -p "$DATA_DIR"

yellow "Lade Container-Image …"
if ! docker pull "$IMAGE"; then
    red "Image-Pull fehlgeschlagen. Bestehender Container bleibt unverändert."
    exit 1
fi

if docker inspect "$CONTAINER_NAME" >/dev/null 2>&1; then
    yellow "Ersetze bestehenden Container $CONTAINER_NAME (Daten bleiben erhalten) …"
    docker rm -f "$CONTAINER_NAME" >/dev/null
fi

run_args=(
    run -d
    --name "$CONTAINER_NAME"
    --restart unless-stopped
    --init
    -p "${PORT}:8080"
    -v "${DATA_DIR}:/data"
    -e "PUID=$PUID"
    -e "PGID=$PGID"
    --log-opt max-size=10m
    --log-opt max-file=3
)

# Pass through optional settings when they are exported in the terminal.
for var in ADMIN_PASSWORD GITHUB_TOKEN SYNC_INTERVAL_HOURS SYNC_ON_STARTUP \
           SCHEDULER_ENABLED SYNC_CONCURRENCY DOWNLOAD_WORKERS MIN_FREE_GB \
           REQUIRE_CHECKSUM PUBLIC_URL SECURE_COOKIES HTTP_TIMEOUT ISO_USER_AGENT; do
    if [ -n "${!var:-}" ]; then
        run_args+=(-e "$var=${!var}")
    fi
done

run_args+=("$IMAGE")

if ! docker "${run_args[@]}"; then
    red "Container konnte nicht gestartet werden. Läuft Port $PORT bereits?"
    echo "Tipp: anderen Port verwenden, z. B. PORT=8090"
    exit 1
fi

echo
yellow "Warte auf den Start …"
ready=0
for _ in $(seq 1 30); do
    if [ "$(docker inspect -f '{{.State.Running}}' "$CONTAINER_NAME" 2>/dev/null || true)" = "true" ]; then
        ready=1
        break
    fi
    sleep 1
done

if [ "$ready" -ne 1 ]; then
    red "Container läuft nicht. Logs:"
    docker logs --tail 40 "$CONTAINER_NAME" || true
    exit 1
fi

if [ -n "${ADMIN_PASSWORD:-}" ]; then
    green "Admin-Passwort: aus der Umgebungsvariable ADMIN_PASSWORD"
else
    password=""
    for _ in $(seq 1 30); do
        if [ -s "$DATA_DIR/admin-password.txt" ]; then
            password="$(cat "$DATA_DIR/admin-password.txt")"
            break
        fi
        sleep 1
    done
    if [ -n "$password" ]; then
        green "Admin-Passwort: $password"
    else
        yellow "Passwortdatei noch nicht vorhanden. Logs ansehen:"
        echo "  docker logs $CONTAINER_NAME"
    fi
fi

unraid_ip="$(hostname -i 2>/dev/null | awk '{print $1}')"
[ -z "$unraid_ip" ] && unraid_ip="<UNRAID-IP>"

echo
green "Fertig. ISO Harbor läuft."
echo "  WebUI:  http://$unraid_ip:$PORT"
echo "  Logs:   docker logs -f $CONTAINER_NAME"
echo "  Daten:  $DATA_DIR"
echo
echo "Hinweis: Dieser Weg installiert kein Unraid-Template. Wenn du den"
echo "Container über die Unraid-UI verwalten willst, nutze stattdessen:"
echo "  curl -fsSL https://raw.githubusercontent.com/gottschalkfelix4-source/iso-harbor/main/unraid/install-template.sh | bash"
echo "  → Docker → Add Container → Template: iso-harbor"
echo "  (vorher ggf. 'docker rm -f $CONTAINER_NAME', damit es keinen Namenskonflikt gibt)"
echo
