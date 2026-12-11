import { Navigate, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import ScrollRestoration from "./components/ScrollRestoration";
import Ontology from "./pages/Ontology";
import OntologySection from "./pages/OntologySection";
import Concept from "./pages/Concept";
import Review from "./pages/Review";
import Sources from "./pages/Sources";
import SourceDetail from "./pages/SourceDetail";
import Ask from "./pages/Ask";
import Graph from "./pages/Graph";
import Activity from "./pages/Activity";
import Settings from "./pages/Settings";

export default function App() {
  return (
    <>
      <ScrollRestoration />
      <Routes>
        <Route element={<Layout />}>
          <Route path="/" element={<Ontology />} />
          <Route path="/ontology" element={<Navigate to="/" replace />} />
          <Route path="/ontology/sections/:key" element={<OntologySection />} />
          <Route path="/ontology/concepts/:name" element={<Concept />} />
          <Route path="/graph" element={<Graph />} />
          <Route path="/review" element={<Review />} />
          <Route path="/sources" element={<Sources />} />
          <Route path="/sources/:id" element={<SourceDetail />} />
          <Route path="/ask" element={<Ask />} />
          <Route path="/activity" element={<Activity />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </>
  );
}
