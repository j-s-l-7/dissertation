import type { ObsSeries } from "./types";

/** Kinds where ratios make sense (rebasing, CAGR, % returns). Everything else (rates, yields, spreads,
 *  scores, indicators) is a level: compared by differences in its own unit. */
export const PRICE_KINDS = new Set([
  "price_index", "total_return_index", "etf_total_return", "etf_price", "commodity_price", "fx_rate",
]);

export type Pt = { t: number; v: number }; // t = epoch ms (UTC midnight)

const DAY = 86_400_000;

export function toPoints(o: ObsSeries): Pt[] {
  return o.dates.map((d, i) => ({ t: Date.parse(`${d}T00:00:00Z`), v: o.values[i] }));
}

export function clip(pts: Pt[], from: number | null): Pt[] {
  return from == null ? pts : pts.filter((p) => p.t >= from);
}

export function rebase(pts: Pt[]): Pt[] {
  const base = pts.find((p) => p.v > 0)?.v;
  return base ? pts.map((p) => ({ t: p.t, v: (p.v / base) * 100 })) : [];
}

function periodsPerYear(pts: Pt[]): number {
  if (pts.length < 3) return 1;
  const gaps = pts.slice(1).map((p, i) => (p.t - pts[i].t) / DAY).sort((a, b) => a - b);
  const med = gaps[Math.floor(gaps.length / 2)];
  if (med <= 4) return 252; // trading days
  if (med <= 40) return 12;
  if (med <= 100) return 4;
  return 1;
}

function std(xs: number[]): number | null {
  if (xs.length < 3) return null;
  const m = xs.reduce((a, b) => a + b, 0) / xs.length;
  return Math.sqrt(xs.reduce((a, b) => a + (b - m) ** 2, 0) / (xs.length - 1));
}

export type Stats = {
  n: number;
  first: Pt | null;
  last: Pt | null;
  cagr: number | null; // price kinds
  change: number | null; // level kinds: last - first, in the series unit
  vol: number | null; // annualised: log returns (price) or changes (level)
  maxDrawdown: number | null; // price kinds, as a negative fraction
  min: number | null;
  max: number | null;
};

export function stats(pts: Pt[], isPrice: boolean): Stats {
  const n = pts.length;
  const empty: Stats = { n, first: null, last: null, cagr: null, change: null, vol: null, maxDrawdown: null, min: null, max: null };
  if (!n) return empty;
  const first = pts[0];
  const last = pts[n - 1];
  const vals = pts.map((p) => p.v);
  const ppy = periodsPerYear(pts);
  const out: Stats = { ...empty, first, last, min: Math.min(...vals), max: Math.max(...vals) };
  if (isPrice) {
    const years = (last.t - first.t) / DAY / 365.25;
    if (first.v > 0 && last.v > 0 && years > 0.25) out.cagr = (last.v / first.v) ** (1 / years) - 1;
    const rets: number[] = [];
    for (let i = 1; i < n; i++) if (pts[i - 1].v > 0 && pts[i].v > 0) rets.push(Math.log(pts[i].v / pts[i - 1].v));
    const s = std(rets);
    out.vol = s == null ? null : s * Math.sqrt(ppy);
    let peak = -Infinity;
    let dd = 0;
    for (const v of vals) {
      peak = Math.max(peak, v);
      if (peak > 0) dd = Math.min(dd, v / peak - 1);
    }
    out.maxDrawdown = dd;
  } else {
    out.change = last.v - first.v;
    const diffs = pts.slice(1).map((p, i) => p.v - pts[i].v);
    const s = std(diffs);
    out.vol = s == null ? null : s * Math.sqrt(ppy);
  }
  return out;
}

/** Last value in each calendar month, keyed "YYYY-MM". */
export function monthEnd(pts: Pt[]): Map<string, number> {
  const m = new Map<string, number>();
  for (const p of pts) m.set(new Date(p.t).toISOString().slice(0, 7), p.v);
  return m;
}

function monthlyChanges(m: Map<string, number>, isPrice: boolean): Map<string, number> {
  const keys = [...m.keys()].sort();
  const out = new Map<string, number>();
  for (let i = 1; i < keys.length; i++) {
    const a = m.get(keys[i - 1])!;
    const b = m.get(keys[i])!;
    if (isPrice) {
      if (a > 0 && b > 0) out.set(keys[i], Math.log(b / a));
    } else out.set(keys[i], b - a);
  }
  return out;
}

