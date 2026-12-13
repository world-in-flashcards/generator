"""The map design sweep's overlay fixes (all ruled 2026-11-20 by Jens Nordmark (@nordmarj)).

- **stray dots**: a detail panel's own water draws only its polygon parts, on the cards
  `engine.PANEL_OWN_WATER_CARDS` lists (the data repo's `card_rulings.tsv`); any other card with such parts raises;
- **ring or frame**: the main map draws the detail frame only where the panel is finer than the map
  and the frame's longer side is at least the ring's diameter - else the ring, never both - on the cards
  `frame_ring_cards.tsv` lists;
- **lines in the overlay**: a stacked card's overlay redraws what the whole map draws above the highlight,
  clipped to the highlight's land grown by `render.above_highlight_reach_px`, each dash running on through the cut;
- **the line-aware shared-base check**: a member losing more than `sharedmaps.LINE_LOSS_MAX_PX` of line shares
  nothing, keyed on its own;
- **the paint-out**: claimed and neutral ground is painted out of the card's own land whatever its size,
  the floor deciding only the hatch and outline; an area passing only the area floor is drawn as a bare outline;
- **the claimed hue**: the claimed hatch and outline are the ring's dark red, one constant;
- **the keys**: the overlay-only parts never reach a frame's base (`prepared.map_key(..., base=True)`).
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import pytest
from PIL import Image
from shapely import get_parts as shapely_parts
from shapely.geometry import LineString, Point, box

from src import engine, frameclip, overlaycards, prepared, sharedmaps
from wif_map import render
from src.codes import Level, RegionCode
from wif_map.render import DEFAULT_SPEC
from src import datasets


# --- stray dots ------------------------------------------------------------------------------------------------

def test_a_listed_panels_own_water_keeps_only_its_polygons():
    mixed = gpd.GeoSeries([box(0, 0, 1, 1).union(Point(5, 5)), LineString([(0, 0), (1, 1)])])
    cards = engine.PANEL_OWN_WATER_CARDS
    listed = sorted(cards)[0]
    kept = render.panel_own_water(mixed, listed, cards)
    assert len(kept) == 1
    assert all(g.geom_type in ("Polygon", "MultiPolygon") for g in kept.values)
    with pytest.raises(render.StrayPanelWater):
        render.panel_own_water(mixed, "XX-UNLISTED", cards)
    clean = gpd.GeoSeries([box(0, 0, 1, 1)])
    assert render.panel_own_water(clean, "XX-UNLISTED", cards) is clean
    assert render.panel_own_water(gpd.GeoSeries([Point(0, 0)]), listed, cards) is None


def test_the_five_cards_with_stray_water_are_listed():
    assert engine.PANEL_OWN_WATER_CARDS == {"BMU.6_1", "BMU.7_1", "BMU.8_1", "BMU.9_1", "MAC"}


def test_a_panels_lake_edges_draw_no_points():
    """A region's boundary only touching its water left points in the lake edges,
    drawn as 8 px dark-red markers on five panels; a listed card keeps the lines only, any other raises."""
    from shapely.geometry import GeometryCollection, LineString, MultiPoint

    mixed = gpd.GeoSeries([GeometryCollection([LineString([(0, 0), (1, 0)]), Point(2, 2)]), MultiPoint([(3, 3), (4, 4)])])
    cards = engine.PANEL_LAKE_EDGE_CARDS
    listed = sorted(cards)[0]
    kept = render.panel_lake_edges(mixed, listed, cards)
    assert len(kept) == 1
    assert all(p.geom_type == "LineString" for g in kept.values for p in shapely_parts(g))
    with pytest.raises(render.StrayPanelLakeEdge):
        render.panel_lake_edges(mixed, "XX-UNLISTED", cards)
    lines = gpd.GeoSeries([LineString([(0, 0), (1, 1)])])
    assert render.panel_lake_edges(lines, "XX-UNLISTED", cards) is lines
    assert render.panel_lake_edges(None, "XX-UNLISTED", cards) is None
    assert render.panel_lake_edges(gpd.GeoSeries([Point(0, 0)]), listed, cards) is None


def test_the_seven_cards_with_lake_edge_points_are_listed():
    assert engine.PANEL_LAKE_EDGE_CARDS == {"BMU.6_1", "BMU.7_1", "BMU.8_1", "BMU.9_1", "MAC", "SGP", "MV-25"}
    assert "panel_lake_edge" in prepared.OVERLAY_ONLY_PARTS


# --- ring or frame ---------------------------------------------------------------------------------------------

def test_the_frame_needs_a_finer_panel_and_the_rings_diameter():
    def frame(side_px, mpp=100.0):
        return box(0, 0, side_px * mpp, side_px * mpp / 2)

    def drawn(outline, ring, detail):
        return render.main_frame_drawn(outline, 100.0, ring, detail, 30.0)

    # A finer panel and a frame wider than the ring: the frame.
    assert drawn(frame(80), 30.0, 10.0)
    # The frame smaller than the ordinary ring's diameter: the ring.
    assert not drawn(frame(59), 30.0, 10.0)
    assert drawn(frame(60), 30.0, 10.0)
    # The panel no finer than the map: no frame, however large.
    assert not drawn(frame(300), 30.0, 100.0)
    assert not drawn(frame(300), 30.0, 150.0)
    # The 8 px floor still holds; with no ring, the floor alone.
    assert not drawn(frame(7), None, 10.0)
    assert drawn(frame(8), None, 10.0)
    assert not drawn(None, 30.0, 10.0)


def test_a_ring_wider_than_the_ordinary_one_keeps_the_frame():
    # "Keep the frame" (ruled 2026-11-22 by Jens Nordmark (@nordmarj)): KI-L's 121 px frame had given way to a 497 px
    # ring, JP-13's 157 px to 418 px, SPM's 11 px to 93 px; the ring replaces a frame only where it is the ordinary one.
    def frame(side_px, mpp=100.0):
        return box(0, 0, side_px * mpp, side_px * mpp / 2)

    assert render.main_frame_drawn(frame(120.6), 100.0, 248.4, 33.0, 30.0)
    assert render.main_frame_drawn(frame(157.0), 100.0, 209.0, 42.0, 30.0)
    assert render.main_frame_drawn(frame(11.1), 100.0, 46.45, 3.0, 30.0)
    # Still under the 8 px floor, or a panel no finer than the map: no frame, whatever the ring.
    assert not render.main_frame_drawn(frame(7), 100.0, 248.4, 33.0, 30.0)
    assert not render.main_frame_drawn(frame(300), 100.0, 248.4, 100.0, 30.0)


def test_no_listed_small_frame_has_a_ring_wider_than_the_ordinary_one():
    rows = overlaycards.load(datasets.resolve("assets/notes") / overlaycards.FRAME_RING)
    wide = sorted(c for c, r in rows.items() if r["why"] == "small" and float(r["ring_px"]) > 60.05)
    assert wide == []
    for code in ("KI-L", "JP-13", "MX-COL", "PT-30", "SB-ML", "SB-TE", "IN-PY", "CL-VS", "AUS.3_1", "SPM", "VN-HP"):
        assert code not in rows


def test_frameclip_leaves_out_a_card_drawing_its_ring():
    record = {"AA-1-m.svg": {"canvases": {
        "main": {"crs": "EPSG:3857", "extent": [0, 0, 1000, 1000], "mpp": 1.0},
        "detail": {"crs": "EPSG:3857", "extent": [900, 400, 1100, 600], "mpp": 0.5}}}}
    assert set(frameclip.measure(record, DEFAULT_SPEC)) == {"AA-1"}
    assert frameclip.measure(record, DEFAULT_SPEC, {"AA-1"}) == {}


def test_the_overlay_tables_round_trip(tmp_path):
    for name, columns in overlaycards.COLUMNS.items():
        path = tmp_path / name
        rows = {"AA-1": {c: ("AA-1" if c == "code" else "1") for c in columns}}
        overlaycards.write(path, rows)
        assert overlaycards.load(path) == rows
    assert overlaycards.load(tmp_path / "absent.tsv") == {}


# --- lines in the overlay --------------------------------------------------------------------------------------

def test_a_cut_line_dashes_on_from_where_it_starts():
    line = [np.array([(0.0, 0.0), (100.0, 0.0)])]
    pieces = render._clip_segments(line, box(40, -1, 120, 1), 2.0)
    assert len(pieces) == 1
    coords, offset = pieces[0]
    assert coords[0][0] == pytest.approx(40.0) and offset == pytest.approx(20.0)   # 40 m at 2 m a pixel
    whole = render._clip_segments(line, box(-1, -1, 200, 1), 2.0)
    assert whole[0][1] == 0.0
    assert render._clip_segments(line, box(500, 500, 600, 600), 2.0) == []
    # matplotlib scales a dash pattern and its offset by the line width.
    assert render._dash_style(2.0, (8.0, 4.0), 6.0) == (3.0, (4.0, 2.0))
    assert render._dash_style(2.0, None) == "solid"


def test_the_above_highlight_clip_is_the_land_grown_by_the_reach():
    reach = render.above_highlight_reach_px(DEFAULT_SPEC)
    assert reach > render.BORDER_LINE_WIDTH_PX / 2
    clip = render.above_highlight_clip([box(0, 0, 10, 10)], 1.0, DEFAULT_SPEC)
    assert clip.bounds == pytest.approx((-reach, -reach, 10 + reach, 10 + reach), abs=1e-6)
    assert render.above_highlight_clip([], 1.0, DEFAULT_SPEC) is None


# --- the line-aware check --------------------------------------------------------------------------------------

def _image(rows):
    return Image.fromarray(np.array(rows, dtype=np.uint8), "RGBA")


def test_the_line_check_counts_line_pixels_the_composite_loses():
    white, red = (255, 255, 255, 255), (224, 90, 71, 255)
    dark, grey = (0x26, 0x26, 0x26, 255), (0x7a, 0x7a, 0x7a, 255)
    rim = (0x80, 0x50, 0x48, 255)    # an anti-aliased rim: no line colour
    whole = _image([[dark] * 20, [grey] * 20, [rim] * 20, [white] * 20])
    assert sharedmaps.line_loss(whole, whole) == 0
    lost = _image([[red] * 20, [grey] * 20, [red] * 20, [white] * 20])
    assert sharedmaps.line_loss(whole, lost) == 20
    assert sharedmaps.line_loss(whole, _image([[red] * 20, [red] * 20, [red] * 20, [white] * 20])) == 40


def test_a_member_losing_a_line_shares_nothing():
    ok = {"diff64": 0.0001, "lines_lost": sharedmaps.LINE_LOSS_MAX_PX}
    assert sharedmaps.shares(ok)
    assert not sharedmaps.shares({**ok, "lines_lost": sharedmaps.LINE_LOSS_MAX_PX + 1})
    assert not sharedmaps.shares({"diff64": 0.0})      # recorded before the line check
    assert not sharedmaps.shares({**ok, "diff64": 0.01})


def test_the_line_check_is_keyed_on_its_own(monkeypatch):
    key = sharedmaps.check_key("card", "base")
    monkeypatch.setattr(sharedmaps, "LINE_CHECK_VERSION", sharedmaps.LINE_CHECK_VERSION + 1)
    assert sharedmaps.check_key("card", "base") != key


# --- the paint-out and the claimed hue -------------------------------------------------------------------------

CRS = "EPSG:3857"


def _shown(*overlays, paint_out=True):
    extent = (-500_000.0, -500_000.0, 500_000.0, 500_000.0)
    lon_lat = [(k, s, gpd.GeoSeries([g], crs=CRS).to_crs(4326).iloc[0]) for k, s, g in overlays]
    return {k: s for k, s, _g in render.overlays_on_canvas(lon_lat, CRS, extent, 1000.0, DEFAULT_SPEC,
                                                           paint_out=paint_out)}


def test_the_floor_decides_the_marks_not_the_paint_out():
    big = box(0, 0, 100_000, 100_000)            # 10,000 px2
    small = box(0, 0, 10_000, 10_000)            # 100 px2: under the area floor
    thin = box(0, 0, 200_000, 2_000)             # 400 px2, 2 px wide: passes the area floor alone
    shown = _shown(("A", "claimed", big), ("B", "claimed", small), ("C", "claimed", thin),
                   ("D", "neutral", small), ("E", "neutral", thin), ("F", "held", small))
    assert shown == {"A": "claimed", "B": "claimed" + render.PAINT_ONLY, "C": "claimed" + render.BARE_ONLY,
                     "D": "neutral" + render.PAINT_ONLY, "E": "neutral" + render.PAINT_ONLY}
    # The floor's own list, for a claim widening a panel.
    assert _shown(("A", "claimed", big), ("B", "claimed", small), paint_out=False) == {"A": "claimed"}


def _draw_one(shown, land, own):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    extent = (0.0, 0.0, 100.0, 100.0)
    fig = plt.figure(figsize=(1, 1), dpi=100)
    try:
        ax = fig.add_axes([0, 0, 1, 1])
        ax.set_axis_off()
        ax.set_xlim(0, 100)
        ax.set_ylim(0, 100)
        ax.add_patch(__import__("matplotlib.patches", fromlist=["Rectangle"]).Rectangle(
            (0, 0), 50, 100, facecolor=DEFAULT_SPEC.highlight_fill, zorder=3))
        render._draw_overlays(ax, shown, extent, 1.0, render.OVERLAY_ZORDER_MAIN, DEFAULT_SPEC, land, own=own)
        ax.set_xlim(0, 100)
        ax.set_ylim(0, 100)
        fig.canvas.draw()
        return np.asarray(fig.canvas.buffer_rgba())[..., :3].copy()
    finally:
        plt.close(fig)


def test_claimed_ground_under_the_floor_is_painted_out_of_the_card_only():
    own, other = box(0, 0, 50, 100), box(50, 0, 100, 100)
    area = box(30, 40, 70, 60)                   # half on the card's land, half on another's
    pixels = _draw_one([("B", "claimed" + render.PAINT_ONLY, area)], [own, other], [own])
    grey = np.array([int(DEFAULT_SPEC.context_fill[i:i + 2], 16) for i in (1, 3, 5)])
    red = np.array([int(DEFAULT_SPEC.highlight_fill[i:i + 2], 16) for i in (1, 3, 5)])
    assert (np.abs(pixels[50, 40].astype(int) - grey) <= 2).all()     # row 50 (y 50), x 40: on the card, painted out
    assert (np.abs(pixels[50, 10].astype(int) - red) <= 2).all()      # the card elsewhere untouched
    assert (pixels[50, 60] == 255).all()                               # another's land: not painted
    # No own land given: nothing painted.
    assert (np.abs(_draw_one([("B", "claimed" + render.PAINT_ONLY, area)], [own], None)[50, 40].astype(int)
                   - red) <= 2).all()


def test_an_area_passing_only_the_area_floor_gets_a_bare_outline():
    own = box(0, 0, 50, 100)
    pixels = _draw_one([("C", "claimed" + render.BARE_ONLY, box(10, 20, 40, 80))], [own], [own])
    hue = np.array([int(render.CLAIMED_COLOUR[i:i + 2], 16) for i in (1, 3, 5)])
    assert (np.abs(pixels[50, 10].astype(int) - hue) <= 40).all()      # its outline, on its left edge
    grey = np.array([int(DEFAULT_SPEC.context_fill[i:i + 2], 16) for i in (1, 3, 5)])
    assert (np.abs(pixels[50, 25].astype(int) - grey) <= 2).all()      # inside, painted out, no hatch


def test_the_claimed_hatch_and_outline_are_the_rings_dark_red():
    assert render.CLAIMED_COLOUR == "#7a2318" == DEFAULT_SPEC.highlight_ring_color
    assert render.CLAIMED_HATCH[2] == render.CLAIMED_OUTLINE[0] == render.CLAIMED_COLOUR


def test_a_paint_out_alone_weights_no_line():
    land = [box(0, 0, 10, 10)]
    far = box(100, 100, 110, 110)
    alone = render.own_ground(land, [("B", "claimed" + render.PAINT_ONLY, far)])
    assert alone.equals(render.own_ground(land, []))
    assert not render.own_ground(land, [("A", "claimed", far)]).equals(alone)


# --- the keys --------------------------------------------------------------------------------------------------

def _plan(card_parts: dict) -> prepared.Plan:
    cp = prepared.CountryPlan("AAA", [], {"digest": "c"}, {"digest": "u"}, None, [])
    return prepared.Plan(Path("."), {"digest": "w"}, {"digest": "s"}, False, False, {"AAA": cp}, card_parts)


def test_the_overlay_only_parts_never_reach_a_base():
    code = RegionCode(value="AA-1", level=Level.ADM1, country="AAA")
    parts = [("base", "b"), ("frame_span", "f")]
    plain = _plan({code.value: parts})
    assert prepared.map_key(plain, code) == prepared.map_key(plain, code, base=True)
    for name in prepared.OVERLAY_ONLY_PARTS:
        assert name in prepared.MAP_PARTS
        listed = _plan({code.value: [*parts, (name, "x")]})
        assert prepared.map_key(listed, code) != prepared.map_key(plain, code)
        assert prepared.map_key(listed, code, base=True) == prepared.map_key(plain, code, base=True)


def test_a_coarse_panel_card_is_ringed_only_with_an_ordinary_ring():
    """Ruled 2026-11-20 by Jens Nordmark (@nordmarj): where the panel is no finer than the map, the ring is drawn only
    at its ordinary size (BS-BI's 384 px ring is not)."""
    from wif_map import render
    spec = render.RenderSpec()
    assert render.panel_coarse(100.0, 100.0) and not render.panel_coarse(100.0, 50.0) and not render.panel_coarse(1, None)
    assert render.coarse_ring_drawn(spec.highlight_ring_px, spec)
    assert not render.coarse_ring_drawn(192.0, spec)
    assert not render.coarse_ring_drawn(None, spec)
