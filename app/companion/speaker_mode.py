"""Hands-free mode: Marvis works without the app open, like a smart speaker.

It listens on a microphone of this Mac (built-in, AirPods, glasses, a USB/Bluetooth speakerphone),
waits for its name ("Marvis, what's the weather?"), and answers out loud on the chosen speaker.
After an answer you can keep talking for a few seconds without saying the name again.

Everything runs on this Mac: the same ears, brain and voice as the app (it calls the app's own
/api/converse). Audio goes through `sounddevice` (installed automatically the first time).
"""
from __future__ import annotations

import io
import json
import math
import re
import subprocess
import sys
import threading
import time
import urllib.request
import wave
from array import array
from typing import Any

from .settings import config

RATE = 16000
FRAME = 480                       # 30 ms
FOLLOW_S = 8                      # after an answer, talk again without the name
WAKE = re.compile(r"^\W*(?:(?:hey|hi|ok|okay|dis|eh|ya|salut|salam)\W+)?"
                  r"(?:marvis|marvys|marvi|mavis|marvin|marvel|marfis|travis|jarvis|mervis|ماڤيس|مارفيس)\b\W*", re.I)

_lock = threading.Lock()
_state: dict[str, Any] = {"running": False, "status": "off", "heard": "", "said": "", "error": "",
                          "installing": False, "input": "", "output": ""}
_stop = threading.Event()
_thread: threading.Thread | None = None
PORT = 8765


# ------------------------------------------------------------------ audio library
def available() -> bool:
    try:
        import sounddevice  # noqa: F401
        return True
    except Exception:
        return False


def install() -> None:
    """pip install sounddevice into the app's own Python (once, in the background)."""
    if _state["installing"] or available():
        return
    _state.update(installing=True, status="installing audio support…")

    def run() -> None:
        try:
            out = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "sounddevice"],
                                 capture_output=True, text=True, timeout=300)
            if out.returncode != 0:
                _state["error"] = (out.stderr or "pip failed")[-300:]
        except Exception as exc:
            _state["error"] = str(exc)
        _state["installing"] = False
        if available() and config().get("speaker_mode"):
            start()
        elif not available():
            _state["status"] = "audio support could not be installed"

    threading.Thread(target=run, name="install-sounddevice", daemon=True).start()


def devices() -> dict[str, list[str]]:
    if not available():
        return {"inputs": [], "outputs": []}
    import sounddevice as sd
    ins, outs = [], []
    try:
        for d in sd.query_devices():
            name = d.get("name", "")
            if d.get("max_input_channels", 0) > 0 and name not in ins:
                ins.append(name)
            if d.get("max_output_channels", 0) > 0 and name not in outs:
                outs.append(name)
    except Exception:
        pass
    return {"inputs": ins, "outputs": outs}


def _device(name: str, kind: str):
    """Index of the device whose name contains `name` (None = the Mac's default)."""
    if not name:
        return None
    import sounddevice as sd
    want = name.lower()
    key = "max_input_channels" if kind == "input" else "max_output_channels"
    for i, d in enumerate(sd.query_devices()):
        if d.get(key, 0) > 0 and (want in d.get("name", "").lower() or d.get("name", "").lower() in want):
            return i
    return None


