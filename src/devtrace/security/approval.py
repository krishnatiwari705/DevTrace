
"""PostgreSQL-backed approval requests and audit history."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from devtrace.models.database import (
    ApprovalAuditRecord,
    ApprovalRequestRecord,
    utc_now,
)


@dataclass(frozen=True)
class ApprovalRecord:
    approval_id: str
    tool_name: str
    operation: str
    requested_by: str
    status: str
    created_at: datetime
    decided_by: str | None = None
    decided_at: datetime | None = None


class ApprovalStore:
    """Persist approval requests and audit events using PostgreSQL."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @staticmethod
    def _validate_text(value: str, field: str, maximum: int) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} must be a non-empty string.")

        value = value.strip()

        if len(value) > maximum:
            raise ValueError(f"{field} exceeds the maximum length.")

        return value

    @staticmethod
    def _operation_value(operation: Any) -> str:
        value = getattr(operation, "value", operation)

        if not isinstance(value, str):
            raise ValueError("Invalid operation.")

        if value not in {"read", "write", "destructive"}:
            raise ValueError("Invalid operation.")

        return value

    @staticmethod
    def _to_record(record: ApprovalRequestRecord) -> ApprovalRecord:
        return ApprovalRecord(
            approval_id=record.id,
            tool_name=record.tool_name,
            operation=record.operation,
            requested_by=record.requested_by,
            status=record.status,
            created_at=record.created_at,
            decided_by=record.decided_by,
            decided_at=record.decided_at,
        )

    def request_approval(
        self,
        tool_name: str,
        operation: Any,
        *,
        requested_by: str,
        reason: str = "Approval requested.",
    ) -> ApprovalRecord:
        operation_value = self._operation_value(operation)

        if operation_value == "read":
            raise ValueError("Read operations do not require approval.")

        tool_name = self._validate_text(tool_name, "tool_name", 100)
        requested_by = self._validate_text(requested_by, "requested_by", 150)
        reason = self._validate_text(reason, "reason", 2_000)

        approval_id = str(uuid.uuid4())
        now = utc_now()

        with self._session_factory() as session:
            with session.begin():
                record = ApprovalRequestRecord(
                    id=approval_id,
                    tool_name=tool_name,
                    operation=operation_value,
                    requested_by=requested_by,
                    reason=reason,
                    status="pending",
                    created_at=now,
                )

                session.add(record)
                session.add(
                    ApprovalAuditRecord(
                        approval_id=approval_id,
                        event_type="requested",
                        actor=requested_by,
                        details="Approval request created.",
                        created_at=now,
                    )
                )

                session.flush()
                result = self._to_record(record)

        return result

    def approve(
        self,
        approval_id: str,
        *,
        approved_by: str,
        reason: str | None = None,
    ) -> ApprovalRecord:
        return self._decide(
            approval_id,
            decision="approved",
            actor=approved_by,
            reason=reason,
        )

    def reject(
        self,
        approval_id: str,
        *,
        rejected_by: str,
        reason: str | None = None,
    ) -> ApprovalRecord:
        return self._decide(
            approval_id,
            decision="rejected",
            actor=rejected_by,
            reason=reason,
        )

    def _decide(
        self,
        approval_id: str,
        *,
        decision: str,
        actor: str,
        reason: str | None,
    ) -> ApprovalRecord:
        approval_id = self._validate_text(approval_id, "approval_id", 36)
        actor = self._validate_text(actor, "actor", 150)

        decision_reason = (
            self._validate_text(reason, "reason", 2_000)
            if reason is not None
            else None
        )

        now = utc_now()

        with self._session_factory() as session:
            with session.begin():
                result = session.execute(
                    update(ApprovalRequestRecord)
                    .where(
                        ApprovalRequestRecord.id == approval_id,
                        ApprovalRequestRecord.status == "pending",
                    )
                    .values(
                        status=decision,
                        decided_by=actor,
                        decision_reason=decision_reason,
                        decided_at=now,
                    )
                )

                if result.rowcount != 1:
                    raise ValueError(
                        "Approval request does not exist or was already decided."
                    )

                session.add(
                    ApprovalAuditRecord(
                        approval_id=approval_id,
                        event_type=decision,
                        actor=actor,
                        details=decision_reason or f"Request {decision}.",
                        created_at=now,
                    )
                )

                record = session.get(ApprovalRequestRecord, approval_id)

                if record is None:
                    raise ValueError("Approval request could not be retrieved.")

                session.flush()
                return self._to_record(record)

    def get_request(self, approval_id: str) -> ApprovalRecord | None:
        with self._session_factory() as session:
            record = session.get(ApprovalRequestRecord, approval_id)

            if record is None:
                return None

            return self._to_record(record)

    def is_approved(
        self,
        approval_id: str,
        tool_name: str,
        operation: Any,
    ) -> bool:
        operation_value = self._operation_value(operation)

        with self._session_factory() as session:
            record = session.get(ApprovalRequestRecord, approval_id)

            return bool(
                record is not None
                and record.status == "approved"
                and record.tool_name == tool_name
                and record.operation == operation_value
            )

    def get_audit_events(self, approval_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            statement = (
                select(ApprovalAuditRecord)
                .where(ApprovalAuditRecord.approval_id == approval_id)
                .order_by(
                    ApprovalAuditRecord.created_at,
                    ApprovalAuditRecord.id,
                )
            )

            events = session.scalars(statement).all()

            return [
                {
                    "event": event.event_type,
                    "actor": event.actor,
                    "details": event.details,
                    "timestamp": event.created_at.isoformat(),
                }
                for event in events
            ]
