
"""Category-aware retrieval of curated CI/CD troubleshooting knowledge."""

from __future__ import annotations

from dataclasses import dataclass

from devtrace.models.analysis import AnalyzeLogsResponse, FailureCategory
from devtrace.services.knowledge_store import (
    ChromaKnowledgeStore,
    KnowledgeStoreError,
    RetrievedKnowledge,
)


_MAX_RESULTS_PER_CATEGORY = 2
_MAX_TOTAL_RESULTS = 5
_MAX_EVIDENCE_PER_FINDING = 3
_MAX_EVIDENCE_EXCERPT_CHARACTERS = 300
_MAX_ROOT_CAUSE_CHARACTERS = 500
_MAX_QUERY_CHARACTERS = 2_000


@dataclass(frozen=True)
class KnowledgeRetrievalResult:
    """Advisory knowledge retrieved for deterministic failure findings."""

    documents: tuple[RetrievedKnowledge, ...]
    searched_categories: tuple[str, ...]
    failed_categories: tuple[str, ...]


class KnowledgeRetrievalService:
    """Retrieve relevant curated guidance without changing log findings."""

    def __init__(self, store: ChromaKnowledgeStore) -> None:
        self._store = store

    def retrieve(
        self,
        analysis: AnalyzeLogsResponse,
    ) -> KnowledgeRetrievalResult:
        """Retrieve knowledge only for categories detected by log analysis."""

        if not isinstance(analysis, AnalyzeLogsResponse):
            raise TypeError("analysis must be an AnalyzeLogsResponse")

        findings_by_category = {
            category: []
            for category in FailureCategory
        }

        for finding in analysis.findings:
            findings_by_category[finding.category].append(finding)

        retrieved_documents: list[RetrievedKnowledge] = []
        seen_chunk_ids: set[str] = set()
        searched_categories: list[str] = []
        failed_categories: list[str] = []

        for category, findings in findings_by_category.items():
            if not findings:
                continue

            if len(retrieved_documents) >= _MAX_TOTAL_RESULTS:
                break

            query = self._build_query(category, findings)

            searched_categories.append(category.value)

            try:
                results = self._store.search(
                    query,
                    category=category.value,
                    limit=_MAX_RESULTS_PER_CATEGORY,
                )
            except (KnowledgeStoreError, Exception):
                failed_categories.append(category.value)
                continue

            for document in results:
                # Reject unexpected cross-category results.
                if document.category != category.value:
                    continue

                # Avoid returning duplicate chunks.
                if document.chunk_id in seen_chunk_ids:
                    continue

                seen_chunk_ids.add(document.chunk_id)
                retrieved_documents.append(document)

                if len(retrieved_documents) >= _MAX_TOTAL_RESULTS:
                    break

        return KnowledgeRetrievalResult(
            documents=tuple(retrieved_documents),
            searched_categories=tuple(searched_categories),
            failed_categories=tuple(failed_categories),
        )

    @staticmethod
    def _build_query(category: FailureCategory, findings: list) -> str:
        """Build a bounded query from deterministic findings and redacted evidence."""

        parts = [
            f"CI/CD failure category: {category.value}",
        ]

        for finding in findings:
            root_cause = finding.probable_root_cause[:_MAX_ROOT_CAUSE_CHARACTERS]
            parts.append(f"Probable root cause: {root_cause}")

            for evidence in finding.evidence[:_MAX_EVIDENCE_PER_FINDING]:
                excerpt = evidence.excerpt[
                    :_MAX_EVIDENCE_EXCERPT_CHARACTERS
                ]
                parts.append(f"Log evidence: {excerpt}")

        query = "\n".join(parts)
        return query[:_MAX_QUERY_CHARACTERS]
