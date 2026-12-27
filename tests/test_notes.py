from shapely.geometry import Point

from src.boundaries import RegionRecord
from src.codes import parse_one
import pytest

from src import keys
from src.notes import FIELD_NAMES, UnknownEntity, build_note, derive_guid, guid_for

# The fixture records are keyed on GADM codes no card carries (Finland's cards are ISO-coded), so they
# are given entity rows here, as `python -m src.keys --mint` would give a new card one.
FIXTURE_CODES = ("FIN.1_1", "FIN.11_1")


@pytest.fixture(autouse=True)
def fixture_entities(monkeypatch):
    real = keys.entity_guids()
    table = {**real, **{c: derive_guid(c) for c in FIXTURE_CODES}}
    monkeypatch.setattr(keys, "entity_guids", lambda path=None: table)
    return table


def record(code="FIN.1_1", **kwargs):
    defaults = dict(
        name_en="Eastern Finland",
        name_native="Ita-Suomen laani",
        category="province",
        admin="Finland",
        continent="Europe",
        geometry=Point(25, 62),
        sources=["GADM 4.1"],
    )
    defaults.update(kwargs)
    return RegionRecord(code=parse_one(code), **defaults)


def test_guid_is_derived_from_the_code_and_is_stable():
    # The re-import-is-an-update contract. If this value changes, every note ever
    # generated becomes a stranger to the collection it lives in.
    assert guid_for("FIN") == guid_for(parse_one("FIN"))
    assert guid_for("FIN") == 'cJg|2KJC1!'
    assert guid_for("FIN") != guid_for("NOR")
    assert guid_for("FIN.1_1") != guid_for("FIN.11_1")
    # The derivation a GUID is minted with is unchanged (ruled 2026-10-20 by Jens Nordmark (@nordmarj): frozen at
    # that day's values).
    assert derive_guid("FIN") == derive_guid(parse_one("FIN")) == 'cJg|2KJC1!'


def test_the_guid_is_read_from_the_entity_table_never_derived(fixture_entities):
    """Ruled 2026-10-20 by Jens Nordmark (@nordmarj): the GUID is read from entities.tsv; a card with no
    row is refused, naming --mint, rather than given a GUID nobody recorded."""
    assert guid_for("FIN", entities={"FIN": "frozen"}) == "frozen"
    with pytest.raises(UnknownEntity, match="--mint"):
        guid_for("XX-NEW", entities={"FIN": "frozen"})
    with pytest.raises(UnknownEntity, match="entities.tsv"):
        guid_for("XX-NEW")
    assert build_note(record("FIN.11_1")).guid == fixture_entities["FIN.11_1"]


def test_maps_only_note_leaves_every_other_field_empty():
    note = build_note(record(), map_basename="FIN.1_1-m.png")
    filled = {k for k, v in note.fields.items() if v}
    # Exactly these: anything else would generate extra cards from the shared model.
    assert filled == {"placeEng", "placeOri", "category", "admin", "map", "source"}
    assert note.fields["map"] == '<img src="FIN.1_1-m.png">'
    assert len(note.ordered_fields()) == len(FIELD_NAMES)


def test_entered_text_beats_the_derived_value():
    note = build_note(record(), entered={"placeEng": "Ita-Suomi", "capitalEng": "Kuopio"})
    assert note.fields["placeEng"] == "Ita-Suomi"
    assert note.fields["capitalEng"] == "Kuopio"


def test_an_empty_entered_cell_leaves_the_derived_value_alone():
    # An empty cell is the absence of an opinion, not an instruction to blank the field.
    note = build_note(record(), entered={"placeEng": "", "capitalEng": ""})
    assert note.fields["placeEng"] == "Eastern Finland"
    assert note.fields["capitalEng"] == ""


def test_entered_text_cannot_reach_a_generated_field():
    # The loader refuses such a column, but build_note must not depend on that having
    # happened - the media reference is what the .apkg is packed from.
    note = build_note(
        record(),
        map_basename="FIN.1_1-m.png",
        entered={"map": '<img src="somewhere-else.png">', "source": "made up"},
    )
    assert note.fields["map"] == '<img src="FIN.1_1-m.png">'
    assert note.fields["source"] != "made up"


