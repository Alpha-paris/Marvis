"""Devices Marvis talks to directly on your Wi-Fi, without any hub or cloud: Philips Hue bridges, Shelly plugs
and relays, WLED light strips and Tasmota plugs. A device is only used after you ACCEPT it (Devices page or "yes").
Accepted devices are kept in data/devices.json and show up with the other home devices (voice + tiles)."""
from __future__ import annotations

import json
import threading
import time
import urllib.parse
import urllib.request
from typing import Any

from .settings import DATA

FILE = DATA / "devices.json"
_lock = threading.Lock()
TIMEOUT = 4


def _load() -> list[dict[str, Any]]:
    try:
        data = json.loads(FILE.read_text("utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save(items: list[dict[str, Any]]) -> None:
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), "utf-8")
    tmp.replace(FILE)


def accepted() -> list[dict[str, Any]]:
    with _lock:
        return _load()


def is_known(key: str) -> bool:
    return any(d.get("key") == key for d in accepted())


def forget(key: str) -> bool:
    with _lock:
        items = _load()
        kept = [d for d in items if d.get("key") != key]
        if len(kept) == len(items):
            return False
        _save(kept)
        return True


def _http(method: str, url: str, payload: Any = None) -> Any:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
        body = response.read()
    try:
        return json.loads(body) if body else None
    except ValueError:
        return body.decode("utf-8", "replace")


def _base(host: str, port: int | None = None) -> str:
    return f"http://{host}" + (f":{port}" if port and port not in (80, 443) else "")


# ------------------------------------------------------------------ accepting a found device
def accept(candidate: dict[str, Any]) -> tuple[bool, str, dict[str, Any] | None]:
    """Connect a discovered device. Returns (ok, message, saved device). Hue needs its button pressed first."""
    kind, host, port = candidate.get("kind"), candidate.get("host", ""), candidate.get("port")
    entry = {"key": candidate["key"], "kind": kind, "host": host, "port": port, "name": candidate.get("name") or kind,
             "added": time.strftime("%Y-%m-%d %H:%M")}
    try:
        if kind == "hue":
            answer = _http("POST", f"http://{host}/api", {"devicetype": "ai_glasses#marvis"})
            item = (answer or [{}])[0] if isinstance(answer, list) else {}
            if "success" in item:
                entry["user"] = item["success"]["username"]
            elif (item.get("error") or {}).get("type") == 101:
                return False, "Press the round button on top of the Hue bridge, then accept again within 30 seconds.", None
            else:
                return False, f"The Hue bridge refused: {item}", None
        elif kind == "shelly":
            info = _http("GET", _base(host, port) + "/shelly") or {}
            entry["gen"] = 2 if info.get("gen", 1) >= 2 else 1
            entry["name"] = info.get("name") or candidate.get("name") or "Shelly"
        elif kind == "wled":
            info = _http("GET", _base(host, port) + "/json/info") or {}
            entry["name"] = info.get("name") or candidate.get("name") or "WLED lights"
        elif kind == "tasmota":
            status = _http("GET", _base(host, port) + "/cm?cmnd=Status") or {}
            entry["name"] = ((status.get("Status") or {}).get("DeviceName")) or candidate.get("name") or "Tasmota plug"
        else:
            return False, "Marvis can see this device but cannot control it directly yet.", None
    except Exception as exc:
        return False, f"I couldn't reach {candidate.get('name', 'the device')}: {exc}", None
    with _lock:
        items = [d for d in _load() if d.get("key") != entry["key"]]
        items.append(entry)
        _save(items)
    return True, f"{entry['name']} is connected.", entry


