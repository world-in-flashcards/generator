"""The Antarctic claims as level-0 cards (added 2026-10-03, `boundaries.ANTARCTIC_CLAIMS`), and the
land no claim covers, Marie Byrd Land (added 2026-10-04, `boundaries.ANTARCTIC_UNCLAIMED`).

Two things are pinned here. **The codes and their GUIDs**: the codes are minted rather than taken from
a dataset, so nothing outside this repository holds them steady, and a note's GUID is derived from its
code - a changed letter is a duplicated note on the next import. **Everything else unchanged**: the
claims are read for their own cards only, so Antarctica stays one landmass in every card's world, no
claim takes an EEZ zone, and the Antarctica card is drawn exactly as before.

The data tests read the real Natural Earth layers and skip where they are not downloaded.
"""

from __future__ import annotations

import re
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import Point, box

from src import overture, wikidata
from src.boundaries import (ANTARCTIC_CLAIMS, ANTARCTIC_OVERTURE_LAND, ANTARCTIC_SECTORS, ANTARCTIC_SLIVER_KM2,
                            ANTARCTIC_UNCLAIMED, ANTARCTICA, NON_ISO_LEVEL0, OVERTURE_LAND_ATTRIBUTION,
                            BoundaryStore, read_overture_land)
from src.codes import Level, parse_one
from src.notes import guid_for
from src import datasets

DATA = datasets.path("boundaries")
CLAIMS_LAYER = DATA / "ne_10m_admin_0_antarctic_claims"
COUNTRIES = DATA / "ne_10m_admin_0_countries"
LAND = datasets.path("overture") / overture.prefix(overture.RELEASE, "base", "land")
needs_data = pytest.mark.skipif(not (CLAIMS_LAYER.exists() and COUNTRIES.exists()),
                                reason="Natural Earth's countries and Antarctic claims layers not downloaded")
# Peter I Island's land is Overture's (`ANTARCTIC_OVERTURE_LAND`, 2026-10-11): a test reading its card
# needs the base land mirror too.
needs_land = pytest.mark.skipif(not any(LAND.glob("*.parquet")), reason="Overture's base land not mirrored")

# code -> (the claimant's card, the note GUID). Never edit a row: a changed code or GUID orphans the note.
PINNED = {
    "XQA": ("ARG", "D3D6CHg_[<"),   # Argentine Antarctica
    "XQB": ("GBR", "BM8WTmi)A_"),   # British Antarctic Territory
    "XQC": ("CHL", "d6V4$8$dH$"),   # Chilean Antarctic Territory
    "XQF": ("FRA", "o%XW<~4UYa"),   # Adelie Land
    "XQM": ("NOR", "BWo$8coX(("),   # Queen Maud Land
    "XQP": ("NOR", "B+$12Ma$5M"),   # Peter I Island
    "XQU": ("AUS", "n5PPc,utG{"),   # Australian Antarctic Territory
    "XQZ": ("NZL", "J-YrVuc*F2"),   # Ross Dependency
}


def test_the_eight_codes_and_their_claimants_are_pinned():
    assert set(ANTARCTIC_CLAIMS) == set(PINNED)
    for code, (_sov, claimant, _lon, _lat) in ANTARCTIC_CLAIMS.items():
        assert claimant == PINNED[code][0], code


def test_the_guids_are_pinned():
    for code, (_claimant, guid) in PINNED.items():
        assert guid_for(code) == guid, code


def test_the_codes_are_user_assigned_and_never_iso():
    """ISO 3166-1 never assigns `XAA-XZZ`, so a minted code there cannot collide with a country, now or later."""
    import pycountry

    for code in ANTARCTIC_CLAIMS:
        assert re.fullmatch(r"XQ[A-Z]", code), code
        assert pycountry.countries.get(alpha_3=code) is None, code
        assert code in NON_ISO_LEVEL0, code
        parsed = parse_one(code)
        assert parsed.level is Level.COUNTRY and parsed.country == code


def test_every_claim_is_joined_to_its_wikidata_item_and_has_no_first_level():
    from src.config import DEFAULT_SOURCES_FILE, load_no_subdivisions

    assert set(ANTARCTIC_CLAIMS) <= set(wikidata.ITEMS_BY_CODE)
    # No dataset knows the codes: without this a crosswalk would ask GADM for gadm41_XQA.gpkg.
    assert set(ANTARCTIC_CLAIMS) <= load_no_subdivisions(Path(DEFAULT_SOURCES_FILE))


