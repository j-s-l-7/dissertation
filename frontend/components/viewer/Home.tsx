"use client";

/** Home: one search box (countries, indicators and companies, grouped, in plain names), starting questions that
 *  open the right page, and three short lists: key countries' inflation and rates, the best and worst stock
 *  markets over a year, and the main countries. */
import { useEffect, useMemo, useState } from "react";
import { getCompanies, getHeatmap, getObs } from "@/lib/api";
import { changeText, countryNames, HEADLINES, headlineSeries, periodText, valueText } from "@/lib/glossary";
import { toPoints } from "@/lib/stats";
import type { Company, Heatmap, Meta, ObsResponse, SeriesMeta } from "@/lib/types";

/** Everyday words -> words the catalogue uses. */
const SYNONYMS: Record<string, string[]> = {
  inflation: ["inflation", "consumer price"], prices: ["price"], interest: ["rate", "yield"], rates: ["rate"],
  jobs: ["unemployment", "employment"], jobless: ["unemployment"], unemployment: ["unemployment"],
  stocks: ["index", "equity", "share"], shares: ["index", "equity", "share"], stock: ["index", "equity", "share"],
  growth: ["growth", "gdp"], economy: ["gdp"], currency: ["per usd", "exchange", "fx"], debt: ["debt"],
  bonds: ["yield", "bond"], bond: ["yield", "bond"],
};
const HEADLINE_KEYS = ["infl", "policy", "growth", "unemp", "yld10", "index", "fx", "debt"];
const KEY_COUNTRIES = 8;
/** The 21 euro-area members: their central bank rate is the ECB's (stored under EMU). */
const EURO = new Set(["AUT", "BEL", "BGR", "CYP", "DEU", "EST", "ESP", "FIN", "FRA", "GRC", "HRV", "IRL", "ITA", "LTU", "LUX", "LVA", "MLT", "NLD", "PRT", "SVK", "SVN"]);
const OBS_BATCH = 8; // the API reads at most 8 series per request

export type StartAction =
  | { kind: "series"; code: string } | { kind: "map" } | { kind: "screen"; preset: string } | { kind: "compare" } | { kind: "ask" };

