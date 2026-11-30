"""Read the tables of a prior authorization list: which codes, under which service, how.

A payer's list is a table whose header names a codes column ("CPT codes", "Codes", "CPT® or
HCPCS codes and/or how to obtain prior authorization") beside a service column ("Procedures and
services", "Category", "Procedure name/description") and often a notes column ("Subcategory/
notes", "Additional information"). The header sets the columns; every word below is placed in
the column its left edge falls in, so a code is only ever read from the codes column. Numbers
elsewhere (delegated group IDs, phone numbers, ZIP codes, plan numbers) are never codes.

Rows start where the service column starts a new entry: a numbered item, a service name level
with the first line of its codes, or a gap. Inside a row, the codes come in runs; each run takes
the text of the notes column around it (the subcategory, the vendor that manages it, how to
submit). The codes column also carries labels ("Antiemetic Drugs") and notes ("Prior
authorization is not required for the following codes:"), which apply to the codes after them.
A page without a header carries the last header's columns when its codes line up under them.
"""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field, replace

from pawatch import codes as codes_mod
from pawatch.pdf import Line, Page, Phrase, Word, spanning

GUTTER = 8.0  # pt: a column's text may start this far left of its title
ALIGN = 5.0  # pt: two cells start the same row when their tops are this close
LEAD = 40.0  # pt: a run's subcategory may sit this far above its first codes

_ROLES: list[tuple[str, str]] = [
    # "Code Description", "Description of Procedure Code" (checked before the codes title)
    (
        "description",
        r"(code |procedure |cpt |hcpcs |cpt/hcpcs )?descriptions?|descriptor|"
        r"descriptions? of (the )?procedures?( codes?)?",
    ),
    (
        "category",
        r"(procedures?|services?|items?)( ?(and|&|/) ?(procedures?|services?|items?"
        r"|supplies))*|procedure name(/description)?|(service |drug |program )?"
        r"categor(y|ies)|service types?|types? of service|description of (the )?"
        r"services?|service descriptions?|benefits?|programs?|medical services?|pa categor(y|ies)|"
        r"((brand|generic) )?(drug|medication)s?( names?)?",
    ),
    (
        "notes",
        r"sub-?category(/notes)?|notes?|additional (information|details|requirements)|"
        r"comments?|information|details?|(special )?instructions?|how to submit|vendor|"
        r"managed by|requirements?/notes|criteria",
    ),
    # "Updates": what changed for a code, and when ("Add effective 7/1/2026")
    ("updates", r"updates?|changes?"),
    (
        "requirement",
        r"(prior auth(orization)?|pa|auth(orization)?|precert(ification)?|"
        r"notification)( required)?\??|requirement( type)?|auth type",
    ),
    # "Effective date", "Precert Effective Date", "ACA/IFP Precert Effective Date" (the first is
    # the row's; another, for a product, is kept as a titled note)
    (
        "effective",
        r"([a-z/&+-]+ )?((precert(ification)?|prior auth(orization)?|pa|authorization) )?"
        r"effective( dates?| as of)?|dates? effective|start date",
    ),
    (
        "removal",
        r"((precert(ification)?|prior auth(orization)?|pa) )?(removal|end|termination)"
        r" dates?",
    ),  # fmt: skip
]
_CODES_TITLE = re.compile(r"\b(codes?|cpt|hcpcs)\b")
_NOT_CODES = re.compile(r"\b(diagnosis|icd|zip|group|plan|contract|phone)\b")
_BOILERPLATE = re.compile(
    r"registered trademark|all rights reserved|copyright|^©|^page \d+( of \d+)?$|^\d{1,3}$|"
    r"^(updated|revised) ([a-z]+\.? \d{4}|\d{1,2}/\d{1,2}/\d{2,4})( \d{1,3})?$",  # a footer
    re.I,
)
# form numbers in page footers: "PCA-4-26-00416-Clinical-QRG_03022026", "1044906ALL0726-B
# GHHN4QGEN", "1013000-01-45 (12/26)"
_FORM_NUMBER = re.compile(
    r"^(?=\S*\d{4})[A-Za-z0-9_\-]{10,}(\s+[A-Z0-9_\-]{6,})*$|^\d{6,}-\d{2}-\d{2}\b"
)
_NUMBERED = re.compile(r"^\d{1,3}[.)]\s")
# how to submit, printed in the service column by some lists: notes, never a service name
_INSTRUCTION = re.compile(
    r"^([•▪◦‣o]\s|please\b|prior authorization requests?\b|requests? (can|may|must|should)\b|"
    r"submit\b|for questions\b|call\b|contact\b|managed by\b|visit\b|if\b|https?://|www\.|"
    r"fax\b|e-?fax\b|phone\b|to (request|submit|obtain)\b|use the\b|go to\b|log ?in\b|"
    r"portal\b|expedited\b|additional provider|online\b|monday\b)",
    re.I,
)
# "the specific employer group plan codes listed below": the numbers after it are plans
_NOT_PROCEDURES = re.compile(
    r"\b(group|plan|contract|employer|account)s?\b[^.]{0,40}\b(codes?|numbers?|ids?|listed)\b"
    r"(?! card)",  # "the number on the member's health plan ID card" is a phone number
    re.I,
)
_EXEMPT = re.compile(r"\bnot required\b|\bdo(es)? not require\b|\bno (prior )?auth", re.I)
# "Notification only", "notification required": not "the notification number on the ID card"
_NOTIFY = re.compile(r"\bnotification(?! (number|line|phone|fax|form|tool|portal))\b", re.I)
_AUTH = re.compile(r"prior auth|precert|authorization (is )?required|requires? (prior )?auth", re.I)
# "site of service will be reviewed"; not "see the Site of Service section" (another row)
_SITE = re.compile(r"(?<!see the )(?<!see )site[- ]of[- ](service|care)", re.I)
_LEAD_IN = re.compile(r"\bfor the following (codes|procedures|services)\b", re.I)
_MARK = re.compile(r"^([*†‡§^]+)\s*(?=\S)")  # a footnote's mark, as printed after codes
_SOS = re.compile(r"\bSOS\b")  # "*SOS applies": site of service review
_CONTINUED = re.compile(r"\((continued|cont\.?)\)", re.I)
# "Plan exclusions: Erickson Advantage", "Hearing exclusions: Alabama, Florida, ..."
_EXCLUSIONS = re.compile(r"\b(plan )?exclusions?\b[^:]{0,60}:", re.I)
_TITLE_NOTE = re.compile(r"\s(?=\*?notes?:)", re.I)  # a note printed under a column's title
_LABEL = re.compile(r"^[A-Z][A-Za-z/&,'()®™\- ]{2,60}$")  # "Filgrastim-sndz (Zarxio®)"
VENDORS = {  # the name as printed -> one spelling
    r"evicore": "eviCore",
    r"carelon": "Carelon",
    r"evolent|new century health|newcenturyhealth": "Evolent",
    r"cohere": "Cohere",
    r"turning ?point": "TurningPoint",
    r"magellan": "Magellan",
    r"healthhelp": "HealthHelp",
    r"\bnia\b|national imaging associates": "NIA",
    r"\boptum\b": "Optum",
    r"\baim\b|aim specialty": "AIM",
    r"oncohealth": "OncoHealth",
    r"\bicare\b": "iCare",
    r"availity": "",  # a portal, not a vendor
}
_DATE = re.compile(
    r"\beffective(?: (?:on|for dates of service (?:on or )?after|beginning|starting|as of|"
    r"date:?))?\s+((?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.? \d{1,2},? "
    r"\d{4}|\d{1,2}/\d{1,2}/\d{2,4})",
    re.I,
)


