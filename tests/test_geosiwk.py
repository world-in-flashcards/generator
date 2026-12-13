import collections
import io

import pytest

from src.geosiwk import Crosswalk, crosswalk, fold, normalise
from src import datasets


def note(place, admin="", ori=""):
    return {"placeEng": place, "placeOri": ori, "admin": admin}


BY_L0 = {"finland": "FIN", "suomi": "FIN"}
BY_PAIR = {
    ("germany", "bavaria"): {"DEU.2_1"},
    ("germany", "bayern"): {"DEU.2_1"},
    ("unitedstates", "washington"): {"US-DC", "US-WA"},
}


def test_every_note_lands_in_exactly_one_bucket():
    theirs = [
        note("Finland"),                      # matched at level 0
        note("Bavaria", "Germany"),           # matched on their placeEng
        note("Bayern", "Germany"),            # duplicate: DEU.2_1 already claimed
        note("Washington", "USA"),            # ambiguous: two of our codes
        note("Atlantis", "Nowhere"),          # no match
    ]
    cross = crosswalk(theirs, BY_L0, BY_PAIR)
    assert cross.accounted == len(theirs)
    assert set(cross.matched) == {"FIN", "DEU.2_1"}
    assert len(cross.duplicates) == 1 and cross.duplicates[0][0] == "DEU.2_1"
    assert len(cross.ambiguous) == 1
    assert sum(cross.unmatched_parent.values()) == 1


def test_a_second_note_claiming_a_taken_code_is_counted_not_dropped():
    # The bug this guards: `matched.setdefault(...)` discarded the second note silently,
    # so two of geosiwk's 1,555 vanished and the totals were short without saying so.
    theirs = [note("Bavaria", "Germany"), note("Bayern", "Germany")]
    cross = crosswalk(theirs, BY_L0, BY_PAIR)
    assert len(cross.matched) == 1
    assert len(cross.duplicates) == 1
    assert cross.accounted == 2
    # The first note wins; the duplicate never overwrites it.
    assert cross.matched["DEU.2_1"]["placeEng"] == "Bavaria"


def test_matching_is_bidirectional_across_both_name_fields():
    # Our placeEng holds the local name for a large minority, so their placeOri is often
    # the only side that matches. Croatia went from 0 of 21 to 18 on this alone.
    only_ori = [note("Bavaria (de)", "Germany", ori="Bayern")]
    assert set(crosswalk(only_ori, BY_L0, BY_PAIR).matched) == {"DEU.2_1"}
    only_eng = [note("Bavaria", "Germany", ori="")]
    assert set(crosswalk(only_eng, BY_L0, BY_PAIR).matched) == {"DEU.2_1"}


def test_the_accounting_invariant_is_enforced_not_assumed(monkeypatch):
    cross = Crosswalk(matched={"FIN": {}}, ambiguous=[{}], duplicates=[("FIN", {})],
                      unmatched_parent=collections.Counter({"Nowhere": 2}))
    assert cross.accounted == 5                                  # every bucket counts, the counter by its total
    # A bucket that loses a note stops the crosswalk rather than returning a short count.
    monkeypatch.setattr(Crosswalk, "accounted", property(lambda self: len(self.matched)))
    with pytest.raises(AssertionError, match="accounting error"):
        crosswalk([note("Finland"), note("Atlantis", "Nowhere")], BY_L0, BY_PAIR)


def test_fold_ignores_case_diacritics_and_a_trailing_qualifier():
    assert fold("Bolívar (co)") == fold("Bolivar") == "bolivar"
    assert fold("  Nuevo León ") == "nuevoleon"
    assert fold("") == ""


# --- normalising imported values ------------------------------------------------------


def test_a_trailing_qualifier_survives_because_the_card_still_needs_it():
    # Stripped once, on the reasoning that codes make them redundant. That was wrong, and
    # this test exists so it does not happen again: codes solve *file* identity, but the
    # learner never sees a code - only a map and an answer. Two La Riojas, Georgia the
    # country against Georgia the state, and capitals sharing a name across countries all
    # produce cards that are ambiguous to the person answering them.
    for value in ("La Rioja (ar)", "Georgia (country)", "Georgia (US)", "Victoria (au)",
                  "Sakha (Yakutia)", "Cocos (Keeling) Islands"):
        assert normalise("placeEng", value) == value
        assert normalise("placeOri", value) == value