def test_a_claim_never_takes_an_eez_zone(tmp_path, monkeypatch):
    """The smallest card within reach takes an unkeyed zone; Peter I's claim would beat Norway."""
    store = BoundaryStore(tmp_path, allow_download=False)
    asked: list[str] = []
    monkeypatch.setattr(store, "level0_codes", lambda: ["NOR", "XQP", "XQN"])
    monkeypatch.setattr(store, "alpha2_to_alpha3", lambda: {})

    def geometry(code):
        asked.append(code)
        return box(-91, -69, -90, -68)

    monkeypatch.setattr(store, "natural_earth_geometry", geometry)
    cards = store._cards_for_zones(gpd.GeoSeries([Point(-90.6, -68.8).buffer(0.5)], crs="EPSG:4326"))
    assert "XQP" not in asked and "XQN" not in asked
    assert cards == ["NOR"]


@pytest.fixture(scope="module")
def store():
    return BoundaryStore(DATA, allow_download=False)


@needs_data
@needs_land
def test_each_claim_is_a_card_of_antarctica_s_land_under_its_claimant(store):
    ata = store.country_geometry(ANTARCTICA)
    continent = store.record(parse_one(ANTARCTICA)).continent
    for code, (claimant, _guid) in PINNED.items():
        record = store.record(parse_one(code))
        assert record.category == "antarctic claim", code
        assert record.sovereign_code == claimant, code
        assert record.continent == continent == "Antarctica", code
        assert not record.geometry.is_empty, code
        # The claim's land, never its sea: nothing drawn outside Antarctica's own outline - or, for a
        # claim whose land is Overture's (`ANTARCTIC_OVERTURE_LAND`), Natural Earth's island is.
        land = store.natural_earth_geometry(code)
        assert land.difference(ata.buffer(1e-6)).area < 1e-9, code
        if code not in ANTARCTIC_OVERTURE_LAND:
            assert record.geometry.equals(land), code


@needs_data
def test_overlapping_claims_each_show_their_whole_claim(store):
    land = {c: store.record(parse_one(c)).geometry for c in ("XQA", "XQB", "XQC")}
    # Argentina's sector lies wholly inside Britain's; Chile's overlaps both.
    assert land["XQA"].difference(land["XQB"].buffer(1e-6)).area < 1e-9
    assert land["XQA"].intersection(land["XQC"]).area > 0
    assert land["XQB"].intersection(land["XQC"]).area > 0


# ------------------------------------- a claim whose land is one Overture polygon (2026-10-11)

PETER_I_ID = "f3439f65-1e03-3837-a202-1240d4a790ec"   # Overture base land, class `island`


def _geodesic_km2(geometry) -> float:
    from pyproj import Geod

    return abs(Geod(ellps="WGS84").geometry_area_perimeter(geometry)[0]) / 1e6


def test_only_peter_i_is_drawn_from_overture_and_by_its_id():
    assert set(ANTARCTIC_OVERTURE_LAND) == {"XQP"}
    assert set(ANTARCTIC_OVERTURE_LAND) <= set(ANTARCTIC_CLAIMS)
    row_id, lon, lat = ANTARCTIC_OVERTURE_LAND["XQP"]
    assert row_id == PETER_I_ID
    # The guard point is the claim's own: the card stays the claim it was.
    assert (lon, lat) == ANTARCTIC_CLAIMS["XQP"][2:]


def test_an_overture_claim_whose_row_moved_is_refused(tmp_path, monkeypatch):
    """A row that no longer covers its point, or no longer overlaps Natural Earth's island, raises."""
    from shapely.geometry import box as square

    from src import boundaries

    store = BoundaryStore(tmp_path, allow_download=False)
    island = square(-90.7, -68.9, -90.5, -68.75)
    store._antarctic_sectors = gpd.GeoDataFrame({"iso3": ["XQP"]}, geometry=[island],
                                                crs="EPSG:4326").set_index("iso3", drop=False)
    far = square(10, 10, 11, 11)
    monkeypatch.setattr(boundaries, "read_overture_land", lambda wanted, _dir: {"XQP": ("", "island", far)})
    with pytest.raises(LookupError, match="no longer covers"):
        store.antarctic_overture_land()
    store._antarctic_overture = None
    store._antarctic_sectors.loc["XQP", "geometry"] = far
    monkeypatch.setattr(boundaries, "read_overture_land", lambda wanted, _dir: {"XQP": ("", "island", island)})
    with pytest.raises(LookupError, match="does not overlap"):
        store.antarctic_overture_land()
    store._antarctic_overture = None
    monkeypatch.setattr(boundaries, "read_overture_land", lambda wanted, _dir: {})
    with pytest.raises(LookupError, match="no Overture base land row"):
        store.antarctic_overture_land()


