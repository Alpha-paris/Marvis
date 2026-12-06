"""Knowledge library: real documentation kept on this Mac, searched before answering.

This is how the assistant "learns" a field on an 8 GB Mac: instead of re-training the model (impossible here),
it reads the right pages of trusted sources at the moment you ask, so answers about Python, AI, machine
learning and robotics are grounded in real docs, and the library keeps growing.

Packs (downloaded once, then fully offline):
  • python   — the complete official Python documentation (tutorial, library reference, HOWTOs)
  • ai_ml    — Wikipedia articles: AI, machine learning, deep learning, NLP, vision, reinforcement learning, math for ML
  • robotics — Wikipedia articles: robotics, control, sensors, actuators, embedded boards, ROS, SLAM…
  • dev      — Wikipedia articles: algorithms, data structures, Git, HTTP, SQL, Docker, Linux, software design
Your own files: put .txt / .md / .py / .rst / .html / .pdf files in  data/library/inbox  and press "Add my files".
Search: SQLite full-text search (BM25), with a pure-Python fallback.
"""
from __future__ import annotations

import html
import io
import json
import math
import re
import sqlite3
import threading
import time
import urllib.parse
import urllib.request
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Iterator

from .settings import DATA

DB = DATA / "library.db"
INBOX = DATA / "library" / "inbox"
CHUNK = 1100
_lock = threading.RLock()
_job: dict[str, Any] = {"running": False}

