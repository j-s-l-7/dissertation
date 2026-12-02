"use client";

import { useEffect, useMemo, useState } from "react";
import { getProfile } from "@/lib/api";
import { fmt } from "@/lib/stats";
import { LAYER_LABELS, type Meta, type Profile } from "@/lib/types";
import { AccessTag } from "./AccessTag";
import AskButton from "./AskButton";
import type { Focus } from "@/lib/focus";

const LAYER_ORDER = ["rates", "rates_daily", "yields", "yields_daily", "credit", "political", "political_monthly",
  "macro", "geographic", "indices_broad", "etf_country", "fx", "fx_official", "indices_sector", "commodities", "commodities_monthly"];

export default function CountryProfile({ meta, country, onPlot, onAsk }: {
  meta: Meta; country: string | null; onPlot: (code: string) => void; onAsk?: (f: Focus) => void;
}) {
  // keyed by country, so a late response for a previous country is never shown
  const [loaded, setLoaded] = useState<{ iso: string; profile?: Profile; error?: string } | null>(null);
  const [picked, setSnap] = useState<number | null>(null); // null = latest snapshot

  useEffect(() => {
    if (!country) return;
    let live = true;
    getProfile(country)
      .then((p) => live && setLoaded({ iso: country, profile: p }))
      .catch((e: Error) => live && setLoaded({ iso: country, error: e.message }));
    return () => { live = false; };
  }, [country]);

  const profile = loaded?.iso === country ? loaded.profile ?? null : null;
  const error = loaded?.iso === country ? loaded.error ?? null : null;
  const snap = picked ?? Math.max(0, (profile?.politics.length ?? 1) - 1);

  const groups = useMemo(() => {
    const g = new Map<string, Profile["series"]>();
    for (const r of profile?.series ?? []) g.set(r.layer, [...(g.get(r.layer) ?? []), r]);
    return [...g.entries()].sort((a, b) => LAYER_ORDER.indexOf(a[0]) - LAYER_ORDER.indexOf(b[0]));
  }, [profile]);

  if (!country) return <p className="text-muted">Pick a country on the left to see its profile.</p>;
  if (error) return <p className="text-bad">{error}</p>;
  if (!profile) return <p className="text-muted">Loading {country}…</p>;

  const c = meta.countries.find((x) => x.iso3 === country);
  const name = c?.name ?? meta.references.find((x) => x.iso3 === country)?.name ?? country;
  const pol = profile.politics[snap];
  const geo = profile.geography[0];
  const gf = profile.geo_facts;
  const leaders = (role: string) => profile.leaders.filter((l) => l.role === role)
    .sort((a, b) => (b.start ?? "").localeCompare(a.start ?? "")).slice(0, 12);

  return (
    <div className="ra-fade-in grid gap-4">
      <section className="rounded-lg border border-line bg-surface p-4">
        <div className="flex flex-wrap items-baseline gap-3">
          <h2 className="font-serif text-2xl">{name}</h2>
          {country && <AskButton onAsk={onAsk} focus={{ kind: "country", id: country, label: c?.name ?? country }} />}
          {c && <><AccessTag access={c.access} /><span className="text-[13px] text-muted">Rank {c.rank} · score {c.score} (relevance {c.relevance} × (6 − time-to-data {c.time_to_data}))</span></>}
        </div>
        {c && c.routes.length > 0 && (
          <ul className="mt-2 list-disc pl-5 text-[13px] text-muted">{c.routes.map((r) => <li key={r}>{r}</li>)}</ul>
        )}
        {gf && (
          <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-[13px] sm:grid-cols-[auto_1fr_auto_1fr]">
            <dt className="text-muted">Capital</dt><dd>{gf.capital ?? "—"}</dd>
            <dt className="text-muted">Distance to New Delhi</dt><dd className="num">{gf.km_to_new_delhi.toLocaleString("en-IN")} km</dd>
            <dt className="text-muted">Landlocked</dt><dd>{gf.landlocked ? "Yes" : "No"}</dd>
            <dt className="text-muted">Source</dt><dd className="text-muted">Wikidata (CC0), great-circle distance between capitals</dd>
          </dl>
        )}
      </section>

      <section className="rounded-lg border border-line bg-surface p-4">
        <h3 className="mb-2 text-[12px] font-semibold uppercase tracking-wide text-muted">Latest values · click a row to plot it</h3>
        {groups.length === 0 && <p className="text-muted">No series stored for this country.</p>}
        <div className="grid gap-4 xl:grid-cols-2">
          {groups.map(([layer, rows]) => (
            <div key={layer}>
              <h4 className="mb-1 text-[13px] font-semibold">{LAYER_LABELS[layer] ?? layer}</h4>
              <table className="w-full text-[12.5px]">
                <tbody>
                  {rows.map((r) => {
                    const delta = r.last != null && r.year_ago != null ? r.last - r.year_ago : null;
                    return (
                      <tr key={r.code} onClick={() => onPlot(r.code)} className="cursor-pointer border-b border-line hover:bg-surface-2">
                        <td className="py-1 pr-2">{r.name}<span className="ml-1 text-[11px] text-muted">{r.unit}</span>
                          <AskButton onAsk={onAsk} focus={{ kind: "series", id: r.code, label: `${r.name} (${r.code})` }} /></td>
                        <td className="num pr-2 text-right">{fmt(r.last)}</td>
                        <td className="num pr-2 text-right text-muted" title="Change versus one year earlier">
                          {delta == null ? "" : `${delta >= 0 ? "+" : ""}${fmt(delta)}`}
                        </td>
                        <td className="num text-right text-[11.5px] text-muted">{r.last_date}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ))}
        </div>
      </section>

      <div className="grid gap-4 xl:grid-cols-2">
        <section className="rounded-lg border border-line bg-surface p-4">
          <h3 className="mb-2 text-[12px] font-semibold uppercase tracking-wide text-muted">Political environment over time</h3>
          {pol ? (
            <>
              <div className="mb-2 flex flex-wrap items-center gap-2 text-[12.5px]">
                <label className="text-muted" htmlFor="asof">As of</label>
                <select id="asof" value={snap} onChange={(e) => setSnap(+e.target.value)}
                  className="rounded-md border border-line bg-surface px-2 py-1">
                  {profile.politics.map((p, i) => <option key={p.revid} value={i}>{p.asof}</option>)}
                </select>
                <a href={pol.url} target="_blank" rel="noreferrer" className="text-brand underline">
                  {pol.title}, revision {pol.rev_timestamp.slice(0, 10)}
                </a>
              </div>
              <p className="max-h-[420px] overflow-auto whitespace-pre-wrap text-[13.5px] leading-relaxed">{pol.text}</p>
              <p className="mt-2 text-[11.5px] text-muted">
                Wikipedia lead section as it stood on the as-of date (CC BY-SA 4.0). Text written before that date only, so it is safe to use without look-ahead.
              </p>
            </>
          ) : <p className="text-muted">No politics snapshots stored yet (run: python -m country_data text wikipedia).</p>}
        </section>

        <section className="rounded-lg border border-line bg-surface p-4">
          <h3 className="mb-2 text-[12px] font-semibold uppercase tracking-wide text-muted">Heads of government and state</h3>
          {profile.leaders.length ? (
            <div className="grid gap-4 sm:grid-cols-2">
              {["head_of_government", "head_of_state"].map((role) => (
                <div key={role}>
                  <h4 className="mb-1 text-[13px] font-semibold">{role === "head_of_government" ? "Government" : "State"}</h4>
                  <table className="w-full text-[12.5px]">
                    <tbody>
                      {leaders(role).map((l, i) => (
                        <tr key={i} className="border-b border-line">
                          <td className="py-1 pr-2">{l.person}</td>
                          <td className="num text-right text-[11.5px] text-muted">{l.start?.slice(0, 7) ?? "?"} – {l.end?.slice(0, 7) ?? "now"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ))}
            </div>
          ) : <p className="text-muted">No leader records.</p>}
          <p className="mt-2 text-[11.5px] text-muted">Wikidata (CC0), crowd-edited: coverage varies by country, and recent entries should be checked.</p>
        </section>
      </div>

      <section className="rounded-lg border border-line bg-surface p-4">
        <h3 className="mb-2 text-[12px] font-semibold uppercase tracking-wide text-muted">Geography</h3>
        {geo ? (
          <>
            <p className="max-h-[360px] overflow-auto whitespace-pre-wrap text-[13.5px] leading-relaxed">{geo.text}</p>
            <p className="mt-2 text-[11.5px] text-muted">
              <a href={geo.url} target="_blank" rel="noreferrer" className="text-brand underline">{geo.title}</a>, revision {geo.rev_timestamp.slice(0, 10)} (CC BY-SA 4.0).
            </p>
          </>
        ) : <p className="text-muted">No geography text stored yet.</p>}
      </section>
    </div>
  );
}
