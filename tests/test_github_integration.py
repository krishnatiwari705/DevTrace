
"""Tests for GitHub API integration and secure workflow log downloads."""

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
    GitHubNotFoundError,
    GitHubPermissionError,
    GitHubRateLimitError,
    GitHubResponseError,
)
from devtrace.services.github_integration import (
    GitHubIntegrationService,
    WorkflowRunNotFailedError,
)


ARCHIVE_HOST = "objects.githubusercontent.com"


def _logs_archive(content: str) -> bytes:
    """Create a ZIP archive containing one workflow log."""
    buffer = BytesIO()

    with ZipFile(buffer, "w") as archive:
        archive.writestr("build.log", content)

    return buffer.getvalue()


def _archive_with_entries(entries: dict[str, str]) -> bytes:
    """Create a ZIP archive with multiple named entries."""
    buffer = BytesIO()

    with ZipFile(buffer, "w") as archive:
        for filename, content in entries.items():
            archive.writestr(filename, content)

    return buffer.getvalue()


def _workflow_run(
    *,
    conclusion: str = "failure",
) -> dict:
    return {
        "id": 42,
        "name": "CI",
        "display_title": "Build and test",
        "status": "completed",
        "conclusion": conclusion,
        "html_url": "https://github.com/acme/demo/actions/runs/42",
        "created_at": "2026-11-30T10:00:00Z",
        "updated_at": "2026-11-30T10:05:00Z",
        "head_branch": "main",
        "head_sha": "abc123",
    }


def _client(
    transport: httpx.BaseTransport,
) -> GitHubClient:
    """Build an authenticated mock GitHub client."""
    return GitHubClient(
        GitHubSettings(token="test-token"),
        client=httpx.Client(
            base_url="https://api.github.com",
            transport=transport,
            headers={
                "Authorization": "Bearer test-token",
                "Accept": "application/vnd.github+json",
                "User-Agent": "devtrace-test",
            },
        ),
    )


def _redirect_response(
    filename: str = "run.zip",
) -> httpx.Response:
    return httpx.Response(
        302,
        headers={
            "Location": f"https://{ARCHIVE_HOST}/{filename}",
        },
    )


def test_lists_repositories() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/user/repos"
        assert request.headers["Authorization"] == "Bearer test-token"

        return httpx.Response(
            200,
            json=[
                {
                    "id": 123,
                    "owner": {"login": "acme"},
                    "name": "demo",
                    "full_name": "acme/demo",
                    "private": True,
                    "html_url": "https://github.com/acme/demo",
                }
            ],
        )

    service = GitHubIntegrationService(
        _client(httpx.MockTransport(handler))
    )

    try:
        result = service.list_repositories(page=1, per_page=30)

        assert len(result.repositories) == 1
        assert result.repositories[0].full_name == "acme/demo"
    finally:
        service.close()


def test_lists_workflow_runs() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/repos/acme/demo/actions/runs"
        assert request.url.params["status"] == "failure"

        return httpx.Response(
            200,
            json={
                "total_count": 1,
                "workflow_runs": [_workflow_run()],
            },
        )

    service = GitHubIntegrationService(
        _client(httpx.MockTransport(handler))
    )

    try:
        result = service.list_workflow_runs(
            "acme",
            "demo",
            status="failure",
            page=1,
            per_page=30,
        )

        assert result.total_count == 1
        assert len(result.workflow_runs) == 1
        assert result.workflow_runs[0].id == 42
    finally:
        service.close()


