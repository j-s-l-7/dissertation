/** Plain-language words for the viewer: a fixed glossary (the same definition everywhere, also offered by the
 *  Ask panel), units and frequencies written out, and the headline indicators a country page leads with. */
import type { Freq, Meta, SeriesMeta } from "./types";

/** Country names for display: ranked countries plus reference entries, without the "(reference)" tag. */
export function countryNames(meta: Meta): Map<string, string> {
  return new Map([...meta.countries, ...meta.references].map((c) => [c.iso3, c.name.replace(/\s*\(reference\)$/, "")]));
}

export type Term = { term: string; short: string };

/** One definition per term, written for someone who has never studied finance. */
export const GLOSSARY: Record<string, Term> = {
  rebased: { term: "Rebased to 100", short: "Every line starts at 100 on the first date shown, so growth can be compared. 150 means up 50% since the start." },
  cagr: { term: "Yearly growth (CAGR)", short: "The steady growth each year that would turn the first value into the last one." },
  volatility: { term: "Volatility", short: "How much the value swings up and down, scaled to a year. Higher means a bumpier ride." },
  drawdown: { term: "Worst fall (drawdown)", short: "The biggest drop from a high point to a later low. −40% means it once lost 40% from its peak." },
  correlation: { term: "Correlation", short: "How closely two series move together: +1 always together, 0 unrelated, −1 always opposite." },
  inflation: { term: "Inflation", short: "How much higher consumer prices are than a year earlier." },
  policy_rate: { term: "Central bank rate", short: "The interest rate the central bank sets. It steers what banks charge each other and their customers." },
  bond_yield: { term: "Government bond yield", short: "The yearly return a lender earns by buying a government bond and holding it until it is repaid." },
  spread: { term: "Spread", short: "The gap between two interest rates, in percentage points." },
  carry: { term: "Carry", short: "The extra interest earned by holding one currency instead of another, here compared with the US dollar." },
  pe: { term: "Price to earnings (P/E)", short: "Share prices divided by a year's profits. 20 means buyers pay 20 times one year's profit." },
  earnings_yield: { term: "Earnings yield", short: "A year's profits as a percentage of share prices: the P/E ratio turned upside down." },
  market_cap: { term: "Market value (market cap)", short: "What the whole company is worth on the stock market: share price times the number of shares." },
  dividend_yield: { term: "Dividend yield", short: "Cash paid to shareholders over the past year, as a percentage of the share price." },
  beta: { term: "Beta", short: "How much a share tends to move when its whole market moves. 1 means in step; 2 means twice as much." },
  momentum: { term: "Momentum", short: "The return over the past year, leaving out the latest month." },
  pp: { term: "Percentage points", short: "The plain difference between two percentages: going from 5% to 7% is up 2 percentage points." },
  seasonal: { term: "Seasonally adjusted", short: "Corrected for patterns that repeat every year, like holiday shopping, so months can be compared." },
  current_account: { term: "Current account", short: "Money coming into a country from trade and income, minus money going out. Negative means it spends more abroad than it earns." },
  gov_debt: { term: "Government debt", short: "What the government owes, as a share of the country's yearly output (GDP)." },
  gdp: { term: "GDP", short: "Gross domestic product: the value of everything a country produces in a year." },
  survivorship: { term: "Survivorship bias", short: "Looking only at companies that still exist makes past returns look better than they were, because failures drop out." },
  delisted: { term: "Delisted", short: "No longer traded on the stock exchange, for example after a takeover or a failure." },
};

/** Units as stored -> units in words. Anything not listed is shown as stored. */
const UNIT_WORDS: Record<string, string> = {
  pct: "percent",
  "pct of GDP": "percent of GDP",
  "pct of labour force": "percent of the labour force",
  "pct of working-age": "percent of the working-age population",
  "pct of gov. spending": "percent of government spending",
  "pct of income": "percent of income",
  pp: "percentage points",
  "pp of GDP": "percentage points of GDP",
  bp: "basis points (hundredths of a percent)",
  USD: "US dollars",
  "USD bn": "billions of US dollars",
  "USD millions": "millions of US dollars",
  "USD (2015 prices)": "US dollars at 2015 prices",
  "intl $": "international dollars (adjusted for local prices)",
  "intl $ (2021 PPP)": "international dollars at 2021 prices (adjusted for local prices)",
  share: "share of the total (shown as percent)",
  fraction: "fraction (shown as percent)",
  ratio: "times",
  index: "index number",
  "index points": "index points",
  people: "people",
  "million people": "millions of people",
  "people/km2": "people per square kilometre",
  km2: "square kilometres",
  estimate: "score (higher is better, about −2.5 to +2.5)",
};

