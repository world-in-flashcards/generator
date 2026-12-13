"""Outlying parts, the locator, the outlying sea zones and the reefs (ruled 2026-10-13 and 2026-10-16 by
Jens Nordmark (@nordmarj)).

1. On a card framed on its own region, a part the canvas's edge would cut is brought in where the frame
   and the cut parts span no more than `render.FRAME_WHOLE_SPAN_KM`, otherwise moved wholly off the
   canvas, never cut. (The locator is on every card, whether or not a part is left out.)
2. A zone no card holds is tinted on its sovereign's card where the main map or the detail panel shows
   its island, never for the locator alone, the island found part by part as `card_for_zone` finds a
   zone's card; Oecusse's zone on Oecusse's own card (`boundaries.SUBDIVISION_OWN_ZONES`).
3. The locator's dot marks the region's landmasses where its centroid falls outside it.
4. A bank's reef is drawn in its detail panel.

Only a card `outlying_cards.tsv` lists applies the rules, and only its key carries them.
"""

from types import SimpleNamespace

import geopandas as gpd
import pytest
from shapely.geometry import MultiPolygon, box

from src import boundaries, datastamp, outlying
from wif_map import render
from src.codes import Level, RegionCode
from wif_map.render import DEFAULT_SPEC, clear_of_cut_parts, cut_parts, locator_dots
from tests.test_off_canvas import decide_synthetic

# A tall narrow mainland at the equator (445 km by 1,558 km): the canvas is wider than the frame (its
# right edge at 8.3 E), so an islet 470 km off the east coast lies across it. Under `frame_part_min_share`,
# it does not move the frame; with the mainland it spans 935 km by 1,558 - within the span.
MAINLAND_NEAR = box(0.0, -7.0, 4.0, 7.0)
ISLAND_NEAR = box(8.2, 0.0, 8.4, 0.2)
# The same with a mainland 2,226 km tall (its canvas's right edge at 11.0 E): with the island across that
# edge the set spans more than 2,000 km.
MAINLAND_FAR = box(0.0, -10.0, 4.0, 10.0)
ISLAND_FAR = box(10.5, 0.0, 11.5, 1.0)
# Land enough round both that the canvas never grows for context.
WORLD = box(-60.0, -40.0, 60.0, 40.0).difference(box(-1.0, -12.0, 13.0, 12.0))


def _render(geometry, outlying, zones=None, world=WORLD, **kwargs):
    """`engine.Card.decide` on the geometry (`decide_synthetic`): its `FrameInfo`, and the canvases with what
    `render.OUTLYING_OBSERVER` was told under ``decisions``, as `src/outlying.py` measures them."""
    seen = {}
    render.OUTLYING_OBSERVER = lambda decisions: seen.update(decisions=decisions)
    try:
        plan, info = decide_synthetic(geometry, spec=DEFAULT_SPEC, world=world, outlying=outlying,
                                      outlying_zones=zones, **kwargs)
    finally:
        render.OUTLYING_OBSERVER = None
    seen.update(plan["canvases"])
    return info, seen


def _cut(geometry, seen):
    main = seen["main"]
    return cut_parts(list(geometry.geoms), main["crs"], tuple(main["extent"]), DEFAULT_SPEC)


def test_without_the_rules_the_island_is_cut():
    # The defect, kept visible: the Canaries half-cut in Spain's corner.
    for mainland, island in ((MAINLAND_NEAR, ISLAND_NEAR), (MAINLAND_FAR, ISLAND_FAR)):
        region = MultiPolygon([mainland, island])
        info, seen = _render(region, outlying=False)
        assert _cut(region, seen) == [1]
        assert info.has_inset          # the locator is on every card


def test_a_cut_part_within_the_span_is_brought_in():
    region = MultiPolygon([MAINLAND_NEAR, ISLAND_NEAR])
    info, seen = _render(region, outlying=True)
    assert _cut(region, seen) == []
    assert seen["decisions"]["grown"] and not seen["decisions"]["shifted"]
    assert info.parts_framed == info.parts_total == 2


def test_a_cut_part_beyond_the_span_is_left_out_whole_and_the_locator_shows_it():
    region = MultiPolygon([MAINLAND_FAR, ISLAND_FAR])
    info, seen = _render(region, outlying=True)
    assert _cut(region, seen) == []
    assert seen["decisions"]["shifted"] and not seen["decisions"]["grown"]
    assert info.parts_framed == 1 and info.parts_total == 2
    assert info.has_inset and seen["locator"] is not None


