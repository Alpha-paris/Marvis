"""Missions: several actions in one request, done only after you accept.

"Movie night", "turn off the lights, connect my speaker and set the volume to 30", "prepare my morning"…
Marvis turns the request into a short list of steps it really can do, shows and says the plan, and waits.
Say "yes" / "go" (or tap Accept) and it runs the steps one by one, reporting each one. Plans can be saved
by name ("save it as movie night") and started again later ("start movie night"), always with your OK.
"""
from __future__ import annotations

import json
import re
import threading
import time
from typing import Any, Iterator

from .settings import DATA, config

FILE = DATA / "missions.json"
_lock = threading.Lock()
_pending: dict[str, Any] = {}        # the plan waiting for "yes"
_last: dict[str, Any] = {}           # the last plan (for "save it as …")
EXPIRE_S = 180

YES = re.compile(r"^\s*(yes|yeah|yep|sure|ok(ay)?|go|go ahead|do it|start|accept|confirm|let'?s go|oui|ouais|vas-y|"
                 r"c'est parti|d'accord|lance|accepte|iyeh|ih|wakha|yallah|na3am|نعم|إيه|يالله)\b[\w\s,'!.]{0,24}$", re.I)
NO = re.compile(r"^\s*(no|nope|cancel|stop|forget it|non|annule\w*|laisse tomber|la|lla|safi la|لا|ألغ)\b"
                r"(\s+(it|that|this|the mission|please|merci|thanks|ça|la mission)){0,2}\s*[.!]*\s*$", re.I)
TRIGGER = re.compile(r"\b(mission|routine|sc[ée]nario|"
                     r"(movie|cinema|film|party|sleep|night|work|focus|study|relax|reading|dinner|morning|evening|away|gaming|game) "
                     r"(mode|night|time|routine)|mode (cin[ée]ma|soir[ée]e|nuit|travail|f[eê]te|lecture|d[ée]tente)|soir[ée]e (film|cin[ée]ma)|"
                     r"(prepare|pr[ée]pare|get) (the house|the room|my morning|my evening|for bed|for sleep|my day|la maison|ma soir[ée]e)|"
                     r"get (me )?ready for (bed|sleep|work)|wajjed|wajed)\b", re.I)
EXPLICIT = re.compile(r"\b(mission|routine)\b", re.I)
SAVE = re.compile(r"\b(save|remember|keep|enregistre\w*|sauvegarde\w*|garde\w*)\b.{0,20}\b(as|comme|sous le nom|b smiya)\s+(?P<name>.+?)\s*[.!]*$", re.I)
SPLIT = re.compile(r"\s*(?:,|;|\band then\b|\bthen\b|\band\b|\bpuis\b|\bensuite\b|\bet\b|\bo\b|\bw\b|\bو)\s*", re.I)
START = re.compile(r"^\s*(?:start|run|launch|do|begin|play|lance\w*|d[ée]marre\w*|commence\w*|bda|ch3el)?\s*(?:the\s+|my\s+|la\s+|le\s+|ma\s+|mon\s+)?"
                   r"(?:mission\s+|routine\s+)?(?P<name>.+?)\s*[.!]*$", re.I)


# ------------------------------------------------------------------ saved missions
def saved() -> list[dict[str, Any]]:
    try:
        data = json.loads(FILE.read_text("utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _write(items: list[dict[str, Any]]) -> None:
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), "utf-8")
    tmp.replace(FILE)


def save(name: str, steps: list[str]) -> dict[str, Any]:
    name = name.strip().strip("\"'“”").strip()[:60]
    entry = {"name": name, "steps": [s for s in steps if s][:12], "created": time.strftime("%Y-%m-%d %H:%M")}
    with _lock:
        items = [m for m in saved() if m["name"].lower() != name.lower()]
        items.append(entry)
        _write(items)
    return entry


def delete(name: str) -> bool:
    with _lock:
        items = saved()
        kept = [m for m in items if m["name"].lower() != (name or "").lower()]
        if len(kept) == len(items):
            return False
        _write(kept)
        return True


