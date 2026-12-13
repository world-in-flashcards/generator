"""Boundary rows whose polygons belong to another row (2026-10-18).

geoBoundaries' Malta file swaps Xagħra's and Xgħajra's polygons (`boundaries.GB_SWAPPED_GEOMETRY`);
GADM's Bahamas file draws Spanish Wells' cays as Harbour Island and Harbour Island inside North
Eleuthera (`boundaries.GADM_MISFILED_GROUND`). Both repairs are keyed on the defective codes and
guarded by points from English Wikipedia, so they fire only while the dataset still holds the defect
and stop, saying so, once the file is fixed. geoBoundaries' Yemen file draws Perim in Aden
(`boundaries.GB_MISFILED_GROUND`) and its Greenland file leaves out most islands, added from Overture
(`boundaries.GB_ISLANDS_FROM_OVERTURE`; both ruled 2026-11-11), guarded by GeoNames points.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import MultiPolygon, box

from src import boundaries
from src.boundaries import GADM_MISFILED_GROUND, GB_SWAPPED_GEOMETRY, refile_gadm_ground, swap_gb_geometry


def _frame(rows: dict[str, object]) -> gpd.GeoDataFrame:
    """A geoBoundaries-shaped frame indexed by code, one row a unit."""
    codes = list(rows)
    gdf = gpd.GeoDataFrame({"shapeISO": codes, "shapeName": [f"name of {c}" for c in codes]},
                           geometry=list(rows.values()), crs="EPSG:4326")
    return gdf.set_index("shapeISO", drop=False)


# Two squares around the two guard points, and a third unit nobody touches.
NORTH = box(0.0, 10.0, 1.0, 11.0)     # covers A's point
SOUTH = box(0.0, 0.0, 1.0, 1.0)       # covers B's point
OTHER = box(5.0, 5.0, 6.0, 6.0)
TABLE = {"XX": {"XX-A": ("XX-B", 0.5, 10.5), "XX-B": ("XX-A", 0.5, 0.5)}}


@pytest.fixture
def table(monkeypatch):
    monkeypatch.setattr(boundaries, "GB_SWAPPED_GEOMETRY", TABLE)


def test_a_swapped_pair_is_put_back_and_only_the_geometry_moves(table):
    swapped = _frame({"XX-A": SOUTH, "XX-B": NORTH, "XX-C": OTHER})
    fixed = swap_gb_geometry(swapped, "XX")
    assert fixed.at["XX-A", "geometry"].equals(NORTH)
    assert fixed.at["XX-B", "geometry"].equals(SOUTH)
    assert fixed.at["XX-C", "geometry"].equals(OTHER)
    # The name and the code stay on their row; the input frame is not modified.
    assert fixed.at["XX-A", "shapeName"] == "name of XX-A"
    assert swapped.at["XX-A", "geometry"].equals(SOUTH)
    # Every polygon keeps its place in the frame - the rows trade places around them - so a card
    # drawing the pair as siblings paints them in the same order, byte for byte as before.
    assert all(a.equals(b) for a, b in zip(fixed.geometry, swapped.geometry))
    assert list(fixed.index) == ["XX-B", "XX-A", "XX-C"]


def test_a_country_with_no_entry_is_returned_untouched(table):
    frame = _frame({"YY-A": SOUTH})
    assert swap_gb_geometry(frame, "YY") is frame


def test_a_fixed_dataset_stops_the_read_and_says_so(table):
    with pytest.raises(LookupError, match="has been fixed"):
        swap_gb_geometry(_frame({"XX-A": NORTH, "XX-B": SOUTH}), "XX")


def test_data_that_moved_under_the_entry_stops_the_read(table):
    with pytest.raises(LookupError, match="no longer matches"):
        swap_gb_geometry(_frame({"XX-A": OTHER, "XX-B": NORTH}), "XX")
    with pytest.raises(LookupError, match="not in geoBoundaries"):
        swap_gb_geometry(_frame({"XX-A": SOUTH}), "XX")


def test_half_fixed_stops_the_read(table):
    """One row already on its own point and its partner not: neither a swap nor a fix."""
    with pytest.raises(LookupError, match="already cover their own points"):
        swap_gb_geometry(_frame({"XX-A": NORTH, "XX-B": NORTH}), "XX")


def test_the_table_is_symmetric_and_keyed_on_codes():
    for iso3, entries in GB_SWAPPED_GEOMETRY.items():
        for code, (other, lon, lat) in entries.items():
            assert entries[other][0] == code
            assert code.split("-")[0] == other.split("-")[0]
            assert -180 <= lon <= 180 and -90 <= lat <= 90
    assert set(GB_SWAPPED_GEOMETRY["MLT"]) == {"MT-61", "MT-63"}


def test_maltas_two_councils_are_drawn_where_they_are():
    """On the real file: Xagħra on Gozo, Xgħajra on the main island, as English Wikipedia places them."""
    from src.config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    path = Path(cfg.data_dir) / boundaries.GEOBOUNDARIES_DIR / boundaries.GEOBOUNDARIES_FILE.format(iso3="MLT")
    if not path.exists():
        pytest.skip("geoBoundaries' Malta file is not on disk")
    store = boundaries.BoundaryStore.from_config(cfg, allow_download=False)
    gb = store.admin1_gb("MLT")
    xaghra, xghajra = gb.at["MT-61", "geometry"].centroid, gb.at["MT-63", "geometry"].centroid
    assert xaghra.y > 36.0 and xaghra.x < 14.35       # Gozo
    assert xghajra.y < 35.95 and xghajra.x > 14.5     # the main island, east of Valletta


# --- GADM ground filed under the wrong unit (`boundaries.GADM_MISFILED_GROUND`) ----------------

# Three units on the Bahamas' pattern: H's row holds S's cays, H's own island is a part of N, and
# S holds only its western cays.
S_CAYS = box(0.0, 0.0, 1.0, 1.0)          # S's ground, filed under H
S_WEST = box(-3.0, 0.0, -2.0, 1.0)        # S's own row
N_MAIN = box(10.0, -5.0, 20.0, 5.0)       # N's mainland
H_ISLAND = box(21.0, 0.0, 22.0, 1.0)      # H's island, a part of N
MOVES = {"XX": (("XX.H", "XX.S", "row", 0.5, 0.5), ("XX.N", "XX.H", "part", 21.5, 0.5))}


def _gadm(rows: dict[str, object]) -> gpd.GeoDataFrame:
    codes = list(rows)
    gdf = gpd.GeoDataFrame({"GID_1": codes, "NAME_1": [f"name of {c}" for c in codes]},
                           geometry=list(rows.values()), crs="EPSG:4326")
    return gdf.set_index("GID_1", drop=False)


@pytest.fixture
def moves(monkeypatch):
    monkeypatch.setattr(boundaries, "GADM_MISFILED_GROUND", MOVES)


def _misfiled():
    return _gadm({"XX.H": S_CAYS, "XX.S": S_WEST, "XX.N": MultiPolygon([N_MAIN, H_ISLAND])})


def test_misfiled_ground_goes_to_its_own_unit(moves):
    fixed = refile_gadm_ground(_misfiled(), "XX")
    assert fixed.at["XX.H", "geometry"].equals(H_ISLAND)
    assert fixed.at["XX.S", "geometry"].equals(S_WEST.union(S_CAYS))
    assert fixed.at["XX.N", "geometry"].equals(N_MAIN)
    assert fixed.at["XX.H", "NAME_1"] == "name of XX.H"
    # Nothing is lost or doubled: the country's ground is the same.
    before = _misfiled().geometry.union_all()
    assert fixed.geometry.union_all().symmetric_difference(before).area == 0


def test_a_country_with_no_move_is_returned_untouched(moves):
    frame = _gadm({"YY.A": S_WEST})
    assert refile_gadm_ground(frame, "YY") is frame


def test_a_fixed_gadm_stops_the_read_and_says_so(moves):
    fixed = _gadm({"XX.H": H_ISLAND, "XX.S": S_WEST.union(S_CAYS), "XX.N": N_MAIN})
    with pytest.raises(LookupError, match="has been fixed"):
        refile_gadm_ground(fixed, "XX")


def test_data_that_moved_under_a_move_stops_the_read(moves):
    moved = _gadm({"XX.H": S_CAYS, "XX.S": S_WEST, "XX.N": N_MAIN})      # H's island gone from N
    with pytest.raises(LookupError, match="no longer matches"):
        refile_gadm_ground(moved, "XX")
    with pytest.raises(LookupError, match="has no XX.N"):
        refile_gadm_ground(_gadm({"XX.H": S_CAYS, "XX.S": S_WEST}), "XX")


def test_a_move_that_would_empty_a_unit_stops_the_read(monkeypatch):
    monkeypatch.setattr(boundaries, "GADM_MISFILED_GROUND", {"XX": (("XX.H", "XX.S", "row", 0.5, 0.5),)})
    with pytest.raises(LookupError, match="no ground"):
        refile_gadm_ground(_gadm({"XX.H": S_CAYS, "XX.S": S_WEST}), "XX")


def test_the_moves_are_keyed_on_codes_of_their_own_country():
    for iso3, entries in GADM_MISFILED_GROUND.items():
        for giver, receiver, kind, lon, lat in entries:
            assert giver.startswith(f"{iso3}.") and receiver.startswith(f"{iso3}.") and giver != receiver
            assert kind in ("row", "part", "near")
            assert -180 <= lon <= 180 and -90 <= lat <= 90


def test_the_bahamas_districts_are_drawn_where_they_are():
    """On the real file: Harbour Island is the island off Eleuthera's north-east coast, Spanish Wells
    holds St. George's Cay, North Eleuthera neither - as English Wikipedia places them."""
    from shapely.geometry import Point

    from src.codes import parse_one
    from src.config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    if not (Path(cfg.data_dir) / "gadm41_BHS.gpkg").exists():
        pytest.skip("GADM's Bahamas file is not on disk")
    store = boundaries.BoundaryStore.from_config(cfg, allow_download=False)
    a2 = store.alpha2_to_alpha3()
    shape = {gid: store.record(parse_one(gid, a2)).geometry for gid in ("BS-HI", "BS-NE", "BS-SW")}
    harbour, spanish_wells = Point(-76.633333, 25.5), Point(-76.761111, 25.545833)
    assert shape["BS-HI"].covers(harbour) and not shape["BS-HI"].intersects(spanish_wells.buffer(0.05))
    assert shape["BS-SW"].covers(spanish_wells)
    assert not shape["BS-NE"].covers(harbour) and not shape["BS-NE"].covers(spanish_wells)


