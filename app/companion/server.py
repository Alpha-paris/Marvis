"""HTTP API for the AI Glasses companion. Python standard library only."""
from __future__ import annotations

import base64
import urllib.request
import json
import os
import re
import shutil
import subprocess
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Iterator
from urllib.parse import parse_qs, urlparse

from . import offline_library
from . import bluetooth, builder, camera, cloud, kokoro, myvoice, teacher, voicebank, mystyle, daily, fastcache, smartloop, speaker_mode, voiceprofiles, voicescript, session, commands, discover, library, mathsolve, modelhub, home, knowledge, live, local_devices, missions, voiceset, llm, speech, store, stt, teach, tools, translation, web
from .settings import PROJECT_ROOT, WEB, config, save_config, validate_update

WARM: dict[str, Any] = {"argos": False, "whisper": False, "llm": False, "started": False, "seconds": None}
MAX_JSON = 12_000_000

# Phrases that mean "use the camera" in English, French, Arabic and Darija.
VISION_INTENT = re.compile(
    r"(what (do|can) you see|what am i (looking|seeing)|look at (this|that)|what('?s| is) (this|that|in front)|"
    r"read (this|that|it)|describe|translate (this|that) (sign|menu|text)|how many|what colou?r|where am i|"
    r"can you see|look|décris|tu peux voir|combien|quelle couleur|où suis|"
    r"qu'?est[- ]ce que (tu vois|c'?est)|tu vois quoi|regarde|lis (ça|ceci|cela|le)|c'?est quoi (ça|ce)|"
    r"chnou hada|chno hada|chof|شنو هذا|شنو هادا|ماذا ترى|اقرأ|شوف)", re.I)


# Requests to *do* something go to the chat model, which has the tools, even while the camera is on.
ACTION_INTENT = re.compile(
    r"(remind|reminder|timer|alarm|note|calendar|meeting|appointment|schedule|open |launch|volume|louder|quieter|"
    r"battery|remember|what did i ask you to remember|find (my|the) file|search|take a (photo|picture)|"
    r"translat|rappel|minuteur|note|agenda|rendez|ouvre|lance|volume|batterie|souviens|retiens|cherche|"
    r"prends une photo|traduis|fakkarni|sawer|تذكير|ذكرني|افتح|صوت|بطارية|صور|ترجم)", re.I)


# ------------------------------------------------------------------ warm-up
CORRECTION = re.compile(r"\b(that'?s (wrong|not (right|true|correct))|you'?re wrong|wrong answer|incorrect|not true|"
                        r"c'est faux|c'est pas (vrai|juste)|tu te trompes|faux|machi s7i7|ghalet|ghalta|خطأ|غلط)\b", re.I)


def warm_up(background: bool = True) -> None:
    def run() -> None:
        started = time.perf_counter()
        WARM["started"] = True
        c = config()
        translation.options()
        # The translator loads when it is first used: on 8 GB it would take memory the assistant needs.
        WARM["argos"] = bool(translation.codes())
        try:
            WARM["whisper"] = stt.warm()
        except Exception as exc:
            print(f"[warm] whisper: {exc}", flush=True)
        if cloud_brain_active():
            # The cloud answers while online: Ollama sleeps and leaves ~5 GB free for everything else.
            try:
                cloud.test()
                if llm.ollama_up():
                    llm.stop_ollama()
                WARM["llm"] = "cloud"
            except Exception as exc:
                print(f"[warm] cloud brain not answering ({exc}); using the local brain", flush=True)
                llm.start_ollama()
                WARM["llm"] = llm.preload(c["ollama_model"])
        else:
            if not llm.ollama_up():
                llm.start_ollama()
            WARM["llm"] = llm.preload(c["ollama_model"])
        if c.get("tts_engine") == "kokoro":
            from . import kokoro
            WARM["voice"] = kokoro.warm()
            myvoice.warm()                     # the user's own voice, when it is switched on
        WARM["seconds"] = round(time.perf_counter() - started, 1)
        print(f"[warm] ready in {WARM['seconds']} s · argos={WARM['argos']} whisper={WARM['whisper']} qwen={WARM['llm']}", flush=True)
    if background:
        threading.Thread(target=run, name="warm-up", daemon=True).start()
        threading.Thread(target=keep_warm, name="keep-warm", daemon=True).start()
        smartloop.start()
        offline_library.start()                # downloads Wikipedia & co. to the NEURO drive in the background
        from . import science_data
        science_data.start()                   # arXiv maths & physics, OEIS, CODATA constants
        from . import daydream
        daydream.start()                       # thinks by himself while nobody talks
        from . import selftest
        selftest.watch()                       # times the voice path with the user's own recorded voice
        if config().get("auto_reload", True):
            selftest.auto_reload()             # improved code loads by itself
    else:
        run()


def cloud_brain_active() -> bool:
    """True when the cloud brain answers and the local one may sleep."""
    return (config().get("engine_mode", "cloud_first") == "cloud_first" and cloud.ready() and cloud.working()
            and web.online())


def keep_warm(interval: float = 120) -> None:
    """If macOS or another app pushed Qwen out of memory, load it again before the user asks.
    With the cloud brain active, Ollama is put back to sleep 10 minutes after it was last needed."""
    while True:
        time.sleep(interval)
        try:
            if cloud_brain_active():
                if llm.ollama_up() and time.time() - llm._local["last_use"] > 600 and not modelhub.compare_status().get("running") \
                        and not modelhub.overview().get("pull", {}).get("running"):
                    print("[warm] online with the cloud brain: Ollama goes back to sleep", flush=True)
                    llm.stop_ollama()
                continue
            if smartloop._state["started"]:
                continue        # the smart loop keeps the model loaded (and repairs the rest)
            model = config()["ollama_model"]
            running = [m["name"] for m in llm.running()]
            if llm.models() is not None and not any(r == model or r.split(":")[0] == model.split(":")[0] for r in running):
                print(f"[warm] {model} was unloaded; loading it again", flush=True)
                llm.preload(model)
        except Exception as exc:
            print(f"[warm] keep-warm check failed: {exc}", flush=True)


def memory_free_percent() -> int | None:
    """macOS 'System-wide memory free percentage' (None elsewhere)."""
    try:
        out = subprocess.run(["memory_pressure", "-Q"], capture_output=True, text=True, timeout=3).stdout
        m = re.search(r"free percentage:\s*(\d+)%", out)
        return int(m.group(1)) if m else None
    except Exception:
        return None


def diagnostics() -> dict[str, Any]:
    """Explain what is slowing the AI down on this machine."""
    c = config()
    free_gb = round(shutil.disk_usage(Path.home()).free / 1e9, 2)
    mem_free = memory_free_percent()
    running = llm.running()
    tips: list[str] = []
    if free_gb < 5:
        tips.append(f"Only {free_gb} GB of disk is free. macOS needs several GB for swap; with less, every "
                    "model runs slowly. Free at least 10 GB (large Ollama models you do not use are the quickest win).")
    if mem_free is not None and mem_free < 20:
        tips.append(f"Memory is nearly full ({mem_free}% free). Close heavy apps (browsers with many tabs, Xcode) "
                    "while using the glasses.")
    for m in running:
        if m["gpu_percent"] < 100:
            tips.append(f"{m['name']} runs {100 - m['gpu_percent']}% on the CPU because GPU memory is short; "
                        "it would be several times faster fully on the GPU.")
    if len(running) > 1:
        tips.append("More than one model is loaded at once: " + ", ".join(m["name"] for m in running) + ".")
    if c["ollama_model"].startswith(("qwen3:4b", "qwen3.5", "neuro")):
        tips.append("For the quickest replies on 8 GB, use qwen2.5:3b, or qwen2.5:1.5b for roughly twice the speed.")
    return {"free_disk_gb": free_gb, "memory_free_percent": mem_free, "running": running,
            "ollama_version": llm.version(), "tips": tips}


def health() -> dict[str, Any]:
    c = config()
    s = stt.status()
    model_status = llm.status(c["ollama_model"])
    installed = llm.models() or []
    vision_ok = any(m["name"] in (c["vision_model"], c["vision_model"] + ":latest") for m in installed)
    free = shutil.disk_usage(Path.home()).free
    return {
        "app": "AI Glasses Local Companion", "version": "2.0",
        "offline_only": c["offline_only"],
        "online": web.online() if c.get("online_mode", True) else False,
        "cloud_active": cloud_brain_active(),
        "cloud_model": cloud.settings()["model"] if cloud.ready() else "",
        "whisper_cli_exists": s["cli_exists"], "whisper_model_exists": s["model_exists"],
        "whisper_cli_path": s["cli"], "whisper_model_path": s["model"], "whisper_resident": s["resident"],
        "argos_available": bool(translation.codes()), "installed_languages": sorted(translation.codes()),
        "free_disk_gb": round(free / 1e9, 2),
        "ollama_server_available": model_status["server_available"],
        "ollama_available": model_status["server_available"],
        "ollama_model_available": model_status["model_available"],
        "ollama_model": c["ollama_model"],
        "vision_model": c["vision_model"], "vision_model_available": vision_ok,
        "loaded_models": llm.loaded_models() if model_status["server_available"] else [],
        "mac_speech": speech.available(),
        "kokoro_installed": __import__("companion.kokoro", fromlist=["installed"]).installed(),
        "warm": WARM,
    }


