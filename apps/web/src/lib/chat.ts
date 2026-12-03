import type { ChatScope } from "./types";

export interface ScopeOption {
  value: ChatScope;
  label: string;
  description: string;
}

/** What a chat question can be about; each adds that data to the model's prompt. */
export const CHAT_SCOPES: ScopeOption[] = [
  {
    value: "findings",
    label: "Findings",
    description: "Open alerts and insights, plus those resolved in the last 7 days",
  },
  { value: "agents", label: "Agents", description: "What each agent does, its schedule and its recent runs" },
  { value: "pipelines", label: "Pipelines", description: "Each application's latest status, backpressure and latency" },
  { value: "resources", label: "Resources", description: "Each Striim node's latest CPU, memory and disk" },
  { value: "connectors", label: "Connectors", description: "Each source and target's latest rate, lag and discards" },
];

export const DEFAULT_SCOPES: ChatScope[] = ["findings", "agents"];

const LABELS = Object.fromEntries(CHAT_SCOPES.map((s) => [s.value, s.label])) as Record<ChatScope, string>;

/** "A", "A and B", "A, B and C". */
export function joinWithAnd(items: string[]): string {
  if (items.length <= 1) return items.join("");
  return `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;
}

/** The selected topics in the menu's order, de-duplicated (unknown values are dropped). */
export function orderedScopes(scopes: readonly string[]): ChatScope[] {
  return CHAT_SCOPES.map((s) => s.value).filter((v) => scopes.includes(v));
}

/** Short label for the topic picker's button. */
export function scopeSummary(scopes: readonly string[]): string {
  const ordered = orderedScopes(scopes);
  if (ordered.length === 0) return "Choose topics";
  if (ordered.length === CHAT_SCOPES.length) return "Everything";
  return joinWithAnd(ordered.map((s) => LABELS[s]));
}

export function scopeLabel(scope: ChatScope): string {
  return LABELS[scope] ?? scope;
}

export interface Suggestion {
  question: string;
  scopes: ChatScope[];
}

export const SUGGESTIONS: Suggestion[] = [
  { question: "Summarize all the open findings.", scopes: ["findings"] },
  { question: "What should I fix first, and how?", scopes: ["findings"] },
  { question: "Which agents have failed recently, and why?", scopes: ["agents"] },
  { question: "Are any pipelines or nodes under strain right now?", scopes: ["pipelines", "resources"] },
];

export const FINDING_SUGGESTIONS: Suggestion[] = [
  { question: "How do I fix this?", scopes: ["findings"] },
  { question: "What's the likely root cause?", scopes: ["findings", "pipelines", "resources"] },
  { question: "Is this related to any other open findings?", scopes: ["findings"] },
];
