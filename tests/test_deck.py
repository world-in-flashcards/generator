"""Package-level tests: identity, card generation, byte stability.

These read the .apkg's SQLite collection directly with the standard library. Nothing
here launches, contacts or imports into a running Anki.
"""

import base64
import hashlib
import html
import json
import re
import sqlite3
import zipfile
from pathlib import Path

import pytest
from shapely.geometry import Point

from src.boundaries import RegionRecord
from src.codes import parse_one
from src.deck import ACKNOWLEDGEMENT, LICENCE_NOTE, SOURCES_LIST, write_manifest, write_package
from wif_deck.package import deck_id_for
from wif_deck.region import MODEL_ID, _templates
from src.notes import build_note

# 1x1 transparent PNG; the deck tests care about packaging, not pixels.
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


def make_notes(tmp_path, codes=("FIN", "NOR")):
    notes, media = [], []
    for code_value in codes:
        code = parse_one(code_value)
        basename = f"{code.value}-m.png"
        path = tmp_path / basename
        path.write_bytes(TINY_PNG)
        record = RegionRecord(
            code=code,
            name_en=code.value,
            name_native="",
            category="country",
            admin="",
            continent="Europe",
            geometry=Point(25, 62),
            sources=["Natural Earth"],
        )
        notes.append(build_note(record, map_basename=basename))
        media.append(path)
    return notes, media


def read_collection(apkg, query):
    with zipfile.ZipFile(apkg) as zf:
        name = "collection.anki21" if "collection.anki21" in zf.namelist() else "collection.anki2"
        blob = zf.read(name)
    db_path = apkg.parent / "scratch.anki2"
    db_path.write_bytes(blob)
    con = sqlite3.connect(db_path)
    try:
        return con.execute(query).fetchall()
    finally:
        con.close()


def test_guids_in_the_package_match_the_code_derivation(tmp_path):
    notes, media = make_notes(tmp_path)
    apkg = tmp_path / "deck.apkg"
    write_package(notes, media, apkg, deck_name="T::Test")

    rows = read_collection(apkg, "select guid, flds from notes order by guid")
    assert sorted(r[0] for r in rows) == sorted(n.guid for n in notes)


def test_a_maps_only_note_generates_exactly_one_card(tmp_path):
    notes, media = make_notes(tmp_path, codes=("FIN",))
    apkg = tmp_path / "deck.apkg"
    write_package(notes, media, apkg, deck_name="T::Test")

    cards = read_collection(apkg, "select ord from cards")
    # The model has nine templates; only `map -> place` has a filled source field.
    assert len(cards) == 1
    assert cards[0][0] == 5  # the map -> place ordinal


def test_model_id_is_the_pinned_constant(tmp_path):
    notes, media = make_notes(tmp_path, codes=("FIN",))
    apkg = tmp_path / "deck.apkg"
    write_package(notes, media, apkg, deck_name="T::Test")

    # genanki writes the legacy schema, where note types live as JSON in `col.models`.
    rows = read_collection(apkg, "select models from col")
    models = json.loads(rows[0][0])
    assert str(MODEL_ID) in models
    assert len(models[str(MODEL_ID)]["tmpls"]) == 17  # mainCity went 2026-09-15; place -> flag came 2026-10-29, place -> map 2026-11-12, flag4/5 2026-11-22,
    # the two domain cards 2026-12-05, place -> currency 2026-12-06, the two calling code cards 2026-12-06


def test_deck_ids_are_stable_per_name():
    assert deck_id_for("World in Flashcards::Regions") == deck_id_for("World in Flashcards::Regions")
    assert deck_id_for("A") != deck_id_for("B")
    assert 1 << 30 <= deck_id_for("A") < 1 << 31


def test_identical_input_produces_identical_bytes(tmp_path):
    notes, media = make_notes(tmp_path)
    first = tmp_path / "a.apkg"
    second = tmp_path / "b.apkg"
    write_package(notes, media, first, deck_name="T::Test")
    write_package(notes, media, second, deck_name="T::Test")

    assert hashlib.sha256(first.read_bytes()).hexdigest() == hashlib.sha256(second.read_bytes()).hexdigest()


def test_the_stamp_reaches_the_note_type_and_the_notes(tmp_path):
    # Anki updates an existing note type or note only from a newer file (2026-11-08): the stamp
    # is what makes a rebuilt deck an update at all.
    notes, media = make_notes(tmp_path, codes=("FIN",))
    apkg = tmp_path / "deck.apkg"
    write_package(notes, media, apkg, deck_name="T::Test", timestamp=1_800_000_000)
    models = json.loads(read_collection(apkg, "select models from col")[0][0])
    assert models[str(MODEL_ID)]["mod"] == 1_800_000_000
    assert {r[0] for r in read_collection(apkg, "select mod from notes")} == {1_800_000_000}


def test_the_build_is_stamped_with_the_last_commits_time_unless_the_tree_is_dirty(tmp_path):
    # Ruled 2026-11-08 by Jens Nordmark (@nordmarj).
    import subprocess
    import time

    from src.deck import build_stamp

    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True,
                       env={**__import__("os").environ, "GIT_COMMITTER_DATE": "2026-01-02T03:04:05Z",
                            "GIT_AUTHOR_DATE": "2026-01-02T03:04:05Z"})

    git("init", "-q")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    (tmp_path / "f.txt").write_text("a")
    git("add", "f.txt")
    git("commit", "-q", "-m", "one")
    stamp, how = build_stamp(tmp_path)
    assert stamp == 1767323045 and how == "the last commit's time"
    (tmp_path / "untracked.txt").write_text("ignored")
    assert build_stamp(tmp_path)[0] == 1767323045
    (tmp_path / "f.txt").write_text("b")
    stamp, how = build_stamp(tmp_path)
    assert stamp >= int(time.time()) - 5 and "uncommitted" in how
    assert "no git history" in build_stamp(tmp_path / "nowhere")[1]


