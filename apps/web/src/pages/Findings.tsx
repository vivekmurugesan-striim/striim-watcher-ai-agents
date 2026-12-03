import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";

import FindingsList from "../components/FindingsList";
import { apiGet } from "../lib/api";
import { OPEN_STATUSES } from "../lib/format";
import type { Agent, Finding } from "../lib/types";

const SELECT =
  "rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900";

/** Status filter values: one status, "open" (anything not resolved) or "all". */
const STATUS_OPTIONS: [string, string][] = [
  ["new", "New"],
  ["open", "Open (new, acknowledged or snoozed)"],
  ["ack", "Acknowledged"],
  ["snoozed", "Snoozed"],
  ["resolved", "Resolved"],
  ["all", "All statuses"],
];

export default function Findings() {
  // Filters live in the URL so a filtered view can be linked to (e.g. from an agent's card).
  const [search, setSearch] = useSearchParams();
  const agentKey = search.get("agent") ?? "";
  const severity = search.get("severity") ?? "";
  const status = search.get("status") ?? "new";
  const kind = search.get("kind") ?? "";

  const setFilter = (name: string, value: string, fallback = "") => {
    const next = new URLSearchParams(search);
    if (value === fallback) next.delete(name);
    else next.set(name, value);
    setSearch(next, { replace: true });
  };

  const agentsQuery = useQuery({
    queryKey: ["agents"],
    queryFn: () => apiGet<Agent[]>("/agents"),
  });
  const agent = agentsQuery.data?.find((a) => a.key === agentKey);
  const unknownAgent = agentKey !== "" && agentsQuery.isSuccess && agent === undefined;

  const params = new URLSearchParams();
  if (agent) params.set("agent_id", agent.id);
  if (severity) params.set("severity", severity);
  if (status === "open") OPEN_STATUSES.forEach((s) => params.append("status", s));
  else if (status !== "all") params.set("status", status);
  if (kind) params.set("kind", kind);
  const queryKey = ["findings", agent?.id ?? "", severity, status, kind];

  const findingsQuery = useQuery({
    queryKey,
    queryFn: () => apiGet<Finding[]>(`/findings?${params.toString()}`),
    // Wait for the agent's id before querying, or the first page would ignore the agent filter.
    enabled: agentKey === "" || agent !== undefined,
    refetchInterval: 15_000,
  });

  return (
    <div>
      <h1 className="mb-1 text-xl font-semibold">Findings</h1>
      <p className="mb-4 max-w-xl text-sm text-slate-500 dark:text-slate-400">
        Everything every agent has produced. Alerts are conditions that are true right now and resolve
        themselves once they clear; insights are the Cross-Table Correlator's analyses, which stay open
        until you resolve them. Ask a follow-up on any of them.
      </p>

      <div className="mb-4 flex flex-wrap gap-2">
        <select
          value={agentKey}
          onChange={(e) => setFilter("agent", e.target.value)}
          aria-label="Agent"
          className={SELECT}
        >
          <option value="">All agents</option>
          {agentsQuery.data?.map((a) => (
            <option key={a.key} value={a.key}>
              {a.name}
            </option>
          ))}
          {unknownAgent && <option value={agentKey}>{agentKey} (unknown)</option>}
        </select>
        <select value={kind} onChange={(e) => setFilter("kind", e.target.value)} aria-label="Type" className={SELECT}>
          <option value="">Alerts and insights</option>
          <option value="alert">Alerts</option>
          <option value="insight">Insights</option>
        </select>
        <select
          value={severity}
          onChange={(e) => setFilter("severity", e.target.value)}
          aria-label="Severity"
          className={SELECT}
        >
          <option value="">All severities</option>
          <option value="critical">Critical</option>
          <option value="warning">Warning</option>
          <option value="info">Info</option>
        </select>
        <select
          value={status}
          onChange={(e) => setFilter("status", e.target.value, "new")}
          aria-label="Status"
          className={SELECT}
        >
          {STATUS_OPTIONS.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
        {search.toString() !== "" && (
          <button
            onClick={() => setSearch(new URLSearchParams(), { replace: true })}
            className="px-1 text-sm text-slate-400 hover:text-accent"
          >
            Clear filters
          </button>
        )}
      </div>

      {agent && agent.description && (
        <p className="mb-3 text-xs text-slate-500 dark:text-slate-400">
          <span className="font-medium text-slate-600 dark:text-slate-300">{agent.name}:</span> {agent.description}
        </p>
      )}
      {unknownAgent && (
        <p className="mb-3 text-sm text-warn">There's no agent with the key "{agentKey}".</p>
      )}

      {(findingsQuery.isLoading || (agentKey !== "" && agentsQuery.isLoading)) && (
        <p className="text-sm text-slate-500">Loading…</p>
      )}
      {(findingsQuery.isError || agentsQuery.isError) && <p className="text-sm text-crit">Failed to load findings.</p>}
      {findingsQuery.data && !unknownAgent && (
        <FindingsList
          findings={findingsQuery.data}
          queryKey={queryKey}
          emptyText={agent ? `No findings from ${agent.name} match these filters.` : "No findings match these filters."}
        />
      )}
    </div>
  );
}
