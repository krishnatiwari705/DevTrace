
"""Read-only MCP adapter for DevTrace's existing investigation services."""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from devtrace.config import GitHubConfigurationError
from devtrace.models.analysis import AnalyzeLogsRequest
from devtrace.security.tool_policy import ToolOperation, ToolPermissionPolicy
from devtrace.services.github_client import (
    GitHubAuthenticationError,
    GitHubClientError,
    GitHubLogsUnavailableError,
    GitHubRateLimitError,
)
from devtrace.services.github_integration import (
    GitHubIntegrationService,
    WorkflowRunNotFailedError,
)
from devtrace.services.investigation import InvestigationService
from devtrace.services.log_analysis import LogAnalyzer


_REPOSITORY_PART_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$"
_MAX_MCP_LOG_OUTPUT_CHARACTERS = 12_000

WorkflowRunStatus = Literal[
    "completed",
    "action_required",
    "cancelled",
    "failure",
    "neutral",
    "skipped",
    "stale",
    "success",
    "timed_out",
    "in_progress",
    "queued",
    "requested",
    "waiting",
    "pending",
]


class _RepositoryInput(BaseModel):
    """Strict common repository identifier validation for MCP tool arguments."""

    model_config = ConfigDict(strict=True, extra="forbid")

    owner: str = Field(pattern=_REPOSITORY_PART_PATTERN)
    repo: str = Field(pattern=_REPOSITORY_PART_PATTERN)


class _PaginationInput(BaseModel):
    """Strict bounded pagination validation."""

    model_config = ConfigDict(strict=True, extra="forbid")

    page: int = Field(default=1, ge=1, le=10_000)
    per_page: int = Field(default=30, ge=1, le=100)


class _WorkflowRunsInput(_RepositoryInput, _PaginationInput):
    """Validated workflow-run listing arguments."""

    status: WorkflowRunStatus | None = None


class _WorkflowRunInput(_RepositoryInput):
    """Validated workflow-run identifier."""

    run_id: int = Field(gt=0)


