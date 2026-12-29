"use client";

import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { getMeta, getOps, type Ops } from "@/lib/api";
import type { Company, Meta, SeriesMeta } from "@/lib/types";
import { HOME, parseHash, routeHash, type CompanyStart, type Route, type Tab } from "@/lib/nav";
import { countryNames } from "@/lib/glossary";
import { Logo } from "@/components/Logo";
import Companies from "./Companies";
import { companyAsSeries } from "./CompanyPicker";
import Markets from "./Markets";
import Scorecard from "./Scorecard";
import Models from "./Models";
import Explore, { type Pick } from "./Explore";
import CountryProfile from "./CountryProfile";
import DataSources from "./DataSources";
import Home, { type StartAction } from "./Home";
import Project from "./Project";
import Candidates from "./Candidates";
import ThemeToggle from "./ThemeToggle";
import SeriesPage from "./SeriesPage";
import Research from "./research/Research";
import ChatPanel, { ASSISTANT } from "./ChatPanel";
import type { Focus } from "@/lib/focus";

// Home, the project at a glance, and the places named by what people want to do; Data and sources sits in the footer
// and on every series page.
// Scorecard (unmaintained) and Models (paused) stay in the code and show only with ?research=1 in the address.
const MAIN: [Tab, string][] = [["home", "Home"], ["india", "India"], ["project", "Project"], ["candidates", "Candidates"], ["profile", "Countries"], ["screen", "Find companies"], ["compare", "Compare"], ["markets", "World map"],
  ["chat", ASSISTANT]];
const RESEARCH: [Tab, string][] = [["scorecard", "Country scorecard"], ["models", "Models"]];
const DEFAULT_PICKS: Pick[] = [
  { code: "USA.IDX.SPX", slot: 0 },
  { code: "IND.IDX.NIFTY", slot: 1 },
];

const noChange = () => () => undefined;

