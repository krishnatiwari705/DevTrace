"""Minimal Gemini structured-output adapter with sanitized failures."""

from __future__ import annotations

from typing import Protocol

import httpx

from devtrace.config import AISettings
from devtrace.models.investigation import ProviderInvestigation


class InvestigationProvider(Protocol):
    """Provider abstraction that accepts only pre-redacted, bounded context."""

    def investigate(self, prompt: str) -> ProviderInvestigation:
        """Return validated structured hypotheses or raise a safe provider error."""


class ProviderUnavailableError(Exception):
    """Safe provider failure that must trigger deterministic fallback."""


class GeminiProvider:
    """Gemini REST adapter using JSON schema output and a strict timeout."""

    _base_url = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(self, settings: AISettings, client: httpx.Client | None = None) -> None:
        if not settings.api_key:
            raise ProviderUnavailableError()
        self._model = settings.model
        self._client = client or httpx.Client(timeout=httpx.Timeout(settings.timeout_seconds))
        self._owns_client = client is None
        self._api_key = settings.api_key

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def investigate(self, prompt: str) -> ProviderInvestigation:
        """Request JSON-only hypotheses without exposing API failures to callers."""
        payload = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseJsonSchema": ProviderInvestigation.model_json_schema(),
                "temperature": 0.0,
                "maxOutputTokens": 1024,
            },
        }
        try:
            response = self._client.post(
                f"{self._base_url}/models/{self._model}:generateContent",
                headers={"x-goog-api-key": self._api_key},
                json=payload,
            )
        except httpx.RequestError as exc:
            raise ProviderUnavailableError() from exc
        if response.status_code >= 400:
            raise ProviderUnavailableError()
        try:
            candidate = response.json()["candidates"][0]
            text = candidate["content"]["parts"][0]["text"]
            return ProviderInvestigation.model_validate_json(text)
        except (IndexError, KeyError, TypeError, ValueError) as exc:
            raise ProviderUnavailableError() from exc
