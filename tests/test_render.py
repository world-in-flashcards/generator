"""Geometry-side render tests. No network, no boundary datasets, no PNGs.

The decide functions are `wif_map.render`'s; where the prepared-store engine (`src/engine.py`) holds the
step itself - the canvas's growth (`engine.Card._grow`), the visible size (`engine.visible_size`) and the
drawing - it is tested there, on stand-ins and synthetic geometry.
"""

import inspect
import re
from types import SimpleNamespace

import geopandas as gpd
import numpy as np
import pytest
from shapely import make_valid
from shapely.geometry import MultiPolygon, box

from src import engine, prepared
from wif_map import engine as wif_engine
from wif_map.render import (
    DEFAULT_SPEC,
    LAND_ROLES,
    ContextLayer,
    _anonymise,
    RenderSpec,
    _canvas,
    canvas_reach,
    choose_frame,
    crosses_antimeridian,
    VisibleSize,
    within_arc,
    laea,
    choose_detail_subject,
    contour_shapes,
    merge_seam,
    renders_too_small,
    primary_frame,
    projection_for,
    recentre,
    spherical_centroid,
    marker_radius_px,
    widen_to_minimum,
)


def test_antimeridian_centroid_does_not_land_on_the_far_side_of_the_planet():
    # Two lobes either side of 180 deg, as Fiji and Chukotka are stored.
    fiji_like = MultiPolygon([box(177.0, -18.5, 179.9, -16.0), box(-179.9, -18.5, -178.0, -16.0)])
    lon, lat = spherical_centroid(fiji_like)
    assert abs(abs(lon) - 180) < 5  # near the antimeridian...
    assert -19 < lat < -15
    # ...and emphatically not near Greenwich, which a planar centroid would give.
    assert abs(lon) > 90


def test_centroid_samples_each_exterior_once_in_part_order():
    """The vertices `spherical_centroid` averages: each part's exterior (a line's or point's own coordinates) in
    part order, a ring's closing vertex dropped, holes ignored - as the per-vertex loop it replaced gathered them
    (2026-11-03), so every card's projection centre is unchanged."""
    from shapely.geometry import GeometryCollection, LineString, Point, Polygon

    from wif_map.render import _sample_coords

    holed = Polygon([(0, 0), (4, 0), (4, 4), (0, 4)], [[(1, 1), (2, 1), (2, 2)]])
    got = _sample_coords(GeometryCollection([holed, LineString([(5, 5), (6, 6), (5, 5)]), Point(7, 8)]))
    assert got.tolist() == [[0, 0], [4, 0], [4, 4], [0, 4], [5, 5], [6, 6], [7, 8]]
    assert _sample_coords(MultiPolygon([box(0, 0, 1, 1), box(2, 2, 3, 3)])).shape == (8, 2)


def test_ordinary_centroid_is_unsurprising():
    lon, lat = spherical_centroid(box(20.0, 60.0, 30.0, 70.0))
    assert 24 < lon < 26
    assert 64 < lat < 66


def test_projection_is_centred_on_the_region():
    proj = projection_for(box(20.0, 60.0, 30.0, 70.0))
    assert "+proj=laea" in proj
    assert "+lat_0=6" in proj
    assert "+units=m" in proj


def test_canvas_pins_height_and_floats_width():
    extent, w, h = _canvas((0.0, 0.0, 2_000_000.0, 1_000_000.0), DEFAULT_SPEC)
    assert h == DEFAULT_SPEC.output_height_px
    assert w > h  # wide region -> wide image


def test_canvas_never_distorts_when_width_clamps():
    spec = RenderSpec(min_width_px=512, max_width_px=1536)
    for bounds in [(0.0, 0.0, 50_000.0, 5_000_000.0), (0.0, 0.0, 9_000_000.0, 100_000.0)]:
        extent, w, h = _canvas(bounds, spec)
        assert spec.min_width_px <= w <= spec.max_width_px
        pixel_aspect = w / h
        extent_aspect = (extent[2] - extent[0]) / (extent[3] - extent[1])
        assert abs(pixel_aspect - extent_aspect) < 1e-9


def test_canvas_is_centred_on_the_region():
    extent, _, _ = _canvas((100.0, 200.0, 1_100.0, 1_200.0), DEFAULT_SPEC)
    assert abs((extent[0] + extent[2]) / 2 - 600.0) < 1e-6
    assert abs((extent[1] + extent[3]) / 2 - 700.0) < 1e-6


def test_fingerprint_changes_with_any_constant():
    base = RenderSpec()
    assert base.fingerprint() == RenderSpec().fingerprint()
    assert base.fingerprint() != RenderSpec(highlight_fill="#000000").fingerprint()
    assert base.fingerprint() != RenderSpec(output_height_px=512).fingerprint()
    assert base.fingerprint() != RenderSpec(frame_on_parent=False).fingerprint()


# --- framing on the dominant landmass -----------------------------------------


def _sq(lon, lat, size=1.0):
    return box(lon, lat, lon + size, lat + size)


def test_a_distant_possession_does_not_drag_the_frame():
    # A big mainland plus one small, very distant island: France in miniature.
    mainland = box(0.0, 45.0, 6.0, 51.0)
    possession = _sq(-54.0, 4.0, 0.6)
    geometry = MultiPolygon([mainland, possession])

    framed = primary_frame(geometry, DEFAULT_SPEC)
    assert framed.bounds[0] > -10  # the far part is gone from the frame...
    assert framed.bounds[2] - framed.bounds[0] < 10
    # ...but nothing was mutated: the region itself still has both parts.
    assert len(list(geometry.geoms)) == 2


def test_an_island_chain_stays_whole():
    # Parts within the link distance are one landmass, however many there are.
    chain = MultiPolygon([_sq(100.0 + 2.0 * i, 0.0) for i in range(6)])
    framed = primary_frame(chain, DEFAULT_SPEC)
    assert framed.bounds == chain.bounds


def test_a_dispersed_region_keeps_every_part():
    # No group holds a majority of the area, so there is no mainland to prefer and
    # trimming would just hide most of the country.
    scattered = MultiPolygon([_sq(0.0, 0.0), _sq(40.0, 0.0), _sq(80.0, 0.0), _sq(120.0, 0.0)])
    framed = primary_frame(scattered, DEFAULT_SPEC)
    assert framed.bounds == scattered.bounds


def test_single_part_regions_are_untouched():
    solo = box(0.0, 0.0, 1.0, 1.0)
    assert primary_frame(solo, DEFAULT_SPEC).bounds == solo.bounds


def test_framing_can_be_switched_off():
    geometry = MultiPolygon([box(0.0, 45.0, 6.0, 51.0), _sq(-54.0, 4.0, 0.6)])
    spec = RenderSpec(frame_primary_cluster=False)
    assert choose_frame(geometry, None, spec)[0].bounds == geometry.bounds


def test_an_overseas_subdivision_is_framed_on_itself_not_its_parent():
    # Framing Reunion on metropolitan France would put the highlighted region
    # off-canvas entirely, which is worse than a zoomed-out map.
    parent = MultiPolygon([box(0.0, 45.0, 6.0, 51.0), _sq(55.0, -21.0, 0.6)])
    overseas = _sq(55.0, -21.0, 0.6)
    frame, detached = choose_frame(overseas, parent, DEFAULT_SPEC)
    assert frame.intersects(overseas)
    assert frame.bounds[0] > 50
    assert detached  # and the card knows it cannot show its parent


def test_a_mainland_subdivision_is_still_framed_on_the_parent():
    parent = MultiPolygon([box(0.0, 45.0, 6.0, 51.0), _sq(55.0, -21.0, 0.6)])
    province = box(1.0, 46.0, 2.0, 47.0)
    frame, detached = choose_frame(province, parent, DEFAULT_SPEC)
    assert frame.bounds[2] - frame.bounds[0] > 5  # the whole mainland, not just the province
    assert frame.bounds[2] < 10  # but not the overseas part
    assert not detached


# --- how much surrounding area to show -----------------------------------------

LAEA = "+proj=laea +lat_0=0 +lon_0=0 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"
ISLAND_EXTENT = (-20_000.0, -20_000.0, 20_000.0, 20_000.0)  # a 40 km canvas


