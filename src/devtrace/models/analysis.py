"""Validated request and structured response contracts for log analysis."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator


MAX_LOG_CHARACTERS = 1_000_000


class FailureCategory(StrEnum):
    """Failure categories supported by the deterministic engine."""

    DEPENDENCY = "dependency_installation"
    TEST = "test_failure"
    BUILD = "build_failure"
    DOCKER = "docker_failure"
    NETWORK = "network_failure"
    PERMISSION = "permission_failure"


class AnalyzeLogsRequest(BaseModel):
    """A raw CI/CD log supplied for bounded, local analysis."""

    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=False)

    logs: str = Field(
        min_length=1,
        max_length=MAX_LOG_CHARACTERS,
        description="Raw CI/CD output, capped to protect service resources.",
    )

    @field_validator("logs")
    @classmethod
    def reject_blank_logs(cls, value: str) -> str:
        """Reject logs containing only whitespace while retaining real log formatting."""
        if not value.strip():
            raise ValueError("logs must contain at least one non-whitespace character")
        return value


class Evidence(BaseModel):
    """A redacted excerpt supporting a finding at a source log line."""

    line_number: int = Field(ge=1)
    excerpt: str = Field(min_length=1)
    rule_id: str = Field(min_length=1)


class Finding(BaseModel):
    """A deterministic category finding with traceable evidence."""

    category: FailureCategory
    probable_root_cause: str
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: list[Evidence] = Field(min_length=1)
    limitations: str


class AnalyzeLogsResponse(BaseModel):
    """Safe response that never includes the submitted raw log."""

    line_count: int = Field(ge=1)
    secrets_redacted: bool
    findings: list[Finding]
    analysis_method: str = "deterministic_pattern_matching"

