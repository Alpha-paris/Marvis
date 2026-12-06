#!/bin/bash
# AI Glasses — double-click to start. Starts Ollama if needed, the companion, then opens the app.
cd "$(dirname "$0")" || exit 1
ROOT="$(pwd)"
mkdir -p "$ROOT/logs"
LOG="$ROOT/logs/launcher.log"
exec > >(tee "$LOG") 2>&1   # everything below is also saved in logs/launcher.log
echo "=== AI Glasses start $(date) ==="
PORT="${AI_GLASSES_PORT:-8765}"
PY="$ROOT/.venv/bin/python"
# Marvis app window (Chrome/Edge/Brave "app" window, or Safari) — shared with Marvis.app.
. "$ROOT/scripts/marvis_window.sh"
# First start on this Mac account (or a broken environment)? Repair once, then come back here.
if ! "$PY" -c "import argostranslate, sympy" 2>/dev/null && [ -z "${AIG_REPAIRING:-}" ]; then
  echo "The app's Python is missing or was made on another account: repairing first (one time)…"
  AIG_REPAIRING=1 exec "$ROOT/scripts/repair_and_setup.command"
fi
[ -x "$PY" ] || PY="$(command -v python3)"

# Ollama settings for an 8 GB Mac: one request at a time (otherwise Ollama reserves memory
# for several parallel chats and the 4B model grows from ~4.5 GB to ~8 GB), a compact
# memory cache, flash attention, and only one model in memory.
WANT="OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_FLASH_ATTENTION=1 OLLAMA_KV_CACHE_TYPE=q8_0 OLLAMA_KEEP_ALIVE=-1 OLLAMA_CONTEXT_LENGTH=4096"
CHANGED=0
for pair in $WANT; do
  key="${pair%%=*}"; val="${pair#*=}"
  if [ "$(launchctl getenv "$key")" != "$val" ]; then launchctl setenv "$key" "$val"; CHANGED=1; fi
  export "$key=$val"
done

ollama_up() { curl -s -m 1 http://127.0.0.1:11434/api/tags >/dev/null; }
start_ollama() {
  if [ -d /Applications/Ollama.app ]; then open -g -a Ollama; else (ollama serve >/tmp/ollama.log 2>&1 &); fi
  for _ in $(seq 1 40); do ollama_up && return 0; sleep 0.5; done
  echo "Ollama did not start. Open the Ollama app from Applications, then run this again."
}

# Cloud brain on (and a key saved)? Then Ollama sleeps while online: ~5 GB more memory for everything else.
# The app wakes Ollama by itself when the internet is gone.
CLOUD=$("$PY" - "$ROOT/app/data/config.json" <<'PYEOF' 2>/dev/null
import json, sys
try:
    c = json.load(open(sys.argv[1]))
    print(1 if c.get("engine_mode", "cloud_first") == "cloud_first" and c.get("cloud_enabled") and c.get("cloud_api_key") else 0)
except Exception:
    print(0)
PYEOF
)
ONLINE=0; curl -s -m 2 -o /dev/null https://1.1.1.1 && ONLINE=1
if [ "$CLOUD" = 1 ] && [ "$ONLINE" = 1 ]; then
  echo "Cloud brain on: Ollama sleeps (it wakes up by itself if the internet goes)."
  osascript -e 'quit app "Ollama"' 2>/dev/null; pkill -x ollama 2>/dev/null
else
  if ollama_up && [ "$CHANGED" = 1 ]; then
    echo "Applying faster Ollama settings (restarting Ollama once)…"
    osascript -e 'quit app "Ollama"' 2>/dev/null; pkill -x ollama 2>/dev/null; sleep 2
  fi
  ollama_up || { echo "Starting Ollama…"; start_ollama; }
fi

# Always restart, so code updates are picked up.
OLD=$(lsof -ti tcp:"$PORT" -sTCP:LISTEN 2>/dev/null)
if [ -n "$OLD" ]; then
  echo "Restarting AI Glasses (stopping the old server)…"
  kill $OLD 2>/dev/null; sleep 1; kill -9 $OLD 2>/dev/null
fi
pkill -f "whisper-server.*--host 127.0.0.1" 2>/dev/null

# Exact math engine (SymPy), installed once.
"$PY" -c "import sympy, pypdf" 2>/dev/null || { echo "Installing the math engine and PDF reader (once)…"; "$PY" -m pip install --quiet --disable-pip-version-check sympy pypdf \
  || echo "Not installed (no internet?). Simple maths still work; PDFs can't be added to the library yet."; }

( for _ in $(seq 1 40); do curl -s -m 1 "http://127.0.0.1:$PORT/api/health" >/dev/null && { [ -n "${AIG_APP:-}" ] || open_window "http://127.0.0.1:$PORT"; } && break; sleep 0.3; done ) &
echo "Python: $PY ($("$PY" --version 2>&1))"
touch "$ROOT/logs/server.started"; rm -f "$ROOT/logs/starting.lock"     # Marvis.app compares this with the code to know if a restart is needed
cd "$ROOT/app" && "$PY" -u server.py
echo "The server stopped (exit code $?). The error is above and in logs/launcher.log."
[ -t 0 ] && read -n 1 -s -r -p "Press any key to close."   # only when opened in Terminal
