"""Tests for the future tool-execution authorization boundary."""

from devtrace.security.tool_policy import ToolOperation, ToolPermissionPolicy


def test_unknown_tool_is_denied_by_default() -> None:
    decision = ToolPermissionPolicy().evaluate("shell_execute", ToolOperation.DESTRUCTIVE)

    assert decision.allowed is False
    assert decision.requires_human_approval is False


def test_read_only_tool_is_allowed() -> None:
    decision = ToolPermissionPolicy().evaluate("read_pipeline_log", ToolOperation.READ)

    assert decision.allowed is True
    assert decision.requires_human_approval is False


def test_write_tool_needs_explicit_human_approval() -> None:
    policy = ToolPermissionPolicy()

    denied = policy.evaluate("rerun_workflow", ToolOperation.WRITE)
    approved = policy.evaluate("rerun_workflow", ToolOperation.WRITE, human_approved=True)

    assert denied.allowed is False
    assert denied.requires_human_approval is True
    assert approved.allowed is True


def test_allowlisted_tool_cannot_be_called_with_another_operation() -> None:
    decision = ToolPermissionPolicy().evaluate("read_pipeline_log", ToolOperation.WRITE, human_approved=True)

    assert decision.allowed is False
