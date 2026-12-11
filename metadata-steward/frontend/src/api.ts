// Typed client for sources, the review inbox, knowledge search, settings and audit.
import { json, request, type ConceptBrief } from "./ontologyApi";

export type SourceStatus = "PENDING" | "INGESTED" | "PROCESSING" | "PROCESSED" | "ERROR";

export interface Source {
  id: string;
  name: string;
  kind: string;
  connection: "upload" | "api" | "webhook" | "paste";
  section: string | null;
  section_name: string | null;
  status: SourceStatus;
  config: Record<string, unknown>;
  chunks: number | null;
  document_count: number;
  proposal_count: number;
  pending_proposals: number;
  extractor: "llm" | "heuristic" | "glossary" | null;
  error: string | null;
  schedule_enabled: boolean;
  interval_minutes: number;
  last_sync_at: string | null;
  next_sync_at: string | null;
  last_processed_at: string | null;
  created_at: string | null;
}

export interface SourceRun {
  id: string;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  steps: { step: string; detail: string; at: string }[];
  result: Record<string, number>;
  trace_id: string | null;
}

export interface SourceDetail extends Source {
  runs: SourceRun[];
  proposals_by_status: Record<string, number>;
}

export interface SourceDocument {
  id: string;
  kind: string;
  author: string | null;
  channel: string | null;
  ts: string | null;
  content: string;
  processed: boolean;
}

export interface PipelineStatus {
  llm: { provider: string; is_llm: boolean; model: string | null; configured: boolean };
  search: KnowledgeStatus;
}

export type ProposalKind = "NEW_CONCEPT" | "ADD_SYNONYM" | "EDIT_DEFINITION" | "SET_PARENT" | "NEW_RELATION";

export interface Proposal {
  id: string;
  kind: ProposalKind;
  status: "PENDING" | "APPROVED" | "REJECTED" | "SUPERSEDED";
  title: string;
  payload: Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
  confidence: number;
  rationale: string | null;
  similar: { concept_id: string; name: string; section: string | null; kind: string; score: number; definition: string | null }[];
  section: string | null;
  section_name: string | null;
  section_color: string | null;
  source_id: string | null;
  source_name: string | null;
  extractor: string | null;
  depends_on: { id: string; title: string; status: string }[];
  evidence: { id: string; quote: string | null; source_id: string | null; source_name: string | null; location: string | null; created_by: string }[];
  target: ConceptBrief | null;
  trace_id: string | null;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string | null;
  applied_ref: string | null;
  created_at: string | null;
}

export interface ProposalCounts {
  pending: number;
  by_status: Record<string, number>;
  by_kind: Record<string, number>;
  by_section: Record<string, number>;
}

export interface KnowledgeStatus {
  enabled: boolean;
  backend: string;
  location: string;
  embedding_provider: string;
  embedding_model: string;
  ready: boolean;
  error: string | null;
  total_chunks: number;
  total_concepts: number;
}

export interface Passage {
  id?: string;
  score?: number;
  text: string;
  label?: string;
  kind?: string;
  concept?: string;
  section?: string | null;
  source_id?: string;
  source_name?: string;
  author?: string | null;
  channel?: string | null;
  ts?: string | null;
  concepts?: string[];
}

export interface ConceptMatch {
  concept_id: string;
  name: string;
  section: string | null;
  kind: string;
  score: number;
  definition: string | null;
}

export interface AuditEvent {
  id: string;
  actor_type: string;
  actor: string;
  action: string;
  entity: string | null;
  detail: string | null;
  timestamp: string | null;
}

export interface Setting {
  key: string;
  value: Record<string, unknown>;
}

const q = (params: Record<string, string | number | null | undefined>) => {
  const s = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== "") s.set(k, String(v));
  const str = s.toString();
  return str ? `?${str}` : "";
};

export const api = {
  // sources
  pipelineStatus: () => request<PipelineStatus>("/sources/status"),
  sources: () => request<Source[]>("/sources"),
  source: (id: string) => request<SourceDetail>(`/sources/${id}`),
  sourceDocuments: (id: string) => request<SourceDocument[]>(`/sources/${id}/documents`),
  uploadSource: (file: File, name: string, section: string | null) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("name", name);
    fd.append("section", section ?? "");
    return request<Source>("/sources/upload", { method: "POST", body: fd });
  },
  pasteSource: (name: string, text: string, section: string | null) =>
    request<Source>("/sources/text", json("POST", { name, text, section })),
  connectSource: (body: { name: string; kind: string; config: Record<string, string>; section: string | null; schedule_enabled: boolean; interval_minutes: number }) =>
    request<Source>("/sources/connect", json("POST", body)),
  processSource: (id: string) => request<Source>(`/sources/${id}/process`, { method: "POST" }),
  syncSource: (id: string) => request<Source>(`/sources/${id}/sync`, { method: "POST" }),
  updateSource: (id: string, body: { name?: string; section?: string; schedule_enabled?: boolean; interval_minutes?: number }) =>
    request<Source>(`/sources/${id}`, json("PUT", body)),
  deleteSource: (id: string) => request<void>(`/sources/${id}`, { method: "DELETE" }),

  // review
  proposals: (params: { status?: string; section?: string; source?: string; kind?: string } = {}) =>
    request<Proposal[]>(`/proposals${q(params)}`),
  proposalCounts: () => request<ProposalCounts>("/proposals/counts"),
  approve: (id: string, body: { edits?: Record<string, unknown>; section?: string; note?: string } = {}) =>
    request<{ decided: Proposal[] }>(`/proposals/${id}/approve`, json("POST", body)),
  reject: (id: string, note?: string) => request<{ decided: Proposal[] }>(`/proposals/${id}/reject`, json("POST", { note })),
  bulk: (body: { ids?: string[]; min_confidence?: number; action: "approve" | "reject" }) =>
    request<{ decided: number; failed: { id: string; title: string; error: string }[] }>("/proposals/bulk", json("POST", body)),

  // knowledge
  knowledgeStatus: () => request<KnowledgeStatus>("/knowledge/status"),
  search: (query: string, params: { section?: string; source_id?: string; concept?: string } = {}) =>
    request<{ passages: Passage[]; concepts: ConceptMatch[] }>(`/knowledge/search${q({ q: query, ...params })}`),
  chunks: (params: { section?: string; source_id?: string; concept?: string; offset?: string } = {}) =>
    request<{ items: Passage[]; next: string | null }>(`/knowledge/chunks${q(params)}`),
  ask: (question: string, section?: string) =>
    request<{ answer: string; provider: string; passages: Passage[] }>("/knowledge/ask", json("POST", { question, section })),
  reindex: () => request<{ sources: number; chunks: number; concepts: number }>("/knowledge/reindex", { method: "POST" }),

  // platform
  settings: () => request<Setting[]>("/settings"),
  saveOpenAIKey: (apiKey: string) => request<Setting>("/settings/openai_api_key", json("POST", { api_key: apiKey })),
  audit: () => request<AuditEvent[]>("/audit"),
};
