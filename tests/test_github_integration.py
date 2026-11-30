"""Mocked tests for read-only GitHub REST integration and log analysis."""

from __future__ import annotations

from io import BytesIO
from zipfile import ZipFile

import httpx
import pytest

from devtrace.config import GitHubSettings
from devtrace.services.github_client import (
    GitHubAuthenticationError,
    GitHubClient,
    GitHubLogSizeError,
    GitHubLogsUnavailableError,
    GitHubRateLimitError,
    GitHubResponseError,
)
from devtrace.services.github_integration import (
    GitHubIntegrationService,
    WorkflowRunNotFailedError,
)


def _workflow_run(*, conclusion: str | None = "failure") -> dict[str, object]:
    return {
        "id": 42,
        "name": "CI",
        "display_title": "Run tests",
        "status": "completed",
        "conclusion": conclusion,
        "html_url": "https://github.com/acme/demo/actions/runs/42",
        "created_at": "2026-11-30T00:00:00Z",
        "updated_at": "2026-11-30T00:01:00Z",
        "head_branch": "main",
        "head_sha": "a" * 40,
    }


def _logs_archive(text: str) -> bytes:
    return _archive_with_entries({"build / test.txt": text})


def _archive_with_entries(entries: dict[str, str]) -> bytes:
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def _client(handler: httpx.MockTransport) -> GitHubClient:
    http_client = httpx.Client(
        base_url="https://api.github.com",
        transport=handler,
        headers={"Authorization": "Bearer unit-test-token"},
    )
    return GitHubClient(GitHubSettings(token="unit-test-token"), client=http_client)


def test_lists_accessible_repositories_and_failed_workflow_runs() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer unit-test-token"
        if request.url.path == "/user/repos":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 1,
                        "owner": {"login": "acme"},
                        "name": "demo",
                        "full_name": "acme/demo",
                        "private": True,
                        "html_url": "https://github.com/acme/demo",
                    }
                ],
            )
        assert request.url.path == "/repos/acme/demo/actions/runs"
        assert request.url.params["status"] == "failure"
        return httpx.Response(200, json={"total_count": 1, "workflow_runs": [_workflow_run()]})

    client = _client(httpx.MockTransport(handler))
    service = GitHubIntegrationService(client)

    repositories = service.list_repositories(page=1, per_page=30)
    runs = service.list_workflow_runs("acme", "demo", status="failure", page=1, per_page=30)

    assert repositories.repositories[0].full_name == "acme/demo"
    assert runs.total_count == 1
    assert runs.workflow_runs[0].conclusion == "failure"


def test_analyzes_downloaded_failed_run_logs_without_forwarding_token() -> None:
    archive = _logs_archive("setup\nPermission denied; token=not-for-response")
    request_methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        request_methods.append(request.method)
        if request.url.path == "/repos/acme/demo/actions/runs/42":
            return httpx.Response(200, json=_workflow_run())
        if request.url.path == "/repos/acme/demo/actions/runs/42/logs":
            return httpx.Response(
                302,
                headers={"Location": "https://logs.example.test/run-42.zip?signature=temporary-value"},
            )
        assert str(request.url) == "https://logs.example.test/run-42.zip?signature=temporary-value"
        assert "Authorization" not in request.headers
        return httpx.Response(200, content=archive)

    service = GitHubIntegrationService(_client(httpx.MockTransport(handler)))
    result = service.analyze_failed_workflow_run("acme", "demo", 42)

    assert result.log_files_processed == ["build / test.txt"]
    assert result.analysis.findings[0].evidence[0].line_number == 3
    assert "not-for-response" not in str(result.model_dump())
    assert "temporary-value" not in str(result.model_dump())
    assert set(request_methods) == {"GET"}


def test_rejects_successful_run_before_downloading_logs() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_workflow_run(conclusion="success"))

    service = GitHubIntegrationService(_client(httpx.MockTransport(handler)))

    with pytest.raises(WorkflowRunNotFailedError):
        service.analyze_failed_workflow_run("acme", "demo", 42)


def test_reports_missing_workflow_logs() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/42"):
            return httpx.Response(200, json=_workflow_run())
        return httpx.Response(404)

    service = GitHubIntegrationService(_client(httpx.MockTransport(handler)))

    with pytest.raises(GitHubLogsUnavailableError):
        service.analyze_failed_workflow_run("acme", "demo", 42)


def test_maps_authentication_and_rate_limit_errors() -> None:
    auth_client = _client(httpx.MockTransport(lambda request: httpx.Response(401)))
    with pytest.raises(GitHubAuthenticationError):
        auth_client.list_repositories(page=1, per_page=30)

    rate_client = _client(
        httpx.MockTransport(lambda request: httpx.Response(403, headers={"X-RateLimit-Remaining": "0"}))
    )
    with pytest.raises(GitHubRateLimitError):
        rate_client.list_repositories(page=1, per_page=30)


def test_rejects_malformed_workflow_run_pagination_response() -> None:
    client = _client(
        httpx.MockTransport(
            lambda request: httpx.Response(
                200, json={"total_count": "not-an-integer", "workflow_runs": []}
            )
        )
    )

    with pytest.raises(GitHubResponseError):
        client.list_workflow_runs("acme", "demo", status="failure", page=1, per_page=30)


@pytest.mark.parametrize("unsafe_name", ["../outside.txt", "/absolute.txt", "C:\\logs\\run.txt"])
def test_rejects_path_traversal_style_log_members(unsafe_name: str) -> None:
    archive = _archive_with_entries({unsafe_name: "Permission denied"})

    with pytest.raises(GitHubLogsUnavailableError) as error:
        GitHubClient._extract_logs(archive)

    assert unsafe_name not in error.value.public_detail


def test_rejects_excessive_log_files_and_large_individual_log() -> None:
    excessive_entries = {f"log-{index}.txt": "x" for index in range(101)}
    with pytest.raises(GitHubLogSizeError):
        GitHubClient._extract_logs(_archive_with_entries(excessive_entries))

    large_entry = {"large.txt": "x" * (GitHubClient._max_log_file_bytes + 1)}
    with pytest.raises(GitHubLogSizeError):
        GitHubClient._extract_logs(_archive_with_entries(large_entry))


def test_redacts_sensitive_log_filename_before_response() -> None:
    archive = _archive_with_entries({"token=not-for-response.log": "Permission denied"})

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/42"):
            return httpx.Response(200, json=_workflow_run())
        if request.url.path.endswith("/logs"):
            return httpx.Response(302, headers={"Location": "https://logs.example.test/run.zip"})
        return httpx.Response(200, content=archive)

    result = GitHubIntegrationService(_client(httpx.MockTransport(handler))).analyze_failed_workflow_run(
        "acme", "demo", 42
    )

    assert "not-for-response" not in str(result.model_dump())
    assert "[REDACTED]" in result.log_files_processed[0]


def test_maps_network_timeout_to_sanitized_upstream_error() -> None:
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("connection failed", request=request)

    client = _client(httpx.MockTransport(timeout_handler))
    with pytest.raises(GitHubResponseError) as error:
        client.list_repositories(page=1, per_page=30)

    assert "connection failed" not in error.value.public_detail
