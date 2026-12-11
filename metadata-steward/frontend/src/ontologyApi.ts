// Typed client for the organisation ontology API (/api/ontology).

export type ConceptKind = "ENTITY" | "VALUE";
export type OntStatus = "DRAFT" | "APPROVED" | "DEPRECATED";
export type Multiplicity = "ManyToOne" | "OneToOne";

export interface OntSection {
  id: string;
  key: string;
  name: string;
  description: string | null;
  prefix: string | null;
  iri_base: string | null;
  visibility: "ORG" | "RESTRICTED";
  stewards: string[];
  color: string | null;
  position: number;
  entities: number;
  values: number;
  relation_count: number;
  draft: number;
  depends_on: string[];
  updated_at: string | null;
}

export interface ConceptBrief {
  id: string;
  name: string;
  kind: ConceptKind;
  status: OntStatus;
  section: string;
  section_name: string;
  definition: string | null;
  synonyms: string[];
}

export interface RoleOut {
  concept: string | null;
  concept_id: string | null;
  section: string | null;
  builtin: boolean;
  name: string | null;
}

export interface RelationOut {
  id: string;
  name: string;
  subject: string | null;
  subject_id: string;
  subject_section: string | null;
  roles: RoleOut[];
  multiplicity: Multiplicity | null;
  verbalizations: string[];
  description: string | null;
  iri: string | null;
  status: OntStatus;
  identifying: boolean;
  updated_at: string | null;
}

export interface EvidenceOut {
  id: string;
  source_kind: string;
  source_ref: string | null;
  source_name?: string | null;
  quote: string | null;
  location: string | null;
  score: number | null;
  created_by: string;
  created_at: string | null;
}

export interface ConceptDetail extends ConceptBrief {
  builtin_base: string | null;
  value_root: string | null;
  identify_by: string[];
  iri: string | null;
  annotations: Record<string, unknown>;
  created_by: string;
  created_at: string | null;
  updated_at: string | null;
  parents: ConceptBrief[];
  children: ConceptBrief[];
  relations: RelationOut[];
  incoming: RelationOut[];
  evidence: EvidenceOut[];
}

export interface SectionConcept extends ConceptBrief {
  parents: string[];
  relation_count: number;
  updated_at: string | null;
}

export interface SectionDetail extends OntSection {
  concepts: SectionConcept[];
  relations: RelationOut[];
}

export interface OntChange {
  id: string;
  target_type: "section" | "concept" | "relation";
  target_id: string;
  action: string;
  summary: string | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  actor: string;
  at: string | null;
  section_id: string | null;
  section?: string | null;
}

export interface OntSummary {
  spec_version: string;
  sections: OntSection[];
  totals: { sections: number; entities: number; values: number; relations: number; draft: number };
  recent_changes: OntChange[];
}

export interface ValidationResult {
  spec_version: string;
  valid: boolean;
  schema_valid: boolean;
  schema_errors: { path: string; message: string }[];
  issues: { level: "error" | "warning"; target: string; message: string; concept: string | null }[];
}

export interface ImportResult {
  section: string;
  concepts_created: string[];
  concepts_updated: string[];
  concepts_referenced: string[];
  relations_created: number;
  relations_updated: number;
  skipped: string[];
}

export interface SearchHit extends ConceptBrief {
  matched: string;
  score: number;
}

export interface SectionInput {
  key?: string;
  name?: string;
  description?: string | null;
  prefix?: string | null;
  iri_base?: string | null;
  stewards?: string[];
  color?: string | null;
}

export interface ConceptInput {
  section?: string;
  name?: string;
  kind?: ConceptKind;
  definition?: string | null;
  synonyms?: string[];
  extends?: string[];
  identify_by?: string[];
  iri?: string | null;
  status?: OntStatus;
}

export interface RelationInput {
  name?: string;
  roles?: { concept: string; name?: string | null }[];
  multiplicity?: Multiplicity | null;
  verbalizations?: string[];
  description?: string | null;
  status?: OntStatus;
  identifying?: boolean;
}

/** Error carrying the API's message and any detail lines. */
export class ApiError extends Error {
  details: string[];
  status: number;
  constructor(status: number, message: string, details: string[] = []) {
    super(message);
    this.status = status;
    this.details = details;
  }
}

export interface GraphNode {
  id: string;
  name: string;
  kind: ConceptKind;
  status: OntStatus;
  definition: string | null;
  synonyms: string[];
  base: string | null;
  section: string | null;
  section_name: string | null;
  color: string | null;
  external: boolean;
  focus: boolean;
  degree: number;
  attributes: { name: string; type: string | null; sentence: string | null; identifying?: boolean }[];
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  type: "relation" | "extends";
  label: string;
  relation_id?: string;
  sentence?: string | null;
  multiplicity?: string | null;
  identifying?: boolean;
  status?: OntStatus;
}

