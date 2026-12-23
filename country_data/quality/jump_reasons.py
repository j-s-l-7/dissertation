"""The likely reason behind each price jump judged real (country_data/quality/jumps.py), from data already stored:

  1. What the company filed with the SEC between the last close before the jump and that day's close: 8-K topic codes
     ("items"), takeover papers, private share sales, or a foreign company's 6-K, with the announcement's title where its
     text is stored (earnings releases; the others after `python -m country_data jumps --announcements`). Shares listed elsewhere are looked up through their US listing.
  2. A share consolidation that took effect; the whole market (the index moved at least 4%); at least two other
     companies of the same industry jumping the same way; the first trade after a long pause; a new listing.

What follows a jump (often a sale of new shares at the new price) is mentioned, but not as its reason.

A filing on the day is a likely cause, not proof. `placebo` measures how often one would be there by chance: the same
companies, 45 trading days before and after. Research agrees that identified company news is what large lasting moves go
with (Boudoukh, Feldman, Kogan and Richardson, Review of Financial Studies 2019), and that part of them have none.
"""
from __future__ import annotations

import bisect
import gzip
import json
import re
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

# 8-K items in plain words, most telling first (SEC Form 8-K; the one-digit items are the form before August 2004)
ITEMS = [("1.03", "bankruptcy filing"), ("3", "bankruptcy filing"), ("2.01", "completed an acquisition or sale"),
         ("2", "completed an acquisition or sale"), ("5.01", "change in control of the company"),
         ("1", "change in control of the company"), ("4.02", "earlier accounts can no longer be relied on"),
         ("2.02", "earnings announcement"), ("12", "earnings announcement"), ("3.01", "notice of delisting or failure to meet listing rules"),
         ("1.01", "signed a major agreement"), ("1.02", "ended a major agreement"), ("3.02", "sold new shares privately"),
         ("2.05", "restructuring costs"), ("2.06", "large write-down"), ("2.04", "event that speeds up a debt"),
         ("5.03", "changed its charter (often a share consolidation or split)"), ("8.01", "company announcement (other events)"),
         ("7.01", "company announcement (press release)"), ("5", "company announcement (other events)"),
         ("9", "company announcement (press release)"), ("5.02", "directors or top managers changed"),
         ("2.03", "took on a major debt"), ("4.01", "changed auditor"), ("5.07", "shareholder vote")]
# other forms, by the start of their name; the number ranks them among the 8-K items above
FORMS = [("SC TO", 1.5, "takeover offer"), ("SC 14D9", 1.5, "takeover offer"), ("DEFM14", 1.6, "merger vote papers"),
         ("PREM14", 1.6, "merger vote papers"), ("425", 1.7, "merger announcement"), ("25", 5.5, "delisting notice"),
         ("424B", 6.5, "sold new shares (prospectus)"), ("S-1", 9.5, "plans to sell new shares"), ("F-1", 9.5, "plans to sell new shares"),
         ("SC 13D", 7.5, "a large shareholder reported its stake"), ("SCHEDULE 13D", 7.5, "a large shareholder reported its stake"),
         ("10-Q", 8.5, "quarterly report"), ("10-K", 8.5, "annual report"), ("20-F", 8.5, "annual report"), ("NT 10", 5.6, "said its accounts would be late")]
_FORMS = ["8-K", "6-K", *(f for f, _, _ in FORMS)]
# Topics filed no more than twice as often on the day of a jump as on a chance day (`placebo`, 23 Dec 2026: 2,647 jumps
# against 5,234 days of the same companies) explain nothing and are not offered as reasons. The ones that remain were
# 2 to 6 times as frequent as chance.
NOT_TELLING = {"3.01", "5.03", "5.02", "5.07", "4.01", "4.02", "2.05", "2.06", "424B", "SC 13D", "SCHEDULE 13D", "10-Q", "10-K", "20-F",
               "S-1", "F-1", "NT 10"}
