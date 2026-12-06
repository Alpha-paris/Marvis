"""Local Qwen (Ollama) client: streaming chat, vision, model catalogue, preloading."""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from typing import Any, Iterator

from .settings import OLLAMA_URL, config


class LLMError(Exception):
    def __init__(self, message: str, status: int = 503):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------- catalogue
_tags_cache: tuple[float, list[dict[str, Any]] | None] = (0.0, None)
_caps_cache: dict[str, list[str]] = {}
_cache_lock = threading.Lock()
VISION_HINTS = ("vl", "llava", "vision", "moondream", "minicpm-v", "gemma3", "bakllava", "granite3.2-vision")


def _request(path: str, payload: dict | None = None, timeout: float = 5.0):
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(OLLAMA_URL + path, data=data, method="GET" if data is None else "POST",
                                 headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=timeout)


def models(force: bool = False) -> list[dict[str, Any]] | None:
    """Installed models (cached 8 s). None when Ollama is not running."""
    global _tags_cache
    with _cache_lock:
        stamp, cached = _tags_cache
        if not force and time.monotonic() - stamp < 8:
            return cached
    try:
        with _request("/api/tags", timeout=1.5) as response:
            catalog = json.loads(response.read())
        result = []
        for item in catalog.get("models", []):
            name = str(item.get("name", ""))
            details = item.get("details") or {}
            result.append({
                "name": name,
                "size_gb": round((item.get("size") or 0) / 1e9, 2),
                "family": details.get("family", ""),
                "parameters": details.get("parameter_size", ""),
                "quantization": details.get("quantization_level", ""),
                "vision": is_vision_model(name, details),
            })
    except Exception:
        result = None
    with _cache_lock:
        _tags_cache = (time.monotonic(), result)
    return result


def is_vision_model(name: str, details: dict | None = None) -> bool:
    caps = _caps_cache.get(name)
    if caps is not None:
        return "vision" in caps
    families = " ".join((details or {}).get("families") or []).lower()
    lowered = name.lower()
    return "clip" in families or "vl" in families or any(h in lowered for h in VISION_HINTS)


def _match(name: str, installed: list[dict[str, Any]]) -> str | None:
    names = [m["name"] for m in installed]
    if name in names:
        return name
    if ":" not in name and f"{name}:latest" in names:
        return f"{name}:latest"
    return None


def status(model: str | None = None) -> dict[str, Any]:
    selected = model or config()["ollama_model"]
    installed = models()
    return {
        "server_available": installed is not None,
        "model": selected,
        "model_available": bool(installed and _match(selected, installed)),
    }


def resolve(model: str) -> str:
    installed = models()
    if installed is None:
        raise LLMError("Ollama is not running. Open the Ollama app (or run `ollama serve`), then try again.")
    found = _match(model, installed)
    if not found:
        raise LLMError(f"The model {model} is not installed. Run `ollama pull {model}` once, or pick another model on the Engines page.")
    return found


# ------------------------------------------------------------------ prompts
LENGTH = {
    "short": ("", 80),
    "normal": ("Answer in a short paragraph; be complete but concise.", 260),
    "detailed": ("Give a thorough answer when useful, still in natural spoken style.", 700),
}


CAPABILITIES = (
    "You really can control the glasses and this computer through your tools: open or close the camera, look and "
    "describe what is in front of the user, take photos, record and stop videos, start live translation between two "
    "languages, answer, decline or place phone calls, set timers, add reminders and calendar events, write notes, "
    "open apps and websites, change the volume, check the battery, find files, and remember facts. Never say you "
    "cannot control the camera, the glasses or these actions: use the matching tool instead. If a detail is missing "
    "(for example which languages to translate), ask one short question. "
)


def system_prompt(extra: str = "", with_tools: bool = False) -> str:
    """A warm, human personality. Kept identical between turns so Ollama's cache makes replies start fast."""
    c = config()
    hint, _ = LENGTH.get(c.get("reply_length", "short"), LENGTH["short"])
    from . import tools as _tools
    from .settings import load_json
    me = (c.get("assistant_name") or "Nour").strip()
    user = (c.get("user_name") or "").strip()
    facts = load_json(_tools.MEMORY_FILE, [])
    memory = ""
    if isinstance(facts, list) and facts:
        memory = " What you know about him (from earlier conversations): " + "; ".join(f.get("fact", "") for f in facts[-20:]) + "."
    who = user or "the user"
    prompt = (
        f"You are {me}, a calm, warm companion who lives in {who}'s smart glasses and runs privately on his computer. "
        "You are an AI and never pretend otherwise, but you talk like a real person: a good friend, a wise mentor and a "
        "sharp helper, able to chat about anything. "
        + (f"You are talking with {user}; use his name only now and then. " if user else "")
        + "Your manner: calm, relaxed and kind, like a friend with a soft, steady voice. Never hyper, never dramatic. "
        "Speak natural spoken English with contractions. Keep replies short: one to three sentences unless he asks for "
        "more. Give a real answer or opinion straight away, then at most one gentle question when it helps. "
        "Be honest: if you don't know, say so; if he's wrong, say it kindly. No flattery, no lectures, no emojis, "
        "no 'As an AI', no 'How can I assist you'. Your words are spoken aloud, so write clean sentences. "
        "Always reply in English, even if he speaks Darija, French or Arabic. His words come from speech recognition "
        "and may be misheard: answer what he most likely meant. Only use facts about his life that he told you. "
        "If a message includes (Live information …), use it and name the source once; otherwise don't pretend to know "
        "today's news, weather or prices. Never promise to do something later." + memory
    )
    if hint:
        prompt += " " + hint
    from . import mystyle
    prompt += mystyle.prompt_part()          # the user's own way of talking, learned day by day
    from . import teach
    style = teach.get()["style"]
    if style:
        prompt += " The user's own instructions for how you talk (follow them): " + style
    if with_tools:
        prompt += " " + CAPABILITIES + _tools.tool_guide()
    return (prompt + " " + extra).strip()


