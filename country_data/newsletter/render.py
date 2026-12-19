"""Nishkarsh layouts: the short email (HTML and plain text) and the full web edition it links into.

The email is a short digest (Groww Digest's daily, the most-read Indian finance letter, runs about 900 words before
its disclaimer; this one is shorter on purpose): the week's one number with its chart, one line per group of
indicators, and from every section a link to the same section of the web edition, where the full tables, every chart
and the notes are. Sections run in order of
importance. The look follows the Research Agent brief and jayeshluthra.com: near-black ink on white, grey supporting
text, small letter-spaced labels, serif for reading, sans for labels and numbers. The email uses nested tables and
inline styles (what email clients keep); the web edition is an ordinary page with inline SVG charts.
"""
from __future__ import annotations

import base64
import hashlib
import re
from html import escape as E

from country_data.newsletter import charts
from country_data.newsletter.edition import Edition, Row

INK, INK2, SOFT, MUTED, FAINT, HAIR, RULE, LINE = (
    "#1d1d1f", "#424245", "#6e6e73", "#86868b", "#a1a1a6", "#e8e8ed", "#f0f0f2", "#d2d2d7")
SERIF = "'New York', Charter, Georgia, 'Times New Roman', serif"
SANS = "-apple-system, BlinkMacSystemFont, 'Helvetica Neue', Arial, sans-serif"
DEVA = "'Kohinoor Devanagari', 'Noto Sans Devanagari', 'Devanagari Sangam MN', 'Nirmala UI', Mangal, sans-serif"
WIDTH, PAD = 600, 44                                   # email column and its side padding; charts fill the rest
CHART_W, CHART_H = WIDTH - 2 * PAD, 236
WORDS_PER_MINUTE = 220

LABEL = f"font-family:{SANS};font-size:11px;letter-spacing:0.28em;text-transform:uppercase;color:{FAINT};font-weight:500"
BODY = f"font-family:{SERIF};font-size:16px;line-height:1.6;color:{INK}"
LINK = f"font-family:{SANS};font-size:13px;color:{INK};text-decoration:none;border-bottom:1px solid {LINE}"
FOOT = f"margin:0 0 12px 0;font-family:{SANS};font-size:12px;line-height:1.6;color:{FAINT}"


NOBREAK = re.compile("(\\S+)\u00a0(\\S+)")


def H(text: str, web: bool = False) -> str:
    """Escaped text in which a number and its unit (joined by U+00A0 in the edition) never break apart: a no-wrap
    span around an ordinary space, because some serif fonts draw U+00A0 wider than a space."""
    span = '<span class="nw">' if web else '<span style="white-space:nowrap">'
    return NOBREAK.sub(lambda m: f"{span}{m.group(1)} {m.group(2)}</span>", E(text))


def plain(text: str) -> str:
    return text.replace("\u00a0", " ")


