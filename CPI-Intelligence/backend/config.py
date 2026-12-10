"""Application configuration and structured logging setup."""

from __future__ import annotations

import logging
import sys
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Typed application settings loaded from environment variables or `.env`."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["development", "testing", "production"] = Field(default="development")
    log_level: str = Field(default="INFO")

    database_url: str = Field(
        default="postgresql+psycopg2://cpi_user:cpi_local_dev_password@127.0.0.1:5433/cpi_intelligence"
    )
    test_database_url: str = Field(default="sqlite:///./cpi_test.db")

    neo4j_uri: str = Field(default="bolt://localhost:7687")
    neo4j_user: str = Field(default="neo4j")
    neo4j_password: str = Field(default="cpi_neo4j_dev_password")

    ollama_base_url: str = Field(default="http://localhost:11434")
    ollama_model: str = Field(default="qwen3:4b")
    llm_timeout_seconds: int = Field(default=20)

    raw_data_dir: Path = Field(default=PROJECT_ROOT / "data" / "raw" / "cpi")
    processed_data_dir: Path = Field(default=PROJECT_ROOT / "data" / "processed")
    reports_dir: Path = Field(default=PROJECT_ROOT / "reports" / "data_profile")

    @property
    def active_database_url(self) -> str:
        """Return the test database URL when running in testing mode."""
        if self.app_env == "testing":
            return self.test_database_url
        return self.database_url


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()


def configure_logging(level: str | None = None) -> logging.Logger:
    """Configure structured root logging and return the platform logger."""
    resolved_level = (level or get_settings().log_level).upper()
    logging.basicConfig(
        level=getattr(logging, resolved_level, logging.INFO),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        stream=sys.stdout,
        force=True,
    )
    return logging.getLogger("cpi_intelligence")
