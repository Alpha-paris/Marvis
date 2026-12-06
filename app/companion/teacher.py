"""Teach the offline brain: the big (cloud) brain answers many everyday questions; each answer becomes a lesson.

Lessons are saved in data/lessons.jsonl with the exact prompt the small offline brain sees, so a training run
(self_evolving_agent/distill.command) can teach the small brain to answer the same way. The API key never leaves
Marvis: every request goes through cloud.stream, gently paced to stay inside the free limits.
"""
from __future__ import annotations

import json
import random
import re
import threading
import time
from typing import Any

from .settings import DATA, config, load_json, save_json

LESSONS = DATA / "lessons.jsonl"
QUESTIONS = DATA / "lesson_questions.json"
PAUSE = 3.5                    # seconds between requests (~17 per minute, under the free per-minute limits)

TOPICS = [
    "cooking simple meals", "healthy daily habits", "sleep", "sport and fitness at home", "saving money and budgets",
    "learning Python programming", "artificial intelligence explained simply", "using a smartphone",
    "using a Mac computer", "everyday science", "world history", "geography and countries", "Moroccan culture and food",
    "daily life and paperwork in France", "learning languages (Chinese, English, French)", "job search, CV and interviews",
    "productivity and focus", "travel tips", "nature, weather and climate", "maths explained simply", "physics",
    "space and astronomy", "animals", "communication and relationships", "writing emails and messages",
    "home repairs and DIY", "cars and driving", "music and films", "solar energy", "smart glasses and gadgets",
]
LANGS = {
    "en": "English",
    "fr": "French",
    "darija": "Moroccan Darija written in Latin letters with numbers (Arabizi), like 'kifach', '3lach', 'chno', 'wach'",
}

# Phrases a top assistant never says: a lesson containing one is not kept.
FILLER = re.compile(r"\b(let me think|let me check|one moment|just a moment|hmm+|i'?d be happy to|great question|good question|"
                    r"hope (?:this|that) helps|let me know if|feel free to|as an ai|je r[ée]fl[ée]chis|laisse-moi|un instant|"
                    r"bonne question|n'h[ée]sitez pas)\b", re.I)

state: dict[str, Any] = {"running": False, "phase": "idle", "done": 0, "target": 0, "questions": 0,
                         "error": "", "started": None, "last": ""}
_stop = threading.Event()
_lock = threading.Lock()


def count() -> int:
    try:
        with open(LESSONS, encoding="utf-8") as f:
            return sum(1 for line in f if line.strip())
    except OSError:
        return 0


def status() -> dict[str, Any]:
    return {**state, "done": count(), "file": str(LESSONS)}


def _ask(messages: list[dict], max_tokens: int, temperature: float = 0.6) -> str:
    from . import cloud
    return "".join(p for p in cloud.stream(messages, max_tokens=max_tokens, temperature=temperature)
                   if isinstance(p, str)).strip()


def _known() -> set[str]:
    seen = set()
    try:
        with open(LESSONS, encoding="utf-8") as f:
            for line in f:
                try:
                    seen.add(json.loads(line)["q"].strip().lower())
                except (ValueError, KeyError, TypeError):
                    continue
    except OSError:
        pass
    return seen


def _questions(target: int) -> list[dict[str, str]]:
    """The question list (made once by the big brain, then kept): topics x languages, ~20 each."""
    saved = load_json(QUESTIONS, [])
    items = saved if isinstance(saved, list) else []
    have = {(i.get("topic"), i.get("lang")) for i in items}
    for topic in TOPICS:
        for code, lang in LANGS.items():
            if len(items) >= target * 1.1 or _stop.is_set():
                break
            if (topic, code) in have:
                continue
            state["phase"] = f"writing questions: {topic} ({code})"
            prompt = (f"Write 20 different, realistic questions that a person living in France might ask the AI "
                      f"assistant in their smart glasses about {topic}. Write every question in {lang}. Mix very short "
                      f"questions, practical how-to questions and 'explain' questions. One question per line, no "
                      f"numbering, no quotes, nothing else.")
            text = _ask([{"role": "user", "content": prompt}], 900, temperature=0.9)
            for line in text.splitlines():
                q = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", line).strip().strip('"')
                if 2 <= len(q.split()) <= 30 and len(q) <= 220:
                    items.append({"q": q, "topic": topic, "lang": code})
            have.add((topic, code))
            save_json(QUESTIONS, items)
            time.sleep(PAUSE)
    return items


