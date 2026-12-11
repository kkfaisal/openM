"""Semantic index over sources and the ontology itself.

Two Qdrant collections, both named after the embedding model so vectors never mix:

* ``knowledge__<model>`` — chunks of every ingested source document, with
  provenance (source, section, author, time, concepts mentioned). Used for
  evidence, search and "Ask".
* ``concepts__<model>`` — one point per ontology concept (name, synonyms,
  definition). Used to reconcile new candidates against what already exists.

Storage:  QDRANT_URL (server, production) or QDRANT_PATH (embedded, dev).
Embeddings: fastembed (local ONNX, default BAAI/bge-small-en-v1.5) or OpenAI
(EMBEDDING_PROVIDER=openai).
"""
from __future__ import annotations

import logging
import os
import re
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Iterable

if TYPE_CHECKING:  # pragma: no cover
    from sqlalchemy.orm import Session

    from ..models import OntologyConcept, Source, SourceDocument

from .. import config as _config  # noqa: F401  (loads backend/.env before reading env)

log = logging.getLogger(__name__)

_BASE = Path(__file__).resolve().parents[2]

ENABLED = os.getenv("RAG_ENABLED", "true").lower() in ("1", "true", "yes")
QDRANT_URL = os.getenv("QDRANT_URL") or None
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY") or None
QDRANT_PATH = os.getenv("QDRANT_PATH", str(_BASE / "data" / "qdrant"))
PROVIDER = os.getenv("EMBEDDING_PROVIDER", "fastembed").lower()
MODEL = os.getenv(
    "EMBEDDING_MODEL",
    "text-embedding-3-small" if PROVIDER == "openai" else "BAAI/bge-small-en-v1.5",
)
CHUNK_CHARS = int(os.getenv("RAG_CHUNK_CHARS", "800"))
CHUNK_OVERLAP = int(os.getenv("RAG_CHUNK_OVERLAP", "120"))
MIN_SCORE = float(os.getenv("RAG_MIN_SCORE", "0.55"))

_NS = uuid.UUID("6f1b8e8e-3d0e-4c55-9b8a-2a0f6b1d7c11")
_lock = threading.RLock()
_client = None
_embedder = None
_ready: set[str] = set()


class RagUnavailable(RuntimeError):
    pass


def _slug() -> str:
    return re.sub(r"[^a-z0-9]+", "_", MODEL.lower()).strip("_")


def collection_name() -> str:
    return f"knowledge__{_slug()}"


def concept_collection() -> str:
    return f"concepts__{_slug()}"


# --------------------------------------------------------------------------- #
# Embeddings
# --------------------------------------------------------------------------- #
def _prepare_downloads() -> None:
    from .local_transcribe import _ca_bundle  # same corporate-CA handling

    os.environ.setdefault("SSL_CERT_FILE", _ca_bundle())
    os.environ.setdefault("REQUESTS_CA_BUNDLE", _ca_bundle())
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    os.environ.setdefault("HF_HOME", str(_BASE / ".hf_home"))


class _FastEmbed:
    def __init__(self) -> None:
        _prepare_downloads()
        from fastembed import TextEmbedding

        self.model = TextEmbedding(model_name=MODEL, cache_dir=str(_BASE / "models"))

    def embed(self, texts: list[str], *, query: bool = False) -> list[list[float]]:
        if query and hasattr(self.model, "query_embed"):
            return [v.tolist() for v in self.model.query_embed(texts)]
        return [v.tolist() for v in self.model.embed(texts, batch_size=32)]


class _OpenAIEmbed:
    def embed(self, texts: list[str], *, query: bool = False) -> list[list[float]]:  # noqa: ARG002
        import httpx

        from ..config import openai_api_key, settings
        from .llm import _ca_bundle

        key = openai_api_key()
        if not key:
            raise RagUnavailable("EMBEDDING_PROVIDER=openai but no OpenAI key is configured.")
        out: list[list[float]] = []
        for i in range(0, len(texts), 96):
            resp = httpx.post(
                f"{settings.openai_base_url.rstrip('/')}/embeddings",
                headers={"Authorization": f"Bearer {key}"},
                json={"model": MODEL, "input": texts[i : i + 96]},
                timeout=60,
                verify=_ca_bundle(),
            )
            resp.raise_for_status()
            out.extend(d["embedding"] for d in resp.json()["data"])
        return out


def _get_embedder():
    global _embedder
    if _embedder is None:
        _embedder = _OpenAIEmbed() if PROVIDER == "openai" else _FastEmbed()
    return _embedder


