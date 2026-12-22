"""A static, self-contained copy of the viewer's Project page, for people without the app (mentors): the same facts as
GET /api/project (country_data/app/project.py), frozen when it was made, published at jayeshluthra.com/project/.

No script, no data files and no local paths: only counts, scores, statuses and the hand-kept text of
config/project.toml. The page asks search engines not to index it; it is meant to be shared by link.
"""
from __future__ import annotations

from datetime import datetime
from html import escape as E

from country_data.newsletter.i18n import indian_grouping
from country_data.newsletter.render import csp_meta

FLOW = [("Public sources", "Central banks, statistics offices, exchanges and regulators, each with its licence recorded."),
        ("Database", "Country series, company prices and company reports, refreshed every morning and checked."),
        ("Viewer", "Countries, companies, comparisons and a world map, read straight from the database."),
        ("Resurrection AI", "Answers questions by choosing the right lookup; code writes every figure, so none is invented."),
        ("Nishkarsh", "The weekly newsletter: licence-cleared figures only, published at jayeshluthra.com.")]

CSS = """
:root{--bg:#f7f5f1;--surface:#fff;--surface-2:#f0ece5;--ink:#1c1a17;--muted:#6b655e;--line:#e4ded5;--brand:#1f4d3f}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font-family:Inter,-apple-system,BlinkMacSystemFont,'Helvetica Neue',Arial,sans-serif;-webkit-font-smoothing:antialiased}
.top{border-bottom:1px solid var(--line);background:var(--surface);padding:14px 24px;font-family:Fraunces,Georgia,'Times New Roman',serif;font-size:19px}
.top span{font-family:Inter,-apple-system,BlinkMacSystemFont,'Helvetica Neue',Arial,sans-serif;font-size:13px;color:var(--muted);margin-left:10px}
main{max-width:1180px;margin:0 auto;padding:20px 16px 48px;display:grid;gap:16px}
.card{background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:22px}
h1,h2{font-family:Fraunces,Georgia,'Times New Roman',serif;font-weight:500;margin:0}
h1{font-size:28px}h2{font-size:21px}
.note{color:var(--muted);font-size:13.5px;margin:6px 0 0;line-height:1.5}
.lede{font-size:16px;line-height:1.6;max-width:62rem;margin:10px 0 0}
.flow{list-style:none;padding:0;margin:20px 0 0;display:flex;flex-wrap:wrap;gap:8px;align-items:stretch}
.flow li{display:flex;gap:8px;align-items:center}
.box{width:196px;background:var(--surface-2);border:1px solid var(--line);border-radius:8px;padding:12px;align-self:stretch}
.box b{font-size:14px}.box p{margin:4px 0 0;font-size:12.5px;line-height:1.45;color:var(--muted)}
.arrow{color:var(--muted)}
.grid2{display:grid;gap:16px}
@media(min-width:1000px){.grid2{grid-template-columns:1fr 1fr}}
.figs{display:grid;grid-template-columns:repeat(3,1fr);gap:16px;margin-top:14px}
.figs.two{grid-template-columns:1fr 1fr;border-top:1px solid var(--line);padding-top:12px}
.fig b{display:block;font-family:Fraunces,Georgia,'Times New Roman',serif;font-weight:500;font-size:24px;font-variant-numeric:tabular-nums}
.fig span{font-size:12.5px;color:var(--muted)}
dl{display:grid;grid-template-columns:auto 1fr;gap:8px 16px;margin:14px 0 0;font-size:14px}
dt{color:var(--muted)}dd{margin:0}
table{width:100%;border-collapse:collapse;font-size:13.5px;font-variant-numeric:tabular-nums;margin-top:14px}
th{font-weight:400;font-size:12px;color:var(--muted);text-align:right;border-bottom:1px solid var(--line);padding:4px 0}
td{text-align:right;border-bottom:1px solid var(--line);padding:6px 0}
th:first-child,td:first-child{text-align:left}
td.t{font-weight:600}
a{color:var(--brand)}
.subject{font-family:Fraunces,Georgia,'Times New Roman',serif;font-size:18px;margin:4px 0}
ol.dec{list-style:none;padding:0;margin:14px 0 0;display:grid;gap:12px}
@media(min-width:800px){ol.dec{grid-template-columns:1fr 1fr}}
ol.dec li{background:var(--surface-2);border-radius:8px;padding:12px;font-size:14px}
ol.dec p{margin:4px 0 0;font-size:13px;line-height:1.45;color:var(--muted)}
ul.rep{list-style:none;padding:0;margin:14px 0 0;display:grid;gap:6px;font-size:14px}
ul.rep li{display:flex;justify-content:space-between;gap:12px}ul.rep span{color:var(--muted);white-space:nowrap}
footer{max-width:1180px;margin:0 auto;padding:0 16px 32px;font-size:12.5px;color:var(--muted)}
@media(max-width:640px){.figs{grid-template-columns:1fr 1fr}.box{width:100%}.arrow{display:none}}
"""


