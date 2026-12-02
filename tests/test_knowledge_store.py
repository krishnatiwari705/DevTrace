
"""Tests for persistent ChromaDB knowledge storage."""

from __future__ import annotations

import pytest

from devtrace.services.knowledge_chunker import KnowledgeChunk
from devtrace.services.knowledge_store import (
    ChromaKnowledgeStore,
    KnowledgeStoreError,
)


class FakeEmbeddingProvider:
    """Deterministic embeddings for isolated storage tests."""

    def embed_documents(self, texts):
        return [[float(len(text)), 1.0, 0.5] for text in texts]

    def embed_query(self, text):
        if text == "embedding failure":
            raise RuntimeError("synthetic provider failure")
        return [float(len(text)), 1.0, 0.5]


class BrokenEmbeddingProvider:
    """Provider that simulates an external embedding failure."""

    def embed_documents(self, texts):
        raise RuntimeError("synthetic secret provider failure")

    def embed_query(self, text):
        raise RuntimeError("synthetic secret provider failure")


def make_chunk(
    chunk_id="dependency.guide:0",
    category="dependency_installation",
    content="Check package versions and registry configuration.",
):
    return KnowledgeChunk(
        chunk_id=chunk_id,
        document_id=chunk_id.split(":")[0],
        category=category,
        title="Dependency troubleshooting",
        source="Curated DevTrace engineering reference",
        content=content,
    )


def make_store(tmp_path, provider=None):
    return ChromaKnowledgeStore(
        str(tmp_path / "chroma"),
        provider or FakeEmbeddingProvider(),
    )


def test_indexes_and_counts_knowledge_chunks(tmp_path):
    store = make_store(tmp_path)

    indexed = store.index_chunks(
        [
            make_chunk(),
            make_chunk(
                chunk_id="docker.guide:0",
                category="docker_failure",
                content="Check Docker daemon availability.",
            ),
        ]
    )

    assert indexed == 2
    assert store.count() == 2


def test_repeated_ingestion_updates_existing_chunks(tmp_path):
    store = make_store(tmp_path)

    store.index_chunks([make_chunk(content="Original guidance.")])
    store.index_chunks([make_chunk(content="Updated guidance.")])

    assert store.count() == 1

    results = store.search("Updated guidance.")

    assert len(results) == 1
    assert results[0].content == "Updated guidance."


def test_rejects_duplicate_chunk_ids_in_same_batch(tmp_path):
    store = make_store(tmp_path)

    with pytest.raises(KnowledgeStoreError):
        store.index_chunks(
            [
                make_chunk(),
                make_chunk(content="Different content, same ID."),
            ]
        )

    assert store.count() == 0


def test_search_returns_source_metadata(tmp_path):
    store = make_store(tmp_path)
    store.index_chunks([make_chunk()])

    results = store.search("How do I fix dependency installation?")

    assert len(results) == 1
    assert results[0].category == "dependency_installation"
    assert results[0].document_id == "dependency.guide"
    assert results[0].title == "Dependency troubleshooting"
    assert results[0].source == "Curated DevTrace engineering reference"
    assert isinstance(results[0].distance, float)


def test_search_filters_by_category(tmp_path):
    store = make_store(tmp_path)
    store.index_chunks(
        [
            make_chunk(),
            make_chunk(
                chunk_id="docker.guide:0",
                category="docker_failure",
                content="Docker daemon connection failed.",
            ),
        ]
    )

    results = store.search(
        "How to fix a build?",
        category="docker_failure",
    )

    assert results
    assert all(result.category == "docker_failure" for result in results)


def test_search_returns_empty_for_unmatched_category(tmp_path):
    store = make_store(tmp_path)
    store.index_chunks([make_chunk()])

    results = store.search(
        "How do I fix a Docker failure?",
        category="network_failure",
    )

    assert results == []


@pytest.mark.parametrize("query", ["", "   ", None])
def test_rejects_empty_or_invalid_query(tmp_path, query):
    store = make_store(tmp_path)

    with pytest.raises(ValueError):
        store.search(query)


@pytest.mark.parametrize("limit", [0, 11, -1])
def test_rejects_invalid_result_limit(tmp_path, limit):
    store = make_store(tmp_path)

    with pytest.raises(ValueError):
        store.search("dependency installation", limit=limit)


def test_rejects_invalid_category(tmp_path):
    store = make_store(tmp_path)

    with pytest.raises(ValueError):
        store.search("dependency installation", category="   ")


def test_wraps_embedding_provider_errors(tmp_path):
    store = make_store(tmp_path, BrokenEmbeddingProvider())

    with pytest.raises(KnowledgeStoreError) as error:
        store.index_chunks([make_chunk()])

    assert "synthetic secret provider failure" not in str(error.value)


def test_wraps_query_embedding_errors(tmp_path):
    store = make_store(tmp_path)

    class FailingQueryProvider(FakeEmbeddingProvider):
        def embed_query(self, text):
            raise RuntimeError("synthetic secret provider failure")

    store = make_store(tmp_path, FailingQueryProvider())

    with pytest.raises(KnowledgeStoreError) as error:
        store.search("dependency installation")

    assert "synthetic secret provider failure" not in str(error.value)


def test_persists_chunks_across_store_recreation(tmp_path):
    provider = FakeEmbeddingProvider()
    directory = str(tmp_path / "persistent-chroma")

    first_store = ChromaKnowledgeStore(directory, provider)
    first_store.index_chunks([make_chunk()])
    first_store.close()

    second_store = ChromaKnowledgeStore(directory, provider)

    assert second_store.count() == 1

    results = second_store.search("dependency installation")
    assert len(results) == 1


def test_empty_index_returns_no_search_results(tmp_path):
    store = make_store(tmp_path)

    assert store.search("dependency installation") == []
    assert store.count() == 0
