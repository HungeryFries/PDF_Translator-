"""Dictionary loading for optional terminology overrides."""

from __future__ import annotations

from pathlib import Path

from utils.logging_setup import get_logger

logger = get_logger(__name__)


def load_dictionaries(dictionary_dir: Path | str) -> dict[str, str]:
    """Load all ``*.txt`` glossary files from a directory.

    Supported line formats:
    - ``source<TAB>target``
    - ``source=target``
    - ``source => target``

    Blank lines and ``#`` comments are ignored. Missing/empty folders
    return an empty dict so translation still works.
    """
    root = Path(dictionary_dir)
    glossary: dict[str, str] = {}
    if not root.exists() or not root.is_dir():
        logger.info("Dictionary directory missing: %s", root)
        return glossary

    for path in sorted(root.glob("*.txt")):
        try:
            glossary.update(_parse_file(path))
        except Exception as exc:
            logger.warning("Failed to read dictionary %s: %s", path.name, exc)
    return glossary


def _parse_file(path: Path) -> dict[str, str]:
    entries: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        source = target = None
        if "\t" in line:
            source, target = line.split("\t", 1)
        elif "=>" in line:
            source, target = line.split("=>", 1)
        elif "=" in line:
            source, target = line.split("=", 1)
        if source is None or target is None:
            continue
        source, target = source.strip(), target.strip()
        if source and target:
            entries[source] = target
    return entries


def format_glossary_for_prompt(glossary: dict[str, str], limit: int = 80) -> str:
    """Render glossary entries for inclusion in a translation prompt."""
    if not glossary:
        return ""
    lines = [f"- {src} → {dst}" for src, dst in list(glossary.items())[:limit]]
    return "Preferred terminology:\n" + "\n".join(lines)
