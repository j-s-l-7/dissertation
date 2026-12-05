"use client";

import { useEffect, useMemo, useState } from "react";
import { getDeepLearning } from "@/lib/api";
import type { DeepLearning as DL, Meta } from "@/lib/types";

const fx = (v: number | null | undefined, d = 3) => (v == null || Number.isNaN(v) ? "—" : v.toFixed(d));
const pct = (v: number | null | undefined, d = 1) => (v == null || Number.isNaN(v) ? "—" : `${(v * 100).toFixed(d)}%`);
const SEQ: Record<string, string> = { har: "HAR (baseline)", garch: "GARCH(1,1)-t", lstm: "LSTM", dlinear: "DLinear" };
const GRAPH: Record<string, string> = { gcn: "Graph network (trade links)", mlp: "MLP, same inputs", gcn_shuffled: "Graph network, shuffled links", momentum: "12-1 momentum" };
const RULE: Record<string, string> = { equal: "1/N", inverse_vol: "Inverse volatility", min_variance: "Minimum variance (Ledoit-Wolf)", momentum_tilt: "Momentum tilt" };
const AGENT: Record<string, string> = { bandit: "Linear softmax policy (bandit)", ppo: "PPO (upper bound)" };
const COND: Record<string, string> = { full: "Base, full schemas", fewshot: "Base, schemas + 3 examples", compact: "Base, compact list", adapter: "LoRA adapter, compact list" };
const SETS: Record<string, string> = { handwritten: "Hand-written (70)", eval_templates: "Unseen phrasings", eval_entities: "Unseen entities" };

function Card({ title, sub, children, done }: { title: string; sub: string; children: React.ReactNode; done: boolean }) {
  return (
    <section className="rounded-md border border-line p-3">
      <h3 className="text-[13px] font-semibold">{title}</h3>
      <p className="mb-2 text-[11.5px] leading-snug text-muted">{sub}</p>
      {done ? children : <p className="text-[12px] text-muted">Running or queued; results appear here when the step finishes.</p>}
    </section>
  );
}