export interface GraphData {
  nodes: GraphNode[];
  edges: GraphEdge[];
  truncated: boolean;
}

const BASE = "/api/ontology";

/** Fetch `/api${path}`, raising ApiError with the server's message on failure. */
export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const isForm = typeof FormData !== "undefined" && init?.body instanceof FormData;
  const res = await fetch(`/api${path}`, {
    headers: isForm ? undefined : { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`;
    let details: string[] = [];
    try {
      const body = await res.json();
      const d = body?.detail;
      if (typeof d === "string") message = d;
      else if (d?.message) {
        message = d.message;
        details = d.details ?? [];
      } else if (Array.isArray(d)) {
        message = d.map((x: { msg?: string }) => x.msg).filter(Boolean).join("; ") || message;
      }
    } catch {
      /* non-JSON error */
    }
    throw new ApiError(res.status, message, details);
  }
  if (res.status === 204) return undefined as T;
  const type = res.headers.get("content-type") ?? "";
  return (type.includes("json") ? res.json() : res.text()) as Promise<T>;
}

const call = <T,>(path: string, init?: RequestInit) => request<T>(`/ontology${path}`, init);

export const json = (method: string, body: unknown): RequestInit => ({
  method,
  body: JSON.stringify(body),
});

export const ontologyApi = {
  summary: () => call<OntSummary>("/summary"),
  graph: (params: { section?: string; concept?: string; depth?: number; values?: boolean } = {}) => {
    const q = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== "") q.set(k, String(v));
    return call<GraphData>(`/graph?${q}`);
  },
  builtins: () => call<string[]>("/builtins"),
  search: (q: string) => call<SearchHit[]>(`/search?q=${encodeURIComponent(q)}`),

  sections: () => call<OntSection[]>("/sections"),
  section: (key: string) => call<SectionDetail>(`/sections/${encodeURIComponent(key)}`),
  createSection: (body: SectionInput) => call<OntSection>("/sections", json("POST", body)),
  updateSection: (key: string, body: SectionInput) =>
    call<OntSection>(`/sections/${encodeURIComponent(key)}`, json("PUT", body)),
  deleteSection: (key: string) =>
    call<void>(`/sections/${encodeURIComponent(key)}`, { method: "DELETE" }),
  sectionChanges: (key: string) => call<OntChange[]>(`/sections/${encodeURIComponent(key)}/changes`),
  validateSection: (key: string) =>
    call<ValidationResult>(`/sections/${encodeURIComponent(key)}/validate`),
  exportText: (key: string, format: "yaml" | "json" = "yaml") =>
    call<string>(`/sections/${encodeURIComponent(key)}/export?format=${format}&download=false`),
  exportUrl: (key: string, format: "yaml" | "json" = "yaml", approvedOnly = false) =>
    `${BASE}/sections/${encodeURIComponent(key)}/export?format=${format}&approved_only=${approvedOnly}`,
  importSection: (key: string, content: string) =>
    call<ImportResult>(`/sections/${encodeURIComponent(key)}/import`, json("POST", { content })),

  concepts: (section?: string) =>
    call<ConceptBrief[]>(`/concepts${section ? `?section=${encodeURIComponent(section)}` : ""}`),
  concept: (name: string) => call<ConceptDetail>(`/concepts/${encodeURIComponent(name)}`),
  createConcept: (body: ConceptInput) => call<ConceptDetail>("/concepts", json("POST", body)),
  updateConcept: (name: string, body: ConceptInput) =>
    call<ConceptDetail>(`/concepts/${encodeURIComponent(name)}`, json("PUT", body)),
  deleteConcept: (name: string, force = false) =>
    call<void>(`/concepts/${encodeURIComponent(name)}?force=${force}`, { method: "DELETE" }),
  conceptChanges: (name: string) => call<OntChange[]>(`/concepts/${encodeURIComponent(name)}/changes`),
  addEvidence: (name: string, body: { source_kind?: string; source_ref?: string; quote?: string }) =>
    call<ConceptDetail>(`/concepts/${encodeURIComponent(name)}/evidence`, json("POST", body)),

  createRelation: (subject: string, body: RelationInput) =>
    call<RelationOut>(`/concepts/${encodeURIComponent(subject)}/relations`, json("POST", body)),
  updateRelation: (id: string, body: RelationInput) => call<RelationOut>(`/relations/${id}`, json("PUT", body)),
  deleteRelation: (id: string) => call<void>(`/relations/${id}`, { method: "DELETE" }),
};

export function apiMessage(e: unknown): string {
  if (e instanceof ApiError) {
    return e.details.length ? `${e.message} — ${e.details.slice(0, 3).join("; ")}` : e.message;
  }
  return e instanceof Error ? e.message : String(e);
}