def norm(text: str) -> str:
    return " ".join(re.sub(r"[®™*:]", " ", text.lower()).split())


def role(title: str) -> str | None:
    t = norm(title)
    for r, pattern in _ROLES[:1]:
        if re.fullmatch(pattern, t):
            return r
    if _CODES_TITLE.search(t) and not _NOT_CODES.search(t):
        return "codes"
    for r, pattern in _ROLES[1:]:
        if re.fullmatch(pattern, t):
            return r
    return None


@dataclass
class Column:
    role: str
    x0: float
    x1: float
    title: str
    title_x1: float = 0.0  # where the title ends


@dataclass
class Layout:
    columns: list[Column]

    def column_of(self, x: float) -> Column:
        for c in self.columns:
            if c.x0 <= x < c.x1:
                return c
        return self.columns[0] if x < self.columns[0].x0 else self.columns[-1]

    @property
    def codes(self) -> Column:
        return next(c for c in self.columns if c.role == "codes")

    @property
    def code_first(self) -> bool:
        """A code table ("Code | Description | ..."): one code per row, the code on the left."""
        roles = [c.role for c in self.columns]
        return "category" in roles and roles.index("codes") < roles.index("category")

    def has(self, r: str) -> bool:
        return any(c.role == r for c in self.columns)


def header(lines: list[Line], i: int, width: float, floor: int = 0,
           rules: list[float] | None = None) -> tuple[Layout, int] | None:  # fmt: skip
    """The layout a header starting at ``lines[i]`` defines, and the index of its last line.
    ``floor``: lines before it belong to an earlier header and can't be part of this one (a
    sentence in the codes column, "...CPT codes or", would otherwise join its last line).
    ``rules``: in a ruled table, every line between the rules above and below the header is
    part of it, however its titles are aligned (Cigna's eight titles over five lines)."""
    base = lines[i]
    titled = [p for p in base.phrases if len(p.text.split()) <= 10 and role(p.text) == "codes"]
    if not titled or codes_mod.find(base.text):
        return None
    band = [base]
    above = [r for r in rules or [] if r <= base.top + 2]
    below = [r for r in rules or [] if r > base.top + 4]
    end = float("inf")  # a ruled header ends at its lower rule
    if above and below and min(below) - max(above) <= 60:
        end = min(below) - 2.5
        lo, hi = max(above) - 2, min(below) - 2.5  # (a row starting at the rule is body)
        band += [ln for j, ln in enumerate(lines) if j != i and j >= floor
                 and lo <= ln.top < hi and not codes_mod.find(ln.text)]  # fmt: skip
    for j in range(max(floor, i - 2), min(len(lines), i + 3)):
        ln = lines[j]
        # (within 20 points of a title line: "CPT® and HCPCS" / "codes that require" /
        # "authorization", 10 points apart)
        near = min(abs(ln.top - b.top) for b in band)
        if j == i or ln in band or near > 20 or ln.top >= end or codes_mod.find(ln.text):
            continue
        xs = [p.x0 for b in band for p in b.phrases]
        titles = [p for b in band for p in b.phrases]
        if all(any(abs(p.x0 - x) <= GUTTER for x in xs) or role(p.text) or _centred(p, titles)
               for p in ln.phrases):  # fmt: skip
            band.append(ln)
    cells: list[list[tuple[float, str, float, float]]] = []
    for ln in band:
        for p in ln.phrases:
            for c in cells:
                if abs(c[0][2] - p.x0) <= 12 or (p.x0 < c[0][3] and p.x1 > c[0][2]):
                    c.append((ln.top, p.text, p.x0, p.x1))
                    break
            else:
                cells.append([(ln.top, p.text, p.x0, p.x1)])
    cols = []
    for c in sorted(cells, key=lambda c: min(x for _, _, x, _ in c)):
        title = " ".join(t for _, t, _, _ in sorted(c))
        title = _TITLE_NOTE.split(title)[0].strip()  # "PA Category" over "Note: ... renewal"
        r = role(title)
        cols.append(Column(r or "other", min(x for _, _, x, _ in c), 0.0, title,
                           max(x for _, _, _, x in c)))  # fmt: skip
    if sum(c.role == "codes" for c in cols) != 1 or not any(
            c.role in ("category", "notes", "description") for c in cols):  # fmt: skip
        return None
    named = [col for col in cols if col.role == "category"]
    for col in named[1:]:  # "Brand medication name | Generic medication name": the first names it
        col.role = "notes"
    if not any(col.role == "category" for col in cols):
        for col in cols:
            if col.role == "description":  # "Code | Description | PA required": one per row
                col.role = "category"
    for col in [c for c in cols if c.role == "effective"][1:]:
        col.role = "aside"  # "ACA/IFP Precert Effective Date": a date for one product
    for k, col in enumerate(cols):
        col.x0 = 0.0 if k == 0 else col.x0 - GUTTER
        col.x1 = cols[k + 1].x0 - GUTTER if k + 1 < len(cols) else width + 1
    last = max(lines.index(b) for b in band)
    layout = Layout(cols)
    _fit_codes(layout, lines[last + 1 : last + 60])
    _fit_after_codes(layout, lines[last + 1 : last + 60])
    return layout, last


