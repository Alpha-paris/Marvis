"""Smart home control by voice, instantly (no model needed).

Two ways in, both optional:
  1. Apple Home (HomeKit) through the Shortcuts app on this Mac: every shortcut in the folder "Marvis"
     (name configurable) becomes a voice command. "Living room lights on" -> say "turn on the living room lights".
  2. Home Assistant (works with almost every brand: Philips Hue, IKEA, Tuya, Sonoff, Xiaomi, Shelly, TVs, AC…):
     address + long-lived access token in Settings. Lights, switches, plugs, fans, covers, climate, locks,
     scenes, scripts and media players are understood.

Unlocking doors, opening the garage and disarming an alarm always ask "are you sure?" first.
"""
from __future__ import annotations

import json
import re
import subprocess
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from typing import Any

from .settings import config

_lock = threading.Lock()
_cache: dict[str, Any] = {"at": 0.0, "devices": []}
_pending: dict[str, Any] = {}          # an action waiting for "yes"
CACHE_S = 60

DOMAINS = {"light", "switch", "fan", "cover", "climate", "lock", "scene", "script", "media_player", "input_boolean",
           "vacuum", "humidifier", "water_heater", "alarm_control_panel"}
KIND_WORDS = {
    "light": r"lights?|lamps?|lumi[èe]res?|lampes?|dw|do|daw|ضو|الضو|إضاءة",
    "cover": r"blinds?|shutters?|curtains?|garage|volets?|rideaux?|stores?|portail|gate|الستائر",
    "climate": r"heating|heater|ac|air ?con\w*|thermostat|temperature|chauffage|clim\w*|tadfia|التكييف|التدفئة",
    "fan": r"fans?|ventilateurs?|ventilo|mrwa7a|مروحة",
    "lock": r"locks?|door|serrure|porte|bab|الباب",
    "media_player": r"tv|t[ée]l[ée]|television|t[ée]l[ée]vision|speaker|enceinte|music|musique|tilfaza|التلفاز",
    "vacuum": r"vacuum|robot|aspirateur",
}
SENSITIVE = re.compile(r"unlock|open_cover.*garage|alarm_disarm|disarm", re.I)

ON = re.compile(r"\b(turn on|switch on|put on|power on|start|allume\w*|mets? en marche|d[ée]marre|ch3el|che3el|cha3el|"
                r"chaal|chal|7el|شعل|شغل|ولع)\b", re.I)
OFF = re.compile(r"\b(turn off|switch off|shut off|power off|stop|kill|[ée]tein\w*|[ée]teint|coupe\w*|arr[êe]te\w*|tfi|tafi|"
                 r"tfee|sed|sedd|طفي|سد|أطفئ)\b", re.I)
OPEN = re.compile(r"\b(open|raise|ouvre\w*|ouvrir|monte\w*|7el|7ell|فتح|افتح)\b", re.I)
CLOSE = re.compile(r"\b(close|lower|shut|ferme\w*|fermer|baisse\w*|sed|sedd|غلق|سد)\b", re.I)
LOCK = re.compile(r"\b(lock|verrouill\w*|9fel|سكر)\b", re.I)
UNLOCK = re.compile(r"\b(unlock|d[ée]verrouill\w*|7el l?bab)\b", re.I)
SET = re.compile(r"\b(?:set|put|mets?|r[ée]gle\w*|dim|bright\w*|change|7et|dir)\b.*?\b(?:to|at|à|a|f|على)?\s*(\d{1,3})\s*"
                 r"(%|percent|pour ?cent|degrees?|degr[ée]s?|°|daraja)?", re.I)
RUN = re.compile(r"^\s*(?:run|activate|launch|start|lance\w*|active\w*|d[ée]clenche\w*|ch3el|شغل)\s+(?:the\s+|la\s+|le\s+|l')?"
                 r"(?:scene\s+|sc[èe]ne\s+|routine\s+|shortcut\s+|raccourci\s+)?(.+?)\s*[.!]*$", re.I)