@needs_data
@needs_land
def test_peter_i_is_its_overture_polygon_and_the_size_of_the_island(store):
    record = store.record(parse_one("XQP"))
    row_id, lon, lat = ANTARCTIC_OVERTURE_LAND["XQP"]
    _name, klass, polygon = read_overture_land({"XQP": (row_id, lon, lat)}, store.overture_dir)["XQP"]
    assert klass == "island"
    assert record.geometry.equals(polygon)
    # English Wikipedia: 154-156 km2. Overture's polygon measures 159.86 km2; Natural Earth's 43.45 km2.
    assert abs(_geodesic_km2(record.geometry) - 156) <= 0.05 * 156
    assert _geodesic_km2(store.natural_earth_geometry("XQP")) < 50
    # Everything else is the claim's: claimant, category, continent, GUID, and Overture credited.
    assert record.sovereign_code == "NOR" and record.category == "antarctic claim"
    assert record.continent == "Antarctica"
    assert guid_for("XQP") == PINNED["XQP"][1]
    assert record.sources[0] == OVERTURE_LAND_ATTRIBUTION
    assert store.country_geometry("XQP").equals(record.geometry)


@needs_data
@needs_land
def test_every_other_claim_and_the_unclaimed_land_are_unchanged(store):
    """Every other card of Antarctica's land is still Natural Earth's claim polygon on Natural Earth's
    land, as `antarctic_sectors` derives it, and credits Natural Earth alone."""
    sectors = store.antarctic_sectors()
    for code in sorted(ANTARCTIC_SECTORS - set(ANTARCTIC_OVERTURE_LAND)):
        record = store.record(parse_one(code))
        assert record.geometry.equals(sectors.loc[code].geometry), code
        assert record.geometry.equals(store.natural_earth_geometry(code)), code
        assert OVERTURE_LAND_ATTRIBUTION not in record.sources, code


@needs_data
@needs_land
def test_peter_i_s_card_draws_no_natural_earth_island_beside_its_own(store):
    """Antarctica keeps Natural Earth's island everywhere but on Peter I's own card, whose world loses
    both that island and the Overture outline: nothing grey shows beside or under the highlight."""
    world = store.countries()
    island = store.natural_earth_geometry("XQP")
    assert world.loc[ANTARCTICA].geometry.intersection(island).area > 0
    assert store.record(parse_one(ANTARCTICA)).geometry.equals(world.loc[ANTARCTICA].geometry)
    layers = dict((role, frame) for frame, role in store.context(parse_one("XQP")))
    ata = layers["world"].loc[ANTARCTICA].geometry
    own = store.record(parse_one("XQP")).geometry
    assert ata.intersection(island).area < 1e-12
    assert ata.intersection(own).area < 1e-12
    # Nothing else of Antarctica is cut.
    assert _geodesic_km2(world.loc[ANTARCTICA].geometry) - _geodesic_km2(ata) < 50


@needs_data
def test_antarctica_stays_one_landmass_on_every_other_card(store):
    world = store.countries()
    assert not any(str(code).startswith("XQ") for code in world["iso3"])
    assert store.record(parse_one(ANTARCTICA)).geometry.equals(world.loc[ANTARCTICA].geometry)
    for code in ("ARG", ANTARCTICA):
        layers = dict((role, frame) for frame, role in store.context(parse_one(code)))
        assert not any(str(c).startswith("XQ") for c in layers["world"]["iso3"]), code
    # A claim's own card draws Antarctica around it.
    layers = dict((role, frame) for frame, role in store.context(parse_one("XQF")))
    assert ANTARCTICA in set(layers["world"]["iso3"])


@needs_data
def test_a_claim_card_is_framed_on_antarctica(store):
    from src.workers import claim_frame

    assert claim_frame(store).equals(store.country_geometry(ANTARCTICA))


@needs_data
def test_the_level0_set_holds_the_claims(store):
    assert set(ANTARCTIC_CLAIMS) <= set(store.level0_codes())
    assert set(ANTARCTIC_CLAIMS) <= store.non_iso_level0()


# ---------------------------------------------------------------- the unclaimed land (2026-10-04)

