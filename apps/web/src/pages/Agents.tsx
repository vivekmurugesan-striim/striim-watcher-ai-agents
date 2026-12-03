import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { apiGet, apiPatch, apiPost } from "../lib/api";
import { describeCron } from "../lib/format";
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
        One row per agent registered in code, kept in sync automatically. Click an agent's name to
        see what it does. Toggle, reschedule, or trigger a run on demand; each agent reads the
        default data source and calls the default AI provider unless it's been given its own.
      </p>

      {agentsQuery.isLoading && <p className="text-sm text-slate-500">Loading…</p>}
      {agentsQuery.isError && <p className="text-sm text-crit">Failed to load agents.</p>}
      {agentsQuery.data && agentsQuery.data.length === 0 && (
        <p className="text-sm text-slate-500 dark:text-slate-400">
          No agents registered yet. The API registers the built-in agents when it starts — if this
          stays empty, check the API logs.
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
  const [showDetails, setShowDetails] = useState(false);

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
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => setShowDetails((v) => !v)}
              aria-expanded={showDetails}
              className="text-left font-medium hover:text-accent"
              title="What this agent does"
            >
              {agent.name}
            </button>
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
          {agent.description && (
            <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">{agent.description}</p>
          )}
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
          onClick={() => setShowDetails((v) => !v)}
          className="rounded-md border border-slate-200 px-2 py-1 text-xs dark:border-slate-700"
        >
          {showDetails ? "Hide details" : "Details"}
        </button>
        <button
          onClick={() => setShowRuns((v) => !v)}
          className="rounded-md border border-slate-200 px-2 py-1 text-xs dark:border-slate-700"
        >
          {showRuns ? "Hide runs" : "Runs"}
        </button>
      </div>

      {showDetails && <AgentDetails agent={agent} />}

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

function formatValue(value: unknown): string {
  if (Array.isArray(value)) return value.join(", ");
  if (typeof value === "number" && value >= 1024 ** 2 && Number.isInteger(value)) {
    return value % 1024 ** 3 === 0 ? `${value / 1024 ** 3} GiB` : `${value / 1024 ** 2} MiB`;
  }
  return String(value);
}

function DetailHeading({ children }: { children: string }) {
  return <h4 className="mb-1 text-[11px] font-medium uppercase tracking-wide text-slate-400">{children}</h4>;
}

function AgentDetails({ agent }: { agent: Agent }) {
  if (!agent.is_registered) {
    return (
      <p className="mt-3 border-t border-slate-100 pt-3 text-sm text-slate-500 dark:border-slate-800">
        This agent's code is no longer registered, so there's no description for it. Its run history
        and findings are kept.
      </p>
    );
  }
  const overridden = agent.params ?? {};
  return (
    <div className="mt-3 grid gap-4 border-t border-slate-100 pt-3 text-sm dark:border-slate-800 md:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <div className="flex min-w-0 flex-col gap-3">
        <div>
          <DetailHeading>How it works</DetailHeading>
          <ol className="list-decimal space-y-1 pl-5 text-slate-600 dark:text-slate-300">
            {agent.how_it_works.map((step) => (
              <li key={step}>{step}</li>
            ))}
          </ol>
        </div>
        <div>
          <DetailHeading>Use of AI</DetailHeading>
          <p className="text-slate-600 dark:text-slate-300">{agent.ai_usage}</p>
        </div>
      </div>
      <div className="flex min-w-0 flex-col gap-3">
        <div>
          <DetailHeading>When it runs</DetailHeading>
          <p className="text-slate-600 dark:text-slate-300">
            {describeCron(agent.schedule_cron)}
            {agent.trigger_on_new_findings && ", and when other agents open new alerts"}
            {!agent.enabled && " (currently disabled)"}
          </p>
        </div>
        <div>
          <DetailHeading>Reads</DetailHeading>
          <div className="flex flex-wrap gap-1">
            {agent.reads_tables.map((t) => (
              <code key={t} className="break-all rounded bg-slate-100 px-1.5 py-0.5 text-[11px] dark:bg-slate-800">
                {t}
              </code>
            ))}
          </div>
        </div>
        {agent.parameters.length > 0 && (
          <div>
            <DetailHeading>Parameters</DetailHeading>
            <p className="mb-1 text-[11px] text-slate-400">
              Override any of these in the agent's params (PATCH /api/v1/agents/{agent.key}).
            </p>
            <dl className="flex flex-col gap-1.5 text-xs">
              {agent.parameters.map((p) => {
                const isSet = Object.prototype.hasOwnProperty.call(overridden, p.name);
                return (
                  <div key={p.name}>
                    <dt className="flex flex-wrap items-baseline gap-x-2">
                      <code className="break-all font-medium">{p.name}</code>
                      <span className="text-slate-400">
                        {isSet ? (
                          <>
                            <span className="text-accent">{formatValue(overridden[p.name])}</span> (default{" "}
                            {formatValue(p.default)})
                          </>
                        ) : (
                          <>default {formatValue(p.default)}</>
                        )}
                      </span>
                    </dt>
                    <dd className="text-slate-500 dark:text-slate-400">{p.description}</dd>
                  </div>
                );
              })}
            </dl>
          </div>
        )}
      </div>
    </div>
  );
}