TOPICS = {
    "ai_ml": [
        "Artificial intelligence", "Machine learning", "Deep learning", "Artificial neural network", "Perceptron",
        "Backpropagation", "Gradient descent", "Stochastic gradient descent", "Loss function", "Overfitting",
        "Regularization (mathematics)", "Cross-validation (statistics)", "Bias–variance tradeoff", "Supervised learning",
        "Unsupervised learning", "Semi-supervised learning", "Self-supervised learning", "Reinforcement learning",
        "Q-learning", "Markov decision process", "Linear regression", "Logistic regression", "Decision tree learning",
        "Random forest", "Gradient boosting", "Support vector machine", "K-nearest neighbors algorithm", "K-means clustering",
        "Principal component analysis", "Naive Bayes classifier", "Convolutional neural network", "Recurrent neural network",
        "Long short-term memory", "Transformer (deep learning architecture)", "Attention (machine learning)",
        "Large language model", "Generative pre-trained transformer", "BERT (language model)", "Word embedding",
        "Natural language processing", "Tokenization (lexical analysis)", "Computer vision", "Object detection",
        "Image segmentation", "Generative adversarial network", "Variational autoencoder", "Diffusion model",
        "Transfer learning", "Fine-tuning (deep learning)", "Retrieval-augmented generation", "Prompt engineering",
        "Speech recognition", "Speech synthesis", "Recommender system", "Anomaly detection", "Feature engineering",
        "Hyperparameter optimization", "Batch normalization", "Dropout (neural networks)", "Activation function",
        "Rectifier (neural networks)", "Softmax function", "Precision and recall", "Confusion matrix", "F-score",
        "Receiver operating characteristic", "Linear algebra", "Matrix multiplication", "Eigenvalues and eigenvectors",
        "Singular value decomposition", "Probability theory", "Bayes' theorem", "Normal distribution",
        "Statistical hypothesis testing", "Entropy (information theory)", "Kullback–Leibler divergence",
        "Monte Carlo method", "Edge computing", "Quantization (signal processing)", "PyTorch", "TensorFlow", "Keras",
        "Scikit-learn", "NumPy", "Pandas (software)", "Matplotlib", "OpenCV", "Hugging Face", "Jupyter",
        "Ollama", "Llama (language model)", "Mixture of experts", "AI alignment", "Explainable artificial intelligence",
    ],
    "robotics": [
        "Robotics", "Robot", "Industrial robot", "Mobile robot", "Humanoid robot", "Robotic arm", "Kinematics",
        "Forward kinematics", "Inverse kinematics", "Robot kinematics", "Degrees of freedom (mechanics)",
        "Control theory", "PID controller", "Feedback", "Kalman filter", "Particle filter", "Sensor fusion",
        "Simultaneous localization and mapping", "Odometry", "Motion planning", "A* search algorithm",
        "Dijkstra's algorithm", "Rapidly exploring random tree", "Path planning", "Robot Operating System",
        "Gazebo (simulator)", "Lidar", "Inertial measurement unit", "Accelerometer", "Gyroscope", "Rotary encoder",
        "Servomotor", "Stepper motor", "Brushless DC electric motor", "Electric motor", "Motor controller",
        "H-bridge", "Pulse-width modulation", "Microcontroller", "Arduino", "Raspberry Pi", "ESP32", "ESP8266",
        "Embedded system", "Real-time operating system", "FreeRTOS", "I²C", "Serial Peripheral Interface", "UART",
        "Bluetooth Low Energy", "Wi-Fi", "MQTT", "Internet of things", "Lithium-ion battery", "Lithium polymer battery",
        "Battery management system", "Voltage regulator", "Ohm's law", "Printed circuit board", "3D printing",
        "Computer-aided design", "Stereo camera", "Depth map", "Time-of-flight camera", "Machine vision",
        "Swarm robotics", "Autonomous robot", "Self-driving car", "Unmanned aerial vehicle", "Quadcopter",
        "Smart glasses", "Augmented reality", "Head-mounted display", "Wearable computer", "Haptic technology",
        "Human–robot interaction", "Exoskeleton (human)", "Soft robotics", "Gripper", "End effector",
    ],
    "dev": [
        "Python (programming language)", "Object-oriented programming", "Functional programming", "Algorithm",
        "Data structure", "Big O notation", "Time complexity", "Sorting algorithm", "Quicksort", "Merge sort",
        "Binary search", "Hash table", "Linked list", "Stack (abstract data type)", "Queue (abstract data type)",
        "Tree (abstract data type)", "Binary search tree", "Graph (abstract data type)", "Breadth-first search",
        "Depth-first search", "Dynamic programming", "Recursion (computer science)", "Greedy algorithm",
        "Regular expression", "Unicode", "JSON", "YAML", "CSV", "SQL", "SQLite", "PostgreSQL", "Database index",
        "Representational state transfer", "HTTP", "WebSocket", "Application programming interface", "OAuth",
        "Git", "GitHub", "Version control", "Unit testing", "Test-driven development", "Continuous integration",
        "Docker (software)", "Linux", "Bash (Unix shell)", "Command-line interface", "Virtual environment",
        "Concurrency (computer science)", "Thread (computing)", "Asynchronous I/O", "Async/await",
        "Software design pattern", "Model–view–controller", "SOLID", "Code refactoring", "Debugging",
        "Exception handling", "Memory management", "Garbage collection (computer science)", "Compiler",
        "Interpreter (computing)", "HTML", "CSS", "JavaScript", "Web application", "Flask (web framework)",
        "Django (web framework)", "FastAPI", "Web scraping", "Cryptographic hash function", "Public-key cryptography",
        "Computer security", "Cloud computing", "Microservices", "Data science", "Data visualization",
    ],
}
PACKS = {
    "python": {"label": "Python documentation (official, complete)", "approx_mb": 45},
    "ai_ml": {"label": "AI & machine learning", "approx_mb": 8},
    "robotics": {"label": "Robotics & electronics", "approx_mb": 6},
    "dev": {"label": "Programming & computer science", "approx_mb": 6},
}


# ------------------------------------------------------------------ storage
def _conn() -> sqlite3.Connection:
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB, check_same_thread=False)
    con.execute("CREATE TABLE IF NOT EXISTS docs (id INTEGER PRIMARY KEY, pack TEXT, title TEXT, url TEXT, added TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS chunks (id INTEGER PRIMARY KEY, doc INTEGER, pack TEXT, title TEXT, text TEXT)")
    try:
        con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(text, title, content='chunks', content_rowid='id')")
    except sqlite3.OperationalError:
        pass
    return con


