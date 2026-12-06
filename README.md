<div align="center">

# 🧠 Marvis — The Offline Mind

**A private AI companion for smart glasses that hears you, thinks, talks back — and knows a whole library.**
*No cloud needed. Everything runs on one Mac.*

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Ollama](https://img.shields.io/badge/LLM-Qwen%203.5%20via%20Ollama-000000?logo=ollama&logoColor=white)
![Whisper](https://img.shields.io/badge/Ears-whisper.cpp-74aa9c)
![RAG](https://img.shields.io/badge/RAG-offline%20library-8A2BE2)
![SQLite](https://img.shields.io/badge/Index-SQLite%20FTS5-003B57?logo=sqlite&logoColor=white)
![Three.js](https://img.shields.io/badge/Avatar-Three.js-000000?logo=threedotjs&logoColor=white)
![Tests](https://img.shields.io/badge/tests-144%20passing-2ea44f)

<img src="docs/screenshots/marvis-app.png" alt="Marvis: a living particle hologram that speaks, with the conversation beside it" width="820">

</div>

## ✨ What makes Marvis different

| | |
|---|---|
| 🎙️ **Real voice conversation** | Always listening, hands-free. ~**2.5–3 s** from the end of your sentence to his voice — measured by a built-in self-test using real voice recordings. |
| 📚 **A library, not a guess** | Searches a **multi-hundred-GB offline library** (Wikipedia, Stack Exchange, textbooks, wikiHow, iFixit, Gutenberg…) in milliseconds and answers from the best passages, naming the source. |
| 🔬 **Maths & physics first** | Full-text index of **arXiv** maths & physics abstracts, all **403k OEIS** integer sequences and the **CODATA** physical constants. Exact maths with SymPy. |
| 💭 **Thinks on his own** | While idle, he reads a random page, links it to what he knows about you and writes down an original thought — ask *"what's on your mind?"*. |
| 🔒 **Private by design** | Local LLM, local speech recognition, local voice, local knowledge. Nothing leaves the machine unless you ask for live web info. |
| 🛠️ **Looks after himself** | Keeps one model in memory, switches to a lighter one when RAM is short, skips a cloud key with no credit, restarts itself when his code changes. |
| 👤 **Living hologram** | A procedural Three.js particle figure that builds itself in front of you, with lip sync driven by the real voice audio. |

## ⚙️ How it works

```mermaid
flowchart LR
    A[🎙️ Your voice] --> B[Voice detector<br/>one shared mic stream]
    B --> C[whisper.cpp<br/>resident server]
    C --> D{Question type}
    D -->|facts · maths · how-to| E[(Offline library<br/>Kiwix ZIM + SQLite FTS5)]
    D -->|news · weather| F[Live web]
    E --> G[Qwen 3.5 via Ollama<br/>streams the answer]
    F --> G
    G --> H[Kokoro voice<br/>first sentence spoken at once]
    H --> I[👂 You]
    G --> J[Hologram lip sync]
```

1. **Hear** — one microphone stream stays open; a voice detector cuts your sentence (0.72 s of silence) and ignores Marvis's own voice.
2. **Understand** — whisper.cpp, kept loaded in memory, transcribes in ~1 s.
3. **Look it up** — every book of the library is searched in parallel with a 0.7 s limit; the best 2–3 passages, from up to two different sources, go into the prompt.
4. **Answer** — local Qwen streams the reply; the first sentence is spoken while the rest is still being written.

## 🧩 Tech stack

**Backend:** Python (standard library HTTP server), Ollama + Qwen 3.5, whisper.cpp, Kokoro TTS, libzim, SQLite FTS5, SymPy, sounddevice
**Frontend:** vanilla JavaScript modules, Web Audio, Three.js + bloom post-processing, liquid-glass UI
**Data (on an external drive, not in this repo):** Kiwix ZIM files, arXiv OAI-PMH harvest, OEIS, NIST CODATA

## 📁 Project layout

| Path | What it is |
|---|---|
| `app/companion/` | The brain: server, LLM, speech, offline library, science index, daydreaming, self-test |
| `app/web/` | The app: chat, voice loop, hologram avatar (`js/holo.js`), settings |
| `app/tests/` | 144 automated tests |
| `scripts/` | Setup, repair, doctor and speed-test scripts |
| `docs/` | Notes and screenshots |

## 🚀 Run it

```sh
./start_ai_glasses_app.command      # starts Ollama, the companion and opens http://127.0.0.1:8765
cd app && python3 -m unittest tests.test_companion   # run the tests
```
First-time setup (models, voices, Python environments): see [`docs/ORIGINAL_NOTES.md`](docs/ORIGINAL_NOTES.md).

## 🗺️ Roadmap

- [x] Instant, hands-free voice conversation with self-test
- [x] Offline RAG library with parallel search
- [x] Maths & physics index (arXiv, OEIS, CODATA)
- [x] Self-generated thoughts while idle
- [ ] Running on real glasses hardware
- [ ] Actions: apps, messages, smart-home control
- [ ] Personality fine-tuning (LoRA) on its own conversations

> **This repository holds the code only.** Models, the offline library (hundreds of GB), personal data and logs stay on the owner's machine and are excluded by `.gitignore`.

<div align="center"><sub>Built by <a href="https://www.linkedin.com/in/ayoub-serroukh/">Ayoub Serroukh</a> · Paris</sub></div>
