"use client";

import { useEffect, useMemo, useState } from "react";
import { getCompanies, getCompanyFacets, getCompanyFinancials, getCompanyPrices, type Ranges } from "@/lib/api";
import { clip, fmt, pct, rebase, stats, type Pt } from "@/lib/stats";
import type { Company, CompanyFacets, CompanyPrices, FacetValue, Financials, Meta } from "@/lib/types";
import AskButton from "./AskButton";
import type { Focus } from "@/lib/focus";
import LineChart from "./LineChart";
import Seg from "./Seg";

type Field = "iso3" | "status" | "exchange" | "sector" | "industry" | "security_type" | "listing_type" | "size" | "quality" | "source" | "compounder" | "roe_check";
type Filters = Record<Field, string>;
const EMPTY: Filters = { iso3: "", status: "", exchange: "", sector: "", industry: "", security_type: "", listing_type: "", size: "", quality: "", source: "", compounder: "", roe_check: "" };
// The real investable universe: primary listings of common stock. Both chips can be removed.
const DEFAULT: Filters = { ...EMPTY, security_type: "Common", listing_type: "primary" };
const CHILDREN: Partial<Record<Field, Field[]>> = { iso3: ["exchange"], sector: ["industry"] };
const LABELS: Record<Field, string> = {
  iso3: "Market", status: "Listed or delisted", exchange: "Exchange", sector: "Sector", industry: "Industry",
  security_type: "Security type", listing_type: "Listing", size: "Size (USD market cap)", quality: "Price data quality",
  source: "Price source", compounder: "Consistent compounder (US: SEC, India: Screener figures)", roe_check: "ROE check (US, India)",
};
const FIN_LABEL: Record<string, string> = {
  revenue: "Revenue", gross_profit: "Gross profit", operating_income: "Operating income", net_income: "Net income",
  eps_diluted: "EPS (diluted)", operating_cash_flow: "Operating cash flow", capex: "Capex", dividends_paid: "Dividends paid",
  rnd: "R&D", total_assets: "Total assets", total_liabilities: "Total liabilities", equity: "Equity", cash: "Cash",
  long_term_debt: "Long-term debt",
};

function money(v: number, unit: string): string {
  if (unit.includes("/shares")) return v.toFixed(2);
  const a = Math.abs(v);
  const s = a >= 1e12 ? `${(v / 1e12).toFixed(2)} tn` : a >= 1e9 ? `${(v / 1e9).toFixed(1)} bn` : a >= 1e6 ? `${(v / 1e6).toFixed(0)} m` : v.toFixed(0);
  return unit === "USD" ? `$${s}` : `${s} ${unit}`;
}

