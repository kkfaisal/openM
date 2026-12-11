# MetaLens — organisation ontology

MetaLens builds and maintains **one shared ontology for the whole organisation**: the
concepts people use (Customer, Contract, Shipment…), what they mean, and how they relate.

Agents read the places where that knowledge already lives — glossaries, policy and
process documents, meeting recordings, Slack and Teams channels — and **suggest**
concepts and relations. People review the suggestions. Approved knowledge is organised
into **sections** (Core, Sales, Finance…) and each section is published as an
[Apache Ossie](https://github.com/apache/ossie) ontology document.

```
Source (upload · paste · Slack/Teams · webhook)
  → read & index passages (Qdrant)
  → extract candidate concepts and relations (glossary rows · LLM · sentence patterns)
  → reconcile with the ontology (match names, synonyms, similar meaning; never re-suggest rejected ideas)
  → Review inbox (approve · edit · reject)
  → Ontology sections → Apache Ossie 0.3 YAML/JSON (validated against the official schema)
```

**Agents suggest. People decide.** Every change keeps its evidence and history.

## Screens

| Screen | What it's for |
|---|---|
| **Ontology** (`/`) | Sections, search, recent changes |
| **Section** | Concepts, relations (as sentences), validate & export Ossie, history |
| **Concept** | Definition, synonyms, hierarchy, relations, evidence passages, history |
| **Review** | Agent suggestions with source quotes, similar existing concepts and dependencies. Keys: `J`/`K` move, `A` approve, `E` edit, `R` reject; bulk-approve high-confidence |
| **Sources** | Add sources and watch them being read |
| **Ask & search** | Questions answered from the ontology plus source passages, with citations |
| **Activity / Settings** | Audit trail; OpenAI key |

## Run locally

```bash
cd backend
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --port 8001 --reload
```

```bash
cd frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

Open http://127.0.0.1:5173. API docs are at http://127.0.0.1:8001/docs.

On first start the **Core** section is created (plus a few starter concepts when
`BOOTSTRAP_DEMO_DATA=true`). Try uploading a glossary CSV with `Term`, `Definition`,
`Synonyms`, `Broader term` and `Type` columns, then open **Review**.

### Language model

Set an OpenAI key in **Settings** (or `OPENAI_API_KEY`) for real extraction from
documents, transcription of recordings, and written answers in Ask. Without a key:

- glossary CSV/Excel imports work fully;
- documents only yield what simple sentence patterns catch ("A Shipment is…",
  "Each Shipment belongs to one Sales Order", "Invoice, also called a bill");
- Ask shows the most relevant passages instead of a written answer.

### Tests

```bash
cd backend && .venv/bin/python -m pytest tests -q
```

## Architecture

- **Backend** — FastAPI + SQLAlchemy (SQLite locally, Postgres in compose).
  - `services/ontology.py` — sections, concepts, relations, rules, history
  - `ossie/adapter.py` — Ossie export / import / schema validation (schemas pinned in `ossie/schemas/`)
  - `services/sources.py` — source ingestion and the processing pipeline
  - `services/extraction.py` — glossary, LLM and fallback extractors
  - `services/proposals.py` — reconciliation, approve/reject, dependencies
  - `services/rag.py` — Qdrant + fastembed: passage search and concept similarity
  - `services/observability.py` — MLflow tracing of agent runs and human decisions
- **Frontend** — React + TypeScript + Vite.

Production-style stack: `docker compose up` (backend, frontend, Postgres, Qdrant, MLflow).

## Roadmap

See [docs/ONTOLOGY_PLAN.md](docs/ONTOLOGY_PLAN.md). Next: OpenMetadata as a source
(tables and columns → concepts, plus Ossie semantic-model and mapping documents), then
a graph explorer, MCP server, section releases and extraction evals.