# --- geoBoundaries ground filed under the wrong unit, and islands it leaves out ------------------

def test_geoboundaries_misfiled_ground_follows_the_gadm_rule(monkeypatch):
    monkeypatch.setattr(boundaries, "GB_MISFILED_GROUND", {"XX": (("XX-N", "XX-H", "part", 21.5, 0.5),)})
    fixed = boundaries.refile_gb_ground(_frame({"XX-N": MultiPolygon([N_MAIN, H_ISLAND]), "XX-H": S_WEST}), "XX")
    assert fixed.at["XX-N", "geometry"].equals(N_MAIN)
    assert fixed.at["XX-H", "geometry"].equals(S_WEST.union(H_ISLAND))
    with pytest.raises(LookupError, match="geoBoundaries' XX file no longer misfiles"):
        boundaries.refile_gb_ground(_frame({"XX-N": N_MAIN, "XX-H": S_WEST.union(H_ISLAND)}), "XX")


MAINLAND = box(0.0, 0.0, 10.0, 10.0)        # geoBoundaries' unit
OVT_MAINLAND = box(0.0, 0.0, 10.2, 10.0)    # Overture's, a coast's mismatch wider
OVT_ISLAND = box(12.0, 0.0, 13.0, 1.0)      # an island geoBoundaries leaves out


