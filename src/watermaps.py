"""The physical features' maps: each water on its own map, and the tap maps many waters share.

**A water's own map** (`WaterCard`) is the map engine's card with a water for its target. The water fills half of the
map's longer side, but the map is never under 3,000 km wide nor, unless the water itself needs it, over 18,000 (ruled
2026-12-26 by Jens Nordmark (@nordmarj)); beside it the engine's locator, and its close-up and ring where the water is
small. A sea lies under the land, so its shore is the land's; a lake lies over it, the borders that cross it on top. No
maritime border is drawn. Files are named for the feature's key, ``P000123-m.svg``.

**A tap map** (`tap_map`) shows every water in the frame of one of the country cards' shared region maps (ruled the same
day), ``M49-039-w.svg``, or the five oceans on one world map, ``WLD-w.svg``. In drawing order: the seas, invisible until
picked, the larger first, so the smallest sea under a tap is the topmost; the land, whose empty code answers nothing; the
lakes. Each water's path carries its code, its name and the codes of the waters it lies in (`wif_deck.physical`)."""

from __future__ import annotations

import dataclasses
import hashlib
import html
import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyproj
import shapely
from wif_map import engine as E
from wif_map import render as R
from wif_map import store as P

# Part of every cache key: raise it whenever the drawing below changes.
DRAWING = "1"
SHARE = 0.5                     # of the map's longer side, the water
FLOOR_KM, CAP_KM = 3000, 18000  # how wide a map is, at least and at most
TAP_ZOOM = 4                    # what a first tap on a region's map opens: a quarter of it each way
TAP_SIMPLIFY_PX = 0.2           # the tap map's shores, sharp still when zoomed
TAP_MIN_PX = 0.5                # an island or a lake smaller than this across is left off a tap map
WORLD_STEM = "WLD"
WORLD_CRS = "+proj=eqearth +lon_0=11 +ellps=WGS84"   # 11 E: the edge runs through the Bering Strait, cutting no land mass
WORLD_WIDTH = 1200
WORLD_VERTICES = 60000
LAND_FILL, LAND_EDGE, LAND_LINE = "#dcdcdc", "#a8a8a8", 0.73


@dataclass
class Water:
    """One feature to draw: its key, code and name, whether it is a lake, its outline in lon/lat, the codes of the
    waters it lies in, and the world layer's own lake it replaces, if any."""

    key: str
    code: str
    name: str
    lake: bool
    geom: object
    inside: tuple = ()
    old: object = None


def projected(geom, crs):
    return P.areal(shapely.make_valid(P.project_geoms([P.heal(geom)[0]], crs)[0]))


class _Lists:
    """No listed rule applies to a water."""

    panel_water = panel_zoom = {}
    gap_lake_countries = panel_own_water_cards = panel_lake_edge_cards = frozenset()

    def flags(self, code):
        return {}


class _NoCountry:
    """The country entry a water does not have: the world layer whole, nothing dropped or cut."""

    world_drop = ()
    world_cut = gap = siblings = own = own_waters = own_waters_raw = None
    own_of, added = {}, {}
    gap_parts = cut_crossings = gap_crossings = sib_crossings = own_crossings = None


def host(store: Path) -> E.Engine:
    """The engine on the prepared store ``store`` (`build/store`), of which only the world's entry is read."""
    from .worldreads import Entries

    return E.Engine(R.DEFAULT_SPEC, Entries(store), _Lists())


