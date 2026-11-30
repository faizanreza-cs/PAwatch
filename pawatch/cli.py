"""Command line: ``pawatch extract | inspect | audit | corpus | evaluate``."""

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
