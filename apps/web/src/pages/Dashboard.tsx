import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import ApiStatus from "../components/ApiStatus";
import { apiGet } from "../lib/api";
import { openFindingsPath, relativeTime, SEVERITY_BADGE } from "../lib/format";
import type { Agent, AgentRun, Finding, FindingsSummary, PipelinesResponse } from "../lib/types";

export default function Dashboard() {
  const summaryQuery = useQuery({
    queryKey: ["findings", "summary"],
    queryFn: () => apiGet<FindingsSummary>("/findings/summary"),
    refetchInterval: 15_000,
  });
  const pipelinesQuery = useQuery({
    queryKey: ["pipelines"],
    queryFn: () => apiGet<PipelinesResponse>("/pipelines"),
    refetchInterval: 60_000,
    retry: false,
  });
  const feedQuery = useQuery({
    queryKey: ["findings", "feed"],
    queryFn: () => apiGet<Finding[]>(openFindingsPath([], 8)),
    refetchInterval: 15_000,
  });
  const agentsQuery = useQuery({
    queryKey: ["agents"],
    queryFn: () => apiGet<Agent[]>("/agents"),
    refetchInterval: 30_000,
  });
  const runsQuery = useQuery({
    queryKey: ["agent-runs", "recent"],
    queryFn: () => apiGet<AgentRun[]>("/agent-runs?limit=100"),
    refetchInterval: 15_000,
  });

  const apps = pipelinesQuery.data?.applications ?? [];
  const running = apps.filter((a) => (a.status ?? "").toUpperCase() === "RUNNING").length;

  const latestRun = new Map<string, AgentRun>();
  for (const run of runsQuery.data ?? []) {
    if (!latestRun.has(run.agent_id)) latestRun.set(run.agent_id, run); // runs arrive newest first
  }
  const agents = (agentsQuery.data ?? []).filter((a) => a.is_registered);
  const failing = agents.filter((a) => a.enabled && latestRun.get(a.id)?.status === "error").length;

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold">Dashboard</h1>
        <ApiStatus />
      </div>

      <div className="mb-5 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Tile
          label="Apps running"
          value={pipelinesQuery.isError ? "—" : pipelinesQuery.data ? `${running} / ${apps.length}` : "…"}
          hint={pipelinesQuery.isError ? "warehouse unavailable" : undefined}
          to="/pipelines"
        />
        <Tile
          label="Critical findings"
          value={summaryQuery.data?.open_by_severity.critical ?? "…"}
          tone={summaryQuery.data?.open_by_severity.critical ? "crit" : undefined}
          to="/findings"
        />
        <Tile
          label="Warnings"
          value={summaryQuery.data?.open_by_severity.warning ?? "…"}
          tone={summaryQuery.data?.open_by_severity.warning ? "warn" : undefined}
          to="/findings"
        />
        <Tile
          label="Agents healthy"
          value={agentsQuery.data ? `${agents.filter((a) => a.enabled).length - failing} / ${agents.length}` : "…"}
          hint={failing ? `${failing} failing on last run` : undefined}
          tone={failing ? "crit" : undefined}
          to="/agents"
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <section className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="font-semibold">Latest open findings</h2>
            <Link to="/findings" className="text-xs text-accent">
              All findings →
            </Link>
          </div>
          {feedQuery.data && feedQuery.data.length === 0 && (
            <p className="text-sm text-slate-500 dark:text-slate-400">Nothing open — every agent's last run came back clean.</p>
          )}
          <ul className="flex flex-col divide-y divide-slate-100 dark:divide-slate-800">
            {(feedQuery.data ?? []).map((f) => (
              <li key={f.id} className="flex items-start gap-2 py-2">
                <span
                  className={`mt-0.5 shrink-0 rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${SEVERITY_BADGE[f.severity]}`}
                >
                  {f.severity}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm font-medium">{f.title}</div>
                  <div className="truncate text-xs text-slate-500 dark:text-slate-400">{f.summary}</div>
                </div>
                <span className="shrink-0 text-[11px] text-slate-400">{relativeTime(f.last_seen_at)}</span>
              </li>
            ))}
          </ul>
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
          <h2 className="mb-3 font-semibold">Agents</h2>
          <ul className="flex flex-col gap-2">
            {agents.map((agent) => {
              const run = latestRun.get(agent.id);
              const state = !agent.enabled ? "disabled" : run?.status ?? "never run";
              const dot =
                state === "success" ? "bg-good" : state === "error" ? "bg-crit" : state === "running" ? "bg-accent" : "bg-slate-300";
              return (
                <li key={agent.id} className="flex items-center gap-2 text-sm">
                  <span className={`h-2 w-2 shrink-0 rounded-full ${dot}`} />
                  <span className="min-w-0 flex-1 truncate">{agent.name}</span>
                  <span className="shrink-0 text-xs text-slate-400" title={run?.error ?? undefined}>
                    {state === "success" || state === "error" ? `${state} · ${relativeTime(run?.finished_at ?? run?.started_at)}` : state}
                  </span>
                </li>
              );
            })}
          </ul>
        </section>
      </div>
    </div>
  );
}

function Tile({
  label,
  value,
  hint,
  tone,
  to,
}: {
  label: string;
  value: string | number;
  hint?: string;
  tone?: "crit" | "warn";
  to: string;
}) {
  const color = tone === "crit" ? "text-crit" : tone === "warn" ? "text-warn" : "";
  return (
    <Link
      to={to}
      className="rounded-xl border border-slate-200 bg-white p-4 hover:border-slate-300 dark:border-slate-800 dark:bg-slate-900 dark:hover:border-slate-700"
    >
      <div className="text-[11px] font-medium uppercase tracking-wide text-slate-400">{label}</div>
      <div className={`mt-1 text-2xl font-semibold tabular-nums ${color}`}>{value}</div>
      {hint && <div className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">{hint}</div>}
    </Link>
  );
}
