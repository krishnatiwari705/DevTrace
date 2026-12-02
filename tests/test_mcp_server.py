
"""Regression tests for the thin, read-only MCP service adapter."""

from __future__ import annotations

import asyncio
import json

import httpx
from mcp import Client
import pytest

from devtrace.config import GitHubConfigurationError, GitHubSettings
from devtrace.models.github import (
    FailedWorkflowLogsResponse,
    GitHubRepository,
    GitHubRepositoryListResponse,
    WorkflowRun,
    WorkflowRunListResponse,
)
from devtrace.mcp_server import DevTraceMCPTools, create_mcp_server, main
from devtrace.security.tool_policy import PermissionDecision, ToolOperation
from devtrace.services.github_client import (
    GitHubAuthenticationError,
    GitHubLogsUnavailableError,
    GitHubRateLimitError,
    GitHubClient,
)
from devtrace.services.github_integration import (
    GitHubIntegrationService,
    WorkflowRunNotFailedError,
)
from devtrace.services.investigation import InvestigationService


def _workflow_run() -> WorkflowRun:
    return WorkflowRun(
        id=42,
        name="CI",
        display_title="Run tests",
        status="completed",
        conclusion="failure",
        html_url="https://github.com/acme/demo/actions/runs/42",
    )


class FakeGitHubService:
    """Service double that preserves the public GitHub integration interface."""

    def __init__(self) -> None:
        self.closed = False
        self.calls: list[str] = []

    def close(self) -> None:
        self.closed = True

    def list_repositories(
        self, *, page: int, per_page: int
    ) -> GitHubRepositoryListResponse:
        self.calls.append("list_repositories")
        return GitHubRepositoryListResponse(
            repositories=[
                GitHubRepository(
                    id=1,
                    owner="acme",
                    name="demo",
                    full_name="acme/demo",
                    private=True,
                    html_url="https://github.com/acme/demo",
                )
            ],
            page=page,
            per_page=per_page,
        )

    def list_workflow_runs(
        self,
        owner: str,
        repo: str,
        *,
        status: str | None,
        page: int,
        per_page: int,
    ) -> WorkflowRunListResponse:
        self.calls.append("list_workflow_runs")
        assert (owner, repo, status) == ("acme", "demo", "failure")
        return WorkflowRunListResponse(
            workflow_runs=[_workflow_run()],
            total_count=1,
            page=page,
            per_page=per_page,
        )

    def fetch_failed_workflow_logs(
        self,
        owner: str,
        repo: str,
        run_id: int,
        *,
        max_output_characters: int,
    ) -> FailedWorkflowLogsResponse:
        self.calls.append("fetch_failed_workflow_logs")
        assert (owner, repo, run_id, max_output_characters) == (
            "acme",
            "demo",
            42,
            12_000,
        )
        return FailedWorkflowLogsResponse(
            repository="acme/demo",
            workflow_run=_workflow_run(),
            log_files_processed=["build.txt"],
            line_count=2,
            log_excerpt="ERROR: test failed\n[REDACTED]",
            truncated=False,
        )

    def retrieve_failed_workflow_logs(
        self, owner: str, repo: str, run_id: int
    ):
        self.calls.append("retrieve_failed_workflow_logs")
        assert (owner, repo, run_id) == ("acme", "demo", 42)
        return (
            _workflow_run(),
            "Authorization: Basic dXNlcjpwYXNzd29yZA==\nPermission denied",
            ["build.txt"],
        )


def test_mcp_tools_delegate_to_existing_github_services_and_close_them() -> None:
    service = FakeGitHubService()
    tools = DevTraceMCPTools(github_service_factory=lambda: service)

    repositories = tools.list_repositories(page=2, per_page=10)
    runs = tools.list_workflow_runs(
        owner="acme", repo="demo", status="failure"
    )
    logs = tools.fetch_failed_workflow_logs(
        owner="acme", repo="demo", run_id=42
    )

    assert repositories["result"]["page"] == 2
    assert runs["result"]["workflow_runs"][0]["conclusion"] == "failure"
    assert logs["result"]["log_excerpt"] == "ERROR: test failed\n[REDACTED]"
    assert service.calls == [
        "list_repositories",
        "list_workflow_runs",
        "fetch_failed_workflow_logs",
    ]
    assert service.closed is True


