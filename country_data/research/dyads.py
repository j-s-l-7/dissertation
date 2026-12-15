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
    "ucdp_ged": ("https://ucdp.uu.se/downloads/ged/ged261-csv.zip",
                 "UCDP Georeferenced Event Dataset 26.1 (Sundberg and Melander 2013); CC BY 4.0"),
    "ucdp_acd": ("https://ucdp.uu.se/downloads/ucdpprio/ucdp-prio-acd-261-csv.zip",
                 "UCDP/PRIO Armed Conflict Dataset 26.1 (Gleditsch et al. 2002); CC BY 4.0"),
    "ucdp_dyadic": ("https://ucdp.uu.se/downloads/dyadic/ucdp-dyadic-261-csv.zip",
                    "UCDP Dyadic Dataset 26.1 (Harbom, Melander and Wallensteen 2008); CC BY 4.0"),
    "imf_imts": ("https://api.imf.org/external/sdmx/3.0/data/dataflow/IMF.STA/IMTS/+/",
                 "IMF International Trade in Goods (by partner), monthly; free with attribution"),
    "imf_pip": ("https://api.imf.org/external/sdmx/3.0/data/dataflow/IMF.STA/PIP/+/",
                "IMF Portfolio Investment Positions by Counterpart Economy (formerly CPIS), annual; free with attribution"),
    "imf_dip": ("https://api.imf.org/external/sdmx/3.0/data/dataflow/IMF.STA/DIP/+/",
                "IMF Direct Investment Positions by Counterpart Economy (formerly CDIS), annual; free with attribution"),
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
    got = {"imf_imts": fetch_imts(root, log), "imf_pip": fetch_imf_flow(root, "imf_pip", log),
           "imf_dip": fetch_imf_flow(root, "imf_dip", log)}
    for key, (url, _) in SOURCES.items():
        if key.startswith("imf_"):
            continue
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
                     ("diplomacy", diplomacy), ("dca", defence_cooperation), ("un", un_votes), ("gravity", gravity),
                     ("ucdp", conflict_dyads), ("imf_investment", investment)]:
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
    for prefix, src in (("cow_", "cow_alliance"), ("atop_", "atop"), ("mid_", "mid"), ("ucdp_", "ucdp")):
        if src in parts:
            lo, hi = parts[src]["year"].min(), parts[src]["year"].max()
            cols = [c for c in dy.columns if c.startswith(prefix)]
            inside = dy["year"].between(lo, hi)
            dy.loc[inside, cols] = dy.loc[inside, cols].fillna(0)
    dy = dy.sort_values(["a", "b", "year"]).reset_index(drop=True)
    out = out_dir(root)
    dy.to_parquet(out / "dyad_year.parquet", index=False)
    try:
        bq = bank_claims(root, log)
        bq.to_parquet(out / "dyad_quarter_bank_claims.parquet", index=False)
        by = bank_claims_year(bq)
        dy = dy.merge(by, on=["a", "b", "year"], how="left")
        dy.to_parquet(out / "dyad_year.parquet", index=False)
        status["bis_cbs"] = f"{len(bq):,} pair-quarters, {bq['quarter'].min():%Y-%m} to {bq['quarter'].max():%Y-%m}"
    except Exception as e:
        status["bis_cbs"] = f"skipped: {type(e).__name__}: {e}"[:300]
    log(f"bis_cbs: {status['bis_cbs']}")
    try:
        lq = bank_positions_lbs(root, log)
        lq.to_parquet(out / "dyad_quarter_bank_lbs.parquet", index=False)
        dy = dy.merge(lbs_year(lq), on=["a", "b", "year"], how="left")
        dy.to_parquet(out / "dyad_year.parquet", index=False)
        status["bis_lbs"] = f"{len(lq):,} pair-quarters, {lq['quarter'].min():%Y-%m} to {lq['quarter'].max():%Y-%m}"
    except Exception as e:
        status["bis_lbs"] = f"skipped: {type(e).__name__}: {e}"[:300]
    log(f"bis_lbs: {status['bis_lbs']}")
    try:
        m = imts(root)
        m.to_parquet(out / "dyad_month_trade.parquet", index=False)
        status["imf_imts"] = f"{len(m):,} dyad-months, {m['month'].min():%Y-%m} to {m['month'].max():%Y-%m}" if len(m) else "none"
    except Exception as e:
        status["imf_imts"] = f"skipped: {type(e).__name__}: {e}"[:300]
    log(f"imf_imts: {status['imf_imts']}")
    try:
        st = capabilities(root)
        try:
            st = st.merge(conflict_states(root), on=["iso3", "year"], how="outer")
        except Exception as e:
            log(f"ucdp states: skipped: {e}")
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


