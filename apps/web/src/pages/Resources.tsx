import { useQuery } from "@tanstack/react-query";

import FindingsList from "../components/FindingsList";
import Sparkline from "../components/Sparkline";
import { UnavailableTables, WarehouseError } from "../components/WarehouseNotice";
import { apiGet } from "../lib/api";
import { formatBytes, formatNumber, relativeTime } from "../lib/format";
import type { Finding, NodesResponse, NodeSummary } from "../lib/types";

const CPU_WARNING_PCT = 80;

export default function Resources() {
  const queryKey = ["findings", "resources"];
  const findingsQuery = useQuery({
    queryKey,
    queryFn: () => apiGet<Finding[]>("/findings?entity_type=node&entity_type=cluster&limit=200"),
    refetchInterval: 15_000,
  });
  const nodesQuery = useQuery({
    queryKey: ["resources", "nodes"],
    queryFn: () => apiGet<NodesResponse>("/resources/nodes?hours=24"),
    refetchInterval: 60_000,
    retry: false,
  });
  const data = nodesQuery.data;

  return (
    <div>
      <h1 className="mb-1 text-xl font-semibold">Resources</h1>
      <p className="mb-4 max-w-2xl text-sm text-slate-500 dark:text-slate-400">
        Each Striim node's CPU and free memory over the last 24 hours, read live from the warehouse,
        with findings from the Resource Health Agent below.
        {data?.as_of && <> Latest poll: {relativeTime(data.as_of)}.</>}
      </p>

      {nodesQuery.isLoading && <p className="mb-4 text-sm text-slate-500">Loading…</p>}
      {nodesQuery.isError && <WarehouseError error={nodesQuery.error} />}
      {data && (
        <>
          <UnavailableTables tables={data.unavailable_tables} />
          {data.nodes.length === 0 && !data.unavailable_tables.includes("striim_mon_node_cluster") && (
            <p className="mb-4 text-sm text-slate-500">StriimWatcher hasn't reported any nodes yet.</p>
          )}
          <div className="mb-4 grid gap-4 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
            {data.nodes.map((node) => (
              <NodeCard key={node.node_name} node={node} />
            ))}
          </div>
          {(data.memory.length > 0 || data.disks.length > 0) && (
            <section className="mb-5 rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <h2 className="mb-1 font-semibold">Cluster memory and disk</h2>
              <p className="mb-3 text-xs text-slate-500 dark:text-slate-400">
                Latest values from striim_mon_system_configuration, which doesn't record which node they come from.
              </p>
              <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
                <dl className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 gap-y-1 text-sm">
                  {data.memory.map((m) => (
                    <div key={m.name} className="contents">
                      <dt className="truncate text-slate-500 dark:text-slate-400">{m.name.replace(/ \(bytes\)$/, "")}</dt>
                      <dd className="text-right tabular-nums">{formatBytes(m.value_bytes)}</dd>
                    </div>
                  ))}
                </dl>
                <ul className="flex flex-col gap-2 text-sm">
                  {data.disks.map((d) => {
                    const pct = d.used_bytes !== null && d.total_bytes ? (d.used_bytes / d.total_bytes) * 100 : null;
                    return (
                      <li key={d.mount}>
                        <div className="flex justify-between gap-2">
                          <span className="truncate font-mono text-xs">{d.mount}</span>
                          <span className="text-xs tabular-nums text-slate-500 dark:text-slate-400">
                            {formatBytes(d.used_bytes)} of {formatBytes(d.total_bytes)}
                          </span>
                        </div>
                        <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                          <div
                            className={`h-full ${pct !== null && pct >= 90 ? "bg-crit" : pct !== null && pct >= 80 ? "bg-warn" : "bg-accent"}`}
                            style={{ width: `${Math.min(pct ?? 0, 100)}%` }}
                          />
                        </div>
                      </li>
                    );
                  })}
                </ul>
              </div>
            </section>
          )}
        </>
      )}

      <h2 className="mb-2 font-semibold">Findings</h2>
      {findingsQuery.isLoading && <p className="text-sm text-slate-500">Loading…</p>}
      {findingsQuery.isError && <p className="text-sm text-crit">Failed to load findings.</p>}
      {findingsQuery.data && (
        <FindingsList findings={findingsQuery.data} queryKey={queryKey} emptyText="No node or cluster findings." />
      )}
    </div>
  );
}

function NodeCard({ node }: { node: NodeSummary }) {
  const cpuTone = node.cpu_percent !== null && node.cpu_percent >= CPU_WARNING_PCT ? "text-warn" : "";
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-semibold">{node.node_name}</h2>
        <span className="text-xs text-slate-400">
          {node.striim_version ?? "unknown version"}
          {node.uptime && ` · up ${node.uptime}`}
        </span>
      </div>
      <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)] gap-4">
        <div>
          <div className="flex items-baseline justify-between text-[11px] font-medium uppercase tracking-wide text-slate-400">
            CPU — 24h
            <span className={`text-sm font-semibold normal-case tabular-nums text-slate-700 dark:text-slate-200 ${cpuTone}`}>
              {node.cpu_percent === null ? "—" : `${formatNumber(node.cpu_percent)}%`}
            </span>
          </div>
          <Sparkline
            values={node.points.map((p) => p.cpu_percent)}
            threshold={CPU_WARNING_PCT}
            label={`CPU for ${node.node_name} over 24 hours`}
          />
        </div>
        <div>
          <div className="flex items-baseline justify-between text-[11px] font-medium uppercase tracking-wide text-slate-400">
            Free memory
            <span className="text-sm font-semibold normal-case tabular-nums text-slate-700 dark:text-slate-200">
              {formatBytes(node.free_mem_bytes)}
            </span>
          </div>
          <Sparkline
            values={node.points.map((p) => p.free_mem_bytes)}
            label={`Free memory for ${node.node_name} over 24 hours`}
          />
        </div>
      </div>
    </section>
  );
}