# code -> the note GUID. Accepted 2026-10-04 by Jens Nordmark (@nordmarj); once a deck
# carries it, never edit the row - a changed code or GUID orphans the note.
PINNED_UNCLAIMED = {
    "XQN": "m3PvF>Z%q`",   # Marie Byrd Land: `N`, no claimant
}


def test_the_unclaimed_code_and_its_guid_are_pinned():
    assert set(ANTARCTIC_UNCLAIMED) == set(PINNED_UNCLAIMED)
    assert not set(ANTARCTIC_UNCLAIMED) & set(ANTARCTIC_CLAIMS)
    assert ANTARCTIC_SECTORS == set(ANTARCTIC_CLAIMS) | set(ANTARCTIC_UNCLAIMED)
    for code, guid in PINNED_UNCLAIMED.items():
        assert guid_for(code) == guid, code


def test_the_unclaimed_code_is_minted_like_the_claims():
    import pycountry

    from src.config import DEFAULT_SOURCES_FILE, load_no_subdivisions

    for code in ANTARCTIC_UNCLAIMED:
        assert re.fullmatch(r"XQ[A-Z]", code), code
        assert pycountry.countries.get(alpha_3=code) is None, code
        assert code in NON_ISO_LEVEL0, code
        parsed = parse_one(code)
        assert parsed.level is Level.COUNTRY and parsed.country == code
    assert set(ANTARCTIC_UNCLAIMED) <= set(wikidata.ITEMS_BY_CODE)
    assert set(ANTARCTIC_UNCLAIMED) <= load_no_subdivisions(Path(DEFAULT_SOURCES_FILE))


def _km2(geometry) -> float:
    return float(gpd.GeoSeries([geometry], crs="EPSG:4326").to_crs("EPSG:3031").area.iloc[0]) / 1e6


@needs_data
def test_the_unclaimed_land_is_antarctica_less_every_claim(store):
    """Derived by a rule: Antarctica's land less every official claim, so the claim cards and this
    one tile the continent - nothing left over, nothing drawn twice."""
    ata = store.country_geometry(ANTARCTICA)
    record = store.record(parse_one("XQN"))
    assert record.category == "unclaimed territory"
    assert record.sovereign_code == "" and record.admin == ""
    assert record.continent == "Antarctica"
    own = record.geometry
    assert own.difference(ata.buffer(1e-6)).area < 1e-9
    # Natural Earth's claim land, which tiles Natural Earth's Antarctica: Peter I's card draws
    # Overture's island instead (`ANTARCTIC_OVERTURE_LAND`), which is no part of that outline.
    claims = [store.natural_earth_geometry(c) for c in ANTARCTIC_CLAIMS]
    for code, claim in zip(ANTARCTIC_CLAIMS, claims):
        assert _km2(own.intersection(claim)) < 1, code
    from shapely import union_all

    assert _km2(ata.difference(union_all([own, *claims]).buffer(1e-6))) < 1


@needs_data
def test_the_unclaimed_land_is_the_sector_and_no_seam(store):
    """Every piece lies between the Chilean claim (90 W) and the Ross Dependency (150 W): the
    mainland and the islands off it. The zero-area slits along Queen Maud Land's eastern limit are
    gone, and the whole is the size English Wikipedia gives (1,610,000 km2, Eights Coast included)."""
    from shapely import get_parts

    pieces = list(get_parts(store.record(parse_one("XQN")).geometry))
    assert len(pieces) > 1
    for piece in pieces:
        west, _south, east, _north = piece.bounds
        assert -150 - 1e-6 <= west and east <= -90 + 1e-6, piece.bounds
        assert _km2(piece) >= ANTARCTIC_SLIVER_KM2
    total = sum(_km2(p) for p in pieces)
    assert 1_400_000 < total < 1_700_000
    assert max(_km2(p) for p in pieces) > 0.95 * total
    _name, lon, lat = ANTARCTIC_UNCLAIMED["XQN"]
    assert store.record(parse_one("XQN")).geometry.covers(Point(lon, lat))


@needs_data
def test_the_unclaimed_land_is_a_card_like_a_claim(store):
    world = store.countries()
    assert "XQN" not in set(world["iso3"])
    assert "XQN" in set(store.level0_codes()) and "XQN" in store.non_iso_level0()
    layers = dict((role, frame) for frame, role in store.context(parse_one("XQN")))
    assert ANTARCTICA in set(layers["world"]["iso3"])
    assert not any(str(c).startswith("XQ") for c in layers["world"]["iso3"])
