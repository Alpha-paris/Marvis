"""Server-side speech with macOS `say`, written straight to WAV (no extra conversion step)."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from .settings import DATA, config

_voices: dict[str, list[str]] | None = None
_lock = threading.Lock()
_LINE = re.compile(r"^(.+?)\s+([a-z]{2,3}[_-][A-Za-z0-9]+)\s+#")
# Natural-sounding macOS voices by language and gender: Marvis always keeps the SAME gender,
# whichever engine speaks (natural voice, Mac voice, browser voice) and whatever the language.
VOICES = {
    "female": {"en": ["Samantha", "Ava", "Allison", "Susan", "Zoe", "Karen", "Moira", "Tessa", "Serena", "Fiona", "Victoria", "Nicky"],
               "fr": ["Amélie", "Audrey", "Aurélie", "Marie", "Virginie", "Céline"],
               "ar": ["Laila", "Mariam", "Amira", "Hala"], "es": ["Mónica", "Paulina", "Marisol", "Soledad"],
               "zh": ["Tingting", "Meijia", "Sinji", "Lili", "Yu-shu"], "it": ["Alice", "Federica"], "de": ["Anna", "Petra"],
               "pt": ["Luciana", "Joana"], "ja": ["Kyoko", "O-ren"], "ru": ["Milena", "Katya"]},
    "male": {"en": ["Daniel", "Alex", "Tom", "Aaron", "Arthur", "Oliver", "Fred", "Rishi", "Gordon", "Lee"],
             "fr": ["Thomas", "Nicolas", "Jacques"], "ar": ["Majed", "Maged", "Tarik"], "es": ["Jorge", "Juan", "Diego"],
             "zh": ["Han", "Li-mu"], "it": ["Luca"], "de": ["Markus", "Yannick"], "pt": ["Felipe"], "ja": ["Otoya", "Hattori"],
             "ru": ["Yuri"]},
}
PREFERRED = VOICES["male"]      # Marvis is a man: the Mac backup voice is male too
# Joke voices macOS ships with: never used for Marvis.
NOVELTY = {"Albert", "Bad News", "Bahh", "Bells", "Boing", "Bubbles", "Cellos", "Wobble", "Good News", "Jester",
           "Organ", "Superstar", "Trinoids", "Whisper", "Zarvox", "Junior", "Ralph", "Deranged", "Hysterical",
           "Pipe Organ", "Princess"}


def gender() -> str:
    return "male" if config().get("voice_gender") == "male" else "female"


def guess_lang(text: str) -> str:
    if re.search(r"[\u0600-\u06FF]", text or ""):
        return "ar"
    if re.search(r"[\u4e00-\u9fff]", text or ""):
        return "zh"
    low = f" {(text or '').lower()} "
    fr = len(re.findall(r" (je|tu|vous|nous|est|les|des|une|pas|c'est|oui|merci|bonjour|avec|pour|dans|qui|que) ", low))
    fr += 2 if re.search(r"[éèêàçùôî]", low) else 0
    en = len(re.findall(r" (the|you|is|are|and|what|how|it|to|of|i|with|for|this) ", low))
    return "fr" if fr > en else "en"


class SpeechError(Exception):
    def __init__(self, message: str, status: int = 500):
        super().__init__(message)
        self.status = status


def available() -> bool:
    return os.uname().sysname == "Darwin" and shutil.which("say") is not None


def voices() -> dict[str, list[str]]:
    """Installed macOS voices grouped by language code (read once)."""
    global _voices
    with _lock:
        if _voices is None:
            _voices = {}
            if available():
                try:
                    out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=10).stdout
                    for line in out.splitlines():
                        m = _LINE.match(line)
                        if m:
                            _voices.setdefault(m.group(2)[:2].lower(), []).append(m.group(1).strip())
                except Exception:
                    pass
        return _voices


def voice_for(lang: str | None) -> str | None:
    chosen = config().get("voice_name", "default")
    if not lang:
        return None if chosen == "default" else chosen
    code = lang[:2].lower()
    names = voices().get(code, [])
    if chosen != "default" and chosen in names:
        return chosen
    # Marvis is a man: only male Mac voices, never a female or unknown one.
    for preferred in VOICES["male"].get(code, []):
        for n in names:
            if n.split(" (")[0] == preferred:
                return n
    return None


def synthesize(text: str, lang: str | None = None) -> bytes:
    """Kokoro's natural neural voice when chosen and the language is supported, else the Mac voice."""
    from . import kokoro
    from . import smartloop
    lang = lang or guess_lang(text)
    from . import myvoice
    if myvoice.wanted() and myvoice.ready():          # the user's own cloned voice
        try:
            return studio(louder(myvoice.synthesize(text, lang)))
        except Exception as exc:
            print(f"[my voice] falling back to Marvis's voice: {exc}", flush=True)
    from . import elevenlabs
    if elevenlabs.wanted():                            # George (ElevenLabs), British, calm and deep
        try:
            return louder(elevenlabs.synthesize(text))
        except Exception as exc:
            print(f"[elevenlabs] falling back to Kokoro: {exc}", flush=True)
    if kokoro.supports(lang):          # the one natural voice, whatever the old settings said
        try:
            return louder(kokoro.synthesize(text, lang))   # studio-finished by the voice worker (48 kHz, 24-bit)
        except Exception as exc:
            print(f"[kokoro] falling back to the Mac voice: {exc}", flush=True)
    if not available():
        raise SpeechError("Mac speech is only available when the companion runs on macOS.", 501)
    voice = voice_for(lang)
    if not voice:
        # No male Mac voice for this language: Marvis's own male voice reads it (never the Mac's default voice).
        from . import kokoro
        try:
            return louder(kokoro.synthesize(text, "en"))
        except Exception as exc:
            voice = next((n for n in voices().get("en", []) if n.split(" (")[0] in VOICES["male"]["en"]), None)
            if not voice:
                raise SpeechError(f"No male voice available for this language ({exc}).", 503) from exc
    with tempfile.TemporaryDirectory(prefix="tts-", dir=DATA) as folder:
        wav = Path(folder) / "reply.wav"
        cmd = ["say", "-o", str(wav), "--file-format=WAVE", "--data-format=LEI16@22050"]
        if voice:
            cmd += ["-v", voice]
        try:
            subprocess.run(cmd + [text[:4000]], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                           timeout=60, check=True)
        except subprocess.CalledProcessError:
            # Older macOS: render AIFF and convert.
            aiff = Path(folder) / "reply.aiff"
            base = ["say", "-o", str(aiff)] + (["-v", voice] if voice else [])
            subprocess.run(base + [text[:4000]], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60, check=True)
            subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16", str(aiff), str(wav)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60, check=True)
        except subprocess.TimeoutExpired as exc:
            raise SpeechError("Mac speech timed out.", 504) from exc
        return studio(louder(wav.read_bytes()))