def test_markup_and_invisible_spaces_go_but_meaningful_characters_stay():
    assert normalise("capitalIPA", "<br>") == ""
    assert normalise("mem", "Censor flag<br>") == "Censor flag"
    assert normalise("placeIPA", "/a\u00a0b/") == "/a b/"      # no-break space
    assert normalise("placeIPA", "/a\u2009b/") == "/a b/"      # thin space
    # An ampersand is data here: Tipperary really has two county towns.
    assert normalise("capitalEng", "Clonmel & Nenagh") == "Clonmel & Nenagh"


def test_the_sinhala_zero_width_joiner_survives():
    # It forms the ligature in "ශ්‍රී"; stripping it corrupts the word. This is the one
    # invisible character that must never be normalised away.
    sinhala = "\u0dc1\u0dca\u200d\u0dbb\u0dd3 \u0dbd\u0d82\u0d9a\u0dcf"
    assert normalise("placeOri", sinhala) == sinhala
    assert "\u200d" in normalise("placeOri", sinhala)


def test_phonemic_and_phonetic_ipa_delimiters_are_left_alone():
    # 433 cells use //, 1478 use []. That is the phonemic/phonetic distinction, not an
    # inconsistency, and normalising it would destroy meaning.
    assert normalise("placeIPA", "/kɑˈbəl/") == "/kɑˈbəl/"
    assert normalise("capitalIPA", "[kʰɑː.bʊ́l]") == "[kʰɑː.bʊ́l]"


# --- the guarded name-alone fallback ---------------------------------------------------

# Mirrors the real situation: only the *wrong* candidate carries these names, because a
# right one would have matched on (parent, name) and never reached the fallback.
FALLBACK_NAMES = {
    "limburg": {"NL-LI"},        # only the Dutch one is in our set under this name
    "redsea": {"SDN.11_1"},      # only Sudan's
    "bonaire": {"BES.1_1"},
}
FALLBACK_PARENTS = {
    "NL-LI": {"netherlands"},
    "SDN.11_1": {"sudan"},
    "BES.1_1": {"bonairesinteustatiusandsaba", "netherlands"},
}


def test_the_fallback_reaches_a_differently_filed_parent():
    # They file Bonaire under "the Netherlands"; we file it under BES. The chain that
    # connects them is BES's own parent, which is the Netherlands.
    theirs = [note("Bonaire", "the Netherlands")]
    cross = crosswalk(theirs, {}, {}, FALLBACK_NAMES, FALLBACK_PARENTS)
    assert set(cross.matched) == {"BES.1_1"}


def test_the_fallback_refuses_an_incompatible_parent():
    # Ungated, matching on the name alone puts Belgian Limburg onto Dutch Limburg and
    # Egypt's Red Sea Governorate onto Sudan's Red Sea state - the "different place, same
    # name" error this project keeps finding in other people's data. Both are measured,
    # not hypothetical: they are what an unguarded fallback did.
    for place, admin in (("Limburg", "Belgium"), ("Red Sea", "Egypt")):
        cross = crosswalk([note(place, admin)], {}, {}, FALLBACK_NAMES, FALLBACK_PARENTS)
        assert cross.matched == {}, f"{place} under {admin} should not have matched"
        assert cross.accounted == 1


def test_where_both_candidates_exist_the_compatible_one_wins():
    # The guard is a filter, not a veto: with a right answer available it selects it
    # rather than refusing the note. This is what keeps Dutch Limburg matching Dutch
    # Limburg while Belgian Limburg goes to Belgium's.
    names = {"limburg": {"NL-LI", "BEL.5_1"}}
    parents = {"NL-LI": {"netherlands"}, "BEL.5_1": {"belgium"}}
    assert set(crosswalk([note("Limburg", "Belgium")], {}, {}, names, parents).matched) == {"BEL.5_1"}
    assert set(crosswalk([note("Limburg", "the Netherlands")], {}, {},
                         names, parents).matched) == {"NL-LI"}


def test_the_fallback_is_off_when_no_index_is_supplied():
    # crosswalk() must behave exactly as before for callers that pass only the two
    # primary indexes, so the guard cannot silently change an existing run.
    cross = crosswalk([note("Bonaire", "the Netherlands")], {}, {})
    assert cross.matched == {} and cross.accounted == 1


# --- importing flags and emblems -------------------------------------------------------