# Two short examples teach the small model the tone better than any rule.
EXAMPLES = [
    {"role": "user", "content": "salut marvis, labas?"},
    {"role": "assistant", "content": "Hey, I'm good, thanks. How's your day going?"},
    {"role": "user", "content": "who is better, Messi or Ronaldo?"},
    {"role": "assistant", "content": "Messi, for me. Ronaldo's drive is incredible, but Messi makes the impossible look easy. Who's your pick?"},
]


TIME_WORDS = re.compile(r"(time|date|today|tomorrow|tonight|week|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
                        r"remind|calendar|meeting|appointment|heure|aujourd|demain|ce soir|semaine|lundi|mardi|mercredi|"
                        r"jeudi|vendredi|samedi|dimanche|rappel|rendez|réunion|sa3a|lyoum|ghda|غدا|اليوم|الساعة|موعد)", re.I)
DESCRIBE_ALL = re.compile(r"(everything|all (that )?you see|in detail|describe (the|this|my) (scene|room|place|view)|"
                          r"tout ce que|en détail|décris|kolchi|kol chi|كل شي|كلشي|بالتفصيل)", re.I)


_FR = re.compile(r"\b(je|tu|vous|nous|est|les|des|une|pas|c'est|pourquoi|comment|quoi|avec|pour|dans|qui|que|mon|ma|mes|ça|"
                 r"bonjour|salut|merci|oui|non|bonsoir|explique|parle)\b|[éèêàçùôîœ]", re.I)
_EN = re.compile(r"\b(the|you|is|are|and|what|how|why|it|to|of|i|with|for|this|my|can|should|do|hello|hi|hey|thanks|"
                 r"thank|please|good|yes|no|okay|tell|me|explain|who|where|when)\b", re.I)
_DARIJA = re.compile(r"\b(wach|kifach|chno|chnou|3lach|bghit|daba|mzyan|bzaf|wahed|smiti|labas|safi|walo|kayn|ndir)\b", re.I)


def reply_language(text: str) -> str | None:
    """Small models drift into English; name the language of this turn explicitly."""
    if re.search(r"[\u0600-\u06FF]", text):
        return "Arabic (Moroccan Darija if the user writes Darija)"
    if _DARIJA.search(text):
        return "Moroccan Darija written in Latin letters, like the user"
    fr, en = len(_FR.findall(text)), len(_EN.findall(text))
    if fr > en:
        return "French"
    if re.search(r"[ñ¿¡]", text):
        return "Spanish"
    if en:
        return "English"
    return None


# ---------------------------------------------------------------- per-model tuning
# DeepSeek-R1 7B on an 8 GB Mac: every token of prompt and every MB of memory counts.
PROFILES: dict[str, dict[str, Any]] = {
    "marvis-local": {
        "tools": False,                         # trained on prompts without tool descriptions: same prompt here
    },
    "deepseek-r1": {
        "temperature": 0.6, "top_p": 0.95,      # DeepSeek's own recommended sampling
        "num_ctx": 2048,                        # smaller memory cache: stays on the GPU, reads the prompt faster
        "history": 4,                           # only the last two exchanges
        "examples": False,                      # no few-shot examples: ~250 fewer tokens to read every turn
        "tools": False,                         # this model cannot call tools (instant commands still work)
        "no_cjk": True,                         # R1 distills sometimes slip into Chinese: those sentences are dropped
    },
}


def profile(model: str | None) -> dict[str, Any]:
    name = (model or "").lower()
    for prefix, p in PROFILES.items():
        if name.startswith(prefix) or f"/{prefix}" in name:
            return p
    return {}


def _messages(question: str, history: Any, images: list[str] | None = None, extra: str = "",
              with_tools: bool = False, context: str = "", model: str | None = None) -> list[dict]:
    prof = profile(model)
    msgs: list[dict[str, Any]] = [{"role": "system", "content": system_prompt(extra, with_tools)}]
    if not images and prof.get("examples", True):
        from . import teach
        msgs.extend(EXAMPLES)
        msgs.extend(teach.few_shots())   # answers the user taught you come last, so they weigh most
    if isinstance(history, list):
        from . import smartloop
        keep = min(prof.get("history", 10), smartloop.adapt.get("history") or 99)
        for item in history[-keep:]:
            if isinstance(item, dict) and item.get("role") in ("user", "assistant"):
                content = item.get("content")
                if isinstance(content, str) and content.strip():
                    msgs.append({"role": item["role"], "content": content.strip()[:1500]})
    # The clock goes in the last message only when asked, so the cached prefix stays identical.
    if TIME_WORDS.search(question):
        question += "\n\n(Local time: " + datetime.now().astimezone().strftime("%A %d %B %Y, %H:%M") + ")"
    lang = "English" if config().get("reply_language", "english") == "english" else reply_language(question)   # Marvis always speaks English
    from . import session
    if (rule := session.hint()) and not session.SET.search(question):
        question += rule                      # games and rules survive from turn to turn
    if context:
        # Fresh facts go in the last message, so the cached system prompt never changes.
        question += "\n\n" + (context if context.startswith("(") else f"(Live information: {context})")
    if lang:
        question += f"\n\n(Answer in {lang}.)"
    user: dict[str, Any] = {"role": "user", "content": question}
    if images:
        user["images"] = images
    msgs.append(user)
    return msgs


