import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import FollowUpThread from "./FollowUpThread";
import QueryList from "./QueryList";
import { apiGet, apiPatch } from "../lib/api";
import { agentFindingsPath, evidenceQueries, INSIGHT_BADGE, relativeTime, SEVERITY_BADGE } from "../lib/format";
import type { Agent, Finding, FindingStatus } from "../lib/types";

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
  if (findings.length === 0) {
    return <p className="text-sm text-slate-500 dark:text-slate-400">{emptyText}</p>;
  }
  return (
    <div className="flex flex-col gap-2">
      {findings.map((finding) => (
        <FindingCard key={finding.id} finding={finding} queryKey={queryKey} />
      ))}
    </div>
  );
}

function stringList(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : [];
}

function FindingCard({ finding, queryKey }: { finding: Finding; queryKey: unknown[] }) {
  const queryClient = useQueryClient();
  const [panel, setPanel] = useState<"evidence" | "ask" | null>(null);
  // Shared with the other screens' agents query, so this costs one request per page, not per card.
  const agentsQuery = useQuery({ queryKey: ["agents"], queryFn: () => apiGet<Agent[]>("/agents") });
  const agent = agentsQuery.data?.find((a) => a.id === finding.agent_id);
  const updateMutation = useMutation({
    mutationFn: ({ id, status }: { id: string; status: FindingStatus }) =>
      apiPatch<Finding>(`/findings/${id}`, { status }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey }),
  });

  const queries = evidenceQueries(finding.evidence);
  const related = stringList(finding.evidence["related_findings"]);
  const sample = typeof finding.evidence["sample_message"] === "string" ? String(finding.evidence["sample_message"]) : "";
  const context = typeof finding.evidence["sample_context"] === "string" ? String(finding.evidence["sample_context"]) : "";
  const hasEvidence = queries.length > 0 || related.length > 0 || sample !== "";
  const toggle = (next: "evidence" | "ask") => setPanel(panel === next ? null : next);

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${SEVERITY_BADGE[finding.severity]}`}
            >
              {finding.severity}
            </span>
            {finding.kind === "insight" && (
              <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${INSIGHT_BADGE}`}>
                Insight
              </span>
            )}
            <span className="font-medium">{finding.title}</span>
          </div>
          <div className="mt-0.5 flex flex-wrap gap-x-1.5 text-xs text-slate-400">
            <span className="[overflow-wrap:anywhere]">
              {finding.entity_type} · {finding.entity_name}
            </span>
            {agent && (
              <>
                <span aria-hidden>·</span>
                <span>
                  by{" "}
                  <Link
                    to={agentFindingsPath(agent.key)}
                    title={`Show ${agent.name}'s open findings`}
                    className="underline decoration-dotted underline-offset-2 hover:text-accent"
                  >
                    {agent.name}
                  </Link>
                </span>
              </>
            )}
          </div>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">{finding.summary}</p>
          {finding.recommended_action && (
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              <span className="font-medium">Recommended:</span> {finding.recommended_action}
            </p>
          )}
          <div className="mt-2 flex gap-3 text-xs">
            {hasEvidence && (
              <button onClick={() => toggle("evidence")} className="text-accent" aria-expanded={panel === "evidence"}>
                {panel === "evidence" ? "Hide evidence" : "Evidence"}
              </button>
            )}
            <button onClick={() => toggle("ask")} className="text-accent" aria-expanded={panel === "ask"}>
              {panel === "ask" ? "Hide questions" : "Ask a follow-up"}
            </button>
            <Link
              to={`/chat?finding=${encodeURIComponent(finding.id)}`}
              className="text-accent"
              title="Ask about this finding in Chat, alongside your other findings and deployment data"
            >
              Discuss in Chat
            </Link>
          </div>
        </div>
        <div className="flex shrink-0 flex-col items-end gap-1.5">
          <span className="text-xs text-slate-400">{STATUS_LABELS[finding.status]}</span>
          <span className="text-[11px] text-slate-400" title={`First seen ${finding.created_at}`}>
            {finding.occurrence_count > 1 ? `Seen ${finding.occurrence_count}× · ` : ""}
            last {relativeTime(finding.last_seen_at)}
          </span>
          <div className="flex gap-1">
            {(["ack", "snoozed", "resolved"] as const)
              .filter((s) => finding.status !== s)
              .map((s) => (
                <button
                  key={s}
                  onClick={() => updateMutation.mutate({ id: finding.id, status: s })}
                  className="rounded-md border border-slate-200 px-2 py-1 text-xs dark:border-slate-700"
                >
                  {s === "ack" ? "Ack" : s === "snoozed" ? "Snooze" : "Resolve"}
                </button>
              ))}
          </div>
        </div>
      </div>

      {panel === "evidence" && (
        <div className="mt-3 flex flex-col gap-3 border-t border-slate-100 pt-3 text-sm dark:border-slate-800">
          {related.length > 0 && (
            <div>
              <h4 className="mb-1 text-[11px] font-medium uppercase tracking-wide text-slate-400">Related findings</h4>
              <ul className="list-disc pl-5 text-slate-600 dark:text-slate-300">
                {related.map((t) => (
                  <li key={t}>{t}</li>
                ))}
              </ul>
            </div>
          )}
          {sample && (
            <div>
              <h4 className="mb-1 text-[11px] font-medium uppercase tracking-wide text-slate-400">Latest log entry</h4>
              <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded bg-slate-50 p-2 font-mono text-[11px] text-slate-700 dark:bg-slate-950 dark:text-slate-300">
                {sample}
                {context && `\n\n${context}`}
              </pre>
            </div>
          )}
          {queries.length > 0 && (
            <div>
              <h4 className="mb-1 text-[11px] font-medium uppercase tracking-wide text-slate-400">
                Supporting queries
              </h4>
              <QueryList queries={queries} />
            </div>
          )}
        </div>
      )}
      {panel === "ask" && <FollowUpThread findingId={finding.id} />}
    </div>
  );
}
