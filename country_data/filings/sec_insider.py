"""US insider transactions from the SEC Forms 3/4/5 data sets (plan phase 3).

  python -m country_data bulk sec_insider      # raw quarterly ZIPs, 2006 Q1 onward (data/raw/sec_insider)
  python -m country_data exchange insider      # parse and aggregate

Writes data/curated/equity/exchange/USA/:
  sec_insider_trans.parquet   one row per non-derivative transaction: issuer CIK and ticker as filed, owner,
                              relationship, transaction date and code, shares, price, shares owned after.
                              `filed` is the filing date: the day the trade became public (use it, not the
                              transaction date, for anything point-in-time)
  sec_insider_monthly.parquet per issuer and month of filing: open-market purchases (code P) and sales (code S),
                              count, value, distinct insiders, and net purchase ratio (buy - sell) / (buy + sell)
Linking to the price universe goes through the issuer CIK and the SEC's current ticker list, so delisted issuers
keep their rows but have no Yahoo symbol.
"""
from __future__ import annotations

import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from country_data.equity.prices import equity_dir

DATE_FMT = "%d-%b-%Y"


def raw_dir(root: Path) -> Path:
    return Path(root) / "raw" / "sec_insider"


def out_dir(root: Path) -> Path:
    return equity_dir(root) / "exchange" / "USA"


def _date(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, format=DATE_FMT, errors="coerce").dt.date


def parse_quarter(path: Path) -> pd.DataFrame:
    """Non-derivative transactions of one quarterly ZIP, joined to their submission and first reporting owner."""
    with zipfile.ZipFile(path) as z:
        read = lambda n, cols: pd.read_csv(z.open(n), sep="\t", usecols=cols, dtype=str, low_memory=False)
        sub = read("SUBMISSION.tsv", ["ACCESSION_NUMBER", "FILING_DATE", "DOCUMENT_TYPE", "ISSUERCIK", "ISSUERNAME",
                                      "ISSUERTRADINGSYMBOL"])
        own = read("REPORTINGOWNER.tsv", ["ACCESSION_NUMBER", "RPTOWNERCIK", "RPTOWNERNAME", "RPTOWNER_RELATIONSHIP",
                                          "RPTOWNER_TITLE"])
        tr = read("NONDERIV_TRANS.tsv", ["ACCESSION_NUMBER", "SECURITY_TITLE", "TRANS_DATE", "TRANS_FORM_TYPE",
                                         "TRANS_CODE", "TRANS_SHARES", "TRANS_PRICEPERSHARE", "TRANS_ACQUIRED_DISP_CD",
                                         "SHRS_OWND_FOLWNG_TRANS", "DIRECT_INDIRECT_OWNERSHIP"])
    own = own.groupby("ACCESSION_NUMBER", as_index=False).first()  # joint filers: the first named owner
    df = tr.merge(sub, on="ACCESSION_NUMBER", how="left").merge(own, on="ACCESSION_NUMBER", how="left")
    out = pd.DataFrame({
        "accession": df["ACCESSION_NUMBER"], "form": df["DOCUMENT_TYPE"],
        "issuer_cik": df["ISSUERCIK"].str.zfill(10), "issuer_name": df["ISSUERNAME"],
        "issuer_symbol": df["ISSUERTRADINGSYMBOL"].str.strip().str.upper(),
        "filed": _date(df["FILING_DATE"]), "trans_date": _date(df["TRANS_DATE"]),
        "code": df["TRANS_CODE"], "acq_disp": df["TRANS_ACQUIRED_DISP_CD"],
        "shares": pd.to_numeric(df["TRANS_SHARES"], errors="coerce"),
        "price": pd.to_numeric(df["TRANS_PRICEPERSHARE"], errors="coerce"),
        "shares_after": pd.to_numeric(df["SHRS_OWND_FOLWNG_TRANS"], errors="coerce"),
        "direct": df["DIRECT_INDIRECT_OWNERSHIP"], "security": df["SECURITY_TITLE"],
        "owner_cik": df["RPTOWNERCIK"], "owner_name": df["RPTOWNERNAME"],
        "relationship": df["RPTOWNER_RELATIONSHIP"], "title": df["RPTOWNER_TITLE"],
    })
    out["value"] = out["shares"] * out["price"]
    return out