/** Exploratory deep-learning tier and the tool-call fine-tune, registered in config/dl_prereg.toml. */
export default function DeepLearning({ meta }: { meta: Meta }) {
  const [d, setD] = useState<DL | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { getDeepLearning().then(setD).catch((e: Error) => setError(e.message)); }, []);
  const name = useMemo(() => new Map([...meta.countries, ...meta.references].map((c) => [c.iso3, c.name])), [meta]);
  if (error) return <p className="rounded-md bg-surface-2 px-3 py-2 text-[12.5px] text-bad">{error}</p>;
  if (!d) return <p className="text-muted">Loading…</p>;
  const seq = d.sequence;
  const seqMarkets = seq ? Object.keys(seq.markets).sort((a, b) => (name.get(a) ?? a).localeCompare(name.get(b) ?? b)) : [];

  return (
    <div className="space-y-3">
      <p className="rounded-md border border-line bg-surface-2 px-3 py-2 text-[12.5px] leading-snug">
        <span className="font-semibold text-warn">Exploratory.</span> Run on 5 December by your decision after the ladder gates failed; registered
        before any fit (config/dl_prereg.toml). Test years 2005–2023 only; 2024 onward and the held-out countries stay locked. These results cannot
        change the stock-model verdict.
      </p>

      <Card title="A. Sequence networks for index volatility" done={!!seq}
        sub="Forecast of the next 22 trading days' realised variance for 19 benchmark indices from the past 66 daily returns. Lower QLIKE is better. A challenger beats HAR in a market when its QLIKE is lower with a Diebold-Mariano p below 0.05.">
        {seq && (
          <div className="overflow-auto">
            <table className="text-[12px]">
              <thead className="text-left text-muted"><tr className="border-b border-line">
                <th className="py-1 pr-3 font-semibold">Market</th>
                {Object.keys(SEQ).map((m) => <th key={m} className="pr-3 text-right font-semibold">{SEQ[m]}</th>)}
              </tr></thead>
              <tbody>
                <tr className="border-b border-line font-semibold">
                  <td className="py-1 pr-3">All (pooled)</td>
                  {Object.keys(SEQ).map((m) => (
                    <td key={m} className="num pr-3 text-right" title={seq.pooled[m]?.markets_beating_har_dm_p05 ? `beats HAR in ${seq.pooled[m].markets_beating_har_dm_p05} markets` : ""}>
                      {fx(seq.pooled[m]?.qlike)}{seq.pooled[m]?.markets_beating_har_dm_p05 && <span className="block font-normal text-muted">{seq.pooled[m].markets_beating_har_dm_p05}</span>}
                    </td>
                  ))}
                </tr>
                {seqMarkets.map((iso3) => {
                  const r = seq.markets[iso3];
                  return (
                    <tr key={iso3} className="border-b border-line">
                      <td className="py-1 pr-3">{name.get(iso3) ?? iso3}</td>
                      {Object.keys(SEQ).map((m) => {
                        const x = r[m as keyof typeof r] as { qlike: number; dm_t_vs_har?: number } | undefined;
                        const win = m !== "har" && x && x.qlike < r.har.qlike && (x.dm_t_vs_har ?? 0) > 1.96;
                        return <td key={m} className={`num pr-3 text-right ${win ? "font-semibold text-brand" : ""}`}
                          title={x?.dm_t_vs_har != null ? `DM t vs HAR ${fx(x.dm_t_vs_har, 1)} (positive = better than HAR)` : ""}>{fx(x?.qlike)}</td>;
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card title="B. Graph network over trade links" done={!!d.graph}
        sub="Ranks next month's INR index returns across about 19 markets. Shows value only if it beats both the MLP with the same inputs and the same network with shuffled links (Newey-West t ≥ 2). Few countries a month, so power is low.">
        {d.graph && (
          <table className="text-[12px]">
            <thead className="text-left text-muted"><tr className="border-b border-line">
              <th className="py-1 pr-3 font-semibold">Model</th><th className="pr-3 text-right font-semibold">Rank IC</th>
              <th className="pr-3 text-right font-semibold">t</th><th className="text-right font-semibold">Seed range</th></tr></thead>
            <tbody>
              {Object.entries(d.graph.models).map(([m, v]) => (
                <tr key={m} className="border-b border-line"><td className="py-1 pr-3">{GRAPH[m] ?? m}</td>
                  <td className="num pr-3 text-right">{fx(v.rank_ic)}</td><td className="num pr-3 text-right">{fx(v.t_nw, 1)}</td>
                  <td className="num text-right text-muted">{v.seed_ic_min == null ? "—" : `${fx(v.seed_ic_min)} to ${fx(v.seed_ic_max)}`}</td></tr>
              ))}
              <tr><td colSpan={4} className="pt-2 text-[12px]">
                Graph minus MLP {fx(d.graph.decision.gcn_minus_mlp.mean)} (t {fx(d.graph.decision.gcn_minus_mlp.t_nw, 1)}); minus shuffled links {fx(d.graph.decision.gcn_minus_gcn_shuffled.mean)} (t {fx(d.graph.decision.gcn_minus_gcn_shuffled.t_nw, 1)}) → <span className="font-semibold">{d.graph.decision.gcn_shows_value ? "shows value" : "no evidence the links help"}</span>
              </td></tr>
            </tbody>
          </table>
        )}
      </Card>

      <Card title="C. Reinforcement learning against simple allocation" done={!!d.allocation}
        sub="Monthly long-only country allocation in INR, 10 bp per unit traded, 2005–2023. An agent wins only if its median-seed net Sharpe beats the best rule and its deflated Sharpe probability exceeds 0.95.">
        {d.allocation && (
          <table className="text-[12px]">
            <thead className="text-left text-muted"><tr className="border-b border-line">
              <th className="py-1 pr-3 font-semibold">Strategy</th><th className="pr-3 text-right font-semibold">Net Sharpe</th>
              <th className="pr-3 text-right font-semibold">Net return a year</th><th className="text-right font-semibold">Deflated</th></tr></thead>
            <tbody>
              {Object.entries(d.allocation.rules).map(([k, v]) => (
                <tr key={k} className="border-b border-line"><td className="py-1 pr-3">{RULE[k] ?? k}{k === d.allocation!.best_rule && <span className="text-muted"> (best rule)</span>}</td>
                  <td className="num pr-3 text-right">{fx(v.sharpe, 2)}</td><td className="num pr-3 text-right">{pct(v.ann_return)}</td><td /></tr>
              ))}
              {Object.entries(d.allocation.agents).map(([k, v]) => {
                const s = Object.values(v.sharpe_by_seed);
                return (
                  <tr key={k} className="border-b border-line"><td className="py-1 pr-3">{AGENT[k] ?? k}</td>
                    <td className="num pr-3 text-right" title={`seeds: ${s.map((x) => fx(x, 2)).join(", ")}`}>{fx(v.median_seed_sharpe, 2)}
                      <span className="block text-[11px] text-muted">seeds {fx(Math.min(...s), 2)} to {fx(Math.max(...s), 2)}</span></td>
                    <td className="num pr-3 text-right text-muted">median seed</td>
                    <td className="num text-right" title={`${v.deflated.n_trials} trials counted`}>{fx(v.deflated.dsr, 3)}{v.beats_rules ? " ✓" : ""}</td></tr>
                );
              })}
            </tbody>
          </table>
        )}
      </Card>

      <Card title="D. Physics-informed network (demonstration)" done={!!d.physics}
        sub="Solves the Vasicek bond-pricing equation with a neural network and checks it against the closed form. Parameters from the US 3-month rate, 1990–2023. No predictive claim.">
        {d.physics && (
          <p className="text-[12.5px]">Mean reversion {fx(d.physics.k, 3)} a year, long-run rate {pct(d.physics.theta, 2)}, volatility {pct(d.physics.sigma, 2)}.
            Network vs closed form: largest price error {fx(d.physics.max_abs_price_error, 4)}; yield error {fx(d.physics.mean_abs_yield_error_bp, 1)} bp on average, {fx(d.physics.max_abs_yield_error_bp, 1)} bp at worst.</p>
        )}
      </Card>

      <Card title="E. Small language model: tool-calling adapter" done={!!d.language_model.eval}
        sub="Qwen3-0.6B on this laptop's CPU with a LoRA adapter, asked to call the right chat tool with the right arguments. Share of questions answered with a fully correct call (name, arguments, schema).">
        {d.language_model.eval && (
          <table className="text-[12px]">
            <thead className="text-left text-muted"><tr className="border-b border-line">
              <th className="py-1 pr-3 font-semibold">Condition</th>
              {Object.keys(SETS).map((k) => <th key={k} className="pr-3 text-right font-semibold">{SETS[k]}</th>)}</tr></thead>
            <tbody>
              {Object.keys(COND).filter((c) => d.language_model.eval![c]).map((c) => (
                <tr key={c} className="border-b border-line"><td className="py-1 pr-3">{COND[c]}</td>
                  {Object.keys(SETS).map((k) => {
                    const x = d.language_model.eval![c][k];
                    return <td key={k} className="num pr-3 text-right" title={x ? `tool name right ${pct(x.name, 0)}, valid JSON ${pct(x.json_valid, 0)}, schema-valid ${pct(x.schema_valid, 0)}; n = ${x.n}` : ""}>{x ? pct(x.full, 0) : "—"}</td>;
                  })}</tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
