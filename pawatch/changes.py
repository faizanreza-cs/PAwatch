"""What changed between two versions of a payer's list: the codes that start needing prior
authorization, the ones that stop, and the ones whose requirement or vendor moves.

* **Ranges count.** A code the new list prints inside a range the old one printed ("27130"
  under "27130-27134") hasn't been added, and the other way round.
* **A change is confirmed** when the rows it rests on were accepted and, for an added or
  removed code, the code appears nowhere in the other version's text. That second test is
  independent of how the tables were read: a code missed in one version (a row the reader got
  wrong) still appears in that version's text, so it can't pass as a removal.
* **Upcoming:** a list posted before its effective date ("effective January 1, 2027") gives
  changes that haven't happened yet, which is when they're worth knowing.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

from pawatch.codes import Code
from pawatch.document import DocResult, Row


@dataclass
class Change:
    list_id: str
    code: str
    change: str  # added | removed | requirement | vendor
    before: str | None
    after: str | None
    category: str
    from_doc: str
    to_doc: str
    effective: str | None
    upcoming: bool
    confirmed: bool
    page: int | None  # where to see it: the new list for added and changed, the old for removed
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["reasons"] = "; ".join(self.reasons)
        return d


def code_text(r: Row) -> str:
    return f"{r.code}-{r.code_end}" if r.code_end else str(r.code)


def _required(doc: DocResult) -> dict[str, list[Row]]:
    out: dict[str, list[Row]] = {}
    for r in doc.rows:
        if r.code and r.requirement != "exempt":
            out.setdefault(code_text(r), []).append(r)
    return out


def _ranges(rows: dict[str, list[Row]]) -> list[Code]:
    return [Code(rs[0].code or "", rs[0].kind, rs[0].code_end)
            for rs in rows.values() if rs[0].code_end]  # fmt: skip


def _inside(code: str, ranges: list[Code], codes: set[str] | None = None) -> bool:
    """A code inside one of the other version's ranges; or a range whose first and last codes
    the other version lists ("70551-70553" printed as 70551, 70552, 70553)."""
    if "-" in code:
        start, end = code.split("-", 1)
        known = codes or set()
        return all(c in known or any(r.contains(c) for r in ranges) for c in (start, end))
    return any(r.contains(code) for r in ranges)


def _first(rows: list[Row]) -> Row:
    return min(rows, key=lambda r: (r.page, r.y))


def _dated(doc: DocResult, code: str, starting: bool) -> str | None:
    """The date the list itself prints for a code that it lists but that isn't in effect on the
    version's date: when it starts (``starting``) or when it ended."""
    starts, ends = doc.printed.get(code, (None, None))
    day = doc.effective or ""
    if starting and starts and starts > day:
        return starts
    if not starting and ends and ends <= day:
        return ends
    return None


def compare(a: DocResult, b: DocResult, list_id: str, today: date | None = None,
            removed_on: dict[str, str] | None = None) -> list[Change]:  # fmt: skip
    """Changes from version ``a`` to the next version ``b`` of one list.

    Each added or removed code is checked a second way, apart from how the tables were read: an
    added code must not appear in the old version's text, nor a removed one in the new
    version's, unless the list prints a date that says why (a code listed with a later start, or
    with a removal date already passed). A change takes the date the list prints for it, when it
    prints one, or that the payer's list of removed codes gives (``removed_on``)."""
    today = today or date.today()
    ra, rb = _required(a), _required(b)
    out: list[Change] = []

    def add(code: str, kind: str, before: str | None, after: str | None, row: Row,
            ok: bool, reasons: list[str], when: str | None = None) -> None:  # fmt: skip
        day = when or b.effective
        upcoming = bool(day) and day > today.isoformat()  # type: ignore[operator]
        out.append(Change(list_id, code, kind, before, after, row.category, a.doc_id,
                          b.doc_id, day, upcoming, ok and not reasons, row.page,
                          reasons))  # fmt: skip

    for code in sorted(set(rb) - set(ra)):
        if _inside(code, _ranges(ra), set(ra)):
            continue
        row = _first(rb[code])
        reasons = []
        if not all(r.accepted for r in rb[code]):
            reasons.append("its row in the new list waits for review")
        dated = _dated(a, code, starting=True)
        if code.split("-")[0] in a.tokens and not dated:
            reasons.append("the code also appears in the old list's text")
        when = dated if dated and dated <= (b.effective or "") else None
        starts = b.printed.get(code, (None, None))[0]
        if when is None and starts and (a.effective or "") < starts <= (b.effective or ""):
            when = starts  # the new list says when it began
        add(code, "added", None, row.requirement, row, True, reasons, when)
    for code in sorted(set(ra) - set(rb)):
        if _inside(code, _ranges(rb), set(rb)):
            continue
        row = _first(ra[code])
        reasons = []
        if not all(r.accepted for r in ra[code]):
            reasons.append("its row in the old list waited for review")
        dated = _dated(b, code, starting=False)
        if code.split("-")[0] in b.tokens and not dated:
            reasons.append("the code still appears in the new list's text")
        when = dated if dated and dated > (a.effective or "") else None
        for ends in (a.printed.get(code, (None, None))[1], (removed_on or {}).get(code)):
            if when is None and ends and (a.effective or "") < ends <= (b.effective or ""):
                when = ends  # the old list said when it would end, or the removed-codes list
        add(code, "removed", row.requirement, None, row, True, reasons, when)
    for code in sorted(set(ra) & set(rb)):
        before = sorted({r.requirement for r in ra[code]})
        after = sorted({r.requirement for r in rb[code]})
        ok = all(r.accepted for r in ra[code] + rb[code])
        reasons = [] if ok else ["a row it rests on waits for review"]
        if before != after:
            add(code, "requirement", ", ".join(before), ", ".join(after), _first(rb[code]), ok,
                reasons)  # fmt: skip
        vb = sorted({r.vendor for r in ra[code]} - {""})
        va = sorted({r.vendor for r in rb[code]} - {""})
        if vb != va:
            add(code, "vendor", ", ".join(vb) or None, ", ".join(va) or None, _first(rb[code]),
                ok, reasons)  # fmt: skip
    return out


def history(versions: list[DocResult], list_id: str, today: date | None = None,
            removed_on: dict[str, str] | None = None) -> list[Change]:  # fmt: skip
    """Changes between each version of one list and the next, by effective date."""
    ordered = sorted(versions, key=lambda d: (d.effective or "", d.doc_id))
    out: list[Change] = []
    for a, b in zip(ordered, ordered[1:], strict=False):
        out += compare(a, b, list_id, today, removed_on)
    return out