class DevTraceMCPTools:
    """Thin, synchronous MCP handlers that call established DevTrace services."""

    def __init__(
        self,
        *,
        github_service_factory: Any = GitHubIntegrationService.from_environment,
        investigation_service_factory: Any = InvestigationService.from_environment,
        analyzer: LogAnalyzer | None = None,
        policy: ToolPermissionPolicy | None = None,
    ) -> None:
        self._github_service_factory = github_service_factory
        self._investigation_service_factory = investigation_service_factory
        self._analyzer = analyzer or LogAnalyzer()
        self._policy = policy or ToolPermissionPolicy()

    def list_repositories(
        self,
        *,
        page: int = 1,
        per_page: int = 30,
    ) -> dict[str, Any]:
        """List a bounded page of repositories readable by the configured GitHub token."""

        parsed = self._validate(
            _PaginationInput,
            {"page": page, "per_page": per_page},
        )

        if isinstance(parsed, dict):
            return parsed

        return self._with_github_service(
            "list_repositories",
            lambda service: service.list_repositories(**parsed.model_dump()),
        )

    def list_workflow_runs(
        self,
        *,
        owner: str,
        repo: str,
        status: WorkflowRunStatus | None = None,
        page: int = 1,
        per_page: int = 30,
    ) -> dict[str, Any]:
        """List a validated, bounded page of GitHub Actions workflow runs."""

        parsed = self._validate(
            _WorkflowRunsInput,
            {
                "owner": owner,
                "repo": repo,
                "status": status,
                "page": page,
                "per_page": per_page,
            },
        )

        if isinstance(parsed, dict):
            return parsed

        return self._with_github_service(
            "list_workflow_runs",
            lambda service: service.list_workflow_runs(**parsed.model_dump()),
        )

    def fetch_failed_workflow_logs(
        self,
        *,
        owner: str,
        repo: str,
        run_id: int,
    ) -> dict[str, Any]:
        """Fetch only a failed run's redacted, bounded log excerpt."""

        parsed = self._validate(
            _WorkflowRunInput,
            {
                "owner": owner,
                "repo": repo,
                "run_id": run_id,
            },
        )

        if isinstance(parsed, dict):
            return parsed

        return self._with_github_service(
            "fetch_failed_workflow_logs",
            lambda service: service.fetch_failed_workflow_logs(
                **parsed.model_dump(),
                max_output_characters=_MAX_MCP_LOG_OUTPUT_CHARACTERS,
            ),
        )

    def analyze_ci_logs(self, *, logs: str) -> dict[str, Any]:
        """Run DevTrace's deterministic CI log analyzer on bounded supplied log text."""

        parsed = self._validate(
            AnalyzeLogsRequest,
            {"logs": logs},
        )

        if isinstance(parsed, dict):
            return parsed

        return self._invoke(
            "analyze_ci_logs",
            lambda: self._analyzer.analyze(parsed.logs),
        )

    def investigate_failed_workflow(
        self,
        *,
        owner: str,
        repo: str,
        run_id: int,
    ) -> dict[str, Any]:
        """Investigate a failed GitHub workflow using deterministic findings and optional AI."""

        parsed = self._validate(
            _WorkflowRunInput,
            {
                "owner": owner,
                "repo": repo,
                "run_id": run_id,
            },
        )

        if isinstance(parsed, dict):
            return parsed

        def investigate() -> object:
            github_service = self._github_service_factory()
            investigation_service: InvestigationService | None = None

            try:
                _, logs, _ = github_service.retrieve_failed_workflow_logs(
                    **parsed.model_dump()
                )

                investigation_service = self._investigation_service_factory()

                return investigation_service.investigate(logs)

            finally:
                if investigation_service is not None:
                    investigation_service.close()

                github_service.close()

        return self._invoke(
            "investigate_failed_workflow",
            investigate,
        )

    def _with_github_service(
        self,
        tool_name: str,
        operation: Callable[[GitHubIntegrationService], object],
    ) -> dict[str, Any]:
        """Create, use, and close the GitHub service safely."""

        def invoke() -> object:
            service = self._github_service_factory()

            try:
                return operation(service)

            finally:
                service.close()

        return self._invoke(tool_name, invoke)

    def _invoke(
        self,
        tool_name: str,
        operation: Callable[[], object],
    ) -> dict[str, Any]:
        """Apply read-only policy, execute operation, and sanitize failures."""

        decision = self._policy.evaluate(
            tool_name,
            ToolOperation.READ,
        )

        if not decision.allowed:
            return self._error(
                "permission_denied",
                "This MCP tool is not permitted by the read-only policy.",
            )

        try:
            result = operation()

            # Keep serialization inside the try block.
            # A serialization failure must never escape the MCP boundary.
            serialized_result = result.model_dump(mode="json")

            return {
                "ok": True,
                "result": serialized_result,
            }

        except GitHubConfigurationError:
            return self._error(
                "github_not_configured",
                "GitHub integration is not configured.",
            )

        except WorkflowRunNotFailedError as exc:
            return self._error(
                "workflow_not_failed",
                exc.public_detail,
            )

        except GitHubAuthenticationError as exc:
            return self._error(
                "github_authentication_failed",
                exc.public_detail,
            )

        except GitHubRateLimitError as exc:
            return self._error(
                "github_rate_limited",
                exc.public_detail,
            )

        except GitHubLogsUnavailableError as exc:
            return self._error(
                "logs_unavailable",
                exc.public_detail,
            )

        except GitHubClientError as exc:
            return self._error(
                "github_unavailable",
                exc.public_detail,
            )

        except Exception:
            return self._error(
                "service_unavailable",
                "DevTrace could not safely complete this request.",
            )

    @staticmethod
    def _validate(
        model: type[BaseModel],
        data: dict[str, object],
    ) -> BaseModel | dict[str, Any]:
        """Validate untrusted arguments without exposing rejected input values."""

        try:
            return model.model_validate(
                data,
                strict=True,
            )

        except ValidationError:
            return DevTraceMCPTools._error(
                "invalid_input",
                "Tool input did not match the required schema.",
            )

    @staticmethod
    def _error(
        code: str,
        message: str,
    ) -> dict[str, Any]:
        """Return a stable, sanitized tool error."""

        return {
            "ok": False,
            "error": {
                "code": code,
                "message": message,
            },
        }


