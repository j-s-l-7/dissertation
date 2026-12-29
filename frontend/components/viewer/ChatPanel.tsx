"use client";

import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import { getChatStatus, resetChat, streamChat } from "@/lib/api";
import { deskFor, getResearchStatus, sendFeedback, streamResearch, type Mode, type ResearchStatus } from "@/lib/research";
import type { ChatEvent, ChatStatus } from "@/lib/types";
import { SCOPE_LABEL, SCOPE_QUESTIONS, SCOPES_BY_KIND, type Focus } from "@/lib/focus";
import { GLOSSARY } from "@/lib/glossary";

/** A tool call Claude made while answering: shown as a chip, so every answer shows where its numbers came from. */
type Call = { id: string; name: string; summary?: string; ok?: boolean };
type Turn = { role: "user"; text: string } | { role: "assistant"; text: string; calls: Call[]; error?: string; seconds?: number; desk?: Desk; note?: string };
/** Who answers: the India research engine, or the country data assistant. */
type Desk = "research" | "country";

const TOOL_LABEL: Record<string, string> = {
  search_series: "Search series", get_series: "Read series", screen_companies: "Screen companies",
  company_detail: "Company", company_prices: "Company prices", sec_financials: "SEC financials",
  company_dossier: "Company file", search_filings: "Search filings", country_data: "Country data", market: "Indian market",
  weekly_pack: "Weekly pack", ideas: "Ranked lists", portfolio_risk: "Portfolio risk", track_record: "Track record",
  market_returns: "Market returns", market_index: "Market index", data_coverage: "Coverage",
};
/** Starting questions for the page being viewed ({c} = the country on screen). */
const SUGGESTIONS: Record<string, string[]> = {
  india: [
    "What should I buy this week, and why?",
    "Should I invest in {s}? Compare it with its closest competitor.",
    "Companies with ROCE above 25 and P/E below 15",
    "What did {s}'s management say about demand?",
    "How is the Indian market doing?",
  ],
  home: [
    "Should I invest in Reliance? Compare with TCS.",
    "How has India's central bank rate moved since 2015?",
    "Which countries have the highest inflation right now?",
    "Show Apple's revenue and profit for the last five years.",
  ],
  profile: [
    "What changed most in {c}'s economy over the past year?",
    "Is {c}'s inflation high compared with similar countries?",
    "How have {c}'s interest rates and currency moved together?",
  ],
  series: [
    "What does this measure, in simple words?",
    "Where is the latest value compared with its own history?",
    "Is this high or low compared with similar countries?",
  ],
  screen: [
    "What do volatility and worst fall mean for these companies?",
    "Which Korean technology companies had the best 5-year return?",
    "How many companies with prices does each market have?",
  ],
  compare: [
    "Which of these moved together, and which did not?",
    "What does 'rebased to 100' mean on this chart?",
    "Which had the biggest fall from its peak, and when?",
  ],
  markets: [
    "Which sectors did best across markets this year?",
    "How big is the survivorship gap for China and Taiwan over 10 years?",
    "Why can one year's colours on this map mislead?",
  ],
  data: [
    "Where are the biggest gaps in the data?",
    "Which sources are free to reuse, and which are not?",
  ],
};

// ---------------------------------------------------------------- a small markdown renderer (no HTML injection)

