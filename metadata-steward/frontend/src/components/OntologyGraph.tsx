// Interactive concept graph: force layout, pan/zoom, drag, hover-highlight. No dependencies.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Maximize2, Minus, Plus, Tag } from "lucide-react";
import type { GraphData, GraphEdge, GraphNode } from "../ontologyApi";

type P = { x: number; y: number; vx: number; vy: number; pinned: boolean };
type View = { x: number; y: number; k: number };

// ----- node card geometry -----
const HEAD_H = 28;
const SUB_H = 14;
const ROW_H = 16;
const MAX_ROWS = 6;
const MAX_W = 250;

type Card = { w: number; h: number; sub: string | null; rows: { key: boolean; name: string; type: string | null }[]; more: number };

function clip(text: string, max: number) {
  return text.length > max ? text.slice(0, max - 1) + "…" : text;
}

function card(n: GraphNode, parents: string[]): Card {
  const sub =
    parents.length > 0
      ? `kind of ${parents.join(", ")}`
      : n.kind === "VALUE"
      ? `value · ${n.base ?? "String"}`
      : null;
  const attrs = [...n.attributes].sort((a, b) => Number(!!b.identifying) - Number(!!a.identifying));
  const rows = attrs.slice(0, MAX_ROWS).map((a) => ({ key: !!a.identifying, name: clip(a.name, 22), type: a.type ? clip(a.type, 18) : null }));
  const more = Math.max(0, attrs.length - MAX_ROWS);
  const textW = Math.max(
    n.name.length * 7.6 + 30,
    sub ? clip(sub, 34).length * 6.1 + 22 : 0,
    ...rows.map((r) => (r.name.length + (r.type ? r.type.length + 3 : 0)) * 6.3 + (r.key ? 14 : 0) + 24)
  );
  const w = Math.min(MAX_W, Math.max(rows.length ? 120 : 70, textW));
  const h = HEAD_H + (sub ? SUB_H : 0) + (rows.length ? rows.length * ROW_H + 8 + (more ? ROW_H : 0) : 0) + (sub && !rows.length ? 4 : 0);
  return { w, h, sub: sub ? clip(sub, 34) : null, rows, more };
}

// ----- gentle idle motion -----
function phase(id: string) {
  let h = 2166136261;
  for (let i = 0; i < id.length; i++) h = Math.imul(h ^ id.charCodeAt(i), 16777619);
  return ((h >>> 0) % 6283) / 1000;
}
const FLOAT_AMP = 3.2; // px
const FLOAT_MAX_NODES = 220;

export interface OntologyGraphProps {
  data: GraphData;
  height?: number | string;
  selected?: string | null;
  onSelect?: (node: GraphNode | null) => void;
  onOpen?: (node: GraphNode) => void;
  /** Start with relation names visible. */
  labels?: boolean;
  compact?: boolean;
}

