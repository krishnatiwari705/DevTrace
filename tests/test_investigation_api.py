
"""LangGraph investigation tests with mocked providers and no external AI calls."""

from __future__ import annotations

import httpx
import pytest

from devtrace.config import AISettings
from devtrace.models.analysis import FailureCategory
from devtrace.models.investigation import (
    ProviderHypothesis,
    ProviderInvestigation,
)
from devtrace.providers.gemini import (
    GeminiProvider,
    ProviderUnavailableError,
)
from devtrace.services.investigation import (
    _MAX_AI_PROMPT_CHARACTERS,
    InvestigationService,
)
from devtrace.services.knowledge_retrieval import KnowledgeRetrievalResult
from devtrace.services.knowledge_store import RetrievedKnowledge


class StaticProvider:
    """A test-only provider that records the redacted prompt it received."""

    def __init__(self, output: ProviderInvestigation | Exception) -> None:
        self.output = output
        self.prompts: list[str] = []

    def investigate(self, prompt: str) -> ProviderInvestigation:
        self.prompts.append(prompt)

        if isinstance(self.output, Exception):
            raise self.output

        return self.output


class StaticKnowledgeRetrieval:
    """A test-only retrieval service that returns controlled reference documents."""

    def __init__(
        self,
        result: KnowledgeRetrievalResult | Exception,
    ) -> None:
        self.result = result
        self.calls = 0

    def retrieve(self, analysis):
        self.calls += 1

        if isinstance(self.result, Exception):
            raise self.result

        return self.result


def _valid_output(
    *,
    line_number: int = 2,
    category: FailureCategory = FailureCategory.PERMISSION,
) -> ProviderInvestigation:
    return ProviderInvestigation(
        hypotheses=[
            ProviderHypothesis(
                statement=(
                    "The pipeline identity may lack access "
                    "to the protected resource."
                ),
                category=category,
                confidence=0.7,
                evidence_line_numbers=[line_number],
                uncertainty=(
                    "The log does not identify the exact permission policy."
                ),
            )
        ]
    )


def _sample_knowledge() -> RetrievedKnowledge:
    return RetrievedKnowledge(
        chunk_id="permission.guide.chunk-1",
        document_id="permission.authorization-failures",
        category="permission_failure",
        title="Permission troubleshooting",
        source="Curated DevTrace engineering reference",
        content=(
            "Check the CI identity and its permissions "
            "for the protected resource."
        ),
        distance=0.2,
    )


def test_graph_reuses_deterministic_analysis_and_returns_verified_hypothesis() -> None:
    provider = StaticProvider(_valid_output())
    service = InvestigationService(provider=provider)

    result = service.investigate(
        "setup\nPermission denied: /deployment-target"
    )

    assert result.ai_status == "succeeded"
    assert (
        result.deterministic_analysis.findings[0].category
        == FailureCategory.PERMISSION
    )
    assert result.hypotheses[0].supporting_evidence[0].line_number == 2
    assert "2: Permission denied" in provider.prompts[0]


def test_rejects_nonexistent_or_contradictory_ai_evidence() -> None:
    nonexistent = InvestigationService(
        provider=StaticProvider(_valid_output(line_number=99))
    )

    contradictory = InvestigationService(
        provider=StaticProvider(
            _valid_output(category=FailureCategory.BUILD)
        )
    )

    nonexistent_result = nonexistent.investigate(
        "setup\nPermission denied"
    )

    contradictory_result = contradictory.investigate(
        "setup\nPermission denied"
    )

    assert nonexistent_result.ai_status == "fallback"
    assert nonexistent_result.hypotheses == []

    assert contradictory_result.ai_status == "fallback"
    assert contradictory_result.hypotheses == []


def test_rejects_existing_line_not_included_in_ai_context() -> None:
    """Existing source lines must not be citable unless sent to the provider."""
    provider = StaticProvider(_valid_output(line_number=90))
    service = InvestigationService(provider=provider)

    logs = "\n".join(
        ["setup", "Permission denied"]
        + [
            f"ordinary log {number}"
            for number in range(3, 101)
        ]
    )

    result = service.investigate(logs)

    assert result.ai_status == "fallback"
    assert result.hypotheses == []


def test_provider_failure_and_missing_api_key_fall_back_to_deterministic(
    monkeypatch,
) -> None:
    failing = InvestigationService(
        provider=StaticProvider(ProviderUnavailableError())
    )

    failure_result = failing.investigate("Permission denied")

    monkeypatch.setenv("DEVTRACE_AI_ENABLED", "true")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    missing_key = InvestigationService.from_environment()
    missing_key_result = missing_key.investigate("Permission denied")

    assert failure_result.ai_status == "fallback"
    assert missing_key_result.ai_status == "fallback"

    assert failure_result.deterministic_analysis.findings
    assert missing_key_result.deterministic_analysis.findings


