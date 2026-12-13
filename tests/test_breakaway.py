"""The de facto states as level-0 cards (added 2026-10-07, `boundaries.NE_BREAKAWAY_UNITS`).

Ruled 2026-10-07 by Jens Nordmark (@nordmarj): Transnistria, Abkhazia, South Ossetia and the Sahrawi
Arab Democratic Republic as country cards of their own, each the ground it governs - Natural Earth's
breakaway polygon - drawn over the recognised state's unchanged cards.

Pinned here, as for the Antarctic claims and Rockall: **the codes and their GUIDs** (minted, so nothing
outside this repository holds them steady, and a note's GUID is derived from its code), **the table**
(which `BRK_A3` each is read from, and which card it is drawn over), and **that no other card moves**:
the four are read for their own cards only, so the recognised states stay whole in every card's world,
none takes an EEZ zone, and the world component of the cache key never sees them.

The data tests read the real Natural Earth layers and skip where they are not there.
"""

from __future__ import annotations

import re
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import Point

from src import boundaries, datastamp, wikidata
from src.boundaries import (ANTARCTIC_SECTORS, NE_ALSO_OWN_UNITS, NE_BREAKAWAY_UNITS, NE_DISPUTED_AREAS,
                            NE_MERGED_LEVEL0, NON_ISO_LEVEL0, OVERTURE_LAND_UNITS, BoundaryStore)
from src.codes import Level, parse_one
from src.notes import guid_for
from src import datasets

DATA = datasets.path("boundaries")
COUNTRIES = DATA / "ne_10m_admin_0_countries"
DISPUTED = DATA / NE_DISPUTED_AREAS
needs_data = pytest.mark.skipif(not (COUNTRIES.exists() and DISPUTED.exists()),
                                reason="Natural Earth's countries or disputed-areas layer not downloaded")

# code -> (Natural Earth's BRK_A3, the recognised card it is drawn over, the note GUID). Ruled
# 2026-10-07 by Jens Nordmark (@nordmarj); once a deck carries them, never edit a code or a GUID -
# a changed one orphans the note. The BRK_A3 is a source column and may follow Natural Earth.
PINNED = {
    "XAB": ("B35", "GEO", "o=e(t!.ic?"),   # Abkhazia
    "XSH": ("B28", "ESH", "H5)^ejl@B|"),   # Sahrawi Arab Democratic Republic
    "XSO": ("B37", "GEO", "wkbdvFiQep"),   # South Ossetia
    "XTR": ("B36", "MDA", "brivd]0MpN"),   # Transnistria
}
ITEMS = {"XAB": "Q31354462", "XSH": "Q40362", "XSO": "Q23427", "XTR": "Q907112"}
# The recognised cards and their neighbours, whose worlds must keep the recognised states whole.
RECOGNISED = ("MDA", "GEO", "ESH", "MAR", "UKR", "RUS")


# ---------------------------------------------------------------- identity


def test_the_codes_their_source_rows_and_their_guids_are_pinned():
    assert set(NE_BREAKAWAY_UNITS) == set(PINNED)
    for code, (brk_a3, over, _lon, _lat) in NE_BREAKAWAY_UNITS.items():
        assert (brk_a3, over) == PINNED[code][:2], code
        assert guid_for(code) == PINNED[code][2], code


def test_the_codes_are_user_assigned_and_never_iso():
    """ISO 3166-1 never assigns `XAA-XZZ`, so a minted code there cannot collide with a country."""
    import pycountry

    for code in NE_BREAKAWAY_UNITS:
        assert re.fullmatch(r"X[A-Z]{2}", code), code
        assert pycountry.countries.get(alpha_3=code) is None, code
        assert code in NON_ISO_LEVEL0, code
        parsed = parse_one(code)
        assert parsed.level is Level.COUNTRY and parsed.country == code


