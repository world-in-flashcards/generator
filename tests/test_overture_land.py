"""An atoll country's Overture units drawn as their region's whole area cut to Overture's base land
(`subdivision_overture_land.tsv`).

Ruled 2026-10-19 by Jens Nordmark (@nordmarj) for the Maldives and the Marshall Islands: geoBoundaries drew
six Maldivian atolls as their sea areas and eight as islets leaving out the seat, and MH-KIL at Bikini
without Kili; Overture's land rows hold the right islands under the same ISO codes but coarse. Each listed
unit is its region's every `division_area` row - land and maritime - cut to Overture's `base` land.
**Polygons only** (the cut also returns points and lines where two regions touch on the land, MV-26
against Malé), and **no fallback** when the base land mirror is absent or half-pulled.
"""

from dataclasses import dataclass, field
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box

from src import boundaries, datastamp, overture
from src.boundaries import BoundaryStore
from src.codes import Level, RegionCode
from src import datasets

TABLE = datasets.resolve("assets/notes/subdivision_overture_land.tsv")
RULED = "ruled 2026-10-19 by Jens Nordmark (@nordmarj)"
LAND = datasets.path("overture") / overture.prefix(overture.RELEASE, "base", "land")
AREAS = datasets.path("overture") / overture.prefix(overture.RELEASE, "divisions", "division_area")
needs_mirror = pytest.mark.skipif(not (any(LAND.glob("*.parquet")) and any(AREAS.glob("*.parquet"))),
                                  reason="Overture's base land or divisions not mirrored")


# --- the table ---------------------------------------------------------------------------------------


def test_the_committed_table_lists_the_two_ruled_countries():
    rows = boundaries.load_subdivision_overture_land(TABLE)
    assert set(rows) == {"MDV", "MHL"}
    assert all(row["ruled"] == RULED for row in rows.values())


def test_the_listed_countries_are_drawn_from_overture():
    from src.config import load_subdivision_sources

    _, sources = load_subdivision_sources(Path("subdivision_sources.toml"))
    for iso3 in boundaries.load_subdivision_overture_land(TABLE):
        assert sources.get(iso3) == "ovt", f"{iso3} is listed but not drawn from Overture"


def test_a_row_needs_its_ruling(tmp_path):
    path = tmp_path / "t.tsv"
    path.write_text("country\treason\truled\nMDV\tboxes\tby somebody\n", encoding="utf-8")
    with pytest.raises(ValueError, match="needs the ruling"):
        boundaries.load_subdivision_overture_land(path)
    assert boundaries.load_subdivision_overture_land(tmp_path / "absent.tsv") == {}


# --- the cut -----------------------------------------------------------------------------------------


def test_the_cut_keeps_polygons_only():
    # A's area meets the land along x=2, where B's area begins: the cut alone is a polygon and a line.
    areas = {"A": [box(0, 0, 2, 2)], "B": [box(2, 0, 4, 2)]}
    land = [box(0.5, 0.5, 1.5, 1.5), box(2, 0.5, 3, 1.5), box(1.5, 1.5, 2.5, 2.5)]
    cut = boundaries.overture_land_cut(areas, land)
    for code, geometry in cut.items():
        assert isinstance(geometry, (Polygon, MultiPolygon)), code
    assert cut["A"].area == pytest.approx(1.0 + 0.25)
    assert cut["B"].area == pytest.approx(1.0 + 0.25)


def test_the_cut_of_a_touching_line_drops_the_line():
    areas = {"A": [box(0, 0, 2, 2)]}
    land = [box(0.5, 0.5, 1.5, 1.5), box(2, 0.5, 3, 1.5)]       # the second touches A along a line only
    raw = boundaries.make_valid(areas["A"][0].intersection(boundaries.union_all(land)))
    assert raw.geom_type == "GeometryCollection"
    assert any(isinstance(p, LineString) for p in raw.geoms)
    cut = boundaries.overture_land_cut(areas, land)
    assert cut["A"].geom_type == "Polygon" and cut["A"].area == pytest.approx(1.0)