# ------------------------------------------------------------------ hearing: voice activity
class Segmenter:
    """Cuts the microphone stream into utterances: starts on ~120 ms of voice, ends after ~700 ms of quiet."""

    def __init__(self, start_ms: int = 120, end_ms: int = 700, max_ms: int = 15000, min_ms: int = 450) -> None:
        self.start_ms, self.end_ms, self.max_ms, self.min_ms = start_ms, end_ms, max_ms, min_ms
        self.noise = 300.0
        self.reset()

    def reset(self) -> None:
        self.pre: list[bytes] = []
        self.frames: list[bytes] = []
        self.loud = self.quiet = self.voiced = 0
        self.active = False

    @staticmethod
    def level(frame: bytes) -> float:
        pcm = array("h", frame)
        return math.sqrt(sum(x * x for x in pcm) / max(1, len(pcm)))

    def feed(self, frame: bytes) -> bytes | None:
        ms = len(frame) / 2 / RATE * 1000
        lvl = self.level(frame)
        threshold = max(450.0, self.noise * 3.0)
        loud = lvl >= threshold
        if not self.active:
            if not loud:
                self.noise = self.noise * 0.97 + lvl * 0.03
            self.pre = (self.pre + [frame])[-12:]          # ~360 ms before the voice starts
            self.loud = self.loud + ms if loud else 0
            if self.loud >= self.start_ms:
                self.active, self.frames, self.quiet, self.voiced = True, list(self.pre), 0, self.loud
            return None
        self.frames.append(frame)
        if loud:
            self.voiced += ms
            self.quiet = 0
        else:
            self.quiet += ms
        total = len(self.frames) * ms
        if self.quiet >= self.end_ms or total >= self.max_ms:
            voiced, frames = self.voiced, self.frames
            self.reset()
            if voiced < self.min_ms:
                return None
            keep = max(1, len(frames) - int(max(0, self.quiet - 200) / ms))
            return b"".join(frames[:keep])
        return None


def to_wav(pcm: bytes, rate: int = RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def wake(text: str) -> tuple[bool, str]:
    """('Marvis, what time is it?') -> (True, 'what time is it?')"""
    m = WAKE.match(text or "")
    if not m:
        return False, text
    return True, text[m.end():].strip()


# ------------------------------------------------------------------ speaking
def _play(wav: bytes, out_dev) -> None:
    import sounddevice as sd
    with wave.open(io.BytesIO(wav)) as r:
        rate, ch, data = r.getframerate(), r.getnchannels(), r.readframes(r.getnframes())
    with wave.open(io.BytesIO(wav)) as r:
        width = r.getsampwidth()
    dtype = {1: "uint8", 2: "int16", 3: "int24", 4: "int32"}.get(width, "int16")
    with sd.RawOutputStream(samplerate=rate, channels=ch, dtype=dtype, device=out_dev) as stream:
        stream.write(data)


def _chime(out_dev) -> None:
    rate = 24000
    pcm = array("h")
    for i, f in enumerate((880, 1320)):
        for n in range(int(rate * 0.09)):
            env = min(1, n / 200) * max(0.0, 1 - n / (rate * 0.09))
            pcm.append(int(9000 * env * math.sin(2 * math.pi * f * n / rate)))
    try:
        _play(to_wav(pcm.tobytes(), rate), out_dev)
    except Exception:
        pass


def _say_all(sentences, out_dev) -> str:
    """Render each sentence while the previous one plays (no gaps)."""
    from . import speech
    import queue
    q: "queue.Queue[bytes | None]" = queue.Queue(maxsize=3)
    spoken: list[str] = []

    def render() -> None:
        try:
            for text in sentences:
                spoken.append(text)
                try:
                    q.put(speech.synthesize(text, None))
                except Exception as exc:
                    print(f"[speaker] voice: {exc}", flush=True)
        finally:
            q.put(None)

    threading.Thread(target=render, daemon=True).start()
    while (wav := q.get()) is not None:
        if _stop.is_set():
            break
        try:
            _play(wav, out_dev)
        except Exception as exc:
            print(f"[speaker] play: {exc}", flush=True)
    return " ".join(spoken)


def _ask(question: str, history: list[dict]) -> Any:
    """Stream the app's own answer, yielding each sentence as soon as it is ready."""
    body = json.dumps({"text": question, "history": history[-8:]}).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/api/converse", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        for raw in r:
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            if ev.get("type") == "sentence" and ev.get("text"):
                yield ev["text"]
            elif ev.get("type") == "error" and ev.get("error") and not ev.get("soft"):
                yield ev["error"]


# ------------------------------------------------------------------ the loop
def _run() -> None:
    import sounddevice as sd
    from . import stt
    c = config()
    in_dev, out_dev = _device(c.get("sm_input", ""), "input"), _device(c.get("sm_output", ""), "output")
    _state.update(running=True, error="", input=c.get("sm_input") or "Mac default", output=c.get("sm_output") or "Mac default")
    seg = Segmenter()
    history: list[dict] = []
    follow_until = 0.0
    last_reply = 0.0
    name = (c.get("assistant_name") or "Marvis").strip()
    try:
        with sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=FRAME, device=in_dev) as mic:
            _state["status"] = f"listening — say “{name}, …”"
            while not _stop.is_set():
                frame, _ = mic.read(FRAME)
                pcm = seg.feed(bytes(frame))
                if pcm is None:
                    continue
                seconds = len(pcm) / 2 / RATE
                if time.time() > follow_until and seconds > 9:
                    continue        # long chatter in the room, not a command
                try:
                    text, _lang, _ms = stt.timed_transcribe(to_wav(pcm), "auto", name)
                except Exception as exc:
                    print(f"[speaker] ears: {exc}", flush=True)
                    continue
                since = int((time.time() - last_reply) * 1000) if last_reply else 99999
                if not text or stt.phantom(text, seconds, since):
                    continue
                called, question = wake(text)
                if not called and time.time() > follow_until:
                    continue        # not for Marvis
                if called and not question:
                    _chime(out_dev)
                    follow_until = time.time() + FOLLOW_S
                    _state["status"] = "yes? go ahead"
                    continue
                _state.update(heard=question, status="thinking…")
                try:
                    said = _say_all(_ask(question, history), out_dev)
                except Exception as exc:
                    said = ""
                    _state["error"] = str(exc)[:200]
                history += [{"role": "user", "content": question}, {"role": "assistant", "content": said}]
                history = history[-12:]
                _state.update(said=said, status=f"listening — say “{name}, …” (or just keep talking)")
                # Drop what the mic heard while Marvis was talking (its own voice), then listen again.
                try:
                    while mic.read_available >= FRAME:
                        mic.read(FRAME)
                except Exception:
                    pass
                seg.reset()
                last_reply = time.time()
                follow_until = last_reply + FOLLOW_S
    except Exception as exc:
        _state["error"] = str(exc)[:300]
        print(f"[speaker] stopped: {exc}", flush=True)
    finally:
        _state.update(running=False, status="off" if _stop.is_set() else "stopped — see error")


