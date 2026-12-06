"""Actions the AI may take. Server tools run on this Mac; device tools are done by the app/glasses.

Each server tool returns (result_for_the_model, sentence_to_say_or_None). When a sentence is
returned the reply is spoken straight away without a second model call (faster).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .settings import DATA, PROJECT_ROOT, load_json, save_json

MEMORY_FILE = DATA / "memory.json"
PHOTOS = PROJECT_ROOT / "media" / "photos"


def _fn(name: str, description: str, properties: dict[str, Any] | None = None, required: list[str] | None = None):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties or {}, "required": required or []}}}


S = {"type": "string"}
N = {"type": "number"}

SCHEMAS = [
    _fn("look", "See through the glasses camera to answer questions about what is in front of the user, "
        "read text, describe the scene.", {"question": S}, ["question"]),
    _fn("take_photo", "Take and save a photo with the glasses camera."),
    _fn("take_video", "Record a video with the glasses camera.", {"seconds": N}),
    _fn("stop_video", "Stop the video recording."),
    _fn("answer_call", "Answer the incoming phone or FaceTime call."),
    _fn("decline_call", "Decline or hang up the current call."),
    _fn("call_contact", "Phone someone from the user's contacts, or a phone number.", {"name": S}, ["name"]),
    _fn("camera", "Turn the glasses camera on or off.", {"on": {"type": "boolean"}}, ["on"]),
    _fn("set_timer", "Start a countdown timer.", {"minutes": N, "label": S}, ["minutes"]),
    _fn("open_translator", "Open live two-way conversation translation between two languages (ISO codes like en, fr, ar).",
        {"language_a": S, "language_b": S}),
    _fn("add_reminder", "Add a reminder to the Mac Reminders app.", {"text": S, "due": {
        "type": "string", "description": "Optional local date-time YYYY-MM-DD HH:MM"}}, ["text"]),
    _fn("add_calendar_event", "Create an event in the Mac Calendar app.", {
        "title": S, "start": {"type": "string", "description": "Local date-time YYYY-MM-DD HH:MM"},
        "minutes": N}, ["title", "start"]),
    _fn("create_note", "Write a note in the Mac Notes app.", {"title": S, "body": S}, ["title", "body"]),
    _fn("open_app", "Open an application on the Mac, for example Safari, Music, Maps, Calendar.", {"name": S}, ["name"]),
    _fn("open_website", "Open a website or web search in the browser.", {"url_or_search": S}, ["url_or_search"]),
    _fn("set_volume", "Set the speaker volume from 0 to 100.", {"percent": N}, ["percent"]),
    _fn("device_status", "Battery level, charging state, free storage and time."),
    _fn("find_files", "Search the user's files by name.", {"name": S}, ["name"]),
    _fn("remember", "Save a fact the user asks you to remember.", {"fact": S}, ["fact"]),
    _fn("recall", "Look up the facts the user asked you to remember."),
]

DEVICE_TOOLS = {"look", "take_photo", "take_video", "stop_video", "camera", "set_timer", "open_translator"}
VIDEOS = PROJECT_ROOT / "media" / "videos"


def _mac() -> bool:
    return os.uname().sysname == "Darwin"


def _osa(script: str, timeout: float = 15) -> str:
    if not _mac():
        raise RuntimeError("This action needs macOS.")
    result = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        message = result.stderr.strip().splitlines()[-1] if result.stderr.strip() else "AppleScript failed"
        if "-1743" in message or "not allowed" in message.lower():
            raise RuntimeError("macOS blocked it. Allow Terminal (or Python) in System Settings > Privacy & Security > Automation.")
        raise RuntimeError(message)
    return result.stdout.strip()


def _q(text: str) -> str:
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _date(value: str) -> datetime:
    value = (value or "").strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(value[:19], fmt)
        except ValueError:
            continue
    raise RuntimeError(f"I could not read the date '{value}'.")


def _as_date(var: str, when: datetime) -> str:
    """AppleScript that builds a date without depending on the Mac's locale."""
    return (f"set {var} to current date\n"
            f"set year of {var} to {when.year}\nset month of {var} to {when.month}\nset day of {var} to {when.day}\n"
            f"set hours of {var} to {when.hour}\nset minutes of {var} to {when.minute}\nset seconds of {var} to 0\n")