# ------------------------------------------------------------------ handler

def public_config(c: dict[str, Any]) -> dict[str, Any]:
    """The browser never receives the API key, only whether one is saved."""
    out = {k: v for k, v in c.items() if k not in ("cloud_api_key", "cloud_keys", "ha_token", "elevenlabs_key")}
    key = cloud.key_for(c.get("cloud_provider", "groq"))
    out["cloud_key_set"] = bool(key)
    out["cloud_key_hint"] = ("…" + key[-4:]) if len(key) > 8 else ""
    out["ha_token_set"] = bool(c.get("ha_token"))
    return out


def _web_lang(question: str) -> str:
    lang = llm.reply_language(question) or ""
    if lang.startswith("Arabic"):
        return "ar"
    if lang.startswith(("French", "Moroccan")):
        return "fr"
    return "en"


def online_context(question: str, history: list | None = None) -> dict[str, Any] | None:
    """Facts for this question: live from the internet, or what was learned before. None if nothing helps."""
    c = config()
    kind = web.classify(question) or web.follow_up(question, history)
    if not kind and cloud.ready() and c.get("cloud_research", True):
        kind = web.research_query(question)   # the big brain answers from fresh sources, like Perplexity
    lang = _web_lang(question)
    # Encyclopedia facts don't change: if it was looked up before, reuse it instead of waiting for the internet.
    if kind and kind[0] == "wiki":
        stored = knowledge.recall(kind[1], 0.8)
        fresh = stored and stored.get("learned", "")[:10] >= time.strftime("%Y-%m-%d", time.localtime(time.time() - 30 * 86400))
        if fresh:
            return {"type": "online", "kind": "memory", "offline": not web.online(), "names": ["learned before"],
                    "sources": stored.get("sources", []), "ms": 0, "timeless": True,
                    "context": f"(Known facts about '{stored.get('query', '')}': {stored['text']})"}
    from . import daydream
    if (mind := daydream.context_for(question)):
        return {"type": "online", "kind": "thoughts", "offline": True, "names": ["his own thoughts"], "sources": [],
                "ms": 0, "context": mind}
    # The offline library on the NEURO drive (Wikipedia and more): instant, private, no internet needed.
    if c.get("library_enabled", True) and ((kind and kind[0] in ("wiki", "learn")) or (not kind and (offline_library.FACTUAL.search(question) or __import__("companion.science_data", fromlist=["x"]).MATHPHYS.search(question)))):
        try:
            found = offline_library.lookup(kind[1] if kind and kind[0] in ("wiki", "learn") else question)
        except Exception as exc:
            found = None
            print(f"[library] lookup failed: {exc}", flush=True)
        from . import science_data
        extra = science_data.search(question)
        if extra:
            if found:
                found["text"] += " || " + extra
                found["source"] += " + arXiv/OEIS/CODATA"
            else:
                found = {"source": "arXiv/OEIS/CODATA", "title": "research index", "text": extra, "ms": 0}
        if found:
            print(f"[library] {found['source']}: {found['title']} ({found['ms']} ms)", flush=True)
            return {"type": "online", "kind": "library", "offline": True, "names": [found["source"]],
                    "sources": [{"name": found["source"], "title": found["title"]}], "ms": found["ms"], "timeless": True,
                    "context": f"(Live information from the offline {found['source']}, article '{found['title']}': {found['text']})"}
    if kind and c.get("online_mode", True) and web.online():
        result = web.lookup(question, lang, c.get("home_city", ""), kind=kind)
        if result and not result.get("error"):
            found = result["kind"]
            if c.get("learn_online", True):
                knowledge.add("wiki" if found == "learn" else found, result.get("query", question),
                              result["text"], result.get("sources"))
            names = sorted({s.get("name", "") for s in result.get("sources", []) if s.get("name")})[:3]
            event = {"type": "online", "kind": found, "sources": result.get("sources", [])[:4], "names": names,
                     "timeless": found in ("wiki", "learn"),
                     "ms": result.get("ms", 0), "query": result.get("query", ""),
                     "context": f"(Live information found for '{result.get('query', question)}': {result['text']})"}
            if found == "learn":
                first = re.split(r"(?<=[.!?])\s+", result["text"].split(": ", 1)[-1])[0]
                event["learned_only"] = True
                event["say"] = (f"C'est appris. {first}" if lang == "fr" else f"Learned it. {first}")[:400]
            return event
    # Offline, or a question that did not need the internet: reuse what was learned before.
    probe = kind[1] if kind and kind[0] != "weather" else question
    stored = knowledge.recall(probe, 0.5 if kind else 0.75)
    if stored:
        day = stored.get("learned", "")[:10]
        return {"type": "online", "kind": "memory", "offline": True, "names": [f"learned {day}"],
                "sources": stored.get("sources", []), "ms": 0,
                "context": f"(Learned before, on {day}, about '{stored.get('query', '')}': {stored['text']})"}
    return None


