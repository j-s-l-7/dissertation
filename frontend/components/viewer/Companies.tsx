"use client";

import { useEffect, useMemo, useState } from "react";
import { getCompanies, getCompanyFacets, getCompanyFinancials, getCompanyPrices, type Ranges } from "@/lib/api";
import { clip, fmt, pct, rebase, stats, type Pt } from "@/lib/stats";
import type { Company, CompanyFacets, CompanyPrices, FacetValue, Financials, Meta } from "@/lib/types";
import AskButton from "./AskButton";
import type { Focus } from "@/lib/focus";
import LineChart from "./LineChart";
import Seg from "./Seg";
import Term from "./Term";
import type { CompanyStart } from "@/lib/nav";
import { countryNames } from "@/lib/glossary";

/** Ready-made lists in plain words. Each one is only filters and a sort order, shown as chips once applied. */
type Preset = { id: string; label: string; hint: string; rng: Record<string, [string, string]>; sort: string; desc: boolean };
const PRESETS: Preset[] = [
  { id: "biggest", label: "Biggest companies", hint: "Largest by market value", rng: {}, sort: "market_cap_usd", desc: true },
  { id: "dividends", label: "Large, steady dividend payers", hint: "Worth $10 bn or more, dividend yield 2.5% or more, swings 30% or less",
    rng: { market_cap_usd: ["10", ""], div_yield_ttm: ["2.5", ""], vol_1y: ["", "30"] }, sort: "div_yield_ttm", desc: true },
  { id: "risers", label: "Fast risers over 5 years", hint: "Up 15% a year or more over 5 years, worth $1 bn or more",
    rng: { ret_5y: ["15", ""], market_cap_usd: ["1", ""] }, sort: "ret_5y", desc: true },
  { id: "calm", label: "Smaller swings", hint: "Price swings of 20% a year or less, worth $2 bn or more",
    rng: { vol_1y: ["", "20"], market_cap_usd: ["2", ""] }, sort: "vol_1y", desc: false },
  { id: "fallen", label: "Big falls this year", hint: "Down 30% or more over one year, worth $1 bn or more",
    rng: { ret_1y: ["", "-30"], market_cap_usd: ["1", ""] }, sort: "ret_1y", desc: false },
  { id: "long", label: "Long price history", hint: "Prices stored from 2000 or earlier", rng: { first_year: ["", "2000"] }, sort: "market_cap_usd", desc: true },
];
/** Filters shown first; the rest sit under More filters. */
const MAIN_FIELDS: Field[] = ["iso3", "sector", "size"];