def _fit_after_codes(layout: Layout, body: list[Line]) -> None:
    """A code table whose columns start left of their titles ("Code Description" at 187, the
    descriptions at 113, right after the codes; "Effective date" centred at 520 over "effective
    since before 9/1/2019" at 497): each column after the codes starts where its text starts, on
    three lines or more, right of where the column before it starts and its title ends (a
    centred description's short last lines start mid-column). Otherwise a description's
    first words would be read as part of the code ("Revenue Code Radiology-Therapeutic ...
    0333*"), or a date's first words as part of the description."""
    if not layout.code_first or len(layout.columns) < 2:
        return
    cols = layout.columns
    coded = [w.x0 for ln in body for w in ln.words
             if w.x0 < cols[1].x0 and codes_mod.kind_of(codes_mod._split(w.text)[0])]  # fmt: skip
    if not coded:
        return
    for k in range(1, len(cols)):
        lo = min(coded) + 15 if k == 1 else max(cols[k - 1].x0 + GUTTER + 15, cols[k - 1].title_x1)
        starts = [p.x0 for ln in body for p in ln.phrases
                  if lo < p.x0 < cols[k].x0 and not codes_mod.find(p.text)]  # fmt: skip
        left = next((x for x in sorted(starts) if sum(abs(y - x) <= 5 for y in starts) >= 3), None)
        if left is not None:
            cols[k - 1].x1 = cols[k].x0 = left - 3


def _centred(p: Phrase, titles: list[Phrase]) -> bool:
    """A title's second line, centred under it and inside its column ("CPT® or HCPCS codes
    and/or" over "How to obtain prior authorization"); a sentence across the page isn't."""
    over = [t for t in titles if p.x0 < t.x1 and p.x1 > t.x0]
    return len(over) == 1 and abs((p.x0 + p.x1) / 2 - (over[0].x0 + over[0].x1) / 2) <= 6


def _fit_codes(layout: Layout, body: list[Line]) -> None:
    """A codes title printed centred over its column ("CPT® or HCPCS codes and/or" at 308, its
    codes from 206): the column starts where runs of codes start, on three lines or more, left
    of its title and clear of the column before it."""
    k = next(n for n, c in enumerate(layout.columns) if c.role == "codes")
    if k == 0:
        return
    before, codes = layout.columns[k - 1], layout.columns[k]
    starts = []
    for ln in body:
        # a run of codes that starts left of the title and goes on across the line
        words = [w for w in ln.words if w.x0 > before.x0 + 40]
        found = [w for w in words if codes_mod.find(w.text.strip(codes_mod.MARKERS + ",;"))]
        if len(found) >= 2 and words[0] is found[0] and found[0].x0 < codes.x0:
            starts.append(found[0].x0)
    # the leftmost start shared by three lines (codes may sit a few points apart row to row)
    left = next((x for x in sorted(starts) if sum(abs(y - x) <= 5 for y in starts) >= 3), None)
    if left is not None and left < codes.x0 - GUTTER:
        codes.x0 = before.x1 = left - GUTTER


@dataclass
class Cells:
    """One body line, split into the columns of the layout."""

    line: Line
    text: dict[str, str]
    top: float
    bottom: float

    def get(self, r: str) -> str:
        return self.text.get(r, "")


def split(line: Line, layout: Layout) -> Cells:
    parts: dict[str, list[Word]] = {}
    for w in line.words:
        col = layout.column_of(w.x0)
        key = f"{col.role}:{col.title}" if col.role in ("other", "aside") else col.role
        parts.setdefault(key, []).append(w)
    text = {r: " ".join(w.text for w in ws) for r, ws in parts.items()}
    return Cells(line, text, line.top, line.bottom)


@dataclass
class Requirement:
    """One code (or range) a list names, or a service listed without codes."""

    page: int
    y: float
    category: str
    detail: str
    code: str | None
    end: str | None
    kind: str
    marker: str
    requirement: str  # prior_auth | notification | site_of_service | exempt
    vendor: str
    note: str
    effective: str | None  # a date the row itself gives ("effective February 1, 2027")
    evidence: str
    reasons: list[str] = field(default_factory=list)
    carried: bool = False  # read under the last page's header
    row_id: int = 0  # the table row it belongs to, the same across pages
    stated: bool = False  # the requirement came from a statement next to its codes
    row_kind: str | None = None  # the requirement stated at the top of its row, if any
    starts: str | None = None  # the row's own dates (Cigna's "Precert Effective Date" and
    ends: str | None = None  # "Precert Removal Date"): required from ``starts``, until ``ends``


@dataclass
class _Run:
    rows: list[Cells]
    label: str
    exempt: bool

    @property
    def top(self) -> float:
        return self.rows[0].top

    @property
    def bottom(self) -> float:
        return self.rows[-1].bottom


@dataclass
class _State:
    layout: Layout | None = None
    category: str = ""
    exclusions: str = ""
    flags: tuple[str, bool, bool] = ("", False, False)  # label, exempt, plans at a row's end
    vendors: set[str] = field(default_factory=set)  # the vendors the current row names
    row_id: int = 0
    row_kind: str | None = None  # "Notification Required" printed at the top of the row
    run_kind: tuple[str, bool] | None = None  # the last run's requirement, and if stated
    run_detail: str = ""  # the last run's subgroup, from the notes column
    lead_in: str = ""  # a statement that ends a page, about the codes the next page goes on with
    marks: dict[int, dict[str, str]] = field(default_factory=dict)  # each row's footnotes
    legend: dict[str, str] = field(default_factory=dict)  # marks the title pages explain
    colours: dict[str, str] = field(default_factory=dict)  # highlight colour -> its vendor
    bottom: bool = False  # a code table's codes are printed on the last line of their rows
    last: Layout | None = None  # the last header's columns, for pages that go on without one


def _continues(prev: str, text: str) -> bool:
    """A service-column line that continues the one above (a wrapped name)."""
    return (prev.rstrip().endswith(("-", "–", "—", ",", "/", "(", ":", " and", " or", " of", " for",
                                    " the", " to", " with", " in"))
            or text[:1].islower() or bool(_EXCLUSIONS.search(text)))  # fmt: skip


def _boilerplate(line: Line, page: int | None = None) -> bool:
    text = line.text.strip()
    last = line.phrases[-1].text.strip() if line.phrases else ""
    if page is not None and re.fullmatch(rf"{page}\s?/\s?\d{{1,3}}", last):
        return True  # a footer that ends with the page number: "... Code List 28/62"
    return bool(_BOILERPLATE.search(text) or _FORM_NUMBER.search(text))


def _full_width(line: Line, layout: Layout) -> bool:
    """A footnote or paragraph across the table, from its first column into the codes column:
    the table ends there. (Text that only spills from a middle column doesn't end it.)"""
    cx = layout.codes.x0
    if layout.code_first:  # "Code | Description | ...": across the description, into the next
        cx = layout.columns[2].x0 if len(layout.columns) > 2 else layout.columns[-1].x1
    first_end = layout.columns[0].x1 if len(layout.columns) > 1 else cx
    return any(p.x0 < first_end and p.x1 > cx + 40 and not codes_mod.find(p.text)
               for p in line.phrases)  # fmt: skip


def _footnote(line: Line, layout: Layout) -> bool:
    """A footnote outside the codes column ("*New prior authorization requirement")."""
    return (line.text.lstrip()[:1] in codes_mod.MARKERS
            and line.x0 < layout.codes.x0 and not codes_mod.find(line.text))  # fmt: skip


