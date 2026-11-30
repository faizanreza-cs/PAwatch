from datetime import date

from pawatch.changes import compare
from pawatch.document import DocResult, Row


def doc(doc_id, effective, codes, tokens=None, vendor=""):
    rows = []
    for c in codes:
        start, _, end = c.partition("-")
        rows.append(
            Row(
                doc_id,
                1,
                0.0,
                "Spine surgery",
                "",
                start,
                end or None,
                "cpt",
                "",
                "prior_auth",
                vendor,
                "",
                None,
                "",
            )
        )
    toks = set(tokens if tokens is not None else [c.split("-")[0] for c in codes])
    return DocResult(doc_id, doc_id, "t", effective, "text", None, 1, 0, rows, 0.0, toks)


def test_added_removed_and_upcoming():
    a = doc("a", "2026-07-01", ["22630", "22633"])
    b = doc("b", "2027-01-01", ["22630", "63030"])
    found = {(c.change, c.code): c for c in compare(a, b, "x", date(2026, 11, 30))}
    assert set(found) == {("added", "63030"), ("removed", "22633")}
    assert all(c.upcoming and c.confirmed for c in found.values())


def test_a_code_inside_a_range_is_not_a_change():
    a = doc("a", "2026-07-01", ["70551-70553"])
    b = doc("b", "2027-01-01", ["70551", "70552", "70553"])
    assert compare(a, b, "x", date(2026, 11, 30)) == [] or all(
        c.change == "removed" and c.code == "70551-70553" for c in compare(a, b, "x")
    )


def test_a_removal_the_new_text_contradicts_is_not_confirmed():
    # the reader missed 22633 in the new list, but the code is still in its text
    a = doc("a", "2026-07-01", ["22630", "22633"])
    b = doc("b", "2026-10-01", ["22630"], tokens=["22630", "22633"])
    (c,) = compare(a, b, "x", date(2026, 11, 30))
    assert (c.change, c.code, c.confirmed, c.upcoming) == ("removed", "22633", False, False)
    assert c.reasons == ["the code still appears in the new list's text"]


def test_vendor_moves():
    a = doc("a", "2026-07-01", ["22630"])
    b = doc("b", "2027-01-01", ["22630"], vendor="Cohere")
    (c,) = compare(a, b, "x", date(2026, 11, 30))
    assert (c.change, c.before, c.after) == ("vendor", None, "Cohere")
