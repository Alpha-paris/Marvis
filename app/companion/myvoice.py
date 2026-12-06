"""Ayoub's own voice for Marvis: Chatterbox Multilingual V3 (Resemble AI, MIT, offline) clones his timbre and accent
from a 15-second reference recording, and every answer is spoken with it.

The model runs in its own Python (.venv-chatterbox, made by scripts/setup_voice_clone.command) and stays loaded between
sentences. If anything goes wrong, Marvis falls back to its fast Kokoro voice, so it never goes silent.
Reference recording: data/my_voice/reference.wav (kept on this Mac only).
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from .settings import DATA, PROJECT_ROOT, config

PYTHON = PROJECT_ROOT / ".venv-chatterbox/bin/python"
WORKER = PROJECT_ROOT / "conversational_translator/chatterbox_worker.py"
CACHE = PROJECT_ROOT / "voices/chatterbox-cache"
FOLDER = DATA / "my_voice"
REFERENCE = FOLDER / "reference.wav"
LANGS = {"ar", "da", "de", "el", "en", "es", "fi", "fr", "he", "hi", "it", "ja", "ko", "ms", "nl", "no", "pl", "pt",
         "ru", "sv", "sw", "tr", "zh"}
READ_TEXT = ("Hi Marvis, this is my voice. I like clear answers, simple words and a calm pace. Every morning I check "
             "the weather, my plans for the day and the news. I am learning to code, step by step, and I want you to "
             "sound just like me when you speak.")

_lock = threading.Lock()
_proc: subprocess.Popen | None = None
_ref_mtime = 0.0
_failed = ""


def installed() -> bool:
    return PYTHON.exists() and WORKER.is_file()


def ready() -> bool:
    return installed() and REFERENCE.is_file()


def wanted() -> bool:
    return config().get("voice_engine", "kokoro") == "my_voice"


def status() -> dict[str, Any]:
    return {"installed": installed(), "reference": REFERENCE.is_file(), "active": wanted() and ready(),
            "engine": config().get("voice_engine", "kokoro"), "read_text": READ_TEXT, "error": _failed,
            "reference_seconds": _seconds(REFERENCE)}


def _seconds(path: Path) -> float:
    try:
        import wave
        with wave.open(str(path)) as w:
            return round(w.getnframes() / float(w.getframerate()), 1)
    except Exception:
        return 0.0


def close() -> None:
    global _proc
    if _proc and _proc.poll() is None:
        try:
            _proc.stdin.write('{"op": "close"}\n')
            _proc.stdin.flush()
            _proc.wait(timeout=5)
        except Exception:
            _proc.kill()
    _proc = None


def _start() -> subprocess.Popen:
    global _proc, _ref_mtime, _failed
    mtime = REFERENCE.stat().st_mtime
    if _proc and _proc.poll() is None and mtime == _ref_mtime:
        return _proc
    close()                                         # new reference recording: load the new voice
    env = os.environ.copy()
    env.update({"HF_HOME": str(CACHE), "HF_HUB_CACHE": str(CACHE / "hub"), "HF_HUB_OFFLINE": "1",
                "HF_HUB_DISABLE_TELEMETRY": "1", "PKUSEG_HOME": str(CACHE / "pkuseg"),
                "PYTORCH_ENABLE_MPS_FALLBACK": "1"})
    _proc = subprocess.Popen([str(PYTHON), str(WORKER), "--reference-audio", str(REFERENCE), "--device", "auto"],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                             bufsize=1, env=env)
    line = _proc.stdout.readline() if _proc.stdout else ""
    reply = json.loads(line or "{}")
    if not reply.get("ready"):
        _failed = f"My voice could not load: {reply.get('error') or 'no answer'}"[:300]
        close()
        raise RuntimeError(_failed)
    _ref_mtime, _failed = mtime, ""
    print(f"[my voice] ready on {reply.get('device')}", flush=True)
    return _proc


def synthesize(text: str, lang: str | None) -> bytes:
    """One sentence in Ayoub's cloned voice (WAV)."""
    code = (lang or "en")[:2].lower()
    code = code if code in LANGS else "en"
    with _lock:
        proc = _start()
        with tempfile.NamedTemporaryFile(prefix="myvoice-", suffix=".wav", delete=False) as tmp:
            out = Path(tmp.name)
        try:
            proc.stdin.write(json.dumps({"text": text, "language": code, "output": str(out)}, ensure_ascii=False) + "\n")
            proc.stdin.flush()
            reply = json.loads(proc.stdout.readline() or "{}")
            if not reply.get("ok"):
                raise RuntimeError(reply.get("error") or "My voice stopped.")
            return out.read_bytes()
        finally:
            out.unlink(missing_ok=True)


def warm() -> None:
    if wanted() and ready():
        try:
            synthesize("Ready.", "en")
        except Exception as exc:
            print(f"[my voice] {exc}", flush=True)


# ------------------------------------------------------------------ the reference recording
def record_reference(seconds: float = 15.0) -> dict[str, Any]:
    """Record the user reading READ_TEXT through the Mac's microphone (same device as hands-free mode)."""
    from . import speaker_mode as sm
    check = sm.listen_check()
    if not check["ok"]:
        return {"ok": False, "error": check["error"]}
    import sounddevice as sd
    c = config()
    dev = sm._device(c.get("audio_in_name") or c.get("sm_input", ""), "input")
    frames: list[bytes] = []
    try:
        with sd.RawInputStream(samplerate=sm.RATE, channels=1, dtype="int16", blocksize=sm.FRAME, device=dev) as mic:
            total = int(max(6.0, min(seconds, 30.0)) * sm.RATE / sm.FRAME)    # exactly N seconds of audio
            for _ in range(total):
                frames.append(bytes(mic.read(sm.FRAME)[0]))
    except Exception as exc:
        return {"ok": False, "error": f"Mac microphone: {exc}"[:200]}
    pcm = b"".join(frames)
    voiced = sum(1 for f in frames if sm.Segmenter.level(f) > 600)
    if voiced < len(frames) * 0.35:
        return {"ok": False, "error": "I could hardly hear you. Get closer to the microphone and read the text again."}
    FOLDER.mkdir(parents=True, exist_ok=True)
    REFERENCE.write_bytes(sm.to_wav(pcm))
    (FOLDER / "reference.txt").write_text(READ_TEXT, encoding="utf-8")
    threading.Thread(target=warm, daemon=True).start()
    return {"ok": True, "seconds": round(len(pcm) / 2 / sm.RATE, 1), "voiced": round(voiced / max(1, len(frames)), 2)}
