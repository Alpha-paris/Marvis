#!/usr/bin/env python3
"""
AURA - AI Glasses Assistant
Main application entry point.

An offline-first AI assistant for blind and visually impaired users.
All components run locally - no internet required after setup.
"""

import sys
import time
import threading
from datetime import datetime
from typing import Optional, Dict, Any

from config import get_config, ConfigLoader
from src.llm_client import LLMClient, get_default_system_prompt
from src.stt import SpeechRecognizer, record_audio_from_microphone
from src.tts import TextToSpeech
from src.vision import Camera, ObjectDetector, TextDetector
from src.missions import MissionManager, MissionContext


class AURAAssistant:
    """Main AURA assistant class integrating all components."""

    def __init__(self, config_path: Optional[str] = None):
        """Initialize the AURA assistant."""
        print("\n" + "=" * 50)
        print("  AURA - AI Glasses Assistant")
        print("  Offline-First AI for the Visually Impaired")
        print("=" * 50 + "\n")

        if config_path:
            self.config_loader = ConfigLoader(config_path)
            self.config = self.config_loader.config
        else:
            self.config = get_config()
            self.config_loader = None

        self.llm: Optional[LLMClient] = None
        self.stt: Optional[SpeechRecognizer] = None
        self.tts: Optional[TextToSpeech] = None
        self.camera: Optional[Camera] = None
        self.object_detector: Optional[ObjectDetector] = None
        self.text_detector: Optional[TextDetector] = None
        self.mission_manager: Optional[MissionManager] = None

        self._running = False
        self._vision_loop_thread: Optional[threading.Thread] = None
        self._last_world_state: Dict[str, Any] = {}
        self._world_state_timestamp: Optional[datetime] = None

    def initialize(self) -> bool:
        """Initialize all components."""
        print("[INIT] Starting components...\n")

        success = True

        print("[INIT] LLM Client...")
        self.llm = LLMClient(
            base_url=self.config.llm.base_url,
            timeout=self.config.llm.timeout_seconds
        )
        if not self.llm.check_server():
            print("[WARN] LLM server not available - offline LLM features disabled")
            print(f"[INFO] Expected server at: {self.config.llm.base_url}")
        else:
            print("[OK] LLM server connected")
            self.llm.set_system_prompt(get_default_system_prompt())

        print("\n[INIT] Speech Recognition...")
        self.stt = SpeechRecognizer(
            model_size=self.config.audio.stt_model_size
        )
        if self.stt._ensure_model_loaded():
            print("[OK] STT ready")
        else:
            print("[WARN] STT not available")
            success = False

        print("\n[INIT] Text-to-Speech...")
        self.tts = TextToSpeech(
            rate=int(175 * self.config.audio.tts_speed),
            volume=self.config.audio.volume
        )
        if self.tts._ensure_initialized():
            print("[OK] TTS ready")
        else:
            print("[WARN] TTS not available")
            success = False

        print("\n[INIT] Vision System...")
        if self.config.vision.enabled:
            self.object_detector = ObjectDetector(
                model_type=self.config.vision.model_type,
                confidence_threshold=self.config.vision.confidence_threshold
            )
            self.camera = Camera(
                camera_index=self.config.camera.camera_index,
                frame_width=self.config.camera.frame_width,
                frame_height=self.config.camera.frame_height,
                fps=self.config.camera.fps
            )
            if self.camera.start():
                print("[OK] Camera started")
            else:
                print("[WARN] Camera not available")
        else:
            print("[INFO] Vision disabled in config")

        print("\n[INIT] Text Detection (OCR)...")
        self.text_detector = TextDetector()

        print("\n[INIT] Mission Manager...")
        self.mission_manager = MissionManager()
        self.mission_manager.set_mission(self.config.missions.default_mode)
        self.mission_manager.set_mission_change_callback(self._on_mission_change)
        print(f"[OK] Mission manager ready (current: {self.config.missions.default_mode})")

        print("\n" + "=" * 50)
        if success:
            print("[OK] All components initialized")
        else:
            print("[WARN] Some components failed to initialize")
        print("=" * 50 + "\n")

        return success

    def _on_mission_change(self, new_mission: str) -> None:
        """Called when mission changes."""
        print(f"[MISSION] Switched to: {new_mission}")
        if self.tts:
            self.tts.speak(f"Switched to {new_mission} mode", block=False)

    def get_world_state(self) -> Dict[str, Any]:
        """Get the current world state from vision."""
        if not self.camera or not self.object_detector:
            return {}

        frame = self.camera.get_frame()
        if frame is None:
            return {}

        objects = self.object_detector.detect_objects(
            frame,
            self.config.vision.proximity_thresholds
        )

        self._last_world_state = {
            "detected_objects": objects,
            "timestamp": datetime.now()
        }
        self._world_state_timestamp = datetime.now()

        return self._last_world_state

    def get_detected_text(self) -> list:
        """Get detected text from current frame."""
        if not self.camera or not self.text_detector:
            return []

        frame = self.camera.get_frame()
        if frame is None:
            return []

        return self.text_detector.detect_text(
            frame,
            min_confidence=self.config.missions.reading_mode.get("min_text_confidence", 0.6)
        )

    def process_voice_command(self, audio_duration: float = 5.0) -> Optional[str]:
        """Record and process a voice command."""
        if not self.stt or not self.tts:
            print("[ERROR] STT or TTS not available")
            return None

        audio = record_audio_from_microphone(
            duration=audio_duration,
            sample_rate=16000
        )

        if audio is None:
            return None

        text = self.stt.transcribe_audio_data(audio)
        if text:
            print(f"[STT] You said: {text}")
            return text

        return None

    def handle_user_query(self, query: str) -> Optional[str]:
        """Handle a user query through the LLM."""
        if not self.llm or not self.llm.is_available:
            return "I'm sorry, the AI brain is not connected. Please ensure the local server is running."

        world_state = self.get_world_state()
        current_text = self.get_detected_text()

        context = {
            "detected_objects": world_state.get("detected_objects", []),
            "detected_text": [t["text"] for t in current_text],
            "current_mode": self.mission_manager.current_mission,
            "time": datetime.now().strftime("%H:%M")
        }

        mission_suffix = self.mission_manager.get_system_prompt_suffix()
        full_prompt = f"{query}\n\n[{mission_suffix}]"

        response = self.llm.query_with_retry(
            full_prompt,
            context=context,
            max_tokens=self.config.llm.max_tokens,
            temperature=self.config.llm.temperature
        )

        return response

    def run_vision_loop(self) -> None:
        """Background loop for continuous vision processing."""
        announce_interval = self.config.missions.vision_mode.get(
            "announcement_interval_seconds", 5
        )
        last_announce_time = time.time()

        while self._running:
            if self.mission_manager.current_mission == "standby":
                time.sleep(1)
                continue

            world_state = self.get_world_state()
            current_text = self.get_detected_text()

            context = MissionContext(
                mode=self.mission_manager.current_mission,
                detected_objects=world_state.get("detected_objects", []),
                detected_text=current_text,
                user_query=None,
                timestamp=datetime.now(),
                settings={
                    "vision_mode": self.config.missions.vision_mode,
                    "reading_mode": self.config.missions.reading_mode,
                    "navigation_mode": self.config.missions.navigation_mode
                }
            )

            response = self.mission_manager.process(context)

            if response and self.tts:
                now = time.time()
                if now - last_announce_time >= announce_interval:
                    self.tts.speak(response, block=False)
                    last_announce_time = now

            time.sleep(2)

    def start_vision_loop(self) -> None:
        """Start the background vision loop."""
        self._running = True
        self._vision_loop_thread = threading.Thread(
            target=self.run_vision_loop,
            daemon=True
        )
        self._vision_loop_thread.start()
        print("[INIT] Vision loop started")

    def stop_vision_loop(self) -> None:
        """Stop the background vision loop."""
        self._running = False
        if self._vision_loop_thread:
            self._vision_loop_thread.join(timeout=2)

    def run_interactive(self) -> None:
        """Run the assistant in interactive mode."""
        if not self.tts:
            print("[ERROR] TTS not available - cannot run interactive mode")
            return

        self.tts.speak("AURA is ready. How can I help you?")

        print("\nCommands:")
        print("  - Speak naturally and press Enter to send")
        print("  - 'vision' - Switch to vision mode")
        print("  - 'reading' - Switch to reading mode")
        print("  - 'navigation' - Switch to navigation mode")
        print("  - 'standby' - Switch to standby mode")
        print("  - 'listen' - Record a voice command")
        print("  - 'quit' - Exit the assistant\n")

        self.start_vision_loop()

        try:
            while True:
                try:
                    user_input = input("\nYou: ").strip()
                except (EOFError, KeyboardInterrupt):
                    print("\n")
                    break

                if not user_input:
                    continue

                if user_input.lower() in ["quit", "exit", "bye"]:
                    self.tts.speak("Goodbye!")
                    break

                mission_switch = self.mission_manager.parse_voice_command(user_input)
                if mission_switch:
                    self.mission_manager.set_mission(mission_switch)
                    continue

                if user_input.lower() == "listen":
                    print("[Listening... speak now]")
                    voice_text = self.process_voice_command(duration=5.0)
                    if voice_text:
                        user_input = voice_text
                    else:
                        continue

                print(f"[Processing] {user_input}")
                response = self.handle_user_query(user_input)

                if response:
                    print(f"AURA: {response}")
                    self.tts.speak(response)

        except KeyboardInterrupt:
            print("\n")
        finally:
            self.shutdown()

    def run_voice_only(self) -> None:
        """Run in voice-only mode (no keyboard input)."""
        if not self.tts or not self.stt:
            print("[ERROR] Voice components not available")
            return

        self.tts.speak("AURA is ready. Press Ctrl+C to exit.")

        self.start_vision_loop()

        try:
            while True:
                print("\n[Listening... speak now]")
                voice_text = self.process_voice_command(duration=5.0)

                if not voice_text:
                    continue

                mission_switch = self.mission_manager.parse_voice_command(voice_text)
                if mission_switch:
                    self.mission_manager.set_mission(mission_switch)
                    continue

                print(f"[Processing] {voice_text}")
                response = self.handle_user_query(voice_text)

                if response:
                    print(f"AURA: {response}")
                    self.tts.speak(response)

        except KeyboardInterrupt:
            print("\n")
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        """Clean shutdown of all components."""
        print("\n[SHUTDOWN] Closing AURA...")

        self.stop_vision_loop()

        if self.camera:
            self.camera.stop()

        if self.tts:
            self.tts.speak("Shutting down", block=False)
            time.sleep(0.5)

        print("[SHUTDOWN] Goodbye!")


def main():
    """Main entry point."""
    import argparse

    parser = argparse.ArgumentParser(
        description="AURA - AI Glasses Assistant"
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Path to settings.json config file"
    )
    parser.add_argument(
        "--voice-only",
        action="store_true",
        help="Run in voice-only mode (no keyboard input)"
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run a quick demo test"
    )

    args = parser.parse_args()

    assistant = AURAAssistant(config_path=args.config)

    if not assistant.initialize():
        print("\n[ERROR] Failed to initialize. Check logs above.")
        sys.exit(1)

    if args.demo:
        print("\n[RUNNING DEMO]")
        if assistant.tts:
            assistant.tts.speak("Welcome to AURA demo")
        print("Demo complete. Run without --demo for full mode.")
        assistant.shutdown()
        return

    if args.voice_only:
        assistant.run_voice_only()
    else:
        assistant.run_interactive()


if __name__ == "__main__":
    main()