def media_note(**fields):
    base = {f: "" for _, _, f in __import__("src.geosiwk", fromlist=["x"]).IMAGE_SLOTS}
    base["source"] = ""
    base.update(fields)
    return base


def test_media_plan_renames_to_our_scheme_and_pairs_the_urls(tmp_path):
    from src.geosiwk import media_plan

    for name in ("Sweden.png", "Sweden-2.png", "Sweden-e.png"):
        (tmp_path / name).write_bytes(b"x")
    note = media_note(
        flag1='<img src="Sweden.png">',
        flag2='<img src="Sweden-2.png">',
        emblem1='<img src="Sweden-e.png">',
        source="https://x/flag1 - https://x/flag2 - https://x/emblem1",
    )
    items, problems = media_plan({"SWE": note}, tmp_path)
    assert [i.basename for i in items] == ["SWE-f1.png", "SWE-f2.png", "SWE-e1.png"]
    assert [i.url for i in items] == ["https://x/flag1", "https://x/flag2", "https://x/emblem1"]
    assert problems == []


def test_the_map_is_never_imported():
    # We render our own, at a different projection and size. Theirs must not arrive.
    from src.geosiwk import IMAGE_SLOTS

    assert "map" not in {field for _, _, field in IMAGE_SLOTS}
    assert {role for role, _, _ in IMAGE_SLOTS} == {"flag", "emblem"}


def test_a_url_is_left_blank_rather_than_guessed_when_the_counts_disagree(tmp_path):
    # A wrong attribution is worse than a missing one: the field is the licence trail.
    from src.geosiwk import media_plan

    for name in ("A.png", "A-e.png"):
        (tmp_path / name).write_bytes(b"x")
    note = media_note(flag1='<img src="A.png">', emblem1='<img src="A-e.png">',
                      source="https://x/only-one")
    items, problems = media_plan({"FIN": note}, tmp_path)
    assert [i.url for i in items] == ["", ""]
    assert problems and "2 image(s) but 1 source URL" in problems[0]


def test_a_referenced_file_that_is_absent_is_reported_not_skipped(tmp_path):
    from src.geosiwk import media_plan

    note = media_note(flag1='<img src="missing.png">', source="https://x/a")
    items, problems = media_plan({"FIN": note}, tmp_path)
    assert items == []
    assert problems and "not in the media folder" in problems[0]


def test_attribution_never_overwrites_a_corrected_row(tmp_path):
    from src.geosiwk import MediaItem, read_attribution, write_attribution

    path = tmp_path / "sources.tsv"
    item = MediaItem(source_path=tmp_path / "x", basename="SWE-f1.png",
                     url="https://x/a", code="SWE", role="flag", ordinal=1)
    assert write_attribution(path, [item]) == 1
    rows = read_attribution(path)
    rows["SWE-f1.png"]["licence"] = "CC BY-SA 4.0"
    with io.open(path, "w", encoding="utf-8-sig", newline="") as fh:
        import csv as _csv
        from src.geosiwk import ATTRIBUTION_COLUMNS
        wtr = _csv.writer(fh, delimiter="\t", lineterminator="\n")
        wtr.writerow(ATTRIBUTION_COLUMNS)
        wtr.writerow([rows["SWE-f1.png"].get(c, "") for c in ATTRIBUTION_COLUMNS])
    # A second import must leave the licence somebody looked up alone.
    assert write_attribution(path, [item]) == 0
    assert read_attribution(path)["SWE-f1.png"]["licence"] == "CC BY-SA 4.0"


def test_attribution_keeps_every_column_the_file_already_has(tmp_path):
    from src.geosiwk import MediaItem, read_attribution, write_attribution

    path = tmp_path / "sources.tsv"
    path.write_text("file\tsource\tlicence\tcredit\tnote\tkeyline\nOLD-f1.png\thttps://x/o\t\t\t\tno\n",
                    encoding="utf-8-sig")
    flag = MediaItem(source_path=tmp_path / "x", basename="NEW-f1.png",
                     url="https://x/a", code="NEW", role="flag", ordinal=1)
    emblem = MediaItem(source_path=tmp_path / "y", basename="NEW-e1.png",
                       url="https://x/b", code="NEW", role="emblem", ordinal=1)
    assert write_attribution(path, [flag, emblem]) == 2
    rows = read_attribution(path)
    # Dropping `keyline` would silently put a keyline on every flag geosiwk prepared.
    assert rows["OLD-f1.png"]["keyline"] == "no"
    assert rows["NEW-f1.png"]["keyline"] == "no"
    assert rows["NEW-e1.png"]["keyline"] == ""


