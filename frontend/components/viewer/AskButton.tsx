"use client";

import type { Focus } from "@/lib/focus";

/** A small "Ask" control on any piece of data: opens the chat focused on it. Stops the click from reaching rows. */
export default function AskButton({ focus, onAsk, className = "" }: {
  focus: Focus; onAsk?: (f: Focus) => void; className?: string;
}) {
  if (!onAsk) return null;
  return (
    <button type="button" onClick={(e) => { e.stopPropagation(); onAsk(focus); }}
      title={`Ask about ${focus.label}`} aria-label={`Ask about ${focus.label}`}
      className={`ml-1.5 inline-flex items-center rounded-full border border-line px-1.5 py-[1px] align-middle text-[10.5px] font-semibold text-brand hover:border-brand hover:bg-surface-2 ${className}`}>
      Ask
    </button>
  );
}
