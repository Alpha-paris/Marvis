"""Paths, user configuration and small JSON stores for the companion."""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

APP_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = APP_ROOT.parent
WEB = APP_ROOT / "web"
DATA = Path(os.environ.get("AI_GLASSES_DATA", APP_ROOT / "data")).expanduser()
DATA.mkdir(parents=True, exist_ok=True)

CONFIG_FILE = DATA / "config.json"
HISTORY_FILE = DATA / "history.json"
AUTOMATIONS_FILE = DATA / "automations.json"

# Ollama always runs on this Mac. The override exists only for automated tests.
OLLAMA_URL = os.environ.get("AI_GLASSES_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")

DEFAULT_CONFIG: dict[str, Any] = {
    "source_language": "en",
    "target_language": "fr",
    "auto_detect": True,
    "voice_enabled": True,
    "voice_name": "default",
    "translation_style": "natural",
    "offline_only": True,
    "glasses_adapter": "generic_bluetooth",
    "whisper_model": str(PROJECT_ROOT / "whisper.cpp/models/ggml-base.bin"),
    "whisper_cli": str(PROJECT_ROOT / "whisper.cpp/build/bin/whisper-cli"),
    "ollama_model": "qwen3.5:2b",
    "vision_model": "qwen3.5:2b",
    "assistant_mode": "local",
    # New speed / behaviour settings
    "tts_engine": "kokoro",         # kokoro = natural neural voice, browser = instant robotic voice, mac = `say`
    "voice_gender": "male",
    "accent_en": "us",              # us | uk
    "voice_speed": 0.95,            # 0.8 slow … 1.3 fast; 0.95 = calm, natural
    "sentence_pause_ms": 300,       # silence between spoken sentences (calm, human rhythm)
    "assistant_name": "Nour",
    "user_name": "",
    "polish_translations": False,   # Qwen rewrites Argos drafts into natural speech (slower)
    "backchannel": True,            # a small human "Mm-hm." right after you stop talking, while the answer gets ready
    "live_captions": False,         # rolling Whisper preview while you talk (slows the final transcription)
    "barge_in": True,               # speaking over the AI stops its reply, like a real conversation
    "ui_sounds": True,
    "deep_thinking": True,          # reason privately for a few seconds on "why / how / should I" questions
    "auto_memory": True,            # remember personal facts mentioned in conversation              # small listening / sent / done sounds
    "allow_actions": True,          # the AI may use tools: notes, reminders, calendar, apps, volume, files…
    "always_look": False,           # True: with the camera on, every question uses the (heavier) vision model
    "reply_length": "short",        # short | normal | detailed
    "keep_alive": "30m",
    "context_tokens": 4096,
    "online_mode": True,            # look up live weather, news, Wikipedia and the web when internet is available
    "learn_online": True,           # keep what was found in data/knowledge.json, reused offline later
    "home_city": "Paris",           # default place for "what's the weather?"
    "cloud_enabled": False,         # optional big brain for hard questions (needs internet + an API key)
    "cloud_provider": "groq",
    "cloud_base_url": "",           # blank = the provider's address
    "cloud_model": "",              # blank = the provider's suggested model
    "cloud_api_key": "",            # stays on this Mac; never sent back to the browser
    "cloud_keys": {},               # one saved key per service (Groq, Gemini…); never sent to the browser
    "cloud_fallback": True,         # if the chosen service fails, try the other saved keys
    "learn_my_voice": True,         # keep clear sentences of the user's voice (on this Mac) so Marvis's voice moves toward it
    "learn_my_style": True,         # learn how the user talks (language mix, expressions) and mirror it
    "elevenlabs_key": "",           # ElevenLabs API key (voice_engine = elevenlabs uses George)
    "elevenlabs_voice": "JBFqnCBsd6RMkjVDRZzb",
    "elevenlabs_model": "eleven_flash_v2_5",
    "voice_engine": "kokoro",       # kokoro = Marvis's fast natural voice · my_voice = the user's own cloned voice (Chatterbox)
    "media_button": True,           # play/pause on Bluetooth glasses or earbuds starts / stops talking
    "stt_language": "auto",         # "en" = he always speaks English: skip language detection (faster)
    "science_library": True,        # arXiv maths & physics abstracts, OEIS sequences, CODATA constants
    "daydream": True,               # while idle, reads his library and writes down his own ideas
    "library_enabled": True,        # offline Wikipedia & co. on the NEURO drive (downloads in the background)
    "auto_reload": True,            # new code: the server restarts itself when nobody is talking
    "auto_light_model": True,       # short of memory: fetch and use the light brain on its own
    "always_listen": True,          # mic on as soon as Marvis opens; he answers every time you speak, never sleeps
    "after_reply": "listen",        # listen = wait for my next question, stop = mic off after each reply
    "listen_seconds": 20,           # how long it waits for the next question before going to sleep
    "home_enabled": True,           # voice control of home devices (Apple Home shortcuts and/or Home Assistant)
    "home_shortcuts_folder": "Marvis",
    "ha_url": "",                   # e.g. http://homeassistant.local:8123
    "ha_token": "",                 # Home Assistant long-lived token; stays on this Mac
    "engine_mode": "cloud_first",   # cloud_first = while online the cloud answers and Ollama sleeps; local = always Ollama
    "cloud_vision_model": "",       # blank = the provider's suggested vision model (camera questions)
    "cloud_research": True,         # with the big brain: search the web first for factual questions
    "voice_profile": "neutral",     # neutral | warm_male | soft_female | calm_educator | friendly_young | deep_narrator
    "studio_voice": True,           # 48 kHz / 24-bit studio finish: clean pauses, crisp consonants, no clicks
    "speaker_mode": False,          # hands-free: Marvis listens for its name without the app open
    "sm_input": "",                 # hands-free microphone (blank = the Mac's default)
    "sm_output": "",                # hands-free speaker (blank = the Mac's default)
    "audio_in_name": "",            # the app's microphone preference (e.g. AirPods)
    "audio_out_name": "",           # the app's speaker preference
    "cloud_mode": "always",          # smart = hard questions only, always = every chat question      # tools + system + history must fit, or Ollama re-reads everything each turn
}

