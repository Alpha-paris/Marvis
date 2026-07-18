#!/usr/bin/env python3
"""
Configuration loader for AURA AI Glasses Assistant.
Loads settings from settings.json with validation and runtime updates.
"""

import json
import os
from typing import Any, Dict, Optional
from dataclasses import dataclass, field


DEFAULT_CONFIG_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "settings.json"
)


@dataclass
class LLMConfig:
    """LLM configuration."""
    provider: str = "llama_cpp"
    base_url: str = "http://localhost:8080"
    model_name: str = "gemma-4b-it"
    max_tokens: int = 256
    temperature: float = 0.7
    timeout_seconds: int = 30


@dataclass
class CameraConfig:
    """Camera configuration."""
    enabled: bool = True
    camera_index: int = 0
    frame_width: int = 800
    frame_height: int = 600
    fps: int = 30
    detection_interval: int = 8


@dataclass
class VisionConfig:
    """Vision configuration."""
    enabled: bool = True
    model_type: str = "yolov3_tiny"
    confidence_threshold: float = 0.4
    detection_sensitivity: str = "medium"
    proximity_thresholds: Dict[str, float] = field(default_factory=lambda: {
        "very_close": 0.5,
        "close": 1.5,
        "medium": 3.0,
        "far": 5.0,
        "distant": 10.0
    })


@dataclass
class AudioConfig:
    """Audio configuration."""
    stt_model: str = "faster-whisper"
    stt_model_size: str = "base"
    tts_engine: str = "pyttsx3"
    tts_speed: float = 1.0
    volume: float = 0.9
    speech_style: str = "calm"
    vad_silence_duration: float = 1.2
    min_recording_duration: float = 0.3


@dataclass
class MissionConfig:
    """Mission/mode configuration."""
    default_mode: str = "standby"
    available_modes: list = field(default_factory=lambda: [
        "standby", "vision", "reading", "navigation"
    ])
    vision_mode: Dict = field(default_factory=dict)
    reading_mode: Dict = field(default_factory=dict)
    navigation_mode: Dict = field(default_factory=dict)


@dataclass
class MemoryConfig:
    """Memory configuration."""
    max_chat_history: int = 15
    world_state_duration_seconds: float = 8.0


@dataclass
class UIConfig:
    """UI configuration."""
    show_debug: bool = True
    fullscreen: bool = False
    high_contrast: bool = True