def _layer(*polygons):
    return ContextLayer(frame=gpd.GeoDataFrame(geometry=list(polygons), crs="EPSG:4326"))


def _land_share(extent, crs, layers):
    """A synthetic land share: the context land (`LAND_ROLES` layers) within the canvas's reach, projected,
    cut to the canvas, over the canvas's area - what the retired `render._land_share` measured, and what
    `engine.Card.land_share` measures on the store's levels."""
    canvas = box(*extent)
    lon, lat, reach_km = canvas_reach(extent, crs)
    covered = 0.0
    for layer in layers:
        if layer.role not in LAND_ROLES:
            continue
        selected = within_arc(layer.frame, lon, lat, reach_km)
        if not selected.empty:
            covered += float(selected.to_crs(crs).make_valid().intersection(canvas).area.sum())
    return covered / canvas.area


def _grow(extent, layers, spec=DEFAULT_SPEC, width_px=1000):
    """`engine.Card._grow` on a stand-in card whose land share is `_land_share` of these layers."""
    card = SimpleNamespace(spec=spec, land_share=lambda e, c, mpp: _land_share(e, c, layers))
    return engine.Card._grow(card, extent, LAEA, width_px)


def test_canvas_grows_until_there_is_land_to_locate_against():
    # An island alone on transparency cannot be located however sharp it is, so the
    # canvas widens until real land appears.
    mainland = _layer(box(1.0, -3.0, 4.0, 3.0))
    grown, share = _grow(ISLAND_EXTENT, [mainland])

    assert grown[2] - grown[0] > ISLAND_EXTENT[2] - ISLAND_EXTENT[0]
    assert share >= DEFAULT_SPEC.context_target_land_share
    assert _land_share(grown, LAEA, [mainland]) == share


def test_growth_stops_at_the_cap_when_the_ocean_is_empty():
    # Nothing within reach: grow to the cap and stop, rather than zooming to a hemisphere
    # in which the region is a single pixel.
    spec = RenderSpec(context_max_extent_km=500.0)
    far_away = _layer(box(90.0, 20.0, 95.0, 25.0))
    grown, _ = _grow(ISLAND_EXTENT, [far_away], spec)

    assert round((grown[2] - grown[0]) / 1000) == 500


def test_the_cap_never_shrinks_a_region_bigger_than_it():
    # Russia's natural canvas is wider than any sane cap. Clamping to the cap would cut
    # the country off at the edge of its own card.
    spec = RenderSpec(context_max_extent_km=500.0)
    huge = (-3_000_000.0, -2_000_000.0, 3_000_000.0, 2_000_000.0)  # 6000 km wide
    grown, _ = _grow(huge, [_layer(box(80.0, 10.0, 85.0, 15.0))], spec)
    assert grown == huge


def test_the_minimum_canvas_is_a_floor_not_a_target():
    assert widen_to_minimum(ISLAND_EXTENT, 400.0)[2] - widen_to_minimum(ISLAND_EXTENT, 400.0)[0] == 400_000.0
    wide = (-3_000_000.0, -2_000_000.0, 3_000_000.0, 2_000_000.0)
    assert widen_to_minimum(wide, 400.0) == wide  # already wider: untouched
    assert widen_to_minimum(ISLAND_EXTENT, None) == ISLAND_EXTENT


def test_widening_to_the_floor_preserves_aspect():
    wide = (-40_000.0, -10_000.0, 40_000.0, 10_000.0)
    grown = widen_to_minimum(wide, 800.0)
    before = (wide[2] - wide[0]) / (wide[3] - wide[1])
    after = (grown[2] - grown[0]) / (grown[3] - grown[1])
    assert abs(before - after) < 1e-9


def test_a_region_already_among_neighbours_is_not_zoomed_out():
    crowded = _layer(box(-2.0, -2.0, 2.0, 2.0))
    grown, _ = _grow(ISLAND_EXTENT, [crowded])
    assert grown == ISLAND_EXTENT


def test_growth_preserves_aspect_ratio():
    wide = (-40_000.0, -10_000.0, 40_000.0, 10_000.0)
    grown, _ = _grow(wide, [_layer(box(5.0, -1.0, 9.0, 1.0))])
    before = (wide[2] - wide[0]) / (wide[3] - wide[1])
    after = (grown[2] - grown[0]) / (grown[3] - grown[1])
    assert abs(before - after) < 1e-9


def test_growth_can_be_switched_off():
    spec = RenderSpec(context_target_land_share=0.0)
    grown, _ = _grow(ISLAND_EXTENT, [_layer(box(9.0, 9.0, 10.0, 10.0))], spec)
    assert grown == ISLAND_EXTENT


def _frame(*geoms):
    return gpd.GeoDataFrame(geometry=list(geoms), crs="EPSG:4326")


def test_selection_spans_the_antimeridian():
    # Fiji's neighbourhood lies both sides of 180, which no single longitude box covers.
    near_fiji = _frame(box(177.0, -18.0, 179.0, -16.0), box(-179.0, -18.0, -177.0, -16.0))
    assert len(within_arc(near_fiji, 178.0, -17.8, 6000.0)) == 2


def test_selection_stays_off_the_far_side_of_the_planet():
    # An azimuthal projection turns near-antipodal geometry into shapes that swallow the
    # canvas, so the antipode must never be selected.
    antipode = _frame(box(-3.0, 17.0, -1.0, 19.0))
    assert within_arc(antipode, 178.0, -17.8, 6000.0).empty


def test_selection_reaches_past_the_longitude_span_at_high_latitude():
    # Meridians converge: Tierra del Fuego is within reach of New Zealand while sitting
    # far outside its longitude span. A longitude box missed it, and Argentina went
    # absent from New Zealand's locator panel.
    tierra_del_fuego = _frame(box(-69.0, -55.0, -66.0, -53.0))
    assert not within_arc(tierra_del_fuego, 172.0, -41.0, 8900.0).empty


# --- marking a region too small to see -----------------------------------------


def _projected(*polygons):
    """The region projected, as one geometry: what `engine.visible_size` measures."""
    return MultiPolygon(list(gpd.GeoSeries(list(polygons), crs="EPSG:4326").to_crs(LAEA)))


def test_visible_size_is_measured_in_pixels():
    canvas = (-500_000.0, -500_000.0, 500_000.0, 500_000.0)  # 1000 km across
    metres_per_px = (canvas[2] - canvas[0]) / 1000  # a 1000 px wide image
    # A region about 100 km across should measure about 100 px.
    region = _projected(box(-0.45, -0.45, 0.45, 0.45))
    visible = engine.visible_size(region, canvas, metres_per_px)
    assert 80 < visible.span_px < 120
    assert abs(visible.centre[0]) < 10_000 and abs(visible.centre[1]) < 10_000


def test_size_ignores_the_part_that_is_off_canvas():
    # A country framed on its mainland has possessions off-canvas, and a subdivision is
    # framed on a parent far bigger than itself. Measuring the whole geometry would call
    # both of them large and skip a marker the card needs.
    canvas = (-500_000.0, -500_000.0, 500_000.0, 500_000.0)
    metres_per_px = (canvas[2] - canvas[0]) / 1000
    with_distant_part = _projected(box(-0.05, -0.05, 0.05, 0.05), box(40.0, 20.0, 41.0, 21.0))

    visible = engine.visible_size(with_distant_part, canvas, metres_per_px)
    assert visible.span_px < 30  # the visible speck, not the span to the far-off part


def test_a_large_region_is_not_marked():
    canvas = (-500_000.0, -500_000.0, 500_000.0, 500_000.0)
    metres_per_px = (canvas[2] - canvas[0]) / 1000
    big = _projected(box(-3.0, -3.0, 3.0, 3.0))
    visible = engine.visible_size(big, canvas, metres_per_px)
    assert visible.span_px > DEFAULT_SPEC.highlight_min_px
    assert marker_radius_px(visible, 1000, 1000, DEFAULT_SPEC) is None


