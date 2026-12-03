import { useQuery } from "@tanstack/react-query";

import FindingsList from "../components/FindingsList";
import { apiGet } from "../lib/api";
import type { Finding } from "../lib/types";

export default function Resources() {
  const queryKey = ["findings", "resources"];
  const findingsQuery = useQuery({
    queryKey,
    queryFn: () => apiGet<Finding[]>("/findings?entity_type=node&entity_type=cluster&limit=200"),
    refetchInterval: 15_000,
  });

  return (
    <div>
      <h1 className="mb-1 text-xl font-semibold">Resources</h1>
      <p className="mb-4 max-w-xl text-sm text-slate-500 dark:text-slate-400">
        Node and cluster health findings from the Resource Health Agent — CPU, free memory, and
        Striim version skew. Per-node trend charts are still to come.
      </p>

      {findingsQuery.isLoading && <p className="text-sm text-slate-500">Loading…</p>}
      {findingsQuery.isError && <p className="text-sm text-crit">Failed to load findings.</p>}
      {findingsQuery.data && <FindingsList findings={findingsQuery.data} queryKey={queryKey} />}
    </div>
  );
}
