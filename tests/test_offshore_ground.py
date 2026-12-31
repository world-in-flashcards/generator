"""GADM's offshore ground filed under the wrong unit (repairs ruled 2026-11-18 by Jens Nordmark (@nordmarj)):
the "near" kind of `boundaries.GADM_MISFILED_GROUND`, the box moves of `GADM_MISFILED_PARTS` and the ground
`GADM_GROUND_DROPPED` leaves out. Each repair is keyed on the defective GIDs, guarded by points from
an independent source, and raises once GADM no longer holds the defect."""
from __future__ import annotations

import re
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import MultiPolygon, Point, box

from src import boundaries
from src.boundaries import refile_gadm_ground

WEST = box(-3.0, 0.0, -2.0, 1.0)
MAIN = box(10.0, -5.0, 20.0, 5.0)
CAYS = box(0.0, 0.0, 1.0, 1.0)


def _gadm(rows: dict[str, object]) -> gpd.GeoDataFrame:
    codes = list(rows)
    gdf = gpd.GeoDataFrame({"GID_1": codes, "NAME_1": [f"name of {c}" for c in codes]},
                           geometry=list(rows.values()), crs="EPSG:4326")
    return gdf.set_index("GID_1", drop=False)


REAL_PARTS = dict(boundaries.GADM_MISFILED_PARTS)
REAL_DROPPED = dict(boundaries.GADM_GROUND_DROPPED)
# The tests that read the real files keep the real tables.
REAL_FILES = ("test_the_offshore_ground_is_drawn_where_it_is",
              "test_islands_and_outlines_gadm_files_under_a_neighbour_are_on_their_own_unit")


@pytest.fixture(autouse=True)
def empty_tables(request, monkeypatch):
    if request.node.name in REAL_FILES:
        return
    monkeypatch.setattr(boundaries, "GADM_MISFILED_GROUND", {})
    monkeypatch.setattr(boundaries, "GADM_MISFILED_PARTS", {})
    monkeypatch.setattr(boundaries, "GADM_GROUND_DROPPED", {})


def test_a_near_move_takes_the_givers_part_within_reach_of_the_point(monkeypatch):
    """GADM's coarse islets cover none of the points that name them: "near" takes the part within
    `GADM_MISFILED_NEAR_M` of the point (Jersey's Ecrehous, 10 m and 50 m off)."""
    islet = box(0.0, 0.0, 0.001, 0.001)                  # about 110 m across
    frame = _gadm({"XX.A": MultiPolygon([WEST, islet]), "XX.B": MAIN})
    monkeypatch.setattr(boundaries, "GADM_MISFILED_GROUND", {"XX": (("XX.A", "XX.B", "near", 0.0015, 0.0005),)})
    fixed = refile_gadm_ground(frame, "XX")
    assert fixed.at["XX.A", "geometry"].equals(WEST)
    assert fixed.at["XX.B", "geometry"].covers(islet)
    monkeypatch.setattr(boundaries, "GADM_MISFILED_GROUND", {"XX": (("XX.A", "XX.B", "near", 0.01, 0.0005),)})
    with pytest.raises(LookupError):                     # about 1 km off: beyond the reach
        refile_gadm_ground(frame, "XX")


PARTS = {"XX": (("XX.A", "XX.B", (0.0, 0.0, 5.0, 5.0), ((0.5, 0.5),), ((-2.5, 0.5),)),)}


def test_a_box_moves_every_giver_part_whose_point_lies_in_it(monkeypatch):
    monkeypatch.setattr(boundaries, "GADM_MISFILED_PARTS", PARTS)
    second = box(3.0, 3.0, 4.0, 4.0)
    before = _gadm({"XX.A": MultiPolygon([WEST, CAYS, second]), "XX.B": MAIN})
    fixed = refile_gadm_ground(before, "XX")
    assert fixed.at["XX.A", "geometry"].equals(WEST)
    assert fixed.at["XX.B", "geometry"].covers(CAYS) and fixed.at["XX.B", "geometry"].covers(second)
    assert fixed.geometry.union_all().symmetric_difference(before.geometry.union_all()).area == 0


def test_a_box_with_nothing_to_move_or_a_guard_astray_stops_the_read(monkeypatch):
    monkeypatch.setattr(boundaries, "GADM_MISFILED_PARTS", PARTS)
    with pytest.raises(LookupError, match="has been fixed"):
        refile_gadm_ground(_gadm({"XX.A": WEST, "XX.B": MAIN.union(CAYS)}), "XX")
    with pytest.raises(LookupError, match="the box keeps"):    # the kept guard's island is gone
        refile_gadm_ground(_gadm({"XX.A": MultiPolygon([box(-0.5, 0.0, -0.1, 1.0), CAYS]), "XX.B": MAIN}), "XX")