# ---------------------------------------------------------------- UCDP (Gleditsch-Ward codes; same as COW for actors)

def _ucdp_csv(root: Path, key: str) -> pd.DataFrame:
    url = SOURCES[key][0]
    return _zip_csv(raw_dir(root) / key / url.rsplit("/", 1)[-1], "")


def _gw_list(v) -> list[int]:
    out = []
    for x in str(v).split(","):
        x = x.strip()
        if x.isdigit():
            out.append(int(x))
    return out


def conflict_dyads(root: Path) -> pd.DataFrame:
    """Interstate armed-conflict dyad-years (both sides governments): intensity 1 = 25-999 battle deaths, 2 = war."""
    df = _ucdp_csv(root, "ucdp_dyadic")
    df = df[df["type_of_conflict"] == 2] if "type_of_conflict" in df else df
    rows = []
    for r in df.itertuples():
        for a in _gw_list(getattr(r, "gwno_a", "")):
            for b in _gw_list(getattr(r, "gwno_b", "")):
                if a in COW_TO_ISO and b in COW_TO_ISO and COW_TO_ISO[a] != COW_TO_ISO[b]:
                    rows.append((COW_TO_ISO[a], COW_TO_ISO[b], int(r.year), int(r.intensity_level)))
    out = pd.DataFrame(rows, columns=["a", "b", "year", "ucdp_interstate_intensity"])
    out = out.groupby(["a", "b", "year"], as_index=False).max()
    return _both_orders(out).groupby(["a", "b", "year"], as_index=False).max()


def conflict_states(root: Path) -> pd.DataFrame:
    """Per state and year: armed conflicts involving its government (UCDP/PRIO, any location) and battle-related and
    total deaths of events located in the country (GED, 1989-)."""
    acd = _ucdp_csv(root, "ucdp_acd")
    rows = []
    for r in acd.itertuples():
        govs = (_gw_list(getattr(r, "gwno_a", "")) + _gw_list(getattr(r, "gwno_a_2nd", ""))
                + _gw_list(getattr(r, "gwno_b", "")) + _gw_list(getattr(r, "gwno_b_2nd", "")))  # side B is a government only in interstate conflicts
        for g in dict.fromkeys(govs):
            if g in COW_TO_ISO:
                rows.append((COW_TO_ISO[g], int(r.year), int(r.intensity_level), int(r.type_of_conflict)))
    a = pd.DataFrame(rows, columns=["iso3", "year", "intensity", "type"])
    st = a.groupby(["iso3", "year"]).agg(ucdp_conflicts=("intensity", "size"), ucdp_wars=("intensity", lambda s: int((s == 2).sum())),
                                          ucdp_interstate=("type", lambda s: int((s == 2).sum()))).reset_index()
    try:
        ged = _ucdp_csv(root, "ucdp_ged")
        ged = ged[ged["country_id"].isin(COW_TO_ISO)]
        ged["iso3"] = ged["country_id"].map(COW_TO_ISO)
        g = ged.groupby(["iso3", "year"]).agg(ged_events=("id", "size"), ged_deaths_best=("best", "sum"),
                                              ged_state_based_deaths=("best", lambda s: s[ged.loc[s.index, "type_of_violence"] == 1].sum()))
        st = st.merge(g.reset_index(), on=["iso3", "year"], how="outer")
    except Exception:
        pass
    return st


# ---------------------------------------------------------------- IMF monthly bilateral goods trade