# In the two working days after a jump only new-share prospectuses and major agreements are frequent (3 times chance):
# companies raising money on the new price, so a consequence and not the reason.
FOLLOW_UP = {"424B", "1.01"}
MARKET_MOVE = 0.04
SAME_DAY = "company filing that day"
INDEX = {"USA": "IDX.RUT", "GBR": "IDX.UKX", "CAN": "IDX.TSX", "AUS": "IDX.AS51", "HKG": "IDX.HSI", "JPN": "IDX.NKY",
         "DEU": "IDX.DAX", "FRA": "IDX.CAC", "SWE": "IDX.OMXS30", "KOR": "IDX.KOSPI", "BRA": "IDX.IBOV", "IND": "IDX.NIFTY",
         "TWN": "IDX.TWSE", "CHN": "IDX.SHCOMP", "SGP": "IDX.STI", "IDN": "IDX.JCI", "ISR": "IDX.TA125", "ITA": "IDX.FTSEMIB",
         "CHE": "IDX.SMI", "NLD": "IDX.AEX", "MEX": "IDX.MEXBOL"}
# lines of a press release that are never its title, and words a title usually has
_SKIP = re.compile(r"exhibit|^ex-?\s?99|contact|for (further|more) information|immediate release|^\W*$|^page|phone|\(\d{3}\)|@|www\.|"
                   r"investor relations|news release|press release|^(monday|tuesday|wednesday|thursday|friday)|commission file|"
                   r"^document$|securities and exchange|check mark|form (6-k|8-k|20-f|40-f)|securities exchange act|exact name|"
                   r"principal executive|incorporation|registrant|translation of|discussion and analysis|forward.looking|notes to |balance sheets?|"
                   r"statements? of (operations|cash|income|profit)|report of foreign|private issuer|current report|date of report|\b(nyse|nasdaq|otc\w*|amex|tsx\w*)\W{1,3}[A-Z]{1,6}\b.*\btoday\b", re.I)
_TITLE = re.compile(r"\b(announc|report|enter|complet|receiv|provid|acqui|merg|agree|clos|pric|approv|reject|fda|trial|phase|result|"
                    r"launch|sign|award|offer|split|consolidat|regain|complian|appoint|resign|terminat|bankrupt|partner|order|contract|"
                    r"purchase|invest|secur|grant|patent|strateg|treasury|bitcoin|update|positive|topline|notice|delist|private placement)", re.I)


def _short(s: str, n: int = 200) -> str:
    s = re.sub(r"\s+", " ", s).strip(" -–—*|")
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + " ..."


_SMALL = {"a", "an", "and", "as", "at", "by", "for", "from", "in", "into", "its", "of", "on", "or", "the", "to", "up", "via", "with"}
_DATE = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? \d{1,2},? (19|20)\d\d", re.I)
_OPEN_END = re.compile(r"(\b(a|an|and|as|at|by|for|from|in|into|its|of|on|or|the|to|with)|[,&-])$", re.I)


def _reads_like_title(s: str) -> bool:
    """Capitals on most words, no table of figures, no page number in front, no sentence cut out of a paragraph."""
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z'’\-]+", s) if w.lower() not in _SMALL]
    if len(words) < 4 or not re.match(r"[A-Z0-9“\"$]", s) or re.match(r"\d{1,3} ", s) or s.endswith((".", ";", ":")):
        return False
    if len(re.findall(r"\d[\d,]{3,}", s)) >= 2 or re.search(r"\b(we|our|us|you|pursuant to|hereby|thereof)\b|^\W*\w+ ?[”\")]", s):
        return False
    return sum(w[0].isupper() for w in words) / len(words) >= 0.6


def title_of(text: str) -> str | None:
    """The title of an announcement: near its top, the first line that reads like one, joined with the lines it was
    broken into. None rather than a guess: a wrong title would be a wrong reason."""
    lines = [re.sub(r"\s+", " ", x.replace("|", " ")).strip(" –—*") for x in text.split("\n")[:60]]
    ok = lambda x: bool(x) and not _SKIP.search(x) and not re.search(r"\b(19|20)\d\d\b.{0,40}(--|–|—|/PRNewswire|\(GLOBE)", x)  # noqa: E731
    for i, x in enumerate(lines):
        if not ok(x) or not _TITLE.search(x) or not 12 <= len(x) <= 260:
            continue
        s = x
        for prev in reversed(lines[max(0, i - 2):i]):  # the start of a title set in several lines
            cut = bool(re.match(r"(inc|corp|ltd|llc|co|and|announces?|reports?|of|for|to|&)\b", s, re.I)) or not s[:1].isupper()
            if not ok(prev) or _DATE.search(prev) or len(prev) + len(s) > 230 or re.fullmatch(r"[\d\W]+", prev) \
                    or not cut and (prev.endswith((".", ":", ";")) or prev.isupper() != x.isupper() and len(prev.split()) > 4
                                    or prev.split()[0].lower().strip(",.") in x.lower()):
                break
            s = f"{prev} {s}"
        for nxt in [y for y in lines[i + 1:i + 6] if y][:3]:  # its end: the lines right after, or while it cannot end yet
            if not ok(nxt) or _DATE.search(nxt) or len(s) + len(nxt) > 230 or s.endswith((".", ":")) \
                    or not (_OPEN_END.search(s) or (len(s) < 60 and lines[i + 1] and nxt.isupper() == x.isupper() and _reads_like_title(f"{s} {nxt}"))):
                break
            s = f"{s} {nxt}"
        if _reads_like_title(s) and not _OPEN_END.search(s):
            if s.isupper():
                s = re.sub(r"[A-Za-z]+(['’][A-Za-z]+)?", lambda m: m[0].capitalize(), s)
            return _short(s)
    return None


