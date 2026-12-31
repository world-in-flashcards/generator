"""The mostly-sea test needs the sea at least half the land (ruled 2026-11-20 by Jens Nordmark (@nordmarj), the map design
sweep's rulings).

A subdivision card draws its country's whole waters only where the country is mostly sea: its land under
`eez_max_land_km2` **and its own waters at least half its land** (lowered from the land itself the same day, for
Singapore's 0.93x). Palestine's sea is 0.18x its land, so its 18 subdivision
cards stop tinting Gaza's sea; a country card's own tint is unchanged. Only the subdivision cards the guard turns
off carry it in their key.
"""

from types import SimpleNamespace

from shapely.geometry import box

from src import prepared, workers
from src.codes import parse_one
from src.config import RunConfig


class Store:
    """A country of ``land_km2`` whose own waters are ``waters`` (lon/lat)."""

    def __init__(self, land_km2, waters):
        self.land_km2 = land_km2
        self.waters = waters

    def own_waters(self, iso3):
        return self.waters

    def land_area_km2(self, code):
        return self.land_km2

    def _country_of(self, code):
        return str(code).split(".")[0]


CFG = RunConfig(eez_path="x", eez_mode="always", eez_max_land_km2=10_000)
GAZA_SEA = box(34.0, 31.3, 34.1, 31.4)        # ~100 km2 of sea against 6,000 km2 of land
WIDE_SEA = box(170.0, -10.0, 175.0, -5.0)     # ~300,000 km2


def test_a_small_country_whose_sea_is_less_than_its_land_tints_no_subdivision():
    store = Store(6_000.0, GAZA_SEA)
    assert workers.sea_below_land(store, "PSE")
    assert workers.eez_for(store, CFG, parse_one("PSE.1_1")) is None
    assert not workers._parent_is_mostly_sea(store, CFG, parse_one("PSE.2_1"))
    # the country card's own waters are its own: unchanged
    assert workers.eez_for(store, CFG, parse_one("PSE")) is not None


def test_a_sea_over_half_the_land_still_tints_singapores_subdivisions():
    """Ruled 2026-11-20 by Jens Nordmark (@nordmarj): the bar is half the land, so Singapore (0.93x) keeps its tint and
    Palestine (0.18x) does not."""
    import geopandas as gpd

    from src.boundaries import EQUAL_AREA
    sea_box = box(103.6, 1.2, 103.7, 1.3)
    sea = float(gpd.GeoSeries([sea_box], crs="EPSG:4326").to_crs(EQUAL_AREA).area.iloc[0]) / 1e6
    store = Store(sea / 0.93, sea_box)
    assert not workers.sea_below_land(store, "SGP")
    assert workers._parent_is_mostly_sea(store, CFG, parse_one("SGP.1_1"))
    assert workers.sea_below_land(Store(sea / 0.18, sea_box), "SGP")


def test_a_mostly_sea_country_still_tints_its_subdivisions():
    store = Store(811.0, WIDE_SEA)
    assert not workers.sea_below_land(store, "KIR")
    assert workers.eez_for(store, CFG, parse_one("KIR.1_1")) is not None


def test_a_large_country_is_decided_by_the_land_test_alone():
    store = Store(580_000.0, WIDE_SEA)
    assert workers.eez_for(store, CFG, parse_one("KEN.1_1")) is None
    assert not workers.sea_test_turns_off(store, CFG, parse_one("KEN.1_1"))


def test_only_the_cards_the_guard_turns_off_carry_it_in_their_key(tmp_path):
    cfg = SimpleNamespace(notes_file=tmp_path / "regions.tsv", eez_path="x", eez_mode="always",
                          eez_max_land_km2=10_000.0)
    off, on = Store(6_000.0, GAZA_SEA), Store(811.0, WIDE_SEA)
    part = ("sea_land", {"algorithm": workers.SEA_LAND_ALGORITHM_VERSION})
    assert prepared.own_card_parts(off, cfg, parse_one("PSE.1_1")) == [part]
    assert prepared.own_card_parts(off, cfg, parse_one("PSE")) == []          # a country card: unchanged
    assert prepared.own_card_parts(on, cfg, parse_one("KIR.1_1")) == []
    # It moves the supply entry, where the card's tint flag is stored.
    assert "sea_land" in prepared.SUPPLY_PARTS and "sea_land" not in prepared.MAP_PARTS


def test_no_waters_is_not_below_the_land():
    assert not workers.sea_below_land(Store(6_000.0, None), "XXX")