def fetch_imts(root: Path, log=print, refresh_days: int = 30) -> str:
    """One request per reporter: exports FOB and imports CIF to/from every other actor, monthly. Cached per reporter;
    refreshed when older than `refresh_days`."""
    import json
    import time
    d = raw_dir(root) / "imf_imts"
    d.mkdir(parents=True, exist_ok=True)
    actors = sorted(COW_CODES)
    done = 0
    for iso in actors:
        path = d / f"{iso}.json"
        if path.exists() and (time.time() - path.stat().st_mtime) < refresh_days * 86400:
            continue
        partners = "+".join(x for x in actors if x != iso)
        url = (SOURCES["imf_imts"][0] + f"{iso}.XG_FOB_USD+MG_CIF_USD.{partners}.M")
        try:
            r = requests.get(url, headers={"Accept": "application/json", **UA}, timeout=300)
            if r.status_code == 404:  # reporter not covered (e.g. Taiwan)
                path.write_text("{}")
                continue
            r.raise_for_status()
            path.write_text(r.text)
            done += 1
        except Exception as e:
            log(f"IMF IMTS {iso}: {e}")
        time.sleep(1.0)
    return f"{done} reporters fetched"


def imts(root: Path) -> pd.DataFrame:
    import json
    rows = []
    for path in sorted((raw_dir(root) / "imf_imts").glob("*.json")):
        j = json.loads(path.read_text() or "{}")
        if not j.get("data"):
            continue
        st = j["data"]["structures"][0]
        dims = st["dimensions"]["series"]
        tp = [v["value"] for v in st["dimensions"]["observation"][0]["values"]]
        vals = {dim["id"]: [v["id"] for v in dim["values"]] for dim in dims}
        order = [dim["id"] for dim in dims]
        for key, s in j["data"]["dataSets"][0].get("series", {}).items():
            idx = dict(zip(order, map(int, key.split(":"))))
            rep, ind, cp = (vals["COUNTRY"][idx["COUNTRY"]], vals["INDICATOR"][idx["INDICATOR"]],
                            vals["COUNTERPART_COUNTRY"][idx["COUNTERPART_COUNTRY"]])
            for k, v in s.get("observations", {}).items():
                if v and v[0] not in (None, ""):
                    rows.append((rep, cp, ind, tp[int(k)], float(v[0])))
    df = pd.DataFrame(rows, columns=["a", "b", "indicator", "period", "value"])
    if df.empty:
        return df
    df["month"] = pd.to_datetime(df["period"].str.replace("-M", "-", regex=False) + "-01") + pd.offsets.MonthEnd(0)
    w = df.pivot_table(index=["a", "b", "month"], columns="indicator", values="value", aggfunc="last").reset_index()
    w = w.rename(columns={"XG_FOB_USD": "exports_fob_usd", "MG_CIF_USD": "imports_cif_usd"})
    w["known_from"] = w["month"] + pd.offsets.MonthEnd(3)  # IMTS reporting lag (about 2-3 months)
    return w[w["a"].isin(COW_CODES) & w["b"].isin(COW_CODES)]


# ---------------------------------------------------------------- IMF bilateral investment positions (annual)

FLOW_KEYS = {
    # a's holdings of securities issued in b (A) and b's holdings of a's securities derived from creditor data (L)
    "imf_pip": "{a}.A+L.P_TOTINV_P_USD+P_F51_P_USD+P_F3_P_USD+P_TOTINV_P_SCC_USD+P_F51_P_SCC_USD+P_F3_P_SCC_USD.S1.S1.{b}.A",
    # a's direct investment position in b (outward) and b's in a (inward), as reported by a
    "imf_dip": "{a}.*.OTWD_D_NETAL_FALL_ALL+INWD_D_NETLA_FALL_ALL.{b}.A",
}


