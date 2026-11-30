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
    # a code's own description names it, except a CPT code's: that is the AMA's descriptor,
    # never kept (HCPCS Level II descriptions are public)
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
        ("70551", "", "prior_auth"),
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


def test_a_statement_over_several_lines_is_about_the_codes_below_it():
    # UnitedHealthcare's arthroscopy row: prior authorization for the first codes, site of
    # service review too for the rest; the rule under the row isn't a subgroup's
    st = "Prior authorization is required for all states. In addition, site of service"
    pg = page(
        [
            *three_column_header(),
            (
                110,
                [
                    (CAT, "Arthroscopy"),
                    (NOTES, "Prior authorization required."),
                    (CODES, "Prior authorization is required for all states."),
                ],
            ),
            (123, [(CODES, "29826 29863 29871")]),
            (138, [(CODES, st)]),
            (150, [(CODES, "will be reviewed as part of the prior authorization process for")]),
            (162, [(CODES, "the following codes except in Alaska, Guam, Illinois, Utah.")]),
            (176, [(CODES, "29806 29807 29819 29820")]),
            (189, [(CODES, "29883 29884")]),
            (
                214,
                [
                    (CAT, "Injectable medications"),
                    (CODES, "Unclassified and temporary codes"),
                ],
            ),
            (227, [(CODES, "C9399 J3490")]),
            (241, [(CODES, "Prior authorization/notification is required for these codes.")]),
        ],
        rules=[106, 210, 254],
    )
    pg.edges = [(106.0, 30.0, 600.0), (210.0, 30.0, 600.0), (199.0, 220.0, 600.0)]
    got = {r.code: r.requirement for r in parse([pg])}
    assert got == {
        **dict.fromkeys(["29826", "29863", "29871"], "prior_auth"),
        **dict.fromkeys(["29806", "29807", "29819", "29820", "29883", "29884"], "site_of_service"),
        **dict.fromkeys(["C9399", "J3490"], "prior_auth"),
    }


def test_codes_left_of_a_centred_codes_title():
    # UnitedHealthcare's exchange list centres "CPT® or HCPCS codes and/or" over codes that start
    # further left, under the notes title's right; a cross-reference isn't a site-of-service rule
    # and the number on the member's ID card hides no codes
    head = [
        (89, [(49, "Procedures and"), (142, "Additional"), (308, "CPT® or HCPCS codes and/or")]),
        (103, [(66, "services"), (139, "information"), (290, "How to obtain prior authorization")]),
    ]
    pg = page(
        [
            *head,
            (126, [(38, "Pain management"), (133, "Prior"), (206, "62320 62322 62324 62325")]),
            (138, [(133, "authorization"), (206, "62326 62327 62350 62351")]),
            (150, [(133, "required"), (206, "Arizona Pain Management Program*")]),
            (162, [(206, "64491 64492 64494 64495")]),
            (176, [(206, "*For codes 64491, 64492, 64494 & 64495 site of service")]),
            (188, [(206, "will be reviewed in Arizona.")]),
            (212, [(206, "For all other members see the Site of Service section.")]),
            (240, [(38, "Ventricular assist"), (201, "Please call the notification number on")]),
            (252, [(38, "devices"), (201, "the member's health plan ID card.")]),
            (264, [(133, "Prior authorization"), (206, "33927 33928 33929 33975")]),
        ],
        rules=[118, 230, 290],
    )
    got = {r.code: (r.category, r.requirement) for r in parse([pg]) if not r.reasons}
    pain = (62320, 62322, 62324, 62325, 62326, 62327, 62350, 62351, 64491, 64492, 64494, 64495)
    vad = (33927, 33928, 33929, 33975)
    assert got == {
        **{str(c): ("Pain management", "prior_auth") for c in pain},
        **{str(c): ("Ventricular assist devices", "prior_auth") for c in vad},
    }


