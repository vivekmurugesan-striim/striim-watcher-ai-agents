import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import OpenCount from "../components/OpenCount";
import { apiGet, apiPatch, apiPost } from "../lib/api";
import { agentFindingsPath } from "../lib/format";
import {
  DAY_NAMES,
  HOUR_STEPS,
  MINUTE_STEPS,
  WEEK_ORDER,
  defaultFor,
  describeCron,
  describeSchedule,
  localTimeHint,
  parseCron,
  timeUntil,
  toCron,
  type Schedule,
  type ScheduleKind,
} from "../lib/schedule";
import type { Agent, AgentRun, AgentUpdate, FindingsSummary, Severity } from "../lib/types";

function nextRunText(agent: Agent): string {
  if (!agent.is_registered) return "Not registered";
  if (!agent.enabled) return "Paused";
  if (!agent.next_run_at) return "";
  return `Next run ${timeUntil(agent.next_run_at)}`;
}

export default function Agents() {
  const agentsQuery = useQuery({
    queryKey: ["agents"],
    queryFn: () => apiGet<Agent[]>("/agents"),
    refetchInterval: 10_000,
  });
  const summaryQuery = useQuery({
    queryKey: ["findings", "summary"],
    queryFn: () => apiGet<FindingsSummary>("/findings/summary"),
    refetchInterval: 15_000,
  });

  return (
    <div>
      <div className="mb-1 flex items-center gap-3">
        <h1 className="text-xl font-semibold">Agents</h1>
      </div>
      <p className="mb-4 max-w-xl text-sm text-slate-500 dark:text-slate-400">
        One row per agent registered in code, kept in sync automatically. Click an agent's name to
        see what it does, its schedule to change when it runs, or Findings to see what it has
        raised. Each agent reads the default data source and calls the default AI provider unless
        it's been given its own.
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
            <AgentCard key={agent.id} agent={agent} openCounts={summaryQuery.data?.open_by_agent[agent.id]} />
          ))}
        </div>
      )}
    </div>
  );
}