class WaterCard(E.Card):
    """The engine's card, a water its target."""

    def __init__(self, eng, water: Water):
        self.eng, self.spec, self.code, self.iso3, self.w = eng, eng.spec, water.key, None, water
        self.pc = self.sc = _NoCountry()
        self.is_country = True
        self.geom, self.lake = P.heal(water.geom)[0], water.lake
        self.card = {"geometry": water.geom, "healed": self.geom, "eez": False, "added_lakes": [], "is_country": True}
        self.overlays = self.border_lines = None
        self._water, self._pieces, self._view_pieces, self._replaced, self._as_sibling = {}, {}, {}, None, False
        self.region_question = False

    def replaced(self):
        return frozenset()

    def zone_polys(self, view):
        return np.zeros(0, dtype=object), np.zeros(0, dtype=np.int64)

    def target_on(self, view):
        g, b = projected(self.w.geom, view.crs), self.w.geom.bounds
        if b[0] <= -179.99 and b[2] >= 179.99:            # cut at 180 degrees in its source: the halves are one water
            g = shapely.buffer(shapely.buffer(g, view.mpp, join_style="mitre"), -view.mpp, join_style="mitre")
        if not self.lake:          # a sea's islands are the land drawn over it, never its own holes: two coasts would show
            g = shapely.union_all([shapely.Polygon(p.exterior) for p in shapely.get_parts(g) if p.geom_type == "Polygon"])
        else:                      # an island under about 3 px across is only its own two shorelines: a dark knot
            least = 9 * view.mpp ** 2
            g = shapely.union_all([shapely.Polygon(p.exterior, [h for h in p.interiors if shapely.Polygon(h).area >= least])
                                   for p in shapely.get_parts(shapely.make_valid(g)) if p.geom_type == "Polygon"])
        g = P.areal(shapely.make_valid(shapely.simplify(g, view.tolerance)))
        return P.areal(shapely.clip_by_rect(g, *view.padded()))

    def frame(self) -> tuple:
        """``(crs, extent, width, height)`` of the main map (`SHARE`, `FLOOR_KM`, `CAP_KM`)."""
        crs = R.projection_for(self.w.geom)
        b = projected(self.w.geom, crs).bounds
        ext, w, h = R._canvas(b, dataclasses.replace(self.spec, pad_fraction=(1 / SHARE - 1) / 2))
        ext = R.widen_to_minimum(ext, FLOOR_KM)
        cap = max(CAP_KM, 1.1 * max(b[2] - b[0], b[3] - b[1]) / 1000)
        if ext[2] - ext[0] > cap * 1000:
            ext = R._scale_extent(ext, cap * 1000 / (ext[2] - ext[0]))
        crs, ext = R.recentre(ext, crs)
        return crs, ext, w, h

    def plan(self) -> dict:
        spec = self.spec
        crs, extent, w, h = self.frame()
        mpp = (extent[2] - extent[0]) / w
        main = P.View("main", crs, extent, mpp)
        size = E.visible_size(P.areal(shapely.make_valid(shapely.clip_by_rect(self.target_on(main), *extent))), extent, mpp)
        radius = R.ring_radius_px(size, size, w, h, spec)
        _, panel_px = R.panel_size_px(h, spec)
        unreadable = R.renders_too_small(size, spec, spec.detail_min_px, spec.detail_min_area_px)
        subject = None
        if unreadable or R.renders_too_small(size, spec, spec.detail_min_px, spec.detail_offer_area_px):
            subject = R.choose_detail_subject(self.w.geom, panel_px, spec, extent[2] - extent[0],
                                              **({} if unreadable else {"map_mpp": mpp}))
        lon, lat = R.spherical_centroid(self.w.geom)
        lcrs, cx, cy = R.centred_on(lon, lat), 0.0, 0.0
        if R.is_polar(lcrs):
            at = P.project_geoms([shapely.Point(lon, lat)], lcrs)[0]
            cx, cy = at.x, at.y
        lw = P.locator_extent_m(projected(self.w.geom, lcrs).area, spec, extent[2] - extent[0])
        locator = (lcrs, (cx - lw / 2, cy - lw / 2, cx + lw / 2, cy + lw / 2), (cx, cy),
                   (lon, lat, lw / 2000 * math.sqrt(2) * 1.05))
        return {"main": main, "width_px": w, "height_px": h, "size": size, "radius": radius, "detail": subject,
                "locator": locator, "layout": R.card_layout(w, h, subject is not None, True, spec)}

    def edge_width(self, geoms, view, share=0.3, least=0.2) -> float:
        """The outline's width: the engine's, thinner where a shore is so long for the water inside it that the line would
        take more than ``share`` of it (a reservoir of many arms, drawn small)."""
        lw = self.spec.highlight_linewidth
        ink = sum(shapely.length(geoms)) * lw * self.spec.dpi / 72 * view.mpp
        return lw * max(least, min(1.0, share * sum(shapely.area(geoms)) / ink)) if ink else lw

    def _land(self, view, water):
        """The world layer on ``view``, its lakes punched, the lake this water's outline replaces filled again:
        ``(polygons, their rows, punched, border lines, the old lake)``."""
        polys, rows, keys = self.world_polys(view)
        polys, rows, keys = self.fill_back(view, polys, rows, keys)
        old = None
        if self.w.old is not None:
            old = P.explode_polygons([shapely.buffer(projected(self.w.old, view.crs), 1.2 * view.mpp)])
        return polys, rows, self.punch(polys, rows, water["band"]), self.layer_lines(view, keys, polys, water), old

    def paint(self, ax, view, water, over=False, z=1) -> None:
        """Land, borders and the water, on one axes. ``over``: a ringed strait goes over the land, whose stroke would
        hide it."""
        spec = self.spec
        style = R._context_style(R.WORLD, spec)
        fill, edge, lw = style["facecolor"], style["edgecolor"], style["linewidth"]
        polys, rows, punched, borders, old = self._land(view, water)
        E.draw_polygons(ax, punched, fill, edge, lw, None, z)
        E.draw_lines(ax, borders, edge, lw, None, z)
        t = P.explode_polygons([self.target_on(view)])
        if old is not None:
            E.draw_polygons(ax, old, fill, "none", None, None, z + 1)
            cut = [shapely.intersection(g, shapely.union_all(old)) for g in borders]
            E.draw_lines(ax, [g for g in cut if not g.is_empty], edge, lw, None, z + 1.1)
        at = z + 2 if self.lake or over else z - 0.5
        if self.lake:
            width = self.edge_width(t, view)
            E.draw_polygons(ax, t, spec.highlight_fill, spec.highlight_edge, width, None, at)
            if len(polys):
                E.draw_lines(ax, self.crossings(t, view, polys, rows, borders), spec.highlight_edge,
                             min(width, 0.5 * spec.highlight_linewidth), None, at + 1)
        else:                       # a sea's own line only where it runs in open water: elsewhere its shore is the land's
            E.draw_polygons(ax, t, spec.highlight_fill, "none", None, None, at)
            cover = E.seaside_cover(list(punched), view.mpp)
            if cover is not None:   # the two coasts, the land's and the sea's own, lie up to a few pixels apart
                cover = shapely.buffer(cover, 3 * view.mpp, quad_segs=1)
            line = E.seaside_lines(t, cover) if cover is not None else [shapely.boundary(g) for g in t]
            E.draw_lines(ax, [g for g in shapely.get_parts(line) if g.length > 6 * view.mpp], spec.highlight_edge,
                         spec.highlight_linewidth, None, at)
        self.draw_shelves(ax, view, water, z + 1.5)

    @staticmethod
    def crossings(t, view, polys, rows, borders) -> list:
        """The borders in a lake: the store's own crossings, and the edges two countries share there where it has none."""
        inner = shapely.union_all(t).buffer(-view.mpp)
        stored = shapely.union_all([shapely.intersection(g, inner) for g in borders])
        lines = [stored]
        near = {int(r): shapely.union_all(shapely.make_valid(polys[rows == r]))
                for r in np.unique(rows[shapely.intersects(polys, inner)])}
        for r in near:
            for q in near:
                if r < q:
                    shared = shapely.intersection(shapely.boundary(near[r]), shapely.buffer(near[q], 0.6 * view.mpp))
                    lines.append(shapely.difference(shared, shapely.buffer(stored, 3 * view.mpp)))
        lines = [shapely.intersection(g, inner) for g in lines]
        return [g for g in lines if not g.is_empty]

    def draw_map(self, out: Path) -> None:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from wif_map import svgmap

        spec, plan = self.spec, self.plan()
        lay, main = plan["layout"], plan["main"]
        width, height = lay["width"], plan["height_px"]
        fig = plt.figure(figsize=(width / spec.dpi, height / spec.dpi), dpi=spec.dpi)
        ax = fig.add_axes([0, 0, plan["width_px"] / width, 1])
        ax.set_axis_off()
        ax.set_aspect("equal")

        def limits(a, e):
            a.set_xlim(e[0], e[2])
            a.set_ylim(e[1], e[3])

        limits(ax, main.extent)
        self.paint(ax, main, self.water(main), over=plan["radius"] is not None)
        limits(ax, main.extent)
        framed = False
        if plan["detail"] is not None:
            subject, dcrs, dext = plan["detail"]
            rect = tuple(lay["detail"])
            outline = R.frame_outline(dext, dcrs, main.crs)
            mpp = (dext[2] - dext[0]) / (rect[2] * width)
            if R.main_frame_drawn(outline, main.mpp, plan["radius"], mpp, spec.highlight_ring_px):
                framed = R._draw_panel_frame(ax, outline, main.mpp, spec, 40)
            dax = R._panel_axes(fig, rect, dext, spec)
            v = P.View("detail", dcrs, dext, mpp, R.detail_reach(subject, dext))
            self.paint(dax, v, self.water(v))
            limits(dax, dext)
        if plan["radius"] is not None and not framed:     # a close-up's frame takes the ring's place, where it is drawn
            R._draw_marker_ring(ax, plan["size"].centre, plan["radius"], main.mpp, spec)
        lcrs, lext, (cx, cy), reach = plan["locator"]
        rect = tuple(lay["locator"])
        lax = R._panel_axes(fig, rect, lext, spec)
        v = P.View("locator", lcrs, lext, (lext[2] - lext[0]) / (rect[2] * width), reach)
        water = self.water(v)
        self.panel_context(lax, v, water, by_role=False, lake_borders=False, detached=False)
        t = P.explode_polygons([self.target_on(v)])
        # a dot only where the water is smaller than it: on a sea it would lie on the red, or on land
        if E.visible_size(self.target_on(v), v.extent, v.mpp).span_px < 2 * spec.inset_marker_px:
            lax.plot([cx], [cy], marker="o", markersize=spec.inset_marker_px * 72 / spec.dpi,
                     markerfacecolor=spec.highlight_fill, markeredgecolor=spec.highlight_edge,
                     markeredgewidth=spec.highlight_linewidth, zorder=5)
        line = self.edge_width(t, v) if self.lake else spec.highlight_linewidth
        E.draw_polygons(lax, t, spec.highlight_fill, spec.highlight_edge, 0.6 * line, None, 6 if self.lake else 0.5)
        self.draw_shelves(lax, v, water, 6.5)
        if main.extent[2] - main.extent[0] < 0.8 * (lext[2] - lext[0]):      # an ocean's own map is the locator again
            R._draw_panel_frame(lax, R.frame_outline(main.extent, main.crs, lcrs), v.mpp, spec, 7)
            limits(lax, lext)
        svgmap.save(fig, Path(out), dpi=spec.dpi, transparent=True, facecolor="none", pad_inches=0)
        plt.close(fig)


