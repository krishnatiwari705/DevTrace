
"""Tests for the tool-execution authorization boundary."""

import os

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from devtrace.database import Base
from devtrace.models.database import ApprovalAuditRecord, ApprovalRequestRecord
from devtrace.security.approval import ApprovalStore
from devtrace.security.tool_policy import ToolOperation, ToolPermissionPolicy


@pytest.fixture
def approval_store():
    database_url = os.getenv("DEVTRACE_TEST_DATABASE_URL")

    if not database_url:
        pytest.skip("DEVTRACE_TEST_DATABASE_URL is not configured.")

    if "test" not in database_url.lower():
        pytest.fail(
            "DEVTRACE_TEST_DATABASE_URL must point to a dedicated test database."
        )

    engine = create_engine(database_url, pool_pre_ping=True)

    try:
        Base.metadata.create_all(
            engine,
            tables=[
                ApprovalRequestRecord.__table__,
                ApprovalAuditRecord.__table__,
            ],
        )

        session_factory = sessionmaker(
            bind=engine,
            autoflush=False,
            expire_on_commit=False,
        )

        yield ApprovalStore(session_factory)

    finally:
        Base.metadata.drop_all(
            engine,
            tables=[
                ApprovalAuditRecord.__table__,
                ApprovalRequestRecord.__table__,
            ],
        )
        engine.dispose()


def test_unknown_tool_is_denied_by_default() -> None:
    decision = ToolPermissionPolicy().evaluate(
        "shell_execute",
        ToolOperation.DESTRUCTIVE,
    )

    assert decision.allowed is False
    assert decision.requires_human_approval is False


def test_read_only_tool_is_allowed() -> None:
    decision = ToolPermissionPolicy().evaluate(
        "read_pipeline_log",
        ToolOperation.READ,
    )

    assert decision.allowed is True
    assert decision.requires_human_approval is False


def test_write_tool_requires_approval_record() -> None:
    decision = ToolPermissionPolicy().evaluate(
        "rerun_workflow",
        ToolOperation.WRITE,
    )

    assert decision.allowed is False
    assert decision.requires_human_approval is True


def test_boolean_approval_is_no_longer_supported() -> None:
    with pytest.raises(TypeError):
        ToolPermissionPolicy().evaluate(
            "rerun_workflow",
            ToolOperation.WRITE,
            human_approved=True,  # type: ignore[call-arg]
        )


def test_approved_request_authorizes_matching_tool(approval_store) -> None:
    policy = ToolPermissionPolicy()

    request = approval_store.request_approval(
        "rerun_workflow",
        ToolOperation.WRITE,
        requested_by="developer",
    )

    denied = policy.evaluate(
        "rerun_workflow",
        ToolOperation.WRITE,
        approval_id=request.approval_id,
        approval_store=approval_store,
    )

    approval_store.approve(
        request.approval_id,
        approved_by="reviewer",
    )

    approved = policy.evaluate(
        "rerun_workflow",
        ToolOperation.WRITE,
        approval_id=request.approval_id,
        approval_store=approval_store,
    )

    assert denied.allowed is False
    assert approved.allowed is True
    assert approved.requires_human_approval is True


def test_approval_cannot_authorize_another_tool(approval_store) -> None:
    request = approval_store.request_approval(
        "rerun_workflow",
        ToolOperation.WRITE,
        requested_by="developer",
    )
    approval_store.approve(
        request.approval_id,
        approved_by="reviewer",
    )

    decision = ToolPermissionPolicy().evaluate(
        "create_issue",
        ToolOperation.WRITE,
        approval_id=request.approval_id,
        approval_store=approval_store,
    )

    assert decision.allowed is False


def test_approval_cannot_authorize_another_operation(approval_store) -> None:
    request = approval_store.request_approval(
        "cancel_workflow",
        ToolOperation.DESTRUCTIVE,
        requested_by="developer",
    )
    approval_store.approve(
        request.approval_id,
        approved_by="reviewer",
    )

    decision = ToolPermissionPolicy().evaluate(
        "cancel_workflow",
        ToolOperation.WRITE,
        approval_id=request.approval_id,
        approval_store=approval_store,
    )

    assert decision.allowed is False


def test_rejected_request_does_not_authorize_tool(approval_store) -> None:
    request = approval_store.request_approval(
        "rerun_workflow",
        ToolOperation.WRITE,
        requested_by="developer",
    )
    approval_store.reject(
        request.approval_id,
        rejected_by="reviewer",
    )

    decision = ToolPermissionPolicy().evaluate(
        "rerun_workflow",
        ToolOperation.WRITE,
        approval_id=request.approval_id,
        approval_store=approval_store,
    )

    assert decision.allowed is False


def test_approval_can_only_be_decided_once(approval_store) -> None:
    request = approval_store.request_approval(
        "rerun_workflow",
        ToolOperation.WRITE,
        requested_by="developer",
    )
    approval_store.approve(
        request.approval_id,
        approved_by="reviewer",
    )

    with pytest.raises(ValueError):
        approval_store.reject(
            request.approval_id,
            rejected_by="another-reviewer",
        )


def test_approval_and_audit_survive_store_reinitialization(approval_store) -> None:
    request = approval_store.request_approval(
        "rerun_workflow",
        ToolOperation.WRITE,
        requested_by="developer",
    )
    approval_store.approve(
        request.approval_id,
        approved_by="reviewer",
    )

    reopened_store = ApprovalStore(approval_store._session_factory)

    assert reopened_store.is_approved(
        request.approval_id,
        "rerun_workflow",
        ToolOperation.WRITE,
    )

    events = reopened_store.get_audit_events(request.approval_id)

    assert [event["event"] for event in events] == [
        "requested",
        "approved",
    ]
    assert events[0]["actor"] == "developer"
    assert events[1]["actor"] == "reviewer"


def test_read_operation_cannot_create_approval_request(approval_store) -> None:
    with pytest.raises(ValueError):
        approval_store.request_approval(
            "read_pipeline_log",
            ToolOperation.READ,
            requested_by="developer",
        )
