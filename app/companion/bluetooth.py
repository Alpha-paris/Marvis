"""Bluetooth on this Mac: power on/off, list paired devices, connect and disconnect them (by voice or by tap).

Uses `blueutil`, the standard command-line tool for Bluetooth on macOS (install once: brew install blueutil).
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import unicodedata
from pathlib import Path
from typing import Any

CANDIDATES = ["/opt/homebrew/bin/blueutil", "/usr/local/bin/blueutil"]


def tool() -> str | None:
    found = shutil.which("blueutil")
    if found:
        return found
    return next((p for p in CANDIDATES if Path(p).is_file()), None)


def _run(*args: str, timeout: float = 15) -> subprocess.CompletedProcess:
    path = tool()
    if not path:
        raise RuntimeError("Bluetooth control needs blueutil. Install it once with: brew install blueutil")
    return subprocess.run([path, *args], capture_output=True, text=True, timeout=timeout)


def power() -> bool | None:
    try:
        out = _run("--power")
        return out.stdout.strip() == "1"
    except Exception:
        return None


def set_power(on: bool) -> tuple[bool, str]:
    try:
        out = _run("--power", "1" if on else "0")
        return out.returncode == 0, (out.stderr or "").strip()
    except Exception as exc:
        return False, str(exc)


def paired() -> list[dict[str, Any]]:
    try:
        out = _run("--paired", "--format", "json")
        items = json.loads(out.stdout or "[]")
    except Exception:
        return []
    return [{"address": d.get("address", ""), "name": d.get("name") or d.get("address", ""),
             "connected": bool(d.get("connected"))} for d in items if isinstance(d, dict)]


def connect(address: str, on: bool = True) -> tuple[bool, str]:
    if not re.fullmatch(r"[0-9A-Fa-f]{2}([-:][0-9A-Fa-f]{2}){5}", address or ""):
        return False, "That is not a Bluetooth address."
    try:
        out = _run("--connect" if on else "--disconnect", address, timeout=25)
        return out.returncode == 0, (out.stderr or out.stdout or "").strip()[:200]
    except subprocess.TimeoutExpired:
        return False, "The device did not answer. Is it switched on and nearby?"
    except Exception as exc:
        return False, str(exc)


AUDIO = re.compile(r"airpods|buds|beats|headphone|headset|earphone|casque|écouteur|ecouteur|speaker|enceinte|jbl|bose|sony|"
                   r"marshall|soundcore|anker|ue boom|wonderboom|sonos|harman|glasses|lunettes|ray-?ban|meta|frames|echo|homepod",
                   re.I)
GLASSES = re.compile(r"glasses|lunettes|ray-?ban|meta|frames|xreal|rokid|even g1|brilliant", re.I)


def kind(name: str) -> str:
    if GLASSES.search(name or ""):
        return "glasses"
    return "audio" if AUDIO.search(name or "") else "other"


def scan(seconds: int = 8) -> list[dict[str, Any]]:
    """Nearby devices in pairing mode (not yet paired)."""
    try:
        out = _run("--inquiry", str(seconds), "--format", "json", timeout=seconds + 12)
        items = json.loads(out.stdout or "[]")
    except Exception:
        return []
    known = {d["address"] for d in paired()}
    found = []
    for d in items:
        if isinstance(d, dict) and d.get("address") and d["address"] not in known:
            name = d.get("name") or d["address"]
            found.append({"address": d["address"], "name": name, "kind": kind(name)})
    return found


def pair(address: str) -> tuple[bool, str]:
    """Pair, then connect. Most speakers, earbuds and glasses need no PIN."""
    if not re.fullmatch(r"[0-9A-Fa-f]{2}([-:][0-9A-Fa-f]{2}){5}", address or ""):
        return False, "That is not a Bluetooth address."
    try:
        out = _run("--pair", address, timeout=40)
        if out.returncode != 0:
            return False, (out.stderr or out.stdout or "Pairing failed. Put the device in pairing mode and try again.").strip()[:200]
        return connect(address, True)
    except subprocess.TimeoutExpired:
        return False, "No answer. Hold the device's Bluetooth button until it blinks, then try again."
    except Exception as exc:
        return False, str(exc)


def status() -> dict[str, Any]:
    if not tool():
        return {"available": False, "hint": "brew install blueutil", "power": None, "devices": []}
    devices = [{**d, "kind": kind(d["name"])} for d in paired()]
    return {"available": True, "power": power(), "devices": devices}


# ------------------------------------------------------------------ by voice
BT = re.compile(r"\b(bluetooth|blutooth|bluetoot|بلوتوث)\b", re.I)
ON = re.compile(r"\b(on|turn on|enable|activate|allume\w*|active\w*|ch3el|شعل|شغل)\b", re.I)
OFF = re.compile(r"\b(off|turn off|disable|[ée]tein\w*|d[ée]sactive\w*|coupe\w*|tfi|طفي)\b", re.I)
CONNECT = re.compile(r"^\s*(?:please\s+)?(connect|pair|link|connecte\w*|relie\w*|rbet|wsel)\s+(?:to\s+|with\s+|à\s+|avec\s+)?(?:my\s+|the\s+|mon\s+|ma\s+|mes\s+|le\s+|la\s+|les\s+)?(.+?)\s*[.!?]*$", re.I)
DISCONNECT = re.compile(r"^\s*(?:please\s+)?(disconnect|unpair|unlink|d[ée]connecte\w*|9te3|qte3)\s+(?:from\s+)?(?:my\s+|the\s+|mon\s+|ma\s+|mes\s+|le\s+|la\s+|les\s+)?(.+?)\s*[.!?]*$", re.I)


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9 ]", " ", text.lower())


def _find(name: str) -> dict[str, Any] | None:
    want = set(_fold(name).split()) - {"bluetooth", "device", "appareil"}
    best, score = None, 0.0
    for d in paired():
        have = set(_fold(d["name"]).split())
        if not have:
            continue
        common = len(want & have) + sum(1 for w in want for h in have if len(w) > 3 and (w in h or h in w) and w != h) * 0.8
        s = common / max(1, len(want))
        if s > score:
            best, score = d, s
    return best if score >= 0.5 else None


def match(text: str) -> dict[str, Any] | None:
    t = (text or "").strip()
    if not t or len(t) > 100:
        return None
    if BT.search(t) and not CONNECT.match(t) and not DISCONNECT.match(t):
        if OFF.search(t):
            return {"op": "power", "on": False}
        if ON.search(t):
            return {"op": "power", "on": True}
    for pattern, on in ((DISCONNECT, False), (CONNECT, True)):
        if m := pattern.match(t):
            if not tool():
                return None
            device = _find(m.group(2))
            if device:
                return {"op": "connect", "on": on, "device": device}
    return None


def execute(cmd: dict[str, Any], text: str = "") -> tuple[bool, str, str]:
    fr = bool(re.search(r"[éèàç]|\b(allume|[ée]teins|connecte|d[ée]connecte|active)\b", text, re.I))
    if cmd["op"] == "power":
        ok, err = set_power(cmd["on"])
        if not ok:
            return False, err or "Bluetooth didn't respond.", "Bluetooth"
        if fr:
            return True, "Bluetooth activé." if cmd["on"] else "Bluetooth désactivé.", "Bluetooth"
        return True, "Bluetooth is on." if cmd["on"] else "Bluetooth is off.", "Bluetooth"
    d = cmd["device"]
    ok, err = connect(d["address"], cmd["on"])
    if not ok:
        return False, err or ("I couldn't reach it." if not fr else "Je n'arrive pas à le joindre."), d["name"]
    if fr:
        return True, f"{d['name']} {'connecté' if cmd['on'] else 'déconnecté'}.", d["name"]
    return True, f"{d['name']} {'connected' if cmd['on'] else 'disconnected'}.", d["name"]
