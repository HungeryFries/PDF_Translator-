"""Hybrid translation service: Gemini first, Ollama failover."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from config.settings import Settings, get_settings
from models.job import TranslationDirection
from translator.gemini_provider import GeminiProvider
from translator.ollama_provider import OllamaProvider, OllamaTimeoutError
from translator.prompts import build_chapter_prompt
from utils.logging_setup import get_logger

logger = get_logger(__name__)
LogFn = Callable[[str], None]

# Errors that should trigger automatic failover to Ollama.
_FAILOVER_HINTS = (
    "quota",
    "rate",
    "429",
    "timeout",
    "timed out",
    "unavailable",
    "connection",
    "network",
    "503",
    "500",
    "401",
    "403",
    "api key",
    "not configured",
    "not installed",
)


class TranslationService:
    def __init__(
        self,
        settings: Settings | None = None,
        on_log: LogFn | None = None,
        on_checkpoint: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.on_log = on_log or (lambda msg: logger.info(msg))
        self.on_checkpoint = on_checkpoint
        self.gemini = GeminiProvider(self.settings, on_log=self.on_log)
        self.ollama = OllamaProvider(self.settings, on_log=self.on_log)
        self._gemini_disabled = False

    async def _checkpoint(self) -> None:
        if self.on_checkpoint is not None:
            await self.on_checkpoint()

    def _use_ollama_chunking(self) -> bool:
        """Prefer small chunks when Gemini is not usable for this job."""
        return self._gemini_disabled or not self.gemini.available

    def _chunk_limit(self) -> int:
        if self._use_ollama_chunking():
            return self.settings.translation.ollama_max_chars
        return self.settings.translation.max_chapter_chars

    async def translate_chapter(
        self,
        chapter_text: str,
        direction: TranslationDirection,
        glossary: dict[str, str] | None = None,
        chapter_title: str = "",
    ) -> str:
        if not chapter_text.strip():
            return ""

        max_chars = self._chunk_limit()
        chunks = self._chunk_text(chapter_text, max_chars)
        if self._use_ollama_chunking() and len(chunks) > 1:
            self.on_log(
                f"Split chapter into {len(chunks)} Ollama chunks "
                f"(max {max_chars} chars each)."
            )

        translated_parts: list[str] = []
        for index, chunk in enumerate(chunks):
            await self._checkpoint()
            title = chapter_title if index == 0 else f"{chapter_title} (part {index + 1})"
            self.on_log(
                f"Translating chunk {index + 1}/{len(chunks)} ({len(chunk)} chars)..."
            )
            translated_parts.append(
                await self._translate_chunk(chunk, direction, glossary, title)
            )
        return "\n\n".join(part.strip() for part in translated_parts if part.strip())

    async def _translate_chunk(
        self,
        chunk: str,
        direction: TranslationDirection,
        glossary: dict[str, str] | None,
        title: str,
    ) -> str:
        """Translate one chunk, with Ollama timeout auto-halving retries."""
        # Try Gemini first (full prompt). If it fails over, use Ollama path.
        if not self._gemini_disabled and self.gemini.available:
            prompt = build_chapter_prompt(
                chunk, direction, glossary, title, compact=False
            )
            try:
                return await asyncio.to_thread(self.gemini.translate, prompt)
            except Exception as exc:
                if self._should_failover(exc):
                    self._gemini_disabled = True
                    self.on_log("Gemini unavailable.")
                    self.on_log("Switching to local translator...")
                    logger.warning("Gemini failed, switching to Ollama: %s", exc)
                else:
                    raise

        return await self._translate_with_ollama_retries(chunk, direction, glossary, title)

    async def _translate_with_ollama_retries(
        self,
        chunk: str,
        direction: TranslationDirection,
        glossary: dict[str, str] | None,
        title: str,
        depth: int = 0,
    ) -> str:
        if not self.ollama.available:
            raise RuntimeError(
                "No translation providers available. Configure GEMINI_API_KEY or start Ollama."
            )

        prompt = build_chapter_prompt(chunk, direction, glossary, title, compact=True)
        try:
            return await asyncio.to_thread(self.ollama.translate, prompt)
        except OllamaTimeoutError as exc:
            max_retries = self.settings.translation.ollama_timeout_retries
            # Only split if there is meaningful content left to halve.
            if depth >= max_retries or len(chunk) < 400:
                raise RuntimeError(
                    f"Ollama timed out after {depth + 1} attempt(s) "
                    f"on a {len(chunk)}-char chunk: {exc}"
                ) from exc

            mid = len(chunk) // 2
            # Prefer paragraph boundary near the midpoint.
            split_at = chunk.rfind("\n\n", 0, mid + 200)
            if split_at < len(chunk) // 4:
                split_at = mid
            left, right = chunk[:split_at].strip(), chunk[split_at:].strip()
            if not left or not right:
                raise RuntimeError(f"Ollama timed out and could not split chunk: {exc}") from exc

            self.on_log(
                f"Ollama timed out on {len(chunk)} chars. "
                f"Retrying as two halves ({len(left)} + {len(right)})..."
            )
            left_out = await self._translate_with_ollama_retries(
                left, direction, glossary, title, depth + 1
            )
            right_out = await self._translate_with_ollama_retries(
                right, direction, glossary, f"{title} (cont.)", depth + 1
            )
            return f"{left_out.strip()}\n\n{right_out.strip()}"
        except Exception as exc:
            raise RuntimeError(
                f"Both translation providers failed. Ollama error: {exc}"
            ) from exc

    @staticmethod
    def _should_failover(exc: Exception) -> bool:
        message = str(exc).lower()
        return any(hint in message for hint in _FAILOVER_HINTS)

    def _chunk_text(self, text: str, max_chars: int) -> list[str]:
        if len(text) <= max_chars:
            return [text]
        overlap = self.settings.translation.chunk_overlap_chars
        chunks: list[str] = []
        start = 0
        while start < len(text):
            end = min(len(text), start + max_chars)
            if end < len(text):
                split_at = text.rfind("\n\n", start, end)
                if split_at > start + max_chars // 2:
                    end = split_at
            chunks.append(text[start:end])
            if end >= len(text):
                break
            start = max(end - overlap, start + 1)
        return chunks
