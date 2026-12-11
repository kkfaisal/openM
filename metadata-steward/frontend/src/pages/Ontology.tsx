// Ontology home: sections at a glance, search, recent changes.
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Plus, Search } from "lucide-react";
import { apiMessage, ontologyApi, type OntSummary, type SearchHit } from "../ontologyApi";
import { KindBadge, SectionDot, SectionForm, conceptPath, sectionPath } from "../components/ontology";
import { EmptyState, Loading } from "../components/ui";
import { relTime } from "../lib/format";

export default function Ontology() {
  const nav = useNavigate();
  const [data, setData] = useState<OntSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [active, setActive] = useState(0);
  const timer = useRef<number>();

  const load = () =>
    ontologyApi
      .summary()
      .then(setData)
      .catch((e) => setError(apiMessage(e)));

  useEffect(() => {
    load();
  }, []);

  useEffect(() => {
    window.clearTimeout(timer.current);
    if (!q.trim()) {
      setHits([]);
      return;
    }
    timer.current = window.setTimeout(() => {
      ontologyApi.search(q).then((h) => {
        setHits(h);
        setActive(0);
      });
    }, 150);
  }, [q]);

  if (error) return <EmptyState text={error} />;
  if (!data) return <Loading />;
  const t = data.totals;

  return (
    <div className="onto-page">
      <section className="onto-hero card">
        <div>
          <div className="onto-hero-title">Your organisation's shared language</div>
          <p className="muted">
            {t.entities} concepts, {t.values} value types and {t.relations} relations across {t.sections} section
            {t.sections === 1 ? "" : "s"}. Published as Apache Ossie {data.spec_version}.
          </p>
        </div>
        <div className="onto-search">
          <Search size={16} />
          <input
            className="input"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") setActive((a) => Math.min(a + 1, hits.length - 1));
              if (e.key === "ArrowUp") setActive((a) => Math.max(a - 1, 0));
              if (e.key === "Enter" && hits[active]) nav(conceptPath(hits[active].name));
            }}
            placeholder="Search concepts, synonyms, definitions…"
          />
          {hits.length > 0 && (
            <div className="onto-search-results">
              {hits.map((h, i) => (
                <Link key={h.id} to={conceptPath(h.name)} className={`onto-search-hit ${i === active ? "active" : ""}`}>
                  <div>
                    <b>{h.name}</b> <KindBadge kind={h.kind} /> <span className="muted">· {h.section_name}</span>
                    {h.matched === "synonym" && <span className="muted"> · matched synonym</span>}
                  </div>
                  {h.definition && <div className="muted onto-clamp">{h.definition}</div>}
                </Link>
              ))}
            </div>
          )}
        </div>
      </section>

      <div className="onto-section-head">
        <h3>Sections</h3>
        <button className="btn btn-primary btn-sm" onClick={() => setCreating(true)}>
          <Plus size={14} /> New section
        </button>
      </div>
      <div className="onto-sections">
        {data.sections.map((s) => (
          <Link key={s.id} to={sectionPath(s.key)} className="card onto-section-card" style={{ borderTopColor: s.color ?? undefined }}>
            <div className="onto-section-name">
              <SectionDot color={s.color} /> {s.name}
            </div>
            {s.description && <p className="muted onto-clamp">{s.description}</p>}
            <div className="onto-section-stats">
              <span>
                <b>{s.entities}</b> concepts
              </span>
              <span>
                <b>{s.values}</b> value types
              </span>
              <span>
                <b>{s.relation_count}</b> relations
              </span>
            </div>
            <div className="onto-section-foot muted">
              {s.draft > 0 ? <span className="onto-status onto-status-DRAFT">{s.draft} draft</span> : <span>All approved</span>}
              {s.depends_on.length > 0 && <span>uses {s.depends_on.join(", ")}</span>}
              {s.stewards.length > 0 && <span>{s.stewards.length} steward{s.stewards.length === 1 ? "" : "s"}</span>}
            </div>
          </Link>
        ))}
        <button className="card onto-section-card onto-section-new" onClick={() => setCreating(true)}>
          <Plus size={20} />
          <span>Add a section</span>
          <span className="muted">e.g. Sales, Finance, HR, Operations</span>
        </button>
      </div>

      <div className="card">
        <div className="card-header">
          <div>
            <div className="card-title">Recent changes</div>
            <div className="card-sub">Every edit is recorded with who made it</div>
          </div>
        </div>
        {data.recent_changes.length === 0 ? (
          <EmptyState text="No changes yet." />
        ) : (
          <ul className="onto-timeline">
            {data.recent_changes.map((c) => (
              <li key={c.id}>
                <span className={`onto-action onto-action-${c.action}`}>{c.action}</span>
                <span className="onto-timeline-text">{c.summary}</span>
                <span className="muted">
                  {c.actor} · {relTime(c.at)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>

      {creating && (
        <SectionForm
          onClose={() => setCreating(false)}
          onSaved={(s) => {
            setCreating(false);
            nav(sectionPath(s.key));
          }}
        />
      )}
    </div>
  );
}
