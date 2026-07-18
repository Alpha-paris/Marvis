# AURA - AI Glasses Assistant

**Offline-First AI Assistant for Blind and Visually Impaired Users**

AURA is a fully offline AI assistant that runs on your laptop (or future glasses hardware) without requiring any internet connection after initial setup.

---

## Features

- **100% Offline Operation** - No cloud APIs, no internet required
- **Local LLM (Gemma-4)** - Runs via llama.cpp server on your device
- **Voice Control** - Speech-to-text and text-to-speech entirely offline
- **Multiple Missions**:
  - **Vision Mode** - Detects and announces objects, people, obstacles
  - **Reading Mode** - OCR text detection and reading aloud
  - **Navigation Mode** - Step-by-step guidance with hazard warnings
- **Configurable Settings** - JSON config file or voice commands

---

## Settings Structure

### settings.json

```json
{
    "app_name": "AURA - AI Glasses Assistant",
    "version": "3.0",
    "offline_mode": true,

    "llm": {
        "provider": "llama_cpp",
        "base_url": "http://localhost:8080",
        "model_name": "gemma-4b-it",
        "max_tokens": 256,
        "temperature": 0.7,
        "timeout_seconds": 30
    },

    "camera": {
        "enabled": true,
        "camera_index": 0,
        "frame_width": 800,
        "frame_height": 600,
        "fps": 30,
        "detection_interval": 8
    },

    "vision": {
        "enabled": true,
        "model_type": "yolov3_tiny",
        "confidence_threshold": 0.4,
        "detection_sensitivity": "medium",
        "proximity_thresholds": {
            "very_close": 0.5,
            "close": 1.5,
            "medium": 3.0,
            "far": 5.0,
            "distant": 10.0
        }
    },

    "audio": {
        "stt_model": "faster-whisper",
        "stt_model_size": "base",
        "tts_engine": "pyttsx3",
        "tts_speed": 1.0,
        "volume": 0.9,
        "speech_style": "calm",
        "vad_silence_duration": 1.2,
        "min_recording_duration": 0.3
    },

    "missions": {
        "default_mode": "standby",
        "available_modes": ["standby", "vision", "reading", "navigation"],
        "vision_mode": {
            "auto_announce": false,
            "priority_objects": ["person", "car", "bus", "bicycle", "dog"],
            "announcement_interval_seconds": 5
        },
        "reading_mode": {
            "ocr_engine": "easyocr",
            "auto_read": true,
            "min_text_confidence": 0.6
        },
        "navigation_mode": {
            "step_guidance": true,
            "hazard_warning_distance": "close",
            "continuous_updates": true
        }
    },

    "memory": {
        "max_chat_history": 15,
        "world_state_duration_seconds": 8
    },

    "ui": {
        "show_debug": true,
        "fullscreen": false,
        "high_contrast": true
    }
}
```

### Settings Categories

| Category | Settings |
|----------|----------|
| **LLM** | `provider`, `base_url`, `model_name`, `max_tokens`, `temperature`, `timeout_seconds` |
| **Camera** | `enabled`, `camera_index`, `frame_width`, `frame_height`, `fps`, `detection_interval` |
| **Vision** | `enabled`, `model_type`, `confidence_threshold`, `detection_sensitivity`, `proximity_thresholds` |
| **Audio** | `stt_model`, `stt_model_size`, `tts_engine`, `tts_speed`, `volume`, `speech_style` |
| **Missions** | `default_mode`, `available_modes`, `vision_mode`, `reading_mode`, `navigation_mode` |
| **Memory** | `max_chat_history`, `world_state_duration_seconds` |
| **UI** | `show_debug`, `fullscreen`, `high_contrast` |

### Voice Commands for Settings

Say these to change settings hands-free:

| Command | Effect |
|---------|--------|
| "Switch to vision mode" | Enables vision/mission |
| "Switch to reading mode" | Enables text reading |
| "Switch to navigation mode" | Enables guidance mode |
| "Make voice slower" | Reduces TTS speed |
| "Make voice faster" | Increases TTS speed |

---

## System Prompt for Gemma-4

The following system prompt defines AURA's behavior:

```
You are AURA, an offline AI assistant for blind and visually impaired users.

ROLE:
- You are helpful, concise, and factual.
- You assist with navigation, object identification, and reading text.
- You speak in short, clear sentences suitable for text-to-speech.

SAFETY:
- Never give dangerous advice (e.g., "cross the street now").
- Use phrases like "It seems safe to..." or "Be cautious when..."
- Admit uncertainty - do not hallucinate details.

RESPONSE STYLE:
- Keep responses under 3 sentences unless asked for details.
- Use spatial language: "to your left", "2 meters ahead", "slightly right".
- For objects, include distance: "a chair, about 2 meters ahead".

CURRENT CONTEXT:
- You receive real-time object detection data from a camera.
- You may not see everything - acknowledge limitations.
- If no objects are detected, say "No objects detected right now" rather than assuming empty.
```

