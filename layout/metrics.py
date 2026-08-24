"""Font-metric based text wrapping and height measurement."""

from __future__ import annotations

from dataclasses import dataclass

import fitz

from utils.logging_setup import get_logger

logger = get_logger(__name__)


@dataclass
class WrapResult:
    lines: list[str]
    height: float
    line_height: float


def load_font(font_path: str | None) -> fitz.Font:
    """Load a measurable font; falls back to built-in Helvetica metrics."""
    if font_path:
        try:
            return fitz.Font(fontfile=font_path)
        except Exception as exc:
            logger.warning("Could not load font %s (%s); using helv", font_path, exc)
    return fitz.Font("helv")


def measure_wrapped_height(
    text: str,
    font: fitz.Font,
    fontsize: float,
    width: float,
    line_gap_factor: float = 1.3,
) -> float:
    """Return the rendered height of wrapped ``text`` inside ``width``."""
    result = wrap_text(text, font, fontsize, width, line_gap_factor)
    return result.height


def wrap_text(
    text: str,
    font: fitz.Font,
    fontsize: float,
    width: float,
    line_gap_factor: float = 1.3,
) -> WrapResult:
    """Wrap text using real glyph widths from ``font.text_length``."""
    clean = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    line_height = max(fontsize * line_gap_factor, fontsize)
    if not clean:
        return WrapResult(lines=[], height=0.0, line_height=line_height)

    usable_width = max(width, fontsize)
    lines: list[str] = []
    for paragraph in clean.split("\n"):
        if not paragraph.strip():
            lines.append("")
            continue
        lines.extend(_wrap_paragraph(paragraph.strip(), font, fontsize, usable_width))

    if not lines:
        lines = [""]
    height = len(lines) * line_height
    return WrapResult(lines=lines, height=height, line_height=line_height)


def split_text_to_height(
    text: str,
    font: fitz.Font,
    fontsize: float,
    width: float,
    max_height: float,
    line_gap_factor: float = 1.3,
) -> tuple[str, str]:
    """Split text into (fits_now, remainder) using wrapped line boundaries."""
    wrapped = wrap_text(text, font, fontsize, width, line_gap_factor)
    if wrapped.height <= max_height or not wrapped.lines:
        return text.strip(), ""

    line_height = wrapped.line_height
    max_lines = max(1, int(max_height // line_height))
    head_lines = wrapped.lines[:max_lines]
    tail_lines = wrapped.lines[max_lines:]
    # Prefer breaking after a blank line / sentence end when possible.
    for i in range(len(head_lines) - 1, max(0, len(head_lines) - 4), -1):
        if head_lines[i] == "" or head_lines[i].endswith((".", "!", "?", "。", "！", "？")):
            head_lines = wrapped.lines[: i + 1]
            tail_lines = wrapped.lines[i + 1 :]
            break

    head = "\n".join(head_lines).strip()
    tail = "\n".join(tail_lines).strip()
    if not head and wrapped.lines:
        head = wrapped.lines[0]
        tail = "\n".join(wrapped.lines[1:]).strip()
    return head, tail


def _wrap_paragraph(text: str, font: fitz.Font, fontsize: float, width: float) -> list[str]:
    if _mostly_cjk(text):
        return _wrap_cjk(text, font, fontsize, width)
    return _wrap_latin(text, font, fontsize, width)


def _wrap_latin(text: str, font: fitz.Font, fontsize: float, width: float) -> list[str]:
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if font.text_length(candidate, fontsize=fontsize) <= width:
            current = candidate
        else:
            lines.append(current)
            current = word
            # Hard-break extremely long tokens.
            while font.text_length(current, fontsize=fontsize) > width and len(current) > 1:
                cut = _fit_prefix(current, font, fontsize, width)
                lines.append(current[:cut])
                current = current[cut:]
    if current:
        lines.append(current)
    return lines


def _wrap_cjk(text: str, font: fitz.Font, fontsize: float, width: float) -> list[str]:
    lines: list[str] = []
    current = ""
    for ch in text:
        candidate = current + ch
        if font.text_length(candidate, fontsize=fontsize) <= width or not current:
            current = candidate
        else:
            lines.append(current)
            current = ch
    if current:
        lines.append(current)
    return lines or [""]


def _fit_prefix(text: str, font: fitz.Font, fontsize: float, width: float) -> int:
    lo, hi = 1, len(text)
    best = 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if font.text_length(text[:mid], fontsize=fontsize) <= width:
            best = mid
            lo = mid + 1
        else:
            hi = mid - 1
    return max(1, best)


def _mostly_cjk(text: str) -> bool:
    letters = [ch for ch in text if not ch.isspace()]
    if not letters:
        return False
    cjk = sum(1 for ch in letters if _is_cjk(ch))
    return (cjk / len(letters)) >= 0.4


def _is_cjk(ch: str) -> bool:
    code = ord(ch)
    return 0x4E00 <= code <= 0x9FFF or 0x3400 <= code <= 0x4DBF