def find_saved(text: str) -> dict[str, Any] | None:
    m = START.match(text or "")
    said = re.sub(r"[^\w\s]", "", (m.group("name") if m else text or "").lower()).strip()
    for mission in saved():
        name = re.sub(r"[^\w\s]", "", mission["name"].lower()).strip()
        if said == name or (len(name) > 3 and said.endswith(name) and len(said) - len(name) < 12):
            return mission
    return None


# ------------------------------------------------------------------ understanding one step
def classify(part: str) -> tuple[str, Any] | None:
    """Which direct ability can do this short command? (no model involved)"""
    from . import bluetooth, commands, home, live, voiceset
    p = part.strip(" .!")
    if len(p) < 3:
        return None
    if (c := voiceset.match(p)):
        return "settings", c
    if (c := bluetooth.match(p)):
        return "bluetooth", c
    if (c := commands.match(p)):
        return "command", c
    if (c := home.match(p)) and c.get("op") != "confirm":
        return "home", c
    if (k := live.wants(p)):
        return "live", k
    return None


def _split(text: str) -> list[str]:
    """Cut a request into short commands. "turn off the kitchen and the hall" keeps the verb for the second part."""
    out: list[str] = []
    for p in (p.strip(" .!") for p in SPLIT.split(text or "")):
        if not p:
            continue
        if out and not classify(p):
            verb = " ".join(out[-1].split()[:2])
            if classify(f"{verb} {p}"):
                p = f"{verb} {p}"
        out.append(p)
    return out


def _catalogue() -> str:
    from . import bluetooth, home
    names = [d["name"] for d in home.devices() if d["source"] != "shortcuts"][:25]
    shortcuts = [d["name"] for d in home.devices() if d["source"] == "shortcuts"][:15]
    bt = [d["name"] for d in bluetooth.paired()][:10] if bluetooth.tool() else []
    lines = [
        "turn on/off <device>, set <light> to <N>%, set the heating to <N> degrees, open/close <blinds>",
        "connect/disconnect <bluetooth device>, turn bluetooth on/off",
        "set the volume to <N>%, mute, open <app>, set a timer for <N> minutes, take a photo, open the camera",
        "what's the weather, give me the news, what time is it, brief me",
        "speak faster/slower, go offline/online",
    ]
    if names:
        lines.append("Home devices: " + ", ".join(names))
    if shortcuts:
        lines.append("Shortcuts you can say by name: " + ", ".join(shortcuts))
    if bt:
        lines.append("Bluetooth devices: " + ", ".join(bt))
    return "\n".join(lines)


