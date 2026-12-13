"""Rockall as a level-0 card (added 2026-10-04, `boundaries.OVERTURE_LAND_UNITS`).

Two things are pinned here, as for the Antarctic claims. **The code and its GUID**: the code is minted
rather than taken from a dataset, so nothing outside this repository holds it steady, and a note's GUID
is derived from its code - a changed letter is a duplicated note on the next import. **Everything else
unchanged**: the islet is read for its own card only, so the United Kingdom stays as Natural Earth draws
it in every card's world - Rockall included - and the islet takes no EEZ zone.

The data tests read the real Natural Earth layers and the Overture `base` land mirror, and skip where
they are not there.
"""

from __future__ import annotations

import re
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import Point

from src import overture, wikidata
from src.boundaries import (NON_ISO_LEVEL0, OVERTURE_LAND_UNITS, TERRITORIAL_SEA_NM, BoundaryStore,
                            read_overture_land, territorial_sea)
from src.codes import Level, parse_one
from src.notes import guid_for
from src import datasets

DATA = datasets.path("boundaries")
COUNTRIES = DATA / "ne_10m_admin_0_countries"
LAND = datasets.path("overture") / overture.prefix(overture.RELEASE, "base", "land")
needs_data = pytest.mark.skipif(not (COUNTRIES.exists() and any(LAND.glob("*.parquet"))),
                                reason="Natural Earth's countries layer or Overture's base land not mirrored")

# code -> (the sovereign's card, the note GUID). Accepted 2026-10-04 by Jens Nordmark (@nordmarj);
# once a deck carries it, never edit the row - a changed code or GUID orphans the note.
PINNED = {
    "XRK": ("GBR", "d+B;_m3agJ"),   # Rockall
}
ROCKALL = "XRK"


def test_the_code_its_sovereign_and_its_guid_are_pinned():
    assert set(OVERTURE_LAND_UNITS) == set(PINNED)
    for code, (_id, sovereign, _lon, _lat) in OVERTURE_LAND_UNITS.items():
        assert sovereign == PINNED[code][0], code
        assert guid_for(code) == PINNED[code][1], code


def test_the_code_is_user_assigned_and_never_iso():
    """ISO 3166-1 never assigns `XAA-XZZ`, so a minted code there cannot collide with a country, now or later."""
    import pycountry

    for code in OVERTURE_LAND_UNITS:
        assert re.fullmatch(r"X[A-Z]{2}", code), code
        assert pycountry.countries.get(alpha_3=code) is None, code
        assert code in NON_ISO_LEVEL0, code
        parsed = parse_one(code)
        assert parsed.level is Level.COUNTRY and parsed.country == code


def test_it_is_joined_to_its_wikidata_item_and_has_no_first_level():
    from src.config import DEFAULT_SOURCES_FILE, load_no_subdivisions

    assert wikidata.ITEMS_BY_CODE[ROCKALL] == "Q206137"
    assert set(OVERTURE_LAND_UNITS) <= load_no_subdivisions(Path(DEFAULT_SOURCES_FILE))


def test_it_never_takes_an_eez_zone(tmp_path, monkeypatch):
    """The smallest card within reach takes an unkeyed zone; a 558 m2 islet would beat the UK."""
    store = BoundaryStore(tmp_path, allow_download=False)
    asked: list[str] = []
    monkeypatch.setattr(store, "level0_codes", lambda: ["GBR", ROCKALL])
    monkeypatch.setattr(store, "alpha2_to_alpha3", lambda: {})

    def geometry(code):
        asked.append(code)
        return Point(-13.6874, 57.5963).buffer(0.2)

    monkeypatch.setattr(store, "natural_earth_geometry", geometry)
    cards = store._cards_for_zones(gpd.GeoSeries([Point(-13.6874, 57.5963).buffer(0.5)], crs="EPSG:4326"))
    assert ROCKALL not in asked
    assert cards == ["GBR"]


def test_natural_earth_draws_no_outline_of_its_own(tmp_path):
    store = BoundaryStore(tmp_path, allow_download=False)
    with pytest.raises(LookupError, match="Overture"):
        store.natural_earth_geometry(ROCKALL)


def test_an_absent_land_mirror_is_refused(tmp_path):
    with pytest.raises(FileNotFoundError, match="no Overture land mirror"):
        read_overture_land({ROCKALL: ("x", 0.0, 0.0)}, tmp_path)