def test_the_manifest_is_byte_stable_too(tmp_path):
    # Item 5 of the definition of done is about the *whole* output, and the manifest is
    # half of it: it is what makes a deck auditable without Anki, and a diff full of
    # reordered keys would hide the one line that really moved.
    notes, _ = make_notes(tmp_path)
    first = tmp_path / "a.json"
    second = tmp_path / "b.json"
    write_manifest(notes, first, "T::Test", "fingerprint")
    write_manifest(notes, second, "T::Test", "fingerprint")

    assert first.read_bytes() == second.read_bytes()


def test_a_note_keeps_its_guid_and_a_recoded_card_keeps_it_too(tmp_path):
    """The re-import contract, stated as the halves that matter.

    The same code must key the same note across runs - otherwise a second import
    duplicates every note - and two codes must never be minted onto one note. The GUID is
    read from the entity table (ruled 2026-10-20 by Jens Nordmark (@nordmarj)): a card whose
    code changes keeps its entity row, and with it its GUID - re-coding never orphans a
    note. Only the mint derives a GUID from a code.
    """
    from src import keys
    from src.notes import derive_guid, guid_for

    # Every shape a code takes here, plus the renames the register forced on us.
    corpus = ["FIN", "NOR", "FIN.1_1", "FIN.11_1", "US-WA", "US-WY", "MT-49", "SC-01",
              "EE-44", "EE-45", "IN-CT", "IN-CG", "NZ-NLS", "NZ-NSN", "GR-A1", "GR-I",
              "NO-31", "PH-18", "XAD", "KOS", "CYN"]
    minted = {code: derive_guid(code) for code in corpus}
    assert len(set(minted.values())) == len(corpus)
    # Stable for the same code, whatever else is in the list; the committed table agrees.
    assert minted["FIN"] == derive_guid("FIN") == guid_for("FIN")
    # A recode moves the code and keeps the GUID.
    entities = keys.mint([], {"EE-44": keys.LIVE})
    moved, row = keys.recode(entities, [], "EE-44", "EE-45", "recoded: ISO renumbered the county",
                             evidence="iso3166_2.RENAMED", date="2026-09-11")
    table = {e.code: e.guid for e in moved}
    assert guid_for("EE-45", entities=table) == minted["EE-44"] and "EE-44" not in table
    assert row["old_code"] == "EE-44" and row["new_code"] == "EE-45"


def test_only_referenced_media_is_packaged(tmp_path):
    notes, media = make_notes(tmp_path)
    stale = tmp_path / "STALE-m.png"
    stale.write_bytes(TINY_PNG)  # left in the cache directory, referenced by nothing

    apkg = tmp_path / "deck.apkg"
    write_package(notes, media, apkg, deck_name="T::Test")

    with zipfile.ZipFile(apkg) as zf:
        media_map = json.loads(zf.read("media"))
    assert sorted(media_map.values()) == ["FIN-m.png", "NOR-m.png"]


def test_manifest_does_not_depend_on_stat_key_order(tmp_path):
    # A fresh render supplies these in insertion order; the media cache hands them back
    # in key order. Both must produce the same manifest, or a warm run is not reproducible.
    fresh = {"width": 804, "height": 768, "area_share": 0.8604, "parts_total": 21, "parts_framed": 10}
    cached = dict(sorted(fresh.items()))

    notes_a, _ = make_notes(tmp_path, codes=("FRA",))
    notes_a[0].frame = fresh
    notes_b, _ = make_notes(tmp_path, codes=("FRA",))
    notes_b[0].frame = cached

    a, b = tmp_path / "a.json", tmp_path / "b.json"
    write_manifest(notes_a, a, "T::Test", "fp1")
    write_manifest(notes_b, b, "T::Test", "fp1")
    assert a.read_bytes() == b.read_bytes()


def test_manifest_reports_how_much_of_the_region_is_shown(tmp_path):
    notes, _ = make_notes(tmp_path, codes=("FRA",))
    notes[0].frame = {"width": 804, "height": 768, "area_share": 0.8604, "parts_total": 21, "parts_framed": 10}
    path = tmp_path / "manifest.json"
    write_manifest(notes, path, "T::Test", "fp1")

    entry = json.loads(path.read_text(encoding="utf-8"))["notes"][0]
    assert entry["frame"]["area_share"] == 0.8604
    assert entry["frame"]["parts_total"] == 21
    assert entry["frame"]["parts_framed"] == 10


def test_manifest_records_code_to_basename_and_the_fields(tmp_path):
    notes, _ = make_notes(tmp_path)
    notes[0].fields["otherLanguages"] = "Swedish / Northern Sami"
    path = tmp_path / "manifest.json"
    write_manifest(notes, path, "T::Test", "fp1")

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["note_count"] == 2
    entry = payload["notes"][0]
    assert entry["code"] == "FIN"
    assert entry["media"] == ["FIN-m.png"]
    # a field on no card template is audited here, the deck read without Anki
    assert entry["fields"]["otherLanguages"] == "Swedish / Northern Sami"
    assert payload["deck"]["model_id"] == MODEL_ID


# --- the unmasked twin on the answer side -------------------------------------------


def note_with_assets(tmp_path, assets, code_value="FIN"):
    code = parse_one(code_value)
    media = []
    for basename in [f"{code.value}-m.png", *assets.values()]:
        path = tmp_path / basename
        path.write_bytes(TINY_PNG)
        media.append(path)
    record = RegionRecord(code=code, name_en=code.value, name_native="", category="country",
                          admin="", continent="Europe", geometry=Point(25, 62), sources=[])
    return [build_note(record, map_basename=f"{code.value}-m.png", assets=assets)], media


def test_an_empty_full_field_generates_no_card(tmp_path):
    """A card exists only where the *front* template's wrapping field is filled, and the
    `...Full` fields appear on the back alone. So the 3,427 assets with nothing taken out
    carry an empty field and cost no card - and no file."""
    notes, media = note_with_assets(tmp_path, {"flag1": "FIN-f1.png"})
    apkg = tmp_path / "deck.apkg"
    write_package(notes, media, apkg, deck_name="T::Test")

    assert notes[0].fields["flag1Full"] == ""
    cards = sorted(ord_ for (ord_,) in read_collection(apkg, "select ord from cards"))
    assert cards == [0, 5, 8]       # flag1 -> place, map -> place, place -> flag. Nothing else.


