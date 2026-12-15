/** What a question is about, and how wide to look (the "scope ladder"). Mirrors SCOPES_BY_KIND in
 * country_data/app/knowledge.py. */
export type FocusKind = "price_point" | "company" | "series_point" | "series" | "market_sector" | "country" | "scorecard" | "view";
export type Focus = { kind: FocusKind; id: string; label: string; date?: string; scope?: string };

export const SCOPES_BY_KIND: Record<FocusKind, string[]> = {
  price_point: ["point", "stock", "industry", "market", "economy", "region", "world"],
  company: ["stock", "industry", "market", "economy", "region", "world"],
  series_point: ["point", "series", "economy", "region", "world"],
  series: ["series", "economy", "region", "world"],
  market_sector: ["sector", "industry", "market", "economy", "region", "world"],
  country: ["economy", "region", "world"],
  scorecard: ["economy", "region", "world"],
  view: ["world"],
};

export const SCOPE_LABEL: Record<string, string> = {
  point: "This point", series: "This series", stock: "Stock", industry: "Industry", sector: "Sector across markets",
  market: "Country market", economy: "Country economy", region: "Region", world: "Whole study",
};

/** Questions that fit each rung. */
export const SCOPE_QUESTIONS: Record<string, string[]> = {
  point: ["What happened on this day, and how unusual was it?", "Was there an event (results, corporate action) around this date?"],
  series: ["What does this series measure, and where is the latest value in its history?", "How reliable is it: source, gaps, revisions?"],
  stock: ["Summarise this stock: returns, risk, characteristics and fundamentals.", "What stands out in its recent record?"],
  industry: ["How does it compare with its industry peers at home?", "How is this industry doing in other countries?"],
  sector: ["How does this sector here compare with the same sector in other markets?"],
  market: ["How does it compare with the country's market and sectors?", "Is the market broad or narrow right now?"],
  economy: ["How does it relate to the country's rates, inflation, growth, credit and currency?", "Which economic series move with it?"],
  region: ["How does this country compare with its region?", "Where does it rank in the region on each indicator?"],
  world: ["Where does it stand among all economies in the study?", "How does it relate to global drivers like oil, VIX and geopolitical risk?"],
};
