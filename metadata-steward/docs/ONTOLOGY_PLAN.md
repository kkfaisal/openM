# MetaLens → Organisation Ontology: build plan

Status: agreed direction (2026-12-11). Supersedes the "metadata steward" scope.

## 1. Product in one paragraph

MetaLens builds and maintains **one ontology for the whole organisation**, split into
**sections** (Core, Sales, Finance, HR, …). Agents read many **sources** — OpenMetadata is
just one connector alongside documents, meeting recordings, glossaries and direct human
modelling — and propose concepts, relationships and definitions with evidence. Proposals
are **reconciled** against what already exists (merge, synonym, new, conflict), reviewed by
section stewards, and published as versioned **Apache Ossie** documents. Anyone in the
organisation can **browse, search and ask** the ontology; agents can query it via API/MCP.

## 2. Decisions (finalised)

| Topic | Decision |
|---|---|
| Output standard | Apache Ossie, pinned to `0.3.0.dev0` (draft). Ossie is an **export/import format behind an adapter**; our internal model is the source of truth. Official JSON Schemas vendored and used for validation. |
| Scope | Ontology is primary. Data mappings (Ossie semantic model + mapping docs) only where a data source backs a concept. |
| Storage | PostgreSQL (SQLite in dev) with graph-shaped tables. No graph DB. Qdrant for semantic search over concepts + source passages. |
| Sections | Humans define top-level sections; agents suggest where new concepts belong. Sections reuse each other's concepts by reference (dependencies are derived, not declared). Ossie has no import construct between ontology documents, so borrowed concepts are exported as reference stubs annotated `imported_from`. Shared `Core` section seeded. |
| Access | Everyone can view all sections. Editing/approval restricted to section stewards. A `visibility` flag exists on sections for later restriction. |
| v1 sources | OpenMetadata, documents, audio/meetings, glossary CSV, manual modelling. Confluence/SharePoint later. |
| Querying | Browse (graph + concept pages), search, natural-language Ask, REST API + MCP. No SPARQL/Cypher in v1. |
| Repository | This repo, new branch `feat/ontology` off `feat/production-readiness`. |

## 3. Internal data model (new)

```
Section            id, key, name, description, prefix, iri_base, visibility, stewards[], status
Concept            id, section_id,  (name unique org-wide, case-insensitive)
                    name, kind(ENTITY|VALUE), definition, synonyms[], ai_context,
                   identify_by[], iri, status(DRAFT|APPROVED|DEPRECATED), created_by, updated_at
ConceptParent      concept_id → parent_concept_id            (Ossie `extends`)
Relation           id, section_id, subject_concept_id, name, roles[{concept_id, name}],
                   multiplicity(ManyToOne|OneToOne), verbalizations[], definition, status
OntologyEvidence   target(concept|relation|proposal), source_kind(document|fact|table|column|
                   meeting|manual), source_ref, quote, location, score
Proposal           id, kind(NEW_CONCEPT|MERGE|ADD_SYNONYM|NEW_RELATION|EDIT_DEFINITION|
                   MOVE_SECTION|NEW_SUBTYPE|CONFLICT), section_id, target_ids, payload JSON,
                   confidence, status, agent_run_id, trace_id, decided_by, decided_at
DataMapping        concept_id, tool_dataset_id, dataset, expression / link mapping JSON
SectionRelease     section_id, version, ossie_yaml, mapping_yaml, changelog, published_by/at
```

Reused as-is: `MetadataTool`, `ToolDataset`, `MetadataSource`, `SourceDocument`, `ExtractedFact`,
`AuditEvent`, `AgentRun`, `Policy`, `SystemSetting`.
Retired at the end: `Catalog*` page-level features, `Finding`, `Recommendation`, `HealthSnapshot`
(the OpenMetadata connector keeps its table sync internally).

## 4. Pipeline

```
Source ─► Extract agent ─► Candidates (+evidence) ─► Reconcile agent ─► Proposals
                                                     (vector match on      │
                                                      Qdrant concept index  ▼
                                                      + LLM judge)    confidence + policy
                                                                           │
                                     re-index ◄─ apply to ontology ◄─ steward review
```

- **Extract**: per source type. Documents/audio → terms, definitions, "X has/places/owns Y"
  statements. Glossary CSV → concepts directly. OpenMetadata → entity concepts from tables,
  value types from typed columns, relations from FKs, plus `DataMapping`s.
- **Reconcile**: nearest existing concepts by embedding (name + definition + synonyms), then an
  LLM decides new / merge / synonym / conflict, citing evidence.
- **Review**: existing approval inbox, reworked for proposal kinds; keyboard flow kept.
- **Publish**: per-section release → Ossie ontology YAML (+ semantic model and mapping YAML if
  mapped), validated against vendored schemas; downloadable and committable to git.

## 5. Screens

