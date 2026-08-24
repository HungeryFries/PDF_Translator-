"""Ollama local translation provider with streaming responses."""

from __future__ import annotations

import json
from typing import Callable

import httpx

from config.settings import Settings
from utils.logging_setup import get_logger

logger = get_logger(__name__)
LogFn = Callable[[str], None]


class OllamaTimeoutError(RuntimeError):
    """Raised when Ollama exceeds idle/read timeout during generation."""


class OllamaProvider:
    def __init__(self, settings: Settings, on_log: LogFn | None = None) -> None:
        self.settings = settings
        self.on_log = on_log or (lambda msg: None)

    @property
    def available(self) -> bool:
        return self.settings.features.ollama_enabled

    def translate(self, prompt: str) -> str:
        if not self.available:
            raise RuntimeError("Ollama is disabled in config")

        cfg = self.settings.ollama
        self.on_log(f"Using Ollama ({cfg.model})...")
        url = f"{cfg.base_url.rstrip('/')}/api/generate"
        payload = {
            "model": cfg.model,
            "prompt": prompt,
            "stream": True,
            "keep_alive": cfg.keep_alive,
            "think": cfg.think,
            "options": {
                "temperature": cfg.temperature,
                "num_ctx": cfg.num_ctx,
                "num_predict": cfg.num_predict,
            },
        }

        timeout = httpx.Timeout(
            connect=cfg.connect_timeout_seconds,
            read=cfg.read_timeout_seconds,
            write=30.0,
            pool=30.0,
        )

        parts: list[str] = []
        try:
            with httpx.Client(timeout=timeout) as client:
                with client.stream("POST", url, json=payload) as response:
                    response.raise_for_status()
                    for line in response.iter_lines():
                        if not line:
                            continue
                        try:
                            data = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        token = data.get("response") or ""
                        if token:
                            parts.append(token)
                        if data.get("done"):
                            break
        except httpx.TimeoutException as exc:
            raise OllamaTimeoutError(
                f"Ollama timed out after {cfg.read_timeout_seconds}s idle read "
                f"(or connect). Try a smaller chunk."
            ) from exc
        except httpx.HTTPError as exc:
            raise RuntimeError(f"Ollama request failed: {exc}") from exc

        text = "".join(parts).strip()
        if not text:
            raise RuntimeError("Ollama returned an empty translation")
        return text