def test_tags_are_hierarchical_and_derived():
    note = build_note(record())
    assert note.tags == [
        "WiF::continent::europe::northern-europe",
        "WiF::country::Finland",
        "WiF::level::subdivision",
        "WiF::region-type::province",
    ]


def test_the_country_tag_is_the_country_cards_name_folded():
    # Ruled 2026-11-08 by Jens Nordmark (@nordmarj): the name, nested, accents folded, every run of
    # other characters an underscore; a country card's qualifier off, as `admin` has it.
    from src.notes import country_tag

    assert country_tag("São Tomé and Príncipe") == "WiF::country::Sao_Tome_and_Principe"
    assert country_tag("Åland Islands") == "WiF::country::Aland_Islands"
    assert country_tag("Guinea-Bissau") == "WiF::country::Guinea-Bissau"
    assert country_tag("Saint Helena, Ascension and Tristan da Cunha") ==         "WiF::country::Saint_Helena_Ascension_and_Tristan_da_Cunha"
    georgia = build_note(record("GEO", name_en="Georgia (country)", admin="", category="sovereign state"))
    assert "WiF::country::Georgia" in georgia.tags
    # A subdivision takes its country's name as the caller resolved it from the code.
    assert "WiF::country::Finland" in build_note(record(admin="Suomi"), admin="Finland").tags


def test_country_note_has_no_admin_and_tags_its_polity_type():
    note = build_note(record(code="FIN", category="sovereign state", admin=""))
    assert note.fields["admin"] == ""
    assert "WiF::level::country-or-territory" in note.tags
    assert "WiF::region-type::sovereign-state" in note.tags


def test_assets_fill_their_fields_and_join_the_media_list():
    note = build_note(record(), map_basename="FIN.1_1-m.png",
                      assets={"flag1": "FIN.1_1-f1.png", "emblem1": "FIN.1_1-e1.png"})
    assert note.fields["flag1"] == '<img src="FIN.1_1-f1.png">'
    assert note.fields["emblem1"] == '<img src="FIN.1_1-e1.png">'
    # Every referenced file has to be in the media list, or genanki packs a broken card.
    assert set(note.media_basenames) == {"FIN.1_1-m.png", "FIN.1_1-f1.png", "FIN.1_1-e1.png"}
    # Slots nobody sourced stay empty, so those templates do not fire.
    assert note.fields["flag2"] == "" and note.fields["emblem2"] == ""


def test_an_asset_cannot_invent_a_field():
    import pytest

    with pytest.raises(ValueError):
        build_note(record(), assets={"flag9": "x.png"})


# --- admin, resolved from the parent code ------------------------------------


def test_admin_label_drops_a_trailing_qualifier():
    from src.notes import admin_label

    # A qualifier disambiguates a card *answer* - Georgia the country against Georgia the
    # state. `admin` is a filter label and only ever holds countries, so it has nothing to
    # disambiguate and the qualifier would only make the label harder to read.
    assert admin_label("Luxembourg (country)") == "Luxembourg"
    assert admin_label("Georgia (country)") == "Georgia"
    assert admin_label("Ivory Coast") == "Ivory Coast"
    assert admin_label("") == ""
    # Only a *trailing* parenthetical, and only the last one.
    assert admin_label("Bosnia and Herzegovina") == "Bosnia and Herzegovina"


def test_a_resolved_admin_beats_the_dataset_string():
    # The bug this fixes: GADM says "Cote d'Ivoire" where the country's own card says
    # "Ivory Coast", so filtering on the country found the country and none of its 14
    # subdivisions. 200 rows across 19 countries were unfilterable this way.
    note = build_note(record(admin="Cote d'Ivoire"), admin="Ivory Coast")
    assert note.fields["admin"] == "Ivory Coast"


def test_no_resolved_admin_leaves_the_dataset_string_alone():
    # The fallback was a real case: Natural Earth gives the Siachen Glacier a SOVEREIGNT of
    # "Kashmir", which answers to no country code. Since 2026-11-22 the store refuses that one
    # (`boundaries.NE_SOVEREIGNTY_REFUSED`), so the card's admin is empty; the fallback stands
    # for any other unresolved string, where the dataset's own string is better than a blank.
    note = build_note(record(admin="Kashmir"))
    assert note.fields["admin"] == "Kashmir"


