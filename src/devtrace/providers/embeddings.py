
"""Gemini embedding adapter for DevTrace retrieval."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Protocol

import httpx


class EmbeddingProviderError(Exception):
    """Safe error raised when embedding generation fails."""


class EmbeddingProvider(Protocol):
    """Interface shared by production and test embedding providers."""

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Generate embeddings for indexed knowledge documents."""

    def embed_query(self, text: str) -> list[float]:
        """Generate an embedding for a retrieval query."""


class GeminiEmbeddingProvider:
    """REST adapter for Gemini Embedding 2."""

    _base_url = "https://generativelanguage.googleapis.com/v1beta"
    _dimensions = 768
    _max_text_characters = 20_000

    def __init__(
        self,
        api_key: str,
        *,
        model: str = "gemini-embedding-2",
        timeout_seconds: float = 15.0,
        client: httpx.Client | None = None,
    ) -> None:
        if not isinstance(api_key, str) or not api_key.strip():
            raise EmbeddingProviderError("Embedding provider is not configured.")

        self._api_key = api_key
        self._model = model
        self._client = client or httpx.Client(
            timeout=httpx.Timeout(min(max(timeout_seconds, 1.0), 30.0))
        )
        self._owns_client = client is None

    def close(self) -> None:
        """Close the HTTP client only when this adapter owns it."""
        if self._owns_client:
            self._client.close()

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed documents using Gemini's asymmetric retrieval format."""
        if not texts:
            return []

        return [
            self._embed(f"title: none | text: {self._validate_text(text)}")
            for text in texts
        ]

    def embed_query(self, text: str) -> list[float]:
        """Embed a search query using Gemini's search-result task format."""
        validated = self._validate_text(text)
        return self._embed(f"task: search result | query: {validated}")

    def _embed(self, text: str) -> list[float]:
        try:
            response = self._client.post(
                f"{self._base_url}/models/{self._model}:embedContent",
                headers={
                    "x-goog-api-key": self._api_key,
                    "Content-Type": "application/json",
                },
                json={
                    "content": {"parts": [{"text": text}]},
                    "output_dimensionality": self._dimensions,
                },
            )
            response.raise_for_status()
            values = response.json()["embedding"]["values"]

            if not isinstance(values, list) or len(values) != self._dimensions:
                raise EmbeddingProviderError(
                    "Embedding provider returned an invalid vector."
                )

            vector = [float(value) for value in values]
            if not all(math.isfinite(value) for value in vector):
                raise EmbeddingProviderError(
                    "Embedding provider returned an invalid vector."
                )

            return vector

        except EmbeddingProviderError:
            raise
        except (httpx.HTTPError, KeyError, TypeError, ValueError, IndexError) as exc:
            raise EmbeddingProviderError(
                "Gemini embedding generation failed."
            ) from exc

    @classmethod
    def _validate_text(cls, text: str) -> str:
        if not isinstance(text, str) or not text.strip():
            raise EmbeddingProviderError("Embedding input must not be empty.")

        if len(text) > cls._max_text_characters:
            raise EmbeddingProviderError("Embedding input exceeds the size limit.")

        return text.strip()
