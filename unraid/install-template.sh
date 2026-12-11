#!/bin/bash
#
# ISO Harbor – install the Unraid template with one command
#
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/gottschalkfelix4-source/iso-harbor/main/unraid/install-template.sh | bash
#
# Optional:
#   REF=v0.2.0 ...        pin a release tag
#   TEMPLATE_DIR=...      override the templates-user directory

set -euo pipefail

REF="${REF:-main}"
TEMPLATE_DIR="${TEMPLATE_DIR:-/boot/config/plugins/dockerMan/templates-user}"
TEMPLATE_URL="https://raw.githubusercontent.com/gottschalkfelix4-source/iso-harbor/${REF}/unraid/iso-harbor.xml"
TARGET="${TEMPLATE_DIR}/iso-harbor.xml"

green() { printf '\033[1;32m%s\033[0m\n' "$*"; }
red() { printf '\033[1;31m%s\033[0m\n' "$*"; }

if [ "$(id -u)" -ne 0 ]; then
    red "Bitte als root im Unraid-Terminal ausführen."
    exit 1
fi

if ! command -v curl >/dev/null 2>&1; then
    red "curl wurde nicht gefunden."
    exit 1
fi

mkdir -p "$TEMPLATE_DIR"
tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT

echo "Lade ISO-Harbor-Template (${REF}) …"
if ! curl -fsSL "$TEMPLATE_URL" -o "$tmp"; then
    red "Template konnte nicht geladen werden: $TEMPLATE_URL"
    exit 1
fi

size="$(wc -c < "$tmp" | tr -d ' ')"
if [ "$size" -lt 2000 ]; then
    red "Heruntergeladene Datei zu klein (${size} Bytes) – Abbruch."
    exit 1
fi

# Tolerant gegenüber älteren Tags (vor der Umbenennung hieß das Template
# ISO-Harbor mit Großbuchstaben).
if ! grep -qi '<Container version="2">' "$tmp" \
   || ! grep -qi '<Repository>ghcr.io/gottschalkfelix4-source/iso-harbor' "$tmp"; then
    red "Die geladene Datei ist kein ISO-Harbor-Template. Erste Zeilen:"
    sed -n '1,6p' "$tmp" >&2
    exit 1
fi

if [ -f "$TARGET" ]; then
    cp "$TARGET" "${TARGET}.bak"
    echo "Vorhandenes Template gesichert: ${TARGET}.bak"
fi

mv "$tmp" "$TARGET"
chmod 644 "$TARGET"
trap - EXIT

green "Template installiert: $TARGET (${size} Bytes)"
echo "Vorschau:"
sed -n '1,10p' "$TARGET"
echo
echo "Nächster Schritt in Unraid:"
echo "  Docker → Add Container → Template: iso-harbor auswählen"
echo "  Danach Port/Appdata prüfen und auf „Apply“ klicken."
echo
echo "Das Template nutzt standardmäßig:"
echo "  WebUI:  Port 8080"
echo "  Daten:  /mnt/user/appdata/iso-harbor"
echo "  PUID:   99"
echo "  PGID:   100"
