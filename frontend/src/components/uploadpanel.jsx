import React, { useState } from "react";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";
const API_KEY = import.meta.env.VITE_API_KEY || "change_me_api_key";

export function UploadPanel({ onViolationDetected }) {
  const [file, setFile] = useState(null);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState("");

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!file) {
      setMessage("Please select a video file first.");
      return;
    }

    setLoading(true);
    setMessage("");
    try {
      const formData = new FormData();
      formData.append("file", file);

      const res = await fetch(`${API_BASE}/process-video`, {
        method: "POST",
        headers: {
          "x-api-key": API_KEY,
        },
        body: formData,
      });

      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Upload failed");
      }

      setMessage(data.message || "Video processed.");
      if (onViolationDetected) {
        onViolationDetected();
      }
    } catch (err) {
      setMessage(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
      <h2 className="text-sm font-semibold text-slate-100">
        Upload Violation Video
      </h2>
      <p className="mt-1 text-xs text-slate-400">
        Select a CCTV/video file to run overspeed detection. Detected
        violations will appear in the table below.
      </p>
      <form
        onSubmit={handleSubmit}
        className="mt-3 flex flex-wrap items-center gap-3"
      >
        <input
          type="file"
          accept="video/*"
          onChange={(e) => setFile(e.target.files?.[0] || null)}
          className="w-full max-w-xs cursor-pointer rounded-md border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100 file:mr-3 file:rounded-md file:border-0 file:bg-emerald-500 file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-emerald-950 hover:file:bg-emerald-400"
        />
        <button
          type="submit"
          disabled={loading}
          className="inline-flex items-center rounded-md bg-emerald-500 px-4 py-2 text-xs font-medium text-emerald-950 hover:bg-emerald-400 disabled:cursor-not-allowed disabled:bg-slate-700"
        >
          {loading ? "Processing..." : "Upload & Detect"}
        </button>
        {message && (
          <span className="text-xs text-slate-300 whitespace-pre-line">
            {message}
          </span>
        )}
      </form>
    </section>
  );
}