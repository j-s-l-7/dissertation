"use client";

import { useMemo, useState } from "react";
import { LAYER_LABELS, type Meta, type SeriesMeta } from "@/lib/types";

const STALE_DAYS = { D: 10, M: 95, Y: 800 } as const;
type Key = "code" | "layer" | "source" | "n_obs" | "first_date" | "last_date" | "max_gap_days" | "non_positive";
const COLS: [Key, string, boolean][] = [
  ["code", "Series", false], ["layer", "Layer", false], ["source", "Source", false], ["n_obs", "Obs", true],
  ["first_date", "First", false], ["last_date", "Last", false], ["max_gap_days", "Max gap (days)", true],
  ["non_positive", "Non-positive", true],
];

function staleDays(s: SeriesMeta): number | null {
  return s.last_date ? Math.round((Date.now() - Date.parse(s.last_date)) / 86_400_000) : null;
}

/** Every stored series with its source, licence and the checks run at fetch time. */
export default function QualityTable({ meta, country }: { meta: Meta; country: string | null }) {
  const [q, setQ] = useState("");
  const [onlyFlags, setOnlyFlags] = useState(false);
  const [sort, setSort] = useState<{ key: Key; dir: 1 | -1 }>({ key: "layer", dir: 1 });

  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return meta.series
      .map((s) => {
        const stale = staleDays(s);
        const flags = [
          s.non_positive > 0 && `${s.non_positive} non-positive values`,
          stale != null && stale > STALE_DAYS[s.freq] && `stale ${stale} days`,
          (s.max_gap_days ?? 0) > (s.freq === "D" ? 30 : s.freq === "M" ? 70 : 800) && `gap of ${s.max_gap_days} days`,
        ].filter(Boolean) as string[];
        return { s, flags };
      })
      .filter(({ s, flags }) => (!country || s.country_iso3 === country) && (!onlyFlags || flags.length)
        && (!needle || `${s.code} ${s.name} ${s.source} ${s.licence}`.toLowerCase().includes(needle)))
      .sort((a, b) => {
        const x = a.s[sort.key] ?? "";
        const y = b.s[sort.key] ?? "";
        return (x < y ? -1 : x > y ? 1 : a.s.code.localeCompare(b.s.code)) * sort.dir;
      });
  }, [meta, country, q, onlyFlags, sort]);

  return (
    <section className="rounded-lg border border-line bg-surface p-4">
      <div className="mb-3 flex flex-wrap items-center gap-3 text-[13px]">
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter by code, name, source or licence"
          className="w-80 rounded-md border border-line bg-surface px-2 py-1.5" />
        <label className="flex items-center gap-1.5 text-muted">
          <input type="checkbox" checked={onlyFlags} onChange={(e) => setOnlyFlags(e.target.checked)} /> Only series with flags
        </label>
        <span className="text-muted">{rows.length} series</span>
      </div>
      <div className="max-h-[70vh] overflow-auto">
        <table className="w-full text-[12.5px]">
          <thead className="sticky top-0 bg-surface text-left text-muted">
            <tr className="border-b border-line">
              {COLS.map(([k, label, num]) => (
                <th key={k} onClick={() => setSort((s) => ({ key: k, dir: s.key === k ? (-s.dir as 1 | -1) : 1 }))}
                  className={`cursor-pointer py-1.5 pr-3 font-semibold ${num ? "text-right" : ""}`}>
                  {label}{sort.key === k ? (sort.dir === 1 ? " ↑" : " ↓") : ""}
                </th>
              ))}
              <th className="pr-3 font-semibold">Flags</th>
              <th className="font-semibold">Licence</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ s, flags }) => (
              <tr key={s.code} className="border-b border-line align-top">
                <td className="py-1 pr-3"><span className="font-mono text-[11.5px]">{s.code}</span><div className="text-[11.5px] text-muted">{s.name}</div></td>
                <td className="pr-3">{LAYER_LABELS[s.layer] ?? s.layer}</td>
                <td className="pr-3">{s.source}<div className="font-mono text-[11px] text-muted">{s.source_code}</div></td>
                <td className="num pr-3 text-right">{s.n_obs.toLocaleString("en-IN")}</td>
                <td className="num pr-3">{s.first_date}</td>
                <td className="num pr-3">{s.last_date}</td>
                <td className="num pr-3 text-right">{s.max_gap_days ?? "—"}</td>
                <td className={`num pr-3 text-right ${s.non_positive ? "font-semibold text-bad" : ""}`}>{s.non_positive}</td>
                <td className="pr-3 text-[11.5px]">{flags.length ? <span className="text-warn">⚠ {flags.join("; ")}</span> : <span className="text-muted">ok</span>}</td>
                <td className="max-w-72 text-[11.5px] text-muted">{s.licence}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
