"use client";

/** Countries: pick a country, then one long page about it. A summary in sentences, key numbers in plain words,
 *  then every stored series grouped by topic (a sticky bar jumps between topics), politics and geography text.
 *  Each row opens the series page. */
import { useEffect, useMemo, useState } from "react";
import { getProfile } from "@/lib/api";
import { changeText, countryNames, HEADLINES, headlineSeries, periodText, valueText } from "@/lib/glossary";
import type { Meta, Profile, ProfileRow, SeriesMeta } from "@/lib/types";
import type { Focus } from "@/lib/focus";
import { AccessTag } from "./AccessTag";
import Term from "./Term";

const DOMAIN_ORDER = ["Macroeconomy", "Interest rates and credit", "Currencies", "Equity markets", "Commodities", "Politics and governance", "Geography"];
const DOMAIN_LABEL: Record<string, string> = {
  Macroeconomy: "Economy", "Interest rates and credit": "Rates and credit", Currencies: "Currency",
  "Equity markets": "Stock market", Commodities: "Commodities", "Politics and governance": "Politics (numbers)", Geography: "Land and people",
};
const slug = (s: string) => s.toLowerCase().replace(/[^a-z]+/g, "-");

function Picker({ meta, onSelect }: { meta: Meta; onSelect: (iso3: string) => void }) {
  const [q, setQ] = useState("");
  const needle = q.trim().toLowerCase();
  const hit = (name: string, iso3: string) => !needle || name.toLowerCase().includes(needle) || iso3.toLowerCase() === needle;
  const names = countryNames(meta);
  // India (the home market, a reference entry) first, then the top-ranked markets
  const top = [...meta.references.filter((r) => r.iso3 === "IND").map((r) => ({ iso3: r.iso3, name: names.get(r.iso3) ?? r.name, access: "" })),
    ...meta.countries.filter((c) => c.rank <= 12)].filter((c) => hit(c.name, c.iso3));
  const rest = [...meta.countries.filter((c) => c.rank > 12), ...meta.references.filter((r) => r.iso3 !== "IND")]
    .map((c) => ({ iso3: c.iso3, name: names.get(c.iso3) ?? c.name }))
    .filter((c) => hit(c.name, c.iso3)).sort((a, b) => a.name.localeCompare(b.name));
  return (
    <section className="ra-fade-in rounded-lg border border-line bg-surface p-5">
      <h2 className="font-serif text-2xl">Countries</h2>
      <p className="mt-1 text-[14px] text-muted">Pick a country to see its economy, interest rates, currency and stock market on one page.</p>
      <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Type a country name" autoFocus
        aria-label="Find a country" className="mt-3 w-full max-w-md rounded-md border border-line bg-surface px-3 py-2 text-[14px]" />
      {top.length > 0 && (
        <>
          <h3 className="mt-5 text-[13px] font-semibold">Most relevant for investing from GIFT City</h3>
          <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6">
            {top.map((c) => (
              <button key={c.iso3} onClick={() => onSelect(c.iso3)}
                className="flex min-h-11 items-center justify-between gap-2 rounded-md border border-line px-3 py-2 text-left text-[14px] hover:border-brand hover:bg-surface-2">
                <span>{c.name}</span>{c.access && <AccessTag access={c.access} />}
              </button>
            ))}
          </div>
        </>
      )}
      <h3 className="mt-5 text-[13px] font-semibold">All countries, A to Z</h3>
      <ul className="mt-2 columns-2 gap-4 text-[13.5px] sm:columns-3 lg:columns-5">
        {rest.map((c) => (
          <li key={c.iso3}><button onClick={() => onSelect(c.iso3)} className="min-h-6 py-0.5 text-left hover:text-brand hover:underline">{c.name}</button></li>
        ))}
      </ul>
      {top.length + rest.length === 0 && <p className="mt-2 text-muted">No country matches &ldquo;{q}&rdquo;.</p>}
    </section>
  );
}

type Row = ProfileRow & { s: SeriesMeta | undefined };

