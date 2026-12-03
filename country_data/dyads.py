"""Country-pair (dyadic) history for empirical game theory: who allied with, fought, voted with, traded with and
armed whom, year by year. Historical records only, no abstract models.

  python -m country_data dyads download     raw files -> data/raw/dyads/<source>/
  python -m country_data dyads build        -> data/curated/dyads/dyad_year.parquet, state_year.parquet

Sources (all free; licence and citation in SOURCES):
  COW formal alliances v4.1 (1816-2012), dyadic MIDs 4.03 (militarised disputes, 1816-2014), National Material
  Capabilities v7 (military spending and personnel, iron/steel, energy, population, CINC; 1816-), defence cooperation
  agreements (Kinne, 1980-2010), diplomatic exchange (1817-2005); ATOP 5.1 alliances (1815-2018); Voeten UN General
  Assembly ideal points and agreement (1946-2025, CC0); CEPII Gravity V202211 (trade flows, trade agreements, WTO,
  distance, language, colonial ties; 1948-2021, Etalab 2.0).

Actors: the store's economies (states only; the euro area and Hong Kong have no state code) plus counterparts that
matter for their security and trade: Russia, Ukraine, Iran, Pakistan, Turkey, North Korea, Poland, Argentina, Egypt,
Nigeria, Qatar. Germany before 1991 is West Germany (COW 260); Vietnam before 1976 is North Vietnam (COW 816).

Point in time: every annual record gets `known_from` = 31 December of the following year (released data lag), except
where a source's release date is later than that, which is then used. Pairs are directed (a, b) in both orders, so
asymmetric flows (exports, arms) keep their direction; symmetric variables are repeated in both orders.
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import requests

UA = {"User-Agent": "Mozilla/5.0 (research data client)"}
COW = "https://correlatesofwar.org/wp-content/uploads/"
DV = "https://dataverse.harvard.edu/api/access/datafile/"
SOURCES = {
    "cow_alliance": (COW + "version4.1_csv.zip", "COW Formal Alliances v4.1 (Gibler 2009); free with citation"),
    "cow_mid": (COW + "dyadic_mid_4.03_update.zip", "COW Dyadic MIDs 4.03 (Maoz et al. 2019); free with citation"),
    "cow_nmc": (COW + "NMCv7.zip", "COW National Material Capabilities v7 (Singer, Bremer and Stuckey 1972); free with citation"),
    "cow_dca": (COW + "kinne_dca.zip", "Defense Cooperation Agreement Dataset (Kinne 2020); free with citation"),
    "cow_dipl": (COW + "Diplomatic_Exchange_2006v1.csv", "COW Diplomatic Exchange 2006v1 (Bayer 2006); free with citation"),
    "cow_codes": (COW + "COW-country-codes.csv", "COW country codes"),
    "atop": ("http://www.atopdata.org/uploads/6/9/1/3/69134503/atop_5.1__.csv_.zip",
             "ATOP 5.1 (Leeds et al. 2002); free with citation"),
    "un_dyads": (DV + "13642051", "Voeten, Strezhnev and Bailey, UNGA ideal points, dyads 1946-2025 (Harvard Dataverse, CC0)"),
    "un_points": (DV + "11824371", "Voeten, Strezhnev and Bailey, UNGA ideal points July 2025 (Harvard Dataverse, CC0)"),
    "un_codebook": (DV + "13642024", "Codebook for the ideal-point estimates 1946-2025 (CC0)"),
    "gravity": ("https://www.cepii.fr/DATA_DOWNLOAD/gravity/data/Gravity_csv_V202211.zip",
                "CEPII Gravity V202211 (Conte, Cotterlaz and Mayer 2022); Etalab Open Licence 2.0"),
}
FILENAMES = {"un_dyads": "IdealPointDyads1946-2025.tab", "un_points": "IdealpointsJuly2025.tab",
             "un_codebook": "Codebook_IdealPointEstimates1946-2025.txt"}

# ISO3 -> COW state code(s); the store's state economies plus key counterparts
COW_CODES = {
    "USA": [2], "CAN": [20], "MEX": [70], "BRA": [140], "ARG": [160], "GBR": [200], "IRL": [205], "NLD": [210],
    "FRA": [220], "CHE": [225], "DEU": [255, 260], "POL": [290], "ITA": [325], "SWE": [380], "RUS": [365],
    "UKR": [369], "NGA": [475], "ZAF": [560], "IRN": [630], "TUR": [640], "EGY": [651], "ISR": [666], "SAU": [670],
    "QAT": [694], "ARE": [696], "CHN": [710], "TWN": [713], "PRK": [731], "KOR": [732], "JPN": [740], "IND": [750],
    "PAK": [770], "VNM": [816], "SGP": [830], "IDN": [850], "AUS": [900],
}
COW_TO_ISO = {c: iso for iso, cs in COW_CODES.items() for c in cs}


def raw_dir(root: Path) -> Path:
    d = Path(root) / "raw" / "dyads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def out_dir(root: Path) -> Path:
    d = Path(root) / "curated" / "dyads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def download(root: Path, log=print) -> dict:
    got = {}
    for key, (url, _) in SOURCES.items():
        name = FILENAMES.get(key, url.rsplit("/", 1)[-1])
        path = raw_dir(root) / key / name
        if path.exists() and path.stat().st_size > 0:
            got[key] = "kept"
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with requests.get(url, headers=UA, timeout=600, stream=True) as r:
                r.raise_for_status()
                tmp = path.with_suffix(path.suffix + ".part")
                with tmp.open("wb") as fh:
                    for chunk in r.iter_content(1 << 20):
                        fh.write(chunk)
                tmp.rename(path)
            got[key] = f"{path.stat().st_size / 1e6:.1f} MB"
        except Exception as e:  # a blocked or moved file is logged and skipped
            got[key] = f"failed: {e}"
        log(f"{key}: {got[key]}")
    return got


def _zip_csv(path: Path, pattern: str, **kw) -> pd.DataFrame:
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if pattern.lower() in n.lower() and n.lower().endswith(".csv")
                 and not n.startswith("__MACOSX")]
        if not names:
            raise FileNotFoundError(f"no CSV matching {pattern!r} in {path.name}: {z.namelist()[:10]}")
        with z.open(sorted(names, key=len)[0]) as fh:
            return pd.read_csv(io.BytesIO(fh.read()), low_memory=False, encoding_errors="replace", **kw)


def _pairs(df: pd.DataFrame, a: str, b: str) -> pd.DataFrame:
    """Map COW codes to ISO3 for both sides and keep actor pairs."""
    df = df.copy()
    df["a"] = df[a].map(COW_TO_ISO)
    df["b"] = df[b].map(COW_TO_ISO)
    return df[df["a"].notna() & df["b"].notna() & (df["a"] != df["b"])]


def _both_orders(df: pd.DataFrame) -> pd.DataFrame:
    flip = df.rename(columns={"a": "b", "b": "a"})
    return pd.concat([df, flip], ignore_index=True)


def alliances_cow(root: Path) -> pd.DataFrame:
    df = _zip_csv(raw_dir(root) / "cow_alliance" / "version4.1_csv.zip", "dyad_yearly")
    df = _pairs(df, "ccode1", "ccode2")
    cols = {"defense": "cow_defense", "neutrality": "cow_neutrality", "nonaggression": "cow_nonaggression",
            "entente": "cow_entente"}
    out = df.groupby(["a", "b", "year"])[list(cols)].max().rename(columns=cols).reset_index()
    return _both_orders(out).drop_duplicates(["a", "b", "year"])


def alliances_atop(root: Path) -> pd.DataFrame:
    df = _zip_csv(raw_dir(root) / "atop" / "atop_5.1__.csv_.zip", "ddyr")  # directed dyad-year file
    df = _pairs(df, "stateA", "stateB")
    cols = [c for c in ("atopally", "defense", "offense", "neutral", "nonagg", "consul") if c in df]
    out = df.groupby(["a", "b", "year"])[cols].max().add_prefix("atop_").reset_index()
    return _both_orders(out).drop_duplicates(["a", "b", "year"])


def disputes(root: Path) -> pd.DataFrame:
    df = _zip_csv(raw_dir(root) / "cow_mid" / "dyadic_mid_4.03_update.zip", "")
    lower = {c.lower(): c for c in df.columns}
    s1, s2, yr = lower.get("statea", "statea"), lower.get("stateb", "stateb"), lower.get("year", "year")
    df = _pairs(df, s1, s2)
    hostlev = lower.get("hihost") or lower.get("hostlev")
    fat = lower.get("fatlev")
    agg = {"mid_onsets": (lower.get("disno", s1), "nunique")}
    if hostlev:
        agg["mid_max_hostility"] = (hostlev, "max")
    if fat:
        agg["mid_max_fatality"] = (fat, "max")
    out = df.groupby(["a", "b", yr]).agg(**agg).reset_index().rename(columns={yr: "year"})
    return _both_orders(out).drop_duplicates(["a", "b", "year"])


def diplomacy(root: Path) -> pd.DataFrame:
    df = pd.read_csv(raw_dir(root) / "cow_dipl" / "Diplomatic_Exchange_2006v1.csv")
    df = _pairs(df, "ccode1", "ccode2")
    # DR_at_1: level of representation of side 2 in side 1 (0 none, 1 charge d'affaires, 2 minister, 3 ambassador)
    keep = df[["a", "b", "year"]].assign(dipl_rep_b_in_a=df.get("DR_at_1"), dipl_rep_a_in_b=df.get("DR_at_2"))
    return keep.drop_duplicates(["a", "b", "year"])


def defence_cooperation(root: Path) -> pd.DataFrame:
    path = raw_dir(root) / "cow_dca" / "kinne_dca.zip"
    try:
        df = _zip_csv(path, "dyad")
    except FileNotFoundError:
        df = _zip_csv(path, "")
    lower = {c.lower(): c for c in df.columns}
    c1, c2, yr = lower.get("ccode1"), lower.get("ccode2"), lower.get("year")
    if not (c1 and c2 and yr):
        return pd.DataFrame(columns=["a", "b", "year"])
    df = _pairs(df, c1, c2)
    flag = lower.get("dcaanyv2") or lower.get("dcaany") or lower.get("dca")
    out = df.groupby(["a", "b", yr])[flag].max().rename("dca_any").reset_index().rename(columns={yr: "year"})
    return _both_orders(out).drop_duplicates(["a", "b", "year"])


def un_votes(root: Path) -> pd.DataFrame:
    df = pd.read_csv(raw_dir(root) / "un_dyads" / FILENAMES["un_dyads"], sep="\t", low_memory=False)
    lower = {c.lower(): c for c in df.columns}
    c1 = lower.get("ccode1") or lower.get("ccodea")
    c2 = lower.get("ccode2") or lower.get("ccodeb")
    yr = lower.get("year")
    if c1 is None or c2 is None:
        raise KeyError(f"UN dyad file columns not recognised: {list(df.columns)[:20]}")
    df = _pairs(df, c1, c2)
    pick = {}
    for want, cands in {"un_agree": ("agree",), "un_idealpoint_distance": ("idealpointdistance", "ipdist", "absidealdiff"),
                        "un_s_score": ("s",)}.items():
        for c in cands:
            if c in lower:
                pick[want] = lower[c]
                break
    if yr is None:  # session-based files: session 1 = 1946
        df["year"] = df[lower["session"]] + 1945
        yr = "year"
    out = df[["a", "b", yr, *pick.values()]].rename(columns={yr: "year", **{v: k for k, v in pick.items()}})
    out = out.groupby(["a", "b", "year"]).mean(numeric_only=True).reset_index()
    return _both_orders(out).drop_duplicates(["a", "b", "year"])


def gravity(root: Path) -> pd.DataFrame:
    path = raw_dir(root) / "gravity" / "Gravity_csv_V202211.zip"
    actors = set(COW_CODES)
    want = ["year", "iso3_o", "iso3_d", "distw_harmonic", "dist", "contig", "comlang_off", "col_dep_ever", "fta_wto", "rta_coverage",
            "rta_type", "diplo_disagreement", "heg_o", "heg_d", "gatt_o", "gatt_d", "wto_o", "wto_d", "eu_o", "eu_d", "tradeflow_comtrade_o",
            "tradeflow_comtrade_d", "tradeflow_baci", "tradeflow_imf_o", "tradeflow_imf_d", "manuf_tradeflow_baci",
            "gdp_o", "gdp_d", "sanction_threat", "sanction_imposition"]
    parts = []
    with zipfile.ZipFile(path) as z:
        name = [n for n in z.namelist() if n.lower().endswith(".csv") and "gravity_v" in n.lower()][0]
        with z.open(name) as fh:
            head = pd.read_csv(fh, nrows=0)
        cols = [c for c in want if c in head.columns]
        with z.open(name) as fh:
            for chunk in pd.read_csv(fh, usecols=cols, chunksize=500_000, low_memory=False):
                parts.append(chunk[chunk["iso3_o"].isin(actors) & chunk["iso3_d"].isin(actors)
                                   & (chunk["iso3_o"] != chunk["iso3_d"])])
    g = pd.concat(parts, ignore_index=True).rename(columns={"iso3_o": "a", "iso3_d": "b"})
    # trade in thousand current USD; a = exporter (origin), b = importer (destination)
    return g.drop_duplicates(["a", "b", "year"])


def capabilities(root: Path) -> pd.DataFrame:
    with zipfile.ZipFile(raw_dir(root) / "cow_nmc" / "NMCv7.zip") as z:  # the data sits in an inner zip
        inner = [n for n in z.namelist() if n.endswith("abridged.zip") and not n.startswith("__MACOSX")][0]
        with zipfile.ZipFile(io.BytesIO(z.read(inner))) as zi:
            name = [n for n in zi.namelist() if n.lower().endswith(".csv") and not n.startswith("__MACOSX")][0]
            df = pd.read_csv(io.BytesIO(zi.read(name)))
    df["iso3"] = df["ccode"].map(COW_TO_ISO)
    df = df[df["iso3"].notna()]
    keep = {"milex": "milex_thousand_usd_current", "milper": "mil_personnel_thousand", "irst": "iron_steel_kt",
            "pec": "energy_kt_coal_eq", "tpop": "population_thousand", "upop": "urban_pop_thousand", "cinc": "cinc"}
    out = df[["iso3", "year", *[k for k in keep if k in df]]].rename(columns=keep)
    # -9 is missing in COW
    num = [c for c in out.columns if c not in ("iso3", "year")]
    out[num] = out[num].where(out[num] != -9)
    return out.groupby(["iso3", "year"]).max(numeric_only=True).reset_index()


def build(root: Path, log=print) -> dict:
    root = Path(root)
    parts, status = {}, {}
    for name, fn in [("cow_alliance", alliances_cow), ("atop", alliances_atop), ("mid", disputes),
                     ("diplomacy", diplomacy), ("dca", defence_cooperation), ("un", un_votes), ("gravity", gravity)]:
        try:
            d = fn(root)
            bad = ~d["year"].between(1800, 2100)  # e.g. 4 COW alliance rows carry year 0
            parts[name] = d[~bad]
            status[name] = (f"{len(parts[name]):,} dyad-years, {parts[name]['year'].min()}-{parts[name]['year'].max()}"
                            + (f" ({int(bad.sum())} rows with an invalid year dropped)" if bad.any() else ""))
        except Exception as e:
            status[name] = f"skipped: {type(e).__name__}: {e}"[:300]
        log(f"{name}: {status[name]}")
    keys = pd.concat([p[["a", "b", "year"]] for p in parts.values()], ignore_index=True).drop_duplicates()
    dy = keys
    for p in parts.values():
        dy = dy.merge(p, on=["a", "b", "year"], how="left")
    dy["year"] = dy["year"].astype(int)
    dy["known_from"] = pd.to_datetime(dy["year"].astype(str) + "-12-31") + pd.offsets.YearEnd(1)
    # a year with alliance or dispute coverage but no record means no alliance/dispute that year
    for prefix, src in (("cow_", "cow_alliance"), ("atop_", "atop"), ("mid_", "mid")):
        if src in parts:
            lo, hi = parts[src]["year"].min(), parts[src]["year"].max()
            cols = [c for c in dy.columns if c.startswith(prefix)]
            inside = dy["year"].between(lo, hi)
            dy.loc[inside, cols] = dy.loc[inside, cols].fillna(0)
    dy = dy.sort_values(["a", "b", "year"]).reset_index(drop=True)
    out = out_dir(root)
    dy.to_parquet(out / "dyad_year.parquet", index=False)
    try:
        st = capabilities(root)
        st["known_from"] = pd.to_datetime(st["year"].astype(str) + "-12-31") + pd.offsets.YearEnd(1)
        st.to_parquet(out / "state_year.parquet", index=False)
        status["capabilities"] = f"{len(st):,} state-years, {st['year'].min()}-{st['year'].max()}"
    except Exception as e:
        status["capabilities"] = f"skipped: {type(e).__name__}: {e}"[:300]
    log(f"capabilities: {status['capabilities']}")
    pd.DataFrame([{"source": k, "url": v[0], "licence_and_citation": v[1]} for k, v in SOURCES.items()]).to_csv(
        out / "SOURCES.csv", index=False)
    log(f"dyads: {len(dy):,} directed dyad-years, {dy[['a', 'b']].drop_duplicates().shape[0]} pairs, "
        f"{dy['year'].min()}-{dy['year'].max()} -> {out / 'dyad_year.parquet'}")
    return status
