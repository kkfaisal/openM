// Sources: add knowledge (upload, paste, connect) and watch it become proposals.
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { AlertTriangle, BookOpen, FileText, Hash, Mic, Plus, Sparkles, Table2, Type, UploadCloud, Webhook, X } from "lucide-react";
import { api, type PipelineStatus, type Source } from "../api";
import { apiMessage, ontologyApi, type OntSection } from "../ontologyApi";
import { useToast } from "../components/Toast";
import { refreshNav } from "../components/Layout";
import { Loading } from "../components/ui";
import { relTime } from "../lib/format";

export const KIND_META: Record<string, { label: string; icon: typeof FileText }> = {
  document: { label: "Document", icon: FileText },
  glossary: { label: "Glossary", icon: BookOpen },
  audio: { label: "Recording", icon: Mic },
  video: { label: "Recording", icon: Mic },
  text: { label: "Text", icon: Type },
  csv: { label: "Spreadsheet", icon: Table2 },
  excel: { label: "Spreadsheet", icon: Table2 },
  slack: { label: "Slack", icon: Hash },
  teams: { label: "Teams", icon: Hash },
  webhook: { label: "Webhook", icon: Webhook },
  json: { label: "Export", icon: FileText },
};

export function StatusPill({ s }: { s: Source }) {
  const label =
    s.status === "PROCESSED" ? "Done" : s.status === "ERROR" ? "Failed" : s.status === "PROCESSING" ? "Reading…" : "Queued";
  return <span className={`src-status src-status-${s.status}`}>{label}</span>;
}

const busy = (s: Source) => s.status === "PENDING" || s.status === "PROCESSING" || s.status === "INGESTED";

export default function Sources() {
  const [params, setParams] = useSearchParams();
  const [sources, setSources] = useState<Source[] | null>(null);
  const [status, setStatus] = useState<PipelineStatus | null>(null);
  const [sections, setSections] = useState<OntSection[]>([]);
  const adding = params.get("add") === "1";

  const load = useCallback(() => {
    api.sources().then(setSources).catch(() => setSources([]));
  }, []);

  useEffect(() => {
    load();
    api.pipelineStatus().then(setStatus).catch(() => setStatus(null));
    ontologyApi.sections().then(setSections).catch(() => {});
  }, [load]);

  // Poll while anything is being read.
  useEffect(() => {
    if (!sources?.some(busy)) return;
    const t = window.setTimeout(() => {
      load();
      refreshNav();
    }, 2000);
    return () => window.clearTimeout(t);
  }, [sources, load]);

  if (!sources) return <Loading />;

  return (
    <div className="onto-page">
      {status && <PipelineBanner status={status} />}

      {adding ? (
        <AddSource
          sections={sections}
          onClose={() => setParams({})}
          onAdded={() => {
            setParams({});
            load();
          }}
        />
      ) : (
        <div className="onto-section-head">
          <h3>{sources.length} source{sources.length === 1 ? "" : "s"}</h3>
        </div>
      )}

      {sources.length === 0 && !adding ? (
        <div className="card onto-empty">
          <p>
            <b>Teach the ontology from what your organisation already writes down.</b>
          </p>
          <p className="muted">
            Upload a glossary, a policy or process document, a meeting recording, or a Slack export. Agents read it and
            suggest concepts and relations for you to review.
          </p>
          <button className="btn btn-primary btn-sm" onClick={() => setParams({ add: "1" })}>
            <Plus size={14} /> Add your first source
          </button>
        </div>
      ) : (
        <div className="src-list">
          {sources.map((s) => {
            const meta = KIND_META[s.kind] ?? { label: s.kind, icon: FileText };
            return (
              <Link key={s.id} to={`/sources/${s.id}`} className="card src-row">
                <div className="src-icon">
                  <meta.icon size={18} />
                </div>
                <div className="src-main">
                  <div className="src-name">{s.name}</div>
                  <div className="muted onto-small">
                    {meta.label} · {s.section_name ?? "No default section"} · {s.document_count} part
                    {s.document_count === 1 ? "" : "s"} · added {relTime(s.created_at)}
                  </div>
                  {s.status === "ERROR" && s.error && <div className="src-error">{s.error}</div>}
                </div>
                <div className="src-side">
                  <StatusPill s={s} />
                  {s.pending_proposals > 0 ? (
                    <span className="src-pending">{s.pending_proposals} to review</span>
                  ) : s.status === "PROCESSED" ? (
                    <span className="muted onto-small">{s.proposal_count} suggestion{s.proposal_count === 1 ? "" : "s"}</span>
                  ) : null}
                </div>
              </Link>
            );
          })}
        </div>
      )}
    </div>
  );
}

