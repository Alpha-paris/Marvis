#!/usr/bin/env python3
"""
Missions module for AURA AI Glasses Assistant.
Defines and manages different operational modes (missions).
"""

from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional, Callable
from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class MissionMode(Enum):
    """Available mission modes."""
    STANDBY = "standby"
    VISION = "vision"
    READING = "reading"
    NAVIGATION = "navigation"


@dataclass
class MissionContext:
    """Context passed to mission handlers."""
    mode: str
    detected_objects: List[Dict[str, Any]]
    detected_text: List[Dict[str, Any]]
    user_query: Optional[str]
    timestamp: datetime
    settings: Dict[str, Any]


class BaseMission(ABC):
    """Base class for all missions."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Mission name."""
        pass

    @property
    @abstractmethod
    def description(self) -> str:
        """Human-readable description."""
        pass

    @abstractmethod
    def process(self, context: MissionContext) -> Optional[str]:
        """
        Process the current context and return a response.
        Returns None if no response needed.
        """
        pass

    @abstractmethod
    def get_prompt_suffix(self) -> str:
        """Return mission-specific prompt suffix for the LLM."""
        pass


class StandbyMission(BaseMission):
    """Standby mode - minimal processing, responds to direct questions."""

    @property
    def name(self) -> str:
        return "standby"

    @property
    def description(self) -> str:
        return "Standby mode - listening for commands"

    def process(self, context: MissionContext) -> Optional[str]:
        if context.user_query:
            return None
        return None

    def get_prompt_suffix(self) -> str:
        return "You are in standby mode. Wait for user questions or commands."


class VisionMission(BaseMission):
    """
    Vision mode - continuously detects and announces objects.
    Prioritizes important objects (people, vehicles, obstacles).
    """

    PRIORITY_OBJECTS = ["person", "car", "bus", "bicycle", "dog", "stairs", "chair"]

    def __init__(self, auto_announce: bool = False, announcement_interval: float = 5.0):
        self.auto_announce = auto_announce
        self.announcement_interval = announcement_interval
        self._last_announcement = datetime.now()
        self._seen_objects: set = set()

    @property
    def name(self) -> str:
        return "vision"

    @property
    def description(self) -> str:
        return "Vision mode - detecting and announcing objects in your surroundings"

    def process(self, context: MissionContext) -> Optional[str]:
        """Process detected objects and generate announcements."""
        if not context.detected_objects:
            return None

        now = datetime.now()
        settings = context.settings.get("vision_mode", {})
        priority_objects = settings.get("priority_objects", self.PRIORITY_OBJECTS)

        important_detections = []
        for obj in context.detected_objects:
            label = obj.get("label", "").lower()
            distance = obj.get("distance", "unknown")

            if label in priority_objects or distance in ["very_close", "close"]:
                important_detections.append(obj)

        if not important_detections:
            return None

        time_since_announcement = (now - self._last_announcement).total_seconds()
        interval = settings.get("announcement_interval_seconds", self.announcement_interval)

        if time_since_announcement < interval and not context.user_query:
            return None

        response = self._generate_description(important_detections)
        self._last_announcement = now
        return response

    def _generate_description(self, objects: List[Dict]) -> str:
        """Generate a natural language description of detected objects."""
        parts = []

        for obj in objects[:5]:
            label = obj.get("label", "object")
            distance = obj.get("distance", "unknown")
            confidence = obj.get("confidence", 0)

            distance_phrase = {
                "very_close": "right in front of you",
                "close": "close by",
                "medium": "a few meters away",
                "far": "in the distance",
                "distant": "far away"
            }.get(distance, "ahead")

            parts.append(f"{label} {distance_phrase}")

        if len(parts) == 1:
            return f"I see {parts[0]}."
        elif len(parts) == 2:
            return f"I see {parts[0]} and {parts[1]}."
        else:
            return "I see " + ", ".join(parts[:-1]) + f", and {parts[-1]}."

    def get_prompt_suffix(self) -> str:
        return """You are in VISION MODE.
- Describe objects spatially: "to your left", "ahead", "on the right"
- Include distance estimates
- Prioritize safety-relevant objects (people, vehicles, obstacles)
- Keep descriptions concise and actionable"""


class ReadingMission(BaseMission):
    """
    Reading mode - detects and reads text from signs, menus, labels.
    Uses OCR to extract text and TTS to read it aloud.
    """

    def __init__(self, auto_read: bool = True, min_confidence: float = 0.6):
        self.auto_read = auto_read
        self.min_confidence = min_confidence

    @property
    def name(self) -> str:
        return "reading"

    @property
    def description(self) -> str:
        return "Reading mode - detecting and reading text aloud"

    def process(self, context: MissionContext) -> Optional[str]:
        """Process detected text and read it aloud."""
        if not context.detected_text:
            return "No text detected. Try pointing at a sign, menu, or label."

        texts = []
        for region in context.detected_text:
            text = region.get("text", "")
            confidence = region.get("confidence", 0)

            if confidence >= self.min_confidence and text.strip():
                texts.append(text)

        if not texts:
            return "Text detected but too unclear to read."

        combined_text = " ".join(texts[:10])

        if len(combined_text) > 200:
            combined_text = combined_text[:200] + "..."

        return f"The text says: {combined_text}"

    def get_prompt_suffix(self) -> str:
        return """You are in READING MODE.
- Read detected text clearly and accurately
- Do not modify or interpret the text
- For long text, summarize key points after reading
- Mention if text is partially obscured or unclear"""


