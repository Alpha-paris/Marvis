"""Ayoub's voice bank: clear sentences he said to Marvis, kept ONLY on this Mac (NEURO drive), never sent online.

Used at night by scripts/voice_evolve.command (KVoiceWalk): Marvis's voice moves a little closer to his voice
every night, while staying the same fast Kokoro voice. Also feeds the style learner (mystyle.py) with his own words.

Rules: 2–12 s, at least 3 words, not right after Marvis spoke (no echo of its own voice), about 3 minutes in total
(oldest dropped first). Turn off with the setting learn_my_voice.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from .settings import DATA, config

FOLDER = DATA / "voice_samples"
INDEX = FOLDER / "index.json"
MAX_SECONDS = 180.0
_lock = threading.Lock()


def _load() -> list[dict[str, Any]]:
    try:
        data = json.loads(INDEX.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save(items: list[dict[str, Any]]) -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    tmp = INDEX.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(INDEX)


def worth_keeping(text: str, seconds: float, since_reply_ms: int) -> bool:
    words = len((text or "").split())
    return 2.0 <= seconds <= 12.0 and words >= 3 and since_reply_ms >= 1500


def keep(wav: bytes, text: str, lang: str | None, seconds: float, since_reply_ms: int = 99999) -> bool:
    """Save one clear sentence of the user's voice (16 kHz mono WAV) with its transcript."""
    if not config().get("learn_my_voice", True) or not worth_keeping(text, seconds, since_reply_ms):
        return False
    if not wav[:4] == b"RIFF":
        return False
    with _lock:
        FOLDER.mkdir(parents=True, exist_ok=True)
        name = f"s{int(time.time() * 1000)}.wav"
        (FOLDER / name).write_bytes(wav)
        items = _load()
        items.append({"file": name, "text": text.strip(), "lang": (lang or "")[:5], "seconds": round(seconds, 2),
                      "at": time.strftime("%Y-%m-%dT%H:%M:%S")})
        while sum(i.get("seconds", 0) for i in items) > MAX_SECONDS and len(items) > 1:
            old = items.pop(0)
            try:
                (FOLDER / old["file"]).unlink()
            except OSError:
                pass
        _save(items)
    return True


def status() -> dict[str, Any]:
    items = _load()
    return {"samples": len(items), "seconds": round(sum(i.get("seconds", 0) for i in items), 1),
            "enabled": bool(config().get("learn_my_voice", True)), "folder": str(FOLDER)}


def keep_async(*args: Any) -> None:
    threading.Thread(target=keep, args=args, name="voicebank", daemon=True).start()


def evolve_now(steps: int = 1200) -> dict[str, Any]:
    """Start tonight's voice evolution (scripts/voice_evolve.command) in the background, if enough voice is saved."""
    import subprocess
    from .settings import PROJECT_ROOT
    st = status()
    if st["seconds"] < 20:
        return {"ok": False, "error": f"Only {st['seconds']} s of your voice saved so far (need 20 s). Talk to Marvis more."}
    cmd = PROJECT_ROOT / "scripts" / "voice_evolve.command"
    if not cmd.is_file():
        return {"ok": False, "error": "scripts/voice_evolve.command is missing."}
    lock = PROJECT_ROOT / "voices" / "ayoub" / "running"
    if lock.exists() and time.time() - lock.stat().st_mtime < 5 * 3600:
        return {"ok": False, "error": "Tonight's voice evolution is already running."}
    subprocess.Popen(["/bin/bash", str(cmd), str(int(steps))], cwd=str(PROJECT_ROOT), stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return {"ok": True, "started": True, "seconds_of_voice": st["seconds"]}
