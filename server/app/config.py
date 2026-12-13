"""Application configuration for the Producer-Consumer Lab backend."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = SERVER_DIR.parent
DATA_DIR = PROJECT_ROOT / "data"
CLIENT_DIST_DIR = PROJECT_ROOT / "client" / "dist"


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded from environment variables with local defaults."""

    app_title: str = "Producer-Consumer Lab API"
    db_path: Path = Path(os.getenv("CPP_SIM_DB_PATH", str(DATA_DIR / "app.db")))
    ollama_base_url: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
    ollama_model: str = os.getenv("OLLAMA_MODEL", "qwen2.5:3b-instruct")
    ollama_fallback_model: str = os.getenv("OLLAMA_FALLBACK_MODEL", "qwen2.5:3b")
    ollama_timeout_seconds: float = float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "180.0"))
    tick_interval_seconds: float = float(os.getenv("SIM_TICK_SECONDS", "0.25"))


settings = Settings()
