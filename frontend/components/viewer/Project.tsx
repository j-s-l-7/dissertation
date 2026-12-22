"use client";

import { useEffect, useState } from "react";
import { getProject, type Project as ProjectInfo } from "@/lib/api";

/** The project at a glance: what each part is, how they connect, and live figures from GET /api/project.
 *  The explanations show even when the API is older than this page; the figures then wait for its restart. */

const FLOW: { title: string; body: string }[] = [
  { title: "Public sources", body: "Central banks, statistics offices, exchanges and regulators, each with its licence recorded." },
  { title: "Database on this Mac", body: "Country series, company prices and company reports, refreshed every morning and checked." },
  { title: "This viewer", body: "Countries, companies, comparisons and the world map, read straight from the database." },
  { title: "Resurrection AI", body: "Answers questions by choosing the right lookup; code writes every figure, so none is invented." },
  { title: "Nishkarsh", body: "The weekly newsletter: licence-cleared figures only, published at jayeshluthra.com." },
];

const n = (x: number | null | undefined) => (x == null ? "–" : x.toLocaleString("en-IN"));
const pct = (x: number | null | undefined, d = 1) => (x == null ? "–" : `${(x * 100).toFixed(d)}%`);
const day = (s: string | null | undefined) =>
  s ? new Date(s).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : "–";

function Card({ title, note, children }: { title: string; note?: string; children: React.ReactNode }) {
  return (
    <section className="rounded-lg border border-line bg-surface p-5">
      <h3 className="font-serif text-xl">{title}</h3>
      {note && <p className="mt-1 text-[13.5px] text-muted">{note}</p>}
      <div className="mt-3">{children}</div>
    </section>
  );
}

function Figure({ value, label }: { value: string; label: string }) {
  return (
    <div>
      <div className="font-serif text-2xl tabular-nums">{value}</div>
      <div className="text-[12.5px] text-muted">{label}</div>
    </div>
  );
}