def louder(wav: bytes, target: float = 0.92, max_gain: float = 3.0) -> bytes:
    """Bring every reply to the same clear loudness (Kokoro speaks at about 40% of full scale,
    which is hard to hear through glasses or a laptop speaker). 16-bit mono/stereo PCM WAV only."""
    import io
    import sys
    import wave
    from array import array
    try:
        with wave.open(io.BytesIO(wav)) as r:
            params = r.getparams()
            if params.sampwidth != 2:
                return wav
            frames = r.readframes(params.nframes)
        pcm = array("h", frames)
        if sys.byteorder != "little":
            pcm.byteswap()
        peak = max(max(pcm, default=0), -min(pcm, default=0))
        if peak < 200:
            return wav
        gain = min(max_gain, target * 32767 / peak)
        if gain <= 1.05:
            return wav
        pcm = array("h", [int(x * gain) for x in pcm])
        if sys.byteorder != "little":
            pcm.byteswap()
        out = io.BytesIO()
        with wave.open(out, "wb") as w:
            w.setparams(params)
            w.writeframes(pcm.tobytes())
        return out.getvalue()
    except Exception:
        return wav


def studio(wav: bytes) -> bytes:
    """The same studio finish as the natural voice (when numpy is available here)."""
    if not config().get("studio_voice", True):
        return wav
    try:
        from . import voicefx
        return voicefx.process_wav(wav)
    except Exception:
        return wav