def test_a_scattered_archipelago_is_marked_even_though_it_spans_widely():
    # French Polynesia: a wide bounding box and almost no visible land. Judging by span
    # alone called it large and left its islands as unmarked specks.
    canvas = (-500_000.0, -500_000.0, 500_000.0, 500_000.0)
    metres_per_px = (canvas[2] - canvas[0]) / 1000
    scattered = _projected(*[box(x / 10, x / 10, x / 10 + 0.02, x / 10 + 0.02) for x in range(-20, 21, 4)])

    visible = engine.visible_size(scattered, canvas, metres_per_px)
    assert visible.span_px > DEFAULT_SPEC.highlight_min_px  # wide...
    assert visible.area_px < DEFAULT_SPEC.highlight_min_area_px  # ...but barely any ink

    radius = marker_radius_px(visible, 1000, 1000, DEFAULT_SPEC)
    assert radius is not None
    assert radius > visible.span_px / 2  # the ring encloses the whole spread


def test_no_ring_when_the_region_already_spans_the_frame():
    # A ring round the whole image points at nothing in particular.
    canvas = (-500_000.0, -500_000.0, 500_000.0, 500_000.0)
    metres_per_px = (canvas[2] - canvas[0]) / 1000
    everywhere = _projected(box(-4.0, -4.0, -3.98, -3.98), box(4.0, 4.0, 4.02, 4.02))
    visible = engine.visible_size(everywhere, canvas, metres_per_px)
    assert visible.area_px < DEFAULT_SPEC.highlight_min_area_px
    assert marker_radius_px(visible, 1000, 1000, DEFAULT_SPEC) is None


def test_maritime_zones_are_never_drawn_as_panel_land():
    # EEZ cells tile most of the ocean: drawn as land at panel scale they would arrive as blobs over the
    # whole panel. The panel's context draws only `LAND_ROLES` layers.
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from wif_map.render import EEZ_BORDERS, WORLD, _draw_panel_context

    land = ContextLayer(frame=_frame(box(10.0, 50.0, 10.5, 50.5)), role=WORLD)
    zone = ContextLayer(frame=_frame(box(9.0, 49.0, 12.0, 52.0)), role=EEZ_BORDERS)
    fig, ax = plt.subplots()
    try:
        _draw_panel_context(ax, [land, zone], laea(10.5, 50.25), (10.5, 50.25, 500.0), 1.0, DEFAULT_SPEC)
        assert len(ax.collections) == 1          # the land; the zone not at all
    finally:
        plt.close(fig)


def test_growth_is_not_fooled_by_maritime_zones(monkeypatch):
    """The engine's land share measures the world, the parent gap and the siblings - never a zone layer,
    the card's own waters or the sea. Counting zones would report any Pacific canvas as full of context,
    suppressing the growth the card needs. The stand-in card has only the three land layers: a land share
    reaching for anything else fails on the missing attribute."""
    from wif_map import engine as wif_engine

    monkeypatch.setattr(wif_engine.P, "lake_fractions", lambda world, view: {})
    unpunched = SimpleNamespace(lakes=None)

    def square(x0, y0, side):
        return np.asarray([box(x0, y0, x0 + side, y0 + side)], dtype=object), np.zeros(1, dtype=np.int64)

    card = SimpleNamespace(
        is_country=False,
        eng=SimpleNamespace(entries=SimpleNamespace(world=SimpleNamespace(countries=unpunched))),
        pc=SimpleNamespace(gap=unpunched, siblings=unpunched, world_cut=None),
        _world_measure=lambda view: square(-50_000, -50_000, 10_000),
        _measure=lambda layer, view: square(0, 0, 20_000),
        _sibling_measure=lambda view: square(-30_000, 20_000, 10_000))
    extent = (-50_000.0, -50_000.0, 50_000.0, 50_000.0)          # 100 km square
    share = engine.Card.land_share(card, extent, LAEA, 100.0)
    assert share == pytest.approx((1e8 + 4e8 + 1e8) / 1e10)    # world + gap + siblings, nothing more


# --- the antimeridian seam ------------------------------------------------------


def test_halves_split_at_the_meridian_merge_into_one():
    # Datasets store a Pacific zone as two polygons either side of 180. Drawn separately
    # they lay a line down the middle of a country's own waters.
    left = box(-1000.0, 0.0, 0.0, 1000.0)
    right = box(0.0, 0.0, 1000.0, 1000.0)
    healed = merge_seam(MultiPolygon([left, right]), 1.0)
    assert len(list(getattr(healed, "geoms", [healed]))) == 1


def test_a_single_part_is_returned_untouched():
    solo = box(0.0, 0.0, 1.0, 1.0)
    assert merge_seam(solo, 1.0) is solo or merge_seam(solo, 1.0).equals(solo)


def test_seam_repair_never_fails_a_render():
    # Russia's zone throws a side-location conflict when unioned. A visible seam beats
    # no card at all, so the repair degrades instead of raising.
    from shapely.geometry import Polygon

    bowtie = Polygon([(0, 0), (2, 2), (2, 0), (0, 2), (0, 0)])
    result = merge_seam(MultiPolygon([box(5, 5, 6, 6), box(7, 7, 8, 8)]), 1.0)
    assert result is not None
    assert merge_seam(make_valid(bowtie), 1.0) is not None


def test_only_meridian_crossing_rows_are_repaired():
    frame = gpd.GeoDataFrame(
        geometry=[
            MultiPolygon([box(-180, -10, -179, 10), box(179, -10, 180, 10)]),  # split
            box(20, 60, 21, 61),  # ordinary
        ],
        crs="EPSG:4326",
    )
    flags = list(crosses_antimeridian(frame))
    assert flags == [True, False]


# --- panels beside the map ------------------------------------------------------


def test_the_detail_panel_shows_the_whole_chain_when_it_reads():
    # Showing only the largest island does not generalise: it would cut Vanua Levu off
    # Fiji. Two substantial islands close together stay together.
    pair = MultiPolygon([box(0.0, 0.0, 0.4, 0.4), box(0.9, 0.0, 1.3, 0.4)])
    _, _, extent = choose_detail_subject(pair, 348.0, DEFAULT_SPEC)
    width_km = (extent[2] - extent[0]) / 1000
    assert width_km > 120  # wide enough to hold both, not zoomed to one


def test_a_scattered_chain_still_gets_a_panel():
    # Tuvalu's atolls are sub-pixel at any framing that holds all nine, but the rings
    # carry the arrangement, which is most of what its shape amounts to.
    scatter = MultiPolygon([box(i, i, i + 0.03, i + 0.03) for i in range(0, 6)])
    canvas_m = 6_000_000.0  # its 6000 km map
    assert choose_detail_subject(scatter, 348.0, DEFAULT_SPEC, canvas_m) is not None


def test_no_panel_when_it_would_merely_repeat_the_map():
    # Kiribati's groups are spread wider than its own canvas, so a "detail" panel would
    # be very nearly the map a second time. Keyed on the constant rather than a fixed
    # ratio, so it keeps testing the rule if the threshold is retuned.
    spread = MultiPolygon([box(0.0, 0.0, 0.2, 0.2), box(35.0, 0.0, 35.2, 0.2)])
    _, _, extent = choose_detail_subject(spread, 348.0, DEFAULT_SPEC) or (None, None, (0, 0, 0, 0))
    width = extent[2] - extent[0]
    share = DEFAULT_SPEC.detail_max_canvas_share
    assert choose_detail_subject(spread, 348.0, DEFAULT_SPEC, width / share * 0.9) is None
    assert choose_detail_subject(spread, 348.0, DEFAULT_SPEC, width / share * 1.1) is not None


def test_the_too_small_test_is_shared_by_ring_and_panel():
    tiny = VisibleSize(span_px=5.0, area_px=9.0, centre=(0.0, 0.0))
    large = VisibleSize(span_px=400.0, area_px=90_000.0, centre=(0.0, 0.0))
    assert renders_too_small(tiny, DEFAULT_SPEC)
    assert not renders_too_small(large, DEFAULT_SPEC)


def test_two_panels_fit_without_overlapping():
    # Two half-height panels plus an outer margin each and one between them do not fit in
    # one image height; a naive half overlapped them.
    from wif_map.render import card_layout, panel_size_px

    spec = DEFAULT_SPEC
    height = spec.output_height_px
    margin, panel = panel_size_px(height, spec)
    assert 2 * panel + 3 * margin <= height + 1e-9
    layout = card_layout(1000, height, True, True, spec)
    detail, locator = layout["detail"], layout["locator"]     # [left, bottom, width, height] fractions
    assert locator[1] >= margin / height - 1e-9                 # the locator clears the bottom margin
    assert detail[1] >= locator[1] + locator[3] + margin / height - 1e-9   # a margin between the two
    assert detail[1] + detail[3] <= 1.0 - margin / height + 1e-9           # the detail clears the top margin