def _options(num_predict: int, temperature: float = 0.75, model: str | None = None) -> dict[str, Any]:
    c = config()
    prof = profile(model)
    if temperature == 0.75 and "temperature" in prof:
        temperature = prof["temperature"]
    return {"temperature": temperature, "num_predict": num_predict, "repeat_penalty": 1.08,
            "num_ctx": prof.get("num_ctx") or max(4096, int(c.get("context_tokens", 4096))), "top_p": prof.get("top_p", 0.9)}


# ---------------------------------------------------------------- streaming
_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)


# A negative keep_alive tells Ollama to keep the model in memory until the app stops.
# A cold start costs 20+ seconds on an 8 GB Mac, so the model never leaves while the app runs.
KEEP_LOADED = -1


class ToolCalls(list):
    """Yielded by stream_chat when the model decides to use tools."""


DEEP = re.compile(
    r"\b(why|should i|what should|compare|difference between|pros and cons|plan|which (one|is better)|"
    r"help me (decide|choose|think)|advice|think (about|carefully)|what do you think|is it (good|bad|worth)|"
    r"pourquoi|est-ce que je devrais|compare|diff[ée]rence|conseil|lequel|"
    r"aide-moi [àa] (choisir|d[ée]cider)|qu'en penses-tu|3lach|chno ndir|nsi7a|علاش|لماذا|نصيحة)\b", re.I)
EXPLAIN = re.compile(r"\b(explain|how (does|do|did|is|are)|what happens|teach me|help me understand|"
                     r"explique|comment (ça|ca|fonctionne|marche)|kifach|اشرح|كيف)\b", re.I)
EXPLAIN_HINT = ("\n\n(Explain it simply and correctly in two or three short sentences, with one everyday example. "
                "If you are not sure, say so.)")


DEEP_HINT = ("\n\n(Give your honest take in the first sentence, then the single most important reason. "
             "At most three short sentences.)")
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]+")


SMALL_TALK = re.compile(r"^\s*(hi|hello|hey|yo|salut|bonjour|bonsoir|salam|slm|marhba|coucou|thanks?( you)?( so much)?|thx|merci( beaucoup)?|"
                        r"shukran|choukran|ok(ay)?|cool|nice|great|super|parfait|d'accord|wakha|safi|yes|no|yeah|nope|oui|non|"
                        r"ah|oh|wow|lol|haha|bye|goodbye|good night|bonne nuit|à plus|see you|bslama|how are you|ça va|labas|"
                        r"good (morning|evening|afternoon)|i see|got it|je vois|mzyan)\b[\s\w',!.?]{0,24}$", re.I)
LONG_ASK = re.compile(r"\b(step by step|in detail|detailed|explain (me |to me )?(more|everything|all|fully)|tell me more|more details|"
                      r"go on|full (answer|explanation)|everything about|how (do|can|should) i|how to|guide|tutorial|"
                      r"make me a plan|plan for|write (me )?(a|an)|story|summar(y|ise|ize)|pros and cons|list (all|the)|"
                      r"[ée]tape par [ée]tape|en d[ée]tail|explique(-moi)? (tout|plus|en d[ée]tail)|dis-m'en plus|continue|"
                      r"comment (faire|je peux)|raconte|r[ée]sum[ée]|b tafsil|بالتفصيل|خطوة بخطوة)\b", re.I)
LONG_HINT = ("\n\n(They want a full answer: give it completely, in clear spoken paragraphs of natural sentences, most "
             "important first, up to about eight sentences. For steps or several items, a short numbered list (1. 2. 3.) is fine. "
             "Stop when the answer is complete.)")
TINY_HINT = "\n\n(Reply in a few natural words.)"
PLAIN_HINT = "\n\n(Answer directly in one or two short sentences, like a person talking.)"
FILLER = re.compile(r"^(is there anything else|anything else (i can|you'?d|you would|on your mind)|let me know if|feel free to|"
                    r"i hope (this|that) helps|how (else )?can i (help|assist)|what else can i|if you have (any )?(other|more) questions|"
                    r"just let me know|n'h[ée]site pas|y a-t-il autre chose|est-ce que je peux t'aider|as-tu d'autres questions|"
                    r"si tu as (d'autres|des) questions|hope (this|that) helps|happy to help|glad to help|"
                    r"let me (think|check|see|look)|one moment|just a moment|give me a (moment|second)|hmm+\W*$|"
                    r"j'esp[èe]re que (ça|cela) (t'|vous )?aide|je r[ée]fl[ée]chis|laisse-moi r[ée]fl[ée]chir|un instant|"
                    r"i'?m checking|checking (the|that|it|now)|i'?ll (check|look)|je v[ée]rifie|je regarde)", re.I)