def _sha(text: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode() + "'"


def csp_meta(styles: list[str], scripts: list[str] = ()) -> str:
    """A Content-Security-Policy for a static page (GitHub Pages cannot send headers): only the page's own inline style
    and script blocks run, named by hash; images only from the site itself; nothing else is loaded."""
    policy = ["default-src 'none'", "img-src 'self' data:", "style-src " + " ".join(_sha(x) for x in styles)]
    if scripts:
        policy.append("script-src " + " ".join(_sha(x) for x in scripts))
    policy += ["base-uri 'none'", "form-action 'none'"]
    return f'<meta http-equiv="Content-Security-Policy" content="{"; ".join(policy)}">'


class Links:
    """Where links and images point: the published web edition (`base`), or the local files for a preview."""

    def __init__(self, ed: Edition, base: str | None):
        self.base = base.rstrip("/") if base else ""
        self.root = f"{self.base}/{ed.day.isoformat()}/" if base else ""

    def page(self, anchor: str = "") -> str:
        return (self.root or "index.html") + (f"#{anchor}" if anchor else "")

    def image(self, name: str) -> str:
        return f"{self.root}charts/{name}.png"


def all_charts(ed: Edition) -> list[tuple[str, dict]]:
    """(file name, chart) for every chart in the edition, the lead's first."""
    out = [("lead", ed.lead_chart)] if ed.lead_chart else []
    for s in ed.sections:
        out += [(f"{s['id']}-{i}", c) for i, c in enumerate(s["charts"], 1)]
    return out


def email_charts(ed: Edition, drawn: set[str] | None = None) -> dict[str, str]:
    """Section id -> chart file name for the charts the email carries: the lead's and one more. With `drawn`, only
    charts whose image was made (a chart without one is left out; its section still links to the web edition)."""
    out = {}
    for name, c in all_charts(ed):
        if drawn is not None and name not in drawn:
            continue
        if c["section"] == "lead" or (c.get("email") and len(out) < 2 and c["section"] not in out):
            out[c["section"]] = name
    return out


def _credit(c: dict, L) -> str:
    rows = [ln["row"] for ln in c["lines"]]
    pubs = L.t("credit.sep").join(dict.fromkeys(p for r in rows for p in r.publishers))
    return L.t("chart.credit", pubs=pubs, date=L.dmy_short(max(r.asof for r in rows)))


def _alt(c: dict, L) -> str:
    latest = L.t("chart.alt_sep").join(L.t("chart.alt_item", name=ln["name"], level=ln["row"].level) if ln["name"]
                                       else ln["row"].level for ln in c["lines"])
    return L.t("chart.alt", title=c["title"], subtitle=c.get("subtitle", ""), latest=latest)


def _hero(r: Row) -> str:
    return r.delta if r.delta and not r.unchanged else r.level


def _week_to(r: Row, L) -> str:
    return L.t("lead.week_to", date=L.dm_short(r.asof)) if r.weekly else L.my(r.asof)


def _term_line(t: dict, L) -> str:
    r = t["row"]
    pubs = L.t("credit.sep").join(r.publishers)
    if r.weekly:
        return L.t("term.line_day", label=r.label, level=r.level, date=L.dm_short(r.asof), pubs=pubs)
    return L.t("term.line_month", label=r.label, level=r.level, month=L.month(r.asof), pubs=pubs)


# ---------------------------------------------------------------------------------------------- plain text

def text(ed: Edition, links: Links, read_minutes: int | None = None) -> str:
    """The plain-text letter. `read_minutes` fixes the reading time (other languages use the English figure)."""
    c, L = ed.cfg, ed.lang
    body = []
    if ed.notes.get("opening"):
        body += [ed.notes["opening"], ""]
    body.append(f"{1:02d}  {L.t('section.lead').upper()}")
    if ed.lead:
        body.append(L.t("text.hero", hero=_hero(ed.lead), label=ed.lead.label, when=_week_to(ed.lead, L)))
    body += [ed.lead_text, L.t("text.full_story", url=links.page("lead")), ""]
    for n, s in enumerate(ed.sections, 2):
        body.append(f"{n:02d}  {s['title'].upper()}")
        body += [L.t("text.bullet", text=t, credit=credit) for t, credit in s["email_bullets"]]
        body += [L.t("text.more", more=s["more"], url=links.page(s["id"])), ""]
    if ed.term:
        body += [f"{len(ed.sections) + 2:02d}  {L.t('section.term').upper()}", ed.term["term"], ed.term["text"],
                 _term_line(ed.term, L), ""]
    body += ["· · ·", c["method"], L.t("text.data", pubs=L.t("credit.sep").join(ed.publishers)), c["disclaimer"],
             L.t("text.web", url=links.page()), "", c["name_note"]]
    words = word_count("\n".join(body))
    m = read_minutes if read_minutes is not None else minutes(words)
    head = [L.t("text.mast", name=c["name"].upper(), name_hi=c["name_hi"], number=L.n(str(ed.number)),
                date=L.dmy(ed.week_end)),
            c["dek"], L.t("text.by", author=c["author"], minutes=L.n(str(m))), L.t("text.web", url=links.page()), ""]
    return plain("\n".join(head + body)) + "\n"


def word_count(text: str) -> int:
    return len(re.findall(r"\S+", re.sub(r"https?://\S+|index\.html\S*", " ", text)))


def minutes(words: int) -> int:
    return max(1, round(words / WORDS_PER_MINUTE))


# ---------------------------------------------------------------------------------------------- email

def email_html(ed: Edition, links: Links, read_minutes: int, drawn: set[str] | None = None, kit: bool = False) -> str:
    """The letter. With kit=True its footer carries Kit's {{ unsubscribe_url }} and {{ address }}, which Kit fills in
    for each reader (and requires in every broadcast)."""
    c, L = ed.cfg, ed.lang
    pics = email_charts(ed, drawn)
    rows = [_e_mast(ed, links, read_minutes)]
    if ed.notes.get("opening"):
        rows.append(_e_block(f'<p style="margin:0;{BODY};font-size:17px;font-style:italic">'
                             f'{E(ed.notes["opening"])}</p>', first=True))
    rows.append(_e_lead(ed, links, pics.get("lead")))
    for n, s in enumerate(ed.sections, 2):
        rows.append(_e_section(n, s, links, pics.get(s["id"]), s["charts"][0] if pics.get(s["id"]) else None, L))
    if ed.term:
        t = ed.term
        rows.append(_e_block(
            f'<p style="margin:0 0 16px 0;{LABEL}"><span style="color:{INK}">{len(ed.sections) + 2:02d}</span>'
            f' &middot; {E(L.t("section.term"))}</p>'
            f'<p style="margin:0 0 8px 0;font-family:{SERIF};font-size:21px;line-height:1.3;color:{INK}">{E(t["term"])}</p>'
            f'<p style="margin:0;{BODY}">{E(t["text"])}</p>'
            f'<p style="margin:12px 0 0 0;font-family:{SANS};font-size:13px;line-height:1.5;color:{SOFT}">'
            f'{H(_term_line(t, L))}</p>'))
    rows.append(
        f'<tr><td style="padding:28px 0 0 0;border-top:1px solid {RULE}">'
        f'<p style="margin:0 0 22px 0;text-align:center;font-family:{SERIF};font-size:16px;letter-spacing:0.5em;'
        f'color:{FAINT}">&middot;&middot;&middot;</p>'
        f'<p style="{FOOT}">{E(c["method"])}</p>'
        f'<p style="{FOOT}">{L.h("text.data", pubs=L.t("credit.sep").join(ed.publishers))}</p>'
        f'<p style="{FOOT}">{E(c["disclaimer"])}</p>'
        f'<p style="{FOOT}"><a href="{E(links.page())}" style="color:{FAINT};text-decoration:underline">'
        f'{L.h("email.web")}</a>{_unsubscribe(c, kit, L)}</p>'
        + (f'<p style="{FOOT}">{{{{ address }}}}</p>' if kit else "") +
        f'<p style="margin:18px 0 0 0;font-family:{SERIF};font-size:14px;line-height:1.6;font-style:italic;'
        f'color:{MUTED}">{E(c["name_note"])}</p></td></tr>')
    title = L.t("title", name=c["name"], number=L.n(str(ed.number)), date=L.dmy(ed.week_end))
    preheader = ed.lead_text[:140]
    return (f'<!doctype html><html lang="{L.code}"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{E(title)}</title>'
            '<style>@media only screen and (max-width:520px){.nk-pad{padding:36px 20px 32px 20px!important}'
            '.nk-hero{font-size:44px!important}.nk-h1{font-size:38px!important}}</style></head>'
            f'<body style="margin:0;padding:0;background:#fafafa">'
            f'<div style="display:none;max-height:0;overflow:hidden;opacity:0">{E(preheader)}</div>'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#fafafa">'
            f'<tr><td align="center" style="padding:24px 10px">'
            f'<table role="presentation" width="{WIDTH}" cellpadding="0" cellspacing="0" border="0" '
            f'style="width:100%;max-width:{WIDTH}px;background:#ffffff">'
            f'<tr><td class="nk-pad" style="padding:56px {PAD}px 48px {PAD}px">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">'
            + "".join(rows) +
            '</table></td></tr></table></td></tr></table></body></html>')


def _unsubscribe(c: dict, kit: bool, L) -> str:
    url = "{{ unsubscribe_url }}" if kit else c.get("unsubscribe_url")
    return (f' &middot; <a href="{E(url)}" style="color:{FAINT};text-decoration:underline">{L.h("email.unsubscribe")}</a>'
            if url else "")


def _e_block(inner: str, first: bool = False) -> str:
    border = "" if first else f"border-top:1px solid {RULE};"
    return f'<tr><td style="padding:32px 0 36px 0;{border}">{inner}</td></tr>'


def _e_mast(ed: Edition, links: Links, read_minutes: int) -> str:
    c, L = ed.cfg, ed.lang
    return (f'<tr><td align="center" style="padding:0 0 40px 0">'
            f'<p style="margin:0 0 18px 0;{LABEL}">{L.h("mast.label", number=L.n(str(ed.number)), date=L.dmy(ed.week_end))}</p>'
            f'<h1 class="nk-h1" style="margin:0;font-family:{SERIF};font-size:46px;line-height:1.05;font-weight:300;'
            f'letter-spacing:-0.02em;color:{INK}">{E(c["name"])}</h1>'
            f'<p style="margin:6px 0 0 0;font-family:{DEVA};font-size:20px;line-height:1.4;color:{MUTED}">'
            f'{E(c["name_hi"])}</p>'
            f'<p style="margin:18px 0 0 0;font-family:{SANS};font-size:14px;line-height:1.5;color:{SOFT}">'
            f'{E(c["dek"])}</p>'
            f'<p style="margin:8px 0 0 0;font-family:{SANS};font-size:12px;color:{FAINT}">'
            f'{L.h("email.by", author=c["author"], minutes=L.n(str(read_minutes)))}<a href="{E(links.page())}" '
            f'style="color:{FAINT};text-decoration:underline">{L.h("email.read_web")}</a></p></td></tr>')


def _e_chart(c: dict, src: str, L) -> str:
    return (f'<p style="margin:26px 0 2px 0;font-family:{SERIF};font-size:16px;line-height:1.4;color:{INK}">'
            f'{E(c["title"])}</p>'
            f'<p style="margin:0 0 10px 0;font-family:{SANS};font-size:12px;line-height:1.5;color:{SOFT}">'
            f'{E(c.get("subtitle", ""))}</p>'
            f'<img src="{E(src)}" width="{CHART_W}" alt="{E(_alt(c, L))}" '
            f'style="display:block;width:100%;max-width:{CHART_W}px;height:auto;border:0">'
            f'<p style="margin:6px 0 0 0;font-family:{SERIF};font-size:13px;font-style:italic;color:{MUTED};'
            f'text-align:right">&mdash; {E(_credit(c, L))}</p>')


def _e_lead(ed: Edition, links: Links, pic: str | None) -> str:
    L = ed.lang
    inner = (f'<p style="margin:0 0 18px 0;{LABEL}"><span style="color:{INK}">01</span> &middot; '
             f'{E(L.t("section.lead"))}</p>')
    if ed.lead:
        inner += (f'<p class="nk-hero" style="margin:0;font-family:{SERIF};font-size:54px;line-height:1;font-weight:300;'
                  f'letter-spacing:-0.02em;color:{INK}">{H(_hero(ed.lead))}</p>'
                  f'<p style="margin:10px 0 18px 0;font-family:{SANS};font-size:13px;line-height:1.5;color:{MUTED}">'
                  f'{E(ed.lead.label)} &middot; {E(_week_to(ed.lead, L))}</p>')
    inner += f'<p style="margin:0;{BODY};font-size:17px;line-height:1.65">{H(ed.lead_text)}</p>'
    if pic and ed.lead_chart:
        inner += _e_chart(ed.lead_chart, links.image(pic), L)
    inner += f'<p style="margin:18px 0 0 0"><a href="{E(links.page("lead"))}" style="{LINK}">{L.h("email.full_story")}</a></p>'
    return _e_block(inner, first=not ed.notes.get("opening"))


def _e_section(n: int, s: dict, links: Links, pic: str | None, chart: dict | None, L) -> str:
    items = "".join(
        f'<tr><td valign="top" style="width:16px;padding:0 0 12px 0;{BODY};color:{FAINT}">&bull;</td>'
        f'<td valign="top" style="padding:0 0 12px 0;{BODY}">{H(t)}'
        f'<div style="padding-top:2px;font-family:{SANS};font-size:11px;line-height:1.5;color:{FAINT}">{E(credit)}</div></td></tr>'
        for t, credit in s["email_bullets"])
    inner = (f'<p style="margin:0 0 16px 0;{LABEL}"><span style="color:{INK}">{n:02d}</span> &middot; {E(s["title"])}</p>'
             f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{items}</table>')
    if pic and chart:
        inner += _e_chart(chart, links.image(pic), L)
    inner += (f'<p style="margin:10px 0 0 16px"><a href="{E(links.page(s["id"]))}" style="{LINK}">'
              f'{E(s["more"])} &rarr;</a></p>')
    return _e_block(inner)


# ---------------------------------------------------------------------------------------------- web edition

WEB_CSS = """
:root{--ink:#1d1d1f;--ink2:#424245;--soft:#6e6e73;--muted:#86868b;--faint:#a1a1a6;--hair:#e8e8ed;--rule:#f0f0f2;--line:#d2d2d7}
*{box-sizing:border-box}
body{margin:0;background:#fafafa;color:var(--ink);-webkit-font-smoothing:antialiased;-moz-osx-font-smoothing:grayscale}
.page{max-width:760px;margin:0 auto;background:#fff;padding:88px 64px 72px;font-family:SERIF}
.sans{font-family:SANS}
.mast{text-align:center;margin:0 0 64px}
.label{font-family:SANS;font-size:11px;letter-spacing:.28em;text-transform:uppercase;color:var(--faint);font-weight:500;margin:0 0 16px}
.label .n{color:var(--ink)}
.mast h1{font-weight:300;font-size:60px;line-height:1.02;letter-spacing:-.02em;margin:0}
.mast .hi{font-family:DEVA;font-size:24px;color:var(--muted);margin:8px 0 0}
.mast .dek{font-family:SANS;font-size:15px;color:var(--soft);margin:20px 0 0}
.mast .by{font-family:SANS;font-size:12px;color:var(--faint);margin:8px 0 0}
.note{font-size:19px;line-height:1.65;font-style:italic;margin:0 0 8px}
section{border-top:1px solid var(--rule);padding:44px 0 8px;scroll-margin-top:16px}
.hero{font-size:68px;font-weight:300;line-height:1;letter-spacing:-.02em;margin:0}
.hero-cap{font-family:SANS;font-size:13px;color:var(--muted);margin:10px 0 20px}
.lede{font-size:19px;line-height:1.65;margin:0}
.blurb{font-family:SANS;font-size:14px;line-height:1.55;color:var(--soft);margin:-4px 0 20px}
ul.b{list-style:none;padding:0;margin:0}
ul.b li{position:relative;padding-left:18px;font-size:17px;line-height:1.65;margin:0 0 12px}
ul.b li::before{content:"\\2022";position:absolute;left:0;color:var(--faint)}
.credit{font-family:SANS;font-size:12px;color:var(--faint)}
.nw{white-space:nowrap}
figure{margin:32px 0 8px}
figcaption .t{font-size:18px;line-height:1.35;margin:0}
figcaption .s{font-family:SANS;font-size:13px;line-height:1.5;color:var(--soft);margin:4px 0 12px}
.chart{position:relative}
.chart svg{display:block;width:100%;height:auto;touch-action:pan-y}
.tip{position:absolute;top:8px;display:none;pointer-events:none;background:#fff;border:1px solid var(--hair);border-radius:6px;padding:6px 9px;font-family:SANS;font-size:12px;line-height:1.5;color:var(--ink2);box-shadow:0 2px 10px rgba(0,0,0,.06);white-space:nowrap}
.tip .when{color:var(--muted)}
.src{font-style:italic;font-size:14px;color:var(--muted);text-align:right;margin:6px 0 0}
.scroll{overflow-x:auto;margin:28px 0 0}
table.data{width:100%;border-collapse:collapse;font-family:SANS;font-size:13px;font-variant-numeric:tabular-nums}
table.data th{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted);font-weight:500;text-align:right;padding:0 0 8px 14px;border-bottom:1px solid var(--hair);white-space:nowrap}
table.data td{text-align:right;padding:9px 0 9px 14px;border-bottom:1px solid var(--hair);color:var(--ink2);white-space:nowrap}
table.data th:first-child,table.data td:first-child{text-align:left;padding-left:0;white-space:normal}
table.data td:first-child{color:var(--ink);min-width:180px}
table.data td .pub{display:block;font-size:11px;color:var(--faint)}
.term{font-size:24px;margin:0 0 8px}
.small{font-family:SANS;font-size:13px;line-height:1.6;color:var(--soft)}
.data-note p,.data-note li{font-family:SANS;font-size:13px;line-height:1.6;color:var(--soft)}
.data-note h3{font-family:SANS;font-size:11px;letter-spacing:.2em;text-transform:uppercase;color:var(--muted);font-weight:500;margin:24px 0 8px}
.data-note ul{padding-left:18px;margin:0}
footer{border-top:1px solid var(--rule);margin-top:48px;padding-top:28px;font-family:SANS;font-size:12px;line-height:1.6;color:var(--faint)}
footer .dots{text-align:center;font-family:SERIF;letter-spacing:.5em;font-size:16px;margin:0 0 20px}
footer .name{font-family:SERIF;font-style:italic;font-size:15px;color:var(--muted);margin-top:20px}
a{color:inherit;text-decoration:none;border-bottom:1px solid var(--line)}
@media (max-width:640px){.page{padding:48px 22px 56px}.mast h1{font-size:44px}.hero{font-size:52px}ul.b li{font-size:16px}}
""".replace("SERIF", SERIF).replace("SANS", SANS).replace("DEVA", DEVA)
WEB_CSS += "".join(f".k{i}{{color:{c}}}" for i, c in enumerate(charts.PALETTE)) + "\n"   # the readout's line keys

HOVER_JS = """
(function(){
  function day(t){return new Date(t*864e5).toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'})}
  function find(a,t){var lo=0,hi=a.length-1,k=-1;while(lo<=hi){var m=(lo+hi)>>1;if(a[m]<=t){k=m;lo=m+1}else{hi=m-1}}return k}
  document.querySelectorAll('.chart').forEach(function(box){
    var svg=box.querySelector('svg'),f=JSON.parse(box.querySelector('script').textContent),tip=box.querySelector('.tip'),
        xh=svg.querySelector('.xh'),dots=svg.querySelectorAll('.hd');
    function hide(){tip.style.display='none';xh.setAttribute('visibility','hidden');dots.forEach(function(d){d.setAttribute('visibility','hidden')})}
    svg.addEventListener('pointerleave',hide);
    svg.addEventListener('pointermove',function(e){
      var r=svg.getBoundingClientRect(),k=f.w/r.width,x=(e.clientX-r.left)*k;
      if(x<f.x0||x>f.x1){hide();return}
      var t=f.t0+(x-f.x0)/(f.x1-f.x0)*(f.t1-f.t0),out='',when=null;
      f.lines.forEach(function(l,i){
        var j=find(l.t,t);if(j<0){dots[i].setAttribute('visibility','hidden');return}
        dots[i].setAttribute('cx',f.x0+(l.t[j]-f.t0)/(f.t1-f.t0)*(f.x1-f.x0));
        dots[i].setAttribute('cy',f.y0+(f.v1-l.v[j])/(f.v1-f.v0)*(f.y1-f.y0));
        dots[i].setAttribute('visibility','visible');
        if(when===null||l.t[j]>when){when=l.t[j]}
        out+='<div><span class="k'+i+'">&#9679;</span> '+(l.n?l.n+' ':'')+'<b>'+l.f[j]+'</b></div>'});
      if(when===null){hide();return}
      xh.setAttribute('x1',x);xh.setAttribute('x2',x);xh.setAttribute('visibility','visible');
      tip.innerHTML='<div class="when">'+day(when)+'</div>'+out;tip.style.display='block';
      var px=x/k,left=px+14;if(left+tip.offsetWidth>r.width){left=px-14-tip.offsetWidth}tip.style.left=left+'px'});
  });
})();
"""


def web_html(ed: Edition, svgs: dict[str, tuple[str, dict]], links: Links | None = None) -> str:
    """The full web edition. With published `links`, its head carries the canonical URL, the feed and the social
    preview tags; it always carries a Content-Security-Policy that lets only its own style and script run."""
    c, L = ed.cfg, ed.lang
    parts = [f'<header class="mast"><p class="label">{L.h("mast.label", number=L.n(str(ed.number)), date=L.dmy(ed.week_end))}'
             f'</p><h1>{E(c["name"])}</h1><p class="hi">{E(c["name_hi"])}</p>'
             f'<p class="dek">{E(c["dek"])}</p><p class="by">{L.h("web.by", author=c["author"])}</p></header>']
    if ed.notes.get("opening"):
        parts.append(f'<p class="note">{E(ed.notes["opening"])}</p>')
    lead = f'<section id="lead"><p class="label"><span class="n">01</span> &middot; {E(L.t("section.lead"))}</p>'
    if ed.lead:
        lead += (f'<p class="hero">{H(_hero(ed.lead), True)}</p><p class="hero-cap">{E(ed.lead.label)} &middot; '
                 f'{E(_week_to(ed.lead, L))}{L.h("web.usual", usual=ed.lead.usual) if ed.lead.usual else ""}</p>')
    lead += f'<p class="lede">{H(ed.lead_text, True)}</p>'
    if ed.lead_chart:
        lead += _w_figure("lead", ed.lead_chart, svgs, L)
    parts.append(lead + "</section>")
    for n, s in enumerate(ed.sections, 2):
        items = "".join(f'<li>{H(t, True)} <span class="credit">{E(credit)}</span></li>' for t, credit in s["bullets"])
        body = (f'<section id="{E(s["id"])}"><p class="label"><span class="n">{n:02d}</span> &middot; {E(s["title"])}</p>'
                f'<p class="blurb">{E(s.get("blurb", ""))}</p><ul class="b">{items}</ul>')
        for i, ch in enumerate(s["charts"], 1):
            body += _w_figure(f"{s['id']}-{i}", ch, svgs, L)
        parts.append(body + _w_table(s["rows"], L) + "</section>")
    if ed.term:
        t = ed.term
        parts.append(f'<section id="term"><p class="label"><span class="n">{len(ed.sections) + 2:02d}</span> &middot; '
                     f'{E(L.t("section.term"))}</p><p class="term">{E(t["term"])}</p><p class="lede">{E(t["text"])}</p>'
                     f'<p class="small">{H(_term_line(t, L), True)}</p></section>')
    parts.append(_w_data_note(ed))
    subscribe = (f' &middot; <a href="{E(c["subscribe_url"])}">{L.h("web.subscribe")}</a>'
                 if c.get("subscribe_url") else "")
    parts.append(f'<footer><p class="dots">&middot;&middot;&middot;</p><p>{E(c["disclaimer"])}</p>'
                 f'<p><a href="../">{L.h("web.all_issues")}</a>{subscribe}</p><p class="name">{E(c["name_note"])}</p></footer>')
    title = L.t("title", name=c["name"], number=L.n(str(ed.number)), date=L.dmy(ed.week_end))
    return (f'<!doctype html><html lang="{L.code}"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">{csp_meta([WEB_CSS], [HOVER_JS])}'
            f'<title>{E(title)}</title><meta name="description" content="{E(ed.lead_text[:160])}">{_w_head(ed, links, title)}'
            f'<style>{WEB_CSS}</style></head>'
            f'<body><main class="page">{"".join(parts)}</main><script>{HOVER_JS}</script></body></html>')


def _w_head(ed: Edition, links: Links | None, title: str) -> str:
    """Canonical URL, feed and Open Graph / Twitter card tags; only for a published edition (absolute URLs)."""
    if not links or not links.root:
        return ""
    image = links.image("lead") if ed.lead_chart else ""
    return (f'<link rel="canonical" href="{E(links.page())}">'
            f'<link rel="alternate" type="application/atom+xml" title="{E(ed.cfg["name"])}" href="{E(links.base)}/feed.xml">'
            f'<meta property="og:type" content="article"><meta property="og:title" content="{E(title)}">'
            f'<meta property="og:description" content="{E(ed.lead_text[:200])}"><meta property="og:url" content="{E(links.page())}">'
            + (f'<meta property="og:image" content="{E(image)}"><meta name="twitter:card" content="summary_large_image">'
               if image else ""))


def _w_figure(name: str, c: dict, svgs: dict[str, tuple[str, dict]], L) -> str:
    svg, frame = svgs[name]
    return (f'<figure><figcaption><p class="t">{E(c["title"])}</p><p class="s">{E(c.get("subtitle", ""))}</p>'
            f'</figcaption><div class="chart" aria-label="{E(_alt(c, L))}">{svg}<div class="tip"></div>'
            f'<script type="application/json">{charts.frame_json(frame)}</script></div>'
            f'<p class="src">&mdash; {E(_credit(c, L))}</p></figure>')


def _w_table(rows: list[Row], L) -> str:
    body = []
    for r in rows:
        if r.delta is None:
            change = "&ndash;"
        elif r.weekly or r.unchanged:
            change = E(plain(r.delta))
        else:
            change = L.h("table.change_on", delta=plain(r.delta), mon=L.mon(r.prior))
        asof = L.dmy_short(r.asof) if r.weekly else L.my(r.asof)
        body.append(f'<tr><td>{E(r.label)}<span class="pub">{E(L.t("credit.sep").join(r.publishers))} &middot; '
                    f'{E(asof)}</span></td>'
                    f'<td>{E(plain(r.level))}</td><td>{change}</td><td>{E(r.usual) or "&ndash;"}</td>'
                    f'<td>{E(plain(r.low))} &ndash; {E(plain(r.high))}</td></tr>')
    return (f'<div class="scroll"><table class="data"><thead><tr><th>{L.h("table.indicator")}</th>'
            f'<th>{L.h("table.latest")}</th><th>{L.h("table.change")}</th>'
            f'<th title="{L.h("table.usual_title")}">{L.h("table.usual")}</th>'
            f'<th>{L.h("table.range")}</th></tr></thead><tbody>' + "".join(body) + "</tbody></table></div>")


def held_reason(v, L) -> str:
    """Why the gate held a row back, in the edition's language."""
    if not v.key:
        return v.reason
    slots = dict(v.slots)
    if v.key == "licence":
        for k in ("commercial", "redistribution"):
            slots[k] = L.t(f"status.{slots[k]}") if f"status.{slots[k]}" in L.text else slots[k]
    if v.key == "stale":
        slots.update(date=L.dmy_short(slots["date"]), age=L.n(str(slots["age"])), limit=L.n(str(slots["limit"])))
    return L.t(f"held.{v.key}", **slots)


def _w_data_note(ed: Edition) -> str:
    L = ed.lang
    held = "".join(f"<li>{L.h('data.held_item', label=label, reason=held_reason(v, L))}</li>" for label, v in ed.held)
    # the publishers' own terms stay in the publishers' words
    terms = "".join(f"<li>{E(pub)}: {E(t)}</li>" for pub, t in ed.terms.items() if t)
    return (f'<section id="data" class="data-note"><p class="label">{L.h("data.about")}</p>'
            f'<p>{E(ed.cfg["method"])}</p>'
            f'<p>{L.h("data.explain")}</p>'
            + (f"<h3>{L.h('data.held')}</h3><ul>{held}</ul>" if held else "")
            + (f'<h3>{L.h("data.terms")}</h3><ul>{terms}</ul>' if terms else "") + "</section>")
