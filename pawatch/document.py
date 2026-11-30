"""One payer document in, requirement rows out: title, effective date, rows, confidence.

Each row starts at confidence 1.0 and loses it for named reasons; rows at or above ``ACCEPT``
are accepted, the rest wait for review with their reasons. A list rarely leaves a code in
doubt, so the reasons are about where it was read: a code in a sentence rather than in a list,
a row with no service name, the same code listed as both required and exempt.
"""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from pawatch import layout
from pawatch.codes import find
from pawatch.pdf import Page, load

ACCEPT = 0.75
PENALTIES = {
    "no service name for this row": 0.3,
    "code inside a sentence": 0.3,  # (a code in a sentence in the codes column)
    "listed as both required and not required": 0.5,
    # "Added 1/1/2027", "1/1/2028", "1/1/2029", "1/1/2030" on four rows in a row of a list
    # effective 1/1/2026 (the payer's own summary: all added 1/1/2026)
    "starts more than six months after the list's date": 0.5,
}

_MONTHS = ("january|february|march|april|may|june|july|august|september|october|november|"
           "december|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec")  # fmt: skip
_DATE_TEXT = (rf"(?:{_MONTHS})\.? \d{{1,2}}(?:st|nd|rd|th)?,? \d{{4}}"
              r"|\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2}")  # fmt: skip
# "Effective date: January 1, 2027" anywhere in the first pages; a bare "Effective October 1,
# 2026" only as a title line ("Effective Jan. 1, 2026, CMS requires..." is about something else)
_EFFECTIVE_DATE = re.compile(rf"\beffective date:?\s+({_DATE_TEXT})", re.I)
_EFFECTIVE = re.compile(rf"^\s*effective(?: date)?:?\s+(?:on\s+)?({_DATE_TEXT})\s*$", re.I | re.M)
_MONTH_TITLE = re.compile(rf"^\s*({_MONTHS})\.? (20\d\d)\s*$", re.I | re.M)
_UPDATED = re.compile(rf"\b(?:updated|revised|revision date):?\s+(?:on\s+)?({_DATE_TEXT})", re.I)
# a month alone: "(Updated October 2026)"
_UPDATED_MONTH = re.compile(rf"\bupdated:?\s+({_MONTHS})\.? (20\d\d)\b", re.I)
# file names: Med-Adv-Dual-Eff-10-1-26, 2026_Precert_List, ... - 1-1-2027
_FILE_DATE = re.compile(r"(?<!\d)(\d{1,2})[-_.](\d{1,2})[-_.](\d{4}|\d{2})(?!\d)")
_FORMATS = ("%B %d %Y", "%b %d %Y", "%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d")


def to_date(raw: str) -> str | None:
    """ISO date of "October 1, 2026", "Oct. 1, 2026", "10/1/2026", or None."""
    t = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", raw.replace(",", " ").replace(".", " "))
    t = " ".join(t.split()).replace("Sept ", "Sep ")
    for f in _FORMATS:
        try:
            return datetime.strptime(t, f).date().isoformat()
        except ValueError:
            continue
    return None


def file_date(name: str) -> str | None:
    """A date in a file name ("Eff-10-1-26", "1-1-2027"), month first, or None."""
    for m in _FILE_DATE.finditer(name):
        mo, d, y = (int(x) for x in m.groups())
        y = y + 2000 if y < 100 else y
        try:
            return date(y, mo, d).isoformat()
        except ValueError:
            continue
    return None


@dataclass
class Row:
    doc_id: str
    page: int
    y: float
    category: str
    detail: str
    code: str | None
    code_end: str | None
    kind: str
    marker: str
    requirement: str
    vendor: str
    note: str
    row_effective: str | None
    evidence: str
    confidence: float = 1.0
    accepted: bool = True
    reasons: list[str] = field(default_factory=list)
    starts: str | None = None  # the row's own dates: required from ``starts``, until ``ends``
    ends: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["reasons"] = "; ".join(self.reasons)
        return d


@dataclass
class DocResult:
    doc_id: str
    path: str
    title: str
    effective: str | None
    effective_source: str  # where the date came from: text | updated | file | none
    updated: str | None
    pages: int
    scanned_pages: int
    rows: list[Row]
    seconds: float
    tokens: set[str] = field(default_factory=set)  # every code-shaped token in the text
    # a list that dates each row: the list as of one date (``of`` is its file's doc_id), with
    # every code's printed dates, also of the rows not in effect that day
    of: str | None = None
    printed: dict[str, tuple[str | None, str | None]] = field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        coded = [r for r in self.rows if r.code]
        return {
            "doc_id": self.doc_id,
            "title": self.title,
            "effective": self.effective,
            "effective_source": self.effective_source,
            "updated": self.updated,
            "pages": self.pages,
            "scanned_pages": self.scanned_pages,
            "rows": len(self.rows),
            "codes": len(coded),
            "distinct_codes": len({(r.code, r.code_end) for r in coded}),
            "accepted": sum(r.accepted for r in self.rows),
            "review": sum(not r.accepted for r in self.rows),
            "seconds": round(self.seconds, 2),
        }