/** SEC annual figures as first filed (US-listed companies). */
function SecTable({ fin }: { fin: Financials }) {
  const ends = fin.fiscal_year_ends.slice(-5);
  const metrics = Object.keys(fin.metrics);
  if (!metrics.length) return null;
  return (
    <div className="mt-4">
      <p className="mb-1 text-[12px] font-semibold">SEC annual figures <span className="font-normal text-muted">· {fin.sec_name} · CIK {fin.cik} · as first filed (hover for the filing date)</span></p>
      <div className="overflow-auto">
        <table className="text-[12px]">
          <thead className="text-left text-muted">
            <tr className="border-b border-line"><th className="py-1 pr-4 font-semibold">Fiscal year end</th>{ends.map((e) => <th key={e} className="num pr-4 text-right font-semibold">{e}</th>)}</tr>
          </thead>
          <tbody>
            {metrics.map((m) => (
              <tr key={m} className="border-b border-line">
                <td className="py-1 pr-4">{FIN_LABEL[m] ?? m}</td>
                {ends.map((e) => {
                  const v = fin.metrics[m][e];
                  return <td key={e} className="num pr-4 text-right" title={v ? `${v.form} filed ${v.filed}` : undefined}>{v ? money(v.value, v.unit) : "—"}</td>;
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
/** Metric filters: API field, label, multiplier from the typed number to the stored value. */
const METRICS: [string, string, number][] = [
  ["ret_1y", "1-year return, %", 0.01],
  ["ret_5y", "5-year return, % a year", 0.01],
  ["vol_1y", "Volatility (1y), %", 0.01],
  ["max_drawdown", "Worst drawdown, % (e.g. -50)", 0.01],
  ["traded_value_3m_usd", "Traded per day, USD m", 1e6],
  ["div_yield_ttm", "Dividend yield, %", 0.01],
  ["market_cap_usd", "Market cap, USD bn", 1e9],
  ["first_year", "Price history from (year)", 1],
  ["mom_12_1", "Momentum 12-1, %", 0.01],
  ["beta_36m", "Beta vs market (36m)", 1],
  ["spread_ar_12m", "Bid-ask spread est. (12m), %", 0.01],
  ["amihud_3m", "Amihud illiquidity (per USD m)", 1],
  ["roe_5y", "ROE, 5-year mean, % (US, India)", 0.01],
  ["rev_cagr_5y", "Revenue growth 5y, % a year (US, India)", 0.01],
  ["insider_net_6m", "Insider net buying, -1 to 1 (US)", 1],
  ["short_ratio_3m", "Short share of FINRA volume, % (US)", 0.01],
  ["inst_holders", "Institutional holders, 13F (US)", 1],
  ["inst_breadth_chg", "Change in 13F ownership breadth, pts (US)", 0.01],
  ["tw_short_to_margin", "Short-to-margin balance, % (Taiwan)", 0.01],
  ["tw_margin_chg_3m", "Margin balance change 3m, % (Taiwan)", 0.01],
  ["in_promoter_pct", "Promoter holding, % (India)", 0.01],
  ["in_fii_pct", "Foreign institutional holding, % (India)", 0.01],
  ["in_fii_chg_1y", "Foreign holding change 1y, points (India)", 0.01],
  ["in_holders_growth_1y", "Shareholder count growth 1y, % (India)", 0.01],
];
const SORTS: [string, string][] = [
  ["market_cap_usd", "Market cap"], ["ret_1y", "1-year return"], ["ret_5y", "5-year return"], ["ret_10y", "10-year return"],
  ["vol_1y", "Volatility"], ["max_drawdown", "Worst drawdown"], ["traded_value_3m_usd", "Traded value"],
  ["div_yield_ttm", "Dividend yield"], ["first_year", "History start"], ["mom_12_1", "Momentum 12-1"],
  ["beta_36m", "Beta"], ["spread_ar_12m", "Spread estimate"], ["roe_5y", "ROE 5y (US, India)"], ["rev_cagr_5y", "Revenue growth 5y (US, India)"],
  ["name", "Name"], ["symbol", "Symbol"],
];
const RANGES: [string, number | null][] = [["1Y", 1], ["5Y", 5], ["10Y", 10], ["20Y", 20], ["Max", null]];
const PAGE = 100;
const SELECT = "w-full rounded-md border border-line bg-surface px-2 py-1.5 text-[13px]";
const INPUT = "w-full min-w-0 rounded-md border border-line bg-surface px-1.5 py-1 text-[12.5px] num";

function usd(v: number | null | undefined): string {
  if (v == null) return "—";
  if (v >= 1e12) return `$${(v / 1e12).toFixed(2)} tn`;
  if (v >= 1e9) return `$${(v / 1e9).toFixed(1)} bn`;
  if (v >= 1e6) return `$${(v / 1e6).toFixed(0)} m`;
  return `$${(v / 1e3).toFixed(0)} k`;
}

function toRanges(raw: Record<string, [string, string]>): Ranges {
  const out: Ranges = {};
  for (const [k, , mult] of METRICS) {
    const [lo, hi] = raw[k] ?? ["", ""];
    const n = (s: string) => (s.trim() === "" || Number.isNaN(+s) ? null : +s * mult);
    if (n(lo) != null || n(hi) != null) out[k] = [n(lo), n(hi)];
  }
  return out;
}

export default function Companies({ meta, country, onCompare, onAsk }: {
  meta: Meta; country: string | null; onCompare: (c: Company) => void; onAsk?: (f: Focus) => void;
}) {
  const [f, setF] = useState<Filters>({ ...DEFAULT, iso3: country ?? "" });
  const [q, setQ] = useState("");
  const [rng, setRng] = useState<Record<string, [string, string]>>({});
  const [debounced, setDebounced] = useState<{ q: string; r: Ranges }>({ q: "", r: {} });
  const [hideFlagged, setHideFlagged] = useState(true);
  const [sort, setSort] = useState("market_cap_usd");
  const [desc, setDesc] = useState(true);
  const [offset, setOffset] = useState(0);
  const [facets, setFacets] = useState<CompanyFacets | null>(null);
  const [rows, setRows] = useState<{ total: number; rows: Company[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sel, setSel] = useState<Company | null>(null);
  const [inr, setInr] = useState(false);
  const [adjusted, setAdjusted] = useState(true);
  const [log, setLog] = useState(true);
  const [range, setRange] = useState("Max");
  const [loaded, setLoaded] = useState<{ key: string; data: CompanyPrices } | null>(null);
  const [fin, setFin] = useState<{ symbol: string; data: Financials | null } | null>(null);
  const [priceError, setPriceError] = useState<string | null>(null);

  const countryName = useMemo(() => new Map(meta.countries.map((c) => [c.iso3, c.name])), [meta]);

  // the sidebar country sets the Market filter; Viewer remounts this tab (key) when it changes.
  // Typing in search or metric boxes waits 300 ms before asking the API.
  useEffect(() => {
    const t = setTimeout(() => setDebounced({ q, r: toRanges(rng) }), 300);
    return () => clearTimeout(t);
  }, [q, rng]);

  const query = useMemo(() => {
    const out: Record<string, string[]> = Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v ? [v] : []]));
    // flagged price histories (spike-and-revert, 10x months, mostly zero volume, stale) stay out unless asked for
    if (hideFlagged && !f.quality) out.quality = ["Clean", "Unadjusted", "No prices yet"];
    if (debounced.q.trim()) out.q = [debounced.q.trim()];
    return out;
  }, [f, hideFlagged, debounced.q]);

  useEffect(() => {
    let live = true;
    Promise.all([getCompanyFacets(query, debounced.r), getCompanies(query, sort, desc, PAGE, offset, debounced.r)])
      .then(([fc, page]) => { if (live) { setFacets(fc); setRows(page); setError(null); } })
      .catch((e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, [query, debounced.r, sort, desc, offset]);

  const priceKey = sel?.has_prices ? `${sel.symbol}|${inr}` : null;
  useEffect(() => {
    if (!priceKey || !sel) return;
    let live = true;
    getCompanyPrices(sel.symbol, inr)
      .then((p) => { if (live) { setLoaded({ key: priceKey, data: p }); setPriceError(null); } })
      .catch((e: Error) => live && setPriceError(e.message));
    return () => { live = false; };
  }, [priceKey, sel, inr]);
  const prices = loaded && loaded.key === priceKey ? loaded.data : null;

  const finSymbol = sel?.iso3 === "USA" && sel.status === "Listed" ? sel.symbol : null;
  useEffect(() => {
    if (!finSymbol) return;
    let live = true;
    getCompanyFinancials(finSymbol).then((d) => live && setFin({ symbol: finSymbol, data: d }))
      .catch(() => live && setFin({ symbol: finSymbol, data: null }));
    return () => { live = false; };
  }, [finSymbol]);
  const financials = fin && fin.symbol === finSymbol ? fin.data : null;

  const set = (k: Field, v: string) => {
    const next = { ...f, [k]: v };
    for (const c of CHILDREN[k] ?? []) next[c] = "";
    setF(next);
    setOffset(0);
  };
  const setMetric = (k: string, i: 0 | 1, v: string) => {
    setRng((cur) => {
      const pair: [string, string] = [...(cur[k] ?? ["", ""])] as [string, string];
      pair[i] = v;
      return { ...cur, [k]: pair };
    });
    setOffset(0);
  };

  const chart = useMemo(() => {
    if (!prices) return null;
    const vals = adjusted ? prices.adj_close : prices.close;
    const all: Pt[] = prices.dates.map((d, i) => ({ t: Date.parse(`${d}T00:00:00Z`), v: vals[i] })).filter((p) => p.v > 0);
    const years = RANGES.find(([k]) => k === range)?.[1] ?? null;
    const end = all.length ? all[all.length - 1].t : 0;
    const pts = clip(all, years == null ? null : end - years * 365.25 * 86_400_000);
    return { pts, st: stats(pts, true) };
  }, [prices, adjusted, range]);

  const facet = (k: Field) => {
    const vals: FacetValue[] = facets?.[k] ?? [];
    const opts = f[k] && !vals.some((v) => v.value === f[k]) ? [...vals, { value: f[k], count: 0 }] : vals;
    const label = (v: string) => (k === "iso3" ? `${countryName.get(v) ?? v} (${v})` : k === "listing_type" ? (v === "primary" ? "Primary listing" : "Secondary (cross-listing)") : k === "quality" && v === "Unadjusted" ? "Unadjusted (raw exchange prices)" : v);
    if (k === "industry") {
      const bySector = new Map<string, FacetValue[]>();
      for (const v of opts) bySector.set(v.sector ?? "Unclassified", [...(bySector.get(v.sector ?? "Unclassified") ?? []), v]);
      return (
        <select value={f[k]} onChange={(e) => set(k, e.target.value)} className={SELECT}>
          <option value="">All industries</option>
          {[...bySector.entries()].sort().map(([sec, vs]) => (
            <optgroup key={sec} label={sec}>
              {vs.sort((a, b) => a.value.localeCompare(b.value)).map((v) => <option key={v.value} value={v.value}>{v.value} ({v.count.toLocaleString("en-IN")})</option>)}
            </optgroup>
          ))}
        </select>
      );
    }
    const sorted = k === "size" || k === "listing_type" || k === "status" ? opts : [...opts].sort((a, b) => label(a.value).localeCompare(label(b.value)));
    return (
      <select value={f[k]} onChange={(e) => set(k, e.target.value)} className={SELECT}>
        <option value="">All</option>
        {sorted.map((v) => <option key={v.value} value={v.value}>{label(v.value)} ({v.count.toLocaleString("en-IN")})</option>)}
      </select>
    );
  };

  const active = (Object.keys(EMPTY) as Field[]).filter((k) => f[k]);
  const activeMetrics = Object.keys(toRanges(rng));
  const qualityNote = (c: Company) => [
    c.spikes ? `${c.spikes} spike${c.spikes > 1 ? "s" : ""} that reverted within a week` : "",
    c.extreme_months ? `${c.extreme_months} month${c.extreme_months > 1 ? "s" : ""} up more than 10x` : "",
    c.zero_volume_share != null && c.zero_volume_share > 0.5 ? `${Math.round(c.zero_volume_share * 100)}% zero-volume days (3y)` : "",
    c.quality === "Flagged" && !c.spikes && !c.extreme_months && !(c.zero_volume_share != null && c.zero_volume_share > 0.5) ? "stale prices" : "",
  ].filter(Boolean).join("; ");

  return (
    <div className="grid items-start gap-4 xl:grid-cols-[300px_1fr]">
      <section className="grid gap-2 rounded-lg border border-line bg-surface p-3">
        {(Object.keys(LABELS) as Field[]).map((k) => (
          <label key={k} className="grid gap-0.5">
            <span className="text-[11.5px] font-medium text-muted">{LABELS[k]}</span>
            {facet(k)}
          </label>
        ))}
        <label className="flex items-center gap-2 text-[12.5px]">
          <input type="checkbox" checked={hideFlagged} onChange={(e) => { setHideFlagged(e.target.checked); setOffset(0); }} />
          Hide flagged price histories
        </label>
        <details className="border-t border-line pt-2" open={activeMetrics.length > 0}>
          <summary className="cursor-pointer text-[11px] font-semibold uppercase tracking-wide text-muted">Metric filters (min – max)</summary>
          <div className="mt-2 grid gap-1.5">
            {METRICS.map(([k, label]) => (
              <div key={k} className="grid grid-cols-[1fr_64px_64px] items-center gap-1">
                <span className="text-[11.5px] text-muted">{label}</span>
                <input inputMode="decimal" aria-label={`${label} minimum`} placeholder="min" value={rng[k]?.[0] ?? ""} onChange={(e) => setMetric(k, 0, e.target.value)} className={INPUT} />
                <input inputMode="decimal" aria-label={`${label} maximum`} placeholder="max" value={rng[k]?.[1] ?? ""} onChange={(e) => setMetric(k, 1, e.target.value)} className={INPUT} />
              </div>
            ))}
            {activeMetrics.length > 0 && (
              <button onClick={() => setRng({})} className="justify-self-start text-[11.5px] text-brand hover:underline">Clear metric filters</button>
            )}
          </div>
        </details>
        <input type="search" value={q} onChange={(e) => { setQ(e.target.value); setOffset(0); }} placeholder="Search symbol or name"
          className="rounded-md border border-line bg-surface px-2 py-1.5 text-[13px]" />
        {active.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {active.map((k) => (
              <button key={k} onClick={() => set(k, "")} title="Remove filter"
                className="rounded-full border border-line bg-surface-2 px-2 py-0.5 text-[11.5px] hover:border-brand">
                {k === "iso3" ? countryName.get(f[k]) ?? f[k] : k === "listing_type" ? `${f[k]} listing` : f[k]} <span className="text-muted">×</span>
              </button>
            ))}
            <button onClick={() => { setF(EMPTY); setOffset(0); }} className="px-1 text-[11.5px] text-brand hover:underline">Clear all</button>
          </div>
        )}
        <p className="text-[11.5px] leading-snug text-muted">
          Universe: Yahoo screener (today&apos;s listed companies) plus delisted companies from exchange files for China
          (BaoStock) and Taiwan (TWSE), adjusted with the exchanges&apos; own reference prices, and Brazil (B3, raw prices
          only). Other markets still miss their delisted firms (survivorship bias). Delisted companies show no trailing
          returns; their full-history figures end at the exit. India comes from the Scraper lake (not loaded here yet).
        </p>
      </section>

      <section className="min-w-0 rounded-lg border border-line bg-surface p-4">
        {error && <p className="mb-2 rounded-md bg-surface-2 px-3 py-2 text-[12.5px] text-bad">{error}</p>}

        {sel && (
          <div className="mb-4 border-b border-line pb-4">
            <div className="mb-2 flex flex-wrap items-baseline gap-x-3">
              <h2 className="font-serif text-lg">{sel.name ?? sel.symbol}</h2>
              <span className="font-mono text-[12px] text-muted">{sel.symbol}</span>
              <span className="text-[12.5px] text-muted">
                {sel.exchange_name ?? sel.exchange} · {sel.currency} · {sel.sector} › {sel.industry} · {sel.security_type} · {sel.size} {usd(sel.market_cap_usd)}
              </span>
              <span className="ml-auto flex gap-3">
                <AskButton onAsk={onAsk} focus={{ kind: "company", id: sel.symbol, label: `${sel.name ?? sel.symbol} (${sel.symbol})` }} />
                {sel.has_prices && (
                  <button onClick={() => onCompare(sel)} className="text-[12.5px] font-semibold text-brand hover:underline">Add to Compare →</button>
                )}
                <button onClick={() => setSel(null)} className="text-[12.5px] text-muted hover:text-ink">Close ×</button>
              </span>
            </div>
            {sel.listing_type === "secondary" && (
              <p className="mb-2 text-[12.5px] text-muted">
                Cross-listing ({sel.listing_rule}).{sel.primary_symbol && <> Primary: <button className="font-mono text-brand hover:underline" onClick={() => { setQ(sel.primary_symbol!); setF(EMPTY); setOffset(0); }}>{sel.primary_symbol}</button></>}
              </p>
            )}
            {sel.status === "Delisted" && (
              <p className="mb-2 rounded-md bg-surface-2 px-3 py-1.5 text-[12.5px]">
                Delisted{sel.exit_date ? ` ${sel.exit_date}` : ""} · prices from {sel.source} · {sel.adjustment}.
                {sel.quality === "Unadjusted" && <span className="text-warn"> Splits and dividends are not taken out, so returns can be wrong around them; kept out of Markets.</span>}
              </p>
            )}
            {sel.quality === "Flagged" && (
              <p className="mb-2 rounded-md bg-surface-2 px-3 py-1.5 text-[12.5px] text-warn">⚠ Flagged price history: {qualityNote(sel)}. Values are shown as stored, not corrected.</p>
            )}
            {!sel.has_prices ? (
              <div className="grid h-[200px] place-items-center text-muted">Prices not fetched yet; the download is still running.</div>
            ) : (
              <>
                <div className="mb-3 flex flex-wrap items-center gap-2">
                  <Seg value={range} onChange={setRange} options={RANGES.map(([k]) => [k, k])} />
                  <Seg value={adjusted ? "adj" : "px"} onChange={(v) => setAdjusted(v === "adj")} options={[["adj", "Adjusted (dividends, splits)"], ["px", "Price (split-adjusted)"]]} />
                  <Seg value={inr ? "inr" : "local"} onChange={(v) => setInr(v === "inr")} options={[["local", sel.currency], ["inr", "INR"]]} />
                  <Seg value={log ? "log" : "lin"} onChange={(v) => setLog(v === "log")} options={[["lin", "Linear"], ["log", "Log"]]} />
                </div>
                {priceError && <p className="mb-2 text-[12.5px] text-bad">{priceError}</p>}
                {chart && chart.pts.length > 1 && (
                  <>
                    <LineChart lines={[{ code: sel.symbol, label: sel.symbol, slot: 0, pts: chart.pts }]} log={log} unit={prices?.unit ?? ""} />
                    <p className="mt-2 text-[12.5px]">
                      <span className="text-muted">From</span> <span className="num">{new Date(chart.pts[0].t).toISOString().slice(0, 10)}</span>
                      <span className="ml-3 text-muted">Last</span> <span className="num">{fmt(chart.st.last?.v)} {prices?.unit}</span>
                      <span className="ml-3 text-muted">CAGR</span> <span className="num">{pct(chart.st.cagr)}</span>
                      <span className="ml-3 text-muted">Ann. vol</span> <span className="num">{pct(chart.st.vol)}</span>
                      <span className="ml-3 text-muted">Max drawdown</span> <span className="num">{pct(chart.st.maxDrawdown)}</span>
                      <span className="ml-3 text-muted">Rebased first→last</span> <span className="num">{fmt(rebase(chart.pts).at(-1)?.v)}</span>
                    </p>
                  </>
                )}
              </>
            )}
            {financials && <SecTable fin={financials} />}
          </div>
        )}

        <div className="mb-2 flex flex-wrap items-center gap-2 text-[12.5px]">
          <span className="font-semibold">{rows ? rows.total.toLocaleString("en-IN") : "…"} companies</span>
          <span className="text-muted">sorted by</span>
          <select value={sort} onChange={(e) => { setSort(e.target.value); setOffset(0); }} className="rounded-md border border-line bg-surface px-1.5 py-0.5">
            {SORTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
          <button onClick={() => { setDesc((d) => !d); setOffset(0); }} className="rounded-md border border-line px-1.5 py-0.5 hover:bg-surface-2">{desc ? "↓ desc" : "↑ asc"}</button>
          <span className="flex-1" />
          {rows && rows.total > PAGE && (
            <>
              <button disabled={offset === 0} onClick={() => setOffset((o) => Math.max(0, o - PAGE))} className="rounded-md border border-line px-2 py-0.5 disabled:opacity-40">← Prev</button>
              <span className="num text-muted">{offset + 1}–{Math.min(offset + PAGE, rows.total)}</span>
              <button disabled={offset + PAGE >= rows.total} onClick={() => setOffset((o) => o + PAGE)} className="rounded-md border border-line px-2 py-0.5 disabled:opacity-40">Next →</button>
            </>
          )}
        </div>

        <div className="overflow-auto">
          <table className="w-full text-[12.5px]">
            <thead className="text-left text-muted">
              <tr className="border-b border-line">
                <th className="py-1.5 pr-3 font-semibold">Company</th><th className="pr-3 font-semibold">Market</th>
                <th className="pr-3 font-semibold">Sector › industry</th><th className="pr-3 font-semibold">Type · listing</th>
                <th className="pr-3 text-right font-semibold">Mkt cap</th><th className="pr-3 text-right font-semibold">1Y</th>
                <th className="pr-3 text-right font-semibold">5Y p.a.</th><th className="pr-3 text-right font-semibold">Vol 1Y</th>
                <th className="pr-3 text-right font-semibold">Worst DD</th><th className="pr-3 text-right font-semibold">Traded/day</th>
                <th className="pr-3 text-right font-semibold">Div yld</th>
                <th className="pr-3 text-right font-semibold" title="Return from month t-12 to t-1 (latest month end)">Mom 12-1</th>
                <th className="pr-3 text-right font-semibold" title="36-month beta vs the market's equal-weight return">Beta</th>
                <th className="pr-3 font-semibold">From</th>
                <th className="font-semibold">Prices</th>
              </tr>
            </thead>
            <tbody>
              {rows?.rows.map((c) => (
                <tr key={c.symbol} onClick={() => setSel(c)}
                  className={`cursor-pointer border-b border-line hover:bg-surface-2 ${sel?.symbol === c.symbol ? "bg-surface-2" : ""}`}>
                  <td className="max-w-[240px] py-1.5 pr-3">
                    <span className="block truncate">{c.name ?? "—"}</span>
                    <span className="font-mono text-[11px] text-muted">{c.symbol}</span>
                    {c.status === "Delisted" && <span className="ml-1.5 rounded border border-line px-1 text-[10.5px] text-muted">delisted {c.exit_date?.slice(0, 4)}</span>}
                  </td>
                  <td className="pr-3 text-muted">{c.iso3}</td>
                  <td className="max-w-[200px] truncate pr-3">{c.sector}<span className="text-muted"> › {c.industry}</span></td>
                  <td className="pr-3" title={c.listing_rule ?? ""}>
                    {c.security_type}{c.listing_type === "secondary" && <span className="text-muted"> · secondary{c.primary_symbol ? ` → ${c.primary_symbol}` : ""}</span>}
                  </td>
                  <td className="num pr-3 text-right">{usd(c.market_cap_usd)}</td>
                  <td className="num pr-3 text-right">{pct(c.ret_1y)}</td>
                  <td className="num pr-3 text-right">{pct(c.ret_5y)}</td>
                  <td className="num pr-3 text-right">{pct(c.vol_1y)}</td>
                  <td className="num pr-3 text-right">{pct(c.max_drawdown)}</td>
                  <td className="num pr-3 text-right">{usd(c.traded_value_3m_usd)}</td>
                  <td className="num pr-3 text-right">{pct(c.div_yield_ttm)}</td>
                  <td className="num pr-3 text-right">{pct(c.mom_12_1)}</td>
                  <td className="num pr-3 text-right">{c.beta_36m == null ? "—" : c.beta_36m.toFixed(2)}</td>
                  <td className="num pr-3 text-muted">{c.first_year ?? "—"}</td>
                  <td className="whitespace-nowrap" title={c.quality === "Flagged" ? qualityNote(c) : undefined}>
                    {c.quality === "Clean" ? <span className="text-brand">✓</span>
                      : c.quality === "Flagged" ? <span className="text-warn">⚠ flagged</span>
                      : c.quality === "Unadjusted" ? <span className="text-warn" title={c.adjustment ?? ""}>raw</span>
                      : <span className="text-muted">{c.has_prices ? "not built" : "pending"}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-1 text-[11.5px] text-muted">
            Returns use the adjusted close in local currency; 5Y is annualised. Traded/day is the median of close × volume
            over 3 months, in USD. Worst DD is the largest peak-to-trough fall over the whole history. Momentum and beta are
            the latest monthly characteristics (prices only, nothing after each month end). US companies also carry SEC-based
            ROE, growth and the consistent-compounder screen; ROE is shown as computed and flagged when book equity is small.
          </p>
        </div>
      </section>
    </div>
  );
}
