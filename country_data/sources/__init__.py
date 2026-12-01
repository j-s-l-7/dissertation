"""Fetchers by source name. Each takes (source_code, kind) and returns a pandas Series indexed by date.
Series with source "derived" are computed from stored series in derived.py, not fetched."""
from . import official, yahoo

FETCHERS = {
    "yahoo": yahoo.fetch,
    "bis": official.fetch_bis,
    "oecd": official.fetch_oecd,
    "ecb": official.fetch_ecb,
    "worldbank": official.fetch_worldbank,
}
LICENCES = {"yahoo": yahoo.LICENCE, **official.LICENCES,
            "derived": "Derived from the input series; inherits their licences"}
