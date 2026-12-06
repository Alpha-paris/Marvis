#!/bin/bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$PROJECT_ROOT/logs"
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
exec > >(tee -a "$PROJECT_ROOT/logs/voice_clone_setup.log") 2>&1   # also kept in logs/voice_clone_setup.log
echo "=== Voice cloning setup $(date '+%F %T') ==="
UV_BIN="$(command -v uv || true)"
if [[ -z "$UV_BIN" && -x "$PROJECT_ROOT/.venv/bin/python" ]]; then
  echo "Installing uv (one time)…"
  # uv: the official standalone installer (to ~/.local/bin), or pip after ensurepip
  curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh >/dev/null 2>&1 || true
  if [ -x "$HOME/.local/bin/uv" ]; then UV_BIN="$HOME/.local/bin/uv"
  else "$PROJECT_ROOT/.venv/bin/python" -m ensurepip --upgrade >/dev/null 2>&1; "$PROJECT_ROOT/.venv/bin/python" -m pip install --quiet uv && UV_BIN="$PROJECT_ROOT/.venv/bin/uv"; fi
  [ -n "$UV_BIN" ] || { echo "could not install uv"; exit 1; }
fi
PYTHON_BIN="$(command -v python3.11 || true)"
if [[ -z "$PYTHON_BIN" && -n "$UV_BIN" ]]; then
  echo "Getting Python 3.11 through uv (one time)…"
  "$UV_BIN" python install 3.11 && PYTHON_BIN="3.11"
fi
ENV_DIR="$PROJECT_ROOT/.venv-chatterbox"
MODEL_CACHE="$PROJECT_ROOT/voices/chatterbox-cache"
export UV_CACHE_DIR="/private/tmp/ai-glasses-chatterbox-uv-cache"
trap 'rm -rf "$UV_CACHE_DIR"' EXIT

if [[ -z "$PYTHON_BIN" || -z "$UV_BIN" ]]; then
  echo "This setup needs Python 3.11 and uv. Install Python 3.11 and uv, then run it again."
  exit 1
fi

mkdir -p "$MODEL_CACHE" "$PROJECT_ROOT/logs"
if [[ ! -x "$ENV_DIR/bin/python" ]]; then
  "$UV_BIN" venv --python "$PYTHON_BIN" "$ENV_DIR"
fi

"$UV_BIN" pip install --python "$ENV_DIR/bin/python" -r "$PROJECT_ROOT/requirements/chatterbox.txt"

echo "Downloading Chatterbox Multilingual V3 into voices/chatterbox-cache…"
HF_HOME="$MODEL_CACHE" HF_HUB_CACHE="$MODEL_CACHE/hub" \
  "$ENV_DIR/bin/python" - <<'PY'
from huggingface_hub import snapshot_download

snapshot_download(
    repo_id="ResembleAI/chatterbox",
    allow_patterns=[
        "ve.pt",
        "t3_mtl23ls_v3.safetensors",
        "s3gen.pt",
        "grapheme_mtl_merged_expanded_v1.json",
        "conds.pt",
        "Cangjie5_TC.json",
    ],
)
print("Chatterbox Multilingual V3 is ready for offline use.")
PY

echo "Preparing the local tokenizer for offline use…"
PKUSEG_HOME="$MODEL_CACHE/pkuseg" \
  "$ENV_DIR/bin/python" - <<'PY'
from spacy_pkuseg import pkuseg

pkuseg()
print("Tokenizer support is ready for offline use.")
PY

echo "Voice cloning is installed. In Marvis: Settings → My voice → Record my voice."
[ -t 0 ] && read -n 1 -s -r -p "Press any key to close."
exit 0
