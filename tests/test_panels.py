"""Every card offered both panels (ruled 2026-10-16 by Jens Nordmark (@nordmarj)).

1. The locator is drawn on every card, not only where the canvas is short of context land. The engine
   draws it whenever `spec.inset_enabled` (`engine.Card.decide`'s ``with_inset``); `tests/test_engine.py`
   pins `has_inset` on its real cards (`test_a_cards_canvases_and_frame_are_todays`).
2. A region readable on the map but under `detail_offer_area_px` of visible land is offered the detail
   panel too, where the panel is closer than the map; a region too small to read keeps its panel,
   closer or not; a region past the threshold gets none.
3. A region whose land would take more than `locator_max_region_share` of the locator is given a wider
   locator, to that share, never wider than `locator_max_extent_km` (`prepared.locator_extent_m`, on the
   region's stored geodesic area; `engine.Card.locator_canvas` builds the canvas from it).
"""

import math
from types import SimpleNamespace

import geopandas as gpd
import numpy as np
import pytest
from shapely.geometry import box

from src import engine, prepared
from wif_map import render
from wif_map.render import DEFAULT_SPEC, choose_detail_subject

# --- the detail panel's offer ---------------------------------------------------------------------------

# A subdivision card's main map: a 3,000 km canvas 768 px across (3.9 km a pixel), centred on the equator,
# as a card framed on a country 20 degrees square is drawn.
CANVAS_CRS = render.laea(10.0, 0.0)
CANVAS = (-1_500_000.0, -1_500_000.0, 1_500_000.0, 1_500_000.0)
CANVAS_PX = 768


def _offered(region):
    """Whether `engine.Card.decide` offers the region the detail panel on that canvas: the engine's own decision,
    on a stand-in card whose main map is the canvas above (``main_view``), so no framing or store is needed."""
    import wif_map.engine as wif_engine

    projected = gpd.GeoSeries([region], crs="EPSG:4326").to_crs(CANVAS_CRS).iloc[0]
    card = SimpleNamespace(
        spec=DEFAULT_SPEC, code="AAA", overlays=None, card={"geometry": region, "frame": None},
        own_zone=lambda: None, target_full=lambda crs: projected,
        locator_canvas=lambda floor_m: (CANVAS_CRS, CANVAS, (0.0, 0.0), (10.0, 0.0, 6000.0)),
        eng=SimpleNamespace(locator_floor_main_m=lambda code, extent: None))
    plan = wif_engine.Card.decide(card, main_view=(CANVAS_CRS, CANVAS, CANVAS_PX, CANVAS_PX))
    return plan["with_detail"]


@pytest.mark.parametrize("side, detail", [
    (0.3, True),     # too small to read (~9 px): its panel
    (2.5, True),     # readable (~70 px, ~5,000 px2) but under 10,000 px2: offered, and closer than the map
    (5.0, False),    # ~140 px, ~20,000 px2: past the threshold
])
def test_the_detail_panel_is_offered_under_the_threshold(side, detail):
    assert _offered(box(8.0, 0.0, 8.0 + side, side)) is detail


def test_a_readable_region_gets_a_panel_only_where_it_is_closer_than_the_map():
    region = box(0.0, 0.0, 1.0, 1.0)                    # 111 km: a panel 167 km wide over 359 px, 465 m/px
    _, crs, extent = choose_detail_subject(region, 359.0, DEFAULT_SPEC)
    panel_mpp = (extent[2] - extent[0]) / 359.0
    assert choose_detail_subject(region, 359.0, DEFAULT_SPEC, map_mpp=panel_mpp * 1.2) is not None
    assert choose_detail_subject(region, 359.0, DEFAULT_SPEC, map_mpp=panel_mpp * 0.8) is None
    # A region too small to read is not held to it (no map_mpp): its panel shows the chain's arrangement.
    assert choose_detail_subject(region, 359.0, DEFAULT_SPEC) is not None


# --- the locator's width ----------------------------------------------------------------------------------


def _area_m2(geometry):
    """The region's geodesic area, as the store keeps it for each row (`prepared.geodesic_area`)."""
    return prepared.geodesic_area(geometry)


def _locator_canvas(geometry, spec=DEFAULT_SPEC):
    """`engine.Card.locator_canvas` on a stand-in card: the region and its stored area."""
    layer = SimpleNamespace(area_m2=np.asarray([_area_m2(geometry)]))
    card = SimpleNamespace(spec=spec, card={"geometry": geometry}, _layer_of_target=lambda: (layer, 0, "own"))
    return engine.Card.locator_canvas(card)


def test_a_small_region_keeps_the_locators_floor():
    region = box(10.0, 45.0, 20.0, 50.0)
    assert prepared.locator_extent_m(_area_m2(region), DEFAULT_SPEC) == DEFAULT_SPEC.inset_extent_km * 1000.0


def test_a_region_that_would_fill_the_locator_widens_it_to_its_share():
    region = box(40.0, 40.0, 100.0, 65.0).segmentize(1.0)    # ~11.2 million km2: 8% of a 12,000 km square
    area = _area_m2(region)
    width = prepared.locator_extent_m(area, DEFAULT_SPEC)
    assert DEFAULT_SPEC.inset_extent_km * 1000.0 < width < DEFAULT_SPEC.locator_max_extent_km * 1000.0
    assert math.isclose(area / width ** 2, DEFAULT_SPEC.locator_max_region_share, rel_tol=1e-9)
    # The geodesic area is what the locator's own equal-area projection measured.
    crs = render.centred_on(*render.spherical_centroid(region))
    projected = float(gpd.GeoSeries([region], crs="EPSG:4326").to_crs(crs).area.sum())
    assert math.isclose(projected, area, rel_tol=1e-3)
    # And the locator's canvas, reach and all, follows it.
    _crs, extent, _centre, (_lon, _lat, reach_km) = _locator_canvas(region)
    assert math.isclose(extent[2] - extent[0], width) and math.isclose(extent[3] - extent[1], width)
    assert math.isclose(reach_km, width / 1000 / 2 * math.sqrt(2) * 1.05)


def test_the_widest_locator_is_capped():
    region = box(20.0, 40.0, 170.0, 75.0).segmentize(1.0)    # ~34 million km2, twice Russia
    assert prepared.locator_extent_m(_area_m2(region), DEFAULT_SPEC) == DEFAULT_SPEC.locator_max_extent_km * 1000.0


def test_a_scattered_archipelago_is_measured_on_its_land_not_its_spread():
    # Specks 8,000 km apart: the box spans most of the locator, the land is nothing.
    from shapely.geometry import MultiPolygon

    chain = MultiPolygon([box(150.0 + 10 * i, -5.0, 150.1 + 10 * i, -4.9) for i in range(8)])
    assert prepared.locator_extent_m(_area_m2(chain), DEFAULT_SPEC) == DEFAULT_SPEC.inset_extent_km * 1000.0
    _crs, extent, _centre, _reach = _locator_canvas(chain)
    assert extent[2] - extent[0] == DEFAULT_SPEC.inset_extent_km * 1000.0


def test_no_area_keeps_the_floor():
    for area in (0.0, float("nan"), float("inf")):
        assert prepared.locator_extent_m(area, DEFAULT_SPEC) == DEFAULT_SPEC.inset_extent_km * 1000.0
