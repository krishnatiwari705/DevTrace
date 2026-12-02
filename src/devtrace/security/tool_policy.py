"""Default-deny policy for external tool execution."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from devtrace.security.approval import ApprovalStore


class ToolOperation(StrEnum):
    """Impact level declared by a tool invocation."""

    READ = "read"
    WRITE = "write"
    DESTRUCTIVE = "destructive"


@dataclass(frozen=True)
class PermissionDecision:
    """Authorization outcome with a reason fit for an audit trail."""

    allowed: bool
    requires_human_approval: bool
    reason: str


class ToolPermissionPolicy:
    """Allowlisted tool policy; unknown tools are always denied."""

    _allowed_tools: dict[str, ToolOperation] = {
        "read_pipeline_log": ToolOperation.READ,
        "fetch_workflow_metadata": ToolOperation.READ,
        "create_issue": ToolOperation.WRITE,
        "rerun_workflow": ToolOperation.WRITE,
        "cancel_workflow": ToolOperation.DESTRUCTIVE,
        "list_repositories": ToolOperation.READ,
        "list_workflow_runs": ToolOperation.READ,
        "fetch_failed_workflow_logs": ToolOperation.READ,
        "analyze_ci_logs": ToolOperation.READ,
        "investigate_failed_workflow": ToolOperation.READ,
    }

    def evaluate(
        self,
        tool_name: str,
        operation: ToolOperation,
        *,
        approval_id: str | None = None,
        approval_store: ApprovalStore | None = None,
    ) -> PermissionDecision:
        """Evaluate an operation without performing the requested action."""
        registered_operation = self._allowed_tools.get(tool_name)

        if registered_operation is None:
            return PermissionDecision(
                False,
                False,
                "Unknown tool denied by default.",
            )

        if registered_operation is not operation:
            return PermissionDecision(
                False,
                False,
                "Tool operation does not match its allowlisted policy.",
            )

        if operation is ToolOperation.READ:
            return PermissionDecision(
                True,
                False,
                "Allowlisted read-only tool.",
            )

        if approval_id is None or approval_store is None:
            return PermissionDecision(
                False,
                True,
                "A verified human approval record is required.",
            )

        try:
            approved = approval_store.is_approved(
                approval_id,
                tool_name,
                operation,
            )
        except Exception:
            # Authorization must fail closed if the approval store is unavailable.
            approved = False

        if not approved:
            return PermissionDecision(
                False,
                True,
                "No matching approved request was found.",
            )

        return PermissionDecision(
            True,
            True,
            "Verified approval record found for this tool and operation.",
        )