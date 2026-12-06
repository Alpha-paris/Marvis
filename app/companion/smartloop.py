"""The smart loop: Marvis watches itself, heals itself and tunes itself while it runs.

Every 45 seconds it checks each part — brain (Ollama or cloud), ears (Whisper), voice (Kokoro),
internet, memory — and quietly repairs what broke: a crashed voice is restarted, an unloaded model
is loaded again, a dead Whisper is woken up. It also measures every turn (time to hear, think, speak)
and adapts: when the local brain gets slow it keeps less history so replies start sooner; when the
voice is slower than speech it shortens the first spoken piece.
"""
from __future__ import annotations

import collections
import statistics
import threading
import time
from typing import Any

from .settings import config

_lock = threading.Lock()
_samples: dict[str, collections.deque] = collections.defaultdict(lambda: collections.deque(maxlen=12))
_events: collections.deque = collections.deque(maxlen=20)       # what the loop did, newest last
_state: dict[str, Any] = {"started": False, "ticks": 0, "last": 0.0, "parts": {}}
# Tuning the rest of the app reads (llm.py, the voice page).
adapt: dict[str, Any] = {"history": None, "first_chunk": 20, "brain_slow": False, "voice_slow": False,
                         "voice_light": False, "ears_light": False, "mem_free": None}
_light_since = 0.0
_voice_retry_at = 0.0


# ------------------------------------------------------------------ measuring
def observe(timing: dict[str, Any] | None, model: str = "") -> None:
    """Called after every answer with its timing."""
    if not timing:
        return
    with _lock:
        for key in ("stt_ms", "first_token_ms", "total_ms", "web_ms"):
            v = timing.get(key)
            if isinstance(v, (int, float)) and v > 0:
                if key == "first_token_ms" and model in ("instant", "instant command", "online"):
                    continue
                _samples[key].append(int(v))
        if model and model not in ("instant", "instant command", "online"):
            _samples["brain_first"].append(int(timing.get("first_token_ms") or 0))


def observe_voice(ms: int, chars: int, ok: bool = True) -> None:
    """Called by /api/tts: how long one sentence took to render."""
    with _lock:
        if ok:
            _samples["tts_ms"].append(int(ms))
            # Speech runs at ~14 characters a second; above 1.0 the voice is slower than talking.
            _samples["voice_rtf"].append(round(ms / 1000 / max(0.4, chars / 14), 2))
        else:
            _samples["tts_fail"].append(1)


def _avg(key: str, last: int = 6) -> float | None:
    with _lock:
        values = list(_samples.get(key, []))[-last:]
    return statistics.median(values) if values else None


def _note(text: str) -> None:
    with _lock:
        _events.append({"at": time.strftime("%H:%M"), "text": text})
    print(f"[loop] {text}", flush=True)


# ------------------------------------------------------------------ one round
def tick() -> dict[str, Any]:
    from . import llm, stt, web
    parts: dict[str, Any] = {}
    c = config()

    # Internet
    online = web.online() if c.get("online_mode", True) else False
    parts["internet"] = {"ok": True, "say": "online" if online else "offline — everything still works"}

    # Brain
    try:
        from .server import cloud_brain_active
        cloud_on = cloud_brain_active()
    except Exception:
        cloud_on = False
    if cloud_on:
        parts["brain"] = {"ok": True, "say": "cloud brain"}
    else:
        model = c.get("ollama_model", "")
        up = llm.ollama_up()
        if not up:
            _note("Ollama was off: starting it")
            up = llm.start_ollama()
        loaded = False
        if up:
            running = [m.get("name", "") for m in llm.running()]
            loaded = any(r == model or r.split(":")[0] == model.split(":")[0] for r in running)
            if not loaded and llm.models() is not None and any(
                    m.get("name") == model or m.get("name", "").split(":")[0] == model.split(":")[0] for m in llm.models() or []):
                _note(f"{model} was pushed out of memory: loading it again")
                loaded = llm.preload(model)
        parts["brain"] = {"ok": bool(up and loaded), "say": model if loaded else ("loading" if up else "Ollama off")}

    # Ears (Whisper kept in memory)
    try:
        st = stt.status()
        if st["cli_exists"] and st["model_exists"] and st["server_exists"] and not st["resident"]:
            _note("Whisper was not loaded: waking it")
            stt.warm()
            st = stt.status()
        parts["ears"] = {"ok": bool(st["cli_exists"] and st["model_exists"]), "say": "ready" if st["resident"] else "on demand"}
    except Exception as exc:
        parts["ears"] = {"ok": False, "say": str(exc)[:80]}

    # Voice (Kokoro)
    if c.get("tts_engine") == "kokoro" and adapt["voice_light"]:
        parts["voice"] = {"ok": True, "say": "fast Mac voice (memory saver)"}
    elif c.get("tts_engine") == "kokoro":
        parts["voice"] = _check_voice()
    else:
        parts["voice"] = {"ok": True, "say": c.get("tts_engine", "browser")}

    # Memory pressure on the Mac
    try:
        from .server import memory_free_percent
        free = memory_free_percent()
        adapt["mem_free"] = free
        if free is not None:
            parts["memory"] = {"ok": free >= 10, "say": f"{free}% free"}
            if free < 10:
                _note(f"memory is tight ({free}% free): replies may slow down")
            _lighter_brain(c, free)
    except Exception:
        pass

    _tune(cloud_on)
    with _lock:
        _state["parts"] = parts
        _state["ticks"] += 1
        _state["last"] = time.time()
    return parts


LIGHT = "qwen3.5:2b"     # half the memory of the 4b, answers about twice as fast