def embed(texts: list[str], *, query: bool = False) -> list[list[float]]:
    return _get_embedder().embed(texts, query=query)


# --------------------------------------------------------------------------- #
# Qdrant
# --------------------------------------------------------------------------- #
_INDEXED_FIELDS = {
    "knowledge": ("source_id", "section", "kind", "concepts", "doc_id"),
    "concepts": ("concept_id", "section", "kind"),
}


def _get_client():
    global _client
    if not ENABLED:
        raise RagUnavailable("Semantic search is disabled (RAG_ENABLED=false).")
    with _lock:
        if _client is None:
            from qdrant_client import QdrantClient

            if QDRANT_URL:
                _client = QdrantClient(url=QDRANT_URL, api_key=QDRANT_API_KEY, timeout=30)
            else:
                Path(QDRANT_PATH).mkdir(parents=True, exist_ok=True)
                _client = QdrantClient(path=QDRANT_PATH)
        for name, fields in ((collection_name(), _INDEXED_FIELDS["knowledge"]), (concept_collection(), _INDEXED_FIELDS["concepts"])):
            if name in _ready:
                continue
            _ensure(_client, name, fields)
            _ready.add(name)
        return _client


def _ensure(client, name: str, fields: tuple[str, ...]) -> None:
    from qdrant_client.http import models as qm

    if client.collection_exists(name):
        return
    dim = len(embed(["dimension probe"])[0])
    client.create_collection(name, vectors_config=qm.VectorParams(size=dim, distance=qm.Distance.COSINE))
    for key in fields:
        try:
            client.create_payload_index(name, key, qm.PayloadSchemaType.KEYWORD)
        except Exception:  # noqa: BLE001 — embedded mode ignores indexes
            pass


def close() -> None:
    """Release the Qdrant client (embedded mode holds a file lock)."""
    global _client
    with _lock:
        if _client is not None:
            try:
                _client.close()
            except Exception:  # noqa: BLE001
                pass
            _client = None
            _ready.clear()


def _filter(
    *,
    section: str | None = None,
    source_id: str | None = None,
    kind: str | None = None,
    concept: str | None = None,
    exclude_source_ids: list[str] | None = None,
):
    from qdrant_client.http import models as qm

    must_not = [
        qm.FieldCondition(key="source_id", match=qm.MatchValue(value=sid))
        for sid in (exclude_source_ids or [])
    ]
    must = [
        qm.FieldCondition(key=key, match=qm.MatchValue(value=value))
        for key, value in (("section", section), ("source_id", source_id), ("kind", kind), ("concepts", concept))
        if value
    ]
    return qm.Filter(must=must or None, must_not=must_not or None) if (must or must_not) else None


