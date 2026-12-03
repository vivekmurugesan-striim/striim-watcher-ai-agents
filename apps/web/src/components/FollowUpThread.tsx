import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import QueryList from "./QueryList";
import { apiGet, apiPost } from "../lib/api";
import { relativeTime } from "../lib/format";
import type { FindingQuestion } from "../lib/types";

/** Ask a question about one finding; a worker answers it (querying the
 *  warehouse as needed) and the thread polls until it's done. */
export default function FollowUpThread({ findingId }: { findingId: string }) {
  const queryClient = useQueryClient();
  const queryKey = ["finding-questions", findingId];
  const [draft, setDraft] = useState("");

  const questionsQuery = useQuery({
    queryKey,
    queryFn: () => apiGet<FindingQuestion[]>(`/findings/${findingId}/questions`),
    refetchInterval: (query) =>
      (query.state.data ?? []).some((q) => q.status === "pending") ? 3_000 : false,
  });
  const ask = useMutation({
    mutationFn: (question: string) => apiPost<FindingQuestion>(`/findings/${findingId}/questions`, { question }),
    onSuccess: () => {
      setDraft("");
      return queryClient.invalidateQueries({ queryKey });
    },
  });

  const questions = questionsQuery.data ?? [];
  const pending = questions.some((q) => q.status === "pending");

  return (
    <div className="mt-3 border-t border-slate-100 pt-3 dark:border-slate-800">
      {questions.length > 0 && (
        <ul className="mb-3 flex flex-col gap-3">
          {questions.map((q) => (
            <li key={q.id} className="text-sm">
              <div className="font-medium">{q.question}</div>
              {q.status === "pending" && (
                <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">Looking into it…</div>
              )}
              {q.status === "error" && (
                <div className="mt-1 text-xs text-crit">Couldn't answer: {q.error}</div>
              )}
              {q.status === "answered" && (
                <>
                  <p className="mt-1 whitespace-pre-wrap text-slate-600 dark:text-slate-300">{q.answer}</p>
                  <div className="mt-1 text-[11px] text-slate-400">
                    answered {relativeTime(q.answered_at)}
                  </div>
                  {(q.evidence.queries ?? []).length > 0 && (
                    <details className="mt-1">
                      <summary className="cursor-pointer text-xs text-accent">
                        Queries behind this answer ({q.evidence.queries?.length})
                      </summary>
                      <div className="mt-2">
                        <QueryList queries={q.evidence.queries ?? []} />
                      </div>
                    </details>
                  )}
                </>
              )}
            </li>
          ))}
        </ul>
      )}
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (draft.trim()) ask.mutate(draft.trim());
        }}
      >
        <input
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          maxLength={1000}
          placeholder="Ask a follow-up, e.g. “Has this happened before?”"
          aria-label="Follow-up question"
          className="min-w-0 flex-1 rounded-lg border border-slate-200 bg-transparent px-2.5 py-1.5 text-sm dark:border-slate-700"
        />
        <button
          type="submit"
          disabled={!draft.trim() || ask.isPending || pending}
          className="rounded-lg bg-slate-900 px-3 py-1.5 text-sm text-white disabled:opacity-40 dark:bg-slate-100 dark:text-slate-900"
        >
          Ask
        </button>
      </form>
      {ask.isError && <p className="mt-1 text-xs text-crit">{(ask.error as Error).message}</p>}
    </div>
  );
}