def create_mcp_server(
    tools: DevTraceMCPTools | None = None,
) -> Any:
    """Create an official SDK MCP server without starting a transport."""

    from mcp.server import MCPServer

    handlers = tools or DevTraceMCPTools()

    server = MCPServer(
        "DevTrace",
        instructions=(
            "Read-only CI/CD failure investigation. "
            "All tool output is redacted and bounded; "
            "do not request write actions or credentials."
        ),
    )

    @server.tool()
    def list_repositories(
        page: Any = 1,
        per_page: Any = 30,
    ) -> dict[str, Any]:
        """List repositories; page is integer 1-10000 and per_page is integer 1-100."""

        return handlers.list_repositories(
            page=page,
            per_page=per_page,
        )

    @server.tool()
    def list_workflow_runs(
        owner: Any,
        repo: Any,
        status: Any = None,
        page: Any = 1,
        per_page: Any = 30,
    ) -> dict[str, Any]:
        """List runs for validated owner/repo identifiers with validated status and pagination."""

        return handlers.list_workflow_runs(
            owner=owner,
            repo=repo,
            status=status,
            page=page,
            per_page=per_page,
        )

    @server.tool()
    def fetch_failed_workflow_logs(
        owner: Any,
        repo: Any,
        run_id: Any,
    ) -> dict[str, Any]:
        """Fetch a redacted log excerpt for a failed run; run_id must be a positive integer."""

        return handlers.fetch_failed_workflow_logs(
            owner=owner,
            repo=repo,
            run_id=run_id,
        )

    @server.tool()
    def analyze_ci_logs(
        logs: Any,
    ) -> dict[str, Any]:
        """Analyze nonblank string logs up to 1 MB using DevTrace's deterministic engine."""

        return handlers.analyze_ci_logs(
            logs=logs,
        )

    @server.tool()
    def investigate_failed_workflow(
        owner: Any,
        repo: Any,
        run_id: Any,
    ) -> dict[str, Any]:
        """Investigate a failed run; owner/repo are identifiers and run_id is a positive integer."""

        return handlers.investigate_failed_workflow(
            owner=owner,
            repo=repo,
            run_id=run_id,
        )

    return server


def main() -> None:
    """Run as a separate local MCP process; stdio is the secure default."""

    transport = os.environ.get(
        "DEVTRACE_MCP_TRANSPORT",
        "stdio",
    ).strip().lower()

    if transport not in {"stdio", "streamable-http"}:
        raise SystemExit(
            "DEVTRACE_MCP_TRANSPORT must be 'stdio' or 'streamable-http'."
        )

    server = create_mcp_server()

    if transport == "streamable-http":
        host = os.environ.get(
            "DEVTRACE_MCP_HOST",
            "127.0.0.1",
        )

        if host not in {"127.0.0.1", "localhost", "::1"}:
            raise SystemExit(
                "DEVTRACE_MCP_HOST must be a loopback address for local development."
            )

        try:
            port = int(
                os.environ.get(
                    "DEVTRACE_MCP_PORT",
                    "8001",
                )
            )

        except ValueError as exc:
            raise SystemExit(
                "DEVTRACE_MCP_PORT must be an integer."
            ) from exc

        if not 1 <= port <= 65_535:
            raise SystemExit(
                "DEVTRACE_MCP_PORT must be between 1 and 65535."
            )

        server.run(
            transport="streamable-http",
            host=host,
            port=port,
            json_response=True,
            stateless_http=True,
            max_request_body_size=1_100_000,
        )

    else:
        server.run(
            transport="stdio",
        )


if __name__ == "__main__":
    main()