function SeriesTable({ rows, onOpen, onAsk }: { rows: Row[]; onOpen: (code: string) => void; onAsk: (f: Focus) => void }) {
  return (
    <div className="overflow-auto">
      <table className="w-full min-w-[720px] table-fixed text-[13px]">
        <colgroup><col /><col className="w-28" /><col className="w-28" /><col className="w-36" /><col className="w-24" /><col className="w-14" /></colgroup>
        <thead className="text-left text-[12px] text-muted">
          <tr className="border-b border-line">
            <th className="py-1.5 pr-3 font-semibold">Indicator</th>
            <th className="pr-3 text-right font-semibold">Latest</th>
            <th className="pr-3 text-right font-semibold">A year earlier</th>
            <th className="pr-3 font-semibold">Change</th>
            <th className="pr-3 font-semibold">Period</th>
            <th className="font-semibold"><span className="sr-only">Ask</span></th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const ch = changeText(r.last, r.year_ago, r.unit);
            return (
              <tr key={r.code} className="border-b border-line hover:bg-surface-2">
                <td className="py-1.5 pr-3">
                  <button onClick={() => onOpen(r.code)} className="text-left hover:text-brand hover:underline">{r.name}</button>
                </td>
                <td className="num whitespace-nowrap pr-3 text-right font-semibold">{valueText(r.last, r.unit)}</td>
                <td className="num whitespace-nowrap pr-3 text-right text-muted">{valueText(r.year_ago, r.unit)}</td>
                <td className="whitespace-nowrap pr-3">{ch ? <span>{ch.dir === "up" ? "▲" : ch.dir === "down" ? "▼" : "–"} {ch.text}</span> : <span className="text-muted">—</span>}</td>
                <td className="num whitespace-nowrap pr-3 text-muted">{periodText(r.last_date, r.s?.freq)}</td>
                <td><button onClick={() => onAsk({ kind: "series", id: r.code, label: `${r.name} (${r.code})` })}
                  className="min-h-6 rounded-full border border-line px-2 text-[11.5px] font-semibold text-brand hover:border-brand">Ask</button></td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export default function CountryProfile({ meta, country, onSelect, onOpenSeries, onOpenCompanies, onAsk }: {
  meta: Meta; country: string | null; onSelect: (iso3: string | null) => void; onOpenSeries: (code: string) => void;
  onOpenCompanies: (iso3: string) => void; onAsk: (f: Focus) => void;
}) {
  // keyed by country, so a late response for a previous country is never shown
  const [loaded, setLoaded] = useState<{ iso: string; profile?: Profile; error?: string } | null>(null);
  const [picked, setSnap] = useState<number | null>(null); // null = latest snapshot

  useEffect(() => {
    if (!country) return;
    let live = true;
    getProfile(country)
      .then((p) => live && setLoaded({ iso: country, profile: p }))
      .catch((e: Error) => live && setLoaded({ iso: country, error: e.message }));
    return () => { live = false; };
  }, [country]);

  const profile = loaded?.iso === country ? loaded.profile ?? null : null;
  const error = loaded?.iso === country ? loaded.error ?? null : null;
  const byCode = useMemo(() => new Map(meta.series.map((s) => [s.code, s])), [meta]);

  const rows: Row[] = useMemo(() => (profile?.series ?? []).map((r) => ({ ...r, s: byCode.get(r.code) })), [profile, byCode]);
  const rowOf = useMemo(() => new Map(rows.map((r) => [r.code, r])), [rows]);

  const headlines = useMemo(() => {
    if (!country) return [];
    return HEADLINES.map((h) => {
      const s = headlineSeries(h, country, meta.series);
      const r = s ? rowOf.get(s.code) : undefined;
      return r ? { h, r } : null;
    }).filter((x): x is { h: (typeof HEADLINES)[number]; r: Row } => !!x);
  }, [country, meta, rowOf]);

  const sections = useMemo(() => {
    const g = new Map<string, Map<string, Row[]>>();
    for (const r of rows) {
      const d = r.s?.domain ?? "Other";
      const c = r.s?.category ?? "Other";
      if (!g.has(d)) g.set(d, new Map());
      g.get(d)!.set(c, [...(g.get(d)!.get(c) ?? []), r]);
    }
    const rank = (d: string) => (DOMAIN_ORDER.indexOf(d) + 1 || 99);
    return [...g.entries()].sort((a, b) => rank(a[0]) - rank(b[0]) || a[0].localeCompare(b[0]));
  }, [rows]);

  if (!country) return <Picker meta={meta} onSelect={onSelect} />;
  if (error) return <p className="text-bad">{error}</p>;
  if (!profile) return <p className="text-muted">Loading…</p>;

  const c = meta.countries.find((x) => x.iso3 === country);
  const name = countryNames(meta).get(country) ?? country;
  const snap = picked ?? Math.max(0, profile.politics.length - 1);
  const pol = profile.politics[snap];
  const geo = profile.geography[0];
  const gf = profile.geo_facts;

  const h = (k: string) => headlines.find((x) => x.h.key === k)?.r;
  const sentences: string[] = [];
  const infl = h("infl");
  if (infl?.last != null) {
    const before = infl.year_ago != null ? `, ${infl.year_ago > infl.last ? "down" : infl.year_ago < infl.last ? "up" : "unchanged"} from ${valueText(infl.year_ago, infl.unit)} a year before` : "";
    sentences.push(`Prices were ${valueText(infl.last, infl.unit)} higher than a year earlier in ${periodText(infl.last_date, infl.s?.freq)}${before}.`);
  }
  const pr = h("policy");
  if (pr?.last != null) sentences.push(`The central bank rate was ${valueText(pr.last, pr.unit)} in ${periodText(pr.last_date, pr.s?.freq)}.`);
  const gr = h("growth");
  if (gr?.last != null) sentences.push(`The economy ${gr.last >= 0 ? "grew" : "shrank"} ${valueText(Math.abs(gr.last), gr.unit)} in ${periodText(gr.last_date, gr.s?.freq)}.`);
  const ix = h("index");
  const ixCh = ix ? changeText(ix.last, ix.year_ago, ix.unit) : null;
  if (ix && ixCh) sentences.push(`The ${ix.name} was ${ixCh.text} over the past year.`);

  const anchors: [string, string][] = [["key", "Key numbers"], ...sections.map(([d]) => [slug(d), DOMAIN_LABEL[d] ?? d] as [string, string]),
    ["politics-text", "Politics and leaders"], ["geography-text", "Geography"]];
  const jump = (id: string) => document.getElementById(`sec-${id}`)?.scrollIntoView({ behavior: "smooth", block: "start" });

  return (
    <div className="ra-fade-in grid gap-4">
      <section className="rounded-lg border border-line bg-surface p-5">
        <div className="flex flex-wrap items-center gap-3">
          <button onClick={() => onSelect(null)} className="text-[13px] text-brand hover:underline">← All countries</button>
          <span className="flex-1" />
          <button onClick={() => onOpenCompanies(country)} className="min-h-6 rounded-md border border-line px-3 py-1.5 text-[13px] hover:bg-surface-2">Companies in {name} →</button>
          <button onClick={() => onAsk({ kind: "country", id: country, label: name })}
            className="min-h-6 rounded-md border border-line px-3 py-1.5 text-[13px] font-semibold text-brand hover:bg-surface-2">Ask about {name}</button>
        </div>
        <div className="mt-2 flex flex-wrap items-baseline gap-3">
          <h2 className="font-serif text-3xl">{name}</h2>
          {c && <AccessTag access={c.access} />}
        </div>
        {sentences.length > 0
          ? <p className="mt-3 max-w-3xl text-[15px] leading-relaxed">{sentences.join(" ")}</p>
          : <p className="mt-3 text-muted">Few headline numbers are stored for this country yet.</p>}
        {c && c.routes.length > 0 && (
          <details className="mt-3 text-[13px]">
            <summary className="cursor-pointer text-muted">How to invest here from GIFT City</summary>
            <ul className="mt-1 list-disc pl-5 text-muted">{c.routes.map((r) => <li key={r}>{r}</li>)}</ul>
          </details>
        )}
      </section>

      <nav aria-label="Sections of this page" className="sticky top-14 z-[5] -mx-1 flex gap-1 overflow-x-auto rounded-lg border border-line bg-surface/95 px-2 py-1.5 backdrop-blur">
        {anchors.map(([id, label]) => (
          <button key={id} onClick={() => jump(id)} className="min-h-6 whitespace-nowrap rounded-md px-2.5 py-1 text-[13px] text-muted hover:bg-surface-2 hover:text-ink">{label}</button>
        ))}
      </nav>

      <section id="sec-key" className="scroll-mt-28 rounded-lg border border-line bg-surface p-4">
        <h3 className="mb-1 font-serif text-lg">Key numbers</h3>
        <p className="mb-2 text-[12.5px] text-muted">Hover a name to see what it measures. Click it for the full history and source.</p>
        {headlines.length === 0 ? <p className="text-muted">No headline numbers stored for this country.</p> : (
          <div className="overflow-auto">
            <table className="w-full text-[13.5px]">
              <thead className="text-left text-[12px] text-muted">
                <tr className="border-b border-line">
                  <th className="py-1.5 pr-3 font-semibold">Topic</th><th className="pr-3 font-semibold">Indicator</th>
                  <th className="pr-3 text-right font-semibold">Latest</th><th className="pr-3 text-right font-semibold">A year earlier</th>
                  <th className="pr-3 font-semibold">Change</th><th className="font-semibold">Period</th>
                </tr>
              </thead>
              <tbody>
                {headlines.map(({ h: hl, r }) => {
                  const ch = changeText(r.last, r.year_ago, r.unit);
                  return (
                    <tr key={hl.key} className="border-b border-line hover:bg-surface-2">
                      <td className="py-2 pr-3 text-[12.5px] text-muted">{hl.theme}</td>
                      <td className="pr-3">
                        <button onClick={() => onOpenSeries(r.code)} title={hl.explain} className="text-left font-medium hover:text-brand hover:underline">{hl.label}</button>
                        {hl.term && <span className="ml-1.5 text-[12px] text-muted"><Term id={hl.term}>what is this?</Term></span>}
                      </td>
                      <td className="num whitespace-nowrap pr-3 text-right font-semibold">{valueText(r.last, r.unit)}</td>
                      <td className="num whitespace-nowrap pr-3 text-right text-muted">{valueText(r.year_ago, r.unit)}</td>
                      <td className="whitespace-nowrap pr-3">{ch ? `${ch.dir === "up" ? "▲" : ch.dir === "down" ? "▼" : "–"} ${ch.text}` : <span className="text-muted">—</span>}</td>
                      <td className="num whitespace-nowrap text-muted">{periodText(r.last_date, r.s?.freq)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {sections.map(([domain, cats]) => (
        <section key={domain} id={`sec-${slug(domain)}`} className="scroll-mt-28 rounded-lg border border-line bg-surface p-4">
          <h3 className="mb-2 font-serif text-lg">{DOMAIN_LABEL[domain] ?? domain}</h3>
          <div className="grid gap-4">
            {[...cats.entries()].sort((a, b) => a[0].localeCompare(b[0])).map(([cat, rs]) => (
              <div key={cat}>
                <h4 className="mb-1 text-[13px] font-semibold text-muted">{cat}</h4>
                <SeriesTable rows={rs} onOpen={onOpenSeries} onAsk={onAsk} />
              </div>
            ))}
          </div>
        </section>
      ))}

      <section id="sec-politics-text" className="scroll-mt-28 grid gap-4 xl:grid-cols-2">
        <div className="rounded-lg border border-line bg-surface p-4">
          <h3 className="mb-2 font-serif text-lg">Politics over time</h3>
          {pol ? (
            <>
              <div className="mb-2 flex flex-wrap items-center gap-2 text-[13px]">
                <label className="text-muted" htmlFor="asof">As it read on</label>
                <select id="asof" value={snap} onChange={(e) => setSnap(+e.target.value)} className="rounded-md border border-line bg-surface px-2 py-1">
                  {profile.politics.map((p, i) => <option key={p.revid} value={i}>{p.asof}</option>)}
                </select>
                <a href={pol.url} target="_blank" rel="noreferrer" className="text-brand underline">{pol.title}</a>
              </div>
              <p className="max-h-[420px] overflow-auto whitespace-pre-wrap text-[14px] leading-relaxed">{pol.text}</p>
              <p className="mt-2 text-[12px] text-muted">Wikipedia&apos;s opening section as it stood on that date (CC BY-SA 4.0), so nothing written later leaks in.</p>
            </>
          ) : <p className="text-muted">No politics text stored for this country yet.</p>}
        </div>
        <div className="rounded-lg border border-line bg-surface p-4">
          <h3 className="mb-2 font-serif text-lg">Leaders now</h3>
          {profile.leaders.length ? (
            <table className="w-full text-[13px]">
              <tbody>
                {profile.leaders.slice(0, 14).map((l, i) => (
                  <tr key={i} className="border-b border-line"><td className="py-1 pr-3 text-muted">{l.title}</td><td className="py-1">{l.person}</td></tr>
                ))}
              </tbody>
            </table>
          ) : <p className="text-muted">No leader list for this country (the CIA list covers foreign governments only).</p>}
          <p className="mt-2 text-[12px] text-muted">CIA World Leaders (public domain){profile.leaders[0]?.cia_updated ? `, updated ${profile.leaders[0].cia_updated}` : ""}. Current names only.</p>
        </div>
      </section>

      <section id="sec-geography-text" className="scroll-mt-28 rounded-lg border border-line bg-surface p-4">
        <h3 className="mb-2 font-serif text-lg">Geography</h3>
        {gf && (
          <dl className="mb-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-[13px] sm:grid-cols-[auto_1fr_auto_1fr]">
            <dt className="text-muted">Capital</dt><dd>{gf.capital ?? "—"}</dd>
            <dt className="text-muted">Distance from New Delhi</dt><dd className="num">{gf.km_to_new_delhi.toLocaleString("en-IN")} km</dd>
            <dt className="text-muted">Landlocked</dt><dd>{gf.landlocked ? "Yes" : "No"}</dd>
          </dl>
        )}
        {geo ? (
          <>
            <p className="max-h-[360px] overflow-auto whitespace-pre-wrap text-[14px] leading-relaxed">{geo.text}</p>
            <p className="mt-2 text-[12px] text-muted"><a href={geo.url} target="_blank" rel="noreferrer" className="text-brand underline">{geo.title}</a> on Wikipedia, {geo.rev_timestamp.slice(0, 10)} (CC BY-SA 4.0). Capital and distance from Wikidata (CC0).</p>
          </>
        ) : <p className="text-muted">No geography text stored yet.</p>}
      </section>
    </div>
  );
}
