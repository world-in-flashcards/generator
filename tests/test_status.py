"""Choosing one political status from Wikidata's several.

Every rule here was measured before it was written, and two of them exist because a simpler
rule produces *wrong* answers that look plausible. Those cases are pinned.
"""

from __future__ import annotations

from src import status
from src.notedata import TypeTerm

TYPES = {
    "republic": TypeTerm("republic", "republic"),
    "state": TypeTerm("state", "state"),
    "canton": TypeTerm("canton", "canton"),
    "voivodeship": TypeTerm("province", "province"),
    "federal district": TypeTerm("federal district", "district"),
}


def choose(values, level=0, category="region", admin="Ruritania", parents=("Ruritania",),
           allow_composed=True):
    """Level 0 by default, because that is where `P31` is read.

    Level 1 derives its status from the adjudicated category and does not consult Wikidata at
    all (ruled 2026-09-18 by Jens Nordmark (@nordmarj)), so every rule about *choosing among P31
    values* is a level-0 rule - and still matters: a country card is where `unincorporated
    territory of the United States` and `special administrative region of China` come from.
    """
    return status.choose(values, level, category, admin, TYPES,
                         allow_composed=allow_composed, parents=parents)


# --- the plain cases ---------------------------------------------------------


def test_a_composed_status_gives_a_country_its_article():
    # Without it, `municipality of Marshall Islands` would be written into 105 cells.
    assert status.with_article("Marshall Islands") == "the Marshall Islands"
    assert status.with_article("Democratic Republic of the Congo") == "the Democratic Republic of the Congo"
    assert status.with_article("United Kingdom") == "the United Kingdom"
    assert status.with_article("Philippines") == "the Philippines"
    # a name ending in a plural or descriptive noun takes it too
    assert status.with_article("French Southern and Antarctic Lands") == "the French Southern and Antarctic Lands"
    assert status.with_article("Federated States of Micronesia") == "the Federated States of Micronesia"
    assert status.with_article("Seychelles") == "Seychelles"
    assert status.with_article("The Bahamas") == "The Bahamas"
    assert status.with_article("Kenya") == "Kenya"
    assert status.composed("province", "Solomon Islands", None).status == "province of the Solomon Islands"


def test_the_caribbean_netherlands_and_the_isle_of_man_take_their_article():
    # 24 cards wrote `of Caribbean Netherlands` and `of Isle of Man` until 2026-11-29 (T2-295).
    assert status.composed("special municipality", "Caribbean Netherlands").status == (
        "special municipality of the Caribbean Netherlands")
    assert status.composed("parish", "Isle of Man").status == "parish of the Isle of Man"
    assert status.with_article("Netherlands") == "the Netherlands"


def test_a_type_of_name_and_a_region_take_the_article_and_a_place_name_does_not():
    # Ruled 2026-11-29 by Jens Nordmark (@nordmarj) (T7-475, T1-270): the capital captions name such cards in running
    # text. A closed list of type words, so a place named `X of Y` keeps none.
    for name in ("Republic of Crimea", "Autonomous Republic of Crimea", "City of Zagreb", "Department of La Libertad",
                 "Canton of Jura", "Emirate of Dubai", "Capital Region of Denmark", "Community of Madrid",
                 "State of Mexico", "Flemish Region", "Tibet Autonomous Region", "Bay of Plenty Region",
                 "Arrondissement of Saint-Pierre (Martinique)", "East Region (Cameroon)",
                 "Sarah Baartman District Municipality", "Buffalo City Metropolitan Municipality"):
        assert status.with_article(name) == f"the {name}", name
    for name in ("Port of Spain (city)", "Region Zealand", "Bosnia and Herzegovina", "Saint Mark Parish (Grenada)",
                 "Minsk", "the Flemish Region", "Cēsis Municipality", "Orange County"):
        assert status.with_article(name) == name, name


def test_a_term_that_already_spends_its_of_is_joined_with_in():
    # Kazakhstan's Astana, Almaty and Shymkent are `cities of republican significance`, which
    # is the country's own term and what its Bureau of National Statistics writes. Composing
    # with `of` gives `city of republican significance of Kazakhstan`, which is not English;
    # `in` is English Wikipedia's own joint for the same phrase. Researched 2026-09-18.
    got = status.composed("city of republican significance", "Kazakhstan", None)
    assert got.status == "city of republican significance in Kazakhstan"
    assert got.origin == status.COMPOSED


