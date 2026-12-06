"""Local knowledge base: everything learned online is kept here, so the assistant keeps it offline too.

Facts (Wikipedia, web search, "learn about X") are reused when the internet is down.
Weather and news go stale quickly, so they are logged but never reused as facts.
"""
from __future__ import annotations

import json
import re
import threading
import time
from typing import Any

from .settings import DATA

FILE = DATA / "knowledge.json"
LIMIT = 800
_lock = threading.Lock()
_cache: list[dict[str, Any]] | None = None
_STOP = set("the a an of to is are was were what who how in on for and or me my you your about tell please "
            "le la les un une des de du est sont qui quoi c'est que sur et ou moi mon ma".split())


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[\wÀ-ÿ']{3,}", (text or "").lower()) if w not in _STOP}


def _load() -> list[dict[str, Any]]:
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(FILE.read_text("utf-8"))
            if not isinstance(_cache, list):
                _cache = []
        except (OSError, ValueError):
            _cache = []
    return _cache


def _save() -> None:
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(_load()[-LIMIT:], ensure_ascii=False, indent=1), "utf-8")
    tmp.replace(FILE)


def add(kind: str, query: str, text: str, sources: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """Store what was learned. The same topic is refreshed instead of duplicated."""
    with _lock:
        items = _load()
        key = (kind, " ".join(sorted(_words(query))))
        items[:] = [i for i in items if (i.get("kind"), " ".join(sorted(_words(i.get("query", ""))))) != key]
        entry = {"id": f"k{time.time_ns()}", "kind": kind, "query": query.strip()[:200], "text": text.strip()[:1500],
                 "sources": (sources or [])[:4], "learned": time.strftime("%Y-%m-%d %H:%M")}
        items.append(entry)
        del items[:-LIMIT]
        _save()
        return entry


def recall(question: str, min_score: float = 0.5) -> dict[str, Any] | None:
    """The stored fact that best matches this question (offline answers), or None."""
    asked = _words(question)
    if not asked:
        return None
    best, best_score = None, 0.0
    with _lock:
        for item in _load():
            if item.get("kind") in ("weather", "news"):
                continue
            topic = _words(item.get("query", ""))
            if not topic:
                continue
            score = len(asked & topic) / len(topic)
            if score > best_score:
                best, best_score = item, score
    return best if best_score >= min_score else None


def listing(limit: int = 60) -> dict[str, Any]:
    with _lock:
        items = _load()
        return {"count": len(items), "items": list(reversed(items[-limit:]))}


def delete(entry_id: str) -> bool:
    with _lock:
        items = _load()
        before = len(items)
        items[:] = [i for i in items if i.get("id") != entry_id]
        if len(items) != before:
            _save()
            return True
        return False


def reset_cache() -> None:   # tests
    global _cache
    _cache = None


# ------------------------------------------------------------------ learning from the big brain
# Every general answer the big (cloud) brain gives is kept here twice:
#  • as a fact, so the small offline brain can reuse it word for word when the same topic comes up again;
#  • in data/teacher.jsonl, the lessons used later to train the small brain to answer like the big one.
# Personal questions ("I feel…", "my…") are never kept.
import re as _re
PERSONAL = _re.compile(r"\b(i|i'm|i've|i'd|my|me|mine|je|j'|mon|ma|mes|moi|ana|dyali|dyal(i|ti)|nta|nti|أنا)\b", _re.I)
GENERALQ = _re.compile(r"^\s*(what|who|how|why|explain|define|when|where|which|tell me|describe|compare|give me|is|are|can|"
                       r"qu'est|c'est quoi|qui|comment|pourquoi|explique|d[ée]finis|o[uù]|quel|quelle|donne|est-ce|"
                       r"chnou|chno|achnou|chkoun|kifach|3lach|fin|wach|ما|من|كيف|لماذا|هل)", _re.I)


def worth_learning(question: str, answer: str) -> bool:
    q = (question or "").strip()
    return (3 <= len(q.split()) <= 30 and 20 <= len(answer or "") <= 4000
            and bool(GENERALQ.search(q)) and not PERSONAL.search(q))


def learn_from_brain(question: str, answer: str, model: str) -> bool:
    """Keep a big-brain answer for offline use and for training. Returns True when it was kept."""
    if not worth_learning(question, answer):
        return False
    add("brain", question.strip(), answer.strip(), [{"name": f"big brain ({model})"}])
    try:
        import json as _json
        import time as _time
        from .settings import DATA
        with open(DATA / "teacher.jsonl", "a", encoding="utf-8") as f:
            f.write(_json.dumps({"q": question.strip(), "a": answer.strip(), "model": model,
                                 "at": _time.strftime("%Y-%m-%dT%H:%M:%S")}, ensure_ascii=False) + "\n")
    except OSError:
        pass
    return True