@pytest.fixture
def islands(monkeypatch):
    monkeypatch.setattr(boundaries, "GB_ISLANDS_FROM_OVERTURE", {"XX": {"XX-A": ((12.5, 0.5),)}})
    rows = [MultiPolygon([OVT_MAINLAND, OVT_ISLAND]).wkb]
    monkeypatch.setattr(boundaries, "read_ground_clip_rows", lambda region, overture_dir, table=None: rows)


def test_an_island_is_added_and_the_coasts_mismatch_is_not(islands):
    fixed = boundaries.add_gb_islands(_frame({"XX-A": MAINLAND, "XX-C": OTHER}), "XX", Path("."))
    assert fixed.at["XX-A", "geometry"].symmetric_difference(MAINLAND.union(OVT_ISLAND)).area == 0
    assert fixed.at["XX-C", "geometry"].equals(OTHER)


def test_islands_already_drawn_stop_the_read(islands):
    with pytest.raises(LookupError, match="has been fixed"):
        boundaries.add_gb_islands(_frame({"XX-A": MAINLAND.union(OVT_ISLAND)}), "XX", Path("."))
    # The guard's island drawn by another unit: the data moved under the entry.
    with pytest.raises(LookupError, match="has been fixed"):
        boundaries.add_gb_islands(_frame({"XX-A": MAINLAND, "XX-C": OVT_ISLAND}), "XX", Path("."))


def test_an_island_overture_no_longer_has_stops_the_read(monkeypatch, islands):
    monkeypatch.setattr(boundaries, "read_ground_clip_rows", lambda region, overture_dir, table=None: [OVT_MAINLAND.wkb])
    with pytest.raises(LookupError, match="adds no island"):
        boundaries.add_gb_islands(_frame({"XX-A": MAINLAND}), "XX", Path("."))


