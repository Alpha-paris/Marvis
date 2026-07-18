#!/usr/bin/env python3
"""
Speech-to-Text module for AURA AI Glasses Assistant.
Uses faster-whisper for offline speech recognition.
"""

import numpy as np
from typing import Optional
from pathlib import Path


class SpeechRecognizer:
    """Offline speech recognition using faster-whisper."""

    def __init__(
        self,
        model_size: str = "base",
        language: str = "en",
        compute_type: str = "default"
    ):
        """
        Initialize the speech recognizer.

        Args:
            model_size: Model size ("tiny", "base", "small", "medium", "large")
            language: Language code for recognition
            compute_type: "default", "int8", "float16", etc.
        """
        self.model_size = model_size
        self.language = language
        self.compute_type = compute_type
        self._model = None
        self._initialized = False

    def _ensure_model_loaded(self) -> bool:
        """Lazy-load the whisper model."""
        if self._initialized and self._model is not None:
            return True

        try:
            from faster_whisper import WhisperModel
            print(f"[STT] Loading Whisper model '{self.model_size}'...")
            self._model = WhisperModel(
                self.model_size,
                device="cpu",
                compute_type=self.compute_type
            )
            self._initialized = True
            print("[STT] Model loaded successfully")
            return True
        except ImportError:
            print("[ERROR] faster-whisper not installed. Run: pip install faster-whisper")
            return False
        except Exception as e:
            print(f"[ERROR] Failed to load Whisper model: {e}")
            return False

    def transcribe_file(self, audio_path: str) -> Optional[str]:
        """
        Transcribe an audio file.

        Args:
            audio_path: Path to the audio file (WAV format)

        Returns:
            Transcribed text, or None if failed
        """
        if not self._ensure_model_loaded():
            return None

        try:
            segments, info = self._model.transcribe(
                audio_path,
                language=self.language,
                beam_size=5,
                vad_filter=True
            )
            text = " ".join(segment.text for segment in segments).strip()
            return text if text else None
        except Exception as e:
            print(f"[STT] Transcription failed: {e}")
            return None

    def transcribe_audio_data(self, audio_data: np.ndarray, sample_rate: int = 16000) -> Optional[str]:
        """
        Transcribe raw audio data.

        Args:
            audio_data: Numpy array of audio samples (float32, -1 to 1)
            sample_rate: Sample rate in Hz

        Returns:
            Transcribed text, or None if failed
        """
        if not self._ensure_model_loaded():
            return None

        try:
            import tempfile
            import wave

            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
                temp_path = f.name

            audio_int16 = (audio_data * 32767).astype(np.int16)
            with wave.open(temp_path, 'wb') as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sample_rate)
                wf.writeframes(audio_int16.tobytes())

            text = self.transcribe_file(temp_path)

            Path(temp_path).unlink(missing_ok=True)
            return text

        except Exception as e:
            print(f"[STT] Audio data transcription failed: {e}")
            return None

    def is_available(self) -> bool:
        """Check if the STT model is loaded and ready."""
        return self._initialized and self._model is not None


class VoiceActivityDetector:
    """
    Simple voice activity detection using WebRTC VAD.
    Detects when the user is speaking vs. silence.
    """

    def __init__(
        self,
        sample_rate: int = 16000,
        silence_duration: float = 1.2,
        min_speech_duration: float = 0.3
    ):
        self.sample_rate = sample_rate
        self.silence_duration = silence_duration
        self.min_speech_duration = min_speech_duration
        self._vad = None
        self._audio_buffer = []

    def _ensure_vad_loaded(self) -> bool:
        """Lazy-load WebRTC VAD."""
        if self._vad is not None:
            return True

        try:
            import webrtcvad
            self._vad = webrtcvad.Vad(2)
            return True
        except ImportError:
            print("[ERROR] webrtcvad not installed. Run: pip install webrtcvad")
            return False
        except Exception as e:
            print(f"[ERROR] Failed to load VAD: {e}")
            return False

    def is_speech(self, audio_frame: bytes) -> bool:
        """
        Check if an audio frame contains speech.

        Args:
            audio_frame: 20ms or 30ms audio frame (bytes)

        Returns:
            True if speech detected, False if silence
        """
        if not self._ensure_vad_loaded():
            return False

        try:
            return self._vad.is_speech(audio_frame, self.sample_rate)
        except Exception:
            return False


def record_audio_from_microphone(
    duration: float = 5.0,
    sample_rate: int = 16000,
    channels: int = 1
) -> Optional[np.ndarray]:
    """
    Record audio from the microphone.

    Args:
        duration: Recording duration in seconds
        sample_rate: Sample rate in Hz
        channels: Number of audio channels

    Returns:
        Numpy array of audio samples, or None if failed
    """
    try:
        import pyaudio
    except ImportError:
        print("[ERROR] pyaudio not installed. Run: pip install pyaudio")
        return None

    try:
        p = pyaudio.PyAudio()
        stream = p.open(
            format=pyaudio.paFloat32,
            channels=channels,
            rate=sample_rate,
            input=True,
            frames_per_buffer=1024
        )

        print(f"[STT] Recording for {duration} seconds...")
        frames = []
        for _ in range(int(sample_rate / 1024 * duration)):
            data = stream.read(1024, exception_on_overflow=False)
            frames.append(np.frombuffer(data, dtype=np.float32))

        stream.stop_stream()
        stream.close()
        p.terminate()

        audio = np.concatenate(frames)
        audio = audio / 32768.0
        return audio

    except Exception as e:
        print(f"[STT] Recording failed: {e}")
        return None


if __name__ == "__main__":
    recognizer = SpeechRecognizer(model_size="base")
    audio = record_audio_from_microphone(duration=3.0)
    if audio is not None:
        text = recognizer.transcribe_audio_data(audio)
        print(f"You said: {text}")
