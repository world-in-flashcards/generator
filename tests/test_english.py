"""`placeEng` from Wikidata and Overture: each rule on a synthetic input shaped like the real row
that made it necessary, since a wrong English name looks exactly like a right one in the file."""

from __future__ import annotations

from src import english as en
from src.english import Division, Region, Sources
from src.notedata import TypeTerm

TYPES = {
    "province": TypeTerm("province", "province"),
    "region": TypeTerm("region", "region"),
    "municipality": TypeTerm("municipality", "municipality"),
    "local council": TypeTerm("local council", "council"),
    "department": TypeTerm("department", "department"),
    "autonomous region": TypeTerm("autonomous region", "autonomous region"),
    "governorate": TypeTerm("governorate", "governorate"),
    "country": TypeTerm("country", "country"),
    "city": TypeTerm("city", "city"),
    "oblast": TypeTerm("oblast", "oblast"),
}
VOCAB = en.vocabulary(TYPES)


def region(ours, code="AFG.11_1", country="AFG", level=1, category="province", **kw):
    return Region(code=code, level=level, country=country, ours=ours, category=category, **kw)


def sources(wikidata="", overture="", title="", item="Q1", ovt_item="", primary=""):
    return Sources(items=(item,) if wikidata or title else (), labels=(wikidata,) if wikidata else (),
                   titles=(title,) if title else (),
                   overture=(Division("d1", overture, primary, ovt_item),) if overture or primary else (),
                   overture_join="gadm~ovt same")


def decide(r, s, **kw):
    return en.decide(r, s, VOCAB, **kw)


# --- agreement -----------------------------------------------------------------------------------


def test_both_sources_agreeing_on_another_name_fill_it():
    v = decide(region("Hilmand"), sources("Helmand Province", "Helmand Province", "Helmand Province"))
    assert (v.verdict, v.value) == (en.FILL, "Helmand")


def test_ours_differing_only_by_a_type_word_is_left():
    # `Kabul` against `Kabul Province`: the naming policy's form, not a defect.
    v = decide(region("Kabul"), sources("Kabul Province", "Kabul Province", "Kabul Province"))
    assert v.verdict == en.TYPE_WORD_ONLY
    # ...and a type word ours carries is never taken off either (the geosiwk rule).
    v = decide(region("Vinnytsia Oblast", country="UKR"), sources("Vinnytsia", "Vinnytsia"))
    assert v.verdict == en.TYPE_WORD_ONLY


def test_the_same_name_is_left():
    v = decide(region("Herat"), sources("Herat", "Herat"))
    assert v.verdict == en.SAME
    # An abbreviated Saint is the same name: Jersey's `Saint Helier` against Overture's `St Helier`.
    v = decide(region("Saint Helier", country="JEY"), sources("", "St Helier"))
    assert v.verdict == en.ONE_SOURCE_AGREES


def test_one_source_only_is_a_question_not_a_fill():
    v = decide(region("Saint Berlade", country="JEY", category="parish"), sources("", "St Brelade"))
    assert v.verdict == en.ONE_SOURCE_DIFFERS and v.verdict in en.ASKED and not v.value


def test_sources_that_disagree_with_each_other_are_a_question():
    # Maldives: Wikidata's code name against Overture's atoll name.
    v = decide(region("Raa", country="MDV", category="administrative atoll"),
               sources("Raa Atoll", "North Maalhosmadulu", "Raa Atoll"))
    assert v.verdict == en.SOURCES_DISAGREE and v.verdict in en.ASKED


def test_one_source_backing_ours_is_not_a_question():
    v = decide(region("Brest", country="BLR", category="region"), sources("Byerastsye Region", "Brest Region"))
    assert v.verdict == en.BACKED and v.verdict not in en.ASKED


def test_a_typed_cell_is_never_decided():
    v = decide(region("Helmand", typed="Helmand"), sources("Hilmand", "Hilmand"))
    assert v.verdict == en.TYPED


# --- the written form ----------------------------------------------------------------------------


def test_the_type_word_follows_ours_or_the_country():
    # Latvia's `Aizkraukles novads` carries a type word in Latvian, so the English one is kept.
    v = decide(region("Aizkraukles novads", country="LVA", category="municipality"),
               sources("Aizkraukle Municipality", "Aizkraukle Municipality"), native_affix="novads")
    assert v.value == "Aizkraukle Municipality"
    # A country whose cards mostly carry one keeps it: Yemen's `Aden Governorate`.
    v = decide(region("Adan", country="YEM", category="governorate"),
               sources("Aden Governorate", "Aden Governorate"), convention=True)
    assert v.value == "Aden Governorate"


def test_a_bare_describing_word_keeps_its_type_word():
    v = decide(region("Amajyaruguru", country="RWA"), sources("Northern Province", "Northern Province"))
    assert (v.verdict, v.value) == (en.FILL, "Northern Province")
    # ...from the title when neither source writes one: Cameroon's `South` is `South Region`.
    v = decide(region("Sud", country="CMR", category="region"),
               sources("South", "South", "South Region (Cameroon)"))
    assert v.value == "South Region"
    v = decide(region("Sud", country="CMR", category="region"), sources("South", "South"))
    assert v.verdict == en.GENERIC


