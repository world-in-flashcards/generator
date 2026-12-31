"""The detail panel's rings (ruled 2026-10-17 by Jens Nordmark (@nordmarj)): lake islands, near parts, merging.

The detail panel rings each part of the region too small to read (`render.contour_shapes`); it punches its
lakes out of the region first, so every island in a lake of the region's own became a part, and Finland's
panel ringed the islands of Saimaa beside the ring on Aland. A small part inside the filled outline of a
readable part of the region as the dataset draws it is ringed only where its ring - the line, widened by its
line width - fits wholly in the lake's water (refined 2026-10-17 by Jens Nordmark (@nordmarj)); only a card
`panel_ring_cards.tsv` lists applies the rule, and only its key carries it.
"""

from types import SimpleNamespace

import geopandas as gpd
import pytest
from shapely.geometry import MultiPolygon, box

from src import datastamp, panelrings
from wif_map import render
from src.codes import Level, RegionCode
from wif_map.render import (DEFAULT_SPEC, choose_detail_subject, contour_shapes, panel_ring_change,
                        ring_fits_in_water)

MPP = 1000.0                                   # metres a panel pixel
MAINLAND = box(0, 0, 100_000, 100_000)         # 100 px across: readable
LAKE = box(40_000, 40_000, 60_000, 60_000)
LAKE_ISLAND = box(48_500, 48_500, 51_500, 51_500)  # 3 px: small, but no speck (over the area share)
SEA_ISLAND = box(150_000, 50_000, 153_000, 53_000)


def _covers(shapes, part):
    return any(s.contains(part) for s in shapes)


def test_an_island_in_a_punched_lake_is_ringed_without_the_rule_and_not_with_it():
    dataset = MultiPolygon([MAINLAND, SEA_ISLAND])
    punched = MultiPolygon([MAINLAND.difference(LAKE), LAKE_ISLAND, SEA_ISLAND])
    before = contour_shapes(punched, MPP, DEFAULT_SPEC)
    assert _covers(before, LAKE_ISLAND) and _covers(before, SEA_ISLAND)
    after = contour_shapes(punched, MPP, DEFAULT_SPEC, dataset)
    assert not _covers(after, LAKE_ISLAND)
    assert _covers(after, SEA_ISLAND)       # the island at sea keeps its ring (Aland)


def test_an_island_whose_ring_fits_in_open_water_keeps_it():
    # The 3 px island's ring lies 7 px out with a 2.4 px line: in a 60 km lake it is all water; in the
    # 20 km lake it crosses the shore, as a Saimaa island's does.
    big = box(20_000, 20_000, 80_000, 80_000)
    dataset = MultiPolygon([MAINLAND, SEA_ISLAND])
    punched = MultiPolygon([MAINLAND.difference(big), LAKE_ISLAND, SEA_ISLAND])
    assert _covers(contour_shapes(punched, MPP, DEFAULT_SPEC, dataset, big.difference(LAKE_ISLAND)), LAKE_ISLAND)
    small = MultiPolygon([MAINLAND.difference(LAKE), LAKE_ISLAND, SEA_ISLAND])
    assert not _covers(contour_shapes(small, MPP, DEFAULT_SPEC, dataset, LAKE.difference(LAKE_ISLAND)),
                       LAKE_ISLAND)


def test_a_ring_that_touches_another_island_does_not_fit():
    ring = LAKE_ISLAND.buffer(7 * MPP)
    lake = box(0, 0, 100_000, 100_000)
    assert ring_fits_in_water(ring, lake, MPP, DEFAULT_SPEC)
    # A rock where the line runs: the water has a hole under the band.
    rock = box(50_000 - 200, 58_500, 50_000 + 200, 59_000)
    assert not ring_fits_in_water(ring, lake.difference(rock), MPP, DEFAULT_SPEC)
    assert not ring_fits_in_water(ring, None, MPP, DEFAULT_SPEC)


def test_a_part_within_one_ring_width_of_a_readable_part_is_not_ringed():
    # Rule 2: a rock 3 px off the mainland's shore is part of the shape it sits beside; one 20 px off is not.
    rock = box(101_000, 50_000, 104_000, 53_000)
    islet = box(120_000, 50_000, 123_000, 53_000)
    shapes = MultiPolygon([MAINLAND, rock, islet])
    assert _covers(contour_shapes(shapes, MPP, DEFAULT_SPEC), rock)
    after = contour_shapes(shapes, MPP, DEFAULT_SPEC, shapes, None)
    assert not _covers(after, rock) and _covers(after, islet)


