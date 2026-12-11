// Review inbox: suggestions from sources, decided by people.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Check, CheckCheck, Link2, Pencil, Quote, X } from "lucide-react";
import { api, type Proposal, type ProposalCounts } from "../api";
import { apiMessage, ontologyApi, type OntSection } from "../ontologyApi";
import { KindBadge, Sentence, conceptPath } from "../components/ontology";
import { refreshNav } from "../components/Layout";
import { useToast } from "../components/Toast";
import { EmptyState, Loading } from "../components/ui";
import { relTime } from "../lib/format";

const KIND_LABEL: Record<string, string> = {
  NEW_CONCEPT: "New concept",
  NEW_RELATION: "New relation",
  ADD_SYNONYM: "Synonym",
  EDIT_DEFINITION: "Definition",
  SET_PARENT: "Hierarchy",
};
const BULK_THRESHOLD = 0.85;

export default function Review() {
  const [params, setParams] = useSearchParams();
  const toast = useToast();
  const tab = params.get("tab") === "decided" ? "decided" : "waiting";
  const source = params.get("source") ?? undefined;
  const [section, setSection] = useState<string | undefined>(undefined);
  const [kind, setKind] = useState<string | undefined>(undefined);
  const [items, setItems] = useState<Proposal[] | null>(null);
  const [counts, setCounts] = useState<ProposalCounts | null>(null);
  const [sections, setSections] = useState<OntSection[]>([]);
  const [active, setActive] = useState(0);
  const [editing, setEditing] = useState<string | null>(null);
  const [confirmBulk, setConfirmBulk] = useState(false);

  const fetchList = useCallback(
    () =>
      api
        .proposals({ status: tab === "waiting" ? "PENDING" : "ALL", source, section, kind })
        .then((ps) => setItems(tab === "waiting" ? ps : ps.filter((p) => p.status !== "PENDING")))
        .catch(() => setItems([])),
    [tab, source, section, kind]
  );
  const load = useCallback(() => {
    setItems(null);
    fetchList();
    api.proposalCounts().then(setCounts).catch(() => {});
  }, [fetchList]);

  useEffect(load, [load]);
  useEffect(() => {
    ontologyApi.sections().then(setSections).catch(() => {});
  }, []);

  const removeDecided = useCallback((decided: Proposal[]) => {
    const ids = new Set(decided.map((d) => d.id));
    setItems((xs) => (xs ? xs.filter((x) => !ids.has(x.id)) : xs));
    fetchList(); // dependencies and merged evidence on the remaining cards may have changed
    api.proposalCounts().then(setCounts).catch(() => {});
    refreshNav();
  }, [fetchList]);

  const decide = useCallback(
    async (p: Proposal, action: "approve" | "reject", extra: { edits?: Record<string, unknown>; section?: string; note?: string } = {}) => {
      try {
        const res = action === "approve" ? await api.approve(p.id, extra) : await api.reject(p.id, extra.note);
        removeDecided(res.decided);
        setEditing(null);
        const more = res.decided.length - 1;
        if (action === "approve") {
          const superseded = res.decided.find((d) => d.id === p.id)?.status === "SUPERSEDED";
          toast(
            "success",
            superseded ? "Already in the ontology" : "Added to the ontology",
            superseded ? p.title : `${p.title}${more > 0 ? ` (+${more} it needed)` : ""}`
          );
        } else {
          toast("info", "Rejected", `${p.title}${more > 0 ? ` and ${more} suggestion(s) that depended on it` : ""}. It won't be suggested again.`);
        }
      } catch (e) {
        toast("error", "Couldn't apply", apiMessage(e));
      }
    },
    [removeDecided, toast]
  );

  // Keyboard: J/K move, A approve, R reject, E edit.
  const list = useMemo(() => items ?? [], [items]);
  const listRef = useRef(list);
  listRef.current = list;
  useEffect(() => {
    if (tab !== "waiting") return;
    function onKey(e: KeyboardEvent) {
      const t = e.target as HTMLElement;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT") || editing) return;
      const xs = listRef.current;
      if (e.key === "j") setActive((a) => Math.min(a + 1, xs.length - 1));
      else if (e.key === "k") setActive((a) => Math.max(a - 1, 0));
      else if (e.key === "a" && xs[active]) decide(xs[active], "approve");
      else if (e.key === "r" && xs[active]) decide(xs[active], "reject");
      else if (e.key === "e" && xs[active]) setEditing(xs[active].id);
      else return;
      e.preventDefault();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [tab, active, decide, editing]);
  useEffect(() => {
    setActive((a) => Math.min(a, Math.max(list.length - 1, 0)));
  }, [list.length]);
  useEffect(() => {
    document.getElementById(`prop-${list[active]?.id}`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [active, list]);

  async function bulkApprove() {
    setConfirmBulk(false);
    try {
      const res = await api.bulk({ action: "approve", min_confidence: BULK_THRESHOLD });
      toast(
        res.failed.length ? "info" : "success",
        `Approved ${res.decided}`,
        res.failed.length ? `${res.failed.length} couldn't be applied: ${res.failed[0].error}` : undefined
      );
      load();
      refreshNav();
    } catch (e) {
      toast("error", "Bulk approve failed", apiMessage(e));
    }
  }

  const highConf = list.filter((p) => p.confidence >= BULK_THRESHOLD).length;
  const sourceName = source ? list[0]?.source_name : undefined;

  return (
    <div className="onto-page">
      <div className="onto-tabs">
        <button className={`onto-tab ${tab === "waiting" ? "on" : ""}`} onClick={() => setParams(source ? { source } : {})}>
          Waiting {counts ? `(${counts.pending})` : ""}
        </button>
        <button className={`onto-tab ${tab === "decided" ? "on" : ""}`} onClick={() => setParams({ tab: "decided", ...(source ? { source } : {}) })}>
          Decided
        </button>
      </div>

      <div className="onto-toolbar">
        <div className="onto-chiprow">
          <button className={`chip ${!section ? "chip-on" : ""}`} onClick={() => setSection(undefined)}>
            All sections
          </button>
          {sections.map((s) => (
            <button key={s.key} className={`chip ${section === s.key ? "chip-on" : ""}`} onClick={() => setSection(s.key)}>
              {s.name}
              {tab === "waiting" && counts?.by_section[s.key] ? <span className="chip-count">{counts.by_section[s.key]}</span> : null}
            </button>
          ))}
          <span className="rv-sep" />
          {Object.entries(KIND_LABEL).map(([k, label]) => (
            <button key={k} className={`chip ${kind === k ? "chip-on" : ""}`} onClick={() => setKind(kind === k ? undefined : k)}>
              {label}
              {tab === "waiting" && counts?.by_kind[k] ? <span className="chip-count">{counts.by_kind[k]}</span> : null}
            </button>
          ))}
        </div>
        {tab === "waiting" && highConf > 1 && (
          <div className="onto-actions">
            {confirmBulk ? (
              <>
                <span className="onto-small">Approve {highConf} at ≥{Math.round(BULK_THRESHOLD * 100)}%?</span>
                <button className="btn btn-success btn-sm" onClick={bulkApprove}>
                  Yes, approve
                </button>
                <button className="btn btn-sm" onClick={() => setConfirmBulk(false)}>
                  Cancel
                </button>
              </>
            ) : (
              <button className="btn btn-sm" onClick={() => setConfirmBulk(true)}>
                <CheckCheck size={14} /> Approve {highConf} high-confidence
              </button>
            )}
          </div>
        )}
      </div>

      {source && (
        <div className="rv-filter-note">
          Showing suggestions from <b>{sourceName ?? "one source"}</b>.{" "}
          <button className="linklike" onClick={() => setParams(tab === "decided" ? { tab: "decided" } : {})}>
            Show all
          </button>
        </div>
      )}

      {!items ? (
        <Loading />
      ) : list.length === 0 ? (
        <div className="card onto-empty">
          {tab === "waiting" ? (
            <>
              <p>
                <b>Nothing waiting for review.</b>
              </p>
              <p className="muted">
                <Link to="/sources?add=1">Add a source</Link> and agents will suggest concepts and relations from it.
              </p>
            </>
          ) : (
            <p className="muted">No decisions yet.</p>
          )}
        </div>
      ) : (
        <>
          {tab === "waiting" && (
            <div className="muted onto-small rv-keys">
              Keyboard: <kbd>J</kbd>/<kbd>K</kbd> move · <kbd>A</kbd> approve · <kbd>E</kbd> edit · <kbd>R</kbd> reject
            </div>
          )}
          <div className="rv-list">
            {list.map((p, i) => (
              <ProposalCard
                key={p.id}
                p={p}
                active={tab === "waiting" && i === active}
                onActivate={() => setActive(i)}
                editing={editing === p.id}
                onEdit={(v) => setEditing(v ? p.id : null)}
                sections={sections}
                onDecide={decide}
                decided={tab === "decided"}
              />
            ))}
          </div>
        </>
      )}
    </div>
  );
}

function ProposalCard({
  p,
  active,
  onActivate,
  editing,
  onEdit,
  sections,
  onDecide,
  decided,
}: {
  p: Proposal;
  active: boolean;
  onActivate: () => void;
  editing: boolean;
  onEdit: (v: boolean) => void;
  sections: OntSection[];
  onDecide: (p: Proposal, action: "approve" | "reject", extra?: { edits?: Record<string, unknown>; section?: string; note?: string }) => void;
  decided: boolean;
}) {
  const [showAll, setShowAll] = useState(false);
  const pl = p.payload;
  const evidence = showAll ? p.evidence : p.evidence.slice(0, 2);

  return (
    <div id={`prop-${p.id}`} className={`card rv-card ${active ? "active" : ""}`} onClick={onActivate} style={{ borderLeftColor: p.section_color ?? undefined }}>
      <div className="rv-head">
        <span className={`rv-kind rv-kind-${p.kind}`}>{KIND_LABEL[p.kind] ?? p.kind}</span>
        {p.section_name && <span className="muted onto-small">in {p.section_name}</span>}
        <span className="rv-conf" title="How sure the agent is">
          {Math.round(p.confidence * 100)}%
        </span>
        {p.source_name && (
          <Link className="muted onto-small rv-src" to={`/sources/${p.source_id}`} onClick={(e) => e.stopPropagation()}>
            from {p.source_name}
          </Link>
        )}
        {decided && (
          <span className={`onto-status onto-status-${p.status === "APPROVED" ? "APPROVED" : p.status === "REJECTED" ? "DEPRECATED" : "DRAFT"}`}>
            {p.status.toLowerCase()} by {p.decided_by} · {relTime(p.decided_at)}
          </span>
        )}
      </div>

      {editing ? (
        <EditForm p={p} sections={sections} onCancel={() => onEdit(false)} onSave={(edits, section) => onDecide(p, "approve", { edits, section })} />
      ) : (
        <div className="rv-body">
          {p.kind === "NEW_CONCEPT" && (
            <>
              <div className="rv-title">
                {pl.name} <KindBadge kind={pl.kind} />
              </div>
              <p className={pl.definition ? "" : "muted"}>{pl.definition ?? "No definition found in the source."}</p>
              <div className="rv-facts">
                {pl.synonyms?.length > 0 && <span>Also called: {pl.synonyms.join(", ")}</span>}
                {pl.extends?.length > 0 && <span>Is a kind of: {pl.extends.join(", ")}</span>}
              </div>
            </>
          )}
          {p.kind === "NEW_RELATION" && (
            <div className="rv-title rv-sentence">
              <Sentence text={pl.verbalization} />
              <span className="muted mono onto-small">
                {pl.subject}.{pl.name}
                {pl.multiplicity ? ` · ${pl.multiplicity}` : ""}
              </span>
            </div>
          )}
          {p.kind === "ADD_SYNONYM" && (
            <div className="rv-title">
              <Link to={conceptPath(pl.concept)} onClick={(e) => e.stopPropagation()}>
                {pl.concept}
              </Link>{" "}
              is also called “{pl.synonym}”
            </div>
          )}
          {p.kind === "EDIT_DEFINITION" && (
            <>
              <div className="rv-title">
                Definition of{" "}
                <Link to={conceptPath(pl.concept)} onClick={(e) => e.stopPropagation()}>
                  {pl.concept}
                </Link>
              </div>
              {pl.previous && (
                <p className="muted">
                  <s>{pl.previous}</s>
                </p>
              )}
              <p>{pl.definition}</p>
            </>
          )}
          {p.kind === "SET_PARENT" && (
            <div className="rv-title">
              <Link to={conceptPath(pl.concept)} onClick={(e) => e.stopPropagation()}>
                {pl.concept}
              </Link>{" "}
              is a kind of{" "}
              <Link to={conceptPath(pl.parent)} onClick={(e) => e.stopPropagation()}>
                {pl.parent}
              </Link>
            </div>
          )}
          {p.target && p.kind !== "NEW_RELATION" && p.target.definition && p.kind !== "EDIT_DEFINITION" && (
            <p className="muted onto-small">Currently: {p.target.definition}</p>
          )}

          {p.similar.length > 0 && p.kind === "NEW_CONCEPT" && (
            <div className="rv-similar">
              <Link2 size={13} /> Similar existing:{" "}
              {p.similar.slice(0, 3).map((m, i) => (
                <span key={m.concept_id}>
                  {i > 0 && ", "}
                  <Link to={conceptPath(m.name)} onClick={(e) => e.stopPropagation()}>
                    {m.name}
                  </Link>{" "}
                  <span className="muted">({Math.round(m.score * 100)}%)</span>
                </span>
              ))}
            </div>
          )}
          {p.depends_on.filter((d) => d.status === "PENDING").length > 0 && (
            <div className="rv-deps">
              Approving also adds: {p.depends_on.filter((d) => d.status === "PENDING").map((d) => d.title).join(" · ")}
            </div>
          )}
          {evidence.length > 0 && (
            <div className="rv-evidence">
              {evidence.map((e) => (
                <blockquote key={e.id}>
                  <Quote size={12} /> {e.quote}
                </blockquote>
              ))}
              {p.evidence.length > 2 && (
                <button
                  className="linklike onto-small"
                  onClick={(e) => {
                    e.stopPropagation();
                    setShowAll(!showAll);
                  }}
                >
                  {showAll ? "Show less" : `+${p.evidence.length - 2} more passage(s)`}
                </button>
              )}
            </div>
          )}
          {p.rationale && <div className="muted onto-small">{p.rationale}</div>}
          {decided && p.decision_note && <div className="muted onto-small">Note: {p.decision_note}</div>}
        </div>
      )}

      {!decided && !editing && (
        <div className="rv-actions">
          <button className="btn btn-success btn-sm" onClick={(e) => (e.stopPropagation(), onDecide(p, "approve"))}>
            <Check size={14} /> Approve
          </button>
          {p.kind !== "SET_PARENT" && (
            <button className="btn btn-sm" onClick={(e) => (e.stopPropagation(), onEdit(true))}>
              <Pencil size={14} /> Edit
            </button>
          )}
          <button className="btn btn-ghost btn-sm" onClick={(e) => (e.stopPropagation(), onDecide(p, "reject"))}>
            <X size={14} /> Reject
          </button>
        </div>
      )}
    </div>
  );
}

function EditForm({
  p,
  sections,
  onCancel,
  onSave,
}: {
  p: Proposal;
  sections: OntSection[];
  onCancel: () => void;
  onSave: (edits: Record<string, unknown>, section?: string) => void;
}) {
  const pl = p.payload;
  const [name, setName] = useState<string>(pl.name ?? "");
  const [definition, setDefinition] = useState<string>(pl.definition ?? "");
  const [synonyms, setSynonyms] = useState<string>((pl.synonyms ?? []).join(", "));
  const [kind, setKind] = useState<string>(pl.kind ?? "ENTITY");
  const [synonym, setSynonym] = useState<string>(pl.synonym ?? "");
  const [sentence, setSentence] = useState<string>(pl.verbalization ?? "");
  const [relName, setRelName] = useState<string>(pl.name ?? "");
  const [section, setSection] = useState<string>(p.section ?? "");

  function save() {
    if (p.kind === "NEW_CONCEPT") {
      const ext = (pl.extends ?? []) as string[];
      onSave(
        {
          name,
          definition,
          kind,
          synonyms: synonyms.split(",").map((s) => s.trim()).filter(Boolean),
          extends: kind === "VALUE" && !ext.length ? ["String"] : kind === "ENTITY" ? ext.filter((e) => !["String", "Integer", "Decimal", "Date", "DateTime", "Boolean", "Float"].includes(e)) : ext,
        },
        section || undefined
      );
    } else if (p.kind === "ADD_SYNONYM") onSave({ synonym });
    else if (p.kind === "EDIT_DEFINITION") onSave({ definition });
    else if (p.kind === "NEW_RELATION") onSave({ name: relName, verbalization: sentence });
  }

  return (
    <div className="wizard-body rv-edit" onClick={(e) => e.stopPropagation()}>
      {p.kind === "NEW_CONCEPT" && (
        <div className="form-grid">
          <label className="field">
            <span>Name</span>
            <input className="input" value={name} onChange={(e) => setName(e.target.value)} autoFocus />
          </label>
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
          <div className="field">
            <span className="field-label">Kind</span>
            <div className="seg">
              <button className={kind === "ENTITY" ? "seg-on" : ""} onClick={() => setKind("ENTITY")}>
                Entity
              </button>
              <button className={kind === "VALUE" ? "seg-on" : ""} onClick={() => setKind("VALUE")}>
                Value type
              </button>
            </div>
          </div>
          <label className="field">
            <span>Synonyms</span>
            <input className="input" value={synonyms} onChange={(e) => setSynonyms(e.target.value)} />
          </label>
          <label className="field field-wide">
            <span>Definition</span>
            <textarea className="input" rows={3} value={definition} onChange={(e) => setDefinition(e.target.value)} />
          </label>
        </div>
      )}
      {p.kind === "ADD_SYNONYM" && (
        <label className="field">
          <span>Synonym for {pl.concept}</span>
          <input className="input" value={synonym} onChange={(e) => setSynonym(e.target.value)} autoFocus />
        </label>
      )}
      {p.kind === "EDIT_DEFINITION" && (
        <label className="field">
          <span>Definition of {pl.concept}</span>
          <textarea className="input" rows={3} value={definition} onChange={(e) => setDefinition(e.target.value)} autoFocus />
        </label>
      )}
      {p.kind === "NEW_RELATION" && (
        <div className="form-grid">
          <label className="field">
            <span>Relation name</span>
            <input className="input mono" value={relName} onChange={(e) => setRelName(e.target.value)} />
          </label>
          <label className="field field-wide">
            <span>Sentence</span>
            <input className="input" value={sentence} onChange={(e) => setSentence(e.target.value)} autoFocus />
            <span className="onto-hint">
              Preview: <Sentence text={sentence || "…"} />
            </span>
          </label>
        </div>
      )}
      <div className="wizard-foot">
        <button className="btn" onClick={onCancel}>
          Cancel
        </button>
        <button className="btn btn-success" onClick={save}>
          <Check size={14} /> Save and approve
        </button>
      </div>
    </div>
  );
}