export default function OntologyGraph({ data, height = 560, selected, onSelect, onOpen, labels: labelsDefault = true, compact }: OntologyGraphProps) {
  const svgRef = useRef<SVGSVGElement>(null);
  const pos = useRef<Map<string, P>>(new Map());
  const alpha = useRef(1);
  const raf = useRef<number | null>(null);
  const [, setFrame] = useState(0);
  const [view, setView] = useState<View>({ x: 0, y: 0, k: 1 });
  const [hover, setHover] = useState<string | null>(null);
  const [hoverEdge, setHoverEdge] = useState<string | null>(null);
  const [labels, setLabels] = useState(labelsDefault);
  const drag = useRef<{ kind: "node" | "pan"; id?: string; sx: number; sy: number; ox: number; oy: number; moved: boolean } | null>(null);
  const touched = useRef(false); // user panned/zoomed: stop auto-fitting

  const byId = useMemo(() => new Map(data.nodes.map((n) => [n.id, n])), [data]);
  const neighbours = useMemo(() => {
    const m = new Map<string, Set<string>>();
    for (const e of data.edges) {
      if (!m.has(e.source)) m.set(e.source, new Set());
      if (!m.has(e.target)) m.set(e.target, new Set());
      m.get(e.source)!.add(e.target);
      m.get(e.target)!.add(e.source);
    }
    return m;
  }, [data]);

  const cards = useMemo(() => {
    const parents = new Map<string, string[]>();
    for (const e of data.edges)
      if (e.type === "extends") parents.set(e.source, [...(parents.get(e.source) ?? []), byId.get(e.target)?.name ?? "?"]);
    return new Map(data.nodes.map((n) => [n.id, card(n, parents.get(n.id) ?? [])]));
  }, [data, byId]);
  const size = (id: string) => cards.get(id) ?? { w: 80, h: HEAD_H };

  // Idle float: a slow per-node drift, applied to both nodes and edge ends.
  const [time, setTime] = useState(0);
  const floating = data.nodes.length <= FLOAT_MAX_NODES;
  useEffect(() => {
    if (!floating || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
    let id = 0;
    let last = 0;
    const tick = (t: number) => {
      if (t - last > 33) {
        last = t;
        setTime(t / 1000);
      }
      id = requestAnimationFrame(tick);
    };
    id = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(id);
  }, [floating]);
  const phases = useMemo(() => new Map(data.nodes.map((n) => [n.id, phase(n.id)])), [data]);
  const at = (id: string) => {
    const p = pos.current.get(id);
    if (!p) return null;
    if (!floating || time === 0 || drag.current?.id === id) return p;
    const ph = phases.get(id) ?? 0;
    return { x: p.x + Math.sin(time * 0.9 + ph) * FLOAT_AMP, y: p.y + Math.cos(time * 0.7 + ph * 1.3) * FLOAT_AMP };
  };

  // Parallel edges between the same pair get curved apart.
  const curve = useMemo(() => {
    const groups = new Map<string, GraphEdge[]>();
    for (const e of data.edges) {
      const k = [e.source, e.target].sort().join("|");
      groups.set(k, [...(groups.get(k) ?? []), e]);
    }
    const out = new Map<string, number>();
    for (const es of groups.values()) es.forEach((e, i) => out.set(e.id, es.length === 1 ? 0 : (i - (es.length - 1) / 2) * 38));
    return out;
  }, [data]);


  const step = useCallback(() => {
    const nodes = data.nodes;
    const P = pos.current;
    const a = alpha.current;
    // Repulsion
    for (let i = 0; i < nodes.length; i++) {
      const pi = P.get(nodes[i].id)!;
      for (let j = i + 1; j < nodes.length; j++) {
        const pj = P.get(nodes[j].id)!;
        let dx = pi.x - pj.x;
        let dy = pi.y - pj.y;
        let d2 = dx * dx + dy * dy;
        if (d2 < 1) {
          dx = Math.random() - 0.5;
          dy = Math.random() - 0.5;
          d2 = 1;
        }
        const si = size(nodes[i].id);
        const sj = size(nodes[j].id);
        const minD = (Math.hypot(si.w, si.h) + Math.hypot(sj.w, sj.h)) / 2 + 14;
        const f = (7000 / d2 + (d2 < minD * minD ? 0.6 : 0)) * a;
        const d = Math.sqrt(d2);
        pi.vx += (dx / d) * f;
        pi.vy += (dy / d) * f;
        pj.vx -= (dx / d) * f;
        pj.vy -= (dy / d) * f;
      }
    }
    // Springs
    for (const e of data.edges) {
      const s = P.get(e.source);
      const t = P.get(e.target);
      if (!s || !t) continue;
      const dx = t.x - s.x;
      const dy = t.y - s.y;
      const d = Math.sqrt(dx * dx + dy * dy) || 1;
      const ss = size(e.source);
      const ts = size(e.target);
      const len = (e.type === "extends" ? 90 : 140) + (Math.hypot(ss.w, ss.h) + Math.hypot(ts.w, ts.h)) / 4;
      const f = ((d - len) / d) * 0.06 * a;
      s.vx += dx * f;
      s.vy += dy * f;
      t.vx -= dx * f;
      t.vy -= dy * f;
      if (e.type === "extends") {
        // Parents float above their children.
        s.vy += 0.8 * a;
        t.vy -= 0.8 * a;
      }
    }
    // Gravity + integrate
    let energy = 0;
    for (const node of nodes) {
      const p = P.get(node.id)!;
      p.vx -= p.x * 0.004 * a;
      p.vy -= p.y * 0.004 * a;
      if (p.pinned || (node.focus && !drag.current)) {
        p.vx = p.vy = 0;
        continue;
      }
      p.vx *= 0.6;
      p.vy *= 0.6;
      p.x += p.vx;
      p.y += p.vy;
      energy += Math.abs(p.vx) + Math.abs(p.vy);
    }
    alpha.current = Math.max(0, a * 0.985 - 0.0005);
    return energy / Math.max(1, nodes.length);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, cards]);

  const fit = useCallback(() => {
    const svg = svgRef.current;
    if (!svg || !data.nodes.length) return;
    const { width, height: h } = svg.getBoundingClientRect();
    let minX = Infinity,
      minY = Infinity,
      maxX = -Infinity,
      maxY = -Infinity;
    for (const n of data.nodes) {
      const p = pos.current.get(n.id);
      if (!p) continue;
      const { w, h } = size(n.id);
      minX = Math.min(minX, p.x - w / 2);
      maxX = Math.max(maxX, p.x + w / 2);
      minY = Math.min(minY, p.y - h / 2);
      maxY = Math.max(maxY, p.y + h / 2);
    }
    const k = Math.min(1.4, Math.max(0.15, Math.min(width / (maxX - minX + 80), h / (maxY - minY + 80))));
    setView({ k, x: width / 2 - ((minX + maxX) / 2) * k, y: h / 2 - ((minY + maxY) / 2) * k });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, cards]);

  // (Re)seed positions: keep known nodes where they are; new ones go near a neighbour.
  useEffect(() => {
    const old = pos.current;
    const next = new Map<string, P>();
    const n = data.nodes.length;
    const r = Math.max(120, Math.sqrt(n) * 70);
    data.nodes.forEach((node, i) => {
      const prev = old.get(node.id);
      if (prev) return next.set(node.id, prev);
      const nb = [...(neighbours.get(node.id) ?? [])].map((id) => old.get(id)).find(Boolean);
      const a = (i / Math.max(1, n)) * Math.PI * 2;
      next.set(
        node.id,
        node.focus
          ? { x: 0, y: 0, vx: 0, vy: 0, pinned: false }
          : nb
          ? { x: nb.x + (Math.random() - 0.5) * 80, y: nb.y + (Math.random() - 0.5) * 80, vx: 0, vy: 0, pinned: false }
          : { x: Math.cos(a) * r, y: Math.sin(a) * r, vx: 0, vy: 0, pinned: false }
      );
    });
    pos.current = next;
    touched.current = false;
    // Settle the layout up front (bounded work), then fit; animation is only used while dragging.
    const fresh = data.nodes.filter((nd) => !old.has(nd.id)).length;
    if (fresh) {
      alpha.current = 1;
      const ticks = Math.round(Math.min(400, Math.max(60, 3e7 / Math.max(1, n * n))));
      for (let i = 0; i < ticks && alpha.current > 0.01; i++) step();
    }
    setFrame((f) => f + 1);
    requestAnimationFrame(() => fit());
    fit();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);

  function kick(a = 0.5) {
    alpha.current = Math.max(alpha.current, a);
    if (raf.current != null) return;
    const loop = () => {
      const e = step();
      setFrame((f) => f + 1);
      if (alpha.current > 0.02 && (e > 0.05 || drag.current)) raf.current = requestAnimationFrame(loop);
      else {
        raf.current = null;
      }
    };
    raf.current = requestAnimationFrame(loop);
  }

  useEffect(
    () => () => {
      if (raf.current != null) cancelAnimationFrame(raf.current);
      raf.current = null;
    },
    []
  );

  // ----- interaction -----
  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      touched.current = true;
      const r = svg.getBoundingClientRect();
      const mx = e.clientX - r.left;
      const my = e.clientY - r.top;
      setView((v) => {
        const k = Math.min(3, Math.max(0.1, v.k * Math.exp(-e.deltaY * 0.0015)));
        return { k, x: mx - ((mx - v.x) / v.k) * k, y: my - ((my - v.y) / v.k) * k };
      });
    };
    svg.addEventListener("wheel", onWheel, { passive: false });
    return () => svg.removeEventListener("wheel", onWheel);
  }, []);

  function onPointerDown(e: React.PointerEvent, id?: string) {
    e.stopPropagation();
    (e.target as Element).setPointerCapture?.(e.pointerId);
    if (id) {
      const p = pos.current.get(id)!;
      drag.current = { kind: "node", id, sx: e.clientX, sy: e.clientY, ox: p.x, oy: p.y, moved: false };
    } else drag.current = { kind: "pan", sx: e.clientX, sy: e.clientY, ox: view.x, oy: view.y, moved: false };
  }
  function onPointerMove(e: React.PointerEvent) {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.sx;
    const dy = e.clientY - d.sy;
    if (Math.abs(dx) + Math.abs(dy) > 3) d.moved = true;
    if (d.kind === "pan") {
      touched.current = true;
      setView((v) => ({ ...v, x: d.ox + dx, y: d.oy + dy }));
    }
    else if (d.id && d.moved) {
      const p = pos.current.get(d.id)!;
      p.x = d.ox + dx / view.k;
      p.y = d.oy + dy / view.k;
      p.pinned = true;
      kick(0.25);
      setFrame((f) => f + 1);
    }
  }
  function onPointerUp() {
    const d = drag.current;
    drag.current = null;
    if (!d || d.moved) return;
    if (d.kind === "pan") onSelect?.(null);
    else if (d.id) onSelect?.(byId.get(d.id) ?? null);
  }

  function zoomBy(f: number) {
    touched.current = true;
    const r = svgRef.current!.getBoundingClientRect();
    const mx = r.width / 2;
    const my = r.height / 2;
    setView((v) => {
      const k = Math.min(3, Math.max(0.1, v.k * f));
      return { k, x: mx - ((mx - v.x) / v.k) * k, y: my - ((my - v.y) / v.k) * k };
    });
  }

  // ----- render -----
  const active = hover ?? selected ?? null;
  const lit = active ? new Set([active, ...(neighbours.get(active) ?? [])]) : null;

  return (
    <div className={`og-wrap ${compact ? "og-compact" : ""}`} style={{ height }}>
      <svg
        ref={svgRef}
        className="og-svg"
        onPointerDown={(e) => onPointerDown(e)}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerLeave={onPointerUp}
      >
        <defs>
          <marker id="og-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
            <path d="M0,0 L10,5 L0,10 z" fill="#b3a7d3" />
          </marker>
          <marker id="og-arrow-lit" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5.5" markerHeight="5.5" orient="auto-start-reverse">
            <path d="M0,0 L10,5 L0,10 z" fill="#5b3e9d" />
          </marker>
          <marker id="og-extends" viewBox="0 0 12 12" refX="11" refY="6" markerWidth="8" markerHeight="8" orient="auto">
            <path d="M1,1 L11,6 L1,11 z" fill="#fff" stroke="#b3a7d3" strokeWidth="1.2" />
          </marker>
        </defs>
        <g transform={`translate(${view.x},${view.y}) scale(${view.k})`}>
          {data.edges.map((e) => {
            const s = at(e.source);
            const t = at(e.target);
            const sn = byId.get(e.source);
            const tn = byId.get(e.target);
            if (!s || !t || !sn || !tn) return null;
            const on = lit ? lit.has(e.source) && lit.has(e.target) && (e.source === active || e.target === active) : false;
            const dim = lit && !on;
            const bend = curve.get(e.id) ?? 0;
            const self = e.source === e.target;
            const geo = self ? selfLoop(s, size(sn.id)) : edgePath(s, t, size(tn.id), bend);
            const showLabel = e.type === "relation" && (labels || on || hoverEdge === e.id) && view.k > 0.45;
            return (
              <g key={e.id} className={`og-edge ${dim ? "dim" : ""} ${on ? "lit" : ""}`} onPointerEnter={() => setHoverEdge(e.id)} onPointerLeave={() => setHoverEdge(null)}>
                <path d={geo.d} className="og-hit" />
                <path
                  d={geo.d}
                  className={`og-line og-${e.type} ${e.identifying ? "og-identifying" : ""}`}
                  markerEnd={e.type === "extends" ? "url(#og-extends)" : on ? "url(#og-arrow-lit)" : "url(#og-arrow)"}
                />
                {showLabel && (
                  <text x={geo.lx} y={geo.ly} className="og-elabel" textAnchor="middle">
                    {e.label}
                    {e.multiplicity === "OneToOne" ? " (1:1)" : ""}
                  </text>
                )}
                {hoverEdge === e.id && e.sentence && (
                  <title>{e.sentence.replace(/[{}]/g, "")}</title>
                )}
              </g>
            );
          })}
          {data.nodes.map((n, idx) => {
            const p = at(n.id);
            if (!p) return null;
            const c = size(n.id) as Card;
            const dim = lit && !lit.has(n.id);
            const color = n.color ?? "#7b5fc7";
            const top = -c.h / 2;
            const pill = !c.rows.length && !c.sub;
            const bodyY = top + HEAD_H + (c.sub ? SUB_H : 0);
            return (
              <g
                key={n.id}
                className={`og-node og-${n.kind} ${dim ? "dim" : ""} ${n.external ? "external" : ""} ${selected === n.id ? "sel" : ""} ${n.focus ? "focus" : ""} ${n.status === "DEPRECATED" ? "deprecated" : ""}`}
                transform={`translate(${p.x},${p.y})`}
                onPointerDown={(e) => onPointerDown(e, n.id)}
                onPointerEnter={() => setHover(n.id)}
                onPointerLeave={() => setHover(null)}
                onDoubleClick={(e) => {
                  e.stopPropagation();
                  onOpen?.(n);
                }}
              >
                <g className="og-pop" style={{ animationDelay: `${Math.min(idx, 40) * 18}ms` }}>
                  <rect
                    className="og-box"
                    x={-c.w / 2}
                    y={top}
                    width={c.w}
                    height={c.h}
                    rx={pill ? c.h / 2 : 9}
                    style={{ fill: n.kind === "VALUE" ? "#fff" : tint(color, 0.88), stroke: color }}
                  />
                  {!pill && n.kind === "ENTITY" && (
                    <path
                      d={`M${-c.w / 2},${top + HEAD_H + (c.sub ? SUB_H : 0)} V${top + 9} a9,9 0 0 1 9,-9 H${c.w / 2 - 9} a9,9 0 0 1 9,9 V${top + HEAD_H + (c.sub ? SUB_H : 0)} Z`}
                      style={{ fill: tint(color, 0.72) }}
                      className="og-head"
                    />
                  )}
                  <text className="og-name" textAnchor="middle" y={top + HEAD_H / 2} dy="0.35em">
                    {n.name}
                  </text>
                  {c.sub && (
                    <text className="og-sub" textAnchor="middle" y={top + HEAD_H - 2 + SUB_H / 2} dy="0.1em">
                      {c.sub}
                    </text>
                  )}
                  {c.rows.length > 0 && (
                    <>
                      <line x1={-c.w / 2} x2={c.w / 2} y1={bodyY} y2={bodyY} className="og-divider" style={{ stroke: color }} />
                      {c.rows.map((r, ri) => (
                        <text key={ri} className="og-row" x={-c.w / 2 + 10} y={bodyY + 4 + ROW_H * ri + ROW_H / 2} dy="0.35em">
                          {r.key && <tspan className="og-key">⚷ </tspan>}
                          <tspan className="og-row-name">{r.name}</tspan>
                          {r.type && <tspan className="og-row-type">{`  ${r.type}`}</tspan>}
                        </text>
                      ))}
                      {c.more > 0 && (
                        <text className="og-row og-more" x={-c.w / 2 + 10} y={bodyY + 4 + ROW_H * c.rows.length + ROW_H / 2} dy="0.35em">
                          +{c.more} more
                        </text>
                      )}
                    </>
                  )}
                </g>
              </g>
            );
          })}
        </g>
      </svg>
      <div className="og-controls">
        <button className="btn btn-sm" title="Zoom in" onClick={() => zoomBy(1.25)}>
          <Plus size={14} />
        </button>
        <button className="btn btn-sm" title="Zoom out" onClick={() => zoomBy(0.8)}>
          <Minus size={14} />
        </button>
        <button className="btn btn-sm" title="Fit to screen" onClick={fit}>
          <Maximize2 size={14} />
        </button>
        <button className={`btn btn-sm ${labels ? "og-on" : ""}`} title="Show relation names" onClick={() => setLabels(!labels)}>
          <Tag size={14} />
        </button>
      </div>
      {!compact && (
        <div className="og-legend">
          <span>
            <i className="og-l-entity" /> concept
          </span>
          <span>
            <i className="og-l-value" /> value type
          </span>
          <span>
            <i className="og-l-rel" /> relation
          </span>
          <span>
            <i className="og-l-ext" /> is a kind of
          </span>
          <span className="muted">Drag to move · scroll to zoom · double-click to open</span>
        </div>
      )}
      {data.nodes.length === 0 && <div className="og-empty muted">Nothing to show yet.</div>}
    </div>
  );
}

