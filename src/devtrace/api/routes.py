
"""HTTP routes for the DevTrace service."""

from collections.abc import Generator
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from devtrace.config import GitHubConfigurationError
from devtrace.models.analysis import AnalyzeLogsRequest, AnalyzeLogsResponse
from devtrace.models.github import (
    FailedWorkflowRunAnalysisResponse,
    GitHubRepositoryListResponse,
    WorkflowRunListResponse,
)
from devtrace.models.investigation import (
    AIInvestigationRequest,
    AIInvestigationResponse,
)
from devtrace.repositories.investigation_repository import (
    InvestigationRepository,
)
from devtrace.services.github_client import GitHubClientError
from devtrace.services.github_integration import GitHubIntegrationService
from devtrace.services.investigation import InvestigationService
from devtrace.services.log_analysis import LogAnalyzer


router = APIRouter()
_analyzer = LogAnalyzer()

_repository_part_pattern = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$"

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


def get_github_service() -> Generator[GitHubIntegrationService, None, None]:
    """Create a request-scoped read-only GitHub service."""

    try:
        service = GitHubIntegrationService.from_environment()
    except GitHubConfigurationError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        ) from exc

    try:
        yield service
    finally:
        service.close()


def _raise_github_http_error(error: GitHubClientError) -> None:
    """Return sanitized GitHub errors without exposing response bodies or tokens."""

    raise HTTPException(
        status_code=error.status_code,
        detail=error.public_detail,
    ) from error


def get_investigation_service() -> Generator[InvestigationService, None, None]:
    """Create an optional-AI investigation service."""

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
def ready(request: Request) -> dict[str, object]:
    """Check application readiness and PostgreSQL availability."""

    checks: dict[str, str] = {"application": "ok"}

    # Lifespan may not have run in isolated tests.
    session_factory = getattr(
        request.app.state,
        "session_factory",
        None,
    )

    if session_factory is not None:
        try:
            with session_factory() as session:
                session.execute(text("SELECT 1"))

            checks["database"] = "ok"

        except SQLAlchemyError:
            raise HTTPException(
                status_code=503,
                detail="Database readiness check failed.",
            ) from None

    return {
        "status": "ready",
        "checks": checks,
    }


@router.post(
    "/api/v1/analyze-logs",
    response_model=AnalyzeLogsResponse,
    tags=["analysis"],
)
def analyze_logs(
    request: AnalyzeLogsRequest,
) -> AnalyzeLogsResponse:
    """Analyze CI/CD logs using deterministic rules."""

    return _analyzer.analyze(request.logs)


@router.post(
    "/api/v1/investigate-logs",
    response_model=AIInvestigationResponse,
    tags=["investigation"],
)
def investigate_logs(
    request: AIInvestigationRequest,
    http_request: Request,
    service: Annotated[
        InvestigationService,
        Depends(get_investigation_service),
    ],
) -> AIInvestigationResponse:
    """Investigate logs and persist results when PostgreSQL is available."""

    result = service.investigate(request.logs)

    # Do not fail isolated tests where application lifespan was not started.
    session_factory = getattr(
        http_request.app.state,
        "session_factory",
        None,
    )

    if session_factory is not None:
        try:
            repository = InvestigationRepository(session_factory)
            repository.save(result)

        except (SQLAlchemyError, ValueError):
            raise HTTPException(
                status_code=503,
                detail=(
                    "Investigation completed, but its result "
                    "could not be persisted."
                ),
            ) from None

    return result


@router.get(
    "/api/v1/github/repositories",
    response_model=GitHubRepositoryListResponse,
    tags=["github"],
)
def list_github_repositories(
    service: Annotated[
        GitHubIntegrationService,
        Depends(get_github_service),
    ],
    page: Annotated[int, Query(ge=1)] = 1,
    per_page: Annotated[int, Query(ge=1, le=100)] = 30,
) -> GitHubRepositoryListResponse:
    """List repositories accessible to the configured GitHub token."""

    try:
        return service.list_repositories(
            page=page,
            per_page=per_page,
        )
    except GitHubClientError as exc:
        _raise_github_http_error(exc)


@router.get(
    "/api/v1/github/repositories/{owner}/{repo}/workflow-runs",
    response_model=WorkflowRunListResponse,
    tags=["github"],
)
def list_github_workflow_runs(
    owner: Annotated[
        str,
        Path(pattern=_repository_part_pattern),
    ],
    repo: Annotated[
        str,
        Path(pattern=_repository_part_pattern),
    ],
    service: Annotated[
        GitHubIntegrationService,
        Depends(get_github_service),
    ],
    status: WorkflowRunStatus | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    per_page: Annotated[int, Query(ge=1, le=100)] = 30,
) -> WorkflowRunListResponse:
    """List GitHub Actions workflow runs."""

    try:
        return service.list_workflow_runs(
            owner,
            repo,
            status=status,
            page=page,
            per_page=per_page,
        )
    except GitHubClientError as exc:
        _raise_github_http_error(exc)


@router.get(
    "/api/v1/github/repositories/{owner}/{repo}/workflow-runs/{run_id}/analysis",
    response_model=FailedWorkflowRunAnalysisResponse,
    tags=["github"],
)
def analyze_failed_github_workflow_run(
    owner: Annotated[
        str,
        Path(pattern=_repository_part_pattern),
    ],
    repo: Annotated[
        str,
        Path(pattern=_repository_part_pattern),
    ],
    run_id: Annotated[int, Path(gt=0)],
    service: Annotated[
        GitHubIntegrationService,
        Depends(get_github_service),
    ],
) -> FailedWorkflowRunAnalysisResponse:
    """Analyze a failed GitHub Actions workflow run."""

    try:
        return service.analyze_failed_workflow_run(
            owner,
            repo,
            run_id,
        )
    except GitHubClientError as exc:
        _raise_github_http_error(exc)
