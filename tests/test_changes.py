from datetime import date

from pawatch.changes import compare, history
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


def test_a_list_that_dates_its_rows_gives_its_upcoming_changes():
    # Cigna prints when each code starts and stops needing precertification: one file is the
    # list as of its date, then as of each later date it gives
    from pawatch.pipeline import dated_views

    def row(code, starts=None, ends=None):
        return Row("c", 1, 0.0, "", "", code, None, "cpt", "", "prior_auth", "", "", None, "",
                   starts=starts, ends=ends)  # fmt: skip

    rows = [row("48160", "2009-01-01", "2026-12-29"), row("0571T", "2025-10-17", "2026-12-31"),
            row("0036U", "2027-01-15"), row("J0896", "2020-07-01")]  # fmt: skip
    toks = {r.code for r in rows}
    d = DocResult("c", "c.pdf", "t", "2026-12-01", "text", None, 1, 0, rows, 0.0, toks)
    views = dated_views(d)
    assert [v.effective for v in views] == ["2026-12-01", "2026-12-29", "2026-12-31", "2027-01-15"]
    assert {r.code for r in views[0].rows} == {"48160", "0571T", "J0896"}
    found = {(c.change, c.code, c.effective, c.confirmed, c.upcoming)
             for c in history(views, "cigna", date(2026, 11, 30))}  # fmt: skip
    assert found == {
        ("removed", "48160", "2026-12-29", True, True),
        ("removed", "0571T", "2026-12-31", True, True),
        ("added", "0036U", "2027-01-15", True, True),
    }
    assert dated_views(d, until="2026-12-30")[-1].effective == "2026-12-29"


def test_a_removal_takes_the_date_the_payers_removed_codes_list_gives():
    a = doc("a", "2026-07-01", ["22630", "22633"])
    b = doc("b", "2026-12-01", ["22630"])
    (c,) = compare(a, b, "x", date(2026, 11, 30), removed_on={"22633": "2026-09-30"})
    assert (c.change, c.code, c.effective, c.upcoming) == ("removed", "22633", "2026-09-30", False)
