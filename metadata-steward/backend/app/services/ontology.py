"""Organisation ontology: sections, concepts and relations.

This module owns the rules that keep the ontology well-formed (they mirror the
Apache Ossie ontology spec) and records a change history for every edit. API
handlers stay thin and call into here; the Ossie adapter reads from here.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import event, func, or_
from sqlalchemy.orm import Session

from ..models import (
    AuditEvent,
    OntologyChange,
    OntologyConcept,
    OntologyConceptParent,
    OntologyEvidence,
    OntologyRelation,
    OntologyRelationRole,
    OntologySection,
)

# Ossie built-in concepts. Value types must trace back to one of these.
BUILTINS = ["Any", "Boolean", "Date", "DateTime", "Decimal", "Float", "Integer", "String"]
_BUILTIN_KEYS = {b.lower(): b for b in BUILTINS}

KINDS = ("ENTITY", "VALUE")
STATUSES = ("DRAFT", "APPROVED", "DEPRECATED")
MULTIPLICITIES = ("ManyToOne", "OneToOne")

_CONCEPT_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,127}$")
_REL_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
_SECTION_KEY = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_PLACEHOLDER = re.compile(r"\{([^{}]+)\}")


class OntologyError(ValueError):
    """A user-facing rule violation (mapped to HTTP 400/409 by the API)."""

    def __init__(self, message: str, *, status: int = 400, details: list | None = None):
        super().__init__(message)
        self.status = status
        self.details = details or []


# --------------------------------------------------------------------------- #
# Concept index sync (semantic matching for reconciliation)
# --------------------------------------------------------------------------- #
def _touch(db: Session, concept_id: str) -> None:
    db.info.setdefault("touched_concepts", set()).add(concept_id)


@event.listens_for(Session, "after_commit")
def _sync_touched(session: Session) -> None:
    ids = session.info.pop("touched_concepts", None)
    if not ids:
        return
    from ..db import SessionLocal
    from . import rag

    with SessionLocal() as fresh:
        for cid in ids:
            rag.sync_concept(fresh, cid)


@event.listens_for(Session, "after_rollback")
def _forget_touched(session: Session) -> None:
    session.info.pop("touched_concepts", None)


# --------------------------------------------------------------------------- #
# History
# --------------------------------------------------------------------------- #
def _record(
    db: Session,
    *,
    target_type: str,
    target_id: str,
    action: str,
    summary: str,
    actor: str,
    section_id: str | None,
    before: dict | None = None,
    after: dict | None = None,
) -> None:
    db.add(
        OntologyChange(
            section_id=section_id,
            target_type=target_type,
            target_id=target_id,
            action=action,
            summary=summary,
            before=before,
            after=after,
            actor=actor,
        )
    )
    db.add(
        AuditEvent(
            actor_type="human" if actor not in ("system", "seed") else "system",
            actor=actor,
            action=f"ontology.{target_type}.{action}",
            entity=summary[:256],
            detail=summary,
        )
    )


# --------------------------------------------------------------------------- #
# Lookups
# --------------------------------------------------------------------------- #
def get_section(db: Session, key_or_id: str) -> OntologySection:
    s = (
        db.query(OntologySection)
        .filter(or_(OntologySection.key == key_or_id, OntologySection.id == key_or_id))
        .first()
    )
    if not s:
        raise OntologyError(f"Section '{key_or_id}' not found", status=404)
    return s


def find_concept(db: Session, name_or_id: str) -> OntologyConcept | None:
    return (
        db.query(OntologyConcept)
        .filter(
            or_(
                OntologyConcept.id == name_or_id,
                OntologyConcept.name_key == name_or_id.strip().lower(),
            )
        )
        .first()
    )


def get_concept(db: Session, name_or_id: str) -> OntologyConcept:
    c = find_concept(db, name_or_id)
    if not c:
        raise OntologyError(f"Concept '{name_or_id}' not found", status=404)
    return c


def get_relation(db: Session, relation_id: str) -> OntologyRelation:
    r = db.get(OntologyRelation, relation_id)
    if not r:
        raise OntologyError(f"Relation '{relation_id}' not found", status=404)
    return r


def parents_of(db: Session, concept_id: str) -> list[OntologyConcept]:
    return (
        db.query(OntologyConcept)
        .join(OntologyConceptParent, OntologyConceptParent.parent_id == OntologyConcept.id)
        .filter(OntologyConceptParent.concept_id == concept_id)
        .order_by(OntologyConcept.name)
        .all()
    )


def children_of(db: Session, concept_id: str) -> list[OntologyConcept]:
    return (
        db.query(OntologyConcept)
        .join(OntologyConceptParent, OntologyConceptParent.concept_id == OntologyConcept.id)
        .filter(OntologyConceptParent.parent_id == concept_id)
        .order_by(OntologyConcept.name)
        .all()
    )


def relations_of(db: Session, concept_id: str) -> list[OntologyRelation]:
    return (
        db.query(OntologyRelation)
        .filter(OntologyRelation.subject_id == concept_id)
        .order_by(OntologyRelation.name)
        .all()
    )


def incoming_relations(db: Session, concept_id: str) -> list[OntologyRelation]:
    return (
        db.query(OntologyRelation)
        .join(OntologyRelationRole, OntologyRelationRole.relation_id == OntologyRelation.id)
        .filter(OntologyRelationRole.concept_id == concept_id)
        .filter(OntologyRelation.subject_id != concept_id)
        .distinct()
        .order_by(OntologyRelation.name)
        .all()
    )


# --------------------------------------------------------------------------- #
# Validation helpers
# --------------------------------------------------------------------------- #
def _clean_list(values: list[str] | None) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for v in values or []:
        v = (v or "").strip()
        if v and v.lower() not in seen:
            seen.add(v.lower())
            out.append(v)
    return out


def _check_concept_name(db: Session, name: str, *, exclude_id: str | None = None) -> str:
    name = (name or "").strip()
    if not _CONCEPT_NAME.match(name):
        raise OntologyError(
            "Concept names must start with a letter and contain only letters, digits "
            "and underscores (e.g. Customer, SalesOrder, EmailAddress)."
        )
    if name.lower() in _BUILTIN_KEYS:
        raise OntologyError(f"'{name}' is a built-in Ossie type and can't be redefined.")
    clash = db.query(OntologyConcept).filter(OntologyConcept.name_key == name.lower())
    if exclude_id:
        clash = clash.filter(OntologyConcept.id != exclude_id)
    existing = clash.first()
    if existing:
        raise OntologyError(
            f"A concept named '{existing.name}' already exists in section "
            f"'{existing.section.name}'. Concept names are unique across the organisation.",
            status=409,
        )
    return name


def _ancestors(db: Session, concept_id: str) -> set[str]:
    seen: set[str] = set()
    stack = [concept_id]
    while stack:
        cur = stack.pop()
        for (pid,) in db.query(OntologyConceptParent.parent_id).filter(
            OntologyConceptParent.concept_id == cur
        ):
            if pid not in seen:
                seen.add(pid)
                stack.append(pid)
    return seen


def value_root(db: Session, concept: OntologyConcept, _seen: set | None = None) -> str | None:
    """The built-in a value type ultimately extends, or None if it doesn't trace to one."""
    if concept.builtin_base:
        return concept.builtin_base
    _seen = _seen or set()
    _seen.add(concept.id)
    for p in parents_of(db, concept.id):
        if p.id not in _seen and p.kind == "VALUE":
            root = value_root(db, p, _seen)
            if root:
                return root
    return None


