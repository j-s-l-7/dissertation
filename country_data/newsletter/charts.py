"""Charts for Nishkarsh: line charts drawn as SVG straight from the data, shown inline on the web edition with a
hover readout, and rendered to PNG by headless Chrome for the email (email clients show images, not SVG or scripts).

The style follows the dataviz rules the viewer uses: 2px lines in the viewer's series colours in a fixed order
(checked for colour-blind separation with the dataviz palette validator), a faint horizontal grid only, values and
names at the line ends in text colours (so no legend), and a table of the same figures beside every chart on the web.
"""
from __future__ import annotations

import html
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from country_data.newsletter.edition import level_text
from country_data.newsletter.i18n import EN, Lang

PALETTE = ("#257de0", "#f47230", "#00b894", "#f2a600")
INK, INK2, MUTED, GRID = "#1d1d1f", "#424245", "#86868b", "#ecebe6"
SANS = "-apple-system, BlinkMacSystemFont, 'Helvetica Neue', Arial, sans-serif"
CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
DAY_NS = 86_400 * 10**9


def _ticks(lo: float, hi: float, n: int = 4) -> tuple[list[float], int]:
    """Round axis values covering lo..hi in about n steps, and the decimals they need."""
    span = (hi - lo) or abs(hi) * 0.02 or 1.0
    raw = span / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if raw <= m * mag * (1 + 1e-9))
    first, last = math.floor(lo / step) * step, math.ceil(hi / step) * step
    if last - first < step:
        last = first + step
    decimals = max(0, -math.floor(math.log10(step) + 1e-9)) + (1 if round(step / mag, 6) == 2.5 else 0)
    return [first + i * step for i in range(int(round((last - first) / step)) + 1)], decimals


def _months(t0: pd.Timestamp, t1: pd.Timestamp, most: int = 6) -> tuple[list[pd.Timestamp], int]:
    span = (t1.year - t0.year) * 12 + (t1.month - t0.month)
    step = next((s for s in (1, 2, 3, 6, 12) if span / s <= most), 24)
    d = pd.Timestamp(t0.year, t0.month, 1)
    if d < t0:
        d += pd.DateOffset(months=1)
    out = []
    while d <= t1:
        if (d.month - 1) % step == 0:
            out.append(d)
        d += pd.DateOffset(months=1)
    return out, step


def _label(v: float, cfg: dict, L: Lang = EN) -> str:
    return level_text(v, cfg, L).replace("\u00a0", " ")


def _tick_label(v: float, decimals: int, cfg: dict, L: Lang = EN) -> str:
    style, prefix = cfg.get("style"), cfg.get("prefix", "")
    text = L.n(f"{v:,.{decimals}f}".replace("-", "−"))
    return f"{prefix}{text}{'%' if style == 'rate' and cfg.get('suffix', '%') == '%' else ''}"