# ------------------------------------------------------------------------------------------------- the tap maps


def _d(geom, extent, mpp) -> str:
    """A projected geometry as SVG path data in tenths of a pixel of the map's canvas, relative and closed."""
    out = []
    for poly in shapely.get_parts(geom):
        if poly.geom_type != "Polygon":
            continue
        for ring in (poly.exterior, *poly.interiors):
            c = shapely.get_coordinates(ring)[:-1]
            q = np.column_stack([np.round((c[:, 0] - extent[0]) / mpp * 10), np.round((extent[3] - c[:, 1]) / mpp * 10)]).astype(int)
            keep = np.r_[True, np.any(np.diff(q, axis=0) != 0, axis=1)]
            q = q[keep]
            if len(q) < 3:
                continue
            steps = np.diff(q, axis=0)
            out.append(f"m{q[0][0]} {q[0][1]}" if not out else f"M{q[0][0]} {q[0][1]}")
            out.append("l" + " ".join(f"{x} {y}" for x, y in steps) + "z")
    return "".join(out).replace("m", "M", 1) if out else ""


def _clean(geom, extent, mpp, sea: bool):
    """A projected outline as a tap map draws it: a sea without its islands (the land covers them), cut to the map."""
    if sea:
        geom = shapely.union_all([shapely.Polygon(p.exterior) for p in shapely.get_parts(geom) if p.geom_type == "Polygon"])
    pad = 3 * mpp
    box = (extent[0] - pad, extent[1] - pad, extent[2] + pad, extent[3] + pad)
    g = shapely.make_valid(shapely.simplify(geom, TAP_SIMPLIFY_PX * mpp))
    g = P.areal(shapely.make_valid(shapely.clip_by_rect(g, *box)))
    least = TAP_MIN_PX * mpp
    parts = [p for p in shapely.get_parts(g) if max(p.bounds[2] - p.bounds[0], p.bounds[3] - p.bounds[1]) >= least] if not g.is_empty else []
    return shapely.multipolygons(parts) if parts else None