def test_both_pictures_are_packaged_and_recorded_in_the_manifest(tmp_path):
    notes, media = note_with_assets(tmp_path, {"flag1": "FIN-f1.png", "flag1Full": "FIN-f1u.png",
                                               "emblem1": "FIN-e1.png"})
    apkg, manifest = tmp_path / "deck.apkg", tmp_path / "manifest.json"
    write_package(notes, media, apkg, deck_name="T::Test")
    write_manifest(notes, manifest, "T::Test", "fp1")

    with zipfile.ZipFile(apkg) as zf:
        packaged = sorted(json.loads(zf.read("media")).values())
    assert packaged == ["FIN-e1.png", "FIN-f1.png", "FIN-f1u.png", "FIN-m.png"]
    # The manifest is the only record tying a flattened basename back to its region, and
    # now also the record of which notes carry two renders.
    entry = json.loads(manifest.read_text(encoding="utf-8"))["notes"][0]
    assert entry["media"] == ["FIN-m.png", "FIN-e1.png", "FIN-f1.png", "FIN-f1u.png"]
    assert entry["fields"]["flag1Full"] == '<img src="FIN-f1u.png">'
    # Still one card per filled front field: the twin adds none.
    cards = sorted(ord_ for (ord_,) in read_collection(apkg, "select ord from cards"))
    assert cards == [0, 3, 5, 8]


def test_the_picture_backs_show_the_unmasked_copy_and_fall_back_to_the_masked_one(tmp_path):
    from wif_deck.region import build_model

    templates = {t["name"]: t for t in build_model().templates}
    for field in ("flag1", "flag2", "flag3", "emblem1", "emblem2"):
        back = templates[f"{field} -> place"]["afmt"]
        # No FrontSide: Anki cannot replace one element inside it, so keeping it would show
        # the masked picture above the unmasked one.
        assert "{{FrontSide}}" not in back
        assert f"{{{{#{field}Full}}}}{{{{{field}Full}}}}" in back
        assert f"{{{{^{field}Full}}}}{{{{{field}}}}}" in back   # the fallback
        assert "{{placeEng}}" in back
    # The map and capital backs are untouched: nothing masks a map or a word.
    for name in ("map -> place", "capital -> place", "place -> capital"):
        assert templates[name]["afmt"].startswith("{{FrontSide}}")


# --- otherLanguages, field 36 --------------------------------------------------------


def test_the_package_carries_other_languages_as_field_36(tmp_path):
    """Appended after `emblem2Full` under the pinned model id (ruled 2026-09-26 by Jens Nordmark (@nordmarj)).
    The seven ISO and registry fields were appended after it; its position stays.

    Anki stores a note's values positionally, so the package is where an insertion would
    show: the model's field list and every note's value list must agree, in that order."""
    from src.notes import FIELD_NAMES

    notes, media = make_notes(tmp_path, codes=("FIN",))
    notes[0].fields["otherLanguages"] = "Swedish / Northern Sami"
    apkg = tmp_path / "deck.apkg"
    write_package(notes, media, apkg, deck_name="T::Test")

    models = json.loads(read_collection(apkg, "select models from col")[0][0])
    model = models[str(MODEL_ID)]            # the same id: a field is added, not a note type
    assert [f["name"] for f in model["flds"]] == FIELD_NAMES
    assert model["flds"][35]["name"] == "otherLanguages"
    assert [f["ord"] for f in model["flds"]] == list(range(len(FIELD_NAMES)))

    (flds,) = read_collection(apkg, "select flds from notes")[0]
    values = flds.split("\x1f")
    assert len(values) == len(FIELD_NAMES)
    assert values[35] == "Swedish / Northern Sami"
    assert values[FIELD_NAMES.index("map")] == '<img src="FIN-m.png">'


def test_other_languages_generates_no_card(tmp_path):
    # It is shown only in the backs' "More" fold (2026-11-15), never on a front, so filling it adds none.
    notes, media = make_notes(tmp_path, codes=("FIN",))
    notes[0].fields["otherLanguages"] = "Swedish"
    apkg = tmp_path / "deck.apkg"
    write_package(notes, media, apkg, deck_name="T::Test")

    assert [ord_ for (ord_,) in read_collection(apkg, "select ord from cards")] == [5]
    from wif_deck.region import build_model
    for t in build_model().templates:
        assert "otherLanguages" not in t["qfmt"]
        assert "otherLanguages" in t["afmt"].split('<details class="more">', 1)[1]


def test_the_manifest_carries_the_composed_caption(tmp_path):
    # The level label is composed at build time (ruled 2026-09-26 by Jens Nordmark
    # (@nordmarj)), so the manifest - the deck audited without Anki - must show it as the card does.
    notes, _ = note_with_assets(tmp_path, {"flag1": "FIN-f1.png", "emblem1": "FIN-e1.png"})
    manifest = tmp_path / "manifest.json"
    write_manifest(notes, manifest, "T::Test", "fp")
    fields = json.loads(manifest.read_text(encoding="utf-8"))["notes"][0]["fields"]
    assert fields["descFlag1"] == '<span class="lvl">Flag of a country or territory</span>'
    assert fields["descEmblem1"] == '<span class="lvl">Emblem of a country or territory</span>'
    assert "descFlag2" not in fields          # no picture, no caption


def test_manifest_carries_the_entity_key_and_former_codes(tmp_path):
    notes, _ = make_notes(tmp_path)
    path = tmp_path / "manifest.json"
    write_manifest(notes, path, "T::Test", "fp1",
                   identity={"FIN": ("T000070", []), "NOR": ("T000171", ["OLD-1", "OLD-2"])})

    entries = {e["code"]: e for e in json.loads(path.read_text(encoding="utf-8"))["notes"]}
    assert entries["FIN"]["key"] == "T000070" and "former_codes" not in entries["FIN"]
    assert entries["NOR"]["key"] == "T000171" and entries["NOR"]["former_codes"] == ["OLD-1", "OLD-2"]
    # Without the identity map the manifest is byte-for-byte what it was before the field existed.
    bare = tmp_path / "bare.json"
    write_manifest(notes, bare, "T::Test", "fp1")
    assert '"key"' not in bare.read_text(encoding="utf-8")