# --------------------------------------------------------------------------- #
# Chunking
# --------------------------------------------------------------------------- #
def chunk_text(text: str, size: int = CHUNK_CHARS, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Split on paragraph/sentence boundaries into ~size-char windows."""
    text = re.sub(r"[ \t]+", " ", (text or "").strip())
    if not text:
        return []
    if len(text) <= size:
        return [text]
    pieces = re.split(r"(?<=[.!?])\s+|\n{2,}", text)
    chunks: list[str] = []
    cur = ""
    for p in pieces:
        if not p:
            continue
        while len(p) > size:
            head, p = p[:size], p[size - overlap :]
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(head)
        if len(cur) + len(p) + 1 > size and cur:
            chunks.append(cur)
            cur = cur[-overlap:] + " " + p if overlap else p
        else:
            cur = f"{cur} {p}".strip()
    if cur:
        chunks.append(cur)
    return chunks


def mentions(text: str, names: list[str]) -> list[str]:
    """Concept names (or synonyms mapped to names) that appear in ``text``."""
    low = text.lower()
    found = []
    for n in names:
        if len(n) >= 3 and re.search(rf"(?<![a-z0-9_]){re.escape(n.lower())}(?![a-z0-9_])", low):
            found.append(n)
    return sorted(set(found))[:20]


def _concept_terms(db: "Session") -> dict[str, str]:
    """term (name, split name or synonym) -> concept name."""
    from ..models import OntologyConcept

    terms: dict[str, str] = {}
    for c in db.query(OntologyConcept).all():
        terms[c.name] = c.name
        spaced = re.sub(r"(?<!^)(?=[A-Z])", " ", c.name)
        terms[spaced] = c.name
        for s in c.synonyms or []:
            terms[s] = c.name
    return terms


def concepts_in(text: str, terms: dict[str, str]) -> list[str]:
    return sorted({terms[t] for t in mentions(text, list(terms))})


# --------------------------------------------------------------------------- #
# Indexing: source passages
# --------------------------------------------------------------------------- #
@dataclass
class _Point:
    id: str
    text: str
    payload: dict = field(default_factory=dict)


def _doc_points(source: "Source", section: str | None, docs: Iterable["SourceDocument"], terms: dict[str, str]) -> list[_Point]:
    pts: list[_Point] = []
    for d in docs:
        for i, chunk in enumerate(chunk_text(d.content)):
            pts.append(
                _Point(
                    id=str(uuid.uuid5(_NS, f"doc:{d.id}:{i}")),
                    text=chunk,
                    payload={
                        "kind": "document",
                        "section": section,
                        "source_id": source.id,
                        "source_name": source.name,
                        "source_kind": source.kind,
                        "doc_id": d.id,
                        "doc_kind": d.kind,
                        "author": d.author,
                        "channel": d.channel,
                        "ts": d.ts.isoformat() if d.ts else None,
                        "chunk_index": i,
                        "concepts": concepts_in(chunk, terms),
                        "text": chunk,
                    },
                )
            )
    return pts


def _upsert(collection: str, points: list[_Point]) -> int:
    if not points:
        return 0
    from qdrant_client.http import models as qm

    client = _get_client()
    for i in range(0, len(points), 128):
        batch = points[i : i + 128]
        vectors = embed([p.text for p in batch])
        client.upsert(
            collection,
            points=[qm.PointStruct(id=p.id, vector=v, payload=p.payload) for p, v in zip(batch, vectors)],
        )
    return len(points)


def delete_source(source_id: str) -> None:
    from qdrant_client.http import models as qm

    with _lock:
        _get_client().delete(
            collection_name(), points_selector=qm.FilterSelector(filter=_filter(source_id=source_id))
        )


def index_source(db: "Session", source: "Source") -> int:
    """(Re)build the passage index for one source."""
    from ..models import OntologySection, SourceDocument

    section = db.get(OntologySection, source.section_id).key if source.section_id else None
    docs = db.query(SourceDocument).filter(SourceDocument.source_id == source.id).all()
    terms = _concept_terms(db)
    with _lock:
        delete_source(source.id)
        n = _upsert(collection_name(), _doc_points(source, section, docs, terms))
    meta = dict(source.config or {})
    meta["rag"] = {"chunks": n, "model": MODEL, "collection": collection_name()}
    source.config = meta
    return n


# --------------------------------------------------------------------------- #
# Indexing: concepts
# --------------------------------------------------------------------------- #
def concept_text(name: str, definition: str | None, synonyms: list[str] | None) -> str:
    spaced = re.sub(r"(?<!^)(?=[A-Z])", " ", name)
    syn = f" (also: {', '.join(synonyms)})" if synonyms else ""
    return f"{spaced}{syn}: {definition or ''}".strip().rstrip(":")


def index_concept(c: "OntologyConcept") -> None:
    point = _Point(
        id=str(uuid.uuid5(_NS, f"concept:{c.id}")),
        text=concept_text(c.name, c.definition, c.synonyms),
        payload={
            "concept_id": c.id,
            "name": c.name,
            "kind": c.kind,
            "section": c.section.key if c.section else None,
            "status": c.status,
            "definition": c.definition,
            "synonyms": list(c.synonyms or []),
        },
    )
    point.payload["text"] = point.text
    with _lock:
        _upsert(concept_collection(), [point])


def delete_concept(concept_id: str) -> None:
    from qdrant_client.http import models as qm

    with _lock:
        _get_client().delete(
            concept_collection(),
            points_selector=qm.PointIdsList(points=[str(uuid.uuid5(_NS, f"concept:{concept_id}"))]),
        )


def reindex_concepts(db: "Session") -> int:
    from qdrant_client.http import models as qm

    from ..models import OntologyConcept

    concepts = db.query(OntologyConcept).all()
    with _lock:
        client = _get_client()
        client.delete(concept_collection(), points_selector=qm.FilterSelector(filter=qm.Filter()))
        for c in concepts:
            index_concept(c)
    return len(concepts)


def sync_concept(db: "Session", concept_id: str) -> None:
    """Best-effort: keep the concept index in step after an edit or delete."""
    from ..models import OntologyConcept

    if not ENABLED:
        return
    try:
        c = db.get(OntologyConcept, concept_id)
        if c is None:
            delete_concept(concept_id)
        else:
            index_concept(c)
    except Exception as e:  # noqa: BLE001
        log.warning("Concept index update failed for %s: %s", concept_id, e)


@dataclass
class ConceptMatch:
    concept_id: str
    name: str
    section: str | None
    kind: str
    score: float
    definition: str | None

    def as_dict(self) -> dict:
        return {
            "concept_id": self.concept_id,
            "name": self.name,
            "section": self.section,
            "kind": self.kind,
            "score": round(self.score, 3),
            "definition": self.definition,
        }


def similar_concepts(text: str, *, k: int = 5, min_score: float = 0.6) -> list[ConceptMatch]:
    if not ENABLED or not (text or "").strip():
        return []
    client = _get_client()
    vec = embed([text], query=True)[0]
    res = client.query_points(concept_collection(), query=vec, limit=k, with_payload=True).points
    return [
        ConceptMatch(
            concept_id=p.payload.get("concept_id"),
            name=p.payload.get("name"),
            section=p.payload.get("section"),
            kind=p.payload.get("kind"),
            score=float(p.score),
            definition=p.payload.get("definition"),
        )
        for p in res
        if p.score >= min_score and p.payload
    ]


# --------------------------------------------------------------------------- #
# Retrieval / exploration
# --------------------------------------------------------------------------- #
@dataclass
class Hit:
    id: str
    score: float
    text: str
    payload: dict

    def as_dict(self) -> dict:
        return {"id": self.id, "score": round(self.score, 4), "text": self.text, **{
            k: v for k, v in self.payload.items() if k != "text"
        }}


def search(
    query: str,
    *,
    section: str | None = None,
    source_id: str | None = None,
    concept: str | None = None,
    k: int = 8,
    min_score: float | None = None,
    exclude_source_ids: list[str] | None = None,
) -> list[Hit]:
    from . import observability as obs

    query = (query or "").strip()
    if not query:
        return []
    floor = MIN_SCORE if min_score is None else min_score
    with obs.span("rag.search", "RETRIEVER", section=section, k=k, min_score=floor) as span:
        span.set_inputs({"query": query})
        client = _get_client()
        vec = embed([query], query=True)[0]
        res = client.query_points(
            collection_name(),
            query=vec,
            query_filter=_filter(section=section, source_id=source_id, concept=concept, exclude_source_ids=exclude_source_ids),
            limit=k,
            with_payload=True,
        ).points
        hits = [
            Hit(id=str(p.id), score=float(p.score), text=(p.payload or {}).get("text", ""), payload=p.payload or {})
            for p in res
            if p.score >= floor
        ]
        span.set_outputs(
            [
                {"id": h.id, "page_content": h.text, "metadata": {"score": round(h.score, 4), "source": h.payload.get("source_name")}}
                for h in hits
            ]
        )
    return hits


def browse(
    *,
    section: str | None = None,
    source_id: str | None = None,
    concept: str | None = None,
    limit: int = 50,
    offset: str | None = None,
) -> tuple[list[Hit], str | None]:
    client = _get_client()
    pts, nxt = client.scroll(
        collection_name(),
        scroll_filter=_filter(section=section, source_id=source_id, concept=concept),
        limit=limit,
        offset=offset,
        with_payload=True,
        with_vectors=False,
    )
    hits = [Hit(id=str(p.id), score=1.0, text=(p.payload or {}).get("text", ""), payload=p.payload or {}) for p in pts]
    return hits, (str(nxt) if nxt is not None else None)


def count(**filters) -> int:  # noqa: ANN003
    return int(_get_client().count(collection_name(), count_filter=_filter(**filters), exact=True).count)


def status() -> dict:
    info = {
        "enabled": ENABLED,
        "backend": "qdrant-server" if QDRANT_URL else "qdrant-embedded",
        "location": QDRANT_URL or QDRANT_PATH,
        "embedding_provider": PROVIDER,
        "embedding_model": MODEL,
        "collection": collection_name(),
        "min_score": MIN_SCORE,
        "chunk_chars": CHUNK_CHARS,
        "ready": False,
        "error": None,
        "total_chunks": 0,
        "total_concepts": 0,
    }
    if not ENABLED:
        return info
    try:
        client = _get_client()
        info["total_chunks"] = count()
        info["total_concepts"] = int(client.count(concept_collection(), exact=True).count)
        info["ready"] = True
    except Exception as e:  # noqa: BLE001
        info["error"] = str(e)
    return info
