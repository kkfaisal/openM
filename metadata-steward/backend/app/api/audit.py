"""Audit trail endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import desc
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import AuditEvent

router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("")
def list_audit(limit: int = 300, db: Session = Depends(get_db)) -> list[dict]:
    events = (
        db.query(AuditEvent).order_by(desc(AuditEvent.timestamp)).limit(limit).all()
    )
    return [
        {
            "id": e.id,
            "actor_type": e.actor_type,
            "actor": e.actor,
            "action": e.action,
            "entity": e.entity,
            "detail": e.detail,
            "timestamp": e.timestamp.isoformat() if e.timestamp else None,
        }
        for e in events
    ]
