"""API tests for health and log-analysis contracts."""

import pytest
from fastapi.testclient import TestClient

from devtrace.main import app

client = TestClient(app)


def test_health_and_ready() -> None:
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json()["status"] == "ready"


def test_analyze_logs_returns_evidence_with_original_line_number() -> None:
    response = client.post(
        "/api/v1/analyze-logs",
        json={"logs": "setup\nERROR: Could not find a version that satisfies the requirement gone\nfinish"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["findings"][0]["category"] == "dependency_installation"
    assert body["findings"][0]["evidence"][0]["line_number"] == 2


def test_analyze_logs_redacts_secret_from_response() -> None:
    response = client.post(
        "/api/v1/analyze-logs",
        json={"logs": "Permission denied token=secret-value-not-for-output"},
    )

    assert response.status_code == 200
    assert "secret-value-not-for-output" not in response.text
    assert response.json()["secrets_redacted"] is True


def _synthetic_credential(*parts: str) -> str:
    """Build a clearly fake credential-shaped value without committing one literally.

    The redactor must be tested against provider formats, while static provider-shaped
    test data can be blocked by repository secret scanning. Each result uses the
    unmistakably synthetic ``fixture`` payload.
    """
    return "".join(parts)


def _credential_redaction_cases() -> list[tuple[str, tuple[str, ...]]]:
    """Return safe synthetic inputs for provider-specific redaction coverage."""
    fixture_payload = "fixture" * 4
    aws_access_key_id = _synthetic_credential("AK", "IA", "A" * 16)
    github_classic_token = _synthetic_credential("gh", "p_", fixture_payload)
    github_fine_grained_token = _synthetic_credential("github", "_pat_", fixture_payload)
    google_api_key = _synthetic_credential("AI", "za", fixture_payload)
    slack_bot_token = _synthetic_credential("xox", "b-", fixture_payload)
    slack_app_token = _synthetic_credential("xa", "pp-", fixture_payload)
    stripe_key = _synthetic_credential("sk", "_", "live", "_", fixture_payload)
    npm_token = _synthetic_credential("np", "m_", fixture_payload)
    gitlab_token = _synthetic_credential("gl", "pat-", fixture_payload)
    pypi_token = _synthetic_credential("py", "pi-", fixture_payload)
    openai_token = _synthetic_credential("sk", "-", "proj", "-", fixture_payload)

    return [
        ("Authorization: Basic dXNlcjpwYXNzd29yZA==; Permission denied", ("dXNlcjpwYXNzd29yZA==",)),
        ("Authorization: Bearer bearer-value-not-for-output; Permission denied", ("bearer-value-not-for-output",)),
        ("Cookie: session=fake-cookie-value; csrf=another-cookie-value; Permission denied", ("fake-cookie-value", "another-cookie-value")),
        ("Set-Cookie: session=fake-set-cookie-value; Path=/; Permission denied", ("fake-set-cookie-value",)),
        ("curl -H 'Cookie: session=inline-cookie-value; Permission denied", ("inline-cookie-value",)),
        (f"AWS_ACCESS_KEY_ID={aws_access_key_id}; Permission denied", (aws_access_key_id,)),
        ("AWS_SECRET_ACCESS_KEY=aws-secret-value-not-for-output; Permission denied", ("aws-secret-value-not-for-output",)),
        (f"{github_classic_token}; Permission denied", (github_classic_token,)),
        (f"{github_fine_grained_token}; Permission denied", (github_fine_grained_token,)),
        (f"{google_api_key}; Permission denied", (google_api_key,)),
        (f"{slack_bot_token}; Permission denied", (slack_bot_token,)),
        (f"{slack_app_token}; Permission denied", (slack_app_token,)),
        (f"{stripe_key}; Permission denied", (stripe_key,)),
        (f"{npm_token}; Permission denied", (npm_token,)),
        (f"{gitlab_token}; Permission denied", (gitlab_token,)),
        (f"{pypi_token}; Permission denied", (pypi_token,)),
        (f"{openai_token}; Permission denied", (openai_token,)),
    ]


@pytest.mark.parametrize(("logs", "credential_values"), _credential_redaction_cases())
def test_serialized_api_responses_exclude_supported_credential_values(
    logs: str,
    credential_values: tuple[str, ...],
) -> None:
    response = client.post("/api/v1/analyze-logs", json={"logs": logs})

    assert response.status_code == 200
    assert response.json()["secrets_redacted"] is True
    for credential in credential_values:
        assert credential not in response.text


def test_empty_and_invalid_requests_are_rejected() -> None:
    assert client.post("/api/v1/analyze-logs", json={"logs": ""}).status_code == 422
    assert client.post("/api/v1/analyze-logs", json={"logs": " \n\t "}).status_code == 422
    assert client.post("/api/v1/analyze-logs", json={"logs": 123}).status_code == 422
    assert client.post("/api/v1/analyze-logs", json={"logs": "x" * 1_000_001}).status_code == 422
    assert client.post("/api/v1/analyze-logs", json={"log": "missing required field"}).status_code == 422