@dataclass
class Config:
    """Main configuration container."""
    app_name: str = "AURA - AI Glasses Assistant"
    version: str = "3.0"
    offline_mode: bool = True
    llm: LLMConfig = field(default_factory=LLMConfig)
    camera: CameraConfig = field(default_factory=CameraConfig)
    vision: VisionConfig = field(default_factory=VisionConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
    missions: MissionConfig = field(default_factory=MissionConfig)
    memory: MemoryConfig = field(default_factory=MemoryConfig)
    ui: UIConfig = field(default_factory=UIConfig)


class ConfigLoader:
    """Loads and manages configuration from JSON file."""

    def __init__(self, config_path: str = DEFAULT_CONFIG_PATH):
        self.config_path = config_path
        self.config: Optional[Config] = None
        self.raw_config: Dict[str, Any] = {}

    def load(self) -> Config:
        """Load configuration from JSON file."""
        if not os.path.exists(self.config_path):
            print(f"[WARN] Config file not found: {self.config_path}")
            print("[INFO] Using default configuration")
            self.config = Config()
            return self.config

        try:
            with open(self.config_path, 'r') as f:
                self.raw_config = json.load(f)

            self.config = self._parse_config(self.raw_config)
            print(f"[OK] Configuration loaded from {self.config_path}")
            return self.config

        except json.JSONDecodeError as e:
            print(f"[ERROR] Invalid JSON in config file: {e}")
            print("[INFO] Using default configuration")
            self.config = Config()
            return self.config

        except Exception as e:
            print(f"[ERROR] Failed to load config: {e}")
            self.config = Config()
            return self.config

    def _parse_config(self, data: Dict[str, Any]) -> Config:
        """Parse raw dict into Config object."""
        config = Config()

        config.app_name = data.get("app_name", config.app_name)
        config.version = data.get("version", config.version)
        config.offline_mode = data.get("offline_mode", config.offline_mode)

        # LLM config
        llm_data = data.get("llm", {})
        config.llm = LLMConfig(
            provider=llm_data.get("provider", "llama_cpp"),
            base_url=llm_data.get("base_url", "http://localhost:8080"),
            model_name=llm_data.get("model_name", "gemma-4b-it"),
            max_tokens=llm_data.get("max_tokens", 256),
            temperature=llm_data.get("temperature", 0.7),
            timeout_seconds=llm_data.get("timeout_seconds", 30)
        )

        # Camera config
        cam_data = data.get("camera", {})
        config.camera = CameraConfig(
            enabled=cam_data.get("enabled", True),
            camera_index=cam_data.get("camera_index", 0),
            frame_width=cam_data.get("frame_width", 800),
            frame_height=cam_data.get("frame_height", 600),
            fps=cam_data.get("fps", 30),
            detection_interval=cam_data.get("detection_interval", 8)
        )

        # Vision config
        vis_data = data.get("vision", {})
        config.vision = VisionConfig(
            enabled=vis_data.get("enabled", True),
            model_type=vis_data.get("model_type", "yolov3_tiny"),
            confidence_threshold=vis_data.get("confidence_threshold", 0.4),
            detection_sensitivity=vis_data.get("detection_sensitivity", "medium"),
            proximity_thresholds=vis_data.get(
                "proximity_thresholds",
                config.vision.proximity_thresholds
            )
        )

        # Audio config
        aud_data = data.get("audio", {})
        config.audio = AudioConfig(
            stt_model=aud_data.get("stt_model", "faster-whisper"),
            stt_model_size=aud_data.get("stt_model_size", "base"),
            tts_engine=aud_data.get("tts_engine", "pyttsx3"),
            tts_speed=aud_data.get("tts_speed", 1.0),
            volume=aud_data.get("volume", 0.9),
            speech_style=aud_data.get("speech_style", "calm"),
            vad_silence_duration=aud_data.get("vad_silence_duration", 1.2),
            min_recording_duration=aud_data.get("min_recording_duration", 0.3)
        )

        # Missions config
        mis_data = data.get("missions", {})
        config.missions = MissionConfig(
            default_mode=mis_data.get("default_mode", "standby"),
            available_modes=mis_data.get(
                "available_modes",
                ["standby", "vision", "reading", "navigation"]
            ),
            vision_mode=mis_data.get("vision_mode", {}),
            reading_mode=mis_data.get("reading_mode", {}),
            navigation_mode=mis_data.get("navigation_mode", {})
        )

        # Memory config
        mem_data = data.get("memory", {})
        config.memory = MemoryConfig(
            max_chat_history=mem_data.get("max_chat_history", 15),
            world_state_duration_seconds=mem_data.get(
                "world_state_duration_seconds", 8.0
            )
        )

        # UI config
        ui_data = data.get("ui", {})
        config.ui = UIConfig(
            show_debug=ui_data.get("show_debug", True),
            fullscreen=ui_data.get("fullscreen", False),
            high_contrast=ui_data.get("high_contrast", True)
        )

        return config

    def save(self) -> bool:
        """Save current configuration to JSON file."""
        if self.config is None:
            return False

        try:
            with open(self.config_path, 'w') as f:
                json.dump(self.raw_config, f, indent=4)
            return True
        except Exception as e:
            print(f"[ERROR] Failed to save config: {e}")
            return False

    def update_setting(self, key_path: str, value: Any) -> bool:
        """
        Update a setting by dot-notation path.
        Example: update_setting("llm.temperature", 0.8)
        """
        keys = key_path.split(".")
        current = self.raw_config

        for key in keys[:-1]:
            if key not in current:
                print(f"[ERROR] Path not found: {key_path}")
                return False
            current = current[key]

        current[keys[-1]] = value
        print(f"[OK] Updated {key_path} = {value}")
        return True

    def get_setting(self, key_path: str, default: Any = None) -> Any:
        """Get a setting by dot-notation path."""
        keys = key_path.split(".")
        current = self.raw_config

        for key in keys:
            if key not in current:
                return default
            current = current[key]

        return current

    def set_mode(self, mode_name: str) -> bool:
        """Switch to a different mission mode."""
        available = self.config.missions.available_modes if self.config else []
        if mode_name not in available:
            print(f"[ERROR] Unknown mode: {mode_name}")
            print(f"[INFO] Available modes: {available}")
            return False

        self.config.missions.default_mode = mode_name
        print(f"[OK] Switched to {mode_name} mode")
        return True

    def print_summary(self):
        """Print configuration summary."""
        if self.config is None:
            return

        print("\n" + "=" * 50)
        print(f"  {self.config.app_name} v{self.config.version}")
        print("=" * 50)
        print(f"  Offline Mode: {'Enabled' if self.config.offline_mode else 'Disabled'}")
        print(f"  LLM: {self.config.llm.model_name} @ {self.config.llm.base_url}")
        print(f"  Camera: {self.config.camera.frame_width}x{self.config.camera.frame_height}")
        print(f"  Vision Model: {self.config.vision.model_type}")
        print(f"  TTS Engine: {self.config.audio.tts_engine}")
        print(f"  Current Mode: {self.config.missions.default_mode}")
        print("=" * 50 + "\n")


# Global config instance
_config_loader: Optional[ConfigLoader] = None


def get_config() -> Config:
    """Get the global configuration."""
    global _config_loader
    if _config_loader is None or _config_loader.config is None:
        _config_loader = ConfigLoader()
        _config_loader.load()
    return _config_loader.config


def get_config_loader() -> ConfigLoader:
    """Get the global config loader."""
    global _config_loader
    if _config_loader is None:
        _config_loader = ConfigLoader()
        _config_loader.load()
    return _config_loader