function inline(text: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /(`[^`]+`|\*\*[^*]+\*\*)/g;
  let last = 0;
  for (const m of text.matchAll(re)) {
    if (m.index! > last) out.push(text.slice(last, m.index));
    const tok = m[0];
    out.push(tok.startsWith("`")
      ? <code key={m.index} className="rounded bg-surface-2 px-1 font-mono text-[11.5px]">{tok.slice(1, -1)}</code>
      : <strong key={m.index}>{tok.slice(2, -2)}</strong>);
    last = m.index! + tok.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export function Markdown({ text }: { text: string }) {
  const lines = text.split("\n");
  const blocks: ReactNode[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    if (line.trim().startsWith("|")) {
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim().startsWith("|")) {
        const cells = lines[i].trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
        if (!cells.every((c) => /^:?-{2,}:?$/.test(c))) rows.push(cells);
        i++;
      }
      const [head, ...body] = rows;
      blocks.push(
        <div key={i} className="my-1.5 overflow-auto">
          <table className="text-[12px]">
            <thead><tr className="border-b border-line text-left text-muted">{head?.map((c, j) => <th key={j} className="py-1 pr-3 font-semibold">{inline(c)}</th>)}</tr></thead>
            <tbody>{body.map((r, k) => <tr key={k} className="border-b border-line">{r.map((c, j) => <td key={j} className={`py-1 pr-3 ${/^[-+−]?[\d.,%$]+/.test(c) ? "num" : ""}`}>{inline(c)}</td>)}</tr>)}</tbody>
          </table>
        </div>,
      );
      continue;
    }
    if (/^\s*([-*]|\d+\.)\s/.test(line)) {
      const ordered = /^\s*\d+\./.test(line);
      const items: string[] = [];
      while (i < lines.length && /^\s*([-*]|\d+\.)\s/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*([-*]|\d+\.)\s/, ""));
        i++;
      }
      const L = ordered ? "ol" : "ul";
      blocks.push(<L key={i} className={`my-1 ${ordered ? "list-decimal" : "list-disc"} pl-5`}>{items.map((t, k) => <li key={k}>{inline(t)}</li>)}</L>);
      continue;
    }
    const it = line.match(/^_(.+)_$/);
    if (it) { blocks.push(<p key={i} className="my-1 text-[12px] text-muted">{inline(it[1])}</p>); i++; continue; }
    const h = line.match(/^#{1,4}\s+(.*)/);
    if (h) { blocks.push(<p key={i} className="mt-2 font-semibold">{inline(h[1])}</p>); i++; continue; }
    const para: string[] = [];
    while (i < lines.length && lines[i].trim() && !lines[i].trim().startsWith("|") && !/^\s*([-*]|\d+\.)\s/.test(lines[i]) && !/^#{1,4}\s/.test(lines[i]) && !/^_.+_$/.test(lines[i])) {
      para.push(lines[i]);
      i++;
    }
    blocks.push(<p key={i} className="my-1">{para.map((p, k) => <Fragment key={k}>{k > 0 && <br />}{inline(p)}</Fragment>)}</p>);
  }
  return <>{blocks}</>;
}

// ---------------------------------------------------------------- panel

/** The assistant's name, shown on the page and the panel. */
export const ASSISTANT = "Resurrection AI";

