# Marvis — The Offline Mind

**An offline, retrieval-augmented (RAG) voice assistant for smart glasses.** Marvis runs entirely on a Mac:
he hears you, thinks with a local model, answers with a natural voice, and looks things up in his own
offline library (Wikipedia, Stack Exchange, textbooks, arXiv maths & physics, OEIS, CODATA…) kept on an external drive.

### Highlights
- **Voice conversation, hands-free**: one shared Mac microphone stream, voice-activity cut, Whisper (resident server),
  local Qwen 3.5 streaming, Kokoro voice; first sentence spoken while the rest is written. ~2.5–3 s from the end of
  your sentence to his voice on a MacBook Pro (measured by the built-in self-test with real recordings).
- **Offline library (RAG)**: Kiwix ZIM files searched in parallel with a time limit; the best 2–3 passages from up to
  two different sources go into the prompt, with the source named. Downloads resume and keep free space on the drive.
- **Maths & physics index**: SQLite full-text index of arXiv abstracts, OEIS sequences and CODATA constants; exact
  maths with SymPy.
- **Thinks by himself**: while idle, reads a random library page and writes one original thought ("what's on your mind?").
- **Self-managing**: keeps only one model loaded, switches to a lighter model when memory is short, sets aside a cloud
  key that has no credit, restarts itself when its code changes, and tests itself with the owner's recorded voice.
- **Living hologram avatar**: procedural Three.js particle figure with lip sync from the actual voice audio.

> This repository holds the code only. Models, the library (hundreds of GB), personal data and logs stay on the
> owner's machine and are excluded by `.gitignore`.

---

## Original notes (AI Glasses)

A private AI for smart glasses that runs entirely on this Mac: talk to it, show it what you see, and translate conversations — no cloud needed.

## Start

Double-click **`AI Glasses.app`** (or `start_ai_glasses_app.command`). It starts Ollama if needed, launches the companion, and opens <http://127.0.0.1:8765>. Models load in the background; the status light turns green when everything is in memory.

| Script | When to use it |
| --- | --- |
| `AI Glasses.app` / `start_ai_glasses_app.command` | Every day. On a new Mac or account it repairs itself first. |
| `scripts/doctor.command` | Full check of every part (brain, eyes, ears, voice, translation, speed) → `logs/doctor.md`. Uses a private copy of your data. |
| `scripts/repair_and_setup.command` | Rebuilds Python environments, language packs, Kokoro, Whisper links, and installs Qwen 3.5 4B. Safe to run again. |
| `scripts/test_speed.command` | Automated checks + speed of Whisper, Argos and Qwen on this Mac. |

**Brain:** `qwen3.5:4b` for chat and camera (one model in memory). On an 8 GB Mac the natural voice uses its int8 model automatically to leave room for it; switch back to `qwen3.5:2b` on the Engines page if replies feel slow.

## What it does

| Feature | How it works |
| --- | --- |
| Voice assistant | Tap the lens and talk. Whisper (kept loaded in memory) transcribes, local Qwen streams the reply, and the first sentence is spoken while the rest is still being written. Live captions show your words while you speak. |
| Vision | Turn on Camera: the lens becomes the viewfinder. Ask "what am I looking at?", "read this", "qu'est-ce que tu vois ?", "chnou hada?" — the frame goes to local Qwen‑VL. You can also send a photo. |
| Instant commands | "Open the camera", "take a photo", "record a video for 30 seconds", "stop video", "start translation between Arabic and French", "answer the call", "hang up", "call mom" — in English, French, Darija or Arabic — run immediately without waiting for Qwen. Photos go to `media/photos`, videos to `media/videos`. |
| Translator | Two languages, either person speaks. Whisper detects which one, Argos shows a draft instantly, Qwen can polish it into natural phrasing, and it is spoken in the other language. 50 offline languages are installed. |
| Engines | Status of every engine, choice of Qwen chat and vision models, Whisper paths, and a speed test. |

### One-time model setup

```sh
ollama pull qwen2.5:3b      # fastest chat model on an 8 GB Mac (default)
ollama pull qwen2.5vl:3b    # vision: camera and photos (optional, ~3.2 GB)
```

`qwen3:4b` also works (pick it on the Engines page) — a little smarter, slower to reply.

## Why it is faster now

- Replies stream token by token, and speech starts at the first sentence instead of after the whole answer.
- Whisper, Argos and the Qwen model are loaded once at startup and kept in memory (`keep_alive` 30 min).
- The browser records at 16 kHz mono and trims silence, so uploads are 3× smaller and Whisper has less to process.
- Argos language lists and translation routes are cached (they were rebuilt on every request).
- Voice replies use the on-device browser voice by default — no audio file round trip. The Mac `say` voice is still available in Settings and renders straight to WAV.
- History is written in the background, never during a reply.
- Every reply shows its timing: heard in, first word, full reply.

## Project layout

```
ai-glasses/
├── start_ai_glasses_app.command   ← double-click to start everything
├── app/                           the app (was "AI Glasses Advanced")
│   ├── server.py                  entry point
│   ├── companion/                 backend: stt, llm, translation, speech, memory, tools
│   ├── web/                       the interface (http://127.0.0.1:8765)
│   ├── data/                      your settings, history, memory
│   └── tests/                     116 automated checks
├── ai_glasses_translator/         terminal live translator (Whisper engine shared with the app)
├── conversational_translator/     text agent + Kokoro / Chatterbox voice workers
├── self_evolving_agent/           LoRA/DPO self-training agent (MLX on Mac)
├── projects/                      mini-projects the app builds by voice (sea_runner…)
├── whisper.cpp/                   local speech recognition (build + models)
├── voices/                        voice models (Kokoro) and cloned-voice samples
├── media/                         photos and videos taken by voice
├── AI Glasses.app                 Mac launcher with icon
├── scripts/                       doctor · repair_and_setup · setup_kokoro_tts · setup_voice_clone · test_speed
├── requirements/                  pip requirement files for each engine
├── tools/                         doctor.py, Argos language-pack installers
├── docs/                          build plan + terminal translator guide
├── logs/                          launcher.log
└── legacy/                        old prototypes and backups (not used by the app)
```

Run the checks: `.venv/bin/python -m unittest discover -s app/tests`

## Privacy

Everything runs on this Mac. Ollama is only contacted at 127.0.0.1. The companion listens on your Wi‑Fi so a phone can open it, but it has no password: use trusted networks only. Phone browsers allow the microphone and camera only over HTTPS, so use the Mac's browser for voice and camera.

## Glasses hardware

Bluetooth glasses work today as the Mac's microphone and speaker. The camera, display and buttons on a custom ESP32‑S3 frame need a bridge that sends frames and audio to `/api/converse` — the same endpoint the web app uses (JSON with `audio` as base64 WAV, optional `image` as base64 JPEG, streams back NDJSON events).
