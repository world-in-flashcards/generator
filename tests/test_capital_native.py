"""`capitalOri` from Overture and Wikidata: each gate on a synthetic input shaped like the real
value that made it necessary, since a wrong fill looks exactly like a right one in the file."""

from __future__ import annotations

from src import capital_native as cn
from src.capital_native import OvertureCapital as O
from src.capital_native import WikidataCapital as W


def decide(eng, ovt, wd, languages=("ru",), script="CYRILLIC", affixes=(), shared=(), words=()):
    return cn.decide(eng, ovt, wd, set(languages), script, set(affixes), set(shared), set(words))


def ovt(primary, english=None, id_="d1"):
    return (O(id_, english or "Petrozavodsk", primary, "locality"),)


def wd(label, lang="ru", english="Petrozavodsk", qid="Q1", p1705=()):
    return (W(qid, english, ((label, lang),) if label else (), tuple(p1705)),)


# --- agreement ---------------------------------------------------------------------------------


def test_the_same_name_from_both_is_filled():
    v = decide("Petrozavodsk", ovt("Петрозаводск"), wd("Петрозаводск"))
    assert (v.verdict, v.value) == (cn.FILL, "Петрозаводск")


def test_a_native_name_identical_to_the_english_one_is_still_filled():
    v = decide("Kisangani", ovt("Kisangani", "Kisangani"), wd("Kisangani", "fr", "Kisangani"),
               languages=("fr",), script="LATIN")
    assert (v.verdict, v.value) == (cn.FILL, "Kisangani")


def test_different_names_are_left():
    # Haiti: Wikidata's Haitian Creole label against OpenStreetMap's French name.
    v = decide("Cap-Haïtien", ovt("Cap-Haïtien", "Cap-Haïtien"), wd("Kap Ayisyen", "ht", "Cap-Haïtien"),
               languages=("ht",), script="LATIN")
    assert v.verdict == cn.DISAGREE


def test_the_same_name_spelled_differently_is_left_for_a_person():
    v = decide("Jalalabad", ovt("جلال آباد", "Jalalabad"), wd("جلال اباد", "ps", "Jalalabad"),
               languages=("ps",), script="ARABIC")
    assert v.verdict == cn.SPELLING
    # ...but an apostrophe drawn two ways is one spelling, and Wikidata's is written.
    v = decide("Fergana", ovt("Farg'ona", "Fergana"), wd("Fargʻona", "uz", "Fergana"),
               languages=("uz",), script="LATIN")
    assert (v.verdict, v.value) == (cn.FILL, "Fargʻona")


# --- the same place ----------------------------------------------------------------------------


def test_an_overture_capital_that_is_not_our_capital_is_refused():
    v = decide("Chaghcharan", ovt("فیروزکوه", "Firozkoh"), wd("چغچران", "ps", "Chaghcharan"),
               languages=("ps",), script="ARABIC")
    assert v.verdict == cn.OVERTURE_OTHER


def test_a_wikidata_capital_that_is_not_our_capital_is_refused():
    v = decide("Petrozavodsk", ovt("Петрозаводск"), wd("Кондопога", english="Kondopoga"))
    assert v.verdict == cn.WIKIDATA_OTHER


def test_the_same_item_reached_through_two_region_items_is_one_capital():
    # Latvia's municipalities: two region items name the same P36, which is not ambiguity.
    v = decide("Petrozavodsk", ovt("Петрозаводск"), wd("Петрозаводск") + wd("Петрозаводск"))
    assert v.verdict == cn.FILL


# --- language and script -----------------------------------------------------------------------


def test_a_label_in_another_script_is_refused():
    # Vietnam's Mekong capitals have Khmer labels; the country's script is Latin.
    v = decide("Sóc Trăng", ovt("Sóc Trăng", "Sóc Trăng"), wd("ឃ្លាំង", "km", "Sóc Trăng"),
               languages=("km",), script="LATIN")
    assert v.verdict == cn.WRONG_SCRIPT


def test_labels_outside_the_country_script_do_not_count_as_several():
    # Tunisia's country item carries `en` and `ms` beside `ar`; only the Arabic label is a native name.
    item = (W("Q1", "Sfax", (("صفاقس", "ar"), ("Sfax", "en"), ("Sfax", "ms"))),)
    v = decide("Sfax", ovt("صفاقس", "Sfax"), item, languages=("ar", "en", "ms"), script="ARABIC")
    assert (v.verdict, v.value) == (cn.FILL, "صفاقس")


def test_several_languages_giving_different_names_are_left():
    item = (W("Q1", "Abuja", (("Àbújá", "yo"), ("Abuja", "ha"))),)
    v = decide("Abuja", ovt("Abuja", "Abuja"), item, languages=("ha", "yo"), script="LATIN")
    assert v.verdict == cn.SEVERAL


