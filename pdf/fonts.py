"""Font resolution for Latin and CJK output."""

from __future__ import annotations

import os
from pathlib import Path

from config.settings import Settings
from models.job import TranslationDirection
from utils.logging_setup import get_logger

logger = get_logger(__name__)

# Prefer smaller CJK faces first to reduce embed size; YaHei last (very large TTC).
_CJK_CANDIDATES = [
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    r"C:\Windows\Fonts\NotoSansSC-Regular.otf",
    r"C:\Windows\Fonts\msyh.ttc",  # Microsoft YaHei — large; last resort
    r"C:\Windows\Fonts\msyhbd.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/PingFang.ttc",
]


def resolve_text_font(
    settings: Settings,
    *,
    direction: TranslationDirection | None = None,
    prefer_cjk: bool | None = None,
) -> tuple[str | None, str]:
    """Return (font_path_or_None, fontname_for_pymupdf).

    English output uses built-in Helvetica (no file embed).
    Chinese output embeds a CJK font once at the document level.
    """
    needs_cjk = prefer_cjk
    if needs_cjk is None:
        if direction == TranslationDirection.EN_TO_ZH:
            needs_cjk = True
        elif direction == TranslationDirection.ZH_TO_EN:
            needs_cjk = False
        else:
            needs_cjk = True

    if not needs_cjk:
        return None, "helv"

    configured = (settings.paths.cjk_font_path or "").strip()
    if configured:
        path = Path(configured)
        if not path.is_absolute():
            from config.settings import PROJECT_ROOT

            path = PROJECT_ROOT / path
        if path.exists():
            return str(path), "CustomCJK"

    for candidate in _CJK_CANDIDATES:
        if os.path.exists(candidate):
            return candidate, "CJKFont"

    logger.warning("No CJK font found; falling back to helv (Chinese may not render).")
    return None, "helv"
