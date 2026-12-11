// Interactive concept graph: force layout, pan/zoom, drag, hover-highlight. No dependencies.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Maximize2, Minus, Plus, Tag } from "lucide-react";
import type { GraphData, GraphEdge, GraphNode } from "../ontologyApi";

type P = { x: number; y: number; vx: number; vy: number; pinned: boolean };
type View = { x: number; y: number; k: number };

const NODE_H = 30;
const nodeW = (n: GraphNode) => Math.max(64, n.name.length * 7.4 + 26);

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
        const minD = (nodeW(nodes[i]) + nodeW(nodes[j])) / 2 + 16;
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
      const len = e.type === "extends" ? 130 : 190;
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
  }, [data]);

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
      const w = nodeW(n) / 2;
      minX = Math.min(minX, p.x - w);
      maxX = Math.max(maxX, p.x + w);
      minY = Math.min(minY, p.y - NODE_H);
      maxY = Math.max(maxY, p.y + NODE_H);
    }
    const k = Math.min(1.4, Math.max(0.15, Math.min(width / (maxX - minX + 80), h / (maxY - minY + 80))));
    setView({ k, x: width / 2 - ((minX + maxX) / 2) * k, y: h / 2 - ((minY + maxY) / 2) * k });
  }, [data]);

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
          <marker id="og-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
            <path d="M0,0 L10,5 L0,10 z" fill="#9d8fc0" />
          </marker>
          <marker id="og-arrow-lit" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
            <path d="M0,0 L10,5 L0,10 z" fill="#5b3e9d" />
          </marker>
          <marker id="og-extends" viewBox="0 0 12 12" refX="11" refY="6" markerWidth="11" markerHeight="11" orient="auto">
            <path d="M1,1 L11,6 L1,11 z" fill="#fff" stroke="#9d8fc0" strokeWidth="1.3" />
          </marker>
        </defs>
        <g transform={`translate(${view.x},${view.y}) scale(${view.k})`}>
          {data.edges.map((e) => {
            const s = pos.current.get(e.source);
            const t = pos.current.get(e.target);
            const sn = byId.get(e.source);
            const tn = byId.get(e.target);
            if (!s || !t || !sn || !tn) return null;
            const on = lit ? lit.has(e.source) && lit.has(e.target) && (e.source === active || e.target === active) : false;
            const dim = lit && !on;
            const bend = curve.get(e.id) ?? 0;
            const self = e.source === e.target;
            const geo = self ? selfLoop(s, nodeW(sn)) : edgePath(s, t, nodeW(tn), bend);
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
          {data.nodes.map((n) => {
            const p = pos.current.get(n.id);
            if (!p) return null;
            const w = nodeW(n);
            const dim = lit && !lit.has(n.id);
            const color = n.color ?? "#7b5fc7";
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
                <rect
                  x={-w / 2}
                  y={-NODE_H / 2}
                  width={w}
                  height={NODE_H}
                  rx={n.kind === "VALUE" ? 6 : NODE_H / 2}
                  style={{ fill: n.kind === "VALUE" ? "#fff" : tint(color), stroke: color }}
                />
                <text textAnchor="middle" dy="0.35em">
                  {n.name}
                </text>
                {n.attributes.length > 0 && (
                  <g transform={`translate(${w / 2 - 4},${-NODE_H / 2 + 2})`}>
                    <circle r="8" className="og-badge" style={{ fill: color }} />
                    <text textAnchor="middle" dy="0.35em" className="og-badge-text">
                      {n.attributes.length}
                    </text>
                  </g>
                )}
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

function tint(hex: string) {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex);
  if (!m) return "#f1ecfa";
  const v = parseInt(m[1], 16);
  const mix = (c: number) => Math.round(c + (255 - c) * 0.84);
  return `rgb(${mix(v >> 16)},${mix((v >> 8) & 255)},${mix(v & 255)})`;
}

/** Path from s to the border of t's pill, optionally bent sideways. */
function edgePath(s: { x: number; y: number }, t: { x: number; y: number }, tw: number, bend: number) {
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
  const scale = Math.min(Math.abs(ix) > 0.01 ? tw / 2 / Math.abs(ix) : Infinity, Math.abs(iy) > 0.01 ? NODE_H / 2 / Math.abs(iy) : Infinity, 1);
  const ex = t.x - ix * scale - (ix / (Math.hypot(ix, iy) || 1)) * 3;
  const ey = t.y - iy * scale - (iy / (Math.hypot(ix, iy) || 1)) * 3;
  const lx = 0.25 * s.x + 0.5 * cx + 0.25 * t.x;
  const ly = 0.25 * s.y + 0.5 * cy + 0.25 * t.y - 4;
  return { d: `M${s.x},${s.y} Q${cx},${cy} ${ex},${ey}`, lx, ly };
}

function selfLoop(s: { x: number; y: number }, w: number) {
  const x = s.x + w / 2 - 10;
  const y = s.y - NODE_H / 2;
  return { d: `M${x - 14},${y} C${x - 10},${y - 46} ${x + 40},${y - 30} ${x + 6},${y + 2}`, lx: x + 14, ly: y - 34 };
}
