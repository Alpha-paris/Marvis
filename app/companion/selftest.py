"""Self-test with the user's real recorded voice: the same path as speaking to Marvis, timed step by step.

Mic cut (voice detector) -> Whisper -> brain (first sentence) -> voice (first sentence).
Runs after start-up and whenever logs/selftest.request appears. Results: logs/selftest.json and [selftest] log lines.
"""
from __future__ import annotations

import io
import json
import threading
import time
import wave
from array import array
from pathlib import Path
from typing import Any

from .settings import DATA, PROJECT_ROOT, config

REQUEST = PROJECT_ROOT / "logs" / "selftest.request"
RESULT = PROJECT_ROOT / "logs" / "selftest.json"
_running = threading.Lock()


def _samples(limit: int = 3) -> list[tuple[Path, str]]:
    folder = DATA / "voice_samples"
    try:
        index = json.loads((folder / "index.json").read_text())
    except Exception:
        index = []
    out = []
    for item in index:
        f = folder / str(item.get("file", ""))
        words = str(item.get("text", ""))
        if f.is_file() and 1.5 <= float(item.get("seconds", 0)) <= 6 and not any(w in words.lower() for w in ("fuck", "stupid", "racist")):
            out.append((f, words))
    return out[:limit]


def _pcm16k(path: Path) -> bytes:
    with wave.open(str(path)) as w:
        rate, ch, width, raw = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.readframes(w.getnframes())
    if width != 2:
        raise ValueError("16-bit WAV expected")
    pcm = array("h", raw)
    if ch > 1:
        pcm = array("h", pcm[::ch])
    if rate != 16000:
        step = rate / 16000
        pcm = array("h", (pcm[int(i * step)] for i in range(int(len(pcm) / step))))
    return pcm.tobytes()


def run_one(path: Path, expected: str) -> dict[str, Any]:
    from . import llm, speech, stt
    from .speaker_mode import FRAME, Segmenter, to_wav
    r: dict[str, Any] = {"sample": path.name, "expected": expected}
    voice = _pcm16k(path)
    silence = bytes(FRAME * 2)
    frames = [silence] * 30 + [voice[i:i + FRAME * 2].ljust(FRAME * 2, b"\0") for i in range(0, len(voice), FRAME * 2)] \
        + [silence] * 60
    seg = Segmenter(start_ms=90, end_ms=550)
    voice_end = 30 + len(voice) // (FRAME * 2)
    cut, pcm = None, None
    for n, frame in enumerate(frames):
        pcm = seg.feed(frame)
        if pcm:
            cut = n
            break
    if not pcm:
        r["error"] = "the voice detector did not catch the sentence"
        return r
    r["endpoint_ms"] = max(0, (cut - voice_end) * 30)
    t = time.perf_counter()
    text, lang, ms = stt.timed_transcribe(to_wav(pcm), str(config().get("stt_language") or "auto"), "")
    r["heard"], r["stt_ms"] = text, ms
    if not text:
        r["error"] = "Whisper returned nothing"
        return r
    t = time.perf_counter()
    first = None
    answer = ""
    for ev in llm.answer_stream(text, []):
        if ev.get("type") == "sentence" and first is None:
            first = ev.get("text", "")
            r["brain_first_sentence_ms"] = int((time.perf_counter() - t) * 1000)
        if ev.get("type") == "delta":
            answer += ev.get("text", "")
        if ev.get("type") == "done":
            r["model"] = ev.get("model", "")
            break
    r["answer"] = answer.strip()[:200]
    if first:
        t = time.perf_counter()
        speech.synthesize(first, "en")
        r["voice_first_sentence_ms"] = int((time.perf_counter() - t) * 1000)
    r["you_stop_to_voice_ms"] = sum(int(r.get(k) or 0) for k in
                                    ("endpoint_ms", "stt_ms", "brain_first_sentence_ms", "voice_first_sentence_ms"))
    return r


def run() -> dict[str, Any]:
    if not _running.acquire(blocking=False):
        return {"ok": False, "error": "already running"}
    try:
        results = []
        for path, words in _samples():
            try:
                results.append(run_one(path, words))
            except Exception as exc:
                results.append({"sample": path.name, "error": str(exc)[:200]})
        report = {"ok": True, "at": time.strftime("%Y-%m-%d %H:%M:%S"), "model": config().get("ollama_model"),
                  "results": results}
        RESULT.write_text(json.dumps(report, indent=1, ensure_ascii=False))
        for x in results:
            print(f"[selftest] {x.get('sample')}: heard {x.get('heard')!r} · cut {x.get('endpoint_ms')} ms · "
                  f"ears {x.get('stt_ms')} ms · brain {x.get('brain_first_sentence_ms')} ms · "
                  f"voice {x.get('voice_first_sentence_ms')} ms · TOTAL {x.get('you_stop_to_voice_ms')} ms"
                  + (f" · ERROR {x['error']}" if x.get("error") else ""), flush=True)
        return report
    finally:
        _running.release()


def watch(first_delay: float = 20) -> None:
    """Run once after start-up, then each time logs/selftest.request is created."""
    def loop() -> None:
        time.sleep(first_delay)
        try:
            run()
        except Exception as exc:
            print(f"[selftest] failed: {exc}", flush=True)
        while True:
            time.sleep(3)
            if REQUEST.exists():
                try:
                    REQUEST.unlink()
                except OSError:
                    pass
                try:
                    run()
                except Exception as exc:
                    print(f"[selftest] failed: {exc}", flush=True)
    threading.Thread(target=loop, name="selftest", daemon=True).start()


# ------------------------------------------------------------------ new code loads by itself
BUSY = {"at": 0.0}      # last time Marvis was hearing or answering (server.py updates it)


def _code_stamp() -> float:
    folder = Path(__file__).resolve().parent
    return max((f.stat().st_mtime for f in folder.glob("*.py")), default=0.0)


def auto_reload(check_every: float = 5, quiet_s: float = 25) -> None:
    """When the app's Python code changes, restart the server by itself once nobody is talking:
    no more double-clicking a restart file after each improvement. The page reconnects on its own."""
    import os
    import subprocess
    import sys
    seen = {"stamp": _code_stamp()}

    def loop() -> None:
        while True:
            time.sleep(check_every)
            try:
                if _code_stamp() <= seen["stamp"] + 0.5:
                    continue
                time.sleep(3)                                   # let a multi-file save finish
                while time.time() - BUSY["at"] < quiet_s:
                    time.sleep(2)
                print("[reload] new code found: restarting Marvis's server", flush=True)
                subprocess.run(["pkill", "-TERM", "-P", str(os.getpid())], check=False)   # whisper / voice helpers
                time.sleep(0.5)
                os.execv(sys.executable, list(getattr(sys, "orig_argv", [sys.executable, *sys.argv])))
            except Exception as exc:
                print(f"[reload] skipped: {exc}", flush=True)
                seen["stamp"] = _code_stamp()
    threading.Thread(target=loop, name="auto-reload", daemon=True).start()
