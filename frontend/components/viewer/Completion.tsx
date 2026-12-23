"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { ApiError, getCompletion } from "@/lib/api";
import type { Completion as CompletionData, CompletionComponent, CompletionPart, CompletionRow, Meta } from "@/lib/types";

/** How much of each country's data is stored, what is still to come and how long the running jobs will take.
 *  Form (dataviz skill): one whole per row -> a thin segmented bar beside its figures, in a table that is also the
 *  table view; the overall split per component -> a tall segmented bar; running jobs -> a meter list.
 *  Part colours: categorical slots 1-3 in fixed order (validated on the white surface: worst adjacent CVD dE 12.6,
 *  normal-vision dE 28.1; slots 2 and 3 are below 3:1 contrast, so every figure is also printed in the table). */

// What a component's denominator leaves out (filings: national systems not collected; companies: computed per row)
const FILINGS_NOT_COUNTED = "national filing systems not collected yet: Japan (EDINET), Korea (OpenDART) and UK "
  + "(Companies House) need API keys; China's CNINFO is not built; India's exchange filings are in the Scraper library";

const COMPONENTS: { key: CompletionComponent; label: string; unit: string; note: string }[] = [
  { key: "series", label: "Country series", unit: "series",
    note: "Catalogue series: macro, rates, FX, indices, politics, geography" },
  { key: "companies", label: "Company prices", unit: "companies", note: "Daily price history per listed company" },
  { key: "filings", label: "Filings", unit: "filings", note: "SEC 6-K and earnings texts, ESEF annual reports" },
];
const PARTS = [
  { key: "stored", label: "Stored", color: "var(--series-1)" },
  { key: "running", label: "Fetching now", color: "var(--series-2)" },
  { key: "waiting", label: "Waiting", color: "var(--series-3)" },
] as const;
const TRACK = "var(--track)"; // sequential blue step 100 (dark theme: a deep blue): the meter's unfilled track

const fmt = (v: number) => v.toLocaleString("en-IN");
const obtainable = (p: CompletionPart) => p.stored + p.running + p.waiting;
const pending = (p: CompletionPart) => p.running + p.waiting;
const share = (p: CompletionPart | null) => (p && obtainable(p) ? p.stored / obtainable(p) : null);
const pctText = (v: number | null) =>
  v == null ? "—" : v <= 0 ? "0%" : v >= 1 ? "100%" : v >= 0.995 ? "99.5%+" : `${(v * 100).toFixed(v >= 0.1 ? 0 : 1)}%`;

