import React, { useEffect, useState } from "react";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";
const API_KEY = import.meta.env.VITE_API_KEY || "change_me_api_key";

const initialForm = {
  vehicle_number: "",
  owner_name: "",
  email: "",
  phone: "",
  address: "",
  vehicle_type: "",
};

export function VehicleRegistryPanel() {
  const [form, setForm] = useState(initialForm);
  const [vehicles, setVehicles] = useState([]);
  const [loadingList, setLoadingList] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const fetchVehicles = async () => {
    try {
      setError("");
      const res = await fetch(`${API_BASE}/vehicles`, {
        headers: { "x-api-key": API_KEY },
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || `Failed to load vehicles (${res.status})`);
      }
      setVehicles(Array.isArray(data) ? data : []);
    } catch (err) {
      setError(err.message || "Could not fetch vehicles.");
    } finally {
      setLoadingList(false);
    }
  };

  useEffect(() => {
    fetchVehicles();
  }, []);

  const onChange = (event) => {
    const { name, value } = event.target;
    setForm((prev) => ({
      ...prev,
      [name]: name === "vehicle_number" ? value.toUpperCase() : value,
    }));
  };

  const onSubmit = async (event) => {
    event.preventDefault();
    if (!form.vehicle_number || !form.owner_name || !form.email) {
      setMessage("Vehicle number, owner name, and email are required.");
      return;
    }

    setSubmitting(true);
    setMessage("");
    setError("");

    try {
      const payload = {
        ...form,
        vehicle_number: form.vehicle_number.trim(),
        owner_name: form.owner_name.trim(),
        email: form.email.trim(),
        phone: form.phone.trim() || null,
        address: form.address.trim() || null,
        vehicle_type: form.vehicle_type.trim() || null,
      };

      const res = await fetch(`${API_BASE}/vehicles`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "x-api-key": API_KEY,
        },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || `Save failed (${res.status})`);
      }

      setMessage(`${data.message}: ${data.vehicle_number}`);
      setForm(initialForm);
      await fetchVehicles();
    } catch (err) {
      setError(err.message || "Could not save vehicle.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-slate-100">Vehicle Registry</h2>
          <p className="mt-1 text-xs text-slate-400">
            Add or update owner details so challans are sent to the correct email.
          </p>
        </div>
        <span className="rounded-full bg-sky-500/10 px-2.5 py-1 text-[11px] font-medium text-sky-400">
          {loadingList ? "Loading..." : `${vehicles.length} registered`}
        </span>
      </div>

      <form onSubmit={onSubmit} className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <input
          name="vehicle_number"
          value={form.vehicle_number}
          onChange={onChange}
          placeholder="Vehicle Number *"
          className="rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
        />
        <input
          name="owner_name"
          value={form.owner_name}
          onChange={onChange}
          placeholder="Owner Name *"
          className="rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
        />
        <input
          type="email"
          name="email"
          value={form.email}
          onChange={onChange}
          placeholder="Owner Email *"
          className="rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
        />
        <input
          name="phone"
          value={form.phone}
          onChange={onChange}
          placeholder="Phone"
          className="rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
        />
        <input
          name="vehicle_type"
          value={form.vehicle_type}
          onChange={onChange}
          placeholder="Vehicle Type"
          className="rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
        />
        <input
          name="address"
          value={form.address}
          onChange={onChange}
          placeholder="Address"
          className="rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-500"
        />

        <div className="sm:col-span-2 lg:col-span-3 flex flex-wrap items-center gap-3">
          <button
            type="submit"
            disabled={submitting}
            className="inline-flex items-center rounded-md bg-sky-500 px-4 py-2 text-xs font-medium text-sky-950 hover:bg-sky-400 disabled:cursor-not-allowed disabled:bg-slate-700"
          >
            {submitting ? "Saving..." : "Save Vehicle"}
          </button>
          {message && <span className="text-xs text-emerald-400">{message}</span>}
          {error && <span className="text-xs text-rose-400">{error}</span>}
        </div>
      </form>

      <div className="mt-4 overflow-hidden rounded-lg border border-slate-800">
        <table className="min-w-full text-left text-xs">
          <thead className="bg-slate-900 text-slate-400 uppercase tracking-wide">
            <tr>
              <th className="px-3 py-2">Vehicle</th>
              <th className="px-3 py-2">Owner</th>
              <th className="px-3 py-2">Email</th>
            </tr>
          </thead>
          <tbody>
            {!loadingList && vehicles.length === 0 && (
              <tr>
                <td colSpan={3} className="px-3 py-4 text-center text-slate-500">
                  No vehicles added yet.
                </td>
              </tr>
            )}
            {vehicles.slice(0, 10).map((vehicle) => (
              <tr key={vehicle.id} className="border-t border-slate-800 text-slate-200">
                <td className="px-3 py-2 font-mono">{vehicle.vehicle_number}</td>
                <td className="px-3 py-2">{vehicle.owner_name}</td>
                <td className="px-3 py-2">{vehicle.email}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