def test_every_live_code_in_the_history_reaches_a_manifest_identity():
    from src import keys

    formers = keys.former_codes(keys.load_history())
    entities = keys.load_entities()
    live = {e.code for e in entities if e.status == "live"}
    # A former code is never a live card's code (a retired unit keeps its own, defunct, row), and every
    # history target is an entity.
    assert not live & {c for chain in formers.values() for c in chain}
    assert set(formers) <= {e.code for e in entities}


def test_the_top_level_deck_is_packaged_with_the_sources(tmp_path):
    # Ruled 2026-11-15 by Jens Nordmark (@nordmarj): the top-level deck carries the sources in a fold, under a pinned
    # id; the notes' deck keeps its own.
    from wif_deck.package import DEFAULT_DECK_ID, DEFAULT_DECK_NAME, PARENT_DECK_ID, PARENT_DECK_NAME
    notes, media = make_notes(tmp_path, codes=("FIN",))
    apkg = tmp_path / "deck.apkg"
    write_package(notes, media, apkg, deck_name=DEFAULT_DECK_NAME)
    decks = {d["name"]: d for d in json.loads(read_collection(apkg, "select decks from col")[0][0]).values()}
    assert decks[PARENT_DECK_NAME]["id"] == PARENT_DECK_ID and decks[DEFAULT_DECK_NAME]["id"] == DEFAULT_DECK_ID
    assert "<details>" in decks[PARENT_DECK_NAME]["desc"] and "GADM" in decks[PARENT_DECK_NAME]["desc"]
    # Never empty: Anki's import keeps an existing description an empty one would not replace.
    assert decks[DEFAULT_DECK_NAME]["desc"] == "<p>Data sources and licences: see the World in Flashcards deck.</p>"
    assert {did for (did,) in read_collection(apkg, "select did from cards")} == {DEFAULT_DECK_ID}


def test_the_websites_credits_page_names_every_source_the_deck_does():
    # Every capitalised word and address of the deck's statement, less its headings and what it says of its own cards
    # ("Sources").
    repo = Path(__file__).resolve().parents[1]
    page = repo.with_name(repo.name.replace("generator", "website")) / "src/pages/About.svelte"
    if not page.exists():
        pytest.skip("no website checkout beside this one")
    text = page.read_text(encoding="utf-8")
    ours = html.unescape(re.sub(r"<b>.*?</b>|<[^>]+>", " ", SOURCES_LIST + LICENCE_NOTE + ACKNOWLEDGEMENT))
    links = set(re.findall(r"https?://[^\s,;)]+", ours))
    names = set(re.findall(r"\b[A-Z][\w-]*", re.sub(r'https?://\S+|"[^"]*"', " ", ours)))
    assert len(links) > 5 and len(names) > 50
    assert {link for link in links if link not in text} == set()
    assert {name for name in names if not re.search(rf"\b{re.escape(name)}\b", text)} == set()


def test_question_maps_drop_the_sea_tint():
    """No question map shows the sea tint (ruled 2026-11-20 by Jens Nordmark (@nordmarj)): both sides of the click card
    remove the group stroked in the renderer's zone-edge colour from the map they read in, and only that group carries
    it in the shipped question maps."""
    from wif_deck.region import CLICK_BACK_SCRIPT, CLICK_FRONT_SCRIPT, SEA_TINT_EDGE
    from wif_map.render import RenderSpec

    assert SEA_TINT_EDGE == RenderSpec().eez_edge
    for script in (CLICK_FRONT_SCRIPT, CLICK_BACK_SCRIPT):
        assert f'g[stroke="{SEA_TINT_EDGE}"]' in script and "__SEA_TINT_EDGE__" not in script
    assert RenderSpec().eez_fill != SEA_TINT_EDGE and RenderSpec().highlight_fill != SEA_TINT_EDGE


def test_question_map_borders_keep_a_screen_width():
    """The question map's solid border groups draw in screen pixels (ruled 2026-11-20 by Jens Nordmark (@nordmarj)):
    the colours the CSS picks them by are the renderer's, the rings are left alone, and the dot shrinks on a phone."""
    from wif_deck.region import CSS, QUESTION_MAP_STROKES
    from wif_map.render import RenderSpec

    spec = RenderSpec()
    assert [c for c, _ in QUESTION_MAP_STROKES] == [spec.context_edge, spec.sibling_edge, spec.eez_border_edge]
    for colour, width in QUESTION_MAP_STROKES:
        assert (f'.qwrap svg g[stroke="{colour}"]:not(.wifrings) path {{ vector-effect: non-scaling-stroke; '
                f'stroke-width: {width}; }}') in CSS
    assert "__QMAP_STROKES__" not in CSS
    # The zone edge is dropped by the script, never restyled; the highlight's colour is no border group's.
    assert spec.eez_edge not in dict(QUESTION_MAP_STROKES) and spec.highlight_fill not in dict(QUESTION_MAP_STROKES)
    phone = CSS[CSS.index("@media (max-width: 500px)"):]
    assert ".capdot { width: 11px; height: 11px;" in phone


