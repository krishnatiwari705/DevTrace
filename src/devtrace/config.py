"""Runtime configuration sourced from environment variables only."""

from __future__ import annotations

import os
from dataclasses import dataclass


class GitHubConfigurationError(Exception):
    """Raised when GitHub integration is enabled without safe configuration."""


@dataclass(frozen=True)
class GitHubSettings:
    """Non-secret GitHub client settings for the read-only integration."""

    token: str
    api_base_url: str = "https://api.github.com"

    @classmethod
    def from_environment(cls) -> "GitHubSettings":
        """Load the token without logging, serializing, or persisting it."""
        token = os.environ.get("DEVTRACE_GITHUB_TOKEN", "").strip()
        if not token:
            raise GitHubConfigurationError(
                "GitHub integration is not configured. Set DEVTRACE_GITHUB_TOKEN."
            )
        return cls(token=token)


@dataclass(frozen=True)
class AISettings:
    """Non-secret controls for the optional Gemini investigation provider."""

    enabled: bool
    api_key: str | None
    model: str
    timeout_seconds: float

    @classmethod
    def from_environment(cls) -> "AISettings":
        """Load optional AI settings without serializing the API key."""
        enabled = os.environ.get("DEVTRACE_AI_ENABLED", "false").lower() in {"1", "true", "yes"}
        api_key = os.environ.get("GEMINI_API_KEY", "").strip() or None
        model = os.environ.get("DEVTRACE_GEMINI_MODEL", "gemini-2.5-flash").strip()
        try:
            timeout_seconds = float(os.environ.get("DEVTRACE_GEMINI_TIMEOUT_SECONDS", "15"))
        except ValueError:
            timeout_seconds = 15.0
        return cls(
            enabled=enabled,
            api_key=api_key,
            model=model or "gemini-2.5-flash",
            timeout_seconds=min(max(timeout_seconds, 1.0), 30.0),
        )