def test_mcp_analyzer_redacts_secrets_and_rejects_invalid_input() -> None:
    tools = DevTraceMCPTools()

    analyzed = tools.analyze_ci_logs(
        logs="Authorization: Basic dXNlcjpwYXNzd29yZA==; Permission denied"
    )
    invalid = tools.analyze_ci_logs(logs="   ")

    assert analyzed["ok"] is True
    assert "dXNlcjpwYXNzd29yZA==" not in str(analyzed)
    assert "[REDACTED]" in str(analyzed)
    assert invalid == {
        "ok": False,
        "error": {
            "code": "invalid_input",
            "message": "Tool input did not match the required schema.",
        },
    }


def test_mcp_rejects_invalid_repository_and_bounds_pagination_without_calling_service() -> None:
    service = FakeGitHubService()
    tools = DevTraceMCPTools(github_service_factory=lambda: service)

    traversal = tools.list_workflow_runs(
        owner="../acme", repo="demo", status="failure"
    )
    unbounded = tools.list_repositories(page=1, per_page=101)

    assert traversal["error"]["code"] == "invalid_input"
    assert unbounded["error"]["code"] == "invalid_input"
    assert service.calls == []


def test_mcp_reports_missing_github_configuration_and_sanitizes_provider_errors() -> None:
    tools = DevTraceMCPTools(
        github_service_factory=lambda: (
            _ for _ in ()
        ).throw(GitHubAuthenticationError())
    )

    result = tools.list_repositories()

    assert result == {
        "ok": False,
        "error": {
            "code": "github_authentication_failed",
            "message": "GitHub authentication failed. Check the configured token.",
        },
    }


def test_mcp_reports_missing_github_credentials_without_exposing_environment_details() -> None:
    tools = DevTraceMCPTools(
        github_service_factory=lambda: (
            _ for _ in ()
        ).throw(GitHubConfigurationError("secret token"))
    )

    result = tools.list_repositories()

    assert result == {
        "ok": False,
        "error": {
            "code": "github_not_configured",
            "message": "GitHub integration is not configured.",
        },
    }


class DenyPolicy:
    def evaluate(
        self,
        tool_name: str,
        operation: ToolOperation,
        **_: object,
    ) -> PermissionDecision:
        return PermissionDecision(False, False, "blocked")


def test_mcp_policy_denial_happens_before_execution() -> None:
    service = FakeGitHubService()
    tools = DevTraceMCPTools(
        github_service_factory=lambda: service,
        policy=DenyPolicy(),
    )

    result = tools.list_repositories()

    assert result["error"]["code"] == "permission_denied"
    assert service.calls == []


class CapturingFailingProvider:
    def __init__(self) -> None:
        self.prompt = ""

    def investigate(self, prompt: str):
        self.prompt = prompt
        raise RuntimeError("provider unavailable")


def test_mcp_failed_workflow_investigation_redacts_before_ai_and_uses_fallback() -> None:
    service = FakeGitHubService()
    provider = CapturingFailingProvider()
    investigation_service = InvestigationService(provider=provider)

    tools = DevTraceMCPTools(
        github_service_factory=lambda: service,
        investigation_service_factory=lambda: investigation_service,
    )

    result = tools.investigate_failed_workflow(
        owner="acme", repo="demo", run_id=42
    )

    assert result["ok"] is True
    assert result["result"]["ai_status"] == "fallback"
    assert "dXNlcjpwYXNzd29yZA==" not in str(result)
    assert "dXNlcjpwYXNzd29yZA==" not in provider.prompt
    assert "[REDACTED]" in provider.prompt
    assert service.calls == ["retrieve_failed_workflow_logs"]
    assert service.closed is True


def test_mcp_refuses_a_non_failed_run_before_investigation() -> None:
    class SuccessfulRunService(FakeGitHubService):
        def retrieve_failed_workflow_logs(
            self, owner: str, repo: str, run_id: int
        ):
            self.calls.append("retrieve_failed_workflow_logs")
            raise WorkflowRunNotFailedError()

    service = SuccessfulRunService()

    tools = DevTraceMCPTools(
        github_service_factory=lambda: service,
        investigation_service_factory=lambda: (
            _ for _ in ()
        ).throw(AssertionError("must not run")),
    )

    result = tools.investigate_failed_workflow(
        owner="acme", repo="demo", run_id=42
    )

    assert result["error"] == {
        "code": "workflow_not_failed",
        "message": "The selected workflow run is not a failed run.",
    }
    assert service.calls == ["retrieve_failed_workflow_logs"]
    assert service.closed is True


def test_mcp_server_registers_exactly_the_five_documented_tools() -> None:
    server = create_mcp_server(DevTraceMCPTools())

    assert set(server._tool_manager._tools) == {
        "list_repositories",
        "list_workflow_runs",
        "fetch_failed_workflow_logs",
        "analyze_ci_logs",
        "investigate_failed_workflow",
    }
    assert (
        "per_page"
        in server._tool_manager._tools["list_repositories"].parameters["properties"]
    )


