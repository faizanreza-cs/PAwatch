"""Before the service moves to a new version of the reader: re-read every archived file and
compare with the snapshot of the last reading. Any file whose rows differ is printed, so a
change to the reader can't quietly change what customers are told."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pawatch.document import extract_document

_SUFFIXES = {".pdf", ".xlsx", ".xls", ".csv"}


def _reading(path: Path) -> dict[str, Any]:
    d = extract_document(path)
    rows = sorted(
        [str(x or "") for x in (r.code, r.code_end, r.category, r.requirement, r.vendor,
                                r.page, r.note, r.starts, r.ends, r.evidence)]
        for r in d.rows
    )  # fmt: skip
    return {"effective": d.effective, "rows": len(d.rows), "review": d.summary()["review"],
            "table": rows}  # fmt: skip


def check(archive: Path, snapshot: Path, save: bool = False) -> list[str]:
    """The files that read differently from the snapshot (none when saving one)."""
    snapshot.mkdir(parents=True, exist_ok=True)
    diffs = []
    for f in sorted(p for p in (archive / "files").iterdir() if p.suffix.lower() in _SUFFIXES):
        now = _reading(f)
        saved = snapshot / f"{f.stem}.json"
        if save or not saved.exists():
            saved.write_text(json.dumps(now))
            print(f"saved    {f.stem}: {now['rows']} rows, {now['review']} in review")
            continue
        before = json.loads(saved.read_text())
        if before == now:
            print(f"same     {f.stem}")
            continue
        diffs.append(f.stem)
        old = {tuple(r) for r in before["table"]}
        new = {tuple(r) for r in now["table"]}
        print(f"DIFFERS  {f.stem}: rows {before['rows']} -> {now['rows']}, review "
              f"{before['review']} -> {now['review']}, date {before['effective']} -> "
              f"{now['effective']}")  # fmt: skip
        for r in sorted(old - new)[:5]:
            print("   -", " | ".join(r[:9]))
        for r in sorted(new - old)[:5]:
            print("   +", " | ".join(r[:9]))
    return diffs
