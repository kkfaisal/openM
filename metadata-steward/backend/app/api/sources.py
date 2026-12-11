"""Sources API: upload, paste, connect, webhook; status and documents."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import AgentRun, OntologyProposal, OntologySection, Source, SourceDocument
from ..services import sources as svc
from ..services.llm import llm_status

router = APIRouter(prefix="/api", tags=["sources"])

MAX_UPLOAD = 200 * 1024 * 1024


def _iso(d: datetime | None) -> str | None:
    return d.isoformat() if d else None


def _out(db: Session, s: Source, pending: dict | None = None) -> dict:
    section = db.get(OntologySection, s.section_id) if s.section_id else None
    if pending is None:
        pending = {
            s.id: db.query(OntologyProposal)
            .filter(OntologyProposal.source_id == s.id, OntologyProposal.status == "PENDING")
            .count()
        }
    status = "PROCESSING" if svc.is_running(s.id) and s.status != "ERROR" else s.status
    return {
        "id": s.id,
        "name": s.name,
        "kind": s.kind,
        "connection": s.connection,
        "section": section.key if section else None,
        "section_name": section.name if section else None,
        "status": status,
        "config": svc.mask_config(s.config),
        "chunks": ((s.config or {}).get("rag") or {}).get("chunks"),
        "document_count": s.document_count,
        "proposal_count": s.proposal_count,
        "pending_proposals": pending.get(s.id, 0),
        "extractor": s.extractor,
        "error": s.error,
        "schedule_enabled": s.schedule_enabled,
        "interval_minutes": s.interval_minutes,
        "last_sync_at": _iso(s.last_sync_at),
        "next_sync_at": _iso(s.next_sync_at),
        "last_processed_at": _iso(s.last_processed_at),
        "created_at": _iso(s.created_at),
    }


@router.get("/sources/status")
def pipeline_status() -> dict:
    from ..services import rag

    return {"llm": llm_status(), "search": rag.status()}


@router.get("/sources")
def list_sources(db: Session = Depends(get_db)) -> list[dict]:
    pending = dict(
        db.query(OntologyProposal.source_id, func.count())
        .filter(OntologyProposal.status == "PENDING", OntologyProposal.source_id.isnot(None))
        .group_by(OntologyProposal.source_id)
        .all()
    )
    return [_out(db, s, pending) for s in db.query(Source).order_by(Source.created_at.desc()).all()]


@router.post("/sources/upload", status_code=201)
async def upload(
    file: UploadFile = File(...),
    name: str = Form(""),
    section: str = Form(""),
    db: Session = Depends(get_db),
) -> dict:
    data = await file.read()
    if not data:
        raise HTTPException(400, "The file is empty.")
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "The file is larger than 200 MB.")
    try:
        s = svc.create_from_upload(db, name=name, filename=file.filename or "upload", data=data, section=section or None)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return _out(db, s)


class TextIn(BaseModel):
    name: str = "Pasted text"
    text: str = Field(min_length=1)
    section: str | None = None


@router.post("/sources/text", status_code=201)
def paste(body: TextIn, db: Session = Depends(get_db)) -> dict:
    try:
        s = svc.create_from_text(db, name=body.name, text=body.text, section=body.section)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return _out(db, s)


class ConnectIn(BaseModel):
    name: str
    kind: str  # slack | teams
    config: dict = Field(default_factory=dict)
    section: str | None = None
    schedule_enabled: bool = False
    interval_minutes: int = 60


@router.post("/sources/connect", status_code=201)
def connect(body: ConnectIn, db: Session = Depends(get_db)) -> dict:
    if body.kind not in ("slack", "teams"):
        raise HTTPException(400, "Only Slack and Teams can be connected live.")
    try:
        s = svc.create_from_api(
            db,
            name=body.name,
            kind=body.kind,
            config=body.config,
            section=body.section,
            schedule_enabled=body.schedule_enabled,
            interval_minutes=body.interval_minutes,
        )
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return _out(db, s)


@router.post("/webhooks/{section}", status_code=201)
async def webhook(section: str, payload: dict, db: Session = Depends(get_db)) -> dict:
    """Push text into the ontology pipeline (Slack Events, Teams, or {"text": ...})."""
    text = str(payload.get("text") or (payload.get("event") or {}).get("text") or "").strip()
    if not text:
        raise HTTPException(400, "No text in the payload.")
    sec = None if section in ("-", "none") else section
    try:
        s = svc.ingest_webhook(
            db,
            section=sec,
            name=str(payload.get("name") or "Webhook"),
            kind=str(payload.get("kind") or "webhook"),
            text=text,
            author=payload.get("author") or (payload.get("event") or {}).get("user"),
            channel=payload.get("channel") or (payload.get("event") or {}).get("channel"),
        )
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    return _out(db, s)


def _get(db: Session, sid: str) -> Source:
    s = db.get(Source, sid)
    if not s:
        raise HTTPException(404, "Source not found")
    return s


@router.get("/sources/{sid}")
def get_source(sid: str, db: Session = Depends(get_db)) -> dict:
    s = _get(db, sid)
    out = _out(db, s)
    runs = (
        db.query(AgentRun)
        .filter(AgentRun.source_id == s.id)
        .order_by(AgentRun.started_at.desc())
        .limit(5)
        .all()
    )
    out["runs"] = [
        {
            "id": r.id,
            "status": r.status,
            "started_at": _iso(r.started_at),
            "finished_at": _iso(r.finished_at),
            "steps": r.steps or [],
            "result": r.result_json or {},
            "trace_id": r.trace_id,
        }
        for r in runs
    ]
    counts = dict(
        db.query(OntologyProposal.status, func.count())
        .filter(OntologyProposal.source_id == s.id)
        .group_by(OntologyProposal.status)
        .all()
    )
    out["proposals_by_status"] = counts
    return out


@router.get("/sources/{sid}/documents")
def documents(sid: str, limit: int = 200, db: Session = Depends(get_db)) -> list[dict]:
    _get(db, sid)
    docs = (
        db.query(SourceDocument)
        .filter(SourceDocument.source_id == sid)
        .order_by(SourceDocument.ingested_at, SourceDocument.external_id)
        .limit(limit)
        .all()
    )
    return [
        {
            "id": d.id,
            "kind": d.kind,
            "author": d.author,
            "channel": d.channel,
            "ts": _iso(d.ts),
            "content": d.content,
            "processed": d.processed,
        }
        for d in docs
    ]


@router.post("/sources/{sid}/process")
def reprocess(sid: str, db: Session = Depends(get_db)) -> dict:
    s = _get(db, sid)
    if s.connection == "upload" and s.document_count == 0:
        svc.schedule(s.id, ingest=True)
    else:
        svc.schedule(s.id, reprocess=True)
    return _out(db, s)


@router.post("/sources/{sid}/sync")
def sync(sid: str, db: Session = Depends(get_db)) -> dict:
    s = _get(db, sid)
    try:
        svc.sync(db, s)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return _out(db, s)


class SourceUpdate(BaseModel):
    name: str | None = None
    section: str | None = None
    schedule_enabled: bool | None = None
    interval_minutes: int | None = None


@router.put("/sources/{sid}")
def update(sid: str, body: SourceUpdate, db: Session = Depends(get_db)) -> dict:
    s = _get(db, sid)
    if body.name is not None and body.name.strip():
        s.name = body.name.strip()
    if body.section is not None:
        try:
            s.section_id = svc._section_id(db, body.section or None)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
    if body.schedule_enabled is not None:
        svc.set_schedule(db, s, enabled=body.schedule_enabled, interval_minutes=body.interval_minutes or s.interval_minutes)
    db.commit()
    return _out(db, s)


@router.delete("/sources/{sid}", status_code=204)
def delete(sid: str, db: Session = Depends(get_db)) -> Response:
    svc.delete(db, _get(db, sid))
    return Response(status_code=204)