/** Pearson correlation of monthly returns (prices) or monthly changes (levels); null under 12 months. */
export function correlation(a: Pt[], b: Pt[], aPrice: boolean, bPrice: boolean): { r: number; n: number } | null {
  const ca = monthlyChanges(monthEnd(a), aPrice);
  const cb = monthlyChanges(monthEnd(b), bPrice);
  const xs: number[] = [];
  const ys: number[] = [];
  for (const [k, v] of ca) {
    const w = cb.get(k);
    if (w !== undefined) {
      xs.push(v);
      ys.push(w);
    }
  }
  if (xs.length < 12) return null;
  const mx = xs.reduce((s, x) => s + x, 0) / xs.length;
  const my = ys.reduce((s, y) => s + y, 0) / ys.length;
  let sxy = 0, sxx = 0, syy = 0;
  for (let i = 0; i < xs.length; i++) {
    sxy += (xs[i] - mx) * (ys[i] - my);
    sxx += (xs[i] - mx) ** 2;
    syy += (ys[i] - my) ** 2;
  }
  return sxx && syy ? { r: sxy / Math.sqrt(sxx * syy), n: xs.length } : null;
}

/** Keep the min and max of each pixel column, in time order, so long daily series draw fast without
 *  hiding spikes. */
export function decimate(pts: Pt[], x: (t: number) => number, width: number): Pt[] {
  if (pts.length <= width * 2) return pts;
  const out: Pt[] = [];
  let col = -1;
  let lo: Pt | null = null;
  let hi: Pt | null = null;
  const flush = () => {
    if (lo && hi) out.push(...(lo.t <= hi.t ? (lo === hi ? [lo] : [lo, hi]) : [hi, lo]));
  };
  for (const p of pts) {
    const c = Math.floor(x(p.t));
    if (c !== col) {
      flush();
      col = c;
      lo = hi = p;
    } else {
      if (p.v < lo!.v) lo = p;
      if (p.v > hi!.v) hi = p;
    }
  }
  flush();
  return out;
}

export function niceTicks(min: number, max: number, count = 5): number[] {
  if (!isFinite(min) || !isFinite(max)) return [];
  if (min === max) return [min];
  const raw = (max - min) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? 10 * mag;
  const ticks: number[] = [];
  for (let v = Math.ceil(min / step) * step; v <= max + step * 1e-9; v += step) ticks.push(+v.toFixed(10));
  return ticks;
}

export function logTicks(min: number, max: number): number[] {
  const out: number[] = [];
  for (let e = Math.floor(Math.log10(min)); e <= Math.ceil(Math.log10(max)); e++)
    for (const m of [1, 2, 5]) {
      const v = m * 10 ** e;
      if (v >= min && v <= max) out.push(v);
    }
  return out.length >= 2 ? out : niceTicks(min, max);
}

export function timeTicks(t0: number, t1: number, maxTicks = 8): number[] {
  const y0 = new Date(t0).getUTCFullYear();
  const y1 = new Date(t1).getUTCFullYear();
  const span = y1 - y0;
  if (span < 2) {
    const out: number[] = [];
    const d = new Date(Date.UTC(y0, new Date(t0).getUTCMonth() + 1, 1));
    const stepM = span < 1 ? 2 : 3;
    while (d.getTime() <= t1) {
      out.push(d.getTime());
      d.setUTCMonth(d.getUTCMonth() + stepM);
    }
    return out;
  }
  const step = [1, 2, 5, 10, 20, 25, 50].find((s) => span / s <= maxTicks) ?? 50;
  const out: number[] = [];
  for (let y = Math.ceil((y0 + 1) / step) * step; y <= y1; y += step) out.push(Date.UTC(y, 0, 1));
  return out;
}

export function fmt(v: number | null | undefined, digits?: number): string {
  if (v == null || !isFinite(v)) return "—";
  const a = Math.abs(v);
  const d = digits ?? (a >= 1000 ? 0 : a >= 100 ? 1 : 2);
  if (a >= 1e12) return `${(v / 1e12).toFixed(2)}T`;
  if (a >= 1e9) return `${(v / 1e9).toFixed(2)}B`;
  if (a >= 1e7 && a < 1e9) return `${(v / 1e6).toFixed(1)}M`;
  return v.toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
}

export const pct = (v: number | null | undefined, digits = 1) =>
  v == null || !isFinite(v) ? "—" : `${(v * 100).toFixed(digits)}%`;

export const isoDate = (t: number) => new Date(t).toISOString().slice(0, 10);
