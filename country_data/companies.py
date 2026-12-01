"""Company browser data for the viewer API: filtered, faceted company lists and per-company prices."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .equity import equity_dir, price_path

FACETS = ("iso3", "exchange", "sector", "industry", "security_type", "listing_type", "size")
SIZE_ORDER = ["Mega cap", "Large cap", "Mid cap", "Small cap", "Micro cap", "Nano cap", "Unknown size"]
COLUMNS = ["symbol", "name", "iso3", "exchange", "exchange_name", "currency", "sector", "industry",
           "security_type", "listing_type", "primary_symbol", "listing_rule", "size", "market_cap_usd",
           "first_trade_date", "reports_in_foreign_ccy"]


class Companies:
    def __init__(self, root: Path):
        self.root = Path(root)
        d = equity_dir(self.root)
        u = pd.read_parquet(d / "company.parquet") if (d / "company.parquet").exists() else pd.DataFrame()
        if len(u) and (d / "classification.parquet").exists():
            c = pd.read_parquet(d / "classification.parquet").drop(columns=["iso3", "exchange"])
            u = u.merge(c, on="symbol", how="left")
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

    def _mask(self, filters: dict[str, list[str]], q: str, skip: str | None = None) -> pd.Series:
        m = pd.Series(True, index=self.u.index)
        for k, vals in filters.items():
            if k != skip and vals:
                m &= self.u[k].isin(vals)
        needle = q.strip().lower()
        if needle:
            m &= (self.u["symbol"].str.lower().str.contains(needle, regex=False)
                  | self.u["name"].fillna("").str.lower().str.contains(needle, regex=False))
        return m

    def page(self, filters: dict, q: str, sort: str, desc: bool, limit: int, offset: int) -> dict:
        df = self.u[self._mask(filters, q)]
        if sort in df.columns:
            df = df.sort_values(sort, ascending=not desc, na_position="last")
        rows = df.iloc[offset:offset + limit].copy()
        rows["has_prices"] = [price_path(self.root, i, s).exists() for i, s in zip(rows["iso3"], rows["symbol"])]
        rows["first_trade_date"] = rows["first_trade_date"].astype(str).replace({"None": None, "NaT": None})
        return {"total": int(len(df)), "rows": rows.to_dict("records")}

    def facets(self, filters: dict, q: str) -> dict:
        out = {}
        for k in FACETS:
            counts = self.u[self._mask(filters, q, skip=k)][k].value_counts()
            vals = [{"value": v, "count": int(n)} for v, n in counts.items()]
            if k == "size":
                vals.sort(key=lambda x: SIZE_ORDER.index(x["value"]) if x["value"] in SIZE_ORDER else 99)
            if k == "industry":  # carry the sector, so the frontend can group industries under sectors
                sector_of = self.u.drop_duplicates("industry").set_index("industry")["sector"]
                for x in vals:
                    x["sector"] = sector_of.get(x["value"], "Unclassified")
            out[k] = vals
        out["total"] = int(self._mask(filters, q).sum())
        return out

    def prices(self, symbol: str, data=None) -> dict | None:
        if self.by_symbol is None or symbol not in self.by_symbol.index:
            return None
        row = self.by_symbol.loc[symbol]
        path = price_path(self.root, row["iso3"], symbol)
        if not path.exists():
            return None
        p = pd.read_parquet(path, columns=["date", "close", "adj_close", "volume"])
        p["date"] = pd.to_datetime(p["date"]).astype("datetime64[ns]")
        unit = row["currency"]
        if data is not None and unit != "INR":
            fx = data.inr_per_unit(unit, row["iso3"])
            if fx is None:
                unit = f"{unit} (no INR conversion available)"
            else:  # FX known on or before each date (no look-ahead)
                from .viewdata import FX_TOLERANCE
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
