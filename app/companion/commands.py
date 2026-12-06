"""Instant commands: recognised by pattern and executed at once, without waiting for the model.

English, French, Darija (latin letters) and Arabic. Returns None when the phrase is not a command,
so it goes to Qwen as a normal question.
"""
from __future__ import annotations

import re
from typing import Any

LANG_NAMES = {
    "en": r"english|anglais|ingliz\w*|ngliz\w*|إنجليزي\w*|الانجليزي\w*|انجليزي\w*",
    "fr": r"french|fran[cç]ais|fransa\w*|fransawi\w*|فرنسي\w*|الفرنسي\w*|الفرنسية",
    "ar": r"arabic|arabe|3arbi\w*|darija|darija|العربي\w*|عربي\w*|الدارجة",
    "es": r"spanish|espagnol|sbanyol\w*|إسباني\w*",
    "zh": r"chinese|chinois|mandarin|chinwi\w*|صيني\w*",
    "de": r"german|allemand|almani\w*|ألماني\w*",
    "it": r"italian|italien|talyani\w*|إيطالي\w*",
    "pt": r"portuguese|portugais|برتغالي\w*",
    "ru": r"russian|russe|روسي\w*",
    "tr": r"turkish|turc|تركي\w*",
    "ja": r"japanese|japonais|ياباني\w*",
    "ko": r"korean|coréen|كوري\w*",
    "nl": r"dutch|néerlandais|hollandais",
    "hi": r"hindi",
}
_LANG_RE = re.compile("|".join(f"(?P<{code}>{pattern})" for code, pattern in LANG_NAMES.items()), re.I)

_P = lambda pattern: re.compile(pattern, re.I)  # noqa: E731

CAMERA_ON = _P(r"\b(open|turn on|start|switch on|activate)\b.{0,12}\b(camera|cam)\b|ouvr\w* (la )?cam[ée]ra|allume\w* (la )?cam[ée]ra|"
               r"(7el|7al|7ell|ch3el)\w* (l)?cam[ie]ra|افتح الكاميرا|شغل الكاميرا")
CAMERA_OFF = _P(r"\b(close|turn off|stop|switch off)\b.{0,12}\b(camera|cam)\b|ferm\w* (la )?cam[ée]ra|[ée]tein\w* (la )?cam[ée]ra|"
                r"(sed|tfi)\w* (l)?cam[ie]ra|سد الكاميرا|طفي الكاميرا|أغلق الكاميرا")
PHOTO = _P(r"\b(take|snap|capture)\b.{0,10}\b(photo|picture|pic|shot|selfie)\b|prends? (une )?photo|fais (une )?photo|"
           r"\bsawer\b(?!.{0,8}vid)|\bsawarni\b|خود تصويرة|صور(?!.{0,6}فيديو)|التقط صورة")
VIDEO_START = _P(r"\b(record|take|start|film|shoot)\b.{0,12}\bvideo\b|start recording|filme\w*|enregistr\w* (une )?vid[ée]o|"
                 r"(sawer|sjjel|sajel)\w* (chi )?vid[ée]?o|سجل فيديو|صور فيديو")
VIDEO_STOP = _P(r"\bstop\b.{0,12}\b(video|recording|filming)\b|arr[êe]t\w* (la )?(vid[ée]o|l'enregistrement|de filmer)|"
                r"(7bes|wa9ef)\w* (l)?vid[ée]?o|وقف الفيديو|أوقف التسجيل")
TRANSLATE = _P(r"\b(translat\w*|interpret\w*)\b|tradui\w*|traduction|n?terjem\w*|n?tarjem\w*|ترجم\w*|ترجمة")
ANSWER_CALL = _P(r"\b(answer|pick up|accept)\b.{0,10}\b(call|phone)\b|r[ée]pond\w* (au|à l'|a l')?(appel|t[ée]l[ée]phone)|d[ée]croch\w*|"
                 r"jaweb\w* (l)?(appel|tilifoun)|هز التيليفون|رد على (المكالمة|الاتصال)")
DECLINE_CALL = _P(r"\b(decline|reject|hang up|refuse|ignore)\b.{0,10}\b(call|phone)?|raccroch\w*|refus\w* (l')?appel|"
                  r"(9te3|qte3)\w* (l)?(appel|tilifoun)|قطع المكالمة|ارفض المكالمة")