def region(code, placeEng, admin="", placeOri=""):
    return {"code": code, "fields": {"placeEng": placeEng, "admin": admin, "placeOri": placeOri}}


def test_second_pass_matches_through_wikidata_names_within_the_country():
    from src.geosiwk import match_by_names

    regions = [region("EST", "Estonia"), region("EE-37", "Harju maakond", "Estonia"),
               region("LVA", "Latvia")]
    note = {"placeEng": "Harju", "admin": "Estonia"}
    got = match_by_names([note], regions, {"EE-37": ["Harju County"]}, set())
    assert got.matched == {"EE-37": note}
    assert got.loose == {"EE-37"}


def test_second_pass_splits_alternatives_but_not_hyphenated_names():
    from src.geosiwk import name_keys

    whole, _ = name_keys("Corse / Corsica", "Bender - Tighina")
    assert {"corse", "corsica", "bender", "tighina"} <= whole
    assert name_keys("Ida-Viru")[0] == {"idaviru"}


def test_a_note_whose_only_match_is_taken_is_refused_not_moved_on():
    from src.geosiwk import match_by_names

    regions = [region("RUS", "Russia"), region("RUS.43_1", "Moscow", "Russia"),
               region("RUS.44_1", "Moscow Oblast", "Russia")]
    note = {"placeEng": "Moscow", "admin": "Russia"}
    got = match_by_names([note], regions, {}, {"RUS.43_1"})
    assert got.matched == {}
    assert "already has a note" in got.left[0][1]


def test_country_cards_never_match_without_their_type_words():
    from src.geosiwk import match_by_names

    # "Republic of China" less its type words is "China": Taiwan must not get China's note.
    regions = [region("CHN", "China"), region("TWN", "Taiwan")]
    note = {"placeEng": "Mainland", "admin": ""}
    china = {"placeEng": "China", "admin": ""}
    got = match_by_names([china, note], regions, {"TWN": ["Republic of China"]}, set())
    assert got.matched == {"CHN": china}


def test_fold_keeps_letters_nfkd_cannot_decompose():
    from src.geosiwk import fold

    assert fold("Međimurska") == fold("Medimurska")
    assert fold("Møre og Romsdal") == "moreogromsdal"


def test_a_name_that_only_drops_a_type_word_does_not_replace_ours():
    from src.geosiwk import only_type_words_differ

    assert only_type_words_differ("Vinnytsia Oblast", "Vinnytsia")
    assert not only_type_words_differ("Sofia", "Sofia Province")
    assert not only_type_words_differ("Harju maakond", "Harju")
    assert not only_type_words_differ("Alytaus", "Alytus")


def test_hand_rulings_are_validated(tmp_path):
    import pytest
    from src.geosiwk import HAND_COLUMNS, load_hand

    path = tmp_path / "hand.tsv"
    path.write_text("\t".join(HAND_COLUMNS) + "\n"
                    "Egypt\tLuxor\t\tuse\t\t\tno code\n"
                    "Egypt\tQena\t\tmaybe\tEGY.25_1\t\twhy\n"
                    "Egypt\tSohag\t\tuse\tEGY.27_1\tmap\twhy\n"
                    "Egypt\tMinya\t\tnot-used\t\t\t\n", encoding="utf-8")
    with pytest.raises(SystemExit) as err:
        load_hand(path)
    message = str(err.value)
    assert "needs a code" in message and "'maybe'" in message
    assert "cannot skip ['map']" in message and "every ruling says why" in message


def test_every_hand_ruling_in_the_committed_table_is_well_formed():
    from pathlib import Path
    from src.geosiwk import HAND_FILE, HAND_REPLACES, HAND_USE, load_hand

    rulings = load_hand(datasets.resolve("assets/notes") / HAND_FILE)
    acting = [r for r in rulings if r.ruling in (HAND_USE, HAND_REPLACES)]
    assert rulings and acting
    # One note per code: two rulings onto one region would let the second silently win.
    codes = [r.code for r in acting]
    assert len(codes) == len(set(codes))
    # A note ruled twice would contradict itself.
    keys = [r.key for r in rulings]
    assert len(keys) == len(set(keys))
