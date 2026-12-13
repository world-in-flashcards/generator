"""Serranilla Bank's land from Overture's cays (ruled 2026-10-17, `boundaries.OVERTURE_CARD_LAND`).

Natural Earth's `SER` is a speck some 15 km west of the bank; the card's land is Overture's four cays on
it, picked by id and guarded by points, as Rockall's and Peter I Island's land are. **Only the card's land
changes**: its code (so its GUID) and category stay; every other card's world keeps Natural Earth's speck,
and which card an unkeyed zone belongs to is still decided on Natural Earth's outline.

The data tests read the real Natural Earth layers and the Overture `base` land mirror, and skip where they
are not there.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import Point

from src import overture
from src.boundaries import (NE_ATTRIBUTION, NON_ISO_LEVEL0, OVERTURE_CARD_LAND, OVERTURE_LAND_ATTRIBUTION,
                            BoundaryStore)
from src.codes import Level, RegionCode
from src.notes import guid_for
from src import datasets

DATA = datasets.path("boundaries")
COUNTRIES = DATA / "ne_10m_admin_0_countries"
LAND = datasets.path("overture") / overture.prefix(overture.RELEASE, "base", "land")
needs_data = pytest.mark.skipif(not (COUNTRIES.exists() and any(LAND.glob("*.parquet"))),
                                reason="Natural Earth's countries layer or Overture's base land not mirrored")

SER = RegionCode(value="SER", level=Level.COUNTRY, country="SER")
# The GUID the card has carried since it was first built; drawing its land elsewhere never moves it.
PINNED_GUID = "j655Grc3jT"
LOCAL = "+proj=aeqd +lat_0=15.85 +lon_0=-79.8 +datum=WGS84 +units=m +no_defs"


def test_the_table_picks_ids_and_guards_them_with_points_on_the_bank():
    assert set(OVERTURE_CARD_LAND) == {"SER"}
    entries = OVERTURE_CARD_LAND["SER"]
    ids = [row_id for row_id, _lon, _lat in entries]
    assert len(ids) == 4 and len(set(ids)) == 4
    for _row_id, lon, lat in entries:
        # On the bank (79.7-79.85 W, 15.79-15.89 N), none at Natural Earth's speck (79.99 W).
        assert -79.86 < lon < -79.70 and 15.78 < lat < 15.90
    assert "SER" in NON_ISO_LEVEL0
    assert guid_for("SER") == PINNED_GUID


@pytest.fixture(scope="module")
def store():
    if not (COUNTRIES.exists() and any(LAND.glob("*.parquet"))):
        pytest.skip("Natural Earth's countries layer or Overture's base land not mirrored")
    return BoundaryStore(DATA, allow_download=False)


@needs_data
def test_the_card_is_the_cays_on_the_bank_and_natural_earth_keeps_its_speck(store):
    record = store.record(SER)
    for _row_id, lon, lat in OVERTURE_CARD_LAND["SER"]:
        assert record.geometry.covers(Point(lon, lat))
    speck = store.natural_earth_geometry("SER")
    assert not speck.intersects(record.geometry)
    apart = gpd.GeoSeries([speck.centroid, record.geometry.centroid], crs="EPSG:4326").to_crs(LOCAL)
    assert apart.iloc[0].distance(apart.iloc[1]) > 10_000            # the speck is ~15 km west
    assert record.sources == [OVERTURE_LAND_ATTRIBUTION, NE_ATTRIBUTION]
    area = gpd.GeoSeries([record.geometry], crs="EPSG:4326").to_crs(LOCAL).area.iloc[0]
    assert 130_000 < area < 150_000                                   # the four cays, 137,964 m2


@needs_data
def test_every_other_cards_world_keeps_natural_earths_speck(store):
    world = store.countries()
    assert world.loc["SER"].geometry.equals(store.natural_earth_geometry("SER"))
