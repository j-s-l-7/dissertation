export type Freq = "D" | "M" | "Q" | "Y";

export type SeriesMeta = {
  code: string;
  country_iso3: string;
  layer: string;
  name: string;
  source: string;
  source_code: string;
  unit: string;
  currency: string;
  freq: Freq;
  kind: string;
  licence: string;
  n_obs: number;
  first_date: string | null;
  last_date: string | null;
  non_positive: number;
  max_gap_days: number | null;
  retrieved_at: string;
  // taxonomy (country_data/core/taxonomy.py)
  stage: number;
  domain: string;
  category: string;
  subcategory: string;
  instrument: string;
  region: string;
  sub_region: string;
  coverage: string;
  income: string;
  licence_class: string;
  sector?: string;
  industry_detail?: string;
  native_scheme?: string;
  gov_level?: string;
  tenor?: string;
  currency_code?: string;
  pricing?: string;
};

export type Company = {
  symbol: string;
  name: string | null;
  iso3: string;
  exchange: string;
  exchange_name: string | null;
  currency: string;
  sector: string;
  industry: string;
  security_type: string;
  listing_type: "primary" | "secondary";
  primary_symbol: string | null;
  listing_rule: string | null;
  size: string;
  market_cap_usd: number | null;
  first_trade_date: string | null;
  reports_in_foreign_ccy: boolean | null;
  has_prices: boolean;
  // Listed (Yahoo) or Delisted (exchange files: China, Taiwan, Brazil), the price source and how it is adjusted
  status: "Listed" | "Delisted";
  exit_date: string | null;
  source: string;
  adjustment: string | null;
  // company_stats.parquet (null until prices are fetched and built)
  quality: "Clean" | "Flagged" | "Unadjusted" | "No prices yet";
  last_date: string | null;
  n_days: number | null;
  first_year: number | null;
  ret_1y: number | null;
  ret_3y: number | null;
  ret_5y: number | null;
  ret_10y: number | null;
  ret_full_ann: number | null;
  vol_1y: number | null;
  vol_5y: number | null;
  max_drawdown: number | null;
  traded_value_3m_usd: number | null;
  div_yield_ttm: number | null;
  spikes: number | null;
  extreme_months: number | null;
  // latest monthly characteristics (price-based) and US-only extras
  char_month: string | null;
  mom_12_1: number | null;
  beta_36m: number | null;
  spread_ar_12m: number | null;
  amihud_3m: number | null;
  insider_net_6m: number | null;
  short_ratio_3m: number | null;
  inst_holders?: number | null;
  inst_breadth_chg?: number | null;
  tw_short_to_margin?: number | null;
  tw_margin_chg_3m?: number | null;
  in_promoter_pct?: number | null;
  in_fii_pct?: number | null;
  in_dii_pct?: number | null;
  in_promoter_chg_1y?: number | null;
  in_fii_chg_1y?: number | null;
  in_holders_growth_1y?: number | null;
  roe_5y: number | null;
  roe_min_5y: number | null;
  rev_cagr_5y: number | null;
  compounder: string;
  roe_check: string;
  jumps_50: number | null;
  zero_volume_share: number | null;
};

export type CompanyPage = { total: number; rows: Company[] };
export type FacetValue = { value: string; count: number; sector?: string };
export type CompanyFacets = Record<"iso3" | "status" | "exchange" | "sector" | "industry" | "security_type" | "listing_type" | "size" | "quality" | "source" | "compounder" | "roe_check", FacetValue[]> & { total: number };

export type CoverageRow = {
  iso3: string;
  listed: number;
  primary_common: number;
  with_prices: number;
  primary_common_with_prices: number;
  daily_rows: number;
  earliest: string | null;
  median_first_year: number | null;
  delisted_with_prices: number;
  delisted_adjusted: number;
  known_exits_no_prices: number | null;
};

/** SEC annual figures, as first filed: metric -> fiscal year end -> value. */
export type FinValue = { value: number; unit: string; filed: string; form: string };
export type Financials = {
  symbol: string;
  cik: string;
  sec_name: string | null;
  fiscal_year_ends: string[];
  metrics: Record<string, Record<string, FinValue>>;
  note: string;
};

/** One server-sent event from POST /api/chat. */
export type ChatEvent =
  | { type: "session"; id: string }
  | { type: "status"; text: string }
  | { type: "text"; text: string }
  | { type: "tool_start"; id: string; name: string }
  | { type: "tool_result"; id: string; name: string; summary: string; ok: boolean }
  | { type: "sources"; items: { kind: string; symbol: string; name: string }[] }
  | { type: "done"; stop_reason: string }
  | { type: "timing"; seconds: number }
  | { type: "error"; message: string; code?: string };
