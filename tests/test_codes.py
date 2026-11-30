from pawatch.codes import Code, find, kind_of, words_beside


def texts(s: str, revenue: bool = False) -> list[str]:
    return [c.text + c.marker for c in find(s, revenue)]


def test_kinds():
    assert kind_of("27447") == "cpt"
    assert kind_of("0582T") == "cpt_letter"
    assert kind_of("0101U") == "cpt_letter"
    assert kind_of("J9271") == "hcpcs"
    assert kind_of("C50.019") is None  # ICD-10 diagnosis code
    assert kind_of("2027") is None
    assert kind_of("I7022") is None  # no HCPCS codes start with I


def test_lists_ranges_and_markers():
    assert texts("37254* 37256* E0616") == ["37254*", "37256*", "E0616"]
    assert texts("20982, 20983, 47370, 0582T,") == ["20982", "20983", "47370", "0582T"]
    assert texts("27130-27134, 27447") == ["27130-27134", "27447"]
    assert texts("E0100 – E0105") == ["E0100-E0105"]
    assert texts("0001U through 0099U") == ["0001U-0099U"]
    assert texts("27130- 27134") == ["27130-27134"]
    assert texts("*J0897 J1442*") == ["J0897*", "J1442*"]


def test_not_codes():
    assert texts("call 844-926- 4528, option 5") == []
    assert texts("C50.019 C50.011 Z42.1") == []
    assert texts("Lexington, KY 40512-4601") == []  # ZIP+4
    assert texts("E0100-L0105") == []  # not a range, and not one code either


def test_split_code_is_joined():
    assert texts("64656 6 4657 6 4658") == ["64656", "64657", "64658"]


def test_revenue_codes_only_in_runs():
    assert texts("900, 904, 910", revenue=True) == ["0900", "0904", "0910"]
    assert texts("up to 10 per request", revenue=True) == []
    # four-digit revenue codes in use (Centene: "1001, 1002, 944, 945"), never a year
    assert texts("1001, 1002, 944, 945", revenue=True) == ["1001", "1002", "0944", "0945"]
    assert texts("2025, 2026", revenue=True) == []
    # or one, named as such (Cigna: "Revenue Code 0161")
    assert texts("Revenue Code 0161", revenue=True) == ["0161"]
    assert texts("Revenue Code 0161") == []


def test_range_contains():
    r = Code("70551", "cpt", "70553")
    assert r.contains("70552") and not r.contains("70554")
    assert Code("E0100", "hcpcs", "E0105").contains("e0103")
    assert not Code("E0100", "hcpcs", "E0105").contains("K0103")


def test_words_beside():
    assert words_beside("procedure T1000 for the specific employer") == [
        "procedure",
        "for",
        "the",
        "specific",
        "employer",
    ]
    assert words_beside("900, 904, 910") == []
