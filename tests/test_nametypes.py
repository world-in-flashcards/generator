"""The candidate list for the naming policy's unit-type rule.

The list is evidence for a person, so what is tested is that it *shows* the awkward rows
rather than quietly resolving them.
"""

from __future__ import annotations

from src import nametypes
from src.notedata import TypeTerm

TYPES = {
    "prefecture": TypeTerm("prefecture", "prefecture"),
    "quarter": TypeTerm("district", "district"),      # Saint Lucia's own census
    "state": TypeTerm("state", "state"),
}


def flags(current, proposed, type_word, category, hand=False):
    return nametypes.flags_for(current, proposed, type_word, category, TYPES, hand)


def test_a_plain_candidate_carries_no_flag():
    assert flags("Kagoshima", "Kagoshima Prefecture", "Prefecture", "prefecture") == ()


def test_a_type_the_vocabulary_calls_something_else_is_flagged_not_dropped():
    # `types.tsv` records that Saint Lucia's quarters are districts in its own census and
    # that `quarter` is the FIPS and ISO term. Natural Earth would have us write
    # `Anse-la-Raye Quarter`. The two decisions are about different things - the type
    # vocabulary and the name - so they may legitimately differ, and a person decides.
    got = flags("Anse-la-Raye", "Anse-la-Raye Quarter", "Quarter", "quarter")
    assert any(nametypes.TYPES_DISAGREES in f for f in got)
    assert any("district" in f for f in got)


def test_a_name_that_already_carries_the_type_is_flagged():
    # The policy's own trap: `Kagoshima Prefecture (prefecture)` is how you ruin 168 names,
    # and appending to a name that already ends in the type is the same mistake earlier.
    got = flags("Kagoshima Prefecture", "Kagoshima Prefecture", "Prefecture", "prefecture")
    assert nametypes.ALREADY_TYPED in got


def test_a_hand_entered_name_is_flagged_because_writing_would_overwrite_it():
    got = flags("Tokyo", "Tokyo Metropolis", "Metropolis", "prefecture", hand=True)
    assert nametypes.HAND_ENTERED in got


def test_a_qualified_answer_is_flagged_because_the_type_may_replace_the_qualifier():
    # Qualifiers are derived, and a type in the name makes the type qualifier unnecessary -
    # so these rows change twice and are worth seeing before either change.
    got = flags("Santa Cruz (Bolivia)", "Santa Cruz Department", "Department", "department")
    assert nametypes.QUALIFIED in got


def test_the_proxy_is_exactly_name_plus_type():
    import pandas as pd

    frame = pd.DataFrame([
        {"iso_3166_2": "JP-46", "name": "Kagoshima", "name_en": "Kagoshima Prefecture",
         "type_en": "Prefecture", "adm0_a3": "JPN"},
        {"iso_3166_2": "FI-18", "name": "Uusimaa", "name_en": "Uusimaa",
         "type_en": "Region", "adm0_a3": "FIN"},
        {"iso_3166_2": "XX-1", "name": "A", "name_en": "B Region",
         "type_en": "Region", "adm0_a3": "XXX"},
    ])
    got = nametypes.candidates_from(frame)
    assert set(got) == {"JP-46"}, "only the rows whose English column is name plus type"


def test_a_row_missing_any_of_the_three_columns_is_not_a_candidate():
    import pandas as pd

    frame = pd.DataFrame([
        {"iso_3166_2": "XX-1", "name": "A", "name_en": "A Region", "type_en": "",
         "adm0_a3": "XXX"},
        {"iso_3166_2": "", "name": "B", "name_en": "B Region", "type_en": "Region",
         "adm0_a3": "XXX"},
    ])
    assert nametypes.candidates_from(frame) == {}


def test_the_summary_separates_clean_from_flagged():
    rows = [
        nametypes.Candidate("A", "JPN", "Kagoshima", "Kagoshima Prefecture",
                            "Prefecture", "prefecture", "crosswalk"),
        nametypes.Candidate("B", "LCA", "Anse", "Anse Quarter", "Quarter", "quarter",
                            "direct", flags=("types.tsv calls this type something else",)),
    ]
    report = nametypes.summary(rows)
    assert report["candidates"] == 2 and report["clean"] == 1 and report["flagged"] == 1
    assert report["by_country"] == {"JPN": 1, "LCA": 1}
    assert report["reached_by"] == {"crosswalk": 1, "direct": 1}
