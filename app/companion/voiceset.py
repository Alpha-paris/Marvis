"""Change the assistant's own settings by voice: "speak faster", "use a male voice", "British accent",
"shorter answers", "turn off the internet", "turn on the big brain", "mute the sounds"…"""
from __future__ import annotations

import re
from typing import Any, Callable

from .settings import config, save_config, validate_update

_P = lambda p: re.compile(p, re.I)  # noqa: E731


def _speed(delta: float) -> Callable[[dict], dict]:
    return lambda c: {"voice_speed": round(max(0.7, min(1.4, float(c.get("voice_speed", 1.0)) + delta)), 2)}


RULES: list[tuple[re.Pattern, Callable[[dict], dict], str, str]] = [
    (_P(r"\b(speak|talk|parle)\w*\b.{0,12}\b(faster|quicker|plus vite|plus rapide\w*)\b|^\s*(please )?(faster|zreb)( please)?[.!]?\s*$"), _speed(0.1),
     "Speaking faster now.", "Je parle plus vite."),
    (_P(r"\b(speak|talk|parle)\w*\b.{0,12}\b(slower|more slowly|moins vite|plus lentement|doucement)\b|^\s*(please )?(slow down|slower|bchwiya)( please)?[.!]?\s*$"), _speed(-0.1),
     "Speaking more slowly now.", "Je parle plus lentement."),
    (_P(r"\b(shorter|short|brief) (answers|replies|responses)\b|\br[ée]ponses? (plus )?courtes?\b|\bbe (more )?brief\b"),
     lambda c: {"reply_length": "short"}, "Short answers from now on.", "Réponses courtes à partir de maintenant."),
    (_P(r"\b(longer|more detailed|detailed) (answers|replies|responses)\b|\br[ée]ponses? (plus )?(longues|d[ée]taill[ée]es)\b"),
     lambda c: {"reply_length": "detailed"}, "More detailed answers from now on.", "Réponses plus détaillées à partir de maintenant."),
    (_P(r"\b(turn|switch) (on|off) (the )?(big|cloud) brain\b|\b(big|cloud) brain (on|off)\b|\b(enable|disable) (the )?(big|cloud) brain\b"),
     lambda c: {}, "", ""),   # handled below (needs on/off)
    (_P(r"\b(go|work|stay) offline\b|\b(turn|switch) off (the )?internet\b|\bmode hors ligne\b|\bcoupe internet\b"),
     lambda c: {"online_mode": False}, "Offline now.", "Je reste hors ligne."),
    (_P(r"\b(go|work|come) online\b|\b(turn|switch) on (the )?internet\b|\buse the internet\b|\bmode en ligne\b"),
     lambda c: {"online_mode": True}, "Online again: live weather, news and search are on.", "En ligne : météo, infos et recherche activées."),
    (_P(r"\b(mute|turn off|disable|coupe\w*|d[ée]sactive\w*) (the |les )?(interface |ui )?(sounds|sound effects|bips?|sons)\b"),
     lambda c: {"ui_sounds": False}, "Interface sounds off.", "Sons de l'interface coupés."),
    (_P(r"\b(turn on|enable|activate|active\w*|remets?) (the |les )?(interface |ui )?(sounds|sound effects|bips?|sons)\b"),
     lambda c: {"ui_sounds": True}, "Interface sounds on.", "Sons de l'interface activés."),
    (_P(r"\b(keep listening|always listen|écoute(-moi)? en continu)\b"), lambda c: {"after_reply": "listen"},
     "I'll keep listening after each reply.", "Je continue d'écouter après chaque réponse."),
    (_P(r"\b(stop listening after|don'?t keep listening|n'écoute plus après)\b"), lambda c: {"after_reply": "stop"},
     "I'll stop listening after each reply. Tap me to ask again.", "J'arrête d'écouter après chaque réponse."),
]
BIG = _P(r"\b(big|cloud) brain\b")
ON = _P(r"\b(on|enable|activate|start)\b")
OFF = _P(r"\b(off|disable|stop)\b")


def match(text: str) -> dict[str, Any] | None:
    t = (text or "").strip()
    if not t or len(t) > 90:
        return None
    if re.match(r"^\s*(what|why|how|who|when|where|which|is|are|does|do|did|qu'est|pourquoi|comment|c'est quoi|quel)\b", t, re.I):
        return None   # a question about voices or brains, not an order
    if BIG.search(t) and (ON.search(t) or OFF.search(t)):
        on = bool(ON.search(t)) and not OFF.search(t)
        return {"update": {"cloud_enabled": on},
                "en": "Big brain on." if on else "Big brain off, I'll answer with my own small brain.",
                "fr": "Gros cerveau activé." if on else "Gros cerveau désactivé."}
    for pattern, change, en, fr in RULES:
        if en and pattern.search(t):
            return {"update": change(config()), "en": en, "fr": fr}
    return None


def execute(cmd: dict[str, Any], text: str = "") -> tuple[bool, str, dict]:
    fr = bool(re.search(r"[éèàç]|\b(parle|voix|réponses?|coupe|active|remets|mode)\b", text, re.I))
    new, error = validate_update(cmd["update"], set())
    if error or new is None:
        return False, error, {}
    if cmd["update"].get("cloud_enabled"):
        c = new
        if not (c.get("cloud_api_key") or any((c.get("cloud_keys") or {}).values()) or c.get("cloud_provider") == "lan"):
            return False, ("Il faut d'abord ajouter une clé dans Réglages, Cerveau." if fr
                           else "Add a key first in Settings, Brain, then I can switch it on."), {}
    save_config(new)
    return True, cmd["fr"] if fr else cmd["en"], cmd["update"]
