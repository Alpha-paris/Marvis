#!/bin/bash
# Runs the automated checks, then measures Whisper, Argos and Qwen speed on this Mac.
cd "$(dirname "$0")/.." || exit 1
PY="./.venv/bin/python"; [ -x "$PY" ] || PY="$(command -v python3)"
PORT="${AI_GLASSES_PORT:-8765}"
echo "== Automated checks (uses stand-in models, about 5 s) =="
"$PY" -m unittest discover -s "app/tests" || echo "Some checks failed — see above."
echo
echo "== Real speed on this Mac =="
if ! curl -s -m 1 "http://127.0.0.1:$PORT/api/health" >/dev/null; then
  echo "Start the app first (start_ai_glasses_app.command), then run this again."; exit 1
fi
curl -s -X POST -H 'Content-Type: application/json' -d '{}' "http://127.0.0.1:$PORT/api/bench" | "$PY" -c '
import json, sys
r = json.load(sys.stdin)
def line(name, d, key="ms"):
    print(f"  {name:<18}" + (f"{d[key]:>6} ms" if key in d else "  error: " + str(d.get("error"))))
w = r.get("whisper", {}); line("Whisper (11 s clip)", w)
line("Argos translation", r.get("argos", {}))
q = r.get("qwen", {}); line("Qwen first word", q, "first_token_ms"); line("Qwen full reply", q, "total_ms")
if "tokens_per_s" in q: print("  " + q["model"] + ": " + str(q["tokens_per_s"]) + " tokens/s")
'
echo
read -n 1 -s -r -p "Press any key to close."