def _resolve_parents(
    db: Session, kind: str, parent_names: list[str], *, self_id: str | None
) -> tuple[list[OntologyConcept], str | None]:
    """Split ``extends`` names into concept parents and an optional built-in base."""
    parents: list[OntologyConcept] = []
    builtin: str | None = None
    for raw in _clean_list(parent_names):
        if raw.lower() in _BUILTIN_KEYS:
            if kind != "VALUE":
                raise OntologyError(
                    f"Only value types can extend the built-in '{_BUILTIN_KEYS[raw.lower()]}'."
                )
            if builtin:
                raise OntologyError("A value type can extend at most one built-in type.")
            builtin = _BUILTIN_KEYS[raw.lower()]
            continue
        parent = find_concept(db, raw)
        if not parent:
            raise OntologyError(f"Parent concept '{raw}' doesn't exist.")
        if self_id and parent.id == self_id:
            raise OntologyError("A concept can't extend itself.")
        if parent.kind != kind:
            raise OntologyError(
                f"'{parent.name}' is {'a value type' if parent.kind == 'VALUE' else 'an entity type'}; "
                f"{'value' if kind == 'VALUE' else 'entity'} types can only extend "
                f"{'value' if kind == 'VALUE' else 'entity'} types."
            )
        if self_id and self_id in _ancestors(db, parent.id) | {parent.id}:
            raise OntologyError(f"Extending '{parent.name}' would create a cycle.")
        parents.append(parent)
    return parents, builtin


def _set_parents(db: Session, concept: OntologyConcept, parents: list[OntologyConcept]) -> None:
    db.query(OntologyConceptParent).filter(
        OntologyConceptParent.concept_id == concept.id
    ).delete(synchronize_session=False)
    for p in parents:
        db.add(OntologyConceptParent(concept_id=concept.id, parent_id=p.id))


def concept_snapshot(db: Session, c: OntologyConcept) -> dict:
    return {
        "name": c.name,
        "section": c.section.key if c.section else None,
        "kind": c.kind,
        "definition": c.definition,
        "synonyms": list(c.synonyms or []),
        "extends": [p.name for p in parents_of(db, c.id)]
        + ([c.builtin_base] if c.builtin_base else []),
        "identify_by": list(c.identify_by or []),
        "iri": c.iri,
        "status": c.status,
    }


def relation_snapshot(r: OntologyRelation) -> dict:
    return {
        "name": r.name,
        "roles": [_role_label(role) for role in r.roles],
        "multiplicity": r.multiplicity,
        "verbalizations": list(r.verbalizations or []),
        "description": r.description,
        "status": r.status,
    }


def _role_label(role: OntologyRelationRole) -> dict:
    return {
        "concept": role.builtin
        or (role_concept.name if (role_concept := _role_concept(role)) else None),
        "name": role.role_name,
    }


def _role_concept(role: OntologyRelationRole) -> OntologyConcept | None:
    if not role.concept_id:
        return None
    from sqlalchemy.orm import object_session

    s = object_session(role)
    return s.get(OntologyConcept, role.concept_id) if s else None