def test_the_capital_card_states_its_level_and_any_namesake():
    # Ruled 2026-11-20 by Jens Nordmark (@nordmarj), on an audit: a subdivision sharing its country's capital, and two
    # subdivisions of one country sharing a capital, each name the other on the `capital -> place` front.
    from types import SimpleNamespace

    from src.codes import parse_one
    from src.notes import caption_capitals

    def note(code, place, capital, admin="", coord=""):
        return SimpleNamespace(code=parse_one(code, {"IN": "IND", "PK": "PAK", "CA": "CAN", "MY": "MYS"}),
                               fields={"placeEng": place, "capitalEng": capital, "admin": admin, "capitalCoord": coord})

    chandigarh_point = "30.733300, 76.779400"
    india = note("IND", "India", "New Delhi", coord="28.613900, 77.209000")
    punjab = note("IN-PB", "Punjab", "Chandigarh", "India", chandigarh_point)
    haryana = note("IN-HR", "Haryana", "Chandigarh", "India", chandigarh_point)
    chandigarh = note("IN-CH", "Chandigarh", "Chandigarh", "India", "30.741500, 76.768100")
    pakistan_punjab = note("PK-PB", "Punjab (Pakistan)", "Lahore", "Pakistan", "31.549700, 74.343600")
    none = note("IN-DL", "Delhi", "", "India")
    # Ruled 2026-11-22 by Jens Nordmark (@nordmarj): a namesake in another country is named too, the capital's
    # own qualifier dropped; and 2026-11-29: a different city of the same name is worded as one.
    bc = note("CA-BC", "British Columbia", "Victoria (Canada)", "Canada", "48.428400, -123.365600")
    labuan = note("MY-15", "Labuan", "Victoria", "Malaysia", "5.276700, 115.241700")
    caption_capitals([india, punjab, haryana, chandigarh, pakistan_punjab, none, bc, labuan])
    assert bc.fields["descCapital"].endswith("; a city of the same name is the capital of Labuan")
    assert labuan.fields["descCapital"].endswith("; a city of the same name is the capital of British Columbia")
    assert india.fields["descCapital"] == '<span class="lvl">Capital of a country or territory</span>'
    assert punjab.fields["descCapital"] == ('<span class="lvl">Capital of a subdivision</span>; '
                                            "also the capital of Chandigarh and Haryana")
    assert pakistan_punjab.fields["descCapital"] == '<span class="lvl">Capital of a subdivision</span>'
    assert none.fields["descCapital"] == ""
    front = next(t for t in _templates() if t["name"] == "capital -> place")["qfmt"]
    assert "{{#descCapital}}" in front and "{{descCapital}}" in front


def _capital_note(code, place, capital, coord, countries=None):
    from types import SimpleNamespace

    from src.codes import parse_one

    return SimpleNamespace(code=parse_one(code, countries or {}), fields={"placeEng": place, "capitalEng": capital,
                                                                         "capitalCoord": coord})


def test_the_same_city_is_told_from_a_namesake_by_distance():
    """Ruled 2026-11-29 by Jens Nordmark (@nordmarj): within `SAME_CITY_KM` of this card's `capitalCoord` the other
    card's capital is the same city; farther, a city of the same name. The measured gap of 2026-11-29: Bogota's two
    cards 4.9 km apart, the two Zebbugs (two villages) 28.8 km."""
    from src.notes import SAME_CITY_KM, caption_capitals

    countries = {"CO": "COL", "MT": "MLT"}
    cundinamarca = _capital_note("CO-CUN", "Cundinamarca Department", "Bogotá", "4.609710, -74.081750", countries)
    bogota = _capital_note("CO-DC", "Bogotá (district)", "Bogotá", "4.648600, -74.047600", countries)
    gozo = _capital_note("MT-65", "Żebbuġ Gozo", "Żebbuġ", "36.071400, 14.235800", countries)
    malta = _capital_note("MT-66", "Żebbuġ (council)", "Żebbuġ", "35.871900, 14.441100", countries)
    caption_capitals([cundinamarca, bogota, gozo, malta])
    assert 4.9 < SAME_CITY_KM < 28.8
    assert cundinamarca.fields["descCapital"].endswith("; also the capital of Bogotá (district)")
    assert gozo.fields["descCapital"].endswith("; a city of the same name is the capital of Żebbuġ (council)")
    assert malta.fields["descCapital"].endswith("; a city of the same name is the capital of Żebbuġ Gozo")


def test_a_mixed_group_and_a_split_capital_word_each_card_by_its_own_distance():
    from src.notes import caption_capitals

    countries = {"GD": "GRD", "MY": "MYS", "MT": "MLT", "CA": "CAN", "ES": "ESP", "VE": "VEN", "MX": "MEX"}
    # Three Victorias: each of the others is a namesake, so the plural.
    grenada = _capital_note("GD-05", "Saint Mark Parish (Grenada)", "Victoria", "12.190000, -61.700000", countries)
    labuan = _capital_note("MY-15", "Labuan", "Victoria", "5.276700, 115.241700", countries)
    gozo = _capital_note("MT-45", "Victoria (council, Malta)", "Victoria", "36.044400, 14.239700", countries)
    # A split capital: one half shared with a card 0 km away, the other with a namesake far off.
    split = _capital_note("ES-XX", "Test Region", "Mérida / Valencia", "38.916100, -6.343700 / 39.469900, -0.376300",
                          countries)
    extremadura = _capital_note("ES-EX", "Extremadura", "Mérida", "38.916100, -6.343700", countries)
    carabobo = _capital_note("VE-G", "Carabobo", "Valencia", "10.162000, -68.007700", countries)
    caption_capitals([grenada, labuan, gozo, split, extremadura, carabobo])
    assert grenada.fields["descCapital"].endswith(
        "; cities of the same name are the capitals of Labuan and Victoria (council, Malta)")
    assert split.fields["descCapital"].endswith(
        "; also the capital of Extremadura; a city of the same name is the capital of Carabobo")
    assert extremadura.fields["descCapital"].endswith("; also the capital of the Test Region")


def test_an_unmeasured_distance_takes_the_wording_that_is_true_either_way():
    from src.notes import caption_capitals

    a = _capital_note("CA-BC", "British Columbia", "Victoria", "", {"CA": "CAN", "MY": "MYS"})
    b = _capital_note("MY-15", "Labuan", "Victoria", "5.276700, 115.241700", {"CA": "CAN", "MY": "MYS"})
    caption_capitals([a, b])
    assert a.fields["descCapital"].endswith("; a city of the same name is the capital of Labuan")