function duration(s: number): string {
  const m = Math.round(s / 60);
  if (m < 1) return "under a minute";
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  if (h < 48) return m % 60 ? `${h} h ${m % 60} min` : `${h} h`;
  const d = Math.floor(h / 24);
  return h % 24 ? `${d} d ${h % 24} h` : `${d} d`;
}
/** Longest running-job estimate over a country's components (-1 if none). */
const rowEta = (r: CompletionRow) => Math.max(...COMPONENTS.map(({ key }) => r[key]?.eta_s ?? -1));
const when = (iso: string) =>
  new Date(iso).toLocaleString("en-IN", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

/** What is left for one part, in words: the running job's estimate, else what the waiting items wait for. */
function timeLeft(p: CompletionPart | null, schedule: { label: string; at: string | null }): string {
  if (!p || !obtainable(p)) return "—";
  if (!pending(p)) return "Complete";
  const parts: string[] = [];
  if (p.running) parts.push(p.eta_s != null ? `about ${duration(p.eta_s)}` : "job starting (no pace yet)");
  if (p.waiting) parts.push(schedule.at ? `${fmt(p.waiting)} wait for the ${schedule.label} (${when(schedule.at)})`
    : `${fmt(p.waiting)} waiting: ${schedule.label}`);
  return parts.join("; ");
}

// ---------------------------------------------------------------- tooltip (enhances; every value is also in the table)

type Tip = { x: number; y: number; title: string; rows: { value: string; label: string; color?: string }[] } | null;

function Tooltip({ tip }: { tip: Tip }) {
  if (!tip) return null;
  const left = Math.min(tip.x + 14, (typeof window !== "undefined" ? window.innerWidth : 1600) - 300);
  return (
    <div role="tooltip" style={{ left, top: tip.y + 14 }}
      className="pointer-events-none fixed z-50 w-[280px] rounded-md border border-line bg-surface px-3 py-2 text-[12px] shadow-lg">
      <p className="mb-1 font-semibold text-ink">{tip.title}</p>
      {tip.rows.map((r, i) => (
        <p key={i} className="flex items-center gap-2">
          {r.color ? <span aria-hidden className="h-[2px] w-3 shrink-0 rounded-full" style={{ background: r.color }} />
            : <span aria-hidden className="w-3 shrink-0" />}
          <span className="num font-semibold text-ink">{r.value}</span>
          <span className="text-muted">{r.label}</span>
        </p>
      ))}
    </div>
  );
}

function partRows(p: CompletionPart, unit: string, left: string) {
  return [
    ...PARTS.map((s) => ({ value: fmt(p[s.key]), label: s.label.toLowerCase(), color: s.color })),
    ...(p.behind ? [{ value: fmt(p.behind), label: "of the stored end earlier than the source's usual lag" }] : []),
    { value: fmt(p.unavailable), label: `${unit} the source does not publish (not in the bar)` },
    { value: left, label: "time left" },
  ];
}

// ---------------------------------------------------------------- bars

/** Thin segmented bar (8px, no text): the figures beside it carry the numbers. */
function ThinBar({ p }: { p: CompletionPart }) {
  const total = obtainable(p);
  return (
    <div className="flex h-2 w-full min-w-[80px] gap-[2px]">
      {total === 0 ? <div className="h-2 flex-1 rounded-full bg-[var(--grid)]" /> : PARTS.map((s) => p[s.key] > 0 && (
        <div key={s.key} className="h-2 rounded-full" style={{ width: `${(p[s.key] / total) * 100}%`, background: s.color }} />
      ))}
    </div>
  );
}

/** Tall segmented bar (28px): each part a block with its share printed inside where it fits. */
function TallBar({ p }: { p: CompletionPart }) {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(([e]) => setWidth(e.contentRect.width));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  const total = obtainable(p);
  const shown = PARTS.filter((s) => p[s.key] > 0);
  const free = Math.max(width - 2 * (shown.length - 1), 0);
  return (
    <div ref={ref} className="flex h-7 w-full gap-[2px]">
      {total === 0 ? <div className="h-7 flex-1 rounded bg-[var(--grid)]" /> : shown.map((s) => {
        const w = (p[s.key] / total) * free;
        const label = pctText(p[s.key] / total);
        const fits = w >= label.length * 7 + 14;
        return (
          <div key={s.key} className="flex h-7 items-center rounded px-1.5" style={{ width: w || undefined, flex: width ? "none" : 1, background: s.color }}>
            {fits && <span className="num text-[12px] font-semibold text-white">{label}</span>}
          </div>
        );
      })}
    </div>
  );
}

function Legend() {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px] text-muted">
      {PARTS.map((s) => (
        <span key={s.key} className="inline-flex items-center gap-1.5">
          <span aria-hidden className="h-2.5 w-2.5 rounded-sm" style={{ background: s.color }} />{s.label}
        </span>
      ))}
      <span>· Items the source does not publish are counted beside the bar, not in it.</span>
    </div>
  );
}

// ---------------------------------------------------------------- tab

type Show = "all" | "incomplete" | "running" | "waiting" | "nosource";
type Sort = "priority" | "series" | "companies" | "filings" | "time" | "name";

