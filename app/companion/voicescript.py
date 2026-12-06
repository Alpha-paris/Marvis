"""Two versions of every answer: the WRITTEN one for the screen and the SPOKEN one for the voice.

The written answer keeps its structure (lists, bold, symbols, links). The spoken script is the same
meaning made for listening: no markdown or symbols, list items become sentences, long sentences are
split at natural places, symbols are said as words. No filler is added. Instant (no AI model needed).
"""
from __future__ import annotations

import re

EMOJI = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F2FF️‍]")
URL = re.compile(r"https?://\S+|www\.\S+")
FILLER_START = re.compile(r"^((very |really |a |what a )?(good|great|excellent|interesting|nice) question|bonne question|ok(ay)?|"
                          r"umm+|uh+|hmm+|well|so|alright|all right|sure|got it|of course|absolutely|certainly|"
                          r"d'accord|bien sûr|alors|bon)[,.!:]?\s+(?=\w)", re.I)

WORDS = {
    "en": {"&": " and ", "%": " percent", "+": " plus ", "=": " equals ", "×": " times ", "÷": " divided by ",
           "→": ", then ", "->": ", then ", "≈": " about ", "~": " about ", "°C": " degrees", "°F": " degrees Fahrenheit",
           "°": " degrees", "€": " euros", "$": " dollars", "£": " pounds", "link": "the link on screen",
           "e.g.": "for example", "i.e.": "that is", "etc.": "and so on", "vs.": "versus", "vs": "versus"},
    "fr": {"&": " et ", "%": " pour cent", "+": " plus ", "=": " égale ", "×": " fois ", "÷": " divisé par ",
           "→": ", puis ", "->": ", puis ", "≈": " environ ", "~": " environ ", "°C": " degrés", "°F": " degrés Fahrenheit",
           "°": " degrés", "€": " euros", "$": " dollars", "£": " livres", "link": "le lien à l'écran",
           "e.g.": "par exemple", "i.e.": "c'est-à-dire", "etc.": "et cetera", "vs.": "contre", "vs": "contre"},
}


def _lang(text: str) -> str:
    low = f" {text.lower()} "
    fr = len(re.findall(r" (je|tu|vous|nous|est|les|des|une|pas|c'est|oui|merci|avec|pour|dans|qui|que) ", low))
    fr += 2 if re.search(r"[éèêàçùôî]", low) else 0
    en = len(re.findall(r" (the|you|is|are|and|what|how|it|to|of|with|for|this) ", low))
    return "fr" if fr > en else "en"


CURRENCY_WORDS = {"EUR": "euros", "MAD": "dirhams", "USD": "dollars", "GBP": "pounds", "CHF": "Swiss francs",
                  "CAD": "Canadian dollars", "JPY": "yen", "CNY": "yuan", "AED": "dirhams", "SAR": "riyals",
                  "TRY": "lira", "DZD": "Algerian dinars", "TND": "Tunisian dinars"}
CURRENCY = re.compile(r"(\d[\d.,]*)\s*(" + "|".join(CURRENCY_WORDS) + r")\b", re.I)


def _split_long(sentence: str, limit: int = 30) -> list[str]:
    """Split a long sentence at natural joints so it is easy to follow by ear."""
    words = sentence.split()
    if len(words) <= limit:
        return [sentence]
    # Split only where a person would naturally breathe and start a new sentence; commas inside a sentence stay
    # (the voice already pauses briefly at them), so speech stays smooth instead of choppy.
    for joint in (r";\s+", r",\s+(?=(?:but|so|because|mais|donc|car|parce que)\b)", r":\s+(?=[A-ZÀ-Ý])",
                  r",\s+(?=(?:and this|and then|and that|et cela|et ce)\b)"):
        parts = re.split(joint, sentence)
        if len(parts) > 1:
            out: list[str] = []
            for p in parts:
                p = p.strip()
                if not p:
                    continue
                p = p[0].upper() + p[1:]
                if not re.search(r"[.!?…]$", p):
                    p += "."
                out.extend(_split_long(p, limit) if len(p.split()) > limit and p != sentence else [p])
            if len(out) > 1:
                return out
    return [sentence]


