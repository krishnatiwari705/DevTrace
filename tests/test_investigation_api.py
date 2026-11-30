"""API compatibility tests for the optional AI investigation endpoint."""

from fastapi.testclient import TestClient

from devtrace.api.routes import get_investigation_service
from devtrace.main import app
from devtrace.services.investigation import InvestigationService

client = TestClient(app)


def test_ai_endpoint_falls_back_without_gemini_and_preserves_existing_api() -> None:
    app.dependency_overrides[get_investigation_service] = lambda: InvestigationService(provider=None)
    try:
        ai_response = client.post(
            "/api/v1/investigate-logs", json={"logs": "Permission denied; token=not-for-response"}
        )
        deterministic_response = client.post(
            "/api/v1/analyze-logs", json={"logs": "Permission denied"}
        )
    finally:
        app.dependency_overrides.clear()

    assert ai_response.status_code == 200
    assert ai_response.json()["ai_status"] == "fallback"
    assert "not-for-response" not in ai_response.text
    assert deterministic_response.status_code == 200
    assert deterministic_response.json()["analysis_method"] == "deterministic_pattern_matching"
