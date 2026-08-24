"""Logging helpers."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from config.settings import Settings, get_settings


def setup_logging(settings: Settings | None = None) -> logging.Logger:
    """Configure root + app logger with console and rotating file handlers."""
    cfg = settings or get_settings()
    logs_dir = cfg.logs_path
    logs_dir.mkdir(parents=True, exist_ok=True)

    level = getattr(logging, cfg.app.log_level.upper(), logging.INFO)
    logger = logging.getLogger("book_translator")
    logger.setLevel(level)
    logger.handlers.clear()

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    console.setLevel(level)
    logger.addHandler(console)

    file_handler = RotatingFileHandler(
        logs_dir / "app.log",
        maxBytes=2_000_000,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(level)
    logger.addHandler(file_handler)

    return logger


def get_logger(name: str = "book_translator") -> logging.Logger:
    return logging.getLogger(name)