BOOL_KEYS = {"auto_detect", "voice_enabled", "offline_only", "polish_translations", "live_captions", "barge_in", "backchannel", "always_listen", "auto_light_model", "auto_reload", "library_enabled", "daydream", "science_library",
             "allow_actions", "always_look", "ui_sounds", "deep_thinking", "auto_memory",
             "online_mode", "learn_online", "cloud_enabled", "cloud_research", "home_enabled",
             "media_button", "speaker_mode", "studio_voice", "cloud_fallback", "learn_my_voice", "learn_my_style"}
TEXT_KEYS = {
    "source_language": 16, "target_language": 16, "voice_name": 120, "translation_style": 20,
    "glasses_adapter": 40, "whisper_model": 2048, "whisper_cli": 2048, "ollama_model": 120,
    "vision_model": 120, "assistant_mode": 20, "keep_alive": 12, "assistant_name": 30, "user_name": 40, "home_city": 60,
    "cloud_base_url": 300, "cloud_model": 160, "cloud_vision_model": 160, "cloud_api_key": 400,
    "home_shortcuts_folder": 80, "stt_language": 8, "ha_url": 300, "ha_token": 600, "elevenlabs_key": 200, "elevenlabs_voice": 60, "elevenlabs_model": 60,
    "sm_input": 160, "sm_output": 160, "audio_in_name": 160, "audio_out_name": 160,
}
CHOICES = {
    "tts_engine": {"browser", "mac", "kokoro"},
    "voice_gender": {"female", "male"},
    "accent_en": {"us", "uk"},
    "reply_length": {"short", "normal", "detailed"},
    "translation_style": {"natural", "literal", "formal"},
    "cloud_provider": {"groq", "gemini", "cerebras", "openrouter", "huggingface", "openai", "lan", "custom"},
    "cloud_mode": {"smart", "always"},
    "after_reply": {"listen", "stop"},
    "engine_mode": {"cloud_first", "local"},
    "voice_engine": {"kokoro", "my_voice", "elevenlabs"},
    "voice_profile": {"neutral", "warm_male", "soft_female", "calm_educator", "friendly_young", "deep_narrator"},
}

