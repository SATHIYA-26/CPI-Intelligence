import { useEffect, useState } from "react";
import { Navbar, type NavPage } from "./components/Navbar";
import { AboutDataPage } from "./pages/AboutDataPage";
import { AskCpiPage } from "./pages/AskCpiPage";
import { ComparePage } from "./pages/ComparePage";
import { ExploreDataPage } from "./pages/ExploreDataPage";
import { OverviewPage } from "./pages/OverviewPage";
import { TrendsPage } from "./pages/TrendsPage";
import { fetchMetadata, fetchObservations } from "./services/api";
import type { MetadataResponse, ObservationListItem } from "./types/cpi";

export function App() {
  const [activePage, setActivePage] = useState<NavPage>("overview");
  const [askQuestion, setAskQuestion] = useState("");
  const [metadata, setMetadata] = useState<MetadataResponse | null>(null);
  const [highlights, setHighlights] = useState<ObservationListItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    Promise.all([
      fetchMetadata(),
      fetchObservations({ period_code: "2026-10", hierarchy_level: "headline", page: 1, page_size: 10 }),
    ])
      .then(([meta, obs]) => {
        if (!active) return;
        setMetadata(meta);
        setHighlights(obs.items);
      })
      .catch(() => {
        if (active) setError("Unable to load initial metadata.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  function handleAskExample(q: string) {
    setAskQuestion(q);
    setActivePage("ask");
  }

  return (
    <div className="min-h-screen flex flex-col bg-[#fafaf8] text-slate-900">
      <Navbar activePage={activePage} onNavigate={setActivePage} />

      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6 lg:px-8">
        {activePage === "overview" && (
          <OverviewPage
            metadata={metadata}
            highlights={highlights}
            loading={loading}
            error={error}
            onNavigate={setActivePage}
            onAskExample={handleAskExample}
          />
        )}
        {activePage === "ask" && <AskCpiPage initialQuestion={askQuestion} metadata={metadata} />}
        {activePage === "explore" && <ExploreDataPage metadata={metadata} />}
        {activePage === "trends" && <TrendsPage metadata={metadata} />}
        {activePage === "compare" && <ComparePage metadata={metadata} />}
        {activePage === "about" && <AboutDataPage metadata={metadata} />}
      </main>

      <footer className="border-t border-slate-200 bg-white py-4 text-center text-xs text-slate-500">
        CPI Intelligence · Official MoSPI eSankhyiki CPI (Base Year 2024 = 100)
      </footer>
    </div>
  );
}

export default App;