def test_a_unit_the_cut_leaves_no_land_is_refused():
    with pytest.raises(LookupError, match="no ground in B"):
        boundaries.overture_land_cut({"A": [box(0, 0, 1, 1)], "B": [box(5, 5, 6, 6)]}, [box(0, 0, 1, 1)])


# --- no fallback ---------------------------------------------------------------------------------------


def _listed_store(tmp_path):
    return BoundaryStore(tmp_path / "boundaries", allow_download=False, subdivision_sources={"MDV": "ovt"},
                         subdivision_overture_land={"MDV": {"country": "MDV", "reason": "r", "ruled": RULED}})


def test_an_absent_base_land_mirror_stops_a_listed_country(tmp_path):
    with pytest.raises(FileNotFoundError, match="land"):
        _listed_store(tmp_path).admin1_ovt("MDV")


def test_a_half_pulled_base_land_mirror_stops_a_listed_country(tmp_path):
    where = boundaries.overture_base_dir(tmp_path / "overture", "land")
    where.mkdir(parents=True)
    (where / "part-0.parquet").write_bytes(b"")
    (where / "part-1.parquet.part").write_bytes(b"")
    with pytest.raises(RuntimeError, match="still downloading"):
        _listed_store(tmp_path).admin1_ovt("MDV")


# --- the cache key: the listed country's subdivision cards move, nothing else ----------------------------


@dataclass
class StampStore:
    data_dir: Path
    subdivision_overture_land: dict = field(default_factory=dict)
    eez_path: Path | None = None
    no_subdivisions: set = field(default_factory=set)
    gadm_adm1_stale: set = field(default_factory=set)

    def subdivision_source(self, iso3):
        return "ovt"

    def countries(self):
        return gpd.GeoDataFrame({"iso3": ["AAA", "BBB"]}, geometry=[box(0, 0, 1, 1), box(2, 0, 3, 1)],
                                crs="EPSG:4326")

    def alpha3_to_alpha2(self):
        return {"AAA": "AA", "BBB": "BB"}


def _keys(tmp_path, rows):
    store = StampStore(tmp_path, subdivision_overture_land=rows)
    stamp = datastamp.DatasetStamp(world="w", _store=store, _cfg=None)
    codes = [RegionCode("AAA", Level.COUNTRY, "AAA"), RegionCode("AA-1", Level.ADM1, "AAA"),
             RegionCode("BB-1", Level.ADM1, "BBB")]
    return {c.value: stamp.key(c) for c in codes}


def test_only_the_listed_countrys_subdivision_cards_change_key(tmp_path):
    row = {"country": "AAA", "reason": "boxes", "ruled": RULED}
    before = _keys(tmp_path, {})
    after = _keys(tmp_path, {"AAA": row})
    assert after["AA-1"] != before["AA-1"]
    assert after["AAA"] == before["AAA"]
    assert after["BB-1"] == before["BB-1"]


# --- the two countries, on the mirror --------------------------------------------------------------------

