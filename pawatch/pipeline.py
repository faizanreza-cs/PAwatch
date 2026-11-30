"""From downloaded files to the database: extract each new version, pick one version per
effective date, compare consecutive versions, and mark the version in effect today.

A document is extracted once per version of the extraction code (``extractor_key``): a run with
nothing new reads every version back from the database. A payer may post two files for one
date; the one with more codes is that date's version.
"""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import delete, select

from pawatch import db
from pawatch.changes import history
from pawatch.document import DocResult, Row, extract_document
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
        else:
            files[e["sha256"]]["label"] = files[e["sha256"]]["label"] or e.get("label", "")
    return {k: list(v.values()) for k, v in out.items()}


def _from_db(conn: Any, doc: dict[str, Any]) -> DocResult:
    rows = []
    q = (select(db.requirements).where(db.requirements.c.doc_id == doc["doc_id"])
         .order_by(db.requirements.c.id))  # fmt: skip
    for r in conn.execute(q).mappings():
        rows.append(Row(r["doc_id"], r["page"], r["y"], r["category"], r["detail"], r["code"],
                        r["code_end"], r["kind"], r["marker"], r["requirement"], r["vendor"],
                        r["note"], r["row_effective"], r["evidence"], r["confidence"],
                        r["accepted"], [x for x in r["reasons"].split("; ") if x]))  # fmt: skip
    return DocResult(doc["doc_id"], doc["file"], doc["title"], doc["effective"],
                     doc["effective_source"], doc["updated"], doc["pages"], 0, rows, 0.0,
                     set(doc["tokens"].split()))  # fmt: skip


def build(sources: Path, archive: Path, url: str | None = None,
          today: date | None = None) -> dict[str, Any]:  # fmt: skip
    """Bring the database up to date with the archive. Returns what was done, per list."""
    today = today or date.today()
    key = extractor_key()
    eng = db.engine(url)
    entries = {e["list_id"]: e for e in yaml.safe_load(sources.read_text()) or []}
    files = _files(read_ledger(archive))
    summary: dict[str, Any] = {}
    with eng.begin() as conn:
        for list_id, e in entries.items():
            conn.execute(delete(db.lists).where(db.lists.c.list_id == list_id))
            conn.execute(db.lists.insert().values(
                list_id=list_id, payer=e["payer"],
                    name=e.get("name") or e["product"], product=e["product"], title=e["title"],
                source=e.get("page") or e.get("url")))  # fmt: skip
        for list_id, found in files.items():
            if list_id not in entries:
                continue
            docs: list[DocResult] = []
            extracted = 0
            for f in found:
                doc_id = f"{list_id}-{f['sha256'][:12]}"
                have = conn.execute(select(db.documents).where(
                    db.documents.c.doc_id == doc_id)).mappings().first()  # fmt: skip
                if have and have["extractor"] == key:
                    docs.append(_from_db(conn, dict(have)))
                    continue
                d = extract_document(archive / "files" / f["file"], doc_id)
                if d.effective is None and f.get("effective_hint"):
                    d.effective, d.effective_source = f["effective_hint"], "link"
                extracted += 1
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
                docs.append(d)
            # one version per effective date: the file with more codes
            by_date: dict[str, DocResult] = {}
            for d in docs:
                k = d.effective or ""
                if k not in by_date or len(d.rows) > len(by_date[k].rows):
                    by_date[k] = d
            versions = sorted(by_date.values(), key=lambda d: d.effective or "")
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
            found_changes = history(versions, list_id, today)
            conn.execute(delete(db.changes).where(db.changes.c.list_id == list_id))
            if found_changes:
                conn.execute(db.changes.insert(), [
                    {k: v for k, v in c.to_dict().items() if k != "upcoming"}
                    for c in found_changes])  # fmt: skip
            summary[list_id] = {
                "versions": [(d.effective, d.doc_id) for d in versions],
                "current": current.doc_id if current else None,
                "extracted_now": extracted,
                "changes": len(found_changes),
            }
    return summary
