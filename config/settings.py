"""Application settings loaded from YAML + environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class AppSettings(BaseModel):
    name: str = "AI Book Translator"
    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"


class PathSettings(BaseModel):
    temp_dir: str = "temp"
    output_dir: str = "output"
    logs_dir: str = "logs"
    dictionary_dir: str = "dictionary"
    cjk_font_path: str = ""


class FeatureSettings(BaseModel):
    dictionary_enabled: bool = True
    ocr_enabled: bool = True
    gemini_enabled: bool = True
    ollama_enabled: bool = True


class TranslationSettings(BaseModel):
    default_direction: Literal["en_to_zh", "zh_to_en"] = "en_to_zh"
    max_chapter_chars: int = 12000
    ollama_max_chars: int = 2500
    chunk_overlap_chars: int = 200
    ollama_timeout_retries: int = 2


class GeminiSettings(BaseModel):
    model: str = "gemini-2.0-flash"
    timeout_seconds: int = 120
    max_retries: int = 2


class OllamaSettings(BaseModel):
    base_url: str = "http://127.0.0.1:11434"
    model: str = "qwen3:8b"
    timeout_seconds: int = 600
    connect_timeout_seconds: float = 10.0
    read_timeout_seconds: float = 120.0
    temperature: float = 0.2
    num_ctx: int = 4096
    num_predict: int = 2048
    think: bool = False
    keep_alive: str = "10m"


class OcrSettings(BaseModel):
    lang: str = "eng+chi_sim"
    dpi: int = 200


class LayoutSettings(BaseModel):
    heading_size_ratio: float = 1.35
    min_font_scale: float = 0.85
    overflow_line_gap: float = 4.0
    line_gap_factor: float = 1.3
    paragraph_spacing: float = 8.0
    heading_spacing_after: float = 14.0
    top_margin_ratio: float = 0.08
    bottom_margin_ratio: float = 0.08
    side_margin_ratio: float = 0.06
    max_output_mb: float = 200.0


class Settings(BaseSettings):
    """Root settings. Secrets come from .env; structure from settings.yaml."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")

    app: AppSettings = Field(default_factory=AppSettings)
    paths: PathSettings = Field(default_factory=PathSettings)
    features: FeatureSettings = Field(default_factory=FeatureSettings)
    translation: TranslationSettings = Field(default_factory=TranslationSettings)
    gemini: GeminiSettings = Field(default_factory=GeminiSettings)
    ollama: OllamaSettings = Field(default_factory=OllamaSettings)
    ocr: OcrSettings = Field(default_factory=OcrSettings)
    layout: LayoutSettings = Field(default_factory=LayoutSettings)

    def resolve_path(self, relative: str) -> Path:
        path = Path(relative)
        if path.is_absolute():
            return path
        return PROJECT_ROOT / path

    @property
    def temp_path(self) -> Path:
        return self.resolve_path(self.paths.temp_dir)

    @property
    def output_path(self) -> Path:
        return self.resolve_path(self.paths.output_dir)

    @property
    def logs_path(self) -> Path:
        return self.resolve_path(self.paths.logs_dir)

    @property
    def dictionary_path(self) -> Path:
        return self.resolve_path(self.paths.dictionary_dir)


def _load_yaml() -> dict[str, Any]:
    yaml_path = PROJECT_ROOT / "config" / "settings.yaml"
    if not yaml_path.exists():
        return {}
    with yaml_path.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    return data if isinstance(data, dict) else {}


@lru_cache
def get_settings() -> Settings:
    data = _load_yaml()
    return Settings(**data)


def ensure_runtime_dirs(settings: Settings | None = None) -> None:
    """Create temp/output/logs/dictionary directories if missing."""
    cfg = settings or get_settings()
    for path in (cfg.temp_path, cfg.output_path, cfg.logs_path, cfg.dictionary_path):
        path.mkdir(parents=True, exist_ok=True)
