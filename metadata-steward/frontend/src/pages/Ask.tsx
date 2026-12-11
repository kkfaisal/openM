// Ask the ontology a question, or search everything it was built from.
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { MessageCircleQuestion, RefreshCw, Search } from "lucide-react";
import { api, type ConceptMatch, type KnowledgeStatus, type Passage } from "../api";
import { apiMessage } from "../ontologyApi";
import { conceptPath } from "../components/ontology";
import { useToast } from "../components/Toast";
import { Loading } from "../components/ui";
import { fmtDate } from "../lib/format";

const EXAMPLES = ["What is a Party?", "How is a Person different from an Organisation?", "What identifies a Party?"];

export default function Ask() {
  const toast = useToast();
  const [mode, setMode] = useState<"ask" | "search">("ask");
  const [status, setStatus] = useState<KnowledgeStatus | null>(null);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<{ answer: string; provider: string; passages: Passage[] } | null>(null);
  const [results, setResults] = useState<{ passages: Passage[]; concepts: ConceptMatch[] } | null>(null);

  useEffect(() => {
    api.knowledgeStatus().then(setStatus).catch(() => setStatus(null));
  }, []);

  async function run(question = q) {
    if (!question.trim()) return;
    setQ(question);
    setBusy(true);
    try {
      if (mode === "ask") setAnswer(await api.ask(question));
      else setResults(await api.search(question));
    } catch (e) {
      toast("error", mode === "ask" ? "Couldn't answer" : "Search failed", apiMessage(e));
    } finally {
      setBusy(false);
    }
  }

  async function reindex() {
    try {
      const r = await api.reindex();
      toast("success", "Index rebuilt", `${r.concepts} concepts, ${r.chunks} passages from ${r.sources} sources`);
      api.knowledgeStatus().then(setStatus);
    } catch (e) {
      toast("error", "Couldn't rebuild", apiMessage(e));
    }
  }

  return (
    <div className="onto-page">
      <div className="card ask-box">
        <div className="onto-tabs">
          <button className={`onto-tab ${mode === "ask" ? "on" : ""}`} onClick={() => setMode("ask")}>
            <MessageCircleQuestion size={14} /> Ask
          </button>
          <button className={`onto-tab ${mode === "search" ? "on" : ""}`} onClick={() => setMode("search")}>
            <Search size={14} /> Search
          </button>
        </div>
        <div className="ask-input">
          <input
            className="input"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && run()}
            placeholder={mode === "ask" ? "Ask about any concept, e.g. what counts as a Customer?" : "Search concepts and source passages…"}
            autoFocus
          />
          <button className="btn btn-primary" disabled={busy || !q.trim()} onClick={() => run()}>
            {busy ? "…" : mode === "ask" ? "Ask" : "Search"}
          </button>
        </div>
        {mode === "ask" && !answer && (
          <div className="onto-chiprow">
            {EXAMPLES.map((ex) => (
              <button key={ex} className="chip" onClick={() => run(ex)}>
                {ex}
              </button>
            ))}
          </div>
        )}
        {status && (
          <div className="muted onto-small ask-status">
            {status.ready
              ? `${status.total_concepts} concepts and ${status.total_chunks} source passages indexed (${status.embedding_model})`
              : `Search index unavailable${status.error ? `: ${status.error}` : ""}`}
            <button className="linklike" onClick={reindex}>
              <RefreshCw size={12} /> Rebuild
            </button>
          </div>
        )}
      </div>

      {busy && <Loading />}

      {mode === "ask" && answer && !busy && (
        <div className="card">
          <div className="ask-answer">{renderCited(answer.answer)}</div>
          {answer.provider !== "openai" && (
            <p className="muted onto-small">Without a language model, the most relevant passages are shown instead of a written answer.</p>
          )}
          <div className="onto-subhead">Based on</div>
          <PassageList passages={answer.passages} numbered />
        </div>
      )}

      {mode === "search" && results && !busy && (
        <div className="onto-concept-grid">
          <div className="card">
            <div className="card-title">Source passages</div>
            {results.passages.length ? <PassageList passages={results.passages} /> : <p className="muted onto-small">No passages match.</p>}
          </div>
          <div className="card">
            <div className="card-title">Concepts</div>
            {results.concepts.length ? (
              <ul className="ask-concepts">
                {results.concepts.map((c) => (
                  <li key={c.concept_id}>
                    <Link to={conceptPath(c.name)}>{c.name}</Link> <span className="muted onto-small">{Math.round(c.score * 100)}%</span>
                    {c.definition && <div className="muted onto-small">{c.definition}</div>}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted onto-small">No close concepts.</p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function renderCited(text: string) {
  return text.split(/(\[\d+\])/g).map((part, i) =>
    /^\[\d+\]$/.test(part) ? (
      <a key={i} className="ask-cite" href={`#p-${part.slice(1, -1)}`}>
        {part}
      </a>
    ) : (
      <span key={i}>{part}</span>
    )
  );
}

function PassageList({ passages, numbered }: { passages: Passage[]; numbered?: boolean }) {
  return (
    <ol className={`ask-passages ${numbered ? "numbered" : ""}`}>
      {passages.map((p, i) => (
        <li key={p.id ?? i} id={`p-${i + 1}`}>
          <div className="ask-passage-head">
            {numbered && <span className="ask-num">[{i + 1}]</span>}
            {p.kind === "concept" && p.concept ? (
              <Link to={conceptPath(p.concept)}>Ontology · {p.concept}</Link>
            ) : (
              <Link to={`/sources/${p.source_id}`}>{p.source_name ?? "Source"}</Link>
            )}
            <span className="muted onto-small">
              {[p.author, p.channel, p.ts ? fmtDate(p.ts) : null].filter(Boolean).join(" · ")}
              {p.score != null && p.kind !== "concept" ? ` · ${Math.round(p.score * 100)}%` : ""}
            </span>
          </div>
          <div className="ask-passage-text">{p.text}</div>
          {p.concepts && p.concepts.length > 0 && (
            <div className="onto-chiprow">
              {p.concepts.map((c) => (
                <Link key={c} to={conceptPath(c)} className="chip">
                  {c}
                </Link>
              ))}
            </div>
          )}
        </li>
      ))}
    </ol>
  );
}
