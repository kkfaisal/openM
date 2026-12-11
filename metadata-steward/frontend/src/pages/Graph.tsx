// Explore the ontology as a graph: whole organisation, one section, or around one concept.
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ArrowRight, Crosshair, X } from "lucide-react";
import OntologyGraph from "../components/OntologyGraph";
import { KindBadge, Sentence, conceptPath, sectionPath } from "../components/ontology";
import { Loading } from "../components/ui";
import { apiMessage, ontologyApi, type GraphData, type GraphNode, type OntSection } from "../ontologyApi";

export default function Graph() {
  const nav = useNavigate();
  const [params, setParams] = useSearchParams();
  const section = params.get("section") ?? "";
  const concept = params.get("concept") ?? "";
  const depth = Number(params.get("depth") ?? 2);
  const values = params.get("values") === "1"; // by default value types appear as properties inside nodes
  const [sections, setSections] = useState<OntSection[]>([]);
  const [data, setData] = useState<GraphData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<GraphNode | null>(null);
  const [find, setFind] = useState("");

  useEffect(() => {
    ontologyApi.sections().then(setSections).catch(() => {});
  }, []);

  useEffect(() => {
    setError(null);
    ontologyApi
      .graph({ section: section || undefined, concept: concept || undefined, depth, values })
      .then((d) => {
        setData(d);
        setSelected((s) => (s ? d.nodes.find((n) => n.id === s.id) ?? null : d.nodes.find((n) => n.focus) ?? null));
      })
      .catch((e) => setError(apiMessage(e)));
  }, [section, concept, depth, values]);

  const set = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(patch)) (v === null || v === "" ? next.delete(k) : next.set(k, v));
    setParams(next, { replace: true });
  };

  const matches = useMemo(() => {
    const q = find.trim().toLowerCase();
    if (!q || !data) return [];
    return data.nodes.filter((n) => n.name.toLowerCase().includes(q) || n.synonyms.some((s) => s.toLowerCase().includes(q))).slice(0, 8);
  }, [find, data]);

  const edgesOf = (id: string) => (data?.edges ?? []).filter((e) => e.type === "relation" && (e.source === id || e.target === id));

  return (
    <div className="onto-page">
      <div className="og-toolbar card">
        <div className="onto-chiprow">
          <button className={`chip ${!section && !concept ? "chip-on" : ""}`} onClick={() => set({ section: null, concept: null })}>
            Whole organisation
          </button>
          {sections.map((s) => (
            <button key={s.key} className={`chip ${section === s.key && !concept ? "chip-on" : ""}`} onClick={() => set({ section: s.key, concept: null })}>
              <span className="onto-dot" style={{ background: s.color ?? "var(--muted-2)" }} /> {s.name}
            </button>
          ))}
          {concept && (
            <span className="chip chip-on">
              <Crosshair size={12} /> Around {concept}
              <select className="og-depth" value={depth} onChange={(e) => set({ depth: e.target.value })} onClick={(e) => e.stopPropagation()}>
                {[1, 2, 3].map((d) => (
                  <option key={d} value={d}>
                    {d} step{d > 1 ? "s" : ""}
                  </option>
                ))}
              </select>
              <button className="linklike" onClick={() => set({ concept: null })} aria-label="Clear focus">
                <X size={12} />
              </button>
            </span>
          )}
        </div>
        <div className="og-tools">
          <label className="check onto-small">
            <input type="checkbox" checked={values} onChange={(e) => set({ values: e.target.checked ? "1" : null })} /> Value types as separate nodes
          </label>
          <div className="og-find">
            <input className="input" placeholder="Find a concept…" value={find} onChange={(e) => setFind(e.target.value)} />
            {matches.length > 0 && (
              <div className="og-find-menu">
                {matches.map((m) => (
                  <button
                    key={m.id}
                    onClick={() => {
                      setSelected(m);
                      setFind("");
                    }}
                  >
                    {m.name} <span className="muted onto-small">{m.section_name}</span>
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>

      {error ? (
        <div className="onto-error">{error}</div>
      ) : !data ? (
        <Loading />
      ) : (
        <div className="og-layout">
          <div className="card og-card">
            <OntologyGraph
              data={data}
              height="calc(100vh - 250px)"
              selected={selected?.id}
              onSelect={setSelected}
              onOpen={(n) => nav(conceptPath(n.name))}
            />
            {data.truncated && <div className="og-note">Showing the {data.nodes.length} most connected concepts. Pick a section or a concept to see the rest.</div>}
          </div>

          <aside className="card og-panel">
            {selected ? (
              <>
                <div className="og-panel-head">
                  <span className="onto-dot" style={{ background: selected.color ?? "var(--muted-2)" }} />
                  <Link to={sectionPath(selected.section ?? "")} className="muted onto-small">
                    {selected.section_name}
                  </Link>
                </div>
                <h3 className="og-panel-title">
                  {selected.name} <KindBadge kind={selected.kind} />
                </h3>
                <p className={selected.definition ? "" : "muted"}>{selected.definition ?? "No definition yet."}</p>
                {selected.synonyms.length > 0 && <p className="muted onto-small">Also called: {selected.synonyms.join(", ")}</p>}
                {selected.attributes.length > 0 && (
                  <>
                    <div className="onto-subhead">Properties</div>
                    <ul className="og-attrs">
                      {selected.attributes.map((a, i) => (
                        <li key={i}>
                          <span className="mono">{a.identifying ? "🔑 " : ""}{a.name}</span>
                          {a.type && <span className="muted"> : {a.type}</span>}
                        </li>
                      ))}
                    </ul>
                  </>
                )}
                {edgesOf(selected.id).length > 0 && (
                  <>
                    <div className="onto-subhead">Relations</div>
                    <ul className="og-attrs">
                      {edgesOf(selected.id).map((e) => (
                        <li key={e.id}>
                          {e.sentence ? <Sentence text={e.sentence} current={selected.name} /> : e.label}
                        </li>
                      ))}
                    </ul>
                  </>
                )}
                <div className="og-panel-actions">
                  <Link className="btn btn-primary btn-sm" to={conceptPath(selected.name)}>
                    Open concept <ArrowRight size={14} />
                  </Link>
                  {concept !== selected.name && (
                    <button className="btn btn-sm" onClick={() => set({ concept: selected.name, section: null })}>
                      <Crosshair size={14} /> Focus here
                    </button>
                  )}
                </div>
              </>
            ) : (
              <div className="muted onto-small">
                <p>
                  <b>{data.nodes.length}</b> concepts, <b>{data.edges.filter((e) => e.type === "relation").length}</b> relations.
                </p>
                <p>Click a concept to see its details. Hover to highlight what it connects to. Drag to rearrange.</p>
                <p>Arrows point from the subject of a relation to what it refers to; hollow arrows mean “is a kind of”.</p>
              </div>
            )}
          </aside>
        </div>
      )}
    </div>
  );
}
