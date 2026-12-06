"""Mathematics & physics knowledge for Marvis, on the NEURO drive (all free and open):

- arXiv: titles and abstracts of every maths and physics paper (about 1.5 million), harvested politely through
  arXiv's official OAI-PMH service (one request every 4 s, resumes after any stop). Metadata is CC0.
- OEIS: the On-Line Encyclopedia of Integer Sequences (names and first terms), CC BY-SA.
- CODATA: the official values of the physical constants (NIST).

Everything goes into one SQLite full-text index (library/science.db): searched in milliseconds, nothing in memory.
"""
from __future__ import annotations

import gzip
from pathlib import Path
import re
import sqlite3
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

from .settings import PROJECT_ROOT, config

DB = Path(__import__("os").environ.get("AI_GLASSES_LIBRARY") or PROJECT_ROOT / "library") / "science.db"
OAI = "https://oaipmh.arxiv.org/oai"
SETS = ["math", "physics"]          # arXiv's "physics" set covers astro-ph, cond-mat, gr-qc, hep-*, math-ph, nlin, nucl-*, quant-ph
UA = {"User-Agent": "Marvis-offline-library/1 (personal research assistant)"}
STATE: dict[str, Any] = {"arxiv": {}, "oeis": "", "constants": ""}
_lock = threading.Lock()


def _log(text: str) -> None:
    print(f"[science] {text}", flush=True)


def _db() -> sqlite3.Connection:
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB, timeout=30, check_same_thread=False)
    con.executescript("""
        CREATE VIRTUAL TABLE IF NOT EXISTS papers USING fts5(aid UNINDEXED, title, abstract, cats UNINDEXED, year UNINDEXED);
        CREATE VIRTUAL TABLE IF NOT EXISTS oeis USING fts5(anum UNINDEXED, name, terms);
        CREATE TABLE IF NOT EXISTS constants(name TEXT PRIMARY KEY, value TEXT, unc TEXT, unit TEXT);
        CREATE TABLE IF NOT EXISTS progress(key TEXT PRIMARY KEY, value TEXT);
    """)
    return con


def _get(url: str, timeout: float = 120) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


# ------------------------------------------------------------------ arXiv (OAI-PMH)
NS = {"o": "http://www.openarchives.org/OAI/2.0/", "a": "http://arxiv.org/OAI/arXiv/"}


def _harvest(set_spec: str) -> None:
    con = _db()
    key = f"arxiv:{set_spec}"
    row = con.execute("SELECT value FROM progress WHERE key=?", (key,)).fetchone()
    token = row[0] if row else ""
    if token == "done":
        STATE["arxiv"][set_spec] = "ready"
        return
    count = con.execute("SELECT count(*) FROM papers").fetchone()[0]
    _log(f"arXiv {set_spec}: harvesting (already {count:,} papers in the index)")
    errors = 0
    while config().get("library_enabled", True):
        q = {"verb": "ListRecords", "resumptionToken": token} if token else \
            {"verb": "ListRecords", "metadataPrefix": "arXiv", "set": set_spec}
        try:
            root = ET.fromstring(_get(OAI + "?" + urllib.parse.urlencode(q)))
            errors = 0
        except Exception as exc:
            errors += 1
            wait = min(600, 30 * errors)
            _log(f"arXiv {set_spec}: {exc}; again in {wait} s")
            time.sleep(wait)
            continue
        rows = []
        for rec in root.iterfind(".//o:record", NS):
            m = rec.find(".//a:arXiv", NS)
            if m is None:
                continue
            t = lambda tag: re.sub(r"\s+", " ", (m.findtext(f"a:{tag}", "", NS) or "")).strip()
            rows.append((t("id"), t("title"), t("abstract"), t("categories"), t("created")[:4]))
        with con:
            con.executemany("INSERT INTO papers VALUES (?,?,?,?,?)", rows)
            tok = root.find(".//o:resumptionToken", NS)
            token = (tok.text or "").strip() if tok is not None else ""
            con.execute("INSERT OR REPLACE INTO progress VALUES (?,?)", (key, token or "done"))
        count += len(rows)
        STATE["arxiv"][set_spec] = f"{count:,} papers"
        if count // 20000 != (count - len(rows)) // 20000:
            _log(f"arXiv: {count:,} maths & physics papers indexed")
        if not token:
            STATE["arxiv"][set_spec] = "ready"
            _log(f"arXiv {set_spec}: complete")
            return
        time.sleep(4)                                  # arXiv asks for patience between requests


# ------------------------------------------------------------------ OEIS and CODATA
def _oeis() -> None:
    con = _db()
    if con.execute("SELECT value FROM progress WHERE key='oeis'").fetchone():
        STATE["oeis"] = "ready"
        return
    names = gzip.decompress(_get("https://oeis.org/names.gz", 600)).decode("utf-8", "replace")
    terms = gzip.decompress(_get("https://oeis.org/stripped.gz", 600)).decode("utf-8", "replace")
    seq = {}
    for line in terms.splitlines():
        if line.startswith("A"):
            a, _, rest = line.partition(" ")
            seq[a] = rest.strip(",")[:200]
    rows = []
    for line in names.splitlines():
        if line.startswith("A"):
            a, _, name = line.partition(" ")
            rows.append((a, name.strip(), seq.get(a, "").replace(",", " ")))
    with con:
        con.executemany("INSERT INTO oeis VALUES (?,?,?)", rows)
        con.execute("INSERT OR REPLACE INTO progress VALUES ('oeis','done')")
    STATE["oeis"] = "ready"
    _log(f"OEIS: {len(rows):,} integer sequences indexed")