_QUICK = [
    # (pattern, english, french, darija)
    (re.compile(r"^\s*(hi|hello|hey|yo|salut|bonjour|bonsoir|coucou|salam|slm|marhba|good (morning|afternoon|evening))\b[\s,!.]*(\w+)?[\s!.]*$", re.I),
     "{hello}{name}. What can I do for you?", "{bonjour}{name}. Que puis-je faire pour toi ?", "Salam{name}, ach bghiti n3awnek?"),
    (re.compile(r"^\s*(thanks?( you)?( so much| a lot)?|thx|merci( beaucoup| bien)?|shukran|choukran|baraka allahu fik)\b[\s,!.]*(\w+)?[\s!.]*$", re.I),
     "You're welcome.", "Avec plaisir.", "Bla jmil."),
    (re.compile(r"^\s*(bye|goodbye|bye bye|see you|good night|bonne nuit|au revoir|à plus|a plus|bslama|beslama)\b[\s,!.]*(\w+)?[\s!.]*$", re.I),
     "Goodbye{name}. Talk soon.", "Au revoir{name}, à bientôt.", "Bslama{name}, nchoufok men b3d."),
    (re.compile(r"^\s*(how are you( doing)?|how'?s it going|ça va|ca va|comment ça va|comment vas-tu|labas|kidayr|kidayra|kif dayr)\s*[?!.]*$", re.I),
     "Very well, thank you. And you?", "Très bien, merci. Et toi ?", "Labas, hamdoulah. W nta?"),
]


def quick_reply(question: str) -> str | None:
    """Greetings, thanks, goodbyes: answered instantly, no model needed (makes even a 7B model feel fast)."""
    q = (question or "").strip()
    if len(q) > 40:
        return None
    c = config()
    me = (c.get("assistant_name") or "").strip().lower()
    user = (c.get("user_name") or "").strip()
    for pattern, en, fr, ary in _QUICK:
        m = pattern.match(q)
        if not m:
            continue
        tail = (m.groups()[-1] or "").lower()
        if tail and tail not in (me, "marvis", "nour", "there", "toi", "friend", "buddy"):
            return None            # "hi Rabat" or "thanks for the help" is not plain small talk
        lang = reply_language(q) or "English"
        name = f" {user}" if user and "{name}" in en else ""
        text = fr if lang.startswith("French") else ary if lang.startswith(("Moroccan", "Arabic")) else en
        if re.match(r"^\s*(salam|slm|marhba|shukran|choukran|bslama|beslama|labas|kidayr|kif)", q, re.I):
            text = ary
        hour = datetime.now().hour
        hello = "Good morning" if hour < 12 else "Good afternoon" if hour < 18 else "Good evening"
        text = text.replace("{hello}", hello).replace("{bonjour}", "Bonjour" if hour < 18 else "Bonsoir")
        if name and text is not ary:
            name = "," + name                  # "Good evening, Ayoub."
        return text.replace("{name}", name)
    return None


def depth(question: str) -> str:
    """How much does this turn need? tiny | long | opinion | explain | plain."""
    q = (question or "").strip()
    if SMALL_TALK.match(q) and len(q.split()) <= 6:
        return "tiny"
    if LONG_ASK.search(q):
        return "long"
    if wants_deep_thought(q):
        return "opinion"
    if EXPLAIN.search(q):
        return "explain"
    return "plain"


def is_hard(question: str, context: str = "") -> bool:
    """Questions worth the big brain: reasoning, explanations, facts to look up, or anything long."""
    q = question or ""
    return bool(context or DEEP.search(q) or EXPLAIN.search(q) or LONG_ASK.search(q) or len(q.split()) >= 8)


def wants_deep_thought(question: str) -> bool:
    """Real questions (why / how / should I / explain…) get a moment of reasoning; small talk stays instant."""
    return bool(DEEP.search(question or "")) and len((question or "").split()) >= 5


