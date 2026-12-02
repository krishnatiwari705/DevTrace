"""API contract tests for GitHub integration routes."""

from fastapi.testclient import TestClient
import httpx

from devtrace.api.routes import get_github_service
from devtrace.config import GitHubSettings
from devtrace.main import app
from devtrace.models.github import GitHubRepositoryListResponse
from devtrace.services.github_client import GitHubAuthenticationError, GitHubClient
from devtrace.services.github_integration import GitHubIntegrationService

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


def test_github_api_redacts_upstream_repository_and_workflow_metadata() -> None:
    secret = "api-metadata-secret-not-for-output"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/user/repos":
            return httpx.Response(200, json=[{
                "id": 1,
                "owner": {"login": f"token={secret}"},
                "name": f"token={secret}",
                "full_name": f"token={secret}",
                "private": True,
                "html_url": f"https://user:{secret}@github.com/acme/demo?token={secret}",
            }])
        return httpx.Response(200, json={"total_count": 1, "workflow_runs": [{
            "id": 42,
            "name": f"token={secret}",
            "display_title": f"Authorization: Bearer {secret}",
            "status": "completed",
            "conclusion": "failure",
            "html_url": f"https://user:{secret}@github.com/acme/demo/actions/runs/42?token={secret}",
            "head_branch": f"token={secret}",
            "head_sha": f"token={secret}",
        }]})

    http_client = httpx.Client(
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
        headers={"Authorization": "Bearer unit-test-token"},
    )
    service = GitHubIntegrationService(
        GitHubClient(GitHubSettings(token="unit-test-token"), client=http_client)
    )
    app.dependency_overrides[get_github_service] = lambda: service
    try:
        repositories = client.get("/api/v1/github/repositories")
        runs = client.get("/api/v1/github/repositories/acme/demo/workflow-runs?status=failure")
    finally:
        app.dependency_overrides.clear()

    assert repositories.status_code == 200
    assert runs.status_code == 200
    assert secret not in repositories.text
    assert secret not in runs.text
    assert "?token=" not in repositories.text
    assert "?token=" not in runs.text
