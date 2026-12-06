"""Online information: weather, Wikipedia, news and web search, with no API keys.

Everything fetched is summarised into a few lines for the model and saved to the local knowledge base.
"""
from __future__ import annotations

import html
import json
import os
import re
import socket
import ssl
import time
import urllib.parse
import urllib.request
from typing import Any
from xml.etree import ElementTree

UA = "Mozilla/5.0 (Macintosh; AI Glasses personal assistant)"
_online_cache: tuple[float, bool] = (0.0, False)


def _ssl_context() -> ssl.SSLContext:
    """python.org builds on macOS ship without certificates; use certifi's bundle when it is there."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


_SSL = _ssl_context()


def _get(url: str, timeout: float = 6.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en,fr;q=0.8"})
    with urllib.request.urlopen(req, timeout=timeout, context=_SSL) as response:
        return response.read()


def _json(url: str, timeout: float = 6.0) -> Any:
    return json.loads(_get(url, timeout))


def online() -> bool:
    """Is the internet reachable? (cached 30 s, answers in under a second)."""
    global _online_cache
    if os.environ.get("AI_GLASSES_NO_NET"):
        return False
    stamp, value = _online_cache
    if time.monotonic() - stamp < 30:
        return value
    try:
        socket.create_connection(("1.1.1.1", 443), timeout=0.8).close()
        value = True
    except OSError:
        value = False
    _online_cache = (time.monotonic(), value)
    return value


# ------------------------------------------------------------------ weather (Open-Meteo)
WMO = {
    0: ("clear sky", "ciel dégagé"), 1: ("mostly clear", "plutôt dégagé"), 2: ("partly cloudy", "partiellement nuageux"),
    3: ("overcast", "couvert"), 45: ("fog", "brouillard"), 48: ("freezing fog", "brouillard givrant"),
    51: ("light drizzle", "bruine légère"), 53: ("drizzle", "bruine"), 55: ("heavy drizzle", "forte bruine"),
    61: ("light rain", "pluie faible"), 63: ("rain", "pluie"), 65: ("heavy rain", "forte pluie"),
    71: ("light snow", "neige faible"), 73: ("snow", "neige"), 75: ("heavy snow", "forte neige"),
    80: ("rain showers", "averses"), 81: ("rain showers", "averses"), 82: ("violent showers", "fortes averses"),
    95: ("thunderstorm", "orage"), 96: ("thunderstorm with hail", "orage avec grêle"), 99: ("thunderstorm with hail", "orage avec grêle"),
}


def weather(place: str, lang: str = "en") -> dict[str, Any]:
    geo = _json("https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode(
        {"name": place, "count": 1, "language": "fr" if lang == "fr" else "en"}))
    if not geo.get("results"):
        raise LookupError(f"I could not find a place called {place}.")
    g = geo["results"][0]
    data = _json("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({
        "latitude": g["latitude"], "longitude": g["longitude"], "timezone": "auto", "forecast_days": 2,
        "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,relative_humidity_2m",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code"}))
    cur, day = data["current"], data["daily"]
    fr = lang == "fr"
    sky = WMO.get(int(cur["weather_code"]), ("", ""))[1 if fr else 0]
    sky_tomorrow = WMO.get(int(day["weather_code"][1]), ("", ""))[1 if fr else 0]
    t, feels = round(cur["temperature_2m"]), round(cur["apparent_temperature"])
    hi, lo, rain = round(day["temperature_2m_max"][0]), round(day["temperature_2m_min"][0]), day["precipitation_probability_max"][0]
    name = g.get("name", place)
    if fr:
        text = (f"À {name}, il fait {t} degrés, {sky}, ressenti {feels}. Aujourd'hui entre {lo} et {hi} degrés, "
                f"{rain} % de risque de pluie. Demain : {sky_tomorrow}, jusqu'à {round(day['temperature_2m_max'][1])} degrés.")
    else:
        text = (f"In {name} it's {t} degrees and {sky}, feels like {feels}. Today between {lo} and {hi}, "
                f"{rain}% chance of rain. Tomorrow: {sky_tomorrow}, up to {round(day['temperature_2m_max'][1])} degrees.")
    return {"text": text, "sources": [{"name": "Open-Meteo", "url": "https://open-meteo.com"}], "place": name,
            "temp": t, "code": int(cur["weather_code"]), "sky": sky, "high": hi, "low": lo, "rain": rain}


# ------------------------------------------------------------------ Wikipedia
def wikipedia(query: str, lang: str = "en") -> dict[str, Any]:
    wl = lang if lang in ("en", "fr", "ar", "es", "de", "it") else "en"
    found = _json(f"https://{wl}.wikipedia.org/w/rest.php/v1/search/page?" + urllib.parse.urlencode({"q": query, "limit": 1}))
    pages = found.get("pages") or []
    if not pages:
        raise LookupError("Nothing on Wikipedia.")
    key = pages[0]["key"]
    summary = _json(f"https://{wl}.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(key, safe=""))
    extract = (summary.get("extract") or "").strip()
    if not extract:
        raise LookupError("Empty Wikipedia page.")
    url = (summary.get("content_urls") or {}).get("desktop", {}).get("page", f"https://{wl}.wikipedia.org/wiki/{key}")
    return {"text": f"{summary.get('title', key)}: {extract[:900]}", "sources": [{"name": "Wikipedia", "url": url}]}


# ------------------------------------------------------------------ news (Google News RSS)
def news(query: str = "", lang: str = "en") -> dict[str, Any]:
    hl, gl = ("fr", "FR") if lang == "fr" else ("en", "US")
    params = {"hl": hl, "gl": gl, "ceid": f"{gl}:{hl}"}
    url = "https://news.google.com/rss" + (("/search?" + urllib.parse.urlencode({"q": query, **params})) if query.strip()
                                           else ("?" + urllib.parse.urlencode(params)))
    root = ElementTree.fromstring(_get(url))
    items = []
    for item in root.iter("item"):
        title = html.unescape(item.findtext("title") or "").strip()
        source = (item.findtext("source") or "").strip()
        if title:
            items.append(f"- {title}" + (f" ({source})" if source and source not in title else ""))
        if len(items) == 6:
            break
    if not items:
        raise LookupError("No news found.")
    return {"text": "Latest headlines:\n" + "\n".join(items), "sources": [{"name": "Google News", "url": url}]}


# ------------------------------------------------------------------ web search (DuckDuckGo HTML)
def search(query: str, lang: str = "en") -> dict[str, Any]:
    page = _get("https://html.duckduckgo.com/html/?" + urllib.parse.urlencode(
        {"q": query, "kl": "fr-fr" if lang == "fr" else "wt-wt"})).decode("utf-8", "replace")
    clean = lambda x: html.unescape(re.sub(r"<[^>]+>", "", x or "")).strip()  # noqa: E731
    results = []
    # Each result starts at its title link; parsing chunk by chunk survives small layout changes.
    for chunk in page.split('class="result__a"')[1:9]:
        title = re.search(r'^[^>]*>(.*?)</a>', chunk, re.S)
        snippet = re.search(r'class="result__snippet"[^>]*>(.*?)</(?:a|div|td)>', chunk, re.S)
        site = re.search(r'class="result__url"[^>]*>(.*?)</(?:a|span)>', chunk, re.S)
        if 'result--ad' in chunk[:400] or not (title and snippet):
            continue
        results.append({"title": clean(title.group(1)), "snippet": clean(snippet.group(1)),
                        "site": clean(site.group(1)) if site else ""})
        if len(results) == 4:
            break
    if not results:
        raise LookupError("No web results.")
    text = "Web results:\n" + "\n".join(f"- {r['title']} ({r['site']}): {r['snippet']}" for r in results)
    return {"text": text[:1400], "sources": [{"name": r["site"] or "web", "url": ""} for r in results]}


# ------------------------------------------------------------------ routing
WEATHER = re.compile(r"\b(weather|forecast|temperature outside|rain(ing)? (today|tomorrow)|m[ée]t[ée]o|quel temps|il fait (froid|chaud|beau)|"
                     r"ta9s|t9s|jaw|طقس|الجو)\b"
                     # speech recognition often hears "weather" as "whether": "whether today", "what's the whether"
                     r"|^\W*(?:(?:what'?s|how'?s|what is) )?(?:the )?whether\b(?!\s+(?:or|to|it|i|you|we|they|he|she|this|that)\b)"
                     r"|\bwhether (?:today|tomorrow|tonight|now|outside|forecast|like|in|for|à)\b", re.I)
WEATHER_PLACE = re.compile(r"\b(?:in|at|for|à|a|en|au|f|fi|في)\s+([A-Za-zÀ-ÿ' -]{2,40}?)(?:\s+(?:today|tomorrow|now|aujourd'hui|demain|lyoum|ghda))?\s*[?.!]*$", re.I)
NEWS = re.compile(r"\b(news|headlines|what'?s happening|actualit[ée]s?|infos?|nouvelles|akhbar|أخبار)\b", re.I)
NEWS_TOPIC = re.compile(r"\b(?:news|actualit[ée]s?|infos?|nouvelles|akhbar|أخبار)\b\s*(?:about|on|sur|de|du|des|dyal|عن)?\s*(.*)$", re.I)
LIVE = re.compile(r"\b(latest|today's|right now on|this week's|current (?:president|prime minister|price|champion|ceo)|price of|how much (is|does)|score|who won|"
                  r"exchange rate|bitcoin|stock price|search for|search online|look up|google|find online|on the internet|"
                  r"dernier|derni[èe]re|en ce moment|actuel|prix|combien co[uû]te|qui a gagn[ée]|cherche|recherche|sur internet|"
                  r"taux de change|9addach|chkoun rbe7|qalleb)\b", re.I)
WHO_WHAT = re.compile(r"^\s*(?:who (?:is|was|are)|what (?:is|are|was)|tell me about|qui (?:est|était|sont)|"
                      r"c'?\s?est quoi|qu'est-ce que|qu'est ce que|parle-moi de|parle moi de|chkoun(?: howa| hiya)?|"
                      r"chnou(?: howa| hiya)?|من هو|ما هو|ما هي)\s+(?:(?:a|an|the|un|une|le|la|les)\s+|l')?(.+?)\s*[?.!]*$", re.I)
_SKIP_WIKI = re.compile(r"\b(you|your|my|me|i|this|that|it|tu|toi|ton|ta|mon|ma|ça|time|date|day|heure|jour|"
                        r"difference|best way|meaning of life|wrong|happening|\d+)\b", re.I)


GREETING = r"^\s*(?:(?:hi|hello|hey|salut|bonjour|salam|marhba|مرحب\S*|السلام عليكم|سلام)[ ,!.]+(?:\w+[ ,!.]+)?)?"
ABOUT = re.compile(GREETING + r"(?:please |can you |could you |peux-tu |tu peux )?"
                   r"(?:explain|explique|tell me about|what do you know about|do you know|que sais-tu (?:sur|de)|tu connais|"
                   r"wach kat3ref|chnou kat3ref 3la|(?:ماذا|ما|واش|شنو)?\s*(?:تعرف|تعرفت|كتعرف)\s+(?:عن|على)|اشرح(?: لي)?)"
                   r"(?:\s+(?:to me|me|moi|-moi|لي))?\s+(?:(?:a|an|the|un|une|le|la|les)\s+|l')?(.+?)\s*[?.!؟]*$", re.I)
PRONOUN = re.compile(r"\b(he|she|him|his|her|hers|they|them|their|it|its|there|il|elle|lui|son|sa|ses|leur|ils|elles|"
                     r"y|howa|hiya|dyalo|dyalha|هو|هي|ديالو|ديالها)\b|^(and|et|w|و)\b", re.I)
ASKING = re.compile(r"\?|؟|^\s*(what|who|when|where|why|how|which|is|are|was|did|does|can|quand|o[uù]|combien|quel|quelle|"
                    r"pourquoi|comment|est-ce|and|et|imta|fin|ch7al|3lach|kifach|wach|متى|أين|كم|لماذا|كيف|هل|و)\b", re.I)


FACTUAL = re.compile(r"^\s*(?:(?:hi|hello|hey|ok|okay|so|and|alors|et|wach)[ ,]+)?(what|who|when|where|which|why|how (?:many|much|does|do|did|is|are|long|old|far|big)|"
                     r"is it true|qu(?:el|elle|els|elles|oi|i|and)|o[uù]|combien|pourquoi|comment (?:fonctionne|marche)|est-ce que|"
                     r"chnou|chkoun|fin|imta|ch7al|3lach|ما|من|متى|أين|كم|لماذا|هل)\b", re.I)
PERSONAL = re.compile(r"\b(you|your|yours|me|my|mine|i|i'm|tu|toi|ton|ta|tes|moi|mon|ma|mes|je|j'|nta|nti|ana|dyali|"
                      r"انت|أنت|أنا|انا)\b", re.I)


def research_query(question: str) -> tuple[str, str] | None:
    """Perplexity-style: a factual question about the world gets a quick web search first (big brain only)."""
    q = (question or "").strip()
    if len(q.split()) < 4 or not FACTUAL.search(q) or PERSONAL.search(q):
        return None
    return "search", q.strip(" ?.!؟")


GO_AHEAD = re.compile(r"^\W*(?:ok(?:ay)?\W+|yes\W+|oui\W+|please\W+)?(?:do it|go ahead|go on|check(?: it| now)?|look it up|please do|"
                      r"do it fast|vas-?y|fais-?le|v[ée]rifie|regarde|dir(?:ha)?|yallah|safi dir)\b(?:\W+\w+){0,2}\W*$", re.I)


def follow_up(question: str, history: list | None) -> tuple[str, str] | None:
    """"How old is he?" after "Who is Ziyech?" -> search "Ziyech how old is he". Weather follow-ups keep the topic."""
    q = (question or "").strip()
    # "Do it", "go ahead", "vas-y" right after a question that needed the internet: look it up now.
    if history and GO_AHEAD.search(q):
        for item in reversed(history[-4:]):
            if isinstance(item, dict) and item.get("role") == "user":
                before = classify(str(item.get("content", "")))
                return before if before else None
    if not history or len(q.split()) > 12 or not ASKING.search(q):
        return None
    if re.search(r"\b(time|heure|date|you|your|tu|toi|ton|nta|nti|انت)\b|^(what|qu'?est-ce|chnou) (is|c'est)? ?it\b", q, re.I):
        return None   # about the clock or about the assistant, not the previous topic
    for item in reversed(history[-6:]):
        if not isinstance(item, dict) or item.get("role") != "user":
            continue
        before = classify(str(item.get("content", "")))
        if not before:
            continue
        kind, topic = before
        if kind == "weather":
            m = WEATHER_PLACE.search(q)
            if m or re.search(r"\b(tomorrow|demain|ghda|غدا|tonight|ce soir)\b", q, re.I):
                return "weather", (m.group(1).strip() if m else topic)
            return None
        if kind in ("wiki", "learn", "search") and topic and PRONOUN.search(q):
            return "search", f"{topic} {q}".strip(" ?.!")
        return None
    return None


LEARN = re.compile(r"^\s*(?:learn (?:about|more about)|study|read about|apprends(?: tout)? (?:sur|à propos de)|"
                   r"renseigne-toi sur|t3llem 3la|qra 3la)\s+(.+?)\s*[?.!]*$", re.I)


def classify(question: str) -> tuple[str, str] | None:
    """Return (kind, query) when the question needs the internet."""
    q = (question or "").strip()
    if m := LEARN.match(q):
        return "learn", m.group(1)
    if WEATHER.search(q):
        m = WEATHER_PLACE.search(q)
        return "weather", (m.group(1).strip() if m else "")
    if NEWS.search(q):
        m = NEWS_TOPIC.search(q)
        topic = m.group(1).strip(" ?.!") if m else ""
        return "news", re.sub(r"^(today|aujourd'hui|lyoum)$", "", topic, flags=re.I)
    if LIVE.search(q):
        return "search", re.sub(r"\b(search|look up|google|find online|on the internet|cherche|recherche|sur internet|qalleb)\b( for| sur)?", "", q, flags=re.I).strip(" ?.!")
    m = WHO_WHAT.match(q) or ABOUT.match(q)
    if m and not _SKIP_WIKI.search(m.group(1)) and len(m.group(1)) >= 3 and len(m.group(1).split()) <= 8:
        return "wiki", m.group(1)
    return None


def lookup(question: str, lang: str = "en", home: str = "",
           kind: tuple[str, str] | None = None) -> dict[str, Any] | None:
    """Fetch live information for this question, or None if it does not need the internet."""
    kind = kind or classify(question)
    if not kind:
        return None
    what, query = kind
    started = time.perf_counter()
    try:
        if what == "weather":
            result = weather(query or home or "Paris", lang)
        elif what == "news":
            result = news(query, lang)
        elif what in ("wiki", "learn"):
            try:
                result = wikipedia(query, lang)
            except Exception:
                result = search(query, lang)
        else:
            try:
                result = search(query or question, lang)
            except Exception:
                result = wikipedia(query or question, lang)
    except Exception as exc:
        return {"kind": what, "error": str(exc), "ms": int((time.perf_counter() - started) * 1000)}
    result.update({"kind": what, "query": query or question, "ms": int((time.perf_counter() - started) * 1000)})
    return result


def self_test() -> dict[str, Any]:
    """Try every source once (Engines page / troubleshooting)."""
    out: dict[str, Any] = {"online": online()}
    for name, fn in (("weather", lambda: weather("Paris")), ("wikipedia", lambda: wikipedia("Rabat")),
                     ("news", lambda: news()), ("search", lambda: search("Moroccan mint tea"))):
        started = time.perf_counter()
        try:
            out[name] = {"ok": True, "sample": fn()["text"][:120]}
        except Exception as exc:
            out[name] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]}
        out[name]["ms"] = int((time.perf_counter() - started) * 1000)
    return out
