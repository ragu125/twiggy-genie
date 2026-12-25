from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.logging import redact_value
from app.models.audit import SecurityAuditEvent


class AuditRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def record(
        self,
        *,
        source: str,
        event_type: str,
        outcome: str,
        user_id: UUID | None = None,
        resource_type: str | None = None,
        resource_id: str | None = None,
        reason_code: str | None = None,
        ip_address: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> SecurityAuditEvent:
        event = SecurityAuditEvent(
            user_id=user_id,
            source=source,
            event_type=event_type,
            resource_type=resource_type,
            resource_id=resource_id,
            outcome=outcome,
            reason_code=reason_code,
            ip_address=ip_address,
            details=redact_value(details or {}),
        )
        self.db.add(event)
        self.db.flush()
        return event
