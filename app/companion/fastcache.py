"""Instant replay of answers to timeless questions ("what is photosynthesis?", "capital of Japan?").

The second time a question is asked, the answer comes back in milliseconds instead of seconds.
Only standalone, general questions are kept: nothing personal, nothing about now/today, nothing
that depends on the previous turn, no camera, no live web data.
"""
from __future__ import annotations

import re
import threading
import time
import unicodedata
from typing import Any

from .settings import DATA, config, load_json, save_json

FILE = DATA / "answers_cache.json"
TTL = 14 * 86400
MAX = 600
_lock = threading.Lock()
_mem: dict[str, Any] | None = None

GENERAL = re.compile(r"^\s*(what|who|how|why|explain|define|definition|when (did|was|were)|where (is|are)|which|tell me about|"
                     r"qu'est-ce|c'est quoi|qui (est|était|a)|comment|pourquoi|explique|d[ée]finis|o[uù] (est|se trouve)|"
                     r"chnou|chno|achnou|chkoun|kifach|3lach|ما هو|ما هي|من هو|كيف|لماذا)\b", re.I)
NOT_STANDALONE = re.compile(
    r"\b(it|its|that|this|these|those|they|them|he|she|him|her|his|their|there|then|more|again|else|also|"
    r"ça|cela|ceci|il|elle|ils|elles|lui|leur|encore|aussi|plus de détails|"
    r"i|me|my|mine|we|our|you|your|je|moi|mon|ma|mes|nous|notre|tu|toi|ton|ta|tes|vous|votre|"
    r"today|tonight|now|current|currently|latest|recent|news|weather|price|cost|score|time|date|year|"
    r"aujourd'hui|maintenant|actuel|actuellement|dernier|derni[èe]res?|m[ée]t[ée]o|prix|heure|"
    r"2\d{3}|lyoum|daba|had|hadi|hadak)\b", re.I)


def _norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[^\w\s']", " ", t)
    t = re.sub(r"\b(please|stp|s'il te plait|marvis|hey|ok|okay|so|alors|dis-moi|tell me)\b", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def cacheable(question: str) -> bool:
    q = question.strip()
    return 3 <= len(q.split()) <= 18 and bool(GENERAL.search(q)) and not NOT_STANDALONE.search(q.split(" ", 1)[1] if " " in q else "")


def _key(question: str) -> str:
    c = config()
    return f"{c.get('reply_length', 'short')}|{_norm(question)}"


def _data() -> dict[str, Any]:
    global _mem
    if _mem is None:
        d = load_json(FILE, {})
        _mem = d if isinstance(d, dict) else {}
    return _mem


def get(question: str) -> str | None:
    if not config().get("answer_cache", True) or not cacheable(question):
        return None
    with _lock:
        item = _data().get(_key(question))
        if item and item["at"] > time.time() - TTL:
            item["hits"] = item.get("hits", 0) + 1
            return item["answer"]
    return None


def put(question: str, answer: str, model: str = "") -> None:
    if not config().get("answer_cache", True) or not cacheable(question):
        return
    answer = (answer or "").strip()
    if len(answer) < 8 or re.search(r"\b(sorry|i can't|i cannot|i'm not sure|je ne sais pas|désolé)\b", answer, re.I):
        return
    with _lock:
        d = _data()
        d[_key(question)] = {"answer": answer, "at": time.time(), "model": model, "q": question[:200]}
        if len(d) > MAX:
            for k in sorted(d, key=lambda k: d[k]["at"])[: len(d) - MAX]:
                d.pop(k, None)
        save_json(FILE, d)


def forget(question: str = "") -> int:
    with _lock:
        d = _data()
        if not question:
            n = len(d)
            d.clear()
        else:
            n = 1 if d.pop(_key(question), None) else 0
        save_json(FILE, d)
        return n
