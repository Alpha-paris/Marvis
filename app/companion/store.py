"""History kept in memory and written to disk in the background (never blocks a reply)."""
from __future__ import annotations

import threading
import time
from datetime import datetime
from typing import Any

from .settings import AUTOMATIONS_FILE, HISTORY_FILE, load_json, save_json

_LIMIT = 300
_lock = threading.Lock()
_history: list[dict[str, Any]] | None = None
_dirty = threading.Event()


def _load() -> list[dict[str, Any]]:
    global _history
    if _history is None:
        data = load_json(HISTORY_FILE, [])
        _history = data if isinstance(data, list) else []
    return _history


def history() -> list[dict[str, Any]]:
    with _lock:
        return list(_load())


def record(kind: str, input_text: str, output_text: str, **extra: Any) -> dict[str, Any]:
    try:   # the smart loop learns how fast each part of the conversation is
        from . import smartloop
        smartloop.observe(extra.get("timing"), str(extra.get("model", "")))
    except Exception:
        pass
    item = {
        "id": time.time_ns() // 1_000_000,
        "time": datetime.now().astimezone().isoformat(timespec="seconds"),
        "kind": kind,
        "input": input_text,
        "output": output_text,
        **extra,
    }
    with _lock:
        items = _load()
        items.insert(0, item)
        del items[_LIMIT:]
    _dirty.set()
    return item


def clear() -> None:
    global _history
    with _lock:
        _history = []
    _dirty.set()
    flush()


def flush() -> None:
    with _lock:
        snapshot = list(_load())
        _dirty.clear()
    save_json(HISTORY_FILE, snapshot)


def _writer() -> None:
    while True:
        _dirty.wait()
        time.sleep(0.8)  # batch rapid turns into one write
        try:
            flush()
        except Exception as exc:  # pragma: no cover - disk errors are reported, not fatal
            print(f"[history] could not save: {exc}", flush=True)


threading.Thread(target=_writer, name="history-writer", daemon=True).start()


def automations() -> list[dict[str, Any]]:
    data = load_json(AUTOMATIONS_FILE, [])
    return data if isinstance(data, list) else []


def add_automation(name: str, trigger: str, action: str, enabled: bool = True) -> dict[str, Any]:
    item = {"id": time.time_ns() // 1_000_000, "name": name[:80], "trigger": trigger[:80],
            "action": action[:160], "enabled": bool(enabled)}
    items = automations()
    items.insert(0, item)
    save_json(AUTOMATIONS_FILE, items[:100])
    return item


def delete_automation(item_id: Any) -> None:
    save_json(AUTOMATIONS_FILE, [x for x in automations() if x.get("id") != item_id])
