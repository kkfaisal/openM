import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { Activity, Cable, Inbox, Network, Plus, Search, Settings, Share2, Sparkles } from "lucide-react";
import { api } from "../api";
import { ontologyApi, type OntSection } from "../ontologyApi";
import { sectionPath } from "./ontology";

type NavEntry = { to: string; label: string; icon: typeof Activity; end?: boolean };

const NAV_GROUPS: { label: string | null; items: NavEntry[] }[] = [
  {
    label: null,
    items: [
      { to: "/", label: "Ontology", icon: Network, end: true },
      { to: "/graph", label: "Graph", icon: Share2 },
      { to: "/review", label: "Review", icon: Inbox },
      { to: "/sources", label: "Sources", icon: Cable },
      { to: "/ask", label: "Ask & search", icon: Search },
    ],
  },
  {
    label: "Admin",
    items: [
      { to: "/activity", label: "Activity", icon: Activity },
      { to: "/settings", label: "Settings", icon: Settings },
    ],
  },
];

const TITLES: Record<string, { title: string; sub: string }> = {
  "/": { title: "Ontology", sub: "The organisation's shared concepts and how they relate" },
  "/ontology": { title: "Ontology", sub: "The organisation's shared concepts and how they relate" },
  "/graph": { title: "Graph", sub: "Concepts and how they connect, across sections" },
  "/review": { title: "Review", sub: "Suggestions from your sources, waiting for a decision" },
  "/sources": { title: "Sources", sub: "Where the ontology learns from: documents, recordings, glossaries, chats" },
  "/ask": { title: "Ask & search", sub: "Question the ontology and everything it was built from" },
  "/activity": { title: "Activity", sub: "Every change, by whom and when" },
  "/settings": { title: "Settings", sub: "Language model and system configuration" },
};

/** Fire after anything that changes counts shown in the sidebar. */
export function refreshNav() {
  window.dispatchEvent(new Event("ontology:refresh"));
}

export default function Layout() {
  const location = useLocation();
  const [pending, setPending] = useState<number | null>(null);
  const [sections, setSections] = useState<OntSection[]>([]);

  useEffect(() => {
    const load = () => {
      api
        .proposalCounts()
        .then((c) => setPending(c.pending))
        .catch(() => setPending(null));
      ontologyApi
        .sections()
        .then(setSections)
        .catch(() => setSections([]));
    };
    load();
    window.addEventListener("ontology:refresh", load);
    const t = window.setInterval(load, 15000);
    return () => {
      window.removeEventListener("ontology:refresh", load);
      window.clearInterval(t);
    };
  }, [location.pathname]);

  const path = location.pathname;
  const meta =
    TITLES[path] ??
    (path.startsWith("/ontology/sections/")
      ? { title: "Section", sub: "Concepts, relations and the published Ossie document" }
      : path.startsWith("/ontology/concepts/")
      ? { title: "Concept", sub: "Definition, relations, evidence and history" }
      : path.startsWith("/sources/")
      ? { title: "Source", sub: "What was read and what it suggested" }
      : TITLES["/"]);

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">
            <Sparkles size={20} />
          </div>
          <div>
            <div className="brand-title">MetaLens</div>
            <div className="brand-sub">Organisation ontology</div>
          </div>
        </div>

        <nav className="nav">
          {NAV_GROUPS.map((group, gi) => (
            <div key={gi} className="nav-group">
              {group.label && <div className="nav-label">{group.label}</div>}
              {group.items.map((item) => (
                <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => `nav-item${isActive ? " active" : ""}`}>
                  <item.icon />
                  <span>{item.label}</span>
                  {item.to === "/review" && pending ? <span className="nav-badge">{pending}</span> : null}
                </NavLink>
              ))}
            </div>
          ))}

          <div className="nav-label">Sections</div>
          <div className="nav-sections">
            {sections.map((s) => (
              <NavLink key={s.id} to={sectionPath(s.key)} className={({ isActive }) => `nav-section${isActive ? " active" : ""}`}>
                <span className="onto-dot" style={{ background: s.color ?? "var(--muted-2)" }} />
                <span className="nav-section-name">{s.name}</span>
                <span className="hier-count">{s.entities + s.values}</span>
              </NavLink>
            ))}
          </div>
        </nav>

        <div className="sidebar-foot">
          <span className="dot" />
          Apache Ossie 0.3 ontology
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <div>
            <h1>{meta.title}</h1>
            <div className="subtitle">{meta.sub}</div>
          </div>
          <div className="topbar-actions">
            <Link className="btn btn-primary" to="/sources?add=1">
              <Plus size={16} /> Add source
            </Link>
          </div>
        </header>
        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