def item_text(text: str, code: str) -> str | None:
    """What an 8-K itself says under one of its items, when it has no press release: the first sentence there."""
    m = re.search(rf"item\s*{re.escape(code)}\b(.{{20,4000}})", re.sub(r"\s+", " ", text), re.I)
    if not m:
        return None
    body = re.sub(r"^[\s.:–—-]*(other events|regulation fd disclosure|entry into a material definitive agreement|"
                  r"completion of acquisition or disposition of assets|unregistered sales of equity securities)[\s.:–—-]*", "", m[1], flags=re.I)
    first = next((x.strip() for x in re.split(r"(?<=[a-z0-9)”\"])\.\s+(?=[A-Z“])", body) if len(x.strip()) >= 50), None)
    return _short(first, 240) if first else None


def _topics(form: str, items: str):
    """(rank, words, code) for each topic of one filing; a smaller rank is more telling."""
    form = form.split("/")[0]
    if form == "8-K":
        have = {x.strip() for x in (items or "").split(",")}
        yield from ((n / 2, w, c) for n, (c, w) in enumerate(ITEMS) if c in have)
    elif form == "6-K":
        yield 9.0, "company announcement (foreign company's 6-K)", "6-K"
    else:
        yield from ((n, w, f) for f, n, w in FORMS if form.startswith(f) and not (f == "25" and form not in ("25", "25-NSE")))


def _close_utc(day: str) -> str:
    """The New York close (16:00) of a day, in UTC as the SEC writes times."""
    return pd.Timestamp(f"{day} 16:00", tz="America/New_York").tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%S")


def announcement_path(root: Path, cik: str, accession: str) -> Path:
    return Path(root) / "raw" / "sec_jumps" / cik / f"{accession}.json.gz"


def headline(root: Path, cik: str, accession: str, code: str = "") -> str | None:
    """The title of a filing's announcement, where its text is stored (earnings releases, and `fetch_announcements`)."""
    for p in (announcement_path(root, cik, accession), Path(root) / "raw" / "sec_earnings" / cik / f"{accession}.json.gz"):
        if not p.exists():
            continue
        try:
            docs = json.loads(gzip.decompress(p.read_bytes())).get("exhibits") or []
        except (OSError, ValueError):
            continue
        for d in docs:
            t = title_of(d["text"]) if d["type"].startswith("EX-99") else None
            t = t or (item_text(d["text"], code) if re.match(r"\d\.\d\d$", code) else None)
            if t:
                return t
    return None