export const unitWords = (unit: string) => UNIT_WORDS[unit] ?? unit;

export const FREQ_WORDS: Record<Freq, string> = { D: "daily", M: "monthly", Q: "every quarter", Y: "yearly" };

const PCT_UNITS = new Set(["pct", "pct of GDP", "pct of labour force", "pct of working-age", "pct of gov. spending", "pct of income"]);
const SHARE_UNITS = new Set(["share", "fraction"]);

/** A value with its unit, short enough for a table cell: 5.5%, 1.7 pp, $3.9 tn, 21.3x. */
export function valueText(v: number | null | undefined, unit: string): string {
  if (v == null || !isFinite(v)) return "—";
  // two decimals where they matter (a 5.25% rate), trailing zeros dropped (7.60% -> 7.6%)
  if (PCT_UNITS.has(unit)) return `${Math.abs(v) >= 100 ? v.toFixed(0) : String(+v.toFixed(2)).replace(/^(-?\d+)$/, "$1.0")}%`;
  if (SHARE_UNITS.has(unit)) return `${(v * 100).toFixed(1)}%`;
  if (unit === "pp" || unit === "pp of GDP") return `${v.toFixed(2)} pp`;
  if (unit === "ratio") return `${v.toFixed(1)}x`;
  if (unit === "USD bn") return big(v * 1e9, "$");
  if (unit === "USD millions") return big(v * 1e6, "$");
  if (unit === "USD" || unit === "USD (2015 prices)") return big(v, "$");
  if (unit === "million people") return `${big(v * 1e6, "")}`;
  if (unit === "people") return big(v, "");
  return big(v, "");
}

function big(v: number, prefix: string): string {
  const a = Math.abs(v);
  const sign = v < 0 ? "−" : "";
  if (a >= 1e12) return `${sign}${prefix}${(a / 1e12).toFixed(2)} tn`;
  if (a >= 1e9) return `${sign}${prefix}${(a / 1e9).toFixed(1)} bn`;
  if (a >= 1e6) return `${sign}${prefix}${(a / 1e6).toFixed(1)} m`;
  const d = a >= 1000 ? 0 : a >= 100 ? 1 : 2;
  return `${sign}${prefix}${a.toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d })}`;
}

