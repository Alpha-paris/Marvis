# Marvis (AI Glasses) — project guide for Claude Code

Marvis is Ayoub's private AI assistant for smart glasses. Everything runs locally on his Mac
(MacBook, 8 GB RAM): no cloud by default. The project lives on the external NEURO drive.

## Talk to Ayoub like this
- He is a beginner developer. Explain in Darija (Latin letters) with French/English technical terms,
  using concrete metaphors. Short, step-by-step, with reassurance when something breaks.
- Before any big change: read the relevant files, give a short plan, and wait for his ok.
- After a change: run the tests and show the result before saying "done".

## Architecture
- `app/server.py` — entry point; web UI at http://127.0.0.1:8765 (health: `/api/health`).
- `app/companion/` — backend modules: `stt.py` (Whisper), `llm.py` (Ollama / Qwen), `translation.py` (Argos),
  `speech.py` + `kokoro.py` (voice), `camera.py` (vision), `commands.py` (instant voice commands), `settings.py`, `store.py`.
- `app/web/` — the interface. `app/data/` — his settings, history, memory (personal data: never delete or commit).
- `Marvis.app` (also installed in /Applications) — launcher: starts the server via
  `scripts/start_marvis_server.command`, then opens a window with `Contents/Resources/window.js`.
- `start_ai_glasses_app.command` — starts Ollama + server. `Open Marvis.command` — opens the window.
- Other folders: `ai_glasses_translator/`, `conversational_translator/`, `self_evolving_agent/`, `whisper.cpp/`, `legacy/` (old, don't touch).

## Engines
- Brain: Ollama `qwen3.5:4b` (chat + vision). Fallbacks: `qwen3.5:2b`, `qwen2.5:3b`.
- Ears: whisper.cpp. Voice: Kokoro (switches to int8 when free RAM < 10 %). Translation: Argos (offline).
- Languages: English, French, Darija, Arabic.
- RAM is the main limit: avoid loading extra models at the same time.

## Commands
- Tests: `.venv/bin/python -m pytest app/tests -q` (116+ tests must stay green).
- Full check: `.venv/bin/python tools/doctor.py` → report in `logs/doctor.md`.
- Repair environments: `scripts/repair_and_setup.command`. Stop: `scripts/stop_marvis.command`.
- Python: `.venv` (3.12) for the app; `.venv-kokoro`, `.venv-conversation` (3.11) for voice workers.

## Rules
- Never hard-code `/Users/<name>/...` paths; build paths from the project root.
- Don't delete files: move old things to `legacy/`.
- Keep `CHANGELOG.md` updated for each real change.
- Ignore macOS `._*` files.
