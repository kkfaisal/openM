// A single concept: definition, relations as sentences, hierarchy, evidence, history.
import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Archive, CheckCircle2, KeyRound, Network, Pencil, Plus, Trash2 } from "lucide-react";
import OntologyGraph from "../components/OntologyGraph";
import {
  ApiError,
  apiMessage,
  ontologyApi,
  type ConceptDetail,
  type OntSection,
  type GraphData,
  type RelationOut,
} from "../ontologyApi";
import {
  ConceptForm,
  KindBadge,
  OntStatusBadge,
  RelationForm,
  Sentence,
  conceptPath,
  sectionPath,
} from "../components/ontology";
import { useToast } from "../components/Toast";
import { EmptyState, Loading } from "../components/ui";
import { relTime } from "../lib/format";
import { HistoryPanel } from "./OntologySection";

export default function Concept() {
  const { name = "" } = useParams();
  const nav = useNavigate();
  const toast = useToast();
  const [c, setC] = useState<ConceptDetail | null>(null);
  const [sections, setSections] = useState<OntSection[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [relModal, setRelModal] = useState<null | { relation?: RelationOut }>(null);
  const [note, setNote] = useState("");
  const [historyKey, setHistoryKey] = useState(0);
  const [graph, setGraph] = useState<GraphData | null>(null);

  const load = useCallback(() => {
    ontologyApi
      .concept(name)
      .then((d) => {
        setC(d);
        setError(null);
        setHistoryKey((k) => k + 1);
      })
      .catch((e) => setError(apiMessage(e)));
    ontologyApi
      .graph({ concept: name, depth: 1, values: false })
      .then(setGraph)
      .catch(() => setGraph(null));
  }, [name]);

  useEffect(() => {
    load();
    ontologyApi.sections().then(setSections).catch(() => {});
  }, [load]);

  if (error) return <EmptyState text={error} />;
  if (!c) return <Loading />;
  const concept = c;
  const section = sections.find((s) => s.key === concept.section);

  async function setStatus(status: "APPROVED" | "DEPRECATED" | "DRAFT") {
    try {
      setC(await ontologyApi.updateConcept(concept.name, { status }));
      setHistoryKey((k) => k + 1);
      toast("success", status === "APPROVED" ? "Approved" : status === "DEPRECATED" ? "Deprecated" : "Back to draft", concept.name);
    } catch (e) {
      toast("error", "Couldn't update", apiMessage(e));
    }
  }

  async function remove() {
    if (!window.confirm(`Delete ${concept.name}? This can't be undone.`)) return;
    try {
      await ontologyApi.deleteConcept(concept.name);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        const msg = `${concept.name} is used elsewhere:\n\n${e.details.join("\n")}\n\nDelete it and remove these references too?`;
        if (!window.confirm(msg)) return;
        try {
          await ontologyApi.deleteConcept(concept.name, true);
        } catch (e2) {
          toast("error", "Couldn't delete", apiMessage(e2));
          return;
        }
      } else {
        toast("error", "Couldn't delete", apiMessage(e));
        return;
      }
    }
    toast("success", "Deleted", concept.name);
    nav(sectionPath(concept.section));
  }

  async function removeRelation(r: RelationOut) {
    if (!window.confirm(`Remove "${r.verbalizations[0] ?? r.name}"?`)) return;
    try {
      await ontologyApi.deleteRelation(r.id);
      toast("success", "Relation removed", `${concept.name}.${r.name}`);
      load();
    } catch (e) {
      toast("error", "Couldn't remove", apiMessage(e));
    }
  }

  async function addNote() {
    if (!note.trim()) return;
    try {
      setC(await ontologyApi.addEvidence(concept.name, { source_kind: "manual", quote: note.trim() }));
      setNote("");
    } catch (e) {
      toast("error", "Couldn't add note", apiMessage(e));
    }
  }

  return (
    <div className="onto-page">
      <div className="card onto-concept-header" style={{ borderTopColor: section?.color ?? undefined }}>
        <div className="onto-crumbs">
          <Link to="/ontology">Ontology</Link> / <Link to={sectionPath(concept.section)}>{concept.section_name}</Link> /{" "}
          <span>{concept.name}</span>
        </div>
        <div className="onto-title-row">
          <h2>
            {concept.name} <KindBadge kind={concept.kind} /> <OntStatusBadge status={concept.status} />
          </h2>
          <div className="onto-actions">
            {concept.status !== "APPROVED" && (
              <button className="btn btn-success btn-sm" onClick={() => setStatus("APPROVED")}>
                <CheckCircle2 size={14} /> Approve
              </button>
            )}
            <button className="btn btn-sm" onClick={() => setEditing(true)}>
              <Pencil size={14} /> Edit
            </button>
            {concept.status !== "DEPRECATED" ? (
              <button className="btn btn-sm" onClick={() => setStatus("DEPRECATED")}>
                <Archive size={14} /> Deprecate
              </button>
            ) : (
              <button className="btn btn-sm" onClick={() => setStatus("DRAFT")}>
                Restore
              </button>
            )}
            <button className="btn btn-ghost btn-sm" onClick={remove} aria-label="Delete concept">
              <Trash2 size={14} />
            </button>
          </div>
        </div>
        <p className={`onto-definition ${concept.definition ? "" : "muted"}`}>
          {concept.definition ?? "No definition yet — add one so everyone means the same thing."}
        </p>
        <div className="onto-meta">
          {concept.synonyms.length > 0 && <span>Also called: {concept.synonyms.join(", ")}</span>}
          {concept.kind === "VALUE" && concept.value_root && (
            <span>
              Stored as <code>{concept.value_root}</code>
            </span>
          )}
          {concept.iri && (
            <span>
              IRI <code>{concept.iri}</code>
            </span>
          )}
          <span>
            Created by {concept.created_by} · updated {relTime(concept.updated_at)}
          </span>
        </div>
      </div>

      {graph && graph.nodes.length > 1 && (
        <div className="card og-card">
          <div className="card-header">
            <div>
              <div className="card-title">Neighbourhood</div>
              <div className="card-sub">Everything one step from {concept.name}. Double-click a concept to open it.</div>
            </div>
            <Link className="btn btn-sm" style={{ marginLeft: "auto" }} to={`/graph?concept=${encodeURIComponent(concept.name)}`}>
              <Network size={14} /> Explore in graph
            </Link>
          </div>
          <OntologyGraph data={graph} height={320} compact selected={graph.nodes.find((n) => n.focus)?.id} onOpen={(n) => nav(conceptPath(n.name))} />
        </div>
      )}

      <div className="onto-concept-grid">
        <div className="onto-col">
          <div className="card">
            <div className="card-header">
              <div>
                <div className="card-title">How {concept.name} relates</div>
                <div className="card-sub">Facts about {concept.name}, read as sentences</div>
              </div>
              <button className="btn btn-primary btn-sm" onClick={() => setRelModal({})}>
                <Plus size={14} /> Add relation
              </button>
            </div>
            {concept.relations.length === 0 ? (
              <EmptyState text={`No relations yet. What does a ${concept.name} have, belong to, or do?`} />
            ) : (
              <ul className="onto-rel-list">
                {concept.relations.map((r) => (
                  <li key={r.id}>
                    <div className="onto-rel-main">
                      {r.identifying && (
                        <span className="onto-key" title="Identifies this concept">
                          <KeyRound size={13} />
                        </span>
                      )}
                      <Sentence text={r.verbalizations[0] ?? r.name} current={concept.name} />
                    </div>
                    <span className="muted mono onto-small">
                      .{r.name}
                      {r.multiplicity ? ` · ${r.multiplicity}` : ""}
                    </span>
                    <OntStatusBadge status={r.status} />
                    <span className="onto-row-actions">
                      <button className="btn btn-ghost btn-sm" onClick={() => setRelModal({ relation: r })} aria-label="Edit relation">
                        <Pencil size={13} />
                      </button>
                      <button className="btn btn-ghost btn-sm" onClick={() => removeRelation(r)} aria-label="Remove relation">
                        <Trash2 size={13} />
                      </button>
                    </span>
                    {r.description && <div className="muted onto-small onto-rel-desc">{r.description}</div>}
                  </li>
                ))}
              </ul>
            )}
            {concept.incoming.length > 0 && (
              <>
                <div className="onto-subhead">Where {concept.name} appears</div>
                <ul className="onto-rel-list">
                  {concept.incoming.map((r) => (
                    <li key={r.id}>
                      <Sentence text={r.verbalizations[0] ?? r.name} current={concept.name} />
                      <span className="muted mono onto-small">
                        {r.subject}.{r.name}
                      </span>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </div>

          <div className="card">
            <div className="card-header">
              <div>
                <div className="card-title">Evidence</div>
                <div className="card-sub">Where this concept comes from. Agents will attach source passages here.</div>
              </div>
            </div>
            {concept.evidence.length === 0 ? (
              <p className="muted onto-small">No evidence recorded yet.</p>
            ) : (
              <ul className="onto-evidence">
                {concept.evidence.map((e) => (
                  <li key={e.id}>
                    {e.quote && <blockquote>{e.quote}</blockquote>}
                    <span className="muted onto-small">
                      {e.source_name && e.source_ref ? (
                        <Link to={`/sources/${e.source_ref}`}>{e.source_name}</Link>
                      ) : (
                        e.source_ref ?? e.source_kind
                      )}{" "}
                      · {e.created_by.replace(/^agent:/, "read by ")} · {relTime(e.created_at)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
            <div className="onto-note">
              <input
                className="input"
                value={note}
                onChange={(e) => setNote(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && addNote()}
                placeholder="Add a note or a reference (policy, document, person)…"
              />
              <button className="btn btn-sm" disabled={!note.trim()} onClick={addNote}>
                Add
              </button>
            </div>
          </div>
        </div>

        <div className="onto-col">
          <div className="card">
            <div className="card-title">Hierarchy</div>
            <div className="onto-subhead">Is a kind of</div>
            {concept.parents.length || concept.builtin_base ? (
              <div className="onto-chiprow">
                {concept.parents.map((p) => (
                  <Link key={p.id} to={conceptPath(p.name)} className="chip">
                    {p.name}
                  </Link>
                ))}
                {concept.builtin_base && <span className="chip onto-term-builtin">{concept.builtin_base}</span>}
              </div>
            ) : (
              <p className="muted onto-small">Top-level concept</p>
            )}
            <div className="onto-subhead">Kinds of {concept.name}</div>
            {concept.children.length ? (
              <div className="onto-chiprow">
                {concept.children.map((ch) => (
                  <Link key={ch.id} to={conceptPath(ch.name)} className="chip">
                    {ch.name}
                  </Link>
                ))}
              </div>
            ) : (
              <p className="muted onto-small">None</p>
            )}
            {concept.kind === "ENTITY" && (
              <>
                <div className="onto-subhead">Identified by</div>
                {concept.identify_by.length ? (
                  <div className="onto-chiprow">
                    {concept.identify_by.map((i) => (
                      <span key={i} className="chip">
                        <KeyRound size={12} /> {i}
                      </span>
                    ))}
                  </div>
                ) : (
                  <p className="muted onto-small">
                    {concept.parents.length ? "Inherited from its parent" : "Not set: mark a relation as identifying"}
                  </p>
                )}
              </>
            )}
          </div>
          <div>
            <div className="onto-subhead onto-subhead-out">History</div>
            <HistoryPanel key={historyKey} conceptName={concept.name} />
          </div>
        </div>
      </div>

      {editing && (
        <ConceptForm
          concept={concept}
          sections={sections}
          onClose={() => setEditing(false)}
          onSaved={(updated) => {
            setEditing(false);
            if (updated.name !== concept.name) nav(conceptPath(updated.name), { replace: true });
            else {
              setC(updated);
              setHistoryKey((k) => k + 1);
            }
          }}
        />
      )}
      {relModal && (
        <RelationForm
          subject={concept}
          relation={relModal.relation}
          onClose={() => setRelModal(null)}
          onSaved={() => {
            setRelModal(null);
            load();
          }}
        />
      )}
    </div>
  );
}
