"""Read a PDF page into positioned words, lines and phrases.

Payer prior authorization lists are digital documents, so every word comes from the text layer
with its box. The extractors work on this structure, the same for a PDF page and for a
spreadsheet read as rows (``pawatch.sheet``):

* **word**: text with its box (PDF points, origin top left);
* **line**: words that share a baseline, left to right;
* **phrase**: words on a line separated by ordinary spaces. A wider gap starts a new phrase,
  which is how table cells separate.

A page without a text layer is kept, empty and marked ``scanned``, so a document that is a scan
is reported instead of being read as a list with nothing on it.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from pathlib import Path

import pdfplumber

MIN_CHARS = 25  # fewer characters than this on a page: a scan, or a blank page


@dataclass
class Word:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float


@dataclass
class Phrase:
    words: list[Word]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def x0(self) -> float:
        return self.words[0].x0

    @property
    def x1(self) -> float:
        return self.words[-1].x1


@dataclass
class Line:
    phrases: list[Phrase]

    @property
    def text(self) -> str:
        return " ".join(p.text for p in self.phrases)

    @property
    def words(self) -> list[Word]:
        return [w for p in self.phrases for w in p.words]

    @property
    def top(self) -> float:
        return min(w.top for w in self.words)

    @property
    def bottom(self) -> float:
        return max(w.bottom for w in self.words)

    @property
    def x0(self) -> float:
        return self.phrases[0].x0


@dataclass
class Page:
    number: int  # 1-based
    width: float
    height: float
    lines: list[Line] = field(default_factory=list)
    scanned: bool = False
    rules: list[float] = field(default_factory=list)  # tops of rules across the whole table
    sheet: bool = False  # a spreadsheet's rows: every row is its own record
    edges: list[tuple[float, float, float]] = field(default_factory=list)  # (top, x0, x1)

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)


def lines_of(words: list[Word]) -> list[Line]:
    """Group words into lines by vertical overlap, then into phrases by horizontal gaps."""
    if not words:
        return []
    height = statistics.median(w.bottom - w.top for w in words)
    rows: list[list[Word]] = []
    for w in sorted(words, key=lambda w: ((w.top + w.bottom) / 2, w.x0)):
        mid = (w.top + w.bottom) / 2
        if rows:
            last = rows[-1]
            lmid = statistics.fmean((x.top + x.bottom) / 2 for x in last)
            if abs(mid - lmid) <= 0.45 * height:
                last.append(w)
                continue
        rows.append([w])
    out = []
    for row in rows:
        row.sort(key=lambda w: w.x0)
        h = statistics.median(w.bottom - w.top for w in row)
        gap = max(3.0, 0.6 * h)  # a space is ~0.3 em; a column gutter is wider
        phrases = [[row[0]]]
        for w in row[1:]:
            if w.x0 - phrases[-1][-1].x1 > gap:
                phrases.append([w])
            else:
                phrases[-1].append(w)
        out.append(Line([Phrase(p) for p in phrases]))
    return out


def load(path: str | Path) -> list[Page]:
    """All pages of a PDF, or of a spreadsheet (Excel or CSV) read as pages of rows."""
    from pawatch import sheet

    if sheet.is_sheet(path):
        return sheet.load(path)
    pages = []
    with pdfplumber.open(str(path)) as pdf:
        for n, pg in enumerate(pdf.pages, 1):
            if len(pg.chars) < MIN_CHARS:
                pages.append(Page(n, float(pg.width), float(pg.height), [], scanned=True))
                continue
            raw = pg.extract_words(x_tolerance=1.5, y_tolerance=2.5)
            words = [Word(w["text"], w["x0"], w["x1"], w["top"], w["bottom"]) for w in raw]
            lines = lines_of(words)
            edges = [(float(e["top"]), float(e["x0"]), float(e["x1"]))
                     for e in pg.horizontal_edges if e["x1"] - e["x0"] >= 20]  # fmt: skip
            pages.append(Page(n, float(pg.width), float(pg.height), lines,
                              rules=rules(edges, words), edges=edges))  # fmt: skip
    return pages


def rules(edges: list[tuple[float, float, float]], words: list[Word]) -> list[float]:
    """Tops of the horizontal rules that cross the whole text block: where ruled tables draw
    the line between two rows. A rule may be drawn in pieces, one per cell."""
    if not words:
        return []
    return spanning(edges, min(w.x0 for w in words), max(w.x1 for w in words))


def spanning(edges: list[tuple[float, float, float]], left: float, right: float) -> list[float]:
    """Tops of the rules that run unbroken across 85% of ``left`` to ``right``. A rule may be
    drawn in pieces, one per cell, that touch; the shading behind each line of a cell leaves a
    gap at every cell's padding, so it doesn't count."""
    by_y: dict[int, list[tuple[float, float]]] = {}
    for top, x0, x1 in edges:
        a, b = max(x0, left), min(x1, right)
        if b - a >= 20:
            by_y.setdefault(round(top), []).append((a, b))
    out = []
    for y, segs in sorted(by_y.items()):
        longest, start, end = 0.0, None, None
        for a, b in sorted(segs):
            if start is None or end is None or a > end + 3:
                start, end = a, b
            else:
                end = max(end, b)
            longest = max(longest, end - start)
        if longest >= 0.85 * (right - left):
            out.append(float(y))
    return out
