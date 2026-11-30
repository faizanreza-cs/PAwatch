"""Check rows against the page they came from.

* ``inspect``: how the reader sees a page: the header's columns, each body line split into
  columns, and where rows start.
* ``sample``: accepted rows drawn at random, each printed beside its source line, to check by
  eye. Real lists come with no answer key, so this is how accuracy on them is measured.
"""

from __future__ import annotations

import random
from pathlib import Path

from pawatch import codes as codes_mod
from pawatch import layout
from pawatch.document import Row, extract_document
from pawatch.pdf import load


def inspect(path: str | Path, page_numbers: list[int], width: int = 44) -> list[str]:
    pages = load(path)
    out: list[str] = []
    last = None
    for page in pages:
        lines = [ln for ln in page.lines if not layout._boilerplate(ln)]
        lay, start = None, 0
        for i in range(len(lines)):
            found = layout.header(lines, i, page.width, 0, page.rules)
            if found:
                lay, start = found[0], found[1] + 1
                break
        carried = lay is None and last is not None
        lay = lay or last
        last = lay
        if page.number not in page_numbers:
            continue
        out.append(f"=== page {page.number} of {len(pages)}"
                   f"{' (no header: the last one carried)' if carried else ''}"
                   f"; rules at {[round(r) for r in page.rules]}")  # fmt: skip
        if lay is None:
            out += [f"  {round(ln.top):>4}  {ln.text[:110]}" for ln in lines]
            continue
        out.append(
            "  columns: "
            + " | ".join(
                f"{c.role} @{round(c.x0)}-{round(c.x1)} ('{c.title[:30]}')" for c in lay.columns
            )
        )
        body = [layout.split(ln, lay) for ln in lines[start:]]
        code_lines = {k for k, c in enumerate(body) if codes_mod.find(c.get("codes"))}
        starts, _ = layout._row_starts(body, code_lines, page.rules, page.sheet, lay.code_first)
        roles = [c.role for c in lay.columns]
        for k, c in enumerate(body):
            mark = "ROW" if k in starts else "   "
            cells = " | ".join(c.get(r)[:width].ljust(width if r != roles[-1] else 0)
                               for r in roles)  # fmt: skip
            out.append(f"  {round(c.top):>4} {mark} {cells}")
    return out


def sample(rows: list[Row], n: int = 60, seed: int = 1, accepted: bool = True) -> list[Row]:
    pool = [r for r in rows if r.code and r.accepted == accepted]
    return random.Random(seed).sample(pool, min(n, len(pool)))


def report(path: str | Path, n: int = 60, seed: int = 1) -> list[str]:
    doc = extract_document(path)
    out = [f"{doc.doc_id}: {len(doc.rows)} rows; {n} accepted rows drawn (seed {seed})"]
    for r in sorted(sample(doc.rows, n, seed), key=lambda r: (r.page, r.y)):
        code = (r.code or "") + (f"-{r.code_end}" if r.code_end else "") + r.marker
        what = r.requirement + (f", vendor {r.vendor}" if r.vendor else "")
        out.append(f"p.{r.page:<3} {code:<12} {what:<28} | {r.category[:60]}")
        if r.detail:
            out.append(f"{'':16}detail: {r.detail[:100]}")
        out.append(f"{'':16}line:   {r.evidence.split(' | ', 1)[-1][:100]}")
    return out