# ------------------------------------------------------------------ server tools
def add_reminder(text: str, due: str = "") -> tuple[str, str | None]:
    script = 'tell application "Reminders"\n'
    if due:
        when = _date(due)
        script = _as_date("d", when) + script + f"make new reminder with properties {{name:{_q(text)}, remind me date:d}}\n"
        said = f"Reminder set for {when:%A %H:%M}: {text}."
    else:
        script += f"make new reminder with properties {{name:{_q(text)}}}\n"
        said = f"Added to your reminders: {text}."
    _osa(script + "end tell")
    return "Reminder created.", said


def add_calendar_event(title: str, start: str, minutes: float = 60) -> tuple[str, str | None]:
    when = _date(start)
    script = (_as_date("s", when) + f"set e to s + ({int(minutes or 60)} * minutes)\n"
              'tell application "Calendar"\n'
              "set c to first calendar whose writable is true\n"
              f"make new event at end of events of c with properties {{summary:{_q(title)}, start date:s, end date:e}}\n"
              "end tell")
    _osa(script, timeout=25)
    return "Event created.", f"Added {title} to your calendar on {when:%A %d %B at %H:%M}."


def create_note(title: str, body: str) -> tuple[str, str | None]:
    html = f"<h1>{title}</h1><p>{body}</p>".replace("\n", "<br>")
    _osa(f'tell application "Notes" to make new note with properties {{name:{_q(title)}, body:{_q(html)}}}')
    return "Note saved.", f"Saved a note called {title}."


def open_app(name: str) -> tuple[str, str | None]:
    if not _mac():
        raise RuntimeError("Opening apps needs macOS.")
    result = subprocess.run(["open", "-a", name], capture_output=True, text=True, timeout=10)
    if result.returncode:
        raise RuntimeError(f"I could not find an app called {name}.")
    return f"{name} opened.", f"Opening {name}."


def open_website(url_or_search: str) -> tuple[str, str | None]:
    target = url_or_search.strip()
    if not re.match(r"^https?://", target):
        if re.match(r"^[\w-]+(\.[\w-]+)+(/.*)?$", target):
            target = "https://" + target
        else:
            from urllib.parse import quote_plus
            target = "https://duckduckgo.com/?q=" + quote_plus(target)
    subprocess.run(["open", target], timeout=10, check=False)
    return f"Opened {target}.", "Opening it in your browser."


def set_volume(percent: float) -> tuple[str, str | None]:
    level = max(0, min(100, int(percent)))
    _osa(f"set volume output volume {level}")
    return f"Volume {level}%.", f"Volume set to {level} percent."


def device_status() -> tuple[str, str | None]:
    parts = [f"Local time {datetime.now():%A %d %B %Y %H:%M}."]
    if _mac():
        out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=5).stdout
        m = re.search(r"(\d+)%;\s*([^;]+);", out)
        if m:
            parts.append(f"Battery {m.group(1)}%, {m.group(2).strip()}.")
    parts.append(f"Free storage {shutil.disk_usage(Path.home()).free / 1e9:.1f} GB.")
    said = None
    if len(parts) > 2:  # battery found: say just that, briefly
        m2 = re.search(r"Battery (\d+)%, ([^.]+)", parts[1])
        if m2:
            said = f"Battery at {m2.group(1)} percent, {m2.group(2).replace('discharging', 'not charging')}."
    return " ".join(parts), said


def find_files(name: str) -> tuple[str, str | None]:
    if not _mac():
        raise RuntimeError("File search needs macOS.")
    out = subprocess.run(["mdfind", "-onlyin", str(Path.home()), "-name", name],
                         capture_output=True, text=True, timeout=10).stdout.splitlines()
    out = [p for p in out if "/Library/" not in p and "/." not in p][:6]
    if not out:
        return f"No files named like '{name}'.", f"I could not find any file named {name}."
    return "Found:\n" + "\n".join(p.replace(str(Path.home()), "~") for p in out), None