def _llm_steps(text: str) -> list[str]:
    """Ask the model for simple commands only; each one is then checked by the direct abilities."""
    from . import cloud, llm
    system = ("You turn a request into a short list of simple commands, one per line, max 6 lines, no numbering, "
              "no explanations. Use ONLY these abilities:\n" + _catalogue() +
              "\nIf nothing fits, answer NONE.")
    prompt = f"Request: {text}"
    try:
        if cloud.ready():
            out = "".join(cloud.stream([{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                                       max_tokens=600, temperature=0.2))
        else:
            out = llm.complete(prompt, system, num_predict=120, temperature=0.2, timeout=25)
    except Exception as exc:
        print(f"[mission] planner: {exc}", flush=True)
        return []
    lines = [re.sub(r"^\s*([-*•]|\d+[.)])\s*", "", line).strip() for line in out.splitlines()]
    return [line for line in lines if line and line.upper() != "NONE"][:6]


def plan(text: str) -> dict[str, Any] | None:
    """A mission plan for this request, or None if it is not a mission."""
    t = (text or "").strip()
    if not t or len(t) > 300:
        return None
    mission = find_saved(t)
    if mission:
        steps, title = mission["steps"], mission["name"]
    else:
        whole = classify(t)
        if whole and whole[0] in ("command", "settings", "bluetooth"):
            return None          # "start translation between Arabic and French" is one command
        parts = _split(t)
        known = [p for p in parts if classify(p)]
        if len(parts) >= 2 and len(known) >= 2:
            steps, title = known, "Your mission"
        elif whole:
            return None          # one ordinary command: just do it
        elif TRIGGER.search(t):
            steps = [s for s in _llm_steps(t) if classify(s)]
            title = re.sub(r"^\s*(please\s+|can you\s+)?(prepare|pr[ée]pare\w*|set up|start|get( me)? ready for)\s+", "", t, flags=re.I)[:40].strip(" ?.!") or "Mission"
            if not steps:
                return {"title": title, "steps": [], "empty": True} if EXPLICIT.search(t) else None
        else:
            return None
    p = {"id": f"m{time.time_ns()}", "title": title[:1].upper() + title[1:], "steps": [{"text": s} for s in steps], "at": time.time()}
    with _lock:
        _pending.clear(); _pending.update(p)
        _last.clear(); _last.update(p)
    return p


def pending() -> dict[str, Any] | None:
    with _lock:
        if _pending and time.time() - _pending["at"] < EXPIRE_S:
            return dict(_pending)
    return None


def cancel() -> None:
    with _lock:
        _pending.clear()


def say_plan(p: dict[str, Any], fr: bool) -> str:
    if p.get("empty"):
        return ("Je ne sais pas encore faire ça avec tes appareils." if fr
                else "I can't do that with your devices yet. Tell me the steps and I'll do them.")
    steps = "; ".join(s["text"] for s in p["steps"])
    return (f"Voici le plan : {steps}. Je lance ?" if fr else f"Here's the plan: {steps}. Shall I go?")


def run(p: dict[str, Any], fr: bool = False) -> Iterator[dict[str, Any]]:
    """Execute an accepted plan step by step. Yields progress events and finally a summary."""
    from . import bluetooth, home, live, tools, voiceset
    cancel()
    done = 0
    extra: list[str] = []
    for i, step in enumerate(p["steps"]):
        text = step["text"]
        found = classify(text)
        ok, said = False, "I can't do that one."
        if found:
            kind, cmd = found
            try:
                if kind == "settings":
                    ok, said, _ = voiceset.execute(cmd, text)
                    if ok:
                        from .server import public_config
                        yield {"type": "action", "name": "settings", "label": "Settings", "ok": True, "args": {},
                               "result": "", "config": public_config(config())}
                elif kind == "bluetooth":
                    ok, said, _ = bluetooth.execute(cmd, text)
                elif kind == "home":
                    ok, said, _ = home.execute(cmd, text)
                elif kind == "live":
                    said, ok = live.answer(cmd, text), True
                    extra.append(said)
                elif kind == "command":
                    if cmd["device"]:
                        yield {"type": "action", "name": cmd["name"], "args": cmd["args"], "device": True, "ok": True,
                               "label": tools.LABELS.get(cmd["name"], cmd["name"])}
                        ok, said = True, cmd.get("say") or "Done."
                    else:
                        ok, result, said = tools.run(cmd["name"], cmd["args"])
                        said = said or result
            except Exception as exc:
                ok, said = False, str(exc)
        done += ok
        yield {"type": "mission_step", "id": p["id"], "index": i, "ok": bool(ok), "text": text, "said": (said or "")[:200]}
    total = len(p["steps"])
    if fr:
        summary = f"Mission terminée : {done} sur {total}." if done < total else "Mission terminée."
    else:
        summary = f"Mission done: {done} of {total} steps worked." if done < total else "Mission done."
    if extra:
        summary += " " + " ".join(extra)
    yield {"type": "mission_done", "id": p["id"], "done": done, "total": total, "say": summary}


def save_last(name: str) -> dict[str, Any] | None:
    with _lock:
        last = dict(_last)
    if not last or not last.get("steps"):
        return None
    return save(name, [s["text"] for s in last["steps"]])
