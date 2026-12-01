"""From downloaded files to the database: extract each new version, pick one version per
effective date, compare consecutive versions, and mark the version in effect today.

A document is extracted once per version of the extraction code (``extractor_key``): a run with
nothing new reads every version back from the database. A payer may post two files for one
date; the one with more codes is that date's version.
"""

from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import delete, select

from pawatch import db, guard
from pawatch.changes import code_text, history
from pawatch.document import DocResult, Row, check_starts, extract_document
from pawatch.fetch import read_ledger

_CODE = ["codes.py", "layout.py", "document.py", "pdf.py", "sheet.py"]


def extractor_key() -> str:
    """A hash of the code that turns a file into rows: change it, and files are read again."""
    h = hashlib.sha256()
    here = Path(__file__).parent
    for name in _CODE:
        h.update(name.encode() + (here / name).read_bytes())
    return h.hexdigest()[:16]


def _files(ledger: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Each list's distinct files (by content), with where and when each was first seen."""
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for e in ledger:
        if not e.get("sha256") or e["status"] not in ("ok", "not_modified"):
            continue
        files = out.setdefault(e["list_id"], {})
        if e["sha256"] not in files:
            files[e["sha256"]] = dict(e)
        else:  # a later download may know what the first didn't
            first = files[e["sha256"]]
            first["label"] = first["label"] or e.get("label", "")
            first["effective_hint"] = first.get("effective_hint") or e.get("effective_hint")
    return {k: list(v.values()) for k, v in out.items()}


def _from_db(conn: Any, doc: dict[str, Any]) -> DocResult:
    rows = []
    q = (select(db.requirements).where(db.requirements.c.doc_id == doc["doc_id"])
         .order_by(db.requirements.c.id))  # fmt: skip
    for r in conn.execute(q).mappings():
        rows.append(Row(r["doc_id"], r["page"], r["y"], r["category"], r["detail"], r["code"],
                        r["code_end"], r["kind"], r["marker"], r["requirement"], r["vendor"],
                        r["note"], r["row_effective"], r["evidence"], r["confidence"],
                        r["accepted"], [x for x in r["reasons"].split("; ") if x],
                        r["starts"], r["ends"]))  # fmt: skip
    return DocResult(doc["doc_id"], doc["file"], doc["title"], doc["effective"],
                     doc["effective_source"], doc["updated"], doc["pages"], 0, rows, 0.0,
                     set(doc["tokens"].split()))  # fmt: skip


def _in_effect(r: Row, day: str) -> bool:
    return (not r.starts or r.starts <= day) and (not r.ends or r.ends > day)


def dated_views(doc: DocResult, until: str | None = None, days: int = 366) -> list[DocResult]:
    """A list that dates each row (Cigna's precert effective and removal dates) as of its own
    date, then as of each later date a row gives: the code needs precertification from its
    start, and not from its end. Up to ``days`` ahead, and before ``until`` (the next file's
    date, which says what holds from then). A list without row dates gives no views."""
    if not doc.effective or not any(r.starts or r.ends for r in doc.rows):
        return []
    limit = (date.fromisoformat(doc.effective) + timedelta(days=days)).isoformat()
    later = sorted({d for r in doc.rows for d in (r.starts, r.ends)
                    if d and doc.effective < d <= limit
                    and (until is None or d < until)})  # fmt: skip
    printed = {code_text(r): (r.starts, r.ends) for r in doc.rows if r.code}
    out = []
    for day in [doc.effective, *later]:
        rows = [r for r in doc.rows if not r.code or _in_effect(r, day)]
        out.append(replace(doc, doc_id=f"{doc.doc_id}@{day}", effective=day, rows=rows,
                           effective_source=doc.effective_source if day == doc.effective
                           else "row dates", of=doc.doc_id, printed=printed))  # fmt: skip
    return out


def _document(conn: Any, archive: Path, list_id: str, f: dict[str, Any],
              key: str) -> tuple[DocResult, bool]:  # fmt: skip
    """One downloaded file's rows: read back from the database when this version of the code
    read it already, else extracted and stored. Whether it was extracted now."""
    doc_id = f"{list_id}-{f['sha256'][:12]}"
    have = conn.execute(select(db.documents).where(
        db.documents.c.doc_id == doc_id)).mappings().first()  # fmt: skip
    if have and have["extractor"] == key:
        return _from_db(conn, dict(have)), False
    d = extract_document(archive / "files" / f["file"], doc_id)
    # the link's date ("Effective 04/01/2026 - 05/31/2026") wins over a revision date
    # ("Effective 1/1/2026, Revised 1/28/2026" on every revision of the year's list)
    if f.get("effective_hint") and (d.effective is None or d.effective_source == "updated"):
        d.effective, d.effective_source = f["effective_hint"], "link"
        check_starts(d)
    conn.execute(delete(db.requirements).where(db.requirements.c.doc_id == doc_id))
    conn.execute(delete(db.documents).where(db.documents.c.doc_id == doc_id))
    s = d.summary()
    conn.execute(db.documents.insert().values(
        doc_id=doc_id, list_id=list_id, sha256=f["sha256"], file=f["file"],
        url=f["url"], label=f.get("label", ""), title=d.title, effective=d.effective,
        effective_source=d.effective_source, updated=d.updated, pages=d.pages,
        rows=s["rows"], distinct_codes=s["distinct_codes"], accepted=s["accepted"],
        review=s["review"], first_seen=f.get("fetched_at"), extractor=key,
        current=False, tokens=" ".join(sorted(d.tokens))))  # fmt: skip
    if d.rows:
        conn.execute(db.requirements.insert(), [
            {**{k: v for k, v in r.to_dict().items() if k != "code_end"},
             "code_end": r.code_end, "list_id": list_id}
            for r in d.rows])  # fmt: skip
    return d, True


def build(sources: Path, archive: Path, url: str | None = None,
          today: date | None = None) -> dict[str, Any]:  # fmt: skip
    """Bring the database up to date with the archive. Returns what was done, per list."""
    today = today or date.today()
    key = extractor_key()
    eng = db.engine(url)
    entries = {e["list_id"]: e for e in yaml.safe_load(sources.read_text()) or []}
    files = _files(read_ledger(archive))
    summary: dict[str, Any] = {}
    # a payer's list of codes it removed ("removals_for: cigna"): not a list of its own, but the
    # dates it gives for the codes that drop out of the list it names
    companions = {k: e["removals_for"] for k, e in entries.items() if e.get("removals_for")}
    removed_on: dict[str, dict[str, str]] = {}
    with eng.begin() as conn:
        for list_id, target in companions.items():
            newest = sorted(files.get(list_id, []), key=lambda f: f.get("fetched_at") or "")
            if newest:
                d, _ = _document(conn, archive, list_id, newest[-1], key)
                removed_on[target] = {code_text(r): r.ends for r in d.rows if r.code and r.ends}
        for list_id, e in entries.items():
            if list_id in companions:
                continue
            conn.execute(delete(db.lists).where(db.lists.c.list_id == list_id))
            conn.execute(db.lists.insert().values(
                list_id=list_id, payer=e["payer"],
                    name=e.get("name") or e["product"], product=e["product"], title=e["title"],
                source=e.get("page") or e.get("url")))  # fmt: skip
        for list_id, found in files.items():
            if list_id not in entries or list_id in companions:
                continue
            docs: list[DocResult] = []
            extracted = 0
            for f in found:
                d, new = _document(conn, archive, list_id, f, key)
                docs.append(d)
                extracted += new
            # one version per effective date: the file with more codes. A file with no codes
            # (a summary posted where the list was) isn't a version of the list.
            by_date: dict[str, DocResult] = {}
            empty = []
            for d in docs:
                if not any(r.code for r in d.rows):
                    empty.append(d)
                    continue
                k = d.effective or ""
                if k not in by_date or len(d.rows) > len(by_date[k].rows):
                    by_date[k] = d
            # a version that looks broken is held from customers until the owner releases it;
            # a new file with no codes is reported (the list may have moved or changed layout)
            passed, held, fresh = guard.screen(conn, list_id, [*by_date.values(), *empty])
            files_in_order = sorted((d for d in passed if d not in empty),
                                    key=lambda d: d.effective or "")  # fmt: skip
            # a list that dates its rows: each file as of each date it gives, until the next file
            versions = []
            conn.execute(
                delete(db.requirements).where(
                    db.requirements.c.list_id == list_id, db.requirements.c.doc_id.like("%@%")
                )
            )
            conn.execute(delete(db.documents).where(
                db.documents.c.list_id == list_id, db.documents.c.doc_id.like("%@%")))  # fmt: skip
            for n, d in enumerate(files_in_order):
                nxt = files_in_order[n + 1].effective if n + 1 < len(files_in_order) else None
                views = dated_views(d, nxt)
                versions += views or [d]
                f = next(x for x in found if f"{list_id}-{x['sha256'][:12]}" == d.doc_id)
                for v in views:
                    s = v.summary()
                    conn.execute(db.documents.insert().values(
                        doc_id=v.doc_id, list_id=list_id, sha256=f["sha256"], file=f["file"],
                        url=f["url"], label=f.get("label", ""), title=v.title,
                        effective=v.effective, effective_source=v.effective_source,
                        updated=v.updated, pages=v.pages, rows=s["rows"],
                        distinct_codes=s["distinct_codes"], accepted=s["accepted"],
                        review=s["review"], first_seen=f.get("fetched_at"), extractor=key,
                        current=False, tokens=""))  # fmt: skip
                    if v.rows:
                        conn.execute(db.requirements.insert(), [
                            {**{k: val for k, val in r.to_dict().items() if k != "code_end"},
                             "code_end": r.code_end, "list_id": list_id, "doc_id": v.doc_id}
                            for r in v.rows])  # fmt: skip
            in_effect = [d for d in versions if (d.effective or "") <= today.isoformat()]
            current = (in_effect or versions[:1])[-1] if versions else None
            conn.execute(
                db.documents.update()
                .where(db.documents.c.list_id == list_id)
                .values(current=False, version=False)
            )
            if versions:
                conn.execute(
                    db.documents.update()
                    .where(db.documents.c.doc_id.in_([d.doc_id for d in versions]))
                    .values(version=True)
                )  # fmt: skip
            if current is not None:
                conn.execute(db.documents.update().where(
                    db.documents.c.doc_id == current.doc_id).values(current=True))  # fmt: skip
            found_changes = history(versions, list_id, today, removed_on.get(list_id))
            conn.execute(delete(db.changes).where(db.changes.c.list_id == list_id))
            if found_changes:
                conn.execute(db.changes.insert(), [
                    {k: v for k, v in c.to_dict().items() if k != "upcoming"}
                    for c in found_changes])  # fmt: skip
            summary[list_id] = {
                "versions": [(d.effective, d.doc_id) for d in versions],
                "current": current.doc_id if current else None,
                "codes": len({code_text(r) for r in current.rows if r.code}) if current else 0,
                "extracted_now": extracted,
                "checked_now": fresh,
                "held": held,
                "changes": len(found_changes),
            }
    return summary