ALL = re.compile(r"\b(all|every|everything|tous|toutes|tout|kolchi|ga3|كل)\b", re.I)
YES = re.compile(r"^\s*(yes|yeah|yep|sure|confirm|do it|go ahead|oui|ouais|vas-y|confirme|iyeh|ih|wakha|na3am|نعم|اه|إيه)\b", re.I)
NO = re.compile(r"^\s*(no|nope|cancel|stop|non|annule|la|lla|لا)\b", re.I)
FILLER = re.compile(r"\b(the|a|an|my|in|of|please|le|la|les|l'|du|de|des|dans|mon|ma|mes|s'il te pla[iî]t|dyal|f|fi|"
                    r"turn|switch|on|off|put|set|to|at|percent|degrees?|allume\w*|[ée]tein\w*|open|close|ouvre\w*|ferme\w*|"
                    r"lock|unlock|start|stop|run|activate)\b", re.I)


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode() or (text or "")
    return re.sub(r"[^\w\s]", " ", text.lower())


def _words(text: str) -> set[str]:
    out = set()
    for w in _fold(FILLER.sub(" ", text)).split():
        if len(w) > 1:
            out.add(w[:-1] if len(w) > 3 and w.endswith("s") else w)     # lights -> light, volets -> volet
    return out


# ------------------------------------------------------------------ backends
def _shortcuts_folder() -> str:
    return (config().get("home_shortcuts_folder") or "Marvis").strip()


def _shortcuts_list() -> list[str]:
    try:
        out = subprocess.run(["shortcuts", "list", "--folder-name", _shortcuts_folder()], capture_output=True,
                             text=True, timeout=8)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if out.returncode:
        return []
    return [line.strip() for line in out.stdout.splitlines() if line.strip()]


def _shortcut_run(name: str) -> tuple[bool, str]:
    try:
        out = subprocess.run(["shortcuts", "run", name], capture_output=True, text=True, timeout=25)
    except subprocess.TimeoutExpired:
        return False, "The shortcut took too long."
    except OSError as exc:
        return False, str(exc)
    return out.returncode == 0, (out.stderr or out.stdout).strip()[:200]


def _ha() -> tuple[str, str]:
    c = config()
    return (c.get("ha_url") or "").rstrip("/"), (c.get("ha_token") or "").strip()