export type ChatStatus = { configured: boolean; model: string; mode?: "claude" | "openai" | "local" | "none" };

export type HeatCell = { iso3: string; sector: string; value: number; n: number; months: number };
export type Heatmap = { cells: HeatCell[]; as_of: string | null; window: string; stat: string; ccy: string };
export type MarketIndex = { dates: string[]; values: number[]; n: number[] };
export type CompanyPrices = {
  symbol: string;
  name: string | null;
  unit: string;
  dates: string[];
  close: number[];
  adj_close: number[];
  volume: (number | null)[];
};

export type Country = {
  rank: number;
  iso3: string;
  name: string;
  relevance: number;
  time_to_data: number;
  score: number;
  access: string;
  routes: string[];
};

export type Stage = { stage: number; name: string; layers: string[] };

export type Meta = {
  series: SeriesMeta[];
  countries: Country[];
  references: { iso3: string; name: string }[];
  stages: Stage[];
};

export type ObsSeries = { unit: string; dates: string[]; values: number[] };
export type ObsResponse = Record<string, ObsSeries>;

export type ProfileRow = {
  code: string;
  layer: string;
  name: string;
  unit: string;
  kind: string;
  last_date: string;
  last: number | null;
  year_ago: number | null;
};

export type TextSnap = {
  country_iso3: string;
  kind: string;
  asof: string;
  title: string;
  revid: number;
  rev_timestamp: string;
  url: string;
  text: string;
  n_words: number;
  retrieved_at: string;
};

export type Leader = { title: string; person: string; cia_updated: string | null };

export type GeoFacts = {
  capital: string | null;
  lat: number;
  lon: number;
  km_to_new_delhi: number;
  landlocked: boolean;
} | null;

export type Profile = {
  series: ProfileRow[];
  politics: TextSnap[];
  geography: TextSnap[];
  geo_facts: GeoFacts;
  leaders: Leader[];
};

export const LAYER_LABELS: Record<string, string> = {
  indices_broad: "Broad indices",
  indices_monthly: "Share prices (monthly: OECD, IMF)",
  macro_monthly: "Monthly macro (BIS, IMF: prices, production, reserves, trade, money)",
  macro_quarterly: "Quarterly macro (IMF: GDP, unemployment)",
  fx: "FX vs USD (Yahoo)",
  fx_official: "FX vs EUR (ECB official)",
  fx_bis: "FX vs USD (BIS official, daily)",
  fx_bis_monthly: "FX vs USD (BIS official, monthly)",
  etf_country: "Country ETFs (USD, NSE IX investable)",
  indices_sector: "Sectors",
  commodities: "Commodities (daily futures)",
  commodities_monthly: "Commodities (monthly, Pink Sheet)",
  rates: "Policy and 3M rates",
  rates_daily: "Policy rate (daily)",
  yields: "10Y yields (monthly)",
  yields_daily: "Yields (daily)",
  credit: "Spread vs US 10Y",
  political: "Governance (WGI)",
  political_monthly: "Policy uncertainty (EPU)",
  geographic: "Geography",
  macro: "Economy and demographics",
};

export const ACCESS_LABELS: Record<string, string> = {
  now: "Live",
  now_press: "Live (press)",
  announced: "Announced",
  indirect: "Via funds",
};

export type VerifyRow = { iso3: string; check: string; checked: number; failed: number; median_diff: number | null };
export type VerifySummary = { rows: VerifyRow[]; as_of: string | null };

/** Country scorecard (GET /api/scorecard). */
export type ScoreRule = { id: string; title: string; unit: string };
export type ScoreCell = { iso3: string; rule: string; value: number | null; score: number | null };
export type ScoreTotal = { iso3: string; total: number | null; rules_scored: number; as_of: string;
  fwd_1y: number | null; fwd_3y: number | null; fwd_5y: number | null };
export type Scorecard = { year: number; years: number[]; as_of: string | null; rules: ScoreRule[]; cells: ScoreCell[]; totals: ScoreTotal[] };
export type BacktestRow = { rule: string; horizon_years: number; dates: number; mean_rank_corr: number; t_stat: number | null;
  t_stat_nw: number | null; share_positive: number; top_minus_bottom_third_pct_pa: number | null };