type Field = "iso3" | "status" | "exchange" | "sector" | "industry" | "security_type" | "listing_type" | "size" | "quality" | "source" | "compounder" | "roe_check";
type Filters = Record<Field, string>;
const EMPTY: Filters = { iso3: "", status: "", exchange: "", sector: "", industry: "", security_type: "", listing_type: "", size: "", quality: "", source: "", compounder: "", roe_check: "" };
// The real investable universe: primary listings of common stock. Both chips can be removed.
const DEFAULT: Filters = { ...EMPTY, security_type: "Common", listing_type: "primary" };
const CHILDREN: Partial<Record<Field, Field[]>> = { iso3: ["exchange"], sector: ["industry"] };
const LABELS: Record<Field, string> = {
  iso3: "Market (country)", status: "Listed or delisted", exchange: "Exchange", sector: "Sector", industry: "Industry",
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

export default function Companies({ meta, country, sector, start, onCompare, onAsk }: {
  meta: Meta; country: string | null; sector: string | null; start: CompanyStart; onCompare: (c: Company) => void; onAsk?: (f: Focus) => void;
}) {
  // Viewer remounts this page (key) whenever another page sends someone here, so these start values apply once
  const preset0 = PRESETS.find((p) => p.id === start.preset) ?? null;
  const [f, setF] = useState<Filters>({ ...DEFAULT, iso3: country ?? "", sector: sector ?? "" });
  const [q, setQ] = useState(start.q ?? "");
  const [rng, setRng] = useState<Record<string, [string, string]>>(preset0?.rng ?? {});
  const [debounced, setDebounced] = useState<{ q: string; r: Ranges }>({ q: start.q ?? "", r: toRanges(preset0?.rng ?? {}) });
  const [hideFlagged, setHideFlagged] = useState(true);
  const [sort, setSort] = useState(preset0?.sort ?? "market_cap_usd");
  const [desc, setDesc] = useState(preset0?.desc ?? true);
  const [preset, setPreset] = useState<string | null>(preset0?.id ?? null);
  const [wide, setWide] = useState(false);
  const [offset, setOffset] = useState(0);
  const [facets, setFacets] = useState<CompanyFacets | null>(null);
  const [rows, setRows] = useState<{ total: number; rows: Company[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sel, setSel] = useState<Company | null>(start.sel ?? null);
  const [inr, setInr] = useState(false);
  const [adjusted, setAdjusted] = useState(true);
  const [log, setLog] = useState(true);
  const [range, setRange] = useState("Max");
  const [loaded, setLoaded] = useState<{ key: string; data: CompanyPrices } | null>(null);
  const [fin, setFin] = useState<{ symbol: string; data: Financials | null } | null>(null);
  const [priceError, setPriceError] = useState<string | null>(null);

  const countryName = useMemo(() => countryNames(meta), [meta]);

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
  const applyPreset = (p: Preset) => {
    setRng(p.rng);
    setSort(p.sort);
    setDesc(p.desc);
    setPreset(p.id);
    setOffset(0);
  };
  const setMetric = (k: string, i: 0 | 1, v: string) => {
    setRng((cur) => {
      const pair: [string, string] = [...(cur[k] ?? ["", ""])] as [string, string];
      pair[i] = v;
      return { ...cur, [k]: pair };
    });
    setPreset(null);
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
  // every applied filter as a removable chip, in words
  const chips: { key: string; label: string; remove: () => void }[] = [
    ...active.map((k) => ({
      key: k,
      label: k === "iso3" ? countryName.get(f[k]) ?? f[k] : k === "listing_type" ? (f[k] === "primary" ? "Main listing only" : "Cross-listings") : k === "security_type" ? `${f[k]} shares` : f[k],
      remove: () => set(k, ""),
    })),
    ...activeMetrics.map((k) => {
      const label = METRICS.find(([m]) => m === k)?.[1] ?? k;
      const [lo, hi] = rng[k] ?? ["", ""];
      const name = label.replace(/,.*$/, "");
      return {
        key: `m:${k}`,
        label: `${name} ${lo.trim() ? `from ${lo}` : ""}${lo.trim() && hi.trim() ? " " : ""}${hi.trim() ? `to ${hi}` : ""}`,
        remove: () => { setRng((cur) => ({ ...cur, [k]: ["", ""] })); setPreset(null); setOffset(0); },
      };
    }),
  ];
  const qualityNote = (c: Company) => [
    c.spikes ? `${c.spikes} spike${c.spikes > 1 ? "s" : ""} that reverted within a week` : "",
    c.extreme_months ? `${c.extreme_months} month${c.extreme_months > 1 ? "s" : ""} up more than 10x` : "",
    c.zero_volume_share != null && c.zero_volume_share > 0.5 ? `${Math.round(c.zero_volume_share * 100)}% zero-volume days (3y)` : "",
    c.quality === "Flagged" && !c.spikes && !c.extreme_months && !(c.zero_volume_share != null && c.zero_volume_share > 0.5) ? "stale prices" : "",
  ].filter(Boolean).join("; ");

  return (
    <div className="grid items-start gap-4 xl:grid-cols-[300px_1fr]">
      <section className="rounded-lg border border-line bg-surface p-4 xl:col-span-2">
        <h2 className="font-serif text-2xl">Find companies</h2>
        <p className="mt-0.5 text-[14px] text-muted">Start from a ready-made list, then narrow it with the filters on the left. Click a company to see its prices.</p>
        <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="Ready-made lists">
          {PRESETS.map((p) => (
            <button key={p.id} onClick={() => applyPreset(p)} aria-pressed={preset === p.id} title={p.hint}
              className={`min-h-6 rounded-full border px-3 py-1.5 text-[13.5px] ${preset === p.id ? "border-brand bg-surface-2 font-semibold text-brand" : "border-line hover:border-brand hover:bg-surface-2"}`}>
              {p.label}
            </button>
          ))}
        </div>
        {preset && <p className="mt-2 text-[12.5px] text-muted">{PRESETS.find((p) => p.id === preset)?.hint}. A list, not a recommendation.</p>}
      </section>
      <section className="grid gap-2 rounded-lg border border-line bg-surface p-3">
        <input type="search" value={q} onChange={(e) => { setQ(e.target.value); setOffset(0); }} placeholder="Company name or symbol"
          aria-label="Search companies by name or symbol" className="rounded-md border border-line bg-surface px-2.5 py-2 text-[14px]" />
        {MAIN_FIELDS.map((k) => (
          <label key={k} className="grid gap-0.5">
            <span className="text-[12px] font-medium text-muted">{LABELS[k]}</span>
            {facet(k)}
          </label>
        ))}
        <details className="border-t border-line pt-2" open={activeMetrics.length > 0 || active.some((k) => !MAIN_FIELDS.includes(k) && f[k] !== DEFAULT[k])}>
          <summary className="cursor-pointer text-[13px] font-semibold text-brand">More filters</summary>
          <div className="mt-2 grid gap-2">
            {(Object.keys(LABELS) as Field[]).filter((k) => !MAIN_FIELDS.includes(k)).map((k) => (
              <label key={k} className="grid gap-0.5">
                <span className="text-[11.5px] font-medium text-muted">{LABELS[k]}</span>
                {facet(k)}
              </label>
            ))}
            <label className="flex items-center gap-2 text-[12.5px]">
              <input type="checkbox" checked={hideFlagged} onChange={(e) => { setHideFlagged(e.target.checked); setOffset(0); }} />
              Hide companies whose price history looks wrong
            </label>
            <p className="pt-1 text-[11px] font-semibold uppercase tracking-wide text-muted">Numbers (from – to)</p>
            {METRICS.map(([k, label]) => (
              <div key={k} className="grid grid-cols-[1fr_64px_64px] items-center gap-1">
                <span className="text-[11.5px] text-muted">{label}</span>
                <input inputMode="decimal" aria-label={`${label} minimum`} placeholder="from" value={rng[k]?.[0] ?? ""} onChange={(e) => setMetric(k, 0, e.target.value)} className={INPUT} />
                <input inputMode="decimal" aria-label={`${label} maximum`} placeholder="to" value={rng[k]?.[1] ?? ""} onChange={(e) => setMetric(k, 1, e.target.value)} className={INPUT} />
              </div>
            ))}
          </div>
        </details>
        <details className="text-[11.5px] leading-snug text-muted">
          <summary className="cursor-pointer">Which companies are included</summary>
          <p className="mt-1">
            Today&apos;s listed companies (Yahoo screener) plus delisted companies from exchange files for China (BaoStock)
            and Taiwan (TWSE), adjusted with the exchanges&apos; own reference prices, and Brazil (B3, raw prices only).
            Other markets still miss their delisted firms, so past returns look better than they were
            (<Term id="survivorship">survivorship bias</Term>). Delisted companies show no recent returns.
          </p>
        </details>
      </section>

      <section className="min-w-0 rounded-lg border border-line bg-surface p-4">
        {error && <p className="mb-2 rounded-md bg-surface-2 px-3 py-2 text-[12.5px] text-bad">{error}</p>}
        {chips.length > 0 && (
          <div className="mb-3 flex flex-wrap items-center gap-1.5">
            <span className="text-[12.5px] text-muted">Showing companies with:</span>
            {chips.map((c) => (
              <button key={c.key} onClick={c.remove} title="Remove this filter"
                className="min-h-6 rounded-full border border-line bg-surface-2 px-2.5 py-0.5 text-[12.5px] hover:border-brand">
                {c.label} <span className="text-muted">×</span>
              </button>
            ))}
            <button onClick={() => { setF(EMPTY); setRng({}); setPreset(null); setOffset(0); }} className="px-1 text-[12.5px] text-brand hover:underline">Clear all</button>
          </div>
        )}
        {rows && rows.total === 0 && (
          <div className="mb-3 rounded-md border border-line bg-surface-2 px-3 py-2 text-[13.5px]">
            <p className="font-semibold">No company matches all of these filters.</p>
            {chips.length > 0 && <p className="mt-0.5">Remove one of the filters above (click its ×) to widen the list.</p>}
            {q.trim() && <p className="mt-0.5">The name search &ldquo;{q}&rdquo; also applies. <button onClick={() => setQ("")} className="text-brand hover:underline">Clear the search</button></p>}
          </div>
        )}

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
                  <button onClick={() => onCompare(sel)} className="text-[12.5px] font-semibold text-brand hover:underline">Compare with… →</button>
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
                      <span className="ml-3 text-muted"><Term id="cagr">Yearly growth</Term></span> <span className="num">{pct(chart.st.cagr)}</span>
                      <span className="ml-3 text-muted"><Term id="volatility">Swings</Term></span> <span className="num">{pct(chart.st.vol)}</span>
                      <span className="ml-3 text-muted"><Term id="drawdown">Worst fall</Term></span> <span className="num">{pct(chart.st.maxDrawdown)}</span>
                      <span className="ml-3 text-muted"><Term id="rebased">100 became</Term></span> <span className="num">{fmt(rebase(chart.pts).at(-1)?.v)}</span>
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
          <button onClick={() => { setDesc((d) => !d); setOffset(0); }} className="min-h-6 rounded-md border border-line px-1.5 py-0.5 hover:bg-surface-2">{desc ? "↓ Highest first" : "↑ Lowest first"}</button>
          <button onClick={() => setWide((w) => !w)} aria-pressed={wide} className="min-h-6 rounded-md border border-line px-1.5 py-0.5 hover:bg-surface-2">{wide ? "Fewer columns" : "More columns"}</button>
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
                <th className="pr-3 font-semibold">Sector › industry</th>{wide && <th className="pr-3 font-semibold">Type · listing</th>}
                <th className="pr-3 text-right font-semibold"><Term id="market_cap">Market value</Term></th><th className="pr-3 text-right font-semibold">1 year</th>
                <th className="pr-3 text-right font-semibold"><Term id="cagr">5 years, a year</Term></th><th className="pr-3 text-right font-semibold"><Term id="volatility">Swings</Term></th>
                <th className="pr-3 text-right font-semibold"><Term id="drawdown">Worst fall</Term></th>{wide && <th className="pr-3 text-right font-semibold">Traded a day</th>}
                <th className="pr-3 text-right font-semibold"><Term id="dividend_yield">Dividend yield</Term></th>
                {wide && <th className="pr-3 text-right font-semibold"><Term id="momentum">Momentum</Term></th>}
                {wide && <th className="pr-3 text-right font-semibold"><Term id="beta">Beta</Term></th>}
                {wide && <th className="pr-3 font-semibold">Prices from</th>}
                <th className="font-semibold">Price data</th>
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
                  <td className="pr-3 text-muted">{countryName.get(c.iso3) ?? c.iso3}</td>
                  <td className="max-w-[200px] truncate pr-3">{c.sector}<span className="text-muted"> › {c.industry}</span></td>
                  {wide && <td className="pr-3" title={c.listing_rule ?? ""}>
                    {c.security_type}{c.listing_type === "secondary" && <span className="text-muted"> · secondary{c.primary_symbol ? ` → ${c.primary_symbol}` : ""}</span>}
                  </td>}
                  <td className="num pr-3 text-right">{usd(c.market_cap_usd)}</td>
                  <td className="num pr-3 text-right">{pct(c.ret_1y)}</td>
                  <td className="num pr-3 text-right">{pct(c.ret_5y)}</td>
                  <td className="num pr-3 text-right">{pct(c.vol_1y)}</td>
                  <td className="num pr-3 text-right">{pct(c.max_drawdown)}</td>
                  {wide && <td className="num pr-3 text-right">{usd(c.traded_value_3m_usd)}</td>}
                  <td className="num pr-3 text-right">{pct(c.div_yield_ttm)}</td>
                  {wide && <td className="num pr-3 text-right">{pct(c.mom_12_1)}</td>}
                  {wide && <td className="num pr-3 text-right">{c.beta_36m == null ? "—" : c.beta_36m.toFixed(2)}</td>}
                  {wide && <td className="num pr-3 text-muted">{c.first_year ?? "—"}</td>}
                  <td className="whitespace-nowrap" title={c.quality === "Flagged" ? qualityNote(c) : undefined}>
                    {c.quality === "Clean" ? <span className="text-brand">✓ OK</span>
                      : c.quality === "Flagged" ? <span className="text-warn">⚠ flagged</span>
                      : c.quality === "Unadjusted" ? <span className="text-warn" title={c.adjustment ?? ""}>raw</span>
                      : <span className="text-muted">{c.has_prices ? "not built" : "pending"}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-1 text-[11.5px] text-muted">
            Returns include dividends and are in the company&apos;s own currency; &ldquo;5 years, a year&rdquo; is the yearly
            average over five years. Market value and traded a day are in US dollars. Worst fall covers the whole price
            history. Hover an underlined heading for its meaning. US and Indian companies also carry profit-based figures
            (under More filters).
          </p>
        </div>
      </section>
    </div>
  );
}
