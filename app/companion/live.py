"""Live essentials answered instantly, without the model: time, date, weather, news and a daily briefing.

Weather (for the home city) and headlines are refreshed in the background every 15 minutes while online,
so "what's the weather?" is answered in a fraction of a second. Offline, the last known values are used
and the answer says how old they are.
"""
from __future__ import annotations

import re
import threading
import time
from datetime import datetime
from typing import Any

from . import web
from .settings import config

_lock = threading.Lock()
_cache: dict[str, Any] = {}          # "weather:<lang>", "news:<lang>" -> {"data", "at"}
REFRESH = 15 * 60
_started = False

DAYS = {"fr": ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]}
MONTHS = {"fr": ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
                 "novembre", "décembre"]}

# ------------------------------------------------------------------ what was asked
TIME_Q = re.compile(r"\b(what(?:'s| is)? the time|what time is it|time is it|tell me the time|current time|"
                    r"quelle heure|il est quelle heure|l'heure qu'il est|ch[h7]al f(?:i)? (?:l)?sa3a|ch7al sa3a|"
                    r"كم الساعة|شحال فالساعة|الساعة كم)\b", re.I)
DATE_Q = re.compile(r"\b(what(?:'s| is)? (?:the )?date|today'?s date|what day is (?:it|today)|which day is (?:it|today)|"
                    r"quel jour (?:on est|sommes|est-on|est-ce)|on est quel jour|quelle (?:est la )?date|la date d'aujourd'hui|"
                    r"ina nhar|chmen nhar|ach men nhar|ما (?:هو )?تاريخ|أي يوم|اش من نهار)\b", re.I)
UMBRELLA = re.compile(r"\b(umbrella|parapluie|jacket|coat|manteau|veste|mdalla|مظلة)\b", re.I)
BRIEFING = re.compile(r"\b(brief me|briefing|daily brief|morning brief|what'?s new today|what did i miss|catch me up|"
                      r"quoi de neuf|r[ée]sum[ée] du jour|le point du jour|fais(?:-moi)? le point|ach jdid|"
                      r"chno kayn jdid|ما الجديد)\b", re.I)


def wants(text: str) -> str | None:
    """Which live answer this phrase asks for: time | date | weather | news | briefing | None."""
    t = (text or "").strip()
    if len(t) > 120:
        return None
    if BRIEFING.search(t):
        return "briefing"
    if TIME_Q.search(t):
        return "time"
    if DATE_Q.search(t):
        return "date"
    if web.WEATHER.search(t) or UMBRELLA.search(t):
        return "weather"
    if web.NEWS.search(t):
        return "news"
    return None


def lang_of(text: str) -> str:
    from .llm import reply_language
    name = reply_language(text) or ""
    return "fr" if name.startswith(("French", "Moroccan")) else "ar" if name.startswith("Arabic") else "en"


# ------------------------------------------------------------------ data
def _get(key: str, fetch, max_age: float = REFRESH) -> tuple[dict | None, float]:
    """Cached value (and its age in seconds); fetched now if missing or too old and we are online."""
    with _lock:
        item = _cache.get(key)
    if item and time.time() - item["at"] < max_age:
        return item["data"], time.time() - item["at"]
    if web.online():
        try:
            data = fetch()
            with _lock:
                _cache[key] = {"data": data, "at": time.time()}
            return data, 0
        except Exception as exc:
            print(f"[live] {key}: {exc}", flush=True)
    return (item["data"], time.time() - item["at"]) if item else (None, 0)


def weather(lang: str = "en", place: str = "") -> tuple[dict | None, float]:
    home = (config().get("home_city") or "Paris").strip()
    where = place or home
    wl = "fr" if lang == "fr" else "en"
    return _get(f"weather:{wl}:{where.lower()}", lambda: web.weather(where, wl), REFRESH if where == home else 600)


def headlines(lang: str = "en", topic: str = "") -> tuple[list[str], float]:
    nl = "fr" if lang in ("fr", "ar") else "en"
    data, age = _get(f"news:{nl}:{topic.lower()}", lambda: web.news(topic, nl), REFRESH)
    if not data:
        return [], 0
    items = []
    for line in data["text"].splitlines()[1:]:
        title = re.sub(r"^- ", "", line).strip()
        title = re.sub(r"\s+[-–—]\s+[^-–—]{2,40}$", "", title)        # drop " - Le Monde"
        title = re.sub(r"\s*\([^)]{2,40}\)$", "", title)
        if title:
            items.append(title)
    return items, age


def glance() -> dict[str, Any]:
    """Tiny live line for the screen: temperature and sky of the home city (cached, never slow)."""
    with _lock:
        hits = [v for k, v in _cache.items() if k.startswith("weather:") and k.endswith(":" + (config().get("home_city") or "Paris").lower())]
    if not hits:
        return {"ok": False}
    item = max(hits, key=lambda v: v["at"])
    d = item["data"]
    return {"ok": True, "temp": d.get("temp"), "code": d.get("code"), "sky": d.get("sky"), "place": d.get("place"),
            "age_s": int(time.time() - item["at"])}


