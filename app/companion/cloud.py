"""Optional "big brain": a large model reached through any OpenAI-compatible API.

Off by default. When it is on, hard questions go to the big model while you are online; everything
else (greetings, actions, camera) stays on the local model. If the network or the service fails,
the local model answers instead, so the glasses never go silent.
"""
from __future__ import annotations

import json
import time
import ssl
import urllib.error
import urllib.request
from typing import Any, Iterator

from .settings import config

# Free tiers change often: the model field stays editable and "List models" asks the service itself.
PRESETS: dict[str, dict[str, str]] = {
    "groq": {"label": "Groq (free tier, very fast)", "base_url": "https://api.groq.com/openai/v1",
             "model": "openai/gpt-oss-120b", "keys": "https://console.groq.com/keys",
             "vision": "meta-llama/llama-4-scout-17b-16e-instruct"},
    "gemini": {"label": "Google Gemini (free tier)", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
               "model": "gemini-2.5-flash", "keys": "https://aistudio.google.com/apikey",
               "vision": "gemini-2.5-flash"},
    "cerebras": {"label": "Cerebras (free tier, very fast)", "base_url": "https://api.cerebras.ai/v1",
                 "model": "gpt-oss-120b", "keys": "https://cloud.cerebras.ai"},
    "openrouter": {"label": "OpenRouter (free models)", "base_url": "https://openrouter.ai/api/v1",
                   "model": "openrouter/free", "keys": "https://openrouter.ai/keys"},
    "huggingface": {"label": "Hugging Face (needs credit or PRO)", "base_url": "https://router.huggingface.co/v1",
                    "model": "openai/gpt-oss-120b:fastest", "keys": "https://huggingface.co/settings/tokens"},
    "openai": {"label": "OpenAI (paid)", "base_url": "https://api.openai.com/v1", "model": "gpt-4.1-mini",
               "keys": "https://platform.openai.com/api-keys", "vision": "gpt-4.1-mini"},
    "lan": {"label": "Bigger computer on my Wi-Fi (Ollama)", "base_url": "http://192.168.1.20:11434/v1",
            "model": "qwen3:14b", "keys": ""},
    "custom": {"label": "Other (OpenAI-compatible)", "base_url": "", "model": "", "keys": ""},
}


class CloudError(Exception):
    pass


def _ssl() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


_SSL = _ssl()


def key_for(provider: str) -> str:
    """The saved key for one service. Older setups kept a single key: it belongs to the chosen service."""
    c = config()
    keys = c.get("cloud_keys") if isinstance(c.get("cloud_keys"), dict) else {}
    key = str(keys.get(provider) or "")
    if not key and provider == c.get("cloud_provider", "groq"):
        key = str(c.get("cloud_api_key") or "")
    return key.strip()


def settings(provider: str | None = None) -> dict[str, str]:
    """Address, model and key for a service (default: the chosen one). Custom address/model only apply to it."""
    c = config()
    current = c.get("cloud_provider", "groq")
    provider = provider or current
    preset = PRESETS.get(provider, PRESETS["custom"])
    own = provider == current
    return {"provider": provider,
            "base_url": ((c.get("cloud_base_url") if own else "") or preset["base_url"]).rstrip("/"),
            "model": (c.get("cloud_model") if own else "") or preset["model"],
            "key": key_for(provider)}


def _local(url: str) -> bool:
    return url.startswith(("http://192.168.", "http://10.", "http://172.", "http://localhost", "http://127."))


def usable(provider: str) -> bool:
    s = settings(provider)
    return bool(s["base_url"] and s["model"] and (s["key"] or _local(s["base_url"])))


# A service that said "no credit" / "key refused" / "limit used up" is skipped for a while,
# so a question never waits on a dead cloud and the local brain stays awake to answer at once.
from .settings import DATA, load_json, save_json   # noqa: E402

_BLOCK_FILE = DATA / "cloud_blocked.json"
_BLOCKED: dict[str, float] = {k: float(v) for k, v in (load_json(_BLOCK_FILE, {}) or {}).items()
                              if isinstance(v, (int, float))}
LAST_OK = {"at": 0.0}       # when a cloud service last really answered


def blocked(provider: str) -> bool:
    return _BLOCKED.get(provider, 0) > time.time()


def _block(provider: str, seconds: float) -> None:
    _BLOCKED[provider] = time.time() + seconds
    try:
        save_json(_BLOCK_FILE, _BLOCKED)
    except Exception:
        pass


def working() -> bool:
    """True only when a cloud service answered in the last 15 minutes (a saved key alone proves nothing)."""
    return time.time() - LAST_OK["at"] < 900


def candidates() -> list[str]:
    """The chosen service first, then every other service that has a saved key (if fallback is on)."""
    c = config()
    current = c.get("cloud_provider", "groq")
    out = [current]
    if c.get("cloud_fallback", True):
        out += [p for p in PRESETS if p != current and p not in ("lan", "custom") and key_for(p)]
    return [p for p in out if usable(p) and not blocked(p)]


