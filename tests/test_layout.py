"""The table reader on pages built by hand, copying layouts and traps from real lists."""

from conftest import page

from pawatch.layout import parse

CAT, NOTES, CODES = 39.0, 224.0, 354.0


def three_column_header(top: float = 76.0) -> list:
    # a header over three lines, as UnitedHealthcare prints it
    return [
        (top, [(228, "Additional"), (353, "CPT® or HCPCS codes and/or")]),
        (top + 7, [(42, "Procedures and services")]),
        (top + 13, [(228, "information"), (353, "how to obtain prior authorization")]),
    ]


def test_header_over_three_lines_and_codes_only_from_the_codes_column():
    pg = page(
        [
            *three_column_header(),
            (
                120,
                [
                    (CAT, "Cardiovascular"),
                    (NOTES, "Prior authorization"),
                    (CODES, "33285 93653 93656"),
                ],
            ),
            (133, [(NOTES, "required"), (CODES, "E0616")]),
            (146, [(CAT, "Call 800-555-0199 or write to P.O. Box 14601")]),
        ],
        rules=[103, 117, 160],
    )
    rows = parse([pg])
    assert [r.code for r in rows] == ["33285", "93653", "93656", "E0616"]
    assert {r.category for r in rows} == {"Cardiovascular"}
    assert {r.requirement for r in rows} == {"prior_auth"}


def test_numbers_after_a_plan_note_are_not_codes():
    # UnitedHealthcare's private duty nursing row: employer group plan numbers look like CPT
    pg = page(
        [
            *three_column_header(),
            (
                120,
                [
                    (CAT, "Private duty nursing"),
                    (NOTES, "Prior authorization"),
                    (CODES, "Prior authorization is only required for"),
                ],
            ),
            (133, [(CODES, "procedure T1000 for the specific employer")]),
            (146, [(CODES, "group plan codes listed below:")]),
            (159, [(CODES, "12268 12350 12394 12404")]),
            (172, [(CODES, "15403 15404 15405 15406")]),
        ],
        rules=[103, 117, 190],
    )
    rows = parse([pg])
    assert [r.code for r in rows] == ["T1000"]
    assert "code inside a sentence" in rows[0].reasons


def test_codes_after_a_not_required_note_are_exempt():
    pg = page(
        [
            *three_column_header(),
            (
                120,
                [
                    (CAT, "Office visits"),
                    (NOTES, "Prior authorization"),
                    (CODES, "Prior authorization is not required for"),
                ],
            ),
            (133, [(CODES, "the following codes:")]),
            (146, [(CODES, "99211 99212 99213")]),
            (159, [(CODES, "*Not required for these diagnosis codes:")]),
            (172, [(CODES, "C50.011 C50.012 Z85.3")]),
        ],
        rules=[103, 117, 190],
    )
    rows = parse([pg])
    assert [(r.code, r.requirement) for r in rows] == [
        ("99211", "exempt"),
        ("99212", "exempt"),
        ("99213", "exempt"),
    ]


def test_instructions_in_the_service_column_name_the_vendor():
    # Humana prints how to submit under the service name, and centres names in their rows
    head = [(238, [(78, "Category"), (271, "Subcategory/notes"), (410, "Codes")])]
    pg = page(
        [
            *head,
            (252, [(410, "33875, 33877, 33880,")]),
            (262, [(78, "Cardiac devices"), (271, "Aortic repair"), (410, "33881, 33882")]),
            (276, [(78, "Please submit authorizations to"), (410, "34701, 34702")]),
            (288, [(78, "www.Next.Coherehealth.com. If not")]),
            (300, [(78, "registered, please use the portal")]),
            (330, [(78, "Capsule endoscopy"), (410, "0651T, 0977T")]),
        ],
        rules=[249, 326, 345],
    )
    rows = parse([pg])
    by = {r.code: r for r in rows}
    assert by["33875"].category == "Cardiac devices"  # above its centred name, same row
    assert by["34702"].vendor == "Cohere"
    assert by["0651T"].category == "Capsule endoscopy" and by["0651T"].vendor == ""