def test_rings_whose_lines_would_overlap_merge_and_a_lone_ring_keeps_its_shape():
    # Rule 3: two islets whose rings are 1 px apart - their lines, 2.4 px wide, would overlap - draw one ring.
    a = box(200_000, 50_000, 203_000, 53_000)
    b = box(218_000, 50_000, 221_000, 53_000)               # rings 15 km apart edge to edge, less 2 x 7 km
    lone = box(300_000, 50_000, 303_000, 53_000)
    shapes = MultiPolygon([MAINLAND, a, b, lone])
    assert len(contour_shapes(shapes, MPP, DEFAULT_SPEC)) == 3
    after = contour_shapes(shapes, MPP, DEFAULT_SPEC, shapes, None)
    assert len(after) == 2
    assert any(ring.contains(a) and ring.contains(b) for ring in after)
    alone = [ring for ring in after if ring.contains(lone)][0]
    assert alone.equals(lone.buffer(7 * MPP))


def test_an_island_in_a_lake_across_the_border_is_not_ringed():
    # The lake crosses the region's edge, so punching leaves a bay, not a hole; the dataset covers the lake.
    lake = box(80_000, 40_000, 120_000, 60_000)
    island = box(88_500, 48_500, 91_500, 51_500)
    punched = MultiPolygon([MAINLAND.difference(lake), island])
    assert _covers(contour_shapes(punched, MPP, DEFAULT_SPEC), island)
    assert not _covers(contour_shapes(punched, MPP, DEFAULT_SPEC, MAINLAND), island)


def test_an_island_in_a_hole_the_dataset_draws_is_not_ringed():
    dataset = MultiPolygon([MAINLAND.difference(LAKE), LAKE_ISLAND])
    assert not _covers(contour_shapes(dataset, MPP, DEFAULT_SPEC, dataset), LAKE_ISLAND)


def test_a_region_of_panel_rings_alone_is_still_ringed():
    # Likoma and Chizumulu are the card: islands of their own in the dataset, no readable part round them.
    islands = MultiPolygon([LAKE_ISLAND, box(54_000, 54_000, 57_000, 57_000)])
    assert len(contour_shapes(islands, MPP, DEFAULT_SPEC, islands)) == len(contour_shapes(islands, MPP,
                                                                                          DEFAULT_SPEC))


# A 33 km region with an island 1.2 km across in a lake, as Natural Earth draws a lake: the island a hole.
# In a 167 m-a-pixel panel its ring runs 1.8 km from the island's centre: within an 11 km lake, across the
# shore of a 2.3 km one.
REGION = box(10.0, 10.0, 10.3, 10.3)
ISLAND = box(10.145, 10.145, 10.156, 10.156)
NARROW = gpd.GeoDataFrame(geometry=[box(10.14, 10.14, 10.161, 10.161).difference(ISLAND)], crs="EPSG:4326")
WIDE = gpd.GeoDataFrame(geometry=[box(10.1, 10.1, 10.2, 10.2).difference(ISLAND)], crs="EPSG:4326")


def test_the_measurement_reads_the_panels_own_water():
    chosen = choose_detail_subject(REGION, 358.0, DEFAULT_SPEC)
    change = panel_ring_change(REGION, chosen, 358.0, NARROW, None, DEFAULT_SPEC)
    # The ring crosses the narrow lake's shore (lake) and reaches the readable land (near).
    assert change == {"rings_before": 1, "rings_after": 0, "changed": True, "rules": ["lake", "near"]}
    # In the wide lake the ring fits, and the rule changes nothing.
    assert panel_ring_change(REGION, chosen, 358.0, WIDE, None, DEFAULT_SPEC) == {
        "rings_before": 1, "rings_after": 1, "changed": False, "rules": []}
    assert not panel_ring_change(REGION, chosen, 358.0, None, None, DEFAULT_SPEC)["changed"]


def test_the_decision_reports_the_change_and_the_panel_draws_differently_only_with_the_rule():
    """`engine.Card.decide` tells `PANEL_RING_OBSERVER` the change on the panel it frames, from the inputs the
    measuring tool's store gives (`Engine.today_inputs`); the panel draws differently only with the rule."""
    from tests.test_off_canvas import decide_synthetic

    region, lakes = REGION, NARROW
    inputs = {"geometry": region, "layers": [], "panel_zoom": None, "lakes": lakes, "panel_water": None}
    seen = []
    render.PANEL_RING_OBSERVER = seen.append
    try:
        plan, _ = decide_synthetic(region, min_canvas_km=3000.0, today_inputs=inputs)
    finally:
        render.PANEL_RING_OBSERVER = None
    assert seen and seen[0]["changed"]
    again, _ = decide_synthetic(region, min_canvas_km=3000.0, today_inputs=inputs)
    assert again["canvases"] == plan["canvases"]        # the observer changes nothing decided

    subject = plan["detail_subject"]
    plain = _draw_panel(region, subject, lakes=lakes)
    assert _draw_panel(region, subject, lakes=lakes) == plain
    assert _draw_panel(region, subject, lakes=lakes, panel_rings=True) != plain


