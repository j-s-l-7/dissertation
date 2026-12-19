"""The web edition's site: the nishkarsh/ folder of the owner's site repository (Jayesh-Luthra), whose own GitHub Pages
workflow publishes index.html and that folder at jayeshluthra.com (the first issue went up by hand on 19 Dec 2026).
`site` below is that folder.

publish() copies one issue's web page and chart images (the email's images point at them) into <site>/<date>/, records
the issue in issues.json and rewrites the archive page (index.html, latest issue first), the Atom feed (feed.xml) and
the sitemap. An issue folder that already exists is never touched, so every issue's URL and content stay as sent.
Only the web edition goes up: not edition.json (row-level data) and not the email files.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from html import escape as E
from pathlib import Path
from xml.sax.saxutils import escape as X

from country_data.newsletter.render import DEVA, SANS, SERIF, csp_meta

BOT = ("-c", "user.name=github-actions[bot]", "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com")

CSS = """
body{margin:0;background:#fafafa;color:#1d1d1f;-webkit-font-smoothing:antialiased}
.page{max-width:760px;margin:0 auto;background:#fff;padding:88px 64px 72px;font-family:SERIF}
.mast{text-align:center;margin:0 0 56px}
.label{font-family:SANS;font-size:11px;letter-spacing:.28em;text-transform:uppercase;color:#a1a1a6;font-weight:500;margin:0 0 14px}
h1{font-weight:300;font-size:60px;line-height:1.02;letter-spacing:-.02em;margin:0}
.hi{font-family:DEVA;font-size:24px;color:#86868b;margin:8px 0 0}
.dek{font-family:SANS;font-size:15px;color:#6e6e73;margin:20px 0 0}
.by{font-family:SANS;font-size:12px;color:#a1a1a6;margin:8px 0 0}
section{border-top:1px solid #f0f0f2;padding:40px 0 8px}
h2{font-weight:400;font-size:28px;line-height:1.25;margin:0 0 12px}
.lede{font-size:18px;line-height:1.65;margin:0 0 16px}
ul{list-style:none;padding:0;margin:0}
li{padding:12px 0;border-bottom:1px solid #e8e8ed;font-size:17px;line-height:1.5}
li .d{display:block;font-family:SANS;font-size:12px;color:#86868b}
a{color:inherit;text-decoration:none;border-bottom:1px solid #d2d2d7}
.more{font-family:SANS;font-size:14px}
footer{border-top:1px solid #f0f0f2;margin-top:48px;padding-top:24px;font-family:SANS;font-size:12px;line-height:1.6;color:#a1a1a6}
footer .name{font-family:SERIF;font-style:italic;font-size:15px;color:#86868b}
@media (max-width:640px){.page{padding:48px 22px 56px}h1{font-size:44px}}
""".replace("SERIF", SERIF).replace("SANS", SANS).replace("DEVA", DEVA)


def load(site: Path) -> list[dict]:
    p = site / "issues.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


def publish(issue: Path, site: Path, meta: dict, cfg: dict) -> bool:
    """Add one issue (meta: date, number, title, summary, url) to the site. False if it is already there."""
    dest = site / meta["date"]
    if dest.exists():
        return False
    dest.mkdir(parents=True)
    shutil.copy2(issue / "index.html", dest / "index.html")
    if (issue / "charts").is_dir():
        shutil.copytree(issue / "charts", dest / "charts")
    issues = sorted([i for i in load(site) if i["date"] != meta["date"]] + [meta], key=lambda i: i["date"], reverse=True)
    (site / "issues.json").write_text(json.dumps(issues, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    write_pages(site, issues, cfg)
    return True


def write_pages(site: Path, issues: list[dict], cfg: dict) -> None:
    base = cfg["web_base"].rstrip("/")
    (site / ".nojekyll").write_text("", encoding="utf-8")
    (site / "index.html").write_text(archive_page(issues, cfg), encoding="utf-8")
    entries = "".join(
        f"<entry><title>{X(i['title'])}</title><id>{X(i['url'])}</id><link href=\"{X(i['url'])}\"/>"
        f"<updated>{i['date']}T03:00:00Z</updated><summary>{X(i['summary'])}</summary></entry>" for i in issues)
    updated = issues[0]["date"] if issues else "1970-01-01"
    (site / "feed.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<feed xmlns="http://www.w3.org/2005/Atom">'
        f"<title>{X(cfg['name'])}</title><subtitle>{X(cfg['dek'])}</subtitle><id>{X(base)}/</id>"
        f'<link href="{X(base)}/"/><link rel="self" href="{X(base)}/feed.xml"/><updated>{updated}T03:00:00Z</updated>'
        f"<author><name>{X(cfg['author'])}</name></author>{entries}</feed>\n", encoding="utf-8")
    urls = "".join(f"<url><loc>{X(i['url'])}</loc><lastmod>{i['date']}</lastmod></url>" for i in issues)
    (site / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"<url><loc>{X(base)}/</loc><lastmod>{updated}</lastmod></url>{urls}</urlset>\n", encoding="utf-8")


def archive_page(issues: list[dict], cfg: dict) -> str:
    base = cfg["web_base"].rstrip("/")
    latest = ""
    if issues:
        i = issues[0]
        latest = (f'<section><p class="label">Latest &middot; No. {i["number"]}</p>'
                  f'<h2><a href="{E(i["date"])}/">{E(i["title"])}</a></h2><p class="lede">{E(i["summary"])}</p>'
                  f'<p class="more"><a href="{E(i["date"])}/">Read the issue &rarr;</a></p></section>')
    items = "".join(f'<li><a href="{E(i["date"])}/">{E(i["title"])}</a><span class="d">{E(i["summary"][:140])}'
                    f'{"&hellip;" if len(i["summary"]) > 140 else ""}</span></li>' for i in issues)
    subscribe = (f' &middot; <a href="{E(cfg["subscribe_url"])}">Subscribe free</a>'
                 if cfg.get("subscribe_url") else "")
    image = f'<meta property="og:image" content="{E(base)}/{E(issues[0]["date"])}/charts/lead.png">' if issues else ""
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">{csp_meta([CSS])}'
            f'<title>{E(cfg["name"])}</title><meta name="description" content="{E(cfg["dek"])}">'
            f'<link rel="canonical" href="{E(base)}/">'
            f'<link rel="alternate" type="application/atom+xml" title="{E(cfg["name"])}" href="{E(base)}/feed.xml">'
            f'<meta property="og:type" content="website"><meta property="og:title" content="{E(cfg["name"])}">'
            f'<meta property="og:description" content="{E(cfg["dek"])}"><meta property="og:url" content="{E(base)}/">'
            f'{image}<style>{CSS}</style></head><body><main class="page">'
            f'<header class="mast"><p class="label">Weekly</p><h1>{E(cfg["name"])}</h1>'
            f'<p class="hi">{E(cfg["name_hi"])}</p><p class="dek">{E(cfg["dek"])}</p>'
            f'<p class="by">By {E(cfg["author"])}{subscribe}</p></header>{latest}'
            f'<section><p class="label">All issues</p><ul>{items}</ul></section>'
            f'<footer><p>{E(cfg["disclaimer"])}</p><p><a href="feed.xml">Feed</a></p>'
            f'<p class="name">{E(cfg["name_note"])}</p></footer></main></body></html>')


def git(site: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(site), *args], check=True, capture_output=True, text=True)


def push(site: Path, day: str) -> bool:
    """Commit and push the site with a tag for the issue. False when there was nothing new to commit."""
    git(site, "add", "-A")
    if subprocess.run(["git", "-C", str(site), "diff", "--cached", "--quiet"]).returncode == 0:
        return False
    git(site, *BOT, "commit", "-m", f"Issue of {day}")
    git(site, *BOT, "tag", "-a", f"issue-{day}", "-m", f"Issue of {day}")    # annotated: --follow-tags pushes it
    git(site, "push", "--follow-tags", "origin", "HEAD")
    return True


def wait_live(url: str, timeout: int = 900, every: int = 20) -> bool:
    """Poll the issue's URL until GitHub Pages serves it (200) or `timeout` seconds pass."""
    end = time.monotonic() + timeout
    while True:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "nishkarsh-newsletter/0.1"})
            with urllib.request.urlopen(req, timeout=30) as r:
                if r.status == 200:
                    return True
        except (urllib.error.URLError, TimeoutError):
            pass
        if time.monotonic() > end:
            return False
        time.sleep(every)
