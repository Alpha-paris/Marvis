"""Natural neural voice (Kokoro, offline). Kept loaded in its own Python process between sentences."""
from __future__ import annotations

import json
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from .settings import PROJECT_ROOT, config

PYTHON = PROJECT_ROOT / ".venv-kokoro/bin/python"
WORKER = PROJECT_ROOT / "conversational_translator/kokoro_worker.py"
MODEL_FULL = PROJECT_ROOT / "voices/kokoro/kokoro-v1.0.onnx"
MODEL_INT8 = PROJECT_ROOT / "voices/kokoro/kokoro-v1.0.int8.onnx"
INT8_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.int8.onnx"


def _ram_gb() -> float:
    try:
        import os
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9
    except (ValueError, OSError, AttributeError):
        return 16.0


# An 8 GB Mac uses the light int8 voice model when it is there (less memory); bigger Macs keep the full one.
SMALL_MAC = _ram_gb() <= 8.6
if MODEL_FULL.is_file() and not (SMALL_MAC and MODEL_INT8.is_file()):
    MODEL = MODEL_FULL
else:
    MODEL = MODEL_INT8 if MODEL_INT8.is_file() else MODEL_FULL
VOICES = PROJECT_ROOT / "voices/kokoro/voices-v1.0.bin"

# Marvis's voice: Kokoro's two best-rated male voices blended (warm, deep, natural). The worker mixes their styles.
MARVIS_VOICE = "am_michael:55+am_fenrir:45"

# The voice learned from the user's own voice (scripts/voice_evolve.command, a little more each night).
LEARNED = PROJECT_ROOT / "voices" / "ayoub" / "ayoub.npy"
PROGRESS = PROJECT_ROOT / "voices" / "ayoub" / "progress.json"


def learned_weight() -> int:
    """How much of the user's voice is blended in: 15 % after the first night, +10 % per night, at most 70 %."""
    try:
        nights = int(json.loads(PROGRESS.read_text()).get("nights", 0))
    except Exception:
        return 0
    return 0 if nights <= 0 or not LEARNED.is_file() else min(70, 15 + 10 * (nights - 1))


def voice_spec() -> str:
    w = learned_weight() if config().get("learn_my_voice", True) else 0
    if not w:
        return MARVIS_VOICE
    base = 100 - w
    return f"am_michael:{round(base * 0.55)}+am_fenrir:{round(base * 0.45)}+file={LEARNED}:{w}"


# language -> (female voice, male voice, Kokoro language)
VOICE_MAP = {
    "en": ("af_heart", "am_michael", "en-us"),
    "gb": ("bf_emma", "bm_george", "en-gb"),
    "fr": ("ff_siwis", "ff_siwis", "fr-fr"),
    "es": ("ef_dora", "em_alex", "es"),
    "it": ("if_sara", "im_nicola", "it"),
    "pt": ("pf_dora", "pm_alex", "pt-br"),
    "pb": ("pf_dora", "pm_alex", "pt-br"),
    "ja": ("jf_alpha", "jm_kumo", "ja"),
    "hi": ("hf_alpha", "hm_omega", "hi"),
    "zh": ("zf_xiaoxiao", "zm_yunxi", "zh"),
}

_lock = threading.Lock()
_proc: subprocess.Popen | None = None
_failed: str | None = None


_fetching = False


def fetch_light_model() -> None:
    """Download the int8 voice model once (88 MB instead of 325 MB: less memory, faster on an 8 GB Mac).
    The switch happens the next time the voice starts."""
    global _fetching
    if _fetching or MODEL_INT8.is_file() or not MODEL_FULL.parent.is_dir():
        return
    _fetching = True

    def run() -> None:
        global _fetching
        import urllib.request
        part = MODEL_INT8.with_suffix(".part")
        try:
            from .web import _SSL
            req = urllib.request.Request(INT8_URL, headers={"User-Agent": "AI-Glasses/2"})
            with urllib.request.urlopen(req, timeout=60, context=_SSL) as r, open(part, "wb") as f:
                while chunk := r.read(1 << 20):
                    f.write(chunk)
            if part.stat().st_size > 50_000_000:
                part.rename(MODEL_INT8)
                print("[kokoro] light voice model downloaded; it is used from the next start of the voice", flush=True)
            else:
                part.unlink(missing_ok=True)
        except Exception as exc:
            part.unlink(missing_ok=True)
            print(f"[kokoro] light model download skipped: {exc}", flush=True)
        finally:
            _fetching = False

    threading.Thread(target=run, name="kokoro-int8", daemon=True).start()


