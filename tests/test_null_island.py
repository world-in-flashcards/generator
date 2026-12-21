"""Null Island as a level-0 card (ruled 2026-11-19 by Jens Nordmark (@nordmarj): "Null Island is an easter-egg
card"; `boundaries.NE_GEOGRAPHY_UNITS`).

Pinned here, as for Rockall and the de facto states: **the code and its GUID** - the code is minted, so nothing
outside this repository holds it steady, and the GUID is frozen in `entities.tsv`. Then what the ruling asks of
the card: **the map card only** (one card, ord 5; no question map), **no continent tag** (an `open ocean` row in
`m49_placements.tsv`), **the `easter-egg` feature tag**, and Natural Earth's own 1 m2 square, read for its own
card only and taking no EEZ zone.

The data tests read the real Natural Earth geography layer and skip where it is not there.
"""

from __future__ import annotations

import re
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import Point

from src import boundaries, features, m49, notedata, questionmaps, wikidata
from src.boundaries import NE_GEOGRAPHY_UNITS, NON_ISO_LEVEL0, BoundaryStore, RegionRecord
from src.codes import Level, parse_one
from src.keys import ENTITIES_FILE, load_entities
from src.notes import FIELD_NAMES, build_note, continent_tag, guid_for, tags_for
from src import datasets

DATA = datasets.path("boundaries")
LAYER = DATA / boundaries.NE_GEOGRAPHY_REGIONS
COUNTRIES = DATA / "ne_10m_admin_0_countries"
needs_data = pytest.mark.skipif(not (LAYER.exists() and COUNTRIES.exists()),
                                reason="Natural Earth's geography regions or countries layer not on disk")

NULL_ISLAND = "XNI"
# Minted 2026-11-20 by `python -m src.keys --mint --apply`; once a deck carries it, never edit this line - a
# changed code or GUID orphans the note.
PINNED = {"XNI": ("T004114", "m$<>f~[t.g")}


# ---------------------------------------------------------------- identity


def test_the_code_and_its_guid_are_pinned():
    assert set(NE_GEOGRAPHY_UNITS) == set(PINNED)
    entities = {e.code: e for e in load_entities(ENTITIES_FILE)}
    for code, (key, guid) in PINNED.items():
        assert entities[code].key == key, code
        assert entities[code].guid == guid == guid_for(code), code
        assert entities[code].status == "live", code


def test_the_code_is_user_assigned_and_never_iso():
    import pycountry

    for code in NE_GEOGRAPHY_UNITS:
        assert re.fullmatch(r"X[A-Z]{2}", code), code
        assert pycountry.countries.get(alpha_3=code) is None, code
        assert code in NON_ISO_LEVEL0, code
        parsed = parse_one(code)
        assert parsed.level is Level.COUNTRY and parsed.country == code
    minted = [*boundaries.ANTARCTIC_SECTORS, *boundaries.OVERTURE_LAND_UNITS, *boundaries.NE_BREAKAWAY_UNITS]
    assert not set(NE_GEOGRAPHY_UNITS) & set(minted)


def test_it_is_picked_by_its_natural_earth_ids_and_joined_to_its_item():
    from src.config import DEFAULT_SOURCES_FILE, load_no_subdivisions

    assert NE_GEOGRAPHY_UNITS[NULL_ISLAND] == (1159104605, "Q16896007", 0.0, 0.0)
    assert wikidata.ITEMS_BY_CODE[NULL_ISLAND] == "Q16896007"
    assert set(NE_GEOGRAPHY_UNITS) <= load_no_subdivisions(Path(DEFAULT_SOURCES_FILE))


# ---------------------------------------------------------------- no zone, no other card


def test_it_never_takes_an_eez_zone(tmp_path, monkeypatch):
    store = BoundaryStore(tmp_path, allow_download=False)
    asked: list[str] = []
    monkeypatch.setattr(store, "level0_codes", lambda: ["GHA", NULL_ISLAND])
    monkeypatch.setattr(store, "alpha2_to_alpha3", lambda: {})

    def geometry(code):
        asked.append(code)
        return Point(0, 0).buffer(0.2)

    monkeypatch.setattr(store, "natural_earth_geometry", geometry)
    cards = store._cards_for_zones(gpd.GeoSeries([Point(0, 0).buffer(0.5)], crs="EPSG:4326"))
    assert NULL_ISLAND not in asked
    assert cards == ["GHA"]


@pytest.fixture(scope="module")
def store():
    return BoundaryStore(DATA, allow_download=False)


