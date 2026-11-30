"""The email a customer gets: changes to the codes they watch, upcoming first, each sent once.

``run`` goes through every account with digests on, finds the changes to its watched codes it
hasn't been sent (``alert_log``), sends one email with all of them, and records them. A change
is keyed by list, code, kind and the version it comes from, so it's sent once however often
the job runs.
"""

from __future__ import annotations

from datetime import date
from html import escape
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Connection

from pawatch import db
from pawatch.web import mail, queries
from pawatch.web.auth import now
from pawatch.web.settings import get

WORDS = {
    "added": "now needs prior authorization",
    "removed": "no longer listed",
    "requirement": "requirement changes",
    "vendor": "vendor changes",
}


def key(c: dict[str, Any]) -> str:
    return f"{c['list_id']}|{c['code']}|{c['change']}|{c['to_doc']}"


def _line(c: dict[str, Any]) -> str:
    what = WORDS.get(c["change"], c["change"])
    if c["change"] in ("requirement", "vendor"):
        what += f" ({c['before'] or 'none'} -> {c['after'] or 'none'})"
    when = f"from {c['effective']}" if c["upcoming"] else f"since {c['effective']}"
    check = "" if c["confirmed"] else " [check the source]"
    service = c["category"] or "Listed by code"
    return f"{c['payer']} {c['name']}: {c['code']} {what}, {when}{check}. {service}"


def render(changes: list[dict[str, Any]]) -> tuple[str, str]:
    up = [c for c in changes if c["upcoming"]]
    past = [c for c in changes if not c["upcoming"]]
    text, html = [], []
    for title, group in (("Coming up", up), ("Already in effect", past)):
        if not group:
            continue
        text.append(title)
        html.append(f"<h3>{escape(title)}</h3><ul>")
        for c in group:
            text.append("  - " + _line(c) + f" Source: {c['url']} (page {c['page']})")
            html.append(
                f'<li>{escape(_line(c))} <a href="{escape(c["url"])}#page={c["page"]}">'
                f"source, page {c['page']}</a></li>"
            )
        html.append("</ul>")
    foot = (
        f"See every change: {get().base_url}/app. Not coverage advice: check the payer's "
        "document. CPT is a registered trademark of the American Medical Association."
    )
    text.append("\n" + foot)
    html.append(f'<p style="color:#555;font-size:13px">{escape(foot)}</p>')
    return "\n".join(text), "\n".join(html)


def pending(conn: Connection, account_id: int, today: date | None = None) -> list[dict[str, Any]]:
    wl = (
        conn.execute(select(db.watchlists).where(db.watchlists.c.account_id == account_id))
        .mappings()
        .all()
    )
    sent = {
        r[0]
        for r in conn.execute(
            select(db.alert_log.c.change_key).where(db.alert_log.c.account_id == account_id)
        )
    }
    out: dict[str, dict[str, Any]] = {}
    for w in wl:
        codes = queries.parse_codes(w["codes"])
        if not codes:
            continue
        list_ids = [x for x in w["lists"].split() if x] or None
        for c in queries.changes(conn, codes, list_ids, today=today):
            if key(c) not in sent:
                out.setdefault(key(c), c)
    return list(out.values())


def run(conn: Connection, today: date | None = None, dry: bool = False) -> dict[str, int]:
    """Send each account its unsent changes. Returns how many accounts got how many."""
    done = {"accounts": 0, "changes": 0}
    for acct in conn.execute(select(db.accounts).where(db.accounts.c.digest)).mappings():
        found = pending(conn, acct["id"], today)
        if not found:
            continue
        text, html = render(found)
        n = len(found)
        subject = f"PAwatch: {n} prior authorization change{'s' if n > 1 else ''} to your codes"
        if dry or mail.send(acct["email"], subject, text, html):
            if not dry:
                conn.execute(
                    db.alert_log.insert(),
                    [
                        {"account_id": acct["id"], "change_key": key(c), "sent": now()}
                        for c in found
                    ],
                )
            done["accounts"] += 1
            done["changes"] += n
    return done
