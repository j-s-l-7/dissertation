"use client";

import { useEffect, useMemo, useState } from "react";
import { getCoverage, getVerify } from "@/lib/api";
import type { CoverageRow, Meta, VerifySummary } from "@/lib/types";
import type { Focus } from "@/lib/focus";
import AskButton from "./AskButton";

const n = (v: number | null | undefined) => (v == null ? "—" : Math.round(v).toLocaleString("en-IN"));
// Verification checks grouped for the filter; the first matching prefix names the group.
const GROUPS: [string, string][] = [
  ["prices:", "Company prices"], ["cross-listing", "Cross-listings vs primary"], ["FX", "FX: Yahoo, BIS, ECB"],
  ["median company", "Bottom-up vs official index"], ["Yahoo vs TWSE", "External: TWSE"], ["", "Rates and yields"],
];
const groupOf = (check: string) => GROUPS.find(([p]) => check.startsWith(p))?.[1] ?? "Rates and yields";
/** How to read median_diff for each group. */
const diffLabel = (check: string, v: number | null) => {
  if (v == null || Number.isNaN(v)) return "—";
  if (check.startsWith("FX")) return `${(v * 100).toFixed(3)}%`;
  if (check.startsWith("cross-listing")) return `${(v * 100).toFixed(1)}%`;
  if (check.startsWith("median company")) return `corr ${v.toFixed(2)}`;
  if (check.startsWith("Yahoo vs TWSE")) return `${(v * 100).toFixed(1)}% match`;
  return `${v.toFixed(3)} pp`;
};

/** What the store holds per market: companies, price coverage and history depth. */
export default function Coverage({ meta, onOpenScreen, onAsk }: { meta: Meta; onOpenScreen: (iso3: string) => void; onAsk?: (f: Focus) => void }) {
  const [rows, setRows] = useState<CoverageRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [verify, setVerify] = useState<VerifySummary | null>(null);
  const [group, setGroup] = useState("Company prices");

  useEffect(() => {
    let live = true;
    getCoverage().then((r) => live && setRows(r)).catch((e: Error) => live && setError(e.message));
    getVerify().then((v) => live && setVerify(v)).catch(() => undefined);
    return () => { live = false; };
  }, []);
  const vrows = useMemo(() => verify?.rows.filter((r) => groupOf(r.check) === group) ?? [], [verify, group]);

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
                <th className="pr-3 font-semibold">Typical start</th>
                <th className="text-right font-semibold" title="Companies that left the exchange, added from exchange files (adjusted for dividends and splits / raw)">Delisted with prices</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const share = r.primary_common ? r.primary_common_with_prices / r.primary_common : 0;
                return (
                  <tr key={r.iso3} className="border-b border-line">
                    <td className="py-1.5 pr-3">
                      <button onClick={() => onOpenScreen(r.iso3)} className="hover:underline" title="Screen this market">{name.get(r.iso3) ?? r.iso3}</button>
                      <AskButton onAsk={onAsk} focus={{ kind: "country", id: r.iso3, label: name.get(r.iso3) ?? r.iso3, scope: "economy" }} />
                    </td>
                    <td className="num pr-3 text-right text-muted">{n(r.listed)}</td>
                    <td className="num pr-3 text-right">{n(r.primary_common)}</td>
                    <td className="num pr-3 text-right text-muted">{n(r.with_prices)}</td>
                    <td className="num pr-3 text-right">
                      {n(r.primary_common_with_prices)} <span className="text-muted">({Math.round(share * 100)}%)</span>
                    </td>
                    <td className="num pr-3 text-right">{n(r.daily_rows)}</td>
                    <td className="num pr-3">{r.earliest ?? "—"}</td>
                    <td className="num pr-3">{r.median_first_year ? Math.round(r.median_first_year) : "—"}</td>
                    <td className="num text-right">
                      {r.delisted_with_prices ? <>{n(r.delisted_with_prices)} <span className="text-muted">({n(r.delisted_adjusted)} adj.)</span></>
                        : r.known_exits_no_prices ? <span className="text-muted" title="SEC Forms 25/15 after at least one annual report: exit dates, no prices">{n(r.known_exits_no_prices)} exits, no prices</span>
                        : <span className="text-muted">—</span>}
                    </td>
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
                  <td className="num text-right">{n(rows.reduce((a, r) => a + (r.delisted_with_prices ?? 0), 0))}</td>
                </tr>
              )}
            </tbody>
          </table>
          <p className="mt-2 text-[11.5px] leading-snug text-muted">
            Primary common = domestic companies&apos; main listing of ordinary shares (cross-listings, depositary receipts,
            funds and preferred lines excluded). Typical start = median first year of price history. Listed counts are
            today&apos;s Yahoo universe; delisted companies come from exchange files: China (BaoStock, 1990+) and Taiwan
            (TWSE, 2004+) adjusted with the exchanges&apos; reference prices, Brazil (B3, July 1994+) raw. US exits are
            dates from SEC filings without prices. Not covered: India (Scraper lake, not merged yet), Abu Dhabi (ADX) and
            Hanoi (HNX), which Yahoo does not list.
          </p>
        </div>
      )}

      <div className="mt-6 border-t border-line pt-4">
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <h3 className="font-serif text-base">Verification</h3>
          <select value={group} onChange={(e) => setGroup(e.target.value)} className="rounded-md border border-line bg-surface px-2 py-1 text-[12.5px]">
            {[...new Set(GROUPS.map(([, g]) => g))].map((g) => <option key={g}>{g}</option>)}
          </select>
          {verify?.as_of && <span className="text-[12px] text-muted">run {verify.as_of}</span>}
        </div>
        {!verify?.rows.length ? (
          <p className="text-[12.5px] text-muted">Not run yet: <span className="font-mono">python -m country_data verify --external</span></p>
        ) : (
          <div className="overflow-auto">
            <table className="w-full text-[12.5px]">
              <thead className="text-left text-muted">
                <tr className="border-b border-line">
                  <th className="py-1.5 pr-3 font-semibold">Market / series</th><th className="pr-3 font-semibold">Check</th>
                  <th className="pr-3 text-right font-semibold">Checked</th><th className="pr-3 text-right font-semibold">Failed</th>
                  <th className="text-right font-semibold">Typical difference</th>
                </tr>
              </thead>
              <tbody>
                {vrows.map((r, i) => (
                  <tr key={i} className="border-b border-line">
                    <td className="py-1.5 pr-3">{name.get(r.iso3) ?? r.iso3}</td>
                    <td className="pr-3 text-muted">{r.check}</td>
                    <td className="num pr-3 text-right">{n(r.checked)}</td>
                    <td className={`num pr-3 text-right ${r.failed ? "text-warn" : ""}`}>
                      {n(r.failed)}{r.checked > 1 && r.failed > 0 ? <span className="text-muted"> ({Math.round((100 * r.failed) / r.checked)}%)</span> : ""}
                    </td>
                    <td className="num text-right">{diffLabel(r.check, r.median_diff)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-2 text-[11.5px] leading-snug text-muted">
              Checks run as local processes on stored data (no extra Yahoo traffic), plus a paced sample against TWSE&apos;s own
              daily files. Results are reported only; they do not change the quality flag or the Markets figures.
            </p>
          </div>
        )}
      </div>
    </section>
  );
}
