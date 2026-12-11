// One ontology section: its concepts, relations, Ossie export/validation, history.
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { AlertTriangle, CheckCircle2, Download, Pencil, Plus, Trash2, Upload, XCircle } from "lucide-react";
import {
  apiMessage,
  ontologyApi,
  type OntChange,
  type OntSection,
  type GraphData,
  type SectionDetail,
  type ValidationResult,
} from "../ontologyApi";
import {
  ConceptForm,
  ImportForm,
  KindBadge,
  OntStatusBadge,
  SectionDot,
  SectionForm,
  Sentence,
  conceptPath,
  sectionPath,
} from "../components/ontology";
import { useToast } from "../components/Toast";
import OntologyGraph from "../components/OntologyGraph";
import { EmptyState, Loading } from "../components/ui";
import { relTime } from "../lib/format";

type Tab = "concepts" | "relations" | "graph" | "publish" | "history";
type Filter = "all" | "ENTITY" | "VALUE" | "DRAFT";

export default function OntologySection() {
  const { key = "" } = useParams();
  const nav = useNavigate();
  const toast = useToast();
  const [section, setSection] = useState<SectionDetail | null>(null);
  const [sections, setSections] = useState<OntSection[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("concepts");
  const [filter, setFilter] = useState<Filter>("all");
  const [text, setText] = useState("");
  const [modal, setModal] = useState<null | "concept" | "edit" | "import">(null);

  const load = useCallback(() => {
    ontologyApi
      .section(key)
      .then((s) => {
        setSection(s);
        setError(null);
      })
      .catch((e) => setError(apiMessage(e)));
    ontologyApi.sections().then(setSections).catch(() => {});
  }, [key]);

  useEffect(load, [load]);

  const concepts = useMemo(() => {
    if (!section) return [];
    const t = text.trim().toLowerCase();
    return section.concepts.filter((c) => {
      if (filter === "ENTITY" || filter === "VALUE") {
        if (c.kind !== filter) return false;
      } else if (filter === "DRAFT" && c.status !== "DRAFT") return false;
      if (!t) return true;
      return (
        c.name.toLowerCase().includes(t) ||
        c.synonyms.some((s) => s.toLowerCase().includes(t)) ||
        (c.definition ?? "").toLowerCase().includes(t)
      );
    });
  }, [section, filter, text]);

  if (error) return <EmptyState text={error} />;
  if (!section) return <Loading />;

  async function remove() {
    if (!section) return;
    if (!window.confirm(`Delete section "${section.name}" and its ${section.concepts.length} concepts?`)) return;
    try {
      await ontologyApi.deleteSection(section.key);
      toast("success", "Section deleted", section.name);
      nav("/ontology");
    } catch (e) {
      toast("error", "Couldn't delete section", apiMessage(e));
    }
  }

  const counts = {
    all: section.concepts.length,
    ENTITY: section.entities,
    VALUE: section.values,
    DRAFT: section.draft,
  };

  return (
    <div className="onto-page">
      <div className="card onto-section-header" style={{ borderTopColor: section.color ?? undefined }}>
        <div className="onto-crumbs">
          <Link to="/ontology">Ontology</Link> / <span>{section.name}</span>
        </div>
        <div className="onto-title-row">
          <h2>
            <SectionDot color={section.color} /> {section.name}
          </h2>
          <div className="onto-actions">
            <button className="btn btn-primary btn-sm" onClick={() => setModal("concept")}>
              <Plus size={14} /> New concept
            </button>
            <button className="btn btn-sm" onClick={() => setModal("import")}>
              <Upload size={14} /> Import
            </button>
            <button className="btn btn-sm" onClick={() => setModal("edit")}>
              <Pencil size={14} /> Edit
            </button>
            <button className="btn btn-ghost btn-sm" onClick={remove} aria-label="Delete section">
              <Trash2 size={14} />
            </button>
          </div>
        </div>
        {section.description && <p className="muted">{section.description}</p>}
        <div className="onto-meta">
          <span>
            Key <code>{section.key}</code>
          </span>
          <span>Stewards: {section.stewards.length ? section.stewards.join(", ") : "none yet"}</span>
          {section.depends_on.length > 0 && (
            <span>
              Builds on{" "}
              {section.depends_on.map((d, i) => (
                <span key={d}>
                  {i > 0 && ", "}
                  <Link to={sectionPath(d)}>{d}</Link>
                </span>
              ))}
            </span>
          )}
          <span>Updated {relTime(section.updated_at)}</span>
        </div>
      </div>

      <div className="onto-tabs">
        {(
          [
            ["concepts", `Concepts (${section.concepts.length})`],
            ["relations", `Relations (${section.relations.length})`],
            ["graph", "Graph"],
            ["publish", "Validate & export"],
            ["history", "History"],
          ] as [Tab, string][]
        ).map(([t, label]) => (
          <button key={t} className={`onto-tab ${tab === t ? "on" : ""}`} onClick={() => setTab(t)}>
            {label}
          </button>
        ))}
      </div>

      {tab === "concepts" && (
        <div className="card">
          <div className="onto-toolbar">
            <div className="onto-chiprow">
              {(
                [
                  ["all", "All"],
                  ["ENTITY", "Entities"],
                  ["VALUE", "Value types"],
                  ["DRAFT", "Drafts"],
                ] as [Filter, string][]
              ).map(([f, label]) => (
                <button key={f} className={`chip ${filter === f ? "chip-on" : ""}`} onClick={() => setFilter(f)}>
                  {label} <span className="chip-count">{counts[f]}</span>
                </button>
              ))}
            </div>
            <input className="input onto-filter" value={text} onChange={(e) => setText(e.target.value)} placeholder="Filter…" />
          </div>
          {section.concepts.length === 0 ? (
            <div className="onto-empty">
              <p>No concepts in {section.name} yet.</p>
              <p className="muted">Add one by hand or import an Ossie document. Agents will propose concepts from your sources in a later step.</p>
              <button className="btn btn-primary btn-sm" onClick={() => setModal("concept")}>
                <Plus size={14} /> New concept
              </button>
            </div>
          ) : concepts.length === 0 ? (
            <EmptyState text="Nothing matches this filter." />
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Concept</th>
                  <th>Kind</th>
                  <th>Is a</th>
                  <th>Definition</th>
                  <th className="num">Relations</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {concepts.map((c) => (
                  <tr key={c.id} onClick={() => nav(conceptPath(c.name))} className="clickable">
                    <td>
                      <Link to={conceptPath(c.name)} className="onto-concept-link" onClick={(e) => e.stopPropagation()}>
                        {c.name}
                      </Link>
                      {c.synonyms.length > 0 && <div className="muted onto-small">aka {c.synonyms.join(", ")}</div>}
                    </td>
                    <td>
                      <KindBadge kind={c.kind} />
                    </td>
                    <td className="muted">{c.parents.join(", ") || "—"}</td>
                    <td className="onto-def">{c.definition ?? <span className="muted">No definition</span>}</td>
                    <td className="num">{c.relation_count}</td>
                    <td>
                      <OntStatusBadge status={c.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      {tab === "relations" && (
        <div className="card">
          {section.relations.length === 0 ? (
            <EmptyState text="No relations yet. Open a concept to add one." />
          ) : (
            <ul className="onto-rel-list">
              {section.relations.map((r) => (
                <li key={r.id}>
                  <Sentence text={r.verbalizations[0] ?? r.name} />
                  <span className="muted mono onto-small">
                    {r.subject}.{r.name}
                    {r.multiplicity ? ` · ${r.multiplicity}` : ""}
                    {r.identifying ? " · identifier" : ""}
                  </span>
                  <OntStatusBadge status={r.status} />
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {tab === "graph" && <SectionGraph sectionKey={section.key} />}
      {tab === "publish" && <PublishPanel section={section} />}
      {tab === "history" && <HistoryPanel sectionKey={section.key} />}

      {modal === "concept" && (
        <ConceptForm
          sections={sections}
          defaultSection={section.key}
          onClose={() => setModal(null)}
          onSaved={(c) => {
            setModal(null);
            nav(conceptPath(c.name));
          }}
        />
      )}
      {modal === "edit" && (
        <SectionForm
          section={section}
          onClose={() => setModal(null)}
          onSaved={() => {
            setModal(null);
            load();
          }}
        />
      )}
      {modal === "import" && <ImportForm section={section} onClose={() => setModal(null)} onDone={load} />}
    </div>
  );
}

function PublishPanel({ section }: { section: SectionDetail }) {
  const [result, setResult] = useState<ValidationResult | null>(null);
  const [preview, setPreview] = useState<string>("");
  const [format, setFormat] = useState<"yaml" | "json">("yaml");

  useEffect(() => {
    ontologyApi.validateSection(section.key).then(setResult).catch(() => setResult(null));
  }, [section]);
  useEffect(() => {
    ontologyApi.exportText(section.key, format).then(setPreview).catch((e) => setPreview(apiMessage(e)));
  }, [section, format]);

  const errors = result ? [...result.schema_errors.map((e) => ({ level: "error" as const, target: e.path, message: e.message, concept: null })), ...result.issues.filter((i) => i.level === "error")] : [];
  const warnings = result ? result.issues.filter((i) => i.level === "warning") : [];

  return (
    <div className="onto-publish">
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">Validation</div>
            <div className="card-sub">Checked against the official Apache Ossie {result?.spec_version ?? ""} schema and MetaLens quality rules</div>
          </div>
        </div>
        {!result ? (
          <Loading />
        ) : (
          <>
            <div className={`onto-verdict ${result.valid ? "ok" : "bad"}`}>
              {result.valid ? <CheckCircle2 size={18} /> : <XCircle size={18} />}
              {result.valid
                ? `Valid Ossie ontology${warnings.length ? ` with ${warnings.length} suggestion${warnings.length === 1 ? "" : "s"}` : ""}`
                : `${errors.length} problem${errors.length === 1 ? "" : "s"} to fix before publishing`}
            </div>
            <ul className="onto-issues">
              {[...errors, ...warnings].map((i, n) => (
                <li key={n} className={`onto-issue-${i.level}`}>
                  {i.level === "error" ? <XCircle size={14} /> : <AlertTriangle size={14} />}
                  {i.concept ? <Link to={conceptPath(i.concept)}>{i.target}</Link> : <code>{i.target}</code>}
                  <span>{i.message}</span>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">Ossie document</div>
            <div className="card-sub">What other tools receive for this section</div>
          </div>
          <div className="onto-actions">
            <div className="seg">
              <button className={format === "yaml" ? "seg-on" : ""} onClick={() => setFormat("yaml")}>
                YAML
              </button>
              <button className={format === "json" ? "seg-on" : ""} onClick={() => setFormat("json")}>
                JSON
              </button>
            </div>
            <a className="btn btn-sm" href={ontologyApi.exportUrl(section.key, format)}>
              <Download size={14} /> Download
            </a>
            <a className="btn btn-sm" href={ontologyApi.exportUrl(section.key, format, true)}>
              <Download size={14} /> Approved only
            </a>
          </div>
        </div>
        <pre className="onto-code">{preview}</pre>
      </div>
    </div>
  );
}

export function HistoryPanel({ sectionKey, conceptName }: { sectionKey?: string; conceptName?: string }) {
  const [rows, setRows] = useState<OntChange[] | null>(null);
  useEffect(() => {
    const p = conceptName ? ontologyApi.conceptChanges(conceptName) : ontologyApi.sectionChanges(sectionKey ?? "");
    p.then(setRows).catch(() => setRows([]));
  }, [sectionKey, conceptName]);
  if (!rows) return <Loading />;
  if (rows.length === 0) return <EmptyState text="No changes recorded yet." />;
  return (
    <div className="card">
      <ul className="onto-timeline">
        {rows.map((c) => (
          <li key={c.id}>
            <span className={`onto-action onto-action-${c.action}`}>{c.action}</span>
            <span className="onto-timeline-text">
              {c.summary}
              {c.before && c.after && (
                <span className="onto-diff">
                  {Object.keys(c.after).map((k) => (
                    <span key={k}>
                      <b>{k}</b>: <s>{fmtVal(c.before?.[k])}</s> → {fmtVal(c.after?.[k])}
                    </span>
                  ))}
                </span>
              )}
            </span>
            <span className="muted">
              {c.actor} · {relTime(c.at)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function fmtVal(v: unknown): string {
  if (v === null || v === undefined || v === "") return "∅";
  if (Array.isArray(v)) return v.length ? v.map((x) => (typeof x === "object" ? JSON.stringify(x) : String(x))).join(", ") : "∅";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}


function SectionGraph({ sectionKey }: { sectionKey: string }) {
  const nav = useNavigate();
  const [data, setData] = useState<GraphData | null>(null);
  useEffect(() => {
    ontologyApi.graph({ section: sectionKey, values: false }).then(setData).catch(() => setData({ nodes: [], edges: [], truncated: false }));
  }, [sectionKey]);
  if (!data) return <Loading />;
  return (
    <div className="card og-card">
      <div className="card-header">
        <div>
          <div className="card-title">Graph</div>
          <div className="card-sub">This section's concepts; faded ones come from other sections.</div>
        </div>
        <Link className="btn btn-sm" style={{ marginLeft: "auto" }} to={`/graph?section=${encodeURIComponent(sectionKey)}`}>
          Open full screen
        </Link>
      </div>
      <OntologyGraph data={data} height={520} onOpen={(n) => nav(conceptPath(n.name))} />
    </div>
  );
}
