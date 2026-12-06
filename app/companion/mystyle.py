"""Learn the user's own way of speaking, little by little, from the sentences he says to Marvis.

Once a day (the daily mission calls update()), the big brain reads ONLY the user's own recent sentences and writes
up to 6 short rules about HOW he talks: language mix (French / Darija / English), typical words and expressions,
tone, sentence length. Never facts about his life. Marvis then mirrors that style in its answers, while staying
clear and correct. Stored in data/my_style.json; turn off with the setting learn_my_style.
"""
from __future__ import annotations

import re
import time
from typing import Any

from .settings import DATA, config, load_json, save_json

FILE = DATA / "my_style.json"

PROMPT = ("Here are sentences one person said to their voice assistant (speech-to-text, may contain small errors). "
          "Write at most 6 short rules for the ASSISTANT'S OWN ANSWERS, so its speech feels familiar to this person: "
          "which languages to mix and when (French, Moroccan Darija, English…), words or expressions they like, "
          "sentence length, level of formality. Rules about the person's mood, complaints, or requests about the "
          "assistant (speed, voice, repeating) are NOT style: leave them out. The assistant stays calm, polite and "
          "professional, never impatient, never uses filler words. Do NOT mention any fact about their life, plans, "
          "people, health, money or location. One rule per line, written as an instruction, no numbering.")
SKIP = re.compile(r"impatien|frustrat|annoy|angry|complain|repeat|slow down|speed up|voice speed|filler", re.I)


def get() -> dict[str, Any]:
    data = load_json(FILE, {})
    return data if isinstance(data, dict) else {}


def rules() -> list[str]:
    if not config().get("learn_my_style", True):
        return []
    r = get().get("rules")
    return [x for x in r if isinstance(x, str)][:6] if isinstance(r, list) else []


def own_sentences(limit: int = 160) -> list[str]:
    """The user's own recent sentences (not Marvis's answers), at least 3 words, no duplicates."""
    from . import store
    seen, out = set(), []
    for item in reversed(store.history()):
        text = str(item.get("input") or "").strip()
        key = text.lower()
        if item.get("kind") in ("assistant", "vision") and len(text.split()) >= 3 and key not in seen:
            seen.add(key)
            out.append(text[:300])
        if len(out) >= limit:
            break
    return out


def update() -> dict[str, Any]:
    from . import cloud
    if not config().get("learn_my_style", True):
        return {"ok": False, "error": "Style learning is off."}
    sentences = own_sentences()
    if len(sentences) < 15:
        return {"ok": False, "error": f"Only {len(sentences)} of your sentences so far; need 15. Talk to Marvis more."}
    if not cloud.ready():
        return {"ok": False, "error": "Style learning needs the big brain (turn it on with a working key)."}
    text = "".join(p for p in cloud.stream([{"role": "system", "content": PROMPT},
                                           {"role": "user", "content": "\n".join(sentences)}],
                                          max_tokens=400, temperature=0.2) if isinstance(p, str))
    found = []
    for line in text.splitlines():
        line = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", line).strip()
        if 8 <= len(line) <= 200 and not SKIP.search(line):
            found.append(line)
    if not found:
        return {"ok": False, "error": "The big brain returned nothing usable."}
    data = {"rules": found[:6], "updated": time.strftime("%Y-%m-%d %H:%M"), "from_sentences": len(sentences)}
    save_json(FILE, data)
    return {"ok": True, **data}


def prompt_part() -> str:
    r = rules()
    if not r:
        return ""
    return (" The user's own way of talking, learned from what they say (mirror it naturally, but stay clear, "
            "correct and professional): " + " ".join(x.rstrip(".") + "." for x in r))
