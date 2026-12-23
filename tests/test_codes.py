from src.codes import Level, check_levels, parse_many, parse_one

ALPHA2 = {"FI": "FIN", "NO": "NOR"}


def test_alpha3_and_case():
    assert parse_one("fin").value == "FIN"
    assert parse_one("FIN").level is Level.COUNTRY


def test_alpha2_normalises_via_dataset_table():
    code = parse_one("fi", ALPHA2)
    assert code.value == "FIN"
    assert code.level is Level.COUNTRY


def test_gid1():
    code = parse_one("FIN.12_1")
    assert code.value == "FIN.12_1"
    assert code.level is Level.ADM1
    assert code.country == "FIN"


def test_gid1_index_is_normalised():
    assert parse_one("FIN.07_1").value == "FIN.7_1"


def test_every_bad_entry_is_reported_not_just_the_first():
    good, problems = parse_many(["FIN", "ZZ", "FIN.1", "!!", "NOR"], ALPHA2)
    assert [c.value for c in good] == ["FIN", "NOR"]
    assert len(problems) == 3


def test_duplicates_collapse_and_order_is_preserved():
    good, _ = parse_many(["NOR", "FIN", "nor", "FIN"], ALPHA2)
    assert [c.value for c in good] == ["NOR", "FIN"]


def test_comments_and_blanks_ignored():
    good, problems = parse_many(["# a comment", "", "  ", "FIN"], ALPHA2)
    assert [c.value for c in good] == ["FIN"]
    assert problems == []


def test_level_mismatch_is_a_problem():
    good, _ = parse_many(["FIN", "FIN.1_1"], ALPHA2)
    problems = check_levels(good, Level.COUNTRY)
    assert len(problems) == 1
    assert problems[0].raw == "FIN.1_1"


def test_iso_3166_2_is_a_subdivision_code():
    # Natural Earth's admin-1 layer keys on ISO 3166-2, so the tool has to accept it
    # alongside GADM's GID_1.
    code = parse_one("FI-18", ALPHA2)
    assert code.value == "FI-18"
    assert code.level is Level.ADM1
    assert code.country == "FIN"  # the alpha-2 prefix resolves to the parent


def test_iso_3166_2_is_normalised_to_upper_case():
    assert parse_one("fi-18", ALPHA2).value == "FI-18"


def test_an_iso_3166_2_code_for_an_unknown_country_is_rejected():
    good, problems = parse_many(["ZZ-01"], ALPHA2)
    assert good == []
    assert "unknown ISO 3166-1 alpha-2" in problems[0].reason


def test_the_two_subdivision_schemes_are_never_collapsed_into_one():
    # A region has a different code in each source, so it is a different note. Silently
    # treating them as one would merge two datasets' idea of "first level": the duplicate
    # collapse folds case, never one scheme onto the other.
    good, problems = parse_many(["FI-18", "FIN.1_1", "fi-18"], ALPHA2)
    assert problems == []
    assert [c.value for c in good] == ["FI-18", "FIN.1_1"]


def test_gadm_second_level_codes_parse():
    # GID_2 extends the same scheme by one segment. GADM only: it is that dataset's
    # identity, and neither other source has an equivalent at this depth.
    from src.codes import Level, parse_one

    code = parse_one("FRA.11.3_1")
    assert code.value == "FRA.11.3_1"
    assert code.level is Level.ADM2
    assert code.country == "FRA"
    assert not code.is_country


def test_a_second_level_code_without_the_suffix_is_still_rejected():
    import pytest

    from src.codes import parse_one

    with pytest.raises(ValueError):
        parse_one("FRA.11.3")


def test_gadm_version_suffixes_are_preserved_not_normalised():
    """GADM's trailing "_n" is a version marker, and it varies.

    Measured across all 254 country files: 92 first-level codes end "_2" and 10482
    second-level ones - 22% of them. Normalising every code to "_1" made codes that
    --level expansion emits impossible to type back in.
    """
    from src.codes import Level, parse_one

    assert parse_one("MEX.9.6_2").value == "MEX.9.6_2"
    assert parse_one("MEX.9.6_2").level is Level.ADM2
    assert parse_one("XXX.5_2").value == "XXX.5_2"
    assert parse_one("XXX.5_2").level is Level.ADM1
    assert parse_one("FRA.11.3_1").value == "FRA.11.3_1"


def test_a_currency_is_no_region_code():
    """A currency's entity code (`ISO4217:EUR`) or key (`C000001`) is refused as a region, with the reason."""
    import pytest

    from src.codes import CURRENCY_CODE_RE, CURRENCY_KEY_RE, currency_code

    assert currency_code("EUR") == "ISO4217:EUR" and CURRENCY_CODE_RE.fullmatch("ISO4217:EUR")
    assert CURRENCY_KEY_RE.fullmatch("C000001") and not CURRENCY_KEY_RE.fullmatch("C00001")
    for word in ("ISO4217:EUR", "C000001"):
        with pytest.raises(ValueError, match="a currency, not a region"):
            parse_one(word)
    with pytest.raises(ValueError):
        currency_code("eur")