def test_admin_is_not_writable_from_the_master_file():
    # It is a generated field. The way to change it is to correct the *parent country's*
    # placeEng, which keeps one name per country instead of two that can drift apart.
    note = build_note(record(), admin="Ivory Coast", entered={"admin": "made up"})
    assert note.fields["admin"] == "Ivory Coast"


def test_the_new_fields_are_appended_after_status_and_move_nothing():
    """Anki stores a note's values as a positional list, so a field inserted anywhere but
    the end shifts every value after it. The seven `...Full` fields are 29-35."""
    assert FIELD_NAMES[27] == "status"
    assert FIELD_NAMES[28:35] == ["flag1Full", "flag2Full", "flag3Full", "flag4Full",
                                  "flag5Full", "emblem1Full", "emblem2Full"]
    # All seven, although flag4 and flag5 had no card template when they were added: a field is
    # free to add only before the first Anki import.


def test_other_languages_is_field_36_appended_after_the_twins():
    # Ruled 2026-09-26 by Jens Nordmark (@nordmarj): appended, never inserted,
    # so every field before it keeps the position it had.
    assert FIELD_NAMES[34] == "emblem2Full"
    assert FIELD_NAMES.index("otherLanguages") == 35   # field 36, counting from one
    assert len(set(FIELD_NAMES)) == len(FIELD_NAMES)


def test_other_languages_is_editable_and_counted_with_language():
    # Editable by construction - EDITABLE_FIELDS is FIELD_NAMES less the generated ones -
    # and a reading of a region's languages settles both fields, so they are one group.
    from src import notedata

    assert "otherLanguages" in notedata.EDITABLE_FIELDS
    assert "otherLanguages" not in notedata.GENERATED_FIELDS
    assert notedata.FIELD_GROUPS["language"] == ("language", "otherLanguages")
    assert notedata.GROUP_OF["otherLanguages"] == "language"


def test_other_languages_comes_from_the_master_file_like_any_editable_field():
    note = build_note(record(), entered={"language": "Finnish",
                                         "otherLanguages": "Swedish / Northern Sami"})
    assert note.fields["otherLanguages"] == "Swedish / Northern Sami"
    assert note.ordered_fields()[35] == "Swedish / Northern Sami"
    assert build_note(record()).fields["otherLanguages"] == ""


def test_the_guid_does_not_move_when_the_note_type_gains_a_field(monkeypatch):
    # The one property that must never regress. The GUID comes from the region code and
    # nothing else, so adding fields - or filling them - cannot orphan a note on re-import.
    from src import notes

    plain = build_note(record(), map_basename="FIN.1_1-m.png")
    monkeypatch.setattr(notes, "FIELD_NAMES", [*notes.FIELD_NAMES, "appendedField"])
    grown = build_note(record(), map_basename="FIN.1_1-m.png",
                       assets={"flag1": "FIN.1_1-f1.png", "flag1Full": "FIN.1_1-f1u.png"})
    assert "appendedField" in grown.fields and "appendedField" not in plain.fields
    assert plain.guid == grown.guid == guid_for("FIN.1_1")


def test_the_unmasked_twin_is_a_media_reference_like_any_other():
    note = build_note(record(), map_basename="FIN.1_1-m.png",
                      assets={"flag1": "FIN.1_1-f1.png", "flag1Full": "FIN.1_1-f1u.png"})
    assert note.fields["flag1Full"] == '<img src="FIN.1_1-f1u.png">'
    # Both basenames travel to the package and the manifest; sorted, so a warm run and a
    # cold one produce the same list.
    assert note.media_basenames == ["FIN.1_1-m.png", "FIN.1_1-f1.png", "FIN.1_1-f1u.png"]


# --- the level, composed into every picture's caption ---------------------------------
# A flag or emblem question must have one answer (ruled 2026-09-26 by Jens Nordmark
# (@nordmarj)): every picture states its level, so a look-alike at another level never needs
# naming. Composed from the code at build time, never stored in regions.tsv.