def use_light_model(mem_free: int | None = None) -> bool:
    """Quality first; switch to the light model only when the Mac is short of memory (< 10 % free)."""
    global MODEL
    if MODEL == MODEL_INT8 or not MODEL_INT8.is_file() or mem_free is None or mem_free >= 10:
        return False
    MODEL = MODEL_INT8
    close()
    return True


def installed() -> bool:
    return PYTHON.exists() and WORKER.is_file() and MODEL.is_file() and VOICES.is_file()


def supports(lang: str | None) -> bool:
    return (lang or "en")[:2].lower() in VOICE_MAP


def _start() -> subprocess.Popen:
    global _proc, _failed
    if _proc and _proc.poll() is None:
        return _proc
    if _failed:
        raise RuntimeError(_failed)
    if not installed():
        _failed = "Kokoro is not installed. Run scripts/setup_kokoro_tts.command once."
        raise RuntimeError(_failed)
    _proc = subprocess.Popen(
        [str(PYTHON), str(WORKER), "--model", str(MODEL), "--voices", str(VOICES),
         "--speed", "1.0", "--sentence-pause", "0.34", "--clause-pause", "0.16",
         "--fx-dir", str(Path(__file__).resolve().parent)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
    deadline = time.monotonic() + 90
    line = _proc.stdout.readline() if _proc.stdout else ""
    if time.monotonic() > deadline or not line:
        _failed = "Kokoro did not start."
        raise RuntimeError(_failed)
    reply = json.loads(line)
    if not reply.get("ready"):
        _failed = f"Kokoro could not load: {reply.get('error', 'unknown error')}"
        raise RuntimeError(_failed)
    return _proc


def warm() -> bool:
    """Load the voice and speak one silent test phrase, so the first real reply is not slow."""
    try:
        with _lock:
            _start()
        synthesize("Ready.", "en")
        return True
    except Exception as exc:
        print(f"[kokoro] {exc}", flush=True)
        return False


def synthesize(text: str, lang: str | None) -> bytes:
    c = config()
    code = (lang or "en")[:2].lower()
    female, male, kokoro_lang = VOICE_MAP.get(code, VOICE_MAP["en"])
    voice = voice_spec()  # ONE voice for Marvis, the same man in every answer and every language
    with _lock:
        proc = _start()
        with tempfile.NamedTemporaryFile(prefix="kokoro-", suffix=".wav", delete=False) as tmp:
            out = Path(tmp.name)
        try:
            proc.stdin.write(json.dumps({"text": text, "voice": voice, "language": kokoro_lang, "output": str(out),
                                         "speed": float(c.get("voice_speed", 0.95)),
                                         "studio": bool(c.get("studio_voice", True))},
                                        ensure_ascii=False) + "\n")
            proc.stdin.flush()
            reply = json.loads(proc.stdout.readline() or "{}")
            if not reply.get("ok"):
                raise RuntimeError(reply.get("error") or "Kokoro stopped.")
            return out.read_bytes()
        finally:
            out.unlink(missing_ok=True)


def close() -> None:
    global _proc
    if _proc and _proc.poll() is None:
        try:
            _proc.stdin.write(json.dumps({"op": "close"}) + "\n")
            _proc.stdin.flush()
            _proc.wait(timeout=3)
        except Exception:
            _proc.kill()
    _proc = None