def remember(fact: str) -> tuple[str, str | None]:
    facts = load_json(MEMORY_FILE, [])
    facts = facts if isinstance(facts, list) else []
    facts.append({"fact": fact.strip()[:300], "time": datetime.now().isoformat(timespec="minutes")})
    save_json(MEMORY_FILE, facts[-100:])
    return "Saved.", "I'll remember that."


FACT_PATTERNS = re.compile(
    r"\b(i(?:'m| am) (?:a |an )?(?:student|engineer|developer|teacher|nurse|doctor|from|living|learning|studying|working|preparing)\b.*|"
    r"i live in .*|i work (?:at|as|in|for) .*|i (?:really )?(?:love|like|hate|enjoy|prefer) .*|my (?:favou?rite|wife|husband|girlfriend|"
    r"boyfriend|son|daughter|brother|sister|mother|father|mom|dad|birthday|job|goal|dream|project) .*|"
    r"je suis (?:étudiant|ingénieur|développeur|en train d'apprendre|marocain|de) .*|j'habite .*|je travaille .*|"
    r"j'(?:aime|adore|déteste|préfère) .*|mon (?:projet|objectif|rêve|travail|anniversaire) .*|ma (?:copine|femme|mère|sœur) .*)", re.I)


def auto_remember(text: str) -> str | None:
    """Keep personal facts the user mentions ("I'm learning Python", "j'habite à Puteaux")."""
    if not text or "?" in text or len(text) > 220:
        return None
    m = FACT_PATTERNS.search(text)
    if not m:
        return None
    fact = m.group(0).strip(" .!")
    if len(fact.split()) < 4:
        return None
    facts = load_json(MEMORY_FILE, [])
    facts = facts if isinstance(facts, list) else []
    if any(f.get("fact", "").lower() == fact.lower() for f in facts):
        return None
    facts.append({"fact": fact[:200], "time": datetime.now().isoformat(timespec="minutes"), "auto": True})
    save_json(MEMORY_FILE, facts[-100:])
    return fact


def recall() -> tuple[str, str | None]:
    facts = load_json(MEMORY_FILE, [])
    if not facts:
        return "Nothing saved yet.", "You have not asked me to remember anything yet."
    return "Saved facts:\n" + "\n".join(f"- {f['fact']}" for f in facts[-25:]), None


# ------------------------------------------------------------------ calls
# Calls ring on the Mac through iPhone "Calls on Other Devices" (Continuity) or FaceTime.
# macOS has no public API to answer, so the banner's button is pressed through Accessibility.
_CALL_BUTTON = """
tell application "System Events"
  if not (exists process "NotificationCenter") then return "none"
  tell process "NotificationCenter"
    repeat with w in windows
      try
        set found to (every UI element of (entire contents of w) whose role is "AXButton" and (name is in {%s}))
        if (count of found) > 0 then
          click item 1 of found
          return "ok"
        end if
      end try
    end repeat
  end tell
  if exists process "FaceTime" then
    tell process "FaceTime"
      repeat with w in windows
        try
          set found to (every button of (entire contents of w) whose name is in {%s})
          if (count of found) > 0 then
            click item 1 of found
            return "ok"
          end if
        end try
      end repeat
    end tell
  end if
end tell
return "none"
"""
ACCEPT_NAMES = '"Accept", "Answer", "Accepter", "Répondre", "قبول", "رد"'
DECLINE_NAMES = '"Decline", "End", "Hang Up", "Refuser", "Raccrocher", "Fin", "رفض", "إنهاء"'


def _press_call_button(names: str) -> bool:
    try:
        return _osa(_CALL_BUTTON % (names, names), timeout=8) == "ok"
    except RuntimeError as exc:
        if "assistive" in str(exc).lower() or "-1719" in str(exc) or "-25211" in str(exc):
            raise RuntimeError("macOS needs Accessibility permission: System Settings > Privacy & Security > "
                               "Accessibility, then allow Terminal.") from exc
        raise