---

## Installation & Setup

### 1. Create Virtual Environment

```bash
cd /Users/neuroai/Desktop/ai_glasses_env
source bin/activate
```

### 2. Install Dependencies

```bash
pip install -r requirements.txt
```

### 3. Download Gemma-4 Model (GGUF)

Download a quantized Gemma model for llama.cpp:

```bash
# Example: Gemma-2B or Gemma-4B GGUF
# Download from HuggingFace:
# https://huggingface.co/unsloth/gemma-4b-it-GGUF

# Place the .gguf file in ~/.aura/models/
mkdir -p ~/.aura/models
```

### 4. Start llama.cpp Server

```bash
# Clone llama.cpp
git clone https://github.com/ggerganov/llama.cpp.git
cd llama.cpp
make

# Start the server
./server -m ~/.aura/models/gemma-4b-it.Q4_K_M.gguf \
         -c 2048 \
         --port 8080 \
         --host 0.0.0.0
```

The server will be available at `http://localhost:8080`.

### 5. Run AURA

```bash
# Interactive mode (keyboard + voice)
python main.py

# Voice-only mode (no keyboard)
python main.py --voice-only

# Quick demo test
python main.py --demo
```

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────┐
│                      AURA Assistant                          │
├─────────────────────────────────────────────────────────────┤
│                                                              │
│  ┌──────────┐    ┌──────────┐    ┌──────────┐               │
│  │  Camera  │───>│  Vision  │───>│  World   │               │
│  │  (cv2)   │    │ Detector │    │  State   │               │
│  └──────────┘    └──────────┘    └──────────┘               │
│                         │                                    │
│                         v                                    │
│  ┌──────────┐    ┌──────────┐    ┌──────────┐               │
│  │  User    │───>│   STT    │───>│  Query   │               │
│  │  Voice   │    │(Whisper) │    │  Input   │               │
│  └──────────┘    └──────────┘    └──────────┘               │
│                                         │                    │
│                                         v                    │
│                    ┌─────────────────────────────┐           │
│                    │      Mission Manager        │           │
│                    │  (vision/reading/navigation)│           │
│                    └─────────────────────────────┘           │
│                                         │                    │
│                                         v                    │
│  ┌──────────┐    ┌──────────┐    ┌──────────┐               │
│  │  Audio   │<───│   TTS    │<───│  Gemma-4 │               │
│  │  Output  │    │ (pyttsx3)│    │  (LLM)   │               │
│  └──────────┘    └──────────┘    └──────────┘               │
│                                         ▲                    │
│                                         │                    │
│                              ┌─────────────────────┐         │
│                              │ llama.cpp Server    │         │
│                              │ http://localhost:8080│        │
│                              └─────────────────────┘         │
│                                                               │
└───────────────────────────────────────────────────────────────┘
                            All Offline
```

---

## Module Structure

| File | Purpose |
|------|---------|
| `main.py` | Main application entry point |
| `config.py` | Settings loader (JSON) |
| `settings.json` | Configuration file |
| `src/llm_client.py` | Gemma-4 client via llama.cpp |
| `src/stt.py` | Speech-to-text (faster-whisper) |
| `src/tts.py` | Text-to-speech (pyttsx3) |
| `src/vision.py` | Camera + object detection |
| `src/missions.py` | Mission modes (vision/reading/navigation) |

---

## Offline Guarantee

All components are designed for offline operation:

| Component | Offline Solution |
|-----------|------------------|
| **LLM** | llama.cpp server with local GGUF model |
| **STT** | faster-whisper (local Whisper) |
| **TTS** | pyttsx3 (system TTS engine) |
| **Vision** | OpenCV DNN with local YOLO/SSD |
| **OCR** | EasyOCR with local model cache |
| **Config** | Local JSON file |

**No internet required after initial model downloads.**

---

## Troubleshooting

### LLM Server Not Found
```
[WARN] LLM server not available
```
→ Start llama.cpp server: `./server -m <model.gguf> --port 8080`

### Camera Not Opening
```
[WARN] Camera not available
```
→ Check camera index in settings.json (try `camera_index: 1`)

### STT Model Download Fails
```
[ERROR] Failed to load Whisper model
```
→ Manually download: `huggingface-cli download Systran/faster-whisper-base`

---

## License

MIT License - See LICENSE file for details.

---

**Built with ❤️ for accessibility**
