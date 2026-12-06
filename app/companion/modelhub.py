"""Install, compare and remove local AI models from the app (through Ollama, on this Mac).

The comparison runs the same real questions through each model exactly as the assistant would
(same prompt, same length rules) and measures time to the first word, total time and the answers,
so the choice is made on facts from this Mac, not on hype.
"""
from __future__ import annotations

import json
import shutil
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Iterator

from . import llm
from .settings import config

CATALOG = {
    "deepseek-r1:7b": {"label": "DeepSeek-R1 Distill Qwen 7B", "size_gb": 4.7, "vision": False,
                       "note": "Reasoning model. Bigger and slower; no camera; weak at actions."},
    "qwen3.5:2b": {"label": "Qwen 3.5 2B", "size_gb": 2.7, "vision": True, "note": "Fast, sees with the camera, uses tools."},
    "qwen3.5:4b": {"label": "Qwen 3.5 4B", "size_gb": 3.4, "vision": True, "note": "Smarter than 2B, about twice as slow."},
    "qwen3:4b": {"label": "Qwen 3 4B", "size_gb": 2.5, "vision": False, "note": "Text only. Good reasoning; use if Qwen 3.5 4B is unavailable."},
}

QUESTIONS = [
    ("fact", "What is the capital of Australia?"),
    ("reasoning", "A train leaves at 3:40 pm and the trip takes 2 hours 35 minutes. When does it arrive?"),
    ("explain", "Explain how a rainbow forms."),
    ("french", "Pourquoi le ciel est bleu ?"),
    ("advice", "Should I learn Python or JavaScript first if I want to build AI apps?"),
]
CHECKS = {"fact": ["canberra"], "reasoning": ["6:15", "6.15", "18:15", "six fifteen", "quarter past six"]}

_job: dict[str, Any] = {"running": False}
_lock = threading.Lock()


# ------------------------------------------------------------------ install / remove
def pull(name: str) -> Iterator[dict[str, Any]]:
    """Download a model through Ollama, yielding progress."""
    free = shutil.disk_usage(Path.home()).free / 1e9
    need = CATALOG.get(name, {}).get("size_gb", 5) + 1.5
    if free < need:
        yield {"status": "error", "error": f"Only {free:.1f} GB free on this Mac; {need:.0f} GB is needed."}
        return
    if not llm.start_ollama():
        yield {"status": "error", "error": "Ollama could not start. Open the Ollama app and try again."}
        return
    try:
        response = llm._request("/api/pull", {"model": name, "stream": True}, timeout=3600)
    except Exception as exc:
        yield {"status": "error", "error": f"Ollama is not reachable: {exc}"}
        return
    with response:
        for raw in response:
            try:
                item = json.loads(raw)
            except ValueError:
                continue
            if item.get("error"):
                yield {"status": "error", "error": item["error"]}
                return
            total, done = item.get("total") or 0, item.get("completed") or 0
            yield {"status": item.get("status", ""), "percent": round(done * 100 / total, 1) if total else None}
    llm.models(force=True)
    yield {"status": "success"}


def delete(name: str) -> tuple[bool, str]:
    c = config()
    if name in (c.get("ollama_model"), c.get("vision_model")):
        return False, "This model is in use. Choose another one first, then delete it."
    installed = [m["name"] for m in (llm.models(force=True) or [])]
    if name not in installed and f"{name}:latest" not in installed:
        return False, "That model is not installed."
    try:
        req = urllib.request.Request(llm.OLLAMA_URL + "/api/delete", data=json.dumps({"model": name}).encode(),
                                         method="DELETE", headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30):
            pass
    except Exception as exc:
        return False, f"Ollama could not delete it: {exc}"
    llm.models(force=True)
    return True, f"{name} deleted."


_pull: dict[str, Any] = {}