# "Insourced from Evicore 1/1/26": a vendor that no longer manages the code
_FORMER = re.compile(r"\b(in-?sou\w*|transitioned|moved) (back )?from \S+|\bno longer (managed |"
                     r"reviewed |delegated )?(by|to|through) \S+")  # fmt: skip
_INSOURCED = re.compile(r"\bin-?sou\w*", re.I)  # "Insourced", "Insoursed", "Insouced"
# "Green highlighted Use <CTRL F> ... codes are managed by EviCore healthcare." (a box between)
_HIGHLIGHTED = re.compile(r"\b(green|yellow)[-\s]+highlighted\b.{0,80}?\b(managed|reviewed|handled)"
                          r" by ([^.]{3,60})", re.I | re.S)  # fmt: skip


def _vendor(text: str) -> str:
    low = _FORMER.sub(" ", text.lower())
    for pattern, name in VENDORS.items():
        if name and re.search(pattern, low):
            return name
    return ""


# an explicit statement: "Notification required", "Prior authorization required", "Notification
# only"; the first one in a row's text says what its codes need
_STATED = re.compile(
    r"\b((prior authorization|notification) ?/ ?)?"
    r"(notification|prior authorization|precertification|pre-?authorization)( is)?( only)?"
    r" required\b|\bnotification only\b",
    re.I,
)


def _kind_of_requirement(text: str) -> str:
    if _SITE.search(text):
        return "site_of_service"
    if m := _STATED.search(text):
        said = m.group(0).lower()  # "notification/prior authorization required": both
        return "notification" if "authoriz" not in said and "precert" not in said else "prior_auth"
    if _NOTIFY.search(text) and not _AUTH.search(text):
        return "notification"
    return "prior_auth"


def _clean_category(text: str) -> tuple[str, str]:
    """The service name and its plan exclusions ("Cardiovascular Plan exclusions: Erickson"),
    without the item number ("17. Gender affirmation surgery")."""
    text = _NUMBERED.sub("", text.strip())
    # "Spinal procedures (continued):", "Radiation therapy (cont.)", "Keytruda **"
    text = _CONTINUED.sub(" ", text)
    text = re.sub(r"\s[*†‡§^+#]+(?=\s|$)", " ", text).strip().rstrip(":").strip()
    if "•" in text:  # "Transplant of tissue or organs •Organ or tissue transplant..."
        text = text.split("•", 1)[0]
    m = _EXCLUSIONS.search(text)
    if not m:
        return " ".join(text.split()), ""
    return " ".join(text[: m.start()].split()), " ".join(text[m.end() :].split())


def _title_like(text: str) -> bool:
    t = text.strip()
    return bool(t) and (t[0].isupper() or t[0].isdigit() or t[0] == "(") and len(t.split()) <= 10


def _row_starts(body: list[Cells], code_lines: set[int], rules: list[float],
                sheet: bool, code_first: bool = False) -> tuple[list[int], bool]:  # fmt: skip
    """Indexes of body lines where a new row of the table starts, and whether the lines before
    the first one continue the last page's row.

    * **A ruled table** (rules drawn across it between rows): a row is the space between two
      rules that holds a service name; a space without one (a rule under shading, or a row
      split over two pages) belongs to the row above. Some lists centre the name in its row, so
      codes above the name still belong to it.
    * **Otherwise:** a row starts at a numbered item, or at a service name level with its first
      codes after a gap (every row, in a spreadsheet). A wrapped name never starts a row.

    How-to-submit text that a list prints in the service column ("Please submit authorizations
    to", "• Cohere Health's portal"), with the lines that continue it, is moved to the notes: it
    is never a service name, and the vendor it names belongs to the codes beside it. So is
    everything under "Plan exclusions:" (the plans a row doesn't apply to)."""
    if not body:
        return [], True
    if code_first:  # a code table: every line with a code starts its row
        rows = sorted(code_lines)
        cont = not rows or rows[0] != 0
        return ([0] + rows if cont else rows), cont
    top, bottom = body[0].top, body[-1].bottom
    inner = sorted(r for r in rules if top - 6 < r < bottom)  # with the rule under a header
    ruled_table = bool(inner) and not sheet

    def interval(c: Cells) -> int:
        return sum(1 for r in inner if r <= c.top + 2)

    cat = [k for k, c in enumerate(body) if c.get("category")]
    tops = [body[k].top for k in cat]
    pitch = statistics.median([b - a for a, b in zip(tops, tops[1:], strict=False)] or [12.0])
    starts: list[int] = []
    inside = False  # in a how-to-submit paragraph
    exclusions = False  # under "Plan exclusions:"
    prev, prev_any, prev_top = "", "", -1e9
    seen: set[int] = set()  # the spaces between rules that already have a line of this column
    for n, k in enumerate(cat):
        c = body[k]
        text = c.get("category").strip()
        if ruled_table:
            here = interval(c)
            fresh = here not in seen
            seen.add(here)
            new_row = bool(_NUMBERED.match(text)) or (
                fresh
                and _title_like(text)
                and not _INSTRUCTION.match(text)
                and not _EXCLUSIONS.search(text)
                and not prev_any.endswith(("-", "–", "—", ","))
            )  # a word or list cut by a rule
            if new_row:
                inside = exclusions = False
        else:
            aligned = any(abs(body[j].top - c.top) <= ALIGN for j in code_lines)
            gap = c.top - prev_top >= 1.25 * pitch
            new_row = (sheet or bool(_NUMBERED.match(text)) or (
                _title_like(text) and not exclusions
                and (n == 0 or (aligned and gap))))  # fmt: skip
            if new_row:
                exclusions = False
        prev_any = text
        if _INSTRUCTION.match(text) or (inside and not new_row):
            c.text["notes"] = (c.get("notes") + " " + text).strip()
            del c.text["category"]
            inside = True
            prev_top = c.top
            continue
        inside = False
        if new_row and (ruled_table or not (n and _continues(prev, text))):
            if ruled_table:
                # the row starts at its rule: lines above a centred name are part of it
                first = min((j for j in range(len(body)) if interval(body[j]) == interval(c)),
                            default=k)  # fmt: skip
                starts.append(first if not starts or first > starts[-1] else k)
            else:
                starts.append(k)
        if _EXCLUSIONS.search(text):
            exclusions = True
        prev, prev_top = text, c.top
    starts = sorted(set(starts))
    continued = not starts or starts[0] != 0
    if continued:
        starts.insert(0, 0)  # lines before the first row continue the last page's row
    else:  # "Arthroscopy (cont.)": the last page's row goes on under its name
        end = starts[1] if len(starts) > 1 else len(body)
        name = " ".join(body[k].get("category") for k in cat if k < end)  # wrapped, maybe
        continued = bool(_CONTINUED.search(name))
    return starts, continued