export default function Viewer() {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [error, setError] = useState<string | null>(null);
  // the page lives in the address bar (#/countries/IND ...); read once on load, then on Back and Forward
  const [route, setRoute] = useState<Route>(() => (typeof window === "undefined" ? HOME : parseHash(window.location.hash)));
  const [research] = useState(() => typeof window !== "undefined" && new URLSearchParams(window.location.search).get("research") === "1");
  const [picks, setPicks] = useState<Pick[]>(DEFAULT_PICKS);
  const [eqMeta, setEqMeta] = useState<Record<string, SeriesMeta>>({});
  const [chatOpen, setChatOpen] = useState(false);
  const [focus, setFocus] = useState<Focus | null>(null);
  const [start, setStart] = useState<CompanyStart>({ n: 0 });
  const [ops, setOps] = useState<Ops | null>(null);
  // the server never sees the part of the address after "#", so the first drawing is the loading line on both sides
  const inBrowser = useSyncExternalStore(noChange, () => true, () => false);

  useEffect(() => {
    getMeta().then(setMeta).catch((e: Error) => setError(e.message));
    getOps().then(setOps).catch(() => undefined);
    const onPop = () => setRoute(parseHash(window.location.hash));
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const go = useCallback((r: Partial<Route>) => {
    const next = { ...HOME, ...r };
    setRoute(next);
    const h = routeHash(next);
    if (window.location.hash !== h) window.history.pushState(null, "", h);
    window.scrollTo(0, 0);
  }, []);
  const ask = useCallback((f: Focus) => { setFocus(f); setChatOpen(true); }, []);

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
  const addToCompare = useCallback((code: string) => {
    setPicks((cur) => {
      if (cur.some((p) => p.code === code) || cur.length >= 8) return cur;
      const used = new Set(cur.map((p) => p.slot));
      return [...cur, { code, slot: [0, 1, 2, 3, 4, 5, 6, 7].find((x) => !used.has(x))! }];
    });
    go({ tab: "compare" });
  }, [go]);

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
  const openScreen = useCallback((iso3: string | null, sector: string | null = null, s: Omit<CompanyStart, "n"> = {}) => {
    setStart((cur) => ({ ...s, n: cur.n + 1 }));
    go({ tab: "screen", country: iso3, sector });
  }, [go]);

  const onStart = useCallback((a: StartAction) => {
    if (a.kind === "series") go({ tab: "profile", series: a.code, country: a.code.split(".")[0] });
    else if (a.kind === "map") go({ tab: "markets" });
    else if (a.kind === "screen") openScreen(null, null, { preset: a.preset });
    else if (a.kind === "compare") { setPicks((cur) => (cur.length ? cur : DEFAULT_PICKS)); go({ tab: "compare" }); }
    else { setFocus(null); go({ tab: "chat" }); }
  }, [go, openScreen]);

  const summary = useMemo(() => {
    if (!meta) return "";
    const obs = meta.series.reduce((a, s) => a + (s.n_obs || 0), 0);
    return `${meta.series.length.toLocaleString("en-IN")} series · ${obs.toLocaleString("en-IN")} values · ${meta.countries.length} countries · stored on this computer`;
  }, [meta]);

  // India research has its own API, so it opens even when the country data API is off
  if (error && route.tab !== "india")
    return (
      <div className="m-auto max-w-lg p-8 text-center">
        <h1 className="font-serif text-2xl">Can&apos;t reach the data API</h1>
        <p className="mt-2 text-muted">{error}</p>
        <p className="mt-4 rounded-lg bg-surface-2 p-3 text-left font-mono text-[12.5px]">
          cd dissertation<br />../venv/bin/python -m country_data serve
        </p>
      </div>
    );
  if (!inBrowser || (!meta && route.tab !== "india")) return <div className="m-auto p-8 text-muted">Loading the data catalogue…</div>;

  const tab = route.tab;
  const tabs = research ? [...MAIN, ...RESEARCH] : MAIN;
  const chatContext = { tab: route.series ? "series" : tab, country: route.country, symbol: route.symbol,
    codes: tab === "compare" ? picks.map((p) => p.code) : route.series ? [route.series] : undefined };

  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-20 flex h-14 items-center gap-4 border-b border-line bg-surface px-4">
        <button onClick={() => go({ tab: "home" })} className="flex items-center gap-2 text-brand" aria-label="Home">
          <Logo size={26} />
          <span className="hidden font-serif text-lg text-ink sm:inline">Country data</span>
        </button>
        <nav aria-label="Main" className="flex min-w-0 flex-1 gap-0.5 overflow-x-auto">
          {tabs.map(([t, label]) => (
            <button key={t} onClick={() => go({ tab: t })} aria-current={tab === t && !route.series ? "page" : undefined}
              className={`min-h-6 whitespace-nowrap rounded-md px-3 py-1.5 text-[14px] ${tab === t ? "bg-surface-2 font-semibold text-ink" : "text-muted hover:bg-surface-2 hover:text-ink"}`}>
              {label}
            </button>
          ))}
        </nav>
        <ThemeToggle />
        {tab !== "chat" && (
          <button onClick={() => { setFocus(null); setChatOpen((o) => !o); }} aria-expanded={chatOpen}
            className="min-h-6 whitespace-nowrap rounded-md bg-brand px-3 py-1.5 text-[14px] font-semibold text-brand-ink hover:opacity-90">
            Ask {ASSISTANT}
          </button>
        )}
      </header>
      <ChatPanel open={chatOpen && tab !== "chat"} onClose={() => setChatOpen(false)} focus={focus} setFocus={setFocus} context={chatContext}
        page={route.series ? "series" : tab}
        countryName={route.country && meta ? countryNames(meta).get(route.country) ?? route.country : null} />

      {ops && tab !== "india" && (ops.gate?.status === "fail" || (ops.supervisor_heartbeat_age_s ?? 0) > 900) && (
        <div role="status" className="border-b border-warn/40 bg-[var(--warn-bg)] px-4 py-2 text-[13.5px]">
          <span className="font-semibold text-warn">⚠ Some data may be out of date. </span>
          {ops.gate?.status === "fail" && <>The last daily refresh did not store everything
            {ops.gate.cause === "network" ? " (the internet connection seemed to be down)" : ""}: {ops.gate.layers_failed.length} groups of series were not updated. </>}
          {(ops.supervisor_heartbeat_age_s ?? 0) > 900 && <>The scheduler that refreshes the data has not run for {Math.round((ops.supervisor_heartbeat_age_s ?? 0) / 60)} minutes. </>}
          <button onClick={() => go({ tab: "data" })} className="text-brand underline">Data and sources</button>
        </div>
      )}
      <main className="mx-auto w-full max-w-[1500px] min-w-0 flex-1 px-4 pb-10 pt-4">
        {tab === "india" ? (
          <Research view={route.view} symbol={route.symbol} onGo={(view, symbol = null) => go({ tab: "india", view, symbol })} />
        ) : !meta ? null : route.series ? (
          <SeriesPage key={route.series} meta={meta} code={route.series} onCompare={addToCompare} onAsk={ask}
            onOpenCountry={(iso3) => go({ tab: "profile", country: iso3 })} onOpenData={() => go({ tab: "data" })} />
        ) : (
          <>
            {tab === "home" && (
              <Home meta={meta} onStart={onStart}
                onOpenCountry={(iso3) => go({ tab: "profile", country: iso3 || null })}
                onOpenSeries={(code) => go({ tab: "profile", series: code, country: code.split(".")[0] })}
                onOpenCompany={(c) => openScreen(null, null, { q: c.symbol, sel: c })}
                onOpenMarket={(iso3) => openScreen(iso3)} />
            )}
            {tab === "candidates" && <Candidates onOpenCountry={(iso3) => go({ tab: "profile", country: iso3 })}
              onOpenCompanies={(iso3) => openScreen(iso3)} />}
            {tab === "project" && <Project onAsk={() => { setFocus(null); go({ tab: "chat" }); }} />}
            {tab === "profile" && (
              <CountryProfile key={route.country ?? "none"} meta={meta} country={route.country} onAsk={ask}
                onSelect={(iso3) => go({ tab: "profile", country: iso3 })}
                onOpenSeries={(code) => go({ tab: "profile", series: code, country: code.split(".")[0] })}
                onOpenCompanies={(iso3) => openScreen(iso3)} />
            )}
            {tab === "screen" && (
              <Companies key={`${route.country ?? "all"}|${route.sector ?? ""}|${start.n}`} meta={meta} country={route.country}
                sector={route.sector} start={start} onAsk={ask} onCompare={(c) => { addCompany(c); go({ tab: "compare" }); }} />
            )}
            {tab === "compare" && (
              <Explore meta={meta} country={null} picks={picks} toggle={toggle} onOpenCompanies={() => openScreen(null)}
                extra={eqMeta} onAddCompany={addCompany} onAsk={ask} />
            )}
            {tab === "markets" && <Markets meta={meta} onOpenScreen={openScreen} onAsk={ask} />}
            {tab === "chat" && (
              <ChatPanel mode="page" open onClose={() => undefined} focus={focus} setFocus={setFocus}
                context={{ tab: "chat" }} page="home" countryName={null} />
            )}
            {tab === "data" && <DataSources meta={meta} country={route.country} onOpenScreen={(iso3) => openScreen(iso3)} onAsk={ask} />}
            {tab === "scorecard" && <Scorecard meta={meta} onOpenScreen={(iso3) => openScreen(iso3)} onAsk={ask} />}
            {tab === "models" && <Models meta={meta} onAsk={ask} />}
          </>
        )}
      </main>

      <footer className="border-t border-line bg-surface px-4 py-4 text-[12.5px] text-muted">
        <div className="mx-auto flex max-w-[1500px] flex-wrap items-center gap-x-5 gap-y-1">
          <button onClick={() => go({ tab: "data" })} className="font-semibold text-brand hover:underline">Data and sources</button>
          <button onClick={() => go({ tab: "project" })} className="font-semibold text-brand hover:underline">About this project</button>
          <span>{summary}</span>
          <span>Pages and answers describe the data. Nothing here is investment advice.</span>
          <span>Yahoo prices are for personal use only. Do not publish the raw data.</span>
        </div>
      </footer>
    </div>
  );
}