def test_a_row_goes_on_with_its_statements_and_footnotes_on_the_next_page():
    # "Radiology (cont.)": the statement that ends a page heads the codes on the next; footnotes
    # there are about the codes printed with their mark on the page before
    first = page(
        [
            *three_column_header(),
            (
                110,
                [
                    (CAT, "Radiology"),
                    (NOTES, "Prior authorization required."),
                    (CODES, "Prior authorization is required for all states."),
                ],
            ),
            (123, [(CODES, "70450 70460 64561* 64590**")]),
            (
                140,
                [(CODES, "Prior authorization is required for all states. In addition, site of")],
            ),
            (
                152,
                [(CODES, "service will be reviewed for the following codes except in Illinois.")],
            ),
        ],
        rules=[103, 700],
    )
    second = page(
        [
            *three_column_header(),
            (110, [(CAT, "Radiology (cont.)"), (CODES, "70551 70552")]),
            (123, [(CODES, "*Site of service review applies")]),
            (135, [(CODES, "**Only in Florida.")]),
            (
                160,
                [
                    (CAT, "Sleep studies"),
                    (NOTES, "Prior authorization required."),
                    (CODES, "95800 95801"),
                ],
            ),
        ],
        number=2,
        rules=[103, 156, 700],
    )
    rows = {r.code: r for r in parse([first, second])}
    assert {c: (r.category, r.requirement) for c, r in rows.items()} == {
        "70450": ("Radiology", "prior_auth"),
        "70460": ("Radiology", "prior_auth"),
        "64561": ("Radiology", "site_of_service"),
        "64590": ("Radiology", "prior_auth"),
        "70551": ("Radiology", "site_of_service"),
        "70552": ("Radiology", "site_of_service"),
        "95800": ("Sleep studies", "prior_auth"),
        "95801": ("Sleep studies", "prior_auth"),
    }
    assert rows["64590"].note.startswith("Only in Florida.")


def test_a_code_table_with_dates_marks_and_no_cpt_descriptions():
    # Cigna's master list: titles over four lines between two rules, cells centred in ruled
    # rows ("Revenue Code" over "0161"), descriptions left of their title, dates per row, a
    # comment under the ACA/IFP title, X marks per plan, and a legend on the title page
    title = page(
        [
            (80, [(65, "Master Precertification List")]),
            (120, [(65, "December 2026")]),
            (200, [(65, "* Code may be delegated to EviCore for precertification management.")]),
        ],
        width=792,
    )
    table = page(
        [
            (54, [(460, "ACA/IFP")]),
            (60, [(302, "Precert"), (382, "Precert"), (462, "Precert"), (640, "Complete/PHS+")]),
            (
                66,
                [
                    (40, "Code"),
                    (140, "Code Description"),
                    (300, "Effective"),
                    (380, "Removal"),
                    (460, "Effective"),
                    (560, "Comments"),
                    (648, "/Preferred"),
                    (720, "Basic Standard"),
                ],
            ),
            (72, [(306, "Date"), (386, "Date"), (466, "Date")]),
            (87, [(40, "Revenue Code")]),
            (94, [(100, "Room and board"), (300, "7/1/2022"), (640, "X")]),
            (101, [(40, "0161")]),
            (115, [(100, "Procedure words")]),
            (121, [(40, "48160*"), (300, "1/1/2009"), (380, "12/29/2026"), (640, "X"), (720, "X")]),
            (127, [(100, "more procedure words")]),
            (141, [(40, "0571T"), (100, "Another procedure"), (300, "10/17/2025")]),
            (147, [(380, "12/31/2026"), (460, "1/1/2026"), (505, "Code deleted 12/31/2026")]),
            (
                167,
                [(40, "J0896"), (100, "Injection, luspatercept-aamt, 0.25 mg"), (300, "7/1/2020")],
            ),
        ],
        number=2,
        rules=[52, 84, 110, 136, 162, 188],
        width=792,
    )
    rows = {r.code: r for r in parse([title, table])}
    assert {c: (r.kind, r.category, r.starts, r.ends) for c, r in rows.items()} == {
        "0161": ("revenue", "", "2022-07-01", None),
        "48160": ("cpt", "", "2009-01-01", "2026-12-29"),
        "0571T": ("cpt_letter", "", "2025-10-17", "2026-12-31"),
        "J0896": ("hcpcs", "Injection, luspatercept-aamt, 0.25 mg", "2020-07-01", None),
    }
    assert "procedure" not in " ".join(r.evidence + r.note for r in rows.values()).lower()
    assert "Room" not in rows["0161"].evidence
    assert rows["48160"].vendor == "eviCore"
    assert rows["48160"].note.endswith("Plans: Complete/PHS+ /Preferred, Basic Standard")
    assert "Code deleted 12/31/2026" in rows["0571T"].note
    assert "ACA/IFP Precert Effective Date: 1/1/2026" in rows["0571T"].note


