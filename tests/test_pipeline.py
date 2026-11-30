"""The build: synthetic lists as an archive, into a database, with the right versions and
changes."""

import hashlib
import json
import shutil
from datetime import date

from sqlalchemy import select

from pawatch import db
from pawatch.pipeline import build
from pawatch.synth import corpus


def build_archive(tmp_path):
    """The synthetic corpus as a downloaded archive, built into a fresh database; its URL."""
    syn = tmp_path / "syn"
    key = corpus.build(syn, seed=7)
    archive = tmp_path / "archive"
    (archive / "files").mkdir(parents=True)
    entries, ledger = [], []
    for d in key["documents"]:
        list_id = corpus.slug(d["plan"])
        body = (syn / d["file"]).read_bytes()
        sha = hashlib.sha256(body).hexdigest()
        name = f"{list_id}-{sha[:12]}{(syn / d['file']).suffix}"
        shutil.copy(syn / d["file"], archive / "files" / name)
        ledger.append(
            {
                "list_id": list_id,
                "url": f"https://x.org/{d['file']}",
                "status": "ok",
                "label": "",
                "file": name,
                "sha256": sha,
                "fetched_at": "2026-11-30",
                "effective_hint": d["effective"],
            }
        )
        if list_id not in {e["list_id"] for e in entries}:
            entries.append(
                {
                    "list_id": list_id,
                    "payer": d["plan"],
                    "product": d["product"],
                    "title": "t",
                    "url": "https://x.org",
                }
            )
    (archive / "ledger.jsonl").write_text("\n".join(json.dumps(x) for x in ledger))
    sources = tmp_path / "sources.yaml"
    sources.write_text(json.dumps(entries))  # JSON is YAML
    url = f"sqlite:///{tmp_path / 'db.sqlite'}"
    build(sources, archive, url, today=date(2026, 11, 30))
    return url


def test_build_from_an_archive(tmp_path):
    url = build_archive(tmp_path)
    key = json.loads((tmp_path / "syn" / "truth.json").read_text())
    sources, archive = tmp_path / "sources.yaml", tmp_path / "archive"
    out = build(sources, archive, url, today=date(2026, 11, 30))
    assert all(v["extracted_now"] == 0 for v in out.values())  # read back, not again
    want = {
        (corpus.slug(c["plan"]), kind, code)
        for c in key["changes"]
        for kind in ("added", "removed")
        for code in c[kind]
    }
    with db.engine(url).connect() as conn:
        found = conn.execute(
            select(
                db.changes.c.list_id, db.changes.c.change, db.changes.c.code, db.changes.c.confirmed
            )
        ).all()
        current = conn.execute(
            select(db.documents.c.doc_id, db.documents.c.effective).where(db.documents.c.current)
        ).all()
    assert {(lst, k, c) for lst, k, c, _ in found if k in ("added", "removed")} == want
    # the second versions also move a service to eviCore
    assert {lst for lst, k, _, _ in found if k == "vendor"} == {
        "northwind-health-plan",
        "riverbend-health",
    }
    assert all(ok for *_, ok in found)
    assert {e for _, e in current} == {"2026-07-01"}  # the 2027 lists aren't in effect yet
    again = build(sources, archive, url, today=date(2026, 11, 30))
    assert all(v["extracted_now"] == 0 for v in again.values())


def test_a_file_with_no_codes_is_not_a_version(tmp_path):
    # a payer posts a one-page summary where its list was: it changes nothing
    from reportlab.pdfgen import canvas

    url = build_archive(tmp_path)
    sources, archive = tmp_path / "sources.yaml", tmp_path / "archive"
    with db.engine(url).connect() as conn:
        before = set(conn.execute(select(db.changes.c.list_id, db.changes.c.code)).all())
    list_id = json.loads(sources.read_text())[0]["list_id"]
    pdf = archive / "files" / f"{list_id}-summary.pdf"
    c = canvas.Canvas(str(pdf))
    c.drawString(72, 720, "Prior authorization summary: call the number on the member's card.")
    c.save()
    sha = hashlib.sha256(pdf.read_bytes()).hexdigest()
    entry = {"list_id": list_id, "url": "https://x.org/summary.pdf", "status": "ok",
             "label": "", "file": pdf.name, "sha256": sha, "fetched_at": "2026-11-30"}  # fmt: skip
    with (archive / "ledger.jsonl").open("a") as f:
        f.write("\n" + json.dumps(entry))
    out = build(sources, archive, url, today=date(2026, 11, 30))
    assert all(d != f"{list_id}-{sha[:12]}" for _, d in out[list_id]["versions"])
    with db.engine(url).connect() as conn:
        after = set(conn.execute(select(db.changes.c.list_id, db.changes.c.code)).all())
    assert after == before
