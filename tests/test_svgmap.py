"""The lean SVG writer (`wif_map.svgmap`): what it must keep from the PNG - holes, shared
borders, every path's own fill and stroke, Agg's snapping - and what it must not do: part neighbours, change its
bytes between runs, or draw approximately what the maps never use."""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET

import numpy as np
import pytest
import shapely
from shapely.geometry import Polygon

from src import engine
from wif_map import render, svgmap

matplotlib = pytest.importorskip("matplotlib")
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402


def _figure(draw, size=(2, 2), dpi=100, limits=(0, 100)):
    fig = plt.figure(figsize=size, dpi=dpi)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(*limits)
    ax.set_ylim(*limits)
    ax.axis("off")
    draw(ax)
    return fig


def _svg(fig, lean=True) -> str:
    buf = io.BytesIO()
    try:
        svgmap.save(fig, buf, lean=lean, dpi=fig.dpi, transparent=True)
    finally:
        plt.close(fig)
    return buf.getvalue().decode("utf-8")


def _paths(svg: str) -> list[str]:
    return [e.get("d") for e in ET.fromstring(svg).iter("{http://www.w3.org/2000/svg}path")]


def _subpaths(d: str) -> list[np.ndarray]:
    """Absolute grid points of each subpath of relative path data (`m` then implicit line-tos, `z`, `h0`)."""
    out, cur = [], np.zeros(2, dtype=np.int64)
    for sub in re.findall(r"m[^m]*", d):
        nums = np.array([int(v) for v in re.findall(r"-?\d+", sub.rstrip("z").replace("h0", ""))]).reshape(-1, 2)
        pts = np.cumsum(np.vstack([cur, nums]), axis=0)[1:]
        out.append(pts)
        cur = pts[0] if sub.endswith(("z", "h0")) else pts[-1]
    return out


def _wiggle(n=400, amp=0.6):
    """A shared border: a vertical line at x = 50 with sub-pixel wiggles Douglas-Peucker will thin."""
    y = np.linspace(10, 90, n)
    return np.c_[50 + amp * np.sin(y * 3.1), y]


def test_neighbours_share_every_vertex_of_their_simplified_border():
    """Douglas-Peucker ring by ring parts two units that share a border; arc by arc it cannot.
    Both squares' rings, simplified, hold the same points along the shared run (this border, simplified ring by
    ring, keeps 217 points in one and 219 in the other)."""
    y = np.linspace(10, 90, 400)
    edge = np.c_[50 + 3 * np.sin(y / 7) + np.random.default_rng(3).normal(0, 0.12, len(y)), y]
    west = Polygon(np.vstack([[[10, 10]], edge, [[10, 90]]]))
    east = Polygon(np.vstack([edge, [[90, 90]], [[90, 10]]]))
    # Translucent, so each stays its own path (an opaque layer writes the border once: the test below).
    fig = _figure(lambda ax: engine.draw_polygons(ax, [west, east], "#dddddd", "#888888", 0.55, 0.5, 1))
    d_west, d_east = _paths(_svg(fig))
    shared = []
    for d in (d_west, d_east):
        (pts,) = _subpaths(d)
        on_edge = pts[np.abs(pts[:, 0] / svgmap.UNITS - 100) < 10]       # x = 50 is 100 px; the corners 80 px off
        shared.append({tuple(p) for p in on_edge})
        assert 100 < len(on_edge) < len(edge)                             # the run, simplified
    assert shared[0] == shared[1]


def _three_units():
    """Three opaque units meeting at a triple point, one with a lake holding an enclave of another, and an island
    of its own."""
    t = np.linspace(0, 2 * np.pi, 120, endpoint=False)
    lake = np.c_[30 + 9 * np.cos(t) + 0.4 * np.sin(7 * t), 70 + 9 * np.sin(t)]
    enclave = np.c_[30 + 4 * np.cos(t), 70 + 4 * np.sin(t)]
    edge = _wiggle(amp=1.5)
    k = int(np.argmin(np.abs(edge[:, 1] - 50)))           # the triple point, on the wiggly border
    tx, ty = edge[k]
    west = Polygon(np.vstack([[[10, 10]], edge, [[10, 90]]]), [lake])
    north = Polygon(np.vstack([edge[k:], [[90, 90]], [[90, ty]]]))
    south = Polygon(np.vstack([edge[:k + 1], [[90, ty]], [[90, 10]]]))
    island = Polygon([(94, 94), (97, 95), (95, 98)])
    return [shapely.geometry.polygon.orient(p, 1.0) for p in (west, north, south, Polygon(enclave), island)]