def test_the_ordinary_joint_is_still_of():
    # The `in` rule reads the term, so a type word that merely *contains* the letters keeps
    # `of`: `oblast` and `province` must not be caught by a substring match on "of".
    assert status.composed("oblast", "Russia", None).status == "oblast of Russia"
    assert status.composed("province", "Poland", None).status == "province of Poland"
    assert status.composed("prof", "Ruritania", None).status == "prof of Ruritania"


def test_the_joint_reads_the_term_as_it_is_given():
    # The term arrives adjudicated from `unittypes.english`, so the joint is decided on the
    # words that will actually be written - not on a category that may resolve to something
    # else. A key that happens to sit in `types.tsv` is not looked up again.
    types = {"rs": TypeTerm("city of republican significance", "city")}
    assert status.composed("rs", "Kazakhstan", types).status == "rs of Kazakhstan"
    assert status.composed("city of republican significance", "Kazakhstan", types).status == \
        "city of republican significance in Kazakhstan"


def test_a_single_compound_phrase_is_taken_as_it_stands():
    got = choose(["canton of Ruritania"])
    assert got.status == "canton of Ruritania" and got.origin == status.ONE_COMPOUND


def test_bare_nouns_are_not_a_status():
    # `city`, `metropolis`, `nationality for sports` - true of the place, not its standing.
    assert choose(["big city", "metropolis"], allow_composed=False).status == ""


def test_a_country_is_a_sovereign_state_not_an_x_of_y():
    # 212 of 249 countries have no compound value at all, which a rule reading only compound
    # values would leave empty.
    got = status.choose(["sovereign state", "country", "landlocked country"], 0,
                        "country", "", TYPES)
    assert got.status == "sovereign state" and got.origin == status.SOVEREIGN_STATE


# --- the two tie-breaks ------------------------------------------------------


def test_our_own_category_breaks_a_tie():
    got = choose(["district of Ruritania", "republic of Ruritania"], category="republic")
    assert got.status == "republic of Ruritania" and got.origin == status.BY_CATEGORY


def test_the_more_specific_phrase_wins_when_category_cannot_decide():
    # `unincorporated territory of the United States` says strictly more than
    # `territory of the United States`.
    got = choose(["territory of Ruritania", "unincorporated territory of Ruritania"],
                 category="nothing-matching")
    assert got.status == "unincorporated territory of Ruritania"
    assert got.origin == status.BY_SPECIFICITY


# --- the two filters, each against a wrong answer the rule alone produces -----


def test_a_status_the_region_used_to_hold_is_refused():
    # Preferring the longest phrase rewards exactly these, because a historical status
    # carries more qualifying words than a current one. Five Spanish autonomous communities
    # came out as `historical province of Spain`, and Bremen as a state of the German
    # Confederation of 1815.
    assert not status.usable("historical province of Spain")
    assert not status.usable("state of the German Confederation 1815-1848 & 1850-1866")
    assert not status.usable("former region of Morocco")
    assert status.usable("province of Spain")
    assert status.usable("federated state of Germany")

    got = choose(["historical province of Ruritania", "province of Ruritania"])
    assert got.status == "province of Ruritania"


def test_a_phrase_that_does_not_name_the_parent_is_refused():
    # Wikidata's own P131 is the strongest filter available and costs nothing, because the
    # phrase and the parent come from the same record. It is what separated `federated
    # state of Germany` from `state in the Holy Roman Empire`, and removed `data set of a
    # specific country` from Goa.
    got = choose(["state in the Holy Roman Empire", "federated state of Ruritania"],
                 category="state")
    assert got.status == "federated state of Ruritania"

    got = choose(["data set of a specific country", "state of Ruritania"])
    assert got.status == "state of Ruritania"


def test_the_parent_filter_gives_way_rather_than_emptying_the_field():
    # If no phrase names the parent, the filter must not remove them all - a region whose
    # parent Wikidata records differently still has a usable status.
    got = choose(["province of Elsewhere"], parents=("Ruritania",))
    assert got.status == "province of Elsewhere"