# --------------------------------------------------------------------------- #
# Sections
# --------------------------------------------------------------------------- #
def create_section(
    db: Session,
    *,
    key: str,
    name: str,
    description: str | None = None,
    prefix: str | None = None,
    iri_base: str | None = None,
    stewards: list[str] | None = None,
    color: str | None = None,
    actor: str = "system",
) -> OntologySection:
    key = (key or "").strip().lower()
    if not _SECTION_KEY.match(key):
        raise OntologyError(
            "Section keys must be lowercase, start with a letter, and use only "
            "letters, digits, '-' or '_' (e.g. sales, finance, hr)."
        )
    if db.query(OntologySection).filter(OntologySection.key == key).first():
        raise OntologyError(f"Section '{key}' already exists.", status=409)
    if not (name or "").strip():
        raise OntologyError("Section name is required.")
    pos = (db.query(func.max(OntologySection.position)).scalar() or 0) + 1
    s = OntologySection(
        key=key,
        name=name.strip(),
        description=(description or "").strip() or None,
        prefix=(prefix or "").strip() or None,
        iri_base=(iri_base or "").strip() or None,
        stewards=_clean_list(stewards),
        color=color,
        position=pos,
    )
    db.add(s)
    db.flush()
    _record(
        db,
        target_type="section",
        target_id=s.id,
        action="create",
        summary=f"Created section {s.name}",
        actor=actor,
        section_id=s.id,
    )
    return s


def update_section(db: Session, section: OntologySection, data: dict, actor: str) -> OntologySection:
    before = section_snapshot(section)
    for f in ("name", "description", "prefix", "iri_base", "color", "visibility"):
        if f in data and data[f] is not None:
            val = data[f].strip() if isinstance(data[f], str) else data[f]
            if f == "name" and not val:
                raise OntologyError("Section name is required.")
            if f == "visibility" and val not in ("ORG", "RESTRICTED"):
                raise OntologyError("Visibility must be ORG or RESTRICTED.")
            setattr(section, f, val or None if f != "name" else val)
    if data.get("stewards") is not None:
        section.stewards = _clean_list(data["stewards"])
    db.flush()
    _record(
        db,
        target_type="section",
        target_id=section.id,
        action="update",
        summary=f"Updated section {section.name}",
        actor=actor,
        section_id=section.id,
        before=before,
        after=section_snapshot(section),
    )
    return section


def section_snapshot(s: OntologySection) -> dict:
    return {
        "key": s.key,
        "name": s.name,
        "description": s.description,
        "prefix": s.prefix,
        "iri_base": s.iri_base,
        "visibility": s.visibility,
        "stewards": list(s.stewards or []),
    }


def delete_section(db: Session, section: OntologySection, actor: str) -> None:
    concepts = list(section.concepts)
    ids = {c.id for c in concepts}
    # References from other sections would be left dangling: refuse with detail.
    external = []
    for c in concepts:
        for ch in children_of(db, c.id):
            if ch.id not in ids:
                external.append(f"{ch.name} extends {c.name}")
        for r in incoming_relations(db, c.id):
            if r.subject_id not in ids:
                external.append(f"{_concept_name(db, r.subject_id)}.{r.name} uses {c.name}")
    if external:
        raise OntologyError(
            f"Other sections depend on concepts in '{section.name}'. Remove or move those first.",
            status=409,
            details=external[:20],
        )
    name = section.name
    sid = section.id
    db.delete(section)
    db.flush()
    _record(
        db,
        target_type="section",
        target_id=sid,
        action="delete",
        summary=f"Deleted section {name} ({len(concepts)} concepts)",
        actor=actor,
        section_id=None,
    )


def _concept_name(db: Session, cid: str) -> str:
    c = db.get(OntologyConcept, cid)
    return c.name if c else "?"


def section_dependencies(db: Session, section: OntologySection) -> list[OntologySection]:
    """Sections whose concepts this section's concepts extend or relate to."""
    ids = [c.id for c in section.concepts]
    if not ids:
        return []
    referenced: set[str] = set()
    for (pid,) in (
        db.query(OntologyConceptParent.parent_id)
        .filter(OntologyConceptParent.concept_id.in_(ids))
    ):
        referenced.add(pid)
    for (cid,) in (
        db.query(OntologyRelationRole.concept_id)
        .join(OntologyRelation, OntologyRelation.id == OntologyRelationRole.relation_id)
        .filter(OntologyRelation.subject_id.in_(ids))
        .filter(OntologyRelationRole.concept_id.isnot(None))
    ):
        referenced.add(cid)
    referenced -= set(ids)
    if not referenced:
        return []
    sec_ids = {
        sid
        for (sid,) in db.query(OntologyConcept.section_id).filter(
            OntologyConcept.id.in_(referenced)
        )
    }
    return (
        db.query(OntologySection)
        .filter(OntologySection.id.in_(sec_ids))
        .order_by(OntologySection.position)
        .all()
    )


