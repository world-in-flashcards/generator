"""The click cards' regression check (approved 2026-11-19 by Jens Nordmark (@nordmarj)): one row per click card,
read off its question map's SVG as a 375 px phone shows it - never off the planner, so a planner defect cannot hide
in its own check - for two states of the deck, and the diff between them, the high-risk groups first. Run it before
a world build.

    uv run python -m src.clickcheck --approved reports/final_test_2026-11-18/tested_build --out OLD.tsv
    uv run python -m src.clickcheck --built out/manifest.json --media build/media --out NEW.tsv
    uv run python -m src.clickcheck --planned SCRATCH --jobs 6 --out NEW.tsv   # every question map drawn into SCRATCH
    uv run python -m src.clickcheck --diff OLD.tsv NEW.tsv --report reports/question_regression/<date>.tsv

``--approved`` reads a tested build's ``manifest.json`` and its ``world.apkg`` (the media inside the zip);
``--built`` a manifest beside a media folder; ``--planned`` draws what the next build would draw - every question
base (`sharedmaps.render_frame`) and every question map set (`questionmaps.render_question`) of the deck, from
`cli._question_jobs` and the shared maps' state in ``build/media`` (read, never written) - into a scratch folder,
and maps each card to its file as `cli._question_maps` does. A row's columns (`COLUMNS`):

- ``how``: ``whole``, ``ringed``, ``speck`` (asked on a whole map with no ring of its own, too small to read there),
  ``inset``, ``tile`` or ``cluster`` (a tile, ``cluster`` where the state's `odd_tile_maps.tsv` lists the card);
  ``map_kind``: ``base``, ``region`` (an M49 map), ``polar``, ``country-map`` (a tiny country's ``<ISO3>-q.svg``),
  ``own-map`` (another country's whole map off its base: ``USA-q.svg``), ``tier-map``, ``tile``; ``zoom``: a tile's
  zoom, else 1.
- ``vis_px2``, ``vis_w_px``: the card's land on the tap area, in phone px (its box's longer side).
- ``ring``: a ring (`rh`) drawn for it; ``mark``: ``own`` (a stroked `mk`), ``reused`` (an unstroked one, inside
  another card's ring), else ``-``.
- ``wrong``: what offers a wrong answer on the tap area: ``card`` (another card's land a phone can see, at least
  `FLOOR_AREA_PX2`, or another card's ring), ``land`` (land no card holds, a fingertip clear of the card), ``none``.
- ``rings_on_map``: the cards with a ring or stroked mark on the tap area; ``comparables``: the other cards whole on
  the tap area with 2 px2 to 3x the card's own area, and, where the card has a ring or mark, the other rings there.
- ``fail``: the hard failures, ``;``-separated: ``no-wrong-answer``; ``invisible-unmarked`` (under the speck floor
  with no ring and no mark); ``covered`` (its land is drawn under other cards' land, with no ring or mark of its own: a
  tap there answers another card); ``not-on-map``.

Informational, never failures: ``mark-over`` (a mark overlapping another card's ring or mark; the front resolves a
mark on its own card's question only, `wif_deck.region.CLICK_FRONT_SCRIPT`'s ``resolveTap``); ``overlap-lenient:<code>`` (its
ring overlaps another card's on its own question map, which the zoomed tiles left; the front takes a tap inside both
as the asked card's on its own question only, ruled 2026-11-19 by Jens Nordmark (@nordmarj); a hard failure
``ring-overlap`` until then); and ``ring-on-land`` (a ring or mark over another asked card's land; the land answers
that card's question).
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime
import json
import re
import sys
import zipfile
from pathlib import Path
from . import datasets

COLUMNS = ("code", "level", "iso3", "file", "map_kind", "how", "zoom", "vis_px2", "vis_w_px", "ring", "mark", "wrong",
           "rings_on_map", "comparables", "spread", "fail", "info")
# The columns whose change makes a card's row changed (`diff_rows`); the measured sizes move by more than
# `VIS_TOLERANCE` (relative) to count.
COMPARED = ("file", "map_kind", "how", "zoom", "ring", "mark", "wrong", "rings_on_map", "comparables", "fail")
VIS_TOLERANCE = 0.10

PHONE_WIDTH_PX = 375            # the phone the rows are measured on (`sharedmaps.SPECK_PHONE_WIDTH_PX`)
REGRESSION_DIR = Path("reports/question_regression")

# The high-risk groups the diff lists first, in this order (approved 2026-11-19).
DENSE_ARCHIPELAGOS = frozenset({"MDV", "MHL", "BHS", "TON", "SLB"})
MICROSTATES = frozenset({"AND", "LIE", "MCO", "SMR", "VAT", "MLT", "SGP", "BHR", "NRU", "TUV", "MAC", "GIB", "LSO",
                         "SWZ", "BRN", "KNA", "GRD", "LCA", "VCT", "ATG", "DMA", "BRB", "SYC", "PLW", "IMN", "JEY",
                         "GGY", "AIA", "BLM", "MAF", "SXM", "CUW", "ABW", "BES", "VGB", "VIR", "CYM", "TCA", "MSR",
                         "BMU", "FRO", "ALA", "SPM", "WLF", "TKL", "NIU", "PCN", "SHN", "HKG", "KAB", "USG", "XAD",
                         "BRT", "SPI"})
GROUPS = ("microstate-or-enclave", "tiny-country-map", "dense-archipelago", "region-map-overseas",
          "disputed-or-claimant", "other")
OVERSEAS_SPREAD = 0.2           # a card's land spread over this share of its map's width or more: overseas parts

_TOKEN = re.compile(r"[MmLlHhVvZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_TRANSFORM = re.compile(r"(matrix|translate|scale)\s*\(([^)]*)\)")
_TILE = re.compile(r"^(?P<stem>.+)-q(?P<zoom>\d+)-(?P<col>\d+)-(?P<row>\d+)\.svg$")
_IMG = re.compile(r'src="([^"]+)"')
IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


# --- reading a question map's SVG ----------------------------------------------------------------------------------

def path_rings(d: str) -> list[list[tuple[float, float]]]:
    """The closed rings of an SVG path's data (``M m L l H h V v Z z``, implicit line-tos after a move; after a
    ``z`` the current point is the subpath's start, as `svgmap._path_data` writes it). A ring of fewer than three
    points (a dot, ``h0``) is dropped."""
    toks = _TOKEN.findall(d or "")
    rings, ring = [], []
    cx = cy = sx = sy = 0.0
    cmd, i = None, 0

    def close():
        if len(ring) >= 3:
            rings.append(list(ring))

    while i < len(toks):
        t = toks[i]
        if t in "MmLlHhVvZz":
            cmd = t
            i += 1
            if cmd in "Zz":
                close()
                ring = []
                cx, cy = sx, sy
            continue
        if cmd in ("M", "m"):
            x, y = float(toks[i]), float(toks[i + 1])
            i += 2
            if cmd == "m":
                x, y = cx + x, cy + y
            close()
            ring = [(x, y)]
            cx, cy = sx, sy = x, y
            cmd = "l" if cmd == "m" else "L"
        elif cmd in ("L", "l"):
            x, y = float(toks[i]), float(toks[i + 1])
            i += 2
            cx, cy = (cx + x, cy + y) if cmd == "l" else (x, y)
            ring.append((cx, cy))
        elif cmd in ("H", "h"):
            x = float(toks[i])
            i += 1
            cx = cx + x if cmd == "h" else x
            ring.append((cx, cy))
        elif cmd in ("V", "v"):
            y = float(toks[i])
            i += 1
            cy = cy + y if cmd == "v" else y
            ring.append((cx, cy))
        else:
            raise ValueError(f"clickcheck: path data {cmd!r} is not read")
    close()
    return rings


def rings_geometry(rings, even_odd: bool = True):
    """The area ``rings`` enclose: even-odd (a ring inside another a hole), or their union."""
    import shapely
    from shapely.geometry import Polygon

    polys = []
    for r in rings:
        polys += _polygons(shapely.make_valid(Polygon(r)))
    if not polys:
        return shapely.GeometryCollection()
    if len(polys) == 1:
        return polys[0]
    return shapely.make_valid(shapely.symmetric_difference_all(polys) if even_odd else shapely.union_all(polys))


def _polygons(g) -> list:
    """Every polygon of ``g``, however nested in collections (`make_valid` returns a collection of a multipolygon and
    lines for a self-touching ring)."""
    import shapely

    out = []
    for p in shapely.get_parts(g):
        if p.geom_type == "Polygon":
            if p.area > 0:
                out.append(p)
        elif p.geom_type in ("MultiPolygon", "GeometryCollection"):
            out += _polygons(p)
    return out


def parse_transform(text: str | None) -> tuple:
    """An SVG ``transform`` as ``(a, b, c, d, e, f)``: x' = a x + c y + e, y' = b x + d y + f."""
    m = IDENTITY
    for name, args in _TRANSFORM.findall(text or ""):
        v = [float(x) for x in re.split(r"[\s,]+", args.strip()) if x]
        if name == "matrix":
            t = tuple(v)
        elif name == "translate":
            t = (1.0, 0.0, 0.0, 1.0, v[0], v[1] if len(v) > 1 else 0.0)
        else:
            t = (v[0], 0.0, 0.0, v[1] if len(v) > 1 else v[0], 0.0, 0.0)
        m = compose(m, t)
    return m


def compose(m1: tuple, m2: tuple) -> tuple:
    """``m1`` after ``m2``: the matrix of applying ``m2`` first."""
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (a1 * a2 + c1 * b2, b1 * a2 + d1 * b2, a1 * c2 + c1 * d2, b1 * c2 + d1 * d2,
            a1 * e2 + c1 * f2 + e1, b1 * e2 + d1 * f2 + f1)


def apply(m: tuple, geom):
    from shapely import affinity

    if m == IDENTITY:
        return geom
    a, b, c, d, e, f = m
    return affinity.affine_transform(geom, [a, c, b, d, e, f])


def _box(x, y, w, h):
    from shapely.geometry import box

    return box(x, y, x + w, y + h)


def _num_attr(el, name, default=0.0):
    v = el.get(name)
    return float(re.sub(r"[a-z%]+$", "", v)) if v else default


class QuestionMap:
    """A question map's SVG read as the front shows it: its crop (``data-wifq``) and tap area (``data-wifqtap``, else
    the crop) in root units, and, in document order (later is drawn on top), every card's land (``rg``), ring
    (``rh``) and mark (``mk``, ``stroked``), the untagged outlines (``ol``), the land no card holds (a path in a land
    fill, `LAND_FILLS`), and the insets (``wifinset``'s ``data-inset``)."""

    def __init__(self, text: str, land_fills: frozenset | None = None):
        import xml.etree.ElementTree as ET

        self.land_fills = land_fills if land_fills is not None else land_fill_colours()
        root = ET.fromstring(text)
        self.width = _num_attr(root, "width")
        self.height = _num_attr(root, "height")
        crop = [float(v) for v in (root.get("data-wifq") or f"0 0 {self.width} {self.height}").split()]
        tap = [float(v) for v in (root.get("data-wifqtap") or " ".join(map(str, crop))).split()]
        self.crop, self.tap_box = _box(*crop), _box(*tap)
        self.crop_size = (crop[2], crop[3])
        self.clips = {}
        self.rg: list = []          # (order, code, geom, inset)
        self.rh: list = []          # (order, code, geom)
        self.mk: list = []          # (order, code, geom, stroked)
        self.ol: list = []
        self.land: list = []
        self.land_at: list = []     # (order, geom): ``land`` with its place in document order
        self.insets: set = set()
        self._order = 0
        for el in root.iter():
            if _tag(el) == "clipPath" and el.get("id"):
                rects = [_box(_num_attr(r, "x"), _num_attr(r, "y"), _num_attr(r, "width"), _num_attr(r, "height"))
                         for r in el if _tag(r) == "rect"]
                if rects:
                    import shapely

                    self.clips[el.get("id")] = (parse_transform(el.get("transform")), shapely.union_all(rects))
        self._walk(root, IDENTITY, None, None, None, top=True)

    def _walk(self, el, ctm, clip, fill, inset, top=False):
        tag = _tag(el)
        if tag in ("defs", "clipPath", "style", "script"):
            return
        if tag == "svg" and not top:
            x, y = _num_attr(el, "x"), _num_attr(el, "y")
            w, h = _num_attr(el, "width"), _num_attr(el, "height")
            vb = [float(v) for v in (el.get("viewBox") or f"0 0 {w} {h}").split()]
            k = min(w / vb[2], h / vb[3]) if vb[2] and vb[3] else 1.0
            ox, oy = x + (w - vb[2] * k) / 2, y + (h - vb[3] * k) / 2
            port = apply(ctm, _box(x, y, w, h))
            clip = port if clip is None else clip.intersection(port)
            ctm = compose(ctm, (k, 0.0, 0.0, k, ox - vb[0] * k, oy - vb[1] * k))
        ctm = compose(ctm, parse_transform(el.get("transform")))
        ref = re.fullmatch(r"url\(#([^)]+)\)", el.get("clip-path") or "")
        if ref and ref.group(1) in self.clips:
            m, g = self.clips[ref.group(1)]
            g = apply(compose(ctm, m), g)
            clip = g if clip is None else clip.intersection(g)
        style = dict(kv.split(":", 1) for kv in (el.get("style") or "").replace(" ", "").split(";") if ":" in kv)
        fill = style.get("fill") or el.get("fill") or fill
        cls = (el.get("class") or "").split()
        if "wifinset" in cls and el.get("data-inset"):
            inset = el.get("data-inset")
            self.insets.add(inset)
        if tag == "path":
            self._order += 1
            self._path(el, cls, ctm, clip, fill, inset)
        for child in el:
            self._walk(child, ctm, clip, fill, inset)

    def _path(self, el, cls, ctm, clip, fill, inset):
        code = el.get("data-code")
        kind = next((c for c in ("rg", "rh", "mk", "ol") if c in cls), None)
        if kind is None and (fill or "").lower() not in self.land_fills:
            return
        geom = rings_geometry(path_rings(el.get("d")), even_odd=kind in ("rg", None))
        if geom.is_empty:
            return
        geom = apply(ctm, geom)
        if clip is not None:
            geom = geom.intersection(clip)
            if geom.is_empty:
                return
        if kind == "rg" and code:
            self.rg.append((self._order, code, geom, inset))
        elif kind == "rh" and code:
            self.rh.append((self._order, code, geom))
        elif kind == "mk" and code:
            self.mk.append((self._order, code, geom, el.get("stroke") != "none"))
        elif kind == "ol":
            self.ol.append(geom)
        elif kind is None:
            self.land.append(geom)
            self.land_at.append((self._order, geom))

    def scale(self) -> float:
        """Phone px per root unit on a `PHONE_WIDTH_PX` phone: the crop fitted to the phone's width, capped by its
        height as `questionmaps.phone_scale` caps it."""
        from . import sharedmaps

        qw, qh = self.crop_size
        return min(sharedmaps.PHONE_WIDTH_PX / qw, sharedmaps.PHONE_HEIGHT_PX / qh) * PHONE_WIDTH_PX \
            / sharedmaps.PHONE_WIDTH_PX


def _tag(el) -> str:
    return el.tag.rsplit("}", 1)[-1]


def land_fill_colours() -> frozenset:
    """The fills of land no card holds: the context, sibling and peer fills (`render.RenderSpec`)."""
    from wif_map.render import RenderSpec

    spec = RenderSpec()
    return frozenset(c.lower() for c in (spec.context_fill, spec.sibling_fill, spec.peer_fill))


# --- one card's row -------------------------------------------------------------------------------------------------

def map_kind(file: str, iso3: str | None = None) -> str:
    if _TILE.match(file):
        return "tile"
    if file.startswith("M49-"):
        return "region"
    from . import media

    try:
        media.parse_base(file)
        return "base"
    except ValueError:
        pass
    tiers = "|".join(media.TIER_QUESTION_LETTERS.values())
    if re.fullmatch(rf"[A-Z]{{3}}-(?:{tiers})-q\.svg", file):
        return "tier-map"
    if file == "ATA-q.svg":
        return "polar"
    if re.fullmatch(r"[A-Z]{3}-q\.svg", file):
        from . import sharedmaps

        # A tiny country's own map (`sharedmaps.COUNTRY_MAP_COUNTRIES`), else a country's whole question map drawn
        # off its base (USA-q.svg with Alaska's and Hawaii's insets, ESP-q.svg).
        return "country-map" if file[:3] in sharedmaps.COUNTRY_MAP_COUNTRIES else "own-map"
    return "other"


def card_rows(qmap: QuestionMap, file: str, cards: dict, clusters: frozenset = frozenset()) -> dict:
    """``code -> row`` for every card of ``cards`` (code -> ``(level, iso3)``) asked on ``qmap`` (read from
    ``file``); ``clusters``: the cards the state's `odd_tile_maps.tsv` lists as cluster cards."""
    import shapely

    from . import questionmaps, sharedmaps

    s = qmap.scale()
    s2 = s * s
    floor_area, floor_side = sharedmaps.SPECK_FLOOR_AREA_PX2, sharedmaps.SPECK_FLOOR_SIDE_PX
    whole_area = sharedmaps.VISIBLE_AREA_PX * (PHONE_WIDTH_PX / sharedmaps.PHONE_WIDTH_PX) ** 2
    whole_side = sharedmaps.VISIBLE_SIDE_PX * PHONE_WIDTH_PX / sharedmaps.PHONE_WIDTH_PX
    tap = qmap.tap_box
    kind = map_kind(file)
    tile = _TILE.match(file)
    zoom = int(tile.group("zoom")) if tile else 1

    def union(gs):
        gs = [g for g in gs if g is not None and not g.is_empty]
        return shapely.union_all(gs) if gs else shapely.GeometryCollection()

    land_of = collections.defaultdict(list)
    for order, code, g, _inset in qmap.rg:
        land_of[code].append((order, g))
    land = {c: union(g for _, g in v) for c, v in land_of.items()}
    shown = {c: g.intersection(tap) for c, g in land.items()}
    in_inset = {c for _, c, _g, ins in qmap.rg if ins == c}
    rings = {}
    for _o, c, g in qmap.rh:
        rings[c] = union([rings.get(c), g])
    marks = {}
    for _o, c, g, stroked in qmap.mk:
        marks[c] = (union([marks.get(c, (None,))[0], g]), stroked or marks.get(c, (None, False))[1])
    drawn = {c: g for c, g in rings.items()}
    for c, (g, stroked) in marks.items():
        if stroked:
            drawn[c] = union([drawn.get(c), g])
    drawn_here = {c: g.intersection(tap) for c, g in drawn.items()}
    drawn_here = {c: g for c, g in drawn_here.items() if not g.is_empty}
    free = union(qmap.land).intersection(tap)
    tops = sorted(((o, c, g) for o, c, g, _ in qmap.rg), key=lambda t: t[0])
    tree = shapely.STRtree([g for g, _ in ((g, c) for _, c, g in tops)]) if tops else None
    width = qmap.crop_size[0]

    rows = {}
    for code, (level, iso3) in cards.items():
        own = shown.get(code, shapely.GeometryCollection())
        area = own.area * s2 if not own.is_empty else 0.0
        if not own.is_empty:
            x0, y0, x1, y1 = own.bounds
            side, short = max(x1 - x0, y1 - y0) * s, min(x1 - x0, y1 - y0) * s
            spread = max(x1 - x0, y1 - y0) / width
        else:
            side = short = spread = 0.0
        ring = code in rings
        mark = "-" if code not in marks else ("own" if marks[code][1] else "reused")
        fails, info = [], []
        if own.is_empty and code not in rings and code not in marks:
            fails.append("not-on-map")
        # How it is asked. A card listed just under the floor reads as whole on its country's own map.
        near = kind == "country-map" and code in sharedmaps.NEAR_FLOOR_CARDS
        floor = whole_area * (sharedmaps.NEAR_FLOOR_SHARE if near else 1)
        if code in qmap.insets and code in in_inset:
            how = "inset"
        elif tile:
            how = "cluster" if code in clusters else "tile"
        elif mark == "-" and area >= floor and short >= whole_side:
            how = "whole"           # readable whole, whatever its small parts' rings (`sharedmaps.question_layer`)
        elif ring:
            how = "ringed"
        else:
            how = "speck"
        readable = area >= floor and short >= whole_side
        # Its tappable land: what is not drawn under another card's land.
        top = own
        if tree is not None and not own.is_empty:
            mine = max((o for o, c, _ in tops if c == code), default=0)
            over = [tops[int(i)][2] for i in tree.query(own) if tops[int(i)][1] != code and tops[int(i)][0] > mine]
            if over:
                top = own.difference(union(over))
        if (not own.is_empty and top.area * s2 < 1.0 and area >= 1.0 and not ring and mark == "-"):
            fails.append("covered")
        if (area < floor_area or side < floor_side) and not ring and mark == "-" and "not-on-map" not in fails:
            fails.append("invisible-unmarked")
        # Its ring against the other cards' rings: a tap inside both is the asked card's on its own question
        # (`resolveTap`), so a handled class, listed.
        mine_drawn = drawn_here.get(code)
        if ring and not readable:
            for other, og in drawn_here.items():
                if other != code and other in rings and rings[code].intersection(rings[other]).area > \
                        sharedmaps.RING_OVERLAP_PX2:
                    info.append(f"overlap-lenient:{other}")
        if mark != "-":
            for other, og in drawn_here.items():
                if other != code and marks[code][0].intersection(og).area > sharedmaps.RING_OVERLAP_PX2:
                    info.append(f"mark-over:{other}")
        if mine_drawn is not None:
            for other, og in shown.items():
                if other != code and other in cards and mine_drawn.intersection(og).area > 0:
                    info.append(f"ring-on-land:{other}")
        # What offers a wrong answer.
        others_seen = [c for c, g in shown.items() if c != code and not g.is_empty and g.area * s2 >= floor_area]
        others_drawn = [c for c in drawn_here if c != code]
        if others_seen or others_drawn:
            wrong = "card"
        else:
            reach = own.buffer(questionmaps.FINGERTIP_PX / s) if not own.is_empty else None
            spare = free.difference(reach) if reach is not None and not free.is_empty else free
            wrong = "land" if not spare.is_empty and spare.area * s2 >= floor_area else "none"
        if wrong == "none":
            fails.append("no-wrong-answer")
        # The comparables (`questionmaps.plan_tiles`' measure, read off the drawing).
        comp = 0
        for c, g in shown.items():
            if c == code or g.is_empty:
                continue
            a = g.area * s2
            if a >= questionmaps.ODD_MIN_SHOWN_PX and a <= questionmaps.ODD_FACTOR * max(area, 1e-9) \
                    and g.area >= 0.999 * land[c].area:
                comp += 1
        if ring or mark != "-":
            comp += len(others_drawn)
        rows[code] = {"code": code, "level": str(level), "iso3": iso3 or "", "file": file, "map_kind": kind,
                      "how": how, "zoom": str(zoom), "vis_px2": f"{area:.1f}", "vis_w_px": f"{side:.1f}",
                      "ring": "yes" if ring else "no", "mark": mark, "wrong": wrong,
                      "rings_on_map": str(len(drawn_here)), "comparables": str(comp), "spread": f"{spread:.2f}",
                      "fail": ";".join(sorted(set(fails))), "info": ";".join(sorted(set(info)))}
    return rows


# --- the two states --------------------------------------------------------------------------------------------------

def _alpha3() -> dict:
    out = {}
    with open(datasets.tables("m49.tsv"), encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            if row.get("ISO-alpha2 Code") and row.get("ISO-alpha3 Code"):
                out[row["ISO-alpha2 Code"]] = row["ISO-alpha3 Code"]
    return out


def iso3_of(code: str, level: int, a3: dict) -> str:
    """A card's country's alpha-3, from its code alone: a country card is its own; a GID is ``<ISO3>.``; an ISO
    3166-2 code is its alpha-2's (``XK`` Kosovo)."""
    if int(level) == 0:
        return code
    if re.match(r"^[A-Z]{3}\.", code):
        return code[:3]
    a2 = code.split("-", 1)[0]
    return a3.get(a2) or {"XK": "KOS"}.get(a2, a2)


def manifest_cards(manifest: dict) -> dict:
    """``code -> (level, file)`` for every note whose ``questionMap`` field names a file."""
    out = {}
    for note in manifest["notes"]:
        m = _IMG.search(note["fields"].get("questionMap") or "")
        if m:
            out[note["code"]] = (int(note["level"]), m.group(1))
    return out


class ApkgMedia:
    """The media inside an ``.apkg`` (a zip whose ``media`` member maps each numbered member to its name)."""

    def __init__(self, path: Path):
        self.zip = zipfile.ZipFile(path)
        self.index = {name: number for number, name in json.loads(self.zip.read("media")).items()}

    def read(self, name: str) -> str:
        return self.zip.read(self.index[name]).decode("utf-8")


class DirMedia:
    """Media read from folders, the first holding the name winning."""

    def __init__(self, *dirs: Path):
        self.dirs = [Path(d) for d in dirs]

    def read(self, name: str) -> str:
        for d in self.dirs:
            if (d / name).is_file():
                return (d / name).read_text(encoding="utf-8")
        raise FileNotFoundError(f"clickcheck: {name} in none of {', '.join(map(str, self.dirs))}")


def state_rows(cards: dict, media, clusters: frozenset = frozenset(), jobs: int = 1) -> list[dict]:
    """Every card's row (`card_rows`), each question map read once; ``cards``: code -> ``(level, file)``."""
    a3 = _alpha3()
    by_file = collections.defaultdict(dict)
    for code, (level, file) in cards.items():
        by_file[file][code] = (level, iso3_of(code, level, a3))
    rows = {}
    items = sorted(by_file.items())
    if jobs > 1 and len(items) > 1:
        from concurrent.futures import ProcessPoolExecutor

        texts = ((f, media.read(f), c, clusters) for f, c in items)
        with ProcessPoolExecutor(max_workers=jobs) as pool:
            for got in pool.map(_rows_of, texts, chunksize=4):
                rows.update(got)
    else:
        for file, these in items:
            rows.update(_rows_of((file, media.read(file), these, clusters)))
    return [rows[c] for c in sorted(rows)]


def _rows_of(arg) -> dict:
    file, text, these, clusters = arg
    try:
        return card_rows(QuestionMap(text), file, these, clusters)
    except Exception as e:      # a map the reader cannot read is every card's failure, never a skipped card
        return {c: {**{k: "" for k in COLUMNS}, "code": c, "level": str(lv), "iso3": i3, "file": file,
                    "fail": f"unreadable:{type(e).__name__}"} for c, (lv, i3) in these.items()}


def odd_clusters(path: Path) -> frozenset:
    from . import questionmaps

    table = questionmaps.load_odd_table(path)
    return frozenset(c for row in table.values() for c in (row.get("cluster") or "").split())


def write_rows(path: Path, rows: list[dict]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, COLUMNS, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def read_rows(path: Path) -> dict[str, dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return {r["code"]: r for r in csv.DictReader(f, delimiter="\t")}


# --- the diff -------------------------------------------------------------------------------------------------------

def risk_group(row: dict, tiny: frozenset, claim_codes: frozenset) -> str:
    """The first high-risk group a card falls in (`GROUPS`)."""
    code, iso3 = row["code"], row.get("iso3") or ""
    if code in MICROSTATES or (row.get("level") == "0" and code in MICROSTATES):
        return "microstate-or-enclave"
    if iso3 in tiny:
        return "tiny-country-map"
    if iso3 in DENSE_ARCHIPELAGOS:
        return "dense-archipelago"
    if row.get("map_kind") == "region" and float(row.get("spread") or 0) >= OVERSEAS_SPREAD:
        return "region-map-overseas"
    if code in claim_codes:
        return "disputed-or-claimant"
    return "other"


def changed_fields(old: dict | None, new: dict | None) -> list[str]:
    """The fields of a card's row that changed (`COMPARED`, and the sizes beyond `VIS_TOLERANCE`); ``added`` or
    ``removed`` where the card is in one state only."""
    if old is None:
        return ["added"]
    if new is None:
        return ["removed"]
    out = [k for k in COMPARED if (old.get(k) or "") != (new.get(k) or "")]
    for k in ("vis_px2", "vis_w_px"):
        a, b = float(old.get(k) or 0), float(new.get(k) or 0)
        if abs(a - b) > VIS_TOLERANCE * max(abs(a), abs(b), 1.0):
            out.append(k)
    return out


def diff_rows(old: dict, new: dict, tiny: frozenset = frozenset(), claim_codes: frozenset = frozenset()) -> list:
    """``[(group, code, changed fields, old row, new row)]`` for every card whose row changed, in `GROUPS`' order,
    then by code."""
    out = []
    for code in sorted(set(old) | set(new)):
        o, n = old.get(code), new.get(code)
        fields = changed_fields(o, n)
        if fields:
            out.append((risk_group(n or o, tiny, claim_codes), code, fields, o, n))
    order = {g: i for i, g in enumerate(GROUPS)}
    return sorted(out, key=lambda t: (order[t[0]], t[1]))


def claim_codes() -> frozenset:
    """The disputed and claimant cards: the claimant subdivisions, the de facto states, the Antarctic sectors, the
    cards drawn over another country's row, and every card `disputed_units.tsv` or `disputed_areas.tsv` names."""
    from . import boundaries, sharedmaps

    codes = set(boundaries.CLAIMANT_UNITS) | set(boundaries.NE_BREAKAWAY_UNITS) | set(boundaries.ANTARCTIC_SECTORS)
    codes |= set(sharedmaps.UNDER_OTHER_LEVEL0) | {"TWN", "KOS", "PSE", "ESH", "XAD", "CYN", "SOL"}
    for name, cols in (("disputed_units.tsv", ("card",)), ("disputed_areas.tsv", ("held_by", "claimed_by"))):
        p = datasets.resolve("assets/notes") / name
        if p.is_file():
            with open(p, encoding="utf-8-sig", newline="") as f:
                for row in csv.DictReader(f, delimiter="\t"):
                    for c in cols:
                        codes |= set((row.get(c) or "").replace(",", " ").split())
    return frozenset(codes)


def write_diff(path: Path, diff: list) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    keep = [k for k in COLUMNS if k not in ("code",)]
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(["group", "code", "changed", *[f"old_{k}" for k in keep], *[f"new_{k}" for k in keep]])
        for group, code, fields, o, n in diff:
            w.writerow([group, code, ",".join(fields), *[(o or {}).get(k, "") for k in keep],
                        *[(n or {}).get(k, "") for k in keep]])


def summary(old: dict, new: dict, diff: list) -> str:
    """The diff's short summary: counts per group and per change, the new state's hard failures listed."""
    lines = [f"cards: {len(old)} before, {len(new)} after; {len(diff)} row(s) changed"]
    per_group = collections.Counter(g for g, *_ in diff)
    lines.append("changed by group: " + ", ".join(f"{g} {per_group[g]}" for g in GROUPS if per_group[g]))
    per_field = collections.Counter(f for _, _, fields, _, _ in diff for f in fields)
    lines.append("changed fields: " + ", ".join(f"{k} {v}" for k, v in per_field.most_common()))
    moves = collections.Counter(f"{(o or {}).get('how', '-')}->{(n or {}).get('how', '-')}"
                                for _, _, fields, o, n in diff if "how" in fields or "added" in fields
                                or "removed" in fields)
    lines.append("how moved: " + ", ".join(f"{k} {v}" for k, v in moves.most_common()))
    for label, rows in (("before", old), ("after", new)):
        fails = collections.Counter(f.split(":")[0] for r in rows.values() for f in (r.get("fail") or "").split(";")
                                    if f)
        lines.append(f"hard failures {label}: " + (", ".join(f"{k} {v}" for k, v in sorted(fails.items()))
                                                   or "none"))
    lost = lost_cards(old, new)
    if lost:
        lines.append(f"lost (a click card before, no question map now): {len(lost)}")
    for r in sorted(new.values(), key=lambda r: r["code"]):
        if r.get("fail"):
            lines.append(f"  FAIL {r['code']} on {r['file']} ({r['how']}): {r['fail']}")
    for code in lost:
        o = old[code]
        lines.append(f"  FAIL {code}: lost - asked on {o.get('file')} ({o.get('how')}) before, on no map now")
    lenient = [r for r in sorted(new.values(), key=lambda r: r["code"]) if "overlap-lenient:" in (r.get("info") or "")]
    lines.append(f"handled, overlap-lenient (a tap inside both rings is the asked card's): {len(lenient)}")
    for r in lenient:
        others = [i.split(":", 1)[1] for i in r["info"].split(";") if i.startswith("overlap-lenient:")]
        lines.append(f"  LENIENT {r['code']} on {r['file']} ({r['how']}): rings overlap {' '.join(others)}")
    return "\n".join(lines)


def lost_cards(old: dict, new: dict) -> list[str]:
    """The cards with a click card before and none now: a hard failure, never only a ``removed`` row (2026-11-19: the
    Sahrawi Republic's card judged off every map once Western Sahara's land moved, its question dropped silently)."""
    return sorted(set(old) - set(new))


# --- the planned state: everything the next build would draw, into a scratch folder ---------------------------------

def add_guard_failures(rows: list, errors: dict) -> None:
    """Mark every card of a map whose drawing raised a build guard (``errors``: ``{map: {"error": "Name: ...",
    "cards": [...]}}``) with the hard failure ``guard:<Name>``: the build would stop there, so its rows are not the
    next build's."""
    by_code = {r["code"]: r for r in rows}
    for entry in errors.values():
        tag = "guard:" + entry["error"].split(":", 1)[0]
        for code in entry["cards"]:
            row = by_code.get(code)
            if row is not None and tag not in row["fail"].split(";"):
                row["fail"] = ";".join(f for f in (row["fail"], tag) if f)


def stale_hand_lists(rows: dict, stems: set, jobs_specks: dict) -> list[str]:
    """The hand lists measured on plans that no longer hold (`sharedmaps.SPECK_RING_CARDS`, `SPECK_MARKER_CARDS`,
    `questionmaps.ANSWERED_RING_MAPS`, `CUT_REMNANT_MAPS`, `odd_tile_maps.tsv`'s stems and specks): a listed card
    that is no speck of the planned state, a listed stem no job has. ``rows``: the planned state's rows;
    ``stems``: every question job's stem; ``jobs_specks``: stem -> its listed specks."""
    from . import questionmaps, sharedmaps

    out = []
    specks = {c for c, r in rows.items() if r.get("how") == "speck"}
    for name, listed in (("SPECK_RING_CARDS", sharedmaps.SPECK_RING_CARDS),
                         ("SPECK_MARKER_CARDS", sharedmaps.SPECK_MARKER_CARDS)):
        gone = sorted(c for c in listed if c in rows and c not in specks)
        missing = sorted(c for c in listed if c not in rows)
        if gone:
            out.append(f"{name}: no longer a speck: {' '.join(gone)}")
        if missing:
            out.append(f"{name}: no click card: {' '.join(missing)}")
    unmarked = sorted(c for c in sharedmaps.SPECK_MARKER_CARDS if c in specks and rows[c].get("mark") == "-")
    if unmarked:
        out.append(f"SPECK_MARKER_CARDS: listed, drawn with no mark: {' '.join(unmarked)}")
    for name, listed in (("ANSWERED_RING_MAPS", questionmaps.ANSWERED_RING_MAPS),
                         ("CUT_REMNANT_MAPS", questionmaps.CUT_REMNANT_MAPS),
                         ("DASH_RULE_MAPS", questionmaps.DASH_RULE_MAPS),
                         ("PAINTED_OVER_MAPS", questionmaps.PAINTED_OVER_MAPS),
                         ("EDGE_RING_MAPS", questionmaps.EDGE_RING_MAPS),
                         ("PREVIEW_FRAME_MAPS", questionmaps.PREVIEW_FRAME_MAPS),
                         ("odd_tile_maps.tsv", frozenset(jobs_specks.get("__table__", ())))):
        gone = sorted(s for s in listed if s not in stems)
        if gone:
            out.append(f"{name}: no such question map: {' '.join(gone)}")
    # A listed map the rule no longer changes keeps a key part for nothing (a stale key): known only where the
    # planned run recorded what the rule did there (``__rules__``).
    rules = jobs_specks.get("__rules__") or {}
    idle = sorted(s for s in questionmaps.ANSWERED_RING_MAPS if "left_off" in rules.get(s, {})
                  and not rules[s]["left_off"])
    if idle:
        out.append(f"ANSWERED_RING_MAPS: listed, leaves no ring off: {' '.join(idle)}")
    idle = sorted(s for s in questionmaps.CUT_REMNANT_MAPS if rules.get(s, {}).get("cut_remnants") == 0)
    if idle:
        out.append(f"CUT_REMNANT_MAPS: listed, its cut leaves no remnant: {' '.join(idle)}")
    for stem, listed in sorted(jobs_specks.items()):
        if stem.startswith("__"):
            continue
        measured = rules.get(stem, {}).get("measured_specks")
        if measured is not None:
            # The odd-one-out rule measured afresh on the planned map: a listed map takes its specks from the table,
            # so the rows cannot tell a stale row; the classes the drawing measured can (2026-11-19: the Sahrawi
            # Republic listed a speck on M49-015, measured `blends` once its ground came back).
            gone = sorted(c for c in set(listed) - set(measured) if rows.get(c, {}).get("how") != "inset")
            new = sorted(set(measured) - set(listed))
            if gone:
                out.append(f"odd_tile_maps.tsv {stem}: listed speck the rule no longer measures one: {' '.join(gone)}")
            if new:
                out.append(f"odd_tile_maps.tsv {stem}: a speck the rule measures, not listed: {' '.join(new)}")
            continue
        # An inset is added after the odd-one-out classes are measured (`questionmaps.add_insets`), so a speck the
        # table lists that an inset shows (Alaska on USA-q.svg) is no stale row.
        gone = sorted(c for c in listed if c in rows and c not in specks and rows[c].get("how") != "inset")
        if gone:
            out.append(f"odd_tile_maps.tsv {stem}: listed speck no longer a speck: {' '.join(gone)}")
    return out


def add_measured_specks(rules: dict, results: dict) -> None:
    """Put each question map set's specks as its drawing measured them (``classes``, `questionmaps.plan_tiles`) into
    ``rules[stem]["measured_specks"]``, for the stale-row check of `odd_tile_maps.tsv`."""
    for stem, done in results.items():
        classes = done.get("classes")
        if classes is not None:
            rules.setdefault(stem, {})["measured_specks"] = sorted(
                c for c, v in classes.items() if (v or {}).get("cls") == "speck")


def planned_state(scratch: Path, workers: int) -> tuple[dict, dict, set]:
    """Draw every question base and every question map set of the deck into ``scratch`` (``build/media`` and its
    shared maps' state read, never written) and map each card to its file as `cli._question_maps` does: ``(code ->
    (level, file), {stem: its listed specks, "__table__": the table's stems}, every job's stem)``."""
    import dataclasses
    from types import SimpleNamespace

    from . import cli, lakesurvey, media, notedata, questionmaps, sharedmaps
    from .boundaries import BoundaryStore
    from .config import RunConfig

    scratch = Path(scratch)
    scratch.mkdir(parents=True, exist_ok=True)
    cfg = dataclasses.replace(RunConfig.load(Path("config.toml")),
                              eez_path=datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip"))
    store = BoundaryStore.from_config(cfg)
    defunct = set(getattr(store, "defunct", None) or {})
    codes = [c for c in lakesurvey.world_codes(store, cfg) if c.value not in defunct]
    entered = notedata.load(cfg.notes_file, store.alpha2_to_alpha3())
    names = {}
    for c in codes:
        name = (entered.for_code(c.value) or {}).get("placeEng")
        if not name:
            try:
                name = store.record(c).name_en
            except Exception:
                name = c.value
        names[c.value] = name
    state = json.loads((Path(cfg.build_dir) / cli.SHARED_MAPS_STATE).read_text(encoding="utf-8"))
    odd = questionmaps.load_odd_table(questionmaps.odd_table_path(cfg))
    by_code = {c.value: c for c in codes}
    # The question bases, drawn afresh: a base's question layer moves with the speck and ring lists.
    members_of = collections.defaultdict(dict)
    for code, q in state.get("questions", {}).items():
        if code in by_code and not by_code[code].is_country:
            members_of[q["base"]][code] = names.get(code, code)
    frame_jobs = []
    stem_of_base: dict[str, str] = {}
    for base, entry in sorted(state.get("bases", {}).items()):
        if base not in members_of:
            continue
        iso3, host = media.parse_base(base)[0], entry["base"]
        group = sharedmaps.group_of(host)
        if group == "" and iso3 in sharedmaps.COUNTRY_MAP_COUNTRIES:
            continue
        stem = cli._question_stem(iso3, group)
        stem_of_base[base] = stem
        frame_jobs.append(sharedmaps.FrameJob(iso3, host, str(scratch / base), True, {}, cfg, members_of[base],
                                              questionmaps.listed_specks(odd, stem),
                                              stem in questionmaps.ANSWERED_RING_MAPS,
                                              stem in questionmaps.DASH_RULE_MAPS,
                                              stem in questionmaps.EDGE_RING_MAPS,
                                              stem in questionmaps.PAINTED_OVER_MAPS))
    questions = dict(state.get("questions", {}))
    # Each base and each question map set is drawn on its own and its outcome kept in the scratch folder, so a guard
    # one map raises (`OddTileUnlisted`, `CutRemnantUnlisted`, `AnsweredRingsUnlisted` ...) is recorded against that
    # map's cards instead of ending the run, and a rerun draws only what is missing or failed.
    bases_done = _resumed(scratch / BASES_DONE)
    todo = [j for j in frame_jobs if "error" in bases_done.get(Path(j.base_out).name, {"error": ""})
            or not Path(j.base_out).exists()]
    print(f"clickcheck: drawing {len(todo)} of {len(frame_jobs)} question base(s) into {scratch} ...", flush=True)
    _run_each(_frame_one, todo, workers, lambda job: Path(job.base_out).name, scratch / BASES_DONE, bases_done)
    errors: dict[str, dict] = {}
    for job in frame_jobs:
        name = Path(job.base_out).name
        done = bases_done.get(name, {})
        if "error" in done:
            errors[name] = {"error": done["error"], "cards": sorted(job.question or {})}
            continue
        for code in [c for c, q in questions.items() if q.get("base") == name]:
            del questions[code]
        for code, how in (done.get("question") or {}).items():
            questions[code] = {"base": name, "how": how}
    planned = {**state, "questions": questions}
    cache = SimpleNamespace(dir=scratch)
    jobs, _keys = cli._question_jobs(cfg, codes, cache, lambda c: "", names, planned)
    results = _resumed(scratch / QUESTIONS_DONE)
    todo = [job for job, _ in jobs if "error" in results.get(job.stem, {"error": ""})]
    print(f"clickcheck: drawing {len(todo)} of {len(jobs)} question map set(s) into {scratch} ...", flush=True)
    _run_each(_question_one, todo, workers, lambda job: job.stem, scratch / QUESTIONS_DONE, results)
    cards = {}
    for job, whole in jobs:
        done = results.get(job.stem, {})
        if "error" in done:
            errors[job.stem] = {"error": done["error"], "cards": sorted(job.cards)}
        how = done.get("how") or job.how or {}
        for code in job.cards:
            h = how.get(code)
            level = 0 if by_code[code].is_country else 1
            if h in ("whole", "ringed", "inset") or "error" in done:
                cards[code] = (level, whole)
            elif h == "tile":
                cards[code] = (level, done.get("tiles", {}).get(code) or whole)
    (scratch / "clickcheck_planned.json").write_text(
        json.dumps({"cards": cards, "errors": errors,
                    "results": {s: {k: v for k, v in r.items() if k != "view"} for s, r in results.items()}},
                   indent=1, sort_keys=True),
        encoding="utf-8")
    # What each listed rule did per stem, for the stale-key check: the rings left off its whole map (the base's and
    # the job's) and the moved-land cut's remnants.
    rules: dict[str, dict] = {}
    for base, stem in stem_of_base.items():
        left = bases_done.get(base, {}).get("rings_left_off")
        if left is not None:
            rules.setdefault(stem, {"left_off": []})["left_off"] += left
    for job, _ in jobs:
        done = results.get(job.stem, {})
        if done.get("rings_left_off") is not None:
            rules.setdefault(job.stem, {"left_off": []})["left_off"] += done["rings_left_off"]
        if done.get("cut_remnants") is not None:
            rules.setdefault(job.stem, {})["cut_remnants"] = done["cut_remnants"]
    add_measured_specks(rules, results)
    (scratch / "clickcheck_rules.json").write_text(json.dumps(rules, indent=1, sort_keys=True), encoding="utf-8")
    jobs_specks = {job.stem: job.specks for job, _ in jobs}
    jobs_specks["__table__"] = tuple(odd)
    jobs_specks["__errors__"] = errors
    jobs_specks["__rules__"] = rules
    return cards, jobs_specks, {job.stem for job, _ in jobs}


BASES_DONE = "clickcheck_bases.json"
QUESTIONS_DONE = "clickcheck_questions.json"


def _resumed(path: Path) -> dict:
    """A planned run's kept outcomes, ``{name: outcome}``; empty where there are none."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _frame_one(job) -> dict:
    """One question base drawn (`sharedmaps.render_frame`): its question layer's ``how`` per card, or the guard it
    raised as ``{"error": "Name: message"}``."""
    from . import sharedmaps

    try:
        _out, result = sharedmaps.render_frame(job)
    except Exception as exc:          # a guard is the finding, recorded against the base's cards
        return {"error": f"{type(exc).__name__}: {exc}"}
    stats = result["stats"] or {}
    return {"question": stats.get("question") or {}, "rings_left_off": stats.get("rings_left_off", [])}


def _question_one(job) -> dict:
    """One question map set drawn (`questionmaps.render_question`), or the guard it raised as ``{"error": ...}``."""
    from . import questionmaps

    try:
        return questionmaps.render_question(job)
    except Exception as exc:          # a guard is the finding, recorded against the map's cards
        return {"error": f"{type(exc).__name__}: {exc}"}


def _run_each(fn, jobs: list, workers: int, name_of, keep: Path, done: dict) -> None:
    """``fn`` over ``jobs``, one to a process, each outcome put in ``done`` under ``name_of(job)`` and ``done`` written
    to ``keep`` as each finishes, so a rerun resumes."""
    from concurrent.futures import ProcessPoolExecutor, as_completed

    def record(job, outcome):
        done[name_of(job)] = outcome
        if "error" in outcome:
            print(f"clickcheck: {name_of(job)}: {outcome['error'][:300]}", flush=True)
        Path(keep).write_text(json.dumps(done, indent=1, sort_keys=True, default=list), encoding="utf-8")

    if workers <= 1 or len(jobs) <= 1:
        for job in jobs:
            record(job, fn(job))
        return
    with ProcessPoolExecutor(max_workers=min(workers, len(jobs))) as pool:
        futures = {pool.submit(fn, job): job for job in jobs}
        for future in as_completed(futures):
            record(futures[future], future.result())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.clickcheck", description=__doc__.split("\n\n")[0])
    ap.add_argument("--approved", type=datasets.resolve, help="a tested build's folder: its manifest.json and world.apkg")
    ap.add_argument("--built", type=datasets.resolve, help="a built manifest.json; its media from --media")
    ap.add_argument("--media", type=datasets.resolve, nargs="+", default=[Path("build/media")])
    ap.add_argument("--planned", type=datasets.resolve, help="draw the next build's question maps into this scratch folder")
    ap.add_argument("--from-planned", type=datasets.resolve, help="re-read a --planned scratch folder without drawing again")
    ap.add_argument("--odd-table", type=datasets.resolve, help="the state's odd_tile_maps.tsv, for its cluster cards")
    ap.add_argument("--out", type=datasets.resolve, help="the state's rows")
    ap.add_argument("--diff", type=datasets.resolve, nargs=2, metavar=("OLD", "NEW"))
    ap.add_argument("--report", type=datasets.resolve, help="the diff's rows (default reports/question_regression/<date>.tsv)")
    ap.add_argument("--jobs", type=int, default=1)
    args = ap.parse_args(argv)
    from . import sharedmaps

    if args.diff:
        old, new = read_rows(args.diff[0]), read_rows(args.diff[1])
        diff = diff_rows(old, new, sharedmaps.COUNTRY_MAP_COUNTRIES, claim_codes())
        report = args.report or REGRESSION_DIR / f"{datetime.date.today().isoformat()}.tsv"
        write_diff(report, diff)
        text = summary(old, new, diff)
        report.with_suffix(".summary.txt").write_text(text + "\n", encoding="utf-8")
        print(text)
        print(f"wrote {report}")
        return 1 if any(r.get("fail") for r in new.values()) or lost_cards(old, new) else 0
    stale = []
    clusters = odd_clusters(args.odd_table) if args.odd_table else frozenset()
    if args.approved:
        manifest = json.loads((args.approved / "manifest.json").read_text(encoding="utf-8"))
        cards, media = manifest_cards(manifest), ApkgMedia(args.approved / "world.apkg")
    elif args.built:
        cards, media = manifest_cards(json.loads(args.built.read_text(encoding="utf-8"))), DirMedia(*args.media)
    elif args.planned or args.from_planned:
        scratch = args.planned or args.from_planned
        if args.planned:
            cards, jobs_specks, stems = planned_state(scratch, args.jobs)
        else:
            from . import questionmaps

            saved = json.loads((scratch / "clickcheck_planned.json").read_text(encoding="utf-8"))
            cards = {c: tuple(v) for c, v in saved["cards"].items()}
            stems = set(saved["results"])
            odd = questionmaps.load_odd_table(datasets.resolve("assets/notes") / questionmaps.ODD_TILE_FILE)
            jobs_specks = {s: questionmaps.listed_specks(odd, s) for s in stems}
            jobs_specks["__table__"] = tuple(odd)
            jobs_specks["__errors__"] = saved.get("errors", {})
            jobs_specks["__rules__"] = _resumed(scratch / "clickcheck_rules.json")
            add_measured_specks(jobs_specks["__rules__"], saved["results"])
        guard_errors = jobs_specks.pop("__errors__", {})
        media = DirMedia(scratch, *args.media)
        clusters = clusters or odd_clusters(datasets.resolve("assets/notes/odd_tile_maps.tsv"))
    else:
        ap.error("one of --approved, --built, --planned, --from-planned or --diff")
    rows = state_rows(cards, media, clusters, args.jobs)
    if args.planned or args.from_planned:
        add_guard_failures(rows, guard_errors)
        stale = stale_hand_lists({r["code"]: r for r in rows}, stems, jobs_specks)
        for name, entry in sorted(guard_errors.items()):
            stale.append(f"guard raised on {name}: {entry['error'][:200]}")
    if args.out:
        write_rows(args.out, rows)
        print(f"wrote {len(rows)} row(s) to {args.out}")
    fails = [r for r in rows if r.get("fail")]
    tally = collections.Counter(f.split(":")[0] for r in fails for f in r["fail"].split(";"))
    print(f"{len(rows)} click card(s); hard failures: "
          + (", ".join(f"{k} {v}" for k, v in sorted(tally.items())) or "none"))
    for line in stale:
        print(f"  STALE {line}")
    return 1 if fails or stale else 0


if __name__ == "__main__":
    sys.exit(main())
