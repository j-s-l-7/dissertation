"use client";

import { useEffect, useState } from "react";
import Seg from "../Seg";
import { Markdown } from "../ChatPanel";
import { addAlert, dropAlert, getAlerts, getIndex, taxOn, getMarket, getRecord, getResearchStatus, getRisk, runScreen, type Alert, type Dossier, type Hit, type TaxLot } from "@/lib/research";
import { Button, CompanySearch, DataTable, field, Section, State, useLoad } from "./parts";
import CompanyView from "./CompanyView";
import Week from "./Week";

const VIEWS = [["week", "This week"], ["company", "Company"], ["market", "Market"], ["screen", "Screens"], ["portfolio", "Portfolio and risk"], ["record", "Track record"]] as const;
type View = (typeof VIEWS)[number][0];
type Go = (view: string, symbol?: string | null) => void;

function Market({ onSymbol }: { onSymbol: (s: string) => void }) {
  const { data, error } = useLoad("market", getMarket);
  if (!data) return <State error={error} what="the market" />;
  return <div><h1 className="mb-3 font-serif text-2xl">The Indian market, {data.as_of}</h1>{data.sections.map((s) => <Section key={s.name} s={s} onSymbol={onSymbol} />)}</div>;
}

const EXAMPLES = ["Companies with ROCE above 25 and P/E below 15", "Lowest P/E in cement", "Banks with low bad loans and high ROE", "Contrarian ideas", "Highest dividend yield"];

function Screens({ onSymbol }: { onSymbol: (s: string) => void }) {
  const [q, setQ] = useState("");
  const [asked, setAsked] = useState(EXAMPLES[0]);
  const { data, error } = useLoad(`screen ${asked}`, () => runScreen(asked));
  return (
    <div>
      <h1 className="font-serif text-2xl">Screens</h1>
      <p className="mt-1 max-w-[75ch] text-[14px] text-muted">Describe the companies you want. Name one measure for a ranked list, or several, with or without limits.</p>
      <form className="mt-3 flex max-w-2xl gap-2" onSubmit={(e) => { e.preventDefault(); if (q.trim().length > 2) setAsked(q.trim()); }}>
        <input value={q} onChange={(e) => setQ(e.target.value)} aria-label="Describe a screen" placeholder="e.g. cheap IT companies with high ROCE" className={`${field} min-w-0 flex-1`} />
        <Button disabled={q.trim().length < 3}>Find</Button>
      </form>
      <div className="mt-2 flex flex-wrap gap-1.5">
        {EXAMPLES.map((x) => <button key={x} aria-pressed={asked === x} onClick={() => setAsked(x)} className={`min-h-6 rounded-full border px-2.5 py-0.5 text-[12.5px] ${asked === x ? "border-brand font-semibold text-brand" : "border-line text-muted hover:text-ink"}`}>{x}</button>)}
      </div>
      {data ? <DataTable t={data.table} onSymbol={onSymbol} /> : <State error={error} what="the list" />}
    </div>
  );
}

function OwnIndex({ onSymbol }: { onSymbol: (s: string) => void }) {
  const [picked, setPicked] = useState<Hit[]>([]);
  const [weight, setWeight] = useState<"equal" | "mcap">("equal");
  const [got, setGot] = useState<Dossier | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const build = () => {
    setBusy(true);
    setError(null);
    getIndex(picked.map((h) => h.symbol).join(","), weight).then(setGot).catch((e: Error) => { setGot(null); setError(e.message); }).finally(() => setBusy(false));
  };
  return (
    <section className="mt-8 border-t border-line pt-4">
      <h2 className="font-serif text-xl">Build your own index</h2>
      <p className="mb-2 text-[13px] text-muted">Pick at least two companies to see how the group has done and how risky it is.</p>
      <div className="flex flex-wrap items-center gap-2">
        <CompanySearch label="Add a company" onPick={(h) => setPicked((c) => (c.some((x) => x.company_id === h.company_id) ? c : [...c, h]))} />
        <Seg value={weight} options={[["equal", "Equal weights"], ["mcap", "By market value"]]} onChange={setWeight} />
        <Button onClick={build} disabled={busy || picked.length < 2}>{busy ? "Building…" : "Build"}</Button>
      </div>
      <div className="mt-2 flex flex-wrap gap-1.5">
        {picked.map((h) => <button key={h.company_id} onClick={() => setPicked((c) => c.filter((x) => x !== h))} aria-label={`Remove ${h.symbol}`} className="min-h-6 rounded-full border border-line px-2.5 py-0.5 text-[12.5px] hover:border-bad">{h.symbol} ✕</button>)}
      </div>
      {error && <p role="alert" className="mt-2 text-[13px] text-bad">{error}</p>}
      {got?.sections.map((s) => <Section key={s.name} s={s} onSymbol={onSymbol} />)}
    </section>
  );
}