def on_map(geom, crs):
    """The outline in the map's projection. A wide one is taken in cells of 30 degrees, those on the map's side of the
    globe only: a water round the far side's midpoint would be turned inside out by an azimuthal projection."""
    b = geom.bounds
    if max(b[2] - b[0], b[3] - b[1]) < 40:
        return projected(geom, crs)
    lon0, lat0 = _centre(crs)
    cells = []
    for x in range(-180, 180, 30):
        for y in range(-90, 90, 30):
            cos = (math.sin(math.radians(y + 15)) * math.sin(math.radians(lat0))
                   + math.cos(math.radians(y + 15)) * math.cos(math.radians(lat0)) * math.cos(math.radians(x + 15 - lon0)))
            if cos < math.cos(math.radians(115)):
                continue
            cell = P.areal(shapely.make_valid(shapely.clip_by_rect(geom, x, y, x + 30, y + 30)))
            if not cell.is_empty:
                cells.append(shapely.buffer(projected(shapely.segmentize(cell, 1.0), crs), 500, quad_segs=1))
    return shapely.union_all(cells) if cells else shapely.Polygon()


def _side(water: Water, crs, reach_deg: float) -> bool:
    """Whether any of the water lies within ``reach_deg`` of the map's centre."""
    lon0, lat0 = _centre(crs)
    c = shapely.get_coordinates(water.geom)
    lat, at = np.radians(c[:, 1]), math.radians(lat0)
    cos = np.sin(lat) * math.sin(at) + np.cos(lat) * math.cos(at) * np.cos(np.radians(c[:, 0] - lon0))
    return bool((cos > math.cos(math.radians(reach_deg))).any())