def _ha_request(path: str, payload: dict | None = None, timeout: float = 6) -> Any:
    url, token = _ha()
    req = urllib.request.Request(url + path, data=json.dumps(payload).encode() if payload is not None else None,
                                 method="POST" if payload is not None else "GET",
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        body = response.read()
    return json.loads(body) if body else None


def devices(force: bool = False) -> list[dict[str, Any]]:
    """Everything that can be controlled, cached for a minute."""
    with _lock:
        if not force and time.time() - _cache["at"] < CACHE_S:
            return _cache["devices"]
    found: list[dict[str, Any]] = []
    for name in _shortcuts_list():
        found.append({"id": name, "name": name, "domain": "shortcut", "source": "shortcuts", "state": ""})
    url, token = _ha()
    if url and token:
        try:
            for s in _ha_request("/api/states") or []:
                eid = s.get("entity_id", "")
                domain = eid.split(".", 1)[0]
                if domain not in DOMAINS:
                    continue
                attrs = s.get("attributes") or {}
                found.append({"id": eid, "name": attrs.get("friendly_name") or eid.split(".", 1)[-1].replace("_", " "),
                              "domain": domain, "source": "ha", "state": s.get("state", ""),
                              "unit": attrs.get("unit_of_measurement", ""), "current": attrs.get("current_temperature")})
        except Exception as exc:
            print(f"[home] Home Assistant: {exc}", flush=True)
    try:
        from . import local_devices
        found.extend(local_devices.controllables())      # Hue, Shelly, WLED, Tasmota you accepted
    except Exception as exc:
        print(f"[home] local devices: {exc}", flush=True)
    with _lock:
        _cache.update(at=time.time(), devices=found)
    return found


def available() -> bool:
    c = config()
    if not c.get("home_enabled", True):
        return False
    url, token = _ha()
    return bool(url and token) or bool(devices())


# ------------------------------------------------------------------ understanding
def _intent(text: str) -> dict[str, Any] | None:
    t = text.strip()
    if UNLOCK.search(t):
        return {"action": "unlock"}
    if LOCK.search(t) and not OPEN.search(t):
        return {"action": "lock"}
    if m := SET.search(t):
        value = int(m.group(1))
        unit = (m.group(2) or "").lower()
        if unit.startswith(("deg", "°", "dar")) or re.search(KIND_WORDS["climate"], t, re.I):
            return {"action": "temperature", "value": value}
        if unit or re.search(r"\b(dim|bright|luminosit)", t, re.I) or re.search(KIND_WORDS["light"], t, re.I):
            return {"action": "brightness", "value": max(0, min(100, value))}
    if OFF.search(t):
        return {"action": "off"}
    if ON.search(t):
        return {"action": "on"}
    if re.search(KIND_WORDS["cover"], t, re.I):
        if CLOSE.search(t):
            return {"action": "close"}
        if OPEN.search(t):
            return {"action": "open"}
    if m := RUN.match(t):
        return {"action": "run", "target": m.group(1)}
    return None


def _kind(text: str) -> str | None:
    for domain, words in KIND_WORDS.items():
        if re.search(rf"\b({words})\b", text, re.I):
            return domain
    return None


def _score(asked: set[str], name: str) -> float:
    have = _words(name)
    if not have or not asked:
        return 0.0
    common = asked & have
    return len(common) / len(have) + 0.25 * len(common) / len(asked)


def match(text: str) -> dict[str, Any] | None:
    """A home command in this phrase, or None. Fast: uses the cached device list."""
    t = (text or "").strip()
    if not t or len(t) > 140:
        return None
    if _pending and time.time() - _pending.get("at", 0) < 40:
        if YES.match(t):
            return {"op": "confirm"}
        if NO.match(t):
            return {"op": "cancel"}
    if not available():
        return None
    intent = _intent(t)
    if not intent or intent["action"] == "run":
        # A shortcut whose name is said almost exactly ("movie time", "good night") runs directly.
        asked = _words(intent["target"] if intent else t)
        for d in devices():
            if d["source"] == "shortcuts" and _score(asked, d["name"]) >= 1.0 and len(asked) <= len(_words(d["name"])) + 2:
                return {"op": "shortcut", "device": d, "intent": {"action": "run"}}
    if not intent:
        return None
    cmd = {"op": "control", "intent": intent, "text": t}
    # Only claim the phrase when it is about a device we know (or names a device type), else the model answers.
    if not _targets(cmd) and not _shortcut_for(cmd) and not _kind(t):
        return None
    return cmd


# ------------------------------------------------------------------ doing it
SERVICE = {
    ("on", "light"): ("light", "turn_on"), ("off", "light"): ("light", "turn_off"),
    ("brightness", "light"): ("light", "turn_on"),
    ("open", "cover"): ("cover", "open_cover"), ("close", "cover"): ("cover", "close_cover"),
    ("on", "cover"): ("cover", "open_cover"), ("off", "cover"): ("cover", "close_cover"),
    ("lock", "lock"): ("lock", "lock"), ("unlock", "lock"): ("lock", "unlock"),
    ("temperature", "climate"): ("climate", "set_temperature"),
    ("on", "scene"): ("scene", "turn_on"), ("run", "scene"): ("scene", "turn_on"),
    ("on", "script"): ("script", "turn_on"), ("run", "script"): ("script", "turn_on"),
    ("off", "alarm_control_panel"): ("alarm_control_panel", "alarm_disarm"),
    ("on", "vacuum"): ("vacuum", "start"), ("off", "vacuum"): ("vacuum", "return_to_base"),
}


def _targets(cmd: dict[str, Any]) -> list[dict[str, Any]]:
    intent, text = cmd["intent"], cmd.get("text", "")
    devs = [d for d in devices() if d["source"] in ("ha", "local")]
    kind = _kind(text)
    action = intent["action"]
    if action in ("lock", "unlock"):
        kind = "lock"
    elif action == "temperature":
        kind = "climate"
    elif action in ("open", "close") and kind != "lock":
        kind = "cover"
    asked = _words(intent.get("target") or text)
    pool = [d for d in devs if not kind or d["domain"] == kind or (kind == "light" and d["domain"] == "switch" and "light" in d["name"].lower())]
    if action == "run":
        pool = [d for d in devs if d["domain"] in ("scene", "script")]
    if ALL.search(text) and kind:
        return pool
    scored = sorted(((max(_score(asked, d["name"]), _score(asked, d["id"].split(".", 1)[-1].replace("_", " "))), d) for d in pool),
                    key=lambda x: -x[0])
    if scored and scored[0][0] >= 0.5:
        best = scored[0][0]
        return [d for s, d in scored if s >= best - 0.01][:4]
    if len(pool) == 1:
        return pool
    return []


def _shortcut_for(cmd: dict[str, Any]) -> dict[str, Any] | None:
    """The Marvis shortcut that best matches the whole phrase, action words included."""
    text = cmd.get("text", "")
    best, best_score = None, 0.0
    for d in devices():
        if d["source"] != "shortcuts":
            continue
        name = _fold(d["name"])
        score = _score(_words(text), d["name"])
        action = cmd["intent"]["action"]
        said_on, said_off = action in ("on", "open", "run"), action in ("off", "close")
        if re.search(r"\b(on|allume\w*|open|ouvr\w*)\b", name) and said_on:
            score += 0.3
        if re.search(r"\b(off|eteind\w*|close|ferm\w*)\b", name) and said_off:
            score += 0.3
        if re.search(r"\b(on|allume\w*|open)\b", name) and said_off or re.search(r"\b(off|eteind\w*|close)\b", name) and said_on:
            score -= 0.6
        if score > best_score:
            best, best_score = d, score
    return best if best_score >= 0.6 else None


def _call(device: dict[str, Any], intent: dict[str, Any]) -> tuple[bool, str]:
    action, domain = intent["action"], device["domain"]
    if device["source"] == "shortcuts":
        return _shortcut_run(device["id"])
    if device["source"] == "local":
        from . import local_devices
        return local_devices.call(device, intent)
    service = SERVICE.get((action, domain))
    if not service:
        if action in ("on", "off", "run"):
            service = (domain if domain != "media_player" else "media_player", {"on": "turn_on", "run": "turn_on"}.get(action, "turn_off"))
        else:
            return False, f"{device['name']} can't do that."
    data: dict[str, Any] = {"entity_id": device["id"]}
    if action == "brightness":
        data["brightness_pct"] = intent["value"]
    if action == "temperature":
        data["temperature"] = intent["value"]
    try:
        _ha_request(f"/api/services/{service[0]}/{service[1]}", data)
        return True, ""
    except urllib.error.HTTPError as exc:
        return False, f"Home Assistant said HTTP {exc.code}."
    except Exception as exc:
        return False, f"Home Assistant is not reachable: {exc}"


def _say_done(devs: list[dict[str, Any]], intent: dict[str, Any], fr: bool) -> str:
    names = ", ".join(d["name"] for d in devs[:3]) + ("…" if len(devs) > 3 else "")
    a = intent["action"]
    if fr:
        words = {"on": "allumé", "off": "éteint", "open": "ouvert", "close": "fermé", "lock": "verrouillé",
                 "unlock": "déverrouillé", "run": "lancé"}
        if a == "brightness":
            return f"{names} à {intent['value']} %."
        if a == "temperature":
            return f"{names} réglé sur {intent['value']} degrés."
        return f"C'est fait : {names} {words.get(a, 'ok')}."
    words = {"on": "on", "off": "off", "open": "open", "close": "closed", "lock": "locked", "unlock": "unlocked", "run": "started"}
    if a == "brightness":
        return f"{names} set to {intent['value']} percent."
    if a == "temperature":
        return f"{names} set to {intent['value']} degrees."
    return f"Done, {names} {words.get(a, 'done')}."


def execute(cmd: dict[str, Any], text: str = "") -> tuple[bool, str, list[str]]:
    """Run a matched command. Returns (ok, sentence to say, device names)."""
    fr = bool(re.search(r"[éèêàç]|\b(allume|[ée]tein|ouvre|ferme|mets|lumi[èe]re|chauffage|volets?|oui|non)\b", text, re.I))
    op = cmd["op"]
    if op == "cancel":
        _pending.clear()
        return True, "Annulé." if fr else "Cancelled.", []
    if op == "confirm":
        pend = dict(_pending)
        _pending.clear()
        ok, err = _call(pend["device"], pend["intent"])
        return ok, _say_done([pend["device"]], pend["intent"], pend.get("fr", fr)) if ok else err, [pend["device"]["name"]]
    if op == "shortcut":
        ok, err = _call(cmd["device"], cmd["intent"])
        return ok, (_say_done([cmd["device"]], cmd["intent"], fr) if ok else f"The shortcut failed. {err}".strip()), [cmd["device"]["name"]]

    intent = cmd["intent"]
    targets = _targets(cmd)
    if not targets:
        shortcut = _shortcut_for(cmd)
        if shortcut:
            ok, err = _call(shortcut, intent)
            return ok, (_say_done([shortcut], {"action": "run"}, fr) if ok else f"The shortcut failed. {err}".strip()), [shortcut["name"]]
        return False, ("Je ne trouve pas cet appareil." if fr else "I couldn't find that device."), []
    # Doors, garage and alarm: ask first.
    first = targets[0]
    service = SERVICE.get((intent["action"], first["domain"]), ("", ""))
    if SENSITIVE.search(f"{service[1]} {first['id']}"):
        _pending.update(device=first, intent=intent, at=time.time(), fr=fr)
        return True, (f"Tu veux vraiment {('déverrouiller' if intent['action'] == 'unlock' else 'ouvrir')} {first['name']} ? Dis oui pour confirmer."
                      if fr else f"Do you really want me to {intent['action']} {first['name']}? Say yes to confirm."), [first["name"]]
    done, errors = [], []
    for d in targets:
        ok, err = _call(d, intent)
        (done if ok else errors).append(d if ok else err)
    with _lock:
        _cache["at"] = 0          # states changed: refresh next time
    if done:
        return True, _say_done(done, intent, fr), [d["name"] for d in done]
    return False, errors[0] if errors else "That didn't work.", []


def status() -> dict[str, Any]:
    url, token = _ha()
    devs = devices(force=True)
    return {"shortcuts_folder": _shortcuts_folder(), "shortcuts": [d["name"] for d in devs if d["source"] == "shortcuts"],
            "home_assistant": bool(url and token),
            "ha_devices": [{"id": d["id"], "name": d["name"], "domain": d["domain"], "state": d["state"], "source": d["source"]}
                           for d in devs if d["source"] in ("ha", "local")][:200]}


# ------------------------------------------------------------------ taps from the Devices page
def toggle(entity_id: str, on: bool) -> tuple[bool, str]:
    """Switch one Home Assistant device on or off (sensitive ones are not toggled from a tile)."""
    dev = next((d for d in devices(force=True) if d["source"] in ("ha", "local") and d["id"] == entity_id), None)
    if not dev:
        return False, "Unknown device."
    if dev["domain"] in ("lock", "alarm_control_panel"):
        return False, "Doors and alarms are controlled by voice only, with a confirmation."
    action = {"cover": ("open" if on else "close")}.get(dev["domain"], "on" if on else "off")
    ok, err = _call(dev, {"action": action})
    with _lock:
        _cache["at"] = 0
    return ok, err


def run_shortcut(name: str) -> tuple[bool, str]:
    if name not in [d["name"] for d in devices() if d["source"] == "shortcuts"]:
        return False, "Unknown shortcut."
    return _shortcut_run(name)