def test_the_canvas_moves_the_least_distance_that_clears_a_part():
    extent = (0.0, 0.0, 100.0, 100.0)
    frame = (20.0, 20.0, 70.0, 80.0)
    # A part across the right edge: the canvas moves left, past the part's left edge, by 10 + 2.
    assert clear_of_cut_parts(extent, [(90.0, 40.0, 110.0, 50.0)], frame, 2.0) == (-12.0, 0.0, 88.0, 100.0)
    # In the bottom-left corner, the shorter way out is along y.
    assert clear_of_cut_parts(extent, [(-5.0, -5.0, 15.0, 4.0)], frame, 1.0) == (0.0, 5.0, 100.0, 105.0)
    # Parts on both sides of an axis, and a frame filling the other: no move clears them.
    assert clear_of_cut_parts(extent, [(-5.0, 40.0, 5.0, 50.0), (95.0, 40.0, 105.0, 50.0)],
                              (20.0, 0.0, 70.0, 100.0), 1.0) is None
    # A move that would take the frame off the canvas is refused.
    assert clear_of_cut_parts(extent, [(60.0, 40.0, 110.0, 50.0)], frame, 1.0) is None


def test_a_card_not_listed_draws_no_outlying_zone():
    region = MultiPolygon([MAINLAND_NEAR, box(8.0, 0.0, 8.2, 0.2)])
    zone = box(7.0, -1.0, 9.5, 1.5).difference(box(8.0, 0.0, 8.2, 0.2))
    _, off = _render(region, outlying=False, zones=[(zone, box(8.0, 0.0, 8.2, 0.2))])
    assert "decisions" not in off
    _, on = _render(region, outlying=True, zones=[(zone, box(8.0, 0.0, 8.2, 0.2))])
    assert on["decisions"]["zones"] == 1


def test_a_zone_whose_island_neither_the_frame_nor_the_locator_shows_is_not_tinted():
    region = MultiPolygon([MAINLAND_NEAR, box(8.0, 0.0, 8.2, 0.2)])
    far_island = box(150.0, 0.0, 150.2, 0.2)              # on no canvas of this card
    zone = box(149.0, -1.0, 151.0, 1.0).difference(far_island)
    _, seen = _render(region, outlying=True, zones=[(zone, far_island)])
    assert seen["decisions"]["zones"] == 0


def test_a_zone_whose_island_only_the_locator_shows_is_not_tinted():
    # Ruled 2026-10-16: no Canaries zone in Spain's empty corner for the locator's sake.
    region = MultiPolygon([MAINLAND_FAR, ISLAND_FAR])
    island = box(30.0, 0.0, 30.2, 0.2)                    # 3,300 km off: in the locator, off the map
    zone = box(28.0, -2.0, 32.0, 2.0).difference(island)
    _, seen = _render(region, outlying=True, zones=[(zone, island)])
    assert seen["locator"] is not None
    assert seen["decisions"]["zones"] == 0


def test_a_parent_framed_card_never_moves_for_a_part_left_out():
    # Ruled 2026-10-16: a parent's frame is every sibling's, and moves for none of them.
    district = box(0.5, -1.0, 1.5, 1.0)
    islet = box(40.0, 0.0, 40.1, 0.1)                      # 4,400 km off, off the parent's canvas
    region = MultiPolygon([district, islet])
    parent = MultiPolygon([box(0.0, -7.0, 4.0, 7.0), islet])
    info, seen = _render(region, outlying=True, frame_geometry=parent)
    assert info.parts_framed < info.parts_total
    assert not seen["decisions"]["shifted"] and not seen["decisions"]["grown"]
    assert info.has_inset                          # as on every card


def test_land_too_small_and_too_far_apart_for_one_panel_has_the_locator_and_its_dots():
    # Saint Helena, Ascension and Tristan da Cunha in miniature: three islets 2,800 km apart, land all round.
    region = MultiPolygon([box(0.0, 0.0, 0.05, 0.05), box(0.0, -10.0, 0.05, -9.95),
                           box(0.0, -25.0, 0.05, -24.95)])
    world = box(-60.0, -60.0, 60.0, 40.0).difference(box(-2.0, -27.0, 2.0, 2.0))
    _, off = _render(region, outlying=False, world=world)
    # The detail panel refused (too far apart for one); the locator drawn, as on every card.
    assert off["locator"] is not None and off["detail"] is None
    _, on = _render(region, outlying=True, world=world)
    assert on["locator"] is not None and on["detail"] is None
    # And its dot is on each of its three islands, not in the sea between them.
    assert len(on["decisions"]["dots"]) == 3


# --- the zone's island, part by part --------------------------------------------------------------

def _ea(*geoms):
    return list(gpd.GeoSeries(list(geoms), crs="EPSG:4326").to_crs(boundaries.EQUAL_AREA))


def test_an_island_is_a_part_mostly_within_reach_of_the_zone_and_a_coast_is_not():
    island = box(10.0, 0.0, 10.2, 0.2)
    zone = box(9.0, -1.0, 11.0, 1.0).difference(island)
    continent = box(11.0, -5.0, 20.0, 5.0)             # its coast meets the zone: not an island
    (zone_eq,) = _ea(zone)
    lands = [("CON", _ea(continent)), ("ISL", _ea(continent, island))]
    assert boundaries.zone_islands(zone_eq, lands) == ("ISL", [1])
    assert boundaries.zone_islands(zone_eq, [("CON", _ea(continent))]) == (None, [])