_LOCK = threading.RLock()


def load_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(path: Path, data: Any) -> None:
    """Atomic write: an interrupted save never corrupts the file."""
    with _LOCK:
        tmp_name = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
                tmp_name = tmp.name
                json.dump(data, tmp, ensure_ascii=False, indent=2)
                tmp.write("\n")
            Path(tmp_name).replace(path)
        finally:
            if tmp_name and os.path.exists(tmp_name):
                os.unlink(tmp_name)


_config_cache: dict[str, Any] | None = None
_config_mtime = -1.0


ONE_VOICE = {"tts_engine": "kokoro", "voice_profile": "neutral", "voice_gender": "male", "accent_en": "us"}


def config() -> dict[str, Any]:
    """Return defaults merged with the saved file (cached until the file changes)."""
    global _config_cache, _config_mtime
    with _LOCK:
        try:
            mtime = CONFIG_FILE.stat().st_mtime
        except OSError:
            mtime = 0.0
        if _config_cache is None or mtime != _config_mtime:
            merged = dict(DEFAULT_CONFIG)
            saved = load_json(CONFIG_FILE, {})
            if isinstance(saved, dict):
                merged.update(saved)
            merged.update(ONE_VOICE)      # Marvis has one natural voice; the old voice choices are gone
            _config_cache, _config_mtime = merged, mtime
        return dict(_config_cache)


def validate_update(update: dict[str, Any], language_codes: set[str]) -> tuple[dict[str, Any] | None, str]:
    """Apply a partial update to the current config; return (config, error)."""
    current = config()
    for key, value in update.items():
        if key not in DEFAULT_CONFIG:
            continue
        if key in BOOL_KEYS:
            if not isinstance(value, bool):
                return None, f"{key} must be true or false."
        elif key == "voice_speed":
            if not isinstance(value, (int, float)) or not 0.6 <= float(value) <= 1.6:
                return None, "voice_speed must be between 0.6 and 1.6."
            value = round(float(value), 2)
        elif key == "sentence_pause_ms":
            if not isinstance(value, int) or not 0 <= value <= 1500:
                return None, "sentence_pause_ms must be between 0 and 1500."
        elif key == "listen_seconds":
            if not isinstance(value, int) or not 5 <= value <= 120:
                return None, "listen_seconds must be between 5 and 120."
        elif key == "context_tokens":
            if not isinstance(value, int) or not 512 <= value <= 16384:
                return None, "context_tokens must be between 512 and 16384."
        elif key in CHOICES:
            if value not in CHOICES[key]:
                return None, f"{key} must be one of: {', '.join(sorted(CHOICES[key]))}."
        elif key in TEXT_KEYS:
            if not isinstance(value, str) or len(value) > TEXT_KEYS[key]:
                return None, f"{key} must be text of at most {TEXT_KEYS[key]} characters."
            if key.startswith(("cloud_", "ha_")):
                value = value.strip()
        current[key] = value
    if language_codes:
        for key in ("source_language", "target_language"):
            if current[key] not in language_codes:
                return None, "Choose languages available in the local language packs."
    if current["source_language"] == current["target_language"] and not current["auto_detect"]:
        return None, "Choose different source and target languages."
    return current, ""


def save_config(new_config: dict[str, Any]) -> None:
    global _config_cache
    save_json(CONFIG_FILE, new_config)
    with _LOCK:
        _config_cache = None
