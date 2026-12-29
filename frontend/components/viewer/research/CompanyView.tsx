"use client";

import { useMemo, useState } from "react";
import LineChart, { type Line } from "../LineChart";
import { getDigest, getDossier, getPrices, searchFilings, type Digest, type DocHit, type Prices } from "@/lib/research";
import type { Pt } from "@/lib/stats";
import { Button, CompanySearch, field, Section, State, useLoad } from "./parts";

const pts = (dates: string[], v: (number | null)[]): Pt[] =>
  dates.flatMap((d, i) => (v[i] == null ? [] : [{ t: Date.parse(`${d}T00:00:00Z`), v: v[i] as number }]));

function PriceChart({ p }: { p: Prices }) {
  const lines = useMemo<Line[]>(() => [
    { code: "close", label: "Close", slot: 0, pts: pts(p.dates, p.close) },
    { code: "sma50", label: "50-day average", slot: 1, pts: pts(p.dates, p.sma50) },
    { code: "sma200", label: "200-day average", slot: 2, pts: pts(p.dates, p.sma200) },
  ].filter((l) => l.pts.length > 0), [p]);
  return (
    <figure className="my-4">
      <LineChart lines={lines} log={false} unit="Rs, adjusted for splits and bonuses" />
      <figcaption className="text-[11.5px] text-muted">Daily close in rupees, adjusted for splits, bonuses and demergers, two years. NSE.</figcaption>
    </figure>
  );
}

const DOCS = [["concall_transcript", "Latest earnings call"], ["annual_report", "Latest annual report"], ["concall_ppt", "Latest presentation"]] as const;

function Digests({ symbol }: { symbol: string }) {
  const [got, setGot] = useState<Digest | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const run = (doc: string) => {
    setBusy(doc);
    setError(null);
    getDigest(symbol, doc).then(setGot).catch((e: Error) => { setGot(null); setError(e.message); }).finally(() => setBusy(null));
  };
  return (
    <section className="my-5 border-t border-line pt-4">
      <h2 className="font-serif text-xl">Summarise a filing</h2>
      <p className="text-[13px] text-muted">The key sentences of the whole document, then of each part, word for word.</p>
      <div className="mt-2 flex flex-wrap gap-2">
        {DOCS.map(([k, label]) => <Button key={k} type="button" disabled={busy !== null} onClick={() => run(k)}>{busy === k ? "Reading…" : label}</Button>)}
      </div>
      {error && <p role="alert" className="mt-2 text-[13px] text-bad">{error}</p>}
      {got && (
        <div className="mt-3 grid max-w-[85ch] gap-2 text-[13.5px]" aria-live="polite">
          <h3 className="font-semibold">{got.label}</h3>
          <p>{got.text}</p>
          {got.parts.map((p) => <details key={p.pages} className="border-l-2 border-line pl-3"><summary className="cursor-pointer text-muted">{p.pages}</summary><p className="mt-1">{p.text}</p></details>)}
        </div>
      )}
    </section>
  );
}

function Filings({ symbol }: { symbol: string }) {
  const [q, setQ] = useState("");
  const [got, setGot] = useState<{ q: string; hits: DocHit[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = (text: string) => {
    if (text.trim().length < 2) return;
    setBusy(true);
    setError(null);
    searchFilings(symbol, text.trim()).then((r) => setGot({ q: text.trim(), hits: r.hits })).catch((e: Error) => setError(e.message)).finally(() => setBusy(false));
  };
  return (
    <section className="my-5 border-t border-line pt-4">
      <h2 className="font-serif text-xl">Search its filings</h2>
      <p className="text-[13px] text-muted">Annual reports, earnings calls and investor presentations, word for word with the page. The first search for a company takes a few seconds.</p>
      <form className="mt-2 flex max-w-xl gap-2" onSubmit={(e) => { e.preventDefault(); run(q); }}>
        <input value={q} onChange={(e) => setQ(e.target.value)} aria-label="What to look for" placeholder="e.g. capacity expansion, attrition, order book" className={`${field} min-w-0 flex-1`} />
        <Button disabled={busy || q.trim().length < 2}>{busy ? "Searching…" : "Search"}</Button>
      </form>
      {error && <p role="alert" className="mt-2 text-[13px] text-bad">{error}</p>}
      {got && (
        <div className="mt-3 grid max-w-[85ch] gap-3" aria-live="polite">
          {got.hits.length === 0 && <p className="text-[13.5px] text-muted">Nothing found for “{got.q}”.</p>}
          {got.hits.map((h, i) => (
            <blockquote key={i} className="border-l-2 border-line pl-3 text-[13.5px]">
              <p className="whitespace-pre-line">{h.text}</p>
              <footer className="mt-0.5 text-[12px] text-muted">{[h.cite, h.heading, h.date].filter(Boolean).join(" · ")}</footer>
            </blockquote>
          ))}
        </div>
      )}
    </section>
  );
}

export default function CompanyView({ symbol, onSymbol }: { symbol: string | null; onSymbol: (s: string) => void }) {
  const search = <CompanySearch onPick={(h) => onSymbol(h.symbol)} />;
  if (!symbol) return (
    <div>
      <h1 className="font-serif text-2xl">Company</h1>
      <p className="mb-3 mt-1 max-w-[70ch] text-[14px] text-muted">One page for each listed company: verdict, accounts, valuation, competitors, price, ownership, what management said and what is missing.</p>
      {search}
    </div>
  );
  return <Loaded key={symbol} symbol={symbol} search={search} onSymbol={onSymbol} />;
}

function Loaded({ symbol, search, onSymbol }: { symbol: string; search: React.ReactNode; onSymbol: (s: string) => void }) {
  const { data: d, error } = useLoad(`company ${symbol}`, () => getDossier(symbol));
  const { data: p } = useLoad(`prices ${symbol}`, () => getPrices(symbol));
  if (!d) return <div>{search}<State error={error} what={`everything on ${symbol}`} /></div>;
  const [first, second, ...rest] = d.sections;
  const jump = (name: string) => document.getElementById(`s-${name}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
  return (
    <div className="grid gap-6 lg:grid-cols-[190px_minmax(0,1fr)]">
      <nav aria-label="Sections" className="hidden self-start text-[13px] lg:sticky lg:top-20 lg:grid lg:gap-0.5">
        {d.sections.map((s) => <button key={s.name} onClick={() => jump(s.name)} className="min-h-6 rounded px-2 py-1 text-left text-muted hover:bg-surface-2 hover:text-ink">{s.title}</button>)}
      </nav>
      <div className="min-w-0">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="font-serif text-2xl">{d.name}</h1>
            <p className="text-[13px] text-muted"><span className="font-mono">{d.symbol}</span> · prices to {d.as_of}</p>
          </div>
          {search}
        </div>
        {p && <PriceChart p={p} />}
        {[first, second].filter(Boolean).map((s) => <Section key={s.name} s={s} onSymbol={onSymbol} />)}
        <Digests key={d.symbol} symbol={d.symbol} />
        <Filings symbol={d.symbol} />
        {rest.map((s) => <Section key={s.name} s={s} onSymbol={onSymbol} />)}
      </div>
    </div>
  );
}
