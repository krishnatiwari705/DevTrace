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