# --------------------------------------------------------------------------- #
# Concepts
# --------------------------------------------------------------------------- #
def create_concept(
    db: Session,
    *,
    section: OntologySection,
    name: str,
    kind: str = "ENTITY",
    definition: str | None = None,
    synonyms: list[str] | None = None,
    extends: list[str] | None = None,
    iri: str | None = None,
    status: str = "DRAFT",
    annotations: dict | None = None,
    actor: str = "system",
    evidence: list[dict] | None = None,
) -> OntologyConcept:
    kind = (kind or "ENTITY").upper()
    if kind not in KINDS:
        raise OntologyError("Kind must be ENTITY or VALUE.")
    if status not in STATUSES:
        raise OntologyError(f"Status must be one of {', '.join(STATUSES)}.")
    name = _check_concept_name(db, name)
    parents, builtin = _resolve_parents(db, kind, extends or [], self_id=None)
    if kind == "VALUE" and not builtin and not any(value_root(db, p) for p in parents):
        raise OntologyError(
            "A value type must extend a built-in type (String, Integer, Decimal, Date, …) "
            "or another value type."
        )
    c = OntologyConcept(
        section_id=section.id,
        name=name,
        name_key=name.lower(),
        kind=kind,
        definition=(definition or "").strip() or None,
        synonyms=[s for s in _clean_list(synonyms) if s.lower() != name.lower()],
        builtin_base=builtin,
        iri=(iri or "").strip() or None,
        status=status,
        annotations=annotations or {},
        created_by=actor,
    )
    db.add(c)
    db.flush()
    _touch(db, c.id)
    _set_parents(db, c, parents)
    for ev in evidence or []:
        add_evidence(db, target_type="concept", target_id=c.id, actor=actor, **ev)
    db.flush()
    _record(
        db,
        target_type="concept",
        target_id=c.id,
        action="create",
        summary=f"Created {'value type' if kind == 'VALUE' else 'concept'} {name}",
        actor=actor,
        section_id=section.id,
        after=concept_snapshot(db, c),
    )
    return c


def update_concept(db: Session, c: OntologyConcept, data: dict, actor: str) -> OntologyConcept:
    before = concept_snapshot(db, c)
    old_name = c.name

    if data.get("section") and data["section"] != c.section.key:
        c.section_id = get_section(db, data["section"]).id
    if data.get("kind") and data["kind"].upper() != c.kind:
        new_kind = data["kind"].upper()
        if new_kind not in KINDS:
            raise OntologyError("Kind must be ENTITY or VALUE.")
        if children_of(db, c.id):
            raise OntologyError("Can't change the kind of a concept that other concepts extend.")
        c.kind = new_kind
    if data.get("name") and data["name"].strip() != c.name:
        c.name = _check_concept_name(db, data["name"], exclude_id=c.id)
        c.name_key = c.name.lower()
    if "definition" in data and data["definition"] is not None:
        c.definition = data["definition"].strip() or None
    if data.get("synonyms") is not None:
        c.synonyms = [s for s in _clean_list(data["synonyms"]) if s.lower() != c.name.lower()]
    if "iri" in data and data["iri"] is not None:
        c.iri = data["iri"].strip() or None
    if data.get("status"):
        if data["status"] not in STATUSES:
            raise OntologyError(f"Status must be one of {', '.join(STATUSES)}.")
        c.status = data["status"]
    if data.get("annotations") is not None:
        c.annotations = data["annotations"]
    if data.get("extends") is not None or data.get("kind"):
        names = data.get("extends")
        if names is None:
            names = before["extends"]
        parents, builtin = _resolve_parents(db, c.kind, names, self_id=c.id)
        c.builtin_base = builtin
        _set_parents(db, c, parents)
        db.flush()
        if c.kind == "VALUE" and not value_root(db, c):
            raise OntologyError(
                "A value type must extend a built-in type (String, Integer, Decimal, Date, …) "
                "or another value type."
            )
    if data.get("identify_by") is not None:
        own = {r.name for r in relations_of(db, c.id)}
        ids = _clean_list(data["identify_by"])
        missing = [i for i in ids if i not in own]
        if missing:
            raise OntologyError(
                f"identify_by must name relations of {c.name}; unknown: {', '.join(missing)}"
            )
        c.identify_by = ids

    if c.name != old_name:
        _rename_in_verbalizations(db, old_name, c.name)
    _touch(db, c.id)

    db.flush()
    after = concept_snapshot(db, c)
    changed = [k for k in after if after[k] != before.get(k)]
    if changed:
        _record(
            db,
            target_type="concept",
            target_id=c.id,
            action="rename" if "name" in changed else "update",
            summary=(
                f"Renamed {old_name} to {c.name}"
                if "name" in changed
                else f"Updated {c.name}: {', '.join(changed)}"
            ),
            actor=actor,
            section_id=c.section_id,
            before={k: before.get(k) for k in changed},
            after={k: after[k] for k in changed},
        )
    return c


def _rename_in_verbalizations(db: Session, old: str, new: str) -> None:
    token = "{" + old + "}"
    for r in db.query(OntologyRelation).all():
        if any(token in v for v in r.verbalizations or []):
            r.verbalizations = [v.replace(token, "{" + new + "}") for v in r.verbalizations]


def concept_dependents(db: Session, c: OntologyConcept) -> list[str]:
    out = [f"{ch.name} extends {c.name}" for ch in children_of(db, c.id)]
    out += [
        f"{_concept_name(db, r.subject_id)}.{r.name} refers to {c.name}"
        for r in incoming_relations(db, c.id)
    ]
    return out