def test_an_opaque_layer_writes_a_shared_border_once():
    """An opaque, round-joined layer is its union's outline, filled and stroked, and each border two of its shapes
    share stroked once with round caps (`svgmap._dissolve`), then again through a `<use>` at
    `INNER_BORDER_PASS`, as Agg inks a border both neighbours stroke darker than an outline: no grid point is
    written by both, and the border inside the union lies only in the borders' path. Outlines whose boxes are
    apart share a path (`svgmap._batched`): the enclave, in the lake's box, does not join the union's; the
    island joins the enclave's."""
    fig = _figure(lambda ax: engine.draw_polygons(ax, _three_units(), "#dddddd", "#888888", 0.55, None, 1))
    root = ET.fromstring(_svg(fig))
    paths = list(root.iter("{http://www.w3.org/2000/svg}path"))
    (borders,) = [e for e in paths if e.get("stroke-linecap") == "round"]
    outlines = [e for e in paths if e is not borders]
    assert borders.get("fill") == "none" and [len(_subpaths(e.get("d"))) for e in outlines] == [2, 2]
    (use,) = root.iter("{http://www.w3.org/2000/svg}use")
    assert use.get("href") == "#" + borders.get("id")
    assert use.get("stroke-opacity") == svgmap._num(svgmap.INNER_BORDER_PASS)
    loops, arcs = [q for e in outlines for q in _subpaths(e.get("d"))], _subpaths(borders.get("d"))
    on_loops = {tuple(p) for q in loops for p in q}
    inside = [tuple(p) for q in arcs for p in q[1:-1]]
    assert inside and not on_loops & set(inside)


def _against_agg(draw) -> np.ndarray:
    """How far resvg drawing the lean SVG of a figure lands from Agg's PNG of it: the largest channel difference per
    pixel, both on white."""
    resvg = pytest.importorskip("resvg_py")
    from PIL import Image

    png = io.BytesIO()
    fig = _figure(draw)
    fig.savefig(png, format="png", dpi=fig.dpi, transparent=True)
    plt.close(fig)
    svg = _svg(_figure(draw))

    def white(data):
        im = Image.open(io.BytesIO(data)).convert("RGBA")
        return np.asarray(Image.alpha_composite(Image.new("RGBA", im.size, "white"), im).convert("RGB"), np.int16)

    a = white(png.getvalue())
    b = white(bytes(resvg.svg_to_bytes(svg_string=svg, height=a.shape[0])))
    return np.abs(a - b).max(axis=2)


def test_an_opaque_layer_draws_what_agg_draws():
    """The dissolved layer, rasterised by resvg, against the PNG of the same figure: the fills and strokes land
    where Agg puts them - only antialiasing differs, and the second pass's approximation of Agg's double inking
    on a dark border wiggling every 4 px (2 pixels off by 64 or more; the writer that kept every path apart, 0)."""
    diff = _against_agg(lambda ax: engine.draw_polygons(ax, _three_units(), "#dddddd", "#333333", 0.75, None, 1))
    assert (diff >= 64).sum() <= 2 and (diff >= 16).mean() < 0.02


def test_a_later_shape_hides_a_dissolved_border_as_in_agg():
    """A shape drawn after its neighbours in the same style covers the border they share in Agg; the dissolve draws
    its borders after every fill, so a shape a later one overlaps is left out of it (`svgmap._overlapping`) - and
    the later one, overlapped by nothing after it, is still dissolved (Benin's departments over Benin: else the
    buried borders print as dashes)."""
    cover = Polygon([(35, 30), (70, 30), (70, 75), (35, 75)])

    def draw(ax):
        engine.draw_polygons(ax, _three_units() + [shapely.geometry.polygon.orient(cover, 1.0)],
                             "#dddddd", "#333333", 0.75, None, 1)

    diff = _against_agg(draw)
    assert (diff >= 64).sum() <= 2 and (diff >= 16).mean() < 0.02


def test_a_border_two_neighbours_draw_apart_still_inks():
    """Two neighbours that share their ends but not the vertices between - one runs straight, the other through a
    point on the same line - keep their own arcs there, both simplified to one segment, so the union's outline runs
    out and back along it: a loop of two points, which has no area but inks its stroke as both outlines did (BJ-DO:
    dropping such loops loses a sliver's border)."""
    p0, p, q, q0 = (18, 39), (20, 40), (80, 70), (82, 71)
    sliver = Polygon([p0, p, q, q0, (82, 69), (18, 37)])
    above = Polygon([p0, p, (50, 55), q, q0, (82, 95), (18, 95)])
    shapes = [shapely.geometry.polygon.orient(g, 1.0) for g in (sliver, above)]
    diff = _against_agg(lambda ax: engine.draw_polygons(ax, shapes, "#dddddd", "#333333", 0.75, None, 1))
    assert (diff >= 64).sum() <= 2 and (diff >= 16).mean() < 0.02


