"use client";

import { useEffect, useMemo, useState } from "react";
import { getJumps, type JumpList } from "@/lib/api";
import Seg from "./Seg";

/** One market's large price jumps (country_data/quality/jumps.py), in a side panel: what each one is judged to be, the
 *  evidence, and for real moves the likely reason, with a link to the company's filing where there is one. */

const VERDICT = { real: { label: "Real move", cls: "text-brand" }, error: { label: "Data error", cls: "text-bad" }, unclear: { label: "Unclear", cls: "text-warn" } };
const day = (s: string) => new Date(s).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
const n = (x: number | undefined) => (x ?? 0).toLocaleString("en-IN");

export default function JumpPanel({ iso3, name, onClose }: { iso3: string; name: string; onClose: () => void }) {
  const [d, setD] = useState<JumpList | null>(null);
  const [failed, setFailed] = useState(false);
  const [show, setShow] = useState<"explained" | "real" | "error" | "unclear">("explained");
  useEffect(() => { getJumps(iso3).then((x) => { setD(x); if (!x.explained) setShow("real"); }).catch(() => setFailed(true)); }, [iso3]);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);
  const rows = useMemo(() => (d?.jumps ?? []).filter((j) => show === "explained" ? j.verdict === "real" && j.reason_kind !== "not found" : j.verdict === show), [d, show]);

  return (
    <aside role="dialog" aria-label={`Price jumps, ${name}`}
      className="ra-fade-in fixed inset-y-0 right-0 z-30 flex w-full max-w-[620px] flex-col border-l border-line bg-surface shadow-[-8px_0_24px_rgba(0,0,0,0.12)]">
      <header className="flex items-start justify-between gap-3 border-b border-line p-4">
        <div>
          <h3 className="font-serif text-xl">Large price jumps: {name}</h3>
          <p className="mt-1 text-[12.5px] text-muted">
            Every daily move that looks like a missed split or a wrong unit, or that is above 50% and comes back within a week.
          </p>
        </div>
        <button onClick={onClose} className="rounded-md px-2 py-1 text-[13.5px] text-muted hover:bg-surface-2 hover:text-ink">Close</button>
      </header>
      {failed && <p className="p-4 text-[13.5px] text-bad">The list could not be loaded.</p>}
      {!d && !failed && <p className="p-4 text-[13.5px] text-muted">Loading…</p>}
      {d && (
        <div className="flex min-h-0 flex-1 flex-col">
          <div className="border-b border-line p-4">
            <p className="text-[13px]">
              {n(d.counts.real)} real moves ({n(d.explained)} with a likely reason) · {n(d.counts.error)} errors ({n(d.corrected)} proven and corrected) ·
              {" "}{n(d.counts.unclear)} unclear · {n(d.counts.thin)} trades in shares that normally do not trade · {n(d.counts.tick)} moves of a few price ticks in penny shares
            </p>
            <div className="mt-3">
              <Seg value={show} onChange={setShow} options={[["explained", "Real, with a reason"], ["real", "All real"], ["error", "Errors"], ["unclear", "Unclear"]]} />
            </div>
          </div>
          <ul className="min-h-0 flex-1 overflow-y-auto">
            {rows.map((j) => (
              <li key={`${j.symbol}${j.date}`} className="border-b border-line px-4 py-2.5 text-[13px]">
                <div className="flex flex-wrap items-baseline gap-x-2">
                  <span className="font-semibold">{j.name ?? j.symbol}</span>
                  <span className="text-[12px] text-muted">{j.symbol} · {day(j.date)}</span>
                  <span className="num ml-auto font-semibold">{j.size}</span>
                </div>
                <div><span className={`font-semibold ${VERDICT[j.verdict].cls}`}>{VERDICT[j.verdict].label}</span>{j.proven ? " (corrected)" : ""}: {j.why}</div>
                {j.verdict === "real" && j.reason && (
                  <div className="text-muted">
                    {j.reason_kind === "not found" ? "" : "Likely reason: "}{j.reason}
                    {j.reason_link && <> · <a href={j.reason_link} target="_blank" rel="noreferrer" className="text-brand underline">filing</a></>}
                  </div>
                )}
              </li>
            ))}
            {rows.length === 0 && <li className="p-4 text-[13px] text-muted">None.</li>}
          </ul>
          <p className="border-t border-line p-3 text-[12px] text-muted">
            A filing on the day is a likely reason, not proof: one is there on 23% of real jump days and on 8% of ordinary days. Reasons come from US filings and
            market data only, so &ldquo;no filing found&rdquo; does not mean there was no reason. Up to 100 of each kind are listed, newest first.
          </p>
        </div>
      )}
    </aside>
  );
}