def keys_status() -> list[dict[str, Any]]:
    """For the settings page: which services have a key (never the key itself)."""
    current = config().get("cloud_provider", "groq")
    out = []
    for pid, preset in PRESETS.items():
        if pid in ("lan", "custom"):
            continue
        key = key_for(pid)
        out.append({"provider": pid, "label": preset["label"], "set": bool(key),
                    "hint": ("…" + key[-4:]) if len(key) > 8 else "", "active": pid == current,
                    "keys_url": preset.get("keys", ""), "model": preset["model"]})
    return out


def set_key(provider: str, key: str) -> None:
    _BLOCKED.pop(provider, None)
    try:
        save_json(_BLOCK_FILE, _BLOCKED)
    except Exception:
        pass
    """Save (or with an empty key, remove) the key for one service. Stays on this Mac."""
    from .settings import save_config
    if provider not in PRESETS or provider in ("lan", "custom"):
        raise ValueError("Unknown service.")
    key = (key or "").strip()
    if len(key) > 400 or any(ch.isspace() for ch in key):
        raise ValueError("That does not look like an API key.")
    c = config()
    keys = dict(c.get("cloud_keys") or {})
    if key:
        keys[provider] = key
    else:
        keys.pop(provider, None)
    c["cloud_keys"] = keys
    if provider == c.get("cloud_provider", "groq"):
        c["cloud_api_key"] = key
    save_config(c)


def vision_model() -> str:
    c = config()
    preset = PRESETS.get(c.get("cloud_provider", "groq"), PRESETS["custom"])
    return (c.get("cloud_vision_model") or preset.get("vision") or "").strip()


def vision_ready() -> bool:
    """Can the cloud also look through the camera? (otherwise the local vision model does)"""
    return ready() and bool(vision_model())


def ready() -> bool:
    return bool(config().get("cloud_enabled") and candidates())


def _request(path: str, payload: dict | None, timeout: float, provider: str | None = None) -> Any:
    s = settings(provider)
    headers = {"Content-Type": "application/json", "User-Agent": "AI-Glasses/2"}
    if s["key"]:
        headers["Authorization"] = f"Bearer {s['key']}"
    if "openrouter.ai" in s["base_url"]:
        headers["X-Title"] = "AI Glasses"
    data = json.dumps(payload).encode() if payload is not None else None
    if not s["base_url"].startswith(("http://", "https://")):
        raise CloudError("No address is set for this service (Settings → Big brain).")
    req = urllib.request.Request(s["base_url"] + path, data=data, headers=headers,
                                 method="POST" if data is not None else "GET")
    try:
        response = urllib.request.urlopen(req, timeout=timeout,
                                          context=_SSL if s["base_url"].startswith("https") else None)
        if data is not None:
            LAST_OK["at"] = time.time()
        return response
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            body = json.loads(exc.read())
            err = body.get("error") if isinstance(body, dict) else None
            detail = (err.get("message") if isinstance(err, dict) else err) or ""
            if not detail and isinstance(body, list) and body:
                detail = (body[0].get("error") or {}).get("message", "")
        except Exception:
            pass
        hint = {402: "No credit left on this account.", 401: "The API key was refused.", 403: "The API key was refused.", 404: "That model or address does not exist.",
                429: "The free limit is used up for now."}.get(exc.code, "")
        pause = {401: 43200, 402: 43200, 403: 43200, 429: 120}.get(exc.code)   # no credit / bad key: 12 h
        if pause and not _local(s["base_url"]):          # a LAN brain is never put aside
            _block(s["provider"], pause)
        raise CloudError(f"HTTP {exc.code}. {hint} {detail}".strip()[:300]) from exc
    except Exception as exc:
        raise CloudError(f"Could not reach {PRESETS.get(s['provider'], {}).get('label', 'the big brain')}: {exc}"[:300]) from exc


