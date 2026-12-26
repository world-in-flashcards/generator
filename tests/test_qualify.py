from src import qualify
from src.notedata import TypeTerm
from src.qualify import Unit

TYPES = {
    "prefecture": TypeTerm("prefecture", "prefecture"),
    "province": TypeTerm("province", "province"),
    "city": TypeTerm("city", "city"),
    "region": TypeTerm("region", "region"),
    "state": TypeTerm("state", "state"),
    "federal district": TypeTerm("federal district", "district"),
    "country": TypeTerm("country", "country"),
}
COUNTRIES = {"ARG": "Argentina", "ESP": "Spain", "JPN": "Japan", "BLR": "Belarus",
             "USA": "United States of America", "GEO": "Georgia (country)"}


def test_a_unique_name_is_left_alone():
    # Every qualifier costs the learner reading effort. Most names need none.
    units = [Unit("FIN.1_1", "FIN", "Lapland", "region"),
             Unit("FIN.2_1", "FIN", "Kainuu", "region")]
    assert qualify.plan(units, TYPES, {}).qualifiers == {}


def test_a_region_named_after_its_own_capital_takes_its_type():
    # 290 units are like this. Without it, `capital -> place` shows "Kagoshima" and expects
    # "Kagoshima" - a card with nothing to learn.
    units = [Unit("JPN.1_1", "JPN", "Kagoshima", "prefecture", capital="Kagoshima")]
    assert qualify.plan(units, TYPES, COUNTRIES).qualifiers == {"JPN.1_1": "prefecture"}


def test_two_units_in_one_country_are_separated_by_type_not_country():
    # Minsk city against Minsk region: a country qualifier says nothing, because they share
    # the country. Only the type tells them apart.
    units = [Unit("BLR.5_1", "BLR", "Minsk", "region"),
             Unit("BLR.7_1", "BLR", "Minsk", "city")]
    got = qualify.plan(units, TYPES, COUNTRIES).qualifiers
    assert got == {"BLR.5_1": "region", "BLR.7_1": "city"}


def test_units_in_different_countries_are_separated_by_country_not_type():
    # Both La Riojas are provinces, so the type would distinguish nothing.
    units = [Unit("ARG.12_1", "ARG", "La Rioja", "province"),
             Unit("ESP.15_1", "ESP", "La Rioja", "province")]
    got = qualify.plan(units, TYPES, COUNTRIES).qualifiers
    assert got == {"ARG.12_1": "Argentina", "ESP.15_1": "Spain"}


def test_both_parts_appear_when_both_collisions_are_real():
    # Córdoba is a province in Argentina and in Spain, *and* its own capital is Córdoba.
    # Which Córdoba, and the province rather than the city - both facts are needed.
    units = [Unit("ARG.6_1", "ARG", "Córdoba", "province", capital="Córdoba"),
             Unit("ESP.14_1", "ESP", "Córdoba", "province")]
    got = qualify.plan(units, TYPES, COUNTRIES).qualifiers
    assert got["ARG.6_1"] == "province, Argentina"
    assert got["ESP.14_1"] == "Spain"


def test_a_type_is_never_appended_to_a_name_that_already_says_it():
    # The settled naming policy keeps the conventional English form for 168 units, so
    # `Kagoshima Prefecture` is the answer. Appending the type would ruin exactly those.
    units = [Unit("JPN.1_1", "JPN", "Kagoshima Prefecture", "prefecture",
                  capital="Kagoshima")]
    assert qualify.plan(units, TYPES, COUNTRIES).qualifiers == {}


def test_a_country_qualifier_is_never_added_to_a_country():
    # Its country is itself: `Georgia (Georgia)` helps nobody. The type is what separates
    # Georgia the country from Georgia the state.
    units = [Unit("GEO", "GEO", "Georgia", "country", is_country=True),
             Unit("US-GA", "USA", "Georgia", "state")]
    got = qualify.plan(units, TYPES, COUNTRIES).qualifiers
    assert got == {"GEO": "country", "US-GA": "United States of America"}


def test_a_typed_qualifier_is_replaced_rather_than_nested():
    # Yesterday's hand-written `La Rioja (Argentina)` must not become
    # `La Rioja (Argentina) (Argentina)`. The base name is what collides.
    units = [Unit("ARG.12_1", "ARG", "La Rioja (Argentina)", "province"),
             Unit("ESP.15_1", "ESP", "La Rioja", "province")]
    got = qualify.plan(units, TYPES, COUNTRIES).qualifiers
    assert got["ARG.12_1"] == "Argentina"
    assert qualify.apply("La Rioja (Argentina)", "Argentina") == "La Rioja (Argentina)"


def test_deriving_twice_changes_nothing():
    assert qualify.apply(qualify.apply("Minsk", "city"), "city") == "Minsk (city)"
    assert qualify.apply("Minsk", "") == "Minsk"


def test_collisions_a_qualifier_cannot_fix_are_reported_not_hidden():
    # Two units alike in name *and* type. Emitting two identical answers is the failure
    # this module exists to prevent, so it says so rather than pretending.
    units = [Unit("XXX.1_1", "XXX", "Central", "region"),
             Unit("XXX.2_1", "XXX", "Central", "region")]
    result = qualify.plan(units, TYPES, {"XXX": "Someplace"})
    assert result.unresolved == [("XXX.1_1", "XXX.2_1")]


