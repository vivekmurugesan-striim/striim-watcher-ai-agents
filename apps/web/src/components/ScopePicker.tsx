import { useEffect, useId, useRef, useState } from "react";

import { CHAT_SCOPES, orderedScopes, scopeSummary } from "../lib/chat";
import type { ChatScope } from "../lib/types";

/** Multi-select dropdown for the topics a chat question is about. At least
 *  one topic stays selected. Opens upwards, since it sits in the composer. */
export default function ScopePicker({
  value,
  onChange,
  disabled = false,
}: {
  value: ChatScope[];
  onChange: (next: ChatScope[]) => void;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const menuId = useId();

  useEffect(() => {
    if (!open) return;
    const onPointer = (e: MouseEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const toggle = (scope: ChatScope) => {
    const next = value.includes(scope) ? value.filter((s) => s !== scope) : [...value, scope];
    if (next.length > 0) onChange(orderedScopes(next));
  };
  const allSelected = value.length === CHAT_SCOPES.length;

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        disabled={disabled}
        aria-haspopup="true"
        aria-expanded={open}
        aria-controls={menuId}
        title="Choose what this question is about"
        className="flex max-w-full items-center gap-1.5 rounded-lg border border-slate-200 px-2.5 py-1 text-xs hover:border-accent disabled:opacity-50 dark:border-slate-700"
      >
        <span className="text-slate-400">Ask about:</span>
        <span className="truncate font-medium">{scopeSummary(value)}</span>
        <span aria-hidden className="text-slate-400">
          ▾
        </span>
      </button>
      {open && (
        <div
          id={menuId}
          role="group"
          aria-label="Topics"
          className="absolute bottom-full left-0 z-20 mb-2 w-80 max-w-[calc(100vw-2rem)] rounded-xl border border-slate-200 bg-white p-2 shadow-lg dark:border-slate-700 dark:bg-slate-900"
        >
          <div className="flex items-center justify-between px-2 pb-1.5 pt-0.5">
            <span className="text-[11px] font-medium uppercase tracking-wide text-slate-400">Ask about</span>
            <button
              type="button"
              onClick={() => onChange(allSelected ? ["findings"] : CHAT_SCOPES.map((s) => s.value))}
              className="text-xs text-accent"
            >
              {allSelected ? "Just findings" : "Select all"}
            </button>
          </div>
          {CHAT_SCOPES.map((scope) => {
            const checked = value.includes(scope.value);
            const last = checked && value.length === 1;
            return (
              <label
                key={scope.value}
                title={last ? "Pick at least one topic" : undefined}
                className={`flex gap-2.5 rounded-lg px-2 py-1.5 ${
                  last ? "cursor-not-allowed" : "cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800"
                }`}
              >
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={last}
                  onChange={() => toggle(scope.value)}
                  className="mt-0.5 accent-teal-600"
                />
                <span className="min-w-0">
                  <span className="block text-sm font-medium">{scope.label}</span>
                  <span className="block text-xs text-slate-500 dark:text-slate-400">{scope.description}</span>
                </span>
              </label>
            );
          })}
        </div>
      )}
    </div>
  );
}
