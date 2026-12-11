"""Reconciliation and the proposal lifecycle.

``reconcile`` compares extraction candidates with the ontology (exact name,
synonyms, then semantic similarity over the concept index) and with pending
proposals, and decides for each candidate:

* already known      → attach the quote as evidence on the concept (no review)
* known, new detail  → ADD_SYNONYM / EDIT_DEFINITION / SET_PARENT proposal
* same as a pending proposal → attach evidence to that proposal, raise confidence
* new                → NEW_CONCEPT / NEW_RELATION proposal, listing similar concepts
* previously rejected → skipped

``approve`` applies a proposal (and any proposals it depends on) through the
ontology service, so every rule and the change history apply as for manual edits.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from ..models import (
    OntologyConcept,
    OntologyEvidence,
    OntologyProposal,
    OntologyRelation,
    OntologySection,
    Source,
)
from . import ontology as onto
from .extraction import ConceptCandidate, Extraction, RelationCandidate

log = logging.getLogger(__name__)

SAME_SCORE = 0.93  # embedding similarity treated as "same concept, other name"
SIMILAR_SCORE = 0.72  # shown to reviewers as "similar existing concepts"
KINDS = ("NEW_CONCEPT", "ADD_SYNONYM", "EDIT_DEFINITION", "SET_PARENT", "NEW_RELATION")


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


# --------------------------------------------------------------------------- #
# Lookups
# --------------------------------------------------------------------------- #
class _Index:
    """In-memory view of the ontology + pending proposals for one reconcile run."""

    def __init__(self, db: Session):
        self.db = db
        self.by_name: dict[str, OntologyConcept] = {}
        self.by_synonym: dict[str, OntologyConcept] = {}
        for c in db.query(OntologyConcept).all():
            self.by_name[_norm(c.name)] = c
            for s in c.synonyms or []:
                self.by_synonym.setdefault(_norm(s), c)
        self.pending: dict[str, OntologyProposal] = {}
        self.rejected: set[str] = set()
        for p in db.query(OntologyProposal).filter(OntologyProposal.status.in_(("PENDING", "REJECTED"))):
            if p.status == "PENDING":
                self.pending[p.fingerprint] = p
            else:
                self.rejected.add(p.fingerprint)
        self.sections = {s.key: s for s in db.query(OntologySection).all()}

    def concept(self, name: str) -> OntologyConcept | None:
        n = _norm(name)
        return self.by_name.get(n) or self.by_synonym.get(n)

    def pending_concept(self, name: str) -> OntologyProposal | None:
        return self.pending.get(f"NEW_CONCEPT:{_norm(name)}")


def _section_for(idx: _Index, source: Source | None, hint: str | None) -> OntologySection | None:
    if hint:
        key = hint.strip().lower()
        if key in idx.sections:
            return idx.sections[key]
        for s in idx.sections.values():
            if s.name.lower() == key:
                return s
    if source and source.section_id:
        return idx.db.get(OntologySection, source.section_id)
    return idx.sections.get("core") or next(iter(idx.sections.values()), None)


def _add_evidence(db: Session, target_type: str, target_id: str, source: Source | None, quote: str | None, doc_id: str | None, extractor: str, score: float | None = None) -> None:
    if not quote:
        return
    exists = (
        db.query(OntologyEvidence)
        .filter(
            OntologyEvidence.target_type == target_type,
            OntologyEvidence.target_id == target_id,
            OntologyEvidence.quote == quote[:2000],
        )
        .first()
    )
    if exists:
        return
    db.add(
        OntologyEvidence(
            target_type=target_type,
            target_id=target_id,
            source_kind="source",
            source_ref=source.id if source else None,
            quote=quote[:2000],
            location=doc_id,
            score=score,
            created_by=f"agent:{extractor}",
        )
    )


def _propose(
    idx: _Index,
    *,
    kind: str,
    fingerprint: str,
    title: str,
    payload: dict,
    section: OntologySection | None,
    confidence: float,
    rationale: str,
    source: Source | None,
    extractor: str,
    quote: str | None,
    doc_id: str | None,
    similar: list | None = None,
    depends_on: list[str] | None = None,
    run_id: str | None = None,
    trace_id: str | None = None,
) -> OntologyProposal | None:
    db = idx.db
    if fingerprint in idx.rejected:
        return None
    existing = idx.pending.get(fingerprint)
    if existing:
        # Same suggestion from another passage: corroborate instead of duplicating.
        existing.confidence = round(min(0.99, max(existing.confidence, confidence) + 0.05), 3)
        _add_evidence(db, "proposal", existing.id, source, quote, doc_id, extractor)
        if kind == "NEW_CONCEPT":
            merged = list(dict.fromkeys([*(existing.payload.get("synonyms") or []), *(payload.get("synonyms") or [])]))
            pl = dict(existing.payload)
            pl["synonyms"] = merged
            if not pl.get("definition") and payload.get("definition"):
                # A placeholder (only mentioned before) now has a real description: take its shape too.
                pl["definition"] = payload["definition"]
                pl["kind"] = payload.get("kind") or pl.get("kind")
                if existing.rationale and existing.rationale.startswith("Mentioned in a relationship"):
                    existing.rationale = rationale
            if not pl.get("extends") and payload.get("extends"):
                pl["extends"] = payload["extends"]
            existing.payload = pl
        return None
    p = OntologyProposal(
        kind=kind,
        status="PENDING",
        section_id=section.id if section else None,
        title=title[:500],
        payload=payload,
        fingerprint=fingerprint,
        confidence=round(confidence, 3),
        rationale=rationale,
        similar=similar or [],
        source_id=source.id if source else None,
        extractor=extractor,
        depends_on=depends_on or [],
        agent_run_id=run_id,
        trace_id=trace_id,
    )
    db.add(p)
    db.flush()
    idx.pending[fingerprint] = p
    _add_evidence(db, "proposal", p.id, source, quote, doc_id, extractor)
    return p


# --------------------------------------------------------------------------- #
# Reconcile
# --------------------------------------------------------------------------- #
def _similar(cand: ConceptCandidate) -> list:
    from . import rag

    try:
        return rag.similar_concepts(rag.concept_text(cand.name, cand.definition, cand.synonyms), k=4, min_score=SIMILAR_SCORE)
    except Exception as e:  # noqa: BLE001 — matching is best-effort
        log.warning("Concept similarity lookup failed: %s", e)
        return []


def _reconcile_concept(idx: _Index, cand: ConceptCandidate, ctx: dict) -> str:
    db, source, ex = idx.db, ctx["source"], ctx["extractor"]
    common = {"source": source, "extractor": ex, "quote": cand.quote, "doc_id": cand.doc_id, "run_id": ctx.get("run_id"), "trace_id": ctx.get("trace_id")}
    known = idx.concept(cand.name)
    if known:
        _add_evidence(db, "concept", known.id, source, cand.quote, cand.doc_id, ex)
        made = 0
        if cand.definition and not known.definition:
            made += bool(
                _propose(
                    idx,
                    kind="EDIT_DEFINITION",
                    fingerprint=f"EDIT_DEFINITION:{known.id}:{_norm(cand.definition)[:120]}",
                    title=f"Define {known.name}",
                    payload={"concept": known.name, "definition": cand.definition, "previous": known.definition},
                    section=known.section,
                    confidence=cand.confidence,
                    rationale=f"{known.name} has no definition; the source provides one.",
                    **common,
                )
            )
        have = {_norm(known.name), *(_norm(s) for s in known.synonyms or [])}
        alt = [cand.name] if _norm(cand.name) != _norm(known.name) else []
        for syn in [*alt, *cand.synonyms]:
            if _norm(syn) in have or not syn.strip():
                continue
            have.add(_norm(syn))
            made += bool(
                _propose(
                    idx,
                    kind="ADD_SYNONYM",
                    fingerprint=f"ADD_SYNONYM:{known.id}:{_norm(syn)}",
                    title=f"Add synonym “{syn}” to {known.name}",
                    payload={"concept": known.name, "synonym": syn},
                    section=known.section,
                    confidence=cand.confidence,
                    rationale=f"The source uses “{syn}” for {known.name}.",
                    **common,
                )
            )
        if cand.parent and not onto.parents_of(db, known.id) and not known.builtin_base:
            parent = idx.concept(cand.parent)
            if parent and parent.id != known.id and parent.kind == known.kind:
                made += bool(
                    _propose(
                        idx,
                        kind="SET_PARENT",
                        fingerprint=f"SET_PARENT:{known.id}:{parent.id}",
                        title=f"{known.name} is a kind of {parent.name}",
                        payload={"concept": known.name, "parent": parent.name},
                        section=known.section,
                        confidence=cand.confidence * 0.9,
                        rationale="The source describes it as a kind of another concept.",
                        **common,
                    )
                )
        return "proposed" if made else "evidence"

    similar = _similar(cand)
    top = similar[0] if similar else None
    if top and top.score >= SAME_SCORE and top.kind == cand.kind:
        same = idx.db.get(OntologyConcept, top.concept_id)
        if same:
            p = _propose(
                idx,
                kind="ADD_SYNONYM",
                fingerprint=f"ADD_SYNONYM:{same.id}:{_norm(cand.name)}",
                title=f"Add synonym “{cand.name}” to {same.name}",
                payload={"concept": same.name, "synonym": cand.name},
                section=same.section,
                confidence=cand.confidence * top.score,
                rationale=f"“{cand.name}” looks like the existing concept {same.name} (similarity {top.score:.2f}).",
                similar=[m.as_dict() for m in similar],
                **common,
            )
            return "proposed" if p else "skipped"

    section = _section_for(idx, source, cand.section)
    extends: list[str] = []
    depends: list[str] = []
    note = ""
    if cand.kind == "VALUE":
        extends.append(cand.base or "String")
    if cand.parent and _norm(cand.parent) != _norm(cand.name):
        parent = idx.concept(cand.parent)
        pending_parent = idx.pending_concept(cand.parent)
        if parent and parent.kind == cand.kind:
            extends.append(parent.name)
        elif pending_parent and (pending_parent.payload.get("kind") or "ENTITY") == cand.kind:
            extends.append(pending_parent.payload["name"])
            depends.append(pending_parent.id)
        else:
            note = f" The source calls it a kind of “{cand.parent}”, which isn't in the ontology yet."
    payload = {
        "name": cand.name,
        "kind": cand.kind,
        "definition": cand.definition,
        "synonyms": [s for s in dict.fromkeys(cand.synonyms) if _norm(s) != _norm(cand.name)],
        "extends": extends,
    }
    rationale = "New concept found in the source." + note
    if similar:
        rationale += " Similar existing concepts: " + ", ".join(f"{m.name} ({m.score:.2f})" for m in similar[:3]) + "."
    p = _propose(
        idx,
        kind="NEW_CONCEPT",
        fingerprint=f"NEW_CONCEPT:{_norm(cand.name)}",
        title=f"New {'value type' if cand.kind == 'VALUE' else 'concept'} {cand.name}",
        payload=payload,
        section=section,
        confidence=cand.confidence * (0.85 if similar else 1.0),
        rationale=rationale,
        similar=[m.as_dict() for m in similar],
        depends_on=depends,
        **common,
    )
    return "proposed" if p else "merged"


def _reconcile_relation(idx: _Index, cand: RelationCandidate, ctx: dict) -> str:
    db, source, ex = idx.db, ctx["source"], ctx["extractor"]
    participants = [cand.subject] + ([cand.object] if cand.object else [])
    names: list[str] = []
    depends: list[str] = []
    for n in participants:
        c = idx.concept(n)
        if c:
            names.append(c.name)
            continue
        pp = idx.pending_concept(n) or _propose_mentioned(idx, n, cand, ctx)
        if pp:
            names.append(pp.payload["name"])
            depends.append(pp.id)
            continue
        return "unresolved"
    subject, obj = names[0], (names[1] if len(names) > 1 else None)
    subj_concept = idx.concept(subject)
    if subj_concept and any(r.name == cand.name for r in onto.relations_of(db, subj_concept.id)):
        rel = next(r for r in onto.relations_of(db, subj_concept.id) if r.name == cand.name)
        _add_evidence(db, "relation", rel.id, source, cand.quote, cand.doc_id, ex)
        return "evidence"
    sentence = cand.sentence or ""
    # Normalise placeholders to the resolved names; fall back to a default sentence.
    sentence = re.sub(r"\{([^{}]+)\}", lambda m: "{" + _canon(m.group(1), cand, subject, obj) + "}", sentence)
    placeholders = set(re.findall(r"\{([^{}]+)\}", sentence))
    if subject not in placeholders or (obj and obj not in placeholders) or not placeholders <= {subject, obj}:
        sentence = onto.default_verbalization(subject, cand.name, [obj] if obj else [])
    payload = {
        "subject": subject,
        "name": cand.name,
        "roles": [{"concept": obj}] if obj else [],
        "multiplicity": cand.multiplicity if obj else None,
        "verbalization": sentence,
    }
    subj_section = subj_concept.section if subj_concept else (db.get(OntologySection, idx.pending_concept(subject).section_id) if idx.pending_concept(subject) and idx.pending_concept(subject).section_id else _section_for(idx, source, None))
    p = _propose(
        idx,
        kind="NEW_RELATION",
        fingerprint=f"NEW_RELATION:{_norm(subject)}:{_norm(cand.name)}:{_norm(obj or '')}",
        title=sentence.replace("{", "").replace("}", ""),
        payload=payload,
        section=subj_section,
        confidence=cand.confidence,
        rationale="Relationship stated in the source.",
        source=source,
        extractor=ex,
        quote=cand.quote,
        doc_id=cand.doc_id,
        depends_on=depends,
        run_id=ctx.get("run_id"),
        trace_id=ctx.get("trace_id"),
    )
    return "proposed" if p else "merged"


def _propose_mentioned(idx: _Index, name: str, cand: RelationCandidate, ctx: dict) -> OntologyProposal | None:
    """A relation names a concept nobody has defined yet: suggest it, so the relation isn't lost.

    If a later source defines it (e.g. a glossary), that suggestion merges into this one
    and fills in the definition.
    """
    from .extraction import to_concept_name

    concept_name = to_concept_name(name) or name
    if not concept_name or concept_name in onto.BUILTINS:
        return None
    return _propose(
        idx,
        kind="NEW_CONCEPT",
        fingerprint=f"NEW_CONCEPT:{_norm(concept_name)}",
        title=f"New concept {concept_name}",
        payload={"name": concept_name, "kind": "ENTITY", "definition": None, "synonyms": [], "extends": []},
        section=_section_for(idx, ctx["source"], None),
        confidence=min(0.4, cand.confidence),
        rationale="Mentioned in a relationship but not defined in the source.",
        source=ctx["source"],
        extractor=ctx["extractor"],
        quote=cand.quote,
        doc_id=cand.doc_id,
        run_id=ctx.get("run_id"),
        trace_id=ctx.get("trace_id"),
    ) or idx.pending_concept(concept_name)


def _canon(token: str, cand: RelationCandidate, subject: str, obj: str | None) -> str:
    from .extraction import to_concept_name

    n = _norm(to_concept_name(token) or token)
    if n in (_norm(cand.subject), _norm(subject)):
        return subject
    if obj and n in (_norm(cand.object or ""), _norm(obj)):
        return obj
    return token


def reconcile(
    db: Session,
    extraction: Extraction,
    *,
    source: Source | None,
    run_id: str | None = None,
    trace_id: str | None = None,
) -> dict:
    idx = _Index(db)
    ctx = {"source": source, "extractor": extraction.extractor, "run_id": run_id, "trace_id": trace_id}
    stats = {"proposed": 0, "evidence": 0, "merged": 0, "skipped": 0, "unresolved": 0}
    before = len([p for p in idx.pending.values()])
    # Concepts first (in order of confidence) so relations can resolve to them.
    for cand in sorted(extraction.concepts, key=lambda c: -c.confidence):
        outcome = _reconcile_concept(idx, cand, ctx)
        stats[outcome] = stats.get(outcome, 0) + 1
    for cand in extraction.relations:
        outcome = _reconcile_relation(idx, cand, ctx)
        stats[outcome] = stats.get(outcome, 0) + 1
    db.flush()
    stats["new_proposals"] = len(idx.pending) - before
    return stats


# --------------------------------------------------------------------------- #
# Read model
# --------------------------------------------------------------------------- #
def proposal_out(db: Session, p: OntologyProposal) -> dict:
    section = db.get(OntologySection, p.section_id) if p.section_id else None
    source = db.get(Source, p.source_id) if p.source_id else None
    deps = []
    for did in p.depends_on or []:
        d = db.get(OntologyProposal, did)
        if d:
            deps.append({"id": d.id, "title": d.title, "status": d.status})
    evidence = [
        {
            "id": e.id,
            "quote": e.quote,
            "source_id": e.source_ref,
            "source_name": (db.get(Source, e.source_ref).name if e.source_ref and db.get(Source, e.source_ref) else None),
            "location": e.location,
            "created_by": e.created_by,
        }
        for e in db.query(OntologyEvidence)
        .filter(OntologyEvidence.target_type == "proposal", OntologyEvidence.target_id == p.id)
        .order_by(OntologyEvidence.created_at)
    ]
    target = None
    concept_name = p.payload.get("concept") or (p.payload.get("subject") if p.kind == "NEW_RELATION" else None)
    if concept_name:
        c = onto.find_concept(db, concept_name)
        if c:
            target = onto.concept_brief(c)
    return {
        "id": p.id,
        "kind": p.kind,
        "status": p.status,
        "title": p.title,
        "payload": p.payload,
        "confidence": p.confidence,
        "rationale": p.rationale,
        "similar": p.similar or [],
        "section": section.key if section else None,
        "section_name": section.name if section else None,
        "section_color": section.color if section else None,
        "source_id": p.source_id,
        "source_name": source.name if source else None,
        "extractor": p.extractor,
        "depends_on": deps,
        "evidence": evidence,
        "target": target,
        "trace_id": p.trace_id,
        "decided_by": p.decided_by,
        "decided_at": p.decided_at.isoformat() if p.decided_at else None,
        "decision_note": p.decision_note,
        "applied_ref": p.applied_ref,
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }


# --------------------------------------------------------------------------- #
# Decisions
# --------------------------------------------------------------------------- #
def _copy_evidence(db: Session, p: OntologyProposal, target_type: str, target_id: str) -> None:
    for e in db.query(OntologyEvidence).filter(
        OntologyEvidence.target_type == "proposal", OntologyEvidence.target_id == p.id
    ):
        db.add(
            OntologyEvidence(
                target_type=target_type,
                target_id=target_id,
                source_kind=e.source_kind,
                source_ref=e.source_ref,
                quote=e.quote,
                location=e.location,
                score=e.score,
                created_by=e.created_by,
            )
        )


def _apply(db: Session, p: OntologyProposal, actor: str) -> str | None:
    pl = p.payload
    if p.kind == "NEW_CONCEPT":
        if onto.find_concept(db, pl["name"]):
            return None  # created meanwhile → superseded
        section = db.get(OntologySection, p.section_id) if p.section_id else onto.get_section(db, "core")
        c = onto.create_concept(
            db,
            section=section,
            name=pl["name"],
            kind=pl.get("kind") or "ENTITY",
            definition=pl.get("definition"),
            synonyms=pl.get("synonyms") or [],
            extends=pl.get("extends") or [],
            status="APPROVED",
            actor=actor,
        )
        _copy_evidence(db, p, "concept", c.id)
        return c.id
    if p.kind == "ADD_SYNONYM":
        c = onto.get_concept(db, pl["concept"])
        if pl["synonym"].lower() in {s.lower() for s in c.synonyms or []}:
            return None
        onto.update_concept(db, c, {"synonyms": [*(c.synonyms or []), pl["synonym"]]}, actor)
        _copy_evidence(db, p, "concept", c.id)
        return c.id
    if p.kind == "EDIT_DEFINITION":
        c = onto.get_concept(db, pl["concept"])
        onto.update_concept(db, c, {"definition": pl["definition"]}, actor)
        _copy_evidence(db, p, "concept", c.id)
        return c.id
    if p.kind == "SET_PARENT":
        c = onto.get_concept(db, pl["concept"])
        current = [x.name for x in onto.parents_of(db, c.id)] + ([c.builtin_base] if c.builtin_base else [])
        if pl["parent"] in current:
            return None
        onto.update_concept(db, c, {"extends": [*current, pl["parent"]]}, actor)
        return c.id
    if p.kind == "NEW_RELATION":
        subject = onto.get_concept(db, pl["subject"])
        if any(r.name == pl["name"] for r in onto.relations_of(db, subject.id)):
            return None
        rel = onto.create_relation(
            db,
            subject=subject,
            name=pl["name"],
            roles=pl.get("roles") or [],
            multiplicity=pl.get("multiplicity"),
            verbalizations=[pl["verbalization"]] if pl.get("verbalization") else [],
            status="APPROVED",
            actor=actor,
        )
        _copy_evidence(db, p, "relation", rel.id)
        return rel.id
    raise onto.OntologyError(f"Unknown proposal kind {p.kind}")


_EDITABLE = {
    "NEW_CONCEPT": {"name", "kind", "definition", "synonyms", "extends"},
    "ADD_SYNONYM": {"synonym"},
    "EDIT_DEFINITION": {"definition"},
    "SET_PARENT": {"parent"},
    "NEW_RELATION": {"name", "roles", "multiplicity", "verbalization"},
}


def approve(
    db: Session,
    p: OntologyProposal,
    actor: str,
    *,
    edits: dict | None = None,
    section: str | None = None,
    note: str | None = None,
    _chain: set | None = None,
) -> list[OntologyProposal]:
    """Apply a proposal (dependencies first). Returns every proposal approved."""
    if p.status != "PENDING":
        raise onto.OntologyError(f"This proposal is already {p.status.lower()}.", status=409)
    _chain = _chain or set()
    if p.id in _chain:
        raise onto.OntologyError("Circular proposal dependencies.")
    _chain.add(p.id)
    done: list[OntologyProposal] = []
    for did in p.depends_on or []:
        dep = db.get(OntologyProposal, did)
        if dep and dep.status == "PENDING":
            done += approve(db, dep, actor, note="Approved as a dependency", _chain=_chain)
        elif dep and dep.status == "REJECTED":
            raise onto.OntologyError(f"Depends on a rejected proposal: {dep.title}", status=409)

    original = dict(p.payload)
    if edits:
        allowed = _EDITABLE.get(p.kind, set())
        pl = dict(p.payload)
        pl.update({k: v for k, v in edits.items() if k in allowed})
        p.payload = pl
    if section:
        p.section_id = onto.get_section(db, section).id
    applied = _apply(db, p, actor)
    p.status = "APPROVED" if applied else "SUPERSEDED"
    p.applied_ref = applied
    p.decided_by = actor
    p.decided_at = _now()
    p.decision_note = note
    db.flush()
    _log_decision(p, accepted=True, edited=p.payload != original)
    done.append(p)
    return done


def reject(db: Session, p: OntologyProposal, actor: str, *, note: str | None = None) -> list[OntologyProposal]:
    if p.status != "PENDING":
        raise onto.OntologyError(f"This proposal is already {p.status.lower()}.", status=409)
    p.status = "REJECTED"
    p.decided_by = actor
    p.decided_at = _now()
    p.decision_note = note
    out = [p]
    _log_decision(p, accepted=False, edited=False)
    # Anything that needed this proposal can't be applied any more.
    for other in db.query(OntologyProposal).filter(OntologyProposal.status == "PENDING").all():
        if p.id in (other.depends_on or []):
            out += reject(db, other, actor, note=f"Depends on rejected proposal: {p.title}")
    db.flush()
    return out


def _log_decision(p: OntologyProposal, *, accepted: bool, edited: bool) -> None:
    if not p.trace_id:
        return
    try:
        from . import observability

        observability.log_human_decision(
            trace_id=p.trace_id,
            decision=("MODIFIED" if edited else "APPROVED") if accepted else "REJECTED",
            decided_by=p.decided_by or "reviewer",
            proposed=p.title,
            final=p.title if not edited else f"{p.title} (edited)",
            comment=p.decision_note,
            confidence=p.confidence,
        )
    except Exception as e:  # noqa: BLE001
        log.debug("MLflow feedback skipped: %s", e)
