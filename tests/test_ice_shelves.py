"""Antarctica's ice shelves drawn as land, its cards' orientation pinned, and the full-circle box
(ruled 2026-10-13 by Jens Nordmark (@nordmarj); `src/iceshelf.py`, `render.SHELF_TINT`).

Four things are held here. **The join**: the shelves become part of Antarctica's row, the Ross Ice
Shelf re-cut at 180 degrees, the hairline gaps closed, deterministically. **The orientation**: a frame
centred near a pole is drawn on the pole with a pinned meridian up, so Antarctica's cards keep the
turn they had (the Antarctic Peninsula upper left) whatever the shelves do to the centroid. **The
arc test**: a box spanning every longitude holds every longitude, so Antarctica's mainland is not
dropped from canvases far from 180 degrees. **The keys**: the world component every map
carries hashes the countries layer as published, so only the cards `ice_shelf_cards.tsv` lists move.

The data tests read the real Natural Earth layers and skip where they are not downloaded.
"""

from __future__ import annotations

import math
from pathlib import Path
from types import SimpleNamespace

import geopandas as gpd
import pandas as pd
import pytest
import shapely
from shapely.geometry import Point, Polygon, box

from src import datastamp, iceshelf
from wif_map import render
from src.boundaries import ANTARCTIC_SECTORS, ANTARCTICA, NE_ICE_SHELVES, BoundaryStore
from src.codes import parse_one
from src import datasets

DATA = datasets.path("boundaries")
needs_data = pytest.mark.skipif(
    not ((DATA / "ne_10m_admin_0_countries").exists() and (DATA / NE_ICE_SHELVES).exists()
         and (DATA / "ne_10m_admin_0_antarctic_claims").exists()),
    reason="Natural Earth's countries, ice shelves and Antarctic claims layers not downloaded")


def _km2(geometry) -> float:
    """Geodesic area on WGS84 (EPSG:3031 is a stereographic, not an equal-area, projection)."""
    from pyproj import Geod

    return abs(Geod(ellps="WGS84").geometry_area_perimeter(geometry)[0]) / 1e6


# --- the full-circle box ---------------------------------------------------------------------------


def _bounds(*boxes):
    return pd.DataFrame(boxes, columns=["minx", "miny", "maxx", "maxy"])


def test_a_box_spanning_every_longitude_holds_every_longitude():
    # Antarctica's mainland: the whole circle, south of 63 S. From South Georgia's longitude the
    # nearest point is due south, 8 degrees of latitude away - not on the antimeridian, 150 degrees off.
    d = render._bbox_distance_km(_bounds((-180.0, -90.0, 180.0, -63.0)), -36.0, -55.0)[0]
    assert d == pytest.approx(8 * math.pi / 180 * render.EARTH_RADIUS_KM, rel=1e-9)
    for lon in (-170.0, -90.0, 0.0, 45.0, 120.0, 179.0):
        d = render._bbox_distance_km(_bounds((-180.0, -90.0, 180.0, -63.0)), lon, -55.0)[0]
        assert d == pytest.approx(8 * math.pi / 180 * render.EARTH_RADIUS_KM, rel=1e-9), lon


def test_every_other_box_is_measured_as_before():
    # A box short of the whole circle still wraps the short way round (Fiji beside its neighbours).
    lon, lat = 178.0, -18.0
    d = render._bbox_distance_km(_bounds((-179.9, -20.0, -178.0, -16.0), (10.0, 0.0, 20.0, 10.0)), lon, lat)
    assert d[0] == pytest.approx(math.radians(2.1) * math.cos(math.radians(18)) * render.EARTH_RADIUS_KM, rel=0.01)
    assert d[1] > 15_000


def test_within_arc_keeps_a_full_circle_part_far_from_180():
    world = gpd.GeoDataFrame({"iso3": ["ATA"]}, geometry=[box(-180.0, -90.0, 180.0, -63.0)], crs="EPSG:4326",
                             index=["ATA"])
    assert list(render.within_arc(world, -36.0, -55.0, 1500.0).index) == ["ATA"]
    assert render.within_arc(world, -36.0, -40.0, 1500.0).empty


