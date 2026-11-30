"""API contract tests for GitHub integration routes."""

from fastapi.testclient import TestClient

from devtrace.api.routes import get_github_service
from devtrace.main import app
from devtrace.models.github import GitHubRepositoryListResponse
from devtrace.services.github_client import GitHubAuthenticationError

client = TestClient(app)


def test_github_routes_require_environment_token(monkeypatch) -> None:
    monkeypatch.delenv("DEVTRACE_GITHUB_TOKEN", raising=False)

    response = client.get("/api/v1/github/repositories")

    assert response.status_code == 503
    assert "DEVTRACE_GITHUB_TOKEN" in response.json()["detail"]


def test_invalid_workflow_run_id_is_rejected_before_service_call() -> None:
    app.dependency_overrides[get_github_service] = lambda: object()
    try:
        response = client.get("/api/v1/github/repositories/acme/demo/workflow-runs/0/analysis")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422


def test_invalid_repository_identifier_is_rejected() -> None:
    app.dependency_overrides[get_github_service] = lambda: object()
    try:
        response = client.get("/api/v1/github/repositories/acme/bad%20name/workflow-runs")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422


def test_repository_endpoint_uses_structured_service_response() -> None:
    class FakeService:
        def list_repositories(self, *, page: int, per_page: int) -> GitHubRepositoryListResponse:
            return GitHubRepositoryListResponse(
                repositories=[], page=page, per_page=per_page
            )

    app.dependency_overrides[get_github_service] = lambda: FakeService()
    try:
        response = client.get("/api/v1/github/repositories?per_page=10")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {"repositories": [], "page": 1, "per_page": 10}


def test_github_authentication_error_is_sanitized() -> None:
    class FakeService:
        def list_repositories(self, *, page: int, per_page: int) -> GitHubRepositoryListResponse:
            raise GitHubAuthenticationError()

    app.dependency_overrides[get_github_service] = lambda: FakeService()
    try:
        response = client.get("/api/v1/github/repositories")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 401
    assert "unit-test-token" not in response.text
