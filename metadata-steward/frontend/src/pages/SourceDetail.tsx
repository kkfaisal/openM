// One source: what was read, what the agents did, and what they suggested.
import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ChevronDown, ChevronRight, FileText, RefreshCw, Trash2 } from "lucide-react";
import { api, type SourceDetail as Detail, type SourceDocument } from "../api";
import { apiMessage, ontologyApi, type OntSection } from "../ontologyApi";
import { useToast } from "../components/Toast";
import { refreshNav } from "../components/Layout";
import { EmptyState, Loading } from "../components/ui";
import { fmtDate, relTime } from "../lib/format";
import { KIND_META, StatusPill } from "./Sources";

const EXTRACTOR_LABEL: Record<string, string> = {
  llm: "Language model",
  heuristic: "Sentence patterns (no language model)",
  glossary: "Glossary import",
};

export default function SourceDetail() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const toast = useToast();
  const [s, setS] = useState<Detail | null>(null);
  const [docs, setDocs] = useState<SourceDocument[] | null>(null);
  const [showDocs, setShowDocs] = useState(false);
  const [sections, setSections] = useState<OntSection[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api
      .source(id)
      .then(setS)
      .catch((e) => setError(apiMessage(e)));
  }, [id]);

  useEffect(() => {
    load();
    ontologyApi.sections().then(setSections).catch(() => {});
  }, [load]);

  useEffect(() => {
    if (!s || !["PENDING", "PROCESSING", "INGESTED"].includes(s.status)) return;
    const t = window.setTimeout(() => {
      load();
      refreshNav();
    }, 1500);
    return () => window.clearTimeout(t);
  }, [s, load]);

  useEffect(() => {
    if (showDocs && !docs) api.sourceDocuments(id).then(setDocs).catch(() => setDocs([]));
  }, [showDocs, docs, id]);

  if (error) return <EmptyState text={error} />;
  if (!s) return <Loading />;
  const source = s;
  const meta = KIND_META[source.kind] ?? { label: source.kind, icon: FileText };
  const run = source.runs[0];
  const pending = source.proposals_by_status.PENDING ?? 0;

  async function reprocess() {
    try {
      setS(await api.processSource(source.id).then(() => api.source(source.id)));
      toast("info", "Reading again", "New suggestions will appear in Review; anything already decided won't be repeated.");
    } catch (e) {
      toast("error", "Couldn't start", apiMessage(e));
    }
  }

  async function sync() {
    try {
      await api.syncSource(source.id);
      load();
      toast("info", "Checking for new messages");
    } catch (e) {
      toast("error", "Couldn't sync", apiMessage(e));
    }
  }

  async function setSection(key: string) {
    try {
      await api.updateSource(source.id, { section: key });
      load();
    } catch (e) {
      toast("error", "Couldn't update", apiMessage(e));
    }
  }

  async function remove() {
    if (!window.confirm(`Remove "${source.name}"? Its pending suggestions go too; approved concepts stay.`)) return;
    try {
      await api.deleteSource(source.id);
      toast("success", "Source removed", source.name);
      refreshNav();
      nav("/sources");
    } catch (e) {
      toast("error", "Couldn't remove", apiMessage(e));
    }
  }

  return (
    <div className="onto-page">
      <div className="card">
        <div className="onto-crumbs">
          <Link to="/sources">Sources</Link> / <span>{source.name}</span>
        </div>
        <div className="onto-title-row">
          <h2>
            <meta.icon size={20} /> {source.name} <StatusPill s={source} />
          </h2>
          <div className="onto-actions">
            {pending > 0 && (
              <Link className="btn btn-primary btn-sm" to={`/review?source=${source.id}`}>
                Review {pending} suggestion{pending === 1 ? "" : "s"}
              </Link>
            )}
            {source.connection === "api" && (
              <button className="btn btn-sm" onClick={sync}>
                <RefreshCw size={14} /> Check for new messages
              </button>
            )}
            <button className="btn btn-sm" onClick={reprocess}>
              <RefreshCw size={14} /> Read again
            </button>
            <button className="btn btn-ghost btn-sm" onClick={remove} aria-label="Remove source">
              <Trash2 size={14} />
            </button>
          </div>
        </div>
        <div className="onto-meta">
          <span>{meta.label}</span>
          <span>
            {source.document_count} part{source.document_count === 1 ? "" : "s"}
            {source.chunks != null ? ` · ${source.chunks} searchable passages` : ""}
          </span>
          {source.extractor && <span>Read by: {EXTRACTOR_LABEL[source.extractor] ?? source.extractor}</span>}
          <span>Added {relTime(source.created_at)}</span>
          {source.last_processed_at && <span>Last read {relTime(source.last_processed_at)}</span>}
          <span>
            New concepts go to{" "}
            <select className="select src-inline-select" value={source.section ?? ""} onChange={(e) => setSection(e.target.value)}>
              <option value="">agents decide</option>
              {sections.map((x) => (
                <option key={x.key} value={x.key}>
                  {x.name}
                </option>
              ))}
            </select>
          </span>
        </div>
        {source.status === "ERROR" && source.error && <div className="onto-error" style={{ marginTop: 12 }}>{source.error}</div>}
      </div>

      <div className="onto-concept-grid">
        <div className="onto-col">
          <div className="card">
            <div className="card-header">
              <div>
                <div className="card-title">What the agents did</div>
                <div className="card-sub">{run ? `Run started ${fmtDate(run.started_at)}` : "Waiting to start"}</div>
              </div>
            </div>
            {run ? (
              <ol className="src-steps">
                {run.steps.map((st, i) => (
                  <li key={i} className={`src-step src-step-${st.step}`}>
                    <span className="src-step-name">{st.step}</span>
                    <span>{st.detail}</span>
                  </li>
                ))}
                {run.steps.length === 0 && <li className="muted">Working…</li>}
              </ol>
            ) : (
              <p className="muted onto-small">Nothing yet.</p>
            )}
          </div>

          <div className="card">
            <button className="src-docs-toggle" onClick={() => setShowDocs(!showDocs)}>
              {showDocs ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
              <span className="card-title">What was read</span>
              <span className="muted onto-small">{source.document_count} part(s)</span>
            </button>
            {showDocs &&
              (!docs ? (
                <Loading />
              ) : docs.length === 0 ? (
                <p className="muted onto-small">No content.</p>
              ) : (
                <div className="src-docs">
                  {docs.map((d) => (
                    <div key={d.id} className="src-doc">
                      <div className="muted onto-small">
                        {[d.author, d.channel, d.ts ? fmtDate(d.ts) : null].filter(Boolean).join(" · ") || d.kind}
                      </div>
                      <div className="src-doc-text">{d.content}</div>
                    </div>
                  ))}
                </div>
              ))}
          </div>
        </div>

        <div className="onto-col">
          <div className="card">
            <div className="card-title">Suggestions</div>
            <div className="src-counts">
              {(["PENDING", "APPROVED", "REJECTED", "SUPERSEDED"] as const).map((k) => (
                <div key={k}>
                  <b>{source.proposals_by_status[k] ?? 0}</b>
                  <span className="muted">{k === "PENDING" ? "to review" : k.toLowerCase()}</span>
                </div>
              ))}
            </div>
            {pending > 0 ? (
              <Link className="btn btn-primary btn-sm" to={`/review?source=${source.id}`}>
                Open in Review
              </Link>
            ) : (
              <p className="muted onto-small">
                {source.status === "PROCESSED"
                  ? "Nothing waiting. Concepts this source confirmed got it added as evidence."
                  : "Suggestions appear here once the source is read."}
              </p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
