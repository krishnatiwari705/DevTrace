"""Contracts for the evidence-grounded AI investigation endpoint."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from devtrace.models.analysis import AnalyzeLogsResponse, FailureCategory, MAX_LOG_CHARACTERS


class AIInvestigationRequest(BaseModel):
    """A bounded raw log submitted to the separate AI investigation endpoint."""

    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=False)

    logs: str = Field(min_length=1, max_length=MAX_LOG_CHARACTERS)

    @field_validator("logs")
    @classmethod
    def reject_blank_logs(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("logs must contain at least one non-whitespace character")
        return value


class EvidenceReference(BaseModel):
    """A verified, one-based line reference containing a redacted excerpt."""

    line_number: int = Field(ge=1)
    excerpt: str = Field(min_length=1, max_length=500)


class ProviderHypothesis(BaseModel):
    """The strict structured output requested from the AI provider."""

    model_config = ConfigDict(strict=True, extra="forbid")

    statement: str = Field(min_length=1, max_length=500)
    category: FailureCategory | Literal["unknown"]
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_line_numbers: list[int] = Field(min_length=1, max_length=5)
    uncertainty: str = Field(min_length=1, max_length=300)


class ProviderInvestigation(BaseModel):
    """The only structured result accepted from Gemini."""

    model_config = ConfigDict(strict=True, extra="forbid")

    hypotheses: list[ProviderHypothesis] = Field(max_length=3)


class VerifiedHypothesis(BaseModel):
    """A provider hypothesis retained only after citation and category verification."""

    statement: str
    category: FailureCategory | Literal["unknown"]
    confidence: float = Field(ge=0.0, le=1.0)
    supporting_evidence: list[EvidenceReference] = Field(min_length=1)
    uncertainty: str


class AIInvestigationResponse(BaseModel):
    """Combined deterministic baseline and optional evidence-grounded AI report."""

    deterministic_analysis: AnalyzeLogsResponse
    confirmed_observations: list[EvidenceReference]
    hypotheses: list[VerifiedHypothesis]
    contributing_factors: list[str]
    limitations: list[str]
    ai_status: Literal["succeeded", "fallback"]
    fallback_reason: str | None = None
