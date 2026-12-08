import type { SeriesMeta } from "./types";

/** Fetch-time checks shown in Data quality and used by the Quality filter. */
export const STALE_DAYS = { D: 10, M: 95, Q: 280, Y: 800 } as const;

export function staleDays(s: SeriesMeta): number | null {
  return s.last_date ? Math.round((Date.now() - Date.parse(s.last_date)) / 86_400_000) : null;
}

export function seriesFlags(s: SeriesMeta): string[] {
  const stale = staleDays(s);
  return [
    s.non_positive > 0 && `${s.non_positive} non-positive values`,
    stale != null && stale > STALE_DAYS[s.freq] && `stale ${stale} days`,
    (s.max_gap_days ?? 0) > (s.freq === "D" ? 30 : s.freq === "M" ? 70 : s.freq === "Q" ? 200 : 800) && `gap of ${s.max_gap_days} days`,
  ].filter(Boolean) as string[];
}

/** Every filter on the series browser. Empty string / 0 = not filtering on that field. */
export type SeriesFilter = {
  stage: number;
  layer: string;
  domain: string;
  category: string;
  subcategory: string;
  region: string;
  sub_region: string;
  coverage: string;
  income: string;
  freq: string;
  source: string;
  instrument: string;
  licence_class: string;
  sector: string;
  gov_level: string;
  startsBy: number;
  quality: "" | "flagged" | "clean";
};

export const EMPTY_FILTER: SeriesFilter = {
  stage: 0, layer: "", domain: "", category: "", subcategory: "", region: "", sub_region: "", coverage: "", income: "", freq: "",
  source: "", instrument: "", licence_class: "", sector: "", gov_level: "", startsBy: 0, quality: "",
};

/** Text fields matched by equality against the series' own value. */
export const TEXT_FIELDS = ["layer", "domain", "category", "subcategory", "region", "sub_region", "coverage", "income", "freq", "source",
  "instrument", "licence_class", "sector", "gov_level"] as const;
export type TextField = (typeof TEXT_FIELDS)[number];

/** Changing a parent clears its children, so a stale child never hides everything. */
export const CHILDREN: Partial<Record<keyof SeriesFilter, (keyof SeriesFilter)[]>> = {
  stage: ["layer"],
  domain: ["category", "subcategory", "sector", "gov_level"],
  category: ["subcategory"],
  region: ["sub_region"],
};

export function matches(s: SeriesMeta, f: SeriesFilter, country: string | null, skip?: keyof SeriesFilter): boolean {
  if (country && s.country_iso3 !== country) return false;
  if (skip !== "stage" && f.stage && s.stage !== f.stage) return false;
  for (const k of TEXT_FIELDS) {
    if (k !== skip && f[k] && (s[k] ?? "") !== f[k]) return false;
  }
  if (skip !== "startsBy" && f.startsBy && !(s.first_date && +s.first_date.slice(0, 4) <= f.startsBy)) return false;
  if (skip !== "quality" && f.quality) {
    const flagged = seriesFlags(s).length > 0;
    if ((f.quality === "flagged") !== flagged) return false;
  }
  return true;
}

/** Counts per value of `field` over series that pass every other active filter (standard faceted search). */
export function facetCounts(series: SeriesMeta[], f: SeriesFilter, country: string | null, field: TextField): [string, number][] {
  const m = new Map<string, number>();
  for (const s of series) {
    if (!matches(s, f, country, field)) continue;
    const v = s[field];
    if (v) m.set(String(v), (m.get(String(v)) ?? 0) + 1);
  }
  return [...m.entries()].sort((a, b) => a[0].localeCompare(b[0]));
}

export const FREQ_LABELS: Record<string, string> = { D: "Daily", M: "Monthly", Q: "Quarterly", Y: "Annual" };
export const SOURCE_LABELS: Record<string, string> = {
  yahoo: "Yahoo Finance", bis: "BIS", oecd: "OECD", ecb: "ECB", worldbank: "World Bank", imf: "IMF (DataMapper)", imfsdmx: "IMF (SDMX data)",
  mof_jp: "Japan MoF", boc: "Bank of Canada", bcb: "Banco Central do Brasil", epu: "Policy Uncertainty (BBD)",
  pinksheet: "World Bank Pink Sheet", derived: "Derived", bisbulk: "BIS (bulk files)", bisxru: "BIS (exchange rates)",
};
export const STARTS_BY = [1900, 1950, 1970, 1990, 2000, 2010];
