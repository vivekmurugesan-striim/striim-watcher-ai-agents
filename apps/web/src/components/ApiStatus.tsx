import { useQuery } from "@tanstack/react-query";

import { apiGet } from "../lib/api";

export default function ApiStatus() {
  const { data, isLoading, isError } = useQuery({
    queryKey: ["ping"],
    queryFn: () => apiGet<{ status: string }>("/ping"),
    retry: 1,
  });

  const label = isLoading ? "checking…" : isError ? "unreachable" : data?.status === "ok" ? "connected" : "unknown";
  const dotClass = isLoading ? "bg-slate-400" : isError ? "bg-crit" : "bg-good";

  return (
    <span className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-white px-3 py-1 text-xs text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-400">
      <span className={`h-1.5 w-1.5 rounded-full ${dotClass}`} />
      API: {label}
    </span>
  );
}