# --- the polar orientation -----------------------------------------------------------------------------


def test_a_centre_near_a_pole_is_drawn_on_the_pole_with_the_pinned_meridian_up():
    edge = 90.0 - render.POLAR_FRAME_DEG
    assert render.centred_on(-57.4, -87.9) == render.laea(render.POLAR_UP_LON[-90.0], -90.0)
    assert render.centred_on(150.0, -edge - 0.01) == render.laea(render.POLAR_UP_LON[-90.0], -90.0)
    assert render.centred_on(10.0, edge + 0.01) == render.laea(render.POLAR_UP_LON[90.0], 90.0)
    assert render.is_polar(render.centred_on(-20.2, -89.0))


def test_every_other_centre_is_drawn_exactly_as_before():
    for lon, lat in ((-36.8, -54.4), (15.0, 78.9), (174.0, -41.0), (0.0, 0.0), (-120.0, -78.8)):
        assert render.centred_on(lon, lat) == render.laea(lon, lat)
        assert not render.is_polar(render.centred_on(lon, lat))
    shape = box(20.0, 60.0, 30.0, 70.0)
    assert render.projection_for(shape) == render.laea(*render.spherical_centroid(shape))


def test_a_polar_frame_is_never_recentred():
    crs = render.laea(render.POLAR_UP_LON[-90.0], -90.0)
    extent = (-1000.0, 500.0, 3000.0, 2500.0)
    assert render.recentre(extent, crs) == (crs, extent)


def test_a_canvas_centred_in_the_polar_cap_moves_into_the_polar_projection():
    # Centred 2 degrees from the pole in an ordinary projection: re-centring takes it to the pole's.
    crs = render.laea(100.0, -86.0)
    extent = (-1_000_000.0, -800_000.0, 1_000_000.0, 800_000.0)
    moved, moved_extent = render.recentre(extent, crs)
    assert moved == render.laea(render.POLAR_UP_LON[-90.0], -90.0)
    assert moved_extent[2] - moved_extent[0] == pytest.approx(2_000_000.0)
    assert moved_extent[3] - moved_extent[1] == pytest.approx(1_600_000.0)
    # Centred on the same point as before, now 2 degrees from the polar projection's origin.
    middle = Point((moved_extent[0] + moved_extent[2]) / 2, (moved_extent[1] + moved_extent[3]) / 2)
    back = gpd.GeoSeries([middle], crs=moved).to_crs("EPSG:4326").iloc[0]
    assert (back.x, back.y) == pytest.approx((100.0, -86.0), abs=1e-6)


def _locator_canvas(shape):
    """`engine.Card.locator_canvas` on a stand-in card: the region and its stored geodesic area."""
    import numpy as np

    from src import engine, prepared

    layer = SimpleNamespace(area_m2=np.asarray([prepared.geodesic_area(shape)]))
    card = SimpleNamespace(spec=render.DEFAULT_SPEC, card={"geometry": shape},
                           _layer_of_target=lambda: (layer, 0, "own"))
    return engine.Card.locator_canvas(card)


def test_the_polar_locator_is_centred_on_the_region():
    shape = box(-60.0, -89.0, 60.0, -80.0)
    crs, extent, (cx, cy), (lon, lat, _km) = _locator_canvas(shape)
    assert render.is_polar(crs)
    at = gpd.GeoSeries([Point(lon, lat)], crs="EPSG:4326").to_crs(crs).iloc[0]
    assert (cx, cy) == pytest.approx((at.x, at.y))
    assert ((extent[0] + extent[2]) / 2, (extent[1] + extent[3]) / 2) == pytest.approx((cx, cy))
    # An ordinary locator is centred on the projection's origin.
    crs, extent, centre, _ = _locator_canvas(box(20.0, 60.0, 30.0, 70.0))
    assert centre == (0.0, 0.0) and extent[0] == -extent[2]


