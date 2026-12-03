import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";

import Markdown from "../components/Markdown";
import QueryList from "../components/QueryList";
import ScopePicker from "../components/ScopePicker";
import { apiDelete, apiGet, apiPost } from "../lib/api";
import {
  DEFAULT_SCOPES,
  FINDING_SUGGESTIONS,
  joinWithAnd,
  orderedScopes,
  scopeLabel,
  SUGGESTIONS,
  type Suggestion,
} from "../lib/chat";
import { relativeTime, SEVERITY_BADGE } from "../lib/format";
import type { ChatConversation, ChatMessage, ChatScope, Finding } from "../lib/types";

interface AskPayload {
  conversation_id: string | null;
  question: string;
  scopes: ChatScope[];
  finding_id: string | null;
}

export default function Chat() {
  const { conversationId = null } = useParams();
  const [search, setSearch] = useSearchParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [draft, setDraft] = useState("");
  const [scopes, setScopes] = useState<ChatScope[]>(DEFAULT_SCOPES);
  const findingId = search.get("finding");

  const conversationsQuery = useQuery({
    queryKey: ["chat", "conversations"],
    queryFn: () => apiGet<ChatConversation[]>("/chat/conversations"),
  });
  const messagesQuery = useQuery({
    queryKey: ["chat", "messages", conversationId],
    queryFn: () => apiGet<ChatMessage[]>(`/chat/conversations/${conversationId}/messages`),
    enabled: conversationId !== null,
    refetchInterval: (query) => ((query.state.data ?? []).some((m) => m.status === "pending") ? 2_500 : false),
  });
  const findingQuery = useQuery({
    queryKey: ["finding", findingId],
    queryFn: () => apiGet<Finding>(`/findings/${findingId}`),
    enabled: findingId !== null,
  });

  const messages = conversationId !== null ? (messagesQuery.data ?? []) : [];
  const pending = messages.some((m) => m.status === "pending");
  const conversation = conversationsQuery.data?.find((c) => c.id === conversationId);

  // Opening a conversation picks up the topics its last question used.
  const lastScopes = messages.length > 0 ? messages[messages.length - 1].scopes.join(",") : "";
  useEffect(() => {
    if (lastScopes) setScopes(orderedScopes(lastScopes.split(",")));
  }, [conversationId, lastScopes]);

  const ask = useMutation({
    mutationFn: (payload: AskPayload) => apiPost<ChatMessage>("/chat/messages", payload),
    onSuccess: (message) => {
      setDraft("");
      queryClient.invalidateQueries({ queryKey: ["chat", "conversations"] });
      queryClient.invalidateQueries({ queryKey: ["chat", "messages", message.conversation_id] });
      if (message.conversation_id !== conversationId) {
        navigate({ pathname: `/chat/${message.conversation_id}`, search: search.toString() });
      }
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => apiDelete<void>(`/chat/conversations/${id}`),
    onSuccess: (_, id) => {
      queryClient.invalidateQueries({ queryKey: ["chat", "conversations"] });
      if (id === conversationId) navigate("/chat");
    },
  });

  const send = (question: string, topics: ChatScope[] = scopes) => {
    if (!question.trim() || ask.isPending || pending) return;
    setScopes(topics);
    ask.mutate({
      conversation_id: conversationId,
      question: question.trim(),
      scopes: topics,
      finding_id: findingQuery.data ? findingId : null,
    });
  };

  const clearFinding = () => {
    const next = new URLSearchParams(search);
    next.delete("finding");
    setSearch(next, { replace: true });
  };

  // Keep the newest message in view.
  const scrollRef = useRef<HTMLDivElement>(null);
  const lastStatus = messages.length > 0 ? messages[messages.length - 1].status : "";
  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages.length, lastStatus, ask.isPending]);

  const showEmpty = messages.length === 0 && !ask.isPending && !(conversationId && messagesQuery.isLoading);
  const suggestions = findingQuery.data ? FINDING_SUGGESTIONS : SUGGESTIONS;

  return (
    <div className="flex h-[calc(100vh-3rem)] min-h-[34rem] flex-col">
      <h1 className="mb-1 text-xl font-semibold">Chat</h1>
      <p className="mb-4 max-w-2xl text-sm text-slate-500 dark:text-slate-400">
        Ask about your findings, agents and deployment in plain language: summaries, specific findings,
        root causes, or how to fix something. Pick what the question is about under <em>Ask about</em>; that
        data is sent to your default AI provider with the question.
      </p>

      <div className="flex min-h-0 flex-1 flex-col gap-4 md:flex-row">
        <aside className="flex max-h-48 shrink-0 flex-col md:max-h-none md:w-60">
          <button
            onClick={() => navigate({ pathname: "/chat", search: "" })}
            className="mb-2 rounded-lg bg-slate-900 px-3 py-1.5 text-sm text-white dark:bg-slate-100 dark:text-slate-900"
          >
            New chat
          </button>
          <div className="min-h-0 flex-1 overflow-y-auto">
            {conversationsQuery.data?.length === 0 && (
              <p className="px-2 py-1 text-xs text-slate-400">Your conversations will appear here.</p>
            )}
            <ul className="flex flex-col gap-0.5">
              {conversationsQuery.data?.map((c) => (
                <li key={c.id} className="group relative">
                  <Link
                    to={`/chat/${c.id}`}
                    className={`block rounded-lg py-1.5 pl-2.5 pr-7 text-sm ${
                      c.id === conversationId
                        ? "bg-slate-200/70 font-medium dark:bg-slate-800"
                        : "text-slate-600 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800/60"
                    }`}
                  >
                    <span className="block truncate">{c.title}</span>
                    <span className="block text-[11px] text-slate-400">{relativeTime(c.updated_at)}</span>
                  </Link>
                  <button
                    onClick={() => {
                      if (window.confirm(`Delete “${c.title}”?`)) remove.mutate(c.id);
                    }}
                    aria-label={`Delete conversation ${c.title}`}
                    title="Delete conversation"
                    className="absolute right-1.5 top-1.5 hidden rounded px-1 text-slate-400 hover:text-crit group-hover:block group-focus-within:block"
                  >
                    ×
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </aside>

        <section className="flex min-h-0 min-w-0 flex-1 flex-col rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
          <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto px-4 py-4 md:px-6">
            {conversationId && messagesQuery.isLoading && <p className="text-sm text-slate-500">Loading…</p>}
            {conversationId && messagesQuery.isError && (
              <p className="text-sm text-crit">Couldn't load this conversation.</p>
            )}
            {conversationId && conversationsQuery.isSuccess && !conversation && !messagesQuery.isLoading && (
              <p className="text-sm text-slate-500">This conversation no longer exists.</p>
            )}
            {showEmpty && (
              <EmptyState suggestions={suggestions} onPick={(s) => send(s.question, s.scopes)} finding={findingQuery.data} />
            )}
            <ol className="flex flex-col gap-5">
              {messages.map((m) => (
                <MessageView key={m.id} message={m} />
              ))}
              {ask.isPending && ask.variables && (
                <MessageView
                  message={{
                    id: "sending",
                    conversation_id: conversationId ?? "",
                    question: ask.variables.question,
                    scopes: ask.variables.scopes,
                    finding_id: ask.variables.finding_id,
                    finding_title: findingQuery.data?.title ?? null,
                    answer: null,
                    status: "pending",
                    error: null,
                    evidence: {},
                    cost_estimate_usd: null,
                    created_at: new Date().toISOString(),
                    answered_at: null,
                  }}
                />
              )}
            </ol>
          </div>

          <form
            className="border-t border-slate-100 p-3 dark:border-slate-800"
            onSubmit={(e) => {
              e.preventDefault();
              send(draft);
            }}
          >
            {findingId && (
              <div className="mb-2 flex items-center gap-2 text-xs">
                <span className="shrink-0 text-slate-400">About finding:</span>
                {findingQuery.data ? (
                  <span className="flex min-w-0 items-center gap-1.5 rounded-full bg-slate-100 py-0.5 pl-2 pr-1 dark:bg-slate-800">
                    <span
                      className={`rounded-full px-1.5 text-[10px] font-semibold uppercase ${SEVERITY_BADGE[findingQuery.data.severity]}`}
                    >
                      {findingQuery.data.severity}
                    </span>
                    <span className="truncate">{findingQuery.data.title}</span>
                    <button
                      type="button"
                      onClick={clearFinding}
                      aria-label="Stop asking about this finding"
                      title="Stop asking about this finding"
                      className="rounded-full px-1 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
                    >
                      ×
                    </button>
                  </span>
                ) : findingQuery.isError ? (
                  <span className="text-crit">
                    That finding no longer exists.{" "}
                    <button type="button" onClick={clearFinding} className="underline">
                      Dismiss
                    </button>
                  </span>
                ) : (
                  <span className="text-slate-400">Loading…</span>
                )}
              </div>
            )}
            <textarea
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  send(draft);
                }
              }}
              rows={2}
              maxLength={2000}
              placeholder={
                findingQuery.data
                  ? "Ask about this finding, e.g. “How do I fix this?”"
                  : "Ask a question, e.g. “Summarize the open findings”"
              }
              aria-label="Your question"
              className="block w-full resize-none rounded-lg border border-slate-200 bg-transparent px-3 py-2 text-sm focus:border-accent focus:outline-none dark:border-slate-700"
            />
            <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
              <ScopePicker value={scopes} onChange={setScopes} />
              <div className="flex items-center gap-3">
                <span className="hidden text-[11px] text-slate-400 sm:inline">Enter to send · Shift+Enter for a new line</span>
                <button
                  type="submit"
                  disabled={!draft.trim() || ask.isPending || pending}
                  className="rounded-lg bg-accent px-3.5 py-1.5 text-sm font-medium text-white disabled:opacity-40"
                >
                  Send
                </button>
              </div>
            </div>
            {ask.isError && <p className="mt-1.5 text-xs text-crit">{(ask.error as Error).message}</p>}
          </form>
        </section>
      </div>
    </div>
  );
}