function tint(hex: string, amount = 0.84) {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex);
  if (!m) return "#f1ecfa";
  const v = parseInt(m[1], 16);
  const mix = (c: number) => Math.round(c + (255 - c) * amount);
  return `rgb(${mix(v >> 16)},${mix((v >> 8) & 255)},${mix(v & 255)})`;
}

/** Path from s to the border of t's pill, optionally bent sideways. */
function edgePath(s: { x: number; y: number }, t: { x: number; y: number }, ts: { w: number; h: number }, bend: number) {
  const tw = ts.w;
  const th = ts.h;
  const dx = t.x - s.x;
  const dy = t.y - s.y;
  const d = Math.sqrt(dx * dx + dy * dy) || 1;
  const nx = -dy / d;
  const ny = dx / d;
  const cx = (s.x + t.x) / 2 + nx * bend;
  const cy = (s.y + t.y) / 2 + ny * bend;
  // Stop at the target's box edge (approximate along the incoming direction).
  const ix = t.x - cx;
  const iy = t.y - cy;
  const scale = Math.min(Math.abs(ix) > 0.01 ? tw / 2 / Math.abs(ix) : Infinity, Math.abs(iy) > 0.01 ? th / 2 / Math.abs(iy) : Infinity, 1);
  const ex = t.x - ix * scale - (ix / (Math.hypot(ix, iy) || 1)) * 3;
  const ey = t.y - iy * scale - (iy / (Math.hypot(ix, iy) || 1)) * 3;
  const lx = 0.25 * s.x + 0.5 * cx + 0.25 * t.x;
  const ly = 0.25 * s.y + 0.5 * cy + 0.25 * t.y - 4;
  return { d: `M${s.x},${s.y} Q${cx},${cy} ${ex},${ey}`, lx, ly };
}

function selfLoop(s: { x: number; y: number }, sz: { w: number; h: number }) {
  const x = s.x + sz.w / 2 - 10;
  const y = s.y - sz.h / 2;
  return { d: `M${x - 14},${y} C${x - 10},${y - 46} ${x + 40},${y - 30} ${x + 6},${y + 2}`, lx: x + 14, ly: y - 34 };
}
