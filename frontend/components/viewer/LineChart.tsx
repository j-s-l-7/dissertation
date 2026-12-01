"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { decimate, fmt, isoDate, logTicks, niceTicks, timeTicks, type Pt } from "@/lib/stats";

export type Line = { code: string; label: string; slot: number; pts: Pt[] };

const M = { top: 14, right: 118, bottom: 26, left: 58 };
const HEIGHT = 400;

/** Last point at or before t (binary search). */
function at(pts: Pt[], t: number): Pt | null {
  let lo = 0;
  let hi = pts.length - 1;
  let best: Pt | null = null;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (pts[mid].t <= t) {
      best = pts[mid];
      lo = mid + 1;
    } else hi = mid - 1;
  }
  return best;
}

/** One y-axis, thin 2px lines, recessive grid, crosshair tooltip, direct labels for up to 4 series. */
export default function LineChart({ lines, log, unit }: { lines: Line[]; log: boolean; unit: string }) {
  const wrap = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(800);
  const [hover, setHover] = useState<{ t: number; x: number; y: number } | null>(null);

  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(320, e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const geo = useMemo(() => {
    const all = lines.flatMap((l) => l.pts).filter((p) => !log || p.v > 0);
    if (!all.length) return null;
    const t0 = Math.min(...lines.map((l) => l.pts[0]?.t ?? Infinity));
    const t1 = Math.max(...lines.map((l) => l.pts[l.pts.length - 1]?.t ?? -Infinity));
    let lo = Math.min(...all.map((p) => p.v));
    let hi = Math.max(...all.map((p) => p.v));
    if (lo === hi) {
      lo -= 1;
      hi += 1;
    }
    const pad = log ? 0 : (hi - lo) * 0.04;
    const yMin = log ? lo : lo - pad;
    const yMax = log ? hi : hi + pad;
    const iw = width - M.left - M.right;
    const ih = HEIGHT - M.top - M.bottom;
    const x = (t: number) => M.left + ((t - t0) / Math.max(1, t1 - t0)) * iw;
    const y = log
      ? (v: number) => M.top + (1 - (Math.log(v) - Math.log(yMin)) / (Math.log(yMax) - Math.log(yMin))) * ih
      : (v: number) => M.top + (1 - (v - yMin) / (yMax - yMin)) * ih;
    const yt = log ? logTicks(yMin, yMax) : niceTicks(yMin, yMax);
    const paths = lines.map((l) => {
      const pts = decimate(l.pts.filter((p) => !log || p.v > 0), x, iw);
      return { ...l, d: pts.map((p, i) => `${i ? "L" : "M"}${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`).join("") };
    });
    // direct labels at line ends, pushed apart so they never collide
    const labels = lines.length <= 4
      ? lines
          .map((l) => {
            const p = l.pts[l.pts.length - 1];
            return { slot: l.slot, label: l.label, y: p ? y(p.v) : 0 };
          })
          .sort((a, b) => a.y - b.y)
      : [];
    for (let i = 1; i < labels.length; i++) labels[i].y = Math.max(labels[i].y, labels[i - 1].y + 14);
    return { t0, t1, x, y, yt, xt: timeTicks(t0, t1), paths, labels, iw, ih };
  }, [lines, log, width]);

  if (!geo) return <div className="h-[400px] grid place-items-center text-muted text-sm">No data in this range.</div>;

  const onMove = (e: React.PointerEvent<SVGRectElement>) => {
    const r = (e.currentTarget.ownerSVGElement as SVGSVGElement).getBoundingClientRect();
    const px = e.clientX - r.left;
    const t = geo.t0 + ((px - M.left) / geo.iw) * (geo.t1 - geo.t0);
    setHover({ t, x: e.clientX, y: e.clientY });
  };
  const hoverRows = hover
    ? lines.map((l) => ({ l, p: at(l.pts, hover.t) })).filter((r): r is { l: Line; p: Pt } => r.p !== null)
    : [];
  const hx = hover ? geo.x(Math.min(Math.max(hover.t, geo.t0), geo.t1)) : 0;

  return (
    <div ref={wrap} className="relative">
      <svg className="chart w-full" height={HEIGHT} role="img" aria-label={`Line chart, ${lines.length} series, unit ${unit}`}>
        <g className="grid">
          {geo.yt.map((v) => (
            <g key={v}>
              <line x1={M.left} x2={width - M.right} y1={geo.y(v)} y2={geo.y(v)} />
              <text x={M.left - 8} y={geo.y(v) + 4} textAnchor="end" className="num">{fmt(v)}</text>
            </g>
          ))}
        </g>
        <line className="axis" x1={M.left} x2={width - M.right} y1={HEIGHT - M.bottom} y2={HEIGHT - M.bottom} />
        {geo.xt.map((t) => (
          <text key={t} x={geo.x(t)} y={HEIGHT - 8} textAnchor="middle">
            {geo.t1 - geo.t0 < 2 * 365 * 86_400_000 ? isoDate(t).slice(0, 7) : new Date(t).getUTCFullYear()}
          </text>
        ))}
        {geo.paths.map((p) => (
          <path key={p.code} className="series" d={p.d} style={{ stroke: `var(--series-${p.slot + 1})` }} />
        ))}
        {geo.labels.map((l) => (
          <text key={l.slot} className="label" x={width - M.right + 8} y={l.y + 4}>
            {l.label.length > 16 ? `${l.label.slice(0, 15)}…` : l.label}
          </text>
        ))}
        {hover && (
          <g>
            <line className="crosshair" x1={hx} x2={hx} y1={M.top} y2={HEIGHT - M.bottom} />
            {hoverRows.map(({ l, p }) => (
              <circle key={l.code} className="dot" cx={geo.x(p.t)} cy={geo.y(p.v)} r={4.5}
                style={{ fill: `var(--series-${l.slot + 1})` }} />
            ))}
          </g>
        )}
        <rect x={M.left} y={M.top} width={geo.iw} height={geo.ih} fill="transparent"
          onPointerMove={onMove} onPointerLeave={() => setHover(null)} />
      </svg>
      {hover && hoverRows.length > 0 && (
        <div className="pointer-events-none fixed z-20 min-w-48 rounded-lg border border-line bg-surface px-3 py-2 text-[12.5px] shadow-lg"
          style={{ left: hover.x + 14, top: hover.y + 14 }}>
          <div className="mb-1 text-muted">{isoDate(hoverRows[0].p.t)}</div>
          {hoverRows.map(({ l, p }) => (
            <div key={l.code} className="flex justify-between gap-4">
              <span><span className="mr-1.5 inline-block size-2.5 rounded-[3px] align-[-1px]"
                style={{ background: `var(--series-${l.slot + 1})` }} />{l.label}</span>
              <span className="num">{fmt(p.v)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
