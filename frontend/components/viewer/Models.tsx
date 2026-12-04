"use client";

import { useEffect, useMemo, useState } from "react";
import { getModelRun, getModelRuns, getRegimes } from "@/lib/api";
import type { Meta, ModelRun, ModelRunInfo, Regimes } from "@/lib/types";
import type { Focus } from "@/lib/focus";
import AskButton from "./AskButton";
import Seg from "./Seg";

type View = "ladder" | "regimes";
const MODEL_LABEL: Record<string, string> = {
  ols3: "OLS-3 (robust)", enet: "Elastic net", lgbm: "LightGBM", mlp: "Neural net", avg: "Average of 3",
};
const fx = (v: number | null | undefined, d = 3) => (v == null || Number.isNaN(v) ? "—" : v.toFixed(d));
const signed = (v: number | null | undefined, d = 3) => (v == null || Number.isNaN(v) ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(d)}`);

/** Diverging red - grey - blue, same scale as Markets and the Scorecard. */
function divColour(v: number, domain: number): string {
  const share = Math.min(1, Math.abs(v) / domain);
  return `color-mix(in oklab, var(${v >= 0 ? "--div-pos" : "--div-neg"}) ${Math.round(share * 70)}%, var(--div-mid))`;
}
/** Sequential, one hue light to dark, for a probability in [0, 1]. */
const seqColour = (p: number) => `color-mix(in oklab, var(--series-7) ${Math.round(Math.min(1, Math.max(0, p)) * 75)}%, var(--surface))`;

/** What the models found: the stock-return model ladder (with its validity status) and market volatility regimes. */
export default function Models({ meta, onAsk }: { meta: Meta; onAsk?: (f: Focus) => void }) {
  const [view, setView] = useState<View>("ladder");
  return (
    <section className="min-w-0 rounded-lg border border-line bg-surface p-4">
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <Seg value={view} onChange={setView} options={[["ladder", "Stock-return models"], ["regimes", "Market regimes"]]} />
      </div>
      {view === "ladder" ? <Ladder meta={meta} /> : <RegimeTable meta={meta} onAsk={onAsk} />}
    </section>
  );
}

function Ladder({ meta }: { meta: Meta }) {
  const [runs, setRuns] = useState<ModelRunInfo[] | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const [run, setRun] = useState<ModelRun | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getModelRuns().then((r) => { setRuns(r.runs); setRunId((cur) => cur ?? r.runs[0]?.run_id ?? null); })
      .catch((e: Error) => setError(e.message));
  }, []);
  useEffect(() => {
    if (!runId) return;
    let live = true;
    getModelRun(runId).then((r) => live && setRun(r)).catch((e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, [runId]);

  const name = useMemo(() => new Map([...meta.countries, ...meta.references].map((c) => [c.iso3, c.name])), [meta]);
  const grid = useMemo(() => {
    const at = new Map((run?.rows ?? []).map((r) => [`${r.iso3}|${r.model}`, r]));
    const markets = [...new Set((run?.rows ?? []).map((r) => r.iso3))].sort((a, b) => (name.get(a) ?? a).localeCompare(name.get(b) ?? b));
    return { at, markets };
  }, [run, name]);

  if (error) return <p className="rounded-md bg-surface-2 px-3 py-2 text-[12.5px] text-bad">{error}</p>;
  if (!runs) return <p className="text-muted">Loading model runs…</p>;
  if (runs.length === 0) return <p className="text-muted">No finished runs yet: <span className="font-mono">python -m country_data ml run</span></p>;

  const info = runs.find((r) => r.run_id === runId);
  const invalid = new Set(run?.status?.invalid_models ?? []);
  const models = (run?.models ?? []).filter((m) => m !== "zero");

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-3 text-[12.5px]">
        <label className="text-muted">Run
          <select value={runId ?? ""} onChange={(e) => setRunId(e.target.value)}
            className="ml-2 rounded-md border border-line bg-surface px-2 py-1 text-[12.5px]">
            {runs.map((r) => <option key={r.run_id} value={r.run_id}>{r.run_id}{r.status?.invalid_models.length ? " (partly invalid)" : ""}</option>)}
          </select>
        </label>
        {info && <span className="text-muted">test years {info.test_years[0]}–{info.test_years[1]} · {info.hours} h to fit · held out: {info.held_out.join(", ")}</span>}
      </div>

      {run?.status && run.status.invalid_models.length > 0 && (
        <div className="mb-3 rounded-md border border-line bg-surface-2 px-3 py-2 text-[12.5px] leading-snug" role="note">
          <p className="font-semibold text-warn">⚠ Partly invalid (checked {run.status.checked}). Only {run.status.valid_models.filter((m) => m !== "zero").map((m) => MODEL_LABEL[m] ?? m).join(", ")} can be read.</p>
          <p className="mt-1 text-ink">{run.status.summary}</p>
          {run.status.superseded_by && <p className="mt-1">Corrected run: <button className="underline" onClick={() => setRunId(run.status!.superseded_by)}>{run.status.superseded_by}</button></p>}
        </div>
      )}

      {run && (
        <div className="overflow-auto">
          <table className="border-separate text-[12px]" style={{ borderSpacing: 2 }}>
            <thead>
              <tr>
                <th className="pr-2 text-left align-bottom font-semibold text-muted">Market</th>
                {models.map((m) => (
                  <th key={m} className="w-[92px] px-1 align-bottom text-[11px] font-semibold leading-tight text-muted">
                    {MODEL_LABEL[m] ?? m}
                    {invalid.has(m) && <span className="block font-normal text-warn">not valid</span>}
                  </th>
                ))}
                <th className="px-1 align-bottom text-[11px] font-semibold text-muted">Months</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th className="pr-2 text-left font-semibold">All markets (equal weight)</th>
                {models.map((m) => {
                  const ic = run.pooled[m]?.rank_ic;
                  return (
                    <td key={m} className="num px-1 text-center font-semibold" title={ic ? `mean rank IC ${signed(ic.mean)}, Newey-West t ${fx(ic.t_nw, 1)}, ${ic.months} months` : ""}>
                      {invalid.has(m) ? <span className="text-muted">{signed(ic?.mean)}</span> : <>{signed(ic?.mean)} <span className="font-normal text-muted">t {fx(ic?.t_nw, 1)}</span></>}
                    </td>
                  );
                })}
                <td />
              </tr>
              {grid.markets.map((iso3) => (
                <tr key={iso3}>
                  <th className="whitespace-nowrap pr-2 text-left font-normal">{name.get(iso3) ?? iso3}</th>
                  {models.map((m) => {
                    const r = grid.at.get(`${iso3}|${m}`);
                    const bad = invalid.has(m);
                    return (
                      <td key={m} className="p-0">
                        <span className={`num block h-7 w-[92px] rounded-[4px] pt-1.5 text-center text-[11.5px] ${bad ? "text-muted" : "text-ink"}`}
                          style={r && !bad ? { background: divColour(r.ic, 0.1) } : { background: "var(--surface-2)" }}
                          title={r ? `${name.get(iso3) ?? iso3} · ${MODEL_LABEL[m] ?? m}: rank IC ${signed(r.ic)}, t ${fx(r.t, 1)}, ${r.months} months${bad ? " (not valid: trained on a data error)" : ""}` : "no data"}>
                          {r ? signed(r.ic) : ""}
                        </span>
                      </td>
                    );
                  })}
                  <td className="num px-1 text-right text-muted">{grid.at.get(`${iso3}|ols3`)?.months ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-2 max-w-3xl text-[11.5px] leading-snug text-muted">
            Rank IC is the average, over months, of the rank correlation within each market between a model&apos;s forecast and the
            next month&apos;s stock returns (0 means no skill; 0.05 is useful for stock selection). Blue is positive, red negative,
            grey columns are not valid. Each model is refitted every year on data up to two years before the test year. Years from
            2024 and the held-out countries are locked away for a single final check. OLS-3 uses three inputs: 12-month momentum,
            last month&apos;s return and volatility. Hover a cell for its t-statistic.
          </p>
        </div>
      )}
    </div>
  );
}

function Spark({ values, end }: { values: number[]; end: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const w = 180, h = 28, n = values.length;
  if (n < 2) return null;
  const x = (i: number) => (i / (n - 1)) * (w - 2) + 1;
  const y = (v: number) => h - 2 - v * (h - 4);
  const d = values.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("");
  const monthOf = (i: number) => {
    const [yy, mm] = end.split("-").map(Number);
    const t = yy * 12 + (mm - 1) - (n - 1 - i);
    return `${Math.floor(t / 12)}-${String((t % 12) + 1).padStart(2, "0")}`;
  };
  return (
    <span className="relative inline-block align-middle">
      <svg width={w} height={h} role="img" aria-label={`High-volatility probability, last ${n} months`}
        onMouseLeave={() => setHover(null)}
        onMouseMove={(e) => { const r = e.currentTarget.getBoundingClientRect(); setHover(Math.max(0, Math.min(n - 1, Math.round(((e.clientX - r.left - 1) / (w - 2)) * (n - 1))))); }}>
        <line x1={0} x2={w} y1={y(0.5)} y2={y(0.5)} stroke="var(--grid)" strokeWidth={1} />
        <path d={d} fill="none" stroke="var(--series-7)" strokeWidth={1.5} strokeLinejoin="round" />
        {hover != null && <>
          <line x1={x(hover)} x2={x(hover)} y1={0} y2={h} stroke="var(--muted)" strokeWidth={1} />
          <circle cx={x(hover)} cy={y(values[hover])} r={3} fill="var(--series-7)" stroke="var(--surface)" strokeWidth={2} />
        </>}
      </svg>
      {hover != null && (
        <span className="pointer-events-none absolute -top-6 left-1/2 -translate-x-1/2 whitespace-nowrap rounded bg-ink px-1.5 py-0.5 text-[11px] text-surface">
          {monthOf(hover)}: {(values[hover] * 100).toFixed(0)}%
        </span>
      )}
    </span>
  );
}

function RegimeTable({ meta, onAsk }: { meta: Meta; onAsk?: (f: Focus) => void }) {
  const [data, setData] = useState<Regimes | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { getRegimes(240).then(setData).catch((e: Error) => setError(e.message)); }, []);
  const name = useMemo(() => new Map([...meta.countries, ...meta.references].map((c) => [c.iso3, c.name])), [meta]);
  const rows = useMemo(() => [...(data?.rows ?? [])].sort((a, b) => (b.p_high_latest ?? 0) - (a.p_high_latest ?? 0)), [data]);

  if (error) return <p className="rounded-md bg-surface-2 px-3 py-2 text-[12.5px] text-bad">{error}</p>;
  if (!data) return <p className="text-muted">Loading regimes…</p>;
  if (rows.length === 0) return <p className="text-muted">Not built yet: <span className="font-mono">python -m country_data regimes</span></p>;

  return (
    <div className="overflow-auto">
      <table className="text-[12.5px]">
        <thead className="text-left text-muted">
          <tr className="border-b border-line">
            <th className="py-1.5 pr-3 font-semibold">Market</th>
            <th className="pr-3 text-right font-semibold" title="Filtered probability of the high-volatility regime in the latest month">High-vol now</th>
            <th className="pr-3 font-semibold">Last 20 years</th>
            <th className="pr-3 text-right font-semibold" title="GARCH(1,1)-t conditional volatility, annualised">Vol now / long-run</th>
            <th className="pr-3 text-right font-semibold" title="Two-regime Markov switching on monthly returns: volatility in each regime, % a month">Regime vol calm / stressed</th>
            <th className="pr-3 text-right font-semibold" title="Expected length of a spell in each regime">Spell, months calm / stressed</th>
            <th className="pr-3 text-right font-semibold" title="Hill tail index of daily returns; lower means fatter tails (normal is infinite)">Tail index</th>
            <th className="text-right font-semibold">Data from</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.iso3} className="border-b border-line">
              <td className="whitespace-nowrap py-1 pr-3">
                {name.get(r.iso3) ?? r.iso3} <span className="font-mono text-[11px] text-muted">{r.code.split(".").pop()}</span>
                <AskButton onAsk={onAsk} focus={{ kind: "country", id: r.iso3, label: `${name.get(r.iso3) ?? r.iso3} market regime` }} />
              </td>
              <td className="pr-3 text-right">
                <span className="num inline-block w-14 rounded-[4px] px-1.5 py-0.5 text-right" style={{ background: seqColour(r.p_high_latest) }}
                  title={`${r.p_month}: ${(r.p_high_latest * 100).toFixed(1)}%`}>{(r.p_high_latest * 100).toFixed(0)}%</span>
              </td>
              <td className="pr-3"><Spark values={data.history[r.iso3] ?? []} end={data.history_end[r.iso3] ?? r.p_month} /></td>
              <td className="num pr-3 text-right">{(r.garch_latest_vol_ann * 100).toFixed(0)}% / {(r.garch_longrun_vol_ann * 100).toFixed(0)}%</td>
              <td className="num pr-3 text-right">{fx(r.vol_low, 1)} / {fx(r.vol_high, 1)}</td>
              <td className="num pr-3 text-right">{fx(r.duration_low_months, 0)} / {fx(r.duration_high_months, 0)}</td>
              <td className="num pr-3 text-right">{fx(r.hill_tail_index, 1)}</td>
              <td className="num text-right text-muted">{r.first.slice(0, 4)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 max-w-3xl text-[11.5px] leading-snug text-muted">
        Benchmark index in local currency. &ldquo;High-vol now&rdquo; is a two-regime Markov-switching model&apos;s probability that the
        market is in its stressed regime, using data up to that month (the parameters themselves are estimated on the full history).
        The line shows that probability month by month; hover to read it. Tail indices around 3 mean crashes are far more frequent
        than a normal distribution allows.
      </p>
    </div>
  );
}