def test_unexpected_provider_failure_also_falls_back() -> None:
    service = InvestigationService(
        provider=StaticProvider(
            RuntimeError("unexpected provider failure")
        )
    )

    result = service.investigate("Permission denied")

    assert result.ai_status == "fallback"
    assert (
        "unexpected provider failure"
        not in str(result.model_dump())
    )


def test_redacts_secrets_before_provider_invocation_and_response() -> None:
    provider = StaticProvider(_valid_output())
    service = InvestigationService(provider=provider)

    result = service.investigate(
        "token=not-for-provider\nPermission denied"
    )

    assert "not-for-provider" not in provider.prompts[0]
    assert "not-for-provider" not in str(result.model_dump())
    assert "[REDACTED]" in provider.prompts[0]


def test_provider_prompt_is_fully_bounded_for_an_oversized_evidence_line() -> None:
    provider = StaticProvider(_valid_output(line_number=1))
    service = InvestigationService(provider=provider)

    service.investigate(
        "Permission denied " + ("x" * 20_000)
    )

    assert len(provider.prompts[0]) <= _MAX_AI_PROMPT_CHARACTERS
    assert "1: Permission denied" in provider.prompts[0]


def test_gemini_provider_rejects_malformed_response_and_timeout() -> None:
    settings = AISettings(
        enabled=True,
        api_key="unit-test-key",
        model="test-model",
        timeout_seconds=1,
    )

    malformed_client = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={"candidates": []},
            )
        )
    )

    with pytest.raises(ProviderUnavailableError):
        GeminiProvider(
            settings,
            client=malformed_client,
        ).investigate("redacted evidence")

    malformed_client.close()

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException(
            "timeout",
            request=request,
        )

    timeout_client = httpx.Client(
        transport=httpx.MockTransport(timeout_handler)
    )

    with pytest.raises(ProviderUnavailableError):
        GeminiProvider(
            settings,
            client=timeout_client,
        ).investigate("redacted evidence")

    timeout_client.close()


def test_rag_retrieval_adds_reference_context_to_ai_prompt() -> None:
    provider = StaticProvider(_valid_output())

    retrieval = StaticKnowledgeRetrieval(
        KnowledgeRetrievalResult(
            documents=(_sample_knowledge(),),
            searched_categories=("permission_failure",),
            failed_categories=(),
        )
    )

    service = InvestigationService(
        provider=provider,
        knowledge_retrieval=retrieval,
        rag_requested=True,
    )

    result = service.investigate(
        "setup\nPermission denied: /deployment-target"
    )

    assert retrieval.calls == 1
    assert result.ai_status == "succeeded"
    assert "Permission troubleshooting" in provider.prompts[0]
    assert "Check the CI identity" in provider.prompts[0]
    assert "2: Permission denied" in provider.prompts[0]


def test_rag_retrieval_failure_does_not_break_deterministic_or_ai_analysis() -> None:
    provider = StaticProvider(_valid_output())

    retrieval = StaticKnowledgeRetrieval(
        RuntimeError("private retrieval failure")
    )

    service = InvestigationService(
        provider=provider,
        knowledge_retrieval=retrieval,
        rag_requested=True,
    )

    result = service.investigate(
        "setup\nPermission denied"
    )

    assert retrieval.calls == 1
    assert result.deterministic_analysis.findings
    assert result.ai_status == "succeeded"

    assert (
        "private retrieval failure"
        not in str(result.model_dump())
    )

    assert "private retrieval failure" not in provider.prompts[0]


def test_retrieved_knowledge_cannot_create_log_evidence() -> None:
    provider = StaticProvider(_valid_output())

    retrieval = StaticKnowledgeRetrieval(
        KnowledgeRetrievalResult(
            documents=(_sample_knowledge(),),
            searched_categories=("permission_failure",),
            failed_categories=(),
        )
    )

    service = InvestigationService(
        provider=provider,
        knowledge_retrieval=retrieval,
        rag_requested=True,
    )

    result = service.investigate(
        "Pipeline started successfully"
    )

    assert result.deterministic_analysis.findings == []
    assert retrieval.calls == 0
    assert result.hypotheses == []


def test_retrieved_knowledge_cannot_validate_nonexistent_line_numbers() -> None:
    provider = StaticProvider(
        _valid_output(line_number=99)
    )

    retrieval = StaticKnowledgeRetrieval(
        KnowledgeRetrievalResult(
            documents=(_sample_knowledge(),),
            searched_categories=("permission_failure",),
            failed_categories=(),
        )
    )

    service = InvestigationService(
        provider=provider,
        knowledge_retrieval=retrieval,
        rag_requested=True,
    )

    result = service.investigate("Permission denied")

    assert retrieval.calls == 1
    assert result.ai_status == "fallback"
    assert result.hypotheses == []
