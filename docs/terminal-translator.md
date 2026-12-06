# Terminal translator and voice tools (detailed notes)

Local AI and translation experiments for macOS. The current development focus is the modular local translator in `ai_glasses_translator/`, which uses the microphone, Whisper.cpp, Argos, and the installed Qwen model on this Mac. It keeps the speech model loaded during a session and shows rolling previews while you speak. The browser companion is retained separately.

## Start the companion

From this folder, run:

```sh
./start_ai_glasses_app.command
```

Then open <http://127.0.0.1:8765>. The launcher runs `app/server.py` with the project virtual environment when available. On the Mac, grant microphone access to the browser when prompted.

## Project map

| Path | Purpose |
| --- | --- |
| `app/` | Maintained local web companion: Python server, web UI, configuration, history, and saved automations. |
| `start_ai_glasses_app.command` | Stable double-click/terminal launcher for the maintained app. |
| `whisper.cpp/` | Local speech recognition engine, build, and Whisper model files. |
| `.venv/` | Python environment used by the app and experiments. Recreate it rather than sharing it between machines. |
| `ai_glasses_advanced/` | Older standalone copy; retained for reference and not launched by the root launcher. |
| `ai_glasses_translator/` | Maintained modular local translator: configuration, audio, STT, translation, voice, TTS, controls, and optional vision adapter boundaries. |
| `advanced_translator.py` | Compatibility launcher for the modular local translator. |
| `conversational_translator/` | Earlier conversational text agent and the persistent Kokoro worker helper used by the live translator. |
| Other root `*.py` files | Earlier command-line experiments for voice, camera, vision, local assistant, and translation. |
| `live_translator_backup*.py` | Historical translator snapshots. They are not part of the maintained web app. |
| `install_*.py` | Language/model setup utilities. Installing language packs needs internet and disk space. |
| `media/` | Captured image/video output. |
| `app/` | Reserved scaffold folders for future audio, brain, memory, and tools modules. |
| `voices/` | Locally downloaded TTS models, voice samples, and generated clone previews; ignored by Git. |
| `ai_glasses_translator/tests/` | Focused offline translator and voice-output checks. |

The maintained server and its assets are intentionally kept together because the launcher and server resolve configuration and web files relative to that directory. Keep user configuration and history in `app/data/`.

### Translator package layout

`ai_glasses_translator/` now owns the active local translator. `config/*.json` holds microphone defaults, the two-language default, and model locations. The live speech path is divided across `audio/`, `stt/`, `translate/`, `voice/`, and `tts/`; `core/` provides in-memory events, session state, and counters. Model files and the existing 50 offline Argos language packs stay in their current project locations and are referenced from the configuration.

`vision/` and `control/` contain typed adapter boundaries for future camera, button, and wake-word hardware. No camera or physical-control provider is connected yet. Kokoro and macOS are the active speech engines; `tts/openvoice_engine.py` is an explicit optional integration point and does not claim an OpenVoice model is installed. The old `advanced_translator.py` command remains available as a compatibility launcher.

## Local terminal translator

Start the live microphone translator with its default English ↔ French pair:

```sh
./.venv/bin/python -m ai_glasses_translator
```

Choose any pair that has both offline directions installed:

```sh
./.venv/bin/python -m ai_glasses_translator --languages en fr
```

List installed language codes, available translation routes, macOS voices, or audio input devices:

```sh
./.venv/bin/python -m ai_glasses_translator --list-languages
./.venv/bin/python -m ai_glasses_translator --list-pairs
./.venv/bin/python -m ai_glasses_translator --list-voices
./.venv/bin/python -m ai_glasses_translator --list-devices
```

Test spoken output before opening the microphone. The sample uses the second selected language and plays directly through the Mac's current audio output:

```sh
./.venv/bin/python -m ai_glasses_translator --languages en fr --test-speech
```

Run the translator from the macOS Terminal app if a restricted development shell cannot access the system speech or audio service.

Transcribe and translate a local recording without opening the microphone:

```sh
./.venv/bin/python -m ai_glasses_translator --audio-file ./test_voice.wav --languages en fr
```

