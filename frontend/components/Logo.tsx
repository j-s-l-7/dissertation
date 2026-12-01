/** A globe with a rising line: country data over time. Uses currentColor plus the accent dot, like
 *  the Rebirth Assistant logo. */
export function Logo({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <circle cx="16" cy="16" r="12" fill="none" stroke="currentColor" strokeWidth="2.5" />
      <path d="M4.5 16h23M16 4c4 4 4 20 0 24M16 4c-4 4-4 20 0 24" fill="none" stroke="currentColor" strokeWidth="1.5" opacity=".45" />
      <path d="M8 21l5-5 4 3 6-7" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="23" cy="12" r="2.5" className="fill-accent" />
    </svg>
  );
}
