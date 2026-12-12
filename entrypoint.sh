#!/bin/sh
# Starts the app as PUID:PGID (Unraid: 99:100 = nobody:users) and makes sure it can write the library.
set -e
PUID="${PUID:-10001}"
PGID="${PGID:-10001}"
DATA_DIR="${DATA_DIR:-/data}"
PORT="${PORT:-8080}"

if [ "$(id -u)" = "0" ]; then
  mkdir -p "$DATA_DIR/designs"
  chown -R "$PUID:$PGID" "$DATA_DIR"
  exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups \
    uvicorn main:app --host 0.0.0.0 --port "$PORT" --workers 1 --proxy-headers
fi
exec uvicorn main:app --host 0.0.0.0 --port "$PORT" --workers 1 --proxy-headers
