#!/bin/bash
# Starts the Marvis server in the background (no window). Used by Marvis.app; this Terminal window can be closed.
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if curl -s -m 1 http://127.0.0.1:8765/api/health >/dev/null; then echo "Marvis is already running."; exit 0; fi
AIG_APP=1 "$ROOT/.venv/bin/python" -c 'import subprocess, sys
subprocess.Popen(["/bin/bash", sys.argv[1]], start_new_session=True, stdin=subprocess.DEVNULL,
                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)' "$ROOT/start_ai_glasses_app.command"
echo "Marvis is starting. You can close this window."
exit 0