def test_analyzes_downloaded_failed_run_logs_without_forwarding_token() -> None:
    archive = _logs_archive(
        "setup\nPermission denied; token=not-for-response"
    )
    request_methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        request_methods.append(request.method)

        if request.url.path == "/repos/acme/demo/actions/runs/42":
            return httpx.Response(200, json=_workflow_run())

        if request.url.path == "/repos/acme/demo/actions/runs/42/logs":
            return _redirect_response("run-42.zip")

        assert str(request.url) == (
            f"https://{ARCHIVE_HOST}/run-42.zip"
        )
        assert "Authorization" not in request.headers

        return httpx.Response(200, content=archive)

    service = GitHubIntegrationService(
        _client(httpx.MockTransport(handler))
    )

    try:
        result = service.analyze_failed_workflow_run(
            "acme",
            "demo",
            42,
        )

        assert result is not None

        assert any(
            "Permission denied" in evidence.excerpt
            for finding in result.analysis.findings
            for evidence in finding.evidence
        )

        serialized = result.model_dump_json()

        assert "not-for-response" not in serialized
        assert "Permission denied" in serialized
        assert request_methods == ["GET", "GET", "GET"]

    finally:
        service.close()


def test_rejects_successful_workflow_before_downloading_logs() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/42"):
            return httpx.Response(
                200,
                json=_workflow_run(conclusion="success"),
            )

        pytest.fail("Logs must not be downloaded for a successful run")

    service = GitHubIntegrationService(
        _client(httpx.MockTransport(handler))
    )

    try:
        with pytest.raises(WorkflowRunNotFailedError):
            service.analyze_failed_workflow_run(
                "acme",
                "demo",
                42,
            )
    finally:
        service.close()


def test_handles_missing_workflow_logs() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/logs"):
            return httpx.Response(404)

        return httpx.Response(200, json=_workflow_run())

    client = _client(httpx.MockTransport(handler))

    with pytest.raises(
        (GitHubLogsUnavailableError, GitHubNotFoundError)
    ):
        client.download_workflow_run_logs("acme", "demo", 42)


def test_maps_authentication_failure() -> None:
    client = _client(
        httpx.MockTransport(
            lambda request: httpx.Response(401)
        )
    )

    with pytest.raises(GitHubAuthenticationError):
        client.list_repositories(page=1, per_page=30)


def test_maps_permission_failure() -> None:
    client = _client(
        httpx.MockTransport(
            lambda request: httpx.Response(403)
        )
    )

    with pytest.raises(GitHubPermissionError):
        client.list_repositories(page=1, per_page=30)


def test_maps_rate_limit_failure() -> None:
    client = _client(
        httpx.MockTransport(
            lambda request: httpx.Response(
                403,
                headers={"X-RateLimit-Remaining": "0"},
            )
        )
    )

    with pytest.raises(GitHubRateLimitError):
        client.list_repositories(page=1, per_page=30)


def test_rejects_malformed_pagination_response() -> None:
    client = _client(
        httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={
                    "total_count": "not-a-number",
                    "workflow_runs": [],
                },
            )
        )
    )

    with pytest.raises(GitHubResponseError):
        client.list_workflow_runs(
            "acme",
            "demo",
            status=None,
            page=1,
            per_page=30,
        )