def delete_concept(db: Session, c: OntologyConcept, actor: str, *, force: bool = False) -> None:
    deps = concept_dependents(db, c)
    if deps and not force:
        raise OntologyError(
            f"{c.name} is used elsewhere. Remove those references or delete with force.",
            status=409,
            details=deps,
        )
    if force:
        for r in incoming_relations(db, c.id):
            delete_relation(db, r, actor)
        db.query(OntologyConceptParent).filter(
            OntologyConceptParent.parent_id == c.id
        ).delete(synchronize_session=False)
    snap = concept_snapshot(db, c)
    db.query(OntologyEvidence).filter(
        OntologyEvidence.target_type == "concept", OntologyEvidence.target_id == c.id
    ).delete(synchronize_session=False)
    sid, cid, name = c.section_id, c.id, c.name
    _touch(db, cid)
    db.delete(c)
    db.flush()
    _record(
        db,
        target_type="concept",
        target_id=cid,
        action="delete",
        summary=f"Deleted {name}" + (f" and {len(deps)} reference(s)" if deps else ""),
        actor=actor,
        section_id=sid,
        before=snap,
    )


# --------------------------------------------------------------------------- #
# Relations
# --------------------------------------------------------------------------- #
def _humanize(name: str) -> str:
    s = re.sub(r"(?<!^)(?=[A-Z])", " ", name).replace("_", " ")
    return re.sub(r"\s+", " ", s).strip().lower()


def default_verbalization(subject: str, name: str, role_concepts: list[str]) -> str:
    words = _humanize(name)
    if not role_concepts:
        return f"{{{subject}}} {words}"
    if len(role_concepts) == 1:
        if role_concepts[0].lower() in words.replace(" ", ""):
            words = "has"
        return f"{{{subject}}} {words} {{{role_concepts[0]}}}"
    return f"{{{subject}}} {words} " + " and ".join("{" + r + "}" for r in role_concepts)


def _resolve_roles(db: Session, roles: list[dict]) -> list[OntologyRelationRole]:
    out: list[OntologyRelationRole] = []
    names_seen: set[str] = set()
    for i, raw in enumerate(roles or []):
        target = (raw.get("concept") or "").strip()
        if not target:
            raise OntologyError(f"Role {i + 1} needs a concept.")
        role_name = (raw.get("name") or "").strip() or None
        if role_name and not _REL_NAME.match(role_name):
            raise OntologyError(f"Role name '{role_name}' must be an identifier.")
        key = (role_name or target).lower()
        if key in names_seen:
            raise OntologyError(
                f"'{target}' plays more than one role; give each role a distinct name."
            )
        names_seen.add(key)
        if target.lower() in _BUILTIN_KEYS:
            out.append(
                OntologyRelationRole(position=i, builtin=_BUILTIN_KEYS[target.lower()], role_name=role_name)
            )
            continue
        concept = find_concept(db, target)
        if not concept:
            raise OntologyError(f"Role concept '{target}' doesn't exist.")
        out.append(OntologyRelationRole(position=i, concept_id=concept.id, role_name=role_name))
    return out


def _check_verbalizations(
    subject: OntologyConcept, roles: list[OntologyRelationRole], db: Session, verbs: list[str]
) -> list[str]:
    allowed = {subject.name}
    for r in roles:
        allowed.add(r.builtin or _concept_name(db, r.concept_id))
        if r.role_name:
            allowed.add(r.role_name)
    clean = _clean_list(verbs)
    for v in clean:
        unknown = [p for p in _PLACEHOLDER.findall(v) if p not in allowed]
        if unknown:
            raise OntologyError(
                f"Sentence '{v}' mentions {', '.join('{' + u + '}' for u in unknown)}, "
                f"which isn't part of this relation (use {', '.join(sorted('{' + a + '}' for a in allowed))})."
            )
        if subject.name not in _PLACEHOLDER.findall(v):
            raise OntologyError(f"Sentence '{v}' must mention {{{subject.name}}}.")
    return clean


def create_relation(
    db: Session,
    *,
    subject: OntologyConcept,
    name: str,
    roles: list[dict] | None = None,
    multiplicity: str | None = None,
    verbalizations: list[str] | None = None,
    description: str | None = None,
    iri: str | None = None,
    status: str = "DRAFT",
    actor: str = "system",
    evidence: list[dict] | None = None,
) -> OntologyRelation:
    name = (name or "").strip()
    if not _REL_NAME.match(name):
        raise OntologyError(
            "Relation names must be identifiers (letters, digits, underscores), e.g. placedBy, owns."
        )
    if (
        db.query(OntologyRelation)
        .filter(OntologyRelation.subject_id == subject.id, OntologyRelation.name == name)
        .first()
    ):
        raise OntologyError(f"{subject.name} already has a relation named '{name}'.", status=409)
    if multiplicity and multiplicity not in MULTIPLICITIES:
        raise OntologyError("Multiplicity must be ManyToOne or OneToOne.")
    if status not in STATUSES:
        raise OntologyError(f"Status must be one of {', '.join(STATUSES)}.")
    role_rows = _resolve_roles(db, roles or [])
    if multiplicity and len(role_rows) != 1:
        raise OntologyError("Multiplicity applies only to relations with exactly one other role.")
    verbs = _check_verbalizations(subject, role_rows, db, verbalizations or [])
    if not verbs:
        role_names = [r.builtin or _concept_name(db, r.concept_id) for r in role_rows]
        verbs = [default_verbalization(subject.name, name, role_names)]
    rel = OntologyRelation(
        subject_id=subject.id,
        name=name,
        description=(description or "").strip() or None,
        multiplicity=multiplicity or None,
        verbalizations=verbs,
        iri=(iri or "").strip() or None,
        status=status,
        created_by=actor,
    )
    rel.roles = role_rows
    db.add(rel)
    db.flush()
    for ev in evidence or []:
        add_evidence(db, target_type="relation", target_id=rel.id, actor=actor, **ev)
    _record(
        db,
        target_type="relation",
        target_id=rel.id,
        action="create",
        summary=f"Added relation {subject.name}.{name}: {verbs[0]}",
        actor=actor,
        section_id=subject.section_id,
        after=relation_snapshot(rel),
    )
    return rel


