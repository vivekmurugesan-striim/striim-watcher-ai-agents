import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import FindingsList from "../components/FindingsList";
import { apiGet } from "../lib/api";
import type { Finding, FindingStatus, Severity } from "../lib/types";

export default function Findings() {
  const [severity, setSeverity] = useState<Severity | "">("");
  const [status, setStatus] = useState<FindingStatus | "">("new");

  const params = new URLSearchParams();
  if (severity) params.set("severity", severity);
  if (status) params.set("status", status);
  const queryKey = ["findings", severity, status];

  const findingsQuery = useQuery({
    queryKey,
    queryFn: () => apiGet<Finding[]>(`/findings?${params.toString()}`),
    refetchInterval: 15_000,
  });

  return (
    <div>
      <h1 className="mb-1 text-xl font-semibold">Findings</h1>
      <p className="mb-4 max-w-xl text-sm text-slate-500 dark:text-slate-400">
        Everything every agent has produced, across resources, pipelines, and connectors alike.
      </p>

      <div className="mb-4 flex gap-2">
        <select
          value={severity}
          onChange={(e) => setSeverity(e.target.value as Severity | "")}
          className="rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 text-sm dark:border-slate-700"
        >
          <option value="">All severities</option>
          <option value="critical">Critical</option>
          <option value="warning">Warning</option>
          <option value="info">Info</option>
        </select>
        <select
          value={status}
          onChange={(e) => setStatus(e.target.value as FindingStatus | "")}
          className="rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 text-sm dark:border-slate-700"
        >
          <option value="">All statuses</option>
          <option value="new">New</option>
          <option value="ack">Acknowledged</option>
          <option value="snoozed">Snoozed</option>
          <option value="resolved">Resolved</option>
        </select>
      </div>

      {findingsQuery.isLoading && <p className="text-sm text-slate-500">Loading…</p>}
      {findingsQuery.isError && <p className="text-sm text-crit">Failed to load findings.</p>}
      {findingsQuery.data && <FindingsList findings={findingsQuery.data} queryKey={queryKey} />}
    </div>
  );
}