def _runs(rows: list[Cells], revenue: bool,
          flags: tuple[str, bool, bool] = ("", False, False),
          splits: list[float] | None = None,
          ) -> tuple[list[_Run], tuple[str, bool, bool]]:  # fmt: skip
    """The code runs of one table row, with the label and exemption each one is under. Numbers
    after a note that names them as plans or groups ("employer group plan codes listed below")
    aren't procedure codes and are skipped."""
    runs: list[_Run] = []
    (label, exempt, plans), last_code_bottom = flags, None
    pitch = statistics.median([c.bottom - c.top for c in rows] or [10.0]) * 1.9
    said = False  # text in the codes column since the last codes: it heads the next ones
    for c in rows:
        text = c.get("codes")
        if not text:
            continue
        found = codes_mod.find(text, revenue=revenue)
        words = codes_mod.words_beside(text)
        if found and not (plans and len(words) <= 2):
            near = last_code_bottom is not None and c.top - last_code_bottom <= pitch and not said
            said = False
            if near and splits and any(
                    (last_code_bottom or 0) - 2 <= r <= c.top + 2 for r in splits):  # fmt: skip
                near = False  # a rule between them: another subgroup
            if runs and near and runs[-1].label == label and runs[-1].exempt == exempt:
                runs[-1].rows.append(c)
            else:
                runs.append(_Run([c], label, exempt))
            last_code_bottom = c.bottom
            if not _NOT_PROCEDURES.search(text):
                continue
        if found and plans:
            continue
        said = not found
        if _NOT_PROCEDURES.search(text):
            plans = True
        if _EXEMPT.search(text):
            exempt = True
        elif (
            _LABEL.match(text.strip().rstrip(":"))
            and len(words) <= 6
            and not text.rstrip().endswith(".")
            and not _NOT_PROCEDURES.search(text)
        ):
            # "Congenital heart disease codes:": a subgroup's own codes follow
            label, exempt, plans = text.strip().rstrip(":"), False, False
    return runs, (label, exempt, plans)


def _row_requirements(page: Page, body: list[Cells], state: _State, carried: bool,
                      revenue: bool, continued: bool,
                      layout: Layout | None = None) -> list[Requirement]:  # fmt: skip
    """``continued``: the row goes on from the last page, with its name, exclusions and the
    label and notes its codes were under."""
    cat_text = " ".join(c.get("category") for c in body if c.get("category"))
    if cat_text:
        name, exclusions = _clean_category(cat_text)
        if not continued and name:
            state.category, state.exclusions = name, exclusions
        elif exclusions:
            state.exclusions = (state.exclusions + " " + exclusions).strip()
    if not continued:
        state.row_id += 1
    sub = _sub_rules(page, layout, body[0].top, body[-1].top)  # with lines of the row below
    runs, state.flags = _runs(body, revenue, state.flags if continued else ("", False, False),
                              sub)  # fmt: skip
    side = [c for c in body if c.get("notes") or c.get("requirement") or c.get("effective")]
    codes_notes = [c for c in body if c.get("codes") and not codes_mod.find(c.get("codes"))]
    marks, foot = _footnotes([c for c in body if c.get("codes")])  # "*For codes 64491, ..."
    for mark, text in marks.items():
        state.marks.setdefault(state.row_id, {}).setdefault(mark, text)
    # a vendor the row names once, maybe pages away from some of its codes, manages them all
    named = {_vendor(c.get("notes") + " " + c.get("codes")) for c in side + codes_notes} - {""}
    state.vendors = (state.vendors | named) if continued else named
    row_vendor = next(iter(state.vendors)) if len(state.vendors) == 1 else ""
    out: list[Requirement] = []
    row_top = body[0].top
    if not continued:
        # a statement on the row's first line (beside the service name) is about the whole row;
        # one further down is about the subgroup it heads ("... Devices - Notification Required")
        first = [c for c in body if abs(c.top - row_top) <= ALIGN]
        top_text = " ".join(c.get(r) for c in first for r in ("category", "notes", "requirement"))
        m = _STATED.search(top_text)
        state.row_kind = _kind_of_requirement(m.group(0)) if m else None
        if m and _SITE.search(state.category):  # "Site of service (SOS) – office-based program"
            state.row_kind = "site_of_service"
    row_end = body[-1].bottom + 1

    def lead(n: int) -> float:
        """Where run ``n``'s own text begins: ``LEAD`` above its codes, or higher when a
        statement of several lines ends right above them ("Prior authorization is required for
        all states. In addition, site of service will be reviewed ... for the following
        codes"), short of a footnote right under the run before ("*Not required for ...")."""
        edge = runs[n].top
        floor = runs[n - 1].bottom if n else row_top - 5  # the row's first codes: from its top
        between = sorted((c for c in codes_notes if floor < c.top < edge),
                         key=lambda c: -c.top)  # fmt: skip
        for j, c in enumerate(between):
            step = 30 if edge == runs[n].top else 20  # a blank line may part it from its codes
            if edge - c.top > step:
                break
            if n and c.get("codes").lstrip()[:1] in codes_mod.MARKERS and j == len(between) - 1:
                break  # right under the codes before it: their footnote
            edge = c.top
        return max(min(runs[n].top - LEAD, edge - 1), floor + 1)

    # "... site of service will be reviewed ... for the following codes" as a row's last lines,
    # with its codes on the next page: it heads them, not the codes above it
    tail, lead_in = row_end, ""
    if runs:
        after = sorted((c for c in codes_notes if c.top > runs[-1].bottom), key=lambda c: -c.top)
        edge = row_end
        for c in after:
            if edge != row_end and edge - c.top > 20:
                break
            edge = c.top
        block = " ".join(
            c.get("codes") for c in sorted(after, key=lambda c: c.top) if c.top >= edge
        )
        if _LEAD_IN.search(block):
            tail, lead_in = edge - 1, block
    carried_in, state.lead_in = (state.lead_in if continued else ""), lead_in

    for n, run in enumerate(runs):
        start = lead(n)
        end = lead(n + 1) if n + 1 < len(runs) else tail
        end = max(end, run.bottom + 1)
        if sub:
            # the list rules off each subgroup (its notes and codes): that is the run's text
            start = max([row_top - 4, *(r - 1 for r in sub if r <= run.top + 2)])
            end = min([row_end, *(r - 1 for r in sub if r > run.top + 2)])
        near = [c for c in side if start <= c.top < end]
        detail = " ".join(" ".join(c.get(r) for r in ("notes",) if c.get(r)) for c in near)
        req_text = " ".join(c.get("requirement") for c in near).strip()
        eff_text = " ".join(c.get("effective") for c in near)
        notes = " ".join(c.get("codes") for c in codes_notes
                         if start <= c.top < end and id(c) not in foot)  # fmt: skip
        if n == 0 and carried_in:
            notes = (carried_in + " " + notes).strip()
        context = " ".join([state.category, detail, req_text, notes, run.label])
        kind = "exempt" if run.exempt else _kind_of_requirement(req_text or context)
        stated = bool(_STATED.search(req_text or context)) or bool(req_text)
        said = stated or _SITE.search(req_text or context) or run.exempt
        if continued and n == 0 and not said and state.run_kind:
            kind, stated = state.run_kind  # the subgroup the last page ended in goes on
        if continued and n == 0 and not detail and not run.label:
            detail = state.run_detail  # and so does its name ("Orthotics, Prosthetics ...")
        state.run_kind, state.run_detail = (kind, stated), detail
        vendor = _vendor(detail + " " + notes) or row_vendor
        effective = None
        m = _DATE.search(" ".join([eff_text, notes, detail]))
        if m:
            effective = m.group(1)
        elif eff_text.strip():
            effective = eff_text.strip()
        note = " ".join(x for x in (notes,
                                    f"Exclusions: {state.exclusions}" if state.exclusions
                                    else "") if x).strip()  # fmt: skip
        for c in run.rows:
            line_text = c.get("codes")
            words = codes_mod.words_beside(line_text)
            for code in codes_mod.find(line_text, revenue=revenue):
                reasons = []
                if not state.category:
                    reasons.append("no service name for this row")
                if len(words) > 4:
                    reasons.append("code inside a sentence")
                if carried:
                    reasons.append("read under the last page's header")
                out.append(Requirement(
                    page.number, round(c.top, 1), state.category,
                    " ".join(x for x in (run.label, detail) if x)[:300].strip(),
                    code.code, code.end, code.kind, code.marker, kind, vendor, note[:300],
                    effective, (state.category + " | " + c.line.text)[:400], reasons, carried,
                    state.row_id, stated, state.row_kind,
                ))  # fmt: skip
    if not runs and state.category and cat_text:
        # a service listed without codes ("see the cardiology list"): kept, so a search by
        # service finds it
        detail = " ".join(c.get("notes") for c in side)
        notes = " ".join(c.get("codes") for c in codes_notes)
        out.append(Requirement(
            page.number, round(row_top, 1), state.category, detail[:300].strip(), None, None,
            "service", "", _kind_of_requirement(" ".join([cat_text, detail, notes])),
            _vendor(detail + " " + notes), notes[:300], None,
            (state.category + " | " + body[0].line.text)[:400], [], carried, state.row_id,
        ))  # fmt: skip
    return out


