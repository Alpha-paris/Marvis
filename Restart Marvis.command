#!/bin/bash
# Double-click: stops the running Marvis server, starts a fresh one with the latest code, then opens the window.
cd "$(dirname "$0")" || exit 1
ROOT="$(pwd)"; URL="http://127.0.0.1:8765"
echo "Stopping the old Marvis…"
OLD=$(lsof -ti tcp:8765 -sTCP:LISTEN 2>/dev/null)
[ -n "$OLD" ] && { kill $OLD 2>/dev/null; sleep 1; kill -9 $OLD 2>/dev/null; }
pkill -f "whisper-server.*--host 127.0.0.1" 2>/dev/null
sleep 1
echo "Starting the new Marvis (about a minute)…"
exec /bin/bash "$ROOT/Open Marvis.command"
