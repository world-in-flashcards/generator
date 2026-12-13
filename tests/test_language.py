"""`language` is the language of the native-script fields, and P37 is not quite that.

The first version of this rule verified Nigeria's 31 states on the strength of one agreeing
row. That case is pinned, because it is the shape of thin evidence rather than a typo.
"""

from __future__ import annotations

from src import language

COUNTRY_OF = lambda code: code.split(".")[0].split("-")[0]  # noqa: E731


def state(ours, wikidata, natives):
    return language.country_state(set(ours) | set(wikidata) | set(natives),
                                  ours, wikidata, natives, COUNTRY_OF)


def verdict(code, ours, wikidata, natives):
    return language.verdict(code, ours, wikidata, state(ours, wikidata, natives),
                            COUNTRY_OF, natives)


# --- comparing ---------------------------------------------------------------


def test_one_of_several_we_name_is_agreement():
    assert language.compatible("Irish / English", ["English"])


def test_a_more_specific_name_is_a_disagreement_not_a_refinement():
    # `Standard High German` against `German` is the shape that would quietly rewrite 45
    # cells into a name no source of ours uses.
    assert not language.compatible("German", ["Standard High German"])
    assert not language.compatible("Bemba", ["English"])


def test_nothing_of_ours_cannot_disagree():
    assert language.compatible("", ["Anything"])


# --- the verdict --------------------------------------------------------------


def test_a_row_with_no_native_name_is_answered_before_any_country_evidence():
    # This is the correction. Per country, one agreeing row - Nigeria's country card,
    # reading `English` beside a native name of `Nigeria` - verified 31 states. That row is
    # compatible with any language and evidences none.
    ours = {"NGA": "English"}
    wd = {"NGA": ("English",), "NGA.1_1": ("English",)}
    natives = {"NGA": "Nigeria"}
    assert verdict("NGA.1_1", ours, wd, natives) == language.NO_NATIVE


def test_a_row_that_does_have_a_native_name_needs_the_country_to_agree():
    ours = {"FIN": "Finnish"}
    wd = {"FIN": ("Finnish",), "FIN.1_1": ("Finnish",)}
    natives = {"FIN": "Suomi", "FIN.1_1": "Uusimaa"}
    assert verdict("FIN.1_1", ours, wd, natives) == language.SAFE


def test_without_agreeing_evidence_a_row_with_a_native_name_is_untested():
    wd = {"XXX.1_1": ("Ruritanian",)}
    assert verdict("XXX.1_1", {}, wd, {"XXX.1_1": "Ruritania"}) == language.UNTESTED


def test_one_disagreeing_row_disqualifies_the_whole_country():
    # Deliberately blunt: the two questions have come apart somewhere in this country, and
    # which rows that reaches is not something the data says.
    ours = {"ZMB": "Bemba"}
    wd = {"ZMB": ("English",), "ZMB.1_1": ("English",)}
    assert verdict("ZMB.1_1", ours, wd, {"ZMB": "Zambia"}) == language.CONTESTED


def test_several_official_languages_is_ambiguous_whatever_else_is_true():
    wd = {"AFG.1_1": ("Pashto", "Dari")}
    assert verdict("AFG.1_1", {}, wd, {}) == language.AMBIGUOUS


def test_a_cell_that_is_already_filled_is_left_alone():
    assert verdict("A", {"A": "Finnish"}, {"A": ("Swedish",)}, {}) is None


def test_a_row_wikidata_says_nothing_about_yields_nothing():
    assert verdict("A", {}, {}, {}) is None
    assert verdict("A", {}, {"A": ()}, {}) is None


# --- what may be written without a person ------------------------------------


def test_only_two_verdicts_may_be_written_unattended():
    assert set(language.FILLABLE) == {language.SAFE, language.NO_NATIVE}
    assert all(v in language.VERDICTS for v in language.FILLABLE)


def test_every_writable_verdict_has_a_sentence_for_the_why_column():
    for v in language.FILLABLE:
        assert language.WHY[v] and "P37" in language.WHY[v]