def update_relation(db: Session, rel: OntologyRelation, data: dict, actor: str) -> OntologyRelation:
    subject = db.get(OntologyConcept, rel.subject_id)
    before = relation_snapshot(rel)
    old_name = rel.name
    if data.get("name") and data["name"].strip() != rel.name:
        new = data["name"].strip()
        if not _REL_NAME.match(new):
            raise OntologyError("Relation names must be identifiers.")
        if (
            db.query(OntologyRelation)
            .filter(OntologyRelation.subject_id == rel.subject_id, OntologyRelation.name == new)
            .first()
        ):
            raise OntologyError(f"{subject.name} already has a relation named '{new}'.", status=409)
        rel.name = new
        if old_name in (subject.identify_by or []):
            subject.identify_by = [new if i == old_name else i for i in subject.identify_by]
    if data.get("roles") is not None:
        rel.roles = _resolve_roles(db, data["roles"])
        db.flush()
    if "multiplicity" in data:
        m = data["multiplicity"] or None
        if m and m not in MULTIPLICITIES:
            raise OntologyError("Multiplicity must be ManyToOne or OneToOne.")
        rel.multiplicity = m
    if rel.multiplicity and len(rel.roles) != 1:
        raise OntologyError("Multiplicity applies only to relations with exactly one other role.")
    if data.get("verbalizations") is not None:
        verbs = _check_verbalizations(subject, rel.roles, db, data["verbalizations"])
        if not verbs:
            raise OntologyError("A relation needs at least one sentence (Ossie 'verbalizes').")
        rel.verbalizations = verbs
    elif data.get("roles") is not None:
        _check_verbalizations(subject, rel.roles, db, rel.verbalizations)
    if "description" in data and data["description"] is not None:
        rel.description = data["description"].strip() or None
    if "iri" in data and data["iri"] is not None:
        rel.iri = data["iri"].strip() or None
    if data.get("status"):
        if data["status"] not in STATUSES:
            raise OntologyError(f"Status must be one of {', '.join(STATUSES)}.")
        rel.status = data["status"]
    db.flush()
    after = relation_snapshot(rel)
    changed = [k for k in after if after[k] != before.get(k)]
    if changed:
        _record(
            db,
            target_type="relation",
            target_id=rel.id,
            action="update",
            summary=f"Updated relation {subject.name}.{rel.name}: {', '.join(changed)}",
            actor=actor,
            section_id=subject.section_id,
            before={k: before[k] for k in changed},
            after={k: after[k] for k in changed},
        )
    return rel


def delete_relation(db: Session, rel: OntologyRelation, actor: str) -> None:
    subject = db.get(OntologyConcept, rel.subject_id)
    snap = relation_snapshot(rel)
    if subject and rel.name in (subject.identify_by or []):
        subject.identify_by = [i for i in subject.identify_by if i != rel.name]
    db.query(OntologyEvidence).filter(
        OntologyEvidence.target_type == "relation", OntologyEvidence.target_id == rel.id
    ).delete(synchronize_session=False)
    rid = rel.id
    db.delete(rel)
    db.flush()
    _record(
        db,
        target_type="relation",
        target_id=rid,
        action="delete",
        summary=f"Deleted relation {subject.name if subject else '?'}.{snap['name']}",
        actor=actor,
        section_id=subject.section_id if subject else None,
        before=snap,
    )


# --------------------------------------------------------------------------- #
# Evidence
# --------------------------------------------------------------------------- #
def add_evidence(
    db: Session,
    *,
    target_type: str,
    target_id: str,
    actor: str = "system",
    source_kind: str = "manual",
    source_ref: str | None = None,
    quote: str | None = None,
    location: str | None = None,
    score: float | None = None,
) -> OntologyEvidence:
    ev = OntologyEvidence(
        target_type=target_type,
        target_id=target_id,
        source_kind=source_kind,
        source_ref=source_ref,
        quote=quote,
        location=location,
        score=score,
        created_by=actor,
    )
    db.add(ev)
    return ev


# --------------------------------------------------------------------------- #
# Quality checks (beyond the JSON Schema)
# --------------------------------------------------------------------------- #
@dataclass
class Issue:
    level: str  # error | warning
    target: str
    message: str
    concept: str | None = None

    def as_dict(self) -> dict:
        return {"level": self.level, "target": self.target, "message": self.message, "concept": self.concept}


