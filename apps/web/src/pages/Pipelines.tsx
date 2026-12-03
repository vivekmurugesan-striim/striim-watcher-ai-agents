import { useQuery } from "@tanstack/react-query";
import { Fragment, type ReactNode, useEffect, useMemo, useRef, useState } from "react";

import FindingsList from "../components/FindingsList";
import Sparkline from "../components/Sparkline";
import { UnavailableTables, WarehouseError } from "../components/WarehouseNotice";
import { apiGet } from "../lib/api";
import {
  findingApp,
  formatNumber,
  openFindingsPath,
  relativeTime,
  SEVERITY_BADGE,
  worstSeverity,
} from "../lib/format";
import type { Finding, PipelineApp, PipelineHistory, PipelinesResponse } from "../lib/types";

const PIPELINE_ENTITY_TYPES = ["application", "pipeline", "striimwatcher"];
const PROBLEM_STATUSES = new Set(["HALT", "CRASH", "UNKNOWN"]);
const LEE_WARNING_MINUTES = 5;

type StatusFilter = "all" | "attention" | "running";

function statusClasses(status: string | null): string {
  const s = (status ?? "").toUpperCase();
  if (s === "RUNNING") return "bg-good/10 text-good";
  if (PROBLEM_STATUSES.has(s)) return "bg-crit/10 text-crit";
  return "bg-slate-200 text-slate-600 dark:bg-slate-700 dark:text-slate-300";
}

/** Lets long "Namespace.App_Name" identifiers wrap after "." or "_" rather
 *  than mid-word or not at all. */
function breakable(name: string): ReactNode {
  return name.split(/(?<=[._])/).map((part, i) => (
    <Fragment key={i}>
      {i > 0 && <wbr />}
      {part}
    </Fragment>
  ));
}

function maxLee(app: PipelineApp): number | null {
  const values = app.paths.map((p) => p.avg_lee_minutes).filter((v): v is number => v !== null);
  return values.length ? Math.max(...values) : null;
}

