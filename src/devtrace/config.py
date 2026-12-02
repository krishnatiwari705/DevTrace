
"""Runtime configuration loaded from environment variables and project .env."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(dotenv_path=PROJECT_ROOT / ".env", override=False)


class GitHubConfigurationError(Exception):
    """Raised when GitHub integration is enabled without safe configuration."""


class DatabaseConfigurationError(Exception):
    """Raised when database configuration is invalid or incomplete."""


@dataclass(frozen=True)
class GitHubSettings:
    """Non-secret GitHub client settings."""

    token: str = field(repr=False)
    api_base_url: str = "https://api.github.com"

    @classmethod
    def from_environment(cls) -> "GitHubSettings":
        token = os.environ.get("DEVTRACE_GITHUB_TOKEN", "").strip()
        if not token:
            raise GitHubConfigurationError(
                "GitHub integration is not configured. Set DEVTRACE_GITHUB_TOKEN."
            )
        return cls(token=token)


@dataclass(frozen=True)
class AISettings:
    """Controls for the optional Gemini investigation provider."""

    enabled: bool
    api_key: str | None = field(repr=False)
    model: str
    timeout_seconds: float

    @classmethod
    def from_environment(cls) -> "AISettings":
        enabled = (
            os.environ.get("DEVTRACE_AI_ENABLED", "false").lower()
            in {"1", "true", "yes"}
        )
        api_key = os.environ.get("GEMINI_API_KEY", "").strip() or None
        model = os.environ.get(
            "DEVTRACE_GEMINI_MODEL", "gemini-2.5-flash"
        ).strip()

        try:
            timeout_seconds = float(
                os.environ.get("DEVTRACE_GEMINI_TIMEOUT_SECONDS", "15")
            )
        except ValueError:
            timeout_seconds = 15.0

        return cls(
            enabled=enabled,
            api_key=api_key,
            model=model or "gemini-2.5-flash",
            timeout_seconds=min(max(timeout_seconds, 1.0), 30.0),
        )


@dataclass(frozen=True)
class RAGSettings:
    """Configuration for optional local RAG knowledge retrieval."""

    enabled: bool
    api_key: str | None = field(repr=False)
    embedding_model: str
    persist_directory: str

    @classmethod
    def from_environment(cls) -> "RAGSettings":
        enabled = (
            os.environ.get("DEVTRACE_RAG_ENABLED", "false").lower()
            in {"1", "true", "yes"}
        )
        api_key = os.environ.get("GEMINI_API_KEY", "").strip() or None
        embedding_model = os.environ.get(
            "DEVTRACE_EMBEDDING_MODEL", "gemini-embedding-2"
        ).strip()
        persist_directory = os.environ.get(
            "DEVTRACE_RAG_PERSIST_DIRECTORY", ".devtrace/chroma"
        ).strip()

        return cls(
            enabled=enabled,
            api_key=api_key,
            embedding_model=embedding_model or "gemini-embedding-2",
            persist_directory=persist_directory or ".devtrace/chroma",
        )


@dataclass(frozen=True)
class DatabaseSettings:
    """PostgreSQL connection settings. The URL is excluded from repr."""

    enabled: bool
    database_url: str | None = field(default=None, repr=False)
    echo: bool = False

    @classmethod
    def from_environment(cls) -> "DatabaseSettings":
        enabled = (
            os.environ.get("DEVTRACE_DATABASE_ENABLED", "false").lower()
            in {"1", "true", "yes"}
        )
        database_url = os.environ.get("DEVTRACE_DATABASE_URL", "").strip() or None

        if enabled and not database_url:
            raise DatabaseConfigurationError(
                "PostgreSQL is enabled but DEVTRACE_DATABASE_URL is not configured."
            )

        if database_url:
            if database_url.startswith("postgres://"):
                database_url = database_url.replace(
                    "postgres://", "postgresql+psycopg://", 1
                )
            elif database_url.startswith("postgresql://"):
                database_url = database_url.replace(
                    "postgresql://", "postgresql+psycopg://", 1
                )

        echo = (
            os.environ.get("DEVTRACE_DATABASE_ECHO", "false").lower()
            in {"1", "true", "yes"}
        )

        return cls(
            enabled=enabled,
            database_url=database_url,
            echo=echo,
        )