def test_a_subdivision_picture_states_its_level():
    note = build_note(record(), assets={"flag1": "FIN.1_1-f1.png", "emblem2": "FIN.1_1-e2.png"})
    assert note.fields["descFlag1"] == '<span class="lvl">Flag of a subdivision</span>'
    # An emblem slot says `Emblem` whatever it holds, a seal included.
    assert note.fields["descEmblem2"] == '<span class="lvl">Emblem of a subdivision</span>'


def test_a_country_picture_states_its_level():
    note = build_note(record(code="FIN", category="country", admin=""),
                      assets={"flag1": "FIN-f1.png", "emblem1": "FIN-e1.png"})
    assert note.fields["descFlag1"] == '<span class="lvl">Flag of a country or territory</span>'
    assert note.fields["descEmblem1"] == '<span class="lvl">Emblem of a country or territory</span>'


def test_a_caption_cell_follows_the_level_in_lower_case():
    note = build_note(record(), assets={"flag2": "FIN.1_1-f2.png", "emblem2": "FIN.1_1-e2.png"},
                      entered={"descFlag2": "Civil flag; near-identical to the flag of Cesar, Colombia",
                               "descEmblem2": "Seal"})
    assert note.fields["descFlag2"] == ('<span class="lvl">Flag of a subdivision; </span>civil flag; '
                                        "near-identical to the flag of Cesar, Colombia")
    assert note.fields["descEmblem2"] == '<span class="lvl">Emblem of a subdivision; </span>seal'


def test_a_proper_noun_keeps_its_capital():
    # Only the captions' own common words are lowered; a proper noun later in the caption is
    # untouched, and a caption that *starts* with one keeps its capital too.
    note = build_note(record(code="FIN", category="country", admin=""),
                      assets={"flag1": "FIN-f1.png", "flag2": "FIN-f2.png"},
                      entered={"descFlag1": "Also flown by Dubai",
                               "descFlag2": "Rautenflagge, civil and state flag"})
    assert note.fields["descFlag1"] == '<span class="lvl">Flag of a country or territory; </span>also flown by Dubai'
    assert note.fields["descFlag2"] == '<span class="lvl">Flag of a country or territory; </span>Rautenflagge, civil and state flag'


def test_no_picture_no_caption():
    note = build_note(record(), assets={"flag1": "FIN.1_1-f1.png"})
    for field in ("descFlag2", "descFlag3", "descFlag4", "descFlag5", "descEmblem1", "descEmblem2"):
        assert note.fields[field] == ""
    # A caption cell for a slot with no picture is shown on no card, and is left as written.
    note = build_note(record(), entered={"descFlag3": "State flag"})
    assert note.fields["descFlag3"] == "State flag"
    assert note.fields["flag3"] == ""


def test_the_level_is_not_written_into_the_data():
    entered = {"descFlag1": "Civil flag"}
    build_note(record(), assets={"flag1": "FIN.1_1-f1.png"}, entered=entered)
    assert entered == {"descFlag1": "Civil flag"}


def test_a_pictures_credit_reaches_source_and_a_repeated_line_is_listed_once():
    # Each picture's `source` line is its URL and, where its row has one, its credit (ruled 2026-10-23
    # by Jens Nordmark (@nordmarj)); the note lists each line once, in order, joined with <br>.
    from src import assets

    credited = assets.source_line({"source": "https://x/a.svg", "credit": "Designed by Gerard V. Aflague"})
    plain = assets.source_line({"source": "https://x/b.svg", "credit": ""})
    note = build_note(record(sources=["GADM 4.1", credited, credited, plain]))
    assert note.fields["source"] == \
        "GADM 4.1<br>https://x/a.svg (credit: Designed by Gerard V. Aflague)<br>https://x/b.svg"


def test_a_masked_picture_is_its_twin_under_its_overlay():
    from src import notes as notes_mod

    assert notes_mod.stacked_field("FIN-f1u.png", "FIN-f1o.png") == (
        '<span class="wifmap"><img src="FIN-f1u.png"><img src="FIN-f1o.png"></span>')
    assert notes_mod.stacked_field("FIN-f1.png") == '<img src="FIN-f1.png">'
    for bad in (("FIN-f1u.png",) * 2, ("FIN-f1o.png", "FIN-f1u.png"), ("FIN-f1u.png", "FIN-f2o.png"),
                ("FIN-f1u.png", "SWE-f1o.png")):
        with pytest.raises(ValueError):
            notes_mod.stacked_field(*bad)


