"use client";

import { useEffect, useMemo, useState } from "react";
import { getScorecard, getScorecardBacktest } from "@/lib/api";
import type { BacktestRow, Meta, Scorecard as Card } from "@/lib/types";
import type { Focus } from "@/lib/focus";
import AskButton from "./AskButton";

const fmt = (v: number | null | undefined, d = 1) => (v == null || Number.isNaN(v) ? "—" : v.toFixed(d));
const signed = (v: number | null | undefined, d = 1) => (v == null || Number.isNaN(v) ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(d)}`);

/** +1 favourable (blue), -1 unfavourable (red), 0 grey midpoint; no data is an empty cell, never a neutral one. */
function cellStyle(score: number | null): React.CSSProperties {
  if (score == null) return { background: "var(--surface-2)" };
  if (score === 0) return { background: "var(--div-mid)" };
  return { background: `color-mix(in oklab, var(${score > 0 ? "--div-pos" : "--div-neg"}) 55%, var(--div-mid))` };
}

/** Countries x rules for one year, in the format of the published "10 rules" for breakout nations, with how
 * each rule has related to later equity returns in this store's own data. */
export default function Scorecard({ meta, onOpenScreen, onAsk }: { meta: Meta; onOpenScreen: (iso3: string) => void; onAsk?: (f: Focus) => void }) {
  const [year, setYear] = useState<number | undefined>(undefined);
  const [card, setCard] = useState<Card | null>(null);
  const [bt, setBt] = useState<BacktestRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [horizon, setHorizon] = useState(3);

  useEffect(() => {
    let live = true;
    getScorecard(year).then((c) => { if (live) { setCard(c); setError(null); } }).catch((e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, [year]);
  useEffect(() => {
    let live = true;
    getScorecardBacktest().then((b) => live && setBt(b.rows)).catch(() => undefined);
    return () => { live = false; };
  }, []);

  const name = useMemo(() => new Map([...meta.countries, ...meta.references].map((c) => [c.iso3, c.name])), [meta]);
  const at = useMemo(() => new Map((card?.cells ?? []).map((c) => [`${c.iso3}|${c.rule}`, c])), [card]);
  const btFor = (rule: string) => bt.find((r) => r.rule === rule && r.horizon_years === horizon);

  return (
    <section className="min-w-0 rounded-lg border border-line bg-surface p-4">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <label className="text-[12.5px] text-muted">Year scored
          <select value={card?.year ?? ""} onChange={(e) => setYear(Number(e.target.value))}
            className="ml-2 rounded-md border border-line bg-surface px-2 py-1 text-[12.5px]">
            {[...(card?.years ?? [])].reverse().map((y) => <option key={y} value={y}>{y}</option>)}
          </select>
        </label>
        {card?.as_of && <span className="text-[12px] text-muted">known as of {card.as_of}</span>}
        <span className="flex-1" />
        <span className="text-[12px] text-muted">Backtest horizon</span>
        {[1, 3, 5].map((h) => (
          <button key={h} onClick={() => setHorizon(h)} aria-pressed={horizon === h}
            className={`rounded-md border border-line px-2 py-0.5 text-[12px] ${horizon === h ? "bg-surface-2 font-semibold text-brand" : "text-muted"}`}>{h}y</button>
        ))}
      </div>
      {error && <p className="mb-2 rounded-md bg-surface-2 px-3 py-2 text-[12.5px] text-bad">{error}</p>}
      {card && card.rules.length === 0 && <p className="text-muted">Not built yet: <span className="font-mono">python -m country_data scorecard</span></p>}
      {card && card.rules.length > 0 && (
        <div className="overflow-auto">
          <table className="border-separate text-[12px]" style={{ borderSpacing: 2 }}>
            <thead>
              <tr>
                <th className="pr-2 text-left align-bottom font-semibold text-muted">Market</th>
                <th className="px-1 align-bottom font-semibold text-muted">Total</th>
                {card.rules.map((r) => {
                  const b = btFor(r.id);
                  return (
                    <th key={r.id} className="w-[78px] px-1 align-bottom text-[11px] font-semibold leading-tight text-muted"
                      title={`${r.title} (${r.unit})${b ? ` · backtest ${horizon}y: rank corr ${signed(b.mean_rank_corr, 2)}, t ${fmt(b.t_stat_nw)} adjusted` : ""}`}>
                      {r.title}
                      {b && <span className={`block font-normal ${b.mean_rank_corr > 0 ? "text-brand" : "text-bad"}`}>{signed(b.mean_rank_corr, 2)}</span>}
                    </th>
                  );
                })}
                <th className="px-1 align-bottom text-[11px] font-semibold text-muted">Next {horizon}y, INR % a year</th>
              </tr>
            </thead>
            <tbody>
              {card.totals.map((t) => (
                <tr key={t.iso3}>
                  <th className="whitespace-nowrap pr-2 text-left font-normal">
                    <button onClick={() => onOpenScreen(t.iso3)} className="hover:underline" title="Screen this market's companies">{name.get(t.iso3) ?? t.iso3}</button>
                    <AskButton onAsk={onAsk} focus={{ kind: "country", id: t.iso3, label: name.get(t.iso3) ?? t.iso3 }} />
                  </th>
                  <td className="num px-1 text-center font-semibold" title={`${t.rules_scored} rules scored`}>{signed(t.total, 0)}</td>
                  {card.rules.map((r) => {
                    const c = at.get(`${t.iso3}|${r.id}`);
                    return (
                      <td key={r.id} className="p-0">
                        <span role={onAsk ? "button" : undefined} tabIndex={onAsk ? 0 : undefined}
                          onClick={() => onAsk?.({ kind: "scorecard", id: `${t.iso3}|${r.id}|${card.year}`, label: `${name.get(t.iso3) ?? t.iso3} · ${r.title} (${card.year})` })}
                          className={`num block h-7 w-[78px] rounded-[4px] pt-1.5 text-center text-[11.5px] text-ink ${onAsk ? "cursor-pointer hover:outline hover:outline-1 hover:outline-ink" : ""}`} style={cellStyle(c?.score ?? null)}
                          title={`${name.get(t.iso3) ?? t.iso3} · ${r.title}: ${fmt(c?.value ?? null)} ${r.unit}; score ${c?.score ?? "no data"}`}>
                          {c?.value == null ? "" : fmt(c.value)}
                        </span>
                      </td>
                    );
                  })}
                  <td className="num px-1 text-right">{fmt(horizon === 1 ? t.fwd_1y : horizon === 3 ? t.fwd_3y : t.fwd_5y)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-2 text-[11.5px] leading-snug text-muted">
            Cells show each rule&apos;s raw value; colour is the score (blue favourable, red unfavourable, grey neutral, blank no data).
            The small number under each rule is its average rank correlation with the next {horizon} years&apos; index return across
            countries over all past years (positive means the rule has worked here). Rules follow the published &ldquo;10 rules&rdquo; for
            breakout nations (Sharma, 2016); the thresholds are this store&apos;s, not any firm&apos;s. Annual data for a year is treated as
            known on 30 June of the next year. Billionaire wealth has no free licensed source and is left blank. Forward returns use
            official indices in INR, mostly price indices; overlapping windows make naive t-stats too high, so the adjusted ones are shown.
          </p>
        </div>
      )}
      {bt.length > 0 && (
        <div className="mt-5 border-t border-line pt-4">
          <h3 className="mb-2 font-serif text-base">How each rule has done</h3>
          <div className="overflow-auto">
            <table className="text-[12.5px]">
              <thead className="text-left text-muted">
                <tr className="border-b border-line">
                  <th className="py-1.5 pr-4 font-semibold">Rule</th>
                  {[1, 3, 5].map((h) => <th key={h} className="pr-4 text-right font-semibold">{h}y rank corr (adj. t)</th>)}
                  <th className="pr-4 text-right font-semibold">Dates</th>
                  <th className="text-right font-semibold">Top − bottom third, % a year ({horizon}y)</th>
                </tr>
              </thead>
              <tbody>
                {[...(card?.rules ?? []).map((r) => r.id), "total"].map((rule) => {
                  const row = (h: number) => bt.find((r) => r.rule === rule && r.horizon_years === h);
                  return (
                    <tr key={rule} className={`border-b border-line ${rule === "total" ? "font-semibold" : ""}`}>
                      <td className="py-1.5 pr-4">{card?.rules.find((r) => r.id === rule)?.title ?? "Total score"}</td>
                      {[1, 3, 5].map((h) => {
                        const r = row(h);
                        return <td key={h} className={`num pr-4 text-right ${r && r.mean_rank_corr < 0 ? "text-bad" : ""}`}>{r ? `${signed(r.mean_rank_corr, 2)} (${fmt(r.t_stat_nw)})` : "—"}</td>;
                      })}
                      <td className="num pr-4 text-right text-muted">{row(horizon)?.dates ?? "—"}</td>
                      <td className="num text-right">{rule === "total" ? signed(row(horizon)?.top_minus_bottom_third_pct_pa) : ""}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
