import { ApiError } from "./api";
import type { ChatEvent } from "./types";

// The India research engine has its own local API (in the model repository: `ideation serve`). It sends finished text:
// numbers arrive formatted, so this app never rounds, scales or labels one.
export const RESEARCH_BASE = process.env.NEXT_PUBLIC_RESEARCH_URL ?? "http://127.0.0.1:8100";

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${RESEARCH_BASE}${path}`, init);
  } catch {
    throw new ApiError("The research engine is not running.", 0);
  }
  const body = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(typeof body?.detail === "string" ? body.detail : res.status === 422 ? "One of the values is missing or not valid." : `Request failed (${res.status})`, res.status);
  return body as T;
}
const post = <T,>(path: string, body: unknown) =>
  call<T>(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export type Check = { status: "good" | "bad" | "neutral"; label: string; text: string; weight: number };
export type Fact = { key: string; label: string; value: string; as_of: string | null; source: string; note: string };
export type TableData = { name: string; title: string; columns: { label: string; number: boolean }[]; rows: string[][]; as_of: string | null; source: string; note: string };
export type Quote = { topic: string; text: string; speaker: string; cite: string; date: string | null };
export type SectionData = { name: string; title: string; lines: string[]; checks: Check[]; facts: Fact[]; tables: TableData[]; quotes: Quote[]; gaps: { label: string; reason: string }[] };
export type Dossier = { company_id: number; symbol: string; name: string; as_of: string; sections: SectionData[] };
export type Action = "NEW" | "WATCH" | "HOLD" | "EXIT" | "AVOID";
export type Decision = { company_id: number; symbol: string; name: string; horizon: "1Y" | "3M"; action: Action; list?: Action; side: string; rank: number | null;
  issued: string | null; excess: string; reasons: string[]; cells: string[] };
export type Pack = { as_of: string; written: string; draft: boolean; columns: string[]; decisions: Decision[]; memos: Record<string, string>;
  market: Dossier; risk: Dossier | null; record: string; model_note: string; rules: string[]; gates: { name: string; ok: boolean; detail: string }[];
  unranked: { symbol: string; name: string; group: string; mcap: string; why: string }[] };
export type ResearchStatus = { prices_to: string; companies: number; latest_pack: { as_of: string; draft: boolean } | null; language_model: boolean;
  chat_usd: number; chat_cap_usd: number; country_data: boolean };
export type Hit = { company_id: number; symbol: string; name: string; group: string };
export type Prices = { symbol: string; dates: string[]; close: (number | null)[]; sma50: (number | null)[]; sma200: (number | null)[] };
export type DocHit = { text: string; cite: string; date: string | null; heading: string; matched_by: string[] };
export type Alert = { alert_id: number; text: string; holds: boolean; note: string };
export type Mode = "deep_research" | "business" | "summary";

const e = encodeURIComponent;
export const getResearchStatus = () => call<ResearchStatus>("/api/status");
export const getPacks = () => call<{ as_of: string; draft: boolean }[]>("/api/packs");
export const getPack = (asOf?: string) => call<Pack>(`/api/pack${asOf ? `?as_of=${e(asOf)}` : ""}`);
export const findCompanies = (q: string) => call<Hit[]>(`/api/companies?q=${e(q)}`);
export const getDossier = (symbol: string) => call<Dossier>(`/api/company/${e(symbol)}`);
export const getPrices = (symbol: string) => call<Prices>(`/api/company/${e(symbol)}/prices`);
export const searchFilings = (symbol: string, q: string) => call<{ hits: DocHit[] }>(`/api/docs-search?symbol=${e(symbol)}&q=${e(q)}`);
export type Digest = { symbol: string; label: string; text: string; parts: { pages: string; text: string }[] };
export const getDigest = (symbol: string, doc: string) => call<Digest>(`/api/docs-summary?symbol=${e(symbol)}&doc=${doc}`);
export type TaxLot = { symbol: string; buy_date: string; sell_date: string; quantity: string; buy_price: string; sell_price: string; charges: string };
export const taxOn = (lots: TaxLot[], total_income: string | null) => post<{ steps: string[]; assumptions: string[] }>("/api/tax/calculate", { lots, total_income });
export const getMarket = () => call<Dossier>("/api/market");
export const getRisk = (capital: number) => call<Dossier>(`/api/risk?capital=${capital}`);
export const getIndex = (symbols: string, weight: string) => call<Dossier>(`/api/index?symbols=${e(symbols)}&weight=${weight}`);
export const runScreen = (q: string) => call<{ title: string; table: TableData }>(`/api/screen?q=${e(q)}`);
export const getRecord = () => call<{ markdown: string }>("/api/record");
export const getAlerts = () => call<Alert[]>("/api/alerts");
export const addAlert = (a: { symbol: string; measure: string; above: boolean; level: number }) => post<{ alert_id: number }>("/api/alerts", a);
export const dropAlert = (id: number) => call<{ ok: boolean }>(`/api/alerts/${id}`, { method: "DELETE" });
export const sendFeedback = (question: string, rating: 1 | -1, session_id: string | null) => post<{ ok: boolean }>("/api/feedback", { question, rating, session_id });
export const deskFor = (q: string, sid: string | null) =>
  call<{ desk: "research" | "country" }>(`/api/route?q=${e(q)}${sid ? `&sid=${e(sid)}` : ""}`).then((r) => r.desk).catch(() => "country" as const);

/** Ask the research engine; one JSON event a line, passed on as it arrives. */
export async function streamResearch(body: { query: string; analysis_mode: Mode; session_id: string | null }, onEvent: (e: ChatEvent) => void, signal?: AbortSignal) {
  const res = await fetch(`${RESEARCH_BASE}/api/chat/stream`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal });
  if (!res.ok || !res.body) throw new ApiError(res.status === 429 ? "Too many questions; wait a minute." : `Chat request failed (${res.status})`, res.status);
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    const lines = (buf + value).split("\n");
    buf = lines.pop() ?? "";
    for (const line of lines) if (line.trim()) onEvent(JSON.parse(line) as ChatEvent);
  }
}
