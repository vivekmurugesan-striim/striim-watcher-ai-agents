import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";

import FindingsList from "../components/FindingsList";
import { UnavailableTables, WarehouseError } from "../components/WarehouseNotice";
import { apiGet } from "../lib/api";
import { formatNumber, openFindingsPath, relativeTime, SEVERITY_BADGE, worstSeverity } from "../lib/format";
import type { ConnectorComponent, ConnectorTypeUsage, ConnectorUsageResponse, Finding } from "../lib/types";

const CONNECTOR_ENTITY_TYPES = ["source", "target"];

export default function Connectors() {
  const usageQuery = useQuery({
    queryKey: ["connector-usage"],
    queryFn: () => apiGet<ConnectorUsageResponse>("/connectors/usage?hours=24"),
    refetchInterval: 60_000,
    retry: false,
  });
  const findingsKey = ["findings", "connectors"];
  const findingsQuery = useQuery({
    queryKey: findingsKey,
    queryFn: () => apiGet<Finding[]>(openFindingsPath(CONNECTOR_ENTITY_TYPES)),
    refetchInterval: 15_000,
  });

  const findingsByComponent = useMemo(() => {
    const grouped = new Map<string, Finding[]>();
    for (const f of findingsQuery.data ?? []) {
      const key = `${f.entity_type}:${f.entity_name}`;
      grouped.set(key, [...(grouped.get(key) ?? []), f]);
    }
    return grouped;
  }, [findingsQuery.data]);

  const usage = usageQuery.data;

  return (
    <div>
      <h1 className="mb-1 text-xl font-semibold">Connectors</h1>
      <p className="mb-4 max-w-2xl text-sm text-slate-500 dark:text-slate-400">
        Which source and target adapters this deployment uses, how each component is performing right
        now, and what the Connector Usage Agent has flagged.
        {usage?.as_of && <> Latest poll: {relativeTime(usage.as_of)}.</>}
      </p>

      {usageQuery.isLoading && <p className="text-sm text-slate-500">Loading…</p>}
      {usageQuery.isError && <WarehouseError error={usageQuery.error} />}
      {usage && (
        <>
          <UnavailableTables tables={usage.unavailable_tables} />
          <div className="mb-5 grid gap-4 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
            <UsageShare title="Sources" types={usage.types.filter((t) => t.role === "source")} />
            <UsageShare title="Targets" types={usage.types.filter((t) => t.role === "target")} />
          </div>
          <ComponentsTable components={usage.components} findingsByComponent={findingsByComponent} />
        </>
      )}

      <h2 className="mb-2 mt-6 font-semibold">Open connector findings</h2>
      {findingsQuery.isError && <p className="text-sm text-crit">Failed to load findings.</p>}
      {findingsQuery.data && (
        <FindingsList
          findings={findingsQuery.data}
          queryKey={findingsKey}
          emptyText="No open findings for any source or target."
        />
      )}
    </div>
  );
}

function UsageShare({ title, types }: { title: string; types: ConnectorTypeUsage[] }) {
  const total = types.reduce((sum, t) => sum + t.component_count, 0);
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
      <h2 className="mb-3 text-[11px] font-medium uppercase tracking-wide text-slate-400">
        {title} by adapter type — last 24h
      </h2>
      {types.length === 0 ? (
        <p className="text-xs text-slate-400">No adapter types reported.</p>
      ) : (
        <div className="flex flex-col gap-2">
          {types.map((t) => {
            const pct = total ? (t.component_count / total) * 100 : 0;
            return (
              <div key={t.connector_type}>
                <div className="mb-0.5 flex justify-between text-xs">
                  <span className="font-medium">{t.connector_type}</span>
                  <span className="tabular-nums text-slate-500 dark:text-slate-400">
                    {t.component_count} component{t.component_count === 1 ? "" : "s"} · {t.app_count} app
                    {t.app_count === 1 ? "" : "s"}
                  </span>
                </div>
                <div className="h-1.5 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                  <div className="h-full rounded-full bg-accent" style={{ width: `${pct}%` }} />
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

function ComponentsTable({
  components,
  findingsByComponent,
}: {
  components: ConnectorComponent[];
  findingsByComponent: Map<string, Finding[]>;
}) {
  if (components.length === 0) {
    return (
      <p className="text-sm text-slate-500 dark:text-slate-400">
        No per-component metrics — StriimWatcher's source/target information tables are empty.
      </p>
    );
  }
  return (
    <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
      <table className="w-full min-w-[820px] text-sm">
        <thead>
          <tr className="whitespace-nowrap border-b border-slate-200 text-left text-[11px] uppercase tracking-wide text-slate-400 dark:border-slate-800">
            <th className="px-3 py-2 font-medium">Component</th>
            <th className="px-3 py-2 font-medium">Role</th>
            <th className="px-3 py-2 font-medium">Adapter</th>
            <th className="px-3 py-2 text-right font-medium">Events/s</th>
            <th className="px-3 py-2 text-right font-medium">CPU</th>
            <th className="px-3 py-2 text-right font-medium">Read lag</th>
            <th className="px-3 py-2 text-right font-medium">Discarded</th>
            <th className="px-3 py-2 font-medium">Findings</th>
          </tr>
        </thead>
        <tbody>
          {components.map((c) => {
            const findings = findingsByComponent.get(`${c.role}:${c.component_name}`) ?? [];
            const worst = worstSeverity(findings);
            return (
              <tr
                key={`${c.role}-${c.app_name}-${c.component_name}`}
                className="border-b border-slate-100 last:border-0 dark:border-slate-800"
              >
                <td className="px-3 py-2.5">
                  <div className="font-medium [overflow-wrap:anywhere]">{c.component_name}</div>
                  <div className="text-xs text-slate-400 [overflow-wrap:anywhere]">{c.app_name}</div>
                </td>
                <td className="px-3 py-2.5 text-xs capitalize text-slate-500 dark:text-slate-400">{c.role}</td>
                <td className="px-3 py-2.5 text-xs">{c.connector_type ?? "—"}</td>
                <td className="px-3 py-2.5 text-right tabular-nums">{formatNumber(c.event_rate, 1)}</td>
                <td className="px-3 py-2.5 text-right tabular-nums">{formatNumber(c.cpu_rate, 2)}</td>
                <td className="whitespace-nowrap px-3 py-2.5 text-right tabular-nums">
                  {c.role !== "source" ? "" : c.read_lag_minutes == null ? "—" : `${formatNumber(c.read_lag_minutes, 1)} min`}
                </td>
                <td
                  className={`px-3 py-2.5 text-right tabular-nums ${c.discarded_events ? "text-warn" : ""}`}
                >
                  {c.role === "target" ? formatNumber(c.discarded_events) : ""}
                </td>
                <td className="px-3 py-2.5">
                  {worst ? (
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${SEVERITY_BADGE[worst]}`}
                    >
                      {findings.length} open
                    </span>
                  ) : (
                    <span className="text-xs text-slate-400">—</span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