const MEASURES: [string, string][] = [["close", "Closing price (Rs)"], ["pe", "P/E"], ["pb", "Price to book"], ["roce", "ROCE (%)"], ["ret_1m", "Return, 1 month (%)"], ["ret_3m", "Return, 3 months (%)"], ["dist_high", "Distance from the 52-week high (%)"], ["prom", "Promoter holding (%)"]];

function Alerts() {
  const [rows, setRows] = useState<Alert[] | null>(null);
  const [who, setWho] = useState<Hit | null>(null);
  const [measure, setMeasure] = useState("close");
  const [side, setSide] = useState<"below" | "above">("below");
  const [level, setLevel] = useState("");
  const [error, setError] = useState<string | null>(null);
  const load = () => getAlerts().then(setRows).catch((e: Error) => setError(e.message));
  useEffect(() => { load(); }, []);
  const add = () => {
    if (!who) return;
    setError(null);
    addAlert({ symbol: who.symbol, measure, above: side === "above", level: Number(level) }).then(() => { setLevel(""); return load(); }).catch((e: Error) => setError(e.message));
  };
  return (
    <section className="mt-8 border-t border-line pt-4">
      <h2 className="font-serif text-xl">Alerts</h2>
      <p className="mb-2 text-[13px] text-muted">Checked against the stored data each time this page opens and in the daily run.</p>
      {!who && <CompanySearch label="Company to watch" onPick={setWho} />}
      {who && (
        <form className="mt-2 flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); add(); }}>
          <button type="button" onClick={() => setWho(null)} aria-label={`Choose another company than ${who.symbol}`} className="min-h-6 rounded-full border border-line px-2.5 py-1 text-[13px]">{who.symbol} ✕</button>
          <select value={measure} onChange={(e) => setMeasure(e.target.value)} aria-label="Measure" className={field}>{MEASURES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
          <Seg value={side} options={[["below", "falls below"], ["above", "rises above"]]} onChange={setSide} />
          <input type="number" step="any" required value={level} onChange={(e) => setLevel(e.target.value)} aria-label="Level" className={`${field} w-28`} />
          <Button disabled={level === ""}>Add alert</Button>
        </form>
      )}
      {error && <p role="alert" className="mt-2 text-[13px] text-bad">{error}</p>}
      <ul className="mt-3 grid gap-1 text-[13.5px]">
        {rows?.length === 0 && <li className="text-muted">No alerts yet.</li>}
        {rows?.map((a) => (
          <li key={a.alert_id} className="flex flex-wrap items-center gap-2">
            <span className={a.holds ? "font-semibold text-warn" : "text-muted"}>{a.holds ? "Reached" : "Waiting"}</span><span>{a.text}</span>
            <button onClick={() => dropAlert(a.alert_id).then(load).catch((e: Error) => setError(e.message))} className="min-h-6 text-muted underline hover:text-bad">Remove</button>
          </li>
        ))}
      </ul>
    </section>
  );
}

const NO_LOT: TaxLot = { symbol: "", buy_date: "", sell_date: "", quantity: "", buy_price: "", sell_price: "", charges: "0" };
const TAX_FIELDS: [keyof TaxLot, string, string][] = [["symbol", "Share (optional)", "text"], ["buy_date", "Bought on", "date"], ["sell_date", "Sold on", "date"], ["quantity", "Shares", "number"],
  ["buy_price", "Bought at, Rs a share", "number"], ["sell_price", "Sold at, Rs a share", "number"], ["charges", "Charges, Rs", "number"]];

function Tax() {
  const [lots, setLots] = useState<TaxLot[]>([NO_LOT]);
  const [income, setIncome] = useState("");
  const [got, setGot] = useState<{ steps: string[]; assumptions: string[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const run = () => {
    setError(null);
    taxOn(lots.map((l) => ({ ...l, charges: l.charges || "0" })), income || null).then(setGot).catch((e: Error) => { setGot(null); setError(e.message); });
  };
  const set = (i: number, k: keyof TaxLot, v: string) => { setGot(null); setLots((c) => c.map((l, j) => (j === i ? { ...l, [k]: v } : l))); };
  return (
    <section className="mt-8 border-t border-line pt-4">
      <h2 className="font-serif text-xl">Tax on shares sold</h2>
      <p className="mb-2 text-[13px] text-muted">Listed Indian shares sold on the exchange, tax year 2026-27. Nothing you type is stored. An estimate, not tax advice.</p>
      <form onSubmit={(e) => { e.preventDefault(); run(); }} className="grid gap-3">
        {lots.map((l, i) => (
          <fieldset key={i} className="flex flex-wrap items-end gap-2">
            <legend className="sr-only">Purchase {i + 1}</legend>
            {TAX_FIELDS.map(([k, label, type]) => (
              <label key={k} className="grid gap-0.5 text-[12px] text-muted">{label}
                <input type={type} step={k === "quantity" ? 1 : "any"} min={type === "number" ? (k === "quantity" ? 1 : 0) : undefined} required={k !== "symbol" && k !== "charges"} value={l[k]} onChange={(e) => set(i, k, e.target.value)} className={`${field} w-36 text-ink`} />
              </label>
            ))}
            {lots.length > 1 && <button type="button" onClick={() => { setGot(null); setLots((c) => c.filter((_, j) => j !== i)); }} className="min-h-6 pb-1.5 text-[13px] text-muted underline hover:text-bad">Remove</button>}
          </fieldset>
        ))}
        <div className="flex flex-wrap items-end gap-2">
          <label className="grid gap-0.5 text-[12px] text-muted">Total income, Rs (optional, for surcharge)
            <input type="number" min={0} step="any" value={income} onChange={(e) => { setGot(null); setIncome(e.target.value); }} className={`${field} w-56 text-ink`} />
          </label>
          <Button type="button" onClick={() => { setGot(null); setLots((c) => [...c, NO_LOT]); }}>Add a purchase</Button>
          <Button>Work out the tax</Button>
        </div>
      </form>
      {error && <p role="alert" className="mt-2 text-[13px] text-bad">{error}</p>}
      {got && (
        <div className="mt-3 max-w-[85ch] text-[13.5px]" aria-live="polite">
          <ol className="grid list-decimal gap-1 pl-7">{got.steps.map((s) => <li key={s}>{s}</li>)}</ol>
          <details className="mt-2"><summary className="cursor-pointer text-muted">What this assumes</summary><ul className="mt-1 grid list-disc gap-1 pl-5 text-muted">{got.assumptions.map((s) => <li key={s}>{s}</li>)}</ul></details>
        </div>
      )}
    </section>
  );
}

function Portfolio({ onSymbol }: { onSymbol: (s: string) => void }) {
  const [capital, setCapital] = useState<"10000" | "100000" | "1000000">("1000000");
  const { data, error } = useLoad(`risk ${capital}`, () => getRisk(Number(capital)));
  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <h1 className="font-serif text-2xl">Portfolio and risk</h1>
        <Seg value={capital} options={[["10000", "Rs 10,000"], ["100000", "Rs 1 lakh"], ["1000000", "Rs 10 lakh"]]} onChange={setCapital} />
      </div>
      {data ? <>{data.sections.map((s) => <Section key={s.name} s={s} onSymbol={onSymbol} />)}</> : <State error={error} what="the model book" />}
      <OwnIndex onSymbol={onSymbol} />
      <Alerts />
      <Tax />
    </div>
  );
}

function Record() {
  const { data, error } = useLoad("record", getRecord);
  return data ? <div className="max-w-[1000px] text-[14px]"><h1 className="font-serif text-2xl">Track record</h1><Markdown text={data.markdown.replace(/^# .*\n/, "")} /></div> : <State error={error} what="the track record" />;
}

/** India research: the weekly pack, a page for every company, the market, screens, risk and the record. */
export default function Research({ view, symbol, onGo }: { view: string | null; symbol: string | null; onGo: Go }) {
  const now: View = VIEWS.find(([v]) => v === view)?.[0] ?? "week";
  const { data: status, error } = useLoad("status", getResearchStatus);
  const open = (s: string) => onGo("company", s);
  return (
    <div>
      <nav aria-label="India research" className="mb-4 flex flex-wrap gap-1 border-b border-line pb-2">
        {VIEWS.map(([v, label]) => (
          <button key={v} onClick={() => onGo(v)} aria-current={now === v ? "page" : undefined}
            className={`min-h-8 rounded-md px-3 py-1 text-[13.5px] ${now === v ? "bg-surface-2 font-semibold text-brand" : "text-muted hover:text-ink"}`}>{label}</button>
        ))}
        {status && <span className="ml-auto self-center text-[12px] text-muted">{status.companies.toLocaleString("en-IN")} companies, prices to {status.prices_to}</span>}
      </nav>
      {error ? (
        <div className="mx-auto max-w-lg py-8">
          <h1 className="font-serif text-2xl">The research engine is not running</h1>
          <p className="mt-2 text-muted">{error}</p>
          <p className="mt-3 text-[14px]">Start it in the model repository, then reload this page:</p>
          <p className="mt-1 rounded-lg bg-surface-2 p-3 font-mono text-[12.5px]">.venv/bin/ideation serve</p>
        </div>
      ) : now === "week" ? <Week onSymbol={open} /> : now === "company" ? <CompanyView symbol={symbol} onSymbol={open} />
        : now === "market" ? <Market onSymbol={open} /> : now === "screen" ? <Screens onSymbol={open} />
        : now === "portfolio" ? <Portfolio onSymbol={open} /> : <Record />}
      <p className="mt-8 border-t border-line pt-3 text-[12px] text-muted">Personal research tool, not investment advice; model rankings are probabilistic; backtests carry residual biases (restated financials, current sector labels, partial survivorship).</p>
    </div>
  );
}
