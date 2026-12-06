"""ElevenLabs voice: George (British, calm, deep). Used when a key is saved; Kokoro takes over if it fails."""
from __future__ import annotations

import io
import json
import ssl
import time
import urllib.error
import urllib.request
import wave

from .settings import config

GEORGE = "JBFqnCBsd6RMkjVDRZzb"     # premade "George": warm, calm, deep British male
RATE = 22050
_blocked_until = 0.0


def _ssl() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


_SSL = _ssl()


def key() -> str:
    return str(config().get("elevenlabs_key") or "").strip()


def wanted() -> bool:
    return config().get("voice_engine") == "elevenlabs" and bool(key()) and time.time() > _blocked_until


def synthesize(text: str) -> bytes:
    """Return WAV bytes (16-bit mono 22.05 kHz)."""
    global _blocked_until
    c = config()
    voice = str(c.get("elevenlabs_voice") or GEORGE)
    body = json.dumps({
        "text": text,
        "model_id": str(c.get("elevenlabs_model") or "eleven_flash_v2_5"),   # fastest: ~75 ms model latency
        "voice_settings": {"stability": 0.55, "similarity_boost": 0.8, "style": 0.15, "use_speaker_boost": True,
                           "speed": float(c.get("voice_speed") or 1.0) if 0.7 <= float(c.get("voice_speed") or 1.0) <= 1.2 else 1.0},
    }).encode()
    req = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice}?output_format=pcm_{RATE}&optimize_streaming_latency=3",
        data=body, method="POST",
        headers={"xi-api-key": key(), "Content-Type": "application/json", "Accept": "audio/pcm"})
    try:
        pcm = urllib.request.urlopen(req, timeout=8, context=_SSL).read()
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 402, 403, 429):
            _blocked_until = time.time() + (120 if exc.code == 429 else 1800)   # no credit / bad key: Kokoro for a while
        raise RuntimeError(f"ElevenLabs HTTP {exc.code}") from exc
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(pcm)
    return out.getvalue()
