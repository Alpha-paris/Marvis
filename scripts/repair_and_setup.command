#!/bin/bash
# AI Glasses — repair everything on THIS Mac account and install Qwen 4B.
# Safe to run again: each step skips what already works.
cd "$(dirname "$0")/.." || exit 1
ROOT="$(pwd)"; mkdir -p logs
exec > >(tee "$ROOT/logs/repair.log") 2>&1
export PATH="$HOME/.local/bin:$HOME/Library/Python/3.9/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
ok(){ echo "  ✅ $*"; }; bad(){ echo "  ❌ $*"; FAIL=1; }; FAIL=0
echo "=== AI Glasses repair $(date) — user $(whoami) ==="

echo "1/7 uv (Python installer)"
if ! command -v uv >/dev/null; then /usr/bin/python3 -m pip install --user --quiet --disable-pip-version-check uv; fi
command -v uv >/dev/null && ok "uv $(uv --version)" || { bad "uv could not be installed"; exit 1; }
uv python install 3.12 3.11 >/dev/null 2>&1 && ok "Python 3.12 + 3.11 ready" || bad "Python download failed"

echo "2/7 App Python (.venv)"
if ! .venv/bin/python -c "import argostranslate, sympy, pypdf, numpy" 2>/dev/null; then
  [ -d .venv ] && mv .venv "legacy/old-venv-$(date +%s)" 2>/dev/null || rm -rf .venv
  uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python argostranslate sympy pypdf numpy sounddevice certifi
fi
.venv/bin/python -c "import argostranslate, sympy, pypdf, numpy" 2>/dev/null && ok "$(.venv/bin/python --version)" || bad "app Python"

echo "3/7 Offline translation packs (Argos en↔fr, en↔ar)"
.venv/bin/python -c "import argostranslate.package as p,sys; sys.exit(0 if len(p.get_installed_packages())>=4 else 1)" 2>/dev/null \
  || .venv/bin/python tools/install_languages.py
.venv/bin/python -c "import argostranslate.package as p; print('  ✅', len(p.get_installed_packages()), 'language packs')" || bad "Argos packs"

echo "4/7 Kokoro natural voice (.venv-kokoro)"
if ! .venv-kokoro/bin/python -c "import kokoro_onnx, soundfile" 2>/dev/null; then
  [ -d .venv-kokoro ] && mv .venv-kokoro "legacy/old-venv-kokoro-$(date +%s)" 2>/dev/null || rm -rf .venv-kokoro
  uv venv --python 3.11 .venv-kokoro && uv pip install --python .venv-kokoro/bin/python -r requirements/kokoro.txt
fi
.venv-kokoro/bin/python -c "import kokoro_onnx" 2>/dev/null && ok "Kokoro" || bad "Kokoro"
if ! .venv-conversation/bin/python -c "import langdetect" 2>/dev/null; then
  rm -rf .venv-conversation; uv venv --python 3.11 .venv-conversation && uv pip install --python .venv-conversation/bin/python -r requirements/conversational-translator.txt
fi

echo "5/7 Whisper (speech recognition)"
BIN="$ROOT/whisper.cpp/build/bin"
if command -v install_name_tool >/dev/null; then
  for b in whisper-cli whisper-server; do
    install_name_tool -add_rpath @executable_path "$BIN/$b" 2>/dev/null
    codesign --force -s - "$BIN/$b" 2>/dev/null
  done
fi
if DYLD_FALLBACK_LIBRARY_PATH="$BIN" "$BIN/whisper-cli" -m whisper.cpp/models/ggml-base.bin -f whisper.cpp/samples/jfk.wav -nt -np 2>/dev/null | grep -qi "country"; then
  ok "Whisper hears: \"ask not what your country can do…\""
else bad "Whisper test failed"; fi

echo "6/7 Ollama + Qwen 4B"
if ! command -v ollama >/dev/null && [ ! -d /Applications/Ollama.app ]; then
  bad "Ollama is not installed — get it from https://ollama.com/download, then run this again"
else
  command -v ollama >/dev/null || export PATH="/Applications/Ollama.app/Contents/Resources:$PATH"
  curl -s -m 1 http://127.0.0.1:11434/api/tags >/dev/null || { open -g -a Ollama 2>/dev/null || (ollama serve >/tmp/ollama.log 2>&1 &); sleep 5; }
  MODEL=""
  for m in qwen3.5:4b qwen3:4b; do
    ollama list | awk '{print $1}' | grep -qx "$m" && { MODEL=$m; break; }
    echo "  Downloading $m (~3 GB, a few minutes)…"; ollama pull "$m" && { MODEL=$m; break; }
  done
  if [ -n "$MODEL" ]; then
    .venv/bin/python - "$MODEL" <<'PY'
import json, sys
p = "app/data/config.json"; c = json.load(open(p)); m = sys.argv[1]
c["ollama_model"] = m
if m.startswith("qwen3.5"): c["vision_model"] = m   # one model in memory: chat + camera
json.dump(c, open(p, "w"), indent=1, ensure_ascii=False)
print(f"  ✅ Brain set to {m} (chat + vision)")
PY
  else bad "Qwen 4B download failed"; fi
fi

echo "7/7 Self-evolving agent (MLX)"
if self_evolving_agent/.venv/bin/python -c "import mlx_lm" 2>/dev/null; then ok "MLX ready"
else
  bash self_evolving_agent/run_on_mac.sh setup; tail -3 self_evolving_agent/logs/run_on_mac.log
  self_evolving_agent/.venv/bin/python -c "import mlx_lm" 2>/dev/null && ok "MLX ready" || bad "self-evolving agent (optional)"
fi

echo; [ $FAIL = 0 ] && echo "🎉 Everything is ready. Starting AI Glasses…" || echo "⚠️  Some steps failed (see ❌ above, also saved in logs/repair.log). Starting anyway…"
sleep 2; AIG_REPAIRING=1 exec "$ROOT/start_ai_glasses_app.command"
