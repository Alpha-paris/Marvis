"""Rules and games the user sets up during a conversation ("I say a number, you double it",
"from now on answer in French", "let's play 20 questions"). Small models forget them after one turn,
so the active rules are repeated in every following question until the user stops them."""
from __future__ import annotations

import re
import threading
import time

_lock = threading.Lock()
_rules: list[dict] = []
EXPIRE_S = 30 * 60

SET = re.compile(r"\b(from now on|for the rest of|each time i|every time i|whenever i|when i say|if i say|i say .{1,30}(and )?you|"
                 r"let'?s play|play a game|game where|rules? (is|are)|"
                 r"[àa] partir de maintenant|d[ée]sormais|chaque fois que je|quand je dis|si je dis|je dis .{1,30}(et )?tu|"
                 r"on joue|jouons|joue avec moi|"
                 r"mn daba|kol mra|ila glt|ghadi ngoul .{1,30}nta)\b", re.I)
STOP = re.compile(r"\b(stop (the|this) (game|rule)|game over|end the game|forget (the|that|this) rule|stop playing|normal mode|"
                  r"arr[êe]te (le|ce) jeu|fin du jeu|oublie (la|cette) r[èe]gle|safi l(e)?3ab|salina)\b", re.I)


def capture(text: str) -> str | None:
    """Remember a rule the user just set; returns the rule text when one was set."""
    t = (text or "").strip()
    if STOP.search(t):
        clear()
        return None
    if SET.search(t) and 8 <= len(t) <= 220:
        with _lock:
            _rules.append({"text": t, "at": time.time()})
            del _rules[:-3]
        return t
    return None


def active() -> list[str]:
    with _lock:
        now = time.time()
        _rules[:] = [r for r in _rules if now - r["at"] < EXPIRE_S]
        return [r["text"] for r in _rules]


def hint() -> str:
    rules = active()
    if not rules:
        return ""
    return "\n\n(Rule the user set earlier in this conversation — keep following it unless they stop it: " + \
           " | ".join(f"\"{r}\"" for r in rules) + ")"


def clear() -> None:
    with _lock:
        _rules.clear()


def stopped(text: str) -> bool:
    return bool(STOP.search(text or ""))
