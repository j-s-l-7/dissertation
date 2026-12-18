"""The owner's weekly controls, read from GitHub issues in the repository the weekly job runs in (the GitHub app on a
phone is enough): an issue titled "HOLD 2026-12-26" stops that Saturday's issue, and one titled "NOTE 2026-12-26"
carries the owner's opening note for it (the issue's text, at most NOTE_WORDS words; a longer one is dropped, not cut).

Only issues opened by the repository's owner count. Anyone can open an issue in a public repository, so a stranger's
issue is ignored; and since controls can only stop an issue or add the owner's note, none can make an issue go out.
On the owner's Mac the same note can sit in <issue folder>/notes.toml instead.
"""
from __future__ import annotations

import json
import re
import urllib.request
from datetime import date

API = "https://api.github.com"
NOTE_WORDS = 60
TITLE = re.compile(r"^\s*(HOLD|NOTE)\s+(\d{4}-\d{2}-\d{2})\s*$", re.I)


def from_issues(issues: list[dict], owner: str, day: date) -> dict:
    """{"hold": bool, "opening": note or None, "dropped": why a note was dropped, or None}."""
    out = {"hold": False, "opening": None, "dropped": None}
    for issue in sorted(issues, key=lambda i: i.get("created_at", "")):
        if "pull_request" in issue or (issue.get("user") or {}).get("login", "").lower() != owner.lower():
            continue
        m = TITLE.match(issue.get("title") or "")
        if not m or m.group(2) != day.isoformat():
            continue
        if m.group(1).upper() == "HOLD":
            out["hold"] = True
            continue
        words = (issue.get("body") or "").split()
        if not words:
            continue
        if len(words) > NOTE_WORDS:
            out["opening"], out["dropped"] = None, f"the note has {len(words)} words (limit {NOTE_WORDS})"
        else:
            out["opening"], out["dropped"] = " ".join(words), None
    return out


def open_issues(repo: str, owner: str, token: str) -> list[dict]:
    """The repository's open issues opened by `owner` (GitHub REST API, the job's own read-only token)."""
    req = urllib.request.Request(f"{API}/repos/{repo}/issues?state=open&creator={owner}&per_page=100",
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                          "X-GitHub-Api-Version": "2022-11-28",
                                          "User-Agent": "nishkarsh-newsletter/0.1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)