# a code table's own dates, and its comments
_DATE_CELL = re.compile(r"^\d{1,2}/\d{1,2}/\d{2,4}$")
_DELETED = re.compile(r"\bcode deleted\D{0,12}(\d{1,2}/\d{1,2}/\d{2,4})", re.I)
_MARKED = re.compile(r"^(x|✓|✔|yes|y)$", re.I)
# "effective since before 9/1/2019": the date isn't when the requirement started
_BEFORE = re.compile(r"\b(before|prior to)\b", re.I)
_ADDED_WORD = re.compile(r"^(add(ed)?|eff(ective|\.)?)( (effective|eff\.?|on))*\s+(?=\d)", re.I)
# "Add effective 7/1/2026", "Remove effective 4/1/2026" in an updates column (not "Add to
# Infusion Site of Care Category 10/1/26", nor "Add effective 07/01/24: Avzivi", a drug
# added under an unlisted code)
_ADDED_ON = re.compile(r"\badd(ed)? (effective |eff\.? )?(\d{1,2}/\d{1,2}/\d{2,4})(?![\d:]|\s+:)",
                       re.I)  # fmt: skip
_REMOVED_ON = re.compile(r"\b(remove[ds]?|removal|terminated?) (effective |eff\.? )?"
                         r"(\d{1,2}/\d{1,2}/\d{2,4})(?![\d:]|\s+:)", re.I)  # fmt: skip
_DATED = ("effective", "removal", "aside")
# codes whose descriptions are another's: the AMA's (CPT) and the NUBC's (revenue codes)
_DESCRIPTOR_KINDS = {"cpt", "cpt_letter", "revenue"}


def _iso(text: str) -> str | None:
    """ "12/29/2026" (or "12/29/26") as 2026-12-29."""
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})", text.strip(".,;"))
    if not m:
        return None
    mo, d, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    y = y + 2000 if y < 100 else y
    return f"{y:04d}-{mo:02d}-{d:02d}" if 1 <= mo <= 12 and 1 <= d <= 31 else None


def _table_rows(body: list[Cells], rules: list[float], revenue: bool,
                bottom: bool = False) -> list[list[Cells]]:  # fmt: skip
    """A code table's rows. Ruled, a row is the space between two rules that holds a code: its
    cells may be centred, a description running above and below its code ("Revenue Code" over
    "0161"). Unruled, a line with a code and the lines after it; or, where the rows are aligned
    to their bottom (``bottom``), the lines before a code's line and that line."""

    def coded(cells: list[Cells]) -> bool:
        return bool(codes_mod.find(" ".join(c.get("codes") for c in cells), revenue=revenue))

    def by_line(cells: list[Cells]) -> list[list[Cells]]:
        out: list[list[Cells]] = []
        if bottom:
            for c in cells:
                if not out or coded(out[-1]):
                    out.append([c])
                else:
                    out[-1].append(c)
            return out
        for c in cells:
            if codes_mod.find(c.get("codes"), revenue=revenue) or not out:
                out.append([c])
            else:
                out[-1].append(c)
        return out

    if not body:
        return []
    inner = sorted(r for r in rules if body[0].top - 6 < r < body[-1].bottom)
    if not inner:
        return [g for g in by_line(body) if coded(g)]
    spaces: dict[int, list[Cells]] = {}
    for c in body:
        spaces.setdefault(sum(1 for r in inner if r <= c.top + 2), []).append(c)
    last = max((k for k, g in spaces.items() if coded(g)), default=-1)
    after = [c for k, g in spaces.items() if k > last for c in g]
    if any(c.get("codes").strip() for c in after):
        # boxes after the last code that hold other text in the codes column ("Update Post
        # Date", "3/23/2023"): another table, under the code table
        spaces = {k: g for k, g in spaces.items() if k <= last}
    groups: list[list[Cells]] = []
    waiting: list[Cells] = []  # aligned to their bottom: the lines before the next code
    for k in sorted(spaces):
        g = waiting + spaces[k]
        waiting = []
        if sum(1 for c in g if codes_mod.find(c.get("codes"), revenue=revenue)) > 1:
            groups += by_line(g)  # rules every few rows: each code line starts its own
            if bottom and not coded(groups[-1]):
                waiting = groups.pop()
        elif bottom and not coded(g):
            waiting = g  # (after the table's last code: another table's title, dropped)
        elif coded(g) or not groups:
            groups.append(g)
        else:
            groups[-1] += g
    return [g for g in groups if coded(g)]