// ---- model runs and market regimes
export type RunStatus = {
  checked: string;
  valid_models: string[];
  invalid_models: string[];
  invalid_metrics: string[];
  summary: string;
  superseded_by: string | null;
  supersedes?: string;
};
export type ModelRunInfo = { run_id: string; test_years: [number, number]; models: string[]; held_out: string[]; hours: number; status: RunStatus | null };
export type Summ = { months: number; mean?: number; t_nw?: number; ann_mean?: number; sharpe?: number | null };
export type ModelRun = {
  run_id: string;
  models: string[];
  rows: { model: string; iso3: string; ic: number; t: number; months: number }[];
  pooled: Record<string, { rank_ic?: Summ } & Record<string, unknown>>;
  /** Decile long-short per model and market ("pooled" = equal weight across markets), gross and net of costs. */
  portfolios?: ({ model: string; iso3: string } & Partial<Record<"gross" | "net" | "net_ex_illiquid" | "gross_capped", Summ>>)[];
  portfolio_note?: string | null;
  status: RunStatus | null;
};
export type RegimeRow = {
  iso3: string; code: string; first: string; last: string;
  hill_tail_index: number; ann_vol: number; garch_latest_vol_ann: number; garch_longrun_vol_ann: number;
  garch_half_life_days: number; gjr_gamma: number;
  months: number; mean_low: number; mean_high: number; vol_low: number; vol_high: number;
  duration_low_months: number; duration_high_months: number; share_high: number;
  p_high_latest: number; p_month: string;
};
export type Regimes = { rows: RegimeRow[]; history: Record<string, number[]>; history_end: Record<string, string> };

// ---- exploratory deep-learning tier (config/dl_prereg.toml)
export type DlLoss = { qlike: number; mse_log: number; dm_t_vs_har?: number };
export type DlSequence = {
  markets: Record<string, { days: number } & Record<"har" | "garch" | "lstm" | "dlinear", DlLoss>>;
  pooled: Record<string, { qlike: number; mse_log: number; markets_beating_har_dm_p05?: string }>;
};
export type DlGraph = {
  months: number;
  models: Record<string, { rank_ic: number; t_nw: number; seed_ic_min: number | null; seed_ic_max: number | null }>;
  decision: { gcn_minus_mlp: { mean: number; t_nw: number }; gcn_minus_gcn_shuffled: { mean: number; t_nw: number }; gcn_shows_value: boolean };
};
export type DlAllocation = {
  months: number; best_rule: string;
  rules: Record<string, { sharpe: number; ann_return: number }>;
  agents: Record<string, { sharpe_by_seed: Record<string, number>; median_seed_sharpe: number; deflated: { dsr: number; n_trials: number }; beats_rules: boolean }>;
};
export type DlPhysics = { k: number; theta: number; sigma: number; max_abs_price_error: number; mean_abs_yield_error_bp: number; max_abs_yield_error_bp: number };
export type DlEvalCell = { n: number; prefix_tokens: number; json_valid: number; name: number; required: number; stated_optional: number; schema_valid: number; full: number };
export type DeepLearning = {
  sequence: DlSequence | null; graph: DlGraph | null; allocation: DlAllocation | null; physics: DlPhysics | null;
  language_model: { eval: Record<string, Record<string, DlEvalCell>> | null; train: { seconds_per_step?: number; steps?: number; examples?: number } | null };
};

export type KnownIssue = { id: string; market: string; period: string; found: string; mechanism: string; effect: string; status: "fixed" | "screened" | "open" | "documented"; fix: string };

// Completion per country (/api/completion, country_data/quality/completion.py)
export type CompletionComponent = "series" | "companies" | "filings";
/** Item counts of one component for one country. stored + running + waiting = what can be obtained. */
export type CompletionPart = {
  stored: number;
  behind: number;       // stored, but ends earlier than the usual publication lag (counted in stored)
  running: number;      // a job running now will reach these
  waiting: number;      // no running job covers these
  unavailable: number;  // the source answered without data (outside the bar)
  eta_s: number | null; // seconds until the running job reaches this country's last pending item
  unknown_eta: boolean; // a job covers them but has not stored anything yet, so it has no pace
};
export type CompletionRow = {
  iso3: string;
  name: string;
  coverage: string;
  income: string;
  region: string;
  series: CompletionPart | null;
  companies: CompletionPart | null;
  companies_no_source: boolean;
  filings: CompletionPart | null;
};
export type CompletionJob = {
  component: CompletionComponent;
  pid: number;
  job: string;
  started: string;
  done: number;
  total: number;
  per_min: number | null;
  eta_s: number | null;
};
export type Completion = {
  as_of: string;
  refreshing: boolean;
  jobs: CompletionJob[];
  schedule: Record<CompletionComponent, { label: string; at: string | null }>;
  countries: CompletionRow[];
};