def test_a_subdivisions_question_names_its_bases_locator():
    """A hidden `<img>` names the shared base by `src` (which Anki rewrites on an update import) and its `data-loc` the
    globe locator's box, for the front's script (ruled 2026-11-21 by Jens Nordmark (@nordmarj)); a card with no shared base carries none."""
    loc = "1064 768 688.896 392.448 358.656 358.656"
    rec = record()
    n = build_note(rec, map_layers=("FIN-b1.svg", "FIN.1_1-o.svg"), question_map="FIN-q4-5-8.svg",
                   question_locator=loc)
    assert n.fields["questionMap"] == ('<img src="FIN-q4-5-8.svg" data-code="FIN.1_1">'
                                       f'<img class="qlocsrc" src="FIN-b1.svg" data-loc="{loc}">')
    # A country drawn in parts: the answer map draws its part's base, the question the whole country's locator.
    n = build_note(rec, map_layers=("FIN-b3.svg", "FIN.1_1-o.svg"), question_map="FIN-q4-5-8.svg",
                   question_locator=loc, question_locator_map="FIN-b1.svg")
    assert f'<img class="qlocsrc" src="FIN-b1.svg" data-loc="{loc}">' in n.fields["questionMap"]
    assert {"FIN-b1.svg", "FIN-b3.svg"} <= set(n.media_basenames)
    # Its locator stays where the card's own map is drawn whole.
    n = build_note(rec, map_layers=("FIN.1_1-m.svg",), question_map="FIN-q4-5-8.svg",
                   question_locator=loc, question_locator_map="FIN-b1.svg")
    assert f'<img class="qlocsrc" src="FIN-b1.svg" data-loc="{loc}">' in n.fields["questionMap"]
    n = build_note(rec, map_layers=("FIN.1_1-m.svg",), question_map="FIN-q4-5-8.svg", question_locator=loc)
    assert "data-loc" not in n.fields["questionMap"]


# --- a note ends with a full stop (ruled 2026-11-29 by Jens Nordmark (@nordmarj)) ---------------------------------


def test_a_note_ends_with_a_full_stop_added_at_build_time():
    from src.notes import end_sentence

    assert build_note(record(), entered={"note": "Sovereignty claimed by the Comoros"}).fields["note"] == (
        "Sovereignty claimed by the Comoros.")
    assert build_note(record(), entered={"note": "Seat of government."}).fields["note"] == "Seat of government."
    assert build_note(record()).fields["note"] == ""
    assert end_sentence("Its capital moved in 2021 (from Kolonia)") == "Its capital moved in 2021 (from Kolonia)."
    assert end_sentence("Is it a country?") == "Is it a country?"
    assert end_sentence("Called 'the Rock!'") == "Called 'the Rock!'"
    assert end_sentence("(See the note on Cyprus.)") == "(See the note on Cyprus.)"
    assert end_sentence('Known as "Little Paris"') == 'Known as "Little Paris".'
    assert end_sentence("Merged in 2024 ") == "Merged in 2024."


# --- captions naming other cards, composed at build time (ruled 2026-11-29 by Jens Nordmark (@nordmarj)) ----------


def _card(code, place, admin="", pictures=(), caption=None, slot="flag1"):
    from types import SimpleNamespace

    from src.notes import compose_caption, card_level

    parsed = parse_one(code, {"AE": "ARE", "BO": "BOL", "EC": "ECU", "CR": "CRI", "CO": "COL", "ES": "ESP",
                              "GB": "GBR", "US": "USA", "MT": "MLT", "DE": "DEU", "CH": "CHE", "IN": "IND",
                              "BA": "BIH", "SH": "SHN"})
    fields = {name: "" for name in FIELD_NAMES}
    fields.update(placeEng=place, admin=admin)
    for picture in pictures:
        fields[picture] = f'<img src="{code}-{picture}.png">'
    if caption is not None:
        field = "descFlag" + slot[-1] if slot.startswith("flag") else "descEmblem" + slot[-1]
        fields[field] = compose_caption(slot, caption, card_level(parsed)) if fields[slot] else caption
    return SimpleNamespace(code=parsed, fields=fields)


