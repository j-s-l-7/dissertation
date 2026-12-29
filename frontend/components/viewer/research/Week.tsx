"use client";

import { useState } from "react";
import Seg from "../Seg";
import { Markdown } from "../ChatPanel";
import { getPack, getPacks, type Action, type Decision, type Pack } from "@/lib/research";
import { DataTable, Section, State, useLoad } from "./parts";

const ORDER: Action[] = ["NEW", "WATCH", "EXIT", "HOLD", "AVOID"];
const TITLE: Record<Action, string> = { NEW: "New", WATCH: "Watched", EXIT: "Closed", HOLD: "Kept", AVOID: "Avoid" };
const ABOUT: Record<Action, string> = {
  NEW: "On the buy list, liquid, and the evidence on the company is not cautious.",
  WATCH: "Listed, but something in the evidence or the trading rules holds it back.",
  EXIT: "Earlier calls that no longer meet the rules.",
  HOLD: "Earlier calls that still stand.",
  AVOID: "At the bottom of the ranking.",
};

function List({ action, rows, pack, onSymbol }: { action: Action; rows: Decision[]; pack: Pack; onSymbol: (s: string) => void }) {
  if (!rows.length) return null;
  const closed = action === "EXIT";
  const text = new Set(["Symbol", "Company", "Industry group", "Evidence"]);
  const drop = new Set(closed ? ["No.", "Weight in the Rs 10 lakh book"] : action === "AVOID" ? ["Weight in the Rs 10 lakh book"] : []);
  const keep = pack.columns.map((label, i) => ({ label, i })).filter(({ label, i }) => !drop.has(label) && rows.some((r) => r.cells[i]));
  const columns = [...keep.map(({ label }) => ({ label, number: !text.has(label) })),
    ...(closed ? [{ label: "Call", number: false }, { label: "Issued", number: false }, { label: "Over the Nifty 500 since", number: true }] : [])];
  const cells = rows.map((r) => [...keep.map(({ i }) => r.cells[i] ?? ""), ...(closed ? [r.side === "long" ? "buy" : "avoid", r.issued ?? "", r.excess] : [])]);
  return (
    <section className="mt-6">
      <h2 className="font-serif text-xl">{TITLE[action]} <span className="num text-[15px] text-muted">{rows.length}</span></h2>
      <p className="text-[13px] text-muted">{ABOUT[action]}</p>
      <DataTable t={{ name: `list-${action}`, title: `${TITLE[action]} names`, columns, rows: cells, as_of: null, source: "", note: "" }} onSymbol={onSymbol} />
      {action !== "AVOID" && (
        <ul className="grid max-w-[90ch] gap-1 text-[13.5px]">
          {rows.filter((r) => r.reasons.length).map((r) => (
            <li key={r.symbol}><button onClick={() => onSymbol(r.symbol)} className="font-semibold text-brand hover:underline">{r.symbol}</button>: {r.reasons.join(" ")}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

export default function Week({ onSymbol }: { onSymbol: (s: string) => void }) {
  const [asOf, setAsOf] = useState<string | undefined>(undefined);
  const [horizon, setHorizon] = useState<"1Y" | "3M">("1Y");
  const list = useLoad("packs", getPacks);
  const { data: pack, error } = useLoad(`pack ${asOf ?? "latest"}`, () => getPack(asOf));
  if (!pack) return <State error={error} what="the weekly pack" />;
  const mine = pack.decisions.filter((d) => d.horizon === horizon);
  const summary = pack.market.sections.find((s) => s.name === "summary");
  const bad = pack.gates.filter((g) => !g.ok);
  return (
    <div>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="font-serif text-2xl">This week</h1>
        <select value={pack.as_of} onChange={(e) => setAsOf(e.target.value)} aria-label="Pack date" className="rounded-md border border-line bg-surface px-2 py-1 text-[13px]">
          {(list.data ?? [{ as_of: pack.as_of, draft: pack.draft }]).map((p) => <option key={p.as_of} value={p.as_of}>{p.as_of}{p.draft ? " (draft)" : ""}</option>)}
        </select>
        <Seg value={horizon} options={[["1Y", "One year"], ["3M", "Three months"]]} onChange={setHorizon} />
      </div>
      {pack.draft && <p className="mt-2 text-[13px] text-warn">Draft: these calls are not in the track record.</p>}
      {bad.length > 0 && <p role="alert" className="mt-2 text-[13px] text-bad">Checks that failed: {bad.map((g) => `${g.name} (${g.detail})`).join("; ")}</p>}
      <p className="mt-3 max-w-[90ch] rounded-md bg-surface-2 px-3 py-2 text-[13.5px]"><strong>How far to trust this.</strong> {pack.model_note}</p>
      {summary && (
        <section className="mt-5">
          <h2 className="font-serif text-xl">The market in brief</h2>
          <ul className="mt-1 grid max-w-[90ch] list-disc gap-1 pl-5 text-[14px]">{summary.lines.map((l, i) => <li key={i}>{l}</li>)}</ul>
        </section>
      )}
      {ORDER.map((a) => <List key={`${horizon}${a}`} action={a} rows={mine.filter((d) => (d.list ?? d.action) === a)} pack={pack} onSymbol={onSymbol} />)}
      {Object.keys(pack.memos).length > 0 && (
        <section className="mt-6">
          <h2 className="font-serif text-xl">Written notes</h2>
          {pack.decisions.filter((d, i, all) => pack.memos[String(d.company_id)] && all.findIndex((x) => x.company_id === d.company_id) === i).map((d) => (
            <details key={d.company_id} className="border-t border-line py-2 text-[14px]">
              <summary className="cursor-pointer font-semibold">{d.name} ({d.symbol})</summary>
              <div className="max-w-[80ch]"><Markdown text={pack.memos[String(d.company_id)]} /></div>
            </details>
          ))}
        </section>
      )}
      <details className="mt-6 border-t border-line pt-3 text-[13.5px]">
        <summary className="min-h-6 cursor-pointer font-semibold">Rules, checks and large companies without a rank</summary>
        <ul className="mt-2 grid max-w-[90ch] list-disc gap-1 pl-5">{pack.rules.map((r, i) => <li key={i}>{r}</li>)}</ul>
        <ul className="mt-3 grid max-w-[90ch] gap-1">{pack.gates.map((g) => <li key={g.name}><strong>{g.ok ? "Passed" : "Failed"}:</strong> {g.name}, {g.detail}</li>)}</ul>
        <DataTable onSymbol={onSymbol} t={{ name: "unranked", title: "Liquid companies the model does not rank", as_of: null, source: "", note: "",
          columns: ["Symbol", "Company", "Industry group", "Market value", "Why"].map((label) => ({ label, number: label === "Market value" })),
          rows: pack.unranked.map((u) => [u.symbol, u.name, u.group, u.mcap, u.why]) }} />
      </details>
      {pack.risk && <details className="mt-3 border-t border-line pt-3 text-[13.5px]">
        <summary className="min-h-6 cursor-pointer font-semibold">Risk of the model book on this date</summary>
        {pack.risk.sections.map((s) => <Section key={s.name} s={s} onSymbol={onSymbol} />)}
      </details>}
    </div>
  );
}