def test_a_named_card_takes_its_article():
    """T7-475 and T1-270 (2026-11-29): `the Republic of Crimea`, `the Flemish Region`, `the City of Zagreb`."""
    from src.notes import caption_capitals

    countries = {"UA": "UKR", "RU": "RUS", "BE": "BEL", "HR": "HRV"}
    point = "44.952100, 34.102400"
    crimea_ua = _capital_note("UA-43", "Autonomous Republic of Crimea", "Simferopol", point, countries)
    crimea_ru = _capital_note("RU-KRY", "Republic of Crimea", "Simferopol", point, countries)
    brussels = _capital_note("BE-BRU", "Brussels-Capital Region", "Brussels", "50.846700, 4.352500", countries)
    flanders = _capital_note("BE-VLG", "Flemish Region", "Brussels", "50.846700, 4.352500", countries)
    zagreb = _capital_note("HR-21", "City of Zagreb", "Zagreb", "45.815000, 15.981900", countries)
    county = _capital_note("HR-01", "Zagreb County", "Zagreb", "45.815000, 15.981900", countries)
    caption_capitals([crimea_ua, crimea_ru, brussels, flanders, zagreb, county])
    assert crimea_ua.fields["descCapital"].endswith("; also the capital of the Republic of Crimea")
    assert crimea_ru.fields["descCapital"].endswith("; also the capital of the Autonomous Republic of Crimea")
    assert brussels.fields["descCapital"].endswith("; also the capital of the Flemish Region")
    assert flanders.fields["descCapital"].endswith("; also the capital of the Brussels-Capital Region")
    assert county.fields["descCapital"].endswith("; also the capital of the City of Zagreb")
    assert zagreb.fields["descCapital"].endswith("; also the capital of Zagreb County")


def test_study_order_countries_then_by_country():
    """The new-card order (ruled 2026-11-22): sovereign states, then dependencies, each largest first; then the
    other cards grouped by country in that order, largest first."""
    from types import SimpleNamespace as NS

    from src.deck import study_order

    def note(code, country, area, admin=""):
        return NS(code=NS(value=code, is_country=code == country, country=country),
                  fields={"area": area, "admin": admin})

    notes = [note("FIN", "FIN", "338000"), note("RUS", "RUS", "17000000"), note("PRI", "PRI", "9000", "United States"),
             note("FI-10", "FIN", "100"), note("FI-11", "FIN", "200"), note("RU-MOW", "RUS", "2500"),
             note("PR-SJ", "PRI", "200"), note("VAT", "VAT", "0.49")]
    assert [n.code.value for n in study_order(notes)] == [
        "RUS", "FIN", "VAT", "PRI", "RU-MOW", "FI-11", "FI-10", "PR-SJ"]


def test_area_text_is_a_plain_number():
    from src.notes import area_text

    assert [area_text(v) for v in (17098246.4, 1.4, 0.42, 1e-6, 0)] == ["17098246", "1", "0.42", "0.000001", "0"]


def test_the_deck_and_its_manifest_compose_the_captions_naming_other_cards(tmp_path):
    """Ruled 2026-11-29 by Jens Nordmark (@nordmarj): a caption stores the named cards' codes, and the build writes
    their current answers - or refuses the deck where a named card is gone or has lost that picture."""
    import pytest

    notes, media = make_notes(tmp_path, codes=("FIN", "NOR"))
    fin, nor = notes
    fin.fields["flag1"] = nor.fields["flag1"] = '<img src="x.png">'
    fin.fields["descFlag1"] = ('<span class="lvl">Flag of a country or territory; </span>'
                               "near-identical to {flag: NOR}")
    manifest = tmp_path / "m.json"
    write_manifest(notes, manifest, "T::Test", "fp")
    fields = {n["code"]: n["fields"] for n in json.loads(manifest.read_text(encoding="utf-8"))["notes"]}
    assert fields["FIN"]["descFlag1"].endswith("near-identical to the flag of NOR")
    write_package(notes, media, tmp_path / "deck.apkg", deck_name="T::Test")
    assert fin.fields["descFlag1"].endswith("near-identical to the flag of NOR")

    nor.fields["flag1"] = ""
    fin.fields["descFlag1"] = "Near-identical to {flag: NOR}"
    with pytest.raises(ValueError, match="NOR, which has no flag"):
        write_package(notes, media, tmp_path / "deck2.apkg", deck_name="T::Test")


def test_the_world_deck_is_also_written_in_three_parts(tmp_path):
    """Ruled 2026-12-19 by Jens Nordmark (@nordmarj), "Three parts": every note in exactly one part, with the GUID and
    fields it has in the world deck, in a top-level deck of the part's own, and only its own notes' media in the file."""
    from src.deck import PARTS, write_parts

    codes = ("FIN", "JPN", "FJI", "KEN", "PER", "CAN", "ATA", "XNI")
    notes, media = make_notes(tmp_path, codes=codes)
    next(n for n in notes if n.code.value == "XNI").tags.append("WiF::feature::easter-egg")   # as the build tags it
    world = tmp_path / "World.apkg"
    write_package(notes, media, world)
    query = "select guid, flds, tags, mid from notes"
    whole = set(read_collection(world, query))

    written = write_parts(notes, media, world)
    assert [(path.name, count) for _, path, count in written] == [
        ("World_Europe.apkg", 1), ("World_Asia_and_Oceania.apkg", 2), ("World_Africa_and_the_Americas.apkg", 5)]
    rows = [read_collection(path, query) for _, path, _ in written]
    assert sorted(r for part in rows for r in part) == sorted(whole)
    for part, path, count in written:
        decks = {d["id"]: d["name"] for d in json.loads(read_collection(path, "select decks from col")[0][0]).values()}
        assert decks[part.deck_id] == part.name and "::" not in part.name
        assert {did for (did,) in read_collection(path, "select did from cards")} == {part.deck_id}
        with zipfile.ZipFile(path) as zf:
            assert len(json.loads(zf.read("media"))) == count
    assert "World in Flashcards" not in {p.name for p in PARTS}


def test_the_parts_names_and_ids_never_change():
    """AnkiWeb updates a shared deck only from the name it was shared under, and a new id would be a second deck."""
    from src.deck import PARTS

    assert [(p.name, p.deck_id) for p in PARTS] == [
        ("World in Flashcards: Europe", 1333282479),
        ("World in Flashcards: Asia and Oceania", 1809469380),
        ("World in Flashcards: Africa and the Americas", 1669108785)]
    assert all(deck_id_for(p.name) == p.deck_id for p in PARTS)