def answer_call() -> tuple[str, str | None]:
    if _press_call_button(ACCEPT_NAMES):
        return "Call answered.", "Answering."
    return "No incoming call found.", "I don't see an incoming call right now."


def decline_call() -> tuple[str, str | None]:
    if _press_call_button(DECLINE_NAMES):
        return "Call declined.", "Done, call ended."
    return "No call found.", "There is no call to end right now."


def call_contact(name: str) -> tuple[str, str | None]:
    number = re.sub(r"[^\d+]", "", name)
    label = name
    if len(number) < 6:
        script = ('tell application "Contacts"\n'
                  f"set found to every person whose name contains {_q(name)}\n"
                  'if (count of found) is 0 then return ""\n'
                  "set p to item 1 of found\n"
                  'if (count of phones of p) is 0 then return "nophone|" & (name of p)\n'
                  'return (value of first phone of p) & "|" & (name of p)\n'
                  "end tell")
        out = _osa(script, timeout=12)
        if not out:
            return f"No contact named {name}.", f"I could not find {name} in your contacts."
        number, label = out.split("|", 1)
        if number == "nophone":
            return f"{label} has no phone number.", f"{label} has no phone number in your contacts."
        number = re.sub(r"[^\d+]", "", number)
    subprocess.run(["open", f"tel://{number}"], timeout=10, check=False)
    return f"Calling {label} ({number}).", f"Calling {label}. Confirm on screen if your Mac asks."


def _set_config(key: str, value: str) -> None:
    from .settings import save_config, validate_update
    new, error = validate_update({key: value}, set())
    if error:
        raise RuntimeError(error)
    save_config(new)


def set_user_name(name: str, lang: str = "en") -> tuple[str, str | None]:
    _set_config("user_name", name[:40])
    said = {"fr": f"Enchanté, {name} ! Je m'en souviendrai.", "ary": f"Mtcherfin a {name}! Ghadi n3qel 3la smitek.",
            "ar": f"تشرفنا يا {name}! سأتذكر اسمك."}.get(lang, f"Nice to meet you, {name}. I'll remember that.")
    return f"User name set to {name}.", said


def set_assistant_name(name: str, lang: str = "en") -> tuple[str, str | None]:
    _set_config("assistant_name", name[:30])
    said = {"fr": f"J'adore ! À partir de maintenant, je m'appelle {name}.", "ary": f"Zwin! Mn daba smiti {name}.",
            "ar": f"جميل! من الآن اسمي {name}."}.get(lang, f"I love it. From now on, I'm {name}.")
    return f"Assistant name set to {name}.", said


SERVER_TOOLS: dict[str, Callable[..., tuple[str, str | None]]] = {
    "add_reminder": add_reminder, "add_calendar_event": add_calendar_event, "create_note": create_note,
    "open_app": open_app, "open_website": open_website, "set_volume": set_volume,
    "device_status": device_status, "find_files": find_files, "remember": remember, "recall": recall,
    "answer_call": answer_call, "decline_call": decline_call, "call_contact": call_contact,
    "set_user_name": set_user_name, "set_assistant_name": set_assistant_name,
}

LABELS = {
    "add_reminder": "Reminder", "add_calendar_event": "Calendar", "create_note": "Note", "open_app": "Open app",
    "open_website": "Browser", "set_volume": "Volume", "device_status": "Status", "find_files": "Files",
    "remember": "Memory", "recall": "Memory", "look": "Vision", "take_photo": "Photo", "camera": "Camera",
    "set_timer": "Timer", "open_translator": "Translator", "take_video": "Video", "stop_video": "Video",
    "answer_call": "Call", "decline_call": "Call", "call_contact": "Call", "calculate": "Maths", "set_user_name": "Memory", "set_assistant_name": "Name",
}


def run(name: str, args: dict[str, Any]) -> tuple[bool, str, str | None]:
    """Execute a server tool. Returns (ok, result_for_model, sentence_to_say)."""
    fn = SERVER_TOOLS.get(name)
    if fn is None:
        return False, f"Unknown tool {name}.", None
    try:
        clean = {k: v for k, v in (args or {}).items() if v not in (None, "")}
        result, said = fn(**clean)
        return True, result, said
    except TypeError as exc:
        return False, f"Wrong details for {name}: {exc}", None
    except subprocess.TimeoutExpired:
        return False, "The Mac took too long to respond.", None
    except Exception as exc:
        return False, str(exc), f"I could not do that: {exc}"