def test_a_page_without_header_carries_the_last_columns():
    head = [(238, [(78, "Category"), (271, "Subcategory/notes"), (410, "Codes")])]
    first = page([*head, (252, [(78, "Prosthetics"), (410, "L5856, L5857")])], number=1)
    second = page(
        [(80, [(410, "L5858, L5973")]), (100, [(78, "Orthotics"), (410, "L1833")])], number=2
    )
    rows = parse([first, second])
    assert [(r.code, r.category) for r in rows] == [
        ("L5856", "Prosthetics"),
        ("L5857", "Prosthetics"),
        ("L5858", "Prosthetics"),
        ("L5973", "Prosthetics"),
        ("L1833", "Orthotics"),
    ]
    assert rows[2].carried


def test_code_table_one_code_per_row():
    head = [(100, [(40, "Code"), (130, "Description"), (380, "Prior authorization required")])]
    pg = page(
        [
            *head,
            (120, [(40, "70551"), (130, "Imaging study"), (380, "Prior authorization")]),
            (135, [(40, "E0601"), (130, "Equipment item"), (380, "Notification only")]),
        ]
    )
    rows = parse([pg])
    assert [(r.code, r.category, r.requirement) for r in rows] == [
        ("70551", "Imaging study", "prior_auth"),
        ("E0601", "Equipment item", "notification"),
    ]


def test_row_effective_date_and_numbered_rows():
    head = [(100, [(66, "Procedure name/description"), (327, "CPT codes")])]
    pg = page(
        [
            *head,
            (
                120,
                [
                    (40, "10."),
                    (66, "Custom knee-ankle-foot orthosis"),
                    (327, "L2006 - precertification required"),
                ],
            ),
            (132, [(327, "effective February 1, 2027")]),
            (150, [(40, "11."), (66, "Dental implants"), (327, "21245, 21246")]),
        ]
    )
    rows = parse([pg])
    assert [(r.code, r.category, r.effective) for r in rows] == [
        ("L2006", "Custom knee-ankle-foot orthosis", "February 1, 2027"),
        ("21245", "Dental implants", None),
        ("21246", "Dental implants", None),
    ]


def test_a_sentence_in_the_codes_column_is_not_a_second_header():
    # "...to obtain prior authorization, CPT codes or" right under UnitedHealthcare's header
    pg = page(
        [
            *three_column_header(),
            (105, [(CODES, "to obtain prior authorization, CPT codes or")]),
            (118, [(CODES, "HCPCS codes.")]),
            (
                216,
                [
                    (CAT, "Non-emergency air transport"),
                    (NOTES, "Prior authorization"),
                    (CODES, "A0430 A0431"),
                ],
            ),
        ],
        rules=[103, 212, 240],
    )
    rows = parse([pg])
    assert [(r.code, r.category) for r in rows] == [
        ("A0430", "Non-emergency air transport"),
        ("A0431", "Non-emergency air transport"),
    ]


def test_a_rows_vendor_and_statement_reach_its_codes_on_the_next_page():
    # Humana: "Notification Required" and "managed by Cohere" are said once, at the row's top
    head = [(238, [(78, "Category"), (271, "Subcategory/notes"), (410, "Codes")])]
    first = page(
        [
            *head,
            (
                252,
                [(78, "Diagnostic imaging"), (271, "Notification Required"), (410, "70460, 70470")],
            ),
            (264, [(271, "Managed by Cohere"), (410, "70471, 70481")]),
        ],
        number=1,
        rules=[249, 700],
    )
    second = page(
        [(80, [(271, "For questions, call 833-283-0033."), (410, "72132, 72133")])], number=2
    )
    rows = parse([first, second])
    assert [r.code for r in rows][-2:] == ["72132", "72133"]
    assert {(r.requirement, r.vendor) for r in rows} == {("notification", "Cohere")}