def lint_section(db: Session, section: OntologySection) -> list[Issue]:
    issues: list[Issue] = []
    if not section.concepts:
        issues.append(Issue("error", section.key, "The section has no concepts yet (Ossie needs at least one)."))
    for c in sorted(section.concepts, key=lambda x: x.name):
        if not c.definition:
            issues.append(Issue("warning", c.name, "No definition.", c.name))
        if c.kind == "VALUE" and not value_root(db, c):
            issues.append(Issue("error", c.name, "Value type doesn't trace back to a built-in type.", c.name))
        rels = relations_of(db, c.id)
        if c.kind == "ENTITY" and not c.identify_by and not parents_of(db, c.id):
            issues.append(
                Issue("warning", c.name, "No identifier: pick the relation(s) that identify it.", c.name)
            )
        own = {r.name for r in rels}
        for i in c.identify_by or []:
            if i not in own:
                issues.append(Issue("error", c.name, f"identify_by names unknown relation '{i}'.", c.name))
        for p in parents_of(db, c.id):
            if p.status == "DEPRECATED":
                issues.append(Issue("warning", c.name, f"Extends deprecated concept {p.name}.", c.name))
        for r in rels:
            for role in r.roles:
                if role.concept_id:
                    rc = db.get(OntologyConcept, role.concept_id)
                    if rc and rc.status == "DEPRECATED":
                        issues.append(
                            Issue("warning", f"{c.name}.{r.name}", f"Refers to deprecated concept {rc.name}.", c.name)
                        )
    return issues


# --------------------------------------------------------------------------- #
# Read models for the API
# --------------------------------------------------------------------------- #
def concept_brief(c: OntologyConcept) -> dict:
    return {
        "id": c.id,
        "name": c.name,
        "kind": c.kind,
        "status": c.status,
        "section": c.section.key,
        "section_name": c.section.name,
        "definition": c.definition,
        "synonyms": list(c.synonyms or []),
    }


def relation_out(db: Session, r: OntologyRelation) -> dict:
    subject = db.get(OntologyConcept, r.subject_id)
    roles = []
    for role in r.roles:
        rc = db.get(OntologyConcept, role.concept_id) if role.concept_id else None
        roles.append(
            {
                "concept": role.builtin or (rc.name if rc else None),
                "concept_id": rc.id if rc else None,
                "section": rc.section.key if rc else None,
                "builtin": bool(role.builtin),
                "name": role.role_name,
            }
        )
    return {
        "id": r.id,
        "name": r.name,
        "subject": subject.name if subject else None,
        "subject_id": r.subject_id,
        "subject_section": subject.section.key if subject else None,
        "roles": roles,
        "multiplicity": r.multiplicity,
        "verbalizations": list(r.verbalizations or []),
        "description": r.description,
        "iri": r.iri,
        "status": r.status,
        "identifying": bool(subject and r.name in (subject.identify_by or [])),
        "updated_at": r.updated_at.isoformat() if r.updated_at else None,
    }


def _source_name(db: Session, e: OntologyEvidence) -> str | None:
    if e.source_kind != "source" or not e.source_ref:
        return None
    from ..models import Source

    src = db.get(Source, e.source_ref)
    return src.name if src else "(removed source)"


def concept_detail(db: Session, c: OntologyConcept) -> dict:
    out = concept_brief(c)
    out.update(
        {
            "builtin_base": c.builtin_base,
            "value_root": value_root(db, c) if c.kind == "VALUE" else None,
            "identify_by": list(c.identify_by or []),
            "iri": c.iri,
            "annotations": c.annotations or {},
            "created_by": c.created_by,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "updated_at": c.updated_at.isoformat() if c.updated_at else None,
            "parents": [concept_brief(p) for p in parents_of(db, c.id)],
            "children": [concept_brief(ch) for ch in children_of(db, c.id)],
            "relations": [relation_out(db, r) for r in relations_of(db, c.id)],
            "incoming": [relation_out(db, r) for r in incoming_relations(db, c.id)],
            "evidence": [
                {
                    "id": e.id,
                    "source_kind": e.source_kind,
                    "source_ref": e.source_ref,
                    "source_name": _source_name(db, e),
                    "quote": e.quote,
                    "location": e.location,
                    "score": e.score,
                    "created_by": e.created_by,
                    "created_at": e.created_at.isoformat() if e.created_at else None,
                }
                for e in db.query(OntologyEvidence)
                .filter(OntologyEvidence.target_type == "concept", OntologyEvidence.target_id == c.id)
                .order_by(OntologyEvidence.created_at.desc())
            ],
        }
    )
    return out


def section_stats(db: Session) -> dict[str, dict]:
    stats: dict[str, dict] = defaultdict(lambda: {"entities": 0, "values": 0, "relations": 0, "draft": 0})
    for sid, kind, status, n in (
        db.query(OntologyConcept.section_id, OntologyConcept.kind, OntologyConcept.status, func.count())
        .group_by(OntologyConcept.section_id, OntologyConcept.kind, OntologyConcept.status)
    ):
        stats[sid]["entities" if kind == "ENTITY" else "values"] += n
        if status == "DRAFT":
            stats[sid]["draft"] += n
    for sid, n in (
        db.query(OntologyConcept.section_id, func.count(OntologyRelation.id))
        .join(OntologyRelation, OntologyRelation.subject_id == OntologyConcept.id)
        .group_by(OntologyConcept.section_id)
    ):
        stats[sid]["relations"] = n
    return stats


@dataclass
class SearchHit:
    concept: OntologyConcept
    score: int
    matched: str = field(default="")