def test_mcp_server_handles_analyze_tool_through_official_in_process_client() -> None:
    async def invoke() -> tuple[set[str], dict[str, object]]:
        async with Client(create_mcp_server(DevTraceMCPTools())) as client:
            available = await client.list_tools()
            response = await client.call_tool(
                "analyze_ci_logs",
                {"logs": "Permission denied"},
            )
            return (
                {tool.name for tool in available.tools},
                response.structured_content,
            )

    tool_names, result = asyncio.run(invoke())

    assert "analyze_ci_logs" in tool_names
    assert result["ok"] is True
    assert (
        result["result"]["findings"][0]["category"]
        == "permission_failure"
    )


def test_mcp_protocol_validation_never_echoes_raw_secret_bearing_inputs() -> None:
    secret = "protocol-secret-not-for-response"

    async def invoke():
        async with Client(create_mcp_server(DevTraceMCPTools())) as client:
            return [
                await client.call_tool(
                    "analyze_ci_logs",
                    {"logs": ("x" * 1_000_001) + f" token={secret}"},
                ),
                await client.call_tool(
                    "analyze_ci_logs",
                    {"logs": {"token": secret}},
                ),
                await client.call_tool(
                    "analyze_ci_logs",
                    {"logs": 42},
                ),
                await client.call_tool(
                    "list_repositories",
                    {"page": "1", "per_page": "1"},
                ),
                await client.call_tool(
                    "list_workflow_runs",
                    {
                        "owner": f"../{secret}",
                        "repo": "demo",
                        "status": "failure",
                    },
                ),
            ]

    responses = asyncio.run(invoke())

    for response in responses:
        serialized = json.dumps(response.model_dump())

        assert secret not in serialized
        assert "input_value" not in serialized
        assert response.is_error is False
        assert response.structured_content["error"]["code"] == "invalid_input"


def test_mcp_maps_safe_github_error_codes() -> None:
    cases = [
        (GitHubRateLimitError(), "github_rate_limited"),
        (GitHubLogsUnavailableError(), "logs_unavailable"),
    ]

    for error, expected_code in cases:
        tools = DevTraceMCPTools(
            github_service_factory=lambda error=error: (
                _ for _ in ()
            ).throw(error)
        )

        result = tools.list_repositories()

        assert result["error"]["code"] == expected_code


def test_mcp_protocol_serialization_redacts_workflow_metadata() -> None:
    secret = "mcp-metadata-secret-not-for-output"

    payload = {
        "id": 42,
        "name": f"token={secret}",
        "display_title": f"Authorization: Bearer {secret}",
        "status": "completed",
        "conclusion": "failure",
        "html_url": (
            f"https://user:{secret}@github.com/acme/demo/actions/runs/42"
            f"?token={secret}"
        ),
        "head_branch": f"token={secret}",
        "head_sha": f"token={secret}",
    }

    http_client = httpx.Client(
        base_url="https://api.github.com",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={
                    "total_count": 1,
                    "workflow_runs": [payload],
                },
            )
        ),
        headers={"Authorization": "Bearer unit-test-token"},
    )

    service = GitHubIntegrationService(
        GitHubClient(
            GitHubSettings(token="unit-test-token"),
            client=http_client,
        )
    )

    async def invoke() -> str:
        tools = DevTraceMCPTools(
            github_service_factory=lambda: service
        )

        async with Client(create_mcp_server(tools)) as client:
            response = await client.call_tool(
                "list_workflow_runs",
                {
                    "owner": "acme",
                    "repo": "demo",
                    "status": "failure",
                },
            )
            return json.dumps(response.model_dump())

    serialized = asyncio.run(invoke())

    assert secret not in serialized
    assert "?token=" not in serialized
    assert "user:" not in serialized


def test_mcp_streamable_http_refuses_non_loopback_bindings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEVTRACE_MCP_TRANSPORT", "streamable-http")
    monkeypatch.setenv("DEVTRACE_MCP_HOST", "0.0.0.0")

    with pytest.raises(SystemExit, match="loopback"):
        main()


def test_mcp_serialization_failure_returns_sanitized_error() -> None:
    secret = "serialization-secret-not-for-output"

    class BrokenResult:
        def model_dump(self, **kwargs):
            raise RuntimeError(secret)

    tools = DevTraceMCPTools()

    result = tools._invoke(
        "analyze_ci_logs",
        lambda: BrokenResult(),
    )

    serialized = json.dumps(result)

    assert result["ok"] is False
    assert result["error"]["code"] == "service_unavailable"
    assert secret not in serialized