def fetch_imf_flow(root: Path, key: str, log=print, refresh_days: int = 90) -> str:
    import time
    d = raw_dir(root) / key
    d.mkdir(parents=True, exist_ok=True)
    actors = sorted(COW_CODES)
    done = 0
    for iso in actors:
        path = d / f"{iso}.json"
        if path.exists() and (time.time() - path.stat().st_mtime) < refresh_days * 86400:
            continue
        url = SOURCES[key][0] + FLOW_KEYS[key].format(a=iso, b="+".join(x for x in actors if x != iso))
        try:
            r = requests.get(url, headers={"Accept": "application/json", **UA}, timeout=300)
            if r.status_code == 404:
                path.write_text("{}")
                continue
            r.raise_for_status()
            path.write_text(r.text)
            done += 1
        except Exception as e:
            log(f"{key} {iso}: {e}")
        time.sleep(1.0)
    return f"{done} reporters fetched"


def _sdmx_rows(path: Path) -> list[dict]:
    import json
    j = json.loads(path.read_text() or "{}")
    if not j.get("data"):
        return []
    st = j["data"]["structures"][0]
    dims = st["dimensions"]["series"]
    tp = [v["value"] for v in st["dimensions"]["observation"][0]["values"]]
    order = [x["id"] for x in dims]
    vals = {x["id"]: [v["id"] for v in x["values"]] for x in dims}
    out = []
    for k, s in j["data"]["dataSets"][0].get("series", {}).items():
        lab = {order[i]: vals[order[i]][int(v)] for i, v in enumerate(k.split(":"))}
        for t, v in s.get("observations", {}).items():
            if v and v[0] not in (None, ""):
                out.append({**lab, "period": tp[int(t)], "value": float(v[0])})
    return out


def investment(root: Path) -> pd.DataFrame:
    """Per directed pair and year: a's portfolio holdings of b's securities (total, equity, debt; reported by a, or
    derived from creditor reports when a does not report) and a's direct investment position in b."""
    rows = []
    for path in sorted((raw_dir(root) / "imf_pip").glob("*.json")):
        for r in _sdmx_rows(path):
            ind = r["INDICATOR"]
            kind = "total" if "TOTINV" in ind else "equity" if "F51" in ind else "debt"
            if r["ACCOUNTING_ENTRY"] == "A":   # a holds b's securities
                rows.append((r["COUNTRY"], r["COUNTERPART_COUNTRY"], r["period"], f"pi_{kind}_usd", r["value"]))
            else:                              # b holds a's securities (derived)
                rows.append((r["COUNTERPART_COUNTRY"], r["COUNTRY"], r["period"], f"pi_{kind}_usd_derived", r["value"]))
    for path in sorted((raw_dir(root) / "imf_dip").glob("*.json")):
        for r in _sdmx_rows(path):
            # DV_TYPE O = as reported by `COUNTRY`; SCC = derived from the counterpart's report (used only as fallback)
            src = "" if r.get("DV_TYPE") == "O" else "_scc"
            if r["INDICATOR"].startswith("OTWD"):
                rows.append((r["COUNTRY"], r["COUNTERPART_COUNTRY"], r["period"], "di_usd" + src, r["value"]))
            else:  # inward position from b, reported by a: b's direct investment in a
                rows.append((r["COUNTERPART_COUNTRY"], r["COUNTRY"], r["period"], "di_usd_mirror" + src, r["value"]))
    df = pd.DataFrame(rows, columns=["a", "b", "period", "var", "value"])
    if df.empty:
        return pd.DataFrame(columns=["a", "b", "year"])
    df = df[df["period"].str.fullmatch(r"\d{4}")]
    df["year"] = df["period"].astype(int)
    w = df.pivot_table(index=["a", "b", "year"], columns="var", values="value", aggfunc="last").reset_index()
    for k in ("total", "equity", "debt"):  # reported holdings, else the counterpart-derived figure
        rep, der = f"pi_{k}_usd", f"pi_{k}_usd_derived"
        if der in w:
            w[rep] = w[rep].combine_first(w[der]) if rep in w else w[der]
    # direct investment: a's own report, else b's inward report of it, else the derived (SCC) figures
    for c in ("di_usd_mirror", "di_usd_scc", "di_usd_mirror_scc"):
        if c in w:
            w["di_usd"] = w["di_usd"].combine_first(w[c]) if "di_usd" in w else w[c]
    keep = [c for c in ("pi_total_usd", "pi_equity_usd", "pi_debt_usd", "di_usd") if c in w]
    return w[["a", "b", "year", *keep]]


