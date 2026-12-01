"use client";

import { useEffect, useMemo, useState } from "react";
import { exportUrl, getObs } from "@/lib/api";
import { clip, correlation, fmt, monthEnd, pct, PRICE_KINDS, rebase, stats, toPoints } from "@/lib/stats";
import { LAYER_LABELS, type Meta, type ObsSeries, type SeriesMeta } from "@/lib/types";
import LineChart, { type Line } from "./LineChart";

export type Pick = { code: string; slot: number };
type Mode = "rebased" | "level";
const RANGES: [string, number | null][] = [["1Y", 1], ["3Y", 3], ["5Y", 5], ["10Y", 10], ["20Y", 20], ["Max", null]];

function Seg<T extends string>({ value, options, onChange }: { value: T; options: [T, string][]; onChange: (v: T) => void }) {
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

export default function Explore({ meta, country, picks, toggle }: {
  meta: Meta; country: string | null; picks: Pick[]; toggle: (code: string) => void;
}) {
  const [stage, setStage] = useState(0);
  const [layer, setLayer] = useState("");
  const [q, setQ] = useState("");
  const [inr, setInr] = useState(true);
  const [mode, setMode] = useState<Mode>("rebased");
  const [log, setLog] = useState(false);
  const [range, setRange] = useState("10Y");
  const [showTable, setShowTable] = useState(false);
  const [cache, setCache] = useState<Record<string, ObsSeries>>({});
  const [loadError, setLoadError] = useState<string | null>(null);

  const byCode = useMemo(() => new Map(meta.series.map((s) => [s.code, s])), [meta]);
  const rank = useMemo(() => new Map(meta.countries.map((c) => [c.iso3, c.rank])), [meta]);
  const stageOf = useMemo(() => {
    const m = new Map<string, number>();
    meta.stages.forEach((s) => s.layers.forEach((l) => m.set(l, s.stage)));
    return m;
  }, [meta]);

  const list = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return meta.series
      .filter((s) => (!country || s.country_iso3 === country)
        && (!stage || stageOf.get(s.layer) === stage)
        && (!layer || s.layer === layer)
        && (!needle || s.code.toLowerCase().includes(needle) || s.name.toLowerCase().includes(needle)))
      .sort((a, b) => (stageOf.get(a.layer) ?? 9) - (stageOf.get(b.layer) ?? 9)
        || (rank.get(a.country_iso3) ?? 99) - (rank.get(b.country_iso3) ?? 99) || a.code.localeCompare(b.code));
  }, [meta, country, stage, layer, q, stageOf, rank]);

  // fetch whatever the current selection is missing, in one request
  useEffect(() => {
    const missing = picks.map((p) => p.code).filter((c) => !cache[`${c}|${inr}`]);
    if (!missing.length) return;
    let live = true;
    getObs(missing, inr)
      .then((res) => live && setCache((cur) => ({ ...cur, ...Object.fromEntries(Object.entries(res).map(([c, o]) => [`${c}|${inr}`, o])) })))
      .catch((e: Error) => live && setLoadError(e.message));
    return () => { live = false; };
  }, [picks, inr, cache]);

  const view = useMemo(() => {
    const loaded = picks
      .map((p) => ({ p, s: byCode.get(p.code), o: cache[`${p.code}|${inr}`] }))
      .filter((x): x is { p: Pick; s: SeriesMeta; o: ObsSeries } => !!x.s && !!x.o);
    const years = RANGES.find(([k]) => k === range)?.[1] ?? null;
    const end = Math.max(...loaded.map(({ o }) => Date.parse(`${o.dates[o.dates.length - 1]}T00:00:00Z`)), 0);
    const from = years == null || !end ? null : end - years * 365.25 * 86_400_000;
    const rows = loaded.map(({ p, s, o }) => {
      const raw = clip(toPoints(o), from);
      const isPrice = PRICE_KINDS.has(s.kind);
      return { p, s, unit: o.unit, raw, isPrice, st: stats(raw, isPrice) };
    });
    const excluded = mode === "rebased" ? rows.filter((r) => !r.isPrice) : [];
    const shown = rows.filter((r) => !excluded.includes(r) && r.raw.length);
    const units = [...new Set(shown.map((r) => r.unit))];
    const mixed = mode === "level" && units.length > 1;
    const lines: Line[] = mixed ? [] : shown.map((r) => ({
      code: r.p.code, slot: r.p.slot, label: r.s.name,
      pts: mode === "rebased" ? rebase(r.raw) : r.raw,
    }));
    return { rows, shown, excluded, units, mixed, lines };
  }, [picks, byCode, cache, inr, range, mode]);

  const corr = useMemo(() => {
    const r = view.shown;
    return r.length < 2 ? null : r.map((a) => r.map((b) => (a === b ? { r: 1, n: 0 } : correlation(a.raw, b.raw, a.isPrice, b.isPrice))));
  }, [view.shown]);

  const table = useMemo(() => {
    if (!showTable) return null;
    const maps = view.shown.map((r) => monthEnd(r.raw));
    const months = [...new Set(maps.flatMap((m) => [...m.keys()]))].sort().reverse().slice(0, 360);
    return { months, maps };
  }, [showTable, view.shown]);

  const layers = meta.stages.filter((s) => !stage || s.stage === stage).flatMap((s) => s.layers);
  const anyConvertible = view.rows.some((r) => r.isPrice && r.s.layer !== "fx" && r.s.layer !== "fx_official");

  return (
    <div className="grid items-start gap-4 xl:grid-cols-[340px_1fr]">
      {/* series browser */}
      <section className="rounded-lg border border-line bg-surface p-3">
        <div className="grid gap-2">
          <select value={stage} onChange={(e) => { setStage(+e.target.value); setLayer(""); }}
            className="rounded-md border border-line bg-surface px-2 py-1.5 text-[13px]">
            <option value={0}>All stages</option>
            {meta.stages.map((s) => <option key={s.stage} value={s.stage}>{s.stage}. {s.name}</option>)}
          </select>
          <select value={layer} onChange={(e) => setLayer(e.target.value)}
            className="rounded-md border border-line bg-surface px-2 py-1.5 text-[13px]">
            <option value="">All layers</option>
            {layers.map((l) => <option key={l} value={l}>{LAYER_LABELS[l] ?? l}</option>)}
          </select>
          <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search code or name"
            className="rounded-md border border-line bg-surface px-2 py-1.5 text-[13px]" />
          <p className="text-[12px] text-muted">{list.length} series{country ? ` in ${country}` : ""} · {picks.length}/8 selected</p>
        </div>
        <ul className="mt-2 max-h-[600px] overflow-auto">
          {list.slice(0, 400).map((s) => {
            const pick = picks.find((p) => p.code === s.code);
            return (
              <li key={s.code}>
                <label className="grid cursor-pointer grid-cols-[16px_1fr] gap-2 rounded-md px-1.5 py-1.5 hover:bg-surface-2">
                  <input type="checkbox" checked={!!pick} disabled={!pick && picks.length >= 8} onChange={() => toggle(s.code)}
                    className="mt-0.5" style={pick ? { accentColor: `var(--series-${pick.slot + 1})` } : undefined} />
                  <span className="min-w-0">
                    <span className="block truncate text-[13px]">{s.name}</span>
                    <span className="block font-mono text-[11px] text-muted">{s.code}</span>
                    <span className="block text-[11px] text-muted">
                      {LAYER_LABELS[s.layer] ?? s.layer} · {s.first_date?.slice(0, 4)}–{s.last_date?.slice(0, 7)} · {s.n_obs.toLocaleString("en-IN")} obs
                      {s.non_positive > 0 && <span className="text-bad"> · {s.non_positive} non-positive</span>}
                    </span>
                  </span>
                </label>
              </li>
            );
          })}
        </ul>
      </section>

      {/* chart area */}
      <section className="min-w-0 rounded-lg border border-line bg-surface p-4">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <Seg value={range} onChange={setRange} options={RANGES.map(([k]) => [k, k])} />
          <Seg value={mode} onChange={setMode} options={[["rebased", "Rebased = 100"], ["level", "Level"]]} />
          <Seg value={inr ? "inr" : "local"} onChange={(v) => setInr(v === "inr")} options={[["inr", "INR"], ["local", "Local currency"]]} />
          <Seg value={log ? "log" : "lin"} onChange={(v) => setLog(v === "log")} options={[["lin", "Linear"], ["log", "Log"]]} />
          <span className="flex-1" />
          <button onClick={() => setShowTable((v) => !v)} className="rounded-md border border-line px-2.5 py-1 text-[12.5px] hover:bg-surface-2">
            {showTable ? "Hide table" : "Table view"}
          </button>
          {picks.length > 0 && (
            <a href={exportUrl(picks.map((p) => p.code), inr)} className="rounded-md border border-line px-2.5 py-1 text-[12.5px] text-ink no-underline hover:bg-surface-2">
              Export CSV
            </a>
          )}
        </div>

        {loadError && <p className="mb-2 rounded-md bg-surface-2 px-3 py-2 text-[12.5px] text-bad">{loadError}</p>}
        {view.excluded.length > 0 && (
          <p className="mb-2 rounded-md bg-surface-2 px-3 py-2 text-[12.5px] text-muted">
            Rebasing applies to prices only. Not shown: {view.excluded.map((r) => r.s.name).join(", ")}. Switch to Level to plot rates, yields and indicators.
          </p>
        )}
        {view.mixed && (
          <p className="mb-2 rounded-md bg-surface-2 px-3 py-2 text-[12.5px] text-muted">
            These series have different units ({view.units.join(", ")}), and one chart has one axis. Switch to Rebased for prices, or select series that share a unit.
          </p>
        )}
        {inr && anyConvertible && (
          <p className="mb-2 text-[12px] text-muted">INR uses Yahoo USD/INR, which starts in Dec 2003; earlier dates drop out.</p>
        )}

        {picks.length === 0 ? (
          <div className="grid h-[400px] place-items-center text-muted">Pick up to 8 series on the left.</div>
        ) : (
          <LineChart lines={view.lines} log={log} unit={mode === "rebased" ? "rebased to 100" : view.units.join(", ")} />
        )}

        {/* legend: always present for 2+ series, so identity never rests on colour alone */}
        <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1.5 text-[12.5px]">
          {picks.map((p) => {
            const s = byCode.get(p.code);
            return (
              <button key={p.code} onClick={() => toggle(p.code)} title="Remove" className="text-left hover:underline">
                <span className="mr-1.5 inline-block size-2.5 rounded-[3px] align-[-1px]" style={{ background: `var(--series-${p.slot + 1})` }} />
                {s?.name ?? p.code} <span className="font-mono text-[11px] text-muted">{p.code}</span> <span className="text-muted">×</span>
              </button>
            );
          })}
        </div>

        {view.shown.length > 0 && (
          <div className="mt-4 overflow-auto">
            <table className="w-full text-[12.5px]">
              <thead className="text-left text-muted">
                <tr className="border-b border-line">
                  <th className="py-1.5 pr-3 font-semibold">Series</th><th className="pr-3 font-semibold">Unit</th>
                  <th className="pr-3 font-semibold">From</th><th className="pr-3 text-right font-semibold">Last</th>
                  <th className="pr-3 text-right font-semibold">CAGR / change</th><th className="pr-3 text-right font-semibold">Ann. vol</th>
                  <th className="text-right font-semibold">Max drawdown</th>
                </tr>
              </thead>
              <tbody>
                {view.shown.map(({ p, s, unit, st, isPrice }) => (
                  <tr key={p.code} className="border-b border-line">
                    <td className="py-1.5 pr-3"><span className="mr-1.5 inline-block size-2.5 rounded-[3px]" style={{ background: `var(--series-${p.slot + 1})` }} />{s.name}</td>
                    <td className="pr-3 text-muted">{unit}</td>
                    <td className="num pr-3 text-muted">{st.first ? new Date(st.first.t).toISOString().slice(0, 10) : "—"}</td>
                    <td className="num pr-3 text-right">{fmt(st.last?.v)}</td>
                    <td className="num pr-3 text-right">{isPrice ? pct(st.cagr) : `${fmt(st.change)} ${unit}`}</td>
                    <td className="num pr-3 text-right">{isPrice ? pct(st.vol) : fmt(st.vol)}</td>
                    <td className="num text-right">{isPrice ? pct(st.maxDrawdown) : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-1 text-[11.5px] text-muted">
              Over the selected range, in the currency shown. Prices: CAGR, volatility of log returns, worst peak-to-trough. Rates and indicators: change and volatility of changes, in their unit.
            </p>
          </div>
        )}

        {corr && (
          <div className="mt-4 overflow-auto">
            <h3 className="mb-1 text-[12px] font-semibold uppercase tracking-wide text-muted">Correlation of monthly returns / changes</h3>
            <table className="text-[12px]">
              <thead>
                <tr><th />{view.shown.map((r) => <th key={r.p.code} className="px-2 py-1 font-mono text-[11px] font-normal text-muted">{r.p.code}</th>)}</tr>
              </thead>
              <tbody>
                {view.shown.map((a, i) => (
                  <tr key={a.p.code}>
                    <th className="pr-2 text-left font-mono text-[11px] font-normal text-muted">{a.p.code}</th>
                    {corr[i].map((c, j) => {
                      const r = c?.r ?? null;
                      // diverging: red (negative) <-> grey midpoint <-> blue (positive); the number is always printed
                      const bg = r == null || i === j ? "transparent"
                        : `color-mix(in oklab, var(${r >= 0 ? "--div-pos" : "--div-neg"}) ${Math.round(Math.abs(r) * 55)}%, var(--div-mid))`;
                      return (
                        <td key={j} className="num px-2 py-1 text-right" style={{ background: bg }}
                          title={c && i !== j ? `${c.n} overlapping months` : undefined}>
                          {i === j ? "—" : r == null ? "n/a" : r.toFixed(2)}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {table && (
          <div className="mt-4 max-h-[420px] overflow-auto">
            <table className="w-full text-[12px]">
              <thead className="sticky top-0 bg-surface text-muted">
                <tr><th className="py-1 text-left font-semibold">Month end</th>{view.shown.map((r) => <th key={r.p.code} className="px-2 text-right font-mono text-[11px] font-normal">{r.p.code}</th>)}</tr>
              </thead>
              <tbody>
                {table.months.map((m) => (
                  <tr key={m} className="border-b border-line">
                    <td className="num py-1">{m}</td>
                    {table.maps.map((mp, i) => <td key={i} className="num px-2 text-right">{fmt(mp.get(m))}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