def test_a_reference_is_written_as_the_named_cards_current_answers():
    from src.notes import compose_named_cards

    santa_cruz = _card("BO-S", "Santa Cruz Department", "Bolivia", ["flag1"],
                       "Near-identical to {flag: ES-AN EC-R CO-CES}")
    andalusia = _card("ES-AN", "Andalusia", "Spain", ["flag1", "flag2"])
    los_rios = _card("EC-R", "Los Ríos Province", "Ecuador", ["flag1"])
    cesar = _card("CO-CES", "Cesar Department", "Colombia", ["flag1"])
    ajman = _card("AE-AJ", "Emirate of Ajman", "United Arab Emirates", ["flag1"], "Also flown by {AE-DU}")
    dubai = _card("AE-DU", "Emirate of Dubai", "United Arab Emirates", ["flag1"])
    notes = [santa_cruz, andalusia, los_rios, cesar, ajman, dubai]
    assert compose_named_cards(notes) == []
    assert santa_cruz.fields["descFlag1"] == (
        '<span class="lvl">Flag of a subdivision; </span>near-identical to the flags of Andalusia (Spain), '
        "Los Ríos Province (Ecuador) and Cesar Department (Colombia)")
    assert ajman.fields["descFlag1"] == ('<span class="lvl">Flag of a subdivision; </span>'
                                         "also flown by the Emirate of Dubai")
    # Composing twice changes nothing: the deck and its manifest each compose.
    before = [dict(n.fields) for n in notes]
    compose_named_cards(notes)
    assert [n.fields for n in notes] == before


def test_a_qualifier_takes_the_country_inside_it_and_a_country_card_is_named_alone():
    from src.notes import compose_named_cards, reference_name

    assert reference_name(_card("CR-C", "Cartago (province)", "Costa Rica")) == "Cartago (province, Costa Rica)"
    assert reference_name(_card("IN-PB", "Punjab (India)", "India")) == "Punjab (India)"
    assert reference_name(_card("GB-NIR", "Northern Ireland", "United Kingdom")) == "Northern Ireland (United Kingdom)"
    assert reference_name(_card("NLD", "Netherlands")) == "the Netherlands"
    lux = _card("LUX", "Luxembourg", "", ["flag1"], "National flag; near-identical to {flag: NLD}")
    nld = _card("NLD", "Netherlands", "", ["flag1"])
    compose_named_cards([lux, nld])
    assert lux.fields["descFlag1"].endswith("national flag; near-identical to the flag of the Netherlands")


def test_the_build_refuses_a_card_that_is_gone_or_has_lost_its_picture():
    from src.notes import compose_named_cards

    luqa = _card("MT-25", "Luqa (council)", "Malta", ["flag1"], "Near-identical to {flag: GB-NIR US-AL}")
    northern_ireland = _card("GB-NIR", "Northern Ireland", "United Kingdom")       # its flags dropped 2026-10-07
    alabama = _card("US-AL", "Alabama", "United States", ["flag1"])
    with pytest.raises(ValueError, match="GB-NIR, which has no flag"):
        compose_named_cards([luqa, northern_ireland, alabama])
    gone = _card("MT-25", "Luqa (council)", "Malta", ["flag1"], "Near-identical to {flag: XX-ZZ}")
    with pytest.raises(ValueError, match="XX-ZZ, which is no card of the deck"):
        compose_named_cards([gone], live=set())
    itself = _card("MT-25", "Luqa (council)", "Malta", ["flag1"], "Same design as {flag: MT-25}")
    with pytest.raises(ValueError, match="names its own card"):
        compose_named_cards([itself])
    slot = _card("BO-N", "Pando Department", "Bolivia", ["flag1"], "Near-identical to {flag: DE-SN@flag2}")
    saxony = _card("DE-SN", "Saxony", "Germany", ["flag1"])
    with pytest.raises(ValueError, match="DE-SN, which has no flag2"):
        compose_named_cards([slot, saxony])
    # A bare reference asks for the caption slot's own role: an emblem caption, an emblem.
    emblem = _card("AE-AJ", "Emirate of Ajman", "United Arab Emirates", ["emblem1"], "Also used by {AE-DU}",
                   slot="emblem1")
    dubai = _card("AE-DU", "Emirate of Dubai", "United Arab Emirates", ["flag1"])
    with pytest.raises(ValueError, match="AE-DU, which has no emblem"):
        compose_named_cards([emblem, dubai])


