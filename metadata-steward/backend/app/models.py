"""SQLAlchemy models.

* Ontology — sections, concepts, relations, evidence, change history and the
  proposals agents make from sources (reviewed by people before they apply).
* Sources — where knowledge comes from (documents, recordings, glossaries,
  chat exports, webhooks) and their raw documents.
* Platform — audit events, agent runs and settings.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def _uuid() -> str:
    return uuid.uuid4().hex


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# --------------------------------------------------------------------------- #
# Platform
# --------------------------------------------------------------------------- #
class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    actor_type: Mapped[str] = mapped_column(String(16), default="system")
    actor: Mapped[str] = mapped_column(String(128), default="steward")
    action: Mapped[str] = mapped_column(String(64))
    entity: Mapped[str | None] = mapped_column(String(256), nullable=True)
    field: Mapped[str | None] = mapped_column(String(64), nullable=True)
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    policy: Mapped[str | None] = mapped_column(String(128), nullable=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)


class AgentRun(Base):
    __tablename__ = "agent_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    agent_name: Mapped[str] = mapped_column(String(64), index=True)
    source_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(16), default="RUNNING")
    started_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    steps: Mapped[list] = mapped_column(JSON, default=list)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)


class SystemSetting(Base):
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)


# --------------------------------------------------------------------------- #
# Sources
# --------------------------------------------------------------------------- #
class Source(Base):
    """A place knowledge comes from: an uploaded document, a recording, a
    glossary spreadsheet, a Slack/Teams channel, or a webhook feed.

    ``section_id`` is the section new concepts from this source are proposed
    into by default (agents may suggest another).
    """

    __tablename__ = "sources"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(256))
    kind: Mapped[str] = mapped_column(String(32))  # document|audio|glossary|csv|excel|slack|teams|webhook|json|text
    connection: Mapped[str] = mapped_column(String(16), default="upload")  # upload|api|webhook|paste
    section_id: Mapped[str | None] = mapped_column(
        ForeignKey("ontology_sections.id", ondelete="SET NULL"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(16), default="PENDING")  # PENDING|INGESTED|PROCESSING|PROCESSED|ERROR
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    document_count: Mapped[int] = mapped_column(Integer, default=0)
    proposal_count: Mapped[int] = mapped_column(Integer, default=0)
    extractor: Mapped[str | None] = mapped_column(String(16), nullable=True)  # llm|heuristic|glossary
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    schedule_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    interval_minutes: Mapped[int] = mapped_column(Integer, default=60)
    cursor: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    next_sync_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_processed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    documents: Mapped[list["SourceDocument"]] = relationship(
        back_populates="source", cascade="all, delete-orphan"
    )


class SourceDocument(Base):
    """One raw ingested item (a message, a spreadsheet row, a page, a transcript part)."""

    __tablename__ = "source_documents"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    source_id: Mapped[str] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"), index=True)
    external_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    kind: Mapped[str] = mapped_column(String(16), default="message")  # message|row|page|transcript|text
    author: Mapped[str | None] = mapped_column(String(128), nullable=True)
    channel: Mapped[str | None] = mapped_column(String(128), nullable=True)
    ts: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    content: Mapped[str] = mapped_column(Text, default="")
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    processed: Mapped[bool] = mapped_column(Boolean, default=False)
    ingested_at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)

    source: Mapped[Source] = relationship(back_populates="documents")


# --------------------------------------------------------------------------- #
# Organisation ontology (Apache Ossie aligned)
#
# The internal model is the source of truth; Ossie YAML/JSON is produced by
# ``app.ossie.adapter``. Concept names are unique across the whole
# organisation (case-insensitive) so cross-section references are unambiguous.
# --------------------------------------------------------------------------- #
class OntologySection(Base):
    __tablename__ = "ontology_sections"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    prefix: Mapped[str | None] = mapped_column(String(32), nullable=True)
    iri_base: Mapped[str | None] = mapped_column(String(512), nullable=True)
    visibility: Mapped[str] = mapped_column(String(16), default="ORG")  # ORG | RESTRICTED
    stewards: Mapped[list] = mapped_column(JSON, default=list)
    color: Mapped[str | None] = mapped_column(String(16), nullable=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    concepts: Mapped[list["OntologyConcept"]] = relationship(
        back_populates="section", cascade="all, delete-orphan"
    )


class OntologyConcept(Base):
    __tablename__ = "ontology_concepts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    section_id: Mapped[str] = mapped_column(
        ForeignKey("ontology_sections.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(128))
    name_key: Mapped[str] = mapped_column(String(128), unique=True, index=True)  # lower(name)
    kind: Mapped[str] = mapped_column(String(16), default="ENTITY")  # ENTITY | VALUE
    definition: Mapped[str | None] = mapped_column(Text, nullable=True)
    synonyms: Mapped[list] = mapped_column(JSON, default=list)
    builtin_base: Mapped[str | None] = mapped_column(String(16), nullable=True)
    identify_by: Mapped[list] = mapped_column(JSON, default=list)  # relation names
    iri: Mapped[str | None] = mapped_column(String(512), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="DRAFT")  # DRAFT|APPROVED|DEPRECATED
    annotations: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(128), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    section: Mapped[OntologySection] = relationship(back_populates="concepts")


class OntologyConceptParent(Base):
    """Ossie ``extends``: concept → parent concept (same or another section)."""

    __tablename__ = "ontology_concept_parents"
    __table_args__ = (UniqueConstraint("concept_id", "parent_id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    concept_id: Mapped[str] = mapped_column(
        ForeignKey("ontology_concepts.id", ondelete="CASCADE"), index=True
    )
    parent_id: Mapped[str] = mapped_column(
        ForeignKey("ontology_concepts.id", ondelete="CASCADE"), index=True
    )


class OntologyRelation(Base):
    """A relationship keyed by its subject concept (Ossie: nested under the concept).

    Roles beyond the subject are stored in ``OntologyRelationRole``; a role
    points either at a concept or at a built-in value type (String, Date, ...).
    """

    __tablename__ = "ontology_relations"
    __table_args__ = (UniqueConstraint("subject_id", "name"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    subject_id: Mapped[str] = mapped_column(
        ForeignKey("ontology_concepts.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    multiplicity: Mapped[str | None] = mapped_column(String(16), nullable=True)
    verbalizations: Mapped[list] = mapped_column(JSON, default=list)
    iri: Mapped[str | None] = mapped_column(String(512), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="DRAFT")
    annotations: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(128), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    roles: Mapped[list["OntologyRelationRole"]] = relationship(
        back_populates="relation",
        cascade="all, delete-orphan",
        order_by="OntologyRelationRole.position",
    )


class OntologyRelationRole(Base):
    __tablename__ = "ontology_relation_roles"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    relation_id: Mapped[str] = mapped_column(
        ForeignKey("ontology_relations.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer, default=0)
    concept_id: Mapped[str | None] = mapped_column(
        ForeignKey("ontology_concepts.id", ondelete="CASCADE"), nullable=True, index=True
    )
    builtin: Mapped[str | None] = mapped_column(String(16), nullable=True)
    role_name: Mapped[str | None] = mapped_column(String(64), nullable=True)

    relation: Mapped[OntologyRelation] = relationship(back_populates="roles")


class OntologyEvidence(Base):
    """Why an ontology element exists: a passage, a table, a meeting, a person."""

    __tablename__ = "ontology_evidence"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    target_type: Mapped[str] = mapped_column(String(16))  # concept | relation | proposal
    target_id: Mapped[str] = mapped_column(String(32), index=True)
    source_kind: Mapped[str] = mapped_column(String(16), default="manual")
    source_ref: Mapped[str | None] = mapped_column(String(512), nullable=True)
    quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    location: Mapped[str | None] = mapped_column(String(256), nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_by: Mapped[str] = mapped_column(String(128), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class OntologyChange(Base):
    """Per-element change history (shown on concept pages)."""

    __tablename__ = "ontology_changes"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    section_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    target_type: Mapped[str] = mapped_column(String(16))  # section | concept | relation
    target_id: Mapped[str] = mapped_column(String(32), index=True)
    action: Mapped[str] = mapped_column(String(32))
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    before: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    actor: Mapped[str] = mapped_column(String(128), default="system")
    at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)


class OntologyProposal(Base):
    """A change an agent suggests from a source, waiting for a person.

    ``payload`` depends on ``kind``:
      NEW_CONCEPT      {name, kind, definition, synonyms, extends}
      ADD_SYNONYM      {concept, synonym}
      EDIT_DEFINITION  {concept, definition, previous}
      SET_PARENT       {concept, parent}
      NEW_RELATION     {subject, name, roles: [{concept}], multiplicity, verbalization}
    ``depends_on`` lists proposal ids that must be applied first (e.g. a
    relation between two concepts that are themselves still proposals).
    """

    __tablename__ = "ontology_proposals"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    kind: Mapped[str] = mapped_column(String(24), index=True)
    status: Mapped[str] = mapped_column(String(16), default="PENDING", index=True)  # PENDING|APPROVED|REJECTED|SUPERSEDED
    section_id: Mapped[str | None] = mapped_column(
        ForeignKey("ontology_sections.id", ondelete="SET NULL"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(512))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    fingerprint: Mapped[str] = mapped_column(String(256), index=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.5)
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    similar: Mapped[list] = mapped_column(JSON, default=list)  # [{name, score, section}]
    source_id: Mapped[str | None] = mapped_column(
        ForeignKey("sources.id", ondelete="SET NULL"), nullable=True, index=True
    )
    extractor: Mapped[str | None] = mapped_column(String(16), nullable=True)
    depends_on: Mapped[list] = mapped_column(JSON, default=list)
    agent_run_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    applied_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)
