import type { Finding, FindingStatus, QueryEvidence, Severity } from "./types";

export const OPEN_STATUSES: FindingStatus[] = ["new", "ack", "snoozed"];

export function openFindingsPath(entityTypes: string[], limit = 500): string {
  const params = new URLSearchParams();
  OPEN_STATUSES.forEach((s) => params.append("status", s));
  entityTypes.forEach((t) => params.append("entity_type", t));
  params.set("limit", String(limit));
  return `/findings?${params.toString()}`;
}

/** The Findings screen filtered to one agent's open findings. */
export function agentFindingsPath(agentKey: string): string {
  return `/findings?${new URLSearchParams({ agent: agentKey, status: "open" }).toString()}`;
}

export function relativeTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const seconds = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  if (seconds < 60) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `${hours}h ago`;
  return `${Math.round(hours / 24)}d ago`;
}

export function formatNumber(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined) return "—";
  return value.toLocaleString(undefined, { maximumFractionDigits: digits });
}

/** Which application a pipeline/connector finding belongs to — agents put it in evidence.app_name. */
export function findingApp(finding: Finding): string {
  const app = finding.evidence["app_name"];
  return typeof app === "string" ? app : finding.entity_name;
}

const SEVERITY_RANK: Record<Severity, number> = { critical: 0, warning: 1, info: 2 };

export function worstSeverity(findings: Finding[]): Severity | null {
  let worst: Severity | null = null;
  for (const f of findings) {
    if (worst === null || SEVERITY_RANK[f.severity] < SEVERITY_RANK[worst]) worst = f.severity;
  }
  return worst;
}

export const SEVERITY_BADGE: Record<Severity, string> = {
  critical: "bg-crit/10 text-crit",
  warning: "bg-warn/10 text-warn",
  info: "bg-slate-200 text-slate-600 dark:bg-slate-700 dark:text-slate-300",
};

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let unit = 0;
  while (Math.abs(value) >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toLocaleString(undefined, { maximumFractionDigits: value < 10 ? 1 : 0 })} ${units[unit]}`;
}

export const INSIGHT_BADGE = "bg-indigo-500/10 text-indigo-600 dark:text-indigo-300";

/** The warehouse queries a finding's agent attached as evidence, if any. */
export function evidenceQueries(evidence: Record<string, unknown>): QueryEvidence[] {
  const queries = evidence["queries"];
  return Array.isArray(queries) ? (queries as QueryEvidence[]) : [];
}