# ------------------------------------------------------------------ what each accepted device offers
def controllables() -> list[dict[str, Any]]:
    """Accepted devices as controllable items (a Hue bridge expands into its lights)."""
    out: list[dict[str, Any]] = []
    for d in accepted():
        try:
            if d["kind"] == "hue" and d.get("user"):
                lights = _http("GET", f"http://{d['host']}/api/{d['user']}/lights") or {}
                for lid, light in lights.items():
                    out.append({"id": f"hue|{d['key']}|{lid}", "name": light.get("name", f"Hue light {lid}"),
                                "domain": "light", "source": "local", "state": "on" if (light.get("state") or {}).get("on") else "off"})
                groups = _http("GET", f"http://{d['host']}/api/{d['user']}/groups") or {}
                for gid, group in groups.items():
                    if group.get("type") in ("Room", "Zone"):
                        out.append({"id": f"huegroup|{d['key']}|{gid}", "name": group.get("name", f"Room {gid}"),
                                    "domain": "light", "source": "local",
                                    "state": "on" if (group.get("state") or {}).get("any_on") else "off"})
            elif d["kind"] == "shelly":
                if d.get("gen") == 2:
                    st = _http("GET", _base(d["host"], d.get("port")) + "/rpc/Switch.GetStatus?id=0") or {}
                    on = bool(st.get("output"))
                else:
                    st = _http("GET", _base(d["host"], d.get("port")) + "/relay/0") or {}
                    on = bool(st.get("ison"))
                out.append({"id": f"shelly|{d['key']}", "name": d["name"], "domain": "switch", "source": "local",
                            "state": "on" if on else "off"})
            elif d["kind"] == "wled":
                st = _http("GET", _base(d["host"], d.get("port")) + "/json/state") or {}
                out.append({"id": f"wled|{d['key']}", "name": d["name"], "domain": "light", "source": "local",
                            "state": "on" if st.get("on") else "off"})
            elif d["kind"] == "tasmota":
                st = _http("GET", _base(d["host"], d.get("port")) + "/cm?cmnd=Power") or {}
                on = str(st.get("POWER", st.get("POWER1", ""))).upper() == "ON"
                out.append({"id": f"tasmota|{d['key']}", "name": d["name"], "domain": "switch", "source": "local",
                            "state": "on" if on else "off"})
        except Exception as exc:
            out.append({"id": f"{d['kind']}|{d['key']}", "name": d["name"],
                        "domain": "light" if d["kind"] in ("hue", "wled") else "switch", "source": "local",
                        "state": "unavailable", "error": str(exc)[:80]})
    return out


def call(item: dict[str, Any], intent: dict[str, Any]) -> tuple[bool, str]:
    """Do an action (on / off / brightness) on one controllable item."""
    kind, key, *rest = item["id"].split("|")
    dev = next((d for d in accepted() if d["key"] == key), None)
    if not dev:
        return False, "That device was removed."
    action = intent["action"]
    on = action not in ("off", "close")
    bri = intent.get("value") if action == "brightness" else None
    base = _base(dev["host"], dev.get("port"))
    try:
        if kind in ("hue", "huegroup"):
            body: dict[str, Any] = {"on": bool(on and bri != 0)}
            if bri is not None:
                body["bri"] = max(1, min(254, round(bri * 2.54)))
            path = f"lights/{rest[0]}/state" if kind == "hue" else f"groups/{rest[0]}/action"
            _http("PUT", f"http://{dev['host']}/api/{dev['user']}/{path}", body)
        elif kind == "shelly":
            if dev.get("gen") == 2:
                _http("GET", base + f"/rpc/Switch.Set?id=0&on={'true' if on else 'false'}")
            else:
                _http("GET", base + f"/relay/0?turn={'on' if on else 'off'}")
        elif kind == "wled":
            body = {"on": bool(on and bri != 0)}
            if bri is not None:
                body["bri"] = max(1, min(255, round(bri * 2.55)))
            _http("POST", base + "/json/state", body)
        elif kind == "tasmota":
            cmd = f"Dimmer {bri}" if bri is not None else f"Power {'On' if on else 'Off'}"
            _http("GET", base + "/cm?" + urllib.parse.urlencode({"cmnd": cmd}))
        else:
            return False, "Unknown device type."
        return True, ""
    except Exception as exc:
        return False, f"{item['name']} did not answer: {exc}"


def accepted_public() -> list[dict[str, Any]]:
    """Accepted devices for the page, without secrets."""
    return [{"key": d["key"], "kind": d["kind"], "name": d["name"], "host": d.get("host", ""), "added": d.get("added", "")}
            for d in accepted()]
