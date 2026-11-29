"""Tests for deterministic analysis and secret handling."""

import json

import pytest

from devtrace.models.analysis import MAX_LOG_CHARACTERS, FailureCategory
from devtrace.services.log_analysis import LogAnalyzer


@pytest.mark.parametrize(
    ("log", "category", "line_number"),
    [
        ("start\nERROR: Could not find a version that satisfies the requirement missing\nend", FailureCategory.DEPENDENCY, 2),
        ("collecting\nFAILED tests/test_api.py::test_health - AssertionError", FailureCategory.TEST, 2),
        ("compile\nerror TS2322: Type mismatch", FailureCategory.BUILD, 2),
        ("step\nCannot connect to the Docker daemon at unix:///var/run/docker.sock", FailureCategory.DOCKER, 2),
        ("fetch\nCould not resolve host: packages.example.test", FailureCategory.NETWORK, 2),
        ("deploy\nPermission denied: /protected/path", FailureCategory.PERMISSION, 2),
    ],
)
def test_detects_supported_failure_categories(log: str, category: FailureCategory, line_number: int) -> None:
    result = LogAnalyzer().analyze(log)

    finding = next(finding for finding in result.findings if finding.category == category)
    assert finding.evidence[0].line_number == line_number
    assert 0.0 <= finding.confidence <= 1.0
    assert "not proof" in finding.limitations


def test_redacts_secrets_before_evidence_is_created() -> None:
    result = LogAnalyzer().analyze(
        "token=super-secret-value-123\nPermission denied while publishing"
    )

    assert result.secrets_redacted is True
    rendered = str(result.model_dump())
    assert "super-secret-value-123" not in rendered
    assert "[REDACTED]" not in rendered  # Redacted line was not evidence.


def test_secret_on_matching_evidence_line_is_redacted() -> None:
    result = LogAnalyzer().analyze("Permission denied; api_key=topsecretvalue")

    assert result.secrets_redacted is True
    assert "topsecretvalue" not in result.findings[0].evidence[0].excerpt
    assert "[REDACTED]" in result.findings[0].evidence[0].excerpt


def test_empty_log_is_rejected_by_service() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        LogAnalyzer().analyze("")


def test_multiline_private_key_redaction_preserves_evidence_line_number() -> None:
    result = LogAnalyzer().analyze(
        "-----BEGIN PRIVATE KEY-----\nsecret-key-material\n-----END PRIVATE KEY-----\nPermission denied"
    )

    assert result.secrets_redacted is True
    assert result.findings[0].evidence[0].line_number == 4


def test_multiline_ssh_key_and_multiple_same_line_credentials_are_redacted() -> None:
    basic_credential = "dXNlcjpwYXNzd29yZA=="
    bearer_credential = "bearer-value-not-for-output"
    api_token = "token-value-not-for-output"
    result = LogAnalyzer().analyze(
        "-----BEGIN OPENSSH PRIVATE KEY-----\n"
        "not-a-real-ssh-private-key\n"
        "-----END OPENSSH PRIVATE KEY-----\n"
        f"Authorization: Basic {basic_credential}; Authorization: Bearer {bearer_credential}; "
        f"token={api_token}; Permission denied"
    )

    serialized = json.dumps(result.model_dump())
    assert result.findings[0].evidence[0].line_number == 4
    for credential in (basic_credential, bearer_credential, api_token, "not-a-real-ssh-private-key"):
        assert credential not in serialized


def test_crlf_multiline_key_redaction_preserves_evidence_line_number() -> None:
    result = LogAnalyzer().analyze(
        "-----BEGIN RSA PRIVATE KEY-----\r\n"
        "not-a-real-rsa-private-key\r\n"
        "-----END RSA PRIVATE KEY-----\r\n"
        "Permission denied"
    )

    assert result.secrets_redacted is True
    assert result.findings[0].evidence[0].line_number == 4


def test_analyzer_enforces_log_size_limit_outside_api() -> None:
    with pytest.raises(ValueError, match="must not exceed"):
        LogAnalyzer().analyze("x" * (MAX_LOG_CHARACTERS + 1))