def start() -> tuple[bool, str]:
    global _thread
    if not available():
        install()
        return True, "Installing audio support (about a minute)…"
    with _lock:
        if _thread and _thread.is_alive():
            return True, "Already listening."
        _stop.clear()
        _thread = threading.Thread(target=_run, name="speaker-mode", daemon=True)
        _thread.start()
    return True, "Hands-free mode on."


def stop() -> None:
    _stop.set()


def status() -> dict[str, Any]:
    return {**_state, "available": available(), "enabled": bool(config().get("speaker_mode")),
            "devices": devices() if available() else {"inputs": [], "outputs": []}}


# ------------------------------------------------------------------ one question through the Mac's own microphone
# Used by the app when its window cannot open the microphone itself (for example inside Marvis.app):
# the Mac records here, cuts the question with the same voice detector, and the app sends it to /api/converse.
_listen_stop = threading.Event()
_listening = threading.Lock()


def listen_check() -> dict[str, Any]:
    if not available():
        install()
        return {"ok": False, "error": "Getting the Mac microphone ready (one time, about a minute). Tap again soon."}
    if _state.get("running"):
        return {"ok": False, "error": "Hands-free mode is already using the microphone."}
    return {"ok": True}


_owner = {"page": ""}     # the Marvis window that has the microphone; any other window is told to stop


class _Sub:
    def __init__(self, page: str) -> None:
        import queue
        self.q: Any = queue.Queue()
        self.page = page
        self.stopped = False


# One microphone stream for the whole app, opened once and kept open (macOS audio dislikes being reopened
# again and again). Windows subscribe to it; while nobody listens (Marvis is talking), the sound is thrown away.
_cap: dict[str, Any] = {"thread": None, "subs": [], "last_sub": 0.0}
_cap_lock = threading.Lock()
IDLE_CLOSE_S = 25.0               # nobody listening this long: close the microphone (the orange dot goes away)


_echo = {"until": 0.0}


def speaking_for(seconds: float) -> None:
    """Marvis's voice is about to play for this long (sentences queue one after another):
    the microphone ignores everything until it ends, so he never answers his own voice."""
    now = time.time()
    _echo["until"] = max(_echo["until"], now) + max(0.0, seconds) + 0.15


