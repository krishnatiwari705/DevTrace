"""Service layer joining read-only GitHub data retrieval and log analysis."""

from __future__ import annotations

from devtrace.config import GitHubSettings
from devtrace.models.github import (
    FailedWorkflowRunAnalysisResponse,
    GitHubRepositoryListResponse,
    WorkflowRunListResponse,
)
from devtrace.services.github_client import GitHubClient, GitHubClientError
from devtrace.services.log_analysis import LogAnalyzer
from devtrace.security.redaction import SecretRedactor


class WorkflowRunNotFailedError(GitHubClientError):
    """Prevent investigation endpoint misuse for a non-failed workflow run."""

    status_code = 409
    public_detail = "The selected workflow run is not a failed run."


class GitHubIntegrationService:
    """Coordinates read-only GitHub API calls with deterministic DevTrace analysis."""

    def __init__(
        self,
        client: GitHubClient,
        analyzer: LogAnalyzer | None = None,
        redactor: SecretRedactor | None = None,
    ) -> None:
        self._client = client
        self._analyzer = analyzer or LogAnalyzer()
        self._redactor = redactor or SecretRedactor()

    @classmethod
    def from_environment(cls) -> "GitHubIntegrationService":
        """Construct a service using an environment-provided GitHub token."""
        return cls(GitHubClient(GitHubSettings.from_environment()))

    def close(self) -> None:
        """Release underlying HTTP resources."""
        self._client.close()

    def list_repositories(self, *, page: int, per_page: int) -> GitHubRepositoryListResponse:
        return GitHubRepositoryListResponse(
            repositories=self._client.list_repositories(page=page, per_page=per_page),
            page=page,
            per_page=per_page,
        )

    def list_workflow_runs(
        self, owner: str, repo: str, *, status: str | None, page: int, per_page: int
    ) -> WorkflowRunListResponse:
        total_count, runs = self._client.list_workflow_runs(
            owner, repo, status=status, page=page, per_page=per_page
        )
        return WorkflowRunListResponse(
            workflow_runs=runs, total_count=total_count, page=page, per_page=per_page
        )

    def analyze_failed_workflow_run(
        self, owner: str, repo: str, run_id: int
    ) -> FailedWorkflowRunAnalysisResponse:
        """Verify failure state, download logs, and return deterministic evidence."""
        workflow_run = self._client.get_workflow_run(owner, repo, run_id)
        if workflow_run.conclusion != "failure":
            raise WorkflowRunNotFailedError()
        logs, log_files = self._client.download_workflow_run_logs(owner, repo, run_id)
        return FailedWorkflowRunAnalysisResponse(
            repository=f"{owner}/{repo}",
            workflow_run=workflow_run,
            log_files_processed=[self._redactor.redact(name).text for name in log_files],
            analysis=self._analyzer.analyze(logs),
        )
