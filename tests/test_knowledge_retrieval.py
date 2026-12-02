
"""Tests for category-aware CI/CD knowledge retrieval."""

from unittest.mock import Mock

import pytest

from devtrace.models.analysis import (
    AnalyzeLogsResponse,
    Evidence,
    FailureCategory,
    Finding,
)
from devtrace.services.knowledge_retrieval import (
    KnowledgeRetrievalService,
)
from devtrace.services.knowledge_store import (
    KnowledgeStoreError,
    RetrievedKnowledge,
)


def make_finding(category: FailureCategory) -> Finding:
    return Finding(
        category=category,
        probable_root_cause="Package installation failed.",
        confidence=0.9,
        evidence=[
            Evidence(
                line_number=12,
                excerpt="ERROR: No matching distribution found",
                rule_id="package_not_found",
            )
        ],
        limitations="Only available log evidence was analyzed.",
    )


def make_document(
    chunk_id: str,
    category: str = FailureCategory.DEPENDENCY.value,
) -> RetrievedKnowledge:
    return RetrievedKnowledge(
        chunk_id=chunk_id,
        document_id=f"document-{chunk_id}",
        category=category,
        title="Troubleshooting guide",
        source="Curated DevTrace engineering reference",
        content="Check package versions and dependency configuration.",
        distance=0.15,
    )


def make_analysis(*categories: FailureCategory) -> AnalyzeLogsResponse:
    return AnalyzeLogsResponse(
        line_count=20,
        secrets_redacted=True,
        findings=[make_finding(category) for category in categories],
    )


def test_retrieves_only_detected_categories() -> None:
    store = Mock()
    store.search.return_value = [make_document("dependency-1")]

    service = KnowledgeRetrievalService(store)

    result = service.retrieve(
        make_analysis(FailureCategory.DEPENDENCY)
    )

    assert result.searched_categories == (
        FailureCategory.DEPENDENCY.value,
    )
    assert len(result.documents) == 1
    store.search.assert_called_once()

    assert store.search.call_args.kwargs["category"] == (
        FailureCategory.DEPENDENCY.value
    )


def test_returns_no_documents_when_no_findings() -> None:
    store = Mock()
    service = KnowledgeRetrievalService(store)

    result = service.retrieve(make_analysis())

    assert result.documents == ()
    assert result.searched_categories == ()
    assert result.failed_categories == ()
    store.search.assert_not_called()


def test_retrieves_multiple_detected_categories() -> None:
    store = Mock()

    store.search.side_effect = [
        [make_document("dependency-1")],
        [
            make_document(
                "docker-1",
                FailureCategory.DOCKER.value,
            )
        ],
    ]

    service = KnowledgeRetrievalService(store)

    result = service.retrieve(
        make_analysis(
            FailureCategory.DEPENDENCY,
            FailureCategory.DOCKER,
        )
    )

    assert len(result.documents) == 2
    assert result.searched_categories == (
        FailureCategory.DEPENDENCY.value,
        FailureCategory.DOCKER.value,
    )
    assert store.search.call_count == 2


def test_search_uses_two_results_per_category() -> None:
    store = Mock()
    store.search.return_value = []

    service = KnowledgeRetrievalService(store)

    service.retrieve(make_analysis(FailureCategory.DEPENDENCY))

    assert store.search.call_args.kwargs["limit"] == 2


def test_rejects_cross_category_results() -> None:
    store = Mock()
    store.search.return_value = [
        make_document("unexpected", FailureCategory.DOCKER.value)
    ]

    service = KnowledgeRetrievalService(store)

    result = service.retrieve(
        make_analysis(FailureCategory.DEPENDENCY)
    )

    assert result.documents == ()


def test_deduplicates_chunks() -> None:
    store = Mock()
    store.search.side_effect = [
        [make_document("same-chunk")],
        [make_document("same-chunk")],
    ]

    service = KnowledgeRetrievalService(store)

    result = service.retrieve(
        make_analysis(
            FailureCategory.DEPENDENCY,
            FailureCategory.DOCKER,
        )
    )

    assert len(result.documents) == 1


def test_retrieval_failure_does_not_crash_analysis() -> None:
    store = Mock()
    store.search.side_effect = KnowledgeStoreError(
        "Knowledge retrieval failed."
    )

    service = KnowledgeRetrievalService(store)

    result = service.retrieve(
        make_analysis(FailureCategory.DEPENDENCY)
    )

    assert result.documents == ()
    assert result.failed_categories == (
        FailureCategory.DEPENDENCY.value,
    )


def test_query_contains_category_and_evidence() -> None:
    store = Mock()
    store.search.return_value = []

    service = KnowledgeRetrievalService(store)

    service.retrieve(make_analysis(FailureCategory.DEPENDENCY))

    query = store.search.call_args.args[0]

    assert FailureCategory.DEPENDENCY.value in query
    assert "Package installation failed." in query
    assert "No matching distribution found" in query


def test_query_is_bounded() -> None:
    store = Mock()
    store.search.return_value = []

    finding = make_finding(FailureCategory.DEPENDENCY)
    finding.probable_root_cause = "X" * 10_000
    finding.evidence = [
        Evidence(
            line_number=1,
            excerpt="Y" * 10_000,
            rule_id="test",
        )
    ]

    analysis = AnalyzeLogsResponse(
        line_count=20,
        secrets_redacted=True,
        findings=[finding],
    )

    service = KnowledgeRetrievalService(store)
    service.retrieve(analysis)

    query = store.search.call_args.args[0]

    assert len(query) <= 2_000


def test_retrieval_type_validation() -> None:
    store = Mock()
    service = KnowledgeRetrievalService(store)

    with pytest.raises(TypeError):
        service.retrieve({"findings": []})  # type: ignore[arg-type]


def test_failed_category_does_not_prevent_other_retrieval() -> None:
    store = Mock()
    store.search.side_effect = [
        KnowledgeStoreError("Retrieval failed."),
        [make_document("docker-1", FailureCategory.DOCKER.value)],
    ]

    service = KnowledgeRetrievalService(store)

    result = service.retrieve(
        make_analysis(
            FailureCategory.DEPENDENCY,
            FailureCategory.DOCKER,
        )
    )

    assert result.failed_categories == (
        FailureCategory.DEPENDENCY.value,
    )
    assert len(result.documents) == 1
    assert result.documents[0].category == FailureCategory.DOCKER.value