def test_a_type_word_inside_a_name_is_not_taken_off():
    # El Salvador's `La Unión Department` once came out as `La`.
    assert en.stripped("La Unión Department", VOCAB) == "La Unión"
    assert en.stripped("North Caribbean Coast Autonomous Region", VOCAB) == "North Caribbean Coast"
    assert en.stripped("Municipality of Kavadarci", VOCAB) == "Kavadarci"
    assert en.stripped("Mexico City", VOCAB) == "Mexico City"
    assert en.stripped("Rabat, Malta", VOCAB, "Malta") == "Rabat"


def test_the_spelling_is_the_titles_where_the_sources_differ():
    v = decide(region("Louang Namtha", country="LAO"),
               sources("Lūang Namthā", "Luang Namtha", "Luang Namtha province"))
    assert v.value == "Luang Namtha"


# --- the gates -----------------------------------------------------------------------------------


def test_an_established_english_name_backs_ours():
    v = decide(region("Mogilev", country="BLR", category="region"),
               sources("Mahilyow Region", "Mahilyow Region", "Mogilev region"))
    assert v.verdict == en.TITLE_BACKS_OURS


def test_an_exonym_for_our_native_name_is_a_question():
    v = decide(region("Bormla", code="MT-06", country="MLT", category="local council"),
               sources("Cospicua", "Cospicua", "Cospicua", primary="Bormla"))
    assert v.verdict == en.EXONYM and v.verdict in en.ASKED
    # ...but a describing word translates, and a respelling is not an exonym.
    v = decide(region("Suðurland", country="ISL", category="region"),
               sources("Southern Region", "Southern Region", primary="Suðurland"))
    assert v.verdict == en.FILL
    v = decide(region("Nord-Kivu", country="COD"), sources("North Kivu", "North Kivu", primary="Nord-Kivu"))
    assert v.verdict == en.FILL


def test_overture_naming_another_wikidata_item_is_a_question():
    v = decide(region("Sanaa", country="YEM", category="governorate"),
               sources("Amanat al-Asimah", "Amanat al-Asimah", item="Q2", ovt_item="Q3"))
    assert v.verdict == en.DIFFERENT_ITEMS


def test_a_title_naming_a_third_place_is_a_question():
    v = decide(region("Addu", code="MV-01", country="MDV", category="city"),
               sources("Addu Atoll", "Addu Atoll", "Seenu Atoll"))
    assert v.verdict == en.TITLE_DIFFERS


def test_an_accented_name_where_placeori_is_plain_is_left():
    v = decide(region("Mwali", country="COM", native_cell="Mwali"), sources("Mohéli", "Mohéli"))
    assert v.verdict == en.ACCENT
    # ...unless a source spells it plain.
    v = decide(region("Mwali", country="COM", native_cell="Mwali"), sources("Mohéli", "Moheli"))
    assert (v.verdict, v.value) == (en.FILL, "Moheli")


def test_a_country_card_takes_the_wikipedia_title_only():
    v = decide(region("East Timor", code="TLS", country="TLS", level=0, category="country"),
               sources("Timor-Leste", "Timor-Leste", "Timor-Leste"))
    assert (v.verdict, v.value) == (en.FILL, "Timor-Leste")
    v = decide(region("Georgia", code="GEO", country="GEO", level=0, category="country"),
               sources("Sakartvelo", "Sakartvelo", "Georgia (country)"))
    assert v.verdict == en.COUNTRY_TITLE


def test_a_name_qualify_cannot_separate_is_withheld():
    # Malta's `Żebbuġ Gozo` and `Żebbuġ Malta` would both be `Żebbuġ`, local councils of one country.
    regions = {
        "MT-65": region("Żebbuġ Gozo", code="MT-65", country="MLT", category="local council"),
        "MT-66": region("Żebbuġ Malta", code="MT-66", country="MLT", category="local council"),
    }
    found = {"MT-65": sources("Żebbuġ", "Żebbuġ"), "MT-66": sources("Żebbuġ", "Żebbuġ")}
    verdicts = en.plan(regions, found, VOCAB, TYPES)
    assert {v.verdict for v in verdicts.values()} == {en.COLLIDES}
    # Alone, either would be filled.
    alone = en.plan({"MT-66": regions["MT-66"]}, {"MT-66": found["MT-66"]}, VOCAB, TYPES)
    assert alone["MT-66"].verdict == en.FILL


def test_withheld_regions_are_left():
    v = decide(region("An Giang", code="VN-44", country="VNM"), sources("X", "X"), withheld=True)
    assert v.verdict == en.WITHHELD


def test_a_report_row_round_trips():
    r = region("Hilmand", native="هلمند")
    s = sources("Helmand Province", "Helmand Province", "Helmand Province")
    row = en.as_row(r, s, decide(r, s))
    assert en.from_row(row) == (r, s)