def test_a_code_table_with_centred_titles_dates_in_words_and_a_highlight():
    # BCBSTX's Medicare Advantage list: "Description of Procedure Code" (a description, not a
    # second codes title), descriptions centred under their title, dates left of theirs, an
    # effective cell in words ("effective since before 9/1/2019", "Added 1/1/2026"), and a
    # green highlight the title page explains
    from pawatch.pdf import Fill

    title = page([(80, [(65, "Green highlighted codes are managed by EviCore healthcare.")])])
    table = page(
        [
            (60, [(63, "CPT and HCPCS codes that require")]),
            (66, [(280, "Description of Procedure Code"), (520, "Effective date")]),
            (72, [(99, "authorization")]),
            (85, [(115, "22860"), (205, "Total disc arthroplasty, lumbar"), (497, "12/21/2026")]),
            (93, [(322, "99491.")]),  # a centred description's last line, with a code in it
            (105, [(115, "15820"), (207, "Blepharoplasty, lower eyelid")]),
            (106, [(497, "effective since before")]),
            (113, [(497, "9/1/2019")]),
            (125, [(115, "J7355"), (209, "Injection, something, 1 mg"), (497, "Added 1/1/2026")]),
            (145, [(115, "77520"), (230, "Proton treatment delivery"), (497, "10/1/2025")]),
        ],
        number=2,
        rules=[56, 80, 100, 120, 140, 160],
    )
    table.fills = [Fill(110, 142, 145, 156, "green")]
    rows = {r.code: r for r in parse([title, table])}
    assert {c: (r.category, r.starts, r.vendor) for c, r in rows.items()} == {
        "22860": ("", "2026-12-21", ""),
        "15820": ("", None, ""),
        "J7355": ("Injection, something, 1 mg", "2026-01-01", ""),
        "77520": ("", "2025-10-01", "eviCore"),
    }
    assert rows["15820"].note == "effective since before 9/1/2019"
    assert rows["77520"].note.startswith("Green highlight: managed by eviCore")
    assert "arthroplasty" not in rows["22860"].evidence + rows["22860"].note


def test_a_code_table_aligned_to_the_bottom_of_its_rows_with_updates():
    # BCBSTX's commercial list: a note under a column title, each row's text ending on its
    # code's line, an "Updates" column that adds or removes codes from a date, and a footer
    # that ends with the page number
    table = page(
        [
            (
                100,
                [
                    (20, "Procedure Code"),
                    (155, "PA Category"),
                    (332, "Code Description"),
                    (491, "Managed By"),
                    (640, "Updates"),
                ],
            ),
            (112, [(120, "Note: Outpatient Utilization")]),
            (124, [(132, "Management category")]),
            (145, [(112, "Provider Administered Drug")]),
            (
                159,
                [
                    (20, "G2082"),
                    (112, "Therapy"),
                    (261, "Spravato, nasal spray"),
                    (487, "BCBSTX"),
                    (556, "Add effective 10/1/2026"),
                ],
            ),
            (175, [(112, "Provider Administered Drug")]),
            (
                189,
                [
                    (20, "J1562"),
                    (112, "Therapy"),
                    (261, "Injection, immune globulin"),
                    (487, "BCBSTX"),
                    (556, "Remove effective 4/1/2026"),
                ],
            ),
            (205, [(112, "Advanced Imaging/Radiology,")]),
            (
                219,
                [
                    (20, "70450"),
                    (112, "Cardiology"),
                    (261, "Computed tomography head"),
                    (487, "Carelon"),
                    (556, "_"),
                ],
            ),
            (235, [(112, "Infusion Site of Care")]),
            (
                249,
                [
                    (20, "J1747"),
                    (112, "Therapy"),
                    (261, "Injection, spesolimab"),
                    (487, "BCBSTX"),
                    (556, "Add to Infusion Site of Care Category 10/1/26."),
                ],
            ),
            (265, [(112, "Medical Oncology")]),
            (
                279,
                [
                    (20, "J9999"),
                    (112, "Care"),
                    (261, "Antineoplastic drug, NOC"),
                    (487, "Carelon"),
                    (556, "Add effective 07/01/24: Avzivi"),
                ],
            ),
            (577, [(141, "2026 BCBSTX Commercial Prior Authorization Code List"), (745, "1/62")]),
        ],
        rules=[95, 140],
        width=792,
    )
    rows = {r.code: r for r in parse([table])}
    assert {c: (r.category, r.vendor, r.starts, r.ends) for c, r in rows.items()} == {
        "G2082": ("Provider Administered Drug Therapy", "", "2026-10-01", None),
        "J1562": ("Provider Administered Drug Therapy", "", None, "2026-04-01"),
        "70450": ("Advanced Imaging/Radiology, Cardiology", "Carelon", None, None),
        "J1747": ("Infusion Site of Care Therapy", "", None, None),
        "J9999": ("Medical Oncology Care", "Carelon", None, None),
    }
    assert "Category 10/1/26" in rows["J1747"].note
    assert "Computed" not in rows["70450"].evidence + rows["70450"].note
    assert "62" not in rows["J9999"].note