def _centre(crs) -> tuple[float, float]:
    ops = {p.name: p.value for p in pyproj.CRS(crs).coordinate_operation.params}
    lat = next((v for k, v in ops.items() if k.startswith("Latitude of")), 0.0)
    lon = next((v for k, v in ops.items() if k.startswith("Longitude of")), 0.0)
    return lon, lat


def region_tap_map(eng, waters: list[Water], view: tuple) -> str:
    """The SVG of a shared region map's frame, ``view`` (`shared_maps.json`: crs, extent, width, height), as a tap map."""
    crs, extent, width, height = view
    extent = tuple(extent)
    mpp = (extent[2] - extent[0]) / width
    v = P.View("main", crs, extent, mpp)
    seas, lakes, olds = [], [], []
    for w in waters:
        if not _side(w, crs, 95.0):
            continue
        g = _clean(on_map(w.geom, crs), extent, mpp, sea=not w.lake)
        if g is None or shapely.clip_by_rect(g, *extent).is_empty:
            continue
        (lakes if w.lake else seas).append((w, g))
        if w.lake and w.old is not None:
            olds.append(shapely.buffer(projected(w.old, crs), 1.2 * mpp))
    ground = WaterCard(eng, waters[0])
    ground.w = dataclasses.replace(waters[0], old=None)
    water = ground.water(v)
    polys, rows, keys = ground.world_polys(v)
    punched, borders = ground.punch(polys, rows, water["band"]), ground.layer_lines(v, keys, polys, water)
    land = [_clean(g, extent, mpp, sea=False) for g in punched]
    lines = [g for g in borders if not g.is_empty]
    return _svg(extent, mpp, width, height, seas, [g for g in land if g is not None], lines, lakes, olds, TAP_ZOOM)


def _svg(extent, mpp, width, height, seas, land, lines, lakes, olds, zoom) -> str:
    def tags(w):
        return (f'class="wt" data-code="{html.escape(w.code)}" data-name="{html.escape(w.name)}" '
                f'data-in="{" ".join(w.inside)}"')

    seas = sorted(seas, key=lambda t: (-t[1].area, t[0].code))
    lakes = sorted(lakes, key=lambda t: (-t[1].area, t[0].code))
    stroke = f'stroke="{LAND_EDGE}" stroke-width="{LAND_LINE * 10:g}" stroke-linejoin="round"'
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
           f'data-wifq="0 0 {width} {height}" data-zoom="{zoom}"><g transform="scale(0.1)" fill-rule="evenodd">',
           '<g fill="#fff" fill-opacity="0">']
    out += [f'<path {tags(w)} d="{d}"/>' for w, g in seas if (d := _d(g, extent, mpp))]
    out += [f'</g><g fill="{LAND_FILL}" {stroke}>']
    out += [f'<path data-code="" d="{d}"/>' for g in land if (d := _d(g, extent, mpp))]
    out += ["</g>"]
    if olds:
        out += [f'<g fill="{LAND_FILL}">'] + [f'<path data-code="" d="{_d(g, extent, mpp)}"/>' for g in olds] + ["</g>"]
    if lines:
        out += [f'<g fill="none" {stroke}>', *(f'<path d="{d}"/>' for g in lines if (d := _line(g, extent, mpp))), "</g>"]
    out += [f'<g fill="#fff" {stroke}>'] + [f'<path {tags(w)} d="{d}"/>' for w, g in lakes if (d := _d(g, extent, mpp))]
    return "".join(out) + "</g></g></svg>"


