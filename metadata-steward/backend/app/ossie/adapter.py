"""Apache Ossie adapter: internal ontology ⇄ Ossie documents.

Everything spec-specific lives here so a spec upgrade touches one module.

Export notes (Ossie 0.3.0.dev0):
* One section → one ontology document named after the section key.
* Ossie has no import construct between ontology documents, so concepts that a
  section borrows from another section are emitted as reference stubs
  (concept, type, iri, description) annotated with ``imported_from``.
* Ossie concepts have no synonyms / status fields; those go in ``annotations``.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from sqlalchemy.orm import Session

from ..models import OntologyConcept, OntologySection
from ..services import ontology as onto

SPEC_VERSION = "0.3.0.dev0"
SCHEMA_DIR = Path(__file__).parent / "schemas"
_SCHEMA_FILES = {
    "semantic_model": ("ossie-schema.json", "core-spec/ossie-schema.json"),
    "ontology": ("ontology.json", "ontology/ontology.json"),
    "mapping": ("mapping.json", "ontology/mapping.json"),
}
ANNOTATION_NS = "metalens"


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=1)
def _registry() -> tuple[Registry, dict[str, dict]]:
    schemas: dict[str, dict] = {}
    resources = []
    for kind, (fname, upstream) in _SCHEMA_FILES.items():
        schema = json.loads((SCHEMA_DIR / fname).read_text())
        schemas[kind] = schema
        res = Resource.from_contents(schema)
        # Cross-file $refs use raw.githubusercontent URLs; $id uses github.com.
        resources.append((schema["$id"], res))
        resources.append((f"https://raw.githubusercontent.com/apache/ossie/main/{upstream}", res))
    return Registry().with_resources(resources), schemas


def validate(doc: dict, kind: str = "ontology") -> list[dict]:
    """Validate a document against the vendored official schema.

    Returns a list of ``{path, message}``; empty means valid.
    """
    if kind not in _SCHEMA_FILES:
        raise ValueError(f"Unknown Ossie document kind '{kind}'")
    registry, schemas = _registry()
    validator = Draft202012Validator(schemas[kind], registry=registry)
    errors = []
    for err in sorted(validator.iter_errors(doc), key=lambda e: list(e.absolute_path)):
        path = "/".join(str(p) for p in err.absolute_path) or "(root)"
        errors.append({"path": path, "message": err.message})
    return errors


# --------------------------------------------------------------------------- #
# Export
# --------------------------------------------------------------------------- #
def _extends(db: Session, c: OntologyConcept) -> list[str]:
    names = [p.name for p in onto.parents_of(db, c.id)]
    if c.builtin_base:
        names.append(c.builtin_base)
    return names


def _component(db: Session, c: OntologyConcept, include: set[str]) -> dict:
    comp: dict = {"concept": c.name, "type": "EntityType" if c.kind == "ENTITY" else "ValueType"}
    if c.definition:
        comp["description"] = c.definition
    ext = _extends(db, c)
    if ext:
        comp["extends"] = ext
    rels = [r for r in onto.relations_of(db, c.id) if r.status in include]
    ident = [i for i in (c.identify_by or []) if i in {r.name for r in rels}]
    if ident:
        comp["identify_by"] = ident
    if rels:
        comp["relationships"] = [_relationship(db, r) for r in rels]
    if c.iri:
        comp["iri"] = c.iri
    ann: dict = {}
    if c.synonyms:
        ann["synonyms"] = list(c.synonyms)
    ann["status"] = c.status
    if c.annotations:
        ann.update({k: v for k, v in c.annotations.items() if k not in ann})
    comp["annotations"] = {ANNOTATION_NS: ann}
    return comp


def _relationship(db: Session, r) -> dict:
    out: dict = {"name": r.name}
    if r.description:
        out["description"] = r.description
    roles = []
    for role in r.roles:
        target = role.builtin
        if not target and role.concept_id:
            rc = db.get(OntologyConcept, role.concept_id)
            target = rc.name if rc else None
        if not target:
            continue
        item: dict = {"concept": target}
        if role.role_name:
            item["name"] = role.role_name
        roles.append(item)
    if roles:
        out["roles"] = roles
    if r.multiplicity:
        out["multiplicity"] = r.multiplicity
    out["verbalizes"] = list(r.verbalizations or [])
    if r.iri:
        out["iri"] = r.iri
    out["annotations"] = {ANNOTATION_NS: {"status": r.status}}
    return out


def _referenced_external(db: Session, section: OntologySection, comps: list[dict]) -> list[OntologyConcept]:
    local = {c.name for c in section.concepts}
    names: set[str] = set()
    for comp in comps:
        names.update(comp.get("extends", []))
        for rel in comp.get("relationships", []):
            names.update(role["concept"] for role in rel.get("roles", []))
    names -= local
    names -= set(onto.BUILTINS)
    out = []
    for n in sorted(names):
        c = onto.find_concept(db, n)
        if c:
            out.append(c)
    return out


def _stub(db: Session, c: OntologyConcept) -> dict:
    stub: dict = {"concept": c.name, "type": "EntityType" if c.kind == "ENTITY" else "ValueType"}
    if c.definition:
        stub["description"] = c.definition
    if c.kind == "VALUE":
        root = onto.value_root(db, c)
        if root:
            stub["extends"] = [root]
    if c.iri:
        stub["iri"] = c.iri
    stub["annotations"] = {ANNOTATION_NS: {"imported_from": c.section.key, "status": c.status}}
    return stub


def export_section(db: Session, section: OntologySection, *, approved_only: bool = False) -> dict:
    include = {"APPROVED"} if approved_only else {"DRAFT", "APPROVED", "DEPRECATED"}
    concepts = sorted(
        (c for c in section.concepts if c.status in include),
        key=lambda c: (0 if c.kind == "VALUE" else 1, c.name),
    )
    comps = [_component(db, c, include) for c in concepts]
    stubs = [_stub(db, c) for c in _referenced_external(db, section, comps)]

    doc: dict = {"version": SPEC_VERSION, "name": section.key}
    if section.description:
        doc["description"] = section.description
    if section.prefix and section.iri_base:
        doc["prefixes"] = {section.prefix: section.iri_base}
    doc["ontology"] = stubs + comps
    deps = sorted({s["annotations"][ANNOTATION_NS]["imported_from"] for s in stubs})
    doc["annotations"] = {
        ANNOTATION_NS: {
            "section": section.key,
            "title": section.name,
            "stewards": list(section.stewards or []),
            "depends_on": deps,
            "approved_only": approved_only,
            "exported_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        }
    }
    return doc


def dump(doc: dict, fmt: str = "yaml") -> str:
    if fmt == "json":
        return json.dumps(doc, indent=2, ensure_ascii=False)
    return yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=100)


def parse(content: str) -> dict:
    """Parse YAML or JSON text into a document dict."""
    try:
        data = yaml.safe_load(content)
    except yaml.YAMLError as e:
        raise onto.OntologyError(f"Couldn't parse the document: {e}") from e
    if not isinstance(data, dict):
        raise onto.OntologyError("The document must be a YAML/JSON object.")
    return data


# --------------------------------------------------------------------------- #
# Import
# --------------------------------------------------------------------------- #
def import_ontology(
    db: Session,
    doc: dict,
    *,
    section: OntologySection,
    actor: str,
    validate_schema: bool = True,
) -> dict:
    """Merge an Ossie ontology document into ``section``.

    Concepts that already exist in this section are updated; concepts that
    exist in *another* section are treated as references (never moved or
    overwritten). Stubs annotated ``imported_from`` are always references.
    Relations are upserted by (subject, name).
    """
    if validate_schema:
        errs = validate(doc, "ontology")
        if errs:
            raise onto.OntologyError(
                f"The document doesn't match the Ossie {SPEC_VERSION} ontology schema.",
                details=[f"{e['path']}: {e['message']}" for e in errs[:30]],
            )

    created, updated, referenced, skipped = [], [], [], []
    rel_created, rel_updated = 0, 0
    comps = doc.get("ontology") or []
    owned: list[dict] = []

    def meta(item: dict) -> dict:
        return ((item.get("annotations") or {}).get(ANNOTATION_NS)) or {}

    # Pass 1: concepts (without parents) so forward references resolve.
    for comp in comps:
        name = comp["concept"]
        if name in onto.BUILTINS:
            continue
        m = meta(comp)
        existing = onto.find_concept(db, name)
        is_stub = bool(m.get("imported_from"))
        if existing and (existing.section_id != section.id or is_stub):
            referenced.append(name)
            continue
        if is_stub:
            skipped.append(f"{name}: referenced from section '{m['imported_from']}' which doesn't define it here")
            continue
        kind = "ENTITY" if comp["type"] == "EntityType" else "VALUE"
        builtins = [e for e in comp.get("extends", []) if e in onto.BUILTINS]
        status = m.get("status") if m.get("status") in onto.STATUSES else "DRAFT"
        if existing:
            onto.update_concept(
                db,
                existing,
                {
                    "kind": kind,
                    "definition": comp.get("description") or "",
                    "synonyms": m.get("synonyms") or existing.synonyms,
                    "iri": comp.get("iri") or "",
                    "status": status,
                },
                actor,
            )
            updated.append(name)
        else:
            if kind == "VALUE" and not builtins:
                builtins = ["String"]  # temporary; real parents applied in pass 2
            onto.create_concept(
                db,
                section=section,
                name=name,
                kind=kind,
                definition=comp.get("description"),
                synonyms=m.get("synonyms"),
                extends=builtins,
                iri=comp.get("iri"),
                status=status,
                actor=actor,
            )
            created.append(name)
        owned.append(comp)

    # Pass 2: extends, relations, identify_by.
    for comp in owned:
        c = onto.get_concept(db, comp["concept"])
        ext = comp.get("extends") or []
        if ext:
            onto.update_concept(db, c, {"extends": ext}, actor)
        for rel in comp.get("relationships") or []:
            m = meta(rel)
            status = m.get("status") if m.get("status") in onto.STATUSES else "DRAFT"
            roles = [{"concept": r["concept"], "name": r.get("name")} for r in rel.get("roles") or []]
            existing_rel = next((r for r in onto.relations_of(db, c.id) if r.name == rel["name"]), None)
            payload = {
                "roles": roles,
                "multiplicity": rel.get("multiplicity"),
                "verbalizations": rel.get("verbalizes") or [],
                "description": rel.get("description") or "",
                "iri": rel.get("iri") or "",
                "status": status,
            }
            if existing_rel:
                onto.update_relation(db, existing_rel, payload, actor)
                rel_updated += 1
            else:
                onto.create_relation(db, subject=c, name=rel["name"], **payload, actor=actor)
                rel_created += 1
        if comp.get("identify_by"):
            onto.update_concept(db, c, {"identify_by": comp["identify_by"]}, actor)

    return {
        "section": section.key,
        "concepts_created": created,
        "concepts_updated": updated,
        "concepts_referenced": referenced,
        "relations_created": rel_created,
        "relations_updated": rel_updated,
        "skipped": skipped,
    }
