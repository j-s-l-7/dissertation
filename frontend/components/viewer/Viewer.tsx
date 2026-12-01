"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { getMeta } from "@/lib/api";
import type { Meta } from "@/lib/types";
import { Logo } from "@/components/Logo";
import Companies from "./Companies";
import Explore, { type Pick } from "./Explore";
import CountryProfile from "./CountryProfile";
import QualityTable from "./QualityTable";
import { AccessTag } from "./AccessTag";

type Tab = "explore" | "companies" | "profile" | "quality";
const DEFAULT_PICKS: Pick[] = [
  { code: "USA.IDX.SPX", slot: 0 },
  { code: "IND.IDX.NIFTY", slot: 1 },
];

export default function Viewer() {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [country, setCountry] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("explore");
  const [picks, setPicks] = useState<Pick[]>(DEFAULT_PICKS);

  useEffect(() => {
    getMeta().then(setMeta).catch((e: Error) => setError(e.message));
  }, []);

  /** Add or remove a series. A series keeps its colour slot while selected (colour follows the entity). */
  const toggle = useCallback((code: string) => {
    setPicks((cur) => {
      if (cur.some((p) => p.code === code)) return cur.filter((p) => p.code !== code);
      if (cur.length >= 8) return cur;
      const used = new Set(cur.map((p) => p.slot));
      const slot = [0, 1, 2, 3, 4, 5, 6, 7].find((s) => !used.has(s))!;
      return [...cur, { code, slot }];
    });
  }, []);

  const summary = useMemo(() => {
    if (!meta) return "";
    const obs = meta.series.reduce((a, s) => a + (s.n_obs || 0), 0);
    return `${meta.series.length.toLocaleString("en-IN")} series · ${obs.toLocaleString("en-IN")} observations · ${meta.countries.length} ranked countries · stored locally`;
  }, [meta]);

  if (error)
    return (
      <div className="m-auto max-w-lg p-8 text-center">
        <h1 className="font-serif text-2xl">Can&apos;t reach the data API</h1>
        <p className="mt-2 text-muted">{error}</p>
        <p className="mt-4 rounded-lg bg-surface-2 p-3 text-left font-mono text-[12.5px]">
          cd dissertation<br />../venv/bin/python -m country_data serve
        </p>
      </div>
    );
  if (!meta) return <div className="m-auto p-8 text-muted">Loading data catalogue…</div>;

  const selected = meta.countries.find((c) => c.iso3 === country) ?? meta.references.find((c) => c.iso3 === country);

  return (
    <div className="grid min-h-screen grid-cols-1 grid-rows-[auto_1fr] lg:grid-cols-[280px_1fr]">
      <header className="sticky top-0 z-10 col-span-full flex items-center justify-between border-b border-line bg-surface px-5 py-3">
        <div className="flex items-center gap-3 text-brand">
          <Logo />
          <div>
            <h1 className="font-serif text-xl leading-tight text-ink">Country data viewer</h1>
            <p className="text-[12.5px] text-muted">{summary}</p>
          </div>
        </div>
        <p className="hidden max-w-sm text-right text-[12px] text-muted md:block">
          Yahoo series are personal-use only. Do not publish raw data.
        </p>
      </header>

      <aside className="border-line bg-surface px-3 py-4 lg:sticky lg:top-[61px] lg:h-[calc(100vh-61px)] lg:overflow-auto lg:border-r">
        <h2 className="px-1 text-[13px] font-semibold">Priority countries</h2>
        <p className="px-1 text-[12px] text-muted">Ranked by GIFT City access and data speed. Click to filter.</p>
        <ul className="mt-2 space-y-0.5">
          <li>
            <button onClick={() => setCountry(null)}
              className={`w-full rounded-md px-2 py-1.5 text-left text-[13px] hover:bg-surface-2 ${country === null ? "bg-surface-2 font-semibold" : ""}`}>
              All countries
            </button>
          </li>
          {meta.countries.map((c) => (
            <li key={c.iso3}>
              <button onClick={() => setCountry(c.iso3)} title={c.routes.join("\n")}
                className={`grid w-full grid-cols-[20px_1fr_auto] items-center gap-2 rounded-md px-2 py-1.5 text-left text-[13px] hover:bg-surface-2 ${country === c.iso3 ? "bg-surface-2 font-semibold" : ""}`}>
                <span className="num text-right text-[12px] text-muted">{c.rank}</span>
                <span className="truncate">{c.name}</span>
                <AccessTag access={c.access} />
              </button>
            </li>
          ))}
          {meta.references.map((c) => (
            <li key={c.iso3}>
              <button onClick={() => setCountry(c.iso3)}
                className={`w-full rounded-md px-2 py-1.5 text-left text-[13px] text-muted hover:bg-surface-2 ${country === c.iso3 ? "bg-surface-2 font-semibold text-ink" : ""}`}>
                {c.name}
              </button>
            </li>
          ))}
        </ul>
      </aside>

      <main className="min-w-0 px-5 pb-10 pt-3">
        <nav className="mb-4 flex gap-1 border-b border-line" role="tablist">
          {(["explore", "companies", "profile", "quality"] as Tab[]).map((t) => (
            <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
              className={`-mb-px border-b-2 px-3 py-2 text-[13.5px] ${tab === t ? "border-brand font-semibold text-ink" : "border-transparent text-muted hover:text-ink"}`}>
              {t === "explore" ? "Explore series" : t === "companies" ? `Companies${selected ? ` · ${selected.name}` : ""}` : t === "profile" ? `Country profile${selected ? ` · ${selected.name}` : ""}` : "Data quality"}
            </button>
          ))}
        </nav>
        {tab === "explore" && <Explore meta={meta} country={country} picks={picks} toggle={toggle} onOpenCompanies={() => setTab("companies")} />}
        {tab === "companies" && <Companies key={country ?? "all"} meta={meta} country={country} />}
        {tab === "profile" && (
          <CountryProfile key={country ?? "none"} meta={meta} country={country}
            onPlot={(code) => { if (!picks.some((p) => p.code === code)) toggle(code); setTab("explore"); }} />
        )}
        {tab === "quality" && <QualityTable meta={meta} country={country} />}
      </main>
    </div>
  );
}
