"use client";

/** One series on its own page (FRED-style): title, unit line, key figures, a chart or table of the same data,
 *  then source notes and a status mark. Every country row and search result opens this page. */
import { useEffect, useMemo, useState } from "react";
import { exportUrl, getObs } from "@/lib/api";
import { seriesFlags } from "@/lib/facets";
import { changeText, countryNames, FREQ_WORDS, periodText, unitWords, valueText } from "@/lib/glossary";
import { clip, isoDate, toPoints, type Pt } from "@/lib/stats";
import type { Meta, ObsSeries } from "@/lib/types";
import type { Focus } from "@/lib/focus";
import LineChart from "./LineChart";
import Seg from "./Seg";

const RANGES: [string, number | null][] = [["1Y", 1], ["5Y", 5], ["10Y", 10], ["20Y", 20], ["Max", null]];
const YEAR = 365.25 * 86_400_000;

/** The value about one year before the last point (nearest earlier point within 45 days of that date). */
function yearAgo(pts: Pt[]): Pt | null {
  const last = pts.at(-1);
  if (!last) return null;
  const target = last.t - YEAR;
  let best: Pt | null = null;
  for (const p of pts) if (p.t <= target + 3 * 86_400_000) best = p;
  return best && target - best.t < 45 * 86_400_000 ? best : null;
}