# --- the join ------------------------------------------------------------------------------------------


def test_a_hairline_gap_between_shelf_and_land_is_closed():
    land = box(0.0, -80.0, 10.0, -70.0)
    # A shelf meeting the coast at its two ends and standing 0.002 degrees off it between them: a hole
    # between the two in the union, the hairline the layers leave.
    shelf = Polygon([(10.0, -78.0), (14.0, -78.0), (14.0, -72.0), (10.0, -72.0), (10.0, -72.5),
                     (10.002, -72.5), (10.002, -77.5), (10.0, -77.5)])
    joined = iceshelf.join_shelves(land, [shelf])
    assert joined.holes_before == 1 and joined.holes_after == 0
    assert joined.land.geom_type == "Polygon"
    assert joined.land.contains(Point(10.001, -75.0))
    assert joined.shelves.intersection(land).area < 1e-12
    # Nothing added but the hairline itself, 0.002 x 5 degrees.
    assert joined.land.difference(shapely.union(land, shelf)).area == pytest.approx(0.01)


def test_a_shelf_cut_at_180_is_recut_so_both_halves_share_their_meridian_vertices():
    west = Polygon([(-180.0, -85.0), (-170.0, -85.0), (-170.0, -78.0), (-180.0, -78.0)])
    # The eastern half's cut stops 0.004 degrees short and carries a vertex the western one lacks.
    east = Polygon([(170.0, -85.0), (179.996, -85.0), (179.996, -81.3), (179.996, -78.0), (170.0, -78.0)])
    out, n = iceshelf.recut_at_meridian(shapely.MultiPolygon([west, east]))
    assert n == 2
    parts = list(shapely.get_parts(out))
    on = [sorted({round(y, 9) for x, y in p.exterior.coords if abs(abs(x) - 180.0) < 1e-12}) for p in parts]
    assert len(parts) == 2 and on[0] == on[1]


def test_the_join_does_not_depend_on_the_order_the_shelves_are_read_in():
    land = box(0.0, -80.0, 10.0, -70.0)
    east, west = box(10.001, -78.0, 14.0, -72.0), box(-6.0, -79.0, -0.001, -74.0)
    a = iceshelf.join_shelves(land, [east, west])
    b = iceshelf.join_shelves(land, (s for s in (west, east)))
    assert shapely.to_wkb(a.land) == shapely.to_wkb(b.land)          # vertex for vertex, so the key is stable
    assert shapely.to_wkb(a.shelves) == shapely.to_wkb(b.shelves)
    assert a.shelves.area == pytest.approx(east.area + west.area, rel=1e-3)


# --- the real data -------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def store():
    return BoundaryStore(DATA, allow_download=False)


@needs_data
def test_antarctica_is_its_land_and_its_shelves(store):
    published = store.countries_as_published().loc[ANTARCTICA].geometry
    land = store.countries().loc[ANTARCTICA].geometry
    shelves = store.ice_shelves()
    # 12.36 M km2 to the grounding line, 1.57 M km2 of shelves; together the usual 14 million.
    assert 12_300_000 < _km2(published) < 12_420_000
    assert 1_520_000 < _km2(shelves) < 1_620_000
    assert 13_850_000 < _km2(land) < 14_000_000
    assert sum(len(p.interiors) for p in shapely.get_parts(land)) == 0
    assert store.ice_shelf_join.recut_pieces == 2
    assert store.record(parse_one(ANTARCTICA)).geometry.equals(land)
    # The rest of the world is Natural Earth's as published.
    rest = store.countries().drop(index=ANTARCTICA)
    assert rest.geometry.geom_equals(store.countries_as_published().drop(index=ANTARCTICA).geometry).all()


@needs_data
def test_the_british_claim_gains_its_shelves(store):
    # 1,136,743 km2 of grounded land and 605,681 km2 of shelf: within 2% of the 1,709,400 km2 published.
    area = _km2(store.record(parse_one("XQB")).geometry)
    assert 1_709_400 * 0.98 < area < 1_709_400 * 1.03


