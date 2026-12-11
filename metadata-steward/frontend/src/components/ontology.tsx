// Shared building blocks for the ontology screens.
import { Fragment, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { X } from "lucide-react";
import {
  apiMessage,
  ontologyApi,
  type ConceptBrief,
  type ConceptDetail,
  type ConceptKind,
  type ImportResult,
  type Multiplicity,
  type OntSection,
  type OntStatus,
  type RelationOut,
} from "../ontologyApi";
import { useToast } from "./Toast";

export const BUILTINS = ["Any", "Boolean", "Date", "DateTime", "Decimal", "Float", "Integer", "String"];
const BUILTIN_SET = new Set(BUILTINS);

export const conceptPath = (name: string) => `/ontology/concepts/${encodeURIComponent(name)}`;
export const sectionPath = (key: string) => `/ontology/sections/${encodeURIComponent(key)}`;

export function KindBadge({ kind }: { kind: ConceptKind }) {
  return (
    <span className={`onto-kind onto-kind-${kind}`}>{kind === "ENTITY" ? "Entity" : "Value type"}</span>
  );
}

export function OntStatusBadge({ status }: { status: OntStatus }) {
  return <span className={`onto-status onto-status-${status}`}>{status.toLowerCase()}</span>;
}

export function SectionDot({ color }: { color?: string | null }) {
  return <span className="onto-dot" style={{ background: color ?? "var(--muted-2)" }} />;
}

/** Render an Ossie verbalization, turning {Concept} placeholders into links. */
export function Sentence({ text, current }: { text: string; current?: string }) {
  const parts = text.split(/(\{[^{}]+\})/g).filter(Boolean);
  return (
    <span className="onto-sentence">
      {parts.map((p, i) => {
        const m = p.match(/^\{([^{}]+)\}$/);
        if (!m) return <Fragment key={i}>{p}</Fragment>;
        const name = m[1];
        if (BUILTIN_SET.has(name)) return <span key={i} className="onto-term onto-term-builtin">{name}</span>;
        if (name === current) return <span key={i} className="onto-term onto-term-self">{name}</span>;
        return (
          <Link key={i} className="onto-term" to={conceptPath(name)}>
            {name}
          </Link>
        );
      })}
    </span>
  );
}

const splitList = (s: string) =>
  s
    .split(",")
    .map((x) => x.trim())
    .filter(Boolean);

function useConceptNames(open: boolean) {
  const [concepts, setConcepts] = useState<ConceptBrief[]>([]);
  useEffect(() => {
    if (open) ontologyApi.concepts().then(setConcepts).catch(() => setConcepts([]));
  }, [open]);
  return concepts;
}

function ErrorBox({ error }: { error: string | null }) {
  if (!error) return null;
  return <div className="onto-error">{error}</div>;
}

function Modal({
  title,
  sub,
  onClose,
  children,
}: {
  title: string;
  sub?: string;
  onClose: () => void;
  children: React.ReactNode;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="modal-overlay" onMouseDown={onClose}>
      <div className="modal" onMouseDown={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div>
            <div className="card-title">{title}</div>
            {sub && <div className="card-sub">{sub}</div>}
          </div>
          <button className="btn btn-ghost btn-sm" onClick={onClose} aria-label="Close">
            <X size={16} />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

// --------------------------------------------------------------------------- //
// Section form
// --------------------------------------------------------------------------- //
const SECTION_COLORS = ["#7b5fc7", "#d9a13f", "#2f8d8d", "#2e9e68", "#c14a43", "#4a76c1", "#b0569a", "#7c7396"];

export function SectionForm({
  section,
  onClose,
  onSaved,
}: {
  section?: OntSection;
  onClose: () => void;
  onSaved: (s: OntSection) => void;
}) {
  const toast = useToast();
  const [name, setName] = useState(section?.name ?? "");
  const [key, setKey] = useState(section?.key ?? "");
  const [keyTouched, setKeyTouched] = useState(!!section);
  const [description, setDescription] = useState(section?.description ?? "");
  const [stewards, setStewards] = useState((section?.stewards ?? []).join(", "));
  const [prefix, setPrefix] = useState(section?.prefix ?? "");
  const [iriBase, setIriBase] = useState(section?.iri_base ?? "");
  const [color, setColor] = useState(section?.color ?? SECTION_COLORS[1]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!keyTouched)
      setKey(
        name
          .toLowerCase()
          .replace(/[^a-z0-9]+/g, "-")
          .replace(/^-+|-+$/g, "")
          .replace(/^[^a-z]+/, "")
      );
  }, [name, keyTouched]);

  async function save() {
    setBusy(true);
    setError(null);
    const body = {
      name,
      description,
      stewards: splitList(stewards),
      prefix,
      iri_base: iriBase,
      color,
    };
    try {
      const s = section
        ? await ontologyApi.updateSection(section.key, body)
        : await ontologyApi.createSection({ ...body, key });
      toast("success", section ? "Section updated" : "Section created", s.name);
      onSaved(s);
    } catch (e) {
      setError(apiMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      title={section ? `Edit ${section.name}` : "New section"}
      sub="Sections split the organisation's ontology into areas with their own stewards."
      onClose={onClose}
    >
      <div className="wizard-body">
        <div className="form-grid">
          <label className="field">
            <span>Name</span>
            <input className="input" value={name} autoFocus onChange={(e) => setName(e.target.value)} placeholder="Sales" />
          </label>
          <label className="field">
            <span>Key</span>
            <input
              className="input mono"
              value={key}
              disabled={!!section}
              onChange={(e) => {
                setKeyTouched(true);
                setKey(e.target.value);
              }}
              placeholder="sales"
            />
          </label>
          <label className="field field-wide">
            <span>Description</span>
            <textarea
              className="input"
              rows={2}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="What this part of the organisation covers"
            />
          </label>
          <label className="field field-wide">
            <span>Stewards</span>
            <input
              className="input"
              value={stewards}
              onChange={(e) => setStewards(e.target.value)}
              placeholder="Names or emails, comma separated"
            />
          </label>
          <label className="field">
            <span>IRI prefix (optional)</span>
            <input className="input mono" value={prefix} onChange={(e) => setPrefix(e.target.value)} placeholder="sales" />
          </label>
          <label className="field">
            <span>IRI base (optional)</span>
            <input
              className="input mono"
              value={iriBase}
              onChange={(e) => setIriBase(e.target.value)}
              placeholder="https://ontology.example.com/sales#"
            />
          </label>
          <div className="field field-wide">
            <span className="field-label">Colour</span>
            <div className="onto-swatches">
              {SECTION_COLORS.map((c) => (
                <button
                  key={c}
                  type="button"
                  className={`onto-swatch ${c === color ? "on" : ""}`}
                  style={{ background: c }}
                  onClick={() => setColor(c)}
                  aria-label={`Colour ${c}`}
                />
              ))}
            </div>
          </div>
        </div>
        <ErrorBox error={error} />
        <div className="wizard-foot">
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn btn-primary" disabled={busy || !name.trim() || !key.trim()} onClick={save}>
            {section ? "Save" : "Create section"}
          </button>
        </div>
      </div>
    </Modal>
  );
}

// --------------------------------------------------------------------------- //
// Concept form
// --------------------------------------------------------------------------- //
export function ConceptForm({
  concept,
  sections,
  defaultSection,
  onClose,
  onSaved,
}: {
  concept?: ConceptDetail;
  sections: OntSection[];
  defaultSection?: string;
  onClose: () => void;
  onSaved: (c: ConceptDetail) => void;
}) {
  const toast = useToast();
  const all = useConceptNames(true);
  const [section, setSection] = useState(concept?.section ?? defaultSection ?? sections[0]?.key ?? "");
  const [name, setName] = useState(concept?.name ?? "");
  const [kind, setKind] = useState<ConceptKind>(concept?.kind ?? "ENTITY");
  const [definition, setDefinition] = useState(concept?.definition ?? "");
  const [synonyms, setSynonyms] = useState((concept?.synonyms ?? []).join(", "));
  const [parents, setParents] = useState<string[]>(
    concept ? [...concept.parents.map((p) => p.name), ...(concept.builtin_base ? [concept.builtin_base] : [])] : []
  );
  const [status, setStatus] = useState<OntStatus>(concept?.status ?? "DRAFT");
  const [iri, setIri] = useState(concept?.iri ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pick, setPick] = useState("");

  const parentOptions = useMemo(() => {
    const names = all.filter((c) => c.kind === kind && c.name !== concept?.name).map((c) => c.name);
    return kind === "VALUE" ? [...BUILTINS.filter((b) => b !== "Any"), ...names] : names;
  }, [all, kind, concept?.name]);

  useEffect(() => {
    // Value types need a base: default to String when switching kind on a new concept.
    if (!concept && kind === "VALUE" && parents.length === 0) setParents(["String"]);
    if (!concept && kind === "ENTITY") setParents((p) => p.filter((x) => !BUILTIN_SET.has(x)));
  }, [kind]); // eslint-disable-line react-hooks/exhaustive-deps

  function addParent(v: string) {
    const name = v.trim();
    if (name && !parents.includes(name)) setParents([...parents, name]);
    setPick("");
  }

  async function save() {
    setBusy(true);
    setError(null);
    const body = {
      section,
      name: name.trim(),
      kind,
      definition,
      synonyms: splitList(synonyms),
      extends: parents,
      status,
      iri,
    };
    try {
      const c = concept
        ? await ontologyApi.updateConcept(concept.name, body)
        : await ontologyApi.createConcept(body);
      toast("success", concept ? "Concept saved" : "Concept created", c.name);
      onSaved(c);
    } catch (e) {
      setError(apiMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      title={concept ? `Edit ${concept.name}` : "New concept"}
      sub="Entities are things the organisation tracks; value types describe them (codes, amounts, emails)."
      onClose={onClose}
    >
      <div className="wizard-body">
        <div className="form-grid">
          <label className="field">
            <span>Name</span>
            <input
              className="input"
              value={name}
              autoFocus
              onChange={(e) => setName(e.target.value)}
              placeholder="Customer"
            />
          </label>
          <div className="field">
            <span className="field-label">Kind</span>
            <div className="seg">
              {(["ENTITY", "VALUE"] as const).map((k) => (
                <button
                  key={k}
                  type="button"
                  className={kind === k ? "seg-on" : ""}
                  disabled={!!concept && concept.children.length > 0}
                  onClick={() => setKind(k)}
                >
                  {k === "ENTITY" ? "Entity" : "Value type"}
                </button>
              ))}
            </div>
          </div>
          <label className="field field-wide">
            <span>Definition</span>
            <textarea
              className="input"
              rows={3}
              value={definition}
              onChange={(e) => setDefinition(e.target.value)}
              placeholder="One or two sentences anyone in the organisation would agree with"
            />
          </label>
          <label className="field field-wide">
            <span>Synonyms</span>
            <input
              className="input"
              value={synonyms}
              onChange={(e) => setSynonyms(e.target.value)}
              placeholder="Other names people use, comma separated"
            />
          </label>
          <div className="field field-wide">
            <span className="field-label">{kind === "VALUE" ? "Based on" : "Is a kind of"}</span>
            <div className="onto-chips-edit">
              {parents.map((p) => (
                <span key={p} className="chip chip-on">
                  {p}
                  <button type="button" onClick={() => setParents(parents.filter((x) => x !== p))} aria-label={`Remove ${p}`}>
                    <X size={12} />
                  </button>
                </span>
              ))}
              <input
                className="input onto-inline-input"
                list="onto-parent-options"
                value={pick}
                onChange={(e) => {
                  const v = e.target.value;
                  if (parentOptions.includes(v)) addParent(v);
                  else setPick(v);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    addParent(pick);
                  }
                }}
                placeholder={kind === "VALUE" ? "String, Decimal, or a value type…" : "Parent concept…"}
              />
              <datalist id="onto-parent-options">
                {parentOptions.map((o) => (
                  <option key={o} value={o} />
                ))}
              </datalist>
            </div>
          </div>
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
          <label className="field">
            <span>Status</span>
            <select className="select" value={status} onChange={(e) => setStatus(e.target.value as OntStatus)}>
              <option value="DRAFT">Draft</option>
              <option value="APPROVED">Approved</option>
              <option value="DEPRECATED">Deprecated</option>
            </select>
          </label>
          <label className="field field-wide">
            <span>Global IRI (optional)</span>
            <input
              className="input mono"
              value={iri}
              onChange={(e) => setIri(e.target.value)}
              placeholder="e.g. schema:Person or https://schema.org/Person"
            />
          </label>
        </div>
        <ErrorBox error={error} />
        <div className="wizard-foot">
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn btn-primary" disabled={busy || !name.trim() || !section} onClick={save}>
            {concept ? "Save" : "Create concept"}
          </button>
        </div>
      </div>
    </Modal>
  );
}

// --------------------------------------------------------------------------- //
// Relation form
// --------------------------------------------------------------------------- //
function humanize(name: string) {
  return name
    .replace(/(?<!^)(?=[A-Z])/g, " ")
    .replace(/_/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .toLowerCase();
}

function suggestSentence(subject: string, name: string, roles: string[]) {
  const words = humanize(name) || "relates to";
  if (roles.length === 0) return `{${subject}} ${words}`;
  if (roles.length === 1) {
    const w = roles[0].toLowerCase().includes(words.replace(/ /g, "")) ? "has" : words;
    return `{${subject}} ${w} {${roles[0]}}`;
  }
  return `{${subject}} ${words} ` + roles.map((r) => `{${r}}`).join(" and ");
}

type RoleRow = { concept: string; name: string };

export function RelationForm({
  subject,
  relation,
  onClose,
  onSaved,
}: {
  subject: ConceptDetail;
  relation?: RelationOut;
  onClose: () => void;
  onSaved: () => void;
}) {
  const toast = useToast();
  const all = useConceptNames(true);
  const [name, setName] = useState(relation?.name ?? "");
  const [roles, setRoles] = useState<RoleRow[]>(
    relation ? relation.roles.map((r) => ({ concept: r.concept ?? "", name: r.name ?? "" })) : [{ concept: "", name: "" }]
  );
  const [multiplicity, setMultiplicity] = useState<Multiplicity | "">(relation?.multiplicity ?? "ManyToOne");
  const [sentence, setSentence] = useState(relation?.verbalizations[0] ?? "");
  const [sentenceTouched, setSentenceTouched] = useState(!!relation);
  const [description, setDescription] = useState(relation?.description ?? "");
  const [identifying, setIdentifying] = useState(relation?.identifying ?? false);
  const [status, setStatus] = useState<OntStatus>(relation?.status ?? "DRAFT");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const roleConcepts = roles.map((r) => r.concept.trim()).filter(Boolean);
  const options = useMemo(() => [...all.map((c) => c.name), ...BUILTINS.filter((b) => b !== "Any")], [all]);

  useEffect(() => {
    if (!sentenceTouched) setSentence(suggestSentence(subject.name, name, roleConcepts));
  }, [name, roles, sentenceTouched]); // eslint-disable-line react-hooks/exhaustive-deps

  const binary = roleConcepts.length === 1;

  async function save() {
    setBusy(true);
    setError(null);
    const body = {
      name: name.trim(),
      roles: roles
        .filter((r) => r.concept.trim())
        .map((r) => ({ concept: r.concept.trim(), name: r.name.trim() || null })),
      multiplicity: binary && multiplicity ? multiplicity : null,
      verbalizations: sentence.trim() ? [sentence.trim(), ...(relation?.verbalizations.slice(1) ?? [])] : [],
      description,
      status,
      identifying,
    };
    try {
      if (relation) await ontologyApi.updateRelation(relation.id, body);
      else await ontologyApi.createRelation(subject.name, body);
      toast("success", relation ? "Relation saved" : "Relation added", `${subject.name}.${body.name}`);
      onSaved();
    } catch (e) {
      setError(apiMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      title={relation ? `Edit ${subject.name}.${relation.name}` : `New relation for ${subject.name}`}
      sub="Relations connect concepts. The sentence is how people will read it."
      onClose={onClose}
    >
      <div className="wizard-body">
        <div className="form-grid">
          <label className="field">
            <span>Relation name</span>
            <input
              className="input mono"
              value={name}
              autoFocus
              onChange={(e) => setName(e.target.value)}
              placeholder="placedBy"
            />
          </label>
          <label className="field">
            <span>Status</span>
            <select className="select" value={status} onChange={(e) => setStatus(e.target.value as OntStatus)}>
              <option value="DRAFT">Draft</option>
              <option value="APPROVED">Approved</option>
              <option value="DEPRECATED">Deprecated</option>
            </select>
          </label>
          <div className="field field-wide">
            <span className="field-label">Connects {subject.name} to</span>
            {roles.map((r, i) => (
              <div key={i} className="onto-role-row">
                <input
                  className="input"
                  list="onto-role-options"
                  value={r.concept}
                  onChange={(e) => setRoles(roles.map((x, j) => (j === i ? { ...x, concept: e.target.value } : x)))}
                  placeholder="Concept or built-in type"
                />
                <input
                  className="input mono"
                  value={r.name}
                  onChange={(e) => setRoles(roles.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))}
                  placeholder="role name (optional)"
                />
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => setRoles(roles.filter((_, j) => j !== i))}
                  aria-label="Remove role"
                >
                  <X size={14} />
                </button>
              </div>
            ))}
            <datalist id="onto-role-options">
              {options.map((o) => (
                <option key={o} value={o} />
              ))}
            </datalist>
            <button type="button" className="btn btn-sm btn-ghost onto-add-role" onClick={() => setRoles([...roles, { concept: "", name: "" }])}>
              + Add another participant
            </button>
          </div>
          {binary && (
            <div className="field field-wide">
              <span className="field-label">How many?</span>
              <div className="seg">
                <button type="button" className={multiplicity === "ManyToOne" ? "seg-on" : ""} onClick={() => setMultiplicity("ManyToOne")}>
                  Each {subject.name} has one {roleConcepts[0]}
                </button>
                <button type="button" className={multiplicity === "OneToOne" ? "seg-on" : ""} onClick={() => setMultiplicity("OneToOne")}>
                  One-to-one
                </button>
                <button type="button" className={multiplicity === "" ? "seg-on" : ""} onClick={() => setMultiplicity("")}>
                  Many
                </button>
              </div>
            </div>
          )}
          <label className="field field-wide">
            <span>Sentence</span>
            <input
              className="input"
              value={sentence}
              onChange={(e) => {
                setSentenceTouched(true);
                setSentence(e.target.value);
              }}
              placeholder={`{${subject.name}} belongs to {OtherConcept}`}
            />
            <span className="onto-hint">
              Preview: <Sentence text={sentence || "…"} current={subject.name} /> · use {"{Concept}"} for participants
            </span>
          </label>
          <label className="field field-wide">
            <span>Description (optional)</span>
            <input className="input" value={description} onChange={(e) => setDescription(e.target.value)} />
          </label>
          {binary && (
            <label className="check field-wide">
              <input type="checkbox" checked={identifying} onChange={(e) => setIdentifying(e.target.checked)} />
              This identifies a {subject.name} (e.g. an ID or unique code)
            </label>
          )}
        </div>
        <ErrorBox error={error} />
        <div className="wizard-foot">
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn btn-primary" disabled={busy || !name.trim()} onClick={save}>
            {relation ? "Save" : "Add relation"}
          </button>
        </div>
      </div>
    </Modal>
  );
}

// --------------------------------------------------------------------------- //
// Import
// --------------------------------------------------------------------------- //
export function ImportForm({
  section,
  onClose,
  onDone,
}: {
  section: OntSection;
  onClose: () => void;
  onDone: () => void;
}) {
  const toast = useToast();
  const [content, setContent] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ImportResult | null>(null);

  async function run() {
    setBusy(true);
    setError(null);
    try {
      const r = await ontologyApi.importSection(section.key, content);
      setResult(r);
      toast("success", "Import complete", `${r.concepts_created.length} created, ${r.concepts_updated.length} updated`);
      onDone();
    } catch (e) {
      setError(apiMessage(e));
    } finally {
      setBusy(false);
    }
  }

  async function readFile(f: File) {
    setContent(await f.text());
  }

  return (
    <Modal title={`Import into ${section.name}`} sub="Paste or upload an Apache Ossie ontology document (YAML or JSON)." onClose={onClose}>
      {result ? (
        <div className="wizard-body">
          <ul className="onto-result">
            <li>
              <b>{result.concepts_created.length}</b> concepts created
            </li>
            <li>
              <b>{result.concepts_updated.length}</b> concepts updated
            </li>
            <li>
              <b>{result.relations_created}</b> relations created, <b>{result.relations_updated}</b> updated
            </li>
            {result.concepts_referenced.length > 0 && (
              <li>Referenced from other sections: {result.concepts_referenced.join(", ")}</li>
            )}
            {result.skipped.map((s) => (
              <li key={s} className="muted">
                Skipped {s}
              </li>
            ))}
          </ul>
          <div className="wizard-foot">
            <button className="btn btn-primary" onClick={onClose}>
              Done
            </button>
          </div>
        </div>
      ) : (
        <div className="wizard-body">
          <input type="file" accept=".yaml,.yml,.json" onChange={(e) => e.target.files?.[0] && readFile(e.target.files[0])} />
          <textarea
            className="input mono"
            rows={14}
            value={content}
            onChange={(e) => setContent(e.target.value)}
            placeholder={"version: 0.3.0.dev0\nname: sales\nontology:\n  - concept: Customer\n    type: EntityType"}
          />
          <ErrorBox error={error} />
          <div className="wizard-foot">
            <button className="btn" onClick={onClose}>
              Cancel
            </button>
            <button className="btn btn-primary" disabled={busy || !content.trim()} onClick={run}>
              Import
            </button>
          </div>
        </div>
      )}
    </Modal>
  );
}
