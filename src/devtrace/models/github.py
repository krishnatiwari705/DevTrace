"""Structured API contracts for read-only GitHub Actions integration."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from devtrace.models.analysis import AnalyzeLogsResponse


class GitHubRepository(BaseModel):
    """Repository metadata returned from GitHub without exposing permissions."""

    id: int = Field(gt=0)
    owner: str
    name: str
    full_name: str
    private: bool
    html_url: str


class GitHubRepositoryListResponse(BaseModel):
    """A bounded page of repositories available to the configured token."""

    repositories: list[GitHubRepository]
    page: int = Field(ge=1)
    per_page: int = Field(ge=1, le=100)


class WorkflowRun(BaseModel):
    """The read-only workflow-run fields required for investigation selection."""

    id: int = Field(gt=0)
    name: str
    display_title: str | None = None
    status: str
    conclusion: str | None = None
    html_url: str
    created_at: datetime | None = None
    updated_at: datetime | None = None
    head_branch: str | None = None
    head_sha: str | None = None


class WorkflowRunListResponse(BaseModel):
    """A page of GitHub Actions runs, optionally filtered by conclusion/status."""

    workflow_runs: list[WorkflowRun]
    total_count: int = Field(ge=0)
    page: int = Field(ge=1)
    per_page: int = Field(ge=1, le=100)


class FailedWorkflowRunAnalysisResponse(BaseModel):
    """Deterministic DevTrace analysis of a downloaded failed workflow run."""

    repository: str
    workflow_run: WorkflowRun
    log_files_processed: list[str]
    analysis: AnalyzeLogsResponse


class FailedWorkflowLogsResponse(BaseModel):
    """Bounded, redacted log material from a GitHub Actions failed run."""

    repository: str
    workflow_run: WorkflowRun
    log_files_processed: list[str]
    line_count: int = Field(ge=1)
    log_excerpt: str = Field(min_length=1)
    truncated: bool
