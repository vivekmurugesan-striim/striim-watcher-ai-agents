import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { apiGet, apiPatch, apiPost } from "../lib/api";
import type { Agent, AgentRun, AgentUpdate } from "../lib/types";

export default function Agents() {
  const agentsQuery = useQuery({
    queryKey: ["agents"],
    queryFn: () => apiGet<Agent[]>("/agents"),
    refetchInterval: 10_000,
  });

  return (
    <div>
      <div className="mb-1 flex items-center gap-3">
        <h1 className="text-xl font-semibold">Agents</h1>
      </div>
      <p className="mb-4 max-w-xl text-sm text-slate-500 dark:text-slate-400">
        One row per agent registered in code, kept in sync automatically. Toggle, reschedule, or
        trigger a run on demand; each agent reads the default data source and calls the default AI
        provider unless it's been given its own.
      </p>

      {agentsQuery.isLoading && <p className="text-sm text-slate-500">Loading…</p>}
      {agentsQuery.isError && <p className="text-sm text-crit">Failed to load agents.</p>}
      {agentsQuery.data && agentsQuery.data.length === 0 && (
        <p className="text-sm text-slate-500 dark:text-slate-400">
          No agents registered yet. The five built-in agents land in Phase 3/4 — this screen will
          populate itself the moment the first one does.
        </p>
      )}
      {agentsQuery.data && agentsQuery.data.length > 0 && (
        <div className="flex flex-col gap-3">
          {agentsQuery.data.map((agent) => (
            <AgentCard key={agent.id} agent={agent} />
          ))}
        </div>
      )}
    </div>
  );
}

function AgentCard({ agent }: { agent: Agent }) {
  const queryClient = useQueryClient();
  const [schedule, setSchedule] = useState(agent.schedule_cron);
  const [showRuns, setShowRuns] = useState(false);

  const updateMutation = useMutation({
    mutationFn: (payload: AgentUpdate) => apiPatch<Agent>(`/agents/${agent.key}`, payload),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["agents"] }),
  });

  const runMutation = useMutation({
    mutationFn: () => apiPost<AgentRun>(`/agents/${agent.key}/run`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["agent-runs", agent.key] }),
  });

  const runsQuery = useQuery({
    queryKey: ["agent-runs", agent.key],
    queryFn: () => apiGet<AgentRun[]>(`/agent-runs?agent_key=${agent.key}&limit=5`),
    enabled: showRuns,
  });

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
      <div className="flex items-center gap-3">
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={agent.enabled}
            onChange={(e) => updateMutation.mutate({ enabled: e.target.checked })}
          />
        </label>
        <div className="flex-1">
          <div className="flex items-center gap-2">
            <span className="font-medium">{agent.name}</span>
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] uppercase text-slate-500 dark:bg-slate-800 dark:text-slate-400">
              {agent.category}
            </span>
            {!agent.is_registered && (
              <span className="rounded-full bg-warn/10 px-2 py-0.5 text-[10px] font-semibold uppercase text-warn">
                not registered
              </span>
            )}
          </div>
          <code className="text-xs text-slate-400">{agent.key}</code>
        </div>
        <input
          value={schedule}
          onChange={(e) => setSchedule(e.target.value)}
          onBlur={() => schedule !== agent.schedule_cron && updateMutation.mutate({ schedule_cron: schedule })}
          className="w-36 rounded-lg border border-slate-200 bg-transparent px-2 py-1 font-mono text-xs dark:border-slate-700"
        />
        <button
          onClick={() => runMutation.mutate()}
          disabled={!agent.is_registered || runMutation.isPending}
          className="rounded-md border border-slate-200 px-2 py-1 text-xs disabled:opacity-40 dark:border-slate-700"
        >
          {runMutation.isPending ? "Starting…" : "Run now"}
        </button>
        <button
          onClick={() => setShowRuns((v) => !v)}
          className="rounded-md border border-slate-200 px-2 py-1 text-xs dark:border-slate-700"
        >
          {showRuns ? "Hide runs" : "Runs"}
        </button>
      </div>

      {showRuns && (
        <div className="mt-3 border-t border-slate-100 pt-3 dark:border-slate-800">
          {runsQuery.isLoading && <p className="text-xs text-slate-400">Loading…</p>}
          {runsQuery.data && runsQuery.data.length === 0 && (
            <p className="text-xs text-slate-400">No runs yet.</p>
          )}
          {runsQuery.data && runsQuery.data.length > 0 && (
            <table className="w-full text-xs">
              <tbody>
                {runsQuery.data.map((run) => (
                  <tr key={run.id}>
                    <td className="pr-3 py-1">
                      <span
                        className={
                          run.status === "success"
                            ? "text-good"
                            : run.status === "error"
                              ? "text-crit"
                              : "text-slate-400"
                        }
                      >
                        {run.status}
                      </span>
                    </td>
                    <td className="pr-3 py-1 text-slate-400">{new Date(run.started_at).toLocaleString()}</td>
                    <td className="py-1 text-slate-400">{run.error ?? ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  );
}