def quiet_now() -> None:
    """The reply was stopped (you interrupted, or it was cancelled): listen again at once."""
    _echo["until"] = 0.0


def _deliver(event: dict[str, Any]) -> None:
    with _cap_lock:
        subs = list(_cap["subs"])
    for sub in subs:
        if not _owner["page"] or sub.page == _owner["page"]:
            sub.q.put(event)


def _capture() -> None:
    import base64
    import sounddevice as sd
    c = config()
    dev = _device(c.get("audio_in_name") or c.get("sm_input", ""), "input")
    failures = 0
    while True:
        try:
            seg = Segmenter(start_ms=90, end_ms=720)   # 0.72 s: lets you pause mid-sentence without being cut
            with sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=FRAME, device=dev) as mic:
                failures, last, started = 0, 0.0, False
                while True:
                    frame = bytes(mic.read(FRAME)[0])
                    now = time.time()
                    with _cap_lock:
                        listening = bool(_cap["subs"])
                        if listening:
                            _cap["last_sub"] = now
                        idle = now - _cap["last_sub"]
                    if now < _echo["until"] + 0.35:      # his own voice is playing (plus the room's echo tail)
                        listening = False
                        with _cap_lock:
                            _cap["last_sub"] = now
                    if not listening:
                        if seg.active or started:
                            seg.reset(); started = False
                        if idle > IDLE_CLOSE_S:
                            with _cap_lock:
                                if not _cap["subs"]:
                                    _cap["thread"] = None
                                    return
                        continue
                    if now - last >= 0.1:
                        last = now
                        _deliver({"type": "level", "v": round(min(1.0, Segmenter.level(frame) / max(1500.0, seg.noise * 10)), 3)})
                    pcm = seg.feed(frame)
                    if seg.active and not started:
                        started = True
                        _deliver({"type": "start"})
                    if pcm:
                        started = False
                        _deliver({"type": "audio", "wav": base64.b64encode(to_wav(pcm)).decode()})
                    elif started and not seg.active:
                        started = False                # too short (a click, a cough): keep listening
                        _deliver({"type": "discard"})
        except Exception as exc:
            failures += 1
            print(f"[mic] {exc} (try {failures})", flush=True)
            if failures >= 6:
                _deliver({"type": "error", "error": f"Mac microphone: {exc}"[:200]})
                with _cap_lock:
                    _cap["thread"] = None
                return
            time.sleep(0.8)                            # macOS audio hiccup: open it again


def listen_events(wait_s: float = 12.0, page: str = "", claim: bool = False):
    """NDJSON events: level (0–1, ~10 per second), start (voice heard), then audio (base64 WAV) or timeout."""
    if claim and page:
        _owner["page"] = page
    if _owner["page"] and page != _owner["page"]:
        yield {"type": "error", "error": "Marvis is listening in another window.", "taken": True}
        return
    check = listen_check()
    if not check["ok"]:
        yield {"type": "error", "error": check["error"]}
        return
    import queue
    sub = _Sub(page)
    with _cap_lock:
        _cap["subs"].append(sub)
        _cap["last_sub"] = time.time()
        if _cap["thread"] is None or not _cap["thread"].is_alive():
            _cap["thread"] = threading.Thread(target=_capture, name="mac-mic", daemon=True)
            _cap["thread"].start()
    began, speaking = time.time(), False
    try:
        while not sub.stopped:
            try:
                event = sub.q.get(timeout=0.2)
            except queue.Empty:
                event = None
            if event:
                if event["type"] == "start":
                    speaking = True
                elif event["type"] == "discard":
                    speaking = False
                yield event
                if event["type"] in ("audio", "error"):
                    return
            if not speaking and time.time() - began > wait_s:
                yield {"type": "timeout"}
                return
    finally:
        with _cap_lock:
            if sub in _cap["subs"]:
                _cap["subs"].remove(sub)


def listen_stop() -> None:
    with _cap_lock:
        for sub in _cap["subs"]:
            sub.stopped = True
        _cap["subs"].clear()
