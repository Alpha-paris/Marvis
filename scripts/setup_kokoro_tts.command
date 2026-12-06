#!/bin/zsh
set -eu

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR"

if ! command -v python3.11 >/dev/null 2>&1; then
  print -u2 "Kokoro setup needs Python 3.11. Install Python 3.11, then run this file again."
  exit 1
fi

AVAILABLE_KB="$(df -Pk . | awk 'NR == 2 { print $4 }')"
if [[ -n "$AVAILABLE_KB" && "$AVAILABLE_KB" -lt 1800000 ]]; then
  print -u2 "Kokoro setup needs about 1.8 GB free for the model, packages, and temporary downloads."
  exit 1
fi

if [[ ! -x .venv-kokoro/bin/python ]]; then
  python3.11 -m venv .venv-kokoro
fi

.venv-kokoro/bin/python -m pip install --upgrade pip
.venv-kokoro/bin/python -m pip install -r requirements/kokoro.txt

mkdir -p voices/kokoro
if [[ ! -s voices/kokoro/kokoro-v1.0.onnx ]]; then
  curl -fL --retry 3 \
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/kokoro-v1.0.onnx" \
    -o voices/kokoro/kokoro-v1.0.onnx
fi
if [[ ! -s voices/kokoro/voices-v1.0.bin ]]; then
  curl -fL --retry 3 \
    "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/voices-v1.0.bin" \
    -o voices/kokoro/voices-v1.0.bin
fi

print "Kokoro speech is ready. Start the translator with --tts-engine auto."
