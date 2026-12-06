#!/bin/bash
# Stops Marvis (the server and its voice/ears helpers). Open Marvis.app to start it again.
PORT="${AI_GLASSES_PORT:-8765}"
PIDS=$(lsof -ti tcp:"$PORT" -sTCP:LISTEN 2>/dev/null)
[ -n "$PIDS" ] && kill $PIDS 2>/dev/null
pkill -f "whisper-server.*--host 127.0.0.1" 2>/dev/null
pkill -f "kokoro_worker.py" 2>/dev/null
osascript -e 'display notification "Marvis is stopped." with title "Marvis"' >/dev/null 2>&1
echo "Marvis is stopped."
