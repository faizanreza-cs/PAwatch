from conftest import page

from pawatch.document import Row, dates, file_date, score, to_date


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
