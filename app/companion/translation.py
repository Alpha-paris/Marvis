"""Offline translation with Argos (loaded once, routes cached) and optional Qwen polish."""
from __future__ import annotations

import re
import threading
import time
from typing import Any

from . import llm

_lock = threading.Lock()
_languages: dict[str, Any] | None = None
_routes: dict[tuple[str, str], Any] = {}
_options: dict[str, Any] | None = None


def languages() -> dict[str, Any]:
    """Installed Argos languages, read once per server run (this used to cost ~100 ms per request)."""
    global _languages
    with _lock:
        if _languages is None:
            try:
                import argostranslate.translate as tr
                _languages = {x.code: x for x in tr.get_installed_languages()}
            except Exception as exc:
                print(f"[argos] unavailable: {exc}", flush=True)
                _languages = {}
        return _languages


def options() -> dict[str, Any]:
    global _options
    if _options is not None:
        return _options
    langs = languages()
    items = []
    for code, language in sorted(langs.items()):
        targets = {t.to_lang.code for t in language.translations_from if t.to_lang.code != code}
        both = {t for t in targets if t in langs and code in {x.to_lang.code for x in langs[t].translations_from}}
        items.append({"code": code, "name": getattr(language, "name", code),
                      "targets": sorted(targets), "bidirectional_targets": sorted(both)})
    _options = {
        "languages": items,
        "directed_routes": sum(len(i["targets"]) for i in items),
        "bidirectional_pairs": sum(len(i["bidirectional_targets"]) for i in items) // 2,
    }
    return _options


def codes() -> set[str]:
    return set(languages())


def name(code: str) -> str:
    lang = languages().get(code)
    return getattr(lang, "name", code) if lang else code


def _route(src: str, dst: str):
    key = (src, dst)
    route = _routes.get(key)
    if route is None:
        langs = languages()
        if src not in langs or dst not in langs:
            raise ValueError("That language pack is not installed locally.")
        route = langs[src].get_translation(langs[dst])
        if route is None:
            raise ValueError(f"No installed offline route from {src} to {dst}.")
        _routes[key] = route
    return route


def translate(text: str, src: str, dst: str) -> tuple[str, int]:
    started = time.perf_counter()
    if src == dst:
        return text, 0
    result = _route(src, dst).translate(text).strip()
    return result, int((time.perf_counter() - started) * 1000)


def warm(pairs: list[tuple[str, str]]) -> None:
    for src, dst in pairs:
        try:
            translate("Hello.", src, dst)
        except Exception:
            pass


_REASONING = re.compile(r"\b(the user wants|translation request|i need to|let me|here is|voici la traduction)\b", re.I)


def polish(source_text: str, draft: str, src: str, dst: str, context: list[dict] | None = None,
           style: str = "natural", timeout: float = 8) -> str:
    """Ask local Qwen to turn a literal Argos draft into natural spoken language."""
    tone = {"formal": "polite and formal", "literal": "faithful and close to the original",
            "natural": "natural, idiomatic everyday"}.get(style, "natural, idiomatic everyday")
    history = ""
    for turn in (context or [])[-3:]:
        if isinstance(turn, dict) and turn.get("input") and turn.get("output"):
            history += f"- {turn['input']} → {turn['output']}\n"
    prompt = (f"Translate this spoken phrase from {name(src)} into {tone} {name(dst)}, the way a fluent "
              "native speaker would say it aloud. Keep meaning, names, numbers and formality. "
              "Return only the translation.\n")
    if history:
        prompt += f"Recent conversation (context only):\n{history}"
    prompt += f"\nOriginal: {source_text}\nLiteral draft: {draft}"
    system = "You are an expert real-time interpreter. Output only the final translation, nothing else."
    out = llm.complete(prompt, system, num_predict=max(48, len(draft) // 2 + 24), timeout=timeout)
    out = out.strip().strip("\"'`«» \n")
    if not out or _REASONING.search(out) or len(out) > 3 * len(draft) + 40:
        raise ValueError("Polish rejected")
    return out