def save_photo(jpeg: bytes) -> Path:
    PHOTOS.mkdir(parents=True, exist_ok=True)
    path = PHOTOS / f"photo_{datetime.now():%Y%m%d_%H%M%S}.jpg"
    path.write_bytes(jpeg)
    return path


def save_video(data: bytes, extension: str = "webm") -> Path:
    VIDEOS.mkdir(parents=True, exist_ok=True)
    path = VIDEOS / f"video_{datetime.now():%Y%m%d_%H%M%S}.{extension}"
    path.write_bytes(data)
    return path


# A tool only runs when the user's own words ask for that kind of action.
INTENT = {
    "open_app": r"open|launch|start|ouvr|lance|d[ée]marr|7el|7ell|afta7|افتح|شغل",
    "open_website": r"open|search|look up|google|website|site|cherch|recherch|ouvr|9alleb|qalleb|ابحث|افتح",
    "set_volume": r"volume|louder|quieter|softer|mute|plus fort|moins fort|\bson\b|baisse|monte|صوت|t3li|naqqes",
    "add_reminder": r"remind|reminder|rappel|fakkar|ذكر|تذكير",
    "add_calendar_event": r"calendar|meeting|appointment|event|schedule|agenda|rendez|r[ée]union|موعد",
    "create_note": r"note|write (it|this|that) down|save (it|this|that)|[ée]cri|ktb|kteb|اكتب|سجل",
    "find_files": r"\b(files?|documents?|pdfs?|fichiers?|dossiers?|folders?)\b|ملف",
    "remember": r"remember|souviens|retiens|n'oublie|3qel|fakkar|تذكر|احفظ",
    "recall": r"remember|what did i|souviens|qu'est-ce que je|3qelti|تذكر",
    "device_status": r"battery|batter|charge|storage|stockage|espace|بطارية|status|time is it|heure",
    "take_photo": r"photo|picture|pic|shot|selfie|sawer|صور",
    "take_video": r"video|vid[ée]o|record|film|فيديو",
    "stop_video": r"stop|arr[êe]t|wa9ef|7bes|وقف",
    "camera": r"camera|cam[ée]ra|كاميرا",
    "set_timer": r"timer|minuteur|countdown|minutes?|secondes?|d9i9|دقيق",
    "open_translator": r"translat|tradu|terjem|tarjem|ترجم",
    "answer_call": r"answer|pick up|r[ée]pond|d[ée]croch|jaweb|رد",
    "decline_call": r"decline|hang up|reject|raccroch|refus|9te3|قطع",
    "call_contact": r"call|phone|appel|t[ée]l[ée]phon|3ayet|ttasel|اتصل|عيط",
}


LOOK_WORDS = r"\b(see|look|watch|in front|in my hand|around me|autour de moi|vois|regarde|devant|chof|kayn|شوف|ماذا ترى)\b|what('?s| is) (this|that)"


def relevant(question: str, images: bool = False) -> list[dict]:
    """Only the tool schemas this sentence could need: a short prompt is a fast prompt."""
    picked = [t for t in SCHEMAS if t["function"]["name"] in INTENT
              and re.search(INTENT[t["function"]["name"]], question or "", re.I)]
    if not images and re.search(LOOK_WORDS, question or "", re.I):
        picked.insert(0, next(t for t in SCHEMAS if t["function"]["name"] == "look"))
    return picked[:4]


def allowed(name: str, question: str) -> bool:
    pattern = INTENT.get(name)
    return True if pattern is None else bool(re.search(pattern, question or "", re.I))


def tool_guide() -> str:
    return ("You can act for the user with tools, but only when their latest message clearly asks for that action. "
            "Teaching, explaining, chatting, maths and questions about the world are answered directly in words, never "
            "with a tool. If the user says they cannot hear you, answer briefly in words. After a tool runs, confirm in a few words.")