class NavigationMission(BaseMission):
    """
    Navigation mode - provides turn-based guidance using visual cues.
    Gives simple instructions like "walk 3 steps, turn left".
    """

    def __init__(
        self,
        step_guidance: bool = True,
        hazard_warning_distance: str = "close",
        continuous_updates: bool = True
    ):
        self.step_guidance = step_guidance
        self.hazard_warning_distance = hazard_warning_distance
        self.continuous_updates = continuous_updates
        self._last_hazard_warning = datetime.now()

    @property
    def name(self) -> str:
        return "navigation"

    @property
    def description(self) -> str:
        return "Navigation mode - providing step-by-step guidance"

    def process(self, context: MissionContext) -> Optional[str]:
        """Process visual data for navigation guidance."""
        if not context.detected_objects:
            if self.continuous_updates:
                return "Path appears clear. Continue forward."
            return None

        hazards = []
        for obj in context.detected_objects:
            label = obj.get("label", "").lower()
            distance = obj.get("distance", "unknown")

            hazard_labels = [
                "person", "car", "bicycle", "dog", "chair", "table",
                "stairs", "pole", "tree", "wall"
            ]

            if label in hazard_labels and distance in ["very_close", "close"]:
                hazards.append(obj)

        if hazards:
            return self._generate_hazard_warning(hazards)

        if self.continuous_updates:
            return "Path is clear. Continue walking forward."

        return None

    def _generate_hazard_warning(self, hazards: List[Dict]) -> str:
        """Generate a hazard warning message."""
        parts = []

        for hazard in hazards[:3]:
            label = hazard.get("label", "obstacle")
            distance = hazard.get("distance", "close")

            if distance == "very_close":
                parts.append(f"Stop - {label} directly ahead!")
            elif distance == "close":
                parts.append(f"Caution - {label} ahead")

        if parts:
            return " ".join(parts)

        return "Obstacle detected ahead. Proceed with caution."

    def get_prompt_suffix(self) -> str:
        return """You are in NAVIGATION MODE.
- Give clear, simple directions: "walk 3 steps", "turn left", "stop"
- Warn about hazards immediately
- Use spatial language: "to your left", "ahead", "on the right"
- Prioritize user safety over speed"""


class MissionManager:
    """Manages mission selection and execution."""

    def __init__(self):
        self._missions: Dict[str, BaseMission] = {
            "standby": StandbyMission(),
            "vision": VisionMission(),
            "reading": ReadingMission(),
            "navigation": NavigationMission(),
        }
        self._current_mission: str = "standby"
        self._on_mission_change: Optional[Callable[[str], None]] = None

    @property
    def current_mission(self) -> str:
        """Get the current mission name."""
        return self._current_mission

    @property
    def available_missions(self) -> List[str]:
        """Get list of available mission names."""
        return list(self._missions.keys())

    def set_mission(self, mission_name: str) -> bool:
        """Switch to a different mission."""
        if mission_name not in self._missions:
            return False

        old_mission = self._current_mission
        self._current_mission = mission_name

        if self._on_mission_change and old_mission != mission_name:
            self._on_mission_change(mission_name)

        return True

    def get_mission(self, name: str) -> Optional[BaseMission]:
        """Get a mission by name."""
        return self._missions.get(name)

    def get_current_mission(self) -> BaseMission:
        """Get the currently active mission."""
        return self._missions[self._current_mission]

    def process(self, context: MissionContext) -> Optional[str]:
        """Process context with the current mission."""
        mission = self.get_current_mission()
        return mission.process(context)

    def get_system_prompt_suffix(self) -> str:
        """Get the current mission's prompt suffix."""
        return self.get_current_mission().get_prompt_suffix()

    def set_mission_change_callback(
        self,
        callback: Callable[[str], None]
    ) -> None:
        """Set callback for mission changes."""
        self._on_mission_change = callback

    def parse_voice_command(self, text: str) -> Optional[str]:
        """
        Parse a voice command for mission switching.
        Returns the mission name if a switch command is detected.
        """
        text_lower = text.lower()

        command_map = {
            "vision": ["vision mode", "switch to vision", "start vision",
                       "object detection", "what do you see"],
            "reading": ["reading mode", "switch to reading", "start reading",
                        "read this", "what does it say"],
            "navigation": ["navigation mode", "switch to navigation",
                           "start navigation", "guide me", "help me walk"],
            "standby": ["standby mode", "pause", "stop", "cancel"]
        }

        for mission_name, commands in command_map.items():
            for cmd in commands:
                if cmd in text_lower:
                    return mission_name

        return None


if __name__ == "__main__":
    manager = MissionManager()
    print(f"Available missions: {manager.available_missions}")

    ctx = MissionContext(
        mode="vision",
        detected_objects=[
            {"label": "person", "distance": "close", "confidence": 0.8}
        ],
        detected_text=[],
        user_query=None,
        timestamp=datetime.now(),
        settings={}
    )

    manager.set_mission("vision")
    response = manager.process(ctx)
    print(f"Response: {response}")