def _collapse(cells: list[Cells]) -> Cells:
    """A table row's lines as one: each column's text in reading order. In a date column, words
    after the dates belong to the comments (Cigna's comments start under the date titles); a
    date the requirement was in effect "since before" isn't its start, and goes to the comments
    with its words."""
    text: dict[str, str] = {}
    before = {key for c in cells for key, value in c.text.items()
              if key.split(":")[0] in _DATED and _BEFORE.search(value)}  # fmt: skip
    for c in cells:
        for key, value in c.text.items():
            if key in before:
                text["notes"] = (text.get("notes", "") + " " + value).strip()
                continue
            if key.split(":")[0] in _DATED:
                words = _ADDED_WORD.sub("", value).split()  # "Added 1/1/2026": its date
                n = 0
                while n < len(words) and _DATE_CELL.match(words[n].strip(".,;")):
                    n += 1
                value = " ".join(words[:n])
                if words[n:]:
                    text["notes"] = (text.get("notes", "") + " " + " ".join(words[n:])).strip()
            if value:
                text[key] = (text.get(key, "") + " " + value).strip()
    line = Line([p for c in cells for p in c.line.phrases])
    return Cells(line, text, cells[0].top, cells[-1].bottom)


def _code_table(page: Page, body: list[Cells], state: _State, carried: bool, revenue: bool,
                layout: Layout) -> list[Requirement]:  # fmt: skip
    """A table with one code per row ("Code | Code Description | Precert Effective Date |
    Precert Removal Date | ... | Comments"): each row is one requirement, with its own dates.

    A code's description names its service, except where the description is the code set's
    own: CPT descriptors are the AMA's and revenue code names the NUBC's, so those rows keep
    no description at all (HCPCS Level II descriptions are CMS's, and public)."""
    described = any(c.role == "category" and role(c.title) == "description"
                    for c in layout.columns)  # fmt: skip
    out: list[Requirement] = []
    flags = [bool(codes_mod.find(c.get("codes"), revenue=revenue)) for c in body]
    if not carried and True in flags:
        # under its header, the table starts with another column's text before its first code
        # and ends on a code: its rows end on their codes' lines (BCBSTX's commercial list,
        # from page 28)
        lead = body[: flags.index(True)]
        other = all(not c.get("codes").strip() and any(c.text.values()) for c in lead)
        state.bottom = bool(lead) and flags[-1] and other
    for group in _table_rows(body, page.rules, revenue, state.bottom):
        row = _collapse(group)
        codes_text = row.get("codes")
        found = codes_mod.find(codes_text, revenue=revenue)
        if not found:
            continue
        state.row_id += 1
        desc = " ".join(row.get("category").split())
        notes = row.get("notes")
        req = row.get("requirement")
        if _EXEMPT.search(req):
            kind = "exempt"
        else:
            kind = _kind_of_requirement(req) if req.strip() else "prior_auth"
        dates = {k: v.split() for k, v in row.text.items() if k.split(":")[0] in _DATED}
        starts = _iso(dates["effective"][0]) if dates.get("effective") else None
        ends = _iso(dates["removal"][0]) if dates.get("removal") else None
        if m := _DELETED.search(notes):
            gone = _iso(m.group(1))
            ends = min(x for x in (ends, gone) if x) if gone else ends
        updates = " ".join(row.get("updates").split()).strip("_ ")
        if not starts and (m := _ADDED_ON.search(updates)):
            starts = _iso(m.group(3))
        if not ends and (m := _REMOVED_ON.search(updates)):
            ends = _iso(m.group(3))
        notes = " ".join(x for x in (notes, updates) if x)
        asides = [f"{k.split(':', 1)[1]}: {' '.join(v)}" for k, v in dates.items()
                  if k.startswith("aside:") and v]  # fmt: skip
        plans = [k.split(":", 1)[1] for k, v in row.text.items()
                 if k.startswith("other:") and _MARKED.match(v.strip())]  # fmt: skip
        own = described and all(c.kind in _DESCRIPTOR_KINDS for c in found)
        category = "" if own else desc
        plan_note = f"Plans: {', '.join(plans)}" if plans else ""
        note = " ".join(x for x in (notes, *asides, plan_note) if x)
        shown = [
            codes_text,
            "" if own else desc,
            *dates.get("effective", []),
            *dates.get("removal", []),
            notes,
            *asides,
            " ".join(plans),
        ]
        reasons = [] if category or own else ["no service name for this row"]
        if carried:
            reasons.append("read under the last page's header")
        # "Insourced" in one column and "from Evicore 1/1/26" in the next: not eviCore's now
        insourced = _INSOURCED.search(" ".join(row.text.values()))
        vendor = "" if insourced else _vendor(notes)
        hue = _highlight(page, group, layout) if state.colours and not vendor else None
        if hue in state.colours:
            vendor = state.colours[hue]
            note = f"{hue.capitalize()} highlight: managed by {vendor}. {note}".strip()
        for code in found:
            out.append(Requirement(
                page.number, round(row.top, 1), category, "", code.code, code.end, code.kind,
                code.marker, kind, vendor, note[:300].strip(), None,
                " | ".join(x for x in shown if x)[:400], list(reasons), carried, state.row_id,
                True, None, starts, ends,
            ))  # fmt: skip
    return out


def _highlight(page: Page, cells: list[Cells], layout: Layout) -> str | None:
    """The colour a row's code is highlighted in, if any."""
    col = layout.codes
    for c in cells:
        for w in c.line.words:
            if not (col.x0 <= w.x0 < col.x1 and codes_mod.find(w.text)):
                continue
            mid = (w.top + w.bottom) / 2
            for f in page.fills:
                if f.x0 - 2 <= w.x0 and w.x1 <= f.x1 + 2 and f.top - 2 <= mid <= f.bottom + 2:
                    return f.colour
    return None


def _sub_rules(page: Page, layout: Layout | None, top: float, bottom: float) -> list[float]:
    """Rules drawn across the notes and codes columns inside a row: where a list separates the
    subgroups of a service (Humana's "Airway clearance devices", "Augmentative and alternative
    communication devices - Notification Required", ...)."""
    if layout is None or not layout.has("notes") or not page.edges:
        return []
    notes = next(c for c in layout.columns if c.role == "notes")
    codes = layout.codes
    right = min(page.width - 30, codes.x0 + GUTTER + 110)
    found = spanning(page.edges, notes.x0 + GUTTER + 2, right)
    return [y for y in found if top + 4 < y < bottom]