# --- contours around islands too small to read ----------------------------------


def _aspect(shape):
    minx, miny, maxx, maxy = shape.bounds
    return (maxx - minx) / (maxy - miny)


def test_a_contour_keeps_the_island_shape():
    # A circle says only "here"; an elongated atoll should trace elongated. The offset
    # does round the form - an island far smaller than the offset tends toward a circle
    # whatever its shape - so what must hold is that a long island traces longer than a
    # compact one of the same area.
    long_island = box(0.0, 0.0, 9000.0, 1500.0)
    compact_island = box(0.0, 0.0, 3674.0, 3674.0)  # same area, square

    long_contour = contour_shapes(long_island, 1000.0, DEFAULT_SPEC)
    compact_contour = contour_shapes(compact_island, 1000.0, DEFAULT_SPEC)
    assert len(long_contour) == 1 and len(compact_contour) == 1
    assert _aspect(compact_contour[0]) == pytest.approx(1.0, abs=0.01)
    assert _aspect(long_contour[0]) > _aspect(compact_contour[0]) + 0.2


def test_overlapping_contours_merge_into_one_outline():
    # Neighbours should share an enclosing outline, not draw arcs through each other.
    close_pair = MultiPolygon([box(0.0, 0.0, 500.0, 500.0), box(2000.0, 0.0, 2500.0, 500.0)])
    assert len(contour_shapes(close_pair, metres_per_px=500.0, spec=DEFAULT_SPEC)) == 1

    far_pair = MultiPolygon([box(0.0, 0.0, 500.0, 500.0), box(90_000.0, 0.0, 90_500.0, 500.0)])
    assert len(contour_shapes(far_pair, metres_per_px=500.0, spec=DEFAULT_SPEC)) == 2


def test_islands_big_enough_to_read_get_no_contour():
    big = box(0.0, 0.0, 40_000.0, 40_000.0)
    assert contour_shapes(big, metres_per_px=500.0, spec=DEFAULT_SPEC) == []


def test_true_specks_are_skipped():
    # A hundred islets would otherwise become a hundred contours.
    main = box(0.0, 0.0, 3000.0, 3000.0)
    speck = box(50_000.0, 0.0, 50_010.0, 10.0)
    shapes = contour_shapes(MultiPolygon([main, speck]), metres_per_px=500.0, spec=DEFAULT_SPEC)
    assert len(shapes) == 1


# --- north-up alignment ---------------------------------------------------------


def _north_error_degrees(extent, crs):
    """How far off vertical north points at the canvas centre."""
    import math

    from shapely.geometry import Point

    cx, cy = (extent[0] + extent[2]) / 2, (extent[1] + extent[3]) / 2
    here = gpd.GeoSeries([Point(cx, cy)], crs=crs).to_crs("EPSG:4326").iloc[0]
    north = gpd.GeoSeries([Point(here.x, here.y + 0.05)], crs="EPSG:4326").to_crs(crs).iloc[0]
    return math.degrees(math.atan2(north.x - cx, north.y - cy))


def test_recentring_puts_north_up_at_the_canvas_centre():
    # North is exactly up at an azimuthal projection's origin only. Framing on a bounding
    # box put the canvas centre off that origin, tilting north by 1.9 degrees on Finland
    # and 12 on Russia.
    crs = laea(25.0, 61.0)
    offset = (400_000.0, 900_000.0, 2_400_000.0, 2_900_000.0)  # canvas centre well off origin
    assert abs(_north_error_degrees(offset, crs)) > 0.5

    moved_crs, moved_extent = recentre(offset, crs)
    assert abs(_north_error_degrees(moved_extent, moved_crs)) < 0.001


def test_recentring_keeps_the_canvas_size():
    crs = laea(25.0, 61.0)
    extent = (400_000.0, 900_000.0, 2_400_000.0, 2_900_000.0)
    _, moved = recentre(extent, crs)
    assert (moved[2] - moved[0]) == pytest.approx(extent[2] - extent[0])
    assert (moved[3] - moved[1]) == pytest.approx(extent[3] - extent[1])
    assert moved[0] == pytest.approx(-moved[2])  # centred on the origin by construction


def test_a_far_flung_territory_does_not_speak_for_its_country():
    # France's bounding box runs from Clipperton to Reunion, so judging the row by its
    # box either drops metropolitan France from Spain's map or drags it, 15,000 km
    # distorted, onto a Pacific one. Filtering per part does neither.
    france = _frame(
        MultiPolygon(
            [
                box(-1.0, 43.0, 6.0, 50.0),  # metropolitan
                box(-110.0, 10.0, -109.0, 11.0),  # Clipperton
                box(55.0, -21.0, 56.0, -20.0),  # Reunion
            ]
        )
    )

    over_spain = within_arc(france, -2.0, 40.0, 1300.0)
    assert len(over_spain) == 1
    kept = over_spain.geometry.iloc[0].bounds
    assert kept[0] > -10 and kept[2] < 10  # metropolitan only

    over_the_pacific = within_arc(france, -149.0, -17.0, 2600.0)
    assert over_the_pacific.empty


def test_near_parts_come_back_as_one_geometry():
    # The seam repair reads a row's geometry expecting one territory, so parts must be
    # recombined rather than returned as separate rows.
    split_zone = _frame(MultiPolygon([box(177.0, -18.0, 180.0, -16.0), box(-180.0, -18.0, -177.0, -16.0)]))
    kept = within_arc(split_zone, 178.0, -17.0, 3000.0)
    assert len(kept) == 1
    assert len(list(kept.geometry.iloc[0].geoms)) == 2


def _canvas_floor(monkeypatch, geometry, frame, min_canvas_km=None):
    """The floor `engine.Card.decide` widens a stand-in card's canvas to: `render.widen_to_minimum`'s
    ``min_km``, the decision stopped there."""
    from wif_map import engine as wif_engine

    class Floored(Exception):
        pass

    seen = []

    def widen(extent, min_km):
        seen.append(min_km)
        raise Floored

    monkeypatch.setattr(wif_engine.render, "widen_to_minimum", widen)
    card = SimpleNamespace(
        spec=DEFAULT_SPEC, own_zone=lambda: None, eng=SimpleNamespace(shelves_geometry=lambda: None),
        card={"geometry": geometry, "held_elsewhere": None, "frame": frame, "frame_on_eez": False,
              "min_canvas_km": min_canvas_km, "may_detach": False})
    card._bounds = lambda geom, crs: engine.Card._bounds(card, geom, crs)
    with pytest.raises(Floored):
        wif_engine.Card.decide(card)
    return seen[0]


def test_a_detached_region_gets_a_floor_of_its_own(monkeypatch):
    # Framed on itself, the Canaries have neither parent nor sibling on the canvas and
    # would sit alone in open water. The floor buys context - the African coast - without
    # bringing Spain into frame, which would hand over the answer.
    canaries, spain = box(-18.0, 27.6, -13.4, 29.4), box(-9.0, 36.0, 3.0, 43.5)
    floor = _canvas_floor(monkeypatch, canaries, spain)
    assert floor == DEFAULT_SPEC.detached_min_canvas_km
    assert floor < DEFAULT_SPEC.min_canvas_km                       # gentler than a country's
    # A mainland subdivision framed on its country, and a country card, take no detached floor.
    assert _canvas_floor(monkeypatch, box(-4.0, 38.0, -3.0, 39.0), spain) is None
    assert _canvas_floor(monkeypatch, canaries, None) is None
    # A card's own floor wins over the detached one.
    assert _canvas_floor(monkeypatch, canaries, spain, 900.0) == 900.0


def test_a_detached_cards_parent_is_drawn_anonymously():
    # A card that must not name its parent cannot draw it in the sibling fill, nor with
    # its internal borders: a subdivided country beside undivided neighbours is its own
    # tell. It is dissolved into one plain shape instead.
    regions = _frame(box(-9.0, 37.0, -8.0, 39.0), box(-8.0, 37.0, -7.0, 39.0))
    anonymised = _anonymise(ContextLayer(frame=regions, role="siblings"))

    assert anonymised.role == "world"  # styled as ordinary foreign land
    assert len(anonymised.frame) == 1  # and with no internal borders left to draw
    assert anonymised.frame.geometry.iloc[0].bounds == (-9.0, 37.0, -7.0, 39.0)


