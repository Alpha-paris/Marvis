"""Voice profiles: one choice sets the voice, its pace and the way the spoken script is written.

    neutral         clear, pleasant natural speaker (default)
    warm_male       warm, steady man's voice; reassuring, unhurried
    soft_female     soft, gentle woman's voice; short calm sentences
    calm_educator   patient teacher; signposts steps ("First… Next… Finally…"), slower
    friendly_young  bright, upbeat, a little quicker
    deep_narrator   deep, slow storyteller voice with longer pauses

Picking a profile also sets the voice gender, so every fallback voice (Mac, browser) matches it.
The same profile is used every time until you choose another one.
"""
from __future__ import annotations

import re
from typing import Any

PROFILES: dict[str, dict[str, Any]] = {
    "neutral": {"label": "Neutral — clear, pleasant", "gender": "female", "kokoro": None, "speed": 1.0,
                "pause_ms": 250, "max_words": 24, "style": "plain"},
    "warm_male": {"label": "Warm male", "gender": "male", "kokoro": "am_michael", "speed": 0.95,
                  "pause_ms": 300, "max_words": 20, "style": "warm"},
    "soft_female": {"label": "Soft female", "gender": "female", "kokoro": "af_bella", "speed": 0.92,
                    "pause_ms": 330, "max_words": 16, "style": "soft"},
    "calm_educator": {"label": "Calm educator", "gender": "female", "kokoro": "af_sarah", "speed": 0.93,
                      "pause_ms": 350, "max_words": 18, "style": "educator"},
    "friendly_young": {"label": "Friendly young speaker", "gender": "female", "kokoro": "af_nova", "speed": 1.07,
                       "pause_ms": 200, "max_words": 22, "style": "friendly"},
    "deep_narrator": {"label": "Deep narrator", "gender": "male", "kokoro": "am_onyx", "speed": 0.9,
                      "pause_ms": 400, "max_words": 18, "style": "narrator"},
}
DEFAULT = "neutral"

NAMES = {   # how people say them
    "warm_male": r"warm (male|man|masculine)|male warm|voix (masculine )?chaleureuse|homme chaleureux",
    "soft_female": r"soft (female|woman|feminine)|gentle (female|woman)|voix (féminine )?douce|femme douce",
    "calm_educator": r"(calm )?(educator|teacher)|professeur|prof calme|enseignant",
    "friendly_young": r"friendly( young)?( speaker)?|young (speaker|voice)|jeune|voix jeune|dynamique",
    "deep_narrator": r"deep( narrator)?|narrator|storyteller|narrateur|voix grave|conteur",
    "neutral": r"neutral|normal|default|standard|par d[ée]faut|voix normale|neutre",
}
SWITCH = re.compile(r"\b(use|switch to|change to|set|speak (with|in|like)|talk like|be|utilise|passe [àa]|prends|parle (avec|comme))\b"
                    r".{0,25}?\b(voice|voix|profile|profil|narrator|narrateur|educator|teacher|professeur)\b|"
                    r"^\s*(voice|voix|profile|profil)\s*[:=]?\s*\w", re.I)


def get(name: str | None) -> dict[str, Any]:
    return PROFILES.get(name or DEFAULT, PROFILES[DEFAULT])


def find(text: str) -> str | None:
    """'use the deep narrator voice' -> 'deep_narrator'."""
    t = text or ""
    for key, pattern in NAMES.items():
        if re.search(rf"\b({pattern})\b", t, re.I):
            return key
    return None


def match(text: str) -> str | None:
    t = (text or "").strip()
    if not t or len(t) > 90 or re.match(r"^\s*(what|which|how|why|quel|comment|pourquoi)\b", t, re.I):
        return None
    if not SWITCH.search(t):
        return None
    return find(t)


def settings_for(key: str) -> dict[str, Any]:
    p = get(key)
    return {"voice_profile": key if key in PROFILES else DEFAULT, "voice_gender": p["gender"],
            "voice_speed": p["speed"], "sentence_pause_ms": p["pause_ms"]}


ORDINALS = {"en": ["First", "Next", "Then", "After that", "Finally"], "fr": ["D'abord", "Ensuite", "Puis", "Après ça", "Enfin"]}


def shape(lines: list[str], style: str, lang: str) -> list[str]:
    """Educator: list items get spoken signposts (First… Next… Finally…)."""
    if style != "educator" or len(lines) < 2:
        return lines
    words = ORDINALS.get(lang, ORDINALS["en"])
    out = []
    for i, line in enumerate(lines):
        word = words[-1] if i == len(lines) - 1 else words[min(i, len(words) - 2)]
        out.append(f"{word}, {line[:1].lower() + line[1:]}")
    return out