def speakable(text: str, lang: str | None = None, profile: str | None = None, item: int | None = None) -> str:
    """The spoken script for a piece of written text, tuned for a voice profile.
    `item`: when one list line arrives on its own (streaming), its position in the list."""
    if not text:
        return ""
    from . import voiceprofiles
    prof = voiceprofiles.get(profile)
    lang = lang if lang in WORDS else _lang(text)
    w = WORDS[lang]
    t = EMOJI.sub("", text)
    t = re.sub(r"```.*?```", " ", t, flags=re.S)                       # code blocks are for the screen
    t = re.sub(r"\[([^\]]+)\]\((?:[^)]+)\)", r"\1", t)                  # [title](url) -> title
    t = URL.sub(w["link"], t)
    t = re.sub(r"(?<=\d)[\u00a0\u202f ](?=\d{3}\b)", "", t)          # "1 098" -> "1098" (read as one number)
    t = CURRENCY.sub(lambda m: m.group(1) + " " + CURRENCY_WORDS[m.group(2).upper()], t)
    lines: list[str] = []
    items: list[bool] = []
    for line in t.splitlines():
        line = line.strip()
        if not line or re.fullmatch(r"[-*_=|:\s]{3,}", line):          # rules and table borders
            continue
        line = re.sub(r"^#{1,6}\s*", "", line)                          # headings
        line = re.sub(r"^>\s*", "", line)
        is_item = bool(re.match(r"^(?:[-*•▪◦]|\d+[.)])\s+", line))
        line = re.sub(r"^(?:[-*•▪◦]|\d+[.)])\s+", "", line)              # bullets and numbered items
        if "|" in line:
            line = ", ".join(c.strip() for c in line.strip("|").split("|") if c.strip())
        if line and not re.search(r"[.!?…:;,]$", line):
            line += "."
        lines.append(line)
        items.append(is_item)
    if prof["style"] == "educator":
        if item is not None and len(lines) == 1 and items[0]:
            words = voiceprofiles.ORDINALS.get(lang, voiceprofiles.ORDINALS["en"])
            lines = [f"{words[min(item, len(words) - 2)]}, {lines[0][:1].lower() + lines[0][1:]}"]
        else:
            idx = [i for i, it in enumerate(items) if it]
            if len(idx) >= 2:
                shaped = voiceprofiles.shape([lines[i] for i in idx], "educator", lang)
                for i, new in zip(idx, shaped):
                    lines[i] = new
    t = " ".join(lines)
    t = re.sub(r"(\*\*|__|\*|`|~~)", "", t)                              # bold, italics, code marks
    t = re.sub(r"(?<=\w)_(?=\w)", " ", t)
    for abbr in ("e.g.", "i.e.", "etc.", "vs."):
        t = t.replace(abbr, w[abbr])
    t = re.sub(r"(\w)\(\)", r"\1", t)                                    # print() -> print
    t = re.sub(r"(\w)\(([^()]*)\)", r"\1 \2", t)                         # f(x) -> f x
    t = re.sub(r"\s\(\s*", ", ", t)                                      # parentheses -> commas
    t = re.sub(r"\s*\)", ",", t)
    t = re.sub(r"(\d)\s*°\s*C\b", r"\1" + w["°C"], t)
    t = re.sub(r"(\d)\s*°\s*F\b", r"\1" + w["°F"], t)
    t = re.sub(r"(\d)\s*°", r"\1" + w["°"], t)
    t = re.sub(r"(\d)\s*%", r"\1" + w["%"], t)
    t = re.sub(r"(\d)\s*€", r"\1" + w["€"], t)
    t = re.sub(r"€\s*(\d[\d.,]*)", r"\1" + w["€"], t)
    t = re.sub(r"\$\s*(\d[\d.,]*)", r"\1" + w["$"], t)
    t = re.sub(r"£\s*(\d[\d.,]*)", r"\1" + w["£"], t)
    t = re.sub(r"\s*(->|→)\s*", w["→"], t)
    t = re.sub(r"\s+&\s+", w["&"], t)
    t = re.sub(r"(?<=\w)\s*/\s*(?=(?:day|week|month|year|hour|h|min|minute|second|s|km|kg|jour|semaine|mois|an|heure)\b)",
               " per " if lang == "en" else " par ", t)
    t = re.sub(r"(?<=\w)\s*/\s*(?=[A-Za-zÀ-ÿ])", " or " if lang == "en" else " ou ", t)
    t = re.sub(r"\s=\s", w["="], t)
    for sym in ("≈", "×", "÷"):
        t = t.replace(sym, w[sym])
    t = re.sub(r"\s*[•▪◦|#*]+\s*", " ", t)
    t = re.sub(r"\s+([,.!?;:])", r"\1", t)
    t = re.sub(r",\s*([.!?])", r"\1", t)
    t = re.sub(r"([,.!?;:]){2,}", r"\1", t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    for _ in range(3):
        t = FILLER_START.sub("", t)
    t = t[:1].upper() + t[1:]
    sentences = re.split(r"(?<=[.!?…])\s+", t)
    out: list[str] = []
    for s in sentences:
        s = s.strip(" ,;")
        if s:
            out.extend(_split_long(s, prof["max_words"]))
    return " ".join(out).strip()


def tagged(written: str, spoken: str) -> str:
    """The two-part format: [TEXT] ... then [VOICE SCRIPT] ..."""
    return f"[TEXT]\n{written.strip()}\n\n[VOICE SCRIPT]\n{spoken.strip()}"