def test_of_two_cards_with_islands_the_one_with_more_island_area_takes_the_zone():
    small, large = box(10.0, 0.0, 10.05, 0.05), box(10.5, 0.0, 10.8, 0.3)
    zone = box(9.0, -1.0, 12.0, 1.0).difference(small).difference(large)
    (zone_eq,) = _ea(zone)
    assert boundaries.zone_islands(zone_eq, [("A", _ea(small)), ("B", _ea(large))]) == ("B", [0])


def test_oecusse_is_the_one_listed_subdivision():
    assert boundaries.SUBDIVISION_OWN_ZONES == frozenset({"TL-OE"})


# --- the locator's dot ----------------------------------------------------------------------------

def test_a_dot_inside_the_region_stays_where_it_was():
    assert locator_dots(box(0.0, 0.0, 5.0, 5.0), DEFAULT_SPEC) is None


def test_a_centroid_in_the_sea_puts_a_dot_on_each_of_a_few_landmasses():
    region = MultiPolygon([box(0.0, 0.0, 1.0, 1.0), box(20.0, 0.0, 20.5, 0.5)])
    dots = locator_dots(region, DEFAULT_SPEC)
    assert len(dots) == 2
    for x, y in dots:
        assert any(part.covers(render.Point(x, y)) for part in region.geoms)


def test_many_landmasses_put_the_dot_on_the_largest():
    islands = [box(10.0 * i, 0.0, 10.0 * i + 0.2, 0.2) for i in range(5)]
    big = box(60.0, 0.0, 61.0, 1.0)
    dots = locator_dots(MultiPolygon([*islands, big]), DEFAULT_SPEC)
    assert len(dots) == 1 and big.covers(render.Point(*dots[0]))


# --- a bank's reef --------------------------------------------------------------------------------

def test_a_banks_reef_is_drawn_in_its_detail_panel():
    cay = box(5.0, 5.0, 5.003, 5.003)
    reef = box(4.95, 4.95, 5.1, 5.06).difference(box(4.97, 4.97, 5.08, 5.04))
    _, seen = _render(cay, outlying=True, reefs=reef)
    assert seen["detail"] is not None and seen["decisions"]["reefs"]
    _, plain = _render(cay, outlying=True)
    assert not plain["decisions"]["reefs"]


# --- the table and the key ------------------------------------------------------------------------

def test_the_table_round_trips_and_refuses_an_unknown_change(tmp_path):
    path = tmp_path / outlying.CARDS_FILE
    rows = {"ESP": {"code": "ESP", "changes": "moved,zones,dot", "measured": "2026-10-16"}}
    outlying.write_cards(path, rows)
    assert outlying.load_cards(path) == rows
    path.write_text("code\tchanges\tmeasured\nESP\tteleported\t2026-10-13\n", encoding="utf-8")
    with pytest.raises(outlying.OutlyingTableError):
        outlying.load_cards(path)
    assert outlying.load_cards(tmp_path / "absent.tsv") == {}


def test_what_the_renderer_reports_names_the_changes():
    assert outlying.changes_of({"grown": False, "shifted": True, "zones": 2,
                                "dots": [[1.0, 2.0]], "reefs": False}) == ["moved", "zones", "dot"]
    assert outlying.changes_of({"grown": False, "shifted": False, "zones": 0, "dots": None,
                                "reefs": True}) == ["reefs"]
    assert outlying.changes_of({"grown": False, "shifted": False, "zones": 0,
                                "dots": None, "reefs": False}) == []
    # A locator added is no change (every card has one), and a table naming it is refused.
    assert "inset" not in outlying.CHANGES


def test_only_a_listed_card_carries_the_component():
    store = SimpleNamespace(outlying_cards={"ESP": {"code": "ESP", "changes": "moved", "measured": "x"}})
    stamp = datastamp.DatasetStamp(world="w", _store=store, _cfg=None)
    esp = RegionCode(value="ESP", level=Level.COUNTRY, country="ESP")
    fra = RegionCode(value="FRA", level=Level.COUNTRY, country="FRA")
    assert stamp.key(fra) == "w"
    assert stamp.key(esp) != "w"
    # The measuring date is not part of it: re-measuring the same change moves no key.
    other = SimpleNamespace(outlying_cards={"ESP": {"code": "ESP", "changes": "moved", "measured": "y"}})
    assert datastamp.DatasetStamp(world="w", _store=other, _cfg=None).key(esp) == stamp.key(esp)


def test_a_dot_that_would_move_less_than_a_pixel_stays_where_it_was():
    # An atoll whose centroid falls in its own lagoon: the dot would move a few kilometres, under a pixel
    # of the 12,000 km locator, so the card is drawn exactly as before (and is never listed).
    atoll = box(170.0, 5.0, 170.3, 5.3).difference(box(170.02, 5.02, 170.28, 5.28))
    assert locator_dots(atoll, DEFAULT_SPEC) is not None
    far = box(100.0, -40.0, 110.0, -30.0)
    _, seen = _render(atoll, outlying=True, world=far)
    assert seen["locator"] is not None and seen["decisions"]["dots"] is None
