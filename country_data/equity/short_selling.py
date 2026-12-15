"""Short-selling data from free regulator files (plan phase 5).

  python -m country_data bulk finra_short sfc_short    # raw files
  python -m country_data exchange short               # monthly tables

USA, FINRA Reg SHO daily short-sale volume (consolidated NMS file, from 2018-08-01):
  exchange/USA/finra_short_monthly.parquet  per Yahoo symbol and month: short volume, total volume, trading days,
  short_ratio = short / total. Caveat: "total" is the volume reported to FINRA's facilities in that file, not
  all exchange volume, so the ratio is the short share of that volume, not short interest. Its level differs by
  venue mix; changes over time and differences across stocks are the usable part. `available_from` is the last
  trading day in the month (files are posted the same evening).
Hong Kong, SFC weekly aggregated reportable short positions (from the SFC CSVs):
  exchange/HKG/sfc_short_weekly.parquet  per Yahoo symbol (NNNN.HK) and reporting date: short position in shares
  and HK$. SFC publishes a week's positions about a week later, so `available_from` is the file's date + 7 days
  unless the publication date is known.
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

from country_data.equity.prices import equity_dir


def finra_symbol(s: pd.Series) -> pd.Series:
    """FINRA writes share classes as BRK/B; Yahoo as BRK-B."""
    return s.astype(str).str.strip().str.replace("/", "-", regex=False).str.replace(".", "-", regex=False)


def finra_monthly(root: Path, log=print) -> pd.DataFrame:
    files = sorted((Path(root) / "raw" / "finra_short").glob("CNMSshvol*.txt"))
    parts = []
    for f in files:
        d = pd.read_csv(f, sep="|", dtype={"Symbol": str, "Date": str},
                        usecols=["Date", "Symbol", "ShortVolume", "TotalVolume"])
        d = d[d["Date"].str.fullmatch(r"\d{8}", na=False)]  # the trailer line holds a record count
        parts.append(d)
    if not parts:
        return pd.DataFrame()
    d = pd.concat(parts, ignore_index=True)
    d["date"] = pd.to_datetime(d["Date"], format="%Y%m%d")
    d["symbol"] = finra_symbol(d["Symbol"])
    d["month"] = d["date"].dt.to_period("M").dt.to_timestamp(how="end").dt.normalize()
    g = d.groupby(["symbol", "month"])
    out = g.agg(short_volume=("ShortVolume", "sum"), total_volume=("TotalVolume", "sum"), days=("date", "nunique"),
                available_from=("date", "max")).reset_index()
    out["short_ratio"] = out["short_volume"] / out["total_volume"].where(out["total_volume"] > 0)
    out["available_from"] = out["available_from"].dt.date
    universe = set(pd.read_parquet(equity_dir(root) / "company.parquet", columns=["symbol"])["symbol"])
    linked = out["symbol"].isin(universe)
    log(f"FINRA: {len(files):,} days, {out['symbol'].nunique():,} symbols, "
        f"{out.loc[linked, 'symbol'].nunique():,} in the Yahoo universe ({linked.mean():.0%} of symbol-months)")
    path = equity_dir(root) / "exchange" / "USA" / "finra_short_monthly.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(path, index=False)
    return out


def sfc_weekly(root: Path, log=print) -> pd.DataFrame:
    files = sorted((Path(root) / "raw" / "sfc_short").glob("*.csv"))
    parts = []
    for f in files:
        d = pd.read_csv(f, dtype=str, encoding_errors="replace")
        d.columns = [re.sub(r"[^a-z0-9]+", "_", c.strip().lower()).strip("_") for c in d.columns]
        code = next((c for c in d.columns if "stock_code" in c or c == "code"), None)
        shares = next((c for c in d.columns if "share" in c and "position" in c), None)
        hkd = next((c for c in d.columns if ("hk" in c or "value" in c) and "position" in c and c != shares), None)
        if code is None or shares is None:
            log(f"  {f.name}: unrecognised columns {list(d.columns)[:6]}")
            continue
        out = pd.DataFrame({"code": d[code].str.strip(),
                            "short_shares": pd.to_numeric(d[shares].str.replace(",", ""), errors="coerce")})
        if hkd:
            out["short_hkd"] = pd.to_numeric(d[hkd].str.replace(",", ""), errors="coerce")
        out["date"] = pd.to_datetime(f.stem, format="%Y%m%d").date()
        parts.append(out.dropna(subset=["code"]))
    if not parts:
        return pd.DataFrame()
    w = pd.concat(parts, ignore_index=True)
    w = w[w["code"].str.fullmatch(r"\d{1,5}")]
    w["symbol"] = w["code"].astype(int).astype(str).str.zfill(4) + ".HK"
    w["available_from"] = (pd.to_datetime(w["date"]) + pd.Timedelta(days=7)).dt.date
    universe = set(pd.read_parquet(equity_dir(root) / "company.parquet", columns=["symbol"])["symbol"])
    log(f"SFC: {len(files):,} weeks, {w['symbol'].nunique():,} stocks, "
        f"{w.loc[w['symbol'].isin(universe), 'symbol'].nunique():,} in the Yahoo universe")
    path = equity_dir(root) / "exchange" / "HKG" / "sfc_short_weekly.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    w.to_parquet(path, index=False)
    return w


def run(root: Path, log=print) -> dict:
    a = finra_monthly(root, log)
    b = sfc_weekly(root, log)
    return {"finra_rows": len(a), "sfc_rows": len(b)}
