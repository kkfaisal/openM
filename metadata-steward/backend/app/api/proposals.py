"""Review inbox API: proposals from sources, approve / reject / bulk."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import OntologyProposal, OntologySection
from ..services import ontology as onto
from ..services import proposals as svc
from .ontology import actor

router = APIRouter(prefix="/api/proposals", tags=["proposals"])


def _fail(e: onto.OntologyError):
    raise HTTPException(status_code=e.status, detail={"message": str(e), "details": e.details})


@router.get("")
def list_proposals(
    status: str = "PENDING",
    section: str | None = None,
    source: str | None = None,
    kind: str | None = None,
    limit: int = 200,
    db: Session = Depends(get_db),
) -> list[dict]:
    q = db.query(OntologyProposal)
    if status != "ALL":
        q = q.filter(OntologyProposal.status == status)
    if section:
        sec = db.query(OntologySection).filter(OntologySection.key == section).first()
        q = q.filter(OntologyProposal.section_id == (sec.id if sec else "-"))
    if source:
        q = q.filter(OntologyProposal.source_id == source)
    if kind:
        q = q.filter(OntologyProposal.kind == kind)
    order = (
        (OntologyProposal.confidence.desc(), OntologyProposal.created_at)
        if status == "PENDING"
        else (OntologyProposal.decided_at.desc(),)
    )
    return [svc.proposal_out(db, p) for p in q.order_by(*order).limit(limit).all()]


@router.get("/counts")
def counts(db: Session = Depends(get_db)) -> dict:
    by_status = dict(db.query(OntologyProposal.status, func.count()).group_by(OntologyProposal.status).all())
    pending = db.query(OntologyProposal).filter(OntologyProposal.status == "PENDING")
    by_kind = dict(
        pending.with_entities(OntologyProposal.kind, func.count()).group_by(OntologyProposal.kind).all()
    )
    sections = {s.id: s.key for s in db.query(OntologySection).all()}
    by_section: dict[str, int] = {}
    for sid, n in pending.with_entities(OntologyProposal.section_id, func.count()).group_by(OntologyProposal.section_id).all():
        by_section[sections.get(sid, "none")] = n
    return {
        "pending": by_status.get("PENDING", 0),
        "by_status": by_status,
        "by_kind": by_kind,
        "by_section": by_section,
    }


class Decision(BaseModel):
    note: str | None = None
    edits: dict | None = None
    section: str | None = None


def _get(db: Session, pid: str) -> OntologyProposal:
    p = db.get(OntologyProposal, pid)
    if not p:
        raise HTTPException(404, "Proposal not found")
    return p


@router.post("/{pid}/approve")
def approve(pid: str, body: Decision, db: Session = Depends(get_db), who: str = Depends(actor)) -> dict:
    try:
        done = svc.approve(db, _get(db, pid), who, edits=body.edits, section=body.section, note=body.note)
        db.commit()
    except onto.OntologyError as e:
        db.rollback()
        _fail(e)
    return {"decided": [svc.proposal_out(db, p) for p in done]}


@router.post("/{pid}/reject")
def reject(pid: str, body: Decision, db: Session = Depends(get_db), who: str = Depends(actor)) -> dict:
    try:
        done = svc.reject(db, _get(db, pid), who, note=body.note)
        db.commit()
    except onto.OntologyError as e:
        db.rollback()
        _fail(e)
    return {"decided": [svc.proposal_out(db, p) for p in done]}


class Bulk(BaseModel):
    ids: list[str] = Field(default_factory=list)
    min_confidence: float | None = None
    action: str = "approve"  # approve | reject


@router.post("/bulk")
def bulk(body: Bulk, db: Session = Depends(get_db), who: str = Depends(actor)) -> dict:
    q = db.query(OntologyProposal).filter(OntologyProposal.status == "PENDING")
    if body.ids:
        q = q.filter(OntologyProposal.id.in_(body.ids))
    elif body.min_confidence is not None:
        q = q.filter(OntologyProposal.confidence >= body.min_confidence)
    else:
        raise HTTPException(400, "Give proposal ids or a minimum confidence.")
    ok, failed = 0, []
    for p in q.order_by(OntologyProposal.created_at).all():
        db.refresh(p)
        if p.status != "PENDING":
            continue
        try:
            with db.begin_nested():
                done = svc.approve(db, p, who) if body.action == "approve" else svc.reject(db, p, who)
            ok += len(done)
        except onto.OntologyError as e:
            failed.append({"id": p.id, "title": p.title, "error": str(e)})
    db.commit()
    return {"decided": ok, "failed": failed}