Use `--no-speak` to print without voice playback; this also skips loading Kokoro. During live use, rolling previews start while you are still speaking; final phrases now take priority over pending previews. Local Qwen 2.5 3B (`qwen2.5:3b`) polishes the final translation using recent conversation context and the selected English or French variety; Ollama must be running locally. Select another installed Qwen with `--qwen-model MODEL`, or use `--no-qwen` for the fastest Argos-only translation. Qwen polishing now has an 8-second default limit and falls back to Argos if it takes longer. Use `--tts-engine macos` for lower-latency preset speech instead of Kokoro. No audio recording is saved.

### Natural offline speech

For more natural English and French speech, install the local Kokoro ONNX voice engine once:

```sh
scripts/setup_kokoro_tts.command
```

It adds a separate Python 3.11 environment and about 350 MB of Kokoro model and voice files; the Python environment uses additional disk space, and the installed Argos language packs remain untouched. After setup, `--tts-engine auto` uses Kokoro for US/UK English, France French, Spanish, Hindi, Italian, Japanese, Mandarin, and Brazilian Portuguese. It falls back to a matching macOS voice for Arabic, Canadian French, Indian English, and other installed languages. The first startup loads the neural speech model; later phrases reuse it. Use `--tts-engine macos` to select only macOS voices. Kokoro voices are presets; cross-language cloning is available through Chatterbox below.

For cross-language voice cloning from a short reference recording, run `scripts/setup_voice_clone.command`. It installs Chatterbox Multilingual V3 and downloads its files locally. The default reference is `test_voice.wav`; replace it with a clear recording of your voice or pass `--voice-sample /path/to/your-voice.wav`. The worker loads the speaker profile once per session and uses it for supported target languages, including English, French, and Arabic. The model supports 23 languages; it selects language-specific pronunciation, but does not promise every regional accent or a perfect copy of a speaker. On this 8 GB Mac, CPU synthesis took 63–82 seconds for a 3–4 second sample; MPS generated a short 1.24-second French sample in 31 seconds but the process was killed by the OS during a normal-length utterance. For reliable live turns, `--tts-engine auto` uses the faster Kokoro or macOS preset voices. Use `--tts-engine chatterbox` to force cloned speech; if the model fails in a session, the app falls back to a preset voice for the remaining phrases. The model weights are MIT-licensed.

Speech output tidies spacing around punctuation and uses slightly longer sentence and clause pauses for a more conversational cadence. Kokoro stays at its normal speaking rate so the change does not make playback noticeably slower; adjust `kokoro.prosody` in `ai_glasses_translator/config/models.json` if you prefer a different pace.

