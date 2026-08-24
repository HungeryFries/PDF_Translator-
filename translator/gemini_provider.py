"""Gemini translation provider."""

from __future__ import annotations

from typing import Callable

from config.settings import Settings
from utils.logging_setup import get_logger

logger = get_logger(__name__)
LogFn = Callable[[str], None]


class GeminiProvider:
    def __init__(self, settings: Settings, on_log: LogFn | None = None) -> None:
        self.settings = settings
        self.on_log = on_log or (lambda msg: None)

    @property
    def available(self) -> bool:
        return bool(self.settings.gemini_api_key) and self.settings.features.gemini_enabled

    def translate(self, prompt: str) -> str:
        if not self.available:
            raise RuntimeError("Gemini is not configured")

        try:
            from google import genai
        except ImportError as exc:
            raise RuntimeError("google-genai package not installed") from exc

        self.on_log("Using Gemini...")
        client = genai.Client(api_key=self.settings.gemini_api_key)
        response = client.models.generate_content(
            model=self.settings.gemini.model,
            contents=prompt,
        )
        text = getattr(response, "text", None) or ""
        if not text and getattr(response, "candidates", None):
            # Fallback extraction for SDK variants
            try:
                text = response.candidates[0].content.parts[0].text
            except Exception:
                text = ""
        text = (text or "").strip()
        if not text:
            raise RuntimeError("Gemini returned an empty translation")
        return text
