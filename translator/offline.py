"""Identity / offline translator for development and tests without AI providers."""

from __future__ import annotations

from models.job import TranslationDirection


def identity_translate(text: str, direction: TranslationDirection) -> str:
    """Return text tagged with direction — useful for rebuild smoke tests."""
    tag = "ZH" if direction == TranslationDirection.EN_TO_ZH else "EN"
    return "\n\n".join(f"[{tag}] {para}" for para in text.split("\n\n") if para.strip())
