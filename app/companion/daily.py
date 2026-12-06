"""Everyday helpers that answer instantly, without the language model.

Reminders and alarms, shopping and to-do lists, quick notes, currency, units and prayer times.
Everything is stored on this Mac (data/daily.json); only currency rates and prayer times use
the internet, and both are cached so they keep working offline.
"""
from __future__ import annotations

import re
import threading
import time
import urllib.parse
from datetime import datetime, timedelta
from typing import Any

from .settings import DATA, config, load_json, save_json

FILE = DATA / "daily.json"
_lock = threading.Lock()

_P = lambda pattern: re.compile(pattern, re.I)  # noqa: E731


def _load() -> dict[str, Any]:
    data = load_json(FILE, {})
    if not isinstance(data, dict):
        data = {}
    data.setdefault("reminders", [])
    data.setdefault("lists", {})
    data.setdefault("notes", [])
    return data


def _save(data: dict[str, Any]) -> None:
    save_json(FILE, data)


def _french(text: str) -> bool:
    return bool(re.search(r"\b(rappelle|ajoute|liste|courses|combien|dans|demain|prends|note que|mes |ma |pri[èe]re|"
                          r"r[ée]veil|enl[èe]ve|supprime|vide)\b", text, re.I))


# ------------------------------------------------------------------ time phrases
NUM_WORDS = {"a": 1, "an": 1, "one": 1, "un": 1, "une": 1, "two": 2, "deux": 2, "three": 3, "trois": 3, "four": 4,
             "quatre": 4, "five": 5, "cinq": 5, "ten": 10, "dix": 10, "fifteen": 15, "quinze": 15, "twenty": 20,
             "vingt": 20, "thirty": 30, "trente": 30, "half an": 0.5, "une demi": 0.5, "wa7ed": 1, "jouj": 2, "tlata": 3}
IN_TIME = _P(r"\b(?:in|dans|men daba|f|after|apr[èe]s)\s+(?P<n>\d+(?:[.,]\d+)?|half an|une demi|an?|one|two|three|four|five|ten|"
             r"fifteen|twenty|thirty|une?|deux|trois|quatre|cinq|dix|quinze|vingt|trente|wa7ed|jouj|tlata)\s*"
             r"(?P<u>seconds?|secs?|s\b|minutes?|mins?|min\b|m\b|hours?|hrs?|h\b|heures?|d9i9a|d9aye9|sa3a|sa3at|days?|jours?)")
AT_TIME = _P(r"\b(?:at|à|a|vers|around|for|pour|m3a|f)\s+(?P<h>\d{1,2})(?:[:h.](?P<m>\d{2})|h\b)?\s*(?P<ap>a\.?m\.?|p\.?m\.?)?"
             r"(?!\s*(?:minutes?|mins?|hours?|heures?|seconds?|%|euros?|km|kg))")
TOMORROW = _P(r"\b(tomorrow|demain|ghedda|ghda)\b")
TONIGHT = _P(r"\b(tonight|this evening|ce soir|had lil)\b")


