"""Country ranking and series catalogue, loaded from config/*.toml."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from country_data.sources import LICENCES
from country_data.core.store import Series
from country_data.core import paths

CONFIG = paths.CONFIG

# Fetch order the user specified. FX rides with stage 1 because INR returns need it.
STAGES: dict[int, tuple[str, list[str]]] = {
    1: ("Broad indices + FX", ["indices_broad", "indices_monthly", "fx", "fx_official", "fx_bis", "fx_bis_monthly", "etf_country",
                               "vol_indices", "fx_eer"]),
    2: ("Sectoral indices", ["indices_sector", "equity_breadth", "equity_valuation"]),
    3: ("Commodities (global)", ["commodities", "commodities_monthly"]),
    4: ("Interest rates", ["rates", "rates_daily", "fx_carry"]),
    5: ("Bond yields and credit spreads", ["yields", "yields_daily", "credit", "credit_quarterly", "fin_conditions", "positioning"]),
    6: ("Political environment", ["political", "political_monthly", "uncertainty_q", "uncertainty_m"]),
    7: ("Geography", ["geographic"]),
    8: ("Economy and demographics", ["macro", "macro_monthly", "macro_quarterly", "macro_ext", "fin_cycle", "macro_longrun",
                                         "trade_ais", "defence", "cycle_monthly", "bis_flows", "nowcasts",
                                         "expectations", "term_premia", "productivity"]),
}
LAYERS = [layer for _, layers in STAGES.values() for layer in layers]
ROW_FIELDS = ("code", "country_iso3", "source", "source_code", "name", "unit", "currency", "kind")


@dataclass(frozen=True)
class Country:
    iso3: str
    name: str
    relevance: int
    time_to_data: int
    access: str
    routes: tuple[str, ...]
    reference: bool = False
    tier: str = "gift"  # gift = GIFT City list (countries.toml); top50 = config/universe.toml; macro = macro tier

    @property
    def score(self) -> int:
        return self.relevance * (6 - self.time_to_data)


def load_countries(path: Path = CONFIG / "countries.toml") -> list[Country]:
    raw = tomllib.loads(path.read_text())["country"]
    out = [Country(c["iso3"], c["name"], c["relevance"], c["time_to_data"], c["access"],
                   tuple(c.get("routes", [])), c.get("reference", False)) for c in raw]
    if path == CONFIG / "countries.toml":  # markets added by the top-50 coverage rule rank after the GIFT City list
        from country_data.core.universe import macro_tier, markets
        have = {c.iso3 for c in out}
        out += [Country(m["iso3"], m["name"], 1, 3, "none", (), False, "top50") for m in markets() if m["iso3"] not in have]
        # every other World Bank economy (config/economies.toml): macro rows only, ranked last
        out += [Country(e["iso3"], e["name"], 0, 5, "none", (), False, "macro") for e in macro_tier()]
    return out


def ranked(countries: list[Country]) -> list[Country]:
    """Highest score first; stable, so ties keep config order. Reference rows are excluded."""
    return sorted((c for c in countries if not c.reference), key=lambda c: -c.score)


def load_series(path: Path = CONFIG / "series.toml") -> list[Series]:
    layers = tomllib.loads(path.read_text())["layers"]
    generated = CONFIG / "series_universe.toml"  # rows for the top-50 markets (country_data.core.universe)
    if path == CONFIG / "series.toml" and generated.exists():
        for layer, body in tomllib.loads(generated.read_text())["layers"].items():
            layers.setdefault(layer, {"rows": []})
            layers[layer] = {**layers[layer], "rows": layers[layer]["rows"] + body["rows"]}
    out = []
    for layer, body in layers.items():
        for row in body["rows"]:
            if len(row) != len(ROW_FIELDS):
                raise ValueError(f"{layer}: row has {len(row)} fields, expected {len(ROW_FIELDS)}: {row}")
            f = dict(zip(ROW_FIELDS, row))
            out.append(Series(layer=layer, freq=body.get("freq", "D"), licence=LICENCES.get(f["source"], "unknown"), **f))
    return out


def plan(stage: int, series: list[Series], countries: list[Country], only: set[str] | None = None) -> list[Series]:
    """Series for one stage, ordered by country priority. Reference/global rows (IND, WLD) are always
    included, because benchmarks, USD/INR and commodities are needed whatever the country filter."""
    return plan_layers(STAGES[stage][1], series, countries, only)


def plan_layers(layers: list[str], series: list[Series], countries: list[Country],
                only: set[str] | None = None) -> list[Series]:
    order = {c.iso3: i for i, c in enumerate(ranked(countries))}
    refs = {c.iso3 for c in countries if c.reference}
    picked = [s for s in series if s.layer in layers
              and (s.country_iso3 in refs or only is None or s.country_iso3 in only)]
    return sorted(picked, key=lambda s: (s.source == "derived", s.country_iso3 not in refs,
                                         order.get(s.country_iso3, 999)))
