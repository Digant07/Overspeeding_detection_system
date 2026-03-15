import React, { useState } from "react";
import { ViolationsTable } from "./components/ViolationsTable";
import { StatsCards } from "./components/StatsCards";
import { UploadPanel } from "./components/uploadpanel";
import { VehicleRegistryPanel } from "./components/VehicleRegistryPanel";

export const App = () => {
  // Shared refresh trigger: incrementing this tells StatsCards + ViolationsTable to re-fetch
  const [refreshTick, setRefreshTick] = useState(0);
  const [activeView, setActiveView] = useState("dashboard");
  const triggerRefresh = () => setRefreshTick((n) => n + 1);

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="sticky top-0 z-40 border-b border-slate-800 bg-slate-950/80 backdrop-blur">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-4">
          <div className="flex items-center gap-3">
            {/* Traffic camera icon */}
            <svg className="h-6 w-6 text-emerald-400" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.8}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M15 10l4.553-2.07A1 1 0 0121 8.82V15.18a1 1 0 01-1.447.89L15 14M3 8a2 2 0 012-2h10a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2V8z" />
            </svg>
            <h1 className="text-lg font-semibold tracking-tight text-slate-50">
              Overspeed Detection
            </h1>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setActiveView("dashboard")}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                activeView === "dashboard"
                  ? "bg-emerald-500 text-emerald-950"
                  : "border border-slate-700 text-slate-300 hover:border-slate-500"
              }`}
            >
              Dashboard
            </button>
            <button
              type="button"
              onClick={() => setActiveView("registry")}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                activeView === "registry"
                  ? "bg-sky-500 text-sky-950"
                  : "border border-slate-700 text-slate-300 hover:border-slate-500"
              }`}
            >
              Vehicle Registry
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-8 space-y-8">
        {activeView === "dashboard" ? (
          <>
            <StatsCards refreshTick={refreshTick} />
            <UploadPanel onViolationDetected={triggerRefresh} />
            <ViolationsTable refreshTick={refreshTick} />
          </>
        ) : (
          <VehicleRegistryPanel />
        )}
      </main>
    </div>
  );
};