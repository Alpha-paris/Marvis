"""Speech recognition: a resident whisper.cpp server, with the CLI as a fallback."""
from __future__ import annotations

import json
import re
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from .settings import DATA, config


def _lib_env(binary: Path) -> dict[str, str]:
    """Let whisper.cpp find its .dylib files next to the binary, wherever the project folder lives."""
    env = dict(os.environ)
    folder = str(Path(binary).resolve().parent)
    for key in ("DYLD_FALLBACK_LIBRARY_PATH", "LD_LIBRARY_PATH"):
        env[key] = folder + (os.pathsep + env[key] if env.get(key) else "")
    return env


_lock = threading.RLock()
_engine: Any = None
_engine_key: tuple[str, str] | None = None
_THREADS = max(2, min(os.cpu_count() or 4, 4))


# whisper.cpp reports languages by name ("english"); the rest of the app uses codes.
WHISPER_LANGUAGES = {
    "english": "en", "chinese": "zh", "german": "de", "spanish": "es", "russian": "ru", "korean": "ko",
    "french": "fr", "japanese": "ja", "portuguese": "pt", "turkish": "tr", "polish": "pl", "catalan": "ca",
    "dutch": "nl", "arabic": "ar", "swedish": "sv", "italian": "it", "indonesian": "id", "hindi": "hi",
    "finnish": "fi", "vietnamese": "vi", "hebrew": "he", "ukrainian": "uk", "greek": "el", "malay": "ms",
    "czech": "cs", "romanian": "ro", "danish": "da", "hungarian": "hu", "tamil": "ta", "norwegian": "nb",
    "thai": "th", "urdu": "ur", "croatian": "hr", "bulgarian": "bg", "lithuanian": "lt", "latin": "la",
    "welsh": "cy", "slovak": "sk", "persian": "fa", "latvian": "lv", "bengali": "bn", "serbian": "sr",
    "azerbaijani": "az", "slovenian": "sl", "estonian": "et", "albanian": "sq", "basque": "eu",
    "galician": "gl", "swahili": "sw", "tagalog": "tl", "irish": "ga", "esperanto": "eo", "kyrgyz": "ky",
    "bosnian": "bs", "macedonian": "mk", "icelandic": "is", "armenian": "hy", "nepali": "ne", "punjabi": "pa",
}


def language_code(label: str) -> str:
    label = (label or "").strip().lower().replace("_", "-")
    if label in WHISPER_LANGUAGES:
        return WHISPER_LANGUAGES[label]
    return label.split("-")[0] if len(label) <= 5 else label


