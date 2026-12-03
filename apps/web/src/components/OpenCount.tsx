import { SEVERITY_BADGE } from "../lib/format";
import type { Severity } from "../lib/types";

/** "3 open" pill, coloured by the worst open severity; nothing when there are none. */
export default function OpenCount({ counts }: { counts: Record<Severity, number> | undefined }) {
  if (!counts) return null;
  const total = counts.critical + counts.warning + counts.info;
  if (total === 0) return null;
  const worst: Severity = counts.critical ? "critical" : counts.warning ? "warning" : "info";
  const breakdown = (["critical", "warning", "info"] as const)
    .filter((s) => counts[s] > 0)
    .map((s) => `${counts[s]} ${s}`)
    .join(", ");
  return (
    <span
      title={`Open findings: ${breakdown}`}
      className={`shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-semibold tabular-nums ${SEVERITY_BADGE[worst]}`}
    >
      {total} open
    </span>
  );
}
