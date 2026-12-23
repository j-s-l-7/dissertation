"use client";

import { useEffect, useMemo, useState } from "react";
import { getCandidates, type CandidateMarket, type Candidates as Shortlist } from "@/lib/api";
import Seg from "./Seg";
import JumpPanel from "./JumpPanel";

/** The owner's market shortlist (config/candidates.toml) by MSCI category, with the quantity and quality of each
 *  market's data from GET /api/candidates. Narrowing the list is done in that file; this page only shows it. */

type SortKey = "name" | "series" | "series_on_time" | "companies" | "suspect" | "thin" | "check_failed" | "stability";

const n = (x: number | null | undefined) => (x == null ? "–" : x.toLocaleString("en-IN"));
const pct1 = (x: number | null) => (x == null ? "–" : x > 0 && x < 0.1 ? `${(x * 100).toFixed(1)}%` : `${Math.round(x * 100)}%`);
const pct = (x: number | null | undefined) => (x == null ? "–" : `${Math.round(x * 100)}%`);
const day = (s: string | null | undefined) =>
  s ? new Date(s).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : "–";
const daysOld = (s: string | null) => (s ? (Date.now() - new Date(s).getTime()) / 86_400_000 : null);

// warning thresholds: amber for "look at this", red for "unreliable or risky"
const tone = (bad: boolean, warn: boolean) => (bad ? "text-bad font-semibold" : warn ? "text-warn" : "");

function Figure({ value, label }: { value: string; label: string }) {
  return (
    <div>
      <div className="font-serif text-2xl tabular-nums">{value}</div>
      <div className="text-[12.5px] text-muted">{label}</div>
    </div>
  );
}

function Header({ k, label, sort, setSort, right = true, title }: { k: SortKey; label: string; sort: [SortKey, boolean];
  setSort: (s: [SortKey, boolean]) => void; right?: boolean; title?: string }) {
  const on = sort[0] === k;
  return (
    <th className={`px-2 py-1.5 font-normal ${right ? "text-right" : "text-left"}`} title={title}
      aria-sort={on ? (sort[1] ? "descending" : "ascending") : undefined}>
      <button onClick={() => setSort([k, on ? !sort[1] : k !== "name"])} className="hover:text-ink">
        {label}{on ? (sort[1] ? " ↓" : " ↑") : ""}
      </button>
    </th>
  );
}