export default function SeriesPage({ meta, code, onCompare, onAsk, onOpenCountry, onOpenData }: {
  meta: Meta; code: string; onCompare: (code: string) => void; onAsk: (f: Focus) => void;
  onOpenCountry: (iso3: string) => void; onOpenData: () => void;
}) {
  const s = useMemo(() => meta.series.find((x) => x.code === code) ?? null, [meta, code]);
  const [loaded, setLoaded] = useState<{ code: string; obs?: ObsSeries; error?: string } | null>(null);
  const [range, setRange] = useState(s?.freq === "Y" ? "Max" : "10Y");
  const [view, setView] = useState<"chart" | "table">("chart");

  useEffect(() => {
    let live = true;
    getObs([code], false)
      .then((r) => live && setLoaded({ code, obs: r[code] }))
      .catch((e: Error) => live && setLoaded({ code, error: e.message }));
    return () => { live = false; };
  }, [code]);
  const obs = loaded?.code === code ? loaded.obs ?? null : null;
  const error = loaded?.code === code ? loaded.error ?? null : null;

  const all = useMemo(() => (obs ? toPoints(obs) : []), [obs]);
  const pts = useMemo(() => {
    const years = RANGES.find(([k]) => k === range)?.[1] ?? null;
    const end = all.at(-1)?.t ?? 0;
    return clip(all, years == null || !end ? null : end - years * YEAR);
  }, [all, range]);

  if (!s) return <p className="text-muted">No series called <span className="font-mono">{code}</span> in the catalogue.</p>;

  const country = countryNames(meta).get(s.country_iso3) ?? s.country_iso3;
  const unit = obs?.unit ?? s.unit;
  const last = all.at(-1) ?? null;
  const before = yearAgo(all);
  const change = changeText(last?.v ?? null, before?.v ?? null, unit);
  const hi = pts.length ? pts.reduce((a, b) => (b.v > a.v ? b : a)) : null;
  const lo = pts.length ? pts.reduce((a, b) => (b.v < a.v ? b : a)) : null;
  const flags = seriesFlags(s);
  const when = (p: Pt | null) => periodText(p ? isoDate(p.t) : null, s.freq);

  return (
    <article className="ra-fade-in grid gap-4">
      <section className="rounded-lg border border-line bg-surface p-5">
        <button onClick={() => onOpenCountry(s.country_iso3)} className="text-[13px] text-brand hover:underline">← {country}</button>
        <h2 className="mt-1 font-serif text-2xl leading-snug">{s.name}</h2>
        <p className="mt-1 text-[13.5px] text-muted">
          {unitWords(unit)} · {FREQ_WORDS[s.freq] ?? s.freq} · {country}
        </p>
        {last && (
          <p className="mt-3 text-[15px]">
            Latest: <strong className="num">{valueText(last.v, unit)}</strong> in {when(last)}
            {change && before && <>, <span className="font-semibold">{change.text}</span> from {valueText(before.v, unit)} a year earlier</>}.
          </p>
        )}
        <div className="mt-4 flex flex-wrap gap-2">
          <button onClick={() => onCompare(code)} className="min-h-6 rounded-md bg-brand px-3 py-1.5 text-[13px] font-semibold text-brand-ink hover:opacity-90">Compare with…</button>
          <button onClick={() => onAsk({ kind: "series", id: code, label: `${s.name} (${code})` })}
            className="min-h-6 rounded-md border border-line px-3 py-1.5 text-[13px] font-semibold text-brand hover:bg-surface-2">Ask about this</button>
          <a href={exportUrl([code], false)} className="min-h-6 rounded-md border border-line px-3 py-1.5 text-[13px] text-ink no-underline hover:bg-surface-2">Download CSV</a>
        </div>
      </section>

      <section className="rounded-lg border border-line bg-surface p-4">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <Seg value={view} onChange={setView} options={[["chart", "Chart"], ["table", "Table"]]} />
          <Seg value={range} onChange={setRange} options={RANGES.map(([k]) => [k, k === "Max" ? "All" : k])} />
        </div>
        {error && <p className="rounded-md bg-surface-2 px-3 py-2 text-[13px] text-bad">{error}</p>}
        {!obs && !error && <div className="grid h-[400px] place-items-center text-muted">Loading…</div>}
        {obs && pts.length === 0 && <p className="text-muted">No values in this period. Choose a longer one.</p>}
        {obs && pts.length > 0 && (view === "chart" ? (
          <LineChart lines={[{ code, label: s.name, slot: 0, pts }]} log={false} unit={unitWords(unit)} />
        ) : (
          <div className="max-h-[420px] overflow-auto">
            <table className="w-full max-w-md text-[13px]">
              <thead className="sticky top-0 bg-surface text-left text-muted">
                <tr className="border-b border-line"><th className="py-1.5 font-semibold">Period</th><th className="text-right font-semibold">Value ({unitWords(unit)})</th></tr>
              </thead>
              <tbody>
                {[...pts].reverse().slice(0, 600).map((p) => (
                  <tr key={p.t} className="border-b border-line"><td className="num py-1">{when(p)}</td><td className="num text-right">{valueText(p.v, unit)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
        {pts.length > 0 && (
          <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-1 text-[13px] sm:grid-cols-4">
            <div><dt className="text-muted">Highest in this period</dt><dd className="num">{valueText(hi?.v, unit)} <span className="text-muted">({when(hi)})</span></dd></div>
            <div><dt className="text-muted">Lowest in this period</dt><dd className="num">{valueText(lo?.v, unit)} <span className="text-muted">({when(lo)})</span></dd></div>
            <div><dt className="text-muted">Data starts</dt><dd className="num">{when(all[0] ?? null)}</dd></div>
            <div><dt className="text-muted">Values stored</dt><dd className="num">{all.length.toLocaleString("en-IN")}</dd></div>
          </dl>
        )}
      </section>

      <section className="rounded-lg border border-line bg-surface p-4 text-[13px]">
        <h3 className="mb-2 font-semibold">Source and checks</h3>
        <p>
          {flags.length === 0
            ? <span className="font-semibold text-accent">✓ OK</span>
            : <span className="font-semibold text-warn">⚠ Check</span>}
          <span className="ml-2">{flags.length === 0 ? "The automatic checks found nothing wrong." : `The automatic checks found: ${flags.join("; ")}.`}</span>
          <button onClick={onOpenData} className="ml-2 text-brand hover:underline">Known problems with the data</button>
        </p>
        <p className="mt-2"><span className="text-muted">Source:</span> {s.source} <span className="font-mono text-[12px] text-muted">{s.source_code}</span></p>
        <p className="mt-1"><span className="text-muted">Terms of use:</span> {s.licence}</p>
        <p className="mt-1"><span className="text-muted">Last value:</span> {periodText(s.last_date, s.freq)} · <span className="text-muted">fetched</span> {s.retrieved_at?.slice(0, 10)}</p>
        <details className="mt-3">
          <summary className="cursor-pointer text-muted">About this series (codes and categories)</summary>
          <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
            <dt className="text-muted">Code</dt><dd className="font-mono text-[12px]">{s.code}</dd>
            <dt className="text-muted">Topic</dt><dd>{[s.domain, s.category, s.subcategory].filter(Boolean).join(" › ")}</dd>
            <dt className="text-muted">Kind</dt><dd>{s.kind}</dd>
            <dt className="text-muted">Group in the store</dt><dd>{s.layer} (stage {s.stage})</dd>
            <dt className="text-muted">Unit as stored</dt><dd>{s.unit}{s.currency ? ` · ${s.currency}` : ""}</dd>
          </dl>
        </details>
      </section>
    </article>
  );
}
