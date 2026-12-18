"""Sending through Kit (kit.com), API v4: one broadcast per issue, built from the issue's own email HTML.

Set up once by the owner (see docs/NEWSLETTER.md): a Kit account (the free plan allows API keys), an API key kept as
the secret KIT_API_KEY, a verified sending domain, and optionally
  - KIT_TEMPLATE_ID: a Kit email template whose HTML is only {{ message_content }}, so the issue's own layout is sent
    as it is rather than inside Kit's default design;
  - KIT_PREVIEW_FILTER: Kit's subscriber_filter (JSON) selecting only the owner, for previews and dry runs.
Kit requires {{ unsubscribe_url }} and {{ address }} in the body; render.email_html(kit=True) puts both in the footer.
Before sending, Kit's broadcasts are checked for one whose subject starts with the issue's "<name> No. <n>:", so a
re-run never sends an issue twice, even when the data moved in between and the subject's figure changed.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

API = "https://api.kit.com/v4"


class KitError(RuntimeError):
    pass


def _call(key: str, method: str, path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(f"{API}{path}", method=method,
                                 data=json.dumps(body).encode("utf-8") if body is not None else None,
                                 headers={"X-Kit-Api-Key": key, "Accept": "application/json",
                                          "Content-Type": "application/json",
                                          "User-Agent": "nishkarsh-newsletter/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise KitError(f"Kit {method} {path}: HTTP {e.code}: {e.read()[:300].decode('utf-8', 'replace')}") from None


def subjects(key: str) -> set[str]:
    """Subjects of the broadcasts already in the account (first 500)."""
    out, after = set(), None
    for _ in range(5):
        page = _call(key, "GET", "/broadcasts?per_page=100" + (f"&after={after}" if after else ""))
        out |= {b.get("subject", "") for b in page.get("broadcasts", [])}
        info = page.get("pagination") or {}
        if not info.get("has_next_page"):
            break
        after = info.get("end_cursor")
    return out


def already_sent(subjects_in_kit: set[str], prefix: str) -> bool:
    """True if a broadcast for this issue exists (previews and drafts are prefixed "[...]" and do not count)."""
    return any(sub.startswith(prefix) for sub in subjects_in_kit)


def payload(subject: str, html: str, preview_text: str, send_at: str | None, template_id: str | None = None,
            subscriber_filter: str | None = None) -> dict:
    """The create-broadcast body. send_at None makes a draft (nothing is sent): the owner's first test call."""
    for tag in ("{{ unsubscribe_url }}", "{{ address }}"):
        if tag not in html:
            raise KitError(f"the email body lacks {tag}, which Kit requires")
    body = {"subject": subject, "content": html, "preview_text": preview_text[:140], "public": False,
            "send_at": send_at}
    if template_id:
        body["email_template_id"] = int(template_id)
    if subscriber_filter:
        body["subscriber_filter"] = json.loads(subscriber_filter)
    return body


def create(key: str, body: dict) -> dict:
    return _call(key, "POST", "/broadcasts", body).get("broadcast", {})
