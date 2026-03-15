import React, { useEffect, useState, useCallback } from "react";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";
const API_KEY  = import.meta.env.VITE_API_KEY  || "change_me_api_key";

const PAGE_SIZE = 15;

// FIX: robust URL resolver that handles Windows backslashes, Linux paths, and missing mounts
const resolveMediaUrl = (path) => {
  if (!path) return "";
  // Normalize backslashes from Windows paths
  const normalized = path.replace(/\\/g, "/");

  if (normalized.includes("uploads/")) {
    const idx = normalized.lastIndexOf("uploads/");
    return `${API_BASE}/${normalized.slice(idx)}`;
  }
  if (normalized.includes("generated_challans/")) {
    const idx = normalized.lastIndexOf("generated_challans/");
    return `${API_BASE}/${normalized.slice(idx)}`;
  }
  return path;
};

const formatDate = (iso) => {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString(undefined, {
      year: "numeric", month: "short", day: "numeric",
      hour: "2-digit", minute: "2-digit",
    });
  } catch {
    return iso;
  }
};

// FIX: accept refreshTick so parent can force a re-fetch after a new upload
export const ViolationsTable = ({ refreshTick = 0 }) => {
  const [violations, setViolations] = useState([]);
  const [vehicleNumber, setVehicleNumber] = useState("");
  const [fromDate, setFromDate]     = useState("");
  const [toDate, setToDate]         = useState("");
  const [selected, setSelected]     = useState(null);
  const [loading, setLoading]       = useState(true);
  const [fetchError, setFetchError] = useState("");
  const [page, setPage]             = useState(1);

  const fetchViolations = useCallback(async () => {
    const params = new URLSearchParams();
    if (vehicleNumber) params.append("vehicle_number", vehicleNumber);
    if (fromDate)      params.append("from_date", fromDate);
    if (toDate)        params.append("to_date", toDate);

    try {
      setFetchError("");
      const res = await fetch(`${API_BASE}/violations?${params}`, {
        headers: { "x-api-key": API_KEY },
      });
      // FIX: handle non-2xx explicitly
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `Server error ${res.status}`);
      }
      const data = await res.json();
      setViolations(data);
      setPage(1); // reset to first page on new fetch
    } catch (e) {
      console.error("Failed to fetch violations", e);
      setFetchError(e.message || "Failed to load violations.");
    } finally {
      setLoading(false);
    }
  }, [vehicleNumber, fromDate, toDate]);

  // Re-fetch when refreshTick changes (new upload processed)
  useEffect(() => {
    fetchViolations();
  }, [refreshTick, fetchViolations]);

  // Auto-refresh every 10 seconds
  useEffect(() => {
    const id = setInterval(fetchViolations, 10_000);
    return () => clearInterval(id);
  }, [fetchViolations]);

  const clearFilters = () => {
    setVehicleNumber("");
    setFromDate("");
    setToDate("");
  };

  // Pagination
  const totalPages = Math.max(1, Math.ceil(violations.length / PAGE_SIZE));
  const pageSlice  = violations.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <div className="flex flex-col">
          <label className="text-xs text-slate-400">Vehicle Number</label>
          <input
            value={vehicleNumber}
            onChange={(e) => setVehicleNumber(e.target.value.toUpperCase())}
            className="mt-1 rounded-md border border-slate-700 bg-slate-900 px-3 py-1.5 text-sm text-slate-100 placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
            placeholder="DL01AB1234"
          />
        </div>
        <div className="flex flex-col">
          <label className="text-xs text-slate-400">From Date</label>
          <input
            type="date"
            value={fromDate}
            onChange={(e) => setFromDate(e.target.value)}
            className="mt-1 rounded-md border border-slate-700 bg-slate-900 px-3 py-1.5 text-sm text-slate-100 focus:border-emerald-500 focus:outline-none"
          />
        </div>
        <div className="flex flex-col">
          <label className="text-xs text-slate-400">To Date</label>
          <input
            type="date"
            value={toDate}
            onChange={(e) => setToDate(e.target.value)}
            className="mt-1 rounded-md border border-slate-700 bg-slate-900 px-3 py-1.5 text-sm text-slate-100 focus:border-emerald-500 focus:outline-none"
          />
        </div>
        <div className="ml-auto flex items-center gap-2">
          {(vehicleNumber || fromDate || toDate) && (
            <button
              onClick={clearFilters}
              className="rounded-md border border-slate-700 px-3 py-2 text-xs text-slate-400 hover:text-slate-200"
            >
              Clear
            </button>
          )}
          <button
            onClick={fetchViolations}
            className="inline-flex items-center gap-1.5 rounded-md bg-emerald-500 px-4 py-2 text-sm font-medium text-emerald-950 hover:bg-emerald-400"
          >
            <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2.5}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M21 21l-5.197-5.197m0 0A7.5 7.5 0 105.196 5.196a7.5 7.5 0 0010.607 10.607z" />
            </svg>
            Search
          </button>
        </div>
      </div>

      {/* Error banner */}
      {fetchError && (
        <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-400">
          {fetchError}
        </div>
      )}

      <div className="overflow-hidden rounded-xl border border-slate-800 bg-slate-900/60">
        <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
          <p className="text-xs font-medium text-slate-400">
            {violations.length} violation{violations.length !== 1 ? "s" : ""} found
          </p>
          {totalPages > 1 && (
            <p className="text-xs text-slate-500">
              Page {page} of {totalPages}
            </p>
          )}
        </div>

        <div className="overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-slate-900/80 text-xs uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-4 py-3">Challan ID</th>
                <th className="px-4 py-3">Vehicle</th>
                <th className="px-4 py-3">Speed</th>
                <th className="px-4 py-3">Fine</th>
                <th className="px-4 py-3">Date &amp; Time</th>
                <th className="px-4 py-3">Email</th>
                <th className="px-4 py-3">Actions</th>
              </tr>
            </thead>
            <tbody>
              {loading && (
                <tr>
                  <td colSpan={7} className="px-4 py-8 text-center text-sm text-slate-500">
                    Loading…
                  </td>
                </tr>
              )}
              {!loading && pageSlice.length === 0 && (
                <tr>
                  <td colSpan={7} className="px-4 py-8 text-center text-sm text-slate-500">
                    No violations recorded yet.
                  </td>
                </tr>
              )}
              {!loading && pageSlice.map((v) => (
                <tr key={v.id} className="border-t border-slate-800/80 hover:bg-slate-800/40 transition-colors">
                  <td className="px-4 py-3 font-mono text-xs text-slate-400">
                    {v.challan_id?.slice(0, 16)}{v.challan_id?.length > 16 ? "…" : ""}
                  </td>
                  <td className="px-4 py-3 font-medium text-slate-100">
                    {v.vehicle_number}
                  </td>
                  <td className="px-4 py-3">
                    <span className="font-medium text-rose-400">{v.speed_kmph?.toFixed(1)}</span>
                    <span className="text-slate-500"> / {v.speed_limit_kmph?.toFixed(1)} km/h</span>
                  </td>
                  <td className="px-4 py-3 font-medium text-emerald-400">
                    ₹ {v.fine_amount?.toFixed(2)}
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-400">
                    {formatDate(v.timestamp)}
                  </td>
                  <td className="px-4 py-3">
                    {v.email_sent ? (
                      <span className="rounded-full bg-emerald-500/10 px-2 py-0.5 text-[10px] font-medium text-emerald-400">Sent</span>
                    ) : (
                      <span className="rounded-full bg-slate-700/60 px-2 py-0.5 text-[10px] font-medium text-slate-400">Pending</span>
                    )}
                  </td>
                  <td className="px-4 py-3">
                    <button
                      onClick={() => setSelected(v)}
                      className="rounded-md border border-slate-700 px-3 py-1 text-xs font-medium text-slate-300 hover:border-emerald-500 hover:text-emerald-300 transition-colors"
                    >
                      View Proof
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {/* Pagination controls */}
        {totalPages > 1 && (
          <div className="flex items-center justify-center gap-2 border-t border-slate-800 px-4 py-3">
            <button
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              disabled={page === 1}
              className="rounded-md border border-slate-700 px-3 py-1 text-xs text-slate-300 disabled:opacity-30 hover:border-slate-500"
            >
              ← Prev
            </button>
            {Array.from({ length: totalPages }, (_, i) => i + 1).map((p) => (
              <button
                key={p}
                onClick={() => setPage(p)}
                className={`rounded-md px-3 py-1 text-xs font-medium transition-colors
                  ${p === page
                    ? "bg-emerald-500 text-emerald-950"
                    : "border border-slate-700 text-slate-300 hover:border-slate-500"
                  }`}
              >
                {p}
              </button>
            ))}
            <button
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              disabled={page === totalPages}
              className="rounded-md border border-slate-700 px-3 py-1 text-xs text-slate-300 disabled:opacity-30 hover:border-slate-500"
            >
              Next →
            </button>
          </div>
        )}
      </div>

      {/* Proof modal */}
      {selected && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 backdrop-blur-sm p-4"
          onClick={(e) => { if (e.target === e.currentTarget) setSelected(null); }}
        >
          <div className="max-h-[90vh] w-full max-w-3xl overflow-y-auto rounded-2xl border border-slate-700 bg-slate-900 shadow-2xl">
            {/* Modal header */}
            <div className="flex items-center justify-between border-b border-slate-800 px-5 py-4">
              <div>
                <h2 className="text-sm font-semibold text-slate-50">
                  Violation Proof
                </h2>
                <p className="mt-0.5 font-mono text-xs text-slate-400">
                  {selected.challan_id}
                </p>
              </div>
              <button
                onClick={() => setSelected(null)}
                className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
              >
                ✕ Close
              </button>
            </div>

            <div className="p-5 space-y-5">
              {/* Media */}
              <div className="grid gap-4 md:grid-cols-2">
                <div>
                  <p className="mb-2 text-xs font-medium uppercase tracking-wide text-slate-400">Vehicle Image</p>
                  {selected.image_path ? (
                    <img
                      src={resolveMediaUrl(selected.image_path)}
                      alt="Vehicle snapshot"
                      className="h-52 w-full rounded-lg border border-slate-700 object-cover"
                      onError={(e) => { e.target.alt = "Image unavailable"; }}
                    />
                  ) : (
                    <div className="flex h-52 items-center justify-center rounded-lg border border-slate-800 bg-slate-800/40 text-xs text-slate-500">
                      No image available
                    </div>
                  )}
                </div>
                {/* <div>
                  <p className="mb-2 text-xs font-medium uppercase tracking-wide text-slate-400">Violation Clip</p>
                  {selected.video_path ? (
                    <video
                      controls
                      className="h-52 w-full rounded-lg border border-slate-700 bg-black"
                      src={resolveMediaUrl(selected.video_path)}
                    />
                  ) : (
                    <div className="flex h-52 items-center justify-center rounded-lg border border-slate-800 bg-slate-800/40 text-xs text-slate-500">
                      No video available
                    </div>
                  )}
                </div> */}
              </div>

              {/* Detail grid */}
              <div className="grid grid-cols-2 gap-3 rounded-xl border border-slate-800 bg-slate-800/30 p-4 sm:grid-cols-3">
                <Detail label="Vehicle"       value={selected.vehicle_number} />
                <Detail label="Speed"         value={`${selected.speed_kmph?.toFixed(1)} km/h`} highlight />
                <Detail label="Limit"         value={`${selected.speed_limit_kmph?.toFixed(1)} km/h`} />
                <Detail label="Fine"          value={`₹ ${selected.fine_amount?.toFixed(2)}`} />
                <Detail label="Date & Time"   value={formatDate(selected.timestamp)} />
                <Detail label="Location"      value={selected.location || "—"} />
                <Detail label="Email Status"  value={selected.email_sent ? "Sent ✓" : "Pending"} />
              </div>

              {/* Download challan */}
              {selected.pdf_path && (
                <div className="flex justify-end">
                  <a
                    href={resolveMediaUrl(selected.pdf_path)}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-2 rounded-lg bg-emerald-500 px-5 py-2.5 text-sm font-medium text-emerald-950 hover:bg-emerald-400"
                  >
                    <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="M3 16.5v2.25A2.25 2.25 0 005.25 21h13.5A2.25 2.25 0 0021 18.75V16.5M16.5 12L12 16.5m0 0L7.5 12m4.5 4.5V3" />
                    </svg>
                    Download PDF Challan
                  </a>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </section>
  );
};

const Detail = ({ label, value, highlight = false }) => (
  <div className="flex flex-col gap-0.5">
    <span className="text-[10px] uppercase tracking-wide text-slate-500">{label}</span>
    <span className={`text-sm font-medium ${highlight ? "text-rose-400" : "text-slate-200"}`}>
      {value}
    </span>
  </div>
);