def _lighter_brain(c: dict[str, Any], free: int) -> None:
    """When the Mac is short of memory, download the light brain once in the background, then switch to it."""
    if not c.get("auto_light_model", True) or free >= 15:
        return
    from . import llm, modelhub
    from .settings import save_config
    model = str(c.get("ollama_model", ""))
    if model == LIGHT:
        from . import llm as _l
        _l.unload_others(LIGHT)                           # never two brains in memory
        return
    if not model.startswith("qwen"):
        return
    names = [m.get("name", "") for m in (llm.models() or [])]
    if not names:
        return                                            # Ollama is not running right now
    if LIGHT in names:
        new = dict(c); new["ollama_model"] = LIGHT
        save_config(new)
        _note(f"memory is tight: switched to the light brain {LIGHT}")
        llm.unload(model)                                 # free the big brain's memory
        llm.preload(LIGHT)
    elif not modelhub._pull.get("running") and not modelhub._pull.get("error"):
        ok, _ = modelhub.start_pull(LIGHT)
        if ok:
            _note(f"memory is tight: downloading the light brain {LIGHT} in the background")


def _check_voice() -> dict[str, Any]:
    global _voice_retry_at
    from . import kokoro
    if not kokoro.installed():
        return {"ok": False, "say": "Kokoro not installed (Mac voice used)"}
    if kokoro._failed:
        if time.time() >= _voice_retry_at:
            _voice_retry_at = time.time() + 300
            _note("the natural voice had failed: trying again")
            kokoro._failed = None
            if kokoro.warm():
                _note("natural voice is back")
                return {"ok": True, "say": "natural voice"}
        return {"ok": False, "say": "Mac voice (natural voice failed)"}
    if kokoro.use_light_model(adapt.get("mem_free")):
        _note("switching the natural voice to its light model (less memory, faster)")
        kokoro.warm()
    proc = kokoro._proc
    if proc is None or proc.poll() is not None:
        _note("the natural voice had stopped: restarting it")
        ok = kokoro.warm()
        return {"ok": ok, "say": "natural voice" if ok else "restarting"}
    with _lock:
        fails = len(_samples.get("tts_fail", []))
        _samples["tts_fail"].clear()
    if fails >= 3:
        _note("the voice failed several times: restarting it")
        kokoro.close()
        kokoro.warm()
    return {"ok": True, "say": "natural voice"}


def _tune(cloud_on: bool) -> None:
    """Adapt to how this Mac is doing right now."""
    global _light_since
    free = adapt.get("mem_free")
    # Voice: when the natural voice is far slower than speech or memory is nearly full, switch to the
    # Mac's own voice (instant, uses no memory) and free the ~1 GB the natural voice holds.
    rtf_now = _avg("voice_rtf", 4)
    if False and rtf_now and (     # one natural voice only: never swap to the robotic Mac voice
            rtf_now > 1.6 or (free is not None and free < 15 and rtf_now > 0.9)):
        adapt["voice_light"] = True
        _light_since = time.time()
        with _lock:
            _samples["voice_rtf"].clear()
        try:
            from . import kokoro
            kokoro.close()
        except Exception:
            pass
        _note("the natural voice was too slow on this Mac right now: using the fast Mac voice and freeing memory")
    elif adapt["voice_light"] and free is not None and free >= 30 and time.time() - _light_since > 600:
        adapt["voice_light"] = False
        _note("memory is free again: natural voice back")
    # Ears: when hearing takes more than 2.5 s, use the lighter Whisper model (3x faster, less memory).
    ears = _avg("stt_ms", 4)
    if not adapt["ears_light"] and ears and ears > 2500:
        adapt["ears_light"] = True
        with _lock:
            _samples["stt_ms"].clear()
        try:
            from . import stt
            stt.close()
            stt.warm()
        except Exception:
            pass
        _note("hearing was slow: switched to the lighter, faster Whisper model")
    first = _avg("brain_first", 5)
    slow = bool(first and first > 3500 and not cloud_on)
    if slow != adapt["brain_slow"]:
        adapt["brain_slow"] = slow
        adapt["history"] = 4 if slow else None
        _note("the brain is slow: keeping a shorter memory of the chat so replies start sooner" if slow
              else "the brain is fast again: full chat memory restored")
    rtf = _avg("voice_rtf", 6)
    vslow = bool(rtf and rtf > 0.9)
    if vslow != adapt["voice_slow"]:
        adapt["voice_slow"] = vslow
        adapt["first_chunk"] = 14 if vslow else 20
        _note("the voice is slower than speech: speaking in shorter pieces" if vslow else "the voice is fast again")


# ------------------------------------------------------------------ loop and status
def start(interval: float = 45) -> None:
    if _state["started"]:
        return
    _state["started"] = True

    def run() -> None:
        time.sleep(30)          # let the warm-up finish first
        while True:
            try:
                tick()
            except Exception as exc:
                print(f"[loop] check failed: {exc}", flush=True)
            time.sleep(interval)

    threading.Thread(target=run, name="smart-loop", daemon=True).start()


def status() -> dict[str, Any]:
    def ms(key: str) -> int | None:
        v = _avg(key)
        return int(v) if v is not None else None
    with _lock:
        parts = dict(_state["parts"])
        events = list(_events)[::-1]
        last = _state["last"]
    return {"parts": parts, "events": events[:8], "checked_s_ago": int(time.time() - last) if last else None,
            "speed": {"ears_ms": ms("stt_ms"), "brain_first_ms": ms("brain_first"), "voice_ms": ms("tts_ms"),
                      "total_ms": ms("total_ms")},
            "adapt": dict(adapt), "all_ok": bool(parts) and all(p.get("ok") for k, p in parts.items() if k != "memory")}
