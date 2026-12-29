"use client";

import { useEffect, useState, type ReactNode } from "react";
import { findCompanies, type Check, type Hit, type SectionData, type TableData } from "@/lib/research";

/** Load one thing from the research API; `key` changes when it must be loaded again. */
export function useLoad<T>(key: string, load: () => Promise<T>): { data: T | null; error: string | null } {
  const [got, setGot] = useState<{ key: string; data: T | null; error: string | null }>({ key: "", data: null, error: null });
  useEffect(() => {
    let live = true;
    load().then((data) => live && setGot({ key, data, error: null })).catch((e: Error) => live && setGot({ key, data: null, error: e.message }));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `key` names everything `load` depends on
  }, [key]);
  return got.key === key ? got : { data: null, error: null };
}

export function State({ error, what }: { error: string | null; what: string }) {
  if (!error) return <p role="status" className="py-8 text-muted">Loading {what}…</p>;
  return <p role="alert" className="my-4 rounded-md bg-surface-2 px-3 py-2 text-[13.5px] text-bad">{error}</p>;
}

export function DataTable({ t, onSymbol }: { t: TableData; onSymbol?: (s: string) => void }) {
  const sym = onSymbol ? t.columns.findIndex((c) => c.label === "Symbol") : -1;
  return (
    <figure className="my-4 min-w-0">
      <figcaption className={t.name.startsWith("list-") ? "sr-only" : "mb-1 text-[13px] font-semibold"}>{t.title}</figcaption>
      <div className="overflow-x-auto rounded-md border border-line bg-surface" tabIndex={0} role="group" aria-label={`${t.title}, table`}>
        <table className="w-full text-[13px]">
          <thead>
            <tr className="border-b border-line bg-surface-2 text-muted">
              {t.columns.map((c, i) => <th key={i} scope="col" className={`px-2.5 py-1.5 align-bottom font-semibold ${c.number ? "text-right" : "text-left"}`}>{c.label}</th>)}
            </tr>
          </thead>
          <tbody>
            {t.rows.map((r, k) => (
              <tr key={k} className="border-b border-line last:border-b-0 hover:bg-surface-2">
                {r.map((c, i) => (
                  <td key={i} className={`px-2.5 py-1.5 align-top ${t.columns[i]?.number ? "num whitespace-nowrap text-right" : `text-left ${c.length <= 14 ? "whitespace-nowrap" : ""}`}`}>
                    {i === sym && c ? <button onClick={() => onSymbol?.(c)} className="font-semibold text-brand hover:underline">{c}</button> : c || <span className="text-muted">–</span>}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {(t.source || t.note) && <p className="mt-1 text-[11.5px] text-muted">{[t.source, t.as_of && `as of ${t.as_of}`, t.note].filter(Boolean).join("; ")}</p>}
    </figure>
  );
}

const MARK: Record<Check["status"], [string, string, string]> = {
  good: ["+", "text-brand", "In favour"], bad: ["−", "text-bad", "Against"], neutral: ["·", "text-muted", "Neutral"],
};

export function Checks({ checks }: { checks: Check[] }) {
  if (!checks.length) return null;
  const order = { bad: 1, good: 0, neutral: 2 };
  return (
    <ul className="my-3 grid gap-1.5 text-[13.5px]">
      {[...checks].sort((a, b) => order[a.status] - order[b.status] || b.weight - a.weight).map((c, i) => {
        const [sign, colour, word] = MARK[c.status];
        return (
          <li key={i} className="grid grid-cols-[1.1rem_1fr] gap-1">
            <span className={`text-center font-bold ${colour}`} title={word}><span aria-hidden>{sign}</span><span className="sr-only">{word}: </span></span>
            <span><strong className="font-semibold">{c.label}</strong>{c.text && <span className="text-muted">: {c.text}</span>}</span>
          </li>
        );
      })}
    </ul>
  );
}

/** One section of a research page: findings first, then tables, quotes, and every stored figure behind them. */
export function Section({ s, onSymbol, heading = true }: { s: SectionData; onSymbol?: (s: string) => void; heading?: boolean }) {
  return (
    <section id={`s-${s.name}`} className="scroll-mt-20 border-t border-line pt-4">
      {heading && <h2 className="font-serif text-xl">{s.title}</h2>}
      {s.lines.length > 0 && <ul className="my-2 grid max-w-[80ch] list-disc gap-1 pl-5 text-[14px]">{s.lines.map((l, i) => <li key={i}>{l}</li>)}</ul>}
      <Checks checks={s.checks} />
      {s.tables.map((t, i) => <DataTable key={i} t={t} onSymbol={onSymbol} />)}
      {s.quotes.length > 0 && (
        <div className="my-3 grid max-w-[80ch] gap-3">
          {s.quotes.map((q, i) => (
            <blockquote key={i} className="border-l-2 border-line pl-3 text-[13.5px]">
              <p>“{q.text}”</p>
              <footer className="mt-0.5 text-[12px] text-muted">{[q.speaker, q.cite, q.topic].filter(Boolean).join(" · ")}</footer>
            </blockquote>
          ))}
        </div>
      )}
      {(s.facts.length > 0 || s.gaps.length > 0) && (
        <details className="my-3 text-[13px]">
          <summary className="min-h-6 cursor-pointer text-muted hover:text-ink">
            {s.facts.length} stored figures{s.gaps.length > 0 && `, ${s.gaps.length} not available`}
          </summary>
          {s.facts.length > 0 && (
            <div className="mt-2 overflow-x-auto" tabIndex={0} role="group" aria-label={`${s.title}, stored figures`}>
              <table className="w-full text-[12.5px]">
                <thead><tr className="border-b border-line text-left text-muted"><th scope="col" className="py-1 pr-3">Figure</th><th scope="col" className="py-1 pr-3 text-right">Value</th><th scope="col" className="py-1 pr-3">As of</th><th scope="col" className="py-1">Source</th></tr></thead>
                <tbody>
                  {s.facts.map((f) => (
                    <tr key={f.key} className="border-b border-line align-top">
                      <td className="py-1 pr-3">{f.label}{f.note && <span className="text-muted"> ({f.note})</span>}</td>
                      <td className="num whitespace-nowrap py-1 pr-3 text-right">{f.value}</td>
                      <td className="whitespace-nowrap py-1 pr-3 text-muted">{f.as_of}</td>
                      <td className="py-1 text-muted">{f.source}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {s.gaps.length > 0 && <ul className="mt-2 list-disc pl-5 text-muted">{s.gaps.map((g, i) => <li key={i}>{g.label}: {g.reason}</li>)}</ul>}
        </details>
      )}
    </section>
  );
}

/** Find a listed company by name or symbol. */
export function CompanySearch({ onPick, label = "Find a company" }: { onPick: (h: Hit) => void; label?: string }) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<{ q: string; rows: Hit[] } | null>(null);
  useEffect(() => {
    const needle = q.trim();
    if (needle.length < 2) return;
    let live = true;
    const t = setTimeout(() => findCompanies(needle).then((rows) => live && setHits({ q: needle, rows })).catch(() => live && setHits({ q: needle, rows: [] })), 200);
    return () => { live = false; clearTimeout(t); };
  }, [q]);
  const open = q.trim().length >= 2 && hits?.q === q.trim();
  const pick = (h: Hit) => { setQ(""); setHits(null); onPick(h); };
  return (
    <form className="relative w-full max-w-md" onSubmit={(e) => { e.preventDefault(); if (open && hits.rows[0]) pick(hits.rows[0]); }}>
      <input type="search" value={q} onChange={(e) => setQ(e.target.value)} aria-label={label} placeholder={`${label}: name or symbol`}
        onKeyDown={(e) => { if (e.key === "Escape") setQ(""); }}
        className="w-full rounded-md border border-line bg-surface px-3 py-2 text-[14px]" />
      {open && (
        <ul className="absolute inset-x-0 top-full z-10 mt-1 max-h-80 overflow-auto rounded-md border border-line bg-surface shadow-lg">
          {hits.rows.length === 0 && <li className="px-3 py-2 text-[13px] text-muted">No listed company matches.</li>}
          {hits.rows.map((h) => (
            <li key={h.company_id}>
              <button type="button" onClick={() => pick(h)} className="grid w-full grid-cols-[1fr_auto] gap-3 px-3 py-1.5 text-left text-[13.5px] hover:bg-surface-2">
                <span className="truncate">{h.name}</span><span className="font-mono text-[12px] text-muted">{h.symbol}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </form>
  );
}

export const Button = ({ children, ...p }: { children: ReactNode } & React.ButtonHTMLAttributes<HTMLButtonElement>) => (
  <button {...p} className="min-h-8 rounded-md bg-brand px-3 py-1.5 text-[13px] font-semibold text-brand-ink hover:opacity-90 disabled:opacity-40">{children}</button>
);
export const field = "rounded-md border border-line bg-surface px-2 py-1.5 text-[13px]";
