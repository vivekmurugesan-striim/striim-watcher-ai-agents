import { useMutation, useQueryClient } from "@tanstack/react-query";

import { apiPatch } from "../lib/api";
import { relativeTime, SEVERITY_BADGE } from "../lib/format";
import type { Finding, FindingStatus } from "../lib/types";

const STATUS_LABELS: Record<FindingStatus, string> = {
  new: "New",
  ack: "Acknowledged",
  snoozed: "Snoozed",
  resolved: "Resolved",
};

export default function FindingsList({
  findings,
  queryKey,
  emptyText = "No findings yet.",
}: {
  findings: Finding[];
  queryKey: unknown[];
  emptyText?: string;
}) {
  const queryClient = useQueryClient();
  const updateMutation = useMutation({
    mutationFn: ({ id, status }: { id: string; status: FindingStatus }) =>
      apiPatch<Finding>(`/findings/${id}`, { status }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey }),
  });

  if (findings.length === 0) {
    return <p className="text-sm text-slate-500 dark:text-slate-400">{emptyText}</p>;
  }

  return (
    <div className="flex flex-col gap-2">
      {findings.map((finding) => (
        <div
          key={finding.id}
          className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900"
        >
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${SEVERITY_BADGE[finding.severity]}`}
                >
                  {finding.severity}
                </span>
                <span className="font-medium">{finding.title}</span>
                <span className="text-xs text-slate-400">
                  {finding.entity_type} · {finding.entity_name}
                </span>
              </div>
              <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">{finding.summary}</p>
              {finding.recommended_action && (
                <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  <span className="font-medium">Recommended:</span> {finding.recommended_action}
                </p>
              )}
            </div>
            <div className="flex shrink-0 flex-col items-end gap-1.5">
              <span className="text-xs text-slate-400">{STATUS_LABELS[finding.status]}</span>
              <span className="text-[11px] text-slate-400" title={`First seen ${finding.created_at}`}>
                {finding.occurrence_count > 1 ? `Seen ${finding.occurrence_count}× · ` : ""}
                last {relativeTime(finding.last_seen_at)}
              </span>
              <div className="flex gap-1">
                {finding.status !== "ack" && (
                  <button
                    onClick={() => updateMutation.mutate({ id: finding.id, status: "ack" })}
                    className="rounded-md border border-slate-200 px-2 py-1 text-xs dark:border-slate-700"
                  >
                    Ack
                  </button>
                )}
                {finding.status !== "snoozed" && (
                  <button
                    onClick={() => updateMutation.mutate({ id: finding.id, status: "snoozed" })}
                    className="rounded-md border border-slate-200 px-2 py-1 text-xs dark:border-slate-700"
                  >
                    Snooze
                  </button>
                )}
                {finding.status !== "resolved" && (
                  <button
                    onClick={() => updateMutation.mutate({ id: finding.id, status: "resolved" })}
                    className="rounded-md border border-slate-200 px-2 py-1 text-xs dark:border-slate-700"
                  >
                    Resolve
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