function EmptyState({
  suggestions,
  onPick,
  finding,
}: {
  suggestions: Suggestion[];
  onPick: (s: Suggestion) => void;
  finding: Finding | undefined;
}) {
  return (
    <div className="mx-auto flex max-w-xl flex-col items-center py-8 text-center">
      <h2 className="text-base font-semibold">
        {finding ? "Ask about this finding" : "What would you like to know?"}
      </h2>
      <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
        {finding
          ? "Its full evidence goes along with your question."
          : "Answers come from your current findings, agents and warehouse data, and cite any queries they ran."}
      </p>
      <div className="mt-5 grid w-full gap-2 sm:grid-cols-2">
        {suggestions.map((s) => (
          <button
            key={s.question}
            onClick={() => onPick(s)}
            className="rounded-xl border border-slate-200 px-3 py-2.5 text-left text-sm hover:border-accent dark:border-slate-700"
          >
            {s.question}
            <span className="mt-0.5 block text-[11px] text-slate-400">
              {joinWithAnd(s.scopes.map(scopeLabel))}
            </span>
          </button>
        ))}
      </div>
    </div>
  );
}

/** "12s" / "1m 05s" since a time, ticking; answers that query the warehouse can take a minute or two. */
function Elapsed({ since }: { since: string }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1_000);
    return () => window.clearInterval(timer);
  }, []);
  const seconds = Math.max(0, Math.floor((now - new Date(since).getTime()) / 1_000));
  if (seconds < 5) return null;
  const text = seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${String(seconds % 60).padStart(2, "0")}s`;
  return <span className="tabular-nums text-xs text-slate-400">{text}</span>;
}

function MessageView({ message: m }: { message: ChatMessage }) {
  const queries = m.evidence.queries ?? [];
  const context = m.evidence.context ?? [];
  return (
    <li className="flex flex-col gap-2">
      <div className="ml-auto max-w-[85%] rounded-2xl rounded-br-md bg-slate-100 px-3.5 py-2 dark:bg-slate-800">
        <p className="whitespace-pre-wrap text-sm">{m.question}</p>
        <p className="mt-1 text-[11px] text-slate-400">
          {joinWithAnd(m.scopes.map(scopeLabel))}
          {m.finding_title && <> · about “{m.finding_title}”</>}
        </p>
      </div>
      <div className="max-w-full">
        {m.status === "pending" && (
          <p className="flex items-center gap-2 text-sm text-slate-500 dark:text-slate-400" role="status">
            <span className="inline-flex gap-0.5" aria-hidden>
              <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-accent [animation-delay:-0.3s]" />
              <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-accent [animation-delay:-0.15s]" />
              <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-accent" />
            </span>
            Reading {joinWithAnd(m.scopes.map(scopeLabel))} and working out an answer…
            <Elapsed since={m.created_at} />
          </p>
        )}
        {m.status === "error" && <p className="text-sm text-crit">Couldn't answer: {m.error}</p>}
        {m.status === "answered" && m.answer && (
          <>
            <Markdown text={m.answer} />
            <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-400">
              <span>answered {relativeTime(m.answered_at)}</span>
              {m.cost_estimate_usd !== null && m.cost_estimate_usd > 0 && (
                <span>~${m.cost_estimate_usd.toFixed(4)}</span>
              )}
              {context.length > 0 && (
                <details className="w-full">
                  <summary className="cursor-pointer text-accent">What the answer was based on</summary>
                  <ul className="mt-1 list-disc pl-5">
                    {context.map((line) => (
                      <li key={line}>{line}</li>
                    ))}
                  </ul>
                </details>
              )}
              {queries.length > 0 && (
                <details className="w-full">
                  <summary className="cursor-pointer text-accent">Queries behind this answer ({queries.length})</summary>
                  <div className="mt-2 text-xs">
                    <QueryList queries={queries} />
                  </div>
                </details>
              )}
            </div>
          </>
        )}
      </div>
    </li>
  );
}