def _line(geom, extent, mpp) -> str:
    out = []
    for part in shapely.get_parts(shapely.clip_by_rect(geom, *extent)):
        c = shapely.get_coordinates(part)
        if part.geom_type != "LineString" or len(c) < 2:
            continue
        q = np.column_stack([np.round((c[:, 0] - extent[0]) / mpp * 10), np.round((extent[3] - c[:, 1]) / mpp * 10)]).astype(int)
        out.append(f"M{q[0][0]} {q[0][1]}l" + " ".join(f"{x} {y}" for x, y in np.diff(q, axis=0)))
    return "".join(out)


def world_tap_map(eng, oceans: list[Water]) -> str:
    """The five oceans on one map of the world (Equal Earth), tapped once."""
    t = pyproj.Transformer.from_crs(4326, WORLD_CRS, always_xy=True)
    edge = t.transform([11 + 179.999], [0])[0][0]
    top = t.transform([11], [90])[1][0]
    extent = (-edge, -top, edge, top)
    mpp = 2 * edge / WORLD_WIDTH
    height = round(2 * top / mpp)
    cut = 11 - 180.0

    def flat(geom):
        """Cut at the map's own edge, then projected."""
        west = shapely.box(-180, -90, cut, 90)
        parts = [shapely.difference(geom, west), shapely.transform(shapely.intersection(geom, west), lambda c: c + [360, 0])]
        out = []
        for g in parts:
            g = P.areal(g)
            if g.is_empty:
                continue
            g = shapely.segmentize(g, 2.0)
            out.append(shapely.transform(g, lambda c: np.column_stack(t.transform(np.clip(c[:, 0], cut + 1e-6, 11 + 179.999999), c[:, 1]))))
        # An outline's own seams (the equator, the date line) are closed.
        whole = shapely.union_all(shapely.buffer(shapely.make_valid(np.array(out, dtype=object)), 0.2 * mpp, quad_segs=1))
        return P.areal(shapely.make_valid(shapely.buffer(whole, -0.2 * mpp, quad_segs=1)))

    def simple(g, sea):
        g = P.areal(shapely.make_valid(shapely.simplify(flat(g), 0.3 * mpp)))
        if sea:
            g = shapely.union_all([shapely.Polygon(p.exterior) for p in shapely.get_parts(g)])
        parts = [p for p in shapely.get_parts(g) if p.area > (0.7 * mpp) ** 2]
        return shapely.multipolygons(parts) if parts else None

    layer = eng.entries.world.countries
    land = [simple(g, False) for g in world_land(layer)]
    seas = [(w, simple(w.geom, False)) for w in oceans]
    return _svg(extent, mpp, WORLD_WIDTH, height, [s for s in seas if s[1] is not None], [g for g in land if g is not None],
                [], [], [], 1)


def world_land(layer) -> list:
    """The world layer's countries in lon/lat, as a map 1,200 px wide needs them: the store's level nearest its scale."""
    level = min(layer.levels, key=lambda n: abs(layer.vertices(n) - WORLD_VERTICES))
    parts = layer.levels[level]
    polys = shapely.from_ragged_array(shapely.GeometryType.POLYGON, parts.coords, (parts.ring_offsets, parts.part_offsets))
    return [shapely.make_valid(shapely.multipolygons(polys[parts.part_row == r])) for r in np.unique(parts.part_row)]


def digest(*things) -> str:
    h = hashlib.sha256(DRAWING.encode())
    for t in things:
        h.update(t if isinstance(t, bytes) else json.dumps(t, sort_keys=True, default=str).encode())
    return h.hexdigest()[:24]
