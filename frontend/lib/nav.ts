/** Where the viewer is, kept in the address bar after "#" so Back, Forward, reload and shared links work:
 *  #/ (Home), #/countries/IND, #/series/IND.IMF.CPI_YOY, #/companies?market=IND&sector=Technology, #/compare,
 *  #/india/company/TCS (India research: a view, and a company), #/map, #/chat (Resurrection AI), #/data, #/project (the project at a glance), #/candidates (the market shortlist). Internal tab ids stay as the chat API knows them (profile, screen, markets). */

export type Tab = "home" | "india" | "project" | "candidates" | "profile" | "screen" | "compare" | "markets" | "chat" | "data" | "scorecard" | "models";
export type Route = { tab: Tab; country: string | null; series: string | null; sector: string | null; view: string | null; symbol: string | null };

/** How Find companies opens when another page sends someone there: a preset, a search, a company to show. */
export type CompanyStart = { preset?: string; q?: string; sel?: import("./types").Company; n: number };

export const HOME: Route = { tab: "home", country: null, series: null, sector: null, view: null, symbol: null };

const PATH: Record<Tab, string> = {
  home: "", india: "india", project: "project", candidates: "candidates", profile: "countries", screen: "companies", compare: "compare", markets: "map", chat: "chat", data: "data",
  scorecard: "scorecard", models: "models",
};
const TAB_OF = Object.fromEntries(Object.entries(PATH).map(([t, p]) => [p, t])) as Record<string, Tab>;

export function parseHash(hash: string): Route {
  const [path, query = ""] = hash.replace(/^#\/?/, "").split("?");
  const [head, arg, sub] = path.split("/").map(decodeURIComponent);
  const q = new URLSearchParams(query);
  if (head === "series" && arg) return { ...HOME, tab: "profile", series: arg, country: arg.split(".")[0] ?? null };
  const tab = TAB_OF[head ?? ""] ?? "home";
  if (tab === "profile") return { ...HOME, tab, country: arg || null };
  if (tab === "india") return { ...HOME, tab, view: arg || null, symbol: sub || null };
  if (tab === "screen") return { ...HOME, tab, country: q.get("market"), sector: q.get("sector") };
  return { ...HOME, tab };
}

export function routeHash(r: Route): string {
  if (r.series) return `#/series/${encodeURIComponent(r.series)}`;
  if (r.tab === "profile") return r.country ? `#/countries/${r.country}` : "#/countries";
  if (r.tab === "india") return `#/india${r.view ? `/${r.view}` : ""}${r.view && r.symbol ? `/${encodeURIComponent(r.symbol)}` : ""}`;
  if (r.tab === "screen") {
    const q = new URLSearchParams();
    if (r.country) q.set("market", r.country);
    if (r.sector) q.set("sector", r.sector);
    const s = q.toString();
    return `#/companies${s ? `?${s}` : ""}`;
  }
  return `#/${PATH[r.tab]}`;
}
