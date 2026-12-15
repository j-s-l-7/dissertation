"use client";

import { useEffect, useState } from "react";
import { getIssues } from "@/lib/api";
import type { KnownIssue } from "@/lib/types";

const STATUS: Record<KnownIssue["status"], { label: string; icon: string; cls: string }> = {
  fixed: { label: "Fixed", icon: "✓", cls: "text-brand" },
  screened: { label: "Screened out", icon: "◐", cls: "text-warn" },
  open: { label: "Open", icon: "!", cls: "text-bad" },
  documented: { label: "Documented", icon: "i", cls: "text-muted" },
};

/** Known data issues found by checks, with what was done; filtered to the selected country (plus store-wide ones). */
export default function KnownIssues({ country }: { country: string | null }) {
  const [issues, setIssues] = useState<KnownIssue[] | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  useEffect(() => { getIssues().then((r) => setIssues(r.issues)).catch(() => setIssues([])); }, []);
  if (!issues) return null;
  const rows = issues.filter((i) => !country || i.market === country || i.market === "ALL");
  if (!rows.length) return null;
  return (
    <div className="mb-4 rounded-md border border-line">
      <h3 className="border-b border-line px-3 py-2 text-[13px] font-semibold">Known data issues{country ? ` · ${country}` : ""}
        <span className="ml-2 font-normal text-muted">found by checks; click a row for the detail</span></h3>
      <table className="w-full text-[12.5px]">
        <tbody>
          {rows.map((i) => {
            const st = STATUS[i.status] ?? STATUS.open;
            return (
              <tr key={i.id} className="cursor-pointer border-b border-line align-top last:border-b-0 hover:bg-surface-2"
                onClick={() => setOpen(open === i.id ? null : i.id)} aria-expanded={open === i.id}>
                <td className={`w-28 whitespace-nowrap px-3 py-1.5 font-semibold ${st.cls}`}>{st.icon} {st.label}</td>
                <td className="w-14 py-1.5 font-mono text-[11.5px] text-muted">{i.market}</td>
                <td className="w-40 py-1.5 text-muted">{i.period}</td>
                <td className="py-1.5 pr-3">
                  <span>{i.effect}</span>
                  {open === i.id && (
                    <div className="mt-1.5 space-y-1 text-muted">
                      <p><span className="font-semibold text-ink">Cause.</span> {i.mechanism}</p>
                      <p><span className="font-semibold text-ink">Fix.</span> {i.fix}</p>
                      <p>Found {i.found}.</p>
                    </div>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
