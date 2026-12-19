"""Nishkarsh, the weekly newsletter: fetch, build, publish and send one issue. Only `publish` and `send` reach anyone,
and the weekly GitHub Actions job (.github/workflows/nishkarsh.yml) is what runs them; set-up in docs/NEWSLETTER.md.

    ../venv/bin/python scripts/reports/newsletter.py build --preview   # local preview (make newsletter)
    ../venv/bin/python scripts/reports/newsletter.py fetch             # only the series the issue prints
    ../venv/bin/python scripts/reports/newsletter.py build             # links and images at the published URLs
    ../venv/bin/python scripts/reports/newsletter.py publish --site <clone of the nishkarsh repository>
    ../venv/bin/python scripts/reports/newsletter.py send --mode draft|preview|send     # needs KIT_API_KEY

build writes data/newsletter/<Saturday>/: email.html (the letter), kit.html (the same with Kit's unsubscribe and
address tags, which is what is sent), email.txt, index.html (the web edition), charts/, edition.json (every printed
figure with its series) and status.json (the checks, any hold and the owner's note). It exits 2 if a check fails.
The owner's controls come from notes.toml in that folder (opening = "..."), or with --controls github from GitHub
issues titled "HOLD <date>" and "NOTE <date>" (country_data/newsletter/controls.py).
Until config/newsletter.toml's go_live date, publish does nothing and send reaches only the owner (a dry run).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tomllib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from country_data.newsletter import checks, controls, edition, fetch, kit, render, site  # noqa: E402

OUT = REPO / "data" / "newsletter"


def _day(a) -> date:
    return edition.edition_day(a.date or datetime.now(timezone.utc).date())


def _status(folder: Path) -> dict:
    p = folder / "status.json"
    if not p.exists():
        sys.exit(f"no built issue in {folder}: run build first")
    return json.loads(p.read_text(encoding="utf-8"))


def cmd_fetch(a, cfg) -> int:
    codes = fetch.needed(cfg)
    result = fetch.fetch(codes, a.data_dir)
    ok = sum(v == "ok" for v in result.values())
    folder = a.out / _day(a).isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "fetch.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(f"\n{ok} of {len(codes)} series fetched; failures are held back by the publishing gate")
    return 0 if ok else 1


def _controls(a, day: date, folder: Path) -> dict:
    if a.controls == "github":
        token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        repo, owner = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_REPOSITORY_OWNER")
        if not (token and repo and owner):
            print("controls: no GitHub token or repository in the environment; no hold and no note read")
            return {"hold": False, "opening": None, "dropped": None}
        return controls.from_issues(controls.open_issues(repo, owner, token), owner, day)
    notes = folder / "notes.toml"
    n = tomllib.loads(notes.read_text(encoding="utf-8")) if notes.exists() else {}
    return {"hold": bool(n.get("hold")), "opening": n.get("opening"), "lead": n.get("lead"), "dropped": None}


def cmd_build(a, cfg) -> int:
    from country_data.core.viewdata import Data
    day = _day(a)
    folder = a.out / day.isoformat()
    (folder / "charts").mkdir(parents=True, exist_ok=True)
    ctl = _controls(a, day, folder)
    notes = {k: ctl[k] for k in ("opening", "lead") if ctl.get(k)}
    data = Data(a.data_dir)
    ed, plain, email, sent, web, drawn, minutes, found = _make(a, cfg, data, day, folder, notes)
    from_note = [c for c in found if c["level"] == "error" and "owner's note" in c["message"]]
    if from_note and len(from_note) == sum(c["level"] == "error" for c in found):
        # the plan: a note that fails the compliance scan is dropped and the issue still goes out, with a warning
        notes = {k: v for k, v in notes.items() if k != "opening"}
        ed, plain, email, sent, web, drawn, minutes, found = _make(a, cfg, data, day, folder, notes)
        found.append({"level": "warning", "check": "note", "message": "owner's note dropped: " +
                      "; ".join(c["message"] for c in from_note)})
    (folder / "edition.json").write_text(json.dumps(_record(ed), indent=1, default=str, ensure_ascii=False),
                                         encoding="utf-8")
    if ctl.get("dropped"):
        found.append({"level": "warning", "check": "note", "message": f"owner's note dropped: {ctl['dropped']}"})
    links = render.Links(ed, None if a.preview else cfg["web_base"])
    hero = ed.lead.delta if ed.lead and ed.lead.delta not in (None, "unchanged") else ""
    subject = f"{cfg['name']} No. {ed.number}: {ed.lead.label} {hero}".strip() if ed.lead else \
        f"{cfg['name']} No. {ed.number}: the week to {ed.week_end:%d %B}"
    status = {"date": day.isoformat(), "number": ed.number, "subject": render.plain(subject),
              "prefix": f"{cfg['name']} No. {ed.number}:",
              "summary": render.plain(ed.lead_text), "url": links.page() if links.root else None,
              "held": ctl["hold"], "note": bool(notes.get("opening")), "drawn": sorted(drawn),
              "errors": sum(c["level"] == "error" for c in found), "checks": found}
    langs = [code for code in cfg.get("languages", ["en"]) if code != "en"]
    if langs:
        status["languages"] = {code: _make_language(a, cfg, data, day, folder, notes, code, plain, web, minutes)
                               for code in langs}
    (folder / "status.json").write_text(json.dumps(status, indent=1, ensure_ascii=False), encoding="utf-8")

    words = render.word_count(plain)
    print(f"Nishkarsh No. {ed.number}, dated {day:%a %d %b %Y}: {words} words in the email ({minutes}-minute read), "
          f"{len(ed.rows)} figures shown, {len(ed.held)} held back{', HELD by the owner' if ctl['hold'] else ''}")
    print(f"  lead: {render.plain(ed.lead_text)}")
    for label, why in ed.held:
        print(f"  held back: {label}: {why.reason}")
    for c in found:
        print(f"  {c['level'].upper()} {c['check']}: {c['message']}")
    if len(drawn) < len(render.email_charts(ed)):
        print("  some chart images were not made (no Chrome, or it timed out): the email leaves them out")
    for code, st in status.get("languages", {}).items():
        print(f"  {code}: {'ok' if not st['errors'] else str(st['errors']) + ' error(s), held'}")
        for c in st["checks"]:
            print(f"    {c['level'].upper()} {c['check']}: {c['message']}")
    print(f"  {folder}/email.html  ·  index.html  ·  email.txt")
    return 2 if status["errors"] else 0


def _make_language(a, cfg, data, day, folder, notes, code, plain_en, web_en, minutes) -> dict:
    """One language edition in <issue folder>/<code>/ (kit.html, email.txt, index.html, charts/), built from the same
    figures as the English one and checked against it; its errors hold this language only."""
    from country_data.newsletter import charts, i18n
    lang = i18n.load(code)
    sub = folder / code
    (sub / "charts").mkdir(parents=True, exist_ok=True)
    ed = edition.build(data, day, cfg, notes=notes, lang=lang)
    links = render.Links(ed, None if a.preview else f"{cfg['web_base'].rstrip('/')}/{code}")
    svgs = {name: charts.line_svg(c["lines"], render.CHART_W, render.CHART_H, hover=True, L=lang)
            for name, c in render.all_charts(ed)}
    drawn = set()
    for name, c in render.all_charts(ed):
        if name in render.email_charts(ed).values():
            svg, _ = charts.line_svg(c["lines"], 440, 220, L=lang)
            if charts.to_png(svg, sub / "charts" / f"{name}.png", 440, 220):
                drawn.add(name)
    plain = render.text(ed, links, minutes)                      # the English reading time, so the figures match
    sent = render.email_html(ed, links, minutes, drawn, kit=True)
    web = render.web_html(ed, svgs, links)
    for name, text in (("email.txt", plain), ("kit.html", sent), ("index.html", web)):
        (sub / name).write_text(text, encoding="utf-8")
    names = {cfg["name"], cfg["author"], *cfg.get("publishers", {}).values()}
    found = (checks.run(ed, plain, sent, web, sub, cfg.get("min_rows", 0))
             + checks.language(ed, plain, web, plain_en, web_en, names))
    return {"errors": sum(c["level"] == "error" for c in found), "checks": found,
            "url": links.page() if links.root else None}


def _make(a, cfg, data, day, folder, notes):
    """Build, draw, render and check one issue with the given owner's notes; writes the four files."""
    from country_data.newsletter import charts
    ed = edition.build(data, day, cfg, notes=notes)
    links = render.Links(ed, None if a.preview else cfg["web_base"])
    svgs = {name: charts.line_svg(c["lines"], render.CHART_W, render.CHART_H, hover=True)
            for name, c in render.all_charts(ed)}
    drawn = set()
    for name, c in render.all_charts(ed):
        if name in render.email_charts(ed).values():
            # drawn narrower than shown (440 for 512) so its text stays legible when a phone scales it down
            svg, _ = charts.line_svg(c["lines"], 440, 220)
            if charts.to_png(svg, folder / "charts" / f"{name}.png", 440, 220):
                drawn.add(name)
    plain = render.text(ed, links)
    minutes = render.minutes(render.word_count(plain))
    email = render.email_html(ed, links, minutes, drawn)
    sent = render.email_html(ed, links, minutes, drawn, kit=True)
    web = render.web_html(ed, svgs, links)
    for name, text in (("email.txt", plain), ("email.html", email), ("kit.html", sent), ("index.html", web)):
        (folder / name).write_text(text, encoding="utf-8")
    earlier = sorted(p for p in a.out.glob("????-??-??/edition.json") if p.parent.name < day.isoformat())
    found = checks.run(ed, plain, sent, web, folder, cfg.get("min_rows", 0), earlier[-1] if earlier else None)
    return ed, plain, email, sent, web, drawn, minutes, found