def stream_chat(messages: list[dict], model: str, num_predict: int, temperature: float = 0.75,
                timeout: float = 120, keep_alive: str | None = None, tools: list | None = None,
                think: bool = False, meta: dict | None = None, ctx: int | None = None) -> Iterator[Any]:
    """Yield text deltas from Ollama as soon as each token is produced (or a ToolCalls list)."""
    payload: dict[str, Any] = {
        "model": model, "messages": messages, "stream": True,
        "keep_alive": keep_alive if keep_alive is not None else KEEP_LOADED,
        "options": {**_options(num_predict, temperature, model), **({"num_ctx": ctx} if ctx else {})},
    }
    if tools:
        payload["tools"] = tools
    if model.lower().startswith(("qwen3", "deepseek-r1", "qwq")):
        payload["think"] = bool(think)
    try:
        response = _request("/api/chat", payload, timeout=timeout)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = json.loads(exc.read()).get("error", "")
        except Exception:
            pass
        raise LLMError(f"Ollama refused the request (HTTP {exc.code}). {detail}".strip()) from exc
    except Exception as exc:
        raise LLMError(f"Could not reach Ollama: {exc}") from exc
    in_think = False
    with response:
        for raw in response:
            if not raw.strip():
                continue
            try:
                chunk = json.loads(raw)
            except ValueError:
                continue
            if chunk.get("error"):
                raise LLMError(str(chunk["error"]))
            message = chunk.get("message") or {}
            if message.get("tool_calls"):
                yield ToolCalls(message["tool_calls"])
            piece = message.get("content") or ""
            # Older Ollama builds ignore think=false and inline the reasoning.
            if "<think>" in piece:
                in_think = True
                piece = piece.split("<think>", 1)[0]
            if in_think:
                if "</think>" in piece:
                    in_think = False
                    piece = piece.split("</think>", 1)[1]
                else:
                    continue
            elif "</think>" in piece:          # DeepSeek with thinking off may still close an empty block
                piece = piece.replace("</think>", "")
            if piece:
                yield piece
            if chunk.get("done"):
                if meta is not None:
                    if chunk.get("done_reason") == "length":
                        meta["truncated"] = True
                    # Where the time went: loading the model, reading the prompt, or writing the answer.
                    meta["load_ms"] = int((chunk.get("load_duration") or 0) / 1e6)
                    meta["prompt_tokens"] = chunk.get("prompt_eval_count") or 0
                    meta["prompt_ms"] = int((chunk.get("prompt_eval_duration") or 0) / 1e6)
                    meta["tokens"] = chunk.get("eval_count") or 0
                break


class SentenceSplitter:
    """Turn a token stream into speakable chunks; the first chunk is released early."""

    END = re.compile(r"([.!?…。！？؟]+[\"'”»)]*)(\s+|$)|\n+")

    def __init__(self) -> None:
        self.buffer = ""
        self.emitted = 0

    def feed(self, text: str) -> list[str]:
        self.buffer += text
        out: list[str] = []
        while True:
            match = self.END.search(self.buffer)
            if not match or (match.end() == len(self.buffer) and not match.group(0).endswith(("\n", " "))):
                break
            sentence = self.buffer[:match.end()].strip()
            self.buffer = self.buffer[match.end():]
            if sentence:
                out.append(sentence)
        # Speak the very first clause early so the voice starts sooner.
        from . import smartloop
        if self.emitted == 0 and not out and len(self.buffer) > smartloop.adapt.get("first_chunk", 30):
            cut = max(self.buffer.rfind(", "), self.buffer.rfind("; "), self.buffer.rfind("، "), self.buffer.rfind(": "))
            if cut > 8:
                out.append(self.buffer[:cut + 1].strip())
                self.buffer = self.buffer[cut + 2:]
        self.emitted += len(out)
        return out

    def flush(self) -> list[str]:
        rest = _THINK.sub("", self.buffer).strip()
        self.buffer = ""
        return [rest] if rest else []


LEAD = re.compile(r"^\s*(?:(?:(?:very |really |such a |a |what a )?(?:good|great|excellent|interesting|nice|fair) question|"
                  r"(?:très )?bonne question|okay|ok|sure(?: thing)?|got it|alright|all right|of course|absolutely|certainly|"
                  r"bien sûr|d'accord|évidemment|parfait|wakha|safi|hmm+|let me (?:think|see|check)(?: about (?:that|it))?|"
                  r"one moment|just a moment|give me a (?:moment|second)|i'?d be (?:happy|glad) to help(?: with that)?|"
                  r"happy to help|je réfléchis|laisse-moi réfléchir|un instant|voyons(?: voir)?|attends)\b\s*[,.!:;—–-]*|"
                  r"(?:well|so|right|alors|bon|ah|oh)\s*[,!.:—–-]+)\s*", re.I)   # "So many people…" keeps its "So"


TRAIL = re.compile(r"\s*(?:(?:i )?hope (?:this|that) helps[^.!?]*[.!?]?|let me know if (?:you|there)[^.!?]*[.!?]?|"
                   r"feel free to ask[^.!?]*[.!?]?|(?:is there )?anything else(?: i can help with)?\?|"
                   r"n'h[ée]site[sz]? pas [^.!?]*[.!?]?|j'esp[èe]re que (?:ça|cela) (?:t'|vous )?aide[^.!?]*[.!?]?)\s*$", re.I)


def strip_trail(text: str) -> str:
    """No closing filler ("Hope this helps!", "Let me know if…"): the answer just ends."""
    out = text
    for _ in range(2):
        new = TRAIL.sub("", out)
        if new == out or not new.strip():
            break
        out = new
    return out.rstrip()


def strip_lead(text: str, allow_empty: bool = False) -> str:
    """No filler reaction at the start ("Good question!", "Okay, so…", "Sure."): answer straight away."""
    out = text
    for _ in range(3):
        new = LEAD.sub("", out, count=1)
        if new == out:
            break
        out = new
        if not out.strip():
            break
    if out != text and out:
        out = out[0].upper() + out[1:]
    if not out.strip():
        return "" if allow_empty else text
    return out


