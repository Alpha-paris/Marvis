"""Find devices around you: Bluetooth devices nearby and smart devices on the Wi-Fi (Bonjour / mDNS).

Nothing is connected automatically: found devices wait for you to accept them. Marvis checks the Wi-Fi quietly
every few minutes and tells you when something new shows up.
"""
from __future__ import annotations

import re
import subprocess
import threading
import time
from typing import Any

from . import bluetooth, local_devices

# service type -> (kind, label, can Marvis control it directly?)
SERVICES = {
    "_hue._tcp": ("hue", "Philips Hue bridge", True),
    "_shelly._tcp": ("shelly", "Shelly", True),
    "_wled._tcp": ("wled", "WLED lights", True),
    "_http._tcp": ("http", "Web device", False),
    "_home-assistant._tcp": ("home_assistant", "Home Assistant", False),
    "_hap._tcp": ("homekit", "Apple Home accessory", False),
    "_googlecast._tcp": ("cast", "Chromecast / Google speaker", False),
    "_airplay._tcp": ("airplay", "AirPlay TV or speaker", False),
    "_ipp._tcp": ("printer", "Printer", False),
}
HINTS = {
    "home_assistant": "Add its address and a token in Settings → Home to control everything it knows.",
    "homekit": "Add it in the Home app on your iPhone, then make a shortcut in the Marvis folder.",
    "cast": "Seen on your Wi-Fi. Control it through Home Assistant.",
    "airplay": "Seen on your Wi-Fi. Control it through Home Assistant or Apple Home.",
    "printer": "Seen on your Wi-Fi.",
}

_lock = threading.Lock()
_found: dict[str, dict[str, Any]] = {}      # key -> candidate
_ignored: set[str] = set()
_announced: set[str] = set()
_started = False