function AgentCard({
  agent,
  openCounts,
}: {
  agent: Agent;
  /** Open findings by severity; undefined while loading or when there are none. */
  openCounts: Record<Severity, number> | undefined;
}) {
  const queryClient = useQueryClient();
  const [editingSchedule, setEditingSchedule] = useState(false);
  const [showRuns, setShowRuns] = useState(false);
  const [showDetails, setShowDetails] = useState(false);

  const updateMutation = useMutation({
    mutationFn: (payload: AgentUpdate) => apiPatch<Agent>(`/agents/${agent.key}`, payload),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["agents"] }),
  });

  const scheduleMutation = useMutation({
    mutationFn: (cron: string) => apiPatch<Agent>(`/agents/${agent.key}`, { schedule_cron: cron }),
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
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2" title={agent.enabled ? "Enabled: click to pause" : "Paused: click to enable"}>
          <input
            type="checkbox"
            aria-label={`Enable ${agent.name}`}
            checked={agent.enabled}
            onChange={(e) => updateMutation.mutate({ enabled: e.target.checked })}
          />
        </label>
        {/* Wide enough to stay readable; the controls wrap to their own line on narrow screens. */}
        <div className="min-w-[16rem] flex-1 basis-80">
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
        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={() => setEditingSchedule((v) => !v)}
            aria-expanded={editingSchedule}
            title="Change when this agent runs"
            className="group w-56 shrink-0 rounded-lg border border-slate-200 px-2.5 py-1 text-left hover:border-accent dark:border-slate-700"
          >
            <span className="flex items-start justify-between gap-2">
              <span className="text-xs font-medium">{describeCron(agent.schedule_cron)}</span>
              <span className="text-[11px] text-slate-400 group-hover:text-accent">Edit</span>
            </span>
            <span
              className="block text-[11px] text-slate-400"
              title={agent.next_run_at ? new Date(agent.next_run_at).toLocaleString() : undefined}
            >
              {nextRunText(agent)}
            </span>
          </button>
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
          <Link
            to={agentFindingsPath(agent.key)}
            title={`Show ${agent.name}'s open findings`}
            className="flex items-center gap-1.5 rounded-md border border-slate-200 px-2 py-1 text-xs hover:border-accent dark:border-slate-700"
          >
            Findings
            <OpenCount counts={openCounts} />
          </Link>
        </div>
      </div>

      {editingSchedule && (
        <ScheduleEditor
          // Remount when the saved schedule changes, so the draft starts from it.
          key={agent.schedule_cron}
          agent={agent}
          saving={scheduleMutation.isPending}
          error={scheduleMutation.error?.message ?? null}
          onCancel={() => {
            scheduleMutation.reset();
            setEditingSchedule(false);
          }}
          onEdit={() => scheduleMutation.error && scheduleMutation.reset()}
          onSave={(cron) => scheduleMutation.mutate(cron, { onSuccess: () => setEditingSchedule(false) })}
        />
      )}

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
            {!agent.enabled && " (currently paused)"}
          </p>
          {agent.next_run_at && (
            <p className="text-xs text-slate-400">
              Next run{" "}
              {new Date(agent.next_run_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}{" "}
              your time ({timeUntil(agent.next_run_at)})
            </p>
          )}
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

const KIND_LABELS: Record<ScheduleKind, string> = {
  minutes: "Every few minutes",
  hours: "Every few hours",
  daily: "Once a day",
  weekly: "On chosen days of the week",
  custom: "Custom (cron expression)",
};

const FIELD = "rounded-md border border-slate-200 bg-transparent px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-900";

/** Options for a numeric select, including the current value if it isn't a preset. */
function withCurrent(options: number[], current: number): number[] {
  return options.includes(current) ? options : [...options, current].sort((a, b) => a - b);
}

const pad = (n: number) => String(n).padStart(2, "0");

function TimeField({
  hour,
  minute,
  onChange,
}: {
  hour: number;
  minute: number;
  onChange: (hour: number, minute: number) => void;
}) {
  const hint = localTimeHint(hour, minute);
  return (
    <span className="flex flex-wrap items-center gap-2">
      at
      <input
        type="time"
        aria-label="Time of day (UTC)"
        value={`${pad(hour)}:${pad(minute)}`}
        onChange={(e) => {
          const [h, m] = e.target.value.split(":").map(Number);
          if (Number.isInteger(h) && Number.isInteger(m)) onChange(h, m);
        }}
        className={FIELD}
      />
      UTC
      {hint && <span className="text-slate-400">({hint})</span>}
    </span>
  );
}

function ScheduleEditor({
  agent,
  saving,
  error,
  onSave,
  onCancel,
  onEdit,
}: {
  agent: Agent;
  saving: boolean;
  error: string | null;
  onSave: (cron: string) => void;
  onCancel: () => void;
  /** Called on every change, so a previous save error doesn't linger. */
  onEdit: () => void;
}) {
  const [draft, setDraft] = useState<Schedule>(() => parseCron(agent.schedule_cron));
  const edit = (next: Schedule) => {
    onEdit();
    setDraft(next);
  };
  const cron = toCron(draft);
  const unchanged = cron === toCron(parseCron(agent.schedule_cron));
  const invalid =
    (draft.kind === "weekly" && draft.days.length === 0) || (draft.kind === "custom" && cron === "");
  // A custom expression that matches a preset is described like one.
  const preview = describeSchedule(parseCron(cron));

  return (
    <div className="mt-3 border-t border-slate-100 pt-3 text-xs dark:border-slate-800">
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="w-12 font-medium text-slate-500">Run</span>
          <select
            aria-label="How often"
            value={draft.kind}
            onChange={(e) => edit(defaultFor(e.target.value as ScheduleKind, draft))}
            className={FIELD}
          >
            {(Object.keys(KIND_LABELS) as ScheduleKind[]).map((k) => (
              <option key={k} value={k}>
                {KIND_LABELS[k]}
              </option>
            ))}
          </select>
        </div>

        <div className="flex flex-wrap items-center gap-2 pl-14">
          {draft.kind === "minutes" && (
            <>
              every
              <select
                aria-label="Minutes between runs"
                value={draft.every}
                onChange={(e) => edit({ ...draft, every: Number(e.target.value) })}
                className={FIELD}
              >
                {withCurrent(MINUTE_STEPS, draft.every).map((n) => (
                  <option key={n} value={n}>
                    {n === 1 ? "1 minute" : `${n} minutes`}
                  </option>
                ))}
              </select>
            </>
          )}

          {draft.kind === "hours" && (
            <>
              every
              <select
                aria-label="Hours between runs"
                value={draft.every}
                onChange={(e) => edit({ ...draft, every: Number(e.target.value) })}
                className={FIELD}
              >
                {withCurrent(HOUR_STEPS, draft.every).map((n) => (
                  <option key={n} value={n}>
                    {n === 1 ? "hour" : `${n} hours`}
                  </option>
                ))}
              </select>
              at
              <select
                aria-label="Minutes past the hour"
                value={draft.minute}
                onChange={(e) => edit({ ...draft, minute: Number(e.target.value) })}
                className={FIELD}
              >
                {withCurrent([0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55], draft.minute).map((n) => (
                  <option key={n} value={n}>
                    :{pad(n)}
                  </option>
                ))}
              </select>
              past the hour (UTC)
            </>
          )}

          {draft.kind === "daily" && (
            <TimeField
              hour={draft.hour}
              minute={draft.minute}
              onChange={(hour, minute) => edit({ ...draft, hour, minute })}
            />
          )}

          {draft.kind === "weekly" && (
            <div className="flex flex-col gap-2">
              <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Days of the week">
                {WEEK_ORDER.map((d) => {
                  const on = draft.days.includes(d);
                  return (
                    <button
                      key={d}
                      type="button"
                      aria-pressed={on}
                      onClick={() =>
                        edit({
                          ...draft,
                          days: on ? draft.days.filter((x) => x !== d) : [...draft.days, d].sort((a, b) => a - b),
                        })
                      }
                      className={
                        "w-11 rounded-md border px-1 py-1 " +
                        (on
                          ? "border-accent bg-accent/10 font-medium text-accent"
                          : "border-slate-200 text-slate-500 dark:border-slate-700")
                      }
                    >
                      {DAY_NAMES[d].slice(0, 3)}
                    </button>
                  );
                })}
                <button
                  type="button"
                  onClick={() => edit({ ...draft, days: [1, 2, 3, 4, 5] })}
                  className="ml-2 text-slate-400 underline-offset-2 hover:text-accent hover:underline"
                >
                  Weekdays
                </button>
              </div>
              <TimeField
                hour={draft.hour}
                minute={draft.minute}
                onChange={(hour, minute) => edit({ ...draft, hour, minute })}
              />
            </div>
          )}

          {draft.kind === "custom" && (
            <div className="flex flex-col gap-1">
              <input
                aria-label="Cron expression"
                value={draft.cron}
                onChange={(e) => edit({ kind: "custom", cron: e.target.value })}
                placeholder="*/5 * * * *"
                spellCheck={false}
                className={FIELD + " w-48 font-mono"}
              />
              <span className="text-slate-400">
                Five fields: minute, hour, day of month, month, day of week — evaluated in UTC.
              </span>
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2 pl-14">
          <span className="text-slate-500">
            {invalid ? (
              draft.kind === "weekly" ? (
                "Pick at least one day."
              ) : (
                "Enter a cron expression."
              )
            ) : (
              <>
                Will run: <span className="font-medium text-slate-700 dark:text-slate-200">{preview}</span>
              </>
            )}
          </span>
        </div>
        {error && <p className="pl-14 text-crit">{error}</p>}

        <div className="flex gap-2 pl-14">
          <button
            onClick={() => onSave(cron)}
            disabled={saving || unchanged || invalid}
            className="rounded-md bg-accent px-3 py-1 font-medium text-white disabled:opacity-40"
          >
            {saving ? "Saving…" : "Save schedule"}
          </button>
          <button onClick={onCancel} className="rounded-md border border-slate-200 px-3 py-1 dark:border-slate-700">
            Cancel
          </button>
          {!agent.enabled && <span className="self-center text-slate-400">The agent is paused; it won't run until enabled.</span>}
        </div>
      </div>
    </div>
  );
}