def _record(ed: edition.Edition) -> dict:
    rows = [{"key": r.key, "label": r.label, "section": r.section, "codes": r.codes, "sources": r.sources,
             "asof": r.asof.date(), "value": r.value, "level": r.level, "change": r.delta, "vs_usual": r.usual,
             "since": r.since.date() if r.since is not None else None, "record": r.record}
            for r in ed.rows.values()]
    return {"issue": ed.number, "date": ed.day, "lead": ed.lead.key if ed.lead else None, "quiet": ed.quiet,
            "lead_text": ed.lead_text, "rows": rows, "held_back": [(label, v.reason) for label, v in ed.held],
            "figures": ed.figures}


def _blocked(st: dict) -> str | None:
    if st["held"]:
        return "held by the owner"
    if st["errors"]:
        return f"{st['errors']} check(s) failed"
    return None


def cmd_publish(a, cfg) -> int:
    day = _day(a)
    folder = a.out / day.isoformat()
    st = _status(folder)
    if why := _blocked(st):
        print(f"not published: {why}")
        return 2 if st["errors"] else 0
    if day < cfg["go_live"]:
        print(f"not published: dry run until go_live ({cfg['go_live']})")
        return 0
    if not st["url"]:
        sys.exit("the issue was built with --preview; build it again without --preview to publish")
    meta = {"date": st["date"], "number": st["number"], "title": st["subject"], "summary": st["summary"],
            "url": st["url"]}
    if site.publish(folder, a.site, meta, cfg):
        site.push(a.site, st["date"])
        print(f"published {st['url']}")
    else:
        print(f"already published: {st['url']}")
    if not site.wait_live(st["url"]):
        print(f"{st['url']} did not answer within 15 minutes")
        return 1
    return 0


