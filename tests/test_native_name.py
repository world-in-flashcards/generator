"""Alternative native names, which both subdivision sources store pipe-separated.

Every case here is one the cards actually showed: 37 notes read `Tavush|Tavush in Russian`
until `placeOri` learned what `_category` had always known about that column.
"""

from __future__ import annotations

from src import boundaries

DAEJEON_DEFECT = "\uB300\uC804\uAD11\uC5ED\uC2DC(\u5927\u7530\u5EE3\u57DF\u5E02"
DAEJEON = "\uB300\uC804\uAD11\uC5ED\uC2DC"


def test_a_cell_with_no_alternative_is_returned_unchanged():
    # 3,681 of the 3,718, so this is the case that must not be disturbed.
    assert boundaries.native_name("Kymenlaakso", "FIN", "FIN.1_1") == "Kymenlaakso"
    assert boundaries.native_name("", "FIN", "FIN.1_1") == ""
    assert boundaries.native_name(None, "FIN", "FIN.1_1") == ""


def test_the_first_alternative_is_the_default():
    # Armenia gives Armenian | Russian and Korea Hangul | Hanja. Russian is not a native
    # name of an Armenian province, and Korean is written in Hangul.
    assert boundaries.native_name("A | B", "ARM", "ARM.1_1") == "A"
    assert boundaries.native_name("A | B", "KOR", "KOR.1_1") == "A"


def test_china_takes_the_second_because_the_mainland_writes_simplified():
    # The default would be wrong for thirteen of China's eighteen, which is why "take the
    # first" - what `_category` does with the same column - could not simply be reused.
    assert boundaries.native_name("Traditional|Simplified", "CHN", "CN-GD") == "Simplified"


def test_the_one_row_natural_earth_writes_backwards_is_keyed_on_its_code():
    # `CN-HL` alone is Simplified-first. A positional rule per country cannot be right when
    # the source's own order is inconsistent, so the exception states a fact about one cell.
    assert boundaries.native_name("Simplified|Traditional", "CHN", "CN-HL") == "Simplified"
    assert set(boundaries.NATIVE_ALTERNATIVE_BY_CODE) == {"CN-HL"}


def test_identical_alternatives_collapse_rather_than_being_chosen_between():
    # Four Chinese rows are the same string written twice; the pipe carries nothing.
    assert boundaries.native_name("X|X", "CHN", "CN-AH") == "X"
    assert boundaries.native_name("X | X", "ARM", "ARM.1_1") == "X"


def test_an_empty_alternative_is_not_an_answer():
    assert boundaries.native_name("A|", "ARM", "ARM.1_1") == "A"
    assert boundaries.native_name("|B", "ARM", "ARM.1_1") == "B"
    assert boundaries.native_name("|", "ARM", "ARM.1_1") == ""


def test_a_country_wanting_the_second_falls_back_where_there_is_no_second():
    assert boundaries.native_name("Only|", "CHN", "CN-XX") == "Only"


def test_the_separator_gadm_wrote_wrong_is_repaired_before_splitting():
    # GADM ships Daejeon as `Hangul(Hanja` with no closing bracket, where every other
    # Korean row uses ` | `. Repaired into that separator rather than into an answer, so
    # which half to keep stays decided in one place.
    assert boundaries.native_name(DAEJEON_DEFECT, "KOR", "KOR.5_1") == DAEJEON
    for defective, repaired in boundaries.GADM_NATIVE_SEPARATOR.items():
        assert "|" not in defective, defective
        assert "|" in repaired, repaired
        assert defective.count("(") != defective.count(")"), "repair only what is broken"
