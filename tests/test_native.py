"""`placeOri` from Wikidata's P1705 - every gate tested on the real value that made it necessary."""

from __future__ import annotations

from src import native

TYPES = native.english_types(["province", "district", "state", "region", "parish", "county",
                              "governorate", "oblast", "territory", "island", "atoll"])


def st(value, lang, label="", english=""):
    return {"value": value, "lang": lang, "label": label, "english": english}


def decide(name, want, statements, affix=None, languages=()):
    return native.decide(name, want, statements, affix, TYPES, set(languages))


# --- the gates ----------------------------------------------------------------------


def test_a_clean_value_is_filled():
    got = decide("Kumanovo", "CYRILLIC", [st("Куманово", "mk", "Куманово", "Kumanovo")])
    assert got == (native.FILL, "Куманово")


def test_a_value_for_another_place_is_refused():
    # Iran's shifted join: the item behind Kerman's code is Lorestan.
    got = decide("Kerman", "ARABIC", [st("استان لرستان", "fa", "استان لرستان", "Lorestan Province")])
    assert got[0] == native.OTHER_PLACE


def test_a_swap_is_refused_even_though_the_names_look_alike():
    got = decide("Paktika", "ARABIC", [st("پکتيا", "ps", "پکتيا", "Paktia Province")])
    assert got[0] == native.OTHER_PLACE


def test_vandalism_is_refused_because_the_label_does_not_carry_it():
    # Najaf's P1705 reads "Najaf the impure"; its Arabic label does not.
    got = decide("Najaf", "ARABIC", [st("النجف الأنجس", "ar", "محافظة النجف", "Najaf Governorate")])
    assert got[0] == native.LABEL_DISAGREES


def test_a_typo_is_refused_the_same_way():
    got = decide("Cusco", "LATIN", [st("Cuszo", "es", "Departamento de Cusco", "Cusco")])
    assert got[0] == native.LABEL_DISAGREES


def test_a_name_in_another_countrys_script_is_refused():
    got = decide("Cà Mau", "LATIN", [st("ខេត្តទឹកខ្មៅ", "km", "ខេត្តទឹកខ្មៅ", "Cà Mau")])
    assert got[0] == native.WRONG_SCRIPT


def test_a_name_in_another_language_of_the_same_script_is_refused():
    # Shan State in Shan, where Myanmar's own native label is Burmese.
    got = decide("Shan", "MYANMAR", [st("မိူင်းတႆး", "shn", "မိူင်းတႆး", "Shan State")],
                 languages={"my"})
    assert got[0] == native.WRONG_LANGUAGE


def test_a_name_spelled_as_in_english_is_not_refused_for_its_language_tag():
    got = decide("Gaborone", "LATIN", [st("Gaborone", "tn", "Gaborone", "Gaborone")],
                 languages={"en"})
    assert got == (native.FILL, "Gaborone")


def test_several_values_are_left_for_a_person():
    got = decide("Southern Savonia", "LATIN",
                 [st("Etelä-Savo", "fi", "Etelä-Savo", "Southern Savonia"),
                  st("Södra Savolax", "sv", "Södra Savolax", "Southern Savonia")])
    assert got[0] == native.SEVERAL


def test_unpaired_brackets_are_refused():
    got = decide("Tunis", "ARABIC", [st("ولاية تونس)", "ar", "ولاية تونس", "Tunis Governorate")],
                 affix=(0, "ولاية"))
    assert got[0] == native.MALFORMED


# --- the short form ---------------------------------------------------------------------


def test_a_countrys_shared_type_word_is_found_from_its_values():
    got = native.affixes({"TUN": ["ولاية قبلي", "ولاية نابل", "ولاية سوسة", "ولاية توزر"],
                          "UKR": ["Вінницька область", "Сумська область", "Київ"]})
    assert got == {"TUN": (0, "ولاية")}                 # 2 of 3 is not "at least 3"


def test_a_word_that_is_part_of_the_name_is_never_a_type_word():
    got = native.affixes({"KIR": ["Gilbert Islands", "Line Islands", "Phoenix Islands"]})
    assert got == {}


def test_the_type_word_is_dropped_where_the_name_stays_intact():
    got = decide("Adana", "LATIN", [st("Adana ili", "tr", "Adana ili", "Adana Province")],
                 affix=(-1, "ili"))
    assert got == (native.FILL, "Adana")


def test_an_english_type_word_is_dropped_from_an_english_value():
    got = decide("Delta", "LATIN", [st("Delta State", "en", "Delta State", "Delta State")])
    assert got == (native.FILL, "Delta")


def test_the_short_form_is_not_written_where_it_would_be_a_genitive():
    # "Region of Samtskhe-Javakheti": without the type word the name is left in the genitive.
    got = decide("Samtskhe-Javakheti", "GEORGIAN",
                 [st("სამცხე-ჯავახეთის მხარე", "ka", "სამცხე-ჯავახეთის მხარე", "Samtskhe-Javakheti")],
                 affix=(-1, "მხარე"))
    assert got[0] == native.INFLECTED


# --- text -------------------------------------------------------------------------------


def test_plain_removes_a_cyrillic_stress_mark_and_nothing_a_script_needs():
    assert native.plain("Терно́пільська") == "Тернопільська"
    assert native.plain("Хэнтий") == "Хэнтий"                  # й survives
    assert native.plain("Λευκωσίας") == "Λευκωσίας"            # Greek tonos survives
    assert native.plain("ភ្នំពេញ") == "ភ្នំពេញ"                  # Khmer vowel signs survive
    assert native.plain("المنستــير") == "المنستير"             # typographic elongation goes


def test_a_country_without_its_own_native_name_takes_its_regions_script():
    turkey = ["Adana ili", "Bolu ili", "Van ili", "Rize ili", "ازمیر ولایت"]   # Izmir's is Ottoman
    assert native.country_script("", turkey) == "LATIN"
    assert native.country_script("", ["Adana ili"]) == ""      # one value decides nothing
    assert native.country_script("Việt Nam", []) == "LATIN"


def test_the_countrys_own_language_outranks_a_tie_among_its_regions():
    regions = [[st("a", "rki")], [st("b", "shn")], [st("c", "mnw")], [st("d", "my")]]
    assert native.country_languages([st("မြန်မာ", "my")], regions) == {"my"}
    assert native.country_languages([], regions) == set()     # a tie checks nothing
    assert native.country_languages([], [[st("a", "ar")], [st("b", "ar")], [st("c", "fa")]]) == {"ar"}