function Row({ m, onOpenCountry, onOpenCompanies, onOpenJumps }: { m: CandidateMarket; onOpenCountry: (iso3: string) => void;
  onOpenCompanies: (iso3: string) => void; onOpenJumps: (m: CandidateMarket) => void }) {
  const age = daysOld(m.newest_price);
  const issues = [...m.open_issues.map((i) => `open: ${i}`), ...m.blocked.map((i) => `source blocked: ${i}`), ...m.handled.map((i) => `handled: ${i}`)];
  return (
    <tr className="border-b border-line align-top last:border-b-0">
      <td className="px-2 py-1.5">
        <button onClick={() => onOpenCountry(m.iso3)} className="text-left font-semibold text-brand hover:underline">{m.name}</button>
        <div className="text-[11.5px] text-muted">{m.iso3} · {m.region}</div>
        {m.note && <div className="mt-0.5 max-w-[16rem] text-[11.5px] text-warn">{m.note}</div>}
      </td>
      <td className="px-2 py-1.5 text-[12.5px] text-muted">{m.category}</td>
      <td className="num px-2 py-1.5 text-right">
        {n(m.series)}
        <div className="text-[11.5px] text-muted">{n(m.series_high_freq)} daily/monthly · from {m.first_year ?? "–"}</div>
      </td>
      <td className={`num px-2 py-1.5 text-right ${tone(false, (m.series_on_time ?? 1) < 0.7)}`}>{pct(m.series_on_time)}</td>
      <td className="num px-2 py-1.5 text-right">
        {m.companies ? (
          <button onClick={() => onOpenCompanies(m.iso3)} className="text-brand hover:underline">{n(m.companies)}</button>
        ) : <span className="text-bad">none</span>}
        {m.home_listed != null && m.home_listed < m.companies * 0.8 && (
          <div className="text-[11.5px] text-warn">{n(m.home_listed)} home-listed</div>
        )}
      </td>
      <td className="num px-2 py-1.5 text-right text-[12.5px]">
        {m.prices_from ? <>{m.prices_from.slice(0, 4)} to <span className={tone(false, (age ?? 0) > 14)}>{day(m.newest_price)}</span></> : "–"}
      </td>
      <td className={`num px-2 py-1.5 text-right ${tone((m.suspect ?? 0) > 0.3, (m.suspect ?? 0) > 0.15)}`}>{pct(m.suspect)}</td>
      <td className="num px-2 py-1.5 text-right text-muted">{pct(m.thin)}</td>
      <td className={`num px-2 py-1.5 text-right ${tone((m.check_failed ?? 0) > 0.15, (m.check_failed ?? 0) > 0.08)}`}>
        {m.check_failed == null ? "–" : (
          <button onClick={() => onOpenJumps(m)} className="underline decoration-dotted underline-offset-2 hover:decoration-solid"
            title="Show this market's large price jumps: real or error, and why">{pct1(m.check_failed)}</button>
        )}
      </td>
      <td className="num px-2 py-1.5 text-right">{m.companies ? (m.delisted ? n(m.delisted) : <span className="text-warn">none</span>) : "–"}</td>
      <td className="max-w-[18rem] px-2 py-1.5 text-[12px]">
        {m.reports.length ? m.reports.map((r) => <div key={r}>{r}</div>) : <span className="text-muted">none</span>}
      </td>
      <td className="whitespace-nowrap px-2 py-1.5 text-[12px]" title={issues.join("\n")}>
        <span className={m.open_issues.length ? tone(m.open_issues.length >= 5, true) : "text-muted"}>{m.open_issues.length}</span>
        {m.blocked.length > 0 && <div className="text-[11.5px] text-muted">{m.blocked.length} blocked</div>}
      </td>
      <td className={`num px-2 py-1.5 text-right ${tone((m.stability ?? 0) < -1, (m.stability ?? 0) < -0.5)}`}>
        {m.stability == null ? "–" : m.stability.toFixed(2)}
      </td>
    </tr>
  );
}