def test_second_level_cards_alike_in_name_and_type_name_their_first_level_card():
    # Suzhou in Jiangsu and Suzhou in Anhui, both prefecture-level cities named after their seats: the type answers
    # the seat, and only the province tells the two apart (ruled 2026-12-24, "Add the province").
    types = {**TYPES, "prefecture-level city": TypeTerm("prefecture-level city", "prefecture-level city")}
    units = [Unit("CN-3205", "CHN", "Suzhou", "prefecture-level city", capital="Suzhou", parent="Jiangsu"),
             Unit("CN-3413", "CHN", "Suzhou", "prefecture-level city", capital="Suzhou", parent="Anhui"),
             Unit("CN-3501", "CHN", "Fuzhou", "prefecture-level city", capital="Fuzhou", parent="Fujian")]
    result = qualify.plan(units, types, {"CHN": "China"})
    assert result.qualifiers == {"CN-3205": "prefecture-level city, Jiangsu", "CN-3413": "prefecture-level city, Anhui",
                                 "CN-3501": "prefecture-level city"}
    assert result.unresolved == []


def test_a_parent_is_not_added_where_the_type_already_separates():
    units = [Unit("BLR.5_1", "BLR", "Minsk", "region", parent="Minsk Region"),
             Unit("BLR.7_1", "BLR", "Minsk", "city", parent="Minsk")]
    assert qualify.plan(units, TYPES, COUNTRIES).qualifiers == {"BLR.5_1": "region", "BLR.7_1": "city"}


def test_a_resolved_collision_is_not_reported_as_unresolved():
    units = [Unit("BLR.5_1", "BLR", "Minsk", "region"),
             Unit("BLR.7_1", "BLR", "Minsk", "city")]
    assert qualify.plan(units, TYPES, COUNTRIES).unresolved == []


def test_matching_ignores_case_diacritics_and_hyphens():
    units = [Unit("A.1_1", "A", "Nord-Trøndelag", "region", capital="Nord Trondelag")]
    assert qualify.plan(units, TYPES, {"A": "Norway"}).qualifiers == {"A.1_1": "region"}


def test_a_category_with_no_term_yields_no_type_qualifier():
    # It must not invent wording. A missing row is a gap in types.tsv, and inventing a word
    # here would hide it.
    units = [Unit("A.1_1", "A", "Same", "no-such-category", capital="Same")]
    assert qualify.plan(units, TYPES, {"A": "X"}).qualifiers == {}


# --- the qualifier follows the card's own category ------------------------------------------


def test_the_qualifier_comes_from_the_adjudicated_category_not_the_dataset_word():
    # Chelyabinsk's card says `oblast`; its answer said `(region)`, the dataset's gloss.
    types = {**TYPES, "oblast": TypeTerm("oblast", "oblast")}
    units = [Unit("RUS.11_1", "RUS", "Chelyabinsk", "oblast", dataset_category="region",
                  capital="Chelyabinsk")]
    assert qualify.plan(units, types, {}).qualifiers == {"RUS.11_1": "oblast"}


def test_a_word_types_tsv_has_no_row_for_keeps_the_dataset_qualifier_and_is_reported():
    """The measured alternative was worse: `Astana (city of republican significance)`.

    45 adjudicated words had no `types.tsv` row when qualifiers were re-keyed on 2026-09-20, and
    falling through to the phrase itself would have put five-word qualifiers into answers a
    learner types. The card keeps what it had, and the run names the word so somebody chooses one.
    """
    units = [Unit("KZ-71", "KAZ", "Astana", "city of republican significance",
                  dataset_category="city", capital="Astana")]
    plan = qualify.plan(units, TYPES, {})
    assert plan.qualifiers == {"KZ-71": "city"}
    assert plan.no_qualifier_row == {"city of republican significance": ["KZ-71"]}


def test_a_country_card_still_reads_country_now_that_its_category_is_a_polity_type():
    # `Georgia (country)` against `Georgia (United States)` is the established answer, and level 0
    # carries the polity type `sovereign state` as its category - so this is the fallback earning itself.
    types = {**TYPES, "sovereign state": TypeTerm("sovereign state", "country")}
    units = [Unit("GEO", "GEO", "Georgia", "sovereign state", dataset_category="country",
                  is_country=True),
             Unit("USA.11_1", "USA", "Georgia", "state", dataset_category="state")]
    plan = qualify.plan(units, types, COUNTRIES)
    assert plan.qualifiers["GEO"] == "country"
    assert plan.no_qualifier_row == {}          # the row exists, so nothing is reported


def test_nothing_falls_back_when_no_qualifier_is_needed():
    # The fallback is only consulted where a type qualifier is actually called for, so a unit that
    # collides with nothing cannot be reported as a missing row.
    units = [Unit("KZ-71", "KAZ", "Astana", "city of republican significance",
                  dataset_category="city")]
    plan = qualify.plan(units, TYPES, {})
    assert plan.qualifiers == {} and plan.no_qualifier_row == {}
