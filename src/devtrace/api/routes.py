"""HTTP routes for the DevTrace service."""

from fastapi import APIRouter

from devtrace.models.analysis import AnalyzeLogsRequest, AnalyzeLogsResponse
from devtrace.services.log_analysis import LogAnalyzer

router = APIRouter()
_analyzer = LogAnalyzer()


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