# --- aliases and composition -------------------------------------------------


def test_a_correct_phrase_with_no_of_in_it_is_aliased():
    # `U.S. state` is fifty regions and one table entry.
    got = choose(["U.S. state"])
    assert got.status == "state of the United States" and got.origin == status.BY_ALIAS


def test_every_alias_maps_to_a_singular_phrase():
    for wrong, right in status.ALIASES.items():
        assert wrong == wrong.lower()
        assert right and not right.endswith("ies") and not right.endswith("Territories")


def test_composition_falls_back_on_what_we_already_know():
    # Where Wikidata answers with a settlement type instead of an administrative one -
    # Malta's local councils genuinely are towns - our own category and admin compose it.
    got = choose(["town", "village"], category="canton", admin="Switzerland")
    assert got.status == "canton of Switzerland" and got.origin == status.COMPOSED


def test_composition_does_not_resolve_the_term_a_second_time():
    """The term arrives adjudicated, and `types.tsv` has already had its say (ruled 2026-09-18).

    `composed` receives the term `unittypes.english` resolved, never a raw category, so
    `voivodeship` does not compose as `province of Poland`. Resolving it a second time would
    change the answer for 22 live units, because a term can itself be a category word elsewhere in
    `types.tsv`, and would change `status` only: the card's `category` field never has it, so the two
    would disagree.
    """
    fixture = {"voivodeship": TypeTerm("province", "province"),
               "island group": TypeTerm("administrative division", "division")}
    # Poland's own row in `unit_types.tsv` rules `voivodeship`, overturning the `types.tsv`
    # gloss and citing the usage; composition must not quietly put the gloss back.
    assert status.composed("voivodeship", "Poland", fixture).status == "voivodeship of Poland"
    # Kiribati shows why: `island group` is a `types.tsv` key whose own value
    # is the generic word every source about Kiribati denies.
    assert status.composed("island group", "Kiribati", fixture).status == \
        "island group of Kiribati"
    assert choose([], level=1, category="island group", admin="Kiribati").status == \
        "island group of Kiribati"


def test_composition_refuses_where_either_half_is_missing():
    # A level-0 unit has no admin, and composing from nothing invents rather than derives.
    assert status.composed("country", "", TYPES) is None
    assert status.composed("", "Poland", TYPES) is None


def test_nothing_at_all_is_an_empty_status_not_a_guess():
    got = choose([], category="", admin="", allow_composed=True)
    assert got.status == "" and got.origin == status.NONE


# --- level 1 derives, and does not read Wikidata (ruled 2026-09-18) ----------


def test_level_one_composes_from_the_category_and_ignores_wikidata():
    # P31 offers a generic class, and the adjudicated category answers better, so the category
    # composes the status.
    got = status.choose(["administrative territorial entity of Ruritania"], 1,
                        "oblast", "Ruritania", TYPES, parents=("Ruritania",))
    assert (got.status, got.origin) == ("oblast of Ruritania", status.COMPOSED)


def test_level_one_ignores_even_a_good_wikidata_phrase():
    # Not because the phrase is wrong, but because the field is derived: one rule, no
    # per-value adjudication, and the card agrees with its own `category`.
    got = status.choose(["province of Ruritania"], 1, "county", "Ruritania", TYPES,
                        parents=("Ruritania",))
    assert got.status == "county of Ruritania"


def test_level_zero_still_reads_wikidata_because_it_cannot_compose():
    # A country card has no `admin` to compose from, and three category values to choose
    # between - which is why `status` was added as a field at all.
    got = status.choose(["unincorporated territory of the United States"], 0,
                        "territory", "", TYPES, parents=("United States",))
    assert got.status == "unincorporated territory of the United States"


def test_level_one_with_nothing_to_compose_from_falls_back_rather_than_emptying():
    # `allow_composed=False` is the geoBoundaries placeholder guard: the category is the
    # seeded `region` and composing from it would write a known-bad value.
    got = status.choose(["province of Ruritania"], 1, "region", "Ruritania", TYPES,
                        allow_composed=False, parents=("Ruritania",))
    assert got.status == "province of Ruritania"
