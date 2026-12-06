#!/bin/bash
# Nightly voice evolution: Marvis's voice moves a little closer to Ayoub's own voice.
# KVoiceWalk (Apache-2.0) searches a Kokoro voice that sounds like the saved samples (app/data/voice_samples),
# starting from last night's best result. Marvis then blends it in (15 % after night 1, +10 % per night, max 70 %).
# Everything stays on this Mac. Log: logs/voice_evolve.log
cd "$(dirname "$0")/.." || exit 1
ROOT="$(pwd)"; STEPS="${1:-1200}"; OUT="$ROOT/voices/ayoub"; KW="$ROOT/tools/kvoicewalk"
mkdir -p "$OUT" "$ROOT/logs" "$ROOT/tools"
exec >>"$ROOT/logs/voice_evolve.log" 2>&1
echo "=== voice evolution $(date '+%F %T') · $STEPS steps ==="
touch "$OUT/running"; trap 'rm -f "$OUT/running"' EXIT
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"

# 1. Tools (first night only).
if [ ! -d "$KW/.git" ]; then git clone --depth 1 https://github.com/RobViren/kvoicewalk "$KW" || { echo "git clone failed"; exit 1; }; fi
UV="$(command -v uv || true)"
if [ -z "$UV" ]; then
  # uv: the official standalone installer (to ~/.local/bin), or pip after ensurepip
  curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh >/dev/null 2>&1 || true
  if [ -x "$HOME/.local/bin/uv" ]; then UV="$HOME/.local/bin/uv"
  else "$ROOT/.venv/bin/python" -m ensurepip --upgrade >/dev/null 2>&1; "$ROOT/.venv/bin/python" -m pip install --quiet uv && UV="$ROOT/.venv/bin/uv"; fi
  [ -n "$UV" ] || { echo "could not install uv"; exit 1; }
fi
cd "$KW" || exit 1
[ -d .venv ] || "$UV" venv --python 3.10 || { echo "uv venv failed"; exit 1; }
"$UV" sync || { echo "uv sync failed"; exit 1; }

# 2. Target: ~28 s of the user's voice at 24 kHz mono, plus what was said.
"$UV" run python - "$ROOT/app/data/voice_samples" "$OUT" <<'PY' || { echo "could not build the target"; exit 1; }
import json, sys
from pathlib import Path
import numpy as np, soundfile as sf
src, out = Path(sys.argv[1]), Path(sys.argv[2])
items = json.loads((src / "index.json").read_text())
en = [i for i in items if str(i.get("lang", "")).startswith("en")]
pick = en if sum(i["seconds"] for i in en) >= 15 else items
audio, texts, total = [], [], 0.0
for i in reversed(pick):                       # newest first
    data, rate = sf.read(src / i["file"], dtype="float32")
    if data.ndim > 1:
        data = data.mean(axis=1)
    n = int(len(data) * 24000 / rate)
    data = np.interp(np.linspace(0, len(data) - 1, n), np.arange(len(data)), data).astype("float32")
    audio += [data, np.zeros(int(0.3 * 24000), dtype="float32")]
    texts.append(i["text"]); total += i["seconds"]
    if total >= 28:
        break
wav = np.concatenate(audio)
wav = wav / max(1e-6, float(np.abs(wav).max())) * 0.9
sf.write(out / "target.wav", wav, 24000, subtype="PCM_16")
(out / "target.txt").write_text(" ".join(reversed(texts)))
print(f"target: {total:.1f} s from {len(texts)} sentences")
PY

# 3. Walk toward the target (CPU, low priority, Mac kept awake).
START=(); [ -f "$OUT/best.pt" ] && START=(--starting_voice "$OUT/best.pt")
nice -n 10 caffeinate -i "$UV" run main.py --target_text "$OUT/target.txt" --target_audio "$OUT/target.wav" \
  --output_name ayoub --step_limit "$STEPS" --device cpu --log_interval 100 "${START[@]}"

# 4. Keep the best voice found tonight and hand it to Marvis.
NEW="$(find "$KW" -name 'ayoub_*.pt' -newer "$OUT/running" -print0 2>/dev/null | xargs -0 ls -t 2>/dev/null | head -1)"
if [ -z "$NEW" ]; then echo "No closer voice found tonight; keeping the current one."; exit 0; fi
cp "$NEW" "$OUT/best.pt"
"$UV" run python - "$OUT" <<'PY'
import json, sys, time
from pathlib import Path
import numpy as np, torch
out = Path(sys.argv[1])
t = torch.load(out / "best.pt", map_location="cpu")
a = np.asarray(t.detach().cpu().numpy() if hasattr(t, "detach") else t, dtype=np.float32)
np.save(out / "ayoub.npy", a)
p = out / "progress.json"
d = json.loads(p.read_text()) if p.exists() else {}
d.update(nights=int(d.get("nights", 0)) + 1, last=time.strftime("%Y-%m-%d %H:%M"), shape=list(a.shape))
p.write_text(json.dumps(d))
print("Marvis's voice moved closer to yours:", d)
PY
echo "=== done $(date '+%F %T') ==="
