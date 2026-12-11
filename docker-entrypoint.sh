#!/bin/sh
set -eu

# The container starts as root only to make a bind-mounted data directory
# usable for the unprivileged application user.  gosu then drops privileges.
if [ "$(id -u)" = "0" ]; then
    PUID="${PUID:-1000}"
    PGID="${PGID:-1000}"
    DATA_DIR="${ISO_DATA_DIR:-/data}"

    if [ "$(id -g isoharbor)" != "$PGID" ]; then
        groupmod -o -g "$PGID" isoharbor
    fi
    if [ "$(id -u isoharbor)" != "$PUID" ]; then
        usermod -o -u "$PUID" isoharbor
    fi

    mkdir -p "$DATA_DIR"
    OWNER="$PUID:$PGID"
    if [ "$(cat "$DATA_DIR/.isoharbor-permissions" 2>/dev/null || true)" != "$OWNER" ]; then
        chown -R "$OWNER" "$DATA_DIR" 2>/dev/null || true
        printf '%s\n' "$OWNER" > "$DATA_DIR/.isoharbor-permissions" 2>/dev/null || true
        chown "$OWNER" "$DATA_DIR/.isoharbor-permissions" 2>/dev/null || true
    fi
    exec gosu isoharbor "$@"
fi

exec "$@"
