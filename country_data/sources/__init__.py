"""Fetchers by source name. Each takes (source_code, kind) and returns a pandas Series indexed by date.
Series with source "derived" are computed from stored series in derived.py, not fetched."""
from country_data.sources import exchidx, macro, national, official, yahoo

FETCHERS = {
    "yahoo": yahoo.fetch,
    "bis": official.fetch_bis,
    "bisxru": official.fetch_bisxru,
    "bisbulk": official.fetch_bisbulk,
    "oecd": official.fetch_oecd,
    "ecb": official.fetch_ecb,
    "worldbank": official.fetch_worldbank,
    "wbincome": official.fetch_wbincome,
    "imf": official.fetch_imf,
    "imfsdmx": official.fetch_imfsdmx,
    "mof_jp": national.fetch_mof_jp,
    "boc": national.fetch_boc,
    "bcb": national.fetch_bcb,
    "epu": national.fetch_epu,
    "pinksheet": national.fetch_pinksheet,
    "uncertainty": national.fetch_uncertainty,
    "cboe": national.fetch_cboe,
    "jst": national.fetch_jst,
    "portwatch": national.fetch_portwatch,
    "exchidx": exchidx.fetch_exchidx,
    "cbn": national.fetch_cbn,
    **{name: getattr(macro, f"fetch_{name}") for name in macro.LICENCES},
}
LICENCES = {"yahoo": yahoo.LICENCE, **official.LICENCES, **national.LICENCES,
            "uncertainty": national.UNCERTAINTY_LICENCE, "cboe": national.CBOE_LICENCE,
            "jst": national.JST_LICENCE, "portwatch": national.PORTWATCH_LICENCE, "exchidx": exchidx.LICENCE,
            "cbn": national.CBN_LICENCE, **macro.LICENCES,
            "derived": "Derived from the input series; inherits their licences"}
