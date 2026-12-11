"""Sources: ingest knowledge and turn it into ontology proposals.

Pipeline per source (runs in a background worker):

  ingest (parse file / transcribe / pull API) → documents
  → index passages for search & evidence (Qdrant)
  → extract candidates (glossary | LLM | heuristic)
  → reconcile against the ontology → proposals for review

Uploads are stored under ``data/uploads`` so long work (transcription, LLM
extraction) happens off the request.
"""
from __future__ import annotations

import io
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from ..models import AgentRun, OntologyConcept, OntologySection, Source, SourceDocument
from . import connectors, extraction, proposals
from .llm import get_llm

log = logging.getLogger(__name__)

UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", Path(__file__).resolve().parents[2] / "data" / "uploads"))
_SECRET_KEYS = {"token", "api_key", "password"}
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="source-worker")
_inflight: set[str] = set()
_inflight_lock = threading.Lock()
# Reconciliation reads pending proposals and writes new ones; two sources doing it at
# once would miss each other's suggestions, so it runs one at a time.
_reconcile_lock = threading.Lock()
# Tests (and scripts) can run the pipeline inline.
RUN_INLINE = os.getenv("SOURCES_INLINE", "false").lower() in ("1", "true", "yes")

DOCUMENT_EXTS = (".pdf", ".docx", ".txt", ".md", ".markdown", ".text", ".html", ".htm")


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def mask_config(config: dict) -> dict:
    return {k: ("***" if k in _SECRET_KEYS else v) for k, v in (config or {}).items() if k != "rag"}


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #
def _text_docs(text: str, *, kind: str = "page", label: str | None = None, filename: str | None = None, parts: list[str] | None = None) -> list[connectors.DocInput]:
    pieces = parts if parts is not None else [p for p in _split_pages(text)]
    return [
        connectors.DocInput(
            external_id=f"part-{i}",
            kind=kind,
            author=label,
            channel=f"part {i + 1}/{len(pieces)}" if len(pieces) > 1 else None,
            ts=None,
            content=p,
            meta={"filename": filename} if filename else {},
        )
        for i, p in enumerate(pieces)
        if p.strip()
    ]


def _split_pages(text: str, size: int = 4000) -> list[str]:
    text = (text or "").strip()
    if len(text) <= size:
        return [text] if text else []
    out, buf = [], ""
    for para in text.split("\n\n"):
        if buf and len(buf) + len(para) > size:
            out.append(buf)
            buf = ""
        buf += para + "\n\n"
    if buf.strip():
        out.append(buf)
    return out


def _parse_document(filename: str, data: bytes) -> list[connectors.DocInput]:
    name = filename.lower()
    if name.endswith(".pdf"):
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        pages = [(p.extract_text() or "").strip() for p in reader.pages]
        return [
            connectors.DocInput(external_id=f"page-{i + 1}", kind="page", channel=f"page {i + 1}", content=t, meta={"filename": filename, "page": i + 1})
            for i, t in enumerate(pages)
            if t
        ]
    if name.endswith(".docx"):
        import docx

        d = docx.Document(io.BytesIO(data))
        text = "\n\n".join(p.text for p in d.paragraphs if p.text.strip())
        for table in d.tables:
            for row in table.rows:
                text += "\n" + " | ".join(c.text.strip() for c in row.cells)
        return _text_docs(text, filename=filename)
    text = data.decode("utf-8-sig", errors="replace")
    if name.endswith((".html", ".htm")):
        import re

        text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", text, flags=re.S | re.I)
        text = re.sub(r"<[^>]+>", " ", text)
    return _text_docs(text, filename=filename)


