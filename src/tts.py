#!/usr/bin/env python3
"""
Text-to-Speech module for AURA AI Glasses Assistant.
Uses pyttsx3 for offline speech synthesis.
"""

import threading
from typing import Optional


class TextToSpeech:
    """Offline text-to-speech using pyttsx3."""

    def __init__(
        self,
        rate: int = 175,
        volume: float = 0.9,
        voice_index: Optional[int] = None
    ):
        """
        Initialize the TTS engine.

        Args:
            rate: Speech rate (words per minute, typical range: 100-250)
            volume: Volume level (0.0 to 1.0)
            voice_index: Index of voice to use (None = default)
        """
        self._engine = None
        self._rate = rate
        self._volume = volume
        self._voice_index = voice_index
        self._initialized = False
        self._lock = threading.Lock()

    def _ensure_initialized(self) -> bool:
        """Lazy-load the TTS engine."""
        if self._initialized:
            return True

        try:
            import pyttsx3
            self._engine = pyttsx3.init()
            self._engine.setProperty('rate', self._rate)
            self._engine.setProperty('volume', self._volume)

            voices = self._engine.getProperty('voices')
            if voices:
                if self._voice_index is not None and self._voice_index < len(voices):
                    self._engine.setProperty('voice', voices[self._voice_index].id)
                else:
                    self._engine.setProperty('voice', voices[0].id)

            self._initialized = True
            print("[TTS] Engine initialized")
            return True

        except ImportError:
            print("[ERROR] pyttsx3 not installed. Run: pip install pyttsx3")
            return False
        except Exception as e:
            print(f"[ERROR] Failed to initialize TTS: {e}")
            return False

    def speak(self, text: str, block: bool = True) -> bool:
        """
        Speak the given text.

        Args:
            text: Text to speak
            block: If True, wait until speech completes

        Returns:
            True if speech started successfully
        """
        if not self._ensure_initialized():
            return False

        if not text:
            return False

        with self._lock:
            try:
                self._engine.say(text)
                if block:
                    self._engine.runAndWait()
                else:
                    self._engine.startLoop(False)
                return True
            except Exception as e:
                print(f"[TTS] Speech failed: {e}")
                return False

    def speak_async(self, text: str) -> bool:
        """Speak text asynchronously (non-blocking)."""
        return self.speak(text, block=False)

    def stop(self) -> None:
        """Stop any ongoing speech."""
        if self._engine and self._initialized:
            try:
                self._engine.stop()
            except Exception:
                pass

    def set_rate(self, rate: int) -> None:
        """Set speech rate (words per minute)."""
        self._rate = rate
        if self._engine:
            self._engine.setProperty('rate', rate)

    def set_volume(self, volume: float) -> None:
        """Set volume (0.0 to 1.0)."""
        self._volume = max(0.0, min(1.0, volume))
        if self._engine:
            self._engine.setProperty('volume', self._volume)

    def get_available_voices(self) -> list:
        """Get list of available voices."""
        if not self._ensure_initialized():
            return []

        try:
            voices = self._engine.getProperty('voices')
            return [v.name for v in voices] if voices else []
        except Exception:
            return []

    def is_available(self) -> bool:
        """Check if TTS engine is ready."""
        return self._initialized and self._engine is not None


if __name__ == "__main__":
    tts = TextToSpeech(rate=175, volume=0.9)
    tts.speak("Hello, I am AURA, your AI assistant.")