def _whole_rows(
    reqs: list[Requirement],
    marks_of: dict[int, dict[str, str]] | None = None,
    legend: dict[str, str] | None = None,
) -> list[Requirement]:
    """What a row says once applies to all its codes, also those on another page: the one
    vendor it names ("managed by Cohere"), and the requirement printed on its first line
    ("Notification Required") for runs of codes with no statement of their own."""
    groups: dict[int, list[Requirement]] = {}
    for r in reqs:
        groups.setdefault(r.row_id, []).append(r)
    for rows in groups.values():
        vendors = {r.vendor for r in rows} - {""}
        if len(vendors) == 1:
            v = vendors.pop()
            for r in rows:
                r.vendor = r.vendor or v
        for r in rows:
            if not r.stated and r.row_kind and r.requirement != "exempt":
                r.requirement = r.row_kind
        # a footnote is about the codes printed with its mark, maybe on another page
        marks = (marks_of or {}).get(rows[0].row_id, {})
        for r in rows:
            said = marks.get(r.marker, "") if r.marker else ""
            if not said and r.marker and (told := (legend or {}).get(r.marker)):
                # the document's own legend: "* Code may be delegated to EviCore ... for
                # certain clients"
                r.note = (told + " " + r.note).strip()[:300]
                if not r.vendor and (v := _vendor(told)):
                    some = re.search(r"\b(certain|some)\b", told, re.I)
                    r.vendor = f"{v} (some plans)" if some else v
            if said:
                r.note = (said + " " + r.note).strip()[:300]
                if r.requirement == "prior_auth" and (_SITE.search(said) or _SOS.search(said)):
                    r.requirement = "site_of_service"
    return reqs


def _footnotes(cells: list[Cells]) -> tuple[dict[str, str], set[int]]:
    """A row's footnotes in its codes column ("*SOS applies", "** No prior authorization
    required for ..."), by their mark, with the lines that go on from each; and those lines."""
    marks: dict[str, str] = {}
    lines: set[int] = set()
    mark, last = "", -1e9
    for c in sorted(cells, key=lambda c: c.top):
        text = c.get("codes").strip()
        m = _MARK.match(text)
        listed = bool(codes_mod.find(text)) and not codes_mod.words_beside(text)  # codes only
        if m and not codes_mod.find(text.split()[0]):  # not "*J0897 J1442": a marked code
            mark, last = m.group(1), c.top
            marks[mark] = (marks.get(mark, "") + " " + text[m.end() :]).strip()
        elif mark and c.top - last <= 20 and not listed:
            marks[mark] += " " + text
            last = c.top
        else:
            mark = ""
            continue
        lines.add(id(c))
    return marks, lines


def parse(pages: list[Page], revenue: bool = True) -> list[Requirement]:
    """Every requirement in the tables of a document, in page order."""
    state = _State()
    out: list[Requirement] = []
    for page in pages:
        lines = [ln for ln in page.lines if not _boilerplate(ln, page.number)]
        if state.layout is None:
            state.layout = state.last  # a table that a paragraph interrupted may go on here
        # the title page's legend: "Green highlighted codes are managed by EviCore"
        m = _HIGHLIGHTED.search(page.text) if state.last is None else None
        if m and (v := _vendor(m.group(3))):
            state.colours[m.group(1).lower()] = v
        i, body_from = 0, None
        carried = False
        segments: list[tuple[Layout, list[Line], bool]] = []
        current: list[Line] = []
        floor = 0
        while i < len(lines):
            found = header(lines, i, page.width, floor, page.rules)
            if found is not None:
                if state.layout is not None and current:
                    segments.append((state.layout, current, carried))
                state.layout, i = _as_fitted(found[0], state.last), found[1]
                state.last = state.layout
                floor = i + 1
                current, carried = [], False
                body_from = i
                i += 1
                continue
            if state.layout is None and state.last is None and (m := _MARK.match(lines[i].text)):
                # "* Code may be delegated to EviCore ...": a mark the title pages explain
                state.legend.setdefault(m.group(1), lines[i].text[m.end() :].strip())
            if state.layout is not None:
                if body_from is None and not current:
                    carried = True  # no header on this page yet: the last page's columns
                if _full_width(lines[i], state.layout):
                    segments.append((state.layout, current, carried))
                    current = []
                    state.layout = None
                    body_from = None
                elif not _footnote(lines[i], state.layout):
                    current.append(lines[i])  # (a short footnote under the table is skipped)
            i += 1
        if state.layout is not None and current:
            segments.append((state.layout, current, carried))
        for layout, seg, was_carried in segments:
            if was_carried and not _lines_up(seg, layout):
                continue
            body = [split(ln, layout) for ln in seg]
            if layout.code_first and not page.sheet:
                out += _code_table(page, body, state, was_carried, revenue, layout)
                continue
            code_lines = {k for k, c in enumerate(body) if codes_mod.find(c.get("codes"))}
            starts, continued = _row_starts(
                body, code_lines, page.rules, page.sheet, layout.code_first
            )
            for n, s in enumerate(starts):
                e = starts[n + 1] if n + 1 < len(starts) else len(body)
                if body[s:e]:
                    out += _row_requirements(
                        page, body[s:e], state, was_carried, revenue, continued and n == 0, layout
                    )
    return _whole_rows(out, state.marks, state.legend)


def _as_fitted(layout: Layout, last: Layout | None) -> Layout:
    """The header every page repeats keeps the columns an earlier page fitted to its text (the
    codes column, a description column), on a page with too few lines to fit them again."""
    same = last is not None and [(c.role, c.title) for c in last.columns] == [
        (c.role, c.title) for c in layout.columns
    ]
    if not same or last is None:
        return layout
    cols = [replace(c) for c in layout.columns]
    for k in range(1, len(cols)):
        cols[k].x0 = min(cols[k].x0, last.columns[k].x0)
        cols[k - 1].x1 = cols[k].x0
    return Layout(cols)


def _lines_up(seg: list[Line], layout: Layout) -> bool:
    """A page without a header is read under the last one only when its codes line up in the
    codes column."""
    col = layout.codes
    hits = [w for ln in seg for w in ln.words if codes_mod.kind_of(codes_mod._split(w.text)[0])]
    inside = [w for w in hits if col.x0 <= w.x0 < col.x1]
    # most codes sit in the codes column (a note may mention a few: "(66989, 66991, 0253T)")
    if not hits or len(inside) < 0.66 * len(hits):
        return False
    # and they're lists of codes, not codes mentioned in sentences
    cells = [split(ln, layout).get("codes") for ln in seg]
    listed = [t for t in cells if codes_mod.find(t)]
    plain = [t for t in listed if len(codes_mod.words_beside(t)) <= 2]
    return len(plain) >= 0.6 * len(listed)