def test_a_hole_stays_a_hole_and_keeps_its_winding():
    """Simplification never turns a ring round: a lake keeps the opposite winding to its shore, so the nonzero fill
    leaves it open, as in the PNG."""
    t = np.linspace(0, 2 * np.pi, 300, endpoint=False)
    lake = np.c_[50 + 20 * np.cos(t) + 0.3 * np.sin(9 * t), 50 + 20 * np.sin(t)]
    land = shapely.geometry.polygon.orient(Polygon([(5, 5), (95, 5), (95, 95), (5, 95)], [lake]), 1.0)
    fig = _figure(lambda ax: engine.draw_polygons(ax, [land], "#ff0000", "none", 0, None, 1))
    (d,) = _paths(_svg(fig))
    shell, hole = _subpaths(d)

    def signed(r):
        x, y = r[:, 0].astype(float), r[:, 1].astype(float)
        return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))

    assert signed(shell) * signed(hole) < 0
    assert len(hole) < len(lake)


def test_a_shape_smaller_than_its_outline_is_one_round_dot():
    """An islet whose box is smaller than the stroke drawn round it prints as a dot of the stroke's
    width and colour; islets of one layer in one pixel are one dot; a larger island stays a ring."""
    def islet(x, y, r=0.05):      # a diamond: a rectilinear square would be snapped to the pixel grid, as in Agg
        return Polygon([(x - r, y), (x, y - r), (x + r, y), (x, y + r)])

    shapes = [islet(20.2, 20.2), islet(20.22, 20.22), islet(70.2, 70.2),
              Polygon([(40, 40), (60, 40), (60, 60), (40, 60)])]
    fig = _figure(lambda ax: engine.draw_polygons(ax, shapes, "#dddddd", "#333333", 1.1, None, 1))
    root = ET.fromstring(_svg(fig))
    dots = [e for e in root.iter("{http://www.w3.org/2000/svg}path") if e.get("stroke-linecap") == "round"]
    rings = [e for e in root.iter("{http://www.w3.org/2000/svg}path") if e.get("stroke-linecap") is None]
    assert len(dots) == 1 and dots[0].get("fill") == "none"
    assert len(_subpaths(dots[0].get("d"))) == 2
    assert len(rings) == 1 and len(_subpaths(rings[0].get("d"))) == 1


def test_a_dot_spans_its_islet_as_the_outline_did():
    """A dot drawn as a point would print an elongated islet smaller than its outline did (the Maldives' atolls would
    come out faint); drawn along the islet's longest span it covers the islet's length plus the stroke's width."""
    islet = Polygon([(49.6, 50), (50, 49.98), (50.4, 50), (50, 50.02)])       # 1.6 px long, 0.08 px high
    fig = _figure(lambda ax: engine.draw_polygons(ax, [islet], "#dddddd", "#333333", 1.5, None, 1))
    (dot,) = [e for e in ET.fromstring(_svg(fig)).iter("{http://www.w3.org/2000/svg}path")
              if e.get("stroke-linecap") == "round"]
    (pts,) = _subpaths(dot.get("d"))
    assert len(pts) == 2
    assert abs(pts[1][0] - pts[0][0]) == round(1.6 * svgmap.UNITS) and pts[1][1] == pts[0][1]


def test_every_path_stays_its_own_element_in_its_layers_style():
    """Translucent paths compound in Agg because each is drawn on its own; so here each is its own `<path>`, under
    one `<g>` carrying the layer's fill, alpha and stroke."""
    a, b = Polygon([(10, 10), (60, 10), (60, 60), (10, 60)]), Polygon([(40, 40), (90, 40), (90, 90), (40, 90)])
    fig = _figure(lambda ax: engine.draw_polygons(ax, [a, b], "#3366cc", "#112233", 0.75, 0.4, 1))
    root = ET.fromstring(_svg(fig))
    groups = [g for g in root.iter("{http://www.w3.org/2000/svg}g") if g.get("fill") == "#3366cc"]
    assert len(groups) == 1
    g = groups[0]
    assert g.get("fill-opacity") == "0.4" and g.get("stroke-opacity") == "0.4" and g.get("stroke") == "#112233"
    assert len(list(g)) == 2


