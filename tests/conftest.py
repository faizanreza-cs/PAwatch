"""Helpers to build pages by hand: words at positions, as the PDF reader returns them."""

from __future__ import annotations

from pawatch.pdf import Page, Word, lines_of


def page(
    rows: list[tuple[float, list[tuple[float, str]]]],
    number: int = 1,
    rules: list[float] | None = None,
    width: float = 612.0,
) -> Page:
    """``rows``: (top, [(x, text), ...]); each text's words are laid out from x."""
    words = []
    for top, cells in rows:
        for x, text in cells:
            pos = x
            for w in text.split():
                words.append(Word(w, pos, pos + 5.2 * len(w), top, top + 9.0))
                pos += 5.2 * len(w) + 2.5
    return Page(number, width, 792.0, lines_of(words), rules=rules or [])
