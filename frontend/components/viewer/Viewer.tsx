"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { getMeta } from "@/lib/api";
import type { Company, Meta, SeriesMeta } from "@/lib/types";
import { Logo } from "@/components/Logo";
import Companies from "./Companies";
import { companyAsSeries } from "./CompanyPicker";
import Coverage from "./Coverage";
import Completion from "./Completion";
import Markets from "./Markets";
import Scorecard from "./Scorecard";
import Models from "./Models";
import Explore, { type Pick } from "./Explore";
import CountryProfile from "./CountryProfile";
import QualityTable from "./QualityTable";
import { AccessTag } from "./AccessTag";
import ChatPanel from "./ChatPanel";
import type { Focus } from "@/lib/focus";

// Tabs by what you do: compare anything, screen companies, see markets, read a country, check coverage/quality.
type Tab = "compare" | "screen" | "markets" | "scorecard" | "models" | "profile" | "coverage" | "completion" | "quality";
const TAB_LABEL: Record<Tab, string> = {
  compare: "Compare", screen: "Screen companies", markets: "Markets", scorecard: "Country scorecard", models: "Models",
  profile: "Country profile", coverage: "Coverage", completion: "Completion", quality: "Data quality",
};
const DEFAULT_PICKS: Pick[] = [
  { code: "USA.IDX.SPX", slot: 0 },
  { code: "IND.IDX.NIFTY", slot: 1 },
];

export default function Viewer() {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [country, setCountry] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("compare");
  const [picks, setPicks] = useState<Pick[]>(DEFAULT_PICKS);
  const [eqMeta, setEqMeta] = useState<Record<string, SeriesMeta>>({});
  const [chatOpen, setChatOpen] = useState(false);
  const [focus, setFocus] = useState<Focus | null>(null);
  const ask = useCallback((f: Focus) => { setFocus(f); setChatOpen(true); }, []);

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

  /** Put a company on the Compare chart (kept selected if it already is). */
  const addCompany = useCallback((c: Company) => {
    const s = companyAsSeries(c);
    setEqMeta((cur) => ({ ...cur, [s.code]: s }));
    setPicks((cur) => {
      if (cur.some((p) => p.code === s.code) || cur.length >= 8) return cur;
      const used = new Set(cur.map((p) => p.slot));
      return [...cur, { code: s.code, slot: [0, 1, 2, 3, 4, 5, 6, 7].find((x) => !used.has(x))! }];
    });
  }, []);
  const openScreen = useCallback((iso3: string) => { setCountry(iso3); setTab("screen"); }, []);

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
        <div className="flex items-center gap-4">
          <p className="hidden max-w-sm text-right text-[12px] text-muted xl:block">
            Yahoo series are personal-use only. Do not publish raw data.
          </p>
          <button onClick={() => setChatOpen((o) => !o)} aria-expanded={chatOpen}
            className="rounded-md bg-brand px-3 py-1.5 text-[13px] font-semibold text-brand-ink hover:opacity-90">
            Ask the data
          </button>
        </div>
      </header>
      <ChatPanel open={chatOpen} onClose={() => setChatOpen(false)} focus={focus} setFocus={setFocus}
        context={{ tab, country, codes: tab === "compare" ? picks.map((p) => p.code) : undefined }} />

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
          {(Object.keys(TAB_LABEL) as Tab[]).map((t) => (
            <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
              className={`-mb-px border-b-2 px-3 py-2 text-[13.5px] ${tab === t ? "border-brand font-semibold text-ink" : "border-transparent text-muted hover:text-ink"}`}>
              {TAB_LABEL[t]}{(t === "screen" || t === "profile") && selected ? ` · ${selected.name}` : ""}
            </button>
          ))}
        </nav>
        {tab === "compare" && <Explore meta={meta} country={country} picks={picks} toggle={toggle} onOpenCompanies={() => setTab("screen")} extra={eqMeta} onAddCompany={addCompany} onAsk={ask} />}
        {tab === "screen" && <Companies key={country ?? "all"} meta={meta} country={country} onCompare={(c) => { addCompany(c); setTab("compare"); }} onAsk={ask} />}
        {tab === "markets" && <Markets meta={meta} onOpenScreen={openScreen} onAsk={ask} />}
        {tab === "scorecard" && <Scorecard meta={meta} onOpenScreen={openScreen} onAsk={ask} />}
        {tab === "models" && <Models meta={meta} onAsk={ask} />}
        {tab === "coverage" && <Coverage meta={meta} onOpenScreen={openScreen} onAsk={ask} />}
        {tab === "completion" && <Completion meta={meta} />}
        {tab === "profile" && (
          <CountryProfile key={country ?? "none"} meta={meta} country={country} onAsk={ask}
            onPlot={(code) => { if (!picks.some((p) => p.code === code)) toggle(code); setTab("compare"); }} />
        )}
        {tab === "quality" && <QualityTable meta={meta} country={country} onAsk={ask} />}
      </main>
    </div>
  );
}
