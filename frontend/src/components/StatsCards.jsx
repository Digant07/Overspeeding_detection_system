import React, { useEffect, useState } from "react";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";
const API_KEY  = import.meta.env.VITE_API_KEY  || "change_me_api_key";

// FIX: accept refreshTick so parent can force a re-fetch after a new upload
export const StatsCards = ({ refreshTick = 0 }) => {
  const [total, setTotal]       = useState(0);
  const [today, setToday]       = useState(0);
  const [emailSent, setEmailSent] = useState(0);
  const [loading, setLoading]   = useState(true);
  const [apiError, setApiError] = useState(false);

  const fetchStats = async () => {
    try {
      const res = await fetch(`${API_BASE}/violations`, {
        headers: { "x-api-key": API_KEY },
      });

      // FIX: detect non-2xx and show error badge instead of silently showing 0
      if (!res.ok) throw new Error(`HTTP ${res.status}`);

      const data = await res.json();
      setTotal(data.length);

      const todayStr = new Date().toISOString().slice(0, 10);
      setToday(data.filter((v) => (v.timestamp || "").startsWith(todayStr)).length);
      setEmailSent(data.filter((v) => v.email_sent).length);
      setApiError(false);
    } catch (e) {
      console.error("Failed to fetch stats", e);
      setApiError(true);
    } finally {
      setLoading(false);
    }
  };

  // FIX: re-fetch when refreshTick changes (triggered after a new video upload)
  useEffect(() => {
    fetchStats();
  }, [refreshTick]);

  // Auto-refresh every 10 seconds
  useEffect(() => {
    const id = setInterval(fetchStats, 10_000);
    return () => clearInterval(id);
  }, []);

  return (
    <div className="grid gap-4 sm:grid-cols-2 md:grid-cols-4">
      <StatCard
        label="Total Challans"
        value={loading ? "…" : total}
        sub="all time"
        color="text-slate-50"
        icon={
          <svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.6}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M9 12h3.75M9 15h3.75M9 18h3.75m3 .75H18a2.25 2.25 0 002.25-2.25V6.108c0-1.135-.845-2.098-1.976-2.192a48.424 48.424 0 00-1.123-.08m-5.801 0c-.065.21-.1.433-.1.664 0 .414.336.75.75.75h4.5a.75.75 0 00.75-.75 2.25 2.25 0 00-.1-.664m-5.8 0A2.251 2.251 0 0113.5 2.25H15c1.012 0 1.867.668 2.15 1.586m-5.8 0c-.376.023-.75.05-1.124.08C9.095 4.01 8.25 4.973 8.25 6.108V19.5a2.25 2.25 0 002.25 2.25h.75" />
          </svg>
        }
      />
      <StatCard
        label="Violations Today"
        value={loading ? "…" : today}
        sub={new Date().toLocaleDateString(undefined, { month: "short", day: "numeric" })}
        color="text-rose-400"
        icon={
          <svg className="h-5 w-5 text-rose-400" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.6}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m-9.303 3.376c-.866 1.5.217 3.374 1.948 3.374h14.71c1.73 0 2.813-1.874 1.948-3.374L13.949 3.378c-.866-1.5-3.032-1.5-3.898 0L2.697 16.126zM12 15.75h.007v.008H12v-.008z" />
          </svg>
        }
      />
      <StatCard
        label="Emails Sent"
        value={loading ? "…" : emailSent}
        sub="challans delivered"
        color="text-sky-400"
        icon={
          <svg className="h-5 w-5 text-sky-400" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.6}>
            <path strokeLinecap="round" strokeLinejoin="round" d="M21.75 6.75v10.5a2.25 2.25 0 01-2.25 2.25h-15a2.25 2.25 0 01-2.25-2.25V6.75m19.5 0A2.25 2.25 0 0019.5 4.5h-15a2.25 2.25 0 00-2.25 2.25m19.5 0v.243a2.25 2.25 0 01-1.07 1.916l-7.5 4.615a2.25 2.25 0 01-2.36 0L3.32 8.91a2.25 2.25 0 01-1.07-1.916V6.75" />
          </svg>
        }
      />
      <StatCard
        label="Backend API"
        value={apiError ? "Offline" : "Online"}
        sub={API_BASE.replace(/\/$/, "")}
        color={apiError ? "text-rose-400" : "text-emerald-400"}
        icon={
          <span className={`inline-block h-2.5 w-2.5 rounded-full ${apiError ? "bg-rose-400" : "bg-emerald-400 animate-pulse"}`} />
        }
      />
    </div>
  );
};

const StatCard = ({ label, value, sub, color, icon }) => (
  <div className="flex flex-col gap-3 rounded-xl border border-slate-800 bg-slate-900/60 p-4">
    <div className="flex items-center justify-between">
      <p className="text-xs font-medium uppercase tracking-wide text-slate-400">{label}</p>
      <span className="text-slate-500">{icon}</span>
    </div>
    <p className={`text-2xl font-semibold ${color}`}>{value}</p>
    <p className="text-xs text-slate-500">{sub}</p>
  </div>
);