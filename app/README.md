# AI Glasses companion (v2)

Start from the project root with `start_ai_glasses_app.command`, or here with `../.venv/bin/python server.py`, then open <http://127.0.0.1:8765>.

## Code map

| File | Role |
| --- | --- |
| `server.py` | Entry point. |
| `companion/server.py` | HTTP API, NDJSON streaming, warm-up, speed test. |
| `companion/llm.py` | Ollama client: streaming chat, vision, sentence splitter, model list, preload. |
| `companion/stt.py` | Resident whisper.cpp server with CLI fallback. |
| `companion/translation.py` | Argos with cached routes, Qwen polish. |
| `companion/speech.py` | macOS `say` to WAV, a voice per language. |
| `companion/store.py` | History (background writes) and saved automations. |
| `companion/settings.py` | Paths, defaults, config validation. |
| `web/` | `index.html`, `app.css`, `js/` modules (audio capture and voice detection, speech queue, camera, assistant, translator, pages). |
| `tests/` | `python -m unittest discover -s tests` — runs against stand-ins for Whisper, Argos and Ollama. `tests/dev_server.py` serves the UI with those stand-ins. |

## API

| Endpoint | Body | Returns |
| --- | --- | --- |
| `POST /api/converse` | JSON: `text` or `audio` (base64 16 kHz WAV), optional `image` (base64 JPEG), `history`, `look` | NDJSON: `transcript`, `vision`, `delta`, `sentence`, `done` (`timing`), `error` |
| `POST /api/live-translate?source=en&target=fr&bidirectional=1&polish=0` | WAV | NDJSON: `transcript`, `draft`, `final` |
| `POST /api/transcribe?lang=auto` | WAV | JSON text (live captions) |
| `POST /api/translate` | JSON `text`, `source_language`, `target_language`, `polish` | JSON |
| `POST /api/tts` | JSON `text`, `lang` | WAV (macOS voice) |
| `POST /api/bench` | — | Speed of each engine |
| `GET /api/health`, `/api/models`, `/api/languages`, `/api/config`, `/api/history` | | JSON |

Older endpoints (`/api/assistant`, `/api/speak-audio`, `/api/transcribe-translate`) still answer.