def monthly(trans: pd.DataFrame) -> pd.DataFrame:
    """Open-market purchases (P) and sales (S) per issuer and month of filing."""
    t = trans[trans["code"].isin(["P", "S"]) & trans["filed"].notna()].copy()
    t["month"] = pd.to_datetime(t["filed"]).dt.to_period("M").dt.to_timestamp(how="end").dt.normalize()
    t["is_buy"] = (t["code"] == "P").astype(int)
    t["is_sell"] = (t["code"] == "S").astype(int)
    t["buy_value"] = np.where(t["code"] == "P", t["value"], 0.0)
    t["sell_value"] = np.where(t["code"] == "S", t["value"], 0.0)
    keys = ["issuer_cik", "month"]
    out = t.groupby(keys).agg(n_buys=("is_buy", "sum"), n_sells=("is_sell", "sum"), buy_value=("buy_value", "sum"),
                              sell_value=("sell_value", "sum"), last_filed=("filed", "max")).reset_index()
    buyers = t[t["code"] == "P"].groupby(keys)["owner_cik"].nunique().rename("buyers").reset_index()
    out = out.merge(buyers, on=keys, how="left")
    out["buyers"] = out["buyers"].fillna(0).astype(int)
    tot = out["buy_value"] + out["sell_value"]
    out["net_purchase_ratio"] = (out["buy_value"] - out["sell_value"]) / tot.where(tot > 0)
    return out


def run(root: Path, log=print) -> dict:
    """One quarter at a time (each holds whole months of filings, so monthly aggregates are complete per file);
    transactions are streamed into one parquet file."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    from country_data.filings.sec import ticker_ciks
    files = sorted(raw_dir(root).glob("*_form345.zip"))
    if not files:
        raise FileNotFoundError("no SEC insider files: run `python -m country_data bulk sec_insider` first")
    cik_to_ticker = {}
    for t, c in ticker_ciks(root).items():
        cik_to_ticker.setdefault(c, t)
    out = out_dir(root)
    out.mkdir(parents=True, exist_ok=True)
    tmp = out / "sec_insider_trans.parquet.tmp"
    writer, months, n = None, [], 0
    for f in files:
        t = parse_quarter(f).drop_duplicates()
        t["ticker_now"] = t["issuer_cik"].map(cik_to_ticker)
        months.append(monthly(t))
        for col in ("filed", "trans_date"):
            t[col] = t[col].astype(str).replace({"None": None, "NaT": None})
        table = pa.Table.from_pandas(t.astype({c: "string" for c in t.columns if t[c].dtype == object}),
                                     preserve_index=False)
        if writer is None:
            schema = table.schema
            writer = pq.ParquetWriter(tmp, schema)
        writer.write_table(table.cast(schema))
        n += len(t)
        log(f"{f.name}: {len(t):,} transactions")
    writer.close()
    tmp.replace(out / "sec_insider_trans.parquet")
    m = pd.concat(months, ignore_index=True)
    m["ticker_now"] = m["issuer_cik"].map(cik_to_ticker)
    universe = set(pd.read_parquet(equity_dir(root) / "company.parquet", columns=["symbol"])["symbol"])
    sym = m["ticker_now"].str.replace(".", "-", regex=False)
    m["symbol"] = sym.where(sym.isin(universe))
    m.to_parquet(out / "sec_insider_monthly.parquet", index=False)
    issuers = m["issuer_cik"].nunique()
    linked = m.loc[m["symbol"].notna(), "issuer_cik"].nunique()
    log(f"insider: {n:,} transactions, {len(files)} quarters; {issuers:,} issuers with open-market trades, "
        f"{linked:,} ({linked / max(issuers, 1):.0%}) linked to a Yahoo symbol (the rest are delisted or renamed)")
    return {"transactions": n, "issuers": issuers, "linked": linked}
