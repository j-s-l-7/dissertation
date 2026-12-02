"use client";

import { useEffect, useMemo, useState } from "react";
import { getCoverage } from "@/lib/api";
import type { CoverageRow, Meta } from "@/lib/types";

const n = (v: number | null | undefined) => (v == null ? "—" : Math.round(v).toLocaleString("en-IN"));

/** What the store holds per market: companies, price coverage and history depth. */
export default function Coverage({ meta, onOpenScreen }: { meta: Meta; onOpenScreen: (iso3: string) => void }) {
  const [rows, setRows] = useState<CoverageRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    getCoverage().then((r) => live && setRows(r)).catch((e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, []);

  const name = useMemo(() => new Map(meta.countries.map((c) => [c.iso3, c.name])), [meta]);
  const total = useMemo(() => rows?.reduce((a, r) => ({
    listed: a.listed + r.listed, primary_common: a.primary_common + r.primary_common,
    with_prices: a.with_prices + r.with_prices, primary_common_with_prices: a.primary_common_with_prices + r.primary_common_with_prices,
    daily_rows: a.daily_rows + r.daily_rows,
  }), { listed: 0, primary_common: 0, with_prices: 0, primary_common_with_prices: 0, daily_rows: 0 }), [rows]);
  const seriesObs = meta.series.reduce((a, s) => a + (s.n_obs || 0), 0);

  return (
    <section className="min-w-0 rounded-lg border border-line bg-surface p-4">
      <p className="mb-3 text-[12.5px] text-muted">
        Country series: {meta.series.length.toLocaleString("en-IN")} series, {seriesObs.toLocaleString("en-IN")} observations
        (details in Data quality). Companies, per market, as of the last <span className="font-mono">equity build</span>:
      </p>
      {error && <p className="mb-2 rounded-md bg-surface-2 px-3 py-2 text-[12.5px] text-bad">{error}</p>}
      {rows && (
        <div className="overflow-auto">
          <table className="w-full text-[12.5px]">
            <thead className="text-left text-muted">
              <tr className="border-b border-line">
                <th className="py-1.5 pr-3 font-semibold">Market</th>
                <th className="pr-3 text-right font-semibold">Listed (all lines)</th>
                <th className="pr-3 text-right font-semibold">Primary common</th>
                <th className="pr-3 text-right font-semibold">With prices</th>
                <th className="pr-3 text-right font-semibold">Primary common with prices</th>
                <th className="pr-3 text-right font-semibold">Daily rows</th>
                <th className="pr-3 font-semibold">Earliest</th>
                <th className="font-semibold">Typical start</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const share = r.primary_common ? r.primary_common_with_prices / r.primary_common : 0;
                return (
                  <tr key={r.iso3} className="border-b border-line">
                    <td className="py-1.5 pr-3">
                      <button onClick={() => onOpenScreen(r.iso3)} className="hover:underline" title="Screen this market">{name.get(r.iso3) ?? r.iso3}</button>
                    </td>
                    <td className="num pr-3 text-right text-muted">{n(r.listed)}</td>
                    <td className="num pr-3 text-right">{n(r.primary_common)}</td>
                    <td className="num pr-3 text-right text-muted">{n(r.with_prices)}</td>
                    <td className="num pr-3 text-right">
                      {n(r.primary_common_with_prices)} <span className="text-muted">({Math.round(share * 100)}%)</span>
                    </td>
                    <td className="num pr-3 text-right">{n(r.daily_rows)}</td>
                    <td className="num pr-3">{r.earliest ?? "—"}</td>
                    <td className="num">{r.median_first_year ? Math.round(r.median_first_year) : "—"}</td>
                  </tr>
                );
              })}
              {total && (
                <tr className="font-semibold">
                  <td className="py-1.5 pr-3">All markets</td>
                  <td className="num pr-3 text-right">{n(total.listed)}</td>
                  <td className="num pr-3 text-right">{n(total.primary_common)}</td>
                  <td className="num pr-3 text-right">{n(total.with_prices)}</td>
                  <td className="num pr-3 text-right">{n(total.primary_common_with_prices)}</td>
                  <td className="num pr-3 text-right">{n(total.daily_rows)}</td>
                  <td /><td />
                </tr>
              )}
            </tbody>
          </table>
          <p className="mt-2 text-[11.5px] leading-snug text-muted">
            Primary common = domestic companies&apos; main listing of ordinary shares (cross-listings, depositary receipts,
            funds and preferred lines excluded). Typical start = median first year of price history. Not covered: India
            (Scraper lake, not merged yet), Abu Dhabi (ADX) and Hanoi (HNX), which Yahoo does not list.
          </p>
        </div>
      )}
    </section>
  );
}