def test_no_minted_code_collides_with_another():
    """`XAD` (GADM's), the Antarctic `XQ?`, Rockall's `XRK` and these four: one code, one card."""
    minted = [*NE_BREAKAWAY_UNITS, *ANTARCTIC_SECTORS, *OVERTURE_LAND_UNITS, *set(NE_MERGED_LEVEL0.values())]
    assert len(minted) == len(set(minted))
    assert not set(NE_BREAKAWAY_UNITS) & {own for own, _sov in NE_ALSO_OWN_UNITS.values()}
    # GADM's own non-ISO codes (`XAD`, `XCA`, `XKO`, `XNC` ...) are aliases of files, never ours.
    assert not set(NE_BREAKAWAY_UNITS) & set(boundaries.GADM_CODE_ALIASES.values())


@needs_data
def test_no_dataset_on_disk_uses_the_codes():
    """Every code column of Natural Earth's admin-0 layers on disk, and GADM's files: none is ours.

    A dataset that later gave one of these codes to another unit would make the code mean two
    things; this is the tripwire, as the pinned non-ISO set is for Natural Earth's own codes."""
    import pyogrio

    ours = set(NE_BREAKAWAY_UNITS)
    for folder in sorted(DATA.glob("ne_10m_admin_0_*")):
        shapefiles = list(folder.rglob("*.shp")) if folder.is_dir() else []
        for shp in shapefiles:
            frame = pyogrio.read_dataframe(shp, read_geometry=False)
            for column in frame.columns:
                if re.search(r"A3|ISO|BRK|TLC", column):
                    values = {str(v).strip().upper() for v in frame[column] if v is not None}
                    assert not ours & values, (shp.name, column, ours & values)
    gadm = {p.stem.split("_", 1)[1].upper() for p in DATA.glob("gadm41_*.gpkg")}
    assert not ours & gadm


def test_each_is_joined_to_its_wikidata_item_and_has_no_first_level():
    from src.config import DEFAULT_SOURCES_FILE, load_no_subdivisions

    for code, item in ITEMS.items():
        assert wikidata.ITEMS_BY_CODE[code] == item, code
    assert set(NE_BREAKAWAY_UNITS) <= load_no_subdivisions(Path(DEFAULT_SOURCES_FILE))


# ---------------------------------------------------------------- no zone, no other card


def test_none_takes_an_eez_zone(tmp_path, monkeypatch):
    """The smallest card within reach takes an unkeyed zone; Abkhazia would beat Georgia."""
    store = BoundaryStore(tmp_path, allow_download=False)
    asked: list[str] = []
    monkeypatch.setattr(store, "level0_codes", lambda: ["GEO", *sorted(NE_BREAKAWAY_UNITS)])
    monkeypatch.setattr(store, "alpha2_to_alpha3", lambda: {})

    def geometry(code):
        asked.append(code)
        return Point(41.0, 43.0).buffer(0.5)

    monkeypatch.setattr(store, "natural_earth_geometry", geometry)
    cards = store._cards_for_zones(gpd.GeoSeries([Point(40.5, 42.8).buffer(1.0)], crs="EPSG:4326"))
    assert not set(asked) & set(NE_BREAKAWAY_UNITS)
    assert cards == ["GEO"]


@pytest.fixture(scope="module")
def store():
    return BoundaryStore(DATA, allow_download=False)


def _km2(geometry) -> float:
    return float(gpd.GeoSeries([geometry], crs="EPSG:4326").to_crs("ESRI:54009").area.iloc[0]) / 1e6