def stream(messages: list[dict], max_tokens: int = 700, temperature: float = 0.6,
           meta: dict | None = None, model: str | None = None, tools: list | None = None,
           provider: str | None = None) -> Iterator[Any]:
    """Yield text deltas from the big model (server-sent events)."""
    s = settings()
    clean = []
    for m in messages:   # tool turns stay local; camera frames go as images when a vision model is used
        if m.get("role") in ("system", "user", "assistant") and isinstance(m.get("content"), str):
            if m.get("images") and model:
                parts: list[dict[str, Any]] = [{"type": "text", "text": m["content"]}]
                parts += [{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img}"}} for img in m["images"]]
                clean.append({"role": m["role"], "content": parts})
            else:
                clean.append({"role": m["role"], "content": m["content"]})
    # The chosen service first; if it fails before answering (bad key, limit reached, down), the next saved key.
    order = [provider] if provider else ([s["provider"]] if model else (candidates() or [s["provider"]]))
    response, first_error = None, None
    for name in order:
        payload: dict[str, Any] = {"model": model or settings(name)["model"], "messages": clean, "stream": True,
                                   "temperature": temperature, "max_tokens": max_tokens}
        if tools:
            payload["tools"] = tools          # same function definitions as the local model (OpenAI format)
            payload["tool_choice"] = "auto"
        if "gpt-oss" in payload["model"]:
            payload["reasoning_effort"] = "low"     # reasons briefly, then answers fast
        try:
            try:
                response = _request("/chat/completions", payload, timeout=20, provider=name)
            except CloudError as exc:
                if not str(exc).startswith("HTTP 429") or len(order) > 1:
                    raise
                import time as _t            # only one service: its per-minute limit resets fast, wait once
                _t.sleep(2.5)
                response = _request("/chat/completions", payload, timeout=20, provider=name)
        except CloudError as exc:
            first_error = first_error or exc
            if len(order) > 1:
                print(f"[cloud] {name} failed ({exc}); trying the next saved key", flush=True)
            continue
        if meta is not None:
            meta["provider"], meta["model"] = name, payload["model"]
        break
    if response is None:
        raise first_error or CloudError("No big brain service is set up.")
    in_think = False
    calls: dict[int, dict[str, Any]] = {}
    with response:
        for raw in response:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                chunk = json.loads(data)
            except ValueError:
                continue
            if chunk.get("error"):
                raise CloudError(str(chunk["error"])[:300])
            for choice in chunk.get("choices") or []:
                if meta is not None and choice.get("finish_reason") == "length":
                    meta["truncated"] = True
                for tc in (choice.get("delta") or {}).get("tool_calls") or []:
                    slot = calls.setdefault(int(tc.get("index", 0)), {"name": "", "arguments": ""})
                    fn = tc.get("function") or {}
                    slot["name"] += fn.get("name") or ""
                    slot["arguments"] += fn.get("arguments") or ""
                piece = (choice.get("delta") or {}).get("content") or ""
                # Some open models write their reasoning inline.
                if "<think>" in piece:
                    in_think, piece = True, piece.split("<think>", 1)[0]
                if in_think:
                    if "</think>" not in piece:
                        continue
                    in_think, piece = False, piece.split("</think>", 1)[1]
                if piece:
                    yield piece
    if calls:
        yield _tool_calls(calls)


def _tool_calls(calls: dict[int, dict[str, Any]]):
    from .llm import ToolCalls
    out = []
    for _, c in sorted(calls.items()):
        try:
            args = json.loads(c["arguments"] or "{}")
        except ValueError:
            args = {}
        if c["name"]:
            out.append({"function": {"name": c["name"], "arguments": args}})
    return ToolCalls(out)


def models(provider: str | None = None) -> list[str]:
    response = _request("/models", None, timeout=10, provider=provider)
    with response:
        data = json.loads(response.read())
    items = data.get("data", data.get("models", [])) if isinstance(data, dict) else data
    names = sorted({(m.get("id") or m.get("name") or "").removeprefix("models/") for m in items if isinstance(m, dict)})
    return [n for n in names if n and "whisper" not in n and "embed" not in n and "tts" not in n][:200]


def test(provider: str | None = None) -> dict[str, Any]:
    """One tiny real question to one service: does the key work, and how fast is it?"""
    import time
    provider = provider or settings()["provider"]
    if not settings(provider)["key"] and not _local(settings(provider)["base_url"]):
        raise CloudError("No key saved for this service yet.")
    started = time.perf_counter()
    first = None
    text = ""
    for piece in stream([{"role": "user", "content": "Reply with exactly: Big brain ready."}], max_tokens=200,
                        temperature=0, provider=provider):
        if not isinstance(piece, str):
            continue
        if first is None:
            first = int((time.perf_counter() - started) * 1000)
        text += piece
    if not text.strip():
        raise CloudError("The service answered with nothing.")
    return {"ok": True, "provider": provider, "reply": text.strip()[:120], "first_token_ms": first or 0,
            "total_ms": int((time.perf_counter() - started) * 1000), "model": settings(provider)["model"]}


def test_all() -> list[dict[str, Any]]:
    """Test every service that has a saved key, at the same time."""
    from concurrent.futures import ThreadPoolExecutor
    names = [k["provider"] for k in keys_status() if k["set"]]

    def one(name: str) -> dict[str, Any]:
        try:
            return test(name)
        except CloudError as exc:
            return {"ok": False, "provider": name, "error": str(exc)}
        except Exception as exc:          # never let one service break the whole check
            return {"ok": False, "provider": name, "error": f"Unexpected error: {exc}"[:300]}

    if not names:
        return []
    with ThreadPoolExecutor(max_workers=len(names)) as pool:
        return list(pool.map(one, names))
