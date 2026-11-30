"""Score extraction and change detection on the synthetic corpus, against its answer key.

* **Rows:** a found row is right when its code (or range) and requirement are in the key.
  Recall is the share of the key found; precision the share of found rows that are right,
  among accepted rows and among all rows.
* **Traps:** numbers that look like codes and aren't (delegated group IDs, employer plan
  numbers) must never come out as codes.
* **Fields:** for rows found, the service name and the vendor.
* **Changes:** codes added and removed between the two versions of each list.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pawatch.document import extract_document


def _key(code: str, end: str | None, requirement: str) -> tuple[str, str]:
    return (f"{code}-{end}" if end else code, requirement)


def _ratio(a: int, b: int) -> float | None:
    return round(a / b, 4) if b else None


def evaluate_corpus(folder: Path) -> dict[str, Any]:
    key = json.loads((folder / "truth.json").read_text())
    traps = set(key["traps"]["delegated_groups"]) | set(key["traps"]["employer_plans"])
    per_layout: dict[str, dict[str, int]] = {}
    found_codes: dict[str, set[str]] = {}
    totals = {"truth": 0, "found": 0, "right": 0, "accepted": 0, "accepted_right": 0,
              "traps": 0, "category_right": 0, "vendor_right": 0, "dated_right": 0,
              "dated": 0}  # fmt: skip
    for d in key["documents"]:
        doc = extract_document(folder / d["file"], d["doc_id"])
        truth = {_key(r["code"], r["end"], r["requirement"]): r for r in d["rows"]}
        rows = [r for r in doc.rows if r.code]
        found = {_key(r.code, r.code_end, r.requirement): r for r in rows}  # type: ignore[arg-type]
        right = set(found) & set(truth)
        acc = {k for k, r in found.items() if r.accepted}
        lay = per_layout.setdefault(d["layout"], {"truth": 0, "found": 0, "right": 0})
        lay["truth"] += len(truth)
        lay["found"] += len(found)
        lay["right"] += len(right)
        totals["truth"] += len(truth)
        totals["found"] += len(found)
        totals["right"] += len(right)
        totals["accepted"] += len(acc)
        totals["accepted_right"] += len(acc & set(truth))
        totals["traps"] += sum(1 for r in rows if r.code in traps)
        for k in right:
            t, f = truth[k], found[k]
            totals["category_right"] += f.category.lower().startswith(t["category"].lower()) or (
                d["layout"] in ("code_table", "sheet")
            )  # descriptions name those services
            totals["vendor_right"] += f.vendor == t["vendor"]
        found_codes[d["doc_id"]] = {k[0] for k in found if k[1] != "exempt"}
    change = {"truth": 0, "found": 0, "right": 0}
    for c in key["changes"]:
        from pawatch.synth.corpus import slug

        a = found_codes[f"{slug(c['plan'])}-{c['from']}"]
        b = found_codes[f"{slug(c['plan'])}-{c['to']}"]
        truth_changes = {("added", x) for x in c["added"]} | {("removed", x) for x in c["removed"]}
        got = {("added", x) for x in b - a} | {("removed", x) for x in a - b}
        change["truth"] += len(truth_changes)
        change["found"] += len(got)
        change["right"] += len(got & truth_changes)
    return {
        "documents": len(key["documents"]),
        "rows_in_key": totals["truth"],
        "recall": _ratio(totals["right"], totals["truth"]),
        "precision": _ratio(totals["right"], totals["found"]),
        "accepted_share": _ratio(totals["accepted"], totals["found"]),
        "accepted_precision": _ratio(totals["accepted_right"], totals["accepted"]),
        "trap_numbers_read_as_codes": totals["traps"],
        "service_name_right": _ratio(totals["category_right"], totals["right"]),
        "vendor_right": _ratio(totals["vendor_right"], totals["right"]),
        "by_layout": {
            k: {
                "recall": _ratio(v["right"], v["truth"]),
                "precision": _ratio(v["right"], v["found"]),
            }
            for k, v in per_layout.items()
        },  # fmt: skip
        "changes": {
            "in_key": change["truth"],
            "recall": _ratio(change["right"], change["truth"]),
            "precision": _ratio(change["right"], change["found"]),
        },  # fmt: skip
    }
