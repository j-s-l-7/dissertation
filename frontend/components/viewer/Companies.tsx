"use client";

import { useEffect, useMemo, useState } from "react";
import { getCompanies, getCompanyFacets, getCompanyPrices } from "@/lib/api";
import { clip, fmt, pct, rebase, stats, type Pt } from "@/lib/stats";
import type { Company, CompanyFacets, CompanyPrices, FacetValue, Meta } from "@/lib/types";
import LineChart from "./LineChart";
import Seg from "./Seg";

type Field = "iso3" | "exchange" | "sector" | "industry" | "security_type" | "listing_type" | "size";
type Filters = Record<Field, string>;
const EMPTY: Filters = { iso3: "", exchange: "", sector: "", industry: "", security_type: "", listing_type: "", size: "" };
// The real investable universe: primary listings of common stock. Both chips can be removed.
const DEFAULT: Filters = { ...EMPTY, security_type: "Common", listing_type: "primary" };
const CHILDREN: Partial<Record<Field, Field[]>> = { iso3: ["exchange"], sector: ["industry"] };
const LABELS: Record<Field, string> = {
  iso3: "Market", exchange: "Exchange", sector: "Sector", industry: "Industry", security_type: "Security type",
  listing_type: "Listing", size: "Size (USD market cap)",
};
const SORTS: [string, string][] = [["market_cap_usd", "Market cap"], ["name", "Name"], ["first_trade_date", "First trade"], ["symbol", "Symbol"]];
const RANGES: [string, number | null][] = [["1Y", 1], ["5Y", 5], ["10Y", 10], ["20Y", 20], ["Max", null]];
const PAGE = 100;
const SELECT = "w-full rounded-md border border-line bg-surface px-2 py-1.5 text-[13px]";

function usd(v: number | null): string {
  if (v == null) return "—";
  if (v >= 1e12) return `$${(v / 1e12).toFixed(2)} tn`;
  if (v >= 1e9) return `$${(v / 1e9).toFixed(1)} bn`;
  if (v >= 1e6) return `$${(v / 1e6).toFixed(0)} m`;
  return `$${(v / 1e3).toFixed(0)} k`;
}

const asArrays = (f: Filters, q: string) => ({
  ...Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v ? [v] : []])),
  q: q.trim() ? [q.trim()] : [],
});

export default function Companies({ meta, country }: { meta: Meta; country: string | null }) {
  const [f, setF] = useState<Filters>({ ...DEFAULT, iso3: country ?? "" });
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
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
  const [priceError, setPriceError] = useState<string | null>(null);

  const countryName = useMemo(() => new Map(meta.countries.map((c) => [c.iso3, c.name])), [meta]);

  // the sidebar country sets the Market filter; Viewer remounts this tab (key) when it changes
  useEffect(() => { const t = setTimeout(() => setDebounced(q), 250); return () => clearTimeout(t); }, [q]);

  useEffect(() => {
    let live = true;
    const fa = asArrays(f, debounced);
    Promise.all([getCompanyFacets(fa), getCompanies(fa, sort, desc, PAGE, offset)])
      .then(([fc, page]) => { if (live) { setFacets(fc); setRows(page); setError(null); } })
      .catch((e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, [f, debounced, sort, desc, offset]);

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

  const set = (k: Field, v: string) => {
    const next = { ...f, [k]: v };
    for (const c of CHILDREN[k] ?? []) next[c] = "";
    setF(next);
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
    const label = (v: string) => (k === "iso3" ? `${countryName.get(v) ?? v} (${v})` : k === "listing_type" ? (v === "primary" ? "Primary listing" : "Secondary (cross-listing)") : v);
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
    const sorted = k === "size" || k === "listing_type" ? opts : [...opts].sort((a, b) => label(a.value).localeCompare(label(b.value)));
    return (
      <select value={f[k]} onChange={(e) => set(k, e.target.value)} className={SELECT}>
        <option value="">All</option>
        {sorted.map((v) => <option key={v.value} value={v.value}>{label(v.value)} ({v.count.toLocaleString("en-IN")})</option>)}
      </select>
    );
  };

  const active = (Object.keys(EMPTY) as Field[]).filter((k) => f[k]);

  return (
    <div className="grid items-start gap-4 xl:grid-cols-[300px_1fr]">
      <section className="grid gap-2 rounded-lg border border-line bg-surface p-3">
        {(Object.keys(LABELS) as Field[]).map((k) => (
          <label key={k} className="grid gap-0.5">
            <span className="text-[11.5px] font-medium text-muted">{LABELS[k]}</span>
            {facet(k)}
          </label>
        ))}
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
          Universe: Yahoo screener, today&apos;s listed companies only (survivorship bias: delisted firms are missing). Listing
          type and security type come from rules; hover a row&apos;s listing to see which rule decided it. India comes from
          the Scraper lake (not loaded here yet).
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
              <button onClick={() => setSel(null)} className="ml-auto text-[12.5px] text-muted hover:text-ink">Close ×</button>
            </div>
            {sel.listing_type === "secondary" && (
              <p className="mb-2 text-[12.5px] text-muted">
                Cross-listing ({sel.listing_rule}).{sel.primary_symbol && <> Primary: <button className="font-mono text-brand hover:underline" onClick={() => { setQ(sel.primary_symbol!); setF(EMPTY); setOffset(0); }}>{sel.primary_symbol}</button></>}
              </p>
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
                <th className="pr-3 font-semibold">Sector › industry</th><th className="pr-3 font-semibold">Type</th>
                <th className="pr-3 font-semibold">Listing</th><th className="pr-3 text-right font-semibold">Mkt cap (USD)</th>
                <th className="pr-3 font-semibold">Size</th><th className="pr-3 font-semibold">First trade</th><th className="font-semibold">Prices</th>
              </tr>
            </thead>
            <tbody>
              {rows?.rows.map((c) => (
                <tr key={c.symbol} onClick={() => setSel(c)}
                  className={`cursor-pointer border-b border-line hover:bg-surface-2 ${sel?.symbol === c.symbol ? "bg-surface-2" : ""}`}>
                  <td className="max-w-[260px] py-1.5 pr-3">
                    <span className="block truncate">{c.name ?? "—"}</span>
                    <span className="font-mono text-[11px] text-muted">{c.symbol}</span>
                  </td>
                  <td className="pr-3 text-muted">{c.iso3} · {c.exchange_name ?? c.exchange}</td>
                  <td className="max-w-[240px] truncate pr-3">{c.sector}<span className="text-muted"> › {c.industry}</span></td>
                  <td className="pr-3">{c.security_type}</td>
                  <td className="pr-3" title={c.listing_rule ?? ""}>
                    {c.listing_type === "primary" ? "Primary" : <span className="text-muted">Secondary{c.primary_symbol ? ` → ${c.primary_symbol}` : ""}</span>}
                  </td>
                  <td className="num pr-3 text-right">{usd(c.market_cap_usd)}</td>
                  <td className="pr-3 text-muted">{c.size.replace(" cap", "")}</td>
                  <td className="num pr-3 text-muted">{c.first_trade_date ?? "—"}</td>
                  <td className={c.has_prices ? "text-brand" : "text-muted"}>{c.has_prices ? "✓" : "pending"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
