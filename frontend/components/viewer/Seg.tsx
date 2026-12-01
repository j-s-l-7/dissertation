"use client";

/** Segmented control: one choice from a few options. */
export default function Seg<T extends string>({ value, options, onChange }: { value: T; options: [T, string][]; onChange: (v: T) => void }) {
  return (
    <div className="inline-flex overflow-hidden rounded-md border border-line bg-surface text-[12.5px]">
      {options.map(([v, label]) => (
        <button key={v} aria-pressed={value === v} onClick={() => onChange(v)}
          className={`border-r border-line px-2.5 py-1 last:border-r-0 ${value === v ? "bg-surface-2 font-semibold text-brand" : "text-muted hover:text-ink"}`}>
          {label}
        </button>
      ))}
    </div>
  );
}