# ---------------------------------------------------------------- BIS consolidated banking statistics (bank claims)

ISO2 = {"US": "USA", "CA": "CAN", "MX": "MEX", "BR": "BRA", "AR": "ARG", "GB": "GBR", "IE": "IRL", "NL": "NLD",
        "FR": "FRA", "CH": "CHE", "DE": "DEU", "PL": "POL", "IT": "ITA", "SE": "SWE", "RU": "RUS", "UA": "UKR",
        "NG": "NGA", "ZA": "ZAF", "IR": "IRN", "TR": "TUR", "EG": "EGY", "IL": "ISR", "SA": "SAU", "QA": "QAT",
        "AE": "ARE", "CN": "CHN", "TW": "TWN", "KP": "PRK", "KR": "KOR", "JP": "JPN", "IN": "IND", "PK": "PAK",
        "VN": "VNM", "SG": "SGP", "ID": "IDN", "AU": "AUS"}


def bank_claims(root: Path, log=print) -> pd.DataFrame:
    """Foreign claims of country a's domestic banks on borrowers in country b (USD), quarterly: ultimate-risk
    (guarantor) basis where reported, else immediate-counterparty basis. BIS CBS, from 1983."""
    path = Path(root) / "raw" / "bis" / "WS_CBS_PUB_csv_flat.zip"
    cols = {"L_MEASURE:Measure": "m", "L_REP_CTY:Reporting country": "a", "CBS_BANK_TYPE:CBS bank type": "bt",
            "CBS_BASIS:CBS reporting basis": "basis", "L_POSITION:Balance sheet position": "pos",
            "L_INSTR:Type of instruments": "ins", "REM_MATURITY:Remaining maturity": "mat",
            "CURR_TYPE_BOOK:Currency type of booking location": "cur", "L_CP_SECTOR:Counterparty sector": "sec",
            "L_CP_COUNTRY:Counterparty country": "b", "TIME_PERIOD:Time period or range": "q",
            "OBS_VALUE:Observation Value": "v"}
    keep = []
    with zipfile.ZipFile(path) as z:
        with z.open(z.namelist()[0]) as fh:
            for ch in pd.read_csv(fh, usecols=list(cols), chunksize=1_000_000, dtype=str):
                ch = ch.rename(columns=cols)
                code = {c: ch[c].str.split(":").str[0] for c in ("m", "a", "bt", "basis", "pos", "ins", "mat", "cur", "sec", "b")}
                sel = ((code["m"] == "S") & (code["bt"] == "4R") & code["basis"].isin(["U", "F"]) & (code["pos"] == "C")
                       & (code["ins"] == "A") & (code["mat"] == "A") & (code["cur"] == "TO1") & (code["sec"] == "A")
                       & code["a"].isin(ISO2) & code["b"].isin(ISO2) & ch["v"].notna())
                if sel.any():
                    keep.append(pd.DataFrame({"a": code["a"][sel].map(ISO2), "b": code["b"][sel].map(ISO2),
                                              "basis": code["basis"][sel], "q": ch["q"][sel],
                                              "v": pd.to_numeric(ch["v"][sel], errors="coerce") * 1e6}))
    df = pd.concat(keep, ignore_index=True).dropna()
    df = df[df["a"] != df["b"]]
    w = df.pivot_table(index=["a", "b", "q"], columns="basis", values="v", aggfunc="last").reset_index()
    w["bank_claims_usd"] = w["U"].combine_first(w["F"]) if "U" in w else w["F"]
    w["bank_claims_basis"] = np.where(w["U"].notna(), "ultimate", "immediate") if "U" in w else "immediate"
    w["quarter"] = pd.PeriodIndex(w["q"].str.replace("-", ""), freq="Q").to_timestamp(how="end").normalize()
    w["known_from"] = w["quarter"] + pd.offsets.MonthEnd(5)  # BIS publishes about 4-5 months after quarter end
    return w[["a", "b", "quarter", "known_from", "bank_claims_usd", "bank_claims_basis"]]