@needs_data
def test_the_card_is_natural_earths_square_with_no_sovereign(store):
    record = store.record(parse_one(NULL_ISLAND))
    assert record.name_en == "Null Island"
    assert record.category == "dragons-be-here"        # the dataset's word; regions.tsv holds the ruled one
    assert record.admin == "" and record.sovereign_code == ""
    assert record.sources == [boundaries.NE_ATTRIBUTION]
    geometry = record.geometry
    assert geometry.geom_type == "Polygon" and geometry.covers(Point(0, 0))
    m2 = float(gpd.GeoSeries([geometry], crs="EPSG:4326").to_crs("ESRI:54009").area.iloc[0])
    assert 0.5 < m2 < 2.0                                # "1 meter square island"
    assert store.geography_units().loc[NULL_ISLAND, "featurecla"] == "Dragons-be-here"


@needs_data
def test_no_other_card_draws_it(store):
    assert NULL_ISLAND not in set(store.countries()["iso3"])
    assert NULL_ISLAND not in set(store.map_units()["iso3"])
    assert NULL_ISLAND in set(store.level0_codes())
    assert NULL_ISLAND in store.non_iso_level0()


@needs_data
def test_a_moved_layer_is_refused(monkeypatch):
    moved = dict(NE_GEOGRAPHY_UNITS)
    moved[NULL_ISLAND] = (1159104605, "Q16896007", 1.0, 1.0)     # the point no longer in the square
    monkeypatch.setattr(boundaries, "NE_GEOGRAPHY_UNITS", moved)
    with pytest.raises(LookupError, match="NE_GEOGRAPHY_UNITS"):
        BoundaryStore(DATA, allow_download=False).geography_units()


# ---------------------------------------------------------------- tags


def test_it_is_placed_in_the_open_ocean_with_no_continent_tag():
    assert m49.placement(NULL_ISLAND, NULL_ISLAND) == m49.NOWHERE
    assert continent_tag(NULL_ISLAND, NULL_ISLAND) == ""


def test_an_open_ocean_row_names_no_m49_code(tmp_path):
    placements = tmp_path / "placements.tsv"
    placements.write_text("code\tm49\t#name\t#why\nXNI\topen ocean\topen ocean\tx\n", encoding="utf-8")
    _listed, placed = m49._tables.__wrapped__(m49.TABLE, placements)
    assert placed == {"XNI": m49.NOWHERE}


def _entered() -> dict:
    """Null Island's row of the committed master file, read as the build reads it."""
    import pycountry

    alpha2 = {c.alpha_2: c.alpha_3 for c in pycountry.countries}
    return notedata.load(datasets.resolve("assets/notes/regions.tsv"), alpha2).for_code(NULL_ISLAND)


def _record() -> RegionRecord:
    return RegionRecord(code=parse_one(NULL_ISLAND), name_en="Null Island", name_native="",
                        category="dragons-be-here", admin="", continent="Seven seas (open ocean)",
                        geometry=Point(0, 0).buffer(0.000005), sources=[boundaries.NE_ATTRIBUTION])


def test_the_tags_are_its_level_its_own_country_its_type_and_the_easter_egg():
    egg = features.by_code(datasets.resolve("assets/notes/disputed_areas.tsv"))[NULL_ISLAND]
    assert egg == ["easter-egg"]
    entered = _entered()
    note = build_note(_record(), map_basename="XNI-m.svg", entered=entered, features=egg)
    assert not [t for t in note.tags if "::continent::" in t]
    assert "WiF::feature::easter-egg" in note.tags
    assert "WiF::level::country-or-territory" in note.tags
    assert "WiF::region-type::fictional-island" in note.tags
    assert not [t for t in tags_for(_record()) if "::continent::" in t]


# ---------------------------------------------------------------- the map card only


def test_the_note_generates_exactly_one_card_the_map(tmp_path):
    from tests.test_deck import TINY_PNG, read_collection
    from src.deck import write_package

    entered = _entered()
    assert entered["category"] == "fictional island" and entered["status"] == "fictional place"
    assert entered["placeEng"] == "Null Island" and entered["language"] == "English"
    media = tmp_path / "XNI-m.png"
    media.write_bytes(TINY_PNG)
    note = build_note(_record(), map_basename=media.name, entered=entered, features=["easter-egg"])
    fields = dict(zip(FIELD_NAMES, note.fields.values())) if not isinstance(note.fields, dict) else note.fields
    for empty in ("capitalEng", "capitalOri", "capitalCoord", "flag1", "emblem1", "questionMap", "currency",
                  "callingCode", "ccTld", "iso3166_1Alpha2", "iso3166_1Alpha3", "iso3166_1Numeric", "iso3166_2",
                  "placeAudio", "capitalAudio", "placeEngAudio", "capitalEngAudio"):
        assert fields[empty] == "", empty
    apkg = tmp_path / "deck.apkg"
    write_package([note], [media], apkg, deck_name="T::Test")
    assert [ord_ for (ord_,) in read_collection(apkg, "select ord from cards")] == [5]


def test_it_has_no_click_card():
    assert NULL_ISLAND in questionmaps.NO_CLICK_CARD
    assert questionmaps.group_by_region([NULL_ISLAND]) == {}
