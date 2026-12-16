"use client";

/** World map: country x sector returns built bottom-up from company prices, which markets and sectors did well.
 *  A cell opens its index; from there one click lists the companies behind it. */

import { useEffect, useMemo, useState } from "react";
import { getHeatmap, getMarketIndex } from "@/lib/api";
import { pct, type Pt } from "@/lib/stats";
import { countryNames, periodText } from "@/lib/glossary";
import type { Heatmap, MarketIndex, Meta } from "@/lib/types";
import AskButton from "./AskButton";
import type { Focus } from "@/lib/focus";
import LineChart from "./LineChart";
import Seg from "./Seg";

type Win = "1y" | "3y" | "5y" | "10y";
type Stat = "median" | "ew";
type Ccy = "inr" | "local";

/** Symmetric diverging scale: orange (negative) - grey midpoint - blue (positive), clipped at +/- domain. Orange and
 *  blue stay apart for colour-blind readers, and every cell also prints its signed number. */
function cellColour(v: number, domain: number): string {
  const share = Math.min(1, Math.abs(v) / domain);
  return `color-mix(in oklab, var(${v >= 0 ? "--div-pos" : "--div-neg"}) ${Math.round(share * 70)}%, var(--div-mid))`;
}

const signed = (v: number, d = 1) => `${v > 0 ? "+" : ""}${pct(v, d)}`;

