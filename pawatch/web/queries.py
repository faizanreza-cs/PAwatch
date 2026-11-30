"""What the pages and the API ask the database: a code across every list, the lists, changes,
and what a watchlist matches. Ranges match by containment ("27132" is in "27130-27134")."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.engine import Connection

from pawatch import codes as codes_mod
from pawatch import db


def _today(today: date | None) -> str:
    return (today or date.today()).isoformat()


def parse_codes(text: str) -> list[codes_mod.Code]:
    """Codes and ranges from pasted text (one per line, or separated by commas or spaces)."""
    seen: dict[str, codes_mod.Code] = {}
    for c in codes_mod.find(text):
        seen.setdefault(c.text, codes_mod.Code(c.code, c.kind, c.end))
    return list(seen.values())


def _matches(row: dict[str, Any], wanted: list[codes_mod.Code]) -> bool:
    code, end = row["code"], row["code_end"]
    if not code:
        return False
    if end is None:
        return any(w.contains(code) for w in wanted)
    rng = codes_mod.Code(code, row["kind"], end)
    return any(rng.contains(w.code) or (w.end and w.contains(code)) for w in wanted)


def lists(conn: Connection, today: date | None = None) -> list[dict[str, Any]]:
    t = _today(today)
    out = []
    for lst in conn.execute(
        select(db.lists).order_by(db.lists.c.payer, db.lists.c.product)
    ).mappings():
        docs = (
            conn.execute(
                select(db.documents)
                .where(db.documents.c.list_id == lst["list_id"], db.documents.c.version)
                .order_by(db.documents.c.effective)
            )
            .mappings()
            .all()
        )
        current = next((d for d in docs if d["current"]), None)
        upcoming = [d for d in docs if (d["effective"] or "") > t and not d["current"]]
        out.append(
            {
                **lst,
                "current": current,
                # the next version to take effect (a list that dates its rows has several)
                "upcoming": upcoming[0] if upcoming else None,
                "versions": len(docs),
            }
        )
    return out


def lookup(conn: Connection, code: str, today: date | None = None) -> list[dict[str, Any]]:
    """Every list's requirement for ``code``: in the version in effect, and in an upcoming
    version when there is one. A list that doesn't name the code says so ("not listed")."""
    wanted = parse_codes(code)
    if not wanted:
        return []
    out = []
    for lst in lists(conn, today):
        row: dict[str, Any] = {"list": lst, "now": None, "next": None}
        for slot, doc in (("now", lst["current"]), ("next", lst["upcoming"])):
            if doc is None:
                continue
            cands = (
                conn.execute(
                    select(db.requirements).where(
                        db.requirements.c.doc_id == doc["doc_id"],
                        or_(
                            db.requirements.c.code == wanted[0].code,
                            db.requirements.c.code_end.is_not(None),
                        ),
                    )
                )
                .mappings()
                .all()
            )
            hits = [dict(r) for r in cands if _matches(dict(r), wanted)]
            row[slot] = {"doc": doc, "rows": hits}
        out.append(row)
    return out


def changes(
    conn: Connection,
    codes: list[codes_mod.Code] | None = None,
    list_ids: list[str] | None = None,
    since: str | None = None,
    today: date | None = None,
    limit: int = 500,
) -> list[dict[str, Any]]:
    """Changes, upcoming first, then the most recent. ``codes`` and ``list_ids`` narrow them."""
    t = _today(today)
    q = (
        select(
            db.changes, db.lists.c.payer, db.lists.c.product, db.lists.c.name, db.documents.c.url
        )
        .join(db.lists, db.lists.c.list_id == db.changes.c.list_id)
        .join(db.documents, db.documents.c.doc_id == db.changes.c.to_doc)
    )
    conds: list[Any] = []
    if list_ids:
        conds.append(db.changes.c.list_id.in_(list_ids))
    if since:
        conds.append(db.changes.c.effective >= since)
    if conds:
        q = q.where(and_(*conds))
    rows = []
    for r in conn.execute(q.order_by(db.changes.c.effective.desc())).mappings():
        d = dict(r)
        if codes:
            start, _, end = d["code"].partition("-")
            probe = {"code": start, "code_end": end or None, "kind": codes_mod.kind_of(start)}
            if not _matches(probe, codes):
                continue
        d["upcoming"] = (d["effective"] or "") > t
        rows.append(d)
    rows.sort(key=lambda d: (not d["upcoming"], d["effective"] or ""), reverse=False)
    up = [d for d in rows if d["upcoming"]]
    past = sorted(
        (d for d in rows if not d["upcoming"]), key=lambda d: d["effective"] or "", reverse=True
    )
    return (up + past)[:limit]


def watch_rows(
    conn: Connection,
    codes: list[codes_mod.Code],
    list_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """The rows in each list's current version that name a watched code."""
    q = (
        select(
            db.requirements,
            db.lists.c.payer,
            db.lists.c.product,
            db.lists.c.name,
            db.documents.c.url,
            db.documents.c.effective,
        )
        .join(db.documents, db.documents.c.doc_id == db.requirements.c.doc_id)
        .join(db.lists, db.lists.c.list_id == db.documents.c.list_id)
        .where(db.documents.c.current)
    )
    if list_ids:
        q = q.where(db.documents.c.list_id.in_(list_ids))
    plain = [c.code for c in codes if not c.end]
    has_ranges = any(c.end for c in codes)
    if not has_ranges:
        q = q.where(or_(db.requirements.c.code.in_(plain), db.requirements.c.code_end.is_not(None)))
    rows = [dict(r) for r in conn.execute(q).mappings() if _matches(dict(r), codes)]
    return sorted(rows, key=lambda r: (r["code"] or "", r["payer"], r["name"]))
