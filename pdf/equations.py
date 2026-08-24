"""Heuristics for detecting equation-like text that must not be translated."""

from __future__ import annotations

import re

# Common TeX / math font family fragments seen in digital books.
_MATH_FONT_HINTS = (
    "cmr",
    "cmmi",
    "cmsy",
    "cmex",
    "msam",
    "msbm",
    "symbol",
    "stix",
    "asana",
    "latinmodernmath",
    "cambria math",
    "dejavumath",
    "xits",
)

_EQUATION_CHARS = re.compile(
    r"[=≈≠≤≥±∞∑∏∫√∂∇α-ωΑ-Ω\\\^{}_]"
)


def looks_like_equation(text: str, font_name: str = "") -> bool:
    """Return True when a span is likely mathematical notation."""
    cleaned = text.strip()
    if not cleaned:
        return False

    font_l = (font_name or "").lower().replace(" ", "")
    if any(hint.replace(" ", "") in font_l for hint in _MATH_FONT_HINTS):
        return True

    # Short symbol-heavy lines are usually equations or formulas.
    if len(cleaned) <= 80:
        symbol_hits = len(_EQUATION_CHARS.findall(cleaned))
        letters = sum(ch.isalpha() for ch in cleaned)
        if symbol_hits >= 2 and (letters == 0 or symbol_hits / max(1, len(cleaned)) > 0.15):
            return True

    # LaTeX-like fragments
    if "$" in cleaned or "\\frac" in cleaned or "\\sum" in cleaned:
        return True

    return False
