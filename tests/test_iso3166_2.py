"""The ISO 3166-2 register as the source of `category` for geoBoundaries-keyed units.

Two of these read the committed `types.tsv` rather than a fixture, for the same reason
`test_name_fields.py` does: a category with no English term is a data defect, and a
fixture cannot regress one.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src import iso3166_2
from src.config import DEFAULT_TYPES_FILE
from src.notedata import load_types
from src import datasets

TYPES = load_types(datasets.resolve(DEFAULT_TYPES_FILE))


# --- the lookup itself -------------------------------------------------------


def test_the_register_answers_per_code_not_per_country():
    # The whole reason this beats the geoBoundaries catalogue: Latvia's tier is not one
    # thing, and a per-country value has to pick a side.
    assert iso3166_2.category("LV-002", "LVA") == "municipality"
    assert iso3166_2.category("LV-RIX", "LVA") == "state city"


def test_a_code_the_register_does_not_hold_returns_empty_not_a_guess():
    assert iso3166_2.category("EE-44", "EST") == ""      # a pre-2017 code
    assert iso3166_2.category("XX-ZZ", "XXX") == ""
    assert not iso3166_2.holds("EE-44")
    assert iso3166_2.holds("EE-45")


def test_a_parenthetical_gloss_is_not_part_of_the_category():
    # ISO writes Kiribati's as `Group of islands (20 inhabited islands)`.
    assert iso3166_2.category("KI-G", "KIR") == "group of islands"


# --- where the register and Wikidata disagree --------------------------------


def test_the_register_wins_where_wikidata_gives_the_settlement_not_the_tier():
    # Malta's local councils genuinely are towns and villages; that is what the place is,
    # not what the unit is. Wikidata answers `town` for MT-01.
    assert iso3166_2.category("MT-01", "MLT") == "local council"
    # Same shape: the Marshall Islands' municipalities are atolls.
    assert iso3166_2.category("MH-ALK", "MHL") == "municipality"


def test_wikidata_wins_where_the_register_glosses_a_term_english_already_has():
    # ISO writes `region` for Ukraine's oblasts, and the deck's other oblasts have to
    # answer to the same word.
    assert iso3166_2.category("UA-05", "UKR") == "oblast"
    # ...but `region` is exactly right for Morocco, which is why GLOSSED is keyed on the
    # country as well as the value. A global rewrite would break twelve correct rows.
    assert iso3166_2.category("MA-01", "MAR") == "region"


def test_the_united_kingdom_is_not_three_countries_and_a_province():
    # ISO's own inconsistency, inside one state.
    got = {iso3166_2.category(c, "GBR")
           for c in ("GB-ENG", "GB-SCT", "GB-WLS", "GB-NIR")}
    assert got == {"constituent country"}


# --- the vocabulary this feeds ------------------------------------------------


def test_every_glossed_value_resolves_to_a_term_the_types_table_carries():
    # A category with no `types.tsv` row has no English term and no qualifier, so a
    # collision involving it cannot be separated.
    for (country, _), value in iso3166_2.GLOSSED.items():
        assert value in TYPES, f"{country}: {value} is missing from types.tsv"


def test_the_glossed_table_states_a_change_rather_than_restating_a_value():
    for (country, value), replacement in iso3166_2.GLOSSED.items():
        assert value != replacement, f"{country}: {value} maps to itself"
        assert len(country) == 3 and country.isupper()
        assert value == value.lower() and replacement == replacement.lower()


@pytest.mark.parametrize("category", [
    "administrative atoll", "constituent country", "federal capital territory",
    "group of islands", "local council", "oblast", "pakistan administered area",
    "special island authority", "special municipality", "state city",
])
def test_the_categories_the_register_introduces_have_an_english_term(category):
    assert category in TYPES, f"{category} needs a types.tsv row"
    assert TYPES[category].english and TYPES[category].qualifier


# --- codes our sources ship that ISO has replaced ----------------------------

COUNTRY_OF = {"EE": "EST", "IN": "IND", "NZ": "NZL", "GR": "GRC", "OM": "OMN", "FR": "FRA"}


def test_a_stale_code_is_rewritten_to_the_one_the_register_holds():
    assert iso3166_2.current("EE-44") == "EE-45"    # geoBoundaries' pre-2017 Estonia
    assert iso3166_2.current("IN-CT") == "IN-CG"    # withdrawn by ISO
    assert iso3166_2.current("GR-A1") == "GR-I"     # Natural Earth's own invention
    assert iso3166_2.current("MT-01") == "MT-01"    # everything else is untouched


def test_every_rename_goes_from_a_code_the_register_lacks_to_one_it_holds():
    # Both halves matter. A rename away from a code ISO *does* hold would be changing a
    # correct answer, and one landing on a code it does not hold fixes nothing.
    for stale, live in iso3166_2.RENAMED.items():
        assert not iso3166_2.holds(stale), f"{stale} is in the register; do not rewrite it"
        assert iso3166_2.holds(live), f"{live} is not in the register"
        assert stale.split("-")[0] == live.split("-")[0], f"{stale} changes country"


def test_no_rename_collides_with_another_unit():
    # Both readers dissolve duplicate codes, so a rename onto an existing sibling would
    # silently merge two regions into one note rather than fail.
    assert len(set(iso3166_2.RENAMED.values())) == len(iso3166_2.RENAMED)
    assert not set(iso3166_2.RENAMED) & set(iso3166_2.RENAMED.values())


def test_the_renamed_codes_now_have_a_category():
    # The 16 rows the register gave no category were exactly these renamed codes, so this is the
    # check that the two defects were one.
    for live in iso3166_2.RENAMED.values():
        country = COUNTRY_OF[live.split("-")[0]]
        assert iso3166_2.category(live, country), f"{live} still has no category"

