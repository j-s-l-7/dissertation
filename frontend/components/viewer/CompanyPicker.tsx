"use client";

import { useEffect, useState } from "react";
import { getCompanies } from "@/lib/api";
import type { Company, SeriesMeta } from "@/lib/types";

/** A company as a chartable series (adjusted close = price plus dividends, so it is compared like an ETF). */
export function companyAsSeries(c: Company): SeriesMeta {
  return {
    code: `EQ:${c.symbol}`, country_iso3: c.iso3, layer: "equity", name: `${c.name ?? c.symbol} (${c.symbol})`,
    source: "yahoo", source_code: c.symbol, unit: c.currency, currency: c.currency, freq: "D", kind: "etf_total_return",
    licence: "Yahoo Finance: personal research use only", n_obs: c.n_days ?? 0, first_date: c.first_year ? `${c.first_year}-01-01` : null,
    last_date: c.last_date, non_positive: 0, max_gap_days: null, retrieved_at: "", stage: 9, domain: "Companies",
    category: c.sector, subcategory: c.industry, instrument: "Company (adjusted close)", region: "", sub_region: "", coverage: "", income: "",
    licence_class: "Personal use only (Yahoo)",
  };
}

/** Search companies by name or symbol and add one to the comparison chart. */
export default function CompanyPicker({ onAdd, disabled }: { onAdd: (c: Company) => void; disabled: boolean }) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<{ q: string; rows: Company[] } | null>(null);

  useEffect(() => {
    const needle = q.trim();
    if (needle.length < 2) return;
    let live = true;
    const t = setTimeout(() => {
      getCompanies({ q: [needle] }, "market_cap_usd", true, 8, 0)
        .then((r) => live && setHits({ q: needle, rows: r.rows }))
        .catch(() => live && setHits({ q: needle, rows: [] }));
    }, 250);
    return () => { live = false; clearTimeout(t); };
  }, [q]);
  const rows = hits && hits.q === q.trim() ? hits.rows : [];

  return (
    <div className="grid gap-1 border-t border-line pt-2">
      <span className="text-[11px] font-semibold uppercase tracking-wide text-muted">Add a company</span>
      <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name or symbol, e.g. Nestle"
        className="rounded-md border border-line bg-surface px-2 py-1.5 text-[13px]" />
      {q.trim().length >= 2 && (
        <ul className="max-h-60 overflow-auto">
          {rows.length === 0 && <li className="px-1.5 py-1 text-[12px] text-muted">No match yet.</li>}
          {rows.map((c) => (
            <li key={c.symbol}>
              <button disabled={disabled || !c.has_prices} onClick={() => { onAdd(c); setQ(""); }}
                className="grid w-full grid-cols-[1fr_auto] gap-2 rounded-md px-1.5 py-1 text-left text-[12.5px] hover:bg-surface-2 disabled:opacity-50"
                title={c.has_prices ? "Add to the chart" : "Prices not fetched yet"}>
                <span className="truncate">{c.name ?? c.symbol} <span className="font-mono text-[11px] text-muted">{c.symbol}</span></span>
                <span className="text-[11px] text-muted">{c.iso3}{c.listing_type === "secondary" ? " · secondary" : ""}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