def detect_kind(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith(DOCUMENT_EXTS):
        return "document"
    kind = connectors.detect_kind(filename, data)
    if kind in ("csv", "excel"):
        try:
            docs = connectors.parse_upload(filename, data)
            rows = [(d.meta or {}).get("row") or {} for d in docs[:3]]
            if extraction.looks_like_glossary(rows):
                return "glossary"
        except Exception:  # noqa: BLE001
            pass
    return kind


def _parse_upload(source: Source, path: Path) -> list[connectors.DocInput]:
    filename = source.config.get("file_name") or path.name
    data = path.read_bytes()
    if source.kind in ("audio", "video"):
        from . import transcription

        transcript = transcription.transcribe(data, filename)
        return _text_docs(transcript, kind="transcript", label="Recording", filename=filename, parts=_split_pages(transcript, 2500))
    if source.kind == "document":
        return _parse_document(filename, data)
    return connectors.parse_upload(filename, data)


# --------------------------------------------------------------------------- #
# Create
# --------------------------------------------------------------------------- #
def _section_id(db: Session, section: str | None) -> str | None:
    if not section:
        return None
    s = db.query(OntologySection).filter(OntologySection.key == section).first()
    if not s:
        raise ValueError(f"Section '{section}' not found")
    return s.id


def create_from_upload(db: Session, *, name: str | None, filename: str, data: bytes, section: str | None) -> Source:
    kind = detect_kind(filename, data)
    source = Source(
        name=(name or "").strip() or filename,
        kind=kind,
        connection="upload",
        section_id=_section_id(db, section),
        status="PENDING",
        config={"file_name": filename, "size": len(data)},
    )
    db.add(source)
    db.flush()
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    path = UPLOAD_DIR / f"{source.id}{Path(filename).suffix.lower()}"
    path.write_bytes(data)
    source.config = {**source.config, "path": str(path)}
    db.commit()
    schedule(source.id, ingest=True)
    return source


def create_from_text(db: Session, *, name: str, text: str, section: str | None) -> Source:
    source = Source(
        name=name.strip() or "Pasted text",
        kind="text",
        connection="paste",
        section_id=_section_id(db, section),
        status="INGESTED",
        config={},
    )
    db.add(source)
    db.flush()
    _add_documents(db, source, _text_docs(text, kind="text"))
    db.commit()
    schedule(source.id)
    return source


def create_from_api(db: Session, *, name: str, kind: str, config: dict, section: str | None, schedule_enabled: bool = False, interval_minutes: int = 60) -> Source:
    source = Source(
        name=name,
        kind=kind,
        connection="api",
        section_id=_section_id(db, section),
        status="PENDING",
        config=dict(config),
        schedule_enabled=schedule_enabled,
        interval_minutes=max(1, interval_minutes),
    )
    db.add(source)
    db.commit()
    schedule(source.id, ingest=True)
    return source


def ingest_webhook(db: Session, *, section: str | None, name: str, kind: str, text: str, author: str | None = None, channel: str | None = None) -> Source:
    sid = _section_id(db, section)
    source = (
        db.query(Source)
        .filter(Source.connection == "webhook", Source.name == name, Source.kind == kind, Source.section_id == sid)
        .first()
    )
    if source is None:
        source = Source(name=name, kind=kind, connection="webhook", section_id=sid, status="INGESTED", config={"channel": channel or ""})
        db.add(source)
        db.flush()
    _add_documents(db, source, [connectors.DocInput(kind="message", author=author, channel=channel, ts=_now(), content=text)])
    source.last_sync_at = _now()
    db.commit()
    schedule(source.id)
    return source


def _add_documents(db: Session, source: Source, docs: list[connectors.DocInput]) -> int:
    existing = {
        eid
        for (eid,) in db.query(SourceDocument.external_id).filter(
            SourceDocument.source_id == source.id, SourceDocument.external_id.isnot(None)
        )
    }
    added = 0
    for d in docs:
        if d.external_id and d.external_id in existing:
            continue
        db.add(
            SourceDocument(
                source_id=source.id,
                external_id=d.external_id,
                kind=d.kind,
                author=d.author,
                channel=d.channel,
                ts=d.ts,
                content=d.content or "",
                meta=d.meta or {},
            )
        )
        added += 1
    source.document_count = (source.document_count or 0) + added
    db.flush()
    return added


def _pull(source: Source) -> tuple[list[connectors.DocInput], str | None]:
    token = str(source.config.get("token") or "")
    if not token:
        raise RuntimeError("Access token is missing — reconnect this source with a token.")
    if source.kind == "slack":
        channel_id = str(source.config.get("channel_id") or source.config.get("channel") or "")
        if not channel_id:
            raise RuntimeError("Slack channel_id is required.")
        return connectors.pull_slack_messages_incremental(token, channel_id, since=source.cursor)
    if source.kind == "teams":
        team_id = str(source.config.get("team_id") or "")
        channel_id = str(source.config.get("channel_id") or source.config.get("channel") or "")
        if not team_id or not channel_id:
            raise RuntimeError("Teams team_id and channel_id are required.")
        return connectors.pull_teams_messages_incremental(token, team_id, channel_id, since=source.cursor)
    raise RuntimeError(f"Source kind '{source.kind}' can't be pulled.")


# --------------------------------------------------------------------------- #
# Pipeline
# --------------------------------------------------------------------------- #
def schedule(source_id: str, *, ingest: bool = False, reprocess: bool = False) -> None:
    with _inflight_lock:
        if source_id in _inflight:
            return
        _inflight.add(source_id)
    if RUN_INLINE:
        _run(source_id, ingest, reprocess)
    else:
        _executor.submit(_run, source_id, ingest, reprocess)


def is_running(source_id: str) -> bool:
    return source_id in _inflight


def _run(source_id: str, ingest: bool, reprocess: bool) -> None:
    from ..db import SessionLocal

    try:
        with SessionLocal() as db:
            source = db.get(Source, source_id)
            if source is None:
                return
            try:
                process(db, source, ingest=ingest, reprocess=reprocess)
            except Exception as e:  # noqa: BLE001
                log.exception("Processing source %s failed", source_id)
                db.rollback()
                source = db.get(Source, source_id)
                if source is not None:
                    source.status = "ERROR"
                    source.error = str(e)[:2000]
                    db.commit()
    finally:
        with _inflight_lock:
            _inflight.discard(source_id)


def process(db: Session, source: Source, *, ingest: bool = False, reprocess: bool = False) -> dict:
    from . import observability as obs
    from . import rag

    source.status = "PROCESSING"
    source.error = None
    db.commit()

    run = AgentRun(agent_name="ontology_extractor", source_id=source.id, status="RUNNING", steps=[])
    db.add(run)
    db.flush()
    steps: list[dict] = []

    def step(name: str, detail: str) -> None:
        steps.append({"step": name, "detail": detail, "at": _now().isoformat()})

    with obs.span(f"extract:{source.kind}", "AGENT", source_id=source.id, source_kind=source.kind) as span:
        obs.tag_trace(agent="ontology_extractor", source=source.name)
        trace_id = getattr(span, "trace_id", None)

        if ingest:
            if source.connection == "upload":
                docs = _parse_upload(source, Path(source.config["path"]))
                added = _add_documents(db, source, docs)
                step("ingest", f"Read {added} part(s) from {source.config.get('file_name')}")
            elif source.connection == "api":
                docs, newest = _pull(source)
                added = _add_documents(db, source, docs)
                if newest:
                    source.cursor = newest
                source.last_sync_at = _now()
                step("ingest", f"Pulled {added} new message(s)")
            db.commit()

        q = db.query(SourceDocument).filter(SourceDocument.source_id == source.id)
        if not reprocess:
            q = q.filter(SourceDocument.processed.is_(False))
        docs = q.order_by(SourceDocument.ingested_at).all()

        if rag.ENABLED:
            try:
                n = rag.index_source(db, source)
                step("index", f"Indexed {n} passage(s) for search and evidence")
            except Exception as e:  # noqa: BLE001 — search is best-effort
                step("index", f"Search index unavailable: {e}")

        llm = get_llm()
        if source.kind == "glossary":
            result = extraction.extract_glossary(docs)
        elif llm.is_llm:
            existing = [c.name for c in db.query(OntologyConcept.name).order_by(OntologyConcept.name)]
            sections = [s.key for s in db.query(OntologySection).order_by(OntologySection.position)]
            result = extraction.extract_llm(llm, docs, existing=existing, sections=sections)
        else:
            result = extraction.extract_heuristic(docs)
        step(
            "extract",
            f"{result.extractor}: {len(result.concepts)} concept and {len(result.relations)} relation candidate(s)"
            + (f" from {result.windows} text window(s)" if result.windows else ""),
        )
        for note in result.notes[:10]:
            step("note", note)

        with _reconcile_lock:
            stats = proposals.reconcile(db, result, source=source, run_id=run.id, trace_id=trace_id)
            db.commit()
        step(
            "reconcile",
            f"{stats['new_proposals']} new proposal(s); {stats['evidence']} confirmed existing concept(s); "
            f"{stats['merged']} merged into pending proposals"
            + (f"; {stats['unresolved']} relation(s) skipped" if stats["unresolved"] else ""),
        )
        for d in docs:
            d.processed = True
        from ..models import OntologyProposal

        source.proposal_count = db.query(OntologyProposal).filter(OntologyProposal.source_id == source.id).count()
        source.extractor = result.extractor
        source.status = "PROCESSED"
        source.last_processed_at = _now()
        if source.schedule_enabled:
            source.next_sync_at = _now() + timedelta(minutes=max(1, source.interval_minutes))
        span.set_outputs(stats)

    run.status = "SUCCEEDED"
    run.finished_at = _now()
    run.steps = steps
    run.trace_id = trace_id
    run.summary = steps[-1]["detail"] if steps else None
    run.result_json = stats
    db.commit()
    return stats


def sync(db: Session, source: Source) -> None:
    if source.connection != "api":
        raise ValueError("Only connected Slack/Teams sources can be synced.")
    schedule(source.id, ingest=True)


def set_schedule(db: Session, source: Source, *, enabled: bool, interval_minutes: int) -> Source:
    source.schedule_enabled = enabled
    source.interval_minutes = max(1, interval_minutes)
    source.next_sync_at = _now() + timedelta(minutes=source.interval_minutes) if enabled else None
    db.commit()
    return source


def delete(db: Session, source: Source) -> None:
    from ..models import OntologyProposal
    from . import rag

    try:
        rag.delete_source(source.id)
    except Exception as e:  # noqa: BLE001
        log.warning("Could not remove source %s from the search index: %s", source.id, e)
    # Pending suggestions from this source go with it; decided ones stay as history.
    db.query(OntologyProposal).filter(
        OntologyProposal.source_id == source.id, OntologyProposal.status == "PENDING"
    ).delete(synchronize_session=False)
    path = (source.config or {}).get("path")
    if path:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            pass
    db.delete(source)
    db.commit()