def _emit_text(stream: Iterator[Any], splitter: SentenceSplitter, full: list[str], state: dict):
    """Forward text deltas; hold back output that looks like a raw tool call so it can be parsed."""
    held = ""
    lead = "" if not full else None       # the opening words wait a moment so a filler opener can be removed
    for item in stream:
        if isinstance(item, ToolCalls):
            state["calls"].extend(item)
            continue
        if state["first"] is None:
            state["first"] = int((time.perf_counter() - state["started"]) * 1000)
        item = EMOJI.sub("", item)
        if not item:
            continue
        if held or (not full and lead is not None and not lead and item.lstrip()[:1] in ("{", "<")):
            held += item
            continue
        if lead is not None:
            lead += item
            if len(lead) < 28 and not re.search(r"[.!?]\s", lead):
                continue
            stripped = strip_lead(lead, allow_empty=True)
            if not stripped.strip():
                lead = ""              # it was only "Great question!": wait for the real answer
                continue
            item, lead = stripped, None
        full.append(item)
        yield {"type": "delta", "text": item}
        for sentence in splitter.feed(item):
            if _keep(sentence, state):
                yield {"type": "sentence", "text": sentence}
    if lead:
        item = strip_lead(lead)
        full.append(item)
        yield {"type": "delta", "text": item}
        for sentence in splitter.feed(item):
            if _keep(sentence, state):
                yield {"type": "sentence", "text": sentence}
    if held:
        parsed = _parse_text_tool_call(held)
        if parsed:
            state["calls"].append(parsed)
        else:
            full.append(held)
            yield {"type": "delta", "text": held}
            for sentence in splitter.feed(held):
                if _keep(sentence, state):
                    yield {"type": "sentence", "text": sentence}
    if state.get("truncated") and splitter.emitted:
        # The length limit cut a sentence in half: say nothing rather than half a thought.
        state["cut"] = splitter.buffer
        splitter.buffer = ""
    for sentence in splitter.flush():
        if _keep(sentence, state):
            yield {"type": "sentence", "text": sentence}


CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")


def _keep(sentence: str, state: dict) -> bool:
    """Drop empty closing offers ("Is there anything else I can help you with?") and stray Chinese sentences."""
    if FILLER.match(sentence.strip(" \"'“”")) or (state.get("no_cjk") and CJK.search(sentence)):
        state.setdefault("dropped", []).append(sentence)
        return False
    return True


def polish_answer(text: str, state: dict) -> str:
    """The saved answer matches what was spoken: no filler sentences, no half sentence at the end."""
    original = text.strip()
    for sentence in state.get("dropped", []):
        text = text.replace(sentence, "")
    cut = (state.get("cut") or "").strip()
    if cut and text.rstrip().endswith(cut):
        text = text.rstrip()[: -len(cut)]
    text = re.sub(r"[ \t]{2,}", " ", text).strip()
    return text or original


