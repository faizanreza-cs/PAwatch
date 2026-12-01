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
    # and the owner hears of it: a list's page may now hold something else
    assert out[list_id]["held"][0][1].startswith("no codes read")
    with db.engine(url).connect() as conn:
        after = set(conn.execute(select(db.changes.c.list_id, db.changes.c.code)).all())
    assert after == before


def _add_file(archive, list_id, pdf, effective):
    sha = hashlib.sha256(pdf.read_bytes()).hexdigest()
    name = f"{list_id}-{sha[:12]}.pdf"
    pdf.rename(archive / "files" / name)
    entry = {"list_id": list_id, "url": f"https://x.org/{name}", "status": "ok", "label": "",
             "file": name, "sha256": sha, "fetched_at": "2026-12-01",
             "effective_hint": effective}  # fmt: skip
    with (archive / "ledger.jsonl").open("a") as f:
        f.write("\n" + json.dumps(entry))
    return f"{list_id}-{sha[:12]}"


def _code_table(path, codes):
    """A list the reader reads well, with only these codes: what a missed table looks like."""
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path))
    c.drawString(72, 720, "Code")
    c.drawString(160, 720, "Description")
    for n, code in enumerate(codes):
        c.drawString(72, 700 - 18 * n, code)
        c.drawString(160, 700 - 18 * n, f"Service {n + 1}")
    c.save()


def test_a_broken_reading_is_held_until_released(tmp_path):
    # a payer redesigns its list and the reader finds 2 of its 88 codes: customers must not be
    # told the other 86 stopped needing prior authorization
    from pawatch import guard

    url = build_archive(tmp_path)
    sources, archive = tmp_path / "sources.yaml", tmp_path / "archive"
    list_id = "northwind-health-plan"
    with db.engine(url).connect() as conn:
        before = set(conn.execute(select(db.changes.c.change, db.changes.c.code).where(
            db.changes.c.list_id == list_id)).all())  # fmt: skip
        codes = [c for (c,) in conn.execute(select(db.requirements.c.code).where(
            db.requirements.c.list_id == list_id, db.requirements.c.code.is_not(None),
            db.requirements.c.code_end.is_(None)).limit(2))]  # fmt: skip
    _code_table(tmp_path / "broken.pdf", codes)
    doc_id = _add_file(archive, list_id, tmp_path / "broken.pdf", "2027-06-01")
    out = build(sources, archive, url, today=date(2026, 12, 1))
    assert [d for d, _ in out[list_id]["held"]] == [doc_id]
    assert "removed" in out[list_id]["held"][0][1]
    assert all(d != doc_id for _, d in out[list_id]["versions"])
    with db.engine(url).begin() as conn:
        after = set(conn.execute(select(db.changes.c.change, db.changes.c.code).where(
            db.changes.c.list_id == list_id)).all())  # fmt: skip
        assert after == before  # nothing reaches customers
        problems = guard.record_run(conn, out)
        assert [p.split(":")[0] for p in problems] == [list_id]
        assert [h["doc_id"] for h in guard.holds(conn)] == [doc_id]
    # still held on the next run, without being checked again
    again = build(sources, archive, url, today=date(2026, 12, 1))
    assert again[list_id]["held"] == out[list_id]["held"]
    with db.engine(url).begin() as conn:
        assert guard.release(conn, doc_id, "checked against the payer's page")
    released = build(sources, archive, url, today=date(2026, 12, 1))
    assert released[list_id]["held"] == []
    assert any(d == doc_id for _, d in released[list_id]["versions"])
    with db.engine(url).connect() as conn:
        removed = conn.execute(select(db.changes.c.code).where(
            db.changes.c.list_id == list_id, db.changes.c.change == "removed",
            db.changes.c.to_doc == doc_id)).all()  # fmt: skip
    assert len(removed) > 30  # once released, the removals are reported


def test_the_run_report(tmp_path):
    from types import SimpleNamespace

    from pawatch import guard

    url = build_archive(tmp_path)
    sources, archive = tmp_path / "sources.yaml", tmp_path / "archive"
    out = build(sources, archive, url, today=date(2026, 12, 1))
    fetched = [SimpleNamespace(list_id="bluefield-care", status="error", url="https://x.org/p",
                               detail="ConnectTimeout")]  # fmt: skip
    with db.engine(url).begin() as conn:
        problems = guard.record_run(conn, out, fetched, run="2026-12-01T11:10:00+00:00")
        rows = {r.list_id: r for r in conn.execute(select(db.runs)).all()}
    assert problems == ["bluefield-care: failed: error https://x.org/p: ConnectTimeout"]
    assert rows["bluefield-care"].status == "failed"
    assert {r.status for k, r in rows.items() if k != "bluefield-care"} == {"ok"}
    assert all(r.codes for r in rows.values())


def test_drift_rules():
    from pawatch.document import DocResult, Row
    from pawatch.guard import drift

    def doc(codes, effective, starts=None, review=0):
        rows = [Row("d", 1, 0, "Svc", "", c, None, "cpt", "", "prior_auth", "", "", None, "",
                    accepted=n >= review, starts=starts) for n, c in enumerate(codes)]  # fmt: skip
        return DocResult("d", "d.pdf", "", effective, "text", None, 1, 0, rows, 0.0)

    old = doc([f"{27000 + n}" for n in range(100)], "2026-07-01")
    assert drift(doc([], "2026-10-01"), old).startswith("no codes read")
    assert "wait for review" in drift(doc([f"{27000 + n}" for n in range(100)], "2026-10-01",
                                          review=5), old)  # fmt: skip
    assert "removed" in drift(doc([f"{27000 + n}" for n in range(60)], "2026-10-01"), old)
    assert drift(doc([f"{27000 + n}" for n in range(80)], "2026-10-01"), old) == ""
    # 60 new codes the list itself dates from its new date: explained, not held
    grown = doc([f"{27000 + n}" for n in range(160)], "2026-10-01", starts="2026-10-01")
    assert drift(grown, old) == ""
