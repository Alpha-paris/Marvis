"""The builder: "build me a … in Python" → a real project folder that is written, run, tested and fixed.

1. You ask ("build me a tic-tac-toe game", "write a script that renames my photos by date").
2. Marvis says the plan and waits for your yes (it will write files and run code on this Mac).
3. The model writes the files (README + main.py + any others), using your knowledge library for Python docs.
4. It runs main.py in the project folder (20 s limit). If it crashes, the error goes back to the model,
   which fixes the code — up to 3 times.
5. You get a spoken summary; the Build page shows every file, the output, and lets you run, improve or delete.
Projects live in  the Marvis projects folder, <name>/ . Packages, if needed, go into that project's own .venv.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any

from .settings import PROJECT_ROOT, config

ROOT = Path(os.environ.get("MARVIS_PROJECTS") or PROJECT_ROOT / "projects")
RUN_TIMEOUT = 20
MAX_FIXES = 3
_lock = threading.Lock()
_jobs: dict[str, dict[str, Any]] = {}       # name -> live status
_pending: dict[str, Any] = {}

BUILD = re.compile(r"^\s*(?:please\s+|can you\s+|could you\s+|peux-tu\s+|tu peux\s+)?(?:build|create|make|write|code|program|develop|"
                   r"generate|cr[ée]e\w*|fais|[ée]cri[st]\w*|programme\w*|d[ée]veloppe\w*|g[ée]n[èe]re\w*|dir|sayb|sawb)(?:-moi|-nous)?\s+"
                   r"(?:me\s+|moi\s+|lia\s+|lya\s+)?(?:a\s+|an\s+|the\s+|un\s+|une\s+|le\s+|la\s+|wahed\s+)?(?:small\s+|simple\s+|petit\s+|petite\s+)?"
                   r"(?:python\s+)?(?P<what>(?:program|programme|script|app|application|game|jeu|tool|outil|bot|robot|function|"
                   r"fonction|class|website|site|api|project|projet|simulation|calculator|calculatrice|tracker|scraper|"
                   r"dashboard|server|serveur|cli|command|automation|neural network|model|mod[èe]le|classifier|chatbot|"
                   r"controller|driver|code)\b.*)$", re.I)
IMPROVE = re.compile(r"^\s*(?:please\s+)?(?:improve|fix|update|change|modify|extend|am[ée]liore\w*|corrige\w*|modifie\w*|"
                     r"ajoute\w*|add)\b.*\b(?:project|projet|program|programme|script|app|game|jeu|it|le)\b", re.I)
YES = re.compile(r"^\s*(yes|yeah|yep|sure|ok(ay)?|go|go ahead|do it|build it|start|oui|ouais|vas-y|d'accord|iyeh|wakha|yallah)\b"
                 r"[\w\s,'!.]{0,20}$", re.I)
NO = re.compile(r"^\s*(no|nope|cancel|stop|non|annule\w*|la|lla)\b[\w\s,'!.]{0,15}$", re.I)

SYSTEM = (
    "You are a senior Python engineer. Write a complete, working, well-structured project for the request.\n"
    "Rules:\n"
    "- Python 3.11+, standard library first. Only if really needed, list extra packages in requirements.txt.\n"
    "- main.py is the entry point. When run with no arguments it must do a short self-demo or self-test that "
    "finishes in under 10 seconds WITHOUT asking for input (no input(), no endless loops, no GUI window) and prints "
    "clearly what it did. Interactive or long-running modes go behind a command-line flag such as --play or --serve.\n"
    "- Clear names, docstrings, small functions, error handling. Add tests in test_main.py when it makes sense.\n"
    "- README.md: what it does and how to run it, in 5-10 lines.\n"
    "Answer ONLY with files in this exact format, nothing before or after:\n"
    "### FILE: <relative/path.ext>\n```<language>\n<full file content>\n```\n"
)
FIX = ("The project crashed or failed when running `python main.py`. Fix the cause. Answer ONLY with the files you "
       "change, in the same ### FILE format, each file complete.")


def slug(text: str) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"\b(a|an|the|me|for|that|which|with|in|python|program|programme|script|simple|small|un|une|le|la|de|qui)\b", " ", t)
    words = re.findall(r"[a-z0-9]+", t)[:4]
    return "_".join(words) or f"project_{int(time.time())}"


# ------------------------------------------------------------------ understanding
def match(text: str, last_project: str | None = None) -> dict[str, Any] | None:
    t = (text or "").strip()
    if not t or len(t) > 600:
        return None
    if m := BUILD.match(t):
        name = _unique(slug(m.group("what")))
        return {"mode": "new", "name": name, "request": t}
    if IMPROVE.match(t):
        name = _project_named(t) or last_project or _latest()
        if name:
            return {"mode": "improve", "name": name, "request": t}
    return None


def _project_named(text: str) -> str | None:
    low = text.lower().replace(" ", "_")
    for p in projects():
        if p["name"] in low or p["name"].replace("_", " ") in text.lower():
            return p["name"]
    return None


def _latest() -> str | None:
    items = projects()
    return items[0]["name"] if items else None


def _unique(name: str) -> str:
    base, n = name, 2
    while (ROOT / name).exists():
        name = f"{base}_{n}"
        n += 1
    return name


def propose(cmd: dict[str, Any], fr: bool) -> str:
    with _lock:
        _pending.clear()
        _pending.update(cmd, at=time.time())
    where = f"projects/{cmd['name']}"
    if cmd["mode"] == "improve":
        return (f"Je modifie le projet {cmd['name']}, je le relance et je corrige les erreurs. Je lance ?" if fr else
                f"I'll update {cmd['name']}, run it again and fix any errors. Shall I go?")
    return (f"Je crée le projet dans {where}, j'écris le code, je le lance et je corrige les erreurs. Je lance ?" if fr else
            f"I'll create it in {where}: write the code, run it and fix any errors. Shall I go?")


def pending() -> dict[str, Any] | None:
    with _lock:
        if _pending and time.time() - _pending["at"] < 300:
            return dict(_pending)
    return None


def cancel() -> None:
    with _lock:
        _pending.clear()


# ------------------------------------------------------------------ the model
def _ask(messages: list[dict[str, str]]) -> str:
    from . import cloud, llm, web
    if cloud.ready() and web.online():
        return "".join(p for p in cloud.stream(messages, max_tokens=8000, temperature=0.2) if isinstance(p, str))
    for _ in llm.wake_local():
        pass
    llm.mark_local_use()
    model = llm.resolve(config()["ollama_model"])
    return "".join(p for p in llm.stream_chat(messages, model, 2500, 0.2, timeout=900, ctx=6144) if isinstance(p, str))


FILE_RE = re.compile(r"###\s*FILE:\s*`?([^\n`]+?)`?\s*\n+```[\w+-]*\n(.*?)\n```", re.S)


def parse_files(text: str) -> dict[str, str]:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    files = {}
    for path, body in FILE_RE.findall(text):
        path = path.strip()
        if path.startswith("./"):
            path = path[2:]
        if not path or path.startswith(("/", "~", ".")) or ".." in Path(path).parts or ":" in path:
            continue            # never write outside the project folder
        files[path] = body.rstrip() + "\n"
    if not files:   # a single bare code block → main.py
        m = re.search(r"```(?:python|py)?\n(.*?)\n```", text, re.S)
        if m:
            files["main.py"] = m.group(1).rstrip() + "\n"
    return files


def _write(folder: Path, files: dict[str, str]) -> None:
    for rel, body in files.items():
        target = (folder / rel).resolve()
        if folder.resolve() not in target.parents:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, "utf-8")


def _snapshot(folder: Path, limit: int = 24000) -> str:
    parts, used = [], 0
    for p in sorted(folder.rglob("*")):
        if p.is_file() and ".venv" not in p.parts and p.suffix in (".py", ".md", ".txt", ".json", ".toml", ".cfg", ".ino"):
            body = p.read_text("utf-8", errors="replace")
            chunk = f"### FILE: {p.relative_to(folder)}\n```\n{body}\n```\n"
            if used + len(chunk) > limit:
                break
            parts.append(chunk)
            used += len(chunk)
    return "".join(parts)


# ------------------------------------------------------------------ running
def _python_for(folder: Path, log) -> str:
    req = folder / "requirements.txt"
    packages = [l.strip() for l in req.read_text().splitlines() if l.strip() and not l.startswith("#")] if req.exists() else []
    if not packages:
        return sys.executable
    venv = folder / ".venv"
    py = venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if not py.exists():
        log("Creating the project's own Python environment…")
        subprocess.run([sys.executable, "-m", "venv", str(venv)], capture_output=True, timeout=120)
    log(f"Installing {', '.join(packages)}…")
    out = subprocess.run([str(py), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-r", str(req)],
                         capture_output=True, text=True, timeout=900)
    if out.returncode:
        log("Install failed: " + (out.stderr or out.stdout)[-400:])
    return str(py)


def run(folder: Path, log=lambda *_: None) -> dict[str, Any]:
    py = _python_for(folder, log)
    started = time.perf_counter()
    try:
        out = subprocess.run([py, "main.py"], cwd=folder, capture_output=True, text=True, timeout=RUN_TIMEOUT,
                             stdin=subprocess.DEVNULL, env=None)
        code, stdout, stderr = out.returncode, out.stdout, out.stderr
    except subprocess.TimeoutExpired as exc:
        code, stdout, stderr = -9, (exc.stdout or b"").decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or ""), \
            f"Stopped after {RUN_TIMEOUT} s: main.py must finish its demo quickly (put long modes behind a flag)."
    ok = code == 0 and "Traceback (most recent call last)" not in stderr
    return {"ok": ok, "code": code, "stdout": stdout[-3000:], "stderr": stderr[-3000:],
            "ms": int((time.perf_counter() - started) * 1000), "at": time.strftime("%H:%M:%S")}


# ------------------------------------------------------------------ the job
def start(cmd: dict[str, Any], fr: bool = False) -> str:
    """Accepted: build in the background (it can take minutes on the Mac's own model)."""
    cancel()
    name = cmd["name"]
    with _lock:
        _jobs[name] = {"name": name, "running": True, "stage": "Writing the code…", "log": [], "started": time.time(),
                       "request": cmd["request"], "mode": cmd["mode"], "fr": fr}
    threading.Thread(target=_job, args=(cmd,), name=f"build-{name}", daemon=True).start()
    return (f"C'est parti pour {name}. Je te préviens quand c'est prêt." if fr else
            f"Building {name}. I'll tell you when it's ready.")


def _job(cmd: dict[str, Any]) -> None:
    name, folder = cmd["name"], ROOT / cmd["name"]
    job = _jobs[name]

    def log(msg: str) -> None:
        with _lock:
            job["stage"] = msg
            job["log"].append(f"{time.strftime('%H:%M:%S')} {msg}")
        print(f"[build] {name}: {msg}", flush=True)

    try:
        folder.mkdir(parents=True, exist_ok=True)
        from . import library
        docs, _ = library.context_for("python " + cmd["request"], budget=1800)
        if cmd["mode"] == "improve":
            messages = [{"role": "system", "content": SYSTEM},
                        {"role": "user", "content": f"Current project files:\n{_snapshot(folder)}\n\nChange request: {cmd['request']}\n"
                                                    "Answer with the files you change, each complete."}]
        else:
            messages = [{"role": "system", "content": SYSTEM},
                        {"role": "user", "content": f"Request: {cmd['request']}" + (f"\n\nUseful docs: {docs}" if docs else "")}]
        log("Writing the code…")
        files = parse_files(_ask(messages))
        if not files:
            raise RuntimeError("The model did not write any file. Try asking again, or turn on the cloud brain.")
        _write(folder, files)
        log(f"Wrote {', '.join(sorted(files))}")
        result = {}
        for attempt in range(MAX_FIXES + 1):
            if not (folder / "main.py").exists():
                result = {"ok": False, "stderr": "There is no main.py.", "stdout": "", "code": 1}
            else:
                log("Running main.py…" if attempt == 0 else f"Running again (fix {attempt})…")
                result = run(folder, log)
            if result["ok"]:
                break
            if attempt == MAX_FIXES:
                break
            log("It failed; fixing…")
            fix = [{"role": "system", "content": SYSTEM},
                   {"role": "user", "content": f"Request: {cmd['request']}\n\nFiles:\n{_snapshot(folder)}\n\n"
                                               f"Output:\n{result['stdout'][-1200:]}\nError:\n{result['stderr'][-2000:]}\n\n{FIX}"}]
            changed = parse_files(_ask(fix))
            if not changed:
                break
            _write(folder, changed)
            log(f"Changed {', '.join(sorted(changed))}")
        meta = _meta(folder)
        meta.setdefault("created", time.strftime("%Y-%m-%d %H:%M"))
        meta.update(name=name, request=meta.get("request") or cmd["request"], updated=time.strftime("%Y-%m-%d %H:%M"),
                    ok=result.get("ok", False), last_run=result)
        meta.setdefault("history", []).append({"at": time.strftime("%Y-%m-%d %H:%M"), "request": cmd["request"], "ok": result.get("ok")})
        (folder / "project.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), "utf-8")
        with _lock:
            job.update(running=False, ok=result.get("ok", False), result=result, summary=_summary(name, result, job.get("fr")))
    except Exception as exc:
        with _lock:
            job.update(running=False, ok=False, error=str(exc)[:300],
                       summary=(f"Je n'ai pas pu construire {name} : {exc}" if job.get("fr") else f"I couldn't build {name}: {exc}")[:300])
        log(f"Error: {exc}")


def _summary(name: str, result: dict[str, Any], fr: bool) -> str:
    out = " ".join(result.get("stdout", "").strip().split())[:160]
    if result.get("ok"):
        return (f"{name} est prêt et fonctionne." + (f" Il affiche : {out}" if out else "") if fr else
                f"{name} is ready and it runs." + (f" It printed: {out}" if out else ""))
    err = (result.get("stderr") or "").strip().splitlines()
    last = err[-1][:160] if err else "unknown error"
    return (f"{name} est écrit, mais il plante encore : {last}" if fr else f"{name} is written, but it still fails: {last}")


# ------------------------------------------------------------------ for the Build page
def _meta(folder: Path) -> dict[str, Any]:
    try:
        return json.loads((folder / "project.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def projects() -> list[dict[str, Any]]:
    if not ROOT.exists():
        return []
    out = []
    for folder in ROOT.iterdir():
        if folder.is_dir() and not folder.name.startswith("."):
            m = _meta(folder)
            with _lock:
                job = dict(_jobs.get(folder.name, {}))
            out.append({"name": folder.name, "request": m.get("request", ""), "ok": m.get("ok"), "updated": m.get("updated", ""),
                        "building": bool(job.get("running")), "stage": job.get("stage", ""), "path": str(folder)})
    out.sort(key=lambda p: (not p["building"], p["updated"]), reverse=False)
    out.sort(key=lambda p: p["updated"], reverse=True)
    return sorted(out, key=lambda p: not p["building"])


def detail(name: str) -> dict[str, Any] | None:
    folder = ROOT / name
    if not re.fullmatch(r"[a-z0-9_]+", name or "") or not folder.is_dir():
        return None
    files = []
    for p in sorted(folder.rglob("*")):
        if p.is_file() and ".venv" not in p.parts and "__pycache__" not in p.parts and p.name != "project.json":
            body = p.read_text("utf-8", errors="replace") if p.stat().st_size < 200_000 else "(file too big to show)"
            files.append({"path": str(p.relative_to(folder)), "body": body})
    with _lock:
        job = dict(_jobs.get(name, {}))
    return {**_meta(folder), "name": name, "files": files, "job": job, "path": str(folder)}


def jobs() -> list[dict[str, Any]]:
    with _lock:
        return [dict(j) for j in _jobs.values()]


def rerun(name: str) -> dict[str, Any]:
    folder = ROOT / name
    if not re.fullmatch(r"[a-z0-9_]+", name or "") or not (folder / "main.py").exists():
        return {"ok": False, "stderr": "No main.py."}
    result = run(folder)
    meta = _meta(folder)
    meta.update(ok=result["ok"], last_run=result, updated=time.strftime("%Y-%m-%d %H:%M"))
    (folder / "project.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), "utf-8")
    return result


def delete(name: str) -> bool:
    folder = ROOT / name
    if not re.fullmatch(r"[a-z0-9_]+", name or "") or not folder.is_dir():
        return False
    shutil.rmtree(folder)
    with _lock:
        _jobs.pop(name, None)
    return True


def reveal(name: str) -> bool:
    folder = ROOT / name
    if not re.fullmatch(r"[a-z0-9_]+", name or "") or not folder.is_dir():
        return False
    try:
        subprocess.Popen(["open", str(folder)])
        return True
    except OSError:
        return False
