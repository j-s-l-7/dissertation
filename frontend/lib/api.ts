import type { BacktestRow, Completion, DeepLearning, KnownIssue, ModelRun, ModelRunInfo, Regimes, Scorecard, ChatEvent, ChatStatus, CompanyFacets, CompanyPage, CompanyPrices, CoverageRow, Financials, Heatmap, MarketIndex, Meta, ObsResponse, Profile, VerifySummary } from "./types";

// Same client shape as the Rebirth Assistant frontend. The API runs locally:
//   cd dissertation && ../venv/bin/python -m country_data serve
export const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000/api";

export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, init);
  if (!res.ok) {
    let message = res.statusText;
    try {
      const body = await res.json();
      message = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? body);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(message || `Request failed (${res.status})`, res.status);
  }
  return res.json() as Promise<T>;
}

export const getMeta = () => api<Meta>("/meta");
/** Data freshness for the warning banner (GET /api/ops). */
export type Ops = {
  gate: { status: "ok" | "fail" | "no runs"; cause: "network" | "sources" | null; checked_at: string;
    layers_failed: { layer: string; reason: string }[] } | null;
  supervisor_heartbeat_age_s: number | null;
  quality: { as_of: string; quality: number; quality_core: number } | null;
  coverage: { as_of: string; share: number; share_cautious: number } | null;
};
export const getOps = () => api<Ops>("/ops");
/** The project at a glance (GET /api/project), for the Project page. */
export type Project = {
  as_of: string;
  summary: string;
  database: { as_of: string | null; series: number | null; values: number | null; economies: number | null;
    first_date: string | null; companies: number | null; markets: number | null; price_rows: number | null;
    report_facts: number | null; earnings_texts: number | null; coverage: number | null; coverage_as_of: string | null;
    quality: number | null; quality_as_of: string | null };
  refresh: { last_daily: string | null; last_weekly: string | null; paused_until: string | null;
    heartbeat_age_s: number | null; gate: string | null; gate_cause: string | null };
  model: { name: string; base: string | null; trained_at: string | null; examples: number | null; steps: number | null;
    hours: number | null; serving: boolean;
    scores: { condition: string; trained: boolean; set: string; n: number; full: number | null; tool: number | null; json: number | null }[] };
  newsletter: { name: string | null; web: string | null; go_live: string; languages: string[]; weekly_job_on: boolean;
    issues_built: number;
    latest: { date: string; number: number; subject: string; url: string | null; errors: number; held: boolean } | null };
  code: { branch: string; commit: string; committed: string; pushed: boolean };
  reports: { title: string; updated: string | null; path: string }[];
  decisions: { title: string; detail: string }[];
};
export const getProject = () => api<Project>("/project");
/** The owner's market shortlist (GET /api/candidates): each market's category and the quantity and quality of its data. */
export type CandidateMarket = {
  iso3: string; name: string; category: string; region: string; note: string | null;
  series: number; series_on_time: number | null; series_high_freq: number; values: number; first_year: number | null;
  companies: number; home_listed: number | null; prices_from: string | null; newest_price: string | null;
  suspect: number | null; thin: number | null; check_failed: number | null; delisted: number | null;
  jumps: Record<string, number>; corrected: number;
  reports: string[]; open_issues: string[]; blocked: string[]; handled: string[]; stability: number | null; stability_year: number | null;
};
export type Candidates = { as_of: string | null; categories: string[]; markets: CandidateMarket[];
  excluded: { iso3: string; name: string; reason: string }[] };
export const getCandidates = () => api<Candidates>("/candidates");
/** One market's large price jumps (GET /api/jumps/{iso3}): real or error, the evidence, and the likely reason. */
export type PriceJump = { symbol: string; name: string | null; date: string; kind: string; size: string; verdict: "real" | "error" | "unclear";
  proven: boolean; why: string; reason: string | null; reason_kind: string | null; reason_link: string | null };
export type JumpList = { iso3: string; counts: Record<string, number>; corrected: number; explained: number; jumps: PriceJump[] };
export const getJumps = (iso3: string) => api<JumpList>(`/jumps/${iso3}`);
export const getObs = (codes: string[], inr: boolean) =>
  api<ObsResponse>(`/obs?codes=${encodeURIComponent(codes.join(","))}&inr=${inr}`);
