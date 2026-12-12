import { useEffect, useState } from "react";
import { Navbar, type NavPage } from "./components/Navbar";
import { AskCpiPage } from "./pages/AskCpiPage";
import { ExploreDataPage } from "./pages/ExploreDataPage";
import { OverviewPage } from "./pages/OverviewPage";
import { fetchMetadata } from "./services/api";
import type { MetadataResponse } from "./types/cpi";

export function App() {
  const [activePage, setActivePage] = useState<NavPage>("overview");
  const [metadata, setMetadata] = useState<MetadataResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    fetchMetadata()
      .then((meta) => {
        if (active) setMetadata(meta);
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

  return (
    <div className="min-h-screen flex flex-col bg-[#fafaf8] text-slate-900">
      <Navbar activePage={activePage} onNavigate={setActivePage} />

      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6 lg:px-8">
        {activePage === "overview" && (
          <OverviewPage metadata={metadata} loading={loading} error={error} onNavigate={setActivePage} />
        )}
        {activePage === "ask" && <AskCpiPage metadata={metadata} />}
        {activePage === "explore" && <ExploreDataPage metadata={metadata} />}
      </main>

      <footer className="border-t border-slate-200 bg-white py-4 text-center text-xs text-slate-500">
        CPI Intelligence · Official MoSPI eSankhyiki CPI (Base Year 2024 = 100)
      </footer>
    </div>
  );
}

export default App;
