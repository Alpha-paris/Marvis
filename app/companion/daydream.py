"""Marvis thinks by himself: while nobody is talking, he reads a page of his offline library, links it to what
he knows about the user, and writes down one original thought (an idea, a question, a connection between fields).

The thoughts are kept in data/thoughts.json. When the user asks "what's on your mind?", "any ideas?",
"surprise me"... the freshest thoughts are handed to him, so he talks about things he came up with himself.
Runs only when the Mac is quiet (no conversation for 10 minutes), one thought at a time, with the brain already loaded.
"""
from __future__ import annotations

import random
import re
import threading
import time
from typing import Any

from .settings import DATA, config, load_json, save_json

FILE = DATA / "thoughts.json"
ASK = re.compile(r"\b(on your mind|any ideas?|idea for me|surprise me|what do you think about lately|"
                 r"what have you been thinking|tell me something (?:interesting|new|cool)|be creative|"
                 r"inspire me|what did you learn|teach me something)\b", re.I)
SEEDS = ["science", "space", "engineering", "history", "philosophy", "art", "music", "nature", "technology",
         "psychology", "economics", "language", "mathematics", "medicine", "inventions", "cities", "food"]


def _log(text: str) -> None:
    print(f"[daydream] {text}", flush=True)


def _random_page() -> tuple[str, str, str] | None:
    from . import offline_library as lib
    books = lib._open()
    if not books:
        return None
    for _ in range(12):
        label, archive = random.choice(books)
        try:
            entry = archive.get_random_entry()
            if entry.is_redirect:
                entry = entry.get_redirect_entry()
            paras = lib._paragraphs(bytes(entry.get_item().content))
        except Exception:
            continue
        if paras and len(" ".join(paras[:2])) > 300:
            return label, entry.title, " ".join(paras[:3])[:1400]
    return None


def think_once() -> dict[str, Any] | None:
    from . import llm
    from .tools import MEMORY_FILE
    page = _random_page()
    if not page:
        return None
    label, title, text = page
    facts = [f.get("fact", "") for f in load_json(MEMORY_FILE, []) if isinstance(f, dict)][-12:]
    about = "; ".join(facts) or "a curious person who loves AI, building things and learning"
    prompt = [
        {"role": "system", "content": "You are Marvis, a calm, curious and creative mind. You think for yourself."},
        {"role": "user", "content":
            f"You just read this page from the offline {label}, '{title}':\n{text}\n\n"
            f"About your friend: {about}.\n\n"
            "Write ONE original thought in 2 sentences, in plain spoken English: a surprising connection between this "
            "page and another field, a fresh idea he could try, or a deep question it raises. Be specific and creative, "
            "don't summarise the page, no lists, no preamble."},
    ]
    out = "".join(t for t in llm.stream_chat(prompt, llm.resolve(config()["ollama_model"]), 110, temperature=0.95,
                                             timeout=90) if isinstance(t, str))
    out = re.sub(r"<think>.*?</think>", "", out, flags=re.S).strip().strip('"')
    if len(out) < 30:
        return None
    item = {"at": time.strftime("%Y-%m-%d %H:%M"), "source": label, "title": title, "thought": out[:500]}
    items = load_json(FILE, [])
    items = (items if isinstance(items, list) else [])[-199:] + [item]
    save_json(FILE, items)
    _log(f"{title} ({label}): {out[:120]}")
    return item


def context_for(question: str) -> str:
    """The freshest thoughts, for questions like "what's on your mind?"."""
    if not ASK.search(question):
        return ""
    items = load_json(FILE, [])
    if not isinstance(items, list) or not items:
        return ""
    pick = items[-3:]
    lines = " | ".join(f"after reading '{i['title']}' ({i['source']}): {i['thought']}" for i in pick)
    return ("(Your own recent thoughts, which you came up with by yourself while reading your library; "
            f"share one or two naturally as your own ideas: {lines})")


def start() -> None:
    def loop() -> None:
        from . import selftest
        time.sleep(300)
        while True:
            time.sleep(60)
            c = config()
            if not c.get("daydream", True):
                continue
            idle = time.time() - selftest.BUSY["at"]
            last = load_json(FILE, [])
            recent = isinstance(last, list) and last and time.time() - time.mktime(
                time.strptime(last[-1]["at"], "%Y-%m-%d %H:%M")) < 60 * float(c.get("daydream_every_min", 20))
            if idle < 600 or recent:
                continue
            try:
                think_once()
            except Exception as exc:
                _log(f"skipped: {exc}")
    threading.Thread(target=loop, name="daydream", daemon=True).start()