Kokoro voice availability and examples are documented in the [upstream Kokoro ONNX repository](https://github.com/thewh1teagle/kokoro-onnx). Install its model files once while online; speech generation then runs locally without a network connection.

Previews appear before Qwen finishes the natural-language polish, so the final spoken result may take longer than the live text preview. Qwen 3 4B is installed, but its current local template spent the response budget reasoning in our check; the tested Qwen 2.5 3B produced a concise natural translation. Speech has to be captured before either model can translate it; `--preview-interval 0.6` makes previews start more frequently. Press Ctrl+C to stop.

## Modular conversational translator

This separate chat-style agent keeps the terminal translator's Argos packs intact. Install its pinned language detector and requested Google Translate adapter in an isolated environment:

```sh
python3.11 -m venv .venv-conversation
./.venv-conversation/bin/python -m pip install -r requirements/conversational-translator.txt
```

Start the offline demo, optionally choosing a target language:

```sh
./.venv/bin/python -m conversational_translator --provider argos --target fr
```

Type `/to es` to change the target, `/to auto` to answer in the detected input language, and `/quit` to exit. The agent prints only the short translated line or lines followed by one conversational question. It conservatively translates longer clauses it can identify as non-target language, preserving clauses already in the target language. Very short mixed fragments are left untouched when language detection is uncertain.

Argos is the default offline provider and uses the already-installed language packs. Google Translate is available when internet access is available:

```sh
./.venv-conversation/bin/python -m conversational_translator --provider googletrans --target fr
```

The package exposes `SpeechToTextHook` and `TextToSpeechHook` interfaces, including a `process_audio()` path. Implement `transcribe(audio)` and `speak(text, language_code)` on your own Whisper and TTS/voice-cloning adapters, then pass them through `VoiceHooks`. Translated lines use the target language; the follow-up uses the reply language. The text demo does not record audio.

Add `--qwen-polish` to run translated clauses through the installed local Qwen model for a more casual spoken phrasing. If Ollama is unavailable, it keeps the provider's translation.

### Offline voice output and RVC

Run the voice-aware demo in offline text mode:

```sh
./.venv/bin/python -m conversational_translator.voice_demo --provider argos --target fr
```

The demo can also use macOS offline voices for English, French, and Arabic, then send that speech through one fixed local RVC speaker model. Install the matching macOS voices in System Settings. Accent presets include English US/UK/India, French France/Canada, and Arabic Standard (`Majed`). Select them during the conversation with `/accent en uk`, `/accent fr canada`, or `/accent ar standard`. The synthesizer checks that a voice produced real audio and reports an error if its speech data is missing.

To enable RVC speech, first use the official [RVC WebUI repository](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI) to train a model from your own voice recordings. The RVC project [recommends at least 10 minutes of clean speech](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI/blob/main/docs/en/README.en.md); the [training guide](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI/wiki/Instructions-and-tips-for-RVC-training) covers feature extraction, model training, and index creation. A short clip can be stored as an enrollment sample but cannot guarantee an exact match for timbre, pitch, or cadence. RVC converts generated speech into the trained voice; it does not create speech from text or provide exact voice cloning from a short sample. This integration uses RVC's [offline inference CLI](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI/blob/main/infer/cli.py). The model and pronunciation voice are separate: changing `/accent` changes only the local TTS voice, while the same RVC `.pth` path stays selected.

```sh
./.venv/bin/python -m conversational_translator.voice_demo \
  --provider argos --target fr --speak \
  --rvc-root /path/to/Retrieval-based-Voice-Conversion-WebUI \
  --rvc-python /path/to/rvc-python \
  --rvc-model /path/to/user-voice.pth \
  --enroll-sample /path/to/your-own-voice.wav
```

The sample and profile metadata are kept locally under `voices/`, which is ignored by Git. RVC weights, index files, and runtime dependencies must already be on disk; the voice path does not download assets. RVC inference runs with model-hub offline flags. `--rvc-index` can point to a local index. Use `--provider googletrans` only when online translation is acceptable; GoogleTrans cannot translate offline. `--qwen-polish` uses local Ollama and is optional.

The live microphone translator accepts the same trained RVC model. It automatically detects which of the selected languages was spoken, translates to the other language, chooses that language's pronunciation voice, converts through the same RVC speaker model, and plays the result:

```sh
./.venv/bin/python -m ai_glasses_translator --languages en fr --no-qwen \
  --rvc-root /path/to/Retrieval-based-Voice-Conversion-WebUI \
  --rvc-python /path/to/rvc-python \
  --rvc-model /path/to/your-trained-voice.pth \
  --accent-en us --accent-fr france
```

Without `--rvc-model`, live translation still speaks with the selected macOS language voice, but it cannot sound like the user. The project currently has no trained RVC model; an enrollment recording alone does not create one.

## Offline translation

Speech recognition uses the resident local Whisper.cpp server and model. Argos provides fast offline draft translations, and local Ollama Qwen 2.5 3B makes final phrasing more conversational. The current machine has 50 installed Argos languages with 903 available routes. The terminal translator requires both directions for the selected pair and detects which of the two selected languages was spoken. Keep those 50 packs as-is.

The first run needs the local dependencies, models, and language packs already installed. After that, speech transcription and translation run locally without internet. macOS `say` handles spoken output using an installed voice for the target language when available.

## Browser companion (separate)

The browser companion remains available through its existing launcher:

```sh
cd app
../.venv/bin/python server.py
```

Its runtime paths are stored in `app/data/config.json`. The local terminal translator uses paths relative to this project folder. Avoid committing `.venv`, compiled Whisper output, model binaries, Python caches, or captured media.

## Legacy and capability notes

`app/README.md` documents the browser companion and its limitations. `ai_glasses_advanced/` and the other root prototypes may depend on different packages, models, or hardware assumptions; they are preserved as experiments. Image analysis, camera capture in the companion, glasses hardware controls, and background automation execution are not implemented there.