@pytest.fixture(scope="module")
def store():
    return BoundaryStore(DATA, allow_download=False)


def _m2(geometry) -> float:
    return float(gpd.GeoSeries([geometry], crs="EPSG:4326").to_crs("ESRI:54009").area.iloc[0])


@needs_data
def test_the_card_is_the_islet_under_the_united_kingdom(store):
    record = store.record(parse_one(ROCKALL))
    assert record.category == "islet"
    assert record.sovereign_code == "GBR"
    assert record.continent == store.record(parse_one("GBR")).continent == "Europe"
    assert record.name_en == "Rockall"
    geometry = record.geometry
    assert geometry.geom_type == "Polygon"
    # English Wikipedia gives 784.3 m2; Overture's outline measures 558 m2.
    assert 300 < _m2(geometry) < 1500
    _id, _sov, lon, lat = OVERTURE_LAND_UNITS[ROCKALL]
    assert geometry.covers(Point(lon, lat))
    # Within 100 m of the coordinates English Wikipedia gives, 57 35' 46.7" N 13 41' 14.3" W.
    assert geometry.distance(Point(-13.687306, 57.596306)) < 0.001


@needs_data
def test_the_united_kingdom_is_drawn_as_before(store):
    """Never cut out of the UK (or Eilean Siar): the world layer, the UK's own card, and the
    Rockall card's world all keep Natural Earth's United Kingdom whole."""
    world = store.countries()
    assert ROCKALL not in set(world["iso3"])
    assert store.record(parse_one("GBR")).geometry.equals(world.loc["GBR"].geometry)
    for code in ("GBR", "IRL", ROCKALL):
        layers = dict((role, frame) for frame, role in store.context(parse_one(code)))
        assert ROCKALL not in set(layers["world"]["iso3"]), code
    layers = dict((role, frame) for frame, role in store.context(parse_one(ROCKALL)))
    assert layers["world"].loc["GBR"].geometry.equals(world.loc["GBR"].geometry)


@needs_data
def test_the_level0_set_holds_it(store):
    assert ROCKALL in set(store.level0_codes())
    assert ROCKALL in store.non_iso_level0()


# ---------------------------------------------- the territorial sea (2026-10-04)


def test_a_territorial_sea_is_the_band_of_its_breadth_around_the_land():
    # A point on the equator: 12 nautical miles is 22,224 m in every direction.
    land = Point(0, 0).buffer(0.0001)
    sea = territorial_sea(land, 12)
    local = "+proj=aeqd +lat_0=0 +lon_0=0 +units=m"
    band = gpd.GeoSeries([sea], crs="EPSG:4326").to_crs(local).iloc[0]
    reach = band.exterior.distance(Point(0, 0))
    assert 22_224 - 50 < reach < 22_224 + 50
    assert sea.covers(land)


def test_rockalls_own_waters_are_its_territorial_sea_and_no_zone(monkeypatch):
    # Ruled 2026-10-04: a rock with a territorial sea and no EEZ (UNCLOS art. 121(3)).
    assert TERRITORIAL_SEA_NM == {ROCKALL: 12.0}
    store = BoundaryStore.__new__(BoundaryStore)
    store._own_waters = {}
    land = Point(-13.6874, 57.5963).buffer(0.0002)
    monkeypatch.setattr(store, "country_geometry", lambda iso3: land, raising=False)
    monkeypatch.setattr(store, "eez_geometry", lambda iso3: pytest.fail("no zone is read"),
                        raising=False)
    sea = store.own_waters(ROCKALL)
    assert sea.covers(land) and 1400e6 < _m2(sea) < 1700e6     # pi x 22.2 km squared, 1,552 km2


def test_only_the_listed_card_keys_on_the_territorial_sea(monkeypatch):
    from src import boundaries, datastamp

    component = datastamp.territorial_sea_component(ROCKALL)
    # the breadth ruled 2026-10-04 moves the card's key when it moves
    monkeypatch.setitem(boundaries.TERRITORIAL_SEA_NM, ROCKALL, TERRITORIAL_SEA_NM[ROCKALL] * 2)
    assert datastamp.territorial_sea_component(ROCKALL) != component
    with pytest.raises(KeyError):
        datastamp.territorial_sea_component("GBR")