export default function Candidates({ onOpenCountry, onOpenCompanies }: { onOpenCountry: (iso3: string) => void;
  onOpenCompanies: (iso3: string) => void }) {
  const [c, setC] = useState<Shortlist | null>(null);
  const [missing, setMissing] = useState(false);
  const [cat, setCat] = useState("All");
  const [sort, setSort] = useState<[SortKey, boolean]>(["companies", true]);
  const [jumps, setJumps] = useState<CandidateMarket | null>(null);
  useEffect(() => { getCandidates().then(setC).catch(() => setMissing(true)); }, []);

  const rows = useMemo(() => {
    const all = (c?.markets ?? []).filter((m) => cat === "All" || m.category === cat);
    const [k, desc] = sort;
    return [...all].sort((a, b) => {
      const x = a[k], y = b[k];
      if (x == null && y == null) return 0;
      if (x == null) return 1;
      if (y == null) return -1;
      const r = typeof x === "string" ? x.localeCompare(y as string) : (x as number) - (y as number);
      return desc ? -r : r;
    });
  }, [c, cat, sort]);

  const counts = useMemo(() => {
    const m = new Map<string, number>();
    for (const r of c?.markets ?? []) m.set(r.category, (m.get(r.category) ?? 0) + 1);
    return m;
  }, [c]);
  const priced = rows.filter((r) => r.companies > 0);

  return (
    <div className="ra-fade-in grid gap-4">
      <section className="rounded-lg border border-line bg-surface p-5">
        <h2 className="font-serif text-2xl">Candidate markets</h2>
        <p className="mt-2 max-w-3xl text-[15px] leading-relaxed">
          The shortlist of markets to study, grouped by MSCI&apos;s classification, with how much data the database holds
          for each and how good it is. Countries on the US terrorism list or the FATF blacklist, and countries at war, are
          left out (listed at the bottom). To narrow the list, move a market to the excluded list in
          <code className="mx-1 rounded bg-surface-2 px-1 text-[13px]">config/candidates.toml</code>.
        </p>
        {missing && (
          <p role="status" className="mt-3 rounded-md bg-surface-2 p-3 text-[13px] text-muted">
            This page reads the data API, which loads new code only when it restarts. The figures appear after its next restart.
          </p>
        )}
        {c && (
          <>
            <div className="mt-4">
              <Seg value={cat} onChange={setCat}
                options={[["All", `All (${c.markets.length})`], ...c.categories.map((k) => [k, `${k} (${counts.get(k) ?? 0})`] as [string, string])]} />
            </div>
            <div className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-4">
              <Figure value={n(rows.length)} label="markets shown" />
              <Figure value={n(rows.reduce((a, r) => a + r.series, 0))} label="country series" />
              <Figure value={n(rows.reduce((a, r) => a + r.companies, 0))} label="companies with daily prices" />
              <Figure value={`${n(priced.length)} of ${n(rows.length)}`} label="markets with company prices" />
            </div>
          </>
        )}
      </section>

      {c && (
        <section className="overflow-x-auto rounded-lg border border-line bg-surface">
          <table className="w-full min-w-[1180px] text-[13.5px]">
            <thead>
              <tr className="border-b border-line text-[12px] text-muted">
                <Header k="name" label="Market" sort={sort} setSort={setSort} right={false} />
                <th className="px-2 py-1.5 text-left font-normal">Category</th>
                <Header k="series" label="Series" sort={sort} setSort={setSort} title="Country series: economy, markets, politics, geography" />
                <Header k="series_on_time" label="On time" sort={sort} setSort={setSort}
                  title="Share of series whose newest value is recent for its frequency (10 days daily, 95 monthly, 280 quarterly, 800 yearly)" />
                <Header k="companies" label="Companies" sort={sort} setSort={setSort} title="Companies with a daily price file; may include foreign shares that also trade there" />
                <th className="px-2 py-1.5 text-right font-normal">Prices</th>
                <Header k="suspect" label="Doubtful prices" sort={sort} setSort={setSort}
                  title="Companies with a price jump that may be an error and is not settled, a month above 10x, or no recent price. Jumps judged real, single price ticks and corrected errors do not count" />
                <Header k="thin" label="Thinly traded" sort={sort} setSort={setSort}
                  title="Companies that did not trade on more than half of the days of the last three years. True of the market, not a data error" />
                <Header k="check_failed" label="Fails check" sort={sort} setSort={setSort}
                  title="Companies failing the price checks after corrections: an unexplained split-like step, a unit switch or a broken dividend adjustment. Click a number to see the market's jumps" />
                <th className="px-2 py-1.5 text-right font-normal" title="Delisted companies kept; without them long-run returns look too good (survivor bias)">Delisted</th>
                <th className="px-2 py-1.5 text-left font-normal">Company reports</th>
                <th className="px-2 py-1.5 text-left font-normal" title="Open problems in the data, and below them the sources that refuse scripts or need a key. Hover a number for their names">Issues</th>
                <Header k="stability" label="Stability" sort={sort} setSort={setSort}
                  title="World Bank political stability and absence of violence (about -2.5 to +2.5; below -1 is serious). A warning, not a rule" />
              </tr>
            </thead>
            <tbody>
              {rows.map((m) => <Row key={m.iso3} m={m} onOpenCountry={onOpenCountry} onOpenCompanies={onOpenCompanies} onOpenJumps={setJumps} />)}
            </tbody>
          </table>
        </section>
      )}

      {jumps && <JumpPanel key={jumps.iso3} iso3={jumps.iso3} name={jumps.name} onClose={() => setJumps(null)} />}

      {c && c.excluded.length > 0 && (
        <section className="rounded-lg border border-line bg-surface p-5">
          <h3 className="font-serif text-xl">Left out ({c.excluded.length})</h3>
          <ul className="mt-2 grid gap-1 text-[13.5px] sm:grid-cols-2">
            {c.excluded.map((x) => (
              <li key={x.iso3}><span className="font-semibold">{x.name}</span> <span className="text-muted">— {x.reason}</span></li>
            ))}
          </ul>
          <p className="mt-3 text-[12.5px] text-muted">List as of {day(c.as_of)}. Categories follow MSCI&apos;s 2026 review; the figures are live from the database.</p>
        </section>
      )}
    </div>
  );
}