def line_svg(lines: list[dict], width: int = 512, height: int = 236, hover: bool = False,
             L: Lang = EN) -> tuple[str, dict]:
    """The chart for `lines` ([{'name', 'row', 'series'}]) and its coordinate frame for the web page's readout."""
    e = html.escape
    multi = len(lines) > 1
    x0, x1, y0, y1 = 46, width - (112 if multi else 64), 10, height - 26
    t0 = min(ln["series"].index[0] for ln in lines)
    t1 = max(ln["series"].index[-1] for ln in lines)
    values = np.concatenate([ln["series"].to_numpy(dtype=float) for ln in lines])
    ticks, decimals = _ticks(float(np.nanmin(values)), float(np.nanmax(values)))
    v0, v1 = ticks[0], ticks[-1]
    tspan = max(t1.value - t0.value, 1)

    def X(ns):
        return x0 + (np.asarray(ns, dtype="int64") - t0.value) / tspan * (x1 - x0)

    def Y(v):
        return y0 + (v1 - np.asarray(v, dtype=float)) / (v1 - v0) * (y1 - y0)

    cfg0 = lines[0]["row"].cfg
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" '
           f'height="{height}" font-family="{e(SANS)}" role="img">']
    for v in ticks:
        y = float(Y(v))
        out.append(f'<line x1="{x0}" x2="{x1}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID}" stroke-width="1"/>')
        out.append(f'<text x="{x0 - 8}" y="{y + 4:.1f}" text-anchor="end" font-size="11" fill="{MUTED}">'
                   f'{e(_tick_label(v, decimals, cfg0, L))}</text>')
    months, step = _months(t0, t1)
    for i, d in enumerate(months):
        year = L.n(str(d.year))
        label = year if step >= 12 else (f"{L.mon(d)} {year}" if d.month == 1 or i == 0 else L.mon(d))
        out.append(f'<text x="{float(X(d.value)):.1f}" y="{y1 + 18}" text-anchor="middle" font-size="11" '
                   f'fill="{MUTED}">{e(label)}</text>')
    ends = []
    for i, ln in enumerate(lines):
        s = ln["series"]
        xs, ys = X(s.index.asi8), Y(s.to_numpy(dtype=float))
        pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys))
        out.append(f'<polyline points="{pts}" fill="none" stroke="{PALETTE[i]}" stroke-width="2" '
                   f'stroke-linejoin="round" stroke-linecap="round"/>')
        ends.append([float(ys[-1]), float(xs[-1]), float(ys[-1]), i,
                     _label(float(s.iloc[-1]), ln["row"].cfg, L), ln["name"]])
    ends.sort()                                      # end labels top to bottom, at least 15px apart, inside the plot
    for k in range(1, len(ends)):
        ends[k][0] = max(ends[k][0], ends[k - 1][0] + 15)
    over = ends[-1][0] - (y1 - 2)
    if over > 0:
        for row in ends:
            row[0] -= over
    for label_y, x, y, i, value, name in ends:
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{PALETTE[i]}" stroke="#ffffff" stroke-width="2"/>')
        text = (f'<tspan fill="{INK2}">{e(name)} </tspan>' if name else "") + \
               f'<tspan fill="{INK}" font-weight="600">{e(value)}</tspan>'
        out.append(f'<text x="{x1 + 10}" y="{label_y + 4:.1f}" font-size="12">{text}</text>')
    if hover:
        out.append(f'<line class="xh" x1="0" x2="0" y1="{y0}" y2="{y1}" stroke="{INK2}" stroke-width="1" '
                   f'stroke-dasharray="2 3" visibility="hidden"/>')
        out += [f'<circle class="hd" r="4" fill="{PALETTE[i]}" stroke="#ffffff" stroke-width="2" '
                f'visibility="hidden"/>' for i in range(len(lines))]
    out.append("</svg>")
    frame = {"w": width, "x0": x0, "x1": x1, "y0": y0, "y1": y1, "v0": v0, "v1": v1,
             "t0": t0.value / DAY_NS, "t1": t1.value / DAY_NS,
             "lines": [{"n": e(ln["name"] or ""), "c": PALETTE[i],
                        "t": [round(t / DAY_NS, 3) for t in ln["series"].index.asi8],
                        "v": [round(float(v), 6) for v in ln["series"]],
                        "f": [e(_label(float(v), ln["row"].cfg, L)) for v in ln["series"]]}
                       for i, ln in enumerate(lines)]}
    return "".join(out), frame


def frame_json(frame: dict) -> str:
    return json.dumps(frame, separators=(",", ":")).replace("</", "<\\/")


def chrome() -> str | None:
    if Path(CHROME).exists():
        return CHROME
    return shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")


def to_png(svg: str, path: Path, width: int, height: int, scale: int = 2, timeout: int = 180) -> bool:
    """Render an SVG to a PNG at `scale`x with headless Chrome (in its own throwaway profile). False if there is no
    Chrome or it does not finish within `timeout` seconds."""
    binary = chrome()
    if not binary:
        return False
    path = Path(path)
    path.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "chart.html"
        page.write_text('<!doctype html><meta charset="utf-8"><style>html,body{margin:0;background:#fff}'
                        f'svg{{display:block}}</style>{svg}', encoding="utf-8")
        proc = subprocess.Popen([binary, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
                                 "--no-default-browser-check", "--disable-extensions", f"--user-data-dir={tmp}/profile",
                                 f"--force-device-scale-factor={scale}", f"--window-size={width},{height}",
                                 f"--screenshot={path}", page.as_uri()]
                                # Ubuntu 24.04 (GitHub's runners) blocks Chrome's sandbox; the page is our own SVG
                                + (["--no-sandbox"] if sys.platform.startswith("linux") else []),
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:            # a stuck Chrome: stop it and its helpers; the email links instead
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            path.unlink(missing_ok=True)
    return path.exists()