export default function Home({ meta, onOpenCountry, onOpenSeries, onOpenCompany, onOpenMarket, onStart }: {
  meta: Meta; onOpenCountry: (iso3: string) => void; onOpenSeries: (code: string) => void;
  onOpenCompany: (c: Company) => void; onOpenMarket: (iso3: string) => void; onStart: (a: StartAction) => void;
}) {
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [companies, setCompanies] = useState<{ q: string; rows: Company[] } | null>(null);
  const [heat, setHeat] = useState<Heatmap | null>(null);
  const [obs, setObs] = useState<ObsResponse | null>(null);

  useEffect(() => { const t = setTimeout(() => setDebounced(q.trim()), 250); return () => clearTimeout(t); }, [q]);
  useEffect(() => {
    if (debounced.length < 2) return;
    let live = true;
    getCompanies({ q: [debounced], security_type: ["Common"], listing_type: ["primary"] }, "market_cap_usd", true, 6, 0)
      .then((p) => live && setCompanies({ q: debounced, rows: p.rows })).catch(() => live && setCompanies({ q: debounced, rows: [] }));
    return () => { live = false; };
  }, [debounced]);
  useEffect(() => {
    let live = true;
    getHeatmap("1y", "ew", "inr").then((h) => live && setHeat(h)).catch(() => undefined);
    return () => { live = false; };
  }, []);

  const names = useMemo(() => countryNames(meta), [meta]);
  const rank = useMemo(() => new Map(meta.countries.map((c) => [c.iso3, c.rank])), [meta]);
  // headline series rank first in search; built once per catalogue (one pass per country, not per keystroke)
  const headlineCodes = useMemo(() => {
    const byCountry = new Map<string, SeriesMeta[]>();
    for (const s of meta.series) byCountry.set(s.country_iso3, [...(byCountry.get(s.country_iso3) ?? []), s]);
    return new Set(meta.countries.flatMap((c) => HEADLINE_KEYS.map((k) =>
      headlineSeries(HEADLINES.find((h) => h.key === k)!, c.iso3, byCountry.get(c.iso3) ?? [])?.code)));
  }, [meta]);
  // India first (the home market, kept as a reference country), then the top-ranked markets
  const keyCountries = useMemo(() => [
    ...meta.references.filter((r) => r.iso3 === "IND").map((r) => ({ iso3: r.iso3, name: "India" })),
    ...meta.countries.slice(0, KEY_COUNTRIES).map((c) => ({ iso3: c.iso3, name: c.name })),
  ], [meta]);
  const pulse = useMemo(() => keyCountries.map((c) => {
    const policy = HEADLINES.find((h) => h.key === "policy")!;
    const own = headlineSeries(policy, c.iso3, meta.series);
    const ecb = !own && EURO.has(c.iso3) ? headlineSeries(policy, "EMU", meta.series) : null;
    return { c, infl: headlineSeries(HEADLINES.find((h) => h.key === "infl")!, c.iso3, meta.series), rate: own ?? ecb, ecb: !!ecb };
  }), [keyCountries, meta]);
  useEffect(() => {
    const codes = [...new Set(pulse.flatMap((p) => [p.infl?.code, p.rate?.code]).filter((x): x is string => !!x))];
    if (!codes.length) return;
    let live = true;
    const batches = Array.from({ length: Math.ceil(codes.length / OBS_BATCH) }, (_, i) => codes.slice(i * OBS_BATCH, (i + 1) * OBS_BATCH));
    Promise.all(batches.map((b) => getObs(b, false)))
      .then((rs) => live && setObs(Object.assign({}, ...rs))).catch(() => undefined);
    return () => { live = false; };
  }, [pulse]);

  const results = useMemo(() => {
    const text = q.trim().toLowerCase();
    if (text.length < 2) return null;
    const words = text.split(/\s+/);
    const countryHits = [...names.entries()].filter(([iso3, n]) => n.toLowerCase().includes(text) || iso3.toLowerCase() === text).slice(0, 5);
    // a word that names a country narrows indicators to that country; the other words must all match
    const inCountry = new Set<string>();
    const rest: string[] = [];
    for (const w of words) {
      const iso = [...names.entries()].filter(([iso3, n]) => n.toLowerCase().split(/\s+/).includes(w) || n.toLowerCase() === w || iso3.toLowerCase() === w);
      if (iso.length && w.length > 2) iso.forEach(([i]) => inCountry.add(i)); else rest.push(w);
    }
    const series: SeriesMeta[] = rest.length === 0 && inCountry.size === 0 ? [] : meta.series.filter((s) => {
      if (inCountry.size && !inCountry.has(s.country_iso3)) return false;
      const hay = `${s.name} ${s.category ?? ""} ${s.subcategory ?? ""} ${s.code}`.toLowerCase();
      return rest.every((w) => (SYNONYMS[w] ?? [w]).some((a) => hay.includes(a)));
    }).sort((a, b) => Number(headlineCodes.has(b.code)) - Number(headlineCodes.has(a.code))
      || (rank.get(a.country_iso3) ?? 999) - (rank.get(b.country_iso3) ?? 999) || a.name.length - b.name.length).slice(0, 8);
    return { countryHits, series };
  }, [q, names, meta, headlineCodes, rank]);
  const companyRows = companies && companies.q === debounced && debounced.length >= 2 ? companies.rows : [];

  const markets = useMemo(() => {
    if (!heat) return null;
    const all = heat.cells.filter((c) => c.sector === "All sectors (listed today)" && c.n >= 20).sort((a, b) => b.value - a.value);
    return { best: all.slice(0, 5), worst: all.slice(-5).reverse(), as_of: heat.as_of };
  }, [heat]);

  const latest = (s: SeriesMeta | null) => {
    const o = s ? obs?.[s.code] : undefined;
    if (!s || !o || !o.values.length) return null;
    const pts = toPoints(o);
    const last = pts[pts.length - 1];
    const target = last.t - 365.25 * 86_400_000;
    const before = [...pts].reverse().find((p) => p.t <= target + 3 * 86_400_000) ?? null;
    return { v: last.v, date: o.dates[o.dates.length - 1], ch: changeText(last.v, before?.v ?? null, o.unit), unit: o.unit, freq: s.freq };
  };

  const indiaInfl = headlineSeries(HEADLINES.find((h) => h.key === "infl")!, "IND", meta.series);
  const usRate = headlineSeries(HEADLINES.find((h) => h.key === "policy")!, "USA", meta.series);
  const starts: [string, StartAction][] = [
    ...(indiaInfl ? [["How fast are prices rising in India?", { kind: "series", code: indiaInfl.code }] as [string, StartAction]] : []),
    ["Which stock markets did best over the past year?", { kind: "map" }],
    ["Find large companies that pay steady dividends", { kind: "screen", preset: "dividends" }],
    ["How have US and Indian shares grown over 10 years?", { kind: "compare" }],
    ...(usRate ? [["Where is the US interest rate now?", { kind: "series", code: usRate.code }] as [string, StartAction]] : []),
  ];

  const openFirst = () => {
    if (!results) return;
    if (results.countryHits[0]) onOpenCountry(results.countryHits[0][0]);
    else if (results.series[0]) onOpenSeries(results.series[0].code);
    else if (companyRows[0]) onOpenCompany(companyRows[0]);
  };

  return (
    <div className="ra-fade-in mx-auto grid w-full max-w-5xl gap-5">
      <section className="rounded-lg border border-line bg-surface p-6">
        <h2 className="font-serif text-3xl leading-tight">Look up a country, a company or a number</h2>
        <p className="mt-1 text-[14.5px] text-muted">Economies, interest rates, currencies and stock markets for {meta.countries.length} countries, plus listed companies, from official sources where possible.</p>
        <form role="search" onSubmit={(e) => { e.preventDefault(); openFirst(); }} className="mt-4">
          <input type="search" value={q} onChange={(e) => setQ(e.target.value)} autoFocus aria-label="Search"
            placeholder="Try: inflation India, Apple, Brazil, 10-year bond yield Japan"
            className="w-full rounded-lg border border-line bg-surface px-4 py-3 text-[16px] shadow-sm focus:border-brand focus:outline-none" />
        </form>
        {results && (
          <div className="mt-3 grid gap-4 md:grid-cols-3">
            <div>
              <h3 className="text-[12px] font-semibold uppercase tracking-wide text-muted">Countries</h3>
              {results.countryHits.length === 0 ? <p className="mt-1 text-[13px] text-muted">None</p> : (
                <ul className="mt-1">{results.countryHits.map(([iso3, n]) => (
                  <li key={iso3}><button onClick={() => onOpenCountry(iso3)} className="min-h-6 py-0.5 text-left text-[14px] text-brand hover:underline">{n}</button></li>
                ))}</ul>
              )}
            </div>
            <div>
              <h3 className="text-[12px] font-semibold uppercase tracking-wide text-muted">Indicators</h3>
              {results.series.length === 0 ? <p className="mt-1 text-[13px] text-muted">None. Try fewer words.</p> : (
                <ul className="mt-1 grid gap-1">{results.series.map((s) => (
                  <li key={s.code}><button onClick={() => onOpenSeries(s.code)} className="text-left text-[13.5px] leading-snug hover:underline">
                    <span className="text-brand">{s.name}</span> <span className="text-muted">· {names.get(s.country_iso3) ?? s.country_iso3}</span>
                  </button></li>
                ))}</ul>
              )}
            </div>
            <div>
              <h3 className="text-[12px] font-semibold uppercase tracking-wide text-muted">Companies</h3>
              {companyRows.length === 0 ? <p className="mt-1 text-[13px] text-muted">{debounced === q.trim() ? "None" : "Searching…"}</p> : (
                <ul className="mt-1 grid gap-1">{companyRows.map((c) => (
                  <li key={c.symbol}><button onClick={() => onOpenCompany(c)} className="text-left text-[13.5px] leading-snug hover:underline">
                    <span className="text-brand">{c.name ?? c.symbol}</span> <span className="text-muted">· {names.get(c.iso3) ?? c.iso3}</span>
                  </button></li>
                ))}</ul>
              )}
            </div>
          </div>
        )}
      </section>

      <section>
        <h3 className="mb-2 text-[13px] font-semibold">Start with a question</h3>
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {starts.map(([label, a]) => (
            <button key={label} onClick={() => onStart(a)}
              className="min-h-11 rounded-lg border border-line bg-surface px-4 py-3 text-left text-[14px] hover:border-brand hover:bg-surface-2">{label} →</button>
          ))}
          <button onClick={() => onStart({ kind: "ask" })}
            className="min-h-11 rounded-lg border border-brand bg-surface px-4 py-3 text-left text-[14px] font-semibold text-brand hover:bg-surface-2">Ask your own question in plain words →</button>
        </div>
      </section>

      <div className="grid gap-5 lg:grid-cols-[3fr_2fr]">
        <section className="rounded-lg border border-line bg-surface p-4">
          <h3 className="font-serif text-lg">Prices and interest rates in key countries</h3>
          <p className="text-[12.5px] text-muted">Inflation: how much higher prices are than a year earlier. Central bank rate: the rate the central bank sets.</p>
          <table className="mt-2 w-full text-[13.5px]">
            <thead className="text-left text-[12px] text-muted">
              <tr className="border-b border-line"><th className="py-1.5 pr-2 font-semibold">Country</th><th className="pr-2 text-right font-semibold">Inflation</th><th className="pr-2 text-right font-semibold">Central bank rate</th></tr>
            </thead>
            <tbody>
              {pulse.map(({ c, infl, rate, ecb }) => {
                const a = latest(infl);
                const b = latest(rate);
                const cell = (x: ReturnType<typeof latest>, s: SeriesMeta | null, note = "") => s ? (
                  <button onClick={() => onOpenSeries(s.code)} className="hover:underline" title={x?.ch ? `${x.ch.text} from a year earlier` : undefined}>
                    <span className="num font-semibold">{x ? valueText(x.v, x.unit) : obs ? "—" : "…"}</span>
                    {x && <span className="ml-1 text-[11.5px] text-muted">{note || periodText(x.date, x.freq)}</span>}
                  </button>
                ) : <span className="text-muted">—</span>;
                return (
                  <tr key={c.iso3} className="border-b border-line">
                    <td className="py-1.5 pr-2"><button onClick={() => onOpenCountry(c.iso3)} className="text-brand hover:underline">{c.name}</button></td>
                    <td className="pr-2 text-right">{cell(a, infl)}</td>
                    <td className="pr-2 text-right">{cell(b, rate, ecb ? "ECB" : "")}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </section>

        <section className="rounded-lg border border-line bg-surface p-4">
          <h3 className="font-serif text-lg">Stock markets over the past year</h3>
          <p className="text-[12.5px] text-muted">Average share price change of listed companies, in Indian rupees{markets?.as_of ? `, to ${periodText(markets.as_of, "M")}` : ""}. Past moves say nothing certain about the future.</p>
          {!markets ? <p className="mt-2 text-muted">Loading…</p> : (
            <div className="mt-2 grid gap-3 text-[13.5px]">
              {([["Rose most", markets.best], ["Rose least or fell", markets.worst]] as const).map(([title, list]) => (
                <div key={title} className="min-w-0">
                  <h4 className="text-[12px] font-semibold text-muted">{title}</h4>
                  <ul className="mt-1 grid gap-1">{list.map((m) => (
                    <li key={m.iso3} className="flex items-baseline justify-between gap-3 border-b border-line pb-1">
                      <button onClick={() => onOpenMarket(m.iso3)} className="truncate text-left text-brand hover:underline">{names.get(m.iso3) ?? m.iso3}</button>
                      <span className="num shrink-0 whitespace-nowrap">{m.value >= 0 ? "▲ +" : "▼ −"}{Math.abs(m.value * 100).toFixed(0)}%</span>
                    </li>
                  ))}</ul>
                </div>
              ))}
            </div>
          )}
          <button onClick={() => onStart({ kind: "map" })} className="mt-3 text-[13px] text-brand hover:underline">See every market and sector on the world map →</button>
        </section>
      </div>

      <section className="rounded-lg border border-line bg-surface p-4">
        <h3 className="font-serif text-lg">Countries</h3>
        <div className="mt-2 flex flex-wrap gap-2">
          {meta.countries.slice(0, 16).map((c) => (
            <button key={c.iso3} onClick={() => onOpenCountry(c.iso3)} className="min-h-6 rounded-full border border-line px-3 py-1 text-[13.5px] hover:border-brand hover:bg-surface-2">{c.name}</button>
          ))}
          <button onClick={() => onOpenCountry("")} className="min-h-6 rounded-full px-3 py-1 text-[13.5px] text-brand hover:underline">All {meta.countries.length} countries →</button>
        </div>
      </section>
    </div>
  );
}
