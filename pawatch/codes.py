"""Procedure codes and code ranges as payers print them.

* **CPT Category I**: five digits ("27447").
* **CPT Category II, III, PLA and MAAA**: four digits and a letter F, T, U or M ("0582T",
  "0001U").
* **HCPCS Level II**: a letter and four digits ("J9271", "E0748").
* **Revenue codes**: three digits, or four starting with 0 ("0900"). Lists print them in runs
  ("900, 904, 910"), so they're read only as part of a run of two or more.

A range ("27130-27134", "E0100 – E0105", "0001U through 0099U") is kept as a range and matched
by containment, never expanded into numbers that may not be codes.

ICD-10 diagnosis codes ("C50.019", "Z42.1") carry a dot and aren't procedure codes; lists print
them as exceptions, so they're left out. CPT is a registered trademark of the American Medical
Association: codes are read as the payer printed them, and no CPT descriptor is stored or shown.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MARKERS = "*†‡§^+#"
_CPT = re.compile(r"\d{5}")
_CPT_LETTER = re.compile(r"\d{4}[FTUM]")
_HCPCS = re.compile(r"[ABCEGHJKLMPQRSTUV]\d{4}")  # the letters HCPCS Level II uses
# revenue codes: 0100-0999 (printed with or without the 0), and the four-digit ranges in use:
# 1000-1005 (behavioral health accommodation), 2100-2109 (alternative therapy), 3101-3109 (adult
# day care); never a year
_REVENUE = re.compile(r"0?\d{3}|100[0-5]|210\d|310[1-9]")
_RANGE_WORDS = {"-", "–", "—", "to", "through", "thru"}
_DASHES = "-–—"


@dataclass(frozen=True)
class Code:
    code: str
    kind: str  # cpt | cpt_letter | hcpcs | revenue
    end: str | None = None  # last code of a range
    marker: str = ""  # footnote symbols printed after it

    @property
    def text(self) -> str:
        return f"{self.code}-{self.end}" if self.end else self.code

    def contains(self, code: str) -> bool:
        """Whether ``code`` is this code, or falls inside this range."""
        code = code.strip().upper()
        if self.end is None:
            return code == self.code
        return kind_of(code) == self.kind and _key(self.code) <= _key(code) <= _key(self.end)


def kind_of(token: str) -> str | None:
    """The kind of code a bare token is, or None."""
    t = token.upper()
    if _CPT.fullmatch(t):
        return "cpt"
    if _CPT_LETTER.fullmatch(t):
        return "cpt_letter"
    if _HCPCS.fullmatch(t):
        return "hcpcs"
    return None


def _key(code: str) -> tuple[str, int]:
    """Sort key within a kind: HCPCS by letter then number, CPT letters by number then letter."""
    c = code.upper()
    if c[0].isalpha():
        return (c[0], int(c[1:]))
    if c[-1].isalpha():
        return (c[-1], int(c[:-1]))
    return ("", int(c))


def _split(token: str) -> tuple[str, str]:
    """A token without surrounding punctuation, and the footnote markers printed after it."""
    t = token.strip().strip("(),;:.").strip()
    marker = ""
    while t and t[-1] in MARKERS:
        marker = t[-1] + marker
        t = t[:-1]
    while t and t[0] in MARKERS:  # "*J0897" is printed too
        marker += t[0]
        t = t[1:]
    return t.strip("(),;:."), marker


def _range(a: str, b: str) -> bool:
    ka, kb = kind_of(a), kind_of(b)
    if ka is None or ka != kb:
        return False
    if ka == "hcpcs" and a[0].upper() != b[0].upper():
        return False
    if ka == "cpt_letter" and a[-1].upper() != b[-1].upper():
        return False
    return _key(a) < _key(b)


def find(text: str, revenue: bool = False) -> list[Code]:
    """Every code and range in ``text``, in order. ``revenue``: also read runs of revenue codes
    (only where the text is a code list, such as a list's code column)."""
    tokens = _joined(text.replace(",", ", ").split())
    out: list[Code] = []
    i = 0
    while i < len(tokens):
        raw = tokens[i]
        t, marker = _split(raw)
        # "Revenue Code 0161": one revenue code, named as such
        if (revenue and t.lower() == "revenue" and i + 2 < len(tokens)
                and _split(tokens[i + 1])[0].lower() in ("code", "codes")):  # fmt: skip
            r, mark = _split(tokens[i + 2])
            if _REVENUE.fullmatch(r):
                out.append(Code(r.zfill(4), "revenue", None, mark))
                i += 3
                continue
        # "27130-27134" in one token
        for d in _DASHES:
            if d in t and t.count(d) == 1:
                a, b = (s.strip() for s in t.split(d))
                b, more = _split(b)
                if _range(a, b):
                    out.append(Code(a.upper(), kind_of(a) or "", b.upper(), marker + more))
                    break
        else:
            k = kind_of(t)
            if k is not None:
                # "27130 - 27134", "0001U through 0099U"
                if (i + 2 < len(tokens) and tokens[i + 1].lower() in _RANGE_WORDS
                        and not marker):  # fmt: skip
                    b, more = _split(tokens[i + 2])
                    if _range(t, b):
                        out.append(Code(t.upper(), k, b.upper(), more))
                        i += 3
                        continue
                # "27130- 27134": the dash stayed on the first code
                if t.endswith(tuple(_DASHES)) and i + 1 < len(tokens):
                    b, more = _split(tokens[i + 1])
                    if _range(t[:-1], b):
                        out.append(Code(t[:-1].upper(), k, b.upper(), more))
                        i += 2
                        continue
                out.append(Code(t.upper(), k, None, marker))
            elif t and t[-1] in _DASHES and kind_of(t[:-1]) and i + 1 < len(tokens):
                b, more = _split(tokens[i + 1])
                if _range(t[:-1], b):
                    out.append(Code(t[:-1].upper(), kind_of(t[:-1]) or "", b.upper(), more))
                    i += 2
                    continue
        i += 1
    if revenue:
        out = _with_revenue(tokens, out)
    return out


def _joined(tokens: list[str]) -> list[str]:
    """Join a code the PDF split in two ("6 4657" is 64657): a short run of digits followed by
    the rest of a code, when neither part is a code on its own."""
    out: list[str] = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if (i + 1 < len(tokens) and t.isdigit() and len(t) < 5
                and kind_of(_split(t + tokens[i + 1])[0])
                and not kind_of(_split(tokens[i + 1])[0])):  # fmt: skip
            out.append(t + tokens[i + 1])
            i += 2
            continue
        out.append(t)
        i += 1
    return out


def _with_revenue(tokens: list[str], found: list[Code]) -> list[Code]:
    """Revenue codes in a run of two or more ("900, 904, 910"), added after the other codes."""
    run: list[str] = []
    runs: list[list[str]] = []
    for raw in tokens:
        t, _ = _split(raw)
        if _REVENUE.fullmatch(t):
            run.append(t)
        else:
            if len(run) >= 2:
                runs.append(run)
            run = []
    if len(run) >= 2:
        runs.append(run)
    rev = [Code(t.zfill(4), "revenue") for r in runs for t in r]
    return found + rev


def words_beside(text: str) -> list[str]:
    """The words of ``text`` that aren't codes, numbers, range words or punctuation."""
    out = []
    for raw in _joined(text.replace(",", ", ").split()):
        t, _ = _split(raw)
        if not t or t.lower() in _RANGE_WORDS or kind_of(t) or t.isdigit():
            continue
        if any(d in t for d in _DASHES) and all(
                kind_of(_split(p)[0]) for p in re.split(f"[{_DASHES}]", t) if p):  # fmt: skip
            continue
        out.append(t)
    return out