def has_fts(con: sqlite3.Connection) -> bool:
    return bool(con.execute("SELECT name FROM sqlite_master WHERE name='fts'").fetchone())


def _chunks(text: str) -> Iterator[str]:
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    buf = ""
    for p in paras:
        if len(buf) + len(p) > CHUNK and buf:
            yield buf
            buf = buf[-150:] + "\n" if len(buf) > 150 else ""
        buf += p + "\n\n"
        while len(buf) > CHUNK * 2:
            yield buf[:CHUNK]
            buf = buf[CHUNK - 150:]
    if buf.strip():
        yield buf


def add(pack: str, title: str, text: str, url: str = "") -> int:
    """Store one document (replacing an older copy with the same title in the same pack)."""
    text = re.sub(r"[ \t]+", " ", text or "").strip()
    if len(text) < 80:
        return 0
    with _lock:
        con = _conn()
        try:
            old = con.execute("SELECT id FROM docs WHERE pack=? AND title=?", (pack, title)).fetchone()
            if old:
                _delete_doc(con, old[0])
            cur = con.execute("INSERT INTO docs (pack, title, url, added) VALUES (?,?,?,?)",
                              (pack, title, url, time.strftime("%Y-%m-%d")))
            doc = cur.lastrowid
            n = 0
            fts = has_fts(con)
            for ch in _chunks(text):
                cid = con.execute("INSERT INTO chunks (doc, pack, title, text) VALUES (?,?,?,?)", (doc, pack, title, ch)).lastrowid
                if fts:
                    con.execute("INSERT INTO fts (rowid, text, title) VALUES (?,?,?)", (cid, ch, title))
                n += 1
            con.commit()
            return n
        finally:
            con.close()


def _delete_doc(con: sqlite3.Connection, doc: int) -> None:
    if has_fts(con):
        for cid, text, title in con.execute("SELECT id, text, title FROM chunks WHERE doc=?", (doc,)).fetchall():
            con.execute("INSERT INTO fts (fts, rowid, text, title) VALUES ('delete', ?, ?, ?)", (cid, text, title))
    con.execute("DELETE FROM chunks WHERE doc=?", (doc,))
    con.execute("DELETE FROM docs WHERE id=?", (doc,))


def remove_pack(pack: str) -> int:
    with _lock:
        con = _conn()
        try:
            ids = [r[0] for r in con.execute("SELECT id FROM docs WHERE pack=?", (pack,)).fetchall()]
            for d in ids:
                _delete_doc(con, d)
            con.commit()
            return len(ids)
        finally:
            con.close()


def stats() -> dict[str, Any]:
    with _lock:
        con = _conn()
        try:
            rows = con.execute("SELECT pack, COUNT(*) FROM docs GROUP BY pack").fetchall()
            chunks = con.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
            fts = has_fts(con)
        finally:
            con.close()
    size = DB.stat().st_size / 1e6 if DB.exists() else 0
    with _lock:
        job = dict(_job)
    inbox = sorted(p.name for p in INBOX.glob("*") if p.is_file()) if INBOX.exists() else []
    return {"packs": {k: {**v, "docs": dict(rows).get(k, 0)} for k, v in PACKS.items()},
            "mine": dict(rows).get("mine", 0), "chunks": chunks, "size_mb": round(size, 1), "fts": fts, "job": job,
            "inbox": str(INBOX), "inbox_files": inbox[:50]}


# ------------------------------------------------------------------ search
_WORD = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]{1,}|\d+")
_STOP = set("the a an of to in on for and or is are was what how why can i you my me do does with this that it be "
            "le la les un une des de du et ou est que qui comment pourquoi".split())


def _terms(q: str) -> list[str]:
    return [w.lower() for w in _WORD.findall(q or "") if w.lower() not in _STOP][:12]