def bank_positions_lbs(root: Path, log=print) -> pd.DataFrame:
    """Cross-border positions of all banks located in country a vis-a-vis residents (all sectors) of country b, USD,
    quarterly: total claims and total liabilities, all instruments and currencies. BIS locational banking statistics
    by residence, from 1977. Complements the consolidated claims: LBS follows the bank's location (a London branch of
    a US bank counts for the UK), CBS its nationality."""
    path = Path(root) / "raw" / "bis" / "WS_LBS_D_PUB_csv_flat.zip"
    cols = {"FREQ:Frequency": "f", "L_MEASURE:Measure": "m", "L_POSITION:Balance sheet position": "pos",
            "L_INSTR:Type of instruments": "ins", "L_DENOM:Currency denomination": "den",
            "L_CURR_TYPE:Currency type of reporting country": "ct", "L_PARENT_CTY:Parent country": "par",
            "L_REP_BANK_TYPE:Type of reporting institutions": "bt", "L_REP_CTY:Reporting country": "a",
            "L_CP_SECTOR:Counterparty sector": "sec", "L_CP_COUNTRY:Counterparty country": "b",
            "L_POS_TYPE:Position type": "pt", "TIME_PERIOD:Time period or range": "q", "OBS_VALUE:Observation Value": "v"}
    want = {"f": "Q", "m": "S", "ins": "A", "den": "TO1", "ct": "A", "par": "5J", "bt": "A", "sec": "A", "pt": "N"}
    keep, n = [], 0
    with zipfile.ZipFile(path) as z:
        with z.open(z.namelist()[0]) as fh:
            for ch in pd.read_csv(fh, usecols=list(cols), chunksize=2_000_000, dtype=str):
                n += len(ch)
                ch = ch.rename(columns=cols)
                sel = ch["v"].notna()
                for c, v in want.items():
                    sel &= ch[c].str.startswith(v + ":")
                if not sel.any():
                    continue
                x = ch[sel]
                a, b = x["a"].str.split(":").str[0], x["b"].str.split(":").str[0]
                ok = a.isin(ISO2) & b.isin(ISO2)
                keep.append(pd.DataFrame({"a": a[ok].map(ISO2), "b": b[ok].map(ISO2), "pos": x["pos"][ok].str[0],
                                          "q": x["q"][ok], "v": pd.to_numeric(x["v"][ok], errors="coerce") * 1e6}))
                if n % 50_000_000 < 2_000_000:
                    log(f"bis_lbs: {n:,} rows read")
    df = pd.concat(keep, ignore_index=True).dropna()
    df = df[df["a"] != df["b"]]
    w = df.pivot_table(index=["a", "b", "q"], columns="pos", values="v", aggfunc="last").reset_index()
    w = w.rename(columns={"C": "lbs_claims_usd", "L": "lbs_liabs_usd"})
    w["quarter"] = pd.PeriodIndex(w["q"].str.replace("-", ""), freq="Q").to_timestamp(how="end").normalize()
    w["known_from"] = w["quarter"] + pd.offsets.MonthEnd(4)  # LBS is published about 4 months after quarter end
    return w[["a", "b", "quarter", "known_from", "lbs_claims_usd", "lbs_liabs_usd"]]


def lbs_year(q: pd.DataFrame) -> pd.DataFrame:
    y = q[q["quarter"].dt.month == 12].copy()
    y["year"] = y["quarter"].dt.year
    return y[["a", "b", "year", "lbs_claims_usd", "lbs_liabs_usd"]]


def bank_claims_year(q: pd.DataFrame) -> pd.DataFrame:
    """Year-end (Q4) claims for the annual pair table."""
    y = q[q["quarter"].dt.month == 12].copy()
    y["year"] = y["quarter"].dt.year
    return y[["a", "b", "year", "bank_claims_usd"]]
