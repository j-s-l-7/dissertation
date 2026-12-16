"use client";

import { GLOSSARY } from "@/lib/glossary";

/** A word with a fixed glossary definition: dotted underline, definition on hover or keyboard focus. */
export default function Term({ id, children }: { id: string; children?: React.ReactNode }) {
  const g = GLOSSARY[id];
  if (!g) return <>{children}</>;
  return (
    <span tabIndex={0} title={`${g.term}: ${g.short}`} aria-label={`${g.term}. ${g.short}`}
      className="cursor-help underline decoration-muted decoration-dotted underline-offset-2">
      {children ?? g.term}
    </span>
  );
}