def test_the_second_level_shared_first_stays_on_its_continent_and_the_rest_is_a_part_of_its_own(tmp_path):
    """Ruled 2026-12-30 and 2026-12-31 by Jens Nordmark (@nordmarj): the world deck holds every card; a second level the three
    parts held when they were first shared stays in them, and every other country's goes into one more part. An area within a
    country that is no second-level unit stays on its continent."""
    from src.deck import PARTS, SECOND_LEVEL_ON_CONTINENT, SECOND_LEVEL_PART, part_of, write_parts

    assert SECOND_LEVEL_ON_CONTINENT == {"BEL", "BGD", "BIH", "CIV", "ESP", "FJI", "FRA", "ITA", "LKA", "MAR", "PHL"}
    notes, media = make_notes(tmp_path, codes=("FIN", "ITA", "GBR", "JPN"))
    by = {n.code.value: n for n in notes}
    for code, level in (("ITA", "second-level-subdivision"), ("GBR", "other-area"), ("JPN", "second-level-subdivision")):
        by[code].tags = [t for t in by[code].tags if "::level::" not in t] + [f"WiF::level::{level}"]
    assert {c: part_of(n).suffix for c, n in by.items()} == {
        "FIN": "Europe", "GBR": "Europe", "ITA": "Europe", "JPN": "More_Second_Level_Subdivisions"}
    world = tmp_path / "World.apkg"
    write_package(notes, media, world)
    written = write_parts(notes, media, world)
    query = "select guid, flds, tags, mid from notes"
    rows = {part: read_collection(path, query) for part, path, _ in written}
    assert sorted(r for part in rows.values() for r in part) == sorted(read_collection(world, query))
    assert {r[0] for r in rows[SECOND_LEVEL_PART]} == {by["JPN"].guid}
    assert {r[0] for part in PARTS for r in rows.get(part, []) if "second-level" in r[2]} == {by["ITA"].guid}
    assert (SECOND_LEVEL_PART.name, SECOND_LEVEL_PART.deck_id) == ("World in Flashcards: More Second-Level Subdivisions", 1640320613)
    assert deck_id_for(SECOND_LEVEL_PART.name) == SECOND_LEVEL_PART.deck_id


def test_a_note_in_no_part_is_refused_and_a_partial_build_is_not_the_world(tmp_path):
    import pytest

    from src.deck import is_world, part_of

    notes, _ = make_notes(tmp_path, codes=("FIN", "NOR"))
    assert is_world(notes, live={"FIN", "NOR"}) and not is_world(notes, live={"FIN", "NOR", "SWE"})
    notes[0].tags = [t for t in notes[0].tags if "::continent::" not in t]
    with pytest.raises(ValueError, match="FIN belongs to 0 parts"):
        part_of(notes[0])


def _currency_set(tmp_path):
    """Two Currency notes, one with a recording, as `src.currencies.build` gives them."""
    from pathlib import Path

    from src import currencies

    sound = tmp_path / "C000002-cu1.mp3"
    sound.write_bytes(b"ID3")
    why = " ;; ".join(f"{f}: read from https://en.wikipedia.org/wiki/X" for f in currencies.TABLE_FIELDS)
    rows = [{"key": "C000001", "currencyEng": "Euro", "code": "EUR", "#why": why},
            {"key": "C000002", "currencyEng": "Norwegian krone", "code": "NOK", "#why": why}]
    listed = {"EUR": {"CcyNbr": "978", "CcyMnrUnts": "2"}, "NOK": {"CcyNbr": "578", "CcyMnrUnts": "2"}}
    notes = currencies.build_notes(
        rows, {"C000001": "guid-eur", "C000002": "guid-nok"}, {"EUR": ["FIN"], "NOK": ["NOR"]},
        {"FIN": "Finland", "NOR": "Norway"}, listed, {}, {"NOK": {"file": "En-krone.ogg", "spelling": "krone"}},
        tmp_path, {"C000002-cu1.mp3": {"file": "C000002-cu1.mp3", "commons_file": "En-krone.ogg", "licence": "CC0",
                                       "source": "https://commons.wikimedia.org/wiki/File:En-krone.ogg"}},
        log=lambda m: None)
    return currencies.CurrencySet(notes, Path("currencies.tsv"))


def test_the_world_deck_carries_the_currencies_in_their_pinned_subdeck_and_a_part_of_their_own(tmp_path):
    """Ruled 2026-12-22 by Jens Nordmark (@nordmarj), "In the world build + own part": the Currency notes in their own
    subdeck of the world deck, new after every Region card, and in a fourth AnkiWeb part; the Region parts unchanged."""
    from wif_deck.currency import MODEL_ID as CURRENCY_MODEL_ID
    from wif_deck.package import CURRENCY_DECK_ID, CURRENCY_DECK_NAME, DEFAULT_DECK_ID

    from src.deck import CURRENCY_PART, write_parts

    notes, media = make_notes(tmp_path, codes=("FIN", "NOR"))
    money = _currency_set(tmp_path)
    world = tmp_path / "World.apkg"
    write_package(notes, media, world, currencies=money)
    decks = {d["id"]: d["name"] for d in json.loads(read_collection(world, "select decks from col")[0][0]).values()}
    assert decks[CURRENCY_DECK_ID] == CURRENCY_DECK_NAME and decks[DEFAULT_DECK_ID] == "World in Flashcards::Regions"
    by_model = read_collection(world, "select n.mid, c.did, c.due from cards c join notes n on n.id = c.nid")
    regions = [due for mid, did, due in by_model if mid == MODEL_ID]
    money_cards = [(did, due) for mid, did, due in by_model if mid == CURRENCY_MODEL_ID]
    assert money_cards and {did for did, _ in money_cards} == {CURRENCY_DECK_ID}
    assert min(due for _, due in money_cards) > max(regions)              # new after every Region card
    with zipfile.ZipFile(world) as zf:
        assert "C000002-cu1.mp3" in json.loads(zf.read("media")).values()

    plain = tmp_path / "plain.apkg"
    write_package(notes, media, plain)
    alone = write_parts(notes, media, plain)
    written = write_parts(notes, media, world, currencies=money)
    assert [p for p, _, _ in written[:-1]] == [p for p, _, _ in alone]   # the three parts as they were
    part, path, count = written[-1]
    assert part is CURRENCY_PART and path.name == "World_Currencies.apkg" and count == 2
    part_decks = {d["id"]: d["name"] for d in json.loads(read_collection(path, "select decks from col")[0][0]).values()}
    assert part_decks[CURRENCY_PART.deck_id] == CURRENCY_PART.name
    assert {did for (did,) in read_collection(path, "select did from cards")} == {CURRENCY_PART.deck_id}
    assert sorted(read_collection(path, "select guid from notes")) == [("guid-eur",), ("guid-nok",)]
    for _, region_path, region_count in written[:-1]:                  # FIN and NOR: Europe's alone has notes
        assert {mid for (mid,) in read_collection(region_path, "select mid from notes")} == (
            {MODEL_ID} if region_count else set())