# code -> the GeoNames 2026-10-18 populated places (by id) or page points that must lie in the unit drawn:
# independent of Overture. Measured 2026-10-19.
GUARDS = {
    "MV-00": [(3.75713, 72.96893)], "MV-01": [(-0.6, 73.08333)], "MV-02": [(4.262778, 72.991389)],
    "MV-03": [(5.44438, 73.36571)], "MV-04": [(3.47182, 73.54699)], "MV-05": [(1.83243, 73.50257)],
    "MV-07": [(6.88744, 73.11402)], "MV-08": [(2.18772, 73.09556)], "MV-12": [(2.92167, 73.58111)],
    "MV-13": [(5.66812, 73.03017)], "MV-14": [(3.05667, 72.89)], "MV-17": [(2.67075, 72.89437)],
    "MV-20": [(5.10327, 73.07078)], "MV-23": [(6.62207, 73.06998)], "MV-24": [(6.15091, 73.29013)],
    "MV-25": [(5.76687, 73.4136)], "MV-26": [(4.37421, 73.65269)], "MV-27": [(0.75906, 73.43296)],
    "MV-28": [(0.5306, 72.99969)], "MV-29": [(-0.29878, 73.42403)], "MV-MLE": [(4.17521, 73.50916)],
    "MH-ALK": [(10.21972, 169.97967)], "MH-ALL": [(7.43896, 168.54954)],
    "MH-ARN": [(6.98333, 171.7), (7.06691, 171.55413)], "MH-AUR": [(8.1499, 171.16869)],
    "MH-EBO": [(4.58199, 168.69636)], "MH-ENI": [(11.34735, 162.33733)], "MH-JAB": [(7.75003, 168.97513)],
    "MH-JAL": [(5.92098, 169.64335)], "MH-KIL": [(5.64387, 169.12109), (11.63198, 165.54646)],
    "MH-KWA": [(8.77479, 167.73919)], "MH-LAE": [(8.92217, 166.26344)], "MH-LIB": [(8.31221, 167.37662)],
    "MH-LIK": [(9.82511, 169.31065)], "MH-MAJ": [(7.08971, 171.38027)], "MH-MAL": [(8.70576, 171.2275)],
    "MH-MEJ": [(10.27531, 170.86461)], "MH-MIL": [(6.0815, 171.73502)], "MH-NMK": [(5.59944, 168.10282)],
    "MH-NMU": [(8.19127, 167.97898), (7.76007, 168.23072)], "MH-RON": [(11.16351, 166.89408)],
    "MH-UJA": [(8.93218, 165.76416)], "MH-UTI": [(11.22778, 169.84739)], "MH-WTH": [(10.16575, 166.01022)],
    "MH-WTJ": [(9.45429, 170.23674)],
}
# A GeoNames point is the place, not its shore: 300 m covers a seat on a 100 m islet.
GUARD_REACH_DEG = 0.003


@pytest.fixture(scope="module")
def frames():
    from src.config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    store = BoundaryStore.from_config(cfg, allow_download=False)
    return {iso3: store.admin1_ovt(iso3) for iso3 in ("MDV", "MHL")}


@needs_mirror
def test_every_unit_is_polygons_and_holds_its_guards(frames):
    for iso3, frame in frames.items():
        for code, geometry in zip(frame.index, frame.geometry):
            assert isinstance(geometry, (Polygon, MultiPolygon)), f"{code} is a {geometry.geom_type}"
            for lat, lon in GUARDS[code]:
                assert geometry.distance(Point(lon, lat)) <= GUARD_REACH_DEG, f"{code} leaves out {lat},{lon}"


@needs_mirror
def test_the_card_sets_are_the_ruled_ones(frames):
    assert sorted(frames["MDV"].index) == sorted(c for c in GUARDS if c.startswith("MV-"))
    assert sorted(frames["MHL"].index) == sorted(c for c in GUARDS if c.startswith("MH-"))


@needs_mirror
def test_mv26_is_polygonal_against_male(frames):
    kaafu = frames["MDV"].loc["MV-26"].geometry
    assert kaafu.geom_type in ("Polygon", "MultiPolygon")
    assert kaafu.intersection(frames["MDV"].loc["MV-MLE"].geometry).area == pytest.approx(0.0, abs=1e-12)


@needs_mirror
def test_the_licence_trail_names_the_base_land():
    from src.config import RunConfig

    store = BoundaryStore.from_config(RunConfig.load(Path("config.toml")), allow_download=False)
    record = store.record(RegionCode("MH-KIL", Level.ADM1, "MHL"))
    assert record.sources == [boundaries.OVERTURE_ATTRIBUTION, boundaries.OVERTURE_LAND_ATTRIBUTION]


@needs_mirror
def test_no_unit_is_a_sea_area(frames):
    # geoBoundaries' boxes and sea polygons were 1,100-7,521 km2; the largest atoll's land is 36 km2.
    from pyproj import Geod

    geod = Geod(ellps="WGS84")
    for iso3, frame in frames.items():
        for code, geometry in zip(frame.index, frame.geometry):
            assert abs(geod.geometry_area_perimeter(geometry)[0]) / 1e6 < 60, code