export default function Completion({ meta }: { meta: Meta }) {
  const [data, setData] = useState<CompletionData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tip, setTip] = useState<Tip>(null);
  const [q, setQ] = useState("");
  const [tier, setTier] = useState("");
  const [region, setRegion] = useState("");
  const [show, setShow] = useState<Show>("all");
  const [sort, setSort] = useState<Sort>("priority");

  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout>;
    const load = () => getCompletion()
      .then((d) => { if (live) { setData(d); setError(null); timer = setTimeout(load, 60_000); } })
      .catch((e: Error) => {
        if (!live) return;
        if (e instanceof ApiError && e.status === 503) { timer = setTimeout(load, 5_000); return; }  // first computation
        setError(e.message);
        timer = setTimeout(load, 60_000);
      });
    load();
    return () => { live = false; clearTimeout(timer); };
  }, []);

  const rank = useMemo(() => new Map(meta.countries.map((c) => [c.iso3, c.rank])), [meta]);
  const rows = useMemo(() => data?.countries ?? [], [data]);
  const tiers = useMemo(() => [...new Set(rows.map((r) => r.coverage))].sort(), [rows]);
  const regionList = useMemo(() => [...new Set(rows.map((r) => r.region))].sort(), [rows]);

  const totals = useMemo(() => Object.fromEntries(COMPONENTS.map(({ key }) => {
    const t: CompletionPart = { stored: 0, behind: 0, running: 0, waiting: 0, unavailable: 0, eta_s: null, unknown_eta: false };
    for (const r of rows) {
      const p = r[key];
      if (!p) continue;
      t.stored += p.stored; t.behind += p.behind; t.running += p.running; t.waiting += p.waiting; t.unavailable += p.unavailable;
      if (p.eta_s != null) t.eta_s = Math.max(t.eta_s ?? 0, p.eta_s);
      t.unknown_eta ||= p.unknown_eta;
    }
    return [key, t];
  })) as Record<CompletionComponent, CompletionPart>, [rows]);

  const visible = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const out = rows.filter((r) => {
      if (needle && !r.name.toLowerCase().includes(needle) && !r.iso3.toLowerCase().includes(needle)) return false;
      if (tier && r.coverage !== tier) return false;
      if (region && r.region !== region) return false;
      const parts = COMPONENTS.map(({ key }) => r[key]).filter(Boolean) as CompletionPart[];
      if (show === "incomplete" && !parts.some((p) => pending(p) > 0)) return false;
      if (show === "running" && !parts.some((p) => p.running > 0)) return false;
      if (show === "waiting" && !parts.some((p) => p.waiting > 0)) return false;
      if (show === "nosource" && !r.companies_no_source) return false;
      return true;
    });
    const by = (f: (r: CompletionRow) => number | string) => out.sort((a, b) => {
      const x = f(a), y = f(b);
      return typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y));
    });
    if (sort === "priority") by((r) => rank.get(r.iso3) ?? 9999);
    else if (sort === "name") by((r) => r.name);
    else if (sort === "time") by((r) => -rowEta(r));
    else by((r) => share(r[sort]) ?? 2);  // least complete first; no data of that kind last
    return out;
  }, [rows, q, tier, region, show, sort, rank]);

  if (error && !data) return <p className="rounded-md bg-surface-2 px-3 py-2 text-[12.5px] text-bad">{error}</p>;
  if (!data) return <p className="p-4 text-[13px] text-muted">Counting what is stored and what the running jobs still have to fetch (about 20 seconds the first time)…</p>;

  const noSource = rows.filter((r) => r.companies_no_source);
  const jobsByComp = (c: CompletionComponent) => data.jobs.filter((j) => j.component === c);
  const tipFor = (title: string, p: CompletionPart, unit: string, left: string) => (e: React.PointerEvent | React.FocusEvent) => {
    const rect = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const x = "clientX" in e ? e.clientX : rect.left;
    const y = "clientY" in e ? e.clientY : rect.bottom;
    setTip({ x, y, title, rows: partRows(p, unit, left) });
  };

  return (
    <section className="min-w-0 space-y-4">
      <p className="text-[12.5px] text-muted">
        How much of each country&apos;s data is on disk. <b className="font-semibold text-ink">Stored</b> is saved;{" "}
        <b className="font-semibold text-ink">fetching now</b> is what a running job will reach, with its estimate from the
        job&apos;s own pace; <b className="font-semibold text-ink">waiting</b> has no running job yet. The share counts only
        what the sources publish. Updated {new Date(data.as_of).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}
        {data.refreshing ? " · recounting…" : ""}; refreshes every minute.
      </p>

      {/* overview: one card per component, all countries */}
      <div className="grid gap-3 lg:grid-cols-3">
        {COMPONENTS.map((c) => {
          const t = totals[c.key];
          const jobs = jobsByComp(c.key);
          const slowest = jobs.reduce<number | null>((a, j) => (j.eta_s != null ? Math.max(a ?? 0, j.eta_s) : a), null);
          return (
            <div key={c.key} className="rounded-lg border border-line bg-surface p-4">
              <p className="text-[13px] font-semibold text-ink">{c.label}</p>
              <p className="text-[12px] text-muted">{c.note}</p>
              <p className="mt-2 text-[32px] font-semibold leading-none text-ink">{pctText(share(t))}</p>
              <p className="mt-1 text-[12.5px] text-muted">
                <span className="text-ink">{fmt(t.stored)}</span> of {fmt(obtainable(t))} {c.unit} stored
                {t.unavailable ? ` · ${fmt(t.unavailable)} not published by the source` : ""}
              </p>
              <div className="mt-3" role="img" tabIndex={0}
                aria-label={`${c.label}: ${PARTS.map((s) => `${s.label} ${fmt(t[s.key])}`).join(", ")}`}
                onPointerMove={tipFor(`${c.label}, all countries`, t, c.unit, timeLeft(t, data.schedule[c.key]))}
                onFocus={tipFor(`${c.label}, all countries`, t, c.unit, timeLeft(t, data.schedule[c.key]))}
                onPointerLeave={() => setTip(null)} onBlur={() => setTip(null)}>
                <TallBar p={t} />
              </div>
              {c.key === "companies" && noSource.length > 0 && (
                <p className="mt-2 text-[12px] text-muted" title={noSource.map((r) => r.name).join(", ")}>
                  Not counted: {noSource.length} stock markets with no company price source yet
                  ({noSource.map((r) => r.name).join(", ")}).
                </p>
              )}
              {c.key === "filings" && <p className="mt-2 text-[12px] text-muted">Not counted: {FILINGS_NOT_COUNTED}.</p>}
              <p className="mt-2 text-[12.5px]">
                <span className="text-muted">Time left: </span>
                <span className="text-ink">
                  {!pending(t) ? "complete"
                    : slowest != null ? `about ${duration(slowest)} for the running jobs`
                    : t.running ? "jobs starting (no pace yet)" : data.schedule[c.key].label}
                </span>
                {pending(t) > 0 && t.waiting > 0 && slowest != null && (
                  <span className="text-muted"> · {fmt(t.waiting)} waiting{data.schedule[c.key].at ? ` (${when(data.schedule[c.key].at!)})` : ""}</span>
                )}
              </p>
            </div>
          );
        })}
      </div>
      <Legend />

      {/* running jobs: a meter list (fill = done, track = left, same ramp) */}
      <div className="rounded-lg border border-line bg-surface p-4">
        <p className="mb-2 text-[13px] font-semibold text-ink">Running now <span className="font-normal text-muted">· where the time estimates come from</span></p>
        {data.jobs.length === 0 ? <p className="text-[12.5px] text-muted">No download job is running.</p> : (
          <ul className="space-y-2">
            {data.jobs.map((j) => {
              const f = j.total ? j.done / j.total : 0;
              return (
                <li key={`${j.pid}-${j.job}`} className="grid items-center gap-x-3 gap-y-1 text-[12.5px] md:grid-cols-[260px_1fr_auto]">
                  <span className="truncate text-ink" title={`pid ${j.pid}, started ${j.started}`}>{j.job}</span>
                  <div className="flex h-2 w-full gap-[2px]" role="img" aria-label={`${fmt(j.done)} of ${fmt(j.total)} done`}>
                    {f > 0 && <div className="h-2 rounded-full" style={{ width: `${f * 100}%`, background: "var(--series-1)" }} />}
                    {f < 1 && <div className="h-2 flex-1 rounded-full" style={{ background: TRACK }} />}
                  </div>
                  <span className="num whitespace-nowrap text-muted">
                    {fmt(j.done)} of {fmt(j.total)} since {j.started.slice(11)} · {j.per_min != null ? `${fmt(Math.round(j.per_min))}/min` : "no pace yet"}
                    {" · "}<span className="text-ink">{j.eta_s != null ? `${duration(j.eta_s)} left` : "—"}</span>
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      </div>

      {/* filters: one row, scoping the table below */}
      <div className="flex flex-wrap items-center gap-2 text-[13px]">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a country"
          className="w-44 rounded-md border border-line bg-surface px-2 py-1.5" aria-label="Find a country" />
        <select value={tier} onChange={(e) => setTier(e.target.value)} className="rounded-md border border-line bg-surface px-2 py-1.5" aria-label="Coverage tier">
          <option value="">All coverage tiers</option>
          {tiers.map((t) => <option key={t} value={t}>{t}</option>)}
        </select>
        <select value={region} onChange={(e) => setRegion(e.target.value)} className="rounded-md border border-line bg-surface px-2 py-1.5" aria-label="Region">
          <option value="">All regions</option>
          {regionList.map((t) => <option key={t} value={t}>{t}</option>)}
        </select>
        <select value={show} onChange={(e) => setShow(e.target.value as Show)} className="rounded-md border border-line bg-surface px-2 py-1.5" aria-label="Show">
          <option value="all">All countries</option>
          <option value="incomplete">Something still to fetch</option>
          <option value="running">A job is fetching now</option>
          <option value="waiting">Something waiting</option>
          <option value="nosource">Market without a company price source</option>
        </select>
        <select value={sort} onChange={(e) => setSort(e.target.value as Sort)} className="rounded-md border border-line bg-surface px-2 py-1.5" aria-label="Sort">
          <option value="priority">Priority order</option>
          <option value="series">Least complete: country series</option>
          <option value="companies">Least complete: company prices</option>
          <option value="filings">Least complete: filings</option>
          <option value="time">Longest time left</option>
          <option value="name">Name</option>
        </select>
        <span className="text-[12.5px] text-muted">{fmt(visible.length)} of {fmt(rows.length)} countries</span>
      </div>

      {/* per country: the table is also the table view of every bar */}
      <div className="overflow-auto rounded-lg border border-line bg-surface">
        <table className="w-full text-[12.5px]">
          <thead className="sticky top-0 bg-surface text-left text-muted">
            <tr className="border-b border-line">
              <th className="px-3 py-2 font-semibold">Country</th>
              {COMPONENTS.map((c) => <th key={c.key} className="min-w-[210px] px-3 font-semibold">{c.label}</th>)}
              <th className="px-3 font-semibold">Time left (running jobs)</th>
            </tr>
          </thead>
          <tbody>
            {visible.map((r) => {
              const eta = rowEta(r);
              const waiting = COMPONENTS.reduce((a, { key }) => a + (r[key]?.waiting ?? 0), 0);
              return (
                <tr key={r.iso3} className="border-b border-line align-top last:border-b-0">
                  <td className="px-3 py-2">
                    <p className="text-ink">{r.name}</p>
                    <p className="text-[11.5px] text-muted">{r.coverage}{r.region !== "Unassigned" ? ` · ${r.region}` : ""}</p>
                  </td>
                  {COMPONENTS.map((c) => {
                    const p = r[c.key];
                    if (!p) {
                      return (
                        <td key={c.key} className="px-3 py-2 text-[12px] text-muted">
                          {c.key === "companies" ? (r.companies_no_source ? "Stock market with no company price source yet" : "Not a stock market in scope")
                            : c.key === "filings" ? "No filings collected" : "—"}
                        </td>
                      );
                    }
                    const left = timeLeft(p, data.schedule[c.key]);
                    const title = `${r.name}: ${c.label.toLowerCase()}`;
                    return (
                      <td key={c.key} className="px-3 py-2">
                        <div className="flex items-center gap-2" role="img" tabIndex={0}
                          aria-label={`${title}: ${pctText(share(p))} stored; ${PARTS.map((s) => `${s.label} ${fmt(p[s.key])}`).join(", ")}; ${fmt(p.unavailable)} not published; ${left}`}
                          onPointerMove={tipFor(title, p, c.unit, left)} onFocus={tipFor(title, p, c.unit, left)}
                          onPointerLeave={() => setTip(null)} onBlur={() => setTip(null)}>
                          <ThinBar p={p} />
                          <span className="num w-12 shrink-0 text-right font-semibold text-ink">{pctText(share(p))}</span>
                        </div>
                        <p className="num mt-0.5 text-[11.5px] text-muted">
                          {fmt(p.stored)} of {fmt(obtainable(p))}
                          {pending(p) ? ` · ${fmt(pending(p))} to go` : ""}
                          {p.unavailable ? ` · ${fmt(p.unavailable)} not published` : ""}
                        </p>
                      </td>
                    );
                  })}
                  <td className="num px-3 py-2">
                    <p className="text-ink">
                      {eta >= 0 ? duration(eta) : COMPONENTS.some(({ key }) => r[key]?.unknown_eta) ? "job starting"
                        : waiting ? "—" : r.companies_no_source ? "Not complete" : "Complete"}
                    </p>
                    {waiting > 0 && <p className="text-[11.5px] text-muted">{fmt(waiting)} waiting for a scheduled run</p>}
                    {r.companies_no_source && <p className="text-[11.5px] text-muted">company prices need a new source</p>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <Tooltip tip={tip} />
    </section>
  );
}