export default function Project({ onAsk }: { onAsk: () => void }) {
  const [p, setP] = useState<ProjectInfo | null>(null);
  const [missing, setMissing] = useState(false);
  useEffect(() => { getProject().then(setP).catch(() => setMissing(true)); }, []);

  const scores = p?.model.scores ?? [];
  const sets = [...new Set(scores.map((s) => s.set))];
  const best = (set: string, trained: boolean) => {
    const rows = scores.filter((s) => s.set === set && s.trained === trained);
    return rows.length ? rows.reduce((a, b) => ((b.full ?? 0) > (a.full ?? 0) ? b : a)) : null;
  };

  return (
    <div className="ra-fade-in grid gap-4">
      <section className="rounded-lg border border-line bg-surface p-5">
        <h2 className="font-serif text-2xl">The project</h2>
        <p className="mt-2 max-w-3xl text-[15px] leading-relaxed">
          {p?.summary || "A research database of the world's economies and stock markets, built on one laptop from public sources, with this viewer, a local assistant and a weekly newsletter on top."}
        </p>
        {missing && (
          <p role="status" className="mt-3 rounded-md bg-surface-2 p-3 text-[13px] text-muted">
            The live figures on this page come from the data API, which loads new code only when it restarts. They appear after its next restart.
          </p>
        )}
        <ol className="mt-5 flex flex-wrap items-stretch gap-2" aria-label="How the parts connect">
          {FLOW.map((f, i) => (
            <li key={f.title} className="flex items-stretch gap-2">
              <div className="w-48 rounded-md border border-line bg-surface-2 p-3">
                <div className="text-[13.5px] font-semibold">{i + 1}. {f.title}</div>
                <div className="mt-1 text-[12.5px] leading-snug text-muted">{f.body}</div>
              </div>
              {i < FLOW.length - 1 && <span aria-hidden className="self-center text-muted">→</span>}
            </li>
          ))}
        </ol>
      </section>

      {p && (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title="The database" note={`Counted ${day(p.database.as_of)}. Stored on this Mac; not on GitHub.`}>
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-3">
              <Figure value={n(p.database.series)} label={`country series, ${n(p.database.economies)} economies`} />
              <Figure value={n(p.database.values)} label={`values, back to ${p.database.first_date?.slice(0, 4) ?? "–"}`} />
              <Figure value={n(p.database.companies)} label={`companies in ${n(p.database.markets)} stock markets`} />
              <Figure value={n(p.database.price_rows)} label="daily company prices" />
              <Figure value={n(p.database.report_facts)} label="figures from US company reports" />
              <Figure value={n(p.database.earnings_texts)} label="US earnings-release texts" />
            </div>
            <div className="mt-4 grid grid-cols-2 gap-4 border-t border-line pt-3">
              <Figure value={pct(p.database.coverage)} label="of what a macro fund needs is here (coverage)" />
              <Figure value={pct(p.database.quality)} label="of quality checks passed" />
            </div>
          </Card>

          <Card title="Keeping it fresh" note="A scheduler on this Mac refreshes the data while the Mac is awake and plugged in.">
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-[14px]">
              <dt className="text-muted">Daily refresh</dt><dd>every morning from 06:00 · last {day(p.refresh.last_daily)}</dd>
              <dt className="text-muted">Weekly refresh</dt><dd>Sundays from 07:00 (company prices and builds) · last {day(p.refresh.last_weekly)}</dd>
              <dt className="text-muted">Last check</dt>
              <dd>{p.refresh.gate === "ok" ? "everything stored as expected" : p.refresh.gate === "fail" ? `some groups not updated${p.refresh.gate_cause === "network" ? " (internet was down)" : ""}` : "–"}</dd>
              <dt className="text-muted">Scheduler</dt>
              <dd>{p.refresh.heartbeat_age_s != null && p.refresh.heartbeat_age_s < 900 ? "running" : "not running"}{p.refresh.paused_until ? ` · refreshes paused until ${day(p.refresh.paused_until)}` : ""}</dd>
            </dl>
          </Card>

          <Card title={p.model.name} note={`A small model (${p.model.base ?? "–"}) trained on this Mac, finished ${day(p.model.trained_at)}: ${n(p.model.examples)} example questions, ${n(p.model.steps)} training steps. It only chooses which lookup to run; code writes the answer and every figure.`}>
            {sets.length > 0 && (
              <table className="w-full text-[13.5px] tabular-nums">
                <thead>
                  <tr className="border-b border-line text-left text-[12px] text-muted">
                    <th className="py-1 font-normal">Test</th>
                    <th className="py-1 text-right font-normal">Fully right, trained</th>
                    <th className="py-1 text-right font-normal">Before training</th>
                    <th className="py-1 text-right font-normal">Right lookup</th>
                  </tr>
                </thead>
                <tbody>
                  {sets.map((set) => {
                    const t = best(set, true), u = best(set, false);
                    return (
                      <tr key={set} className="border-b border-line">
                        <td className="py-1.5">{set}</td>
                        <td className="py-1.5 text-right font-semibold">{pct(t?.full, 0)}</td>
                        <td className="py-1.5 text-right text-muted">{pct(u?.full, 0)}</td>
                        <td className="py-1.5 text-right">{pct(t?.tool, 0)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
            <p className="mt-3 text-[13px] text-muted">
              &ldquo;Fully right&rdquo; means the right lookup with every detail right. &ldquo;Before training&rdquo; is the same
              model&apos;s best score with instructions and examples instead of training. New wordings are its weak spot.
            </p>
            <div className="mt-3 flex flex-wrap items-center gap-3 text-[13.5px]">
              <span>{p.model.serving ? "Running on this Mac now." : "Not running now: start it with make local-ai."}</span>
              <button onClick={onAsk} className="rounded-md bg-brand px-3 py-1.5 font-semibold text-brand-ink hover:opacity-90">
                Ask {p.model.name}
              </button>
            </div>
          </Card>

          <Card title={p.newsletter.name ?? "Nishkarsh"} note="A weekly newsletter for Indian investors about the world economy, built from licence-cleared figures only.">
            {p.newsletter.latest ? (
              <div className="text-[14px]">
                <div className="text-muted">Latest issue, No. {p.newsletter.latest.number} · {day(p.newsletter.latest.date)}</div>
                <div className="mt-1 font-serif text-lg">{p.newsletter.latest.subject}</div>
                {p.newsletter.latest.url && (
                  <a href={p.newsletter.latest.url} target="_blank" rel="noreferrer" className="mt-1 inline-block text-brand underline">
                    Read it on jayeshluthra.com
                  </a>
                )}
                <div className="mt-1 text-[13px] text-muted">
                  {p.newsletter.latest.errors ? `${p.newsletter.latest.errors} check(s) failed` : "Passed every check before publishing."}
                </div>
              </div>
            ) : <p className="text-[14px] text-muted">No issue built yet.</p>}
            <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 border-t border-line pt-3 text-[14px]">
              <dt className="text-muted">Archive</dt>
              <dd>{p.newsletter.web ? <a href={`${p.newsletter.web}/`} target="_blank" rel="noreferrer" className="text-brand underline">{p.newsletter.web.replace("https://", "")}</a> : "–"}</dd>
              <dt className="text-muted">Weekly job</dt>
              <dd>{p.newsletter.weekly_job_on ? "switched on (GitHub, every Friday and Saturday)" : "built but not switched on yet (a decision below)"}</dd>
              <dt className="text-muted">Emails to readers</dt><dd>from {day(p.newsletter.go_live)}, once sign-ups are set up</dd>
              <dt className="text-muted">Languages</dt><dd>{p.newsletter.languages.join(", ")} (Hindi and others ready in code, waiting for reviewers)</dd>
            </dl>
          </Card>
        </div>
      )}

      {p && p.decisions.length > 0 && (
        <Card title="Decisions waiting on you" note="Nothing below starts without your go-ahead.">
          <ol className="grid gap-3 text-[14px] md:grid-cols-2">
            {p.decisions.map((d, i) => (
              <li key={d.title} className="rounded-md bg-surface-2 p-3">
                <div className="font-semibold">{i + 1}. {d.title}</div>
                <div className="mt-1 text-[13px] leading-snug text-muted">{d.detail}</div>
              </li>
            ))}
          </ol>
        </Card>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        {p && p.reports.length > 0 && (
          <Card title="Research reports" note="Written for the decisions above; the files sit in the reports folder next to the code.">
            <ul className="grid gap-1.5 text-[14px]">
              {p.reports.map((r) => (
                <li key={r.title} className="flex justify-between gap-3">
                  <span>{r.title}</span><span className="shrink-0 text-muted">{day(r.updated)}</span>
                </li>
              ))}
            </ul>
          </Card>
        )}
        <Card title="Where things live">
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-[14px]">
            <dt className="text-muted">Code</dt>
            <dd><a href="https://github.com/j-s-l-7/dissertation" target="_blank" rel="noreferrer" className="text-brand underline">github.com/j-s-l-7/dissertation</a>
              {p && <span className="text-muted"> · branch {p.code.branch}, last change {day(p.code.committed)}{p.code.pushed ? ", on GitHub" : ", not on GitHub yet"}</span>}</dd>
            <dt className="text-muted">Website</dt>
            <dd><a href="https://github.com/j-s-l-7/Jayesh-Luthra" target="_blank" rel="noreferrer" className="text-brand underline">github.com/j-s-l-7/Jayesh-Luthra</a><span className="text-muted"> → jayeshluthra.com</span></dd>
            <dt className="text-muted">Data</dt><dd>the data folder on this Mac (hundreds of GB; never uploaded)</dd>
            <dt className="text-muted">Guides</dt><dd>README.md (plain-language guide), docs/NEWSLETTER.md, docs/CODEMAP.md (where every task lives in the code)</dd>
          </dl>
        </Card>
      </div>
    </div>
  );
}