class WhisperServer:
    """whisper.cpp's server kept running with the model loaded in memory."""

    def __init__(self, server: Path, model: Path, threads: int) -> None:
        import socket
        import urllib.request
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}/inference"
        self.process = subprocess.Popen(
            [str(server), "-m", str(model), "-t", str(threads), "--host", "127.0.0.1", "--port", str(port),
             "--tmp-dir", tempfile.gettempdir(), "-nt", "-fa"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=_lib_env(server))
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError("Whisper server stopped while loading its model.")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1):
                    return
            except OSError:
                time.sleep(0.15)
        self.close()
        raise RuntimeError("Whisper server did not start within 90 seconds.")

    def transcribe(self, audio: bytes, language: str = "auto", prompt: str = "") -> tuple[str, str]:
        import urllib.request
        boundary = f"----AIGlasses{time.time_ns()}"
        parts = [f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"speech.wav\"\r\n"
                 "Content-Type: audio/wav\r\n\r\n".encode(), audio, b"\r\n"]
        # Never send detect_language=true: whisper.cpp then ONLY detects the language and returns no text.
        # verbose_json carries both the words and the detected language.
        fields = [("language", language or "auto"), ("response_format", "verbose_json"),
                  ("temperature", "0.0"), ("no_timestamps", "true")]
        if prompt:
            # The recent conversation steers Whisper toward the right words for this topic.
            fields.append(("prompt", prompt[-220:]))
        for name, value in fields:
            parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode())
        parts.append(f"--{boundary}--\r\n".encode())
        request = urllib.request.Request(self.url, data=b"".join(parts), method="POST",
                                         headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        with urllib.request.urlopen(request, timeout=120) as response:
            data = json.loads(response.read().decode("utf-8"))
        text = str(data.get("text") or "").strip()
        if not text and isinstance(data.get("segments"), list):
            text = " ".join(str(s.get("text", "")).strip() for s in data["segments"] if isinstance(s, dict))
        return text, language_code(str(data.get("language") or ""))

    def close(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()


class STTError(Exception):
    def __init__(self, message: str, status: int = 500):
        super().__init__(message)
        self.status = status


def _paths() -> tuple[Path, Path]:
    c = config()
    model = Path(c["whisper_model"]).expanduser()
    # A downloaded ggml-small (or turbo) hears far better than base: use it automatically.
    from . import smartloop
    if smartloop.adapt.get("ears_light"):
        # The Mac is busy: the light model hears 3x faster and leaves memory for the rest.
        light = model.parent / "ggml-base.bin"
        return Path(c["whisper_cli"]).expanduser(), (light if light.is_file() else model)
    if model.name in ("ggml-base.bin", "ggml-base.en.bin"):
        for better in ("ggml-large-v3-turbo-q5_0.bin", "ggml-small.bin"):
            if (model.parent / better).is_file():
                model = model.parent / better
                break
    return Path(c["whisper_cli"]).expanduser(), model


def status() -> dict[str, Any]:
    cli, model = _paths()
    server = cli.with_name("whisper-server")
    return {
        "cli": str(cli), "model": str(model),
        "cli_exists": cli.is_file(), "model_exists": model.is_file(),
        "server_exists": server.is_file(), "resident": _engine is not None,
    }


def _get_engine(cli: Path, model: Path):
    """Keep the Whisper model loaded in memory between phrases."""
    global _engine, _engine_key
    server = cli.with_name("whisper-server")
    if not server.is_file():
        return None
    key = (str(server.resolve()), str(model.resolve()))
    if _engine is not None and _engine_key == key:
        return _engine
    close()
    _engine = WhisperServer(server, model, _THREADS)
    _engine_key = key
    return _engine


def close() -> None:
    global _engine, _engine_key
    with _lock:
        engine, _engine, _engine_key = _engine, None, None
        if engine:
            try:
                engine.close()
            except Exception:
                pass


def warm() -> bool:
    cli, model = _paths()
    if not (cli.is_file() and model.is_file()):
        return False
    with _lock:
        return _get_engine(cli, model) is not None


def transcribe(audio: bytes, language: str = "auto", prompt: str = "") -> tuple[str, str]:
    """Return (text, detected_language). Raises STTError with an HTTP-ish status."""
    cli, model = _paths()
    if not cli.is_file() or not os.access(cli, os.X_OK):
        raise STTError("Whisper is missing. Check its path on the Engines page.", 503)
    if not model.is_file():
        raise STTError("The Whisper model file is missing. Check its path on the Engines page.", 503)
    if len(audio) < 44 or audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
        raise STTError("Audio must be a WAV recording.", 400)

    if cli.with_name("whisper-server").is_file():
        try:
            with _lock:
                engine = _get_engine(cli, model)
                text, detected = engine.transcribe(audio, language or "auto", prompt)
            from . import teach
            return teach.apply_fixes(_clean(text)), language_code(detected)
        except Exception as exc:
            print(f"[whisper] resident engine failed, using CLI: {exc}", flush=True)
            close()
    return _transcribe_cli(cli, model, audio, language)


_NOISE = {"[blank_audio]", "(silence)", "[silence]", "[music]", "(music)", "you", "[inaudible]"}


def _clean(text: str) -> str:
    """Drop Whisper's sound tags ("[CLICK]", "(applause)", "*music*") and silence hallucinations."""
    text = " ".join((text or "").split())
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|♪+", " ", text)
    text = " ".join(text.split()).strip(" .,-")
    return "" if not text or text.lower() in _NOISE or len(text) < 2 else text


# What Whisper "hears" in silence, breathing or the echo of a voice (learned from subtitles on the web).
PHANTOMS = {
    "thank you", "thank you very much", "thank you so much", "thanks", "thanks for watching", "thank you for watching",
    "thanks for listening", "bye", "bye bye", "goodbye", "you", "okay", "ok", "hmm", "mm", "uh", "oh", "so", "yeah",
    "please subscribe", "subscribe", "like and subscribe", "see you next time", "the end",
    "merci", "merci beaucoup", "merci d'avoir regardé", "merci de votre attention", "au revoir", "à bientôt",
    "sous-titres réalisés par la communauté d'amara.org", "sous-titrage st' 501", "sous-titrage société radio-canada",
    "شكرا", "شكرا لكم", "شكرا على المشاهدة", "اشتركوا في القناة", "مع السلامة",
}
_GHOST = re.compile(r"amara\.org|subscribe|abonnez|sous-titr|subtitles by|transcribed by|www\.|\.com\b", re.I)


# Short answers that are real when Marvis has just asked a question ("yeah", "okay", "no", "thanks").
ANSWERS = {"yes", "yeah", "yep", "yup", "no", "nope", "okay", "ok", "sure", "right", "exactly", "maybe", "thanks", "thank you",
           "oui", "non", "ouais", "merci", "wakha", "iyeh", "la", "safi", "اه", "لا", "واخا"}


def phantom(text: str, seconds: float, since_reply_ms: int = 99999, expecting: bool = False, last_word: str = "") -> bool:
    """True when this transcript is almost certainly not something the user said.
    expecting: Marvis's last reply was a question, so a short answer is real (only its echo is not)."""
    t = re.sub(r"[^\w\s'\u0600-\u06FF-]", "", (text or "").lower()).strip()
    if not t:
        return True
    if _GHOST.search(text or ""):
        return True
    if expecting and t in ANSWERS and t != (last_word or "").lower().strip(" ?!.,"):
        return False
    if t in PHANTOMS and (seconds < 1.6 or since_reply_ms < 4000):
        return True
    # One tiny word right after the reply is nearly always the echo of the last word spoken.
    return since_reply_ms < 2500 and len(t.split()) <= 1 and len(t) <= 4


def _transcribe_cli(cli: Path, model: Path, audio: bytes, language: str) -> tuple[str, str]:
    audio_path = json_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", dir=DATA, delete=False) as f:
            audio_path = Path(f.name)
            f.write(audio)
        prefix = audio_path.with_suffix("")
        json_path = Path(str(prefix) + ".json")
        cmd = [str(cli), "-m", str(model), "-f", str(audio_path), "-l", language or "auto",
               "-nt", "-np", "-oj", "-of", str(prefix), "-bo", "2", "-t", str(_THREADS)]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False, env=_lib_env(cli))
        if result.returncode:
            tail = result.stderr.strip().splitlines()
            raise STTError("Whisper could not transcribe this recording." + (" " + tail[-1] if tail else ""), 500)
        text = " ".join(l.strip() for l in result.stdout.splitlines() if l.strip())
        detected = ""
        if json_path.is_file():
            try:
                data = json.loads(json_path.read_text())
                text = " ".join(s.get("text", "").strip() for s in data.get("transcription", [])) or text
                detected = data.get("result", {}).get("language", "")
            except (OSError, ValueError, AttributeError):
                pass
        return _clean(text), language_code(detected)
    except subprocess.TimeoutExpired as exc:
        raise STTError("Transcription timed out. Try a shorter phrase or a smaller Whisper model.", 504) from exc
    except OSError as exc:
        raise STTError(f"Could not start Whisper: {exc}", 500) from exc
    finally:
        for p in (audio_path, json_path):
            if p:
                p.unlink(missing_ok=True)


def timed_transcribe(audio: bytes, language: str = "auto", prompt: str = "") -> tuple[str, str, int]:
    started = time.perf_counter()
    text, lang = transcribe(audio, language, prompt)
    return text, lang, int((time.perf_counter() - started) * 1000)