def search_concepts(db: Session, q: str, limit: int = 20) -> list[SearchHit]:
    q = (q or "").strip().lower()
    if not q:
        return []
    hits: list[SearchHit] = []
    for c in db.query(OntologyConcept).all():
        name = c.name.lower()
        syns = [s.lower() for s in c.synonyms or []]
        if name == q:
            hits.append(SearchHit(c, 100, "name"))
        elif q in syns:
            hits.append(SearchHit(c, 90, "synonym"))
        elif name.startswith(q):
            hits.append(SearchHit(c, 80, "name"))
        elif q in name:
            hits.append(SearchHit(c, 70, "name"))
        elif any(q in s for s in syns):
            hits.append(SearchHit(c, 60, "synonym"))
        elif c.definition and q in c.definition.lower():
            hits.append(SearchHit(c, 40, "definition"))
    hits.sort(key=lambda h: (-h.score, h.concept.name))
    return hits[:limit]


# --------------------------------------------------------------------------- #
# Graph view
# --------------------------------------------------------------------------- #
def graph(
    db: Session,
    *,
    section: str | None = None,
    concept: str | None = None,
    depth: int = 1,
    include_values: bool = True,
    include_deprecated: bool = False,
    limit: int = 400,
) -> dict:
    """Nodes (concepts) and edges (relations, `extends`) for drawing.

    - no filter: the whole ontology
    - section: its concepts plus the concepts they touch in other sections (marked external)
    - concept: its neighbourhood, `depth` hops out
    """
    concepts = {c.id: c for c in db.query(OntologyConcept).all()}
    if not include_deprecated:
        concepts = {k: c for k, c in concepts.items() if c.status != "DEPRECATED"}
    parents = [(p.concept_id, p.parent_id) for p in db.query(OntologyConceptParent).all()]
    relations = db.query(OntologyRelation).all()

    edges: list[dict] = []
    for child, parent in parents:
        if child in concepts and parent in concepts:
            edges.append({"id": f"ext:{child}:{parent}", "source": child, "target": parent, "type": "extends", "label": "is a kind of"})
    attributes: dict[str, list[dict]] = {}
    for r in relations:
        if r.subject_id not in concepts or (r.status == "DEPRECATED" and not include_deprecated):
            continue
        sentence = (r.verbalizations or [None])[0]
        targets = [role for role in r.roles if role.concept_id in concepts]
        builtins = [role.builtin for role in r.roles if role.builtin]
        if not targets:
            # Unary relation or one to a built-in type: show as an attribute of the node.
            attributes.setdefault(r.subject_id, []).append(
                {
                    "name": r.name,
                    "type": builtins[0] if builtins else None,
                    "sentence": sentence,
                    "identifying": r.name in (concepts[r.subject_id].identify_by or []),
                }
            )
            continue
        for role in targets:
            edges.append(
                {
                    "id": f"rel:{r.id}:{role.concept_id}",
                    "relation_id": r.id,
                    "source": r.subject_id,
                    "target": role.concept_id,
                    "type": "relation",
                    "label": r.name,
                    "sentence": sentence,
                    "multiplicity": r.multiplicity,
                    "identifying": r.name in (concepts[r.subject_id].identify_by or []),
                    "status": r.status,
                }
            )

    if not include_values:
        values = {k for k, c in concepts.items() if c.kind == "VALUE"}
        for e in edges:
            if e["type"] == "relation" and e["target"] in values:
                attributes.setdefault(e["source"], []).append(
                    {
                        "name": e["label"],
                        "type": concepts[e["target"]].name,
                        "sentence": e.get("sentence"),
                        "identifying": bool(e.get("identifying")),
                    }
                )
        concepts = {k: c for k, c in concepts.items() if k not in values}
        edges = [e for e in edges if e["source"] in concepts and e["target"] in concepts]

    adjacency: dict[str, set[str]] = {}
    for e in edges:
        adjacency.setdefault(e["source"], set()).add(e["target"])
        adjacency.setdefault(e["target"], set()).add(e["source"])

    focus: set[str] = set()
    keep: set[str]
    if concept:
        c = find_concept(db, concept)
        if not c or c.id not in concepts:
            raise OntologyError(f"Concept '{concept}' not found.", status=404)
        focus = {c.id}
        keep = {c.id}
        frontier = {c.id}
        for _ in range(max(1, min(depth, 4))):
            frontier = {n for f in frontier for n in adjacency.get(f, ())} - keep
            keep |= frontier
    elif section:
        sec = get_section(db, section)
        focus = {k for k, c in concepts.items() if c.section_id == sec.id}
        keep = set(focus) | {n for f in focus for n in adjacency.get(f, ())}
    else:
        keep = set(concepts)

    truncated = len(keep) > limit
    if truncated:
        # Keep the focus first, then the most connected.
        ranked = sorted(keep, key=lambda k: (k not in focus, -len(adjacency.get(k, ()))))
        keep = set(ranked[:limit])

    sections = {s.id: s for s in db.query(OntologySection).all()}
    nodes = []
    for k in keep:
        c = concepts[k]
        s = sections.get(c.section_id)
        nodes.append(
            {
                "id": c.id,
                "name": c.name,
                "kind": c.kind,
                "status": c.status,
                "definition": c.definition,
                "synonyms": list(c.synonyms or []),
                "base": c.builtin_base,
                "section": s.key if s else None,
                "section_name": s.name if s else None,
                "color": s.color if s else None,
                "external": bool(section) and k not in focus,
                "focus": bool(concept) and k in focus,
                "degree": len(adjacency.get(k, ())),
                "attributes": attributes.get(k, []),
            }
        )
    nodes.sort(key=lambda n: n["name"].lower())
    return {
        "nodes": nodes,
        "edges": [e for e in edges if e["source"] in keep and e["target"] in keep],
        "truncated": truncated,
    }