def two_versions(events: Iterator[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    """Every answer in two versions: WRITTEN for the screen (deltas, done.answer) and SPOKEN for the voice
    (sentence events, done.voice) — same meaning, made for listening: no symbols, lists or long clauses."""
    spoken: list[str] = []
    profile = config().get("voice_profile", "neutral")
    item = 0
    for event in events:
        if event.get("type") == "sentence" and event.get("text"):
            written = event["text"]
            is_item = bool(re.match(r"^\s*(?:[-*•]|\d+[.)])\s+", written))
            voice = voicescript.speakable(written, profile=profile, item=item if is_item else None)
            if voice and not re.search(r"[.!?…:;,،؟]$", voice.strip()):
                voice = voice.strip() + ","          # an early clause: keep a breath before the next piece
            if voice and spoken and spoken[-1].rstrip().endswith(",") and written.lstrip()[:1].islower():
                voice = voice[:1].lower() + voice[1:]   # "rien, même la lumière, ne peut…" (not "Ne peut")
            item = item + 1 if is_item else item
            if voice and voice != written:
                event = {**event, "text": voice, "show": event.get("show") or written}
            spoken.append(event["text"])
        elif event.get("type") == "done" and event.get("answer"):
            joined = re.sub(r",\s*$", ".", " ".join(spoken).strip()) if spoken else ""
            event = {**event, "voice": joined or voicescript.speakable(event["answer"], profile=profile),
                     "voice_profile": profile}
            event["tagged"] = voicescript.tagged(event.get("display") or event["answer"], event["voice"])
        yield event


class Handler(SimpleHTTPRequestHandler):
    server_version = "AIGlasses/2.0"
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".webmanifest": "application/manifest+json",
                      ".js": "text/javascript", ".svg": "image/svg+xml"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB), **kwargs)

    def log_message(self, fmt, *args):
        if os.environ.get("AI_GLASSES_QUIET"):
            return
        line = fmt % args
        if "/api/health" not in line:
            print("[http]", line, flush=True)

    def end_headers(self):
        if not self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    # -------------------------------------------------------------- helpers
    def send_json(self, obj: Any, code: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the page closed or reloaded before the answer arrived

    def handle(self):
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def raw_body(self, limit: int) -> bytes:
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("Invalid Content-Length") from exc
        if n < 0 or n > limit:
            raise ValueError(f"Request must be under {limit // 1_000_000} MB")
        return self.rfile.read(n)

    def json_body(self, limit: int = 1_000_000) -> dict[str, Any]:
        payload = json.loads(self.raw_body(limit) or b"{}")
        if not isinstance(payload, dict):
            raise ValueError("Request body must be a JSON object")
        return payload

    def stream(self, events: Iterator[dict[str, Any]]) -> None:
        """Send newline-delimited JSON events as they happen."""
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            for event in events:
                self.wfile.write((json.dumps(event, ensure_ascii=False) + "\n").encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass  # the user interrupted; closing the generator stops the model
        finally:
            close = getattr(events, "close", None)
            if close:
                close()

    def query(self) -> dict[str, str]:
        return {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}

    # -------------------------------------------------------------- routing
    def do_GET(self):
        path = urlparse(self.path).path
        routes: dict[str, Callable[[], Any]] = {
            "/api/health": health,
            "/api/languages": translation.options,
            "/api/config": lambda: public_config(config()),
            "/api/cloud/presets": lambda: {"presets": cloud.PRESETS, "ready": cloud.ready()},
            "/api/cloud/keys": lambda: {"ok": True, "keys": cloud.keys_status(), "ready": cloud.ready()},
            "/api/teacher": lambda: {"ok": True, **teacher.status()},
            "/api/myvoice": lambda: {"ok": True, **myvoice.status()},
            "/api/voicebank": lambda: {"ok": True, **voicebank.status(), "learned_weight": kokoro.learned_weight()},
            "/api/mystyle": lambda: {"ok": True, **mystyle.get(), "enabled": bool(config().get("learn_my_style", True))},
            "/api/history": store.history,
            "/api/automations": store.automations,
            "/api/models": lambda: {"models": llm.models(force=True), "loaded": llm.loaded_models()},
            "/api/voices": speech.voices,
            "/api/diag": diagnostics,
            "/api/teach": teach.get,
            "/api/memory": lambda: {"facts": tools.load_json(tools.MEMORY_FILE, [])},
            "/api/online-test": web.self_test,
            "/api/glance": live.glance,
            "/api/home": home.status,
            "/api/devices": lambda: {"bluetooth": bluetooth.status(), "home": home.status(), "nearby": discover.new(),
                                     "accepted": local_devices.accepted_public()},
            "/api/discover": lambda: {"new": discover.new(), "announce": discover.fresh_announcements()},
            "/api/models/hub": modelhub.overview,
            "/api/library": library.stats,
            "/api/builds": lambda: {"projects": builder.projects(), "jobs": builder.jobs()},
            "/api/models/compare": modelhub.compare_status,
            "/api/missions": lambda: {"missions": missions.saved(), "pending": missions.pending()},
            "/api/daily": daily.overview,
            "/api/loop": smartloop.status,
            "/api/speaker": speaker_mode.status,
            "/api/listen/check": speaker_mode.listen_check,
            "/api/camera/status": lambda: {"ok": True, **camera.status()},
            "/api/daily/due": lambda: {"due": [{**r, "say": daily.announce(r)} for r in daily.due()],
                                       "next": (daily.upcoming(1) or [None])[0]},
            "/api/knowledge": lambda: {**knowledge.listing(), "online": web.online(),
                                       "online_mode": config().get("online_mode", True)},
        }
        if path in routes:
            return self.send_json(routes[path]())
        if path == "/api/camera/frame":
            return self.camera_frame()
        if path == "/api/media":
            return self.media_file()
        if path == "/":
            self.path = "/index.html"
        return super().do_GET()

    def do_POST(self):
        path = urlparse(self.path).path
        handlers = {
            "/api/converse": self.converse,
            "/api/transcribe": self.transcribe,
            "/api/live-translate": self.live_translate,
            "/api/transcribe-translate": self.live_translate,
            "/api/tts": self.tts,
            "/api/speak-audio": self.tts,
            "/api/bench": self.bench,
            "/api/photo": self.photo,
            "/api/video": self.video,
        }
        try:
            if path in handlers:
                return handlers[path]()
            data = self.json_body()
        except ValueError as exc:
            return self.send_json({"ok": False, "error": str(exc)}, 400)
        if path == "/api/config":
            new, error = validate_update(data, translation.codes())
            if error:
                return self.send_json({"ok": False, "error": error}, 400)
            # Keep a key saved the old way (one key only) under the service it belonged to before anything changes.
            before = config()
            keys = dict(new.get("cloud_keys") or {})
            old_key, old_provider = str(before.get("cloud_api_key") or "").strip(), before.get("cloud_provider", "groq")
            if old_key and old_provider not in keys and old_provider in cloud.PRESETS:
                keys[old_provider] = old_key
            new["cloud_keys"] = keys
            if isinstance(data.get("cloud_api_key"), str):      # the single key box = the chosen service's key
                if data["cloud_api_key"].strip():
                    keys[new.get("cloud_provider", "groq")] = data["cloud_api_key"].strip()
                else:
                    keys.pop(new.get("cloud_provider", "groq"), None)
                new["cloud_keys"] = keys
            elif "cloud_provider" in data:
                new["cloud_api_key"] = str((new.get("cloud_keys") or {}).get(new["cloud_provider"], ""))
            save_config(new)
            if data.get("ollama_model"):
                threading.Thread(target=llm.preload, args=(new["ollama_model"],), daemon=True).start()
            return self.send_json({"ok": True, "config": public_config(new)})
        if path == "/api/myvoice":
            op = data.get("op")
            if op == "record":
                return self.send_json(myvoice.record_reference(float(data.get("seconds") or 15)))
            if op == "use":
                c = config()
                on = bool(data.get("on"))
                if on and not myvoice.ready():
                    return self.send_json({"ok": False, "error": "Record your voice first (and finish the voice cloning setup)."}, 400)
                c["voice_engine"] = "my_voice" if on else "kokoro"
                save_config(c)
                if on:
                    threading.Thread(target=myvoice.warm, daemon=True).start()
                return self.send_json({"ok": True, **myvoice.status()})
            return self.send_json({"ok": True, **myvoice.status()})
        if path == "/api/voice/evolve":
            return self.send_json(voicebank.evolve_now(int(data.get("steps") or 1200)))
        if path == "/api/mystyle":
            return self.send_json(mystyle.update())
        if path == "/api/teacher":
            op = data.get("op")
            if op == "start":
                return self.send_json({"ok": True, **teacher.start(int(data.get("target") or 1500))})
            if op == "stop":
                return self.send_json({"ok": True, **teacher.stop()})
            if op == "train":
                return self.send_json(teacher.train_now(int(data.get("min_new") or 300)))
            if op == "exam":
                return self.send_json(teacher.exam(str(data.get("model") or "marvis-local"), int(data.get("n") or 24)))
            return self.send_json({"ok": True, **teacher.status()})
        if path == "/api/cloud/keys":
            try:
                cloud.set_key(str(data.get("provider", "")), str(data.get("key", "")))
            except ValueError as exc:
                return self.send_json({"ok": False, "error": str(exc)}, 400)
            return self.send_json({"ok": True, "keys": cloud.keys_status(), "config": public_config(config())})
        if path == "/api/cloud/test":
            name = data.get("provider") if data.get("provider") in cloud.PRESETS else None
            try:
                return self.send_json({"ok": True, **cloud.test(name)})
            except cloud.CloudError as exc:
                return self.send_json({"ok": False, "error": str(exc)}, 502)
        if path == "/api/cloud/test_all":
            return self.send_json({"ok": True, "results": cloud.test_all()})
        if path == "/api/cloud/models":
            name = data.get("provider") if data.get("provider") in cloud.PRESETS else None
            try:
                return self.send_json({"ok": True, "models": cloud.models(name)})
            except cloud.CloudError as exc:
                return self.send_json({"ok": False, "error": str(exc)}, 502)
        if path == "/api/bluetooth":
            op = data.get("op")
            if op == "power":
                ok, err = bluetooth.set_power(bool(data.get("on")))
            elif op == "connect":
                ok, err = bluetooth.connect(str(data.get("address", "")), bool(data.get("on", True)))
            elif op == "scan":
                return self.send_json({"ok": True, "found": bluetooth.scan(int(data.get("seconds", 8)) if str(data.get("seconds", "")).isdigit() else 8),
                                       "bluetooth": bluetooth.status()})
            elif op == "pair":
                ok, err = bluetooth.pair(str(data.get("address", "")))
            elif op == "use":
                # "Use for Marvis": this device becomes the microphone and speaker (app and hands-free mode).
                name = str(data.get("name", ""))[:160]
                c = config()
                c.update(audio_in_name=name, audio_out_name=name, sm_input=name, sm_output=name)
                save_config(c)
                if c.get("speaker_mode"):
                    speaker_mode.stop()
                    threading.Timer(1.5, speaker_mode.start).start()
                return self.send_json({"ok": True, "config": public_config(config()), "bluetooth": bluetooth.status()})
            else:
                return self.send_json({"ok": False, "error": "Unknown Bluetooth action."}, 400)
            return self.send_json({"ok": ok, "error": err, "bluetooth": bluetooth.status()}, 200 if ok else 502)
        if path == "/api/library":
            op = data.get("op")
            if op == "download":
                ok, msg = library.start_pack(str(data.get("pack", "")))
                return self.send_json({"ok": ok, "error": "" if ok else msg}, 200 if ok else 409)
            if op == "remove":
                return self.send_json({"ok": True, "removed": library.remove_pack(str(data.get("pack", "")))})
            if op == "import":
                return self.send_json({"ok": True, **library.import_inbox()})
            if op == "search":
                return self.send_json({"ok": True, "hits": library.search(str(data.get("q", "")), k=5, max_chars=3000)})
            if op == "open_inbox":
                library.INBOX.mkdir(parents=True, exist_ok=True)
                subprocess.Popen(["open", str(library.INBOX)])
                return self.send_json({"ok": True})
            return self.send_json({"ok": False, "error": "Unknown action."}, 400)
        if path == "/api/build":
            op, name = data.get("op"), str(data.get("name", ""))
            if op == "detail":
                d = builder.detail(name)
                return self.send_json({"ok": bool(d), **(d or {"error": "Not found."})}, 200 if d else 404)
            if op == "run":
                return self.send_json({"ok": True, "result": builder.rerun(name)})
            if op == "delete":
                return self.send_json({"ok": builder.delete(name)})
            if op == "open":
                return self.send_json({"ok": builder.reveal(name)})
            if op in ("new", "improve"):
                text = str(data.get("text", "")).strip()[:600]
                if not text:
                    return self.send_json({"ok": False, "error": "Say what to build."}, 400)
                cmd = ({"mode": "improve", "name": name, "request": text} if op == "improve"
                       else {"mode": "new", "name": builder._unique(builder.slug(text)), "request": text})
                return self.send_json({"ok": True, "name": cmd["name"], "message": builder.start(cmd)})   # the tap is the OK
            return self.send_json({"ok": False, "error": "Unknown action."}, 400)
        if path == "/api/models/pull":
            name = str(data.get("name", ""))
            if name not in modelhub.CATALOG:
                return self.send_json({"ok": False, "error": "Pick a model from the list."}, 400)
            ok, msg = modelhub.start_pull(name)
            return self.send_json({"ok": ok, "error": "" if ok else msg}, 200 if ok else 409)
        if path == "/api/models/delete":
            ok, msg = modelhub.delete(str(data.get("name", "")))
            return self.send_json({"ok": ok, "message": msg, "error": "" if ok else msg}, 200 if ok else 409)
        if path == "/api/models/compare":
            ok, msg = modelhub.start_compare([str(n) for n in (data.get("names") or [])])
            return self.send_json({"ok": ok, "error": "" if ok else msg}, 200 if ok else 409)
        if path == "/api/discover":
            op, key = data.get("op"), str(data.get("key", ""))
            if op == "scan":
                return self.send_json({"ok": True, "new": discover.scan(bluetooth_too=bool(data.get("bluetooth", True)))})
            if op == "accept":
                ok, msg = discover.accept(key)
                home._cache["at"] = 0
                return self.send_json({"ok": ok, "message": msg, "error": "" if ok else msg}, 200 if ok else 409)
            if op == "ignore":
                discover.ignore(key)
                return self.send_json({"ok": True})
            if op == "forget":
                ok = local_devices.forget(key)
                home._cache["at"] = 0
                return self.send_json({"ok": ok})
            return self.send_json({"ok": False, "error": "Unknown action."}, 400)
        if path == "/api/ask":
            # One question -> {"text": written, "voice": spoken, "tagged": "[TEXT]…[VOICE]…"} (Siri, scripts, other devices).
            q = str(data.get("text", "")).strip()[:2000]
            if not q:
                return self.send_json({"ok": False, "error": "Ask something."}, 400)
            body = json.dumps({"text": q, "history": data.get("history") if isinstance(data.get("history"), list) else []}).encode()
            port = self.server.server_address[1]
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/converse", data=body, headers={"Content-Type": "application/json"})
            done: dict[str, Any] = {}
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    for raw in r:
                        try:
                            ev = json.loads(raw)
                        except ValueError:
                            continue
                        if ev.get("type") in ("done", "error"):
                            done = ev
            except Exception as exc:
                return self.send_json({"ok": False, "error": str(exc)}, 502)
            if done.get("type") != "done":
                return self.send_json({"ok": False, "error": done.get("error") or "No answer."}, 502)
            text = done.get("display") or done.get("answer", "")
            voice, profile = done.get("voice", ""), done.get("voice_profile", "neutral")
            asked = voiceprofiles.find(str(data.get("voice_profile", ""))) or (
                str(data.get("voice_profile")) if str(data.get("voice_profile", "")) in voiceprofiles.PROFILES else None)
            if asked and asked != profile:
                profile, voice = asked, voicescript.speakable(text, profile=asked)
            return self.send_json({"ok": True, "text": text, "voice": voice, "voice_profile": profile,
                                   "tagged": voicescript.tagged(text, voice), "model": done.get("model")})
        if path == "/api/camera/start":
            try:
                index = int(data.get("index", 0))
            except (TypeError, ValueError):
                index = 0
            return self.send_json(camera.start(index))
        if path == "/api/camera/stop":
            return self.send_json(camera.stop())
        if path == "/api/camera/photo":
            return self.send_json(camera.take_photo())
        if path == "/api/camera/record":
            try:
                seconds = float(data.get("seconds", 60))
            except (TypeError, ValueError):
                seconds = 60.0
            return self.send_json(camera.start_recording(seconds))
        if path == "/api/camera/record/stop":
            return self.send_json(camera.stop_recording())
        if path == "/api/listen":
            return self.stream(speaker_mode.listen_events(float(data.get("wait_s") or 12), str(data.get("page") or "")[:40], bool(data.get("claim"))))
        if path == "/api/library/offline":
            return self.send_json({"ok": True, **offline_library.status()})
        if path == "/api/listen/quiet":
            speaker_mode.quiet_now()
            return self.send_json({"ok": True})
        if path == "/api/listen/stop":
            speaker_mode.listen_stop()
            return self.send_json({"ok": True})
        if path == "/api/speaker":
            op = data.get("op")
            c = config()
            if op in ("on", "off"):
                c["speaker_mode"] = op == "on"
                for k in ("sm_input", "sm_output"):
                    if isinstance(data.get(k), str):
                        c[k] = data[k][:160]
                save_config(c)
                if op == "on":
                    speaker_mode.stop()
                    time.sleep(0.3)
                    ok, msg = speaker_mode.start()
                else:
                    speaker_mode.stop()
                    ok, msg = True, "Hands-free mode off."
                return self.send_json({"ok": ok, "message": msg, **speaker_mode.status()})
            return self.send_json({"ok": False, "error": "Unknown action."}, 400)
        if path == "/api/loop":
            smartloop.tick()
            return self.send_json({"ok": True, **smartloop.status()})
        if path == "/api/daily":
            op = data.get("op")
            if op == "delete_reminder":
                return self.send_json({"ok": daily.delete_reminder(int(data.get("id", 0)))})
            if op in ("add_item", "remove_item"):
                name = "shopping" if data.get("list") == "shopping" else "todo"
                item = str(data.get("item", "")).strip()[:120]
                if not item:
                    return self.send_json({"ok": False, "error": "Write something first."}, 400)
                kind = "list_add" if op == "add_item" else "list_remove"
                ok, said, _ = daily.execute({"kind": kind, "list": name, "items": [item]}, "")
                return self.send_json({"ok": ok, "say": said, **daily.overview()})
            if op == "add":   # free text: "call mom in 20 minutes", "milk to shopping"…
                cmd = daily.match(str(data.get("text", "")))
                if not cmd:
                    return self.send_json({"ok": False, "error": "Try: remind me in 20 minutes to call mom."}, 400)
                ok, said, _ = daily.execute(cmd, str(data.get("text", "")))
                return self.send_json({"ok": ok, "say": said, **daily.overview()})
            if op == "forget_answers":
                return self.send_json({"ok": True, "forgotten": fastcache.forget()})
            return self.send_json({"ok": False, "error": "Unknown action."}, 400)
        if path == "/api/missions":
            op = data.get("op")
            if op == "save":
                steps = [str(x)[:120] for x in (data.get("steps") or []) if str(x).strip()]
                if not str(data.get("name", "")).strip() or not steps:
                    return self.send_json({"ok": False, "error": "A name and at least one step are needed."}, 400)
                return self.send_json({"ok": True, "mission": missions.save(str(data["name"]), steps)})
            if op == "delete":
                return self.send_json({"ok": missions.delete(str(data.get("name", "")))})
            return self.send_json({"ok": False, "error": "Unknown action."}, 400)
        if path == "/api/home/toggle":
            ok, err = home.toggle(str(data.get("id", "")), bool(data.get("on")))
            return self.send_json({"ok": ok, "error": err}, 200 if ok else 502)
        if path == "/api/home/run":
            ok, err = home.run_shortcut(str(data.get("name", "")))
            return self.send_json({"ok": ok, "error": err}, 200 if ok else 502)
        if path == "/api/home/refresh":
            return self.send_json({"ok": True, **home.status()})
        if path == "/api/learn":
            topic = str(data.get("topic", "")).strip()[:120]
            if not topic:
                return self.send_json({"ok": False, "error": "Type a topic first."}, 400)
            if not web.online():
                return self.send_json({"ok": False, "error": "No internet right now."}, 503)
            result = web.lookup("learn about " + topic, _web_lang(topic))
            if not result or result.get("error"):
                return self.send_json({"ok": False, "error": (result or {}).get("error", "Nothing found.")}, 404)
            entry = knowledge.add("wiki", topic, result["text"], result.get("sources"))
            return self.send_json({"ok": True, "entry": entry})
        if path == "/api/knowledge/delete":
            return self.send_json({"ok": knowledge.delete(str(data.get("id", "")))})
        if path == "/api/teach":
            try:
                op = data.get("op")
                if op == "style":
                    result = teach.set_style(data.get("style", ""))
                elif op == "example":
                    result = teach.add_example(data.get("said"), data.get("answer"), data.get("source", "teach"))
                elif op == "fix":
                    result = teach.add_fix(data.get("heard"), data.get("meant"))
                elif op == "delete":
                    result = teach.delete(str(data.get("kind")), data.get("id"))
                else:
                    raise ValueError("Unknown teach operation.")
            except ValueError as exc:
                return self.send_json({"ok": False, "error": str(exc)}, 400)
            if op != "fix":
                threading.Thread(target=llm.preload, args=(config()["ollama_model"],), daemon=True).start()
            return self.send_json({"ok": True, "teach": result})
        if path == "/api/history/clear":
            store.clear()
            return self.send_json({"ok": True})
        if path == "/api/translate":
            return self.translate_text(data)
        if path == "/api/assistant":  # non-streaming, kept for older clients
            return self.assistant_plain(data)
        if path == "/api/warmup":
            warm_up()
            return self.send_json({"ok": True})
        if path == "/api/preload":
            model = str(data.get("model") or config()["ollama_model"])
            threading.Thread(target=llm.preload, args=(model,), daemon=True).start()
            return self.send_json({"ok": True})
        if path == "/api/automation":
            name, action = str(data.get("name", "")).strip(), str(data.get("action", "")).strip()
            if not name or not action:
                return self.send_json({"ok": False, "error": "Name and action are required."}, 400)
            return self.send_json({"ok": True, "automation": store.add_automation(name, str(data.get("trigger", "manual")), action)})
        if path == "/api/automation/delete":
            store.delete_automation(data.get("id"))
            return self.send_json({"ok": True})
        return self.send_json({"ok": False, "error": "Unknown endpoint"}, 404)

    # -------------------------------------------------------------- Mac camera
    def camera_frame(self):
        """Newest camera JPEG; ?after=N waits briefly for a newer one. Detections ride along in a header."""
        try:
            after = int(self.query().get("after", "-1"))
        except ValueError:
            after = -1
        seq, jpg = camera.frame(after)
        if not jpg:
            return self.send_json({"ok": False, **camera.status()}, 503)
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(jpg)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Seq", str(seq))
        self.send_header("X-Detections", json.dumps(camera.detections(), ensure_ascii=True))
        self.end_headers()
        try:
            self.wfile.write(jpg)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def media_file(self):
        """A photo or video from media/ (for the chat), with byte ranges so videos can play and seek."""
        root = tools.PHOTOS.parent.resolve()
        rel = self.query().get("path", "")
        target = (root / rel).resolve()
        types = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".mp4": "video/mp4",
                 ".mov": "video/quicktime", ".webm": "video/webm", ".avi": "video/x-msvideo"}
        if root not in target.parents or not target.is_file() or target.suffix.lower() not in types:
            return self.send_json({"ok": False, "error": "Not found."}, 404)
        size = target.stat().st_size
        start, end = 0, size - 1
        rng = self.headers.get("Range", "")
        m = re.match(r"bytes=(\d*)-(\d*)$", rng.strip())
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
        self.send_response(206 if m and (m.group(1) or m.group(2)) else 200)
        self.send_header("Content-Type", types[target.suffix.lower()])
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if m and (m.group(1) or m.group(2)):
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        try:
            with open(target, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    # -------------------------------------------------------------- AI chat
    def converse(self):
        """One endpoint for text or voice, with an optional camera frame. Streams NDJSON."""
        from . import selftest as _st
        _st.BUSY["at"] = time.time()
        try:
            data = self.json_body(MAX_JSON)
        except ValueError as exc:
            return self.send_json({"ok": False, "error": str(exc)}, 400)
        history = data.get("history") if isinstance(data.get("history"), list) else []
        image = data.get("image") if isinstance(data.get("image"), str) else None
        if image and image.startswith("data:"):
            image = image.split(",", 1)[-1]
        audio_b64 = data.get("audio") if isinstance(data.get("audio"), str) else None
        text = str(data.get("text", "")).strip()[:5000]
        camera_session = bool(data.get("camera_session")) and bool(image)
        try:
            since_reply = int(data.get("since_reply_ms", 99999))
        except (TypeError, ValueError):
            since_reply = 99999
        force_look = bool(data.get("look")) or (camera_session and config().get("always_look", False))

        def events() -> Iterator[dict[str, Any]]:
            started = time.perf_counter()
            timing: dict[str, int] = {}
            question = text or {"accept": "yes", "cancel": "cancel"}.get(str(data.get("mission")), "")
            if audio_b64:
                try:
                    context = " ".join(str(h.get("content", "")) for h in history[-2:] if isinstance(h, dict))
                    hint = f"{config().get('assistant_name', 'Nour')}, {teach.vocabulary()}. {context}".strip()
                    raw_audio = base64.b64decode(audio_b64)
                    question, lang, timing["stt_ms"] = stt.timed_transcribe(raw_audio, str(config().get("stt_language") or "auto"), hint)   # "en": no language guessing, faster and fewer misses
                except stt.STTError as exc:
                    yield {"type": "error", "error": str(exc)}
                    return
                except ValueError:
                    yield {"type": "error", "error": "The recording could not be decoded."}
                    return
                seconds = max(0.0, (len(raw_audio) - 44) / 32000)
                last_ai = next((str(h.get("content", "")) for h in reversed(history) if isinstance(h, dict) and h.get("role") == "assistant"), "")
                expecting = last_ai.rstrip().endswith("?")
                last_word = (last_ai.rstrip(" ?!.").split() or [""])[-1]
                print(f"[heard] {question!r} ({seconds:.1f} s, stt {timing.get('stt_ms')} ms)", flush=True)
                if not question:
                    try:
                        (PROJECT_ROOT / "logs" / "last_unheard.wav").write_bytes(raw_audio)   # to check what the mic really got
                    except Exception:
                        pass
                if not question or stt.phantom(question, seconds, since_reply, expecting, last_word):
                    # Silence, the echo of the reply, or a classic Whisper ghost ("Thank you.") — ignore it quietly.
                    if question:
                        print(f"[stt] ignored phantom: {question!r} ({seconds:.1f} s, {since_reply} ms after reply)", flush=True)
                    yield {"type": "error", "error": "", "soft": True, "ignored": True}
                    return
                yield {"type": "transcript", "text": question, "language": lang, "stt_ms": timing["stt_ms"]}
                voicebank.keep_async(raw_audio, question, lang, seconds, since_reply)   # the user's voice, kept on this Mac
            if not question:
                yield {"type": "error", "error": "Say or type something first."}
                return
            # Missions and new devices: nothing happens until you say yes.
            if config().get("allow_actions", True):
                handled = yield from self.missions_and_devices(question, data, timing, started)
                if handled:
                    return
            session.capture(question)        # "I say a number, you double it" keeps working on the next turns
            # Daily life (reminders, alarms, lists, notes, currency, units, prayer times): instant, no model.
            if config().get("allow_actions", True) and not session.active():
                try:
                    dcmd = daily.match(question)
                except Exception as exc:
                    print(f"[daily] {exc}", flush=True)
                    dcmd = None
                if dcmd and dcmd["kind"] == "ask_when" and dcmd.get("what") not in ("reminder", "alarm"):
                    # "Remind me to buy bread" (no time): straight into the Mac's Reminders list, synced to the iPhone.
                    yield from self.instant({"name": "add_reminder", "args": {"text": dcmd["what"]}, "say": None, "device": False},
                                            question, timing, started)
                    return
                if dcmd:
                    ok, said, label = daily.execute(dcmd, question)
                    yield from self.say_now(question, said, timing, started,
                                            {"name": "daily", "label": label, "ok": ok, "result": ""},
                                            extra={"daily": dcmd["kind"]})
                    return
            # Math is computed exactly (computer algebra), never guessed by the language model.
            handled = yield from self.math(question, image if data.get("look") or force_look else image, timing, started, history)
            if handled:
                return
            # Instant commands run immediately — no waiting for the model.
            last_ai = next((h.get("content", "") for h in reversed(history) if isinstance(h, dict) and h.get("role") == "assistant"), "")
            command = commands.match(question, last_ai) if config().get("allow_actions", True) else None
            if command:
                yield from self.instant(command, question, timing, started)
                return
            # Settings by voice ("speak faster", "big brain on") and Bluetooth ("connect my AirPods").
            if config().get("allow_actions", True):
                prof_key = voiceprofiles.match(question) or (
                    "gender" if re.search(r"\b(male|female|man|woman|homme|femme|masculine|f[ée]minine)\b.{0,10}\bvoi(ce|x)\b|"
                                          r"\bvoi(ce|x)\b.{0,10}\b(male|female|d'homme|de femme)\b", question, re.I) else None)
                if prof_key:
                    fr = live.lang_of(question) == "fr"
                    said = ("J'ai une seule voix maintenant, la plus naturelle. Je peux parler plus vite ou plus lentement si tu veux."
                            if fr else "I have one voice now, my most natural one. I can speak faster or slower if you like.")
                    yield from self.say_now(question, said, timing, started,
                                            {"name": "settings", "label": "Voice", "ok": True, "result": prof_key,
                                             "config": public_config(config())})
                    return
                vcmd = voiceset.match(question)
                if vcmd:
                    ok, said, changed = voiceset.execute(vcmd, question)
                    yield from self.say_now(question, said, timing, started,
                                            {"name": "settings", "label": "Settings", "ok": ok, "result": "",
                                             "config": public_config(config()) if ok else None})
                    return
                bcmd = bluetooth.match(question)
                if bcmd:
                    ok, said, name = bluetooth.execute(bcmd, question)
                    yield from self.say_now(question, said, timing, started,
                                            {"name": "bluetooth", "label": "Bluetooth", "ok": ok, "result": name})
                    return
            # Smart home and live essentials (time, date, weather, news, briefing): answered at once.
            if config().get("allow_actions", True):
                try:
                    home_cmd = home.match(question)
                except Exception as exc:
                    print(f"[home] {exc}", flush=True)
                    home_cmd = None
                if home_cmd:
                    ok, said, names = home.execute(home_cmd, question)
                    yield from self.say_now(question, said, timing, started,
                                            {"name": "home", "label": "Home", "ok": ok, "result": ", ".join(names)})
                    return
            if not image and not session.active() and (quick := llm.quick_reply(question)):
                yield from self.say_now(question, quick, timing, started, None)
                return
            kind = live.wants(question)
            if kind:
                said = live.answer(kind, question)
                label = {"time": "Time", "date": "Date", "weather": "Weather", "news": "News", "briefing": "Briefing"}[kind]
                yield from self.say_now(question, said, timing, started, {"name": "live", "label": label, "ok": True, "result": ""})
                return
            # "That's wrong": never replay the previous answer again.
            if CORRECTION.search(question):
                prev = next((h.get("content", "") for h in reversed(history)
                             if isinstance(h, dict) and h.get("role") == "user" and h.get("content") != question), "")
                if prev and fastcache.forget(prev):
                    print(f"[loop] forgot the cached answer to {prev!r} after a correction", flush=True)
            # Asked before? Timeless answers come back instantly (no model, no internet).
            if not image and not session.active() and (cached := fastcache.get(question)):
                yield from self.say_now(question, llm.strip_lead(cached), timing, started, None)
                return
            wants_action = bool(ACTION_INTENT.search(question)) and not data.get("look")
            if config().get("auto_memory", True):
                try:
                    if fact := tools.auto_remember(question):
                        yield {"type": "remembered", "fact": fact}
                except Exception:
                    pass
            use_image = image if (image and not wants_action and (force_look or VISION_INTENT.search(question))) else None
            if use_image:
                yield {"type": "vision", "model": config()["vision_model"]}
            context = ""
            timeless = True      # may the answer be replayed later? (not when it used live news, weather, prices…)
            if not use_image and not wants_action:
                found = online_context(question, history)
                if found:
                    context = found.pop("context")
                    timeless = bool(found.pop("timeless", False))
                    timing["web_ms"] = found.get("ms", 0)
                    yield found
                    if found.get("learned_only"):
                        said = found["say"]
                        yield {"type": "delta", "text": said}
                        yield {"type": "sentence", "text": said}
                        timing["total_ms"] = int((time.perf_counter() - started) * 1000)
                        item = store.record("assistant", question, said, model="online", timing=timing)
                        yield {"type": "done", "answer": said, "model": "online", "timing": timing, "item": item}
                        return
                # Your knowledge library (Python docs, AI/ML, robotics…): the right pages go into the prompt.
                try:
                    small = llm.profile(config()["ollama_model"]).get("num_ctx", 4096) <= 2048 and not cloud_brain_active()
                    lib, titles = library.context_for(question, budget=800 if small else 1500)
                except Exception as exc:
                    print(f"[library] {exc}", flush=True)
                    lib, titles = "", []
                if lib:
                    context = (context + " " + lib).strip()
                    yield {"type": "library", "titles": titles[:3]}
            try:
                seen = camera.summary() if (camera.running() and not wants_action) else ""
                for event in llm.answer_stream(question, history, [use_image] if use_image else None,
                                               camera_session=camera_session, context=context, seen=seen):
                    if event["type"] == "done":
                        timing.update(event["timing"])
                        timing["total_ms"] = int((time.perf_counter() - started) * 1000)
                        if event.get("handoff"):
                            yield {**event, "timing": timing}
                            continue
                        if not use_image and timeless and not event.get("actions") and not session.active():
                            fastcache.put(question, event["answer"], event["model"])
                        big_brain = {cloud.settings().get("model", "")} | {pr.get("model") for pr in cloud.PRESETS.values()}
                        if (not use_image and not event.get("actions") and not session.active()
                                and event["model"] in big_brain and event["model"] != config().get("ollama_model")):
                            knowledge.learn_from_brain(question, event["answer"], event["model"])   # teacher → offline
                        item = store.record("vision" if use_image else "assistant", question, event["answer"],
                                            model=event["model"], timing=timing, actions=event.get("actions") or [])
                        yield {"type": "done", "answer": event["answer"], "model": event["model"],
                               "timing": timing, "item": item, "actions": event.get("actions") or []}
                    else:
                        yield event
            except llm.LLMError as exc:
                yield {"type": "error", "error": str(exc), "transcript": question}
        self.stream(two_versions(events()))

    def missions_and_devices(self, question: str, data: dict[str, Any], timing: dict[str, int], started: float):
        """Plans waiting for approval, device offers, saving and starting missions, scanning for devices."""
        fr = live.lang_of(question) == "fr"
        choice = data.get("mission")
        build = builder.pending()
        if build and (choice == "accept" or (not choice and builder.YES.match(question))):
            said = builder.start(build, fr)
            yield from self.say_now(question, said, timing, started, {"name": "build", "label": "Build", "ok": True,
                                                                      "result": build["name"]}, extra={"build_started": build["name"]})
            return True
        if build and (choice == "cancel" or (not choice and builder.NO.match(question))):
            builder.cancel()
            yield from self.say_now(question, "Annulé." if fr else "Cancelled.", timing, started,
                                    {"name": "build", "label": "Build", "ok": True, "result": "cancelled"})
            return True
        if build and not choice:
            builder.cancel()
        plan = missions.pending()
        if plan and (choice == "accept" or (not choice and missions.YES.match(question) and len(question) < 40)):
            for event in missions.run(plan, fr):
                if event["type"] == "mission_done":
                    yield from self.say_now(question, event["say"], timing, started,
                                            {"name": "mission", "label": "Mission", "ok": event["done"] == event["total"],
                                             "result": f"{event['done']}/{event['total']}"}, extra={"mission_done": event})
                else:
                    yield event
            return True
        if plan and (choice == "cancel" or (not choice and missions.NO.match(question) and len(question) < 40)):
            missions.cancel()
            yield from self.say_now(question, "Annulé." if fr else "Cancelled.", timing, started,
                                    {"name": "mission", "label": "Mission", "ok": True, "result": "cancelled"})
            return True
        if plan and not choice:
            missions.cancel()      # you moved on to something else: the plan is dropped, nothing runs
        offer = discover.offer()
        if offer and (missions.YES.match(question) or re.search(r"\bconnect\w*\b", question, re.I)) and len(question) < 60:
            results = [discover.accept(key) for key in offer]
            discover.clear_offer()
            said = " ".join(msg for _, msg in results)
            yield from self.say_now(question, said, timing, started,
                                    {"name": "devices", "label": "Devices", "ok": all(ok for ok, _ in results), "result": ""})
            return True
        if offer:
            discover.clear_offer()
        if (m := missions.SAVE.search(question)) and missions.pending() is None:
            entry = missions.save_last(m.group("name"))
            if entry:
                said = (f"Mission « {entry['name']} » enregistrée. Dis « {entry['name']} » pour la relancer." if fr
                        else f"Saved as \"{entry['name']}\". Just say \"{entry['name']}\" to start it again.")
                yield from self.say_now(question, said, timing, started, {"name": "mission", "label": "Mission saved", "ok": True,
                                                                          "result": entry["name"]})
                return True
        if discover.match(question):
            said, offered = discover.say_scan(question)
            if offered:
                discover.set_offer([c["key"] for c in offered])
            yield from self.say_now(question, said, timing, started, {"name": "devices", "label": "Scan", "ok": True,
                                                                      "result": f"{len(offered)} new"},
                                    extra={"offers": offered})
            return True
        if choice in ("accept", "cancel"):
            yield from self.say_now(question, "Ce plan a expiré." if fr else "That plan expired. Ask me again.", timing, started,
                                    {"name": "mission", "label": "Mission", "ok": False, "result": ""})
            return True
        if bcmd := builder.match(question, None):
            said = builder.propose(bcmd, fr)
            yield {"type": "mission", "id": f"b-{bcmd['name']}", "title": ("Build " if bcmd["mode"] == "new" else "Improve ") + bcmd["name"],
                   "steps": [{"text": "Write the code" if not fr else "Écrire le code"},
                             {"text": "Run it" if not fr else "Le lancer"},
                             {"text": "Fix errors (up to 3 times)" if not fr else "Corriger les erreurs (3 fois max)"}],
                   "build": True}
            yield from self.say_now(question, said, timing, started, {"name": "build", "label": "Build plan", "ok": True,
                                                                      "result": bcmd["name"]})
            return True
        plan = missions.plan(question)
        if plan:
            yield {"type": "mission", **{k: v for k, v in plan.items() if k != "at"}}
            yield from self.say_now(question, missions.say_plan(plan, fr), timing, started,
                                    {"name": "mission", "label": "Mission plan", "ok": not plan.get("empty"),
                                     "result": f"{len(plan['steps'])} steps"})
            return True
        return False

    WORD_PROBLEM = re.compile(r"\b(how (many|much|old|long|far|fast)|what time will|combien|quel [âa]ge|en combien de temps|chhal|ch7al|"
                              r"9addach|average|moyenne|total|left over|remaining|reste)\b", re.I)
    PHOTO_MATH = re.compile(r"\b(solve|r[ée]sou\w*|calcul\w*|equation|[ée]quation|exercise|exercice|math|problem|probl[èe]me|7el)\b", re.I)

    def math(self, question: str, image: str | None, timing: dict[str, int], started: float, history: list):
        if not mathsolve.AVAILABLE:
            return False
        steps = mathsolve.wants_steps(question)
        read = ""
        if image and self.PHOTO_MATH.search(question):
            yield {"type": "vision", "model": "math reader"}
            try:
                read = mathsolve.read_image(image)
            except Exception as exc:
                print(f"[math] reading the photo failed: {exc}", flush=True)
                return False
            res = mathsolve.solve(read) if read else {"ok": False}
        elif mathsolve.wants_math(question):
            res = mathsolve.solve(question)
        elif len(re.findall(r"\d+(?:[.,]\d+)?", question)) >= 2 and self.WORD_PROBLEM.search(question):
            res = mathsolve.from_words(question) or {"ok": False}
        else:
            return False
        if not res.get("ok"):
            if read:
                fr = live.lang_of(question) == "fr"
                yield from self.say_now(question, (f"J'ai lu « {read} », mais je n'arrive pas à le résoudre." if fr else
                                                   f"I read \"{read}\", but I can't solve it."), timing, started,
                                        {"name": "math", "label": "Math", "ok": False, "result": read[:60]})
                return True
            return False      # not really math after all: the language model answers
        fr = res.get("fr")
        said = mathsolve.answer_text(res, steps)
        if read:
            said = (f"J'ai lu {read}. " if fr else f"I read {read}. ") + said
        display = res["answer"] if not res.get("steps") or not steps else " · ".join(res["steps"] + [res["answer"]])
        if steps and not res.get("steps"):
            # No ready-made steps (integrals, limits…): the language model explains, but from the verified answer.
            context = (f"(Verified by a computer algebra system — problem: {res['problem']}; exact answer: {res['answer']}. "
                       "Explain how to get there, step by step, and end with exactly this answer. Never change it.)")
            yield {"type": "action", "name": "math", "label": "Math", "ok": True, "result": res["answer"][:60], "args": {}}
            for event in llm.answer_stream(question, history, context=context):
                if event["type"] == "done":
                    timing.update(event["timing"])
                    timing["total_ms"] = int((time.perf_counter() - started) * 1000)
                    item = store.record("assistant", question, event["answer"], model=event["model"], timing=timing)
                    yield {**event, "timing": timing, "item": item}
                else:
                    yield event
            return True
        yield from self.say_now(question, said, timing, started,
                                {"name": "math", "label": "Math", "ok": True, "result": res["answer"][:60]},
                                display=display)
        return True

    def say_now(self, question: str, said: str, timing: dict[str, int], started: float, action: dict[str, Any] | None,
                extra: dict[str, Any] | None = None, display: str | None = None):
        """Answer straight away, without the model (home control, time, weather, news…)."""
        if action is None:
            action = {"name": "chat", "ok": True}
        else:
            yield {"type": "action", "args": {}, "device": False, "instant": True, **action, **(extra or {})}
        yield {"type": "delta", "text": display or said}
        yield {"type": "sentence", "text": said, **({"show": display} if display else {})}
        timing["first_token_ms"] = timing["llm_ms"] = 0
        timing["total_ms"] = int((time.perf_counter() - started) * 1000)
        item = store.record("assistant", question, said, model="instant", timing=timing,
                            actions=[{"name": action["name"], "args": {}, "ok": action["ok"]}])
        yield {"type": "done", "answer": said, "model": "instant", "timing": timing, "item": item, "display": display,
               "actions": [{"name": action["name"], "args": {}, "ok": action["ok"]}]}

    def instant(self, command: dict[str, Any], question: str, timing: dict[str, int], started: float):
        name, args = command["name"], command["args"]
        label = tools.LABELS.get(name, name)
        if command["device"]:
            yield {"type": "action", "name": name, "args": args, "device": True, "ok": True, "label": label, "instant": True}
            said, ok = command["say"], True
        else:
            ok, result, said = tools.run(name, args)
            yield {"type": "action", "name": name, "args": args, "ok": ok, "result": result[:600], "label": label, "instant": True}
            said = said or result
        yield {"type": "delta", "text": said}
        yield {"type": "sentence", "text": said}
        timing["first_token_ms"] = timing["llm_ms"] = 0
        timing["total_ms"] = int((time.perf_counter() - started) * 1000)
        item = store.record("assistant", question, said, model="instant command", timing=timing,
                            actions=[{"name": name, "args": args, "ok": ok}])
        yield {"type": "done", "answer": said, "model": "instant", "timing": timing, "item": item,
               "actions": [{"name": name, "args": args, "ok": ok}]}

    def assistant_plain(self, data: dict[str, Any]):
        question = str(data.get("text", "")).strip()
        if not question or len(question) > 5000:
            return self.send_json({"ok": False, "error": "Enter a question (maximum 5000 characters)."}, 400)
        try:
            final = None
            for event in llm.answer_stream(question, data.get("history")):
                if event["type"] == "done":
                    final = event
            item = store.record("assistant", question, final["answer"], model=final["model"])
            return self.send_json({"ok": True, "answer": final["answer"], "engine": f"Ollama · {final['model']}",
                                   "item": item, "timing": final["timing"]})
        except llm.LLMError as exc:
            return self.send_json({"ok": False, "error": str(exc)}, exc.status)

    def transcribe(self):
        """Fast Whisper pass used for live captions while the user is still talking."""
        try:
            audio = self.raw_body(10_000_000)
            text, lang, ms = stt.timed_transcribe(audio, self.query().get("lang", "auto") or "auto")
            return self.send_json({"ok": True, "text": text, "language": lang, "stt_ms": ms})
        except stt.STTError as exc:
            return self.send_json({"ok": False, "error": str(exc)}, exc.status)
        except ValueError as exc:
            return self.send_json({"ok": False, "error": str(exc)}, 400)

    # ---------------------------------------------------------- translation
    def translate_text(self, data: dict[str, Any]):
        text = str(data.get("text", "")).strip()
        if not text or len(text) > 5000:
            return self.send_json({"ok": False, "error": "Enter text (maximum 5000 characters)."}, 400)
        c = config()
        src = data.get("source_language", c["source_language"])
        dst = data.get("target_language", c["target_language"])
        if src not in translation.codes() or dst not in translation.codes():
            return self.send_json({"ok": False, "error": "Choose languages with installed local language packs."}, 400)
        if src == dst:
            return self.send_json({"ok": False, "error": "Source and target languages must differ."}, 400)
        try:
            result, ms = translation.translate(text, src, dst)
        except Exception as exc:
            return self.send_json({"ok": False, "error": str(exc)}, 503)
        engine = "Argos (offline)"
        polish = data.get("polish", c["polish_translations"])
        if polish and len(text.split()) >= 3:
            try:
                result = translation.polish(text, result, src, dst, store.history()[:3], c["translation_style"])
                engine = "Argos + Qwen (offline)"
            except Exception:
                pass
        item = store.record("translation", text, result, source_language=src, target_language=dst)
        return self.send_json({"ok": True, "text": result, "engine": engine, "item": item, "translate_ms": ms})

    def live_translate(self):
        """WAV phrase → transcript → instant Argos draft → optional Qwen polish (NDJSON)."""
        try:
            audio = self.raw_body(10_000_000)
        except ValueError as exc:
            return self.send_json({"ok": False, "error": str(exc)}, 400)
        q = self.query()
        c = config()
        a, b = q.get("source", c["source_language"]), q.get("target", c["target_language"])
        both = q.get("bidirectional", "1") == "1"
        polish = q.get("polish", "1" if c["polish_translations"] else "0") == "1"
        codes = translation.codes()
        if a not in codes or b not in codes or a == b:
            return self.send_json({"ok": False, "error": "Choose two different installed languages."}, 400)

        def events() -> Iterator[dict[str, Any]]:
            started = time.perf_counter()
            try:
                text, detected, stt_ms = stt.timed_transcribe(audio, "auto" if both else a)
            except stt.STTError as exc:
                yield {"type": "error", "error": str(exc)}
                return
            if not text:
                yield {"type": "error", "error": "No speech detected.", "soft": True}
                return
            src = (detected if detected in codes else "") if both else a
            if both and src not in (a, b):
                yield {"type": "error", "error": f"Heard {translation.name(src) if src else 'another language'}, "
                       f"not {translation.name(a)} or {translation.name(b)}.", "transcript": text}
                return
            dst = b if src == a else a
            yield {"type": "transcript", "text": text, "source_language": src, "target_language": dst, "stt_ms": stt_ms}
            try:
                draft, tr_ms = translation.translate(text, src, dst)
            except Exception as exc:
                yield {"type": "error", "error": str(exc), "transcript": text}
                return
            yield {"type": "draft", "text": draft, "translate_ms": tr_ms}
            final, engine, polish_ms = draft, "Whisper + Argos", 0
            if polish and len(text.split()) >= 3:
                p_start = time.perf_counter()
                try:
                    final = translation.polish(text, draft, src, dst, store.history()[:3], c["translation_style"], timeout=6)
                    engine = "Whisper + Argos + Qwen"
                except Exception:
                    pass
                polish_ms = int((time.perf_counter() - p_start) * 1000)
            timing = {"stt_ms": stt_ms, "translate_ms": tr_ms, "polish_ms": polish_ms,
                      "total_ms": int((time.perf_counter() - started) * 1000)}
            item = store.record("translation", text, final, source_language=src, target_language=dst, timing=timing)
            yield {"type": "final", "text": final, "engine": engine, "timing": timing, "item": item,
                   "transcript": text, "source_language": src, "target_language": dst}
        self.stream(events())

    def photo(self):
        """Save a camera frame (JPEG, base64 in JSON) to media/photos."""
        try:
            data = self.json_body(MAX_JSON)
            image = str(data.get("image", "")).split(",", 1)[-1]
            path = tools.save_photo(base64.b64decode(image))
        except Exception as exc:
            return self.send_json({"ok": False, "error": f"Could not save the photo: {exc}"}, 400)
        return self.send_json({"ok": True, "path": str(path), "url": camera.media_url(path), "name": path.name})

    def video(self):
        """Save a recorded clip (raw WebM/MP4 body) to media/videos."""
        try:
            data = self.raw_body(400_000_000)
            ext = "mp4" if "mp4" in (self.headers.get("Content-Type") or "") else "webm"
            path = tools.save_video(data, ext)
        except Exception as exc:
            return self.send_json({"ok": False, "error": f"Could not save the video: {exc}"}, 400)
        return self.send_json({"ok": True, "path": str(path), "url": camera.media_url(path), "name": path.name})

    # ------------------------------------------------------------------ tts
    def tts(self):
        try:
            data = self.json_body()
            text = str(data.get("text", "")).strip()
            if not text or len(text) > 4000:
                raise ValueError("Enter speech text (maximum 4000 characters).")
            t0 = time.perf_counter()
            audio = speech.synthesize(text, data.get("lang"))
            try:                                   # the Mac mic must not hear this sentence when it plays
                import wave as _wave, io as _io
                with _wave.open(_io.BytesIO(audio)) as _w:
                    speaker_mode.speaking_for(_w.getnframes() / float(_w.getframerate()))
            except Exception:
                pass
            smartloop.observe_voice(int((time.perf_counter() - t0) * 1000), len(text))
        except ValueError as exc:
            return self.send_json({"ok": False, "error": str(exc)}, 400)
        except speech.SpeechError as exc:
            smartloop.observe_voice(0, 0, ok=False)
            return self.send_json({"ok": False, "error": str(exc)}, exc.status)
        except Exception as exc:
            smartloop.observe_voice(0, 0, ok=False)
            return self.send_json({"ok": False, "error": f"Mac speech failed: {exc}"}, 500)
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(len(audio)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(audio)

    # ---------------------------------------------------------------- bench
    def bench(self):
        """Measure each engine on this machine so speed changes are visible."""
        c = config()
        report: dict[str, Any] = {"ok": True, "machine": os.uname().machine}
        sample = PROJECT_ROOT / "whisper.cpp/samples/jfk.wav"
        if sample.is_file():
            try:
                stt.warm()
                text, _, ms = stt.timed_transcribe(sample.read_bytes(), "en")
                report["whisper"] = {"ms": ms, "audio_seconds": 11.0, "text": text[:80]}
            except Exception as exc:
                report["whisper"] = {"error": str(exc)}
        try:
            translation.translate("Warm up.", "en", "fr")
            out, ms = translation.translate("Where is the nearest train station, please?", "en", "fr")
            report["argos"] = {"ms": ms, "text": out}
        except Exception as exc:
            report["argos"] = {"error": str(exc)}
        try:
            started = time.perf_counter()
            first, tokens = None, 0
            messages = [{"role": "user", "content": "In one sentence, what makes a good travel companion?"}]
            for delta in llm.stream_chat(messages, llm.resolve(c["ollama_model"]), 60):
                first = first or time.perf_counter()
                tokens += 1
            total = time.perf_counter() - started
            gen = max(0.001, total - (first - started if first else 0))
            report["qwen"] = {"model": c["ollama_model"], "first_token_ms": int(((first or time.perf_counter()) - started) * 1000),
                              "total_ms": int(total * 1000), "tokens_per_s": round(tokens / gen, 1)}
        except Exception as exc:
            report["qwen"] = {"error": str(exc)}
        return self.send_json(report)


class _Server(ThreadingHTTPServer):
    """The page loads ~30 files at once; Python's default backlog (5) drops some of them (connection reset)."""
    request_queue_size = 128
    daemon_threads = True


def serve(host: str = "0.0.0.0", port: int = 8765, warm: bool = True) -> ThreadingHTTPServer:
    httpd = _Server((host, port), Handler)
    if warm:
        warm_up()
        live.start_background()     # weather and headlines stay fresh, so they are answered instantly
        discover.start_background() # notices new smart devices on the Wi-Fi (they still need your OK)
        speaker_mode.PORT = port
        if config().get("speaker_mode"):
            threading.Timer(25, speaker_mode.start).start()   # hands-free mode comes back after a restart
    return httpd