function PipelineBanner({ status }: { status: PipelineStatus }) {
  if (status.llm.is_llm) {
    return (
      <div className="src-banner ok">
        <Sparkles size={16} /> Agents read sources with {status.llm.model}. Glossaries are imported row by row.
      </div>
    );
  }
  return (
    <div className="src-banner warn">
      <AlertTriangle size={16} />
      <span>
        No language model configured, so documents are read with simple sentence patterns (“A Customer is…”, “Each Order
        belongs to…”). Glossaries work fully. <Link to="/settings">Add an OpenAI key</Link> for real extraction.
      </span>
    </div>
  );
}

type Mode = "upload" | "paste" | "connect" | "webhook";

function AddSource({ sections, onClose, onAdded }: { sections: OntSection[]; onClose: () => void; onAdded: () => void }) {
  const toast = useToast();
  const nav = useNavigate();
  const [mode, setMode] = useState<Mode>("upload");
  const [section, setSection] = useState<string>("");
  const [name, setName] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [drag, setDrag] = useState(false);
  const [text, setText] = useState("");
  const [kind, setKind] = useState<"slack" | "teams">("slack");
  const [token, setToken] = useState("");
  const [channel, setChannel] = useState("");
  const [team, setTeam] = useState("");
  const [scheduled, setScheduled] = useState(true);
  const [busyState, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  async function submit() {
    setBusy(true);
    try {
      let s: Source;
      if (mode === "upload" && file) s = await api.uploadSource(file, name, section || null);
      else if (mode === "paste") s = await api.pasteSource(name || "Pasted text", text, section || null);
      else
        s = await api.connectSource({
          name: name || `${kind === "slack" ? "Slack" : "Teams"} channel`,
          kind,
          config: kind === "slack" ? { token, channel_id: channel } : { token, team_id: team, channel_id: channel },
          section: section || null,
          schedule_enabled: scheduled,
          interval_minutes: 60,
        });
      toast("success", "Source added", "Agents are reading it now. Suggestions will appear in Review.");
      onAdded();
      nav(`/sources/${s.id}`);
    } catch (e) {
      toast("error", "Couldn't add the source", apiMessage(e));
    } finally {
      setBusy(false);
    }
  }

  const ready =
    mode === "upload" ? !!file : mode === "paste" ? text.trim().length > 20 : mode === "connect" ? !!token && !!channel && (kind === "slack" || !!team) : false;

  return (
    <div className="card src-add">
      <div className="card-header">
        <div>
          <div className="card-title">Add a source</div>
          <div className="card-sub">Agents read it, then suggest concepts and relations for you to review</div>
        </div>
        <button className="btn btn-ghost btn-sm" onClick={onClose} aria-label="Close">
          <X size={16} />
        </button>
      </div>
      <div className="onto-tabs">
        {(
          [
            ["upload", "Upload a file"],
            ["paste", "Paste text"],
            ["connect", "Connect Slack / Teams"],
            ["webhook", "Webhook"],
          ] as [Mode, string][]
        ).map(([m, label]) => (
          <button key={m} className={`onto-tab ${mode === m ? "on" : ""}`} onClick={() => setMode(m)}>
            {label}
          </button>
        ))}
      </div>

      <div className="wizard-body src-add-body">
        {mode === "upload" && (
          <div
            className={`src-drop ${drag ? "drag" : ""} ${file ? "has" : ""}`}
            onClick={() => input.current?.click()}
            onDragOver={(e) => {
              e.preventDefault();
              setDrag(true);
            }}
            onDragLeave={() => setDrag(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDrag(false);
              if (e.dataTransfer.files[0]) setFile(e.dataTransfer.files[0]);
            }}
          >
            <UploadCloud size={26} />
            {file ? (
              <>
                <b>{file.name}</b>
                <span className="muted">{(file.size / 1024).toFixed(0)} KB · click to change</span>
              </>
            ) : (
              <>
                <b>Drop a file here or click to choose</b>
                <span className="muted">
                  PDF, Word, text or Markdown · glossary CSV/Excel (term + definition columns) · audio or video recordings ·
                  Slack/Teams exports
                </span>
              </>
            )}
            <input ref={input} type="file" hidden onChange={(e) => e.target.files?.[0] && setFile(e.target.files[0])} />
          </div>
        )}
        {mode === "paste" && (
          <textarea
            className="input"
            rows={9}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Paste a policy, a process description, meeting notes, a wiki page…"
          />
        )}
        {mode === "connect" && (
          <div className="form-grid">
            <div className="field field-wide">
              <span className="field-label">Service</span>
              <div className="seg">
                <button className={kind === "slack" ? "seg-on" : ""} onClick={() => setKind("slack")}>
                  Slack
                </button>
                <button className={kind === "teams" ? "seg-on" : ""} onClick={() => setKind("teams")}>
                  Microsoft Teams
                </button>
              </div>
            </div>
            <label className="field field-wide">
              <span>{kind === "slack" ? "Bot token" : "Graph access token"}</span>
              <input className="input mono" type="password" value={token} onChange={(e) => setToken(e.target.value)} autoComplete="off" />
            </label>
            {kind === "teams" && (
              <label className="field">
                <span>Team ID</span>
                <input className="input mono" value={team} onChange={(e) => setTeam(e.target.value)} />
              </label>
            )}
            <label className="field">
              <span>Channel ID</span>
              <input className="input mono" value={channel} onChange={(e) => setChannel(e.target.value)} />
            </label>
            <label className="check field-wide">
              <input type="checkbox" checked={scheduled} onChange={(e) => setScheduled(e.target.checked)} />
              Check for new messages every hour
            </label>
          </div>
        )}
        {mode === "webhook" && (
          <div className="src-webhook">
            <p>
              Any system can push text into the ontology pipeline. POST JSON to the section's webhook; each message is read and
              may produce suggestions. Slack Events API and Teams outgoing-webhook payloads are understood too.
            </p>
            <pre className="onto-code">{`curl -X POST ${window.location.origin}/api/webhooks/${section || "core"} \\
  -H 'Content-Type: application/json' \\
  -d '{"name": "Policy updates", "text": "A Supplier is an organisation that provides goods to us."}'`}</pre>
          </div>
        )}

        {mode !== "webhook" && (
          <div className="form-grid">
            <label className="field">
              <span>Name (optional)</span>
              <input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder={file?.name ?? "e.g. Sales handbook"} />
            </label>
            <label className="field">
              <span>Default section for new concepts</span>
              <select className="select" value={section} onChange={(e) => setSection(e.target.value)}>
                <option value="">Let agents decide (Core if unsure)</option>
                {sections.map((s) => (
                  <option key={s.key} value={s.key}>
                    {s.name}
                  </option>
                ))}
              </select>
            </label>
          </div>
        )}
        {mode === "webhook" && (
          <label className="field">
            <span>Section</span>
            <select className="select" value={section} onChange={(e) => setSection(e.target.value)}>
              {sections.map((s) => (
                <option key={s.key} value={s.key}>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
        )}
        {mode !== "webhook" && (
          <div className="wizard-foot">
            <button className="btn" onClick={onClose}>
              Cancel
            </button>
            <button className="btn btn-primary" disabled={!ready || busyState} onClick={submit}>
              {busyState ? "Adding…" : "Add and read"}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

