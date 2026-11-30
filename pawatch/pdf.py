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
class Fill:
    """A rectangle filled with a highlight colour ("Green highlighted codes are managed by
    EviCore healthcare")."""

    x0: float
    top: float
    x1: float
    bottom: float
    colour: str


def colour_name(rgb: object) -> str | None:
    """The highlight colour of an RGB fill; white, black, greys and dark fills are none."""
    if not isinstance(rgb, (list, tuple)) or len(rgb) != 3:
        return None
    r, g, b = (float(x) for x in rgb)
    if g > r + 0.1 and g > b + 0.1 and g > 0.5:
        return "green"
    if r > 0.8 and g > 0.7 and b < 0.5:
        return "yellow"
    return None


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
    fills: list[Fill] = field(default_factory=list)  # highlights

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
    """All pages of a PDF, or of a spreadsheet (Excel or CSV) read as pages of rows.

    Word positions come from PDFium, the engine that draws the page: some fonts' metrics put
    pdfminer's character boxes off where the text is drawn (by 19 points in UnitedHealthcare's
    commercial list), which would move a code into the row below. The rules come from
    pdfplumber's drawing objects, which are where they're drawn."""
    from pawatch import sheet

    if sheet.is_sheet(path):
        return sheet.load(path)
    pages = []
    texts = _pdfium_words(path)
    with pdfplumber.open(str(path)) as pdf:
        for n, pg in enumerate(pdf.pages, 1):
            words = texts[n - 1] if n - 1 < len(texts) else []
            if sum(len(w.text) for w in words) < MIN_CHARS:
                pages.append(Page(n, float(pg.width), float(pg.height), [], scanned=True))
                continue
            edges = [(float(e["top"]), float(e["x0"]), float(e["x1"]))
                     for e in pg.horizontal_edges if e["x1"] - e["x0"] >= 20]  # fmt: skip
            fills = [Fill(float(r["x0"]), float(r["top"]), float(r["x1"]), float(r["bottom"]), c)
                     for r in pg.rects if r.get("fill")
                     and (c := colour_name(r.get("non_stroking_color")))]  # fmt: skip
            pages.append(Page(n, float(pg.width), float(pg.height), lines_of(words),
                              rules=rules(edges, words), edges=edges, fills=fills))  # fmt: skip
    return pages


_HYPHENS = {"\x02": "-"}  # PDFium reports a hyphen that ends a line as U+0002
_SPACES = {" ", "\t", "\r", "\n", "\u00a0", "\u2002", "\u2003", "\u2009", "\ufffe", "\x00"}


def _pdfium_words(path: str | Path) -> list[list[Word]]:
    """Words of every page from PDFium: characters joined until a space, a gap wider than a
    third of the text's height, or a new baseline.

    Across, a character spans its advance (PDFium's loose box), so narrow glyphs ("1") leave no
    gaps inside a word. Up and down, a word sits on its baseline, as tall as its tallest drawn
    glyph implies (a cap or digit is about 0.7 of the font size): a PDF may set a font size of
    1 and scale it, and a font's own ascent may be wrong."""
    import ctypes

    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    out: list[list[Word]] = []
    doc = pdfium.PdfDocument(str(path))
    try:
        for page in doc:
            left, _, _, top = page.get_cropbox()
            tp = page.get_textpage()
            words: list[Word] = []
            cur: list[tuple[str, float, float, float, float]] = []  # char, x0, x1, base, height
            x, y = ctypes.c_double(), ctypes.c_double()
            for i in range(tp.count_chars()):
                ch = chr(raw.FPDFText_GetUnicode(tp.raw, i) or 32)
                ch = _HYPHENS.get(ch, ch)
                if raw.FPDFText_IsGenerated(tp.raw, i) == 1 or ch in _SPACES:
                    _flush(cur, words)
                    continue
                raw.FPDFText_GetCharOrigin(tp.raw, i, ctypes.byref(x), ctypes.byref(y))
                ll, _, lr, _ = tp.get_charbox(i, loose=True)
                _, tb, _, tt = tp.get_charbox(i, loose=False)
                box = (ch, ll - left, lr - left, top - y.value, max(tt - tb, 0.0))
                if cur:
                    em = _em(cur)
                    prev = cur[-1]
                    new_line = abs(box[3] - prev[3]) > 0.3 * em
                    if new_line or box[1] - prev[2] > 0.35 * em or box[1] < prev[1] - 1:
                        _flush(cur, words)
                cur.append(box)
            _flush(cur, words)
            tp.close()
            page.close()
            out.append(words)
    finally:
        doc.close()
    return out


def _em(cur: list[tuple[str, float, float, float, float]]) -> float:
    """The font size a word's glyphs imply: its tallest glyph is about 0.7 of it."""
    return max(max(c[4] for c in cur) / 0.7, 4.0)


def _flush(cur: list[tuple[str, float, float, float, float]], words: list[Word]) -> None:
    if cur:
        em, base = _em(cur), max(c[3] for c in cur)
        words.append(Word("".join(c[0] for c in cur), min(c[1] for c in cur),
                          max(c[2] for c in cur), base - 0.75 * em, base + 0.25 * em))  # fmt: skip
        cur.clear()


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