def test_other_layers_pass_through_untouched():
    world = ContextLayer(frame=_frame(box(0.0, 0.0, 1.0, 1.0)), role="world")
    assert _anonymise(world) is world


# --- inland water -------------------------------------------------------------
#
# Natural Earth's country polygons are inconsistent about lakes: the Caspian, Lake
# Superior and Lake Geneva are holes, while the Aral Sea, Lake Victoria, Lake Baikal,
# Lake Chad, Great Bear Lake and the IJsselmeer are filled in as land. Punching the
# lakes layer out of every land layer makes the set consistent.


def _lake_frame(size_deg):
    import geopandas as gpd
    from shapely.geometry import box as shapely_box

    return gpd.GeoDataFrame(
        {"geometry": [shapely_box(0, 0, size_deg, size_deg)]}, crs="EPSG:4326"
    )


def test_a_lake_too_small_to_read_is_not_drawn():
    from wif_map.render import DEFAULT_SPEC, water_mask

    crs = "EPSG:3857"
    extent = (0.0, 0.0, 1_000_000.0, 1_000_000.0)
    metres_per_px = 10_000.0  # a 4 px lake is 40 km across
    tiny = _lake_frame(0.01)  # about 1 km
    assert water_mask(tiny, extent, crs, metres_per_px, DEFAULT_SPEC) is None


def test_a_lake_big_enough_to_read_is_drawn():
    from wif_map.render import DEFAULT_SPEC, water_mask

    crs = "EPSG:3857"
    extent = (0.0, 0.0, 1_000_000.0, 1_000_000.0)
    big = _lake_frame(2.0)  # a couple of hundred km
    mask = water_mask(big, extent, crs, 10_000.0, DEFAULT_SPEC)
    assert mask is not None and not mask.is_empty


def test_the_same_lake_is_kept_or_dropped_by_the_canvas_not_by_its_size():
    # The whole point of a pixel threshold: Canada at country scale and a province at
    # 200 km must not use the same absolute cutoff.
    from wif_map.render import DEFAULT_SPEC, water_mask

    crs, extent, lake = "EPSG:3857", (0.0, 0.0, 1_000_000.0, 1_000_000.0), _lake_frame(0.3)
    assert water_mask(lake, extent, crs, 1_000.0, DEFAULT_SPEC) is not None  # zoomed in
    assert water_mask(lake, extent, crs, 40_000.0, DEFAULT_SPEC) is None  # zoomed out


def test_a_region_that_is_entirely_water_is_still_drawn():
    # GADM models the IJsselmeer as a first-level subdivision of the Netherlands. A
    # region we were asked to draw has to stay drawable.
    import geopandas as gpd
    from shapely.geometry import box as shapely_box

    from wif_map.render import punch

    lake = shapely_box(0, 0, 1, 1)
    shapes = gpd.GeoSeries([lake], crs="EPSG:4326")
    assert not punch(shapes, lake).iloc[0].is_empty


def test_only_a_seam_thin_backfill_is_drawn():
    """The parent-country backfill repairs where two datasets disagree about a border.

    Kenya's disagreement is a hairline wedge and must be filled; Tuvalu's is Natural
    Earth's coarser idea of an atoll's coast, and drawing it put a grey crescent beside
    the region in the detail panel, reading as a neighbouring island.
    """
    from shapely.geometry import Polygon

    from wif_map.render import DEFAULT_SPEC, hairline

    metres_per_px = 100.0  # a 5 px limit is 500 m of half-width
    seam = Polygon([(0, 0), (10_000, 0), (10_000, 200), (0, 200)])  # 100 m half-width
    coast = Polygon([(0, 0), (10_000, 0), (10_000, 4_000), (0, 4_000)])  # 2 km

    assert len(hairline([seam], metres_per_px, DEFAULT_SPEC)) == 1
    assert hairline([coast], metres_per_px, DEFAULT_SPEC) == []


def test_a_seam_stays_a_seam_when_the_canvas_zooms_in():
    # The distinction is scale-relative: zoom far enough and the coarse coastline is
    # still not a seam, which is what separates the two cases.
    from shapely.geometry import Polygon

    from wif_map.render import DEFAULT_SPEC, hairline

    seam = Polygon([(0, 0), (10_000, 0), (10_000, 200), (0, 200)])
    assert len(hairline([seam], 100.0, DEFAULT_SPEC)) == 1
    assert hairline([seam], 1.0, DEFAULT_SPEC) == []  # zoomed in, it is a shape


def test_a_border_running_through_a_lake_is_drawn_back():
    """Punching a lake out of every land layer also erased the borders crossing it.

    Lake Victoria is split three ways and the Great Lakes two; with the lake subtracted
    from each country's polygon, those lines went with it and the lake became one blank
    shape shared by neighbours who could no longer be told apart.
    """
    import geopandas as gpd
    from shapely.geometry import box as shapely_box

    from wif_map.render import borders_in_water

    lake = shapely_box(0, 0, 10, 10)
    # two countries meeting along x=5, each holding half the lake
    west = gpd.GeoSeries([shapely_box(-5, 0, 5, 10)], crs="EPSG:3857")
    lines = borders_in_water(west, lake)
    assert lines is not None
    # the shared edge inside the lake is drawn, and it runs the lake's full height
    assert lines.iloc[0].length >= 10


def test_no_water_means_no_extra_lines():
    import geopandas as gpd
    from shapely.geometry import box as shapely_box

    from wif_map.render import borders_in_water

    land = gpd.GeoSeries([shapely_box(0, 0, 1, 1)], crs="EPSG:3857")
    assert borders_in_water(land, None) is None