def fetch_announcements(root: Path, log=print, rate: float = 5.0) -> int:
    """Store the announcement of every filing offered as a reason: its press release (EX-99), or the filing itself when
    it has none; the first 40,000 characters of each. At most `rate` requests a second (the SEC allows 10), with the
    contact from config/local.toml that the SEC asks for. Run with `python -m country_data jumps --announcements`."""
    import requests
    from country_data.filings.sec import user_agent
    from country_data.filings.sec_earnings_docs import ROW, Throttle, html_to_text
    j = pd.read_parquet(Path(root) / "curated" / "verify" / "jumps.parquet", columns=["reason_kind", "reason_link", "date"])
    links = j[j["reason_kind"].eq(SAME_DAY)].sort_values("date", ascending=False)["reason_link"].dropna().unique()
    s, thr, h, n, failed = requests.Session(), Throttle(rate), {"User-Agent": user_agent()}, 0, 0
    for link in links:
        cik, acc = link.rstrip("/").split("/")[-2:]
        cik, acc = cik.zfill(10), f"{acc[:10]}-{acc[10:12]}-{acc[12:]}"
        p = announcement_path(root, cik, acc)
        if p.exists() or (Path(root) / "raw" / "sec_earnings" / cik / p.name).exists():
            continue
        try:
            thr.wait()
            r = s.get(f"{link}{acc}-index.htm", headers=h, timeout=30)
            r.raise_for_status()
            rows = [(typ.strip().upper(), href.replace("/ix?doc=", "")) for _, href, name, typ in ROW.findall(r.text)
                    if href.lower().endswith((".htm", ".html", ".txt"))]
            want = [x for x in rows if x[0].startswith("EX-99")][:2] or rows[:1]
            docs = []
            for typ, href in want:
                thr.wait()
                d = s.get(f"https://www.sec.gov{href}", headers=h, timeout=30)
                d.raise_for_status()
                docs.append({"type": typ, "name": href.rsplit("/", 1)[-1], "text": html_to_text(d.text)[:40000]})
        except requests.RequestException as e:
            failed += 1
            log(f"  {acc}: {type(e).__name__}")
            if getattr(e.response, "status_code", None) in (403, 429):
                log("  the SEC refused; stopping")  # never pushed against
                break
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(gzip.compress(json.dumps({"cik": cik, "accession": acc, "exhibits": docs}).encode()))
        tmp.replace(p)
        n += 1
        if n % 100 == 0:
            log(f"  {n} announcements stored")
    log(f"announcements: {n} stored now, {failed} failed, {len(links)} filings in all")
    return n


