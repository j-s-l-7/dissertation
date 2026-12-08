"use client";

import { useMemo } from "react";
import {
  CHILDREN, EMPTY_FILTER, facetCounts, FREQ_LABELS, matches, SOURCE_LABELS, STARTS_BY,
  type SeriesFilter, type TextField,
} from "@/lib/facets";
import { LAYER_LABELS, type Meta } from "@/lib/types";

const SELECT = "w-full rounded-md border border-line bg-surface px-2 py-1.5 text-[13px]";

/** One labelled select whose options carry counts under every other active filter. */
function Facet({ label, field, f, set, counts, render }: {
  label: string; field: TextField; f: SeriesFilter; set: (k: keyof SeriesFilter, v: string | number) => void;
  counts: [string, number][]; render?: (v: string) => string;
}) {
  const value = f[field];
  // keep the current value visible even when other filters leave it with no matches
  const opts = value && !counts.some(([v]) => v === value) ? [...counts, [value, 0] as [string, number]] : counts;
  if (!value && opts.length < 2) return null; // a facet with one option filters nothing
  return (
    <label className="grid gap-0.5">
      <span className="text-[11.5px] font-medium text-muted">{label}</span>
      <select value={value} onChange={(e) => set(field, e.target.value)} className={SELECT}>
        <option value="">All ({opts.reduce((a, [, n]) => a + n, 0)})</option>
        {opts.map(([v, n]) => <option key={v} value={v}>{render ? render(v) : v} ({n})</option>)}
      </select>
    </label>
  );
}

export default function SeriesFilters({ meta, country, f, setF, q, setQ, onOpenCompanies }: {
  meta: Meta; country: string | null; f: SeriesFilter; setF: (f: SeriesFilter) => void;
  q: string; setQ: (q: string) => void; onOpenCompanies: () => void;
}) {
  const set = (k: keyof SeriesFilter, v: string | number) => {
    const next = { ...f, [k]: v } as SeriesFilter;
    for (const c of CHILDREN[k] ?? []) (next as Record<string, unknown>)[c] = EMPTY_FILTER[c];
    setF(next);
  };
  const c = (field: TextField) => facetCounts(meta.series, f, country, field);
  const stageCounts = useMemo(() => {
    const m = new Map<number, number>();
    for (const s of meta.series) if (matches(s, f, country, "stage")) m.set(s.stage, (m.get(s.stage) ?? 0) + 1);
    return m;
  }, [meta, f, country]);

  const active = (Object.keys(EMPTY_FILTER) as (keyof SeriesFilter)[]).filter((k) => f[k] !== EMPTY_FILTER[k]);
  const chip = (k: keyof SeriesFilter): string => {
    const v = f[k];
    if (k === "stage") return `Stage ${v}`;
    if (k === "layer") return LAYER_LABELS[String(v)] ?? String(v);
    if (k === "freq") return FREQ_LABELS[String(v)] ?? String(v);
    if (k === "source") return SOURCE_LABELS[String(v)] ?? String(v);
    if (k === "startsBy") return `Starts by ${v}`;
    if (k === "quality") return v === "flagged" ? "Flagged only" : "Clean only";
    return String(v);
  };

  return (
    <div className="grid gap-2">
      <label className="grid gap-0.5">
        <span className="text-[11.5px] font-medium text-muted">Stage</span>
        <select value={f.stage} onChange={(e) => set("stage", +e.target.value)} className={SELECT}>
          <option value={0}>All stages</option>
          {meta.stages.map((s) => (
            <option key={s.stage} value={s.stage}>
              {s.stage}. {s.name}{s.layers.length ? ` (${stageCounts.get(s.stage) ?? 0})` : " (Companies tab)"}
            </option>
          ))}
        </select>
      </label>
      {f.stage === 9 ? (
        <div className="rounded-md bg-surface-2 p-2.5 text-[12.5px]">
          Company data has its own browser, with market, exchange, sector, industry, security type, listing and size filters.
          <button onClick={onOpenCompanies} className="mt-1.5 block font-semibold text-brand hover:underline">Open the Companies tab →</button>
        </div>
      ) : (
        <>
          <Facet label="Layer" field="layer" f={f} set={set} counts={c("layer")} render={(v) => LAYER_LABELS[v] ?? v} />
          <div className="mt-1 border-t border-line pt-2 text-[11px] font-semibold uppercase tracking-wide text-muted">Classification</div>
          <Facet label="Domain" field="domain" f={f} set={set} counts={c("domain")} />
          <Facet label="Category" field="category" f={f} set={set} counts={c("category")} />
          <Facet label="Subcategory" field="subcategory" f={f} set={set} counts={c("subcategory")} />
          <Facet label="Sector (same 11 as companies)" field="sector" f={f} set={set} counts={c("sector")} />
          <Facet label="Government level" field="gov_level" f={f} set={set} counts={c("gov_level")} />
          <details className="mt-1 border-t border-line pt-2" open={active.some((k) => ["region", "sub_region", "coverage", "income", "freq", "source", "instrument", "licence_class", "startsBy", "quality"].includes(k))}>
            <summary className="cursor-pointer text-[11px] font-semibold uppercase tracking-wide text-muted">More filters</summary>
            <div className="mt-2 grid gap-2">
              <Facet label="Region (UN M49)" field="region" f={f} set={set} counts={c("region")} />
              <Facet label="Sub-region" field="sub_region" f={f} set={set} counts={c("sub_region")} />
              <Facet label="Coverage tier" field="coverage" f={f} set={set} counts={c("coverage")} />
              <Facet label="Income group (World Bank)" field="income" f={f} set={set} counts={c("income")} />
              <Facet label="Frequency" field="freq" f={f} set={set} counts={c("freq")} render={(v) => FREQ_LABELS[v] ?? v} />
              <Facet label="Source" field="source" f={f} set={set} counts={c("source")} render={(v) => SOURCE_LABELS[v] ?? v} />
              <Facet label="Instrument" field="instrument" f={f} set={set} counts={c("instrument")} />
              <Facet label="Licence" field="licence_class" f={f} set={set} counts={c("licence_class")} />
              <label className="grid gap-0.5">
                <span className="text-[11.5px] font-medium text-muted">History starts by</span>
                <select value={f.startsBy} onChange={(e) => set("startsBy", +e.target.value)} className={SELECT}>
                  <option value={0}>Any start</option>
                  {STARTS_BY.map((y) => <option key={y} value={y}>{y} or earlier</option>)}
                </select>
              </label>
              <label className="grid gap-0.5">
                <span className="text-[11.5px] font-medium text-muted">Quality checks</span>
                <select value={f.quality} onChange={(e) => set("quality", e.target.value)} className={SELECT}>
                  <option value="">All series</option>
                  <option value="clean">Clean only</option>
                  <option value="flagged">Flagged only (stale, gaps, non-positive)</option>
                </select>
              </label>
            </div>
          </details>
        </>
      )}
      <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search code or name"
        className="rounded-md border border-line bg-surface px-2 py-1.5 text-[13px]" />
      {active.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {active.map((k) => (
            <button key={k} onClick={() => set(k, EMPTY_FILTER[k])} title="Remove filter"
              className="rounded-full border border-line bg-surface-2 px-2 py-0.5 text-[11.5px] hover:border-brand">
              {chip(k)} <span className="text-muted">×</span>
            </button>
          ))}
          <button onClick={() => setF(EMPTY_FILTER)} className="px-1 text-[11.5px] text-brand hover:underline">Clear all</button>
        </div>
      )}
    </div>
  );
}
