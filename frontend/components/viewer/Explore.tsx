"use client";

import { useEffect, useMemo, useState } from "react";
import { exportUrl, getObs } from "@/lib/api";
import { clip, correlation, fmt, monthEnd, pct, PRICE_KINDS, rebase, stats, toPoints } from "@/lib/stats";
import { EMPTY_FILTER, matches, type SeriesFilter } from "@/lib/facets";
import { type Company, type Meta, type ObsSeries, type SeriesMeta } from "@/lib/types";
import CompanyPicker from "./CompanyPicker";
import AskButton from "./AskButton";
import type { Focus } from "@/lib/focus";
import LineChart, { type Line } from "./LineChart";
import Seg from "./Seg";
import SeriesFilters from "./SeriesFilters";
import Term from "./Term";

export type Pick = { code: string; slot: number };
type Mode = "rebased" | "level";
const RANGES: [string, number | null][] = [["1Y", 1], ["3Y", 3], ["5Y", 5], ["10Y", 10], ["20Y", 20], ["Max", null]];

/** Compare: up to 8 series or companies on one chart, rebased to 100 by default; statistics behind "Analyse". */
export default function Explore({ meta, country: country0, picks, toggle, onOpenCompanies, extra, onAddCompany, onAsk }: {
  meta: Meta; country: string | null; picks: Pick[]; toggle: (code: string) => void; onOpenCompanies: () => void;
  extra: Record<string, SeriesMeta>; onAddCompany: (c: Company) => void; onAsk?: (f: Focus) => void;
}) {
  const [country, setCountry] = useState<string | null>(country0);
  const [analyse, setAnalyse] = useState(false);
  const [f, setF] = useState<SeriesFilter>(EMPTY_FILTER);
  const [q, setQ] = useState("");
  const [inr, setInr] = useState(true);
  const [mode, setMode] = useState<Mode>("rebased");
  const [log, setLog] = useState(false);
  const [range, setRange] = useState("10Y");
  const [showTable, setShowTable] = useState(false);
  const [cache, setCache] = useState<Record<string, ObsSeries>>({});
  const [loadError, setLoadError] = useState<string | null>(null);

  const byCode = useMemo(() => new Map([...meta.series, ...Object.values(extra)].map((s) => [s.code, s])), [meta, extra]);
  const rank = useMemo(() => new Map(meta.countries.map((c) => [c.iso3, c.rank])), [meta]);

  const list = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return meta.series
      .filter((s) => matches(s, f, country)
        && (!needle || s.code.toLowerCase().includes(needle) || s.name.toLowerCase().includes(needle)))
      .sort((a, b) => (a.stage ?? 9) - (b.stage ?? 9) || (a.domain ?? "").localeCompare(b.domain ?? "")
        || (a.category ?? "").localeCompare(b.category ?? "") || (a.subcategory ?? "").localeCompare(b.subcategory ?? "")
        || (rank.get(a.country_iso3) ?? 99) - (rank.get(b.country_iso3) ?? 99) || a.code.localeCompare(b.code));
  }, [meta, country, f, q, rank]);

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

  const anyConvertible = view.rows.some((r) => r.isPrice && r.s.layer !== "fx" && r.s.layer !== "fx_official");

  return (
    <div className="grid items-start gap-4 xl:grid-cols-[340px_1fr]">
      {/* series browser */}
      <section className="rounded-lg border border-line bg-surface p-3">
        <div className="grid gap-2">
          <label className="grid gap-0.5">
            <span className="text-[12px] font-medium text-muted">Country</span>
            <select value={country ?? ""} onChange={(e) => setCountry(e.target.value || null)} className="w-full rounded-md border border-line bg-surface px-2 py-1.5 text-[13px]">
              <option value="">All countries</option>
              {[...meta.countries].sort((a, b) => a.name.localeCompare(b.name)).map((c) => <option key={c.iso3} value={c.iso3}>{c.name}</option>)}
            </select>
          </label>
          <SeriesFilters meta={meta} country={country} f={f} setF={setF} q={q} setQ={setQ} onOpenCompanies={onOpenCompanies} />
          <CompanyPicker onAdd={onAddCompany} disabled={picks.length >= 8} />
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
                      {s.category ?? s.layer} › {s.subcategory ?? ""} · {s.first_date?.slice(0, 4)}–{s.last_date?.slice(0, 7)} · {s.n_obs.toLocaleString("en-IN")} obs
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
          <Seg value={mode} onChange={setMode} options={[["rebased", "Growth (start = 100)"], ["level", "Actual values"]]} />
          <Seg value={inr ? "inr" : "local"} onChange={(v) => setInr(v === "inr")} options={[["inr", "In rupees"], ["local", "Own currency"]]} />
          <Seg value={log ? "log" : "lin"} onChange={(v) => setLog(v === "log")} options={[["lin", "Normal scale"], ["log", "Log scale"]]} />
          <span className="flex-1" />
          <button onClick={() => setAnalyse((v) => !v)} aria-pressed={analyse} className="min-h-6 rounded-md border border-line px-2.5 py-1 text-[12.5px] hover:bg-surface-2">
            {analyse ? "Hide analysis" : "Analyse"}
          </button>
          <button onClick={() => setShowTable((v) => !v)} className="min-h-6 rounded-md border border-line px-2.5 py-1 text-[12.5px] hover:bg-surface-2">
            {showTable ? "Hide table" : "Table"}
          </button>
          {picks.length > 0 && (
            <a href={exportUrl(picks.map((p) => p.code), inr)} className="rounded-md border border-line px-2.5 py-1 text-[12.5px] text-ink no-underline hover:bg-surface-2">
              Export CSV
            </a>
          )}
        </div>

        {loadError && <p className="mb-2 rounded-md bg-surface-2 px-3 py-2 text-[12.5px] text-bad">{loadError}</p>}
        {mode === "rebased" && view.lines.length > 0 && (
          <p className="mb-2 text-[13px] text-muted">
            <Term id="rebased">Each line starts at 100</Term> on its first date in this range
            {(() => { const t = Math.max(...view.lines.map((l) => l.pts[0]?.t ?? 0)); return t ? ` (the latest start is ${new Date(t).toISOString().slice(0, 10)})` : ""; })()}.
            150 means up 50%.
          </p>
        )}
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
          <p className="mb-2 text-[12px] text-muted">INR uses BIS official rates (USD/INR daily from 1973, monthly averages from 1957), then Yahoo for days BIS has not published yet. Dates before a currency&apos;s FX history drop out.</p>
        )}

        {picks.length === 0 ? (
          <div className="grid h-[400px] place-items-center text-muted">Tick up to 8 series on the left, or add a company.</div>
        ) : (
          <LineChart lines={view.lines} log={log} unit={mode === "rebased" ? "rebased to 100" : view.units.join(", ")} />
        )}

        {/* legend: always present for 2+ series, so identity never rests on colour alone */}
        <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1.5 text-[12.5px]">
          {picks.map((p) => {
            const s = byCode.get(p.code);
            return (
              <span key={p.code} className="inline-flex items-center">
                <button onClick={() => toggle(p.code)} title="Remove" className="text-left hover:underline">
                  <span className="mr-1.5 inline-block size-2.5 rounded-[3px] align-[-1px]" style={{ background: `var(--series-${p.slot + 1})` }} />
                  {s?.name ?? p.code} <span className="font-mono text-[11px] text-muted">{p.code}</span> <span className="text-muted">×</span>
                </button>
                <AskButton onAsk={onAsk} focus={p.code.startsWith("EQ:")
                  ? { kind: "company", id: p.code.slice(3), label: s?.name ?? p.code.slice(3) }
                  : { kind: "series", id: p.code, label: s?.name ? `${s.name} (${p.code})` : p.code }} />
              </span>
            );
          })}
        </div>

        {analyse && view.shown.length > 0 && (
          <div className="mt-4 overflow-auto">
            <table className="w-full text-[12.5px]">
              <thead className="text-left text-muted">
                <tr className="border-b border-line">
                  <th className="py-1.5 pr-3 font-semibold">Series</th><th className="pr-3 font-semibold">Unit</th>
                  <th className="pr-3 font-semibold">From</th><th className="pr-3 text-right font-semibold">Last</th>
                  <th className="pr-3 text-right font-semibold"><Term id="cagr">Yearly growth</Term> / change</th><th className="pr-3 text-right font-semibold"><Term id="volatility">Swings</Term></th>
                  <th className="text-right font-semibold"><Term id="drawdown">Worst fall</Term></th>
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

        {analyse && corr && (
          <div className="mt-4 overflow-auto">
            <h3 className="mb-1 text-[12px] font-semibold uppercase tracking-wide text-muted"><Term id="correlation">Correlation</Term> of monthly returns / changes</h3>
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
                      // diverging: orange (negative) <-> grey midpoint <-> blue (positive); the number is always printed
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