def test_a_world_build_without_currencies_writes_what_it_wrote_and_the_manifest_names_them_only_when_given(tmp_path):
    notes, media = make_notes(tmp_path, codes=("FIN", "NOR"))
    a, b = tmp_path / "a.apkg", tmp_path / "b.apkg"
    write_package(notes, media, a)
    write_package(notes, media, b, currencies=None)
    assert a.read_bytes() == b.read_bytes()
    plain = write_manifest(notes, tmp_path / "plain.json", "World in Flashcards::Regions", "fp")
    assert "currencies" not in json.loads(plain.read_text(encoding="utf-8"))
    with_money = write_manifest(notes, tmp_path / "money.json", "World in Flashcards::Regions", "fp",
                                currencies=_currency_set(tmp_path))
    section = json.loads(with_money.read_text(encoding="utf-8"))["currencies"]
    assert section["note_count"] == 2 and [n["key"] for n in section["notes"]] == ["C000001", "C000002"]


def test_the_currencies_never_go_under_another_top_level_deck(tmp_path):
    import pytest

    notes, media = make_notes(tmp_path, codes=("FIN",))
    with pytest.raises(ValueError, match="not a subdeck of 'T'"):
        write_package(notes, media, tmp_path / "x.apkg", deck_name="T::Test", currencies=_currency_set(tmp_path))


def _feature_set(tmp_path):
    """Two Physical Feature notes, as `src.physical.build` gives them."""
    from wif_deck.physical import FIELD_NAMES

    from src import physical

    notes = []
    for key, name in (("P000001", "A Sea"), ("P000002", "A Lake")):
        drawn = tmp_path / f"{key}-m.svg"
        drawn.write_text("<svg/>", encoding="utf-8")
        fields = dict.fromkeys(FIELD_NAMES, "") | {"placeEng": name, "map": f'<img src="{drawn.name}">'}
        assert set(fields) == set(FIELD_NAMES)
        notes.append(physical.FeatureNote(key=key, guid=f"guid-{key}", fields=fields, tags=[], media=[drawn]))
    return physical.FeatureSet(notes)


def test_the_world_deck_carries_the_physical_features_after_the_currencies_and_in_a_part_of_their_own(tmp_path):
    from wif_deck.package import PHYSICAL_DECK_ID, PHYSICAL_DECK_NAME

    from src.deck import CURRENCY_PART, PARTS, PHYSICAL_PART, write_parts

    notes, media = make_notes(tmp_path, codes=("FIN", "NOR"))
    money, waters = _currency_set(tmp_path), _feature_set(tmp_path)
    world = tmp_path / "World.apkg"
    write_package(notes, media, world, currencies=money, features=waters)
    decks = {d["id"]: d["name"] for d in json.loads(read_collection(world, "select decks from col")[0][0]).values()}
    assert decks[PHYSICAL_DECK_ID] == PHYSICAL_DECK_NAME
    cards = read_collection(world, "select n.guid, c.did, c.due from cards c join notes n on n.id = c.nid")
    water = [due for guid, did, due in cards if did == PHYSICAL_DECK_ID]
    assert {g for g, did, _ in cards if did == PHYSICAL_DECK_ID} == {"guid-P000001", "guid-P000002"}
    assert min(water) > max(due for guid, did, due in cards if did != PHYSICAL_DECK_ID)
    with zipfile.ZipFile(world) as zf:
        assert {"P000001-m.svg", "P000002-m.svg"} <= set(json.loads(zf.read("media")).values())

    written = write_parts(notes, media, world, currencies=money, features=waters)
    assert [p for p, _, _ in written] == [*PARTS, CURRENCY_PART, PHYSICAL_PART]
    _, path, count = written[-1]
    assert path.name == "World_Physical_Geography.apkg" and count == 2
    assert {did for (did,) in read_collection(path, "select did from cards")} == {PHYSICAL_PART.deck_id}
    assert len({p.deck_id for p, _, _ in written} | {PHYSICAL_DECK_ID}) == len(written) + 1

    plain = json.loads(write_manifest(notes, tmp_path / "a.json", "World in Flashcards::Regions", "fp").read_text(encoding="utf-8"))
    full = json.loads(write_manifest(notes, tmp_path / "b.json", "World in Flashcards::Regions", "fp",
                                     features=waters).read_text(encoding="utf-8"))
    assert "features" not in plain and [n["key"] for n in full["features"]["notes"]] == ["P000001", "P000002"]


def test_the_currency_parts_name_and_id_never_change():
    from src.deck import CURRENCY_PART, PARTS

    assert (CURRENCY_PART.name, CURRENCY_PART.deck_id) == ("World in Flashcards: Currencies", 2128700835)
    assert deck_id_for(CURRENCY_PART.name) == CURRENCY_PART.deck_id
    assert CURRENCY_PART not in PARTS and len({p.deck_id for p in (*PARTS, CURRENCY_PART)}) == 4