def _draw_panel(geometry, subject, **kwargs):
    """The detail panel alone, as `engine.Card.draw_detail_stored` draws a wrapped card's: the PNG bytes of
    `render._draw_detail_panel` on ``subject``."""
    import io

    import matplotlib.pyplot as plt

    px = 358.0
    fig = plt.figure(figsize=(px / DEFAULT_SPEC.dpi, px / DEFAULT_SPEC.dpi), dpi=DEFAULT_SPEC.dpi)
    try:
        render._draw_detail_panel(fig, geometry, [], DEFAULT_SPEC, [0.0, 0.0, 1.0, 1.0], subject, **kwargs)
        out = io.BytesIO()
        fig.savefig(out, format="png", dpi=DEFAULT_SPEC.dpi, transparent=True)
        return out.getvalue()
    finally:
        plt.close(fig)


def test_the_table_round_trips_and_refuses_a_bad_row(tmp_path):
    path = tmp_path / panelrings.CARDS_FILE
    rows = {"FIN": {"code": "FIN", "changes": "lake,near", "rings_before": "4", "rings_after": "1",
                    "measured": "2026-10-17"}}
    panelrings.write_cards(path, rows)
    assert panelrings.load_cards(path) == rows
    header = "code\tchanges\trings_before\trings_after\tmeasured\n"
    for bad in ("FIN\tlake\tfour\t1\t2026-10-17\n", "FIN\tteleport\t4\t1\t2026-10-17\n"):
        path.write_text(header + bad, encoding="utf-8")
        with pytest.raises(panelrings.PanelRingTableError):
            panelrings.load_cards(path)
    assert tuple(panelrings.RULES) == (*render.PANEL_RING_RULES, "edge")
    assert panelrings.load_cards(tmp_path / "absent.tsv") == {}


def test_only_a_listed_card_carries_the_component():
    row = {"code": "FIN", "changes": "lake", "rings_before": "4", "rings_after": "1", "measured": "2026-10-17"}
    stamp = datastamp.DatasetStamp(world="w", _store=SimpleNamespace(panel_ring_cards={"FIN": row}), _cfg=None)
    fin = RegionCode(value="FIN", level=Level.COUNTRY, country="FIN")
    swe = RegionCode(value="SWE", level=Level.COUNTRY, country="SWE")
    assert stamp.key(swe) == "w"
    assert stamp.key(fin) != "w"
    # Re-measuring moves no key: the component is the rules' version and names alone.
    other = SimpleNamespace(panel_ring_cards={"FIN": {**row, "measured": "2026-11-01", "rings_before": "5"}})
    assert datastamp.DatasetStamp(world="w", _store=other, _cfg=None).key(fin) == stamp.key(fin)


def test_the_edge_rule_keys_only_the_cards_whose_row_names_it():
    from src import datastamp

    plain = datastamp.panel_ring_component()
    assert datastamp.panel_ring_component("lake,near") == plain
    assert datastamp.panel_ring_component("near,edge") != plain


def test_the_panel_as_drawn_is_measured_on_the_water_it_draws():
    """`engine.Card.drawn_ring_change`: a scrap that a channel in the drawn water cuts off the region is measured."""
    from shapely.geometry import LineString
    from wif_map.engine import Card

    region = MultiPolygon([MAINLAND, SEA_ISLAND])
    channel = LineString([(-5_000, 95_000), (5_000, 95_000), (5_000, 105_000)]).buffer(700)

    def change(water):
        card = SimpleNamespace(
            spec=DEFAULT_SPEC, water=lambda view: {"band": water, "union": water},
            target_drawn=lambda view, clip: [region],
            punch=lambda shapes, rows, band: [g if band is None else g.difference(band) for g in shapes],
            target_full=lambda crs: region)
        return Card.drawn_ring_change(card, (region, "EPSG:3857", (-50_000, -50_000, 250_000, 250_000)), 300.0)

    assert not change(None)["changed"]
    cut = change(channel)
    assert cut["changed"] and cut["rings_before"] == 2 and cut["rings_after"] == 1 and "near" in cut["rules"]