def search(query: str, k: int = 3, max_chars: int = 1500) -> list[dict[str, Any]]:
    terms = _terms(query)
    if not terms:
        return []
    with _lock:
        con = _conn()
        try:
            if not con.execute("SELECT 1 FROM chunks LIMIT 1").fetchone():
                return []
            if has_fts(con):
                match = " OR ".join(f'"{t}"' for t in terms)
                rows = con.execute("SELECT c.title, c.text, c.pack, bm25(fts) AS s FROM fts JOIN chunks c ON c.id = fts.rowid "
                                   "WHERE fts MATCH ? ORDER BY s LIMIT ?", (match, k * 4)).fetchall()
                scored = [(-s, t, x, p) for t, x, p, s in rows]
            else:
                scored = _fallback(con, terms, k * 4)
        finally:
            con.close()
    # Prefer chunks that contain several of the words, then the best BM25 score.
    def cover(text: str) -> int:
        low = text.lower()
        return sum(1 for t in set(terms) if t in low)
    scored.sort(key=lambda r: (cover(r[2] + " " + r[1]), r[0]), reverse=True)
    out, used, seen = [], 0, set()
    for score, title, text, pack in scored:
        if (title, text[:60]) in seen or cover(text + " " + title) < max(1, min(2, len(set(terms)) - 1)):
            continue
        seen.add((title, text[:60]))
        piece = text.strip()[: max(200, max_chars // k)]
        out.append({"title": title, "text": piece, "pack": pack, "score": round(score, 2)})
        used += len(piece)
        if len(out) >= k or used >= max_chars:
            break
    return out


def _fallback(con: sqlite3.Connection, terms: list[str], limit: int) -> list[tuple]:
    rows = con.execute("SELECT title, text, pack FROM chunks").fetchall()
    n = len(rows)
    df = Counter()
    toks = []
    for title, text, _ in rows:
        words = set(w.lower() for w in _WORD.findall(title + " " + text))
        toks.append(words)
        for t in terms:
            if t in words:
                df[t] += 1
    scored = []
    for (title, text, pack), words in zip(rows, toks):
        s = sum(math.log((n + 1) / (df[t] + 0.5)) for t in terms if t in words)
        if s > 0:
            scored.append((s, title, text, pack))
    scored.sort(reverse=True)
    return scored[:limit]


TECH = re.compile(r"\b(python|code|coding|program\w*|script|function|class|module|library|api|bug|error|exception|"
                  r"algorithm|data ?structure|list|dict\w*|loop|recursion|numpy|pandas|torch|pytorch|tensorflow|keras|sklearn|"
                  r"scikit|opencv|ml|machine learning|deep learning|neural|network|model|training|dataset|transformer|llm|"
                  r"ai\b|artificial intelligence|robot\w*|servo|motor|sensor|lidar|imu|pid|kalman|slam|ros|arduino|esp32|"
                  r"raspberry|microcontroller|embedded|i2c|spi|uart|mqtt|git|docker|linux|sql|http|json|regex|"
                  r"apprentissage|réseau de neurones|programme|programmation|fonction|boucle|capteur|moteur)\b", re.I)


def context_for(question: str, budget: int = 1400) -> tuple[str, list[str]]:
    """Library passages for a technical question, ready to put in the prompt (empty if not relevant)."""
    if not TECH.search(question or ""):
        return "", []
    hits = search(question, k=3, max_chars=budget)
    if not hits:
        return "", []
    text = " ".join("[" + h["title"] + "] " + re.sub(r"\s+", " ", h["text"]) for h in hits)
    return (f"(From your knowledge library — use it if it answers the question, and say 'according to the "
            f"{hits[0]['title']} docs' once: {text[:budget]})", [h["title"] for h in hits])


# ------------------------------------------------------------------ downloading packs
UA = {"User-Agent": "AI-Glasses-Library/1 (personal assistant)"}


def _get(url: str, timeout: float = 60) -> bytes:
    from .web import _SSL
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout, context=_SSL) as r:
        return r.read()


def _python_docs() -> Iterator[tuple[str, str, str]]:
    page = _get("https://docs.python.org/3/download.html").decode("utf-8", "replace")
    m = re.search(r'href="([^"]*docs-text\.zip)"', page)
    url = urllib.parse.urljoin("https://docs.python.org/3/download.html", m.group(1)) if m else \
        "https://docs.python.org/3/archives/python-3.15-docs-text.zip"
    data = _get(url, timeout=300)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = [n for n in z.namelist() if n.endswith(".txt")]
        for name in names:
            if any(skip in name for skip in ("/whatsnew/", "/c-api/", "/extending/", "/distributing/", "/installing/")):
                continue
            text = z.read(name).decode("utf-8", "replace")
            first = next((l.strip() for l in text.splitlines() if l.strip() and not set(l.strip()) <= set("*=-#~^")), name)
            rel = name.split("/", 1)[-1].replace(".txt", ".html")
            yield f"Python: {first[:80]}", text, f"https://docs.python.org/3/{rel}"


def _wikipedia(titles: list[str]) -> Iterator[tuple[str, str, str]]:
    for title in titles:
        q = urllib.parse.urlencode({"action": "query", "prop": "extracts", "explaintext": 1, "redirects": 1,
                                    "format": "json", "titles": title})
        try:
            data = json.loads(_get(f"https://en.wikipedia.org/w/api.php?{q}", timeout=30))
            page = next(iter(data["query"]["pages"].values()))
            text = page.get("extract") or ""
            text = re.split(r"\n== (See also|References|External links|Further reading|Notes) ==", text)[0]
            yield page.get("title", title), text, "https://en.wikipedia.org/wiki/" + urllib.parse.quote(page.get("title", title).replace(" ", "_"))
        except Exception as exc:
            print(f"[library] {title}: {exc}", flush=True)
        time.sleep(0.15)


def _run(pack: str) -> None:
    try:
        source = _python_docs() if pack == "python" else _wikipedia(TOPICS[pack])
        total = len(TOPICS.get(pack, [])) or 500
        done = 0
        for title, text, url in source:
            add(pack, title, text, url)
            done += 1
            with _lock:
                _job.update(done=done, total=max(total, done), stage=title[:60])
        with _lock:
            _job.update(running=False, finished=True, stage=f"{done} documents added")
    except Exception as exc:
        with _lock:
            _job.update(running=False, error=str(exc)[:200])


def start_pack(pack: str) -> tuple[bool, str]:
    if pack not in PACKS:
        return False, "Unknown pack."
    from . import web
    if not web.online():
        return False, "The library needs the internet once to download."
    with _lock:
        if _job.get("running"):
            return False, "Already downloading."
        _job.clear()
        _job.update(running=True, pack=pack, done=0, total=len(TOPICS.get(pack, [])) or 500, stage="starting")
    threading.Thread(target=_run, args=(pack,), name="library", daemon=True).start()
    return True, "Downloading."


# ------------------------------------------------------------------ your own files
def import_inbox() -> dict[str, Any]:
    INBOX.mkdir(parents=True, exist_ok=True)
    added, skipped = [], []
    for p in sorted(INBOX.iterdir()):
        if not p.is_file():
            continue
        try:
            text = _read_file(p)
        except Exception as exc:
            skipped.append(f"{p.name}: {exc}")
            continue
        if text and add("mine", p.stem, text, str(p)):
            added.append(p.name)
        else:
            skipped.append(f"{p.name}: no text")
    return {"added": added, "skipped": skipped}


def _read_file(p: Path) -> str:
    ext = p.suffix.lower()
    if ext in (".txt", ".md", ".py", ".rst", ".json", ".csv", ".ino", ".c", ".cpp", ".h", ".js", ".yaml", ".yml"):
        return p.read_text("utf-8", errors="replace")
    if ext in (".html", ".htm"):
        raw = p.read_text("utf-8", errors="replace")
        raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
        return html.unescape(re.sub(r"<[^>]+>", " ", raw))
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise RuntimeError("PDF needs pypdf (the launcher installs it)") from exc
        return "\n\n".join((page.extract_text() or "") for page in PdfReader(str(p)).pages)
    raise RuntimeError("unsupported file type")
