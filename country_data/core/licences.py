"""The licences register (config/licences.toml): what each source allows, and how much stored data each status covers.

Statuses: yes, attribution, permission, no, unverified, inherits (see the file's header). "Fund-usable" means
commercial use is "yes" or "attribution"; everything else needs a licence, permission or a reading of terms first.
"""
from __future__ import annotations

import tomllib
from pathlib import Path

import pandas as pd

from country_data.core import paths

PATH = paths.REPO / "config" / "licences.toml"
USABLE = {"yes", "attribution"}


def load(path: Path = PATH) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(series sources, company-price sources), one row per entry."""
    with open(path, "rb") as f:
        d = tomllib.load(f)
    return pd.DataFrame(d.get("source", [])), pd.DataFrame(d.get("company_source", []))


def coverage(register: pd.DataFrame, counts: pd.Series) -> pd.DataFrame:
    """Items (series or company histories) per commercial-use status, with their share of the total."""
    status = register.set_index("name")["commercial"]
    df = pd.DataFrame({"items": counts}).join(status.rename("commercial"), how="left").fillna({"commercial": "missing"})
    out = df.groupby("commercial")["items"].sum().sort_values(ascending=False).to_frame()
    out["share"] = out["items"] / out["items"].sum()
    return out