def test_paths_apart_share_a_path_and_overlapping_ones_do_not():
    """`svgmap._batched`: one `<path>` inks an overlap once, so translucent paths share one only while their boxes,
    grown by the stroke, stay apart - two squares apart are one path, a third overlapping the second starts another."""
    squares = [Polygon([(10, 10), (30, 10), (30, 30), (10, 30)]), Polygon([(60, 60), (80, 60), (80, 80), (60, 80)]),
               Polygon([(70, 70), (90, 70), (90, 90), (70, 90)])]
    fig = _figure(lambda ax: engine.draw_polygons(ax, squares, "#3366cc", "#112233", 0.75, 0.4, 1))
    assert [len(_subpaths(d)) for d in _paths(_svg(fig))] == [2, 1]


def test_a_rectilinear_frame_is_snapped_as_agg_snaps_it():
    """A panel's frame lies on pixel centres for an odd stroke width (Agg's `PathSnapper`), so it draws crisp."""
    fig = _figure(lambda ax: ax.plot([20.3, 80.3, 80.3, 20.3, 20.3], [20.3, 20.3, 80.3, 80.3, 20.3],
                                     color="#7a1f1f", linewidth=1.0 * 72 / 100))
    (d,) = _paths(_svg(fig))
    (pts,) = _subpaths(d)
    assert ((pts % svgmap.UNITS) == svgmap.UNITS // 2).all()


def test_the_same_figure_is_the_same_bytes():
    def draw(ax):
        engine.draw_polygons(ax, [Polygon(np.vstack([_wiggle(), [[90, 90]], [[90, 10]]]))], "#dddddd", "#888888",
                             0.55, None, 1)
        engine.draw_lines(ax, [shapely.LineString(_wiggle(amp=2.0) - [20, 0])], "#4d4d4d", 0.7, None, 2)

    assert _svg(_figure(draw)) == _svg(_figure(draw))


def test_without_the_rules_every_vertex_is_kept_on_the_grid():
    edge = _wiggle()
    fig = _figure(lambda ax: engine.draw_lines(ax, [shapely.LineString(edge)], "#000000", 0.7, None, 1))
    (d,) = _paths(_svg(fig, lean=False))
    (pts,) = _subpaths(d)
    grid = np.rint(np.c_[edge[:, 0] * 2, 200 - edge[:, 1] * 2] * svgmap.UNITS).astype(np.int64)
    keep = np.concatenate([[True], np.any(grid[1:] != grid[:-1], axis=1)])
    assert np.array_equal(pts, grid[keep])


def test_what_the_maps_never_draw_is_refused():
    from matplotlib.patches import Rectangle

    fig = _figure(lambda ax: ax.add_patch(Rectangle((10, 10), 50, 50, hatch="//", facecolor="#ffffff")))
    with pytest.raises(NotImplementedError, match="hatch"):
        _svg(fig)
    fig = _figure(lambda ax: ax.imshow(np.zeros((4, 4)), extent=(0, 100, 0, 100)))
    with pytest.raises(NotImplementedError, match="image"):
        _svg(fig)


def test_the_constants_are_render_constants():
    assert svgmap.UNITS * render.LEAN_SVG_GRID_PX == pytest.approx(1.0)
    assert render.LEAN_SVG_SIMPLIFY_PX > render.LEAN_SVG_GRID_PX


def test_tagged_regions_are_each_their_own_fill_and_draw_the_same_pixels():
    """The click card's question base (`Card.tag_regions`): each shape's fill is its own `<path class="rg"
    data-code>`, unstroked, the group's outline stroked after it and the shared borders as before; rasterised, the
    tagged layer is the untagged one's pixels but for antialiasing along the seams the borders cover."""
    resvg = pytest.importorskip("resvg_py")
    from PIL import Image

    tags = ["W", "N", "S", None, "N"]                # the enclave untagged; the island one of "N"'s pieces

    def draw(tagged):
        return lambda ax: engine.draw_polygons(ax, _three_units(), "#dddddd", "#333333", 0.75, None, 1,
                                               tags if tagged else None)

    plain, tagged = _svg(_figure(draw(False))), _svg(_figure(draw(True)))
    assert "data-code" not in plain
    regions = [e for e in ET.fromstring(tagged).iter("{http://www.w3.org/2000/svg}path") if e.get("data-code")]
    assert sorted(e.get("data-code") for e in regions) == ["N", "N", "S", "W"]
    assert all(e.get("class") == "rg" and e.get("stroke") == "none" for e in regions)

    def raster(svg):
        return np.asarray(Image.open(io.BytesIO(bytes(resvg.svg_to_bytes(svg_string=svg, height=200)))), np.int16)

    diff = np.abs(raster(plain) - raster(tagged)).max(axis=2)
    assert (diff >= 64).sum() == 0
