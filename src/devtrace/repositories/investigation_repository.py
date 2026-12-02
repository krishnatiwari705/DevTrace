
"""Persistence operations for investigation history."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from devtrace.models.database import InvestigationRecord
from devtrace.models.investigation import AIInvestigationResponse


class InvestigationRepository:
    """Save investigation results without storing submitted raw logs."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def save(
        self,
        result: AIInvestigationResponse,
        *,
        repository: str | None = None,
        workflow_run_id: str | None = None,
    ) -> uuid.UUID:
        """Persist a structured investigation result and return its ID."""

        record = InvestigationRecord(
            repository=repository,
            workflow_run_id=workflow_run_id,
            status=result.ai_status,
            result=result.model_dump(mode="json"),
        )

        with self._session_factory() as session:
            with session.begin():
                session.add(record)
                session.flush()
                record_id = record.id

        return record_id
