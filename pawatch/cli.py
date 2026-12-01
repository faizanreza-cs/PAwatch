"""Command line: ``pawatch sync | build | digest | serve | extract | inspect | audit | changes |
corpus | evaluate``."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path


def _pages(spec: str) -> list[int]:
    out: list[int] = []
    for part in spec.split(","):
        a, _, b = part.partition("-")
        out += list(range(int(a), int(b or a) + 1))
    return out


def _tell_owner(problems: list[str]) -> None:
    """Email the owner (``PAWATCH_OWNER_EMAIL``) what failed or was held in this run."""
    import os

    to = os.environ.get("PAWATCH_OWNER_EMAIL", "").strip()
    if not to:
        return
    from pawatch.web import mail

    text = ("The daily run found something to check. Nothing held reaches customers until you "
            "release it (pawatch release DOC_ID).\n\n" + "\n".join(problems))  # fmt: skip
    mail.send(to, f"PAwatch: {len(problems)} list(s) to check", text)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="pawatch", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract", help="read a payer's PA list (PDF, Excel or CSV) into rows")
    e.add_argument("file")
    e.add_argument("--out", help="write the rows to this CSV file")
    i = sub.add_parser("inspect", help="show how pages of a list are read")
    i.add_argument("file")
    i.add_argument("--pages", default="1", help="e.g. 5 or 5-7,12")
    a = sub.add_parser("audit", help="print accepted rows beside their source line, to check")
    a.add_argument("file")
    a.add_argument("--n", type=int, default=60)
    a.add_argument("--seed", type=int, default=1)
    ch = sub.add_parser("changes", help="what changed between two versions of a list")
    ch.add_argument("old")
    ch.add_argument("new")
    ch.add_argument("--today", help="YYYY-MM-DD (default: today), for upcoming changes")
    ch.add_argument("--out", help="write the changes to this CSV file")
    sy = sub.add_parser("sync", help="download new versions of the listed PA lists, then build")
    sy.add_argument("--sources", default="sources/example.yaml")
    sy.add_argument("--archive", default="data/archive")
    sy.add_argument("--only", nargs="*", help="list_ids to sync")
    bd = sub.add_parser("build", help="extract new versions into the database, find changes")
    bd.add_argument("--sources", default="sources/example.yaml")
    bd.add_argument("--archive", default="data/archive")
    rl = sub.add_parser("release", help="release a held file, after checking it by eye")
    rl.add_argument("doc_id")
    rl.add_argument("--note", default="", help="what was checked")
    sub.add_parser("holds", help="files held from customers, waiting for the owner")
    ck = sub.add_parser("check", help="re-read the archive and compare with a saved snapshot")
    ck.add_argument("--archive", default="data/archive")
    ck.add_argument("--snapshot", default="data/snapshot")
    ck.add_argument("--save", action="store_true", help="save this reading as the snapshot")
    dg = sub.add_parser("digest", help="email each account the changes to its codes, once")
    dg.add_argument("--dry", action="store_true", help="count what would be sent; send nothing")
    sv = sub.add_parser("serve", help="run the web app")
    sv.add_argument("--port", type=int, default=8000)
    sv.add_argument("--host", default="127.0.0.1")
    c = sub.add_parser("corpus", help="generate the synthetic lists and their answer key")
    c.add_argument("--out", default="data/synthetic")
    c.add_argument("--seed", type=int, default=7)
    ev = sub.add_parser("evaluate", help="extract the synthetic lists and score them")
    ev.add_argument("--corpus", default="data/synthetic")
    args = p.parse_args(argv)

    if args.cmd == "extract":
        from pawatch.document import extract_document

        doc = extract_document(args.file)
        print(json.dumps(doc.summary(), indent=2))
        if args.out:
            rows = [r.to_dict() for r in doc.rows]
            with open(args.out, "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["doc_id"])
                w.writeheader()
                w.writerows(rows)
            print(f"{len(rows)} rows -> {args.out}")
        return 0
    if args.cmd == "inspect":
        from pawatch.audit import inspect

        print("\n".join(inspect(args.file, _pages(args.pages))))
        return 0
    if args.cmd == "audit":
        from pawatch.audit import report

        print("\n".join(report(args.file, args.n, args.seed)))
        return 0
    if args.cmd == "changes":
        from datetime import date

        from pawatch.changes import compare
        from pawatch.document import extract_document

        old, new = extract_document(args.old), extract_document(args.new)
        today = date.fromisoformat(args.today) if args.today else None
        found = compare(old, new, new.doc_id, today)
        print(f"{old.doc_id} ({old.effective}) -> {new.doc_id} ({new.effective}): "
              f"{len(found)} changes")  # fmt: skip
        for chg in found:
            when = "upcoming" if chg.upcoming else "in effect"
            ok = "confirmed" if chg.confirmed else "check: " + "; ".join(chg.reasons)
            print(
                f"  {chg.change:<11} {chg.code:<12} {(chg.before or '-'):<14} -> "
                f"{(chg.after or '-'):<14} p.{chg.page:<3} {when:<9} {ok:<10} | "
                f"{chg.category[:50]}"
            )
        if args.out:
            rows = [chg.to_dict() for chg in found]
            with open(args.out, "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["code"])
                w.writeheader()
                w.writerows(rows)
        return 0
    if args.cmd in ("sync", "build"):
        from pawatch import db, guard
        from pawatch.pipeline import build

        run = guard.now()
        fetched = []
        if args.cmd == "sync":
            from pawatch.fetch import fetch

            fetched = fetch(Path(args.sources), Path(args.archive), args.only)
            for r in fetched:
                print(f"  {r.list_id:<18} {r.status:<13} {r.effective_hint or '':<10} "
                      f"{(r.label or r.url)[:70]} {r.detail}")  # fmt: skip
        summary = build(Path(args.sources), Path(args.archive))
        with db.engine().begin() as conn:
            problems = guard.record_run(conn, summary, fetched, run)
        print(json.dumps(summary, indent=1))
        if problems:
            print("PROBLEMS:\n  " + "\n  ".join(problems))
            _tell_owner(problems)
        return 0
    if args.cmd in ("release", "holds"):
        from pawatch import db, guard

        with db.engine().begin() as conn:
            if args.cmd == "release":
                done = guard.release(conn, args.doc_id, args.note)
                print("released: a version from the next build" if done else "no such file")
                return 0 if done else 1
            for h in guard.holds(conn):
                print(f"{h['doc_id']:<40} {h['checked']}  {h['reason']}")
        return 0
    if args.cmd == "check":
        from pawatch.check import check

        diffs = check(Path(args.archive), Path(args.snapshot), save=args.save)
        return 1 if diffs else 0
    if args.cmd == "digest":
        from pawatch import db
        from pawatch.web import digest

        with db.engine().begin() as conn:
            print(json.dumps(digest.run(conn, dry=args.dry)))
        return 0
    if args.cmd == "serve":
        import uvicorn

        uvicorn.run("pawatch.web.app:app", host=args.host, port=args.port)
        return 0
    if args.cmd == "corpus":
        from pawatch.synth import corpus

        truth = corpus.build(Path(args.out), seed=args.seed)
        print(f"{len(truth['documents'])} synthetic lists -> {args.out}")
        return 0
    if args.cmd == "evaluate":
        from pawatch.evaluate import evaluate_corpus

        print(json.dumps(evaluate_corpus(Path(args.corpus)), indent=2))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