def _title(pages: list[Page]) -> str:
    lines = [ln.text for ln in (pages[0].lines if pages else [])[:6]]
    out: list[str] = []
    for t in lines:
        if (_EFFECTIVE.search(t) or _EFFECTIVE_DATE.search(t) or _UPDATED.search(t)
                or _MONTH_TITLE.search(t) or len(" ".join(out)) > 90):  # fmt: skip
            break
        out.append(t)
    return " ".join(" ".join(out).split())


def dates(pages: list[Page], name: str) -> tuple[str | None, str, str | None]:
    """(effective date, where it came from, updated date) from the first two pages, then the
    file name. "Effective date: January 1, 2027" wins over "Updated December 1, 2026"."""
    head = "\n".join(p.text for p in pages[:6])
    updated = None
    if m := _UPDATED.search(head):
        updated = to_date(m.group(1))
    # a month alone ("Updated October 2026") says when the list was updated, not its date
    month = None
    if not updated and (m := _UPDATED_MONTH.search(head)):
        month = to_date(f"{m.group(1)} 1, {m.group(2)}")
    for pattern in (_EFFECTIVE_DATE, _EFFECTIVE):
        if (m := pattern.search(head)) and (d := to_date(m.group(1))):
            return d, "text", updated or month
    if d := file_date(name):
        return d, "file", updated or month
    # a month alone as a title line ("December 2026", Cigna's list): its first day
    top = "\n".join(ln.text for ln in pages[0].lines[:8]) if pages else ""
    if (m := _MONTH_TITLE.search(top)) and (d := to_date(f"{m.group(1)} 1, {m.group(2)}")):
        return d, "text", updated or month
    if updated:
        return updated, "updated", updated
    return None, "none", month


def score(rows: list[Row], accept: float = ACCEPT) -> list[Row]:
    by_code: dict[str, set[str]] = {}
    for r in rows:
        if r.code:
            by_code.setdefault(f"{r.code}-{r.code_end}", set()).add(r.requirement)
    for r in rows:
        reqs = by_code.get(f"{r.code}-{r.code_end}", set())
        if r.code and "exempt" in reqs and len(reqs) > 1:
            r.reasons.append("listed as both required and not required")
        c = 1.0 - sum(PENALTIES.get(x, 0.0) for x in r.reasons)
        r.confidence = round(max(c, 0.0), 2)
        r.accepted = r.confidence >= accept
    return rows


def check_starts(doc: DocResult, accept: float = ACCEPT) -> None:
    """A row that says it starts more than six months after its list's date (effective or
    updated, the later) waits for review, and its date isn't used: lists are posted shortly
    before they take effect, so the date is more likely a typo than a plan."""
    ref = max((d for d in (doc.effective, doc.updated) if d), default=None)
    if not ref:
        return
    limit = (date.fromisoformat(ref) + timedelta(days=183)).isoformat()
    why = "starts more than six months after the list's date"
    for r in doc.rows:
        if r.starts and r.starts > limit and why not in r.reasons:
            r.reasons.append(why)
            r.starts = None  # (the printed date stays in the evidence)
            r.confidence = round(max(r.confidence - PENALTIES[why], 0.0), 2)
            r.accepted = r.confidence >= accept


def dedupe(rows: list[Row]) -> list[Row]:
    """One row per code, service and requirement (some lists print a code twice in a run)."""
    seen: set[tuple[Any, ...]] = set()
    out = []
    for r in rows:
        key = (r.code, r.code_end, r.category, r.detail, r.requirement)
        if r.code and key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def extract_document(path: str | Path, doc_id: str | None = None) -> DocResult:
    t0 = time.perf_counter()
    path = Path(path)
    doc_id = doc_id or path.stem
    pages = load(path)
    effective, source, updated = dates(pages, path.name)
    rows = []
    for q in layout.parse(pages):
        rows.append(Row(doc_id, q.page, q.y, q.category, q.detail, q.code, q.end, q.kind,
                        q.marker, q.requirement, q.vendor, q.note, q.effective, q.evidence,
                        reasons=list(q.reasons), starts=q.starts, ends=q.ends))  # fmt: skip
    rows = score(dedupe(rows))
    tokens: set[str] = set()
    for p in pages:
        for c in find(p.text.replace("\n", " ")):
            tokens.add(c.code)
            if c.end:
                tokens.add(c.end)
    doc = DocResult(doc_id, str(path), _title(pages), effective, source, updated, len(pages),
                    sum(p.scanned for p in pages), rows, time.perf_counter() - t0,
                    tokens)  # fmt: skip
    check_starts(doc)
    return doc
