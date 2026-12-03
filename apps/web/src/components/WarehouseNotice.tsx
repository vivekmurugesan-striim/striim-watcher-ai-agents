import { Link } from "react-router-dom";

import { ApiError } from "../lib/api";

/** Explains why a live warehouse view couldn't load, or which StriimWatcher
 * tables it had to do without. */
export function WarehouseError({ error }: { error: unknown }) {
  if (error instanceof ApiError && error.status === 409) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-4 text-sm dark:border-slate-800 dark:bg-slate-900">
        <p className="font-medium">No warehouse to read from yet</p>
        <p className="mt-1 text-slate-500 dark:text-slate-400">
          {error.message}{" "}
          <Link to="/settings/data-sources" className="text-accent underline">
            Open Settings
          </Link>
        </p>
      </div>
    );
  }
  return (
    <p className="text-sm text-crit">
      {error instanceof Error ? error.message : "Failed to load from the warehouse."}
    </p>
  );
}

export function UnavailableTables({ tables }: { tables: string[] }) {
  if (tables.length === 0) return null;
  return (
    <p className="mb-3 text-xs text-slate-500 dark:text-slate-400">
      Not collected by this StriimWatcher deployment (enable the matching "Include …" option to fill
      these in): {tables.map((t) => <code key={t} className="mr-1">{t}</code>)}
    </p>
  );
}
