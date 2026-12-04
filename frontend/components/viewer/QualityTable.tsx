"use client";

import { useMemo, useState } from "react";
import { seriesFlags } from "@/lib/facets";
import { LAYER_LABELS, type Meta } from "@/lib/types";
import type { Focus } from "@/lib/focus";
import AskButton from "./AskButton";
import KnownIssues from "./KnownIssues";

type Key = "code" | "layer" | "source" | "n_obs" | "first_date" | "last_date" | "max_gap_days" | "non_positive";
const COLS: [Key, string, boolean][] = [
  ["code", "Series", false], ["layer", "Layer", false], ["source", "Source", false], ["n_obs", "Obs", true],
  ["first_date", "First", false], ["last_date", "Last", false], ["max_gap_days", "Max gap (days)", true],
  ["non_positive", "Non-positive", true],
];

/** Every stored series with its source, licence and the checks run at fetch time. */
export default function QualityTable({ meta, country, onAsk }: { meta: Meta; country: string | null; onAsk?: (f: Focus) => void }) {
  const [q, setQ] = useState("");
  const [onlyFlags, setOnlyFlags] = useState(false);
  const [sort, setSort] = useState<{ key: Key; dir: 1 | -1 }>({ key: "layer", dir: 1 });

  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return meta.series
      .map((s) => ({ s, flags: seriesFlags(s) }))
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
      <KnownIssues country={country} />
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
                <td className="py-1 pr-3"><span className="font-mono text-[11.5px]">{s.code}</span>
                  <AskButton onAsk={onAsk} focus={{ kind: "series", id: s.code, label: `${s.name} (${s.code})` }} />
                  <div className="text-[11.5px] text-muted">{s.name}</div></td>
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