@needs_data
def test_each_card_is_its_breakaway_polygon_with_no_sovereign(store):
    # Natural Earth 5.1.1, Mollweide, measured 2026-10-07: Transnistria 3,050 km2 (its left bank only -
    # the polygon leaves Bender out), Abkhazia 8,642, South Ossetia 4,468, the SADR's ground 90,900.
    sizes = {"XTR": (2_500, 4_500), "XAB": (8_000, 9_500), "XSO": (3_500, 5_000), "XSH": (80_000, 100_000)}
    continents = {"XTR": "Europe", "XAB": "Asia", "XSO": "Asia", "XSH": "Africa"}
    words = {"XTR": "breakaway", "XAB": "breakaway", "XSO": "breakaway", "XSH": "indeterminate"}
    for code, (brk_a3, over, lon, lat) in NE_BREAKAWAY_UNITS.items():
        record = store.record(parse_one(code))
        assert record.admin == "" and record.sovereign_code == "", code
        assert record.category == words[code], code
        assert record.continent == continents[code], code
        assert record.geometry.covers(Point(lon, lat)), code
        low, high = sizes[code]
        assert low < _km2(record.geometry) < high, code
        # Drawn over the recognised card, inside it.
        world = store.countries()
        assert world.loc[over].geometry.buffer(0.01).covers(record.geometry), code
        assert store.breakaway_units().loc[code, "brk_a3"] == brk_a3
    # B28 is read as the Republic, by the layer's own FORMAL_EN, not as the territory ESH draws.
    assert store.record(parse_one("XSH")).name_en == "Sahrawi Arab Democratic Republic"
    assert store.record(parse_one("XTR")).name_en == "Transnistria"


@needs_data
def test_a_moved_row_is_refused(tmp_path, monkeypatch):
    """Picked by `BRK_A3` and a point: a point the row no longer covers is an error, never a guess."""
    moved = dict(NE_BREAKAWAY_UNITS)
    moved["XTR"] = ("B36", "MDA", 28.86, 47.0)   # Chisinau: Moldova's, not Transnistria's
    monkeypatch.setattr(boundaries, "NE_BREAKAWAY_UNITS", moved)
    with pytest.raises(LookupError, match="XTR: 0 polygons with BRK_A3 B36"):
        BoundaryStore(DATA, allow_download=False).breakaway_units()


@needs_data
def test_the_recognised_states_are_drawn_as_before(store):
    """Overlap is intended: the recognised cards and every other card's world are Natural Earth's,
    Transnistria still inside Moldova and Abkhazia inside Georgia; no world draws a breakaway outline."""
    world = store.countries()
    assert not set(NE_BREAKAWAY_UNITS) & set(world["iso3"])
    assert not set(NE_BREAKAWAY_UNITS) & set(store.map_units()["iso3"])
    for code in RECOGNISED:
        if code in boundaries.NE_DISPUTED_OUTLINES:
            # Western Sahara's own card is the whole territory (held in tests/test_claimant_units.py);
            # its row in every other card's world is unchanged.
            assert world.loc[code].geometry.equals(store.disputed_features()["B28"]), code
            continue
        assert store.record(parse_one(code)).geometry.equals(world.loc[code].geometry), code
    for code in (*RECOGNISED, "MDA.36_1", "GEO.1_1", *NE_BREAKAWAY_UNITS):
        layers = dict((role, frame) for frame, role in store.context(parse_one(code)))
        assert not set(NE_BREAKAWAY_UNITS) & set(layers["world"]["iso3"]), code
    # On a recognised card's neighbours the recognised state is whole, the breakaway ground included.
    layers = dict((role, frame) for frame, role in store.context(parse_one("UKR")))
    assert layers["world"].loc["MDA"].geometry.equals(world.loc["MDA"].geometry)
    xtr = store.record(parse_one("XTR")).geometry
    assert layers["world"].loc["MDA"].geometry.buffer(0.01).covers(xtr)


@needs_data
def test_the_level0_set_holds_them(store):
    assert set(NE_BREAKAWAY_UNITS) <= set(store.level0_codes())
    assert set(NE_BREAKAWAY_UNITS) <= store.non_iso_level0()


@needs_data
def test_the_world_component_never_sees_them(store, monkeypatch):
    """The cache key of every other card: a country card keys on the world component (the assembled
    countries layer), which reading the breakaway layer leaves exactly as it was, and which the
    table itself cannot reach - so only the four new cards' keys (their own geometry) are new."""
    before = datastamp.countries_digest(store)
    store.breakaway_units()
    assert datastamp.countries_digest(store) == before
    monkeypatch.setattr(boundaries, "NE_BREAKAWAY_UNITS", {})
    assert datastamp.countries_digest(BoundaryStore(DATA, allow_download=False)) == before
