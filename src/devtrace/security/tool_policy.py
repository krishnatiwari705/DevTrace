"""Default-deny policy for future external tool execution."""

from dataclasses import dataclass
from enum import StrEnum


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
    }

    def evaluate(
        self,
        tool_name: str,
        operation: ToolOperation,
        *,
        human_approved: bool = False,
    ) -> PermissionDecision:
        """Evaluate a requested operation without performing any action."""
        registered_operation = self._allowed_tools.get(tool_name)
        if registered_operation is None:
            return PermissionDecision(False, False, "Unknown tool denied by default.")

        if registered_operation is not operation:
            return PermissionDecision(False, False, "Tool operation does not match its allowlisted policy.")

        if operation is ToolOperation.READ:
            return PermissionDecision(True, False, "Allowlisted read-only tool.")

        if not human_approved:
            return PermissionDecision(
                False,
                True,
                "Explicit human approval is required for write or destructive operations.",
            )

        return PermissionDecision(True, True, "Explicit human approval recorded.")

