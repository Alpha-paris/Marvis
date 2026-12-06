#!/bin/bash
# Double-click: opens Marvis in its own desktop window. Starts the server first if needed.
# (Runs through Terminal, which macOS already allows to use the NEURO drive. The Terminal window closes itself.)
cd "$(dirname "$0")" || exit 1
ROOT="$(pwd)"; URL="http://127.0.0.1:8765"; PY="$ROOT/.venv/bin/python"
mkdir -p "$ROOT/logs"
detach() { "$PY" -c 'import subprocess, sys
subprocess.Popen(sys.argv[1:], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                 stderr=open(sys.argv[0] if False else "/dev/null", "w"))' "$@"; }
if ! curl -s -m 1 "$URL/api/health" >/dev/null; then
  echo "Starting Marvis…"
  AIG_APP=1 detach /bin/bash "$ROOT/start_ai_glasses_app.command"
fi
echo "Opening the Marvis window…"
"$PY" -c 'import subprocess, sys
subprocess.Popen(["/usr/bin/osascript", "-l", "JavaScript", sys.argv[1], sys.argv[2]], start_new_session=True,
                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=open(sys.argv[3], "a"))' \
  "$ROOT/Marvis.app/Contents/Resources/window.js" "$URL" "$ROOT/logs/window.log"
exit 0
