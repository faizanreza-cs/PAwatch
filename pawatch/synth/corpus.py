"""Generate the synthetic corpus: two versions of each fictional plan's list, and the answer
key (``truth.json``) with every row and every change."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pawatch.synth import render, truth

VERSIONS = (("2026-07-01", "July 1, 2026", "June 2, 2026"),
            ("2027-01-01", "January 1, 2027", "November 2, 2026"))  # fmt: skip


def slug(name: str) -> str:
    return name.lower().replace(" ", "-")


def build(out: Path, seed: int = 7) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=True)
    docs: list[dict[str, Any]] = []
    changes: list[dict[str, Any]] = []
    for k, plan in enumerate(truth.plans(seed)):
        v2, diff = truth.revise(plan, seed * 100 + k)
        for version, (iso, long, revision) in zip((plan, v2), VERSIONS, strict=True):
            doc_id = f"{slug(plan.name)}-{iso}"
            ext = ".xlsx" if plan.layout == "sheet" else ".pdf"
            path = out / f"{doc_id}{ext}"
            if plan.layout == "sheet":
                render.sheet(version, path, iso)
            else:
                render.pdf(version, path, long, revision)
            docs.append({"doc_id": doc_id, "file": path.name, "plan": plan.name,
                         "layout": plan.layout, "product": plan.product, "effective": iso,
                         "rows": truth.answer(version)})  # fmt: skip
        changes.append({"plan": plan.name, "from": VERSIONS[0][0], "to": VERSIONS[1][0], **diff})
    key = {"seed": seed, "documents": docs, "changes": changes,
           "traps": {"delegated_groups": truth.DELEGATED_GROUPS,
                     "employer_plans": truth.EMPLOYER_PLANS}}  # fmt: skip
    (out / "truth.json").write_text(json.dumps(key, indent=1))
    return key