export default function Pipelines() {
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [selected, setSelected] = useState<string | null>(null);
  const detailRef = useRef<HTMLDivElement>(null);

  // The detail panel sits above a table that can run to dozens of rows, so
  // bring it into view when a row further down is picked.
  useEffect(() => {
    if (selected) detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [selected]);

  const pipelinesQuery = useQuery({
    queryKey: ["pipelines"],
    queryFn: () => apiGet<PipelinesResponse>("/pipelines"),
    refetchInterval: 60_000,
    retry: false,
  });
  const findingsKey = ["findings", "pipelines"];
  const findingsQuery = useQuery({
    queryKey: findingsKey,
    queryFn: () => apiGet<Finding[]>(openFindingsPath(PIPELINE_ENTITY_TYPES)),
    refetchInterval: 15_000,
  });

  const findingsByApp = useMemo(() => {
    const grouped = new Map<string, Finding[]>();
    for (const f of findingsQuery.data ?? []) {
      const app = findingApp(f);
      grouped.set(app, [...(grouped.get(app) ?? []), f]);
    }
    return grouped;
  }, [findingsQuery.data]);

  const silence = (findingsQuery.data ?? []).find((f) => f.entity_type === "striimwatcher");

  const rows = (pipelinesQuery.data?.applications ?? []).filter((app) => {
    if (search && !app.app_name.toLowerCase().includes(search.toLowerCase())) return false;
    const status = (app.status ?? "").toUpperCase();
    if (statusFilter === "running") return status === "RUNNING";
    if (statusFilter === "attention") {
      return PROBLEM_STATUSES.has(status) || app.is_backpressured === true || findingsByApp.has(app.app_name);
    }
    return true;
  });

  return (
    <div>
      <h1 className="mb-1 text-xl font-semibold">Pipelines</h1>
      <p className="mb-4 max-w-2xl text-sm text-slate-500 dark:text-slate-400">
        Every application in StriimWatcher's latest poll, read live from the warehouse, with open
        findings from the Replication Pipeline Agent alongside.
        {pipelinesQuery.data?.as_of && <> Latest poll: {relativeTime(pipelinesQuery.data.as_of)}.</>}
      </p>

      {silence && (
        <div className="mb-4 rounded-xl border border-crit/30 bg-crit/5 p-3 text-sm">
          <span className="font-medium text-crit">{silence.title}.</span> {silence.summary}
        </div>
      )}

      <div className="mb-3 flex flex-wrap gap-2">
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Filter by application name"
          className="w-64 rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 text-sm dark:border-slate-700"
        />
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value as StatusFilter)}
          className="rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 text-sm dark:border-slate-700"
        >
          <option value="all">All applications</option>
          <option value="attention">Needs attention</option>
          <option value="running">Running</option>
        </select>
      </div>

      {selected && (
        <div ref={detailRef} className="mb-4 scroll-mt-4">
          <PipelineDetail
            appName={selected}
            findings={findingsByApp.get(selected) ?? []}
            findingsKey={findingsKey}
            onClose={() => setSelected(null)}
          />
        </div>
      )}

      {pipelinesQuery.isLoading && <p className="text-sm text-slate-500">Loading…</p>}
      {pipelinesQuery.isError && <WarehouseError error={pipelinesQuery.error} />}
      {pipelinesQuery.data && (
        <>
          <UnavailableTables tables={pipelinesQuery.data.unavailable_tables} />
          {rows.length === 0 ? (
            <p className="text-sm text-slate-500 dark:text-slate-400">
              {pipelinesQuery.data.applications.length === 0
                ? "StriimWatcher hasn't reported any applications yet."
                : "No applications match these filters."}
            </p>
          ) : (
            <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
              <table className="w-full min-w-[680px] text-sm">
                <thead>
                  <tr className="border-b border-slate-200 text-left text-[11px] uppercase tracking-wide text-slate-400 dark:border-slate-800">
                    <th className="px-3 py-2 font-medium">Application</th>
                    <th className="px-3 py-2 font-medium">Status</th>
                    <th className="px-3 py-2 font-medium">Source → target</th>
                    <th className="px-3 py-2 text-right font-medium">Max LEE</th>
                    <th className="px-3 py-2 text-right font-medium">Input / output</th>
                    <th className="px-3 py-2 font-medium">Findings</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((app) => (
                    <PipelineRow
                      key={app.app_name}
                      app={app}
                      findings={findingsByApp.get(app.app_name) ?? []}
                      selected={selected === app.app_name}
                      onSelect={() => setSelected(selected === app.app_name ? null : app.app_name)}
                    />
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </div>
  );
}

function PipelineRow({
  app,
  findings,
  selected,
  onSelect,
}: {
  app: PipelineApp;
  findings: Finding[];
  selected: boolean;
  onSelect: () => void;
}) {
  const lee = maxLee(app);
  const worst = worstSeverity(findings);
  const types = [...new Set(app.paths.map((p) => `${p.source_type ?? "?"} → ${p.target_type ?? "?"}`))];
  return (
    <tr
      onClick={onSelect}
      className={`cursor-pointer border-b border-slate-100 last:border-0 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800/50 ${
        selected ? "bg-slate-50 dark:bg-slate-800/50" : ""
      }`}
    >
      <td className="px-3 py-2.5 font-medium">{breakable(app.app_name)}</td>
      <td className="px-3 py-2.5">
        <div className="flex flex-wrap gap-1">
          <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${statusClasses(app.status)}`}>
            {app.status ?? "—"}
          </span>
          {app.is_backpressured && (
            <span className="rounded-full bg-warn/10 px-2 py-0.5 text-[10px] font-semibold text-warn">
              BACKPRESSURE
            </span>
          )}
        </div>
      </td>
      <td className="px-3 py-2.5 text-xs text-slate-500 dark:text-slate-400">
        {types.length === 0 ? "—" : types.slice(0, 2).join(", ")}
        {types.length > 2 && ` +${types.length - 2} more`}
      </td>
      <td
        className={`px-3 py-2.5 text-right tabular-nums ${lee !== null && lee >= LEE_WARNING_MINUTES ? "text-warn" : ""}`}
      >
        {lee === null ? "—" : `${formatNumber(lee, 1)} min`}
      </td>
      <td className="px-3 py-2.5 text-right tabular-nums text-slate-600 dark:text-slate-300">
        {formatNumber(app.total_input)} / {formatNumber(app.total_output)}
      </td>
      <td className="px-3 py-2.5">
        {worst ? (
          <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${SEVERITY_BADGE[worst]}`}>
            {findings.length} open
          </span>
        ) : (
          <span className="text-xs text-slate-400">—</span>
        )}
      </td>
    </tr>
  );
}

function PipelineDetail({
  appName,
  findings,
  findingsKey,
  onClose,
}: {
  appName: string;
  findings: Finding[];
  findingsKey: unknown[];
  onClose: () => void;
}) {
  const historyQuery = useQuery({
    queryKey: ["pipeline-history", appName],
    queryFn: () => apiGet<PipelineHistory>(`/pipelines/${encodeURIComponent(appName)}/history?hours=24`),
    refetchInterval: 60_000,
    retry: false,
  });

  // totalOutput is cumulative: plot events written per poll, and drop the
  // point where a restart reset the counter rather than plotting a negative.
  const outputPerPoll = (historyQuery.data?.throughput ?? []).map((p, i, all) => {
    const prev = all[i - 1]?.total_output;
    if (i === 0 || prev === null || prev === undefined || p.total_output === null) return null;
    const delta = p.total_output - prev;
    return delta >= 0 ? delta : null;
  });

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="font-semibold">{appName}</h2>
        <button onClick={onClose} className="text-xs text-slate-500 hover:text-slate-700 dark:hover:text-slate-300">
          Close
        </button>
      </div>

      {historyQuery.isLoading && <p className="text-sm text-slate-500">Loading the last 24 hours…</p>}
      {historyQuery.isError && <WarehouseError error={historyQuery.error} />}
      {historyQuery.data && (
        <div className="mb-4 grid gap-4 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
          <div>
            <h3 className="mb-1 text-[11px] font-medium uppercase tracking-wide text-slate-400">
              Events written per poll — 24h
            </h3>
            <Sparkline values={outputPerPoll} label={`Events written per poll for ${appName}`} />
          </div>
          <div className="flex flex-col gap-3">
            {historyQuery.data.latency.length === 0 && (
              <p className="text-xs text-slate-400">No end-to-end latency data for this application.</p>
            )}
            {historyQuery.data.latency.map((series) => {
              const values = series.points.map((p) => p.avg_lee_minutes);
              const latest = values[values.length - 1];
              return (
                <div key={`${series.source_name}-${series.target_name}`}>
                  <h3 className="mb-1 flex justify-between text-[11px] font-medium uppercase tracking-wide text-slate-400">
                    <span>
                      LEE {series.source_name} → {series.target_name}
                    </span>
                    <span className="normal-case">{latest != null ? `${formatNumber(latest, 1)} min now` : ""}</span>
                  </h3>
                  <Sparkline
                    values={values}
                    threshold={LEE_WARNING_MINUTES}
                    className="text-accent"
                    label={`End-to-end latency from ${series.source_name} to ${series.target_name}, in minutes`}
                  />
                </div>
              );
            })}
          </div>
        </div>
      )}

      <h3 className="mb-2 text-[11px] font-medium uppercase tracking-wide text-slate-400">Open findings</h3>
      <FindingsList findings={findings} queryKey={findingsKey} emptyText="No open findings for this application." />
    </section>
  );
}
