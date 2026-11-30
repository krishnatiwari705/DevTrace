"""HTTP routes for the DevTrace service."""

from collections.abc import Generator
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from devtrace.config import GitHubConfigurationError
from devtrace.models.analysis import AnalyzeLogsRequest, AnalyzeLogsResponse
from devtrace.models.github import (
    FailedWorkflowRunAnalysisResponse,
    GitHubRepositoryListResponse,
    WorkflowRunListResponse,
)
from devtrace.models.investigation import AIInvestigationRequest, AIInvestigationResponse
from devtrace.services.github_client import GitHubClientError
from devtrace.services.github_integration import GitHubIntegrationService
from devtrace.services.investigation import InvestigationService
from devtrace.services.log_analysis import LogAnalyzer

router = APIRouter()
_analyzer = LogAnalyzer()
_repository_part_pattern = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$"
WorkflowRunStatus = Literal[
    "completed", "action_required", "cancelled", "failure", "neutral", "skipped",
    "stale", "success", "timed_out", "in_progress", "queued", "requested",
    "waiting", "pending",
]


def get_github_service() -> Generator[GitHubIntegrationService, None, None]:
    """Create a request-scoped read-only GitHub service from environment configuration."""
    try:
        service = GitHubIntegrationService.from_environment()
    except GitHubConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    try:
        yield service
    finally:
        service.close()


def _raise_github_http_error(error: GitHubClientError) -> None:
    """Return sanitized GitHub errors without response bodies or token details."""
    raise HTTPException(status_code=error.status_code, detail=error.public_detail)


def get_investigation_service() -> Generator[InvestigationService, None, None]:
    """Create an optional-AI graph service; lack of Gemini config is not an error."""
    service = InvestigationService.from_environment()
    try:
        yield service
    finally:
        service.close()


@router.get("/health", tags=["system"])
def health() -> dict[str, str]:
    """Return liveness state without depending on external services."""
    return {"status": "ok"}


@router.get("/ready", tags=["system"])
def ready() -> dict[str, object]:
    """Return readiness for this stateless Milestone 1 service."""
    return {"status": "ready", "checks": {"application": "ok"}}


@router.post(
    "/api/v1/analyze-logs",
    response_model=AnalyzeLogsResponse,
    tags=["analysis"],
)
def analyze_logs(request: AnalyzeLogsRequest) -> AnalyzeLogsResponse:
    """Analyze a submitted CI/CD log using deterministic rules only."""
    return _analyzer.analyze(request.logs)


@router.post(
    "/api/v1/investigate-logs",
    response_model=AIInvestigationResponse,
    tags=["investigation"],
)
def investigate_logs(
    request: AIInvestigationRequest,
    service: Annotated[InvestigationService, Depends(get_investigation_service)],
) -> AIInvestigationResponse:
    """Return deterministic findings plus optional verified AI hypotheses."""
    return service.investigate(request.logs)


@router.get(
    "/api/v1/github/repositories",
    response_model=GitHubRepositoryListResponse,
    tags=["github"],
)
def list_github_repositories(
    service: Annotated[GitHubIntegrationService, Depends(get_github_service)],
    page: Annotated[int, Query(ge=1)] = 1,
    per_page: Annotated[int, Query(ge=1, le=100)] = 30,
) -> GitHubRepositoryListResponse:
    """List repositories accessible to the environment-configured read-only token."""
    try:
        return service.list_repositories(page=page, per_page=per_page)
    except GitHubClientError as exc:
        _raise_github_http_error(exc)


@router.get(
    "/api/v1/github/repositories/{owner}/{repo}/workflow-runs",
    response_model=WorkflowRunListResponse,
    tags=["github"],
)
def list_github_workflow_runs(
    owner: Annotated[str, Path(pattern=_repository_part_pattern)],
    repo: Annotated[str, Path(pattern=_repository_part_pattern)],
    service: Annotated[GitHubIntegrationService, Depends(get_github_service)],
    status: WorkflowRunStatus | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    per_page: Annotated[int, Query(ge=1, le=100)] = 30,
) -> WorkflowRunListResponse:
    """List GitHub Actions workflow runs, e.g. ``?status=failure``."""
    try:
        return service.list_workflow_runs(
            owner, repo, status=status, page=page, per_page=per_page
        )
    except GitHubClientError as exc:
        _raise_github_http_error(exc)


@router.get(
    "/api/v1/github/repositories/{owner}/{repo}/workflow-runs/{run_id}/analysis",
    response_model=FailedWorkflowRunAnalysisResponse,
    tags=["github"],
)
def analyze_failed_github_workflow_run(
    owner: Annotated[str, Path(pattern=_repository_part_pattern)],
    repo: Annotated[str, Path(pattern=_repository_part_pattern)],
    run_id: Annotated[int, Path(gt=0)],
    service: Annotated[GitHubIntegrationService, Depends(get_github_service)],
) -> FailedWorkflowRunAnalysisResponse:
    """Download a failed run's logs and return deterministic DevTrace evidence."""
    try:
        return service.analyze_failed_workflow_run(owner, repo, run_id)
    except GitHubClientError as exc:
        _raise_github_http_error(exc)

