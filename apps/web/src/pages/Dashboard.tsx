import ApiStatus from "../components/ApiStatus";

export default function Dashboard() {
  return (
    <div>
      <div className="mb-1 flex items-center gap-3">
        <h1 className="text-xl font-semibold">Dashboard</h1>
        <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-600 dark:bg-slate-800 dark:text-slate-400">
          Phase 3
        </span>
      </div>
      <p className="mb-4 max-w-xl text-sm text-slate-500 dark:text-slate-400">
        KPI tiles, findings feed and trend charts land in Phase 3, once the Resource Health and
        Replication Pipeline agents are producing data. This page currently proves the Docker
        Compose wiring: web → api → appdb/redis.
      </p>
      <ApiStatus />
    </div>
  );
}
