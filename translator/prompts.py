"""Prompt builders for chapter-level translation."""

from __future__ import annotations

from dictionary.loader import format_glossary_for_prompt
from models.job import TranslationDirection


def _languages(direction: TranslationDirection) -> tuple[str, str]:
    if direction == TranslationDirection.EN_TO_ZH:
        return "English", "Simplified Chinese"
    return "Simplified Chinese", "English"


def build_chapter_prompt(
    chapter_text: str,
    direction: TranslationDirection,
    glossary: dict[str, str] | None = None,
    chapter_title: str = "",
    *,
    compact: bool = False,
) -> str:
    """Build a translation prompt.

    ``compact=True`` uses a shorter instruction block for local models
    (fewer prompt tokens → faster Ollama responses).
    """
    if compact:
        return build_ollama_prompt(chapter_text, direction, glossary, chapter_title)
    return build_gemini_prompt(chapter_text, direction, glossary, chapter_title)


def build_gemini_prompt(
    chapter_text: str,
    direction: TranslationDirection,
    glossary: dict[str, str] | None = None,
    chapter_title: str = "",
) -> str:
    src_lang, tgt_lang = _languages(direction)
    glossary_block = format_glossary_for_prompt(glossary or {})
    title_line = f"Chapter title: {chapter_title}\n" if chapter_title else ""

    return f"""You are a professional literary and technical book translator.

Translate the following chapter from {src_lang} to {tgt_lang}.

Requirements:
- Sound natural, not overly literal.
- Preserve character names, terminology, and writing style.
- Keep consistency with the glossary when provided.
- Do NOT translate equations, formulas, LaTeX, or code.
- Do NOT add commentary, notes, or markdown fences.
- Preserve paragraph breaks (separate paragraphs with a blank line).
- Translate titles, headings, captions, footnotes, and references that appear in the text.

{glossary_block}

{title_line}
SOURCE CHAPTER:
{chapter_text}

TRANSLATION:"""


def build_ollama_prompt(
    chapter_text: str,
    direction: TranslationDirection,
    glossary: dict[str, str] | None = None,
    chapter_title: str = "",
) -> str:
    src_lang, tgt_lang = _languages(direction)
    glossary_block = format_glossary_for_prompt(glossary or {}, limit=40)
    title_line = f"Title: {chapter_title}\n" if chapter_title else ""

    return f"""Translate {src_lang} to {tgt_lang}. Natural style. Keep names/terms.
Do not translate equations/code. No commentary. Keep blank-line paragraph breaks.
{glossary_block}
{title_line}
TEXT:
{chapter_text}

TRANSLATION:"""