| Screen | Purpose |
|---|---|
| Home | Ontology at a glance: sections, concept counts, review queue, recent changes |
| Explorer | Interactive graph, filter by section/kind, click-through to concepts |
| Concept page | Definition, relations as sentences, synonyms, parents/children, evidence, data mappings, history |
| Sections | List/detail, stewards, dependencies, releases + Ossie export |
| Review | Proposal inbox (new/merge/synonym/conflict) with evidence and diffs |
| Ask & Search | Natural-language Q&A grounded in ontology graph + source passages |
| Sources | Connectors (OpenMetadata, documents, audio, glossary) and their extraction runs |
| Quality | MLflow: extraction/reconciliation evals, acceptance, calibration |
| Activity / Settings | Audit trail, LLM and policy settings |

## 6. Build phases

| Phase | Delivers | Done when |
|---|---|---|
| **0 Foundations** ✅ | Branch, data model + migrations, Ossie adapter (export, import, validate against vendored schemas), sections CRUD, manual concept/relation editing, concept page, Core section seed | A hand-built section exports to Ossie YAML that passes official schema validation |
| **1 Text sources** ✅ | Extract agents for documents, audio, glossary CSV; Qdrant concept index; Reconcile agent; Review inbox for proposals | Uploading the ecommerce data dictionary produces reviewable proposals that merge rather than duplicate |
| **2 OpenMetadata connector** | Table/column/FK → concept proposals + `DataMapping`s; semantic-model + mapping export | Ecommerce DB yields Customer/Order/Product with mappings, validated as Ossie |
| **3 View & query** | Graph explorer, search, Ask (graph + RAG), REST API, MCP server | A user can answer "what is X / how is X related to Y / where does X live" in the UI and via MCP |
| **4 Releases & quality** | Section versioning, release diffs, git export; golden ontology for ecommerce; MLflow evals for extraction + reconciliation | Eval runs logged in MLflow with precision/recall on concepts and relations |
| **5 Cleanup** ✅ (pulled into Phase 1) | Remove catalog-centric pages/models, update README, docker-compose, demo seed | App reads as an ontology product end-to-end |

## 7. Phase 0 notes (done 2026-12-11)

- Code: `backend/app/services/ontology.py` (rules + history), `backend/app/ossie/adapter.py`
  (export/import/validate), `backend/app/api/ontology.py`, pinned schemas in
  `backend/app/ossie/schemas/` (see `PINNED.md`), tests in `backend/tests/test_ontology.py`.
- UI: `/ontology` (sections, search, recent changes), `/ontology/sections/:key` (concepts,
  relations, validate & export, history), `/ontology/concepts/:name` (definition, relations as
  sentences, hierarchy, evidence notes, history).
- Spec facts learned while building: root-level `requires` is a list of SQL constraint
  expressions (not imports); concepts have no `ai_context` (synonyms/status go in
  `annotations.metalens`); relationship `verbalizes` is required; multiplicity is only
  `ManyToOne | OneToOne`.

## 8. Phase 1 notes (done 2026-12-11)

- All metadata-steward code (findings, recommendations, catalog, policies, quality, scans,
  evals, demo ecommerce DB) was removed. The app is ontology-only. OpenMetadata returns in
  Phase 2 as a source connector (old client code is in git history at `d86b4b4`).
- Pipeline (`services/sources.py`): ingest → index passages in Qdrant → extract
  (`services/extraction.py`: glossary rows, LLM, or sentence-pattern fallback) → reconcile
  (`services/proposals.py`) → proposals. Reconciliation runs one source at a time.
- Reconcile rules: exact name/synonym match → evidence (+ synonym/definition/parent
  proposals); vector similarity ≥ 0.93 → synonym proposal; else new-concept proposal with
  similar concepts listed. Relations depend on the concept proposals they need; a concept
  only mentioned in a relation becomes a low-confidence placeholder that a later definition
  fills in. Rejections are remembered by fingerprint and never re-proposed.
- Approving applies dependencies first; rejecting cascades to dependants. Every decision is
  logged to MLflow as human feedback when tracing is on.
- UI: `/` ontology home, `/review` inbox (J/K/A/E/R keys, bulk approve ≥ 85%), `/sources`
  (upload, paste, Slack/Teams, webhook), `/ask` (Ask + search), Activity, Settings.
- Without an OpenAI key, documents only yield what sentence patterns catch ("A X is…",
  "Each X belongs to one Y", "X, also called Y"). Glossaries work fully.

## 9. Risks

- **Draft spec** (`0.3.0.dev0`, mapping docs not yet supported by converters) → adapter layer, pinned schemas, upgrade as a single module.
- **Spec gaps**: no many-to-many relationships in the semantic model (model as bridge concepts); no synonyms construct in the ontology (store in `ai_context` / `annotations` on export).
- **LLM drift** (duplicate concepts, over-specific subtypes) → reconcile step, steward review, golden-set evals from Phase 4.