export const getProfile = (iso3: string) => api<Profile>(`/profile/${iso3}`);
/** Completion per country; the API computes it in the background, so a 503 right after start means "retry soon". */
export const getCompletion = () => api<Completion>("/completion");
export const exportUrl = (codes: string[], inr: boolean) =>
  `${API_BASE}/export.csv?codes=${encodeURIComponent(codes.join(","))}&inr=${inr}`;

export type CompanyQuery = Record<string, string[]> & { q?: string[] };
const qs = (f: Record<string, string[]>) =>
  Object.entries(f).filter(([, v]) => v.length).map(([k, v]) => `${k}=${encodeURIComponent(v.join(","))}`).join("&");
/** Numeric screener ranges, e.g. { ret_1y: [0.1, null] } -> "ret_1y:0.1:" */
export type Ranges = Record<string, [number | null, number | null]>;
const rq = (r: Ranges) => {
  const spec = Object.entries(r).filter(([, [lo, hi]]) => lo != null || hi != null)
    .map(([k, [lo, hi]]) => `${k}:${lo ?? ""}:${hi ?? ""}`).join(",");
  return spec ? `&ranges=${encodeURIComponent(spec)}` : "";
};
export const getCompanies = (f: Record<string, string[]>, sort: string, desc: boolean, limit: number, offset: number, r: Ranges = {}) =>
  api<CompanyPage>(`/companies?${qs(f)}&sort=${sort}&desc=${desc}&limit=${limit}&offset=${offset}${rq(r)}`);
export const getCompanyFacets = (f: Record<string, string[]>, r: Ranges = {}) => api<CompanyFacets>(`/companies/facets?${qs(f)}${rq(r)}`);
export const getCoverage = () => api<CoverageRow[]>("/coverage");
export const getHeatmap = (window: string, stat: string, ccy: string) =>
  api<Heatmap>(`/markets/heatmap?window=${window}&stat=${stat}&ccy=${ccy}`);
export const getMarketIndex = (iso3: string, sector: string, stat: string, ccy: string) =>
  api<MarketIndex>(`/markets/index?iso3=${iso3}&sector=${encodeURIComponent(sector)}&stat=${stat}&ccy=${ccy}`);
export const getCompanyPrices = (symbol: string, inr: boolean) =>
  api<CompanyPrices>(`/company/${encodeURIComponent(symbol)}/prices?inr=${inr}`);
export const getVerify = () => api<VerifySummary>("/verify");
export const getCompanyFinancials = (symbol: string) =>
  api<Financials>(`/company/${encodeURIComponent(symbol)}/financials`);

export const getChatStatus = () => api<ChatStatus>("/chat/status");
export const resetChat = (sessionId: string) =>
  api<{ ok: boolean }>("/chat/reset", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ session_id: sessionId }) });

/** Ask a question; each server-sent event is passed to onEvent as it arrives (POST, so fetch + stream reader). */
export async function streamChat(
  body: { message: string; session_id: string | null; context?: Record<string, unknown>; focus?: Record<string, unknown> | null },
  onEvent: (e: ChatEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(`${API_BASE}/chat`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal,
  });
  if (!res.ok || !res.body) throw new ApiError(`Chat request failed (${res.status})`, res.status);
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += value;
    let i: number;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const frame = buf.slice(0, i);
      buf = buf.slice(i + 2);
      for (const line of frame.split("\n")) {
        if (line.startsWith("data: ")) onEvent(JSON.parse(line.slice(6)) as ChatEvent);
      }
    }
  }
}

export const getScorecard = (year?: number) => api<Scorecard>(`/scorecard${year ? `?year=${year}` : ""}`);
export const getScorecardBacktest = () => api<{ rows: BacktestRow[] }>("/scorecard/backtest");

export const getModelRuns = () => api<{ runs: ModelRunInfo[] }>("/models/runs");
export const getModelRun = (id: string) => api<ModelRun>(`/models/run/${encodeURIComponent(id)}`);
export const getRegimes = (months = 240) => api<Regimes>(`/regimes?months=${months}`);
export const getDeepLearning = () => api<DeepLearning>("/dl");
export const getIssues = () => api<{ issues: KnownIssue[] }>("/issues");