export default function ChatPanel({ open, onClose, context, focus, setFocus, page, countryName, mode = "panel" }: {
  open: boolean; onClose: () => void; context: Record<string, unknown>;
  focus: Focus | null; setFocus: (f: Focus | null) => void; page: string; countryName: string | null;
  /** "panel": slides in at the right of any page; "page": the full Resurrection AI page */
  mode?: "panel" | "page";
}) {
  const [term, setTerm] = useState<string | null>(null);
  const pageQuestions = (SUGGESTIONS[page] ?? SUGGESTIONS.home)
    .filter((q) => countryName || !q.includes("{c}"))
    .map((q) => q.replaceAll("{c}", countryName ?? "").replaceAll("{s}", typeof context.symbol === "string" ? context.symbol : "TCS"));
  const [status, setStatus] = useState<ChatStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [session, setSession] = useState<string | null>(null);
  // the research engine keeps its own conversation; each question goes to one of the two
  const [engine, setEngine] = useState<ResearchStatus | null>(null);
  const [engineSession, setEngineSession] = useState<string | null>(null);
  const [mode_, setMode] = useState<Mode>("deep_research");
  const [rated, setRated] = useState<Record<number, 1 | -1>>({});
  const ready = Boolean(status?.configured || engine);
  const abort = useRef<AbortController | null>(null);
  const end = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    let live = true;
    getChatStatus().then((s) => { if (live) { setStatus(s); setStatusError(null); } })
      .catch((e: Error) => live && setStatusError(e.message));
    getResearchStatus().then((s) => live && setEngine(s)).catch(() => live && setEngine(null));
    return () => { live = false; };
  }, [open]);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [turns, busy]);

  /** Apply one event to the answer being written (the last turn). */
  const apply = (e: ChatEvent, desk: Desk = "country") => {
    if (e.type === "session") { if (desk === "research") setEngineSession(e.id); else setSession(e.id); return; }
    if (e.type === "sources") return;
    if (e.type === "status") {
      setBusy(e.text);
      if (desk === "research" && /^(Written by|Answering by rules|This month)/.test(e.text))
        setTurns((cur) => cur.map((t, k) => (k === cur.length - 1 && t.role === "assistant" ? { ...t, note: e.text } : t)));
      return;
    }
    setTurns((cur) => {
      const last = cur[cur.length - 1];
      if (!last || last.role !== "assistant") return cur;
      const a = { ...last, calls: [...last.calls] };
      if (e.type === "text") { a.text += desk === "research" ? `${a.text ? "\n\n" : ""}${e.text}` : e.text; }
      else if (e.type === "tool_start") { a.calls.push({ id: e.id, name: e.name }); }
      else if (e.type === "tool_result") {
        const k = a.calls.findIndex((c) => c.id === e.id);
        const call = { id: e.id, name: e.name, summary: e.summary, ok: e.ok };
        if (k >= 0) a.calls[k] = call; else a.calls.push(call);
      } else if (e.type === "error") { a.error = e.message; }
      else if (e.type === "timing") { a.seconds = e.seconds; }
      return [...cur.slice(0, -1), a];
    });
    if (e.type === "tool_start") setBusy(`Running ${TOOL_LABEL[e.name] ?? e.name}`);
    if (e.type === "text") setBusy("Writing");
  };

  const ask = async (q: string) => {
    const message = q.trim();
    if (!message || busy) return;
    setInput("");
    setTurns((cur) => [...cur, { role: "user", text: message }, { role: "assistant", text: "", calls: [] }]);
    setBusy("Starting");
    const ctrl = new AbortController();
    abort.current = ctrl;
    try {
      const desk: Desk = !status?.configured ? "research" : !engine || focus ? "country" : page === "india" ? "research" : await deskFor(message, engineSession);
      setTurns((cur) => cur.map((t, k) => (k === cur.length - 1 && t.role === "assistant" ? { ...t, desk } : t)));
      if (desk === "research") {
        // an item picked on a country page is named in the question, because the engine cannot see the page
        const about = focus ? `${message} (about ${focus.label})` : message;
        await streamResearch({ query: about, analysis_mode: mode_, session_id: engineSession }, (e) => apply(e, "research"), ctrl.signal);
        return;
      }
      const scope = focus ? (focus.scope && SCOPES_BY_KIND[focus.kind].includes(focus.scope) ? focus.scope : SCOPES_BY_KIND[focus.kind][0]) : null;
      await streamChat({ message, session_id: session, context, focus: focus ? { ...focus, scope } : null }, apply, ctrl.signal);
    } catch (e) {
      if (!ctrl.signal.aborted) apply({ type: "error", message: (e as Error).message });
    } finally {
      setBusy(null);
      abort.current = null;
    }
  };

  const fresh = () => {
    abort.current?.abort();
    if (session) resetChat(session).catch(() => undefined);
    setSession(null);
    setEngineSession(null);
    setRated({});
    setTurns([]);
  };

  if (!open) return null;
  return (
    <aside aria-label={ASSISTANT}
      className={mode === "page"
        ? "ra-fade-in mx-auto flex h-[calc(100vh-8rem)] w-full max-w-4xl flex-col rounded-lg border border-line bg-surface"
        : "ra-fade-in fixed inset-y-0 right-0 z-30 flex w-full max-w-[460px] flex-col border-l border-line bg-surface shadow-[-8px_0_24px_rgba(0,0,0,0.06)]"}>
      <header className="flex items-center gap-2 border-b border-line px-4 py-3">
        <div className="min-w-0">
          <h2 className={`font-serif leading-tight ${mode === "page" ? "text-2xl" : "text-lg"}`}>{ASSISTANT}</h2>
          <p className="truncate text-[11.5px] text-muted">
            {engine ? `Indian companies, filings, markets and country data, to ${engine.prices_to}; every figure comes from the stored data`
              : status?.mode === "local" ? `Local mode (${status.model}): runs on this computer; every figure comes from the stored data`
              : status ? `${status.mode === "openai" ? "OpenAI" : "Claude"} (${status.model}) looks up the stored data and shows each lookup` : "Looks up the stored data and shows each lookup"}
          </p>
        </div>
        <span className="flex-1" />
        {turns.length > 0 && <button onClick={fresh} className="rounded-md border border-line px-2 py-1 text-[12px] hover:bg-surface-2">New chat</button>}
        {mode === "panel" && <button onClick={onClose} aria-label="Close" className="rounded-md px-2 py-1 text-[13px] text-muted hover:bg-surface-2 hover:text-ink">✕</button>}
      </header>

      {focus && (() => {
        const rungs = SCOPES_BY_KIND[focus.kind];
        const scope = focus.scope && rungs.includes(focus.scope) ? focus.scope : rungs[0];
        const isStock = focus.kind === "price_point" || focus.kind === "company";
        return (
          <div className="border-b border-line bg-surface-2 px-4 py-2 text-[12px]">
            <div className="flex items-center gap-2">
              <span className="text-muted">Asking about</span>
              <span className="truncate font-semibold">{focus.label}</span>
              {isStock && (
                <input type="date" value={focus.date ?? ""} title="Pick a day to ask about that data point"
                  onChange={(e) => setFocus(e.target.value
                    ? { ...focus, kind: "price_point", date: e.target.value, scope: focus.scope === "stock" || !focus.scope ? "point" : focus.scope }
                    : { ...focus, kind: "company", date: undefined, scope: focus.scope === "point" ? "stock" : focus.scope })}
                  className="ml-auto rounded border border-line bg-surface px-1 py-0.5 text-[11.5px]" />
              )}
              <button onClick={() => setFocus(null)} className={`${isStock ? "" : "ml-auto "}text-muted hover:text-ink`} aria-label="Clear focus">✕</button>
            </div>
            <div className="mt-1.5 flex flex-wrap gap-1" role="radiogroup" aria-label="How widely to look">
              {rungs.map((r) => (
                <button key={r} role="radio" aria-checked={scope === r} onClick={() => setFocus({ ...focus, scope: r })}
                  className={`rounded-full border px-2 py-0.5 ${scope === r ? "border-brand bg-surface font-semibold text-brand" : "border-line text-muted hover:text-ink"}`}>
                  {SCOPE_LABEL[r] ?? r}
                </button>
              ))}
            </div>
          </div>
        );
      })()}

      <div className="flex-1 overflow-auto px-4 py-3 text-[13px] leading-relaxed">
        {statusError && !engine && <p className="rounded-md bg-surface-2 px-3 py-2 text-[12.5px] text-bad">Can&apos;t reach the API: {statusError}</p>}
        {status && !status.configured && !engine && (
          <div className="rounded-lg border border-line bg-surface-2 p-3 text-[12.5px]">
            <p className="font-semibold">{ASSISTANT} is not running</p>
            <p className="mt-1 text-muted">Either start the local model (no key, runs on this computer):</p>
            <p className="mt-1 rounded-md bg-surface px-2 py-1.5 font-mono text-[12px]">cd dissertation &amp;&amp; make local-ai</p>
            <p className="mt-2 text-muted">or add an Anthropic key to <span className="font-mono">dissertation/config/local.toml</span> (git-ignored):</p>
            <p className="mt-1 rounded-md bg-surface px-2 py-1.5 font-mono text-[12px]">anthropic_api_key = &quot;sk-ant-…&quot;</p>
          </div>
        )}
        {turns.length === 0 && ready && (
          <div>
            <p className="text-muted">{focus
              ? "Choose how widely to look, from this item up to every country, then ask. The answer reads this item first."
              : "Ask in your own words about an Indian company, its competitors and filings, the market, this week\u2019s ideas, or any country. Every number in an answer comes from a lookup listed under it."}</p>
            <div className="mt-3 grid gap-1.5">
              {(focus ? SCOPE_QUESTIONS[(focus.scope && SCOPES_BY_KIND[focus.kind].includes(focus.scope) ? focus.scope : SCOPES_BY_KIND[focus.kind][0])] ?? pageQuestions : pageQuestions).map((s) => (
                <button key={s} onClick={() => ask(s)} className="min-h-6 rounded-md border border-line px-3 py-2 text-left text-[13px] hover:border-brand hover:bg-surface-2">{s}</button>
              ))}
            </div>
          </div>
        )}
        {turns.length === 0 && (
          <div className="mt-5 border-t border-line pt-3">
            <h3 className="text-[12px] font-semibold uppercase tracking-wide text-muted">Explain a term</h3>
            <p className="mt-0.5 text-[12px] text-muted">Fixed definitions, the same on every page. No question is sent.</p>
            <div className="mt-2 flex flex-wrap gap-1">
              {Object.entries(GLOSSARY).map(([id, g]) => (
                <button key={id} onClick={() => setTerm(term === id ? null : id)} aria-pressed={term === id}
                  className={`min-h-6 rounded-full border px-2 py-0.5 text-[12px] ${term === id ? "border-brand bg-surface-2 font-semibold text-brand" : "border-line text-muted hover:text-ink"}`}>{g.term}</button>
              ))}
            </div>
            {term && GLOSSARY[term] && (
              <p className="mt-2 rounded-md bg-surface-2 px-3 py-2 text-[13px]"><strong>{GLOSSARY[term].term}.</strong> {GLOSSARY[term].short}</p>
            )}
          </div>
        )}
        {turns.map((t, k) => t.role === "user" ? (
          <div key={k} className="my-3 ml-10 rounded-lg bg-surface-2 px-3 py-2">{t.text}</div>
        ) : (
          <div key={k} className="my-3">
            {t.calls.length > 0 && (
              <div className="mb-1.5 flex flex-wrap gap-1">
                {t.calls.map((c) => (
                  <span key={c.id} title={c.summary ?? "running"}
                    className={`rounded-full border px-2 py-0.5 text-[11px] ${c.ok === false ? "border-bad text-bad" : "border-line text-muted"}`}>
                    {c.ok === undefined ? "…" : c.ok ? "✓" : "✗"} {TOOL_LABEL[c.name] ?? c.name}
                  </span>
                ))}
              </div>
            )}
            {t.text && <Markdown text={t.text} />}
            {t.error && <p className="mt-1 rounded-md bg-surface-2 px-3 py-1.5 text-[12.5px] text-bad">{t.error}</p>}
            {t.seconds != null && (
              <p className="mt-1 flex flex-wrap items-center gap-x-2 text-[11px] text-muted">
                <span>{t.desk === "research" ? "Research engine" : "Country assistant"} · {t.seconds}s · hover a chip to see the exact lookup</span>
                {t.note && <span>· {t.note}</span>}
                {t.desk === "research" && ([1, -1] as const).map((r) => (
                  <button key={r} disabled={rated[k] !== undefined} aria-pressed={rated[k] === r}
                    onClick={() => { const q = turns[k - 1]; sendFeedback(q?.text ?? "", r, engineSession).then(() => setRated((c) => ({ ...c, [k]: r }))).catch(() => undefined); }}
                    className={`min-h-6 rounded border px-1.5 ${rated[k] === r ? "border-brand text-brand" : "border-line hover:text-ink"}`}>{r === 1 ? "Useful" : "Not useful"}</button>
                ))}
              </p>
            )}
          </div>
        ))}
        {busy && <p className="my-2 animate-pulse text-[12px] text-muted">{busy}…</p>}
        <div ref={end} />
      </div>

      <form onSubmit={(e) => { e.preventDefault(); ask(input); }} className="border-t border-line p-3">
        {engine && (
          <div className="mb-1.5 flex gap-1 text-[11.5px]" role="radiogroup" aria-label="How deep to go on a company">
            {([["deep_research", "Full research"], ["business", "Business only"], ["summary", "Summary"]] as [Mode, string][]).map(([m, l]) => (
              <button type="button" key={m} role="radio" aria-checked={mode_ === m} onClick={() => setMode(m)}
                className={`min-h-6 rounded-full border px-2 ${mode_ === m ? "border-brand font-semibold text-brand" : "border-line text-muted hover:text-ink"}`}>{l}</button>
            ))}
          </div>
        )}
        <textarea value={input} onChange={(e) => setInput(e.target.value)} rows={2} disabled={!ready} autoFocus aria-label="Your question"
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(input); } }}
          placeholder={ready ? "Ask a question (Enter to send, Shift+Enter for a new line)" : `Start ${ASSISTANT} to ask questions`}
          className="w-full resize-none rounded-md border border-line bg-surface px-2 py-1.5 text-[13px] disabled:opacity-50" />
        <div className="mt-1.5 flex items-center gap-2">
          <p className="text-[11px] leading-snug text-muted">Answers describe the data and can be wrong; check the lookups. Not investment advice.{" "}
            {engine ? (engine.language_model ? "Your question and the facts looked up can be sent to OpenAI to write the answer."
              : "Answers are written by rules on this computer.") : status?.mode === "local" ? "Local mode: nothing leaves this computer." : `Your question and the data looked up are sent to ${status?.mode === "openai" ? "OpenAI" : "Anthropic"}\u2019s API.`}</p>
          <span className="flex-1" />
          {busy ? (
            <button type="button" onClick={() => abort.current?.abort()} className="rounded-md border border-line px-3 py-1 text-[12.5px] hover:bg-surface-2">Stop</button>
          ) : (
            <button type="submit" disabled={!input.trim() || !ready}
              className="rounded-md bg-brand px-3 py-1 text-[12.5px] font-semibold text-brand-ink disabled:opacity-40">Ask</button>
          )}
        </div>
      </form>
    </aside>
  );
}