CALL = _P(r"^\s*(?:please\s+)?(?:call|phone|ring|appelle[rz]?|t[ée]l[ée]phone (?:à|a)|3ayet(?: l| 3la)?|3ayyet(?: l)?|"
          r"ttasel(?: b)?|اتصل ب|عيط ل|عيط على)\s+(?P<who>.+?)\s*[.!?]?\s*$")
SECONDS = _P(r"(\d+)\s*(s\b|sec\w*|seconde?s?|ثواني|ثانية)")
MINUTES = _P(r"(\d+)\s*(min\w*|دقيق\w*|d9i9\w*)")


def _languages(text: str) -> list[str]:
    found: list[str] = []
    for match in _LANG_RE.finditer(text):
        code = match.lastgroup
        if code and code not in found:
            found.append(code)
    return found


def _duration(text: str, default: int = 10) -> int:
    if m := MINUTES.search(text):
        return min(600, int(m.group(1)) * 60)
    if m := SECONDS.search(text):
        return max(2, min(600, int(m.group(1))))
    return default


QUESTION = _P(r"^\s*(how|why|what|when|which|who|where|is it|should|comment|pourquoi|quand|quel\w*|est-ce que|"
               r"kifach|kif|3lach|3lash|wach|chno|chnou|علاش|كيفاش|واش|شنو|كيف|لماذا|ما هو)\b")
FILLER = re.compile(r"\b(please|can|could|you|start|open|launch|turn|on|live|the|a|mode|conversation|translation|"
                    r"translator|translate|between|and|from|to|into|in|me|for|now|s'il|te|plait|plaît|lance|ouvre|"
                    r"active|la|le|les|de|du|des|en|entre|et|vers|à|a|traduction|traduis|traduire|mode|"
                    r"bghit|dir|l|w|mn|men|n?terjem\w*|n?tarjem\w*|tarjama|من|إلى|الى|و|ترجم\w*|ترجمة|بين|شغل|افتح)\b", re.I)


def _only_languages_left(text: str) -> bool:
    rest = _LANG_RE.sub(" ", text)
    rest = FILLER.sub(" ", rest)
    return not re.sub(r"[\s.,!?؟'’-]+", "", rest)


TIMER = _P(r"\b(timer|minuteur|countdown|chrono)\b|\b\d+\s*(min\w*|sec\w*)\s*(timer|minuteur)")
VOLUME_NUM = _P(r"\b(volume|son|sound|صوت)\b\D{0,12}(\d{1,3})\s*%?|(\d{1,3})\s*%?\s*(de )?(volume|son)")
VOLUME_UP = _P(r"\b(louder|volume up|turn (it )?up|plus fort|monte le son|augmente le son|t3li sout|علي الصوت)\b")
VOLUME_DOWN = _P(r"\b(quieter|softer|volume down|turn (it )?down|moins fort|baisse le son|naqqes sout|نقص الصوت)\b")
MUTE = _P(r"\b(mute|coupe le son|sans son|sked|سكت)\b")
BATTERY = _P(r"\b(battery|batterie|charge level|niveau de charge|batri|بطارية)\b")
OPEN_APP = _P(r"^\s*(?:please\s+)?(?:open|launch|start|ouvre|lance|7el|7ell|afta7|افتح|شغل)\s+(?:the\s+|l[ae']\s*|app\s+|application\s+)?"
              r"(?P<app>[A-Za-zÀ-ÿ][\w .'-]{1,28}?)\s*(?:app|application)?\s*[.!]?\s*$")
NOT_APPS = re.compile(r"camera|cam[ée]ra|translat|tradu|video|photo|website|site|door|window|porte|fen[êe]tre", re.I)


# ------------------------------------------------------------------ exact maths
_WORD_OPS = [
    (r"\b(multiplied by|times|fois|multipli[ée] par|f|ضرب|في)\b|[x×]", "*"),
    (r"\b(divided by|over|divis[ée] par|sur|3la|على|قسمة)\b|÷", "/"),
    (r"\b(plus|and|et|zayd|زائد)\b", "+"),
    (r"\b(minus|moins|na9es|ناقص)\b", "-"),
    (r"\b(to the power of|puissance)\b|\^", "**"),
    (r"\s*(percent of|pour ?cent de)\b|%\s*(of|de)\b", " /100* "),
]
_MATH_HINT = _P(r"\d\s*(\+|-|\*|/|x|×|÷|\^|%|times|plus|minus|divided|multiplied|fois|moins|sur|divis|multipli|percent|pour ?cent|ضرب|زائد|ناقص)\D{0,8}\d|"
                r"(square root|racine carr[ée]e?|جذر)\D{0,12}\d")