def _panel_context_asked(monkeypatch):
    """What each panel asks its context drawer for: the keyword arguments of `engine.Card.panel_context` from
    the engine's detail panel and locator (on a stand-in card), and of `render._draw_panel_context` from the
    wrapped detail panel, each drawing stopped there."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from wif_map import render as R

    class Asked(Exception):
        pass

    asked = {}

    def recorder(panel):
        def record(*args, **kwargs):
            asked[panel] = kwargs
            raise Asked
        return record

    extent = (-50_000.0, -50_000.0, 50_000.0, 50_000.0)
    subject = box(-1_000.0, -1_000.0, 1_000.0, 1_000.0)
    plan = {"detail_subject": (subject, LAEA, extent), "detached": False,
            "locator": (LAEA, extent, (0.0, 0.0), None), "main": SimpleNamespace(extent=extent, crs=LAEA)}
    card = SimpleNamespace(spec=DEFAULT_SPEC, wrap_panel=False, overlays=None, border_lines=None,
                           water=lambda view: {"band": None})
    monkeypatch.setattr(R, "_draw_panel_context", recorder("wrapped"))
    fig = plt.figure(figsize=(4, 4))
    try:
        for panel, draw in (("detail", engine.Card.draw_detail), ("locator", engine.Card.draw_locator)):
            card.panel_context = recorder(panel)
            with pytest.raises(Asked):
                draw(card, fig, plan, [0, 0, 1, 1])
        with pytest.raises(Asked):
            R._draw_detail_panel(fig, box(0.0, 0.0, 0.01, 0.01), [], DEFAULT_SPEC, [0, 0, 1, 1],
                                 (subject, LAEA, extent))
    finally:
        plt.close(fig)
    return asked


def test_the_panel_context_only_draws_lake_borders_when_asked(monkeypatch):
    """The detail panel gets them; the locator does not.

    At the locator's 12000 km a lake border is far below a pixel, so drawing it would be
    cost without visible benefit - and one more place to go wrong.
    """
    asked = _panel_context_asked(monkeypatch)
    assert asked["detail"]["lake_borders"] is True
    assert asked["wrapped"]["lake_borders"] is True      # the wrapped detail panel, `render._draw_detail_panel`
    assert asked["locator"]["lake_borders"] is False


# --- the parent backfill tests its width only against the sea --------------------------------

def _backfill_case():
    """A 1 m/px canvas. Sea to the east of x=100. Three gap pieces: a wide one on a land
    border far from the sea (Bungoma's), a wide crescent against the sea (Tuvalu's), and a
    seam-thin one against the sea."""
    from wif_map.render import backfill  # noqa: F401 - imported where used
    sea = box(100, -100, 200, 200)
    land_border = box(0, 0, 20, 40)          # half-width ~11 px: wide, nowhere near the sea
    crescent = box(80, 0, 100, 40)           # as wide, and touching the sea
    seam = box(97, 50, 100, 90)              # 3 px across, touching the sea
    return sea, [land_border, crescent, seam]


def test_backfill_draws_a_land_border_gap_whatever_its_width():
    from wif_map.render import backfill
    sea, (land_border, crescent, seam) = _backfill_case()
    kept = backfill([land_border, crescent, seam], 1.0, sea)
    assert land_border in kept                # the Bungoma sliver: land, so drawn
    assert crescent not in kept               # the Tuvalu crescent: against the sea, too wide
    assert seam in kept                       # a seam is a seam everywhere


def test_backfill_with_no_eez_configured_is_the_old_width_test():
    from wif_map.render import backfill, hairline
    _sea, pieces = _backfill_case()
    assert backfill(pieces, 1.0, None) == hairline(pieces, 1.0)


def test_a_canvas_with_no_sea_on_it_is_inland_not_unconfigured():
    # The trap the first version fell into: "no sea here" returned None, which reads as
    # "no EEZ configured", and every inland panel - Bungoma's - went back to the width test.
    from shapely.geometry import GeometryCollection
    from wif_map.render import EEZ_BORDERS, ContextLayer, backfill, sea_on
    far_sea = gpd.GeoDataFrame(geometry=[box(40, -10, 41, -9)], crs="EPSG:4326")
    layers = [ContextLayer(frame=far_sea, role=EEZ_BORDERS)]
    here = (1000.0, 1000.0, 2000.0, 2000.0)   # nowhere near that sea, in a metre CRS
    got = sea_on(layers, None, "EPSG:3857", here)
    assert got is not None and got.is_empty
    wide = box(1100, 1100, 1200, 1200)
    assert backfill([wide], 1.0, GeometryCollection()) == [wide]
    assert sea_on([], None, "EPSG:3857", here) is None          # no EEZ at all


def test_the_cards_own_zone_counts_as_sea():
    # Tuvalu: an island nation's own zone is the tint, and is left out of the `eez` layer -
    # so it must be added, or its own coastal crescent comes back.
    from wif_map.render import sea_on
    own = box(179.0, -9.0, 179.5, -8.5)
    got = sea_on([], own, "EPSG:4326", (178.0, -10.0, 180.0, -8.0))
    assert got is not None and not got.is_empty


def test_backfill_reads_the_sea_as_pieces_as_it_read_their_union():
    # Ruled 2026-11-01: `sea_on` returns the clipped zones uncombined. Two overlapping zones,
    # one apart and one off the canvas; gap pieces at every distance from them keep the same
    # pieces as against the union of the zones clipped to the canvas, as before.
    from shapely import union_all
    from wif_map.render import EEZ_BORDERS, backfill, sea_on
    zones = gpd.GeoDataFrame(
        geometry=[box(100, -100, 200, 100), box(150, 50, 260, 200), box(-300, 300, -200, 400),
                  box(900, 900, 950, 950)],
        crs="EPSG:3857")
    extent = (-250.0, -150.0, 250.0, 350.0)
    sea = sea_on([ContextLayer(frame=zones, role=EEZ_BORDERS)], None, "EPSG:3857", extent)
    union = union_all(list(zones.geometry)).intersection(box(*extent))
    assert sea.geom_type == "GeometryCollection" and len(sea.geoms) == 3
    assert sea.is_empty == union.is_empty is False
    assert sea.distance(box(-100, -140, -60, -100)) == union.distance(box(-100, -140, -60, -100))
    pieces = [box(0, 0, 20, 40), box(80, 0, 100, 40), box(97, 50, 100, 90),
              box(-240, 250, -205, 298), box(120, 120, 149, 160), box(-100, -140, -60, -100)]
    for mpp in (0.5, 1.0, 3.0, 30.0):
        assert backfill(pieces, mpp, sea) == backfill(pieces, mpp, union)


def test_a_panel_asks_for_its_sea_only_where_a_parent_gap_reaches_it():
    # Ruled 2026-11-01: a panel's sea is a function it calls at its first backfill layer, and
    # not at all where none is drawn - most canvases, a country card's locator among them.
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from shapely.geometry import GeometryCollection
    from wif_map.render import PARENT, WORLD, _draw_panel_context

    land = _frame(box(10.0, 50.0, 10.5, 50.5))
    asked = []

    def sea():
        asked.append(1)
        return GeometryCollection()

    crs = laea(10.25, 50.25)
    reach = (10.25, 50.25, 500.0)
    fig, ax = plt.subplots()
    try:
        _draw_panel_context(ax, [ContextLayer(frame=land, role=WORLD)], crs, reach, 1.0,
                            DEFAULT_SPEC, sea=sea)
        assert asked == []
        _draw_panel_context(ax, [ContextLayer(frame=land, role=PARENT),
                                 ContextLayer(frame=land, role=PARENT)], crs, reach, 1.0,
                            DEFAULT_SPEC, sea=sea)
        assert asked == [1]                    # once, however many backfill layers read it
    finally:
        plt.close(fig)


# --- the 180-degree seam is healed on every path that draws a polygon ---------------------

def _meridian_length_m(projected, crs, band_m=50.0):
    """Outline length lying within `band_m` of the projected antimeridian."""
    import numpy as np
    from shapely.geometry import LineString

    lats = np.linspace(-89.9, 89.9, 4000)
    lines = [LineString([(180.0, y) for y in lats]), LineString([(-180.0, y) for y in lats])]
    near = gpd.GeoSeries(lines, crs="EPSG:4326").to_crs(crs).buffer(band_m).union_all()
    return projected.boundary.intersection(near).length


def test_a_seam_cut_short_of_the_meridian_is_closed():
    """GADM's Chukotka: one half cut at exactly +180, the other stopping a few hundred metres
    short of -180. No metre-scale snap after projecting can close that; snapping the
    longitudes first and joining the halves in lon/lat does."""
    from wif_map.render import project_healed

    halves = MultiPolygon([box(178.0, 66.0, 180.0, 68.0), box(-179.995, 66.0, -178.0, 68.0)])
    crs = laea(179.0, 66.9)
    plain = gpd.GeoSeries([halves], crs="EPSG:4326").to_crs(crs).make_valid().iloc[0]
    healed = project_healed(gpd.GeoSeries([halves], crs="EPSG:4326"), crs, DEFAULT_SPEC).iloc[0]
    # The +180 cut is 222 km of outline on the meridian; the other half's stops ~200 m short,
    # outside the band. After the repair what remains is the two edges that merely *cross*
    # the band, 100 m each - coastline any shape straddling the meridian has.
    assert _meridian_length_m(plain, crs) > 200_000
    assert _meridian_length_m(healed, crs) < 1_000
    assert healed.geom_type == "Polygon"


def test_an_exact_seam_is_closed_before_projecting_not_after():
    """Fiji's halves meet exactly in lon/lat, and still kept kilometres of seam when unioned
    after projection: each edge projects to its own chords along a curved meridian."""
    from wif_map.render import project_healed

    east = box(179.2, -17.0, 180.0, -16.0)
    west = box(-180.0, -17.0, -179.7, -16.0).union(box(-180.0, -16.6, -179.9, -16.3))
    crs = laea(178.0, -16.5)
    healed = project_healed(gpd.GeoSeries([MultiPolygon([east, west])], crs="EPSG:4326"),
                            crs, DEFAULT_SPEC).iloc[0]
    assert _meridian_length_m(healed, crs) < 1_000         # the two crossing edges only


def test_a_geometry_that_does_not_cross_is_projected_exactly_as_before():
    from wif_map.render import project_healed

    land = box(20.0, 60.0, 30.0, 70.0)
    crs = laea(25.0, 65.0)
    plain = gpd.GeoSeries([land], crs="EPSG:4326").to_crs(crs).make_valid()
    healed = project_healed(gpd.GeoSeries([land], crs="EPSG:4326"), crs, DEFAULT_SPEC)
    assert healed.iloc[0].equals_exact(plain.iloc[0], 0)


def test_the_repair_keeps_a_frames_columns_and_only_touches_split_rows():
    from wif_map.render import project_healed

    frame = gpd.GeoDataFrame({"iso3": ["AAA", "BBB"]}, geometry=[
        MultiPolygon([box(179.0, 0.0, 180.0, 1.0), box(-180.0, 0.0, -179.0, 1.0)]),
        box(10.0, 0.0, 11.0, 1.0)], crs="EPSG:4326")
    healed = project_healed(frame, laea(180.0, 0.5), DEFAULT_SPEC)
    assert list(healed["iso3"]) == ["AAA", "BBB"]
    assert healed.geometry.iloc[0].geom_type == "Polygon"


def test_every_path_that_draws_a_polygon_goes_through_the_repair():
    """The seam was mended on the main map's context and nowhere else; one helper, used on
    every path, is what keeps another path from being added without it.

    The engine draws every canvas from the store's layers, each row healed once in lon/lat when its
    layer is built (`prepared.heal` in `prepared.build_layer`), and the card's own region from its
    healed row; the wrapped detail panel is still `render._draw_detail_panel`, which heals
    per canvas through `project_healed`."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from wif_map.render import WORLD, _draw_detail_panel, _draw_panel_context

    def rings_drawn(fig):
        return [int((path.codes == 1).sum()) for ax in fig.axes for coll in ax.collections
                for path in coll.get_paths()]

    # A row split at 180 degrees, drawn on a canvas centred on the meridian: one ring per drawn polygon, where
    # the halves projected apart would draw two with a line down the seam.
    split = MultiPolygon([box(179.0, 0.0, 180.0, 1.0), box(-180.0, 0.0, -179.0, 1.0)])
    crs = laea(180.0, 0.5)
    fig, ax = plt.subplots()
    try:
        _draw_panel_context(ax, [ContextLayer(frame=_frame(split), role=WORLD)], crs, (180.0, 0.5, 2000.0),
                            1.0, DEFAULT_SPEC)
        assert rings_drawn(fig) == [1]
    finally:
        plt.close(fig)
    fig = plt.figure(figsize=(4, 4))
    try:
        subject = gpd.GeoSeries([split], crs="EPSG:4326").to_crs(crs).iloc[0]
        _draw_detail_panel(fig, split, [], DEFAULT_SPEC, [0, 0, 1, 1],
                           (subject, crs, (-150_000.0, -150_000.0, 150_000.0, 150_000.0)))
        assert rings_drawn(fig) == [1]                      # the card's own region, healed
    finally:
        plt.close(fig)
    # The store heals each row when its layer is built; a row that does not cross is left as it is.
    layer = prepared.build_layer("t", ["A", "B"], [split, box(10.0, 0.0, 11.0, 1.0)], None, [0])
    assert list(layer.healed) == [True, False]
    # The store's heal closes the seam GADM's Chukotka leaves a few hundred metres short of -180.
    healed, crossed = prepared.heal(MultiPolygon([box(178.0, 66.0, 180.0, 68.0),
                                                  box(-179.995, 66.0, -178.0, 68.0)]))
    assert crossed and healed.geom_type == "Polygon"