def test_perim_and_disko_are_drawn_in_their_own_units():
    """On the real files: Perim in Ta'izz, not Aden; Disko in Qeqertalik - at their GeoNames points."""
    from shapely.geometry import Point

    from src.config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    directory = Path(cfg.data_dir) / boundaries.GEOBOUNDARIES_DIR
    store = boundaries.BoundaryStore.from_config(cfg, allow_download=False)
    if not all((directory / boundaries.GEOBOUNDARIES_FILE.format(iso3=c)).exists() for c in ("YEM", "GRL")):
        pytest.skip("geoBoundaries' Yemen or Greenland file is not on disk")
    if not list(Path(store.overture_dir).glob("**/type=division_area/*.parquet")):
        pytest.skip("no Overture mirror")
    yem, grl = store.admin1_gb("YEM"), store.admin1_gb("GRL")
    perim, disko = Point(43.42013, 12.65692), Point(-53.44012, 69.82586)
    assert [c for c, g in zip(yem.index, yem.geometry) if g.covers(perim)] == ["YE-TA"]
    assert [c for c, g in zip(grl.index, grl.geometry) if g.covers(disko)] == ["GL-QT"]


# --- ground GADM leaves in no unit, added to the unit administering it ---------------------------

ADDED = {"XX.R": (("ne-disputed", "B00"), ((2.5, 0.5),))}
UNIT_R, UNIT_S = box(0, 1, 3, 2), box(0, 2, 3, 3)
TRIANGLE = box(0, 0, 3, 1.1)          # the disputed feature, overlapping XX.R's edge a little
OUTLINE = box(0, 0, 3, 3)             # the country card's own outline


def test_ground_in_no_unit_goes_to_its_receiver(monkeypatch):
    monkeypatch.setattr(boundaries, "GADM_GROUND_ADDED", ADDED)
    fixed = boundaries.add_gadm_ground(_gadm({"XX.R": UNIT_R, "XX.S": UNIT_S}), {"XX.R": TRIANGLE}, OUTLINE, "XX")
    assert abs(fixed.at["XX.R", "geometry"].area - box(0, 0, 3, 2).area) < 1e-9
    assert fixed.at["XX.S", "geometry"].equals(UNIT_S)


def test_ground_gadm_has_drawn_stops_the_read(monkeypatch):
    monkeypatch.setattr(boundaries, "GADM_GROUND_ADDED", ADDED)
    with pytest.raises(LookupError, match="already lies in a GADM unit"):
        boundaries.add_gadm_ground(_gadm({"XX.R": box(0, 0, 3, 2), "XX.S": UNIT_S}), {"XX.R": TRIANGLE}, OUTLINE, "XX")


def test_ground_that_moved_under_the_entry_stops_the_read(monkeypatch):
    monkeypatch.setattr(boundaries, "GADM_GROUND_ADDED", {"XX.R": (("ne-disputed", "B00"), ((2.5, 2.5),))})
    with pytest.raises(LookupError, match="already lies in a GADM unit"):
        boundaries.add_gadm_ground(_gadm({"XX.R": UNIT_R, "XX.S": UNIT_S}), {"XX.R": TRIANGLE}, OUTLINE, "XX")
    monkeypatch.setattr(boundaries, "GADM_GROUND_ADDED", {"XX.R": (("ne-disputed", "B00"), ((5.0, 0.5),))})
    with pytest.raises(LookupError, match="not in the ground added"):
        boundaries.add_gadm_ground(_gadm({"XX.R": UNIT_R, "XX.S": UNIT_S}), {"XX.R": TRIANGLE}, OUTLINE, "XX")


def test_the_additions_are_keyed_on_gids_and_feature_keys():
    for receiver, ((dataset, key), points) in boundaries.GADM_GROUND_ADDED.items():
        assert boundaries.gadm_gid_level(receiver) == 1 and dataset == "ne-disputed"
        assert key[0] == "B" and key[1:].isdigit() and points


def test_halaib_is_drawn_in_red_sea_governorate():
    """On the real files (ruled 2026-11-12 by Jens Nordmark (@nordmarj)): Hala'ib, GeoNames 374290, in EG-BA and in no
    other Egyptian unit; the triangle Natural Earth's B93 draws within Egypt's outline wholly Egyptian ground."""
    from shapely.geometry import Point

    from src.codes import parse_one
    from src.config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    if not (Path(cfg.data_dir) / "gadm41_EGY.gpkg").exists():
        pytest.skip("GADM's Egypt file is not on disk")
    store = boundaries.BoundaryStore.from_config(cfg, allow_download=False)
    frame = store.adm1_cards("EGY")
    halaib = Point(36.64679, 22.22273)
    assert [c for c, g in zip(frame.index, frame.geometry) if g.covers(halaib)] == ["EG-BA"]
    red_sea = store.record(parse_one("EG-BA", store.alpha2_to_alpha3())).geometry
    triangle = store._added_ground("EGY.2_1", ("ne-disputed", "B93")).intersection(store.country_geometry("EGY"))
    assert triangle.difference(red_sea).area < 1e-6 * triangle.area
