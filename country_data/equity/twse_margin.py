"""Taiwan Stock Exchange margin trading (信用交易): daily margin-purchase and short-sale balances, market-wide and
per stock, from 2001 (raw files from `bulk twse_margin`, one JSON per trading day, TWSE MI_MARGN).

  python -m country_data exchange twse-margin

Writes equity/exchange/TWN/:
  margin_market_daily.parquet   date, margin_units, short_units (balances in trading units of 1,000 shares),
                                margin_amount_ktwd (financed amount, thousand TWD), plus day's buys/sells
  margin_stock_daily.parquet    date, code, margin_buy/sell/repay/balance/limit, short_sell/buy/repay/balance/limit,
                                offset (day trades netted)
  margin_stock_monthly.parquet  month, symbol (<code>.TW), margin_balance, short_balance, short_to_margin,
                                margin_chg_1m, short_chg_1m; available_from = the day after month end (TWSE publishes
                                in the evening after the close)
Retail margin use is a sentiment and leverage measure; a high short-to-margin ratio can precede squeezes.
"""
from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from country_data.equity.prices import equity_dir

STOCK_COLS = ["code", "name", "margin_buy", "margin_sell", "margin_repay", "margin_prev", "margin_balance",
              "margin_limit", "short_buy", "short_sell", "short_repay", "short_prev", "short_balance", "short_limit",
              "offset", "note"]
NUM = [c for c in STOCK_COLS if c not in ("code", "name", "note")]


def _num(v):
    try:
        return float(str(v).replace(",", "").strip() or "nan")
    except ValueError:
        return np.nan


def parse_day(path: Path) -> tuple[dict | None, list]:
    d = json.loads(path.read_text())
    if d.get("stat") != "OK" or not d.get("tables"):
        return None, []
    date = pd.Timestamp(d["date"])
    market, stocks = None, []
    for t in d["tables"]:
        title = t.get("title") or ""
        rows = t.get("data") or []
        if "信用交易統計" in title and len(rows) >= 3:
            m = {r[0]: r[1:] for r in rows}
            fin = next((v for k, v in m.items() if k.startswith("融資(")), None)
            sht = next((v for k, v in m.items() if k.startswith("融券(")), None)
            amt = next((v for k, v in m.items() if k.startswith("融資金額")), None)
            market = {"date": date,
                      "margin_buy_units": _num(fin[0]) if fin else np.nan, "margin_sell_units": _num(fin[1]) if fin else np.nan,
                      "margin_units": _num(fin[4]) if fin else np.nan,
                      "short_sell_units": _num(sht[1]) if sht else np.nan, "short_units": _num(sht[4]) if sht else np.nan,
                      "margin_amount_ktwd": _num(amt[4]) if amt else np.nan}
        elif "融資融券彙總" in title and t.get("fields") and len(t["fields"]) == 16:
            for r in rows:
                stocks.append([date, *r[:16]])
    return market, stocks


def build(root: Path, workers: int = 4, log=print) -> dict:
    raw = Path(root) / "raw" / "twse_margin"
    files = sorted(raw.glob("*.json"))
    markets, stocks = [], []
    with ProcessPoolExecutor(workers) as ex:
        for m, s in ex.map(parse_day, files, chunksize=64):
            if m:
                markets.append(m)
            stocks.extend(s)
    out = equity_dir(root) / "exchange" / "TWN"
    out.mkdir(parents=True, exist_ok=True)
    mk = pd.DataFrame(markets).sort_values("date")
    mk.to_parquet(out / "margin_market_daily.parquet", index=False)
    st = pd.DataFrame(stocks, columns=["date", *STOCK_COLS])
    for c in NUM:
        st[c] = st[c].map(_num).astype("float32")
    st["code"] = st["code"].astype(str).str.strip()
    st = st.drop(columns=["name", "note"]).drop_duplicates(["date", "code"])
    st.to_parquet(out / "margin_stock_daily.parquet", index=False)
    # month-end balances per stock
    st["month"] = st["date"] + pd.offsets.MonthEnd(0)
    last = st.sort_values("date").groupby(["code", "month"]).tail(1)
    mo = last[["code", "month", "margin_balance", "short_balance"]].copy()
    mo = mo.sort_values(["code", "month"])
    g = mo.groupby("code")
    prev_month = g["month"].shift(1)
    contiguous = prev_month == mo["month"] - pd.offsets.MonthEnd(1)
    mo["margin_chg_1m"] = (mo["margin_balance"] / g["margin_balance"].shift(1) - 1).where(contiguous)
    mo["short_chg_1m"] = (mo["short_balance"] / g["short_balance"].shift(1) - 1).where(contiguous)
    mo["short_to_margin"] = mo["short_balance"] / mo["margin_balance"].where(mo["margin_balance"] > 0)
    mo = mo.replace([np.inf, -np.inf], np.nan)
    last_day = st["date"].max()
    if last_day != last_day + pd.offsets.MonthEnd(0):  # drop the unfinished current month
        mo = mo[mo["month"] < last_day + pd.offsets.MonthEnd(0)]
    mo["symbol"] = mo["code"] + ".TW"
    mo["available_from"] = mo["month"] + pd.Timedelta(days=1)
    mo.to_parquet(out / "margin_stock_monthly.parquet", index=False)
    res = {"days": int(len(mk)), "first": str(mk["date"].min().date()), "last": str(mk["date"].max().date()),
           "stock_days": int(len(st)), "stocks": int(st["code"].nunique()), "stock_months": int(len(mo))}
    log(f"TWSE margin: {res['days']:,} days {res['first']} to {res['last']}; {res['stock_days']:,} stock-days, "
        f"{res['stocks']:,} codes; {res['stock_months']:,} stock-months -> {out}")
    return res