class Reasons:
    """What each company filed with the SEC and when, from the stored submissions archive (every form type)."""

    def __init__(self, root: Path, symbols: set[str], lines: dict[str, list[str]] | None = None):
        from country_data.filings.sec import raw_dir, ticker_ciks
        self.root, tick = Path(root), ticker_ciks(Path(root))
        self.cik = {}
        for s in symbols:  # a foreign share is looked up through its US listing
            c = next((tick[x.upper()] for x in [s, *(lines or {}).get(s, [])] if x.upper() in tick and "." not in x), None)
            if c:
                self.cik[s] = c
        self.filings, self.industry = {}, {}
        with zipfile.ZipFile(raw_dir(self.root) / "submissions.zip") as z:
            names = set(z.namelist())
            for c in set(self.cik.values()):
                if f"CIK{c}.json" not in names:
                    continue
                d = json.loads(z.read(f"CIK{c}.json"))
                blocks = [d["filings"]["recent"], *(json.loads(z.read(f["name"])) for f in d["filings"].get("files", [])
                                                    if f["name"] in names)]
                rows = [r for b in blocks for r in zip(b["acceptanceDateTime"], b["form"], b["items"], b["accessionNumber"])
                        if r[1].split("/")[0].startswith(tuple(_FORMS))]
                rows.sort()
                self.filings[c] = ([r[0][:19] for r in rows], rows)
                self.industry[c] = (d.get("sic") or "", d.get("sicDescription") or "")
        self._index: dict[str, pd.Series] = {}

    def filing(self, symbol: str, prev_date: str, date: str, everything: bool = False) -> tuple[str, str, str] | None:
        """(reason, link, when) from the company's filings since the last close before the jump. `when` is "before" for
        one public by the close of the day of the jump, "after" for one in the next two working days. everything=True
        also returns the topics that turned out not to be telling (for `placebo`)."""
        cik = self.cik.get(symbol)
        got = self.filings.get(cik)
        if not got:
            return None
        times, rows = got
        start, close = _close_utc(prev_date), _close_utc(date)
        later = _close_utc(str((pd.Timestamp(date) + pd.offsets.BDay(2)).date()))
        for when, x, y in (("before", start, close), ("after", close, later)):
            best = None
            for r in rows[bisect.bisect_right(times, x):bisect.bisect_right(times, y)]:
                for rank, words, code in _topics(r[1], r[2]):
                    if (code in NOT_TELLING if when == "before" else code not in FOLLOW_UP) and not everything:
                        continue
                    if best is None or rank < best[0]:
                        best = (rank, words, code, r[3])
            if best:
                _, words, code, acc = best
                title = headline(self.root, cik, acc, code)
                return (f'{words}: "{title}"' if title else words,
                        f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/", when)
        return None

    def market_move(self, iso3: str, day: str) -> float | None:
        if iso3 not in self._index:
            f = self.root / "curated" / "obs" / "indices_broad" / f"{iso3}.{INDEX.get(iso3, '-')}.parquet"
            o = pd.read_parquet(f) if f.exists() else pd.DataFrame({"date": [], "value": []})
            self._index[iso3] = pd.Series(o["value"].to_numpy(dtype=float), index=o["date"].astype(str).str[:10]).pct_change()
        s = self._index[iso3]
        return float(s[day]) if day in s.index and np.isfinite(s[day]) else None


def explain(j: pd.DataFrame, root: Path, lines: dict[str, list[str]] | None = None, splits=None) -> pd.DataFrame:
    """Add `reason`, `reason_kind` and `reason_link` to the jumps judged real. lines: a share's other listings;
    splits(iso3, symbol): its recorded splits (both from jumps.Evidence)."""
    real = j[j["verdict"] == "real"]
    r = Reasons(root, set(real["symbol"]), lines)
    sic = {(e.symbol): r.industry.get(r.cik.get(e.symbol), ("", ""))[0] for e in real.itertuples(index=False)}
    peers = real.assign(sic=real["symbol"].map(sic), up=real["ratio"] > 1)
    peers = peers[peers["sic"] != ""].groupby(["date", "sic", "up"])["symbol"].agg(lambda x: sorted(set(x))).to_dict()
    out = []
    for e in j.itertuples(index=False):
        if e.verdict != "real":
            out.append((None, None, None))
            continue
        f, m = r.filing(e.symbol, e.prev_date, e.date), r.market_move(e.iso3, e.date)
        same = {r.cik[x]: x for x in peers.get((e.date, sic.get(e.symbol), e.ratio > 1), [])}  # one share per company
        same = [x for c, x in same.items() if c != r.cik.get(e.symbol)]
        split = next((x for d, x in (splits(e.iso3, e.symbol) if splits else [])
                      if abs((pd.Timestamp(d) - pd.Timestamp(e.date)).days) <= 1), None)
        if f and f[2] == "before":
            out.append((f[0], SAME_DAY, f[1]))
        elif split and split < 1:
            out.append((f"a 1-for-{1 / split:g} share consolidation took effect", "share consolidation", None))
        elif m is not None and abs(m) >= MARKET_MOVE and (m > 0) == (e.ratio > 1):
            out.append((f"the whole market moved {100 * m:+.0f}% that day", "market-wide", None))
        elif len(same) >= 2:
            out.append((f"{len(same)} others in its industry ({r.industry[r.cik[e.symbol]][1]}) jumped the same day: "
                        f"{', '.join(same[:4])}", "industry-wide", None))
        elif e.idle_days > 20:
            out.append((f"first trade after {e.idle_days} days without one", "trading resumed", None))
        elif e.history < 20:
            out.append(("within its first 20 trading days", "newly listed", None))
        elif f:
            out.append((f"no reason found; followed within two working days by: {f[0]}", "not found", f[1]))
        else:
            out.append(("no filing or market event found", "not found", None))
    j = j.reset_index(drop=True).copy()
    j[["reason", "reason_kind", "reason_link"]] = pd.DataFrame(out, index=j.index)
    return j


def placebo(j: pd.DataFrame, root: Path, lines: dict[str, list[str]] | None = None, shift: int = 45) -> pd.DataFrame:
    """Share of real jumps (of companies that file with the SEC) with a filing in each window, against the same
    companies 45 trading days before and after: what chance alone would give."""
    e = j[j["verdict"] == "real"]
    r = Reasons(root, set(e["symbol"]), lines)
    e = e[[s in r.cik and r.cik[s] in r.filings and len(r.filings[r.cik[s]][0]) > 0 for s in e["symbol"]]]
    rows = []
    for x in e.itertuples(index=False):
        t = r.filings[r.cik[x.symbol]][0]
        for back in (0, -shift, shift):
            a, b = (pd.Timestamp(d) + pd.offsets.BDay(back) for d in (x.prev_date, x.date))
            if str(a.date()) > t[0][:10] and str(b.date()) < t[-1][:10]:
                f = r.filing(x.symbol, str(a.date()), str(b.date()), everything=True)
                rows.append({"day": "jump" if back == 0 else "chance", "window": f[2] if f else "none",
                             "topic": f[0].split(":")[0] if f else ""})
    return pd.DataFrame(rows)