def _n(x) -> str:
    return "–" if x is None else indian_grouping(str(int(x)))


def _pct(x, d: int = 1) -> str:
    return "–" if x is None else f"{x * 100:.{d}f}%"


def _day(s) -> str:
    if not s:
        return "–"
    try:
        d = datetime.fromisoformat(str(s))
    except ValueError:
        return E(str(s))
    return f"{d.day} {d:%b %Y}"


def _fig(value: str, label: str) -> str:
    return f'<div class="fig"><b>{E(value)}</b><span>{E(label)}</span></div>'


def html(o: dict) -> str:
    db, rf, m, nl, code = o["database"], o["refresh"], o["model"], o["newsletter"], o["code"]
    flow = "".join(f'<li><div class="box"><b>{i}. {E(t)}</b><p>{E(b)}</p></div>'
                   + ('<span class="arrow" aria-hidden="true">→</span>' if i < len(FLOW) else "") + "</li>"
                   for i, (t, b) in enumerate(FLOW, 1))
    database = (f'<section class="card"><h2>The database</h2><p class="note">Counted {_day(db["as_of"])}. '
                f'Stored on the owner&rsquo;s Mac; the data itself is not published.</p><div class="figs">'
                + _fig(_n(db["series"]), f"country series, {_n(db['economies'])} economies")
                + _fig(_n(db["values"]), f"values, back to {(db.get('first_date') or '–')[:4]}")
                + _fig(_n(db["companies"]), f"companies in {_n(db['markets'])} stock markets")
                + _fig(_n(db["price_rows"]), "daily company prices")
                + _fig(_n(db["report_facts"]), "figures from US company reports")
                + _fig(_n(db["earnings_texts"]), "US earnings-release texts")
                + '</div><div class="figs two">'
                + _fig(_pct(db["coverage"]), "of what a macro fund needs is here (coverage)")
                + _fig(_pct(db["quality"]), "of quality checks passed") + "</div></section>")
    gate = {"ok": "everything stored as expected", "fail": "some groups not updated"}.get(rf.get("gate") or "", "–")
    fresh = (f'<section class="card"><h2>Keeping it fresh</h2><p class="note">A scheduler on the owner&rsquo;s Mac '
             f'refreshes the data while the Mac is awake and plugged in.</p><dl>'
             f'<dt>Daily refresh</dt><dd>every morning from 06:00 &middot; last {_day(rf["last_daily"])}</dd>'
             f'<dt>Weekly refresh</dt><dd>Sundays from 07:00 (company prices and builds) &middot; last '
             f'{_day(rf["last_weekly"])}</dd><dt>Last check</dt><dd>{E(gate)}</dd></dl></section>')
    rows = []
    for s in dict.fromkeys(x["set"] for x in m["scores"]):
        t = [x for x in m["scores"] if x["set"] == s and x["trained"]]
        u = [x for x in m["scores"] if x["set"] == s and not x["trained"]]
        t = max(t, key=lambda x: x["full"] or 0) if t else None
        u = max(u, key=lambda x: x["full"] or 0) if u else None
        rows.append(f'<tr><td>{E(s)}</td><td class="t">{_pct(t and t["full"], 0)}</td>'
                    f'<td>{_pct(u and u["full"], 0)}</td><td>{_pct(t and t["tool"], 0)}</td></tr>')
    model = (f'<section class="card"><h2>{E(m["name"])}</h2><p class="note">A small model ({E(m.get("base") or "–")}) '
             f'trained on the owner&rsquo;s Mac, finished {_day(m["trained_at"])}: {_n(m["examples"])} example '
             f'questions, {_n(m["steps"])} training steps. It only chooses which lookup to run; code writes the answer and '
             f'every figure. It runs on that Mac, beside the viewer.</p>'
             + ('<table><thead><tr><th>Test</th><th>Fully right, trained</th><th>Before training</th>'
                '<th>Right lookup</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table>" if rows else "")
             + '<p class="note">&ldquo;Fully right&rdquo; means the right lookup with every detail right. &ldquo;Before '
             'training&rdquo; is the same model&rsquo;s best score with instructions and examples instead of training. '
             'New wordings are its weak spot.</p></section>')
    lt = nl.get("latest")
    latest = (f'<p class="note">Latest issue, No. {lt["number"]} &middot; {_day(lt["date"])}</p>'
              f'<p class="subject">{E(lt["subject"])}</p>'
              + (f'<a href="{E(lt["url"])}">Read it on jayeshluthra.com</a>' if lt.get("url") else "")
              if lt else '<p class="note">No issue yet.</p>')
    web = nl.get("web") or ""
    archive = f'<a href="{E(web)}/">{E(web.replace("https://", ""))}</a>' if web else "–"
    news = (f'<section class="card"><h2>{E(nl.get("name") or "Nishkarsh")}</h2><p class="note">A weekly newsletter for '
            f'Indian investors about the world economy, built from licence-cleared figures only.</p>{latest}<dl>'
            f'<dt>Archive</dt><dd>{archive}</dd>'
            f'<dt>Weekly job</dt><dd>{"switched on" if nl.get("weekly_job_on") else "built, not switched on yet"}</dd>'
            f'<dt>Emails to readers</dt><dd>from {_day(nl.get("go_live"))}, once sign-ups are set up</dd>'
            f'<dt>Languages</dt><dd>{E(", ".join(nl.get("languages") or []))} (others ready in code, waiting for '
            f'reviewers)</dd></dl></section>')
    decisions = "".join(f'<li><b>{i}. {E(d["title"])}</b><p>{E(d["detail"])}</p></li>'
                        for i, d in enumerate(o.get("decisions", []), 1))
    reports = "".join(f'<li>{E(r["title"])}<span>{_day(r["updated"])}</span></li>' for r in o.get("reports", []))
    where = ('<section class="card"><h2>Where things live</h2><dl>'
             '<dt>Code</dt><dd><a href="https://github.com/j-s-l-7/dissertation">github.com/j-s-l-7/dissertation</a>'
             f' &middot; last change {_day(code.get("committed"))}</dd>'
             '<dt>Website</dt><dd><a href="https://github.com/j-s-l-7/Jayesh-Luthra">github.com/j-s-l-7/Jayesh-Luthra</a>'
             ' &rarr; jayeshluthra.com</dd>'
             '<dt>Data</dt><dd>on the owner&rsquo;s Mac (hundreds of GB; never uploaded)</dd>'
             '<dt>Guides</dt><dd><a href="https://github.com/j-s-l-7/dissertation/blob/main/README.md">README</a> '
             '(plain-language guide) &middot; <a href="https://github.com/j-s-l-7/dissertation/blob/main/docs/CODEMAP.md">'
             'code map</a></dd></dl></section>')
    body = (f'<section class="card"><h1>The project</h1><p class="lede">{E(o.get("summary") or "")}</p>'
            f'<ol class="flow" aria-label="How the parts connect">{flow}</ol></section>'
            f'<div class="grid2">{database}{fresh}{model}{news}</div>'
            + (f'<section class="card"><h2>Open decisions</h2><p class="note">What the owner decides next; nothing '
               f'below starts without that.</p><ol class="dec">{decisions}</ol></section>' if decisions else "")
            + f'<div class="grid2">'
            + (f'<section class="card"><h2>Research reports</h2><p class="note">Written for the decisions above.</p>'
               f'<ul class="rep">{reports}</ul></section>' if reports else "")
            + f'{where}</div>')
    made = _day(o.get("as_of"))
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'{csp_meta([CSS])}<meta name="robots" content="noindex">'
            '<title>The project · Country data, Resurrection AI and Nishkarsh</title>'
            '<meta name="description" content="A research database of the world\'s economies and stock markets, a local '
            'assistant and a weekly newsletter: the project at a glance.">'
            f'<style>{CSS}</style></head><body><div class="top">Country data<span>the project at a glance &middot; '
            f'figures as of {made}</span></div><main>{body}</main>'
            '<footer>A snapshot of the project page in the owner&rsquo;s viewer app, made '
            f'{made}. Pages describe the data; nothing here is investment advice.</footer></body></html>')