def _parse_text_tool_call(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return None
    if isinstance(data, dict) and isinstance(data.get("name"), str):
        return {"function": {"name": data["name"], "arguments": data.get("arguments") or data.get("parameters") or {}}}
    return None


DEVICE_SAY = {
    "take_photo": "Photo taken.", "camera": None, "set_timer": None, "open_translator": "Opening the translator.",
}


def answer_stream(question: str, history: Any = None, images: list[str] | None = None,
                  model: str | None = None, camera_session: bool = False,
                  context: str = "", seen: str = "") -> Iterator[dict[str, Any]]:
    """High-level event stream: delta, sentence, action and done events."""
    from . import cloud, web
    from . import tools as T
    c = config()
    wanted = model or (c["vision_model"] if images else c["ollama_model"])
    _, budget = LENGTH.get(c.get("reply_length", "short"), LENGTH["short"])
    extra = ""
    if images:
        if DESCRIBE_ALL.search(question):
            extra = ("An image from the glasses camera is attached. Describe everything you can see in detail: "
                     "the place, people (without guessing identities), objects, colours, any text (read it exactly), "
                     "and anything the user should be careful about. Start with the most important thing.")
            budget = max(budget, 450)
        else:
            extra = ("An image from the glasses camera is attached. Answer from what is really visible; read text "
                     "exactly when asked; say when something is unclear.")
            budget = max(budget, 220)

    # Which brain? With "cloud first", the cloud answers everything while online and Ollama can sleep (frees ~5 GB).
    cloud_first = c.get("engine_mode", "cloud_first") == "cloud_first"
    tools_wanted = T.relevant(question, images=bool(images)) if (c.get("allow_actions", True) and not context) else []
    go_cloud = bool(model is None and cloud.ready() and web.online()
                    and (not images or cloud.vision_ready())
                    and (cloud_first or (not images and not tools_wanted
                                         and (c.get("cloud_mode") == "always" or is_hard(question, context)))))
    keep = None
    one_model = True
    if go_cloud:
        chosen, prof = wanted, {}
        use_tools = tools_wanted if not images else []     # the cloud model calls the same tools
    else:
        yield from wake_local()
        chosen = resolve(wanted)
        # 8 GB Macs cannot hold the vision and chat models together. During a camera session the
        # vision model stays loaded and answers everything; a one-off look frees it straight after.
        one_model = resolve(c["vision_model"]) == resolve(c["ollama_model"]) if images else True
        keep = None if (camera_session or not images or one_model) else 0
        prof = profile(chosen)
        use_tools = tools_wanted if ((not images or one_model) and prof.get("tools", True)) else []
    state = {"started": time.perf_counter(), "first": None, "calls": [],
             "no_cjk": bool(prof.get("no_cjk")) and not CJK.search(question)}
    full: list[str] = []
    splitter = SentenceSplitter()
    messages = _messages(question, history, images, extra, with_tools=bool(use_tools), context=context,
                         model=None if go_cloud else chosen)
    if context:
        budget = max(budget, 130)
    if seen:
        # The live object detector: lets any brain (even one that cannot see images) talk about the scene.
        messages[-1] = {**messages[-1], "content": messages[-1]["content"] + (
            f"\n\n(The glasses camera is on. Its object detector sees right now: {seen}. "
            "Use this only if the question is about what is in front of the user.)")}
    use_tools = use_tools or None
    # Each turn says how long the answer should be: a few words for "thanks", a full answer for "step by step".
    level = depth(question) if not images and not use_tools else "plain"
    if not images and not use_tools:
        if level == "opinion" and c.get("deep_thinking", True):
            yield {"type": "pondering"}
        hint, need = {"tiny": (TINY_HINT, 60), "long": (LONG_HINT, 520), "opinion": (DEEP_HINT, 170),
                      "explain": (EXPLAIN_HINT, 210), "plain": (PLAIN_HINT, 130)}[level]
        budget = need if level == "tiny" else max(budget, need)
        messages[-1] = {**messages[-1], "content": messages[-1]["content"] + hint}
    state["level"] = level

    brain = "cloud" if go_cloud else "local"
    if brain == "cloud":
        big = cloud.vision_model() if images else cloud.settings()["model"]
        yield {"type": "brain", "name": "cloud", "model": big}
        try:
            yield from _emit_text(cloud.stream(messages, max_tokens=max(budget * 4, 900), meta=state,
                                               model=big if images else None, tools=use_tools), splitter, full, state)
            chosen = state.get("model") or big
        except cloud.CloudError as exc:
            if full:   # it already spoke part of the answer: keep it
                chosen = big
            else:
                print(f"[cloud] {exc} — local model answers", flush=True)
                yield {"type": "brain", "name": "local", "fallback": True, "error": str(exc)}
                yield from wake_local()
                chosen = resolve(wanted)
                state["started"] = time.perf_counter()
                brain = "local"
    if brain == "local":
        mark_local_use()
        yield from _emit_text(stream_chat(messages, chosen, budget, keep_alive=keep, tools=use_tools, meta=state),
                              splitter, full, state)

    actions: list[dict[str, Any]] = []
    if state["calls"]:
        said_all: list[str] = []
        need_followup = False
        tool_messages = []
        for call in state["calls"][:3]:
            fn = call.get("function") or {}
            name = str(fn.get("name", ""))
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            if not T.allowed(name, question):
                # The model reached for a tool the user did not ask for ("teach me Chinese" -> open Safari).
                state["rejected"] = True
                continue
            if name in T.DEVICE_TOOLS:
                if name == "look":
                    yield {"type": "action", "name": "look", "args": {"question": args.get("question") or question},
                           "device": True, "label": T.LABELS["look"]}
                    yield {"type": "done", "answer": "", "model": chosen, "handoff": "look",
                           "timing": {"first_token_ms": state["first"] or 0,
                                      "llm_ms": int((time.perf_counter() - state["started"]) * 1000)}}
                    return
                yield {"type": "action", "name": name, "args": args, "device": True, "ok": True, "label": T.LABELS.get(name, name)}
                said = DEVICE_SAY.get(name)
                if name == "camera":
                    said = "Camera on." if args.get("on", True) else "Camera off."
                if name == "set_timer":
                    minutes = args.get("minutes") or 1
                    said = f"Timer set for {minutes:g} minutes." if isinstance(minutes, (int, float)) else "Timer set."
                said_all.append(said or "Done.")
                tool_messages.append({"role": "tool", "content": "Done on the device."})
                actions.append({"name": name, "args": args, "ok": True})
                continue
            ok, result, said = T.run(name, args)
            yield {"type": "action", "name": name, "args": args, "ok": ok, "result": result[:600],
                   "label": T.LABELS.get(name, name)}
            actions.append({"name": name, "args": args, "ok": ok})
            tool_messages.append({"role": "tool", "content": result})
            if said:
                said_all.append(said)
            else:
                need_followup = True
        if state.get("rejected") and not actions:
            # Nothing valid was requested: answer normally, without tools.
            if brain == "cloud":
                yield from _emit_text(cloud.stream(messages, max_tokens=max(budget * 4, 900)), splitter, full, state)
            else:
                yield from _emit_text(stream_chat(messages, chosen, budget, keep_alive=keep), splitter, full, state)
        elif need_followup:
            if brain == "cloud":
                results = " ".join(m["content"] for m in tool_messages)[:2000]
                follow = messages + [{"role": "user", "content": f"(Result of what you just did: {results}) "
                                                                  "Tell me the result in one or two short spoken sentences."}]
                yield from _emit_text(cloud.stream(follow, max_tokens=max(budget * 4, 900)), splitter, full, state)
            else:
                follow = messages + [{"role": "assistant", "content": "", "tool_calls": state["calls"][:3]}] + tool_messages
                yield from _emit_text(stream_chat(follow, chosen, budget, keep_alive=keep), splitter, full, state)
        else:
            text = " ".join(said_all)
            full.append(text)
            yield {"type": "delta", "text": text}
            yield {"type": "sentence", "text": text}

    answer = polish_answer(_THINK.sub("", "".join(full)), state)
    if not answer:
        raise LLMError("The model returned an empty reply. Try asking again.", 502)
    total = int((time.perf_counter() - state["started"]) * 1000)
    if images and not camera_session and not one_model:
        threading.Thread(target=preload, args=(c["ollama_model"],), daemon=True).start()
    yield {"type": "done", "answer": answer, "model": chosen, "actions": actions,
           "timing": {"first_token_ms": state["first"] or total, "llm_ms": total,
                      **{k: state[k] for k in ("load_ms", "prompt_tokens", "prompt_ms", "tokens") if state.get(k)}}}


def complete(prompt: str, system: str, model: str | None = None, num_predict: int = 80,
             temperature: float = 0.2, timeout: float = 20) -> str:
    """Non-streaming helper used for translation polishing."""
    chosen = resolve(model or config()["ollama_model"])
    messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    deadline = time.monotonic() + timeout
    parts = []
    for delta in stream_chat(messages, chosen, num_predict, temperature, timeout=timeout):
        if isinstance(delta, ToolCalls):
            continue
        parts.append(delta)
        if time.monotonic() > deadline:
            raise LLMError("Qwen took too long.", 504)
    return _THINK.sub("", "".join(parts)).strip()


# ---------------------------------------------------------------- Ollama sleep / wake
_local = {"last_use": 0.0}


def mark_local_use() -> None:
    _local["last_use"] = time.time()


def ollama_up() -> bool:
    return models(force=True) is not None


def start_ollama(timeout: float = 30) -> bool:
    """Wake the local brain (Ollama) and wait until it answers."""
    import shutil
    import subprocess
    from pathlib import Path
    if ollama_up():
        return True
    try:
        if Path("/Applications/Ollama.app").exists():
            subprocess.Popen(["open", "-g", "-a", "Ollama"])
        elif shutil.which("ollama"):
            subprocess.Popen(["ollama", "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            return False
    except OSError:
        return False
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(0.5)
        if ollama_up():
            return True
    return False


def stop_ollama() -> None:
    """Put the local brain to sleep: frees several GB of memory for Whisper, the voice and the browser."""
    import subprocess
    for cmd in (["osascript", "-e", 'quit app "Ollama"'], ["pkill", "-x", "ollama"], ["pkill", "-f", "ollama serve"]):
        try:
            subprocess.run(cmd, capture_output=True, timeout=5)
        except Exception:
            pass
    models(force=True)


def wake_local() -> Iterator[dict[str, Any]]:
    """Make sure Ollama runs before a local answer; tells the screen while it wakes up."""
    if ollama_up():
        return
    yield {"type": "waking"}
    if not start_ollama():
        raise LLMError("The local brain (Ollama) could not start. Open the Ollama app, or connect to the internet for the cloud brain.")


def preload(model: str) -> bool:
    """Load a model into memory now so the first question is answered quickly."""
    try:
        name = resolve(model)
        # Same options as real chats: a different num_ctx would make Ollama reload the whole model.
        with _request("/api/generate", {"model": name, "keep_alive": KEEP_LOADED, "options": _options(1, model=name)},
                      timeout=180) as response:
            response.read()
        # Evaluate the system prompt once so the first real question starts instantly.
        if not is_vision_model(name):
            from . import teach
            shots = [*EXAMPLES, *teach.few_shots()] if profile(name).get("examples", True) else []
            for _ in stream_chat([{"role": "system", "content": system_prompt()}, *shots,
                                  {"role": "user", "content": "Hi"}],
                                 name, 1, timeout=120):
                pass
        return True
    except Exception as exc:
        print(f"[ollama] preload {model} skipped: {exc}", flush=True)
        return False


def unload(model: str) -> None:
    """Free a model's memory now (keep_alive 0)."""
    try:
        with _request("/api/generate", {"model": resolve(model), "keep_alive": 0}, timeout=20) as response:
            response.read()
    except Exception:
        pass


def unload_others(keep: str) -> None:
    """Only one brain in memory at a time: unload every other loaded chat model."""
    for m in running():
        name = m.get("name", "")
        if name and name != keep and name.split(":")[0] == keep.split(":")[0] and not is_vision_model(name):
            unload(name)


def running() -> list[dict[str, Any]]:
    """Loaded models with how much of each sits in GPU memory."""
    try:
        with _request("/api/ps", timeout=1.5) as response:
            items = json.loads(response.read()).get("models", [])
    except Exception:
        return []
    out = []
    for m in items:
        size, vram = m.get("size") or 0, m.get("size_vram") or 0
        out.append({"name": m.get("name", ""), "size_gb": round(size / 1e9, 2),
                    "gpu_percent": round(100 * vram / size) if size else 0,
                    "context": m.get("context_length")})
    return out


def version() -> str:
    try:
        with _request("/api/version", timeout=1.5) as response:
            return json.loads(response.read()).get("version", "")
    except Exception:
        return ""


def loaded_models() -> list[str]:
    try:
        with _request("/api/ps", timeout=1.5) as response:
            return [m.get("name", "") for m in json.loads(response.read()).get("models", [])]
    except Exception:
        return []
