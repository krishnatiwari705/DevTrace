
"""Service layer joining read-only GitHub data retrieval and log analysis."""

from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit

from devtrace.config import GitHubSettings
from devtrace.models.github import (
    FailedWorkflowRunAnalysisResponse,
    FailedWorkflowLogsResponse,
    GitHubRepository,
    GitHubRepositoryListResponse,
    WorkflowRun,
    WorkflowRunListResponse,
)
from devtrace.security.redaction import SecretRedactor
from devtrace.services.github_client import GitHubClient, GitHubClientError
from devtrace.services.log_analysis import LogAnalyzer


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

    def list_repositories(
        self, *, page: int, per_page: int
    ) -> GitHubRepositoryListResponse:
        return GitHubRepositoryListResponse(
            repositories=[
                self._sanitize_repository(repository)
                for repository in self._client.list_repositories(
                    page=page, per_page=per_page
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
        total_count, runs = self._client.list_workflow_runs(
            owner,
            repo,
            status=status,
            page=page,
            per_page=per_page,
        )

        return WorkflowRunListResponse(
            workflow_runs=[
                self._sanitize_workflow_run(run) for run in runs
            ],
            total_count=total_count,
            page=page,
            per_page=per_page,
        )

    def analyze_failed_workflow_run(
        self,
        owner: str,
        repo: str,
        run_id: int,
    ) -> FailedWorkflowRunAnalysisResponse:
        """Verify failure state, download logs, and return deterministic evidence."""
        workflow_run, logs, log_files = self.retrieve_failed_workflow_logs(
            owner, repo, run_id
        )

        return FailedWorkflowRunAnalysisResponse(
            repository=self._redact_text(f"{owner}/{repo}"),
            workflow_run=self._sanitize_workflow_run(workflow_run),
            log_files_processed=[
                self._redact_text(name) for name in log_files
            ],
            analysis=self._analyzer.analyze(logs),
        )

    def retrieve_failed_workflow_logs(
        self,
        owner: str,
        repo: str,
        run_id: int,
    ) -> tuple[WorkflowRun, str, list[str]]:
        """Return failed-run log text for trusted internal orchestration only.

        This method validates the GitHub conclusion before any archive download.
        Callers that serialize logs must redact and bound them first.
        """
        workflow_run = self._client.get_workflow_run(
            owner, repo, run_id
        )

        if workflow_run.conclusion != "failure":
            raise WorkflowRunNotFailedError()

        logs, log_files = self._client.download_workflow_run_logs(
            owner, repo, run_id
        )

        return workflow_run, logs, log_files

    def fetch_failed_workflow_logs(
        self,
        owner: str,
        repo: str,
        run_id: int,
        *,
        max_output_characters: int,
    ) -> FailedWorkflowLogsResponse:
        """Return a redacted, bounded excerpt after enforcing failed-run validation."""
        workflow_run, logs, log_files = self.retrieve_failed_workflow_logs(
            owner, repo, run_id
        )

        redacted_logs = self._redactor.redact(logs).text

        return FailedWorkflowLogsResponse(
            repository=self._redact_text(f"{owner}/{repo}"),
            workflow_run=self._sanitize_workflow_run(workflow_run),
            log_files_processed=[
                self._redact_text(name) for name in log_files
            ],
            line_count=len(redacted_logs.splitlines()) or 1,
            log_excerpt=redacted_logs[:max_output_characters],
            truncated=len(redacted_logs) > max_output_characters,
        )

    def _sanitize_repository(
        self,
        repository: GitHubRepository,
    ) -> GitHubRepository:
        """Return a redacted copy without changing internal GitHub request identifiers."""
        return repository.model_copy(
            update={
                "owner": self._redact_text(repository.owner),
                "name": self._redact_text(repository.name),
                "full_name": self._redact_text(repository.full_name),
                "html_url": self._sanitize_url(repository.html_url),
            }
        )

    def _sanitize_workflow_run(
        self,
        workflow_run: WorkflowRun,
    ) -> WorkflowRun:
        """Redact all upstream-controlled strings before they enter a public response."""
        return workflow_run.model_copy(
            update={
                "name": self._redact_text(workflow_run.name),
                "display_title": self._redact_optional_text(
                    workflow_run.display_title
                ),
                "status": self._redact_text(workflow_run.status),
                "conclusion": self._redact_optional_text(
                    workflow_run.conclusion
                ),
                "html_url": self._sanitize_url(workflow_run.html_url),
                "head_branch": self._redact_optional_text(
                    workflow_run.head_branch
                ),
                "head_sha": self._redact_optional_text(
                    workflow_run.head_sha
                ),
            }
        )

    def _redact_text(self, value: str) -> str:
        return self._redactor.redact(value).text

    def _redact_optional_text(self, value: str | None) -> str | None:
        return self._redact_text(value) if value is not None else None

    def _sanitize_url(self, value: str) -> str:
        """Expose only safe canonical GitHub HTTPS URLs."""
        redacted_value = self._redact_text(value)

        try:
            parts = urlsplit(redacted_value)
            hostname = parts.hostname

            if parts.scheme.lower() != "https":
                return ""

            if hostname is None or hostname.lower() != "github.com":
                return ""

            if parts.port not in (None, 443):
                return ""

            if not parts.path.startswith("/"):
                return ""

            # Remove userinfo, query parameters, and fragments.
            return urlunsplit(
                ("https", "github.com", parts.path, "", "")
            )

        except (ValueError, TypeError):
            return ""
