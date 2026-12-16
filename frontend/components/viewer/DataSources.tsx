"use client";

/** Data and sources: what is stored, known gaps and problems, and download progress, in one place. It gathers the
 *  former Coverage, Data quality (with known issues) and Completion tabs under plain headings. */
import { useState } from "react";
import type { Meta } from "@/lib/types";
import type { Focus } from "@/lib/focus";
import Completion from "./Completion";
import Coverage from "./Coverage";
import QualityTable from "./QualityTable";
import Seg from "./Seg";

type Part = "what" | "problems" | "progress";

export default function DataSources({ meta, country, onOpenScreen, onAsk }: {
  meta: Meta; country: string | null; onOpenScreen: (iso3: string) => void; onAsk: (f: Focus) => void;
}) {
  const [part, setPart] = useState<Part>("what");
  const sources = new Map<string, { n: number; licence: string }>();
  for (const s of meta.series) {
    const cur = sources.get(s.source);
    sources.set(s.source, { n: (cur?.n ?? 0) + 1, licence: cur?.licence ?? s.licence });
  }
  return (
    <div className="ra-fade-in grid gap-4">
      <section className="rounded-lg border border-line bg-surface p-5">
        <h2 className="font-serif text-2xl">Data and sources</h2>
        <p className="mt-1 max-w-3xl text-[14px] text-muted">
          Where the numbers come from, what is missing, and what is known to be wrong. Every series page also shows its own
          source and an OK or Check mark.
        </p>
        <div className="mt-3"><Seg value={part} onChange={setPart} options={[["what", "What is in here"], ["problems", "Known gaps and problems"], ["progress", "Download progress"]]} /></div>
      </section>
      {part === "what" && (
        <>
          <Coverage meta={meta} onOpenScreen={onOpenScreen} onAsk={onAsk} />
          <section className="rounded-lg border border-line bg-surface p-4">
            <h3 className="mb-2 font-serif text-lg">Sources and terms of use</h3>
            <div className="max-h-[480px] overflow-auto">
              <table className="w-full text-[13px]">
                <thead className="sticky top-0 bg-surface text-left text-[12px] text-muted">
                  <tr className="border-b border-line"><th className="py-1.5 pr-3 font-semibold">Source</th><th className="pr-3 text-right font-semibold">Series</th><th className="font-semibold">Terms of use</th></tr>
                </thead>
                <tbody>
                  {[...sources.entries()].sort((a, b) => b[1].n - a[1].n).map(([src, v]) => (
                    <tr key={src} className="border-b border-line"><td className="py-1 pr-3 font-mono text-[12px]">{src}</td><td className="num pr-3 text-right">{v.n.toLocaleString("en-IN")}</td><td className="text-muted">{v.licence}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="mt-2 text-[12px] text-muted">Yahoo prices are for personal use only. Do not publish the raw data.</p>
          </section>
        </>
      )}
      {part === "problems" && <QualityTable meta={meta} country={country} onAsk={onAsk} />}
      {part === "progress" && <Completion meta={meta} />}
    </div>
  );
}