/** The change from a year earlier, in words a reader can say aloud: "up 0.4 pp", "down 3.1%". */
export function changeText(last: number | null, before: number | null, unit: string): { text: string; dir: "up" | "down" | "flat" } | null {
  if (last == null || before == null || !isFinite(last) || !isFinite(before)) return null;
  const levelUnit = PCT_UNITS.has(unit) || SHARE_UNITS.has(unit) || unit.startsWith("pp") || unit === "estimate";
  if (levelUnit) {
    const d = (last - before) * (SHARE_UNITS.has(unit) ? 100 : 1);
    if (Math.abs(d) < 0.005) return { text: "no change", dir: "flat" };
    return { text: `${d > 0 ? "up" : "down"} ${Math.abs(d).toFixed(unit === "estimate" ? 2 : 1)} ${unit === "estimate" ? "points" : "pp"}`, dir: d > 0 ? "up" : "down" };
  }
  // a ratio means nothing when a value is zero or negative (a deficit, net flows): give the plain difference
  if (before <= 0 || last <= 0) {
    const d = last - before;
    if (d === 0) return { text: "no change", dir: "flat" };
    return { text: `${d > 0 ? "up" : "down"} ${valueText(Math.abs(d), unit)}`, dir: d > 0 ? "up" : "down" };
  }
  const r = last / before - 1;
  if (Math.abs(r) < 0.0005) return { text: "no change", dir: "flat" };
  return { text: `${r > 0 ? "up" : "down"} ${Math.abs(r * 100).toFixed(1)}%`, dir: r > 0 ? "up" : "down" };
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** The period a value belongs to, in the series' own frequency: "Sep 2026", "Q3 2026", "2025", "11 Dec 2026". */
export function periodText(date: string | null | undefined, freq: Freq | undefined): string {
  if (!date) return "—";
  const [y, m, d] = date.slice(0, 10).split("-").map(Number);
  if (freq === "Y") return String(y);
  if (freq === "Q") return `Q${Math.ceil(m / 3)} ${y}`;
  if (freq === "M") return `${MONTHS[m - 1]} ${y}`;
  return `${d} ${MONTHS[m - 1]} ${y}`;
}

/** Headline indicators for a country page. Each lists code suffixes in order of preference; the most recent one stored wins. */
export type Headline = { key: string; label: string; theme: string; suffixes: string[]; explain: string; term?: string };
export const HEADLINES: Headline[] = [
  { key: "growth", label: "Economic growth", theme: "Economy", suffixes: ["MAC.GDPGR", "WEO.GDPGR"], explain: "How much more the economy produced than the year before, after taking out price rises.", term: "gdp" },
  { key: "gdp", label: "Size of the economy", theme: "Economy", suffixes: ["WEO.GDP_USD"], explain: "Everything the country produces in a year, in US dollars.", term: "gdp" },
  { key: "income", label: "Income per person", theme: "Economy", suffixes: ["WEO.GDPPC_USD", "MAC.GDPPC"], explain: "The size of the economy divided by the population, in US dollars." },
  { key: "unemp", label: "Unemployment", theme: "Jobs", suffixes: ["IMF.UNEMP_Q", "MAC.UNEMP", "WEO.UNEMP"], explain: "Share of people who want a job but do not have one." },
  { key: "pop", label: "Population", theme: "Economy", suffixes: ["WEO.POP", "MAC.POP"], explain: "Number of people living in the country." },
  { key: "infl", label: "Inflation", theme: "Prices", suffixes: ["IMF.CPI_YOY", "CPI.M_YOY", "MAC.CPI", "WEO.CPI"], explain: "How much higher consumer prices are than a year earlier.", term: "inflation" },
  { key: "policy", label: "Central bank rate", theme: "Money and rates", suffixes: ["RATE.POLICY"], explain: "The interest rate set by the central bank.", term: "policy_rate" },
  { key: "rate3m", label: "3-month interest rate", theme: "Money and rates", suffixes: ["RATE.3M"], explain: "What banks charge each other to borrow for three months." },
  { key: "yld10", label: "10-year government bond yield", theme: "Money and rates", suffixes: ["YLD.10Y"], explain: "The yearly return on lending to the government for ten years.", term: "bond_yield" },
  { key: "fx", label: "Exchange rate", theme: "Currency", suffixes: ["FXBM."], explain: "Local currency units for one US dollar (monthly average). A rise means the currency got weaker." },
  { key: "ca", label: "Current account", theme: "Trade and government", suffixes: ["MAC.CA", "WEO.CA"], explain: "Money in from trade and income minus money out, as a share of the economy.", term: "current_account" },
  { key: "debt", label: "Government debt", theme: "Trade and government", suffixes: ["MAC.GGDEBT", "MAC.DEBT"], explain: "What the government owes, as a share of the economy.", term: "gov_debt" },
  { key: "budget", label: "Government budget balance", theme: "Trade and government", suffixes: ["MAC.GGBAL", "MAC.FISCAL"], explain: "Government income minus spending, as a share of the economy. Negative means it borrows." },
  { key: "index", label: "Main stock index", theme: "Stock market", suffixes: ["IDX.SPX", "IDX.NIFTY", "IDX."], explain: "The country's main stock market index, in local currency points." },
  { key: "pe", label: "Price to earnings", theme: "Stock market", suffixes: ["VAL.PE"], explain: "Share prices divided by a year's company profits, for the whole market.", term: "pe" },
  { key: "ey", label: "Earnings yield", theme: "Stock market", suffixes: ["EQ.EARN_YIELD"], explain: "A year's company profits as a percentage of share prices.", term: "earnings_yield" },
];

/** The stored series for one headline in one country (the latest-ending of its candidates). Index codes must be broad indices. */
export function headlineSeries(h: Headline, iso3: string, series: SeriesMeta[]): SeriesMeta | null {
  const found: { s: SeriesMeta; order: number }[] = [];
  for (const s of series) {
    if (s.country_iso3 !== iso3) continue;
    const rest = s.code.slice(iso3.length + 1);
    h.suffixes.forEach((suf, order) => {
      const hit = suf.endsWith(".") ? rest.startsWith(suf) : rest === suf;
      if (!hit) return;
      if (h.key === "index" && s.layer !== "indices_broad") return;
      found.push({ s, order });
    });
  }
  if (!found.length) return null;
  // indices: the named benchmark first, then the longest history; others: the latest end date, then the earlier suffix
  if (h.key === "index") found.sort((a, b) => a.order - b.order || b.s.n_obs - a.s.n_obs);
  else found.sort((a, b) => (b.s.last_date ?? "").localeCompare(a.s.last_date ?? "") || a.order - b.order);
  return found[0].s;
}