def parse_when(text: str, now: datetime | None = None, morning: bool = False) -> datetime | None:
    """`morning`: an alarm "at 7" means 7 in the morning (the next one), not 19:00."""
    now = now or datetime.now()
    if m := IN_TIME.search(text):
        raw = m.group("n").lower().replace(",", ".")
        n = float(raw) if re.match(r"\d", raw) else float(NUM_WORDS.get(raw, 1))
        u = m.group("u").lower()
        if u.startswith(("s",)) and not u.startswith("sa3"):
            delta = timedelta(seconds=n)
        elif u.startswith(("h", "sa3")):
            delta = timedelta(hours=n)
        elif u.startswith(("d", "j")) and not u.startswith("d9"):
            delta = timedelta(days=n)
        else:
            delta = timedelta(minutes=n)
        return now + delta
    if m := AT_TIME.search(text):
        h, mnt = int(m.group("h")), int(m.group("m") or 0)
        ap = (m.group("ap") or "").lower().replace(".", "")
        if ap == "pm" and h < 12:
            h += 12
        elif ap == "am" and h == 12:
            h = 0
        elif not ap and h < 12 and TONIGHT.search(text):
            h += 12
        if h > 23 or mnt > 59:
            return None
        when = now.replace(hour=h, minute=mnt, second=0, microsecond=0)
        if TOMORROW.search(text):
            when += timedelta(days=1)
        elif when <= now:
            # "at 7" said at 15:00 means 19:00 when that is still today, otherwise tomorrow morning
            if not ap and not morning and h < 12 and when + timedelta(hours=12) > now:
                when += timedelta(hours=12)
            else:
                when += timedelta(days=1)
        return when
    if TOMORROW.search(text):
        return (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    return None


def say_when(when: datetime, now: datetime | None = None, fr: bool = False) -> str:
    now = now or datetime.now()
    seconds = (when - now).total_seconds()
    clock = when.strftime("%H:%M")
    if seconds < 3600:
        mins = max(1, round(seconds / 60))
        if seconds < 60:
            return f"dans {int(seconds)} secondes" if fr else f"in {int(seconds)} seconds"
        return f"dans {mins} minute{'s' if mins > 1 else ''}" if fr else f"in {mins} minute{'s' if mins > 1 else ''}"
    if when.date() == now.date():
        return f"à {clock}" if fr else f"at {clock}"
    if when.date() == (now + timedelta(days=1)).date():
        return f"demain à {clock}" if fr else f"tomorrow at {clock}"
    return when.strftime("le %d/%m à %H:%M") if fr else when.strftime("on %A %d %B at %H:%M")


# ------------------------------------------------------------------ reminders and alarms
REMIND = _P(r"^\s*(?:hey\s+\w+,?\s*)?(?:please\s+|can you\s+|could you\s+)?(remind me|set (?:a |an )?reminder|rappelle[- ]moi|"
            r"fais[- ]moi penser|fakarni|fekerni|ftakarni|ذكرني)\b")
ALARM = _P(r"\b(set (?:an |the |my )?alarm|wake me(?: up)?|alarm (?:for|at)|r[ée]veille[- ]moi|mets? (?:un |le )?r[ée]veil|"
           r"(?:un |le )?r[ée]veil (?:à|a|pour)|fi9ni|fay9ni|فيقني)\b")
LIST_REMINDERS = _P(r"\b(my reminders|what are my reminders|any reminders|show (?:me )?(?:my )?reminders|list (?:my )?reminders|"
                    r"mes rappels|quels sont mes rappels|my alarms|mes r[ée]veils|what do i have (?:today|planned))\b")
CLEAR_REMINDERS = _P(r"\b(cancel|delete|clear|remove|supprime|annule|efface)\b.{0,20}\b(reminders?|alarms?|rappels?|r[ée]veils?)\b")


def _reminder_text(text: str) -> str:
    t = REMIND.sub("", text, count=1)
    t = IN_TIME.sub("", t)
    t = AT_TIME.sub("", t)
    t = TOMORROW.sub("", t)
    t = TONIGHT.sub("", t)
    t = re.sub(r"^\s*(?:to|that|about|of|de|d'|qu[e']|que je dois|bach|nkhalass|n)\s+", "", t.strip(), flags=re.I)
    t = re.sub(r"^(?:d'|qu')", "", t.strip(), flags=re.I)
    t = re.sub(r"\s+(?:to|de)\s*$", "", t.strip(), flags=re.I)
    return re.sub(r"\s+", " ", t).strip(" ,.!?") or ""


def add_reminder(text: str, when: datetime, kind: str = "reminder") -> dict[str, Any]:
    item = {"id": int(time.time() * 1000), "text": text, "due": when.timestamp(), "kind": kind, "done": False}
    with _lock:
        data = _load()
        data["reminders"].append(item)
        data["reminders"] = [r for r in data["reminders"] if not r.get("done") or r["due"] > time.time() - 86400][-200:]
        _save(data)
    try:   # also in the Mac's Reminders app, so the iPhone gets it too (best effort)
        from . import tools
        if kind == "reminder" and tools._mac():
            threading.Thread(target=tools.add_reminder, args=(text, when.strftime("%Y-%m-%d %H:%M")), daemon=True).start()
    except Exception:
        pass
    return item


def upcoming(limit: int = 5) -> list[dict[str, Any]]:
    with _lock:
        items = [r for r in _load()["reminders"] if not r.get("done")]
    return sorted(items, key=lambda r: r["due"])[:limit]


def due() -> list[dict[str, Any]]:
    """Reminders whose time has come; each is returned once (the page speaks it)."""
    now = time.time()
    out = []
    with _lock:
        data = _load()
        for r in data["reminders"]:
            if not r.get("done") and r["due"] <= now:
                r["done"] = True
                out.append(r)
        if out:
            _save(data)
    return out


def delete_reminder(rid: int) -> bool:
    with _lock:
        data = _load()
        before = len(data["reminders"])
        data["reminders"] = [r for r in data["reminders"] if r.get("id") != rid]
        _save(data)
        return len(data["reminders"]) < before


def announce(r: dict[str, Any]) -> str:
    fr = _french(r.get("text", ""))
    if r.get("kind") == "alarm":
        return "C'est l'heure, Ayoub. Réveil !" if fr else f"It's {datetime.now():%H:%M}. Time to get up."
    return f"Rappel : {r['text']}." if fr else f"Reminder: {r['text']}."


# ------------------------------------------------------------------ lists
LIST_NAMES = {
    "shopping": r"shopping|grocery|groceries|courses|commissions|l9adya|t9edya|التقدية",
    "todo": r"to-?do|tasks?|t[âa]ches?|choses? [àa] faire",
}
_ANY_LIST = "|".join(LIST_NAMES.values())
ADD_LIST = _P(rf"^\s*(?:please\s+)?(?:add|put|ajoute[rz]?|mets?|zid)\s+(?P<items>.+?)\s+(?:to|on|in|onto|à|a|dans|sur|f)\s+"
              rf"(?:my|the|ma|la|mes|les)?\s*(?:liste\s+(?:de|des|d')?\s*)?(?P<list>{_ANY_LIST})(?:\s+list|\s+liste)?\s*[.!]?\s*$")
READ_LIST = _P(rf"\b(?:what'?s|what is|read|show|tell me|qu'est-ce qu'il y a|lis|montre|chnou kayn)\b.{{0,25}}\b(?P<list>{_ANY_LIST})\b")
REMOVE_LIST = _P(rf"^\s*(?:please\s+)?(?:remove|delete|take|cross off|tick off|enl[èe]ve|supprime|retire|7ayed)\s+(?P<items>.+?)\s+"
                 rf"(?:from|off|de|du|des|men)\s+(?:my|the|ma|la)?\s*(?:liste\s+(?:de|des|d')?\s*)?(?P<list>{_ANY_LIST})(?:\s+list|\s+liste)?\s*[.!]?\s*$")
CLEAR_LIST = _P(rf"\b(?:clear|empty|reset|vide|efface|supprime)\b.{{0,15}}\b(?P<list>{_ANY_LIST})\b")


def _which(name: str) -> str:
    for key, pattern in LIST_NAMES.items():
        if re.search(pattern, name, re.I):
            return key
    return "todo"


def _split_items(text: str) -> list[str]:
    parts = re.split(r"\s*(?:,|;|\band\b|\bet\b|\bw\b|&)\s*", text, flags=re.I)
    out = []
    for p in parts:
        p = re.sub(r"^(?:some|a|an|the|des|du|de la|de l'|un|une|le|la|les)\s+", "", p.strip(), flags=re.I).strip(" .!")
        if p:
            out.append(p)
    return out


def list_items(name: str) -> list[str]:
    with _lock:
        return list(_load()["lists"].get(name, []))


def _speak_list(items: list[str], fr: bool) -> str:
    if len(items) == 1:
        return items[0]
    joiner = " et " if fr else " and "
    return ", ".join(items[:-1]) + joiner + items[-1]


LIST_LABEL = {"shopping": ("shopping list", "liste de courses"), "todo": ("to-do list", "liste de tâches")}


# ------------------------------------------------------------------ notes
NOTE = _P(r"^\s*(?:please\s+)?(?:take a note|make a note|note|write down|jot down|prends? (?:une )?note|note(?:r)?|kteb)\s*"
          r"(?:that|que|qu'|:|-)?\s*(?P<text>.{3,})$")
READ_NOTES = _P(r"\b(read|show|what are|tell me)\b.{0,10}\b(my )?notes\b|\b(lis|montre)[- ](?:moi )?mes notes\b|\bmes notes\b")


# ------------------------------------------------------------------ currency
CURRENCIES = {
    "EUR": r"euros?|eur|€", "USD": r"dollars?|usd|\$|bucks", "MAD": r"dirhams?|mad|dh|drahem|درهم",
    "GBP": r"pounds?|gbp|£|livres? sterling|sterling", "CNY": r"yuans?|rmb|cny|renminbi|元", "JPY": r"yens?|jpy|¥",
    "CHF": r"francs? suisses?|swiss francs?|chf", "CAD": r"canadian dollars?|dollars? canadiens?|cad",
    "AED": r"dirhams? (?:emirati|uae|des [ée]mirats)|aed", "SAR": r"riyals?|sar", "TRY": r"turkish lira|livres? turques?|try|lira",
    "DZD": r"dinars? alg[ée]riens?|dzd", "TND": r"dinars? tunisiens?|tnd", "XOF": r"francs? cfa|cfa|xof",
}
_CUR = "|".join(f"(?:{p})" for p in CURRENCIES.values())
CONVERT_CUR = _P(rf"(?P<amount>\d+(?:[.,]\d+)?)\s*(?P<from>{_CUR})\s*(?:in|to|into|en|=|b|ب|equals|en combien de)\s*(?P<to>{_CUR})\b")
RATE = _P(rf"\b(?:rate|taux|exchange|change|sarf|الصرف)\b.{{0,20}}?(?P<from>{_CUR})\b.{{0,8}}?(?P<to>{_CUR})\b")
RATE2 = _P(rf"(?P<from>{_CUR})\s*(?:to|/|-|vs|en|contre)?\s*(?P<to>{_CUR})\s+(?:exchange\s+)?(?:rate|taux|today|aujourd'hui)\b")
_rates: dict[str, Any] = {}


def _code(name: str) -> str | None:
    for code, pattern in CURRENCIES.items():
        if re.fullmatch(pattern, name.strip(), re.I):
            return code
    return None


def rates() -> dict[str, float] | None:
    """Daily rates against the euro (open.er-api.com, free, no key). Cached for 6 hours and on disk."""
    cache = DATA / "rates.json"
    if _rates.get("at", 0) > time.time() - 6 * 3600:
        return _rates["rates"]
    try:
        from . import web
        if config().get("online_mode", True):
            data = web._json("https://open.er-api.com/v6/latest/EUR", timeout=5)
            if data.get("result") == "success" and data.get("rates"):
                _rates.update(at=time.time(), rates=data["rates"])
                save_json(cache, _rates)
                return _rates["rates"]
    except Exception as exc:
        print(f"[daily] rates: {exc}", flush=True)
    saved = load_json(cache, {})
    if saved.get("rates"):
        _rates.update(saved)
        return saved["rates"]
    return None


def _money(x: float) -> str:
    return f"{x:,.2f}".replace(",", " ") if x < 1000 else f"{x:,.0f}".replace(",", " ")


# ------------------------------------------------------------------ units
UNITS = {   # name pattern -> (dimension, factor to base unit)
    r"km|kilom[eè]tres?|kilometers?": ("len", 1000), r"miles?": ("len", 1609.344), r"m|m[eè]tres?|meters?": ("len", 1),
    r"cm|centim[eè]tres?|centimeters?": ("len", 0.01), r"inch(?:es)?|pouces?|in": ("len", 0.0254),
    r"f(?:ee|oo)?t|pieds?": ("len", 0.3048), r"yards?": ("len", 0.9144),
    r"kg|kilos?|kilogrammes?|kilograms?": ("mass", 1), r"g|grammes?|grams?": ("mass", 0.001),
    r"lbs?|pounds?|livres?": ("mass", 0.45359237), r"oz|ounces?|onces?": ("mass", 0.0283495),
    r"l|litres?|liters?": ("vol", 1), r"ml|millilitres?|milliliters?": ("vol", 0.001), r"gallons?": ("vol", 3.78541),
    r"km/h|kmh|kph": ("speed", 1 / 3.6), r"mph": ("speed", 0.44704),
}
_UNIT = "|".join(f"(?:{p})" for p in sorted(UNITS, key=len, reverse=True))
CONVERT_UNIT = _P(rf"(?P<n>-?\d+(?:[.,]\d+)?)\s*(?P<from>{_UNIT})\s+(?:in|to|into|en|=)\s+(?P<to>{_UNIT})\b")
TEMP = _P(r"(?P<n>-?\d+(?:[.,]\d+)?)\s*(?:°|degrees?|degr[ée]s?)?\s*(?P<from>celsius|fahrenheit|c|f)\b\s+(?:in|to|into|en)\s+"
          r"(?:°|degrees?\s+|degr[ée]s?\s+)?(?P<to>celsius|fahrenheit|c|f)\b")


def _unit(name: str) -> tuple[str, float, str] | None:
    for pattern, (dim, factor) in UNITS.items():
        if re.fullmatch(pattern, name.strip(), re.I):
            return dim, factor, pattern
    return None


def _num(x: float) -> str:
    return f"{x:.0f}" if abs(x - round(x)) < 0.005 and abs(x) >= 10 else f"{x:.2f}".rstrip("0").rstrip(".")


# ------------------------------------------------------------------ prayer times
PRAYERS = {"Fajr": r"fajr|sobh|sbe7|subh|الفجر|الصبح", "Dhuhr": r"dhuhr|duhr|zuhr|dohr|dhor|الظهر|d[h]?hor",
           "Asr": r"asr|l3sar|3asr|العصر", "Maghrib": r"maghrib|maghreb|lmeghrib|المغرب", "Isha": r"isha|l3icha|3icha|العشاء"}
PRAYER = _P(r"\b(prayer times?|horaires? (?:de|des) pri[èe]res?|heures? de (?:la )?pri[èe]re|mawa9it|mawaqit|wa9t (?:s|ss)ala|"
            r"next prayer|prochaine pri[èe]re|adhan|athan|salat|sala|مواقيت الصلاة|وقت الصلاة|"
            r"(?:when|what time|quelle heure|wa9tach|imta|fu9ach)\b.{0,15}\b(?:fajr|dhuhr|duhr|zuhr|dohr|asr|maghrib|maghreb|isha|sobh))\b")
_prayer_cache: dict[str, Any] = {}


def prayer_times(day: datetime | None = None) -> dict[str, str] | None:
    day = day or datetime.now()
    city = (config().get("home_city") or "Paris").strip()
    key = f"{city}|{day:%Y-%m-%d}"
    if key in _prayer_cache:
        return _prayer_cache[key]
    saved = load_json(DATA / "prayer.json", {})
    if key in saved:
        _prayer_cache[key] = saved[key]
        return saved[key]
    try:
        from . import web
        method = int(config().get("prayer_method", 12))    # 12 = Union des Organisations Islamiques de France
        country = (config().get("home_country") or "France").strip()
        q = urllib.parse.urlencode({"city": city, "country": country, "method": method})
        try:
            data = web._json(f"https://api.aladhan.com/v1/timingsByCity/{day:%d-%m-%Y}?{q}", timeout=6)
        except Exception:
            data = web._json(f"https://api.aladhan.com/v1/timingsByCity?{q}", timeout=6)
        t = data["data"]["timings"]
        times = {k: t[k][:5] for k in ("Fajr", "Sunrise", "Dhuhr", "Asr", "Maghrib", "Isha")}
    except Exception as exc:
        print(f"[daily] prayer times: {exc}", flush=True)
        return None
    _prayer_cache[key] = times
    saved = {k: v for k, v in saved.items() if k.split("|")[-1] >= f"{day - timedelta(days=2):%Y-%m-%d}"}
    saved[key] = times
    save_json(DATA / "prayer.json", saved)
    return times


# ------------------------------------------------------------------ match / execute
def match(text: str) -> dict[str, Any] | None:
    t = (text or "").strip()
    if not t or len(t) > 200:
        return None
    if CLEAR_REMINDERS.search(t):
        return {"kind": "clear_reminders"}
    if LIST_REMINDERS.search(t):
        return {"kind": "list_reminders"}
    if ALARM.search(t):
        when = parse_when(t, morning=True)
        return {"kind": "alarm", "when": when} if when else {"kind": "ask_when", "what": "alarm"}
    if REMIND.search(t):
        when = parse_when(t)
        what = _reminder_text(t)
        if not when:
            return {"kind": "ask_when", "what": what or "reminder"}
        return {"kind": "remind", "when": when, "text": what or "your reminder"}
    if m := REMOVE_LIST.match(t):
        return {"kind": "list_remove", "list": _which(m.group("list")), "items": _split_items(m.group("items"))}
    if m := ADD_LIST.match(t):
        return {"kind": "list_add", "list": _which(m.group("list")), "items": _split_items(m.group("items"))}
    if m := CLEAR_LIST.search(t):
        return {"kind": "list_clear", "list": _which(m.group("list"))}
    if m := READ_LIST.search(t):
        return {"kind": "list_read", "list": _which(m.group("list"))}
    if READ_NOTES.search(t):
        return {"kind": "notes_read"}
    if (m := NOTE.match(t)) and not re.search(r"\b(note (that )?(this|it) (is|was))\b|\?$", t, re.I):
        return {"kind": "note", "text": m.group("text").strip()}
    if m := CONVERT_CUR.search(t):
        f, to = _code(m.group("from")), _code(m.group("to"))
        if f and to and f != to:
            return {"kind": "currency", "amount": float(m.group("amount").replace(",", ".")), "from": f, "to": to}
    if m := (RATE.search(t) or RATE2.search(t)):
        f, to = _code(m.group("from")), _code(m.group("to"))
        if f and to and f != to:
            return {"kind": "currency", "amount": 1.0, "from": f, "to": to}
    if m := TEMP.search(t):
        return {"kind": "temp", "n": float(m.group("n").replace(",", ".")), "from": m.group("from")[0].lower(),
                "to": m.group("to")[0].lower()}
    if m := CONVERT_UNIT.search(t):
        a, b = _unit(m.group("from")), _unit(m.group("to"))
        if a and b and a[0] == b[0] and a[2] != b[2]:
            return {"kind": "unit", "n": float(m.group("n").replace(",", ".")), "from": m.group("from"), "to": m.group("to"),
                    "a": a[1], "b": b[1]}
    if PRAYER.search(t):
        which = next((k for k, p in PRAYERS.items() if re.search(rf"\b(?:{p})\b", t, re.I)), None)
        nxt = bool(re.search(r"next|prochaine|jaya|الجاية|التالية", t, re.I))
        return {"kind": "prayer", "which": which, "next": nxt}
    return None


def execute(cmd: dict[str, Any], question: str) -> tuple[bool, str, str]:
    """Run a daily command: (ok, what to say, short label)."""
    fr = _french(question)
    kind = cmd["kind"]
    now = datetime.now()
    if kind == "remind":
        add_reminder(cmd["text"], cmd["when"])
        when = say_when(cmd["when"], now, fr)
        return True, (f"Je te le rappelle {when} : {cmd['text']}." if fr
                      else f"I'll remind you {when} to {cmd['text']}." if not cmd["text"].startswith("your ")
                      else f"Reminder set {when}."), "Reminder"
    if kind == "alarm":
        add_reminder("Alarm", cmd["when"], kind="alarm")
        return True, (f"Réveil réglé {say_when(cmd['when'], now, True)}." if fr
                      else f"Alarm set {say_when(cmd['when'], now)}."), "Alarm"
    if kind == "ask_when":
        return False, ("Pour quand ? Par exemple : dans 20 minutes, ou demain à 9h." if fr
                       else "When should I remind you? For example: in 20 minutes, or tomorrow at 9."), "Reminder"
    if kind == "list_reminders":
        items = upcoming()
        if not items:
            return True, ("Tu n'as aucun rappel." if fr else "You have no reminders."), "Reminders"
        parts = [f"{r['text']} {say_when(datetime.fromtimestamp(r['due']), now, fr)}" for r in items[:4]]
        head = (f"Tu as {len(items)} rappel{'s' if len(items) > 1 else ''} : " if fr
                else f"You have {len(items)} reminder{'s' if len(items) > 1 else ''}: ")
        return True, head + "; ".join(parts) + ".", "Reminders"
    if kind == "clear_reminders":
        with _lock:
            data = _load()
            n = len([r for r in data["reminders"] if not r.get("done")])
            data["reminders"] = []
            _save(data)
        return True, (f"{n} rappel(s) supprimé(s)." if fr else f"Done, {n} reminder{'s' if n != 1 else ''} cleared."), "Reminders"
    if kind in ("list_add", "list_remove", "list_clear", "list_read"):
        name = cmd["list"]
        label = LIST_LABEL[name][1 if fr else 0]
        with _lock:
            data = _load()
            items = data["lists"].setdefault(name, [])
            if kind == "list_add":
                added = [i for i in cmd["items"] if i.lower() not in (x.lower() for x in items)]
                items.extend(added)
                _save(data)
                said = (f"J'ai ajouté {_speak_list(cmd['items'], True)} à ta {label}." if fr
                        else f"Added {_speak_list(cmd['items'], False)} to your {label}.")
            elif kind == "list_remove":
                low = [i.lower() for i in cmd["items"]]
                before = len(items)
                items[:] = [x for x in items if x.lower() not in low]
                _save(data)
                said = ((f"C'est retiré de ta {label}." if fr else f"Removed from your {label}.") if len(items) < before
                        else (f"Ce n'était pas sur ta {label}." if fr else f"That wasn't on your {label}."))
            elif kind == "list_clear":
                items.clear()
                _save(data)
                said = f"Ta {label} est vide." if fr else f"Your {label} is cleared."
            else:
                said = ((f"Sur ta {label} : {_speak_list(items, True)}." if fr else f"On your {label}: {_speak_list(items, False)}.")
                        if items else (f"Ta {label} est vide." if fr else f"Your {label} is empty."))
        return True, said, "Lists"
    if kind == "note":
        with _lock:
            data = _load()
            data["notes"].append({"at": now.strftime("%Y-%m-%d %H:%M"), "text": cmd["text"]})
            data["notes"] = data["notes"][-300:]
            _save(data)
        return True, ("C'est noté." if fr else "Noted."), "Notes"
    if kind == "notes_read":
        notes = _load()["notes"][-5:]
        if not notes:
            return True, ("Tu n'as pas encore de notes." if fr else "You have no notes yet."), "Notes"
        return True, ("Tes dernières notes : " if fr else "Your latest notes: ") + "; ".join(n["text"] for n in reversed(notes)) + ".", "Notes"
    if kind == "currency":
        r = rates()
        if not r or cmd["from"] not in r or cmd["to"] not in r:
            return False, ("Je n'ai pas les taux de change pour l'instant." if fr else "I can't get exchange rates right now."), "Currency"
        value = cmd["amount"] / r[cmd["from"]] * r[cmd["to"]]
        amount = _num(cmd["amount"])
        said = (f"{amount} {cmd['from']} font environ {_money(value)} {cmd['to']}." if fr
                else f"{amount} {cmd['from']} is about {_money(value)} {cmd['to']}.")
        age = (time.time() - _rates.get("at", time.time())) / 3600
        if age > 30:
            said += " (taux d'il y a quelques jours)" if fr else " (rates from a few days ago)"
        return True, said, "Currency"
    if kind == "temp":
        n = cmd["n"]
        if cmd["from"] == cmd["to"]:
            value = n
        elif cmd["from"] == "c":
            value = n * 9 / 5 + 32
        else:
            value = (n - 32) * 5 / 9
        names = {"c": "Celsius", "f": "Fahrenheit"}
        return True, f"{_num(n)}° {names[cmd['from']]} = {_num(value)}° {names[cmd['to']]}.", "Convert"
    if kind == "unit":
        value = cmd["n"] * cmd["a"] / cmd["b"]
        return True, f"{_num(cmd['n'])} {cmd['from']} = {_num(value)} {cmd['to']}.", "Convert"
    if kind == "prayer":
        times = prayer_times(now)
        if not times:
            return False, ("Je n'arrive pas à obtenir les horaires de prière." if fr else "I can't get prayer times right now."), "Prayer"
        city = config().get("home_city") or "Paris"
        if cmd.get("which"):
            return True, (f"{cmd['which']} à {city} : {times[cmd['which']]}." if fr
                          else f"{cmd['which']} in {city} is at {times[cmd['which']]}."), "Prayer"
        upcoming_p = [(k, v) for k, v in times.items() if k != "Sunrise" and v > now.strftime("%H:%M")]
        if cmd.get("next") or upcoming_p:
            if upcoming_p:
                k, v = upcoming_p[0]
                h, m = map(int, v.split(":"))
                mins = (h * 60 + m) - (now.hour * 60 + now.minute)
                left = f"{mins // 60} h {mins % 60:02d}" if mins >= 60 else f"{mins} min"
                if cmd.get("next"):
                    return True, (f"La prochaine prière est {k} à {v}, dans {left}." if fr
                                  else f"Next prayer is {k} at {v}, in {left}."), "Prayer"
        listing = ", ".join(f"{k} {v}" for k, v in times.items() if k != "Sunrise")
        return True, (f"Horaires de prière à {city} aujourd'hui : {listing}." if fr
                      else f"Prayer times in {city} today: {listing}."), "Prayer"
    return False, "", ""


def overview() -> dict[str, Any]:
    with _lock:
        data = _load()
    pending = sorted([r for r in data["reminders"] if not r.get("done")], key=lambda r: r["due"])
    return {"reminders": pending, "lists": data["lists"], "notes": data["notes"][-30:][::-1]}
