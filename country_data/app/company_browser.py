"""Company browser data for the viewer API: filtered, faceted company lists and per-company prices."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from country_data.equity.prices import equity_dir, price_path, read_prices

FACETS = ("iso3", "status", "exchange", "sector", "industry", "security_type", "listing_type", "size", "quality",
          "source", "compounder", "roe_check")
# latest monthly characteristics (characteristics_latest.parquet) shown in the screener
CHARS = ("mom_12_1", "mom_6_1", "beta_36m", "ivol_36m", "high52", "max_ret_1m", "amihud_3m", "spread_ar_12m",
         "spread_cs_12m", "zero_ret_3m")
# US only: insider net purchase ratio over 6 months of filings, FINRA short share of volume over 3 months;
# the compounder fields (roe_5y ... growth_vol_5y) cover the US (SEC) and India (Screener figures via the lake)
US_EXTRAS = ("insider_net_6m", "insider_buys_6m", "short_ratio_3m", "roe_5y", "roe_min_5y", "rev_cagr_5y",
             "ni_cagr_5y", "growth_vol_5y",
             # Taiwan (TWSE margin trading): short balance / margin balance, 3-month change in margin balance
             "tw_short_to_margin", "tw_margin_chg_3m",
             # India (exchange shareholding pattern, Scraper lake): latest % held and 1-year change in points
             "in_promoter_pct", "in_fii_pct", "in_dii_pct", "in_promoter_chg_1y", "in_fii_chg_1y", "in_holders_growth_1y",
             # US 13F (latest quarter already public): number of institutional holders, breadth change
             "inst_holders", "inst_breadth_chg")
TRAILING = ("ret_1y", "ret_3y", "ret_5y", "ret_10y", *CHARS, *US_EXTRAS)
# numeric screener fields (company_stats.parquet); range filters arrive as "field:min:max"
METRICS = ("market_cap_usd", "ret_1y", "ret_3y", "ret_5y", "ret_10y", "ret_full_ann", "vol_1y", "vol_5y",
           "max_drawdown", "traded_value_3m_usd", "div_yield_ttm", "n_days", "first_year", *CHARS, *US_EXTRAS)
SIZE_ORDER = ["Mega cap", "Large cap", "Mid cap", "Small cap", "Micro cap", "Nano cap", "Unknown size"]
COLUMNS = ["symbol", "name", "iso3", "exchange", "exchange_name", "currency", "sector", "industry",
           "security_type", "listing_type", "primary_symbol", "listing_rule", "size", "market_cap_usd",
           "first_trade_date", "reports_in_foreign_ccy", "quality", "spikes", "extreme_months", "jumps_50",
           "zero_volume_share",
           "last_date", "status", "exit_date", "source", "adjustment", "char_month", "compounder", "roe_check", "fund_fy",
           *[m for m in METRICS if m != "market_cap_usd"]]


def _extras(root: Path) -> pd.DataFrame:
    """Latest characteristics plus US insider and short-volume summaries, one row per symbol (empty if not built)."""
    d = equity_dir(root)
    out = pd.DataFrame(columns=["symbol"])
    p = d / "characteristics_latest.parquet"
    if p.exists():
        c = pd.read_parquet(p)
        out = c[["symbol", "char_month", *[x for x in CHARS if x in c]]]
    usa = d / "exchange" / "USA"
    if (usa / "sec_insider_monthly.parquet").exists():
        m = pd.read_parquet(usa / "sec_insider_monthly.parquet").dropna(subset=["symbol"])
        m = m[pd.to_datetime(m["month"]) > pd.Timestamp.today() - pd.DateOffset(months=6)]
        g = m.groupby("symbol").agg(b=("buy_value", "sum"), s=("sell_value", "sum"), insider_buys_6m=("n_buys", "sum"))
        tot = g["b"] + g["s"]
        g["insider_net_6m"] = (g["b"] - g["s"]) / tot.where(tot > 0)
        out = out.merge(g[["insider_net_6m", "insider_buys_6m"]].reset_index(), on="symbol", how="outer")
    parts = []
    for path, tag in ((usa / "compounders_us.parquet", "US"), (d / "exchange" / "IND" / "compounders_in.parquet", "India")):
        if path.exists():
            x = pd.read_parquet(path).dropna(subset=["symbol"])
            x["compounder"] = x["compounder"].map({True: f"Consistent compounder ({tag})", False: f"Not a compounder ({tag})"})
            parts.append(x)
    if parts:
        c = pd.concat(parts, ignore_index=True)
        c = c.drop_duplicates("symbol", keep="last")
        c["roe_check"] = c["roe_flag"].map({"ok": "ROE reliable", "small or negative equity": "ROE flagged: small or negative equity"})
        out = out.merge(c[["symbol", "fy", "roe_5y", "roe_min_5y", "rev_cagr_5y", "ni_cagr_5y", "growth_vol_5y",
                           "compounder", "roe_check"]].rename(columns={"fy": "fund_fy"}), on="symbol", how="outer")
    if (usa / "finra_short_monthly.parquet").exists():
        f = pd.read_parquet(usa / "finra_short_monthly.parquet")
        f = f[pd.to_datetime(f["month"]) > pd.Timestamp.today() - pd.DateOffset(months=3)]
        g = f.groupby("symbol").agg(sv=("short_volume", "sum"), tv=("total_volume", "sum"))
        g["short_ratio_3m"] = g["sv"] / g["tv"].where(g["tv"] > 0)
        out = out.merge(g[["short_ratio_3m"]].reset_index(), on="symbol", how="outer")
    ind = d / "exchange" / "IND" / "shareholding.parquet"
    if ind.exists() and (d / "india_companies.parquet").exists():
        sh = pd.read_parquet(ind)
        sh = sh[pd.to_datetime(sh["available_from"]) <= pd.Timestamp.today()]
        w = sh.pivot_table(index=["company_id", "period_end"], columns="category", values="value", aggfunc="last")
        w = w.reset_index().sort_values(["company_id", "period_end"])
        w["period_end"] = pd.to_datetime(w["period_end"]) + pd.offsets.QuarterEnd(0)  # some periods are month ends
        w = w.drop_duplicates(["company_id", "period_end"], keep="last")
        last = w.groupby("company_id").tail(1).set_index("company_id")
        # the filing for the same quarter one year earlier
        ago = w.assign(key=w["period_end"] + pd.offsets.QuarterEnd(4)).set_index(["company_id", "key"])
        k = list(zip(last.index, last["period_end"]))
        prev = ago.reindex(k)
        prev.index = last.index
        x = pd.DataFrame(index=last.index)
        for cat, col in (("promoters", "in_promoter_pct"), ("fii", "in_fii_pct"), ("dii", "in_dii_pct")):
            if cat in last:
                x[col] = last[cat] / 100
        if "promoters" in last:
            x["in_promoter_chg_1y"] = (last["promoters"] - prev["promoters"]) / 100
        if "fii" in last:
            x["in_fii_chg_1y"] = (last["fii"] - prev["fii"]) / 100
        if "num_shareholders" in last:
            x["in_holders_growth_1y"] = last["num_shareholders"] / prev["num_shareholders"].where(prev["num_shareholders"] > 0) - 1
        x = x[last["period_end"] >= pd.Timestamp.today() - pd.DateOffset(months=9)]  # current filers only
        ids = pd.read_parquet(d / "india_companies.parquet", columns=["symbol", "company_id"]).dropna()
        ids["company_id"] = ids["company_id"].astype(int)
        x = x.reset_index().merge(ids, on="company_id").drop(columns="company_id")
        out = out.merge(x, on="symbol", how="outer")
    f13 = usa / "inst_13f_quarterly.parquet"
    if f13.exists():
        q = pd.read_parquet(f13, columns=["period", "known_from", "symbol", "n_holders", "breadth_chg"])
        q = q[pd.to_datetime(q["known_from"]) <= pd.Timestamp.today()].dropna(subset=["symbol"])
        q = q[q["period"] == q["period"].max()]
        q = q.sort_values("n_holders").drop_duplicates("symbol", keep="last")  # share classes: the widest held
        out = out.merge(q[["symbol", "n_holders", "breadth_chg"]].rename(
            columns={"n_holders": "inst_holders", "breadth_chg": "inst_breadth_chg"}), on="symbol", how="outer")
    tw = d / "exchange" / "TWN" / "margin_stock_monthly.parquet"
    if tw.exists():
        m = pd.read_parquet(tw, columns=["symbol", "month", "margin_balance", "short_balance", "short_to_margin"])
        m = m.sort_values("month")
        latest = m.groupby("symbol").tail(1).set_index("symbol")
        recent = m[m["month"] >= m["month"].max() - pd.offsets.MonthEnd(3)].groupby("symbol")["margin_balance"]
        latest["tw_margin_chg_3m"] = recent.last() / recent.first().where(recent.first() > 0) - 1
        latest = latest[latest["month"] >= m["month"].max() - pd.offsets.MonthEnd(1)]  # still traded on margin
        out = out.merge(latest[["short_to_margin", "tw_margin_chg_3m"]].rename(
            columns={"short_to_margin": "tw_short_to_margin"}).reset_index(), on="symbol", how="outer")
    return out


class Companies:
    def __init__(self, root: Path):
        self.root = Path(root)
        d = equity_dir(self.root)
        u = pd.read_parquet(d / "company.parquet") if (d / "company.parquet").exists() else pd.DataFrame()
        if len(u) and (d / "classification.parquet").exists():
            c = pd.read_parquet(d / "classification.parquet").drop(columns=["iso3", "exchange"])
            u = u.merge(c, on="symbol", how="left")
        if len(u):
            u = u.assign(status="Listed", source="Yahoo", adjustment="Yahoo adjusted close", adjusted=True)
            from country_data.equity.delisted import load
            from country_data.equity.india_lake import load as load_india
            # delisted companies from the exchange sources (survivorship fix) and India from the Scraper lake
            x = pd.concat([load(self.root), load_india(self.root)], ignore_index=True)
            if len(x):
                u = pd.concat([u, x], ignore_index=True)
        sp = d / "company_stats.parquet"
        if len(u) and sp.exists():
            st = pd.read_parquet(sp).drop(columns=["iso3", "built_from_mtime", "stats_version"], errors="ignore")
            u = u.merge(st, on="symbol", how="left")
        if len(u):
            u = u.merge(_extras(self.root), on="symbol", how="left")
        if "first_date" in u:
            u["first_year"] = pd.to_datetime(u["first_date"]).dt.year
        # data quality: clean, flagged (spike-and-revert, mostly zero volume, stale) or not fetched yet
        qf = u["quality_flag"] if "quality_flag" in u else pd.Series(pd.NA, index=u.index)
        u["quality"] = qf.map({True: "Flagged", False: "Clean"}).fillna("No prices yet")
        raw = ~u["adjusted"].fillna(True).astype(bool)
        u.loc[raw & (u["quality"] != "No prices yet"), "quality"] = "Unadjusted"
        # a delisted company's trailing returns and latest characteristics describe the time before its exit:
        # blank them so they don't sort beside today's values (full-history return, volatility, drawdown stay)
        gone = u["status"] == "Delisted"
        for col in TRAILING:
            if col in u:
                u.loc[gone, col] = float("nan")
        for col in ("compounder", "roe_check"):
            u[col] = u[col].fillna("No SEC five-year figures") if col in u else "No SEC five-year figures"
        for col, default in [("sector", "Unclassified"), ("industry", "Unclassified"), ("security_type", "Common"),
                             ("listing_type", "primary"), ("size", "Unknown size")]:
            if col not in u:
                u[col] = default
            u[col] = u[col].fillna(default)
        for col in COLUMNS:
            if col not in u:
                u[col] = None
        self.u = u[COLUMNS].reset_index(drop=True) if len(u) else pd.DataFrame(columns=COLUMNS)
        self.by_symbol = self.u.set_index("symbol", drop=False) if len(self.u) else None

    def _mask(self, filters: dict[str, list[str]], q: str, skip: str | None = None,
              ranges: dict[str, tuple[float | None, float | None]] | None = None) -> pd.Series:
        m = pd.Series(True, index=self.u.index)
        for k, (lo, hi) in (ranges or {}).items():
            col = pd.to_numeric(self.u[k], errors="coerce")
            if lo is not None:
                m &= col >= lo
            if hi is not None:
                m &= col <= hi
        for k, vals in filters.items():
            if k != skip and vals:
                m &= self.u[k].isin(vals)
        needle = q.strip().lower()
        if needle:
            m &= (self.u["symbol"].str.lower().str.contains(needle, regex=False)
                  | self.u["name"].fillna("").str.lower().str.contains(needle, regex=False))
        return m

    def page(self, filters: dict, q: str, sort: str, desc: bool, limit: int, offset: int,
             ranges: dict | None = None) -> dict:
        df = self.u[self._mask(filters, q, ranges=ranges)]
        if sort in df.columns:
            df = df.sort_values(sort, ascending=not desc, na_position="last")
        rows = df.iloc[offset:offset + limit].copy()
        rows["has_prices"] = [price_path(self.root, i, s).exists() for i, s in zip(rows["iso3"], rows["symbol"])]
        for col in ("first_trade_date", "last_date", "first_date", "exit_date", "char_month"):  # dates -> ISO text
            if col in rows:
                rows[col] = rows[col].astype(str).replace({"None": None, "NaT": None, "nan": None})
        return {"total": int(len(df)), "rows": rows.to_dict("records")}

    def facets(self, filters: dict, q: str, ranges: dict | None = None) -> dict:
        out = {}
        for k in FACETS:
            counts = self.u[self._mask(filters, q, skip=k, ranges=ranges)][k].value_counts()
            vals = [{"value": v, "count": int(n)} for v, n in counts.items()]
            if k == "size":
                vals.sort(key=lambda x: SIZE_ORDER.index(x["value"]) if x["value"] in SIZE_ORDER else 99)
            if k == "industry":  # carry the sector, so the frontend can group industries under sectors
                sector_of = self.u.drop_duplicates("industry").set_index("industry")["sector"]
                for x in vals:
                    x["sector"] = sector_of.get(x["value"], "Unclassified")
            out[k] = vals
        out["total"] = int(self._mask(filters, q, ranges=ranges).sum())
        return out

    def prices(self, symbol: str, data=None) -> dict | None:
        if self.by_symbol is None or symbol not in self.by_symbol.index:
            return None
        row = self.by_symbol.loc[symbol]
        path = price_path(self.root, row["iso3"], symbol)
        if not path.exists():
            return None
        p = read_prices(self.root, row["iso3"], symbol, ["date", "close", "adj_close", "volume"])
        p["date"] = pd.to_datetime(p["date"]).astype("datetime64[ns]")
        unit = row["currency"]
        if data is not None and unit != "INR":
            fx = data.inr_per_unit(unit, row["iso3"])
            if fx is None:
                unit = f"{unit} (no INR conversion available)"
            else:  # FX known on or before each date (no look-ahead)
                from country_data.core.viewdata import FX_TOLERANCE
                m = pd.merge_asof(p.sort_values("date"), fx.sort_index().rename("fx").to_frame(), left_on="date",
                                  right_index=True, direction="backward", tolerance=FX_TOLERANCE)
                m = m.dropna(subset=["fx"])
                m["close"] *= m["fx"]
                m["adj_close"] *= m["fx"]
                p, unit = m.drop(columns="fx"), "INR"
        return {"symbol": symbol, "name": row["name"], "unit": unit,
                "dates": [d.date().isoformat() for d in p["date"]],
                "close": [round(float(v), 6) for v in p["close"]],
                "adj_close": [round(float(v), 6) for v in p["adj_close"]],
                "volume": [None if pd.isna(v) else int(v) for v in p["volume"]]}


def parse_ranges(spec: str) -> dict[str, tuple[float | None, float | None]]:
    """"ret_1y:0.1:,vol_1y::0.4" -> {"ret_1y": (0.1, None), "vol_1y": (None, 0.4)}; unknown fields are ignored."""
    out = {}
    for part in filter(None, spec.split(",")):
        name, _, rest = part.partition(":")
        lo, _, hi = rest.partition(":")
        if name in METRICS:
            out[name] = (float(lo) if lo else None, float(hi) if hi else None)
    return out


WINDOWS = {"1y": 12, "3y": 36, "5y": 60, "10y": 120}
MIN_COMPANIES = 5  # a median of 1-4 companies is noise, not a market x sector return


class Markets:
    """Country x sector views from equity/country_sector.parquet (equal-weight and median monthly returns of
    primary common stock without data-quality flags; today's survivors only)."""

    def __init__(self, root: Path):
        d = equity_dir(Path(root))
        self.cs = pd.read_parquet(d / "country_sector.parquet") if (d / "country_sector.parquet").exists() else pd.DataFrame()
        self.coverage = pd.read_parquet(d / "coverage.parquet") if (d / "coverage.parquet").exists() else pd.DataFrame()
        if len(self.cs):
            self.cs["month"] = pd.to_datetime(self.cs["month"])
            self.last_month = self.cs["month"].max()

    def heatmap(self, window: str, stat: str, ccy: str) -> dict:
        """Compounded (annualised beyond 1 year) return per country x sector over the trailing window."""
        if self.cs.empty:
            return {"cells": [], "as_of": None}
        col = f"{'ew' if stat == 'ew' else 'median'}_ret_{'inr' if ccy == 'inr' else 'local'}"
        months = WINDOWS.get(window, 12)
        # the last month is usually incomplete: end the window at the last complete month
        end = self.last_month - pd.offsets.MonthEnd(1)
        w = self.cs[(self.cs["month"] > end - pd.offsets.MonthEnd(months)) & (self.cs["month"] <= end)]
        cells = []
        for (iso3, sector), g in w.groupby(["iso3", "sector"]):
            r = g[col].dropna()
            if sector == "Unclassified" or len(r) < months * 0.9 or int(g["n"].iloc[-1]) < MIN_COMPANIES:
                continue  # too short a history, or too few companies, for this window
            total = float((1 + r).prod() - 1)
            ann = total if months <= 12 else (1 + total) ** (12 / months) - 1
            cells.append({"iso3": iso3, "sector": sector, "value": ann, "n": int(g["n"].iloc[-1]),
                          "months": int(len(r))})
        return {"cells": cells, "as_of": end.date().isoformat(), "window": window, "stat": stat, "ccy": ccy}

    def index(self, iso3: str, sector: str, stat: str, ccy: str) -> dict:
        """Monthly equal-weight (or median) index, rebased to 100, with the company count per month."""
        col = f"{'ew' if stat == 'ew' else 'median'}_ret_{'inr' if ccy == 'inr' else 'local'}"
        g = self.cs[(self.cs["iso3"] == iso3) & (self.cs["sector"] == sector)].sort_values("month")
        g = g[g["month"] <= self.last_month - pd.offsets.MonthEnd(1)]  # drop the month in progress
        g = g.dropna(subset=[col])
        level = 100 * (1 + g[col]).cumprod()
        return {"dates": [d.date().isoformat() for d in g["month"]], "values": [round(float(v), 4) for v in level],
                "n": [int(x) for x in g["n"]]}


FIN_ORDER = ["revenue", "gross_profit", "operating_income", "net_income", "eps_diluted", "operating_cash_flow",
             "capex", "dividends_paid", "rnd", "total_assets", "total_liabilities", "equity", "cash", "long_term_debt"]


class Financials:
    """Annual SEC figures (exchange/USA/sec_annual.parquet, later years also from sec_fsds_annual.parquet) for US-listed
    companies, by current ticker."""

    def __init__(self, root: Path):
        usa = equity_dir(Path(root)) / "exchange" / "USA"
        self.ok = (usa / "sec_annual.parquet").exists() and (usa / "sec_companies.parquet").exists()
        if not self.ok:
            return
        from country_data.filings.sec import ticker_ciks
        self.a = pd.read_parquet(usa / "sec_annual.parquet")
        face = usa / "sec_fsds_annual.parquet"
        if face.exists():  # company facts have no figures from reports under international rules filed since April 2026
            f = pd.read_parquet(face, columns=["cik", "metric", "end", "value", "uom", "tag", "form", "filed"]).rename(
                columns={"value": "val", "uom": "unit", "tag": "concept"})
            newest = pd.to_datetime(f["cik"].map(self.a.groupby("cik")["end"].max()))
            # later years only: these files round a year's end to the end of the month
            f = f[newest.isna() | (pd.to_datetime(f["end"], errors="coerce") > newest + pd.Timedelta(days=60))]
            self.a = pd.concat([self.a, f[self.a.columns]], ignore_index=True)
        self.ciks = ticker_ciks(Path(root))
        self.names = pd.read_parquet(usa / "sec_companies.parquet", columns=["cik", "name"]).set_index("cik")["name"]

    def cik(self, symbol: str) -> str | None:
        if not self.ok:
            return None
        s = symbol.upper()
        return self.ciks.get(s) or self.ciks.get(s.replace("-", ".")) or self.ciks.get(s.replace(".", "-"))

    def annual(self, symbol: str, metrics: list[str] | None = None, years: int = 10) -> dict | None:
        cik = self.cik(symbol)
        if cik is None:
            return None
        a = self.a[self.a["cik"] == cik]
        if metrics:
            a = a[a["metric"].isin(metrics)]
        ends = sorted(a["end"].unique())[-years:]
        a = a[a["end"].isin(ends)]
        rows = {m: {r.end: {"value": float(r.val), "unit": r.unit, "filed": r.filed, "form": r.form}
                    for r in g.itertuples()} for m, g in a.groupby("metric")}
        order = [m for m in FIN_ORDER if m in rows]
        return {"symbol": symbol, "cik": cik, "sec_name": self.names.get(cik), "fiscal_year_ends": ends,
                "metrics": {m: rows[m] for m in order},
                "note": "Annual 10-K/20-F/40-F figures as first filed (`filed` = date made public; later "
                        "restatements ignored). Source: SEC EDGAR XBRL company facts and financial statement data sets."}