def refresh_now() -> None:
    weather("en")
    weather("fr")
    headlines("en")
    headlines("fr")


def start_background() -> None:
    """Keep weather and news fresh while the app runs, so answers never wait for the internet."""
    global _started
    if _started:
        return
    _started = True

    def loop() -> None:
        while True:
            try:
                if config().get("online_mode", True):
                    with _lock:
                        stale = [k for k, v in _cache.items() if time.time() - v["at"] > REFRESH - 60]
                    for key in stale:
                        with _lock:
                            _cache.pop(key, None)
                    refresh_now()
            except Exception as exc:
                print(f"[live] refresh failed: {exc}", flush=True)
            time.sleep(REFRESH)

    threading.Thread(target=loop, name="live-refresh", daemon=True).start()


# ------------------------------------------------------------------ spoken answers
def _age(age: float, lang: str) -> str:
    if age < 1800:
        return ""
    when = datetime.fromtimestamp(time.time() - age).strftime("%H:%M")
    return f" (dernière mise à jour à {when})" if lang == "fr" else f" (last updated at {when})"


def say_time(lang: str) -> str:
    now = datetime.now()
    if lang == "fr":
        return f"Il est {now.hour} h {now.minute:02d}."
    if lang == "ar":
        return f"الساعة {now:%H:%M}."
    return f"It's {now.strftime('%I:%M %p').lstrip('0')}."


def say_date(lang: str) -> str:
    now = datetime.now()
    if lang == "fr":
        return f"Nous sommes le {DAYS['fr'][now.weekday()]} {now.day} {MONTHS['fr'][now.month - 1]} {now.year}."
    if lang == "ar":
        return f"اليوم {now:%d/%m/%Y}."
    return f"Today is {now:%A}, {now:%B} {now.day}, {now.year}."


def say_weather(text: str, lang: str) -> str:
    place = ""
    m = web.WEATHER_PLACE.search(text)
    if m and web.WEATHER.search(text):
        place = m.group(1).strip()
    data, age = weather(lang, place)
    if not data:
        return ("Je n'ai pas la météo pour le moment, il me faut internet." if lang == "fr"
                else "I can't get the weather right now; I need the internet for that.")
    said = data["text"] + _age(age, lang)
    if UMBRELLA.search(text):
        rain = data.get("rain") or 0
        if lang == "fr":
            said = (f"Oui, prends un parapluie : {rain} % de risque de pluie. " if rain >= 40 else
                    f"Pas besoin de parapluie, seulement {rain} % de risque de pluie. ") + said
        else:
            said = (f"Yes, take an umbrella: {rain}% chance of rain. " if rain >= 40 else
                    f"No umbrella needed, only {rain}% chance of rain. ") + said
    return said


def say_news(text: str, lang: str, count: int = 3) -> str:
    topic = ""
    m = web.NEWS_TOPIC.search(text)
    if m:
        topic = re.sub(r"^(today|aujourd'hui|lyoum|du jour|of the day)$", "", m.group(1).strip(" ?.!"), flags=re.I)
    items, age = headlines(lang, topic)
    if not items:
        return ("Je n'arrive pas à avoir les infos pour le moment." if lang == "fr"
                else "I can't get the news right now.")
    items = items[:count]
    if lang == "fr":
        lead = f"Voici les infos{' sur ' + topic if topic else ''}{_age(age, lang)}. "
        return lead + " ".join(f"{n}. {t}." for n, t in zip(("Un", "Deux", "Trois", "Quatre", "Cinq"), items))
    lead = f"Here are the top headlines{' about ' + topic if topic else ''}{_age(age, lang)}. "
    return lead + " ".join(f"{n}: {t}." for n, t in zip(("One", "Two", "Three", "Four", "Five"), items))


def say_briefing(text: str, lang: str) -> str:
    name = (config().get("user_name") or "").strip()
    hour = datetime.now().hour
    if lang == "fr":
        hello = ("Bonjour" if hour < 18 else "Bonsoir") + (f" {name}" if name else "") + "."
    else:
        hello = ("Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening") + (f" {name}" if name else "") + "."
    parts = [hello, say_time(lang).rstrip("."), say_date(lang)]
    if lang != "fr":
        parts[1] = parts[1] + ","
        parts[2] = parts[2][0].lower() + parts[2][1:]
    else:
        parts[1] = parts[1] + ","
        parts[2] = parts[2][0].lower() + parts[2][1:]
    data, age = weather(lang)
    if data:
        parts.append(data["text"])
    items, _ = headlines(lang)
    if items:
        parts.append(("À la une : " if lang == "fr" else "In the news: ") + "; ".join(items[:3]) + ".")
    return " ".join(parts)


def answer(kind: str, text: str) -> str:
    lang = lang_of(text)
    if kind == "time":
        return say_time(lang)
    if kind == "date":
        return say_date(lang)
    if kind == "weather":
        return say_weather(text, lang)
    if kind == "news":
        return say_news(text, lang)
    return say_briefing(text, lang)