def start_pull(name: str) -> tuple[bool, str]:
    """Download in the background (keeps going even if the page is closed)."""
    with _lock:
        if _pull.get("running"):
            return False, f"Already downloading {_pull.get('name')}."
        _pull.clear()
        _pull.update(running=True, name=name, status="starting", percent=0)

    def work() -> None:
        last: dict[str, Any] = {}
        for item in pull(name):
            last = item
            with _lock:
                _pull.update(status=item.get("status", ""), percent=item.get("percent") if item.get("percent") is not None
                             else _pull.get("percent"), error=item.get("error", ""))
        with _lock:
            _pull.update(running=False, done=last.get("status") == "success")

    threading.Thread(target=work, name="pull", daemon=True).start()
    return True, "Downloading."


# ------------------------------------------------------------------ side-by-side test
def _ask(model: str, question: str) -> dict[str, Any]:
    started = time.perf_counter()
    first, answer = None, ""
    for event in llm.answer_stream(question, [], model=model):
        if event["type"] == "delta" and first is None:
            first = time.perf_counter()
        if event["type"] == "done":
            answer = event.get("answer", "")
    total = time.perf_counter() - started
    return {"first_ms": int(((first or time.perf_counter()) - started) * 1000), "total_ms": int(total * 1000),
            "answer": answer.strip()[:400], "words": len(answer.split())}


def _run(names: list[str]) -> None:
    results: dict[str, Any] = {}
    try:
        for name in names:
            with _lock:
                _job.update(stage=f"Loading {name}…")
            try:
                llm.preload(name)
                _ask(name, "Hi")                      # warm-up, not counted
            except Exception as exc:
                results[name] = {"error": str(exc)}
                continue
            rows = []
            for kind, question in QUESTIONS:
                with _lock:
                    _job.update(stage=f"{name}: {kind}")
                try:
                    row = _ask(name, question)
                except Exception as exc:
                    row = {"error": str(exc)[:200]}
                row.update(kind=kind, question=question)
                if kind in CHECKS and "answer" in row:
                    row["correct"] = any(k in row["answer"].lower() for k in CHECKS[kind])
                rows.append(row)
                with _lock:
                    results[name] = {"rows": rows}
                    _job["results"] = results
            ok_rows = [r for r in rows if "total_ms" in r]
            if ok_rows:
                results[name]["avg_first_ms"] = int(sum(r["first_ms"] for r in ok_rows) / len(ok_rows))
                results[name]["avg_total_ms"] = int(sum(r["total_ms"] for r in ok_rows) / len(ok_rows))
                results[name]["correct"] = sum(1 for r in ok_rows if r.get("correct"))
                results[name]["checked"] = sum(1 for r in ok_rows if "correct" in r)
    finally:
        # Put the everyday model back in memory.
        try:
            llm.preload(config()["ollama_model"])
        except Exception:
            pass
        with _lock:
            _job.update(running=False, stage="done", results=results, finished=time.strftime("%H:%M"))


def start_compare(names: list[str]) -> tuple[bool, str]:
    llm.start_ollama()
    llm.mark_local_use()
    installed = {m["name"] for m in (llm.models(force=True) or [])}
    names = [n for n in names if n in installed][:3]
    if len(names) < 1:
        return False, "Install the models first."
    with _lock:
        if _job.get("running"):
            return False, "A comparison is already running."
        _job.clear()
        _job.update(running=True, stage="Starting…", models=names, results={}, started=time.strftime("%H:%M"))
    threading.Thread(target=_run, args=(names,), name="compare", daemon=True).start()
    return True, "Started."


def compare_status() -> dict[str, Any]:
    with _lock:
        return json.loads(json.dumps(_job))


def overview() -> dict[str, Any]:
    installed = llm.models(force=True) or []
    c = config()
    with _lock:
        pulling = dict(_pull)
    return {"installed": installed, "catalog": CATALOG, "chat": c.get("ollama_model"), "vision": c.get("vision_model"),
            "free_gb": round(shutil.disk_usage(Path.home()).free / 1e9, 1), "pull": pulling}