@needs_data
def test_antarctica_s_cards_keep_today_s_orientation(store):
    """Every card framed on Antarctica was drawn centred on 86.002392 S 11.306427 E before the shelves
    (the renders of 2026-10-03): the Antarctic Peninsula's tip lies in the same direction from the pole
    on the polar frame as it did there, upper left."""
    frame = render.primary_frame(store.countries().loc[ANTARCTICA].geometry)
    crs = render.projection_for(frame)
    assert crs == render.laea(11.306427, -90.0)
    today = render.laea(11.306427, -86.002392)
    tip, pole = Point(-57.0, -63.3), Point(0.0, -90.0)

    def bearing(projection):
        a, b = gpd.GeoSeries([pole, tip], crs="EPSG:4326").to_crs(projection)
        return math.degrees(math.atan2(b.y - a.y, b.x - a.x))

    assert abs(bearing(crs) - bearing(today)) < 3.0
    assert 90.0 < bearing(crs) < 180.0      # upper left


# --- the keys -------------------------------------------------------------------------------------------


@needs_data
def test_the_shelves_move_only_the_listed_cards_keys(store, monkeypatch):
    cfg = SimpleNamespace(eez_path=None)
    plain = BoundaryStore(DATA, allow_download=False)
    monkeypatch.setattr(plain, "_with_ice_shelves", lambda frame: frame)
    assert not plain.countries().loc[ANTARCTICA].geometry.equals(store.countries().loc[ANTARCTICA].geometry)
    # The world component hashes the layer as published: the shelves leave it as it was.
    assert datastamp.world_component(store, cfg) == datastamp.world_component(plain, cfg)
    store.ice_shelf_cards = {"ATA": {"code": "ATA", "canvases": "own", "measured": "2026-10-13"}}
    plain.ice_shelf_cards = {}
    with_shelves = datastamp.dataset_stamp(store, cfg)
    without = datastamp.dataset_stamp(plain, cfg)
    for code in ("FIN", "SGS", "BRA"):
        assert with_shelves.key(parse_one(code)) == without.key(parse_one(code)), code
    assert with_shelves.key(parse_one("ATA")) != without.key(parse_one("ATA"))
    store.ice_shelf_cards = {}


# --- the table ------------------------------------------------------------------------------------------


def test_the_table_is_read_strictly(tmp_path):
    path = tmp_path / iceshelf.CARDS_FILE
    path.write_text("code\tcanvases\tmeasured\nATA\town\t2026-10-13\nSGS\tmain,locator\t2026-10-13\n",
                    encoding="utf-8")
    assert set(iceshelf.load_cards(path)) == {"ATA", "SGS"}
    path.write_text("code\tcanvases\tmeasured\nATA\town\t-\nATA\tmain\t-\nBVT\tsea\t-\n", encoding="utf-8")
    with pytest.raises(iceshelf.IceShelfTableError) as err:
        iceshelf.load_cards(path)
    assert "listed twice" in str(err.value) and "BVT" in str(err.value)
    assert iceshelf.load_cards(tmp_path / "absent.tsv") == {}


def test_the_committed_table_holds_antarctica_s_own_cards_and_the_arc_fix_s():
    rows = iceshelf.load_cards(datasets.resolve("assets/notes") / iceshelf.CARDS_FILE)
    for code in {ANTARCTICA, *ANTARCTIC_SECTORS}:
        assert "own" in rows[code]["canvases"].split(","), code
    # The cards whose main maps would lose Antarctica's mainland without the full-circle box (measured 2026-10-11).
    for code in ("SGS", "BVT", "HMD"):
        assert "main" in rows[code]["canvases"].split(","), code
    assert "FIN" not in rows and "JPN" not in rows
    # Every card has a locator (ruled 2026-10-16 by Jens Nordmark (@nordmarj)), and Brazil's, widened to 13,017 km
    # for its size, reaches the Antarctic Peninsula (as Argentina's and South Africa's 12,000 km ones do).
    assert rows["BRA"]["canvases"] == "locator"