# --- the detail panel mirrors the main map's roles; the locator does not ---------------------

def _panel_colours(by_role):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import to_hex

    from wif_map.render import _draw_panel_context

    siblings = ContextLayer(frame=_frame(box(10.0, 50.0, 10.5, 50.5)), role="siblings")
    foreign = ContextLayer(frame=_frame(box(10.5, 50.0, 11.0, 50.5)), role="world")
    fig, ax = plt.subplots()
    crs = laea(10.5, 50.25)
    _draw_panel_context(ax, [siblings, foreign], crs, (10.5, 50.25, 500.0), 1.0, DEFAULT_SPEC,
                        by_role=by_role)
    colours = {to_hex(c) for coll in ax.collections for c in coll.get_facecolors()}
    plt.close(fig)
    return colours


def _engine_panel_colours(by_role):
    """`engine.Card.panel_context` on a stand-in card whose land layers are one sibling and one foreign
    square, already projected (as the store's levels give them)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import to_hex

    from wif_map.render import SIBLINGS, WORLD

    crs = laea(10.5, 50.25)
    sib, foreign = gpd.GeoSeries([box(10.0, 50.0, 10.5, 50.5), box(10.5, 50.0, 11.0, 50.5)],
                                 crs="EPSG:4326").to_crs(crs)
    one = np.zeros(1, dtype=np.int64)
    layers = [(WORLD, np.asarray([foreign], dtype=object), one, [("world", 0)]),
              (SIBLINGS, np.asarray([sib], dtype=object), one, [("siblings", 0)])]
    card = SimpleNamespace(spec=DEFAULT_SPEC, land_layers=lambda view, detached: layers,
                           punch=lambda polys, rows, band: polys,
                           paint_claimed_ground=lambda *args: None)    # no listed country (2026-11-20)
    fig, ax = plt.subplots()
    try:
        engine.Card.panel_context(card, ax, None, {"band": None}, by_role=by_role, lake_borders=False,
                                  detached=False)
        return {to_hex(c) for coll in ax.collections for c in coll.get_facecolors()}
    finally:
        plt.close(fig)


def test_the_detail_panel_tells_the_units_country_from_a_foreign_one():
    for colours in (_panel_colours(by_role=True), _engine_panel_colours(by_role=True)):
        assert DEFAULT_SPEC.sibling_fill in colours and DEFAULT_SPEC.context_fill in colours


def test_the_locator_draws_every_land_layer_in_one_fill(monkeypatch):
    """At the locator's scale the siblings are the whole parent as one blob - the tinted
    parent ruled out on 2026-08-30 as giving the answer away."""
    assert _engine_panel_colours(by_role=False) == {DEFAULT_SPEC.inset_land_fill}
    assert _panel_colours(by_role=False) == {DEFAULT_SPEC.inset_land_fill}
    asked = _panel_context_asked(monkeypatch)
    assert asked["locator"]["by_role"] is False
    assert asked["detail"]["by_role"] is True
    assert asked["wrapped"]["by_role"] is True           # the wrapped detail panel


def test_a_detached_cards_parent_backfill_is_drawn_as_foreign_land():
    """Left as PARENT it kept the sibling fill beside a parent anonymised to foreign grey."""
    from wif_map.render import ANON_PARENT, BACKFILL_ROLES, _context_style

    parent = ContextLayer(frame=_frame(box(0.0, 0.0, 1.0, 1.0)), role="parent")
    anonymised = _anonymise(parent)
    assert anonymised.role == ANON_PARENT and ANON_PARENT in BACKFILL_ROLES
    assert _context_style(ANON_PARENT, DEFAULT_SPEC) == _context_style("world", DEFAULT_SPEC)
    assert anonymised.frame is parent.frame        # the same seams, only restyled


# --- the waters may stop a ring, never start one ---------------------------------------------

def test_a_sliver_of_sea_does_not_ring_a_country_whose_land_is_plain_to_see():
    from wif_map.render import ring_radius_px

    sliver = VisibleSize(2.0, 3.0, (100.0, 100.0))       # Bosnia's 13 km2 at Neum
    land = VisibleSize(120.0, 9000.0, (100.0, 100.0))    # 51,837 km2 of it
    assert ring_radius_px(sliver, land, 1000, 768, DEFAULT_SPEC) is None


def test_a_speck_with_a_speck_of_sea_is_still_ringed():
    from wif_map.render import ring_radius_px

    speck = VisibleSize(2.0, 3.0, (100.0, 100.0))
    assert ring_radius_px(speck, speck, 1000, 768, DEFAULT_SPEC) is not None


def test_an_ocean_of_its_own_still_stops_the_ring():
    from wif_map.render import ring_radius_px

    zone = VisibleSize(400.0, 90000.0, (100.0, 100.0))   # Saint Helena's 1.65M km2
    speck = VisibleSize(2.0, 3.0, (100.0, 100.0))
    assert ring_radius_px(zone, speck, 1000, 768, DEFAULT_SPEC) is None


# --- no foreign land on the card's own ground, and water under the land ----------------------

def test_a_sovereign_that_folds_in_the_card_s_own_country_is_cut_back_to_its_own_ground():
    """Natural Earth's France holds Reunion: drawn as foreign land under Reunion's own units,
    it showed through as a grey band wherever its coast reached past theirs."""
    from shapely.geometry import MultiPolygon, box

    from src.boundaries import cut_own_ground

    reunion = box(55.2, -21.4, 55.8, -20.9)
    france = MultiPolygon([box(-5.0, 42.0, 8.0, 51.0), box(55.18, -21.42, 55.82, -20.88)])
    world = gpd.GeoDataFrame({"iso3": ["FRA"]}, geometry=[france], crs="EPSG:4326")
    cut = cut_own_ground(world, reunion)
    assert not cut.geometry.iloc[0].intersection(reunion).area
    assert cut.geometry.iloc[0].area == pytest.approx(france.difference(reunion).area)


def test_a_neighbour_that_only_borders_the_card_s_country_is_left_exactly_as_it_was():
    from shapely.geometry import box

    from src.boundaries import cut_own_ground

    kenya = box(34.0, -4.7, 41.9, 5.0)
    uganda = box(29.5, -1.5, 34.0, 4.2)                 # shares the 34 E meridian, no more
    world = gpd.GeoDataFrame({"iso3": ["UGA"]}, geometry=[uganda], crs="EPSG:4326")
    assert cut_own_ground(world, kenya).geometry.iloc[0].equals_exact(uganda, 0)


def test_the_zone_tint_is_drawn_under_every_land_layer():
    """Stacked above the land it tinted whatever land the zone's own coastline cut into - a
    pink band along Martinique's and Guadeloupe's coasts. Land layers start at zorder 1.

    In the engine's main map (`wif_map.engine.Card.draw`): the card's own waters and each outlying zone it
    tints, gathered into `sea_fills` and drawn by one `draw_polygons(..., zorder)` (since the
    seaside cut, 2026-11-05); the land layers at `1 + order`."""
    source = inspect.getsource(wif_engine.Card.draw)
    tints = re.findall(r"spec\.eez_fill, spec\.eez_edge, spec\.eez_linewidth,\s*spec\.eez_alpha, ([0-9.]+)\)",
                       source)
    assert len(tints) == 1
    assert all(float(z) < 1 for z in tints)
    assert source.count("sea_fills.append(") == 2                 # the own waters and the outlying zones
    assert re.search(r'style\["linewidth"\], alpha,\s*1 \+ order, tags\)', source)


def test_a_panel_frame_is_the_closer_view_s_canvas_carried_into_the_wider_one():
    """The panel frames (ruled 2026-11-01): the outline is the closer canvas's rectangle, densified,
    in the wider panel's projection - a quadrilateral that bends where the projections differ."""
    from wif_map.render import centred_on, frame_outline

    main_crs, locator_crs = centred_on(-28.0, 38.5), centred_on(-25.0, 37.0)
    extent = (-600_000.0, -600_000.0, 600_000.0, 600_000.0)
    same = frame_outline(extent, main_crs, main_crs)
    assert same.bounds == pytest.approx(extent)
    moved = frame_outline(extent, main_crs, locator_crs)
    assert len(moved.exterior.coords) > 5                     # densified, so it can bend
    assert moved.area == pytest.approx(same.area, rel=0.05)   # both projections are equal-area


