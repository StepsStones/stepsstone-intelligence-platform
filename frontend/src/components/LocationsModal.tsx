import React, { useState } from "react";
import { MapPin, Plus, X } from "lucide-react";
import type { MonitoredLocation } from "../types/intelligence";

interface LocationsModalProps {
  open: boolean;
  locations: MonitoredLocation[];
  onClose: () => void;
  onAddLocation: (payload: {
    name: string;
    district?: string;
    corridor?: string;
    priority?: number;
  }) => Promise<void>;
  onToggleLocation: (location: MonitoredLocation) => Promise<void>;
}

export const LocationsModal: React.FC<LocationsModalProps> = ({
  open,
  locations,
  onClose,
  onAddLocation,
  onToggleLocation,
}) => {
  const [name, setName] = useState("");
  const [district, setDistrict] = useState("");
  const [corridor, setCorridor] = useState("");
  const [priority, setPriority] = useState(1);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setSubmitting(true);
    setError(null);
    try {
      await onAddLocation({
        name: name.trim(),
        district: district.trim() || undefined,
        corridor: corridor.trim() || undefined,
        priority,
      });
      setName("");
      setDistrict("");
      setCorridor("");
      setPriority(1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add location");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-sm">
      <div className="flex max-h-[85vh] w-full max-w-2xl flex-col rounded-xl bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-200 px-6 py-4">
          <div className="flex items-center gap-2">
            <MapPin className="h-5 w-5 text-brand-600" />
            <h2 className="text-base font-bold text-slate-900">
              Configurable Chennai Monitored Locations
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="border-b border-slate-200 bg-slate-50 p-4">
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-4">
            <input
              type="text"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Location name (e.g. Kelambakkam)"
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 focus:border-brand-500 focus:outline-none sm:col-span-2"
            />
            <input
              type="text"
              value={district}
              onChange={(e) => setDistrict(e.target.value)}
              placeholder="District (optional)"
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 focus:border-brand-500 focus:outline-none"
            />
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-brand-600 px-3 py-2 text-xs font-semibold text-white hover:bg-brand-700 disabled:opacity-60"
            >
              <Plus className="h-3.5 w-3.5" />
              Add Location
            </button>
          </div>
          <div className="mt-2 grid grid-cols-1 gap-2.5 sm:grid-cols-4">
            <input
              type="text"
              value={corridor}
              onChange={(e) => setCorridor(e.target.value)}
              placeholder="Growth corridor label (optional)"
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 focus:border-brand-500 focus:outline-none sm:col-span-3"
            />
            <select
              value={priority}
              onChange={(e) => setPriority(Number(e.target.value))}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-900 focus:border-brand-500 focus:outline-none"
            >
              <option value={1}>Priority 1 (High)</option>
              <option value={2}>Priority 2 (Standard)</option>
              <option value={3}>Priority 3 (Watchlist)</option>
            </select>
          </div>
          {error && <p className="mt-2 text-xs font-medium text-rose-600">{error}</p>}
        </form>

        <div className="flex-1 divide-y divide-slate-100 overflow-y-auto px-6 py-2">
          {locations.map((loc) => (
            <div key={loc.id} className="flex items-center justify-between py-3 text-xs">
              <div>
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-slate-900">{loc.name}</span>
                  <span className="rounded bg-slate-100 px-2 py-0.5 text-[11px] text-slate-600">
                    {loc.project_count} project{loc.project_count === 1 ? "" : "s"}
                  </span>
                </div>
                <div className="mt-0.5 text-slate-500">
                  {[loc.district, loc.corridor].filter(Boolean).join(" • ") || "Chennai growth belt"}
                </div>
              </div>
              <button
                type="button"
                onClick={() => onToggleLocation(loc)}
                className={`rounded-full border px-3 py-1 font-medium transition ${
                  loc.is_active
                    ? "border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-100"
                    : "border-slate-200 bg-slate-100 text-slate-600 hover:bg-slate-200"
                }`}
              >
                {loc.is_active ? "Active" : "Paused"}
              </button>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