def _constants() -> None:
    con = _db()
    if con.execute("SELECT count(*) FROM constants").fetchone()[0]:
        STATE["constants"] = "ready"
        return
    text = _get("https://physics.nist.gov/cuu/Constants/Table/allascii.txt", 60).decode("utf-8", "replace")
    rows = []
    for line in text.splitlines():
        m = re.match(r"^(\S.{1,58}?)\s{2,}(-?[\d. ]+(?:e-?\d+)?(?:\.\.\.)?)\s{2,}(\(exact\)|[\d. ]+(?:e-?\d+)?)\s*(.*)$", line)
        if m:
            rows.append((m.group(1).strip(), m.group(2).replace(" ", ""), m.group(3).replace(" ", ""), m.group(4).strip()))
    with con:
        con.executemany("INSERT OR REPLACE INTO constants VALUES (?,?,?,?)", rows)
    STATE["constants"] = "ready"
    _log(f"CODATA: {len(rows)} physical constants")


def _work() -> None:
    for job in (_constants, _oeis):
        for attempt in range(1, 6):
            try:
                job()
                break
            except Exception as exc:
                _log(f"{job.__name__.strip('_')}: {exc}; retry in {60 * attempt} s")
                time.sleep(60 * attempt)
    for s in SETS:
        try:
            _harvest(s)
        except Exception as exc:
            _log(f"arXiv {s} stopped: {exc}")


def start() -> None:
    if config().get("library_enabled", True) and config().get("science_library", True):
        threading.Thread(target=_work, name="science", daemon=True).start()


def status() -> dict[str, Any]:
    return dict(STATE)


# ------------------------------------------------------------------ search
MATHPHYS = re.compile(r"\b(math|maths|mathematics|theorem|lemma|proof|prove|conjecture|equation|integral|derivative|"
                      r"limit|series|sequence|prime|number theory|algebra|geometry|topology|calculus|matrix|vector|"
                      r"probability|statistics|function|group theory|manifold|physics|quantum|relativity|energy|"
                      r"force|mass|velocity|acceleration|momentum|gravity|electric|magnetic|field|wave|particle|"
                      r"entropy|thermodynamics|optics|nuclear|atom|electron|photon|black hole|cosmology|collatz|"
                      r"constant|planck|boltzmann|avogadro|speed of light|fourier|laplace|schr[oö]dinger|maxwell|"
                      r"newton|einstein|hamiltonian|lagrangian)\b", re.I)


def _fts(text: str) -> str:
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z0-9]{2,}", text) if w.lower() not in
             {"what", "the", "and", "for", "how", "does", "explain", "tell", "about", "with", "why", "who", "can", "you", "me"}]
    return " OR ".join(f'"{w}"' for w in words[:10])


def search(question: str) -> str:
    """Extra maths/physics context: a matching constant, integer sequence or research abstract ('' if none)."""
    if not MATHPHYS.search(question) and not re.search(r"\d+\s*,\s*\d+\s*,\s*\d+", question):
        return ""
    if not DB.exists():
        return ""
    parts = []
    try:
        con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=2)
        low = question.lower()
        for name, value, unc, unit in con.execute("SELECT name, value, unc, unit FROM constants"):
            core = name.lower().replace(" constant", "")
            if len(core) > 4 and core in low:
                parts.append(f"CODATA {name} = {value} {unit} (uncertainty {unc})")
                break
        nums = re.findall(r"-?\d+", question)
        if len(nums) >= 4:                                   # "1, 1, 2, 3, 5, 8 what comes next?"
            seq = " ".join(nums[:8])
            rows = con.execute("SELECT anum, name, terms FROM oeis WHERE oeis MATCH ? ORDER BY anum LIMIT 500",
                               ('terms:"' + seq + '"',)).fetchall()
            # the famous one: lowest A-number (the classics came first) whose terms start with the given numbers
            good = [r for r in rows if not re.search(r"erroneous|duplicate", r[1], re.I)]
            start = [r for r in good if (" " + r[2] + " ").find(" " + seq + " ") in range(0, 5)]
            for r in (start or good)[:3]:                  # the classics have the lowest A-numbers
                parts.append(f"OEIS {r[0]}: {r[1]}; terms {r[2][:90]}")
        q = _fts(question)
        # Research abstracts only for real maths/physics questions (not "who is ..."), and only when the paper's
        # title shares at least two key words with the question.
        if q and not re.match(r"\s*(who|when|where)\b", question, re.I):
            want = {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9]{3,}", question)} - {
                "what", "explain", "tell", "about", "does", "with", "this", "that", "theory", "work", "mean",
                "proof", "prove", "conjecture", "theorem", "equation", "problem", "function", "show", "solve", "give"}
            need = 2 if len(want) >= 2 else 1
            for aid, title, abstract, year in con.execute(
                    "SELECT aid, title, abstract, year FROM papers WHERE papers MATCH ? ORDER BY bm25(papers, 0, 4.0, 1.0) LIMIT 6", (q,)):
                if want and len(want & {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9]{3,}", title)}) >= need:
                    parts.append(f"arXiv:{aid} ({year}) '{title}': {abstract[:450]}")
                    if len([x for x in parts if x.startswith("arXiv")]) >= 2:
                        break
        con.close()
    except Exception as exc:
        _log(f"search skipped: {exc}")
    return " || ".join(parts)