export default function Markets({ meta, onOpenScreen, onAsk }: { meta: Meta; onOpenScreen: (iso3: string, sector?: string | null) => void; onAsk?: (f: Focus) => void }) {
  const [win, setWin] = useState<Win>("1y");
  const [stat, setStat] = useState<Stat>("ew");
  const [ccy, setCcy] = useState<Ccy>("inr");
  const [heat, setHeat] = useState<Heatmap | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [cell, setCell] = useState<{ iso3: string; sector: string } | null>(null);
  const [loaded, setLoaded] = useState<{ key: string; data: MarketIndex } | null>(null);

  useEffect(() => {
    let live = true;
    getHeatmap(win, stat, ccy).then((h) => { if (live) { setHeat(h); setError(null); } })
      .catch((e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, [win, stat, ccy]);

  const idxKey = cell ? `${cell.iso3}|${cell.sector}|${stat}|${ccy}` : null;
  useEffect(() => {
    if (!cell || !idxKey) return;
    let live = true;
    getMarketIndex(cell.iso3, cell.sector, stat, ccy).then((d) => live && setLoaded({ key: idxKey, data: d }))
      .catch((e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, [cell, idxKey, stat, ccy]);
  const index = loaded && loaded.key === idxKey ? loaded.data : null;

  const grid = useMemo(() => {
    if (!heat) return null;
    const rank = new Map(meta.countries.map((c) => [c.iso3, c.rank]));
    const name = countryNames(meta);
    const rows = [...new Set(heat.cells.map((c) => c.iso3))].sort((a, b) => (rank.get(a) ?? 99) - (rank.get(b) ?? 99));
    // the two whole-market columns first (with and without delisted companies), then sectors A-Z
    const all = (s: string) => s.startsWith("All sectors");
    const cols = [...new Set(heat.cells.map((c) => c.sector))].filter((s) => s !== "Unclassified")
      .sort((a, b) => Number(all(b)) - Number(all(a)) || a.localeCompare(b));
    const at = new Map(heat.cells.map((c) => [`${c.iso3}|${c.sector}`, c]));
    // domain: 90th percentile of |value|, so one extreme cell does not wash out the rest
    const abs = heat.cells.map((c) => Math.abs(c.value)).sort((a, b) => a - b);
    const domain = Math.max(0.05, abs[Math.floor(abs.length * 0.9)] ?? 0.2);
    return { rows, cols, at, domain, name };
  }, [heat, meta]);

  const pts: Pt[] = useMemo(() => index ? index.dates.map((d, i) => ({ t: Date.parse(`${d}T00:00:00Z`), v: index.values[i] })) : [], [index]);

  return (
    <section className="min-w-0 rounded-lg border border-line bg-surface p-4">
      <h2 className="font-serif text-2xl">World map of stock markets</h2>
      <p className="mt-1 max-w-4xl text-[14px]">
        <strong>How to read this:</strong> each row is a country&apos;s stock market and each column a sector. Blue means
        share prices rose over the period, orange means they fell; darker means a bigger move, and the number says by how much.
        One period&apos;s colours can mislead: a strong year often follows a weak one. Click a cell for its history and its companies.
      </p>
      <div className="mb-3 mt-3 flex flex-wrap items-center gap-2">
        <Seg value={win} onChange={setWin} options={[["1y", "1 year"], ["3y", "3 years p.a."], ["5y", "5 years p.a."], ["10y", "10 years p.a."]]} />
        <Seg value={stat} onChange={setStat} options={[["ew", "Average company"], ["median", "Typical month (median)"]]} />
        <Seg value={ccy} onChange={setCcy} options={[["inr", "INR"], ["local", "Local currency"]]} />
        <span className="flex-1" />
        {heat?.as_of && <span className="text-[12.5px] text-muted">to the end of {periodText(heat.as_of, "M")}</span>}
      </div>
      {error && <p className="mb-2 rounded-md bg-surface-2 px-3 py-2 text-[12.5px] text-bad">{error}</p>}
      {grid && grid.rows.length === 0 && (
        <p className="text-muted">No market has enough built history for this window yet. Run <span className="font-mono">equity build</span> after the price download.</p>
      )}
      {grid && grid.rows.length > 0 && (
        <div className="overflow-auto">
          <table className="border-separate text-[12px]" style={{ borderSpacing: 2 }}>
            <thead>
              <tr>
                <th className="pr-2 text-left font-semibold text-muted">Market</th>
                {grid.cols.map((c) => <th key={c} className="max-w-[86px] px-1 align-bottom text-[11px] font-semibold leading-tight text-muted">{c}</th>)}
              </tr>
            </thead>
            <tbody>
              {grid.rows.map((iso3) => (
                <tr key={iso3}>
                  <th className="whitespace-nowrap pr-2 text-left font-normal">
                    <button onClick={() => onOpenScreen(iso3)} className="hover:underline" title="List this market's companies">{grid.name.get(iso3) ?? iso3}</button>
                  </th>
                  {grid.cols.map((sector) => {
                    const c = grid.at.get(`${iso3}|${sector}`);
                    const picked = cell?.iso3 === iso3 && cell?.sector === sector;
                    return (
                      <td key={sector} className="p-0">
                        {c ? (
                          <button onClick={() => setCell({ iso3, sector })}
                            title={`${grid.name.get(iso3) ?? iso3} · ${sector}: ${signed(c.value)} (${c.n} companies in the latest month, ${c.months} months)`}
                            className={`num block h-8 w-[86px] rounded-[4px] text-center text-[12px] text-ink ${picked ? "outline outline-2 outline-ink" : ""}`}
                            style={{ background: cellColour(c.value, grid.domain) }}>
                            {signed(c.value, 0)}<span className="ml-1 text-[10px] text-muted">{c.n}</span>
                          </button>
                        ) : <span className="block h-8 w-[86px] rounded-[4px] bg-surface-2" title="No data for this window" />}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
          <div className="mt-2 flex items-center gap-2 text-[11.5px] text-muted">
            <span className="num">fell {pct(grid.domain, 0)}</span>
            <span className="h-2.5 w-40 rounded-sm" style={{ background: "linear-gradient(90deg, color-mix(in oklab, var(--div-neg) 70%, var(--div-mid)), var(--div-mid), color-mix(in oklab, var(--div-pos) 70%, var(--div-mid)))" }} />
            <span className="num">rose {pct(grid.domain, 0)}</span>
            <span>· small grey number = companies counted · click a cell for its history, a market name for its companies</span>
          </div>
        </div>
      )}

      {cell && (
        <div className="mt-5 border-t border-line pt-4">
          <div className="mb-2 flex items-baseline gap-3">
            <h3 className="font-serif text-base">{grid?.name.get(cell.iso3) ?? cell.iso3} · {cell.sector}</h3>
            <span className="text-[12px] text-muted">{stat === "median" ? "median" : "equal-weight"} monthly return, compounded, {ccy === "inr" ? "INR" : "local currency"}, rebased to 100</span>
            <button onClick={() => onOpenScreen(cell.iso3, cell.sector.startsWith("All sectors") ? null : cell.sector)}
              className="ml-auto min-h-6 rounded-md border border-line px-3 py-1 text-[13px] font-semibold text-brand hover:bg-surface-2">Show these companies →</button>
            <AskButton onAsk={onAsk} focus={{ kind: "market_sector", id: `${cell.iso3}|${cell.sector}`, label: `${grid?.name.get(cell.iso3) ?? cell.iso3} · ${cell.sector}` }} />
            <button onClick={() => setCell(null)} className="text-[12.5px] text-muted hover:text-ink">Close ×</button>
          </div>
          {pts.length > 1 && <LineChart lines={[{ code: "idx", label: cell.sector, slot: 0, pts }]} log unit="index" />}
          {index && index.n.length > 0 && (
            <p className="mt-1 text-[12px] text-muted">Companies per month: {index.n[0]} at the start, {index.n[index.n.length - 1]} now.</p>
          )}
        </div>
      )}

      <details className="mt-4 text-[12px] leading-snug text-muted">
        <summary className="cursor-pointer">How this map is built, and its limits</summary>
        <p className="mt-1">
        Built bottom-up from primary common stocks without flagged price histories. Equal weight and median only:
        there are no historical share counts, so weighting the past by today&apos;s market cap would use future information.
        &ldquo;Median monthly return&rdquo; compounds each month&apos;s median across companies: it is not what the median
        company earned over the window, and over long windows it runs well below equal weight. Sectors cover
        today&apos;s listed companies. &ldquo;All sectors (incl. delisted)&rdquo; appears only for China and Taiwan, where
        delisted companies were added from exchange files (Brazil&apos;s are raw and left out); comparing it with
        &ldquo;All sectors (listed today)&rdquo; shows the survivorship gap. Elsewhere survivors still overstate past returns; use the official
        indices in Compare as the benchmark. Cells need 90% of the window&apos;s months and at least 5 companies; returns
        beyond one year are annualised; the month in progress is left out.
        </p>
      </details>
    </section>
  );
}
