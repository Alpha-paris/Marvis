"""What the user teaches Marvis: style rules, example answers, word fixes. Used on every turn (no GPU training)."""
from __future__ import annotations

import re
import threading
import time
from typing import Any

from .settings import DATA, load_json, save_json

FILE = DATA / "teach.json"
_lock = threading.Lock()
EMPTY = {"style": "", "examples": [], "fixes": []}


def get() -> dict[str, Any]:
    data = load_json(FILE, {})
    out = dict(EMPTY)
    if isinstance(data, dict):
        out.update({k: data.get(k, v) for k, v in EMPTY.items()})
    return out


def _save(data: dict[str, Any]) -> dict[str, Any]:
    save_json(FILE, data)
    return data


def set_style(text: str) -> dict[str, Any]:
    with _lock:
        data = get()
        data["style"] = str(text or "").strip()[:800]
        return _save(data)


def add_example(said: str, answer: str, source: str = "teach") -> dict[str, Any]:
    said, answer = str(said or "").strip()[:300], str(answer or "").strip()[:500]
    if not said or not answer:
        raise ValueError("Write both what you say and how Marvis should answer.")
    with _lock:
        data = get()
        data["examples"] = [e for e in data["examples"] if e.get("said", "").lower() != said.lower()]
        data["examples"].append({"id": time.time_ns() // 1_000_000, "said": said, "answer": answer, "source": source})
        data["examples"] = data["examples"][-40:]
        return _save(data)


def add_fix(heard: str, meant: str) -> dict[str, Any]:
    heard, meant = str(heard or "").strip()[:60], str(meant or "").strip()[:60]
    if not heard or not meant:
        raise ValueError("Write what Whisper hears and what you really say.")
    with _lock:
        data = get()
        data["fixes"] = [f for f in data["fixes"] if f.get("heard", "").lower() != heard.lower()]
        data["fixes"].append({"id": time.time_ns() // 1_000_000, "heard": heard, "meant": meant})
        data["fixes"] = data["fixes"][-80:]
        return _save(data)


def delete(kind: str, item_id: Any) -> dict[str, Any]:
    with _lock:
        data = get()
        if kind in ("examples", "fixes"):
            data[kind] = [x for x in data[kind] if x.get("id") != item_id]
        return _save(data)


def apply_fixes(text: str) -> str:
    """Replace words Whisper keeps mishearing ("neo tom" -> "Newton")."""
    for fix in get()["fixes"]:
        heard = fix.get("heard", "")
        if heard:
            text = re.sub(r"(?<!\w)" + re.escape(heard) + r"(?!\w)", fix.get("meant", ""), text, flags=re.I)
    return text


def vocabulary() -> str:
    """Words Whisper should expect (the correct spellings)."""
    return ", ".join(dict.fromkeys(f["meant"] for f in get()["fixes"] if f.get("meant")))


def few_shots(limit: int = 6) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for e in get()["examples"][-limit:]:
        out += [{"role": "user", "content": e["said"]}, {"role": "assistant", "content": e["answer"]}]
    return out
