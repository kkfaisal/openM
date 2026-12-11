"""Knowledge API: search source passages and ask questions of the ontology."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Source
from ..services import ontology as onto
from ..services import rag
from ..services.llm import get_llm

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


def _guard(fn):  # noqa: ANN001
    try:
        return fn()
    except rag.RagUnavailable as e:
        raise HTTPException(503, str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"Search index unavailable: {e}") from e


@router.get("/status")
def status() -> dict:
    return rag.status()


@router.get("/search")
def search(q: str, section: str | None = None, source_id: str | None = None, concept: str | None = None, k: int = 10) -> dict:
    hits = _guard(lambda: rag.search(q, section=section, source_id=source_id, concept=concept, k=min(k, 50), min_score=0.0))
    concepts = _guard(lambda: rag.similar_concepts(q, k=5, min_score=0.55))
    return {"passages": [h.as_dict() for h in hits], "concepts": [c.as_dict() for c in concepts]}


@router.get("/chunks")
def chunks(section: str | None = None, source_id: str | None = None, concept: str | None = None, limit: int = 50, offset: str | None = None) -> dict:
    hits, nxt = _guard(lambda: rag.browse(section=section, source_id=source_id, concept=concept, limit=min(limit, 200), offset=offset))
    return {"items": [h.as_dict() for h in hits], "next": nxt}


class AskIn(BaseModel):
    question: str
    section: str | None = None


def _concept_passage(db: Session, name: str) -> dict | None:
    c = onto.find_concept(db, name)
    if not c:
        return None
    lines = [f"{c.name} ({'value type' if c.kind == 'VALUE' else 'concept'} in section {c.section.name})"]
    if c.definition:
        lines.append(f"Definition: {c.definition}")
    if c.synonyms:
        lines.append(f"Also called: {', '.join(c.synonyms)}")
    parents = onto.parents_of(db, c.id)
    if parents:
        lines.append("Is a kind of: " + ", ".join(p.name for p in parents))
    children = onto.children_of(db, c.id)
    if children:
        lines.append("Kinds of it: " + ", ".join(ch.name for ch in children))
    sentences = [r.verbalizations[0] for r in onto.relations_of(db, c.id) if r.verbalizations]
    sentences += [r.verbalizations[0] for r in onto.incoming_relations(db, c.id) if r.verbalizations]
    if sentences:
        lines.append("Facts: " + "; ".join(s.replace("{", "").replace("}", "") for s in sentences[:15]))
    return {"text": "\n".join(lines), "label": f"Ontology: {c.name}", "kind": "concept", "concept": c.name, "section": c.section.key}


@router.post("/ask")
def ask(body: AskIn, db: Session = Depends(get_db)) -> dict:
    q = body.question.strip()
    if not q:
        raise HTTPException(400, "Ask a question.")
    passages: list[dict] = []
    # 1. The ontology itself: concepts named in the question or semantically close.
    names = [h.concept.name for h in onto.search_concepts(db, q, limit=3)]
    try:
        names += [m.name for m in rag.similar_concepts(q, k=4, min_score=0.6)]
    except Exception:  # noqa: BLE001
        pass
    words = {w.strip("?,.!").lower() for w in q.split()}
    for w in words:
        hit = onto.find_concept(db, w)
        if hit:
            names.append(hit.name)
    for name in list(dict.fromkeys(names))[:5]:
        p = _concept_passage(db, name)
        if p:
            passages.append(p)
    # 2. Source passages.
    try:
        for h in rag.search(q, section=body.section, k=5):
            d = h.as_dict()
            d["label"] = f"Source: {d.get('source_name')}"
            passages.append(d)
    except Exception:  # noqa: BLE001
        pass
    llm = get_llm()
    answer = llm.answer_question(question=q, passages=passages)
    return {"answer": answer, "provider": llm.name, "passages": passages}


@router.post("/reindex")
def reindex(db: Session = Depends(get_db)) -> dict:
    def run() -> dict:
        n_sources = 0
        chunks = 0
        for s in db.query(Source).all():
            chunks += rag.index_source(db, s)
            n_sources += 1
        db.commit()
        return {"sources": n_sources, "chunks": chunks, "concepts": rag.reindex_concepts(db)}

    return _guard(run)