def _dns_sd(args: list[str], seconds: float) -> str:
    """Run dns-sd (macOS Bonjour tool) for a few seconds and return what it printed."""
    try:
        proc = subprocess.Popen(["dns-sd", *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    except OSError:
        return ""
    try:
        out, _ = proc.communicate(timeout=seconds)
    except subprocess.TimeoutExpired:
        proc.kill()
        out, _ = proc.communicate()
    return out or ""


ADD = re.compile(r"^\S+\s+Add\s+\d+\s+\d+\s+\S+\s+(\S+)\s+(.+?)\s*$")
REACH = re.compile(r"can be reached at (\S+?)\.?:(\d+)")


def browse(service: str, seconds: float = 2.5) -> list[str]:
    names = []
    for line in _dns_sd(["-B", service, "local."], seconds).splitlines():
        m = ADD.match(line)
        if m and m.group(2) not in names:
            names.append(m.group(2))
    return names


def resolve(name: str, service: str, seconds: float = 2.0) -> tuple[str, int] | None:
    m = REACH.search(_dns_sd(["-L", name, service, "local."], seconds))
    return (m.group(1), int(m.group(2))) if m else None


def _http_kind(name: str) -> str | None:
    low = name.lower()
    if low.startswith("shelly"):
        return "shelly"
    if "wled" in low:
        return "wled"
    if "tasmota" in low:
        return "tasmota"
    return None


def scan_network() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    results: dict[str, list[str]] = {}

    def run(service: str) -> None:
        results[service] = browse(service)

    threads = [threading.Thread(target=run, args=(s,), daemon=True) for s in SERVICES]
    for t in threads:
        t.start()
    for t in threads:
        t.join(6)
    resolvers = []
    for service, names in results.items():
        kind, label, controllable = SERVICES[service]
        for name in names:
            if service == "_http._tcp":
                kind_http = _http_kind(name)
                if not kind_http:
                    continue
                k, ctl = kind_http, True
            else:
                k, ctl = kind, controllable
            cand = {"key": f"net:{k}:{name}", "kind": k, "name": name, "label": label if k == kind else k.capitalize(),
                    "source": "wifi", "controllable": ctl, "hint": HINTS.get(k, ""), "service": service}
            found.append(cand)
            if ctl:
                resolvers.append(cand)

    def res(c: dict[str, Any]) -> None:
        r = resolve(c["name"], c["service"])
        if r:
            c["host"], c["port"] = r

    threads = [threading.Thread(target=res, args=(c,), daemon=True) for c in resolvers]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    return [c for c in found if not c["controllable"] or c.get("host")]


def scan_bluetooth(seconds: int = 8) -> list[dict[str, Any]]:
    """Nearby Bluetooth devices that are in pairing mode."""
    if not bluetooth.tool():
        return []
    try:
        out = subprocess.run([bluetooth.tool(), "--inquiry", str(seconds), "--format", "json"], capture_output=True,
                             text=True, timeout=seconds + 10)
        import json
        items = json.loads(out.stdout or "[]")
    except Exception:
        return []
    paired = {d["address"] for d in bluetooth.paired()}
    return [{"key": f"bt:{d.get('address')}", "kind": "bluetooth", "name": d.get("name") or d.get("address"),
             "label": "Bluetooth device", "source": "bluetooth", "controllable": True, "address": d.get("address"),
             "hint": "Put it in pairing mode, then accept."}
            for d in items if isinstance(d, dict) and d.get("address") and d.get("address") not in paired]


def scan(bluetooth_too: bool = True) -> list[dict[str, Any]]:
    """Scan now. Returns devices that are new (not accepted, not ignored)."""
    found = scan_network()
    if bluetooth_too:
        found += scan_bluetooth()
    with _lock:
        for c in found:
            c["seen"] = time.time()
            _found[c["key"]] = c
    return new()


def new() -> list[dict[str, Any]]:
    with _lock:
        items = list(_found.values())
    return [c for c in items if c["key"] not in _ignored and not local_devices.is_known(c["key"])]


def ignore(key: str) -> None:
    with _lock:
        _ignored.add(key)


def get(key: str) -> dict[str, Any] | None:
    with _lock:
        return _found.get(key)


def accept(key: str) -> tuple[bool, str]:
    """You said yes: connect this device."""
    cand = get(key)
    if not cand:
        return False, "I don't see that device any more. Scan again."
    if cand["kind"] == "bluetooth":
        try:
            out = subprocess.run([bluetooth.tool(), "--pair", cand["address"]], capture_output=True, text=True, timeout=40)
            if out.returncode:
                return False, f"Pairing failed. Is {cand['name']} still in pairing mode?"
            ok, err = bluetooth.connect(cand["address"], True)
        except Exception as exc:
            return False, str(exc)
        if ok:
            ignore(key)          # it is now a paired device, listed under Bluetooth
        return ok, f"{cand['name']} is paired and connected." if ok else err
    if not cand.get("controllable"):
        return False, cand.get("hint") or "Marvis can see this device but cannot control it directly."
    ok, msg, _ = local_devices.accept(cand)
    return ok, msg


def fresh_announcements() -> list[dict[str, Any]]:
    """New controllable devices that were not announced yet (for the 'New device found' card)."""
    out = []
    for c in new():
        if c.get("controllable") and c["key"] not in _announced:
            _announced.add(c["key"])
            out.append(c)
    return out


def start_background(every: float = 180) -> None:
    """Quietly look at the Wi-Fi every few minutes (Bluetooth scans only when you ask: they interrupt audio)."""
    global _started
    if _started:
        return
    _started = True

    def loop() -> None:
        time.sleep(20)
        while True:
            try:
                scan(bluetooth_too=False)
            except Exception as exc:
                print(f"[discover] {exc}", flush=True)
            time.sleep(every)

    threading.Thread(target=loop, name="discover", daemon=True).start()


# ------------------------------------------------------------------ by voice
SCAN = re.compile(r"\b(scan|search|look|find|detect|cherche\w*|trouve\w*|d[ée]tecte\w*|qalleb|9alleb)\b.{0,20}\b(devices?|appareils?|gadgets?|"
                  r"bluetooth|nearby|around|autour|aj?hiza|أجهزة)\b|\bnew devices?\b|\bnouveaux appareils\b", re.I)


def match(text: str) -> bool:
    return bool(SCAN.search(text or "")) and len(text) < 90


def say_scan(text: str) -> tuple[str, list[dict[str, Any]]]:
    fr = bool(re.search(r"[éèàç]|\b(cherche|trouve|appareils|autour)\b", text, re.I))
    items = scan(bluetooth_too=True)
    ctl = [c for c in items if c.get("controllable")]
    if not items:
        return ("Je ne trouve aucun nouvel appareil." if fr else "I don't see any new devices."), []
    names = ", ".join(c["name"] for c in (ctl or items)[:4])
    if ctl:
        return ((f"J'ai trouvé {len(ctl)} appareil{'s' if len(ctl) > 1 else ''} : {names}. Tu veux que je me connecte ?" if fr else
                 f"I found {len(ctl)} new device{'s' if len(ctl) > 1 else ''}: {names}. Do you want me to connect?"), ctl)
    return ((f"Je vois {names}, mais je ne peux pas les contrôler directement." if fr else
             f"I can see {names}, but I can't control them directly."), [])


# ------------------------------------------------------------------ "Do you want me to connect?" — waiting for yes
_offer: dict[str, Any] = {}


def set_offer(keys: list[str]) -> None:
    _offer.clear()
    _offer.update(keys=keys, at=time.time())


def offer() -> list[str]:
    if _offer and time.time() - _offer.get("at", 0) < 120:
        return list(_offer["keys"])
    return []


def clear_offer() -> None:
    _offer.clear()
