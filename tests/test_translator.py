"""Tests for hybrid translator failover, chunking, and Ollama timeout retries."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.mark.asyncio
async def test_failover_to_ollama(monkeypatch: pytest.MonkeyPatch) -> None:
    from config.settings import Settings
    from models.job import TranslationDirection
    from translator.service import TranslationService

    settings = Settings(
        gemini_api_key="fake-key",
        features={"gemini_enabled": True, "ollama_enabled": True},
    )
    logs: list[str] = []
    service = TranslationService(settings=settings, on_log=logs.append)

    def boom(_prompt: str) -> str:
        raise RuntimeError("429 quota exceeded")

    def ok(_prompt: str) -> str:
        return "你好世界"

    monkeypatch.setattr(service.gemini, "translate", boom)
    monkeypatch.setattr(service.ollama, "translate", ok)

    result = await service.translate_chapter(
        "Hello world",
        TranslationDirection.EN_TO_ZH,
    )
    assert result == "你好世界"
    assert any("Gemini unavailable" in msg for msg in logs)
    assert any("Switching to local translator" in msg for msg in logs)


def test_ollama_uses_smaller_chunk_limit() -> None:
    from config.settings import Settings
    from translator.service import TranslationService

    settings = Settings(
        gemini_api_key="",
        features={"gemini_enabled": True, "ollama_enabled": True},
        translation={
            "max_chapter_chars": 12000,
            "ollama_max_chars": 2500,
            "chunk_overlap_chars": 0,
        },
    )
    service = TranslationService(settings=settings)
    assert service._chunk_limit() == 2500

    # Build a chapter larger than ollama_max_chars with paragraph breaks.
    paragraph = "Hello world. " * 40  # ~520 chars
    text = "\n\n".join([paragraph] * 8)  # ~4160 chars
    chunks = service._chunk_text(text, service._chunk_limit())
    assert len(chunks) >= 2
    assert all(len(c) <= 2500 + 50 for c in chunks)  # allow soft paragraph boundary


@pytest.mark.asyncio
async def test_ollama_timeout_halves_and_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    from config.settings import Settings
    from models.job import TranslationDirection
    from translator.ollama_provider import OllamaTimeoutError
    from translator.service import TranslationService

    settings = Settings(
        gemini_api_key="",
        features={"gemini_enabled": False, "ollama_enabled": True},
        translation={"ollama_timeout_retries": 2, "ollama_max_chars": 5000},
    )
    logs: list[str] = []
    service = TranslationService(settings=settings, on_log=logs.append)

    calls: list[int] = []

    def flaky(prompt: str) -> str:
        # Prompt includes the source text; measure approximate size.
        calls.append(len(prompt))
        # First call times out; subsequent (halved) calls succeed.
        if len(calls) == 1:
            raise OllamaTimeoutError("idle read timeout")
        return f"OK-{len(calls)}"

    monkeypatch.setattr(service.ollama, "translate", flaky)

    source = ("Paragraph one with enough text to split.\n\n" * 20) + (
        "Paragraph two continues the story here.\n\n" * 20
    )
    result = await service.translate_chapter(source, TranslationDirection.EN_TO_ZH)

    assert "OK-" in result
    assert len(calls) >= 3  # 1 timeout + at least 2 halved successes
    assert any("Retrying as two halves" in msg for msg in logs)


def test_compact_prompt_is_shorter() -> None:
    from models.job import TranslationDirection
    from translator.prompts import build_chapter_prompt

    text = "Once upon a time."
    full = build_chapter_prompt(text, TranslationDirection.EN_TO_ZH, compact=False)
    compact = build_chapter_prompt(text, TranslationDirection.EN_TO_ZH, compact=True)
    assert len(compact) < len(full)
    assert "TRANSLATION:" in compact