def _calc(text: str) -> str | None:
    import ast
    import math
    import operator
    if not _MATH_HINT.search(text):
        return None
    try:
        from . import mathsolve
        if mathsolve.AVAILABLE:
            return None        # the exact math engine handles it (more cases, and it never strips letters)
    except Exception:
        pass
    expr = text.lower().replace(",", ".")
    expr = re.sub(r"(square root of|racine carr[ée]e? de|جذر)\s*([\d.]+)", r"#(\2)", expr)
    for pattern, symbol in _WORD_OPS:
        expr = re.sub(pattern, f" {symbol} ", expr)
    expr = re.sub(r"[^\d.+\-*/()# ]", " ", expr)
    expr = re.sub(r"\s+", " ", expr).strip()
    if not re.search(r"\d", expr):
        return None
    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
           ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in ops:
            if isinstance(node.op, ast.Pow) and abs(ev(node.right)) > 100:
                raise ValueError("too big")
            return ops[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in ops:
            return ops[type(node.op)](ev(node.operand))
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "sqrt" and len(node.args) == 1:
            return math.sqrt(ev(node.args[0]))
        raise ValueError("unsupported")
    # keep the longest valid arithmetic run ("what is 25 * 12" -> "25 * 12")
    m = re.search(r"[\d(#][\d.+\-*/()# ]*[\d)]", expr)
    if not m:
        return None
    try:
        value = ev(ast.parse(m.group(0).replace("#", "sqrt"), mode="eval"))
    except Exception:
        return None
    if isinstance(value, float):
        value = round(value, 6)
        if value.is_integer():
            value = int(value)
    shown = m.group(0).replace("**", "^").replace("/100*", "% of ").replace("*", "×").replace("/", "÷").replace("#", "√")
    return f"{' '.join(shown.split())} = {value}"


MY_NAME = _P(r"^\s*(?:hi,?\s+|hello,?\s+)?(?:my name is|my name's|call me|je m'appelle|appelle[- ]moi|mon nom est|smiti|smitni|سميتي|اسمي)\s+"
             r"(?P<n>[A-Za-zÀ-ÿ\u0600-\u06FF][\w\-' \u0600-\u06FF]{1,24}?)\s*[.!]?\s*$")
YOUR_NAME = _P(r"^\s*(?:your name is|your name will be|i'?ll call you|i will call you|call yourself|from now on you(?:'re| are) called|"
               r"tu t'appelles|ton nom est|je vais t'appeler|ton nom sera|smitek|smiytek|سميتك|اسمك)\s+"
               r"(?P<n>[A-Za-zÀ-ÿ\u0600-\u06FF][\w\-' \u0600-\u06FF]{1,20}?)\s*[.!]?\s*$")


ASKED_LANGUAGES = _P(r"(which|what) (two )?languages|quelles? langues|ach men lougha|chmen lougha|أي لغ|ما هي اللغ|"
                     r"translat\w*.{0,40}\?|tradu\w*.{0,40}\?")


def match(text: str, last_assistant: str = "") -> dict[str, Any] | None:
    """Return {'name', 'args', 'say', 'device'} for an instant command, or None.

    `last_assistant` is the AI's previous reply, so short follow-ups ("English and French"
    after "Which languages?") still run instantly."""
    t = (text or "").strip()
    if not t or len(t) > 140:
        return None
    if last_assistant and ASKED_LANGUAGES.search(last_assistant):
        langs = _languages(t)
        if langs and _only_languages_left(t):
            args: dict[str, Any] = {"language_b": langs[0]} if len(langs) == 1 else {"language_a": langs[0], "language_b": langs[1]}
            return {"name": "open_translator", "args": args, "say": "Translator on. Go ahead.", "device": True}
    lang = "fr" if re.search(r"m'appelle|appelle-moi|mon nom|t'appelles|ton nom|t'appeler", t, re.I) else \
        "ary" if re.search(r"smiti|smitni|smitek|smiytek", t, re.I) else "ar" if re.search(r"[\u0600-\u06FF]", t) else "en"
    not_a_name = {"comment", "quoi", "what", "how", "who", "chkoun", "chnou", "not", "pas"}
    if "?" not in t and (m := MY_NAME.match(t)) and m.group("n").split()[0].lower() not in not_a_name:
        return {"name": "set_user_name", "args": {"name": m.group("n").strip().title(), "lang": lang}, "say": None, "device": False}
    if "?" not in t and (m := YOUR_NAME.match(t)) and m.group("n").split()[0].lower() not in not_a_name:
        return {"name": "set_assistant_name", "args": {"name": m.group("n").strip().title(), "lang": lang}, "say": None, "device": False}
    # Exact maths: small models get arithmetic wrong, so it is computed here.
    if answer := _calc(t):
        return {"name": "calculate", "args": {"expression": t}, "say": answer, "device": True}
    # Device status questions are answered instantly even when phrased as questions.
    if BATTERY.search(t):
        return {"name": "device_status", "args": {}, "say": None, "device": False}
    if QUESTION.search(t):
        return None
    if TIMER.search(t) and (SECONDS.search(t) or MINUTES.search(t)):
        seconds = _duration(t, default=60)
        minutes = round(seconds / 60, 2)
        label = f"{int(seconds)} second" if seconds < 60 else f"{minutes:g} minute"
        return {"name": "set_timer", "args": {"minutes": minutes}, "say": f"{label} timer started.", "device": True}
    if m := VOLUME_NUM.search(t):
        level = int(m.group(2) or m.group(3))
        return {"name": "set_volume", "args": {"percent": level}, "say": None, "device": False}
    if MUTE.search(t):
        return {"name": "set_volume", "args": {"percent": 0}, "say": None, "device": False}
    if VOLUME_UP.search(t):
        return {"name": "set_volume", "args": {"percent": 80}, "say": None, "device": False}
    if VOLUME_DOWN.search(t):
        return {"name": "set_volume", "args": {"percent": 30}, "say": None, "device": False}
    # Order matters: "stop the video" before "video", "take a video" before "take a photo".
    if VIDEO_STOP.search(t):
        return {"name": "stop_video", "args": {}, "say": "Video saved.", "device": True}
    if VIDEO_START.search(t):
        seconds = _duration(t)
        return {"name": "take_video", "args": {"seconds": seconds}, "say": f"Recording for {seconds} seconds.", "device": True}
    if PHOTO.search(t):
        return {"name": "take_photo", "args": {}, "say": "Photo taken.", "device": True}
    if CAMERA_OFF.search(t):
        return {"name": "camera", "args": {"on": False}, "say": "Camera off.", "device": True}
    if CAMERA_ON.search(t):
        return {"name": "camera", "args": {"on": True}, "say": "Camera on.", "device": True}
    if ANSWER_CALL.search(t):
        return {"name": "answer_call", "args": {}, "say": None, "device": False}
    if DECLINE_CALL.search(t) and re.search(r"call|phone|appel|t[ée]l[ée]phone|tilifoun|مكالمة|raccroch", t, re.I):
        return {"name": "decline_call", "args": {}, "say": None, "device": False}
    if TRANSLATE.search(t) and _only_languages_left(t):
        # Only "start translation (between X and Y)" opens live translation;
        # "translate hello to French" has other words, so it is a question for the model.
        langs = _languages(t)
        args: dict[str, Any] = {}
        if len(langs) == 1:
            args["language_b"] = langs[0]
        elif len(langs) > 1:
            args["language_a"], args["language_b"] = langs[0], langs[1]
        return {"name": "open_translator", "args": args, "say": "Translator on. Go ahead.", "device": True}
    if (m := OPEN_APP.match(t)) and not NOT_APPS.search(m.group("app")):
        return {"name": "open_app", "args": {"name": m.group("app").strip().title() if m.group("app").islower() else m.group("app").strip()},
                "say": None, "device": False}
    if m := CALL.match(t):
        who = m.group("who").strip()
        if who and len(who) <= 40 and not re.search(r"\b(me|back later|it)\b$", who, re.I):
            return {"name": "call_contact", "args": {"name": who}, "say": None, "device": False}
    return None