def _hint(question: str) -> tuple[str, int]:
    from . import llm
    level = llm.depth(question)
    return {"tiny": (llm.TINY_HINT, 60), "long": (llm.LONG_HINT, 520), "opinion": (llm.DEEP_HINT, 170),
            "explain": (llm.EXPLAIN_HINT, 210), "plain": (llm.PLAIN_HINT, 130)}[level], level  # type: ignore[return-value]


def lesson(question: str, topic: str = "", lang: str = "") -> dict[str, Any] | None:
    """One lesson: the big brain's answer, saved with the exact prompt the small offline brain will see."""
    from . import llm
    (hint, need), level = _hint(question)
    teacher_msgs = llm._messages(question, [], model=None)
    teacher_msgs[-1] = {**teacher_msgs[-1], "content": teacher_msgs[-1]["content"] + hint}
    answer = llm.strip_trail(llm.strip_lead(re.sub(r"<think>.*?</think>", "", _ask(teacher_msgs, max(need * 4, 900)), flags=re.S)))
    if len(answer) < 2 or FILLER.search(answer):
        return None                     # only clean, professional answers become lessons
    local = config().get("ollama_model")
    student_msgs = llm._messages(question, [], model=local)
    student_msgs[-1] = {**student_msgs[-1], "content": student_msgs[-1]["content"] + hint}
    item = {"q": question, "topic": topic, "lang": lang, "level": level, "messages": student_msgs,
            "answer": answer, "teacher": config().get("cloud_model") or "", "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    with _lock, open(LESSONS, "a", encoding="utf-8") as f:
        f.write(json.dumps(item, ensure_ascii=False) + "\n")
    return item


def _run(target: int) -> None:
    from . import cloud
    state.update(running=True, error="", started=time.strftime("%H:%M"), target=target)
    limited = 0
    try:
        questions = _questions(target)
        state["questions"] = len(questions)
        known = _known()
        todo = [q for q in questions if q["q"].strip().lower() not in known]
        random.Random(7).shuffle(todo)
        for item in todo:
            if _stop.is_set() or count() >= target:
                break
            state["phase"] = "learning"
            state["last"] = item["q"][:120]
            try:
                lesson(item["q"], item.get("topic", ""), item.get("lang", ""))
                limited = 0
            except cloud.CloudError as exc:
                if "429" in str(exc) or "402" in str(exc):
                    limited += 1
                    if limited >= 5:
                        state["error"] = "The free limit of the big brain is reached for today. Press Start again tomorrow."
                        break
                    state["phase"] = "waiting for the free limit (1 min)"
                    _stop.wait(60)
                    continue
                state["error"] = str(exc)[:200]
                break
            _stop.wait(PAUSE)
    except Exception as exc:          # never take Marvis down
        state["error"] = f"Stopped: {exc}"[:200]
    finally:
        state.update(running=False, phase="done" if count() >= target else "paused")


def start(target: int = 1500) -> dict[str, Any]:
    from . import cloud
    if state["running"]:
        return status()
    if not cloud.ready():
        state["error"] = "Turn on the big brain with a working key first (Settings → Big brain)."
        return status()
    _stop.clear()
    threading.Thread(target=_run, args=(max(20, min(int(target), 5000)),), name="teacher", daemon=True).start()
    time.sleep(0.05)
    return status()


def stop() -> dict[str, Any]:
    _stop.set()
    state["phase"] = "stopping"
    return status()


# ------------------------------------------------------------------ blind exam: old small brain vs newly trained one
def held_out(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every 20th lesson is never used for training (distill_train_mlx.py uses the same rule): exam questions."""
    return [item for i, item in enumerate(lines) if i % 20 == 0]


def _all_lessons() -> list[dict[str, Any]]:
    out = []
    try:
        with open(LESSONS, encoding="utf-8") as f:
            for line in f:
                try:
                    item = json.loads(line)
                    if item.get("messages") and item.get("answer"):
                        out.append(item)
                except ValueError:
                    continue
    except OSError:
        pass
    return out


def _local(messages: list[dict], model: str) -> str:
    from . import llm
    text = "".join(p for p in llm.stream_chat(messages, model, 500, temperature=0.3, timeout=240) if isinstance(p, str))
    return llm.strip_lead(re.sub(r"<think>.*?</think>", "", text, flags=re.S)).strip()


JUDGE = ("You are grading two answers from a small offline assistant. A reference answer from a much stronger "
         "assistant is given. Pick the better answer: correct facts, actually helpful, natural spoken style, right "
         "language, close in spirit to the reference. Reply with exactly one letter: A or B.")


def _exam(new_model: str, n: int) -> None:
    from . import llm
    from .settings import save_config
    ex = state.setdefault("exam", {})
    try:
        items = held_out(_all_lessons())[:n]
        if len(items) < 5:
            ex.update(running=False, error="Not enough exam lessons yet (collect at least 100 lessons).")
            return
        old_model = llm.resolve(config().get("ollama_model", ""))
        new_resolved = llm.resolve(new_model)
        olds, news = [], []
        for i, item in enumerate(items):          # all old answers first, then all new: one model in memory at a time
            ex["phase"] = f"old brain {i + 1}/{len(items)}"
            olds.append(_local(item["messages"], old_model))
        for i, item in enumerate(items):
            ex["phase"] = f"new brain {i + 1}/{len(items)}"
            news.append(_local(item["messages"], new_resolved))
        rng = random.Random(11)
        wins = losses = 0
        for i, item in enumerate(items):
            ex["phase"] = f"judging {i + 1}/{len(items)}"
            new_first = rng.random() < 0.5
            a, b = (news[i], olds[i]) if new_first else (olds[i], news[i])
            verdict = _ask([{"role": "system", "content": JUDGE},
                            {"role": "user", "content": f"Question: {item['q']}\n\nReference: {item['answer']}\n\n"
                                                        f"Answer A: {a}\n\nAnswer B: {b}"}], 20, temperature=0)
            pick = (re.search(r"\b([AB])\b", verdict.upper()) or [None, ""])[1]
            if pick:
                won = (pick == "A") == new_first
                wins += won
                losses += not won
            time.sleep(PAUSE)
        total = wins + losses
        switched = bool(total and wins / total >= 0.55)
        if switched:
            c = config()
            c["previous_ollama_model"] = c.get("ollama_model")
            c["ollama_model"] = new_model
            save_config(c)
        ex.update(running=False, phase="done", new_wins=wins, old_wins=losses, n=total, switched=switched,
                  old=old_model, new=new_resolved, error="")
    except Exception as exc:
        ex.update(running=False, error=f"Exam stopped: {exc}"[:200])


def exam(new_model: str = "marvis-local", n: int = 24) -> dict[str, Any]:
    from . import cloud, llm
    ex = state.setdefault("exam", {})
    if ex.get("running"):
        return {"ok": True, **status()}
    if not cloud.ready():
        return {"ok": False, "error": "The exam needs the big brain as judge: turn it on first."}
    try:
        llm.resolve(new_model)
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:200]}
    state["exam"] = {"running": True, "phase": "starting", "model": new_model}
    threading.Thread(target=_exam, args=(new_model, max(5, min(n, 60))), name="teacher-exam", daemon=True).start()
    return {"ok": True, **status()}


# ------------------------------------------------------------------ start a training run (used by the daily mission)
def train_now(min_new: int = 300) -> dict[str, Any]:
    """Launch self_evolving_agent/distill.command in the background when enough NEW lessons exist.
    It closes Marvis to free memory, trains, installs 'marvis-local', reopens Marvis and starts the exam."""
    import subprocess
    from .settings import PROJECT_ROOT
    sea = PROJECT_ROOT / "self_evolving_agent"
    cmd = sea / "distill.command"
    if not cmd.is_file():
        return {"ok": False, "error": "distill.command is missing in self_evolving_agent."}
    work = sea / "distill"
    last = load_json(work / "last.json", {})
    new = count() - int(last.get("lessons", 0) if isinstance(last, dict) else 0)
    if new < min_new:
        return {"ok": False, "error": f"Only {new} new lessons since the last training (need {min_new})."}
    lock = work / "running"
    if lock.exists() and time.time() - lock.stat().st_mtime < 5 * 3600:
        return {"ok": False, "error": "A training run is already going."}
    work.mkdir(parents=True, exist_ok=True)
    subprocess.Popen(["/bin/bash", str(cmd)], cwd=str(sea), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    return {"ok": True, "started": True, "new_lessons": new,
            "note": "Training started: Marvis closes for about 2 hours, then comes back and runs the exam."}