def test_a_malformed_reference_is_refused():
    from src.notes import references

    assert [(r.role, r.codes) for r in references("Near-identical to {flag: DE-SN@flag2, PRI.10_1}")] == [
        ("flag", (("DE-SN", "flag2"), ("PRI.10_1", None)))]
    for bad in ("Also flown by {Dubai}", "Near-identical to {flag: }", "Also flown by {AE-DU", "Also } flown"):
        with pytest.raises(ValueError):
            references(bad)


def test_a_partial_build_leaves_out_a_live_card_it_did_not_build():
    from src.notes import compose_named_cards

    both = _card("CO-ARA", "Arauca Department", "Colombia", ["flag1"],
                 "Same design as {flag: EC-B}; near-identical to {flag: BO-L}")
    bolivar = _card("EC-B", "Bolívar Province", "Ecuador", ["flag1"])
    notices = compose_named_cards([both, bolivar], live={"BO-L"})
    assert notices == ["CO-ARA descFlag1: BO-L is not in this build, left out of the caption"]
    assert both.fields["descFlag1"] == ('<span class="lvl">Flag of a subdivision; </span>'
                                        "same design as the flag of Bolívar Province (Ecuador)")
    alone = _card("BO-L", "La Paz Department", "Bolivia", ["flag1"], "Near-identical to {flag: CO-ARA}")
    compose_named_cards([alone], live={"CO-ARA"})
    assert alone.fields["descFlag1"] == '<span class="lvl">Flag of a subdivision</span>'


def test_a_slot_with_no_picture_shows_no_caption_so_a_reference_there_is_emptied():
    from src.notes import compose_named_cards

    card = _card("AE-AJ", "Emirate of Ajman", "United Arab Emirates", [], "Also flown by {AE-DU}")
    compose_named_cards([card], live=set())
    assert card.fields["descFlag1"] == ""


def test_a_country_naming_its_own_subdivision_leaves_its_own_name_off():
    from src.notes import compose_named_cards

    bih = _card("BIH", "Bosnia and Herzegovina", "", ["flag1"], "Also flown by {BA-BRC}")
    brcko = _card("BA-BRC", "Brčko District", "Bosnia and Herzegovina", ["flag1"],
                  "The flag of {BIH}; this district's statute allows it no other")
    compose_named_cards([bih, brcko])
    assert bih.fields["descFlag1"].endswith("</span>also flown by Brčko District")
    assert brcko.fields["descFlag1"].endswith(
        "</span>the flag of Bosnia and Herzegovina; this district's statute allows it no other")


def test_a_composed_name_that_spells_the_cards_own_answer_is_refused():
    from src.notes import compose_named_cards

    island = _card("SH-HL", "Saint Helena", "Saint Helena, Ascension and Tristan da Cunha", ["flag1"],
                   "Also flown by {SHN}")
    territory = _card("SHN", "Saint Helena, Ascension and Tristan da Cunha", "", ["flag1"])
    with pytest.raises(ValueError, match="would name the card's own answer"):
        compose_named_cards([island, territory])


def test_a_named_card_in_the_captioned_cards_own_country_is_written_without_it():
    # Ruled 2026-11-29 by the lead: every flag and emblem front hides the card's country behind its "Show country" hint
    # (`admin`), so a caption naming a card of the same country must not print it. Matched on country codes, never names:
    # here the named card's `admin` is deliberately misspelt, and a card of another country keeps `Name (Country)`.
    from src.notes import compose_named_cards

    nari = _card("CO-NAR", "Nariño Department", "Colombia", ["flag1"],
                 "Also flown by {CO-VID}; near-identical to {flag: EC-S}")
    vichada = _card("CO-VID", "Vichada Department", "Republic of Colombia", ["flag1"])
    morona = _card("EC-S", "Morona-Santiago Province", "Ecuador", ["flag1"])
    compose_named_cards([nari, vichada, morona])
    assert nari.fields["descFlag1"].endswith("</span>also flown by Vichada Department; near-identical to the flag of "
                                             "Morona-Santiago Province (Ecuador)")
    assert "Colombia" not in nari.fields["descFlag1"]