def test_dropped_ground_leaves_the_unit_with_its_parts_within_reach(monkeypatch):
    home, far = box(0.0, 0.0, 0.01, 0.01), box(1.0, 0.0, 1.01, 0.01)    # the far part about 110 km east
    monkeypatch.setattr(boundaries, "GADM_GROUND_DROPPED", {"XX.A": ((0.0, 0.0), 30_000.0, ((1.005, 0.005),))})
    fixed = refile_gadm_ground(_gadm({"XX.A": MultiPolygon([home, far])}), "XX")
    assert fixed.at["XX.A", "geometry"].equals(home)
    with pytest.raises(LookupError, match="has been fixed"):
        refile_gadm_ground(_gadm({"XX.A": home}), "XX")


def test_the_tables_are_keyed_on_codes_of_their_own_country():
    for iso3, entries in REAL_PARTS.items():
        for giver, receiver, bbox, moved, _kept in entries:
            assert giver.startswith(f"{iso3}.") and receiver.startswith(f"{iso3}.") and giver != receiver
            assert bbox[0] < bbox[2] and bbox[1] < bbox[3] and moved
    for gid, (_point, reach_m, dropped) in REAL_DROPPED.items():
        assert re.fullmatch(r"[A-Z]{3}\.\d+_1", gid) and reach_m > 0 and dropped
    for gid, guards in boundaries.GADM_GROUND_MOVED_GUARDS.items():
        assert gid in boundaries.GADM_GROUND_MOVED and guards


def test_the_offshore_ground_is_drawn_where_it_is():
    """On the real files: each repaired unit holds its own guard places and none of its neighbours'."""
    from src.codes import parse_one
    from src.config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    if not all((Path(cfg.data_dir) / f"gadm41_{iso3}.gpkg").exists()
               for iso3 in ("JEY", "JPN", "MTQ", "PYF", "UMI", "BLZ", "HRV", "KWT")):
        pytest.skip("GADM's files are not on disk")
    store = boundaries.BoundaryStore.from_config(cfg, allow_download=False)
    a2 = store.alpha2_to_alpha3()

    def shape(code):
        return store.record(parse_one(code, a2)).geometry

    assert not shape("JEY.5_1").intersects(Point(-2.12528, 49.17611).buffer(0.002))     # Elizabeth Castle
    assert shape("JP-01").covers(Point(139.35861, 41.51183))                            # Oshima-Oshima
    assert shape("JP-02").bounds[0] > 139.8
    assert shape("MTQ.2_1").covers(Point(-60.92138, 14.46848))                          # Sainte-Luce
    assert shape("PYF.1_1").bounds[2] < -143.0                                          # no Gambier
    assert shape("UM-71").bounds[0] > -177.5 and shape("UM-71").bounds[2] < -177.2      # Midway alone
    assert shape("BZ-BZ").covers(Point(-87.9659, 17.91598))                             # San Pedro
    assert shape("HR-01").covers(Point(16.07556, 45.7125))                              # Velika Gorica
    assert shape("KW-KU").covers(Point(48.33472, 29.44056))                             # Failaka


def test_islands_and_outlines_gadm_files_under_a_neighbour_are_on_their_own_unit():
    """On the real files: each place lies in its own unit and in no other of its country's."""
    from src.config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    countries = ("ARE", "BLZ", "CPV", "MMR", "NCL", "PNG", "SLB", "TON")
    if not all((Path(cfg.data_dir) / f"gadm41_{iso3}.gpkg").exists() for iso3 in countries):
        pytest.skip("GADM's files are not on disk")
    store = boundaries.BoundaryStore.from_config(cfg, allow_download=False)

    def units(iso3, lon, lat):
        return [gid for gid, shape in store.adm1(iso3).geometry.items() if shape.covers(Point(lon, lat))]

    assert units("TON", -175.63656, -15.60156) == ["TON.3_1"]        # Niuafo'ou
    assert units("ARE", 54.2181, 25.23305) == ["ARE.6_1"]            # Sir Abu Nu'ayr
    assert units("BLZ", -88.36013, 16.5104) == ["BLZ.5_1"]           # Placencia Caye, Stann Creek
    assert units("CPV", -23.50737, 14.90765) == ["CPV.7_1"]          # Ilhéu de Santa Maria, Praia
    assert units("PNG", 159.45926, -4.60727) == ["PNG.1_1"]          # Nukumanu Atoll
    assert store.adm1("SLB").geometry["SLB.7_1"].bounds[3] < -5.0    # Ontong Java, and nothing north of it
    assert units("SLB", 159.70055, -5.47555) == ["SLB.7_1"]
    for lon, lat in ((168.9529, -22.5956), (171.35557, -22.34335), (172.08577, -22.39562)):
        assert units("NCL", lon, lat) == []                          # Walpole, Matthew and Hunter
    for lon, lat in ((96.12972, 19.745), (96.20742, 19.7381), (96.10998, 19.63606)):
        assert units("MMR", lon, lat) == ["MMR.10_1"]                # Naypyidaw, Pyinmana, Lewe
    assert units("CPV", -24.29343, 14.89054) == ["CPV.13_1"]         # Cova Figueira