def test_overture_is_compared_in_the_country_script_only():
    v = decide("Batna", ovt("Batna ⵜⴱⴰⵜⴻⵏⵜ باتنة", "Batna"), wd("باتنة", "ar", "Batna"),
               languages=("ar",), script="ARABIC")
    assert (v.verdict, v.value, v.overture_value) == (cn.FILL, "باتنة", "باتنة")


# --- type words --------------------------------------------------------------------------------


def test_a_learned_type_word_on_overture_is_set_aside():
    v = decide("Tabriz", ovt("شهر تبریز", "Tabriz"), wd("تبریز", "fa", "Tabriz"),
               languages=("fa",), script="ARABIC", affixes={(0, "شهر")})
    assert (v.verdict, v.value) == (cn.FILL, "تبریز")
    assert "Overture's `شهر`" in v.dropped


def test_a_type_word_not_learned_leaves_the_names_disagreeing():
    v = decide("Tabriz", ovt("شهر تبریز", "Tabriz"), wd("تبریز", "fa", "Tabriz"),
               languages=("fa",), script="ARABIC")
    assert v.verdict == cn.DISAGREE


def test_a_type_word_is_learned_only_from_several_capitals():
    pairs = {"IRN": [("شهر تبریز", "تبریز"), ("شهر قم", "قم"), ("شهر رشت", "رشت")],
             "SLV": [("Nueva San Salvador", "San Salvador")]}
    learned = cn.learn_affixes(pairs)
    assert learned == {"IRN": {(0, "شهر")}}


def test_an_unspaced_type_word_is_learned_as_characters_and_dropped_from_wikidata():
    pairs = {"THA": [(o, "เทศบาลเมือง" + o) for o in ("ชลบุรี", "ชุมพร", "ตาก")]}
    learned = cn.learn_affixes(pairs)
    assert learned == {"THA": {(0, "เทศบาลเมือง")}}
    v = decide("Tak", ovt("ตาก", "Tak"), wd("เทศบาลเมืองตาก", "th", "Tak"),
               languages=("th",), script="THAI", affixes=learned["THA"])
    assert (v.verdict, v.value) == (cn.FILL, "ตาก")


def test_a_shortened_wikidata_value_is_refused_where_the_language_inflects():
    v = decide("Poltava", ovt("Полтава", "Poltava"), wd("місто Полтава", "uk", "Poltava"),
               languages=("uk",), script="CYRILLIC", affixes={(0, "місто")})
    assert v.verdict == cn.INFLECTED


def test_a_character_affix_is_never_cut_from_a_spaced_script():
    # `شهر` is a word in `شهر تبریز` and the start of the name in `شهرکرد`.
    assert cn.strip("شهرکرد", {(0, "شهر")}) == ("شهرکرد", "")


def test_an_ending_both_sources_carry_is_withheld_unless_the_english_name_carries_it_too():
    shared = cn.shared_affixes({"CHN": ["合肥市", "福州市", "广州市"]})
    assert shared == {"CHN": {(-1, "市")}}
    v = decide("Hefei", ovt("合肥市", "Hefei"), wd("合肥市", "zh-hans", "Hefei"),
               languages=("zh-hans",), script="CJK", shared=shared["CHN"], words={"city"})
    assert v.verdict == cn.TYPE_WORD_BOTH
    v = decide("Changhua City", ovt("彰化市", "Changhua City"), wd("彰化市", "zh-tw", "Changhua City"),
               languages=("zh-tw",), script="CJK", shared=shared["CHN"], words={"city"})
    assert (v.verdict, v.value) == (cn.FILL, "彰化市")


def test_punctuation_is_not_a_shared_type_word():
    assert cn.shared_affixes({"BTN": ["སྤུ་ན་ཁ་", "ཀྲོང་གསར་", "བསམ་གྲུབ་ལྗོངས་མཁར་"]}) == {}


def test_language_cells_map_to_tags():
    assert cn.language_tags("Irish / English") == {"ga", "en"}
    assert cn.language_tags("Boa Vista Creole") is None


def test_the_rulings_drop_the_city_character_and_write_montenegro_in_latin():
    from src import capital_native as cn

    assert cn.strip("合肥市", cn.RULED_AFFIXES["CHN"]) == ("合肥", "市")
    assert cn.strip("청진시", cn.RULED_AFFIXES["PRK"]) == ("청진", "시")
    assert "TWN" not in cn.RULED_AFFIXES          # Taiwan's capitals carry City in English too
    assert cn.RULED_SCRIPTS["MNE"] == "LATIN"
