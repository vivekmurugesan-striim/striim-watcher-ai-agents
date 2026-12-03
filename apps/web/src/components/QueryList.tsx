import type { QueryEvidence } from "../lib/types";

/** The SQL an agent ran to reach a conclusion, with the first rows it got back. */
export default function QueryList({ queries }: { queries: QueryEvidence[] }) {
  return (
    <ol className="flex flex-col gap-2">
      {queries.map((q) => (
        <li key={q.id} className="rounded-lg border border-slate-200 p-2 dark:border-slate-800">
          <div className="mb-1 flex flex-wrap items-baseline justify-between gap-2 text-xs">
            <span className="text-slate-600 dark:text-slate-300">{q.purpose || q.id}</span>
            <span className={q.error ? "text-crit" : "text-slate-400"}>
              {q.error ? "failed" : `${q.row_count} row${q.row_count === 1 ? "" : "s"}`}
            </span>
          </div>
          <pre className="overflow-x-auto whitespace-pre-wrap break-words rounded bg-slate-50 p-2 font-mono text-[11px] text-slate-700 dark:bg-slate-950 dark:text-slate-300">
            {q.sql}
          </pre>
          {q.error && <p className="mt-1 text-[11px] text-crit">{q.error}</p>}
          {!q.error && q.sample_rows.length > 0 && (
            <div className="mt-1 overflow-x-auto">
              <table className="text-[11px]">
                <thead>
                  <tr className="text-left text-slate-400">
                    {q.columns.map((c) => (
                      <th key={c} className="pr-3 font-medium">
                        {c}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {q.sample_rows.map((row, i) => (
                    <tr key={i} className="text-slate-600 dark:text-slate-300">
                      {q.columns.map((c) => (
                        <td key={c} className="max-w-[16rem] truncate pr-3 tabular-nums">
                          {row[c] === null || row[c] === undefined ? "—" : String(row[c])}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </li>
      ))}
    </ol>
  );
}