def test_a_panel_frame_is_drawn_wherever_it_is_big_enough_to_see():
    """Under `PANEL_FRAME_MIN_PX` the dot or ring says it; a big frame is drawn however big, for
    consistency (ruled 2026-11-01: Dagestan's locator, which Russia's map all but fills)."""
    import matplotlib.pyplot as plt

    from wif_map.render import PANEL_FRAME_MIN_PX, _draw_panel_frame

    fig, ax = plt.subplots()
    try:
        def drawn(side_px):
            return _draw_panel_frame(ax, box(0, 0, side_px, side_px), 1.0, DEFAULT_SPEC, 7)

        assert not drawn(PANEL_FRAME_MIN_PX - 1)
        assert drawn(PANEL_FRAME_MIN_PX + 1)
        assert drawn(10_000)
        assert not _draw_panel_frame(ax, None, 1.0, DEFAULT_SPEC, 7)
        assert len(ax.lines) == 2
    finally:
        plt.close(fig)


def test_a_detail_frame_drawn_replaces_the_ring():
    """Ruled 2026-11-01: both would point at one spot (the Azores' square around its circle); the ring
    stays wherever no frame is drawn. Whether the frame is drawn at all is `frame_wanted`'s (below); this
    holds where it is. A source check: `wif_map.engine.Card.draw` cannot be run on a stand-in in a few lines."""
    source = inspect.getsource(wif_engine.Card.draw)
    frame_at = source.index("detail_framed = ")
    ring_at = source.index("_draw_marker_ring(ax")
    assert frame_at < ring_at
    assert re.search(r"if detail_framed:\s+with_marker = False", source[frame_at:ring_at])
    assert re.search(r"if with_marker and [^\n]*:\s+render\._draw_marker_ring\(ax", source)


def _frame_wanted(frame_px, ring_radius_px, detail_mpp=0.5, listed=True):
    """`engine.Card.frame_wanted` for a detail frame ``frame_px`` across on a 1 m/px main map, on a stand-in
    card ``listed`` as a ``frame_ring`` card or not."""
    card = SimpleNamespace(card={"frame_ring": listed}, spec=DEFAULT_SPEC)
    card._main_frame = lambda plan: engine.Card._main_frame(card, plan)
    plan = {"detail_subject": (None, LAEA, (0.0, 0.0, float(frame_px), float(frame_px))),
            "main": SimpleNamespace(crs=LAEA, mpp=1.0), "canvases": {"detail": {"mpp": detail_mpp}},
            "marker_radius": ring_radius_px}
    return engine.Card.frame_wanted(card, plan)


def test_the_frame_gives_way_to_the_ring_only_where_it_would_be_smaller():
    """Ruled 2026-11-20 by Jens Nordmark (@nordmarj): on a listed card the ring returns where the detail frame
    would be smaller than it (US-DC's 2.3 px frame on a phone), and no frame is drawn where the panel is no finer
    than the map; ruled 2026-11-22: a frame is kept where the ring replacing it would be larger than the frame
    (KI-L's 121 px frame against a 497 px ring)."""
    from wif_map.render import PANEL_FRAME_MIN_PX

    ring = DEFAULT_SPEC.highlight_ring_px                         # an ordinary ring, 60 px across
    assert not _frame_wanted(20, ring)                            # smaller than the ring: the ring
    assert _frame_wanted(2 * ring, ring)                          # as wide as the ring: the frame
    assert _frame_wanted(121, 248.5)                              # a ring wider than ordinary: the frame stays
    assert not _frame_wanted(100, ring, detail_mpp=1.0)           # a panel no finer than the map: no frame
    assert not _frame_wanted(PANEL_FRAME_MIN_PX - 1, None)        # too small to see, and no ring
    assert _frame_wanted(20, ring, listed=False)                  # an unlisted card keeps the 2026-11-01 rule


def test_a_detail_frame_reaching_past_the_main_map_is_closed_along_its_edge():
    """Ruled 2026-11-12 by Jens Nordmark (@nordmarj): on a card `frame_clip_cards.tsv` lists, a frame reaching past
    the view is cut there and closed half its width inside the edge (LK-62); one inside is drawn as before."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from shapely.geometry import box as _box

    from wif_map import render as R

    fig, ax = plt.subplots()
    ax.set_xlim(0, 1000)
    ax.set_ylim(0, 1000)
    crossing = _box(-200, 300, 400, 700)
    assert R.frame_crosses(crossing, (0, 0, 1000, 1000), 1.0)
    assert not R.frame_crosses(_box(100, 100, 400, 400), (0, 0, 1000, 1000), 1.0)
    assert R._draw_panel_frame(ax, crossing, 1.0, R.DEFAULT_SPEC, 40, clip=True)
    xs, _ys = ax.lines[-1].get_data()
    assert min(xs) == pytest.approx(R.PANEL_FRAME_PX / 2) and max(xs) == pytest.approx(400)
    assert R._draw_panel_frame(ax, crossing, 1.0, R.DEFAULT_SPEC, 40)
    assert min(ax.lines[-1].get_data()[0]) == pytest.approx(-200)
    plt.close(fig)
