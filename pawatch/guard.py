"""Guards against false alerts: a file that looks broken is held from customers, and every run
is recorded.

A payer can redesign its list overnight. If the reader then misses a table, every code on it
would look removed, and customers would be told so. So each new file is checked once, when it
is first seen, against the last version customers saw:

- it has no codes the reader can find;
- more than 2% of its rows wait for review;
- more than 30% of the codes come or go, when the list prints no dates that explain them
  (a code printed as added on the new list's date, or a code the old list said would end).

A file that fails is held: stored, but not a version, so it changes nothing customers see. The
owner is emailed, checks it by eye against the payer's page, and releases it (``pawatch
release``). The files of a list's first run are its baseline, audited when the list was added.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Connection

from pawatch import db
from pawatch.changes import code_text
from pawatch.document import DocResult

MOST_IN_REVIEW = 0.02
MOST_CHANGED = 0.30


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def drift(new: DocResult, last: DocResult | None) -> str:
    """Why ``new`` should be held, or "" when it looks like a list the reader read well."""
    coded = [r for r in new.rows if r.code]
    if not coded:
        return "no codes read: the list may have changed its layout, or this is another file"
    review = sum(1 for r in coded if not r.accepted)
    if review > MOST_IN_REVIEW * len(coded):
        return f"{review} of {len(coded)} rows wait for review"
    if last is None:
        return ""
    old = {code_text(r): r for r in last.rows if r.code}
    now_ = {code_text(r): r for r in coded}
    added = [c for c in now_ if c not in old]
    removed = [c for c in old if c not in now_]
    day = new.effective or ""
    # the list says why: a code printed as added from after the last version's date, or a code
    # the last version printed an end date for
    said_added = sum(1 for c in added if (now_[c].starts or "") > (last.effective or ""))
    said_removed = sum(1 for c in removed if (old[c].ends or "9999") <= day)
    unexplained = len(added) - said_added + len(removed) - said_removed
    if old and unexplained > MOST_CHANGED * len(old):
        share = round(100 * unexplained / len(old))
        return (f"{len(added)} codes added and {len(removed)} removed since {last.effective}, "
                f"{share}% of the list with no dates printed that explain them")  # fmt: skip
    return ""


def checked(conn: Connection, list_id: str) -> dict[str, dict[str, Any]]:
    q = select(db.checks).where(db.checks.c.list_id == list_id)
    return {r["doc_id"]: dict(r) for r in conn.execute(q).mappings()}


def screen(conn: Connection, list_id: str, docs: list[DocResult]) -> tuple[
        list[DocResult], list[tuple[str, str]], int]:  # fmt: skip
    """The files customers may see (their checks passed, or the owner released them), the files
    held with why, and how many files were checked for the first time and passed."""
    seen = checked(conn, list_id)
    baseline = not seen
    passed: list[DocResult] = []
    held: list[tuple[str, str]] = []
    fresh = 0
    for d in sorted(docs, key=lambda d: (d.effective or "", d.doc_id)):
        row = seen.get(d.doc_id)
        if row is None:
            last = passed[-1] if passed else None
            why = "" if baseline else drift(d, last)
            conn.execute(db.checks.insert().values(
                doc_id=d.doc_id, list_id=list_id, checked=now(), held=bool(why),
                reason=why or ("baseline" if baseline else ""), note=""))  # fmt: skip
            if why:
                held.append((d.doc_id, why))
                continue
            fresh += 0 if baseline else 1
        elif row["held"] and not row["released"]:
            held.append((d.doc_id, row["reason"]))
            continue
        passed.append(d)
    return passed, held, fresh


def release(conn: Connection, doc_id: str, note: str = "") -> bool:
    """The owner checked a held file by eye: it becomes a version at the next build."""
    res = conn.execute(db.checks.update().where(db.checks.c.doc_id == doc_id)
                       .values(released=now(), note=note))  # fmt: skip
    return bool(res.rowcount)


def holds(conn: Connection) -> list[dict[str, Any]]:
    q = (select(db.checks).where(db.checks.c.held, db.checks.c.released.is_(None))
         .order_by(db.checks.c.checked))  # fmt: skip
    return [dict(r) for r in conn.execute(q).mappings()]


def record_run(conn: Connection, summary: dict[str, Any],
               fetched: list[Any] | None = None, run: str | None = None) -> list[str]:  # fmt: skip
    """One row per list for this run; the problems the owner should hear about."""
    run = run or now()
    failures: dict[str, list[str]] = {}
    for f in fetched or []:
        if f.status in ("error", "not_found", "blocked"):
            failures.setdefault(f.list_id, []).append(
                f"{f.status} {f.url}{': ' + f.detail if f.detail else ''}"
            )
    problems = []
    for list_id, s in summary.items():
        held = s.get("held") or []
        if list_id in failures:
            status, detail = "failed", "; ".join(failures[list_id])
        elif held:
            status, detail = "held", "; ".join(f"{d}: {why}" for d, why in held)
        elif s.get("checked_now"):
            status, detail = "new", f"{s['checked_now']} new file(s) read and passed the checks"
        else:
            status, detail = "ok", ""
        if status in ("failed", "held"):
            problems.append(f"{list_id}: {status}: {detail}")
        conn.execute(db.runs.insert().values(
            run=run, list_id=list_id, status=status, detail=detail[:2000],
            codes=s.get("codes"), changes=s.get("changes")))  # fmt: skip
    for list_id, why in failures.items():  # a list that never had a file
        if list_id not in summary:
            problems.append(f"{list_id}: failed: {'; '.join(why)}")
            detail = "; ".join(why)[:2000]
            conn.execute(db.runs.insert().values(
                run=run, list_id=list_id, status="failed", detail=detail))  # fmt: skip
    return problems