def cmd_send(a, cfg) -> int:
    day = _day(a)
    st = _status(a.out / day.isoformat())
    key = os.environ.get("KIT_API_KEY")
    live = day >= cfg["go_live"] and a.mode == "send"
    if not key:
        print("no KIT_API_KEY: nothing sent")
        return 1 if live else 0
    if why := _blocked(st):
        print(f"not sent: {why}")
        return 2 if st["errors"] else 0
    html = (a.out / day.isoformat() / "kit.html").read_text(encoding="utf-8")
    now = datetime.now(timezone.utc)
    if a.mode == "draft":
        # with KIT_PREVIEW_FILTER set, Kit shows the draft's recipients: check it is only the owner before any preview
        body = kit.payload(f"[Draft test] {st['subject']}", html, st["summary"], None, os.environ.get("KIT_TEMPLATE_ID"),
                           os.environ.get("KIT_PREVIEW_FILTER"))
    elif not live:
        flt = os.environ.get("KIT_PREVIEW_FILTER")
        if not flt:
            print("no KIT_PREVIEW_FILTER: no preview sent (the built issue is kept with the run)")
            return 0
        body = kit.payload(f"[Preview] {st['subject']}", html, st["summary"],
                           (now + timedelta(minutes=5)).isoformat(timespec="seconds"),
                           os.environ.get("KIT_TEMPLATE_ID"), flt)
    else:
        if not st["url"] or not site.wait_live(st["url"], timeout=60):
            print("not sent: the web edition is not live, and the email's images and links point at it")
            return 1
        if kit.already_sent(kit.subjects(key), st["prefix"]):
            print(f"already in Kit, not sent again: {st['prefix']}")
            return 0
        body = kit.payload(st["subject"], html, st["summary"], (now + timedelta(minutes=15)).isoformat(timespec="seconds"),
                           os.environ.get("KIT_TEMPLATE_ID"))
    made = kit.create(key, body)
    print(f"Kit broadcast {made.get('id')}: {body['subject']} ({'draft' if body['send_at'] is None else 'sends ' + body['send_at']})")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="Nishkarsh: fetch, build, publish and send one issue.")
    sub = p.add_subparsers(dest="cmd")
    for name in ("fetch", "build", "publish", "send"):
        s = sub.add_parser(name)
        s.add_argument("--date", type=date.fromisoformat, help="the issue's Saturday (default: this week's)")
        s.add_argument("--out", type=Path, default=OUT)
        s.add_argument("--data-dir", type=Path, default=REPO / "data", help="the store to read (fetch: to write)")
        if name == "build":
            s.add_argument("--preview", action="store_true", help="link to the local files, not the website")
            s.add_argument("--controls", choices=["local", "github"], default="local")
        if name == "publish":
            s.add_argument("--site", type=Path, required=True, help="a clone of the nishkarsh site repository")
        if name == "send":
            s.add_argument("--mode", choices=["draft", "preview", "send"], required=True)
    argv = sys.argv[1:]
    if not argv or argv[0].startswith("-"):
        argv = ["build", *argv]                       # `newsletter.py --preview` builds, as before
    a = p.parse_args(argv)
    cfg = edition.load_config()
    return {"fetch": cmd_fetch, "build": cmd_build, "publish": cmd_publish, "send": cmd_send}[a.cmd](a, cfg)


if __name__ == "__main__":
    sys.exit(main())
