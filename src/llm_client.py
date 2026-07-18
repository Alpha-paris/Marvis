#!/usr/bin/env python3
"""
LLM Client for AURA AI Glasses Assistant.
Communicates with local Gemma-4 model via llama.cpp server.
All communication is offline - no cloud API calls.
"""

import json
import requests
from typing import List, Dict, Any, Optional
from datetime import datetime


class LLMClient:
    """Client for local LLM (Gemma-4 via llama.cpp server)."""

    def __init__(self, base_url: str = "http://localhost:8080", timeout: int = 30):
        self.base_url = base_url.rstrip('/')
        self.timeout = timeout
        self.chat_history: List[Dict[str, str]] = []
        self.system_prompt: str = ""
        self._server_available: Optional[bool] = None

    def set_system_prompt(self, prompt: str) -> None:
        """Set the system prompt for the LLM."""
        self.system_prompt = prompt
        self.chat_history = []

    def check_server(self) -> bool:
        """Check if the llama.cpp server is available."""
        try:
            response = requests.get(
                f"{self.base_url}/health",
                timeout=2,
                allow_redirects=True
            )
            self._server_available = response.status_code == 200
        except requests.exceptions.RequestException:
            self._server_available = False

        return self._server_available

    @property
    def is_available(self) -> bool:
        """Check if server is available (cached check)."""
        if self._server_available is None:
            return self.check_server()
        return self._server_available

    def _build_messages(
        self,
        user_input: str,
        context: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, str]]:
        """Build the message list for the LLM."""
        messages = []

        if self.system_prompt:
            messages.append({
                "role": "system",
                "content": self.system_prompt
            })

        if context:
            context_text = self._format_context(context)
            if context_text:
                messages.append({
                    "role": "system",
                    "content": f"Current context: {context_text}"
                })

        messages.extend(self.chat_history)
        messages.append({
            "role": "user",
            "content": user_input
        })

        return messages

    def _format_context(self, context: Dict[str, Any]) -> str:
        """Format context data into a string."""
        parts = []

        if "detected_objects" in context:
            objects = context["detected_objects"]
            if objects:
                obj_list = ", ".join(
                    f"{o['label']} ({o.get('distance', 'unknown')})"
                    for o in objects[:5]
                )
                parts.append(f"Objects detected: {obj_list}")

        if "current_mode" in context:
            parts.append(f"Mode: {context['current_mode']}")

        if "time" in context:
            parts.append(f"Time: {context['time']}")

        return " | ".join(parts)

    def query(
        self,
        user_input: str,
        context: Optional[Dict[str, Any]] = None,
        max_tokens: int = 256,
        temperature: float = 0.7
    ) -> Optional[str]:
        """
        Send a query to the local LLM and get a response.

        Args:
            user_input: The user's question or command
            context: Optional context dict (detected objects, mode, etc.)
            max_tokens: Maximum tokens in response
            temperature: Sampling temperature

        Returns:
            The LLM's response text, or None if unavailable
        """
        if not self.is_available:
            return None

        messages = self._build_messages(user_input, context)

        payload = {
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": False
        }

        try:
            response = requests.post(
                f"{self.base_url}/v1/chat/completions",
                json=payload,
                timeout=self.timeout,
                headers={"Content-Type": "application/json"}
            )
            response.raise_for_status()

            data = response.json()
            assistant_message = data.get("choices", [{}])[0].get(
                "message", {}
            ).get("content", "")

            if assistant_message:
                self._add_to_history("user", user_input)
                self._add_to_history("assistant", assistant_message)
                return assistant_message

        except requests.exceptions.Timeout:
            print("[LLM] Request timeout")
        except requests.exceptions.ConnectionError:
            print("[LLM] Connection error - server may be offline")
            self._server_available = False
        except requests.exceptions.RequestException as e:
            print(f"[LLM] Request failed: {e}")
        except json.JSONDecodeError as e:
            print(f"[LLM] Invalid JSON response: {e}")

        return None

    def query_with_retry(
        self,
        user_input: str,
        context: Optional[Dict[str, Any]] = None,
        max_retries: int = 2,
        **kwargs
    ) -> Optional[str]:
        """Query with retry logic for transient failures."""
        for attempt in range(max_retries + 1):
            response = self.query(user_input, context, **kwargs)
            if response is not None:
                return response
            if attempt < max_retries:
                print(f"[LLM] Retrying... ({attempt + 1}/{max_retries})")
        return None

    def _add_to_history(self, role: str, content: str) -> None:
        """Add a message to chat history."""
        self.chat_history.append({"role": role, "content": content})

    def clear_history(self) -> None:
        """Clear chat history."""
        self.chat_history = []

    def get_history_summary(self) -> str:
        """Get a summary of recent chat history."""
        if not self.chat_history:
            return "No conversation history"

        recent = self.chat_history[-6:]
        lines = []
        for msg in recent:
            role = "User" if msg["role"] == "user" else "AURA"
            lines.append(f"  {role}: {msg['content'][:50]}...")
        return "\n".join(lines)


def get_default_system_prompt() -> str:
    """
    Get the default system prompt for AURA assistant.
    This defines the AI's role, behavior, and safety guidelines.
    """
    return """You are AURA, an offline AI assistant for blind and visually impaired users.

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
- If no objects are detected, say "No objects detected right now" rather than assuming empty."""


if __name__ == "__main__":
    client = LLMClient()
    print(f"Server available: {client.is_available}")
    client.set_system_prompt(get_default_system_prompt())
    response = client.query("Hello, what can you help me with?")
    print(f"Response: {response}")
