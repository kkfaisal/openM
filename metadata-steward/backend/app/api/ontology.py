"""Ontology API: sections, concepts, relations, Ossie export/import/validation."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import OntologyChange, OntologyConcept, OntologyRelation, OntologySection
from ..ossie import adapter
from ..services import ontology as onto

router = APIRouter(prefix="/api/ontology", tags=["ontology"])


def actor(x_metalens_user: str | None = Header(default=None)) -> str:
    return (x_metalens_user or "steward").strip()[:128] or "steward"


def _fail(e: onto.OntologyError):
    raise HTTPException(status_code=e.status, detail={"message": str(e), "details": e.details})


# --------------------------------------------------------------------------- #
# Schemas
# --------------------------------------------------------------------------- #
class SectionIn(BaseModel):
    key: str
    name: str
    description: str | None = None
    prefix: str | None = None
    iri_base: str | None = None
    stewards: list[str] = Field(default_factory=list)
    color: str | None = None


class SectionUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    prefix: str | None = None
    iri_base: str | None = None
    stewards: list[str] | None = None
    color: str | None = None
    visibility: Literal["ORG", "RESTRICTED"] | None = None


class EvidenceIn(BaseModel):
    source_kind: str = "manual"
    source_ref: str | None = None
    quote: str | None = None
    location: str | None = None


class ConceptIn(BaseModel):
    section: str
    name: str
    kind: Literal["ENTITY", "VALUE"] = "ENTITY"
    definition: str | None = None
    synonyms: list[str] = Field(default_factory=list)
    extends: list[str] = Field(default_factory=list)
    iri: str | None = None
    status: Literal["DRAFT", "APPROVED", "DEPRECATED"] = "DRAFT"
    evidence: list[EvidenceIn] = Field(default_factory=list)


class ConceptUpdate(BaseModel):
    section: str | None = None
    name: str | None = None
    kind: Literal["ENTITY", "VALUE"] | None = None
    definition: str | None = None
    synonyms: list[str] | None = None
    extends: list[str] | None = None
    identify_by: list[str] | None = None
    iri: str | None = None
    status: Literal["DRAFT", "APPROVED", "DEPRECATED"] | None = None


class RoleIn(BaseModel):
    concept: str
    name: str | None = None


class RelationIn(BaseModel):
    name: str
    roles: list[RoleIn] = Field(default_factory=list)
    multiplicity: Literal["ManyToOne", "OneToOne"] | None = None
    verbalizations: list[str] = Field(default_factory=list)
    description: str | None = None
    iri: str | None = None
    status: Literal["DRAFT", "APPROVED", "DEPRECATED"] = "DRAFT"
    identifying: bool = False


class RelationUpdate(BaseModel):
    name: str | None = None
    roles: list[RoleIn] | None = None
    multiplicity: Literal["ManyToOne", "OneToOne"] | None = None
    verbalizations: list[str] | None = None
    description: str | None = None
    iri: str | None = None
    status: Literal["DRAFT", "APPROVED", "DEPRECATED"] | None = None
    identifying: bool | None = None


class ImportIn(BaseModel):
    content: str


class EvidenceAdd(EvidenceIn):
    pass


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _section_out(db: Session, s: OntologySection, stats: dict | None = None) -> dict:
    st = (stats or onto.section_stats(db)).get(s.id) or {"entities": 0, "values": 0, "relations": 0, "draft": 0}
    return {
        "id": s.id,
        "key": s.key,
        "name": s.name,
        "description": s.description,
        "prefix": s.prefix,
        "iri_base": s.iri_base,
        "visibility": s.visibility,
        "stewards": list(s.stewards or []),
        "color": s.color,
        "position": s.position,
        "entities": st["entities"],
        "values": st["values"],
        "relation_count": st["relations"],
        "draft": st["draft"],
        "depends_on": [d.key for d in onto.section_dependencies(db, s)],
        "updated_at": s.updated_at.isoformat() if s.updated_at else None,
    }


def _change_out(db: Session, ch: OntologyChange) -> dict:
    return {
        "id": ch.id,
        "target_type": ch.target_type,
        "target_id": ch.target_id,
        "action": ch.action,
        "summary": ch.summary,
        "before": ch.before,
        "after": ch.after,
        "actor": ch.actor,
        "at": ch.at.isoformat() if ch.at else None,
        "section_id": ch.section_id,
    }


# --------------------------------------------------------------------------- #
# Overview
# --------------------------------------------------------------------------- #
@router.get("/summary")
def summary(db: Session = Depends(get_db)) -> dict:
    stats = onto.section_stats(db)
    sections = db.query(OntologySection).order_by(OntologySection.position).all()
    recent = db.query(OntologyChange).order_by(OntologyChange.at.desc()).limit(15).all()
    by_id = {s.id: s for s in sections}
    return {
        "spec_version": adapter.SPEC_VERSION,
        "sections": [_section_out(db, s, stats) for s in sections],
        "totals": {
            "sections": len(sections),
            "entities": sum(v["entities"] for v in stats.values()),
            "values": sum(v["values"] for v in stats.values()),
            "relations": sum(v["relations"] for v in stats.values()),
            "draft": sum(v["draft"] for v in stats.values()),
        },
        "recent_changes": [
            {**_change_out(db, ch), "section": by_id[ch.section_id].key if ch.section_id in by_id else None}
            for ch in recent
        ],
    }


@router.get("/builtins")
def builtins() -> list[str]:
    return onto.BUILTINS


@router.get("/graph")
def graph(
    section: str | None = None,
    concept: str | None = None,
    depth: int = 1,
    values: bool = True,
    deprecated: bool = False,
    limit: int = 400,
    db: Session = Depends(get_db),
) -> dict:
    try:
        return onto.graph(db, section=section, concept=concept, depth=depth, include_values=values, include_deprecated=deprecated, limit=min(limit, 1000))
    except onto.OntologyError as e:
        _fail(e)
        raise


@router.get("/search")
def search(q: str = Query(..., min_length=1), limit: int = 20, db: Session = Depends(get_db)) -> list[dict]:
    return [
        {**onto.concept_brief(h.concept), "matched": h.matched, "score": h.score}
        for h in onto.search_concepts(db, q, limit)
    ]


# --------------------------------------------------------------------------- #
# Sections
# --------------------------------------------------------------------------- #
@router.get("/sections")
def list_sections(db: Session = Depends(get_db)) -> list[dict]:
    stats = onto.section_stats(db)
    return [
        _section_out(db, s, stats)
        for s in db.query(OntologySection).order_by(OntologySection.position).all()
    ]


@router.post("/sections", status_code=201)
def create_section(body: SectionIn, db: Session = Depends(get_db), who: str = Depends(actor)) -> dict:
    try:
        s = onto.create_section(db, **body.model_dump(), actor=who)
        db.commit()
    except onto.OntologyError as e:
        db.rollback()
        _fail(e)
    return _section_out(db, s)


@router.get("/sections/{key}")
def get_section(key: str, db: Session = Depends(get_db)) -> dict:
    try:
        s = onto.get_section(db, key)
    except onto.OntologyError as e:
        _fail(e)
    out = _section_out(db, s)
    concepts = sorted(s.concepts, key=lambda c: c.name)
    out["concepts"] = [
        {
            **onto.concept_brief(c),
            "parents": [p.name for p in onto.parents_of(db, c.id)]
            + ([c.builtin_base] if c.builtin_base else []),
            "relation_count": len(onto.relations_of(db, c.id)),
            "updated_at": c.updated_at.isoformat() if c.updated_at else None,
        }
        for c in concepts
    ]
    out["relations"] = [
        onto.relation_out(db, r)
        for c in concepts
        for r in onto.relations_of(db, c.id)
    ]
    return out


@router.put("/sections/{key}")
def update_section(key: str, body: SectionUpdate, db: Session = Depends(get_db), who: str = Depends(actor)) -> dict:
    try:
        s = onto.get_section(db, key)
        onto.update_section(db, s, body.model_dump(exclude_unset=True), who)
        db.commit()
    except onto.OntologyError as e:
        db.rollback()
        _fail(e)
    return _section_out(db, s)


@router.delete("/sections/{key}", status_code=204)
def delete_section(key: str, db: Session = Depends(get_db), who: str = Depends(actor)) -> Response:
    try:
        onto.delete_section(db, onto.get_section(db, key), who)
        db.commit()
    except onto.OntologyError as e:
        db.rollback()
        _fail(e)
    return Response(status_code=204)


@router.get("/sections/{key}/changes")
def section_changes(key: str, limit: int = 50, db: Session = Depends(get_db)) -> list[dict]:
    try:
        s = onto.get_section(db, key)
    except onto.OntologyError as e:
        _fail(e)
    rows = (
        db.query(OntologyChange)
        .filter(OntologyChange.section_id == s.id)
        .order_by(OntologyChange.at.desc())
        .limit(limit)
        .all()
    )
    return [_change_out(db, ch) for ch in rows]


@router.get("/sections/{key}/validate")
def validate_section(key: str, approved_only: bool = False, db: Session = Depends(get_db)) -> dict:
    try:
        s = onto.get_section(db, key)
    except onto.OntologyError as e:
        _fail(e)
    doc = adapter.export_section(db, s, approved_only=approved_only)
    schema_errors = adapter.validate(doc, "ontology")
    issues = [i.as_dict() for i in onto.lint_section(db, s)]
    return {
        "spec_version": adapter.SPEC_VERSION,
        "valid": not schema_errors and not any(i["level"] == "error" for i in issues),
        "schema_valid": not schema_errors,
        "schema_errors": schema_errors,
        "issues": issues,
    }


@router.get("/sections/{key}/export")
def export_section(
    key: str,
    format: Literal["yaml", "json"] = "yaml",
    approved_only: bool = False,
    download: bool = True,
    db: Session = Depends(get_db),
) -> Response:
    try:
        s = onto.get_section(db, key)
    except onto.OntologyError as e:
        _fail(e)
    doc = adapter.export_section(db, s, approved_only=approved_only)
    body = adapter.dump(doc, format)
    media = "application/json" if format == "json" else "application/yaml"
    headers = {}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{s.key}.ontology.{format}"'
    return Response(content=body, media_type=media, headers=headers)


@router.post("/sections/{key}/import")
def import_section(key: str, body: ImportIn, db: Session = Depends(get_db), who: str = Depends(actor)) -> dict:
    try:
        s = onto.get_section(db, key)
        doc = adapter.parse(body.content)
        result = adapter.import_ontology(db, doc, section=s, actor=who)
        db.commit()
    except onto.OntologyError as e:
        db.rollback()
        _fail(e)
    return result


# --------------------------------------------------------------------------- #
# Concepts
# --------------------------------------------------------------------------- #
@router.get("/concepts")
def list_concepts(
    section: str | None = None,
    kind: Literal["ENTITY", "VALUE"] | None = None,
    status: str | None = None,
    db: Session = Depends(get_db),
) -> list[dict]:
    q = db.query(OntologyConcept)
    if section:
        try:
            q = q.filter(OntologyConcept.section_id == onto.get_section(db, section).id)
        except onto.OntologyError as e:
            _fail(e)
    if kind:
        q = q.filter(OntologyConcept.kind == kind)
    if status:
        q = q.filter(OntologyConcept.status == status)
    return [onto.concept_brief(c) for c in q.order_by(OntologyConcept.name).all()]


@router.post("/concepts", status_code=201)
def create_concept(body: ConceptIn, db: Session = Depends(get_db), who: str = Depends(actor)) -> dict:
    try:
        data = body.model_dump()
        section = onto.get_section(db, data.pop("section"))
        evidence = data.pop("evidence")
        c = onto.create_concept(db, section=section, **data, actor=who, evidence=evidence)
        db.commit()
    except onto.OntologyError as e:
        db.rollback()
        _fail(e)
    return onto.concept_detail(db, c)


@router.get("/concepts/{name}")
def get_concept(name: str, db: Session = Depends(get_db)) -> dict:
    try:
        c = onto.get_concept(db, name)
    except onto.OntologyError as e:
        _fail(e)
    return onto.concept_detail(db, c)


@router.put("/concepts/{name}")
def update_concept(name: str, body: ConceptUpdate, db: Session = Depends(get_db), who: str = Depends(actor)) -> dict:
    try:
        c = onto.get_concept(db, name)
        onto.update_concept(db, c, body.model_dump(exclude_unset=True), who)
        db.commit()
    except onto.OntologyError as e:
        db.rollback()
        _fail(e)
    db.refresh(c)
    return onto.concept_detail(db, c)


@router.delete("/concepts/{name}", status_code=204)
def delete_concept(name: str, force: bool = False, db: Session = Depends(get_db), who: str = Depends(actor)) -> Response:
    try:
        onto.delete_concept(db, onto.get_concept(db, name), who, force=force)
        db.commit()
    except onto.OntologyError as e:
        db.rollback()
        _fail(e)
    return Response(status_code=204)


@router.get("/concepts/{name}/changes")
def concept_changes(name: str, db: Session = Depends(get_db)) -> list[dict]:
    try:
        c = onto.get_concept(db, name)
    except onto.OntologyError as e:
        _fail(e)
    rel_ids = [r.id for r in onto.relations_of(db, c.id)]
    rows = (
        db.query(OntologyChange)
        .filter(OntologyChange.target_id.in_([c.id, *rel_ids]))
        .order_by(OntologyChange.at.desc())
        .limit(100)
        .all()
    )
    return [_change_out(db, ch) for ch in rows]


@router.post("/concepts/{name}/evidence", status_code=201)
def add_concept_evidence(name: str, body: EvidenceAdd, db: Session = Depends(get_db), who: str = Depends(actor)) -> dict:
    try:
        c = onto.get_concept(db, name)
        onto.add_evidence(db, target_type="concept", target_id=c.id, actor=who, **body.model_dump())
        db.commit()
    except onto.OntologyError as e:
        db.rollback()
        _fail(e)
    return onto.concept_detail(db, c)


# --------------------------------------------------------------------------- #
# Relations
# --------------------------------------------------------------------------- #
def _apply_identifying(db: Session, rel: OntologyRelation, identifying: bool | None, who: str) -> None:
    if identifying is None:
        return
    subject = db.get(OntologyConcept, rel.subject_id)
    current = list(subject.identify_by or [])
    if identifying and rel.name not in current:
        onto.update_concept(db, subject, {"identify_by": current + [rel.name]}, who)
    elif not identifying and rel.name in current:
        onto.update_concept(db, subject, {"identify_by": [i for i in current if i != rel.name]}, who)


@router.post("/concepts/{name}/relations", status_code=201)
def create_relation(name: str, body: RelationIn, db: Session = Depends(get_db), who: str = Depends(actor)) -> dict:
    try:
        subject = onto.get_concept(db, name)
        data = body.model_dump()
        identifying = data.pop("identifying")
        data["roles"] = [r for r in data["roles"]]
        rel = onto.create_relation(db, subject=subject, **data, actor=who)
        _apply_identifying(db, rel, identifying, who)
        db.commit()
    except onto.OntologyError as e:
        db.rollback()
        _fail(e)
    return onto.relation_out(db, rel)


@router.put("/relations/{relation_id}")
def update_relation(relation_id: str, body: RelationUpdate, db: Session = Depends(get_db), who: str = Depends(actor)) -> dict:
    try:
        rel = onto.get_relation(db, relation_id)
        data = body.model_dump(exclude_unset=True)
        identifying = data.pop("identifying", None)
        onto.update_relation(db, rel, data, who)
        _apply_identifying(db, rel, identifying, who)
        db.commit()
    except onto.OntologyError as e:
        db.rollback()
        _fail(e)
    return onto.relation_out(db, rel)


@router.delete("/relations/{relation_id}", status_code=204)
def delete_relation(relation_id: str, db: Session = Depends(get_db), who: str = Depends(actor)) -> Response:
    try:
        onto.delete_relation(db, onto.get_relation(db, relation_id), who)
        db.commit()
    except onto.OntologyError as e:
        db.rollback()
        _fail(e)
    return Response(status_code=204)
