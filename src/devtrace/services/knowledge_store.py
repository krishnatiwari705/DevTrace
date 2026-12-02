
"""Persistent ChromaDB storage for curated CI/CD knowledge."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import chromadb

from devtrace.providers.embeddings import EmbeddingProvider
from devtrace.services.knowledge_chunker import KnowledgeChunk


_COLLECTION_NAME = "devtrace_ci_knowledge"
_MAX_RESULTS = 10


class KnowledgeStoreError(Exception):
    """Safe error raised when knowledge storage or retrieval fails."""


@dataclass(frozen=True)
class RetrievedKnowledge:
    """A retrieved reference with its source metadata."""

    chunk_id: str
    document_id: str
    category: str
    title: str
    source: str
    content: str
    distance: float


class ChromaKnowledgeStore:
    """Store and retrieve curated knowledge using external embeddings."""

    def __init__(
        self,
        persist_directory: str,
        embedding_provider: EmbeddingProvider,
    ) -> None:
        if not isinstance(persist_directory, str) or not persist_directory.strip():
            raise ValueError("Persistence directory must not be empty")

        self._embedding_provider = embedding_provider
        self._closed = False
        self._client = None
        self._collection = None

        try:
            self._client = chromadb.PersistentClient(path=persist_directory)
            self._collection = self._client.get_or_create_collection(
                name=_COLLECTION_NAME,
                metadata={"hnsw:space": "cosine"},
            )
        except Exception as exc:
            self._client = None
            self._collection = None
            self._closed = True
            raise KnowledgeStoreError(
                "Knowledge database could not be initialized."
            ) from exc

    def close(self) -> None:
        """Mark the store closed and release its Python references.

        ChromaDB PersistentClient does not expose a general public close()
        operation. Dropping these references is not presented as a database
        shutdown operation.
        """
        if self._closed:
            return

        self._closed = True
        self._collection = None
        self._client = None

    def _ensure_open(self) -> None:
        if self._closed or self._collection is None:
            raise KnowledgeStoreError("Knowledge store is closed.")

    @staticmethod
    def _validate_embeddings(
        embeddings: Sequence[Sequence[float]],
        expected_count: int,
    ) -> None:
        """Validate embedding count, dimensions, and numeric values."""
        if len(embeddings) != expected_count:
            raise KnowledgeStoreError(
                "Embedding count does not match document count."
            )

        if not embeddings:
            return

        dimensions = len(embeddings[0])

        if dimensions == 0:
            raise KnowledgeStoreError("Embedding dimensions must not be empty.")

        for embedding in embeddings:
            if len(embedding) != dimensions:
                raise KnowledgeStoreError(
                    "Embedding dimensions are inconsistent."
                )

            for value in embedding:
                if (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(value)
                ):
                    raise KnowledgeStoreError(
                        "Embedding contains an invalid numeric value."
                    )

    @staticmethod
    def _metadata(chunk: KnowledgeChunk) -> dict[str, str]:
        return {
            "document_id": chunk.document_id,
            "category": chunk.category,
            "title": chunk.title,
            "source": chunk.source,
        }

    def index_chunks(self, chunks: Sequence[KnowledgeChunk]) -> int:
        """Embed and upsert curated chunks using stable identifiers."""
        self._ensure_open()

        if not chunks:
            return 0

        try:
            ids = [chunk.chunk_id for chunk in chunks]

            if len(ids) != len(set(ids)):
                raise KnowledgeStoreError(
                    "Duplicate chunk identifiers supplied."
                )

            documents = [chunk.content for chunk in chunks]
            embeddings = self._embedding_provider.embed_documents(documents)

            self._validate_embeddings(embeddings, len(chunks))

            self._collection.upsert(
                ids=ids,
                embeddings=embeddings,
                documents=documents,
                metadatas=[self._metadata(chunk) for chunk in chunks],
            )

            return len(chunks)

        except KnowledgeStoreError:
            raise
        except Exception as exc:
            raise KnowledgeStoreError(
                "Knowledge documents could not be indexed."
            ) from exc

    def sync_chunks(self, chunks: Sequence[KnowledgeChunk]) -> int:
        """Synchronize the collection with the supplied curated chunk snapshot.

        Only new or changed chunks are embedded and upserted. Obsolete IDs
        are deleted after the new or changed chunks have been indexed.

        Returns the number of chunks that were added or updated.
        """
        self._ensure_open()

        try:
            desired_by_id: dict[str, KnowledgeChunk] = {}

            for chunk in chunks:
                if chunk.chunk_id in desired_by_id:
                    raise KnowledgeStoreError(
                        "Duplicate chunk identifiers supplied."
                    )
                desired_by_id[chunk.chunk_id] = chunk

            existing = self._collection.get(
                include=["documents", "metadatas"]
            )

            existing_ids = existing["ids"]
            existing_documents = existing["documents"] or []
            existing_metadatas = existing["metadatas"] or []

            existing_by_id = {
                chunk_id: (document, metadata)
                for chunk_id, document, metadata in zip(
                    existing_ids,
                    existing_documents,
                    existing_metadatas,
                    strict=True,
                )
            }

            changed_chunks = []

            for chunk_id, chunk in desired_by_id.items():
                previous = existing_by_id.get(chunk_id)
                current_metadata = self._metadata(chunk)

                if previous is None:
                    changed_chunks.append(chunk)
                    continue

                previous_document, previous_metadata = previous

                if (
                    previous_document != chunk.content
                    or previous_metadata != current_metadata
                ):
                    changed_chunks.append(chunk)

            # Generate all required embeddings before mutating the collection.
            # A provider failure therefore leaves the existing snapshot intact.
            if changed_chunks:
                documents = [chunk.content for chunk in changed_chunks]
                embeddings = self._embedding_provider.embed_documents(documents)

                self._validate_embeddings(embeddings, len(changed_chunks))

                self._collection.upsert(
                    ids=[chunk.chunk_id for chunk in changed_chunks],
                    embeddings=embeddings,
                    documents=documents,
                    metadatas=[
                        self._metadata(chunk) for chunk in changed_chunks
                    ],
                )

            desired_ids = set(desired_by_id)
            stale_ids = [
                chunk_id
                for chunk_id in existing_ids
                if chunk_id not in desired_ids
            ]

            if stale_ids:
                self._collection.delete(ids=stale_ids)

            return len(changed_chunks)

        except KnowledgeStoreError:
            raise
        except Exception as exc:
            raise KnowledgeStoreError(
                "Knowledge documents could not be synchronized."
            ) from exc

    def search(
        self,
        query: str,
        *,
        category: str | None = None,
        limit: int = 5,
    ) -> list[RetrievedKnowledge]:
        """Retrieve the nearest curated references, optionally by category."""
        self._ensure_open()

        if not isinstance(query, str) or not query.strip():
            raise ValueError("Search query must not be empty")

        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= _MAX_RESULTS:
            raise ValueError(f"limit must be between 1 and {_MAX_RESULTS}")

        if category is not None and (
            not isinstance(category, str) or not category.strip()
        ):
            raise ValueError("category must be a non-empty string")

        try:
            query_embedding = self._embedding_provider.embed_query(query)

            self._validate_embeddings([query_embedding], 1)

            results = self._collection.query(
                query_embeddings=[query_embedding],
                n_results=limit,
                where={"category": category} if category else None,
                include=["documents", "metadatas", "distances"],
            )

            retrieved: list[RetrievedKnowledge] = []

            ids = results["ids"][0]
            documents = results["documents"][0]
            metadatas = results["metadatas"][0]
            distances = results["distances"][0]

            for chunk_id, content, metadata, distance in zip(
                ids, documents, metadatas, distances, strict=True
            ):
                retrieved.append(
                    RetrievedKnowledge(
                        chunk_id=chunk_id,
                        document_id=str(metadata["document_id"]),
                        category=str(metadata["category"]),
                        title=str(metadata["title"]),
                        source=str(metadata["source"]),
                        content=content,
                        distance=float(distance),
                    )
                )

            return retrieved

        except ValueError:
            raise
        except KnowledgeStoreError:
            raise
        except Exception as exc:
            raise KnowledgeStoreError(
                "Knowledge retrieval failed."
            ) from exc

    def count(self) -> int:
        """Return the number of indexed knowledge chunks."""
        self._ensure_open()

        try:
            return self._collection.count()
        except Exception as exc:
            raise KnowledgeStoreError(
                "Knowledge database count could not be retrieved."
            ) from exc
