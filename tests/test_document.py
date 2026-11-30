from conftest import page

from pawatch.document import DocResult, Row, check_starts, dates, file_date, score, to_date


def test_dates_from_text_and_file_names():
    assert to_date("October 1, 2026") == "2026-10-01"
    assert to_date("Oct. 1, 2026") == "2026-10-01"
    assert to_date("1/1/2027") == "2027-01-01"
    assert file_date("Med-Adv-Dual-Eff-10-1-26.pdf") == "2026-10-01"
    assert file_date("List - 1-1-2027pdf") == "2027-01-01"


def test_effective_date_line_wins_over_dates_in_sentences():
    # Humana's page 3 says "Effective Jan. 1, 2026, CMS requires..." before its own date
    pages = [
        page([(80, [(72, "Effective Jan. 1, 2026, CMS requires decisions within 7 days")])]),
        page(
            [
                (80, [(72, "Effective date: January 1, 2027")]),
                (95, [(72, "Revision date: November 2, 2026")]),
            ],
            number=2,
        ),
    ]
    assert dates(pages, "list.pdf") == ("2027-01-01", "text", "2026-11-02")


def test_title_line_date_and_updated_fallback():
    assert dates([page([(80, [(72, "Effective October 1, 2026")])])], "x.pdf")[0] == "2026-10-01"
    # a month alone under the title (Cigna: "December 2026"): its first day
    title = page([(80, [(65, "Master Precertification List")]), (120, [(65, "December 2026")])])
    assert dates([title], "list.pdf") == ("2026-12-01", "text", None)
    pages = [page([(80, [(72, "Updated December 1, 2026")])])]
    assert dates(pages, "2026_Precert_List.pdf") == ("2026-12-01", "updated", "2026-12-01")


def _row(code, requirement, reasons=()):
    return Row(
        "d",
        1,
        0,
        "Svc",
        "",
        code,
        None,
        "cpt",
        "",
        requirement,
        "",
        "",
        None,
        "",
        reasons=list(reasons),
    )


def test_scoring():
    rows = score(
        [
            _row("27447", "prior_auth"),
            _row("T1000", "prior_auth", ["code inside a sentence"]),
            _row("99211", "exempt"),
            _row("99211", "prior_auth"),
        ]
    )
    assert [(r.confidence, r.accepted) for r in rows] == [
        (1.0, True),
        (0.7, False),
        (0.5, False),
        (0.5, False),
    ]


def test_a_start_date_long_after_the_list_waits_for_review():
    # "Added 1/1/2027", "1/1/2028" in a list effective 1/1/2026 (the payer's summary: both
    # added 1/1/2026); a list updated in October may add codes from January
    rows = [_row("C1821", "prior_auth"), _row("C1826", "prior_auth"), _row("J1757", "prior_auth")]
    rows[0].starts, rows[1].starts, rows[2].starts = "2026-04-01", "2028-01-01", "2027-01-01"
    doc = DocResult("d", "d.pdf", "", "2026-01-01", "text", None, 1, 0, rows, 0.0)
    check_starts(doc)
    assert [(r.starts, r.accepted) for r in rows] == [
        ("2026-04-01", True),
        (None, False),
        (None, False),
    ]
    rows[2].starts, rows[2].accepted, rows[2].reasons = "2027-01-01", True, []
    rows[2].confidence = 1.0
    check_starts(DocResult("d", "d.pdf", "", "2026-01-01", "text", "2026-10-01", 1, 0, rows, 0))
    assert (rows[2].starts, rows[2].accepted) == ("2027-01-01", True)
    # "(Updated October 2026)" is when it was updated, and not its date
    head = page([(80, [(72, "Effective 1/1/2026")]), (95, [(72, "(Updated October 2026)")])])
    assert dates([head], "x.pdf") == ("2026-01-01", "text", "2026-10-01")
    assert dates([page([(80, [(72, "(Updated October 2026)")])])], "x.pdf") == (
        None,
        "none",
        "2026-10-01",
    )