def test_rejects_archive_path_traversal() -> None:
    archive = _archive_with_entries(
        {"../outside.log": "Permission denied"}
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/logs"):
            return _redirect_response()

        return httpx.Response(200, content=archive)

    client = _client(httpx.MockTransport(handler))

    with pytest.raises(GitHubLogsUnavailableError):
        client.download_workflow_run_logs("acme", "demo", 42)


def test_rejects_excessive_archive_files() -> None:
    archive = _archive_with_entries(
        {
            f"log-{number}.txt": "failure"
            for number in range(101)
        }
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/logs"):
            return _redirect_response()

        return httpx.Response(200, content=archive)

    client = _client(httpx.MockTransport(handler))

    with pytest.raises(GitHubLogSizeError):
        client.download_workflow_run_logs("acme", "demo", 42)


def test_rejects_oversized_archive_member() -> None:
    archive = _archive_with_entries(
        {
            "large.log": "x" * (512 * 1024 + 1),
        }
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/logs"):
            return _redirect_response()

        return httpx.Response(200, content=archive)

    client = _client(httpx.MockTransport(handler))

    with pytest.raises(GitHubLogSizeError):
        client.download_workflow_run_logs("acme", "demo", 42)


def test_redacts_sensitive_log_filename_before_response() -> None:
    archive = _archive_with_entries(
        {
            "token=not-for-response.log": "Permission denied"
        }
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/42"):
            return httpx.Response(200, json=_workflow_run())

        if request.url.path.endswith("/logs"):
            return _redirect_response("run.zip")

        return httpx.Response(200, content=archive)

    service = GitHubIntegrationService(
        _client(httpx.MockTransport(handler))
    )

    try:
        result = service.analyze_failed_workflow_run(
            "acme",
            "demo",
            42,
        )

        serialized = result.model_dump_json()

        assert "not-for-response" not in serialized
        assert "Permission denied" in serialized
    finally:
        service.close()


def test_rejects_unsafe_archive_redirect() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/logs"):
            return httpx.Response(
                302,
                headers={
                    "Location": "https://attacker.example/run.zip"
                },
            )

        pytest.fail("Untrusted archive host must not be requested")

    client = _client(httpx.MockTransport(handler))

    with pytest.raises(GitHubLogsUnavailableError):
        client.download_workflow_run_logs("acme", "demo", 42)


def test_rejects_http_archive_redirect() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/logs"):
            return httpx.Response(
                302,
                headers={
                    "Location": f"http://{ARCHIVE_HOST}/run.zip"
                },
            )

        pytest.fail("HTTP archive URL must not be requested")

    client = _client(httpx.MockTransport(handler))

    with pytest.raises(GitHubLogsUnavailableError):
        client.download_workflow_run_logs("acme", "demo", 42)


def test_rejects_archive_redirect_with_url_credentials() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/logs"):
            return httpx.Response(
                302,
                headers={
                    "Location": (
                        f"https://user:secret@{ARCHIVE_HOST}/run.zip"
                    )
                },
            )

        pytest.fail("Credential-bearing archive URL must not be requested")

    client = _client(httpx.MockTransport(handler))

    with pytest.raises(GitHubLogsUnavailableError):
        client.download_workflow_run_logs("acme", "demo", 42)


def test_rejects_archive_redirect_chain_to_untrusted_host() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/logs"):
            return _redirect_response("first.zip")

        if request.url.path.endswith("/first.zip"):
            return httpx.Response(
                302,
                headers={
                    "Location": "https://attacker.example/second.zip"
                },
            )

        pytest.fail("Untrusted redirect destination must not be requested")

    client = _client(httpx.MockTransport(handler))

    with pytest.raises(GitHubLogsUnavailableError):
        client.download_workflow_run_logs("acme", "demo", 42)


def test_never_forwards_authorization_through_archive_redirect_chain() -> None:
    archive = _logs_archive("Permission denied")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/logs"):
            return _redirect_response("first.zip")

        assert request.url.host == ARCHIVE_HOST
        assert "Authorization" not in request.headers

        if request.url.path.endswith("/first.zip"):
            return httpx.Response(
                302,
                headers={
                    "Location": (
                        f"https://{ARCHIVE_HOST}/second.zip"
                    )
                },
            )

        if request.url.path.endswith("/second.zip"):
            return httpx.Response(200, content=archive)

        pytest.fail(f"Unexpected request: {request.url}")

    client = _client(httpx.MockTransport(handler))

    logs, filenames = client.download_workflow_run_logs(
        "acme",
        "demo",
        42,
    )

    assert "Permission denied" in logs
    assert filenames == ["build.log"]


def test_rejects_malformed_zip_archive() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/logs"):
            return _redirect_response()

        return httpx.Response(
            200,
            content=b"this is not a zip archive",
        )

    client = _client(httpx.MockTransport(handler))

    with pytest.raises(GitHubLogsUnavailableError):
        client.download_workflow_run_logs("acme", "demo", 42)


def test_redacts_github_metadata_and_strips_url_credentials_and_queries() -> None:
    repository_secret = "repository-secret-fixture"
    workflow_secret = "workflow-secret-fixture"

    run = _workflow_run()

    run.update(
        {
            "name": f"token={workflow_secret}",
            "display_title": f"token={workflow_secret}",
            "head_branch": f"token={workflow_secret}",
            "head_sha": f"token={workflow_secret}",
            "html_url": (
                f"https://user:{workflow_secret}@github.com/"
                f"acme/demo/actions/runs/42?token={workflow_secret}"
            ),
        }
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/user/repos":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 123,
                        "owner": {
                            "login": f"token={repository_secret}"
                        },
                        "name": "demo",
                        "full_name": f"token={repository_secret}",
                        "private": True,
                        "html_url": (
                            f"https://user:{repository_secret}@github.com/"
                            f"acme/demo?token={repository_secret}"
                        ),
                    }
                ],
            )

        if request.url.path.endswith("/actions/runs"):
            return httpx.Response(
                200,
                json={
                    "total_count": 1,
                    "workflow_runs": [run],
                },
            )

        if request.url.path.endswith("/42"):
            return httpx.Response(200, json=run)

        if request.url.path.endswith("/logs"):
            return _redirect_response("build.zip")

        if request.url.host == ARCHIVE_HOST:
            return httpx.Response(
                200,
                content=_archive_with_entries(
                    {"build.log": "CI failed\n"}
                ),
                headers={"Content-Type": "application/zip"},
            )

        pytest.fail(f"Unexpected request: {request.url}")

    service = GitHubIntegrationService(
        _client(httpx.MockTransport(handler))
    )

    try:
        repositories = service.list_repositories(
            page=1,
            per_page=30,
        )

        workflow_runs = service.list_workflow_runs(
            "acme",
            "demo",
            status="failure",
            page=1,
            per_page=30,
        )

        repository_json = repositories.model_dump_json()
        workflow_json = workflow_runs.model_dump_json()

        assert repository_secret not in repository_json
        assert workflow_secret not in workflow_json

        assert "user:" not in repository_json
        assert "user:" not in workflow_json

        assert "?token=" not in repository_json
        assert "?token=" not in workflow_json

        assert repositories.repositories[0].html_url == (
            "https://github.com/acme/demo"
        )

        assert workflow_runs.workflow_runs[0].html_url == (
            "https://github.com/acme/demo/actions/runs/42"
        )

        logs_response = service.fetch_failed_workflow_logs(
            "acme",
            "demo",
            42,
            max_output_characters=1000,
        )

        serialized_logs = logs_response.model_dump_json()

        assert "CI failed" in serialized_logs
        assert repository_secret not in serialized_logs
        assert workflow_secret not in serialized_logs

    finally:
        service.close()


def test_sanitize_url_only_allows_canonical_github_https_urls() -> None:
    service = GitHubIntegrationService(
        _client(
            httpx.MockTransport(
                lambda request: httpx.Response(200, json=[])
            )
        )
    )

    try:
        sanitize = service._sanitize_url

        assert sanitize(
            "https://github.com/acme/demo?token=secret"
        ) == "https://github.com/acme/demo"

        assert sanitize(
            "https://user:secret@github.com/acme/demo"
        ) == "https://github.com/acme/demo"

        assert sanitize("http://github.com/acme/demo") == ""
        assert sanitize("https://attacker.example/acme/demo") == ""
        assert sanitize("javascript:alert(1)") == ""

    finally:
        service.close()


def test_rejects_archive_content_length_over_limit() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/logs"):
            return _redirect_response()

        return httpx.Response(
            200,
            headers={
                "Content-Length": str(10 * 1024 * 1024 + 1)
            },
            content=b"x",
        )

    client = _client(httpx.MockTransport(handler))

    with pytest.raises(GitHubLogSizeError):
        client.download_workflow_run_logs("acme", "demo", 42)
