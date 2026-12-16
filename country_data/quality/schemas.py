"""Table schemas (pandera) for stored tables, so a malformed row is caught by rule instead of by eye.

SERIES: data/curated/series.parquet, one row per stored series. The quality score's validity dimension counts the rows
that break it (score.py); `failures(SERIES, df)` lists them.
"""
from __future__ import annotations

import pandas as pd
import pandera.pandas as pa

CODE = r"^[A-Z]{3}\.[A-Z0-9_]+(\.[A-Za-z0-9_]+)*$"  # ISO3.LAYER.NAME, e.g. IND.IMF.CPI_YOY

SERIES = pa.DataFrameSchema(
    {
        "code": pa.Column(str, pa.Check.str_matches(CODE), unique=True),
        "country_iso3": pa.Column(str, pa.Check.str_matches(r"^[A-Z]{3}$")),
        "freq": pa.Column(str, pa.Check.isin(["D", "W", "M", "Q", "Y"])),
        "n_obs": pa.Column(int, pa.Check.gt(0)),
        "non_positive": pa.Column(int, pa.Check.ge(0)),
        "max_gap_days": pa.Column(float, pa.Check.ge(0), nullable=True, coerce=True),
        "first_date": pa.Column(str, pa.Check.str_matches(r"^\d{4}-\d{2}-\d{2}$")),
        "last_date": pa.Column(str, pa.Check.str_matches(r"^\d{4}-\d{2}-\d{2}$")),
        "unit": pa.Column(str, pa.Check.str_length(min_value=1)),
        "source": pa.Column(str, pa.Check.str_length(min_value=1)),
    },
    checks=[
        pa.Check(lambda d: d["last_date"] >= d["first_date"], element_wise=False, name="last_date >= first_date"),
        pa.Check(lambda d: d["code"].str[:3] == d["country_iso3"], element_wise=False, name="code starts with country"),
    ],
    strict=False,
)


def failures(schema: pa.DataFrameSchema, df: pd.DataFrame) -> pd.DataFrame:
    """Every failing check as a row (column, check, index, value); empty when the table conforms."""
    try:
        schema.validate(df, lazy=True)
    except pa.errors.SchemaErrors as e:
        return e.failure_cases
    return pd.DataFrame(columns=["column", "check", "index", "failure_case"])
