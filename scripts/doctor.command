#!/bin/bash
# Full health check of Marvis. Stops the running app (to free memory), tests a private copy, restarts the app.
cd "$(dirname "$0")/.." || exit 1
mkdir -p logs
PY="./.venv/bin/python"; [ -x "$PY" ] || PY="$(command -v python3)"
OLD=$(lsof -ti tcp:8765 -sTCP:LISTEN 2>/dev/null); [ -n "$OLD" ] && { echo "Pausing the running app…"; kill $OLD; sleep 2; }
"$PY" -u tools/doctor.py 2>&1 | tee logs/doctor.out
echo; echo "Restarting Marvis…"; sleep 1
[ "${DOCTOR_NO_RESTART:-0}" = 1 ] || exec ./start_ai_glasses_app.command
