"""A country's subdivision maps drawn once and shared: the frame's base and each card's overlay.

**SVG only for maps** (ruled 2026-11-11 by Jens Nordmark (@nordmarj): "retain capability to render png but the project
will transition to use svg only for maps ... reusing main map and locators"). The subdivision cards framed on their
country share their main canvas exactly - the same projection, extent and layout - and, since the locator of such a card
is centred on that frame (`engine.Card.frame_locator`), their locator too. So a frame's cards show one **base**,
`<ISO3>-b<n>.svg` (every sibling in the sibling style, the card's own region among them; the frame's locator), with a
transparent **overlay** of their own stacked on it, `<code>-o.svg` (the region, its lakes, the ring or the detail
panel's frame, the whole detail panel, the region and its dot on the locator) - both names ruled the same day by Jens
Nordmark (@nordmarj). A card stacks them as two images in one grid cell (`notes.map_field`, `wif_deck.region.CSS`), so
whatever a webview does to one picture it does to the other (AnkiDroid's image max-height shortened an absolutely placed
overlay, 2026-11-11).

**Proved, not assumed.** Every card a run draws writes its standalone map, `<code>-m.svg`, and a card framed on its
country its overlay from the same plan (`engine.Engine.render`). A frame's base is drawn from one member
(`Frame.base_code`), and every member is checked on the pixels: base and overlay rasterised with resvg, composited,
and compared with the standalone map, which is the card as it would be drawn whole. A card shares only where at most
`MAX_DIFF_SHARE` of its pixels differ by `DIFF_AT` or more; any other shows its standalone map - a claiming unit whose
own claim is hatched on the main map, Oecusse's own zone tint, a locator of another width. The result is cached
under the member's and the base's keys (`check_key`), so an unchanged card is not checked again.

**Which member draws the base**: never one that draws something of its own in the shared layers
(`own_layer_cards`: a claiming unit, `boundaries.SUBDIVISION_OWN_ZONES`), so a frame with no other member has none.
**A frame's cards are split by their locator** (`Frame.locator`): a card whose locator is centred on the frame shares a
base only with the cards whose centred locator is the same, and the cards whose locator is not centred, each drawing it
whole in its overlay, share a base with none (a whole locator's sea is transparent, so a base's locator would show
through it: Russia, 2026-11-11); the base is drawn by its group's first member by code that is no own-layer card. **The bases of a country are numbered** in the order of their groups' first codes, from 1.
"""
from __future__ import annotations

import html
import io
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from . import judgements as _judgements
from . import media
from . import worldreads
from .codes import Level, RegionCode

# The version of the split itself: what a base and an overlay hold, and the check. Part of every base's key.
SHAREDMAPS_ALGORITHM_VERSION = 1
# A pixel differs where a channel is off by this much (0-255), and a card shares only where at most this share of
# its pixels do (measured 2026-11-11 on 214 cards: every card sharing exactly lay under 0.00005; the misses at
# 0.005-0.02).
DIFF_AT = 64
MAX_DIFF_SHARE = 0.0005
base_name = media.base_basename

# The question layer (`question_layer`): its version, part of the question base's key. Sizes as ruled 2026-11-10 by
# Jens Nordmark (@nordmarj), on a measurement: a region is clearly visible on the whole map where a
# phone 360 px wide (the drawing at most 518 px tall) shows it at 300 px2 and 12 px across; tappable land smaller than
# that is ringed, 9 px at least and 4 px clear of it, unless that near readable land; foreign land within this reach of
# the map's centre counts as readable land. The hit paths are simplified by this much (canvas px): a tap's tolerance is
# a fingertip.
QUESTION_LAYER_VERSION = 5   # 2: the regions tagged in the drawing (2026-11-11); 3: only parts within reach (2026-11-12);
                             # 4: a ring overlapping another card's sends both to a tile (2026-11-12);
                             # 5: a card the drawing does not tag outlined, dashed (2026-11-12)
RING_OVERLAP_PX2 = 0.01      # canvas px2 two rings share before one tap answers both
PHONE_WIDTH_PX, PHONE_HEIGHT_PX = 360, 518
VISIBLE_AREA_PX, VISIBLE_SIDE_PX = 300, 12
RING_MIN_PX, RING_GAP_PX = 9, 4
QUESTION_CONTEXT_REACH_DEG = 100
HIT_SIMPLIFY_PX = 0.75
OUTLINE_COLOR, OUTLINE_DASH = "#6b6b6b", "4 2"     # an untagged card's outline on the front (`question_layer`)
# A subdivision card with less than this share of its land on its country's question base is off it (`question_layer`,
# ``min_on_map``), so it gets an inset (`questionmaps.add_insets`), never a tile of the sliver that shows: Alaska's
# Panhandle was its whole question (2026-11-18). Measured 2026-11-18 over the 1,205 cards a base left as `tile` or
# `off-map`: US-AK 0.012, every other at least 0.84.
OFF_MAP_MIN_SHARE = 0.5
OFF_MAP_VERSION = 1
# The cards the rule above moves off their base, as that measurement found them: the bases naming one carry
# `OFF_MAP_VERSION` in their key (`base_key`), so no other base is redrawn. A card the rule moves must be listed.
# The rows: assets/notes/question_map_lists.tsv, rows `off-map`.
OFF_MAP_CARDS = _judgements.loaded()['sharedmaps.OFF_MAP_CARDS']
# The country cards `level0_sources.toml` draws from another dataset than Natural Earth whose ground Natural Earth's
# countries layer folds into another country's row, a copy of its own outline (`moved_land`): Australia's row holds
# Cocos and Christmas Island, New Zealand's Tokelau, France's Guadeloupe, Martinique, Mayotte and Reunion, the
# Netherlands' the Caribbean Netherlands. A region map drew the copy as the holder's land beside the card's own
# (2026-11-18: an offset South Keeling atoll tagged Australia was the only wrong answer on Cocos' 231x tile). Measured
# 2026-11-18: every `level0_sources.toml` row whose code
# has no row of its own in the countries layer.
# The rows: assets/notes/question_map_lists.tsv, rows `folded`.
FOLDED_LEVEL0 = _judgements.loaded()['sharedmaps.FOLDED_LEVEL0']
# The same for a country card that has a row of its own in the layer, but whose own land (`level0_sources.toml`) that
# layer paints mostly as other countries' rows - at least `UNDER_OTHER_SHARE` of it: Natural Earth's Vatican City is
# 0.012 km2 in a hole of Italy's row, the card's own 0.49 km2 lies 97.5% under Italy's, so a region map drew the card's
# ground as Italy (found 2026-11-19 on Southern Europe's map; Jens Nordmark (@nordmarj): fix it "generally, not per
# code"). Measured 2026-11-19 over every `level0_sources.toml` card: VAT 0.975, then GIB 0.385, SMR 0.285, SXM 0.274,
# LIE 0.236 - mostly their own row's. Measured again 2026-11-19 over every country card a region map asks on, 279:
# KAB 1.000, USG 1.000, VAT 0.975, ESH 0.664 - Baikonur, Guantanamo and Western
# Sahara listed too (ruled 2026-11-19 by Jens Nordmark (@nordmarj): "list all three", so a tap there answers the card
# on M49-143, M49-029 and M49-015).
# `moved_land` takes them; a region map whose member passes the share unlisted raises (`under_other_rows`).
UNDER_OTHER_SHARE = 0.5
# The rows: assets/notes/question_map_lists.tsv, rows `under-other`.
UNDER_OTHER_LEVEL0 = _judgements.loaded()['sharedmaps.UNDER_OTHER_LEVEL0']
# A country card with no row of its own in Natural Earth's countries layer whose land lies, at least
# `LUMPED_SHARE` of it, inside one row of its own state (ruled 2026-11-20 by Jens Nordmark (@nordmarj), on an eye
# review of the built question maps: "no dashing pointing at the answer"): a
# region map drew it untagged inside its sovereign's row, and its dashed outline was the only mark on the map pointing
# at it - the answer given away. It is cut out of that row and drawn as its own tagged region (`moved_land`), as
# `UNDER_OTHER_LEVEL0` is. Measured 2026-11-20 over every country card:
# Bouvet Island and Svalbard in Norway's row, French Guiana in France's, the Pratas Islands in China's,
# each 100%. A region map's member so lumped that is not listed raises (`lumped_rows`).
LUMPED_SHARE = 0.5
# The rows: assets/notes/question_map_lists.tsv, rows `lumped`.
LUMPED_LEVEL0 = _judgements.loaded()['sharedmaps.LUMPED_LEVEL0']
# The dashed outline (`OUTLINE_DASH`) only where a card's land overlaps another state's land (the same ruling): the
# Antarctic claims over Antarctica, the de facto states, the claimant cards. A card the drawing does not tag whose land
# shown lies less than `DASH_OTHER_SHARE` on another state's land (`question_layer`, ``dash_rule``) - a speck the
# drawing has no fill for, an atoll on its own country's row - is drawn with no outline, its hit path kept. Only the
# maps `questionmaps.DASH_RULE_MAPS` lists apply it and carry `DASH_RULE_VERSION` in their key (`base_key`,
# `questionmaps.job_key`); an unlisted map on which it would leave an outline off, or which draws a `LUMPED_LEVEL0`
# card tagged, raises.
DASH_OTHER_SHARE = 0.5
DASH_RULE_VERSION = 1
# A whole map keeps the rings of the cards asked elsewhere, as visible wrong answers, but drops a ring part more than
# `EDGE_RING_MAX_OFF` outside the map (ruled 2026-11-20 by Jens Nordmark (@nordmarj), on the same review: Brazil's ring
# on Antarctica's map 99% off its edge); a card asked on the map keeps its own ring however it lies (USA's on Northern
# America's, 47% off). A tile keeps every ring in view. Only the maps `questionmaps.EDGE_RING_MAPS` lists apply it and
# carry `EDGE_RINGS_VERSION` in their key; an unlisted whole map on which it would drop a ring part raises.
EDGE_RING_MAX_OFF = 0.5
EDGE_RINGS_VERSION = 1


class DashRuleUnlisted(ValueError):
    """A map would leave a card's dashed outline off, or draws a `LUMPED_LEVEL0` card tagged, and
    `questionmaps.DASH_RULE_MAPS` does not list it."""


# **A card whose own ring lies mostly off its whole question map asks on a tile** (ruled 2026-11-22 by Jens Nordmark
# (@nordmarj), "Zoomed tile", on an inspection of the built maps: the Chatham Islands sat on the
# right edge of New Zealand's base, 32% of their ring on it, the rest outside the crop the front shows): a card
# `question_layer` would ask ``ringed`` on a whole map (a base, a region's or a country's own map) with more than
# `EDGE_RING_MAX_OFF` of its ring off the map is asked ``tile`` instead, as a card too small to read is - a tile of the
# base holding the whole islands, the whole map in its gutter. The same measure as the edge-ring rule's for the cards
# asked elsewhere (2026-11-20), here for the card's own question. Measured 2026-11-22 on every card the build recorded
# ``ringed`` (110, on their whole maps as built): only NZ-CIT (32% on; the next lowest, Wallis and Futuna on
# Polynesia's map, 55%). Only a map naming a card `EDGE_ASKED_CARDS` lists carries `EDGE_ASKED_VERSION` in its key
# (`base_key`, `questionmaps.job_key`); an unlisted card the rule would move raises (`EdgeAskedUnlisted`).
# **No subdivision card is listed since 2026-12-19** (ruled that day by Jens Nordmark (@nordmarj), "One map for all"):
# the Chatham Islands' tile held them nearly alone, so its framing gave the answer away. A country with such a card asks
# all its cards on one map framed on their own land instead (`COUNTRY_MAP_COUNTRIES`), which holds every ring.
EDGE_ASKED_VERSION = 1
# The rows: assets/notes/question_map_lists.tsv, rows `edge-asked`.
EDGE_ASKED_CARDS = _judgements.loaded()['sharedmaps.EDGE_ASKED_CARDS']


class EdgeAskedUnlisted(ValueError):
    """A card's own ring lies more than `EDGE_RING_MAX_OFF` off its whole question map, and `EDGE_ASKED_CARDS` does
    not list it."""


class EdgeRingsUnlisted(ValueError):
    """A whole map would drop a ring part more than `EDGE_RING_MAX_OFF` off its edge, and `questionmaps.EDGE_RING_MAPS`
    does not list it."""


# --- the host's ground under a moved card (2026-11-20) -----------------------------------------------------------
# A moved card (`moved_land`) drawn over ground its host state holds - Svalbard in Norway's row, Baikonur in
# Kazakhstan's, Western Sahara west of the Berm (`disputed_areas.tsv`'s B19, held by Morocco) - is cut out of the host's
# row, so on the host's question a tap there was "you tapped Svalbard", though the ground is the host's (ruled
# 2026-11-20 by Jens Nordmark (@nordmarj), on a review of every map's design): under the card's own fill the question
# map carries an invisible path tagged with the host's code (`host_ground_layer`), its ground the moved card's land as
# drawn - within the area's ground where a `disputed_areas.tsv` key is named. The front answers the topmost tagged
# element, so a tap there still answers the moved card; on the host's question the back's `isPointInFill` on the host's
# elements makes it a hit, as Argentine Antarctica's ground under the British claim is (XQA under XQC). The path is
# drawn first, under every fill, and an inline `!important` keeps it unpainted even where the back highlights the host's
# elements. ``moved card -> (host, disputed_areas.tsv key or None)``. Only where the host is asked on the map; only the
# maps `questionmaps.HOST_GROUND_MAPS` lists draw it and carry `HOST_UNDER_VERSION` in their key; an unlisted map on
# which it would draw raises (`HostGroundUnlisted`).
# The rows: assets/notes/question_map_lists.tsv, rows `host-ground`.
HOST_GROUND_UNDER = _judgements.loaded()['sharedmaps.HOST_GROUND_UNDER']
HOST_UNDER_VERSION = 1
HOST_UNDER_STYLE = "fill-opacity:0 !important;stroke:none !important"


class HostGroundUnlisted(ValueError):
    """A question map would carry a host's ground under a moved card (`HOST_GROUND_UNDER`) and
    `questionmaps.HOST_GROUND_MAPS` does not list it."""


def canvas_of(plan: dict) -> list:
    """What a plan's main canvas is to the question layer: ``[crs, extent, width px, height px]``."""
    main = plan["main"]
    return [str(main.crs), [float(v) for v in main.extent], float(plan["width_px"]), float(plan["height_px"])]


def canvas_projector(canvas: list) -> tuple:
    """``(within_reach, projected, clipped)`` of a canvas (`canvas_of`): whether a geometry's own point lies within
    `QUESTION_CONTEXT_REACH_DEG` of the map's centre; a geometry in canvas px, unclipped; and one clipped a little beyond
    the canvas."""
    import math

    import numpy as np
    import shapely

    from . import prepared as P

    crs, (e0, e1, e2, e3), w, h = canvas
    sx, sy = w / (e2 - e0), h / (e3 - e1)
    pad = 0.05 * max(w, h)
    lon0, lat0 = P.centre_of(crs)

    def within_reach(g) -> bool:
        q = g.representative_point()
        la1, lo1, la2, lo2 = map(math.radians, (lat0, lon0, q.y, q.x))
        c = math.sin(la1) * math.sin(la2) + math.cos(la1) * math.cos(la2) * math.cos(lo2 - lo1)
        return math.degrees(math.acos(max(-1.0, min(1.0, c)))) < QUESTION_CONTEXT_REACH_DEG

    def projected(geom):
        """In canvas px, unclipped: only the parts within reach of the map's centre (2026-11-12): a part near the
        projection's antipode blows up to cover the whole canvas, as Argentina's did on Eastern Asia's map and took
        every tap there."""
        if geom is None or geom.is_empty:
            return shapely.GeometryCollection()
        near = [p for p in shapely.get_parts(geom) if not p.is_empty and within_reach(p)]
        if not near:
            return shapely.GeometryCollection()
        g = shapely.make_valid(P.project_geoms([P.heal(shapely.union_all(near))[0]], crs)[0])
        return shapely.transform(g, lambda xy: np.column_stack([(xy[:, 0] - e0) * sx, (e3 - xy[:, 1]) * sy]))

    def clipped(g):
        if g.is_empty:
            return g
        return P.areal(shapely.make_valid(shapely.clip_by_rect(g, -pad, -pad, w + pad, h + pad)))

    return within_reach, projected, clipped


def on_canvas(canvas: list, geom, source: str):
    """A country's ground on a canvas as `question_layer` takes it, in canvas px: a row of the countries layer
    (``"rows"``) only where its own point lies within reach, a card's own land (``"cards"``) part by part."""
    import shapely

    within_reach, projected, clipped = canvas_projector(canvas)
    if source == "rows" and (geom is None or geom.is_empty or not within_reach(geom)):
        return shapely.GeometryCollection()
    return clipped(projected(geom))


def canvas_px(plan: dict):
    """A geometry in lon/lat to the plan's main canvas px, as `question_layer` projects one: only the parts within
    `QUESTION_CONTEXT_REACH_DEG` of the map's centre, clipped a little beyond the canvas."""
    _within_reach, projected, clipped = canvas_projector(canvas_of(plan))
    return lambda geom: clipped(projected(geom))


def host_ground(store, plan: dict, drawn_svg: str, names: dict, asked) -> dict:
    """``host -> its ground under the moved cards`` in canvas px, for each `HOST_GROUND_UNDER` pair whose host is
    asked on the map (``asked``) and whose moved card the drawing tags (``drawn_svg``): the card's land as drawn, cut
    to the area's ground where the pair names one."""
    import shapely

    from . import prepared as P

    pairs = [(m, h, k) for m, (h, k) in sorted(HOST_GROUND_UNDER.items()) if h in asked and m in names and h in names]
    if not pairs:
        return {}
    drawn = drawn_land(drawn_svg, [m for m, _, _ in pairs])
    to_px = None
    out: dict = {}
    for moved, host, key in pairs:
        g = drawn.get(moved)
        if g is None or g.is_empty:
            continue
        if key is not None:
            to_px = to_px or canvas_px(plan)
            area = to_px(store.disputed_features()[key])
            g = P.areal(shapely.make_valid(g.intersection(area))) if not area.is_empty else shapely.GeometryCollection()
        if not g.is_empty and g.area > 0:
            out[host] = g if host not in out else shapely.union_all([out[host], g])
    return out


def host_ground_layer(ground: dict, names: dict) -> str:
    """The group of invisible host-tagged paths (`host_ground`), or ``""``."""
    if not ground:
        return ""
    out = ['<g class="wifhost" fill="#000" fill-opacity="0" stroke="none">']
    for host, g in sorted(ground.items()):
        out.append(f'<path class="rg hg" style="{HOST_UNDER_STYLE}" data-code="{host}" '
                   f'data-name="{html.escape(names.get(host) or host, quote=True)}" d="{_path_d(g)}"/>')
    out.append("</g>")
    return "".join(out)


def with_host_ground(svg_text: str, layer: str) -> str:
    """``svg_text`` with ``layer`` drawn first, right after the root's opening tag, under every fill."""
    if not layer:
        return svg_text
    if not svg_text.startswith("<svg "):
        raise ValueError("sharedmaps: not a question map written by with_question_layer")
    i = svg_text.index(">") + 1
    return svg_text[:i] + layer + svg_text[i:]
# A speck (`questionmaps.plan_tiles`' odd-one-out rule, ruled 2026-11-18 by Jens Nordmark (@nordmarj): "a speck, no ring
# and no tile") is asked on the whole map with no ring: its ring is left out of the map it is asked on
# (`question_layer`'s ``no_ring``, the stem's specks as `odd_tile_maps.tsv` lists them), though still measured, so how
# every other card shows is unchanged. Measured 2026-11-19: the specks a map rang. The maps naming one carry
# `SPECK_RING_VERSION` in their key (`base_key`, `questionmaps.job_key`), so no other map is redrawn; a speck the layer
# would ring that is not listed raises.
SPECK_RING_VERSION = 1
# Prickly Pear Cays (AIA.16_1) and Redonda (AG-11) are in neither this list nor `SPECK_MARKER_CARDS`: each is asked
# whole on its tiny country's own map (2026-11-19), no speck. Tongatapu (TO-01) is not in `SPECK_MARKER_CARDS`: a
# speck on Tonga's own map, but 42 px2 there, seen.
# The rows: assets/notes/question_map_lists.tsv, rows `speck-no-ring`.
SPECK_RING_CARDS = _judgements.loaded()['sharedmaps.SPECK_RING_CARDS']
# The speck's mark (ruled 2026-11-19 by Jens Nordmark (@nordmarj): "Fixed marker", then, on sample sheets, "I think
# we use cricles rather than the diamond. with a proper zoom circles
# will work fine"): a speck too small to see on the map it is asked on - under 25 px2 or 6 px across (its box's longer
# side) on a 375 px phone - is marked there by an ordinary ring, the shape and style of every other card's ring
# (`RING_MIN_PX` at least, `RING_GAP_PX` clear of its land, the ring group's grey), drawn in the island-ring group
# (`wifrings`) as class ``mk``, so the front shows it on every question asked on that map and an `<img>` never does.
# Unlike a ring it is the speck's tap area on the speck's own question only; on any other, the land under the tap
# answers (`wif_deck.region.CLICK_FRONT_SCRIPT`). Where a ring the map draws for another card already holds the speck's land, the
# mark is drawn with no stroke: nothing is added, the tap area kept. A speck already visible gets none - except one
# drawn over another country's row (`UNDER_OTHER_LEVEL0`), whose edge is in no border layer, so its land shows no
# outline at any size: it is marked whatever its size (2026-11-19: Baikonur, 8 px across on Central Asia's map, drawn
# and tagged but invisible). The floor is taken on the shape as drawn, the land a 375 px phone shows (`drawn_land`),
# not on the region before drawing (ruled 2026-11-19 by Jens Nordmark (@nordmarj): Benin's Littoral, 25.2 px2 as a
# region and 20.3 px2 as drawn, lake-punched and simplified, and the Falklands, 25.2 and 24.7, had gone unmarked). The
# maps marking one carry `SPECK_MARKER_VERSION` in their key (`base_key`, `questionmaps.job_key`), so no other map is
# redrawn; a speck the rule would mark that is not listed raises.
SPECK_MARKER_VERSION = 3       # 1: a grey diamond on a white halo; 2: an ordinary ring; 3: the floor on the drawn shape
SPECK_PHONE_WIDTH_PX = 375                     # the phone the floor is measured on (`PHONE_WIDTH_PX` scaled to it)
SPECK_FLOOR_AREA_PX2, SPECK_FLOOR_SIDE_PX = 25.0, 6.0
SPECK_MARKER_SPEC = (SPECK_PHONE_WIDTH_PX, SPECK_FLOOR_AREA_PX2, SPECK_FLOOR_SIDE_PX, RING_MIN_PX, RING_GAP_PX)
# Rings only for the cards answered on a map (ruled 2026-11-19 by Jens Nordmark (@nordmarj), after Anguilla's base
# showed seventeen stacked rings round Prickly Pear Cays, every one a card asked on a tile): a map draws a card's ring
# only where the card is asked on that map - on a whole map, a card shown ``whole`` or ``ringed``; on a tile, a card
# whose question is that tile. A ring left off is still measured, so how every card shows is unchanged
# (`question_layer`'s ``answered``). Only the maps `questionmaps.ANSWERED_RING_MAPS` lists apply it and carry
# `ANSWERED_RINGS_VERSION` in their key; an unlisted map on which it would leave a ring off raises.
ANSWERED_RINGS_VERSION = 1


class AnsweredRingsUnlisted(ValueError):
    """A map would draw a ring of a card not asked on it, which `questionmaps.ANSWERED_RING_MAPS` does not list."""


# A country the whole of which is tiny on its question base (ruled 2026-11-19 by Jens Nordmark (@nordmarj): "somethig
# must be wrong about the zooming when it comes to anguilla, it could easily be one single map"): the base is its
# subdivision cards' main map, grown by `engine.Card._grow` until 5% of it is land, so Anguilla's frames the Caribbean
# and its cards were asked on tiles at x65-x231. Its subdivision cards ask instead on one map framed on the cards' own
# frames (`questionmaps.region_view`), `<ISO3>-q.svg`, as a country whose cards share no base does; the backs keep
# their maps. The measure: the box of all its cards' land on the base's main map, as a share of the main map's width
# (`country_share`); under `COUNTRY_MAP_SHARE` the country is listed in `COUNTRY_MAP_COUNTRIES` (measured 2026-11-19),
# and an unlisted one under it raises (`render_frame`). **A country with a card whose own ring lies mostly off its base is
# listed too** (ruled 2026-12-19 by Jens Nordmark (@nordmarj), "One map for all", on New Zealand: the Chatham Islands at
# its base's edge; `EDGE_RING_MAX_OFF`), whatever its share.
COUNTRY_MAP_SHARE = 0.05
# Its map is framed on the cards' own land with `questionmaps.REGION_PAD`, floored at this extent instead of a card's
# `RenderSpec.min_extent_m` (40 km, which left Nauru's 6 km a speck in the middle of its map).
COUNTRY_MAP_MIN_EXTENT_M = 1_000.0
# The rows: assets/notes/question_map_lists.tsv, rows `country-map`.
COUNTRY_MAP_COUNTRIES = _judgements.loaded()['sharedmaps.COUNTRY_MAP_COUNTRIES']


# **A card just under the readable floor that would be alone on a tile stays on its country's own map** (ruled 2026-12-19
# by Jens Nordmark (@nordmarj), "The shared map", on Auckland: 290 phone px2 on New Zealand's, and its own tile held it
# in the middle, which gives the answer away): on a map of `COUNTRY_MAP_COUNTRIES` a listed card counts as ``whole``
# from this share of `VISIBLE_AREA_PX`. Measured that day over all 15 such maps: Auckland, and three districts of
# Anguilla (270-291 px2) which share a tile with four other cards, so are not listed. Only a map asking a listed card
# carries `NEAR_FLOOR_VERSION` in its key. The rows: assets/notes/question_map_lists.tsv, rows `near-floor`.
NEAR_FLOOR_VERSION = 1
NEAR_FLOOR_SHARE = 0.9
NEAR_FLOOR_CARDS = _judgements.loaded()['sharedmaps.NEAR_FLOOR_CARDS']


class CountryMapUnlisted(ValueError):
    """A country's cards are under `COUNTRY_MAP_SHARE` of their question base, and `COUNTRY_MAP_COUNTRIES` does not
    list it."""


def country_share(regions: dict, width: float) -> float:
    """The box of every card's land (``regions``: code -> its region in canvas px) as a share of ``width``."""
    import shapely

    gs = [g for g in regions.values() if g is not None and not g.is_empty]
    if not gs:
        return 1.0
    x0, _y0, x1, _y1 = shapely.union_all(gs).bounds
    return (x1 - x0) / width
# The rows: assets/notes/question_map_lists.tsv, rows `speck-marker`.
SPECK_MARKER_CARDS = _judgements.loaded()['sharedmaps.SPECK_MARKER_CARDS']


def ring_around(parts, s: float, segments: int = 24):
    """The ring `question_layer` draws round ``parts`` (canvas px) at ``s`` phone px per canvas px: a disc per part,
    `RING_GAP_PX` clear of its box and `RING_MIN_PX` at least, each cluster of overlapping discs its convex hull."""
    import math

    import shapely
    from shapely.geometry import Point

    discs = []
    for p in parts:
        x0, y0, x1, y1 = p.bounds
        r = max(math.hypot(x1 - x0, y1 - y0) / 2 + RING_GAP_PX / s, RING_MIN_PX / s)
        discs.append(Point((x0 + x1) / 2, (y0 + y1) / 2).buffer(r, segments))
    if not discs:
        return None
    return shapely.union_all([p.convex_hull for p in shapely.get_parts(shapely.union_all(discs))])


def speck_markers(regions: dict, specks, s: float, view, drawn=None, shapes: dict | None = None) -> dict:
    """Each speck (``specks``) too small to see where ``regions`` (code -> its region in canvas px) shows it on the
    map ``view`` (a box in canvas px), at ``s`` phone px per canvas px on the build's phone (`PHONE_WIDTH_PX`):
    code -> ``(its mark, shown)``, the mark an ordinary ring round the parts shown (`ring_around`), ``shown`` False
    where a ring in ``drawn`` (the rings the map draws for other cards) already holds them. ``shapes`` (code -> the
    land the drawing shows, canvas px: `drawn_land`) is what the floor is measured on where given; a speck the drawing
    shows no land of is under it."""
    import shapely

    sm = s * SPECK_PHONE_WIDTH_PX / PHONE_WIDTH_PX
    held = shapely.union_all(list(drawn)) if drawn else None
    out = {}
    for code in sorted(specks):
        g = regions.get(code)
        if g is None or g.is_empty:
            continue
        shown = g.intersection(view)
        parts = [p for p in shapely.get_parts(shown) if not p.is_empty and p.area > 0]
        if not parts:
            continue
        mine = None if shapes is None else shapes.get(code)
        seen = shown if shapes is None else (shapely.Polygon() if mine is None else mine.intersection(view))
        x0, y0, x1, y1 = seen.bounds if not seen.is_empty else (0.0, 0.0, 0.0, 0.0)
        if (code not in UNDER_OTHER_LEVEL0 and seen.area * sm * sm >= SPECK_FLOOR_AREA_PX2
                and max(x1 - x0, y1 - y0) * sm >= SPECK_FLOOR_SIDE_PX):
            continue    # visible: its own edge shows (one drawn over another row's has none to show)
        land = shapely.union_all(parts)
        out[code] = (ring_around(parts, s), not (held is not None and held.contains(land)))
    return out


def drawn_land(drawn_svg: str, codes, hits=()) -> dict:
    """``code -> the land the drawing shows`` for each of ``codes``, in canvas px: the drawing's root units, its main
    map at the origin (`with_question_layer`'s ``data-wifq`` is ``0 0 w h``). A tagged card's fills (`Card.tag_regions`)
    as drawn - simplified and lake-punched as the store's level draws them -, else the hit path the layer writes for it
    (``hits``: ``(code, its land shown)``, written at `HIT_SIMPLIFY_PX`). Read with `clickcheck`'s reader, which the
    regression check measures the same files with, so the two cannot disagree on a speck."""
    import shapely

    from .clickcheck import QuestionMap, path_rings, rings_geometry

    want = set(codes)
    found: dict = {}
    for _order, code, g, _inset in QuestionMap(drawn_svg, land_fills=frozenset()).rg:
        if code in want:
            found.setdefault(code, []).append(g)
    for code, g in hits:
        if code in want and code not in found:
            found[code] = [rings_geometry(path_rings(_path_d(g, HIT_SIMPLIFY_PX)), even_odd=True)]
    return {c: shapely.union_all(gs) for c, gs in found.items()}


# --- a card the claimed-ground paint covers (ruled 2026-11-26 by Jens Nordmark (@nordmarj)) -----------------------
# On a country `claimed_ground_countries.tsv` lists, the ground a claiming unit claims and does not hold is painted in
# the foreign land's fill over the unit's own tagged fill, its edge and the sibling lines under it (`wif_map.engine`'s
# `paint_claimed_ground`, ruled 2026-11-20). A unit wholly so claimed - Sevastopol, Crimea, Somaliland's five regions,
# Abkhazia - is so drawn on its question map as foreign land with no edge of its own: its tag keeps the tap, but
# nothing shows where it lies (found 2026-11-26 by Jens Nordmark (@nordmarj) on AnkiDroid: Sevastopol 99% under it,
# 0.4 px2 left on a 375 px phone). Two parts, on the front only (the rings' group an `<img>` never draws), so the backs
# and every member's pixel check are unchanged:
# - **the speck floor is measured on the land the paint leaves visible** (`painted_over`), carrying out the ruling of
#   2026-11-19 ("measured on the shape as drawn"): UA-40 takes its ring mark, as RU-SVS does on Russia's map;
# - **a tagged card whose shown land lies at least `DASH_OTHER_SHARE` under the paint is outlined dashed**, as a card
#   the drawing does not tag is where its land lies on another state's (2026-11-20): the paint draws the card's land as
#   another state's, so its lost edge comes back on the front ("Half, as shown").
# Only the maps `questionmaps.PAINTED_OVER_MAPS` lists apply it and carry `PAINTED_OVER_VERSION` in their key
# (`base_key`, `questionmaps.job_key`); an unlisted map it would change raises (`PaintedOverUnlisted`).
PAINTED_OVER_VERSION = 1


class PaintedOverUnlisted(ValueError):
    """A map's claimed-ground paint would mark a speck or outline a card (`painted_over`), and
    `questionmaps.PAINTED_OVER_MAPS` does not list it."""


def painted_over(drawn_svg: str, codes=None) -> dict:
    """``code -> (its tagged land as drawn, the part of it under paint drawn later)`` in canvas px, for each card the
    subdivision map ``drawn_svg`` tags (of ``codes``, where given) that later paint covers at all. The paint is an
    untagged path in the foreign land's fill (`render.RenderSpec.context_fill`) drawn after the card's fill: on a
    subdivision map only the claimed-ground paint is (the world is drawn first, and a layer's strip is painted in its
    own fill). Empty where the drawing has no such path. Read with `clickcheck`'s reader, as `drawn_land` is."""
    import shapely

    from wif_map.render import RenderSpec

    from .clickcheck import QuestionMap

    fill = RenderSpec().context_fill.lower()
    first = drawn_svg.find('class="rg"')
    if first < 0 or drawn_svg.lower().find(f'fill="{fill}"', first) < 0:
        return {}
    qm = QuestionMap(drawn_svg, land_fills=frozenset({fill}))
    if not qm.land_at:
        return {}
    want = None if codes is None else set(codes)
    tree = shapely.STRtree([g for _o, g in qm.land_at])
    land: dict = {}
    under: dict = {}
    for order, code, g, _inset in qm.rg:
        if want is not None and code not in want:
            continue
        later = [qm.land_at[int(i)][1] for i in tree.query(g) if qm.land_at[int(i)][0] > order]
        land.setdefault(code, []).append(g)
        if later:
            cov = shapely.make_valid(g.intersection(shapely.union_all(later)))
            if not cov.is_empty and cov.area > 0:
                under.setdefault(code, []).append(cov)
    return {c: (shapely.union_all(land[c]), shapely.union_all(gs)) for c, gs in under.items()}


# A card's grouping digests (`signatures`) are the engine's (`wif_map.engine`, since 2026-11-23); `_digest`
# keys this module's checks too.
from wif_map.engine import _digest, signatures  # noqa: E402, F401


def own_layer_cards(notes_dir: Path) -> frozenset:
    """The cards that draw something of their own in the layers a base holds, so never draw one: the claiming units
    (`disputed_units.tsv`'s ``card``, their own claim hatched), the claimant cards (`boundaries.CLAIMANT_UNITS`,
    their own ground in the style of who holds it, `render.OWN_STYLES`: RU-DON's claimed outline drawn into Russia's
    claimant base showed on all six, 2026-11-12) and `boundaries.SUBDIVISION_OWN_ZONES`."""
    from .boundaries import CLAIMANT_UNITS, SUBDIVISION_OWN_ZONES

    path = Path(notes_dir) / "disputed_units.tsv"
    claiming = set()
    if path.exists():
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        header = lines[0].split("\t") if lines else []
        col = header.index("card") if "card" in header else 1
        claiming = {line.split("\t")[col] for line in lines[1:] if line.strip()}
    return frozenset(claiming | set(CLAIMANT_UNITS) | set(SUBDIVISION_OWN_ZONES))


def group_of(code: str) -> str:
    """The cards a card shares a base and a question map with, within its country: ``""`` for its first level,
    ``"other-area"`` for a second tier on it (`boundaries.TIER_UNITS`), which is drawn without the subdivisions inside
    it (ruled 2026-11-16 by Jens Nordmark (@nordmarj)) and asked about on a map of its own tier alone;
    ``"second-level-subdivision"`` for a second-level card (`second_level_units.tsv`), whose tier has bases and a
    question map of its own likewise (ruled 2026-12-08 by Jens Nordmark (@nordmarj))."""
    from . import secondlevel
    from .boundaries import TIER_UNITS

    if secondlevel.is_unit(code):
        return secondlevel.LEVEL_NAME
    return "other-area" if code in TIER_UNITS else ""


def set_of(code: str, country: str, stems: dict | None = None) -> tuple:
    """The cards a card is asked among, on one question map: ``(country, group)`` (`group_of`), and on an other-area
    card the rest that parts it from others of its tier. **How it is drawn**, where it is several units as one, a union
    of cards, a division or a claim: each kind's frame holds its own cards alone (`boundaries.TIER_JOINED`,
    `union_frame`, `division_frame`), so a card of one is no answer on another's map, and a kind with one card in the
    country asks on none. **And its part's own map** (``stems``: `mapparts.tier_stems`), where it has one."""
    from .boundaries import TIER_CLAIMS, TIER_DIVISIONS, TIER_JOINED, TIER_UNIONS

    group = group_of(code)
    if group != "other-area":
        return country, group
    kind = next((name for name, held in (("joined", TIER_JOINED), ("union", TIER_UNIONS), ("division", TIER_DIVISIONS),
                                         ("claim", TIER_CLAIMS)) if code in held), "")
    stem = (stems or {}).get(code, "")
    return (country, group, kind, stem) if kind or stem else (country, group)


def question_stem(code: str, country: str, stems: dict | None = None) -> str:
    """The stem of the question map a subdivision card asks on, which its tiles, its state and the lists name: the
    country's alpha-3 for its first level, ``PSE-a`` for a second tier's (`group_of`), so neither's meets the other's;
    an other-area card's part may name another (``stems``: `mapparts.tier_stems`, ``ESP-a2``)."""
    group = group_of(code)
    return (stems or {}).get(code) or (media.tier_stem(country, group) if group else country)


@dataclass(frozen=True)
class Frame:
    iso3: str
    n: int
    signature: str
    members: tuple
    base_code: str
    locator: str | None
    group: str = ""                # `group_of` its members: a second tier's frame never holds a first-level card

    @property
    def name(self) -> str:
        return base_name(self.iso3, self.n, self.group)


def frames(stats: dict, countries: dict, own_layer: frozenset, stems: dict | None = None) -> list:
    """The frames of two or more cards among ``stats`` (code -> a card's stats with `signatures`), ``countries`` code
    -> ISO3; numbered per country in the order of their first codes, an other-area tier's (`group_of`) after its
    first level's, so adding one renumbers no base; a tier whose bases carry its stem (`media.STEM_BASE_TIERS`: a
    second level's, `BEL-l2-b1`) is numbered on its own, so a first-level frame renumbers none of its bases (ruled
    2026-12-08 by Jens Nordmark (@nordmarj)). Only cards asked among each other share one (`set_of`, with ``stems``): a
    base draws the siblings of its own cards. A frame whose every member is in ``own_layer`` has no base."""
    groups: dict = {}
    for code in sorted(stats):
        sig = (stats[code] or {}).get("frame")
        if sig is not None:
            groups.setdefault((countries[code], group_of(code), set_of(code, countries[code], stems), sig), []).append(code)
    split = []
    for (iso3, group, _, sig), members in groups.items():
        # A card whose locator is centred on the frame leaves it to the base, so it shares a base only with the cards
        # holding that same locator (Russia, 2026-11-11: a base drawn without one took it off 40 cards); a card whose
        # locator is not centred draws it whole in its overlay, where the base's locator would show through its
        # transparent sea, so those share a base with no locator.
        by_loc: dict = {}
        for code in members:
            by_loc.setdefault(stats[code].get("locator"), []).append(code)
        split += [(iso3, group, sig, loc, cards) for loc, cards in by_loc.items()]
    out = []
    numbered: Counter = Counter()
    for iso3, group, sig, loc, cards in sorted(split, key=lambda s: (s[0], s[1], s[4][0])):
        candidates = [c for c in cards if c not in own_layer and stats[c].get("locator") == loc]
        if len(cards) < 2 or not candidates:
            continue
        counter = (iso3, group) if group in media.STEM_BASE_TIERS else iso3
        numbered[counter] += 1
        out.append(Frame(iso3, numbered[counter], sig, tuple(cards), candidates[0], loc, group))
    return out


def base_key(frame: Frame, base_card_key: str, question: dict | None = None, no_ring=(),
             answered_rings: bool = False, dash_rule: bool = False, edge_rings: bool = False,
             painted_rule: bool = False) -> str:
    """A base's cache key: the split's version, the frame and its locator, and the key of the card it is drawn from
    (its fingerprint, geometry and data: whatever moves that card's map moves its base); for the country's question
    map, the question layer's version and the cards it names (``question``: code -> name), the specks it leaves
    unringed (``no_ring``) where one is in `SPECK_RING_CARDS`, those it marks where one is in
    `SPECK_MARKER_CARDS`, and the answered-rings, dash and edge-ring rules where they apply (``answered_rings``,
    ``dash_rule``, ``edge_rings``: `questionmaps.ANSWERED_RING_MAPS`, `DASH_RULE_MAPS`, `EDGE_RING_MAPS`), and the
    claimed-ground paint rule where it does (``painted_rule``: `questionmaps.PAINTED_OVER_MAPS`)."""
    parts = [SHAREDMAPS_ALGORITHM_VERSION, frame.signature, frame.locator, frame.base_code, base_card_key]
    if question is not None:
        parts += [QUESTION_LAYER_VERSION, sorted(question.items())]
        off = sorted(set(question) & OFF_MAP_CARDS)
        if off:
            # Only a base naming a card the off-map rule moves (`OFF_MAP_CARDS`): no other base is redrawn.
            parts += [OFF_MAP_VERSION, OFF_MAP_MIN_SHARE, off]
        edge_asked = sorted(set(question) & EDGE_ASKED_CARDS)
        if edge_asked:
            # Only a base naming a card the edge-asked rule moves (`EDGE_ASKED_CARDS`, 2026-11-22).
            parts += [EDGE_ASKED_VERSION, EDGE_RING_MAX_OFF, edge_asked]
        unringed = sorted(set(no_ring) & set(question) & SPECK_RING_CARDS)
        if unringed:
            # Only a base asking a speck it would ring (`SPECK_RING_CARDS`): no other base is redrawn.
            parts += [SPECK_RING_VERSION, unringed]
        marked = sorted(set(no_ring) & set(question) & SPECK_MARKER_CARDS)
        if marked:
            # Only a base asking a speck it marks (`SPECK_MARKER_CARDS`): no other base is redrawn.
            parts += [SPECK_MARKER_VERSION, list(SPECK_MARKER_SPEC), marked]
        if answered_rings:
            # Only a base `questionmaps.ANSWERED_RING_MAPS` lists: no other base is redrawn.
            parts += [ANSWERED_RINGS_VERSION]
        if dash_rule:
            # Only a base `questionmaps.DASH_RULE_MAPS` lists (2026-11-20): no other base is redrawn.
            parts += [DASH_RULE_VERSION, DASH_OTHER_SHARE]
        if edge_rings:
            # Only a base `questionmaps.EDGE_RING_MAPS` lists (2026-11-20).
            parts += [EDGE_RINGS_VERSION, EDGE_RING_MAX_OFF]
        if painted_rule:
            # Only a base `questionmaps.PAINTED_OVER_MAPS` lists (2026-11-26).
            parts += [PAINTED_OVER_VERSION, DASH_OTHER_SHARE]
    return _digest(parts)


def question_frames(frames: list, stems: dict | None = None) -> dict:
    """``the cards asked together (`set_of`) -> Frame``: the base each country's click cards ask on (ruled 2026-11-11 by
    Jens Nordmark (@nordmarj): "use the base name"), the frame most of its cards share, ties to the first by number;
    a second tier (`group_of`) asks on a base of its own tier, never on its first level's, and a part of the other-area
    tier with a map of its own on its own (``stems``: `mapparts.tier_stems`). Every base holds every
    card of its group in the sibling layer, so any would do; one is chosen so only it carries the layer."""
    out: dict = {}
    for f in frames:
        key = set_of(f.base_code, f.iso3, stems)
        if key not in out or len(f.members) > len(out[key].members):
            out[key] = f
    return out


def check_key(card_key: str, key_of_base: str) -> str:
    """What a member's check is cached under: its own key and its base's, and the line check's version
    (`LINE_CHECK_VERSION`: a new line check re-checks every member, re-drawing nothing)."""
    return _digest([card_key, key_of_base, LINE_CHECK_VERSION])


def shares(check: dict | None) -> bool:
    """A member shares where its composite matches its whole map (`MAX_DIFF_SHARE`) and loses no border line, frame
    or ring the whole map draws (`LINE_LOSS_MAX_PX`); a check recorded before the line check shares nothing."""
    return (bool(check) and check.get("diff64", 1.0) <= MAX_DIFF_SHARE
            and check.get("lines_lost", LINE_LOSS_MAX_PX + 1) <= LINE_LOSS_MAX_PX)


# The line-aware check (ruled 2026-11-20 by Jens Nordmark (@nordmarj)): the share of
# pixels off says nothing of a border line lost under a card's overlay - KE-43's Ilemi line, the Line of Control on
# PK-JK, 178 and 197 pixels of line on a 375 px phone, passed at 0.0004. A pixel is a line's where the whole map
# draws it in a line colour (`LINE_CHECK_COLOURS`: the strong and light border lines) within `LINE_COLOUR_TOL`,
# opaque; it is lost where the composite is `LINE_LOST_AT` or more off that colour. The tolerance leaves out the
# anti-aliased rim of every line and coast, so an archipelago's thousand edges cost nothing. The ring's and the detail
# frame's dark red is not checked: both are drawn in the overlay alone, above the base, so the composite cannot lose
# them, and the colour is the highlight's edge too, whose rim against a sibling the composite blends differently
# (BD-A: 14 px of edge, no line). Keyed on its own (`check_key`), never on `SHAREDMAPS_ALGORITHM_VERSION`: a new
# check re-draws no base.
LINE_CHECK_VERSION = 1
LINE_CHECK_COLOURS = ("#262626", "#7a7a7a")   # render.BORDER_LINE_COLOUR, render.BORDER_LIGHT_COLOUR
LINE_COLOUR_TOL = 24
LINE_LOST_AT = 48
LINE_LOSS_MAX_PX = 10


def line_loss(standalone, composite) -> int:
    """The pixels of ``standalone`` (an RGBA image) drawn in a line colour that ``composite`` does not draw in it."""
    import numpy as np

    a = np.asarray(standalone, dtype=np.int16)
    c = np.asarray(composite, dtype=np.int16)
    lost = np.zeros(a.shape[:2], dtype=bool)
    opaque = a[..., 3] >= 200
    for colour in LINE_CHECK_COLOURS:
        rgb = np.array([int(colour[i:i + 2], 16) for i in (1, 3, 5)], dtype=np.int16)
        line = opaque & (np.abs(a[..., :3] - rgb).max(axis=2) <= LINE_COLOUR_TOL)
        off = (np.abs(c[..., :3] - rgb).max(axis=2) >= LINE_LOST_AT) | (c[..., 3] < 200)
        lost |= line & off
    return int(lost.sum())


# --- the pixel check ---------------------------------------------------------------------------------------------

def raster(path: Path):
    """An SVG rasterised by resvg at its own size, RGBA."""
    import resvg_py
    from PIL import Image

    from .assets import _on_a_deep_stack

    text = Path(path).read_text(encoding="utf-8")
    data = _on_a_deep_stack(lambda: bytes(resvg_py.svg_to_bytes(svg_string=text)))
    return Image.open(io.BytesIO(data)).convert("RGBA")


def compare(standalone, base, overlay) -> dict:
    """The standalone raster against the base with the overlay composited on it (images, or paths to SVGs):
    ``diff64`` and ``diff16``, the share of pixels off by that much in any channel, and ``max``."""
    import numpy as np

    a = raster(standalone) if isinstance(standalone, (str, Path)) else standalone
    b = (raster(base) if isinstance(base, (str, Path)) else base).copy()
    o = raster(overlay) if isinstance(overlay, (str, Path)) else overlay
    if not a.size == b.size == o.size:
        return {"diff64": 1.0, "diff16": 1.0, "max": 255, "sizes": [list(a.size), list(b.size), list(o.size)]}
    b.alpha_composite(o)
    x, y = np.asarray(a, dtype=np.int16), np.asarray(b, dtype=np.int16)
    d = np.abs(x - y).max(axis=2)
    return {"diff64": round(float((d >= DIFF_AT).mean()), 6), "diff16": round(float((d >= 16).mean()), 6),
            "max": int(d.max()), "lines_lost": line_loss(a, b)}


# --- the question layer: the base as the click card's whole-country map ------------------------------------------

def _region_px(store, iso3: str, code: str, to_px, level: Level = Level.ADM1):
    """A card's region as the deck draws it, in the base's canvas pixels (a claimant card by its recipe); a country
    card (``level``) its own outline."""
    from .boundaries import CLAIMANT_UNITS

    if code in CLAIMANT_UNITS:
        geom = store.claimant_geometry(code)
    else:
        rc = RegionCode(value=code, level=level, country=code if level == Level.COUNTRY else iso3)
        geom = store.drawn_geometry(rc, store.record(rc).geometry)
    return to_px(geom)


def _path_d(geom, simplify: float | None = None) -> str:
    """Absolute path data, one decimal, for a geometry's polygons (`simplify` in canvas px first)."""
    import shapely

    if simplify:
        geom = shapely.simplify(geom, simplify)
    out = []
    for p in shapely.get_parts(geom):
        if p.geom_type != "Polygon" or p.is_empty:
            continue
        for ring in [p.exterior, *p.interiors]:
            xy = list(ring.coords)[:-1]
            if len(xy) >= 3:
                out.append("M" + " ".join(f"{x:.1f},{y:.1f}" for x, y in xy) + "Z")
    return "".join(out).replace(".0,", ",").replace(".0 ", " ")


def _less_remnants(geom, near):
    """``geom`` less every part lying wholly inside ``near`` (the cut grown by `questionmaps.CUT_REMNANT_PX`); ``geom``
    itself where ``near`` is None."""
    import shapely

    if near is None or geom.is_empty:
        return geom
    parts = [p for p in shapely.get_parts(geom) if not p.is_empty and not near.contains(p)]
    return shapely.union_all(parts) if parts else shapely.Polygon()


def moved_land_codes() -> frozenset:
    """The country cards a region map cuts Natural Earth's copy of and draws from their own land (`moved_land`)."""
    from .boundaries import ANTARCTIC_OVERTURE_LAND, OVERTURE_CARD_LAND

    return (frozenset(ANTARCTIC_OVERTURE_LAND) | frozenset(OVERTURE_CARD_LAND) | FOLDED_LEVEL0 | UNDER_OTHER_LEVEL0
            | LUMPED_LEVEL0)


@worldreads.excusing
def lumped_rows(store, codes) -> dict:
    """``code -> share`` for each country card among ``codes`` with no row of its own in Natural Earth's countries
    layer whose own land lies at least `LUMPED_SHARE` inside one row of its own state (`store.state_of`): the cards a
    region map would draw untagged inside their sovereign's row (`LUMPED_LEVEL0`)."""
    import shapely

    ne = store.countries()
    labels = list(ne.index)
    geoms = list(ne.geometry)
    tree = shapely.STRtree(geoms)
    out = {}
    for code in sorted(set(codes) - set(labels)):
        rc = RegionCode(value=code, level=Level.COUNTRY, country=code)
        try:
            own = shapely.make_valid(store.drawn_geometry(rc, store.record(rc).geometry))
        except (LookupError, FileNotFoundError):
            continue
        if own.is_empty or own.area <= 0:
            continue
        mine = store.state_of(code)
        best = 0.0
        for i in tree.query(own):
            lab, g = labels[int(i)], geoms[int(i)]
            if g is not None and store.state_of(lab) == mine:
                best = max(best, own.intersection(g).area / own.area)
        if best >= LUMPED_SHARE:
            out[code] = best
    return out


@worldreads.excusing
def under_other_rows(store, codes) -> dict:
    """``code -> share`` of each country card's own land that Natural Earth's countries layer paints as other rows, for
    the cards among ``codes`` with a row of their own there and at least `UNDER_OTHER_SHARE` so painted (shares of
    lon/lat area; a ratio, so the projection's scale cancels well enough at these sizes)."""
    import shapely

    ne = store.countries()
    labels = list(ne.index)
    geoms = list(ne.geometry.values)
    tree = shapely.STRtree(geoms)
    out = {}
    for code in sorted(set(codes) & set(labels)):
        rc = RegionCode(value=code, level=Level.COUNTRY, country=code)
        own = shapely.make_valid(store.drawn_geometry(rc, store.record(rc).geometry))
        if own.is_empty or own.area <= 0:
            continue
        under = 0.0
        for i in tree.query(own):
            if labels[int(i)] != code and geoms[int(i)] is not None:
                under += own.intersection(geoms[int(i)]).area
        if under / own.area >= UNDER_OTHER_SHARE:
            out[code] = under / own.area
    return out


@worldreads.excusing
def moved_land(store, codes) -> dict:
    """``code -> (Natural Earth's copy, the card's own land)``, lon/lat, for the country cards among ``codes`` whose land
    is not Natural Earth's (`boundaries.ANTARCTIC_OVERTURE_LAND`, `OVERTURE_CARD_LAND`, `FOLDED_LEVEL0`). A region map
    draws the world from Natural Earth, so it showed Peter I's island 8.6 km north of the card's, tagged as Antarctica,
    and Serranilla Bank's speck 15 km west of its cays, while the cards' own land was drawn nowhere (2026-11-13); it now
    cuts the copy and draws the land, as each card's own map does (`BoundaryStore._world_for`). So for a card
    `level0_sources.toml` moved off a copy Natural Earth folds into another country's row (`FOLDED_LEVEL0`, 2026-11-18:
    Cocos' atoll drawn twice, Australia's copy offset across the card's own), and for a card whose own land that layer
    paints mostly as another country's row (`UNDER_OTHER_LEVEL0`, 2026-11-19: Vatican City under Italy).

    A country `outline_island_countries.tsv` lists (`src/outlineislands.py`) keeps its row and gains beside it the
    islands of its card that row lacks: nothing is cut, and the land drawn is those islands alone."""
    import shapely

    from . import outlineislands

    out = {}
    moved = moved_land_codes()
    listed = set(getattr(store, "outline_island_countries", None) or {}) - moved
    if set(codes) & (listed | moved):
        worldreads.note("copies", sorted(set(codes) & (listed | moved)))
    for code in sorted(set(codes) & listed):
        added = outlineislands.islands([store.country_geometry(code)], store.natural_earth_geometry(code))
        if added:
            out[code] = (shapely.Polygon(), shapely.union_all(added))
    for code in sorted(set(codes) & moved):
        rc = RegionCode(value=code, level=Level.COUNTRY, country=code)
        out[code] = (store.natural_earth_geometry(code), store.drawn_geometry(rc, store.record(rc).geometry))
    return out


@worldreads.excusing
def question_layer(store, plan: dict, iso3: str, names: dict, tagged: frozenset = frozenset(),
                   level: Level = Level.ADM1, collect: dict | None = None,
                   phone_scale: float | None = None, ring_always: frozenset = frozenset(),
                   collect_context: list | None = None, min_on_map: float | None = None,
                   off_map_cards: frozenset | None = None, no_ring: frozenset = frozenset(),
                   no_ring_cards: frozenset | None = None, marker_cards: frozenset | None = None,
                   answered: frozenset | None = None, answered_rings: bool = False,
                   dropped: list | None = None, drawn_svg: str | None = None,
                   dash_rule: bool = False, undashed: list | None = None, whole_map: bool = False,
                   asked: frozenset | None = None, edge_rule: bool = False,
                   edge_dropped: list | None = None, painted_rule: bool = False,
                   painted: list | None = None, remnant_px: float | None = None,
                   near_floor: frozenset = frozenset()) -> tuple[str, dict]:
    """The click card's layer of a country's question base: ``(svg fragment, {code: how})``.

    The base's drawing holds each region's own fill, tagged with its card code (``tagged``: `Card.tag_regions`,
    `svgmap.TAG_PREFIX`); the fragment holds, over the main map, one transparent path keyed on its code
    (``data-code``, with ``data-name``) for each card the drawing does not tag - a claimant card its country does not
    hold, drawn in no sibling layer - for the card's script to hit-test and paint, and the grey rings round tiny islands in a group the
    file hides (``display="none"``) and the front's script shows: an `<img>` on a back draws neither, so the base's
    pixels, and every member's check, are unchanged. ``how`` is how a phone shows each card on the whole map, measured
    on the main map alone at `PHONE_WIDTH_PX` (the front crops off the panel column): ``whole``; ``ringed``, a region
    made only of ringed islands; ``tile``, too small, waiting for a zoomed tile - or ringed where its ring overlaps
    another card's, which one tap would answer both (ruled 2026-11-12 by Jens Nordmark (@nordmarj): Nauru's 14
    districts shared one ring); ``off-map``, not on the canvas. ``ring_always``: cards ringed wherever too small to
    read, beside readable land too (a tile zoomed out to show a neighbour, `questionmaps.plan_tiles`).
    ``level``: the cards' level, a country card's region map (`src/questionmaps.py`) asking on countries;
    ``collect`` receives each region in canvas pixels, ``collect_context`` every country's land the map draws within
    reach (`questionmaps.plan_tiles` simulates a tile's layer on both); ``phone_scale``, phone px per canvas px where
    the drawing is shown at another size than its own (an inset, `questionmaps.add_insets`); ``min_on_map``, on a
    country's question base (`render_frame`), the share of a card's land (within reach) the main map must show for a
    card it would send to a tile: one with less is ``off-map``, for an inset (`OFF_MAP_MIN_SHARE`: Alaska).
    ``no_ring``: the specks asked on this map, whose rings are measured (``how`` and the overlaps are unchanged) but not
    drawn; with ``no_ring_cards`` (`SPECK_RING_CARDS`), a speck so unringed that is not in it raises. Each of them too
    small to see on the map gets a ring mark (`speck_markers`) in the ring group, its own tap area on its own
    question; with ``marker_cards`` (`SPECK_MARKER_CARDS`), a speck so marked that is not in it raises. With
    ``drawn_svg`` (the map's drawing), the floor is measured on the speck's land as drawn (`drawn_land`).
    ``answered`` (a tile: the cards whose question it is) or ``answered_rings`` (a whole map: the cards it shows
    ``whole`` or ``ringed``): only those cards' rings are drawn (`ANSWERED_RINGS_VERSION`), the rest measured as before;
    ``dropped`` receives every card whose ring the map would draw but for that rule, applied or not.
    ``dash_rule``: a card the drawing does not tag is outlined dashed only where its land shown lies on another state's
    (`DASH_OTHER_SHARE`); ``undashed`` receives every card that rule leaves with no outline, applied or not.
    ``whole_map`` (a base, a region's or a country's own map, never a tile): a ring part of a card not asked there
    (``asked``, the cards whose question is this map, else every one of ``names``; shown ``whole`` or ``ringed``) more
    than `EDGE_RING_MAX_OFF` off the map is dropped where ``edge_rule``; ``edge_dropped`` receives ``(code, share off)``
    for each, applied or not.
    ``near_floor``: the cards ``whole`` from `NEAR_FLOOR_SHARE` of the readable floor (`NEAR_FLOOR_CARDS`).
    ``painted_rule`` (a subdivision map with ``drawn_svg``): where the claimed-ground paint covers a tagged card
    (`painted_over`), a speck's floor is measured on the land the paint leaves visible, and a card whose shown land
    lies at least `DASH_OTHER_SHARE` under it is outlined dashed (`PAINTED_OVER_VERSION`); ``painted`` receives
    ``(what, code)`` for each change it makes, ``"mark"`` or ``"dash"``, applied or not.

    On a region map (``level`` a country's), the cards are judged on the ground the drawing gives them: a Natural Earth
    row (``store.countries()``) tagged in the drawing loses the ground of the cards drawn over it untagged, and every
    card but a moved one loses the moved cards' copies and land (`moved_land`), which the drawing cuts. A tagged card
    that is no such row - the map's host drawn as its own card (``iso3``: Argentine Antarctica, wholly inside the
    British claim) or a moved card - keeps its ground: a tap on it is judged inside it whatever is drawn over it
    (2026-11-18: XQA's region had been cut to slivers along its edges, and asked on a featureless 196x tile).
    ``remnant_px`` (a region map `questionmaps.CUT_REMNANT_MAPS` lists): a part of a cut row, or of the land no card
    holds, lying wholly within that many canvas px of the cut is dropped, as the drawing drops it
    (`engine.Card.cut_region_land`), so no remnant the map does not show is tapped or ringed as its row (2026-11-28:
    Antarctica's slivers beside Peter I's cut were ringed as Antarctica, the card's only wrong answer)."""
    import math

    import numpy as np
    import shapely
    from shapely.geometry import Point, box

    from . import prepared as P

    w, h = float(plan["width_px"]), float(plan["height_px"])
    canvas = canvas_of(plan)
    within_reach, projected, clipped = canvas_projector(canvas)

    def to_px(geom):
        return clipped(projected(geom))

    on_map = {}
    if min_on_map is None:
        regions = {code: _region_px(store, iso3, code, to_px, level) for code in sorted(names)}
    else:
        regions = {}
        for code in sorted(names):
            whole = P.areal(_region_px(store, iso3, code, projected, level))
            regions[code] = clipped(whole)
            if not whole.is_empty and whole.area > 0:
                on_map[code] = whole.intersection(box(0, 0, w, h)).area / whole.area
    if level == Level.COUNTRY:
        # What the map reads of every country card's own land, before any is cut (`src/worldreads.py`).
        worldreads.note_ground("cards", canvas, regions)
    moved = moved_land(store, names) if level == Level.COUNTRY else {}
    if level == Level.COUNTRY:
        # A country card the world layer does not draw owns its ground on a region map (2026-11-12): the row it sits
        # in loses it here, so Natural Earth's Netherlands rings no Caribbean island the Caribbean Netherlands' card
        # rings. The drawing is untouched, and a tap there still lands on the card drawn over it. Only a row loses it:
        # a card drawn tagged that is no row (the host, a moved card) is judged on its own ground (2026-11-18: XQA).
        rows = set(store.countries().index)
        over = [g for c, g in regions.items() if c not in tagged and not g.is_empty]
        if over:
            cover = shapely.union_all(over)
            regions = {c: (P.areal(shapely.make_valid(g.difference(cover))) if c in tagged and c in rows else g)
                       for c, g in regions.items()}
        # The ground the drawing cuts for the moved cards (`engine.Card.cut_region_land`: Natural Earth's copy and
        # the card's own land) is no other card's, so no copy left beside the card stands in as a wrong answer
        # (2026-11-18: Australia's South Keeling, Antarctica's Peter I). Only a row loses it, as above: a card drawn
        # over a moved card's land, which is no row, keeps its ground (2026-11-19: the Sahrawi Republic's card lies
        # inside Western Sahara's, moved by `UNDER_OTHER_LEVEL0`, and was left with none - off every map, no question).
        cuts = [g for copy, own in moved.values() for g in (to_px(copy), to_px(own)) if not g.is_empty]
        if cuts:
            cut = shapely.union_all(cuts)
            near = cut.buffer(remnant_px) if remnant_px is not None else None
            regions = {c: (g if c in moved or c not in rows or g.is_empty or not g.intersects(cut)
                           else _less_remnants(P.areal(shapely.make_valid(g.difference(cut))), near))
                       for c, g in regions.items()}
    if collect is not None:
        collect.update(regions)
    ne = store.countries()
    ne_geoms = list(ne.geometry)
    ne_labels = list(getattr(ne, "index", [None] * len(ne_geoms)))
    labelled = [(lab, to_px(g)) for lab, g in zip(ne_labels, ne_geoms)
                if g is not None and not g.is_empty and within_reach(g)]
    worldreads.note_ground("rows", canvas, {str(lab): g for lab, g in labelled})
    context = [g for _, g in labelled]
    # The land of each state the map draws, as the dash rule reads it (`DASH_OTHER_SHARE`): Natural Earth's rows before
    # the moved cards' copies are cut, and each moved card's own land.
    labelled += [(c, to_px(own)) for c, (_, own) in moved.items()]
    if level == Level.COUNTRY:
        # The copies the drawing cuts (`moved_land`) are no land a tap could miss on.
        copies = [to_px(copy) for copy, _ in moved.values()]
        copies = [g for g in copies if not g.is_empty]
        if copies:
            cut = shapely.union_all(copies)
            near = cut.buffer(remnant_px) if remnant_px is not None else None
            context = [_less_remnants(P.areal(shapely.make_valid(g.difference(cut))), near) if g.intersects(cut) else g
                       for g in context]
    if collect_context is not None:
        collect_context.extend(g for g in context if not g.is_empty)
    s = phone_scale or min(PHONE_WIDTH_PX / w, PHONE_HEIGHT_PX / h)        # phone px per canvas px
    parts = [p for g in [*regions.values(), *context] for p in shapely.get_parts(g) if not p.is_empty]
    readable = [p for p in parts if p.area * s * s >= VISIBLE_AREA_PX]
    near = shapely.union_all(readable).buffer((RING_GAP_PX + RING_MIN_PX) / s) if readable else None
    view = box(0, 0, w, h)
    hits, rings, how = [], [], {}
    for code, g in regions.items():
        shown = g.intersection(view)
        if shown.is_empty:
            how[code] = "off-map"
            continue
        discs = []
        for p in shapely.get_parts(g):
            if p.is_empty or p.area * s * s >= VISIBLE_AREA_PX or (near is not None and p.intersects(near)
                                                                   and code not in ring_always):
                continue
            x0, y0, x1, y1 = p.bounds
            r = max(math.hypot(x1 - x0, y1 - y0) / 2 + RING_GAP_PX / s, RING_MIN_PX / s)
            discs.append(Point((x0 + x1) / 2, (y0 + y1) / 2).buffer(r, 24))
        ringed = None
        if discs:
            # Each cluster of overlapping rings is one outline, its convex hull (the Maldives, 2026-11-11).
            merged = shapely.union_all(discs)
            ringed = shapely.union_all([p.convex_hull for p in shapely.get_parts(merged)])
            rings.append((code, ringed))
        x0, y0, x1, y1 = shown.bounds
        floor = VISIBLE_AREA_PX * (NEAR_FLOOR_SHARE if code in near_floor else 1)
        if shown.area * s * s >= floor and min(x1 - x0, y1 - y0) * s >= VISIBLE_SIDE_PX:
            how[code] = "whole"
        elif ringed is not None and g.difference(ringed).area <= 1e-6 * max(g.area, 1e-9):
            how[code] = "ringed"
            if (whole_map and (asked is None or code in asked) and ringed.area > 0
                    and ringed.difference(view).area / ringed.area > EDGE_RING_MAX_OFF):
                # Its ring mostly off the map: asked on a tile (`EDGE_ASKED_CARDS`, 2026-11-22).
                if code not in EDGE_ASKED_CARDS:
                    raise EdgeAskedUnlisted(
                        f"sharedmaps: {code}'s own ring lies {ringed.difference(view).area / ringed.area:.0%} off its "
                        "whole question map; measure it and add a row to question_map_lists.tsv (country-map for a "
                        "subdivision's country, edge-asked for a region map's card)")
                how[code] = "tile"
        elif min_on_map is not None and on_map.get(code, 1.0) < min_on_map:
            if off_map_cards is not None and code not in off_map_cards:
                # Only a listed card carries the rule in its base's key (`base_key`): an unlisted one would change
                # its question without its base's key moving.
                raise ValueError(f"sharedmaps: {code} shows {on_map[code]:.1%} of its land on its question base, "
                                 f"under OFF_MAP_MIN_SHARE; measure it and add a row to question_map_lists.tsv (off-map)")
            how[code] = "off-map"       # a sliver of it on the map: an inset shows it (Alaska's Panhandle)
        else:
            how[code] = "tile"
        if code not in tagged:
            hits.append((code, shown))
    if len(rings) > 1:
        tree = shapely.STRtree([g for _, g in rings])
        for n, (code, g) in enumerate(rings):
            for m in tree.query(g):
                other, og = rings[int(m)]
                if other != code and g.intersection(og).area > RING_OVERLAP_PX2:
                    for c in (code, other):
                        if how.get(c) == "ringed":
                            how[c] = "tile"

    def attrs(code):
        return f'data-code="{code}" data-name="{html.escape(names.get(code) or code, quote=True)}"'
    out = ['<g class="wifq" fill="#000" fill-opacity="0" stroke="none">']
    out += [f'<path class="rg" {attrs(c)} d="{_path_d(g, HIT_SIMPLIFY_PX)}"/>' for c, g in hits]
    out.append('</g><g class="wifrings" display="none" fill="#000" fill-opacity="0" stroke="#8c8c8c" '
               'stroke-width="1">')
    unringed = sorted(c for c, _ in rings if c in no_ring)
    if no_ring_cards is not None and set(unringed) - no_ring_cards:
        raise ValueError(f"sharedmaps: the speck(s) {' '.join(sorted(set(unringed) - no_ring_cards))} would lose a "
                         "ring; measure them and add their rows to question_map_lists.tsv (speck-no-ring)")
    asked_here = (answered if answered is not None else
                  frozenset(c for c, h in how.items() if h in ("whole", "ringed")))
    left_off = sorted(c for c, _ in rings if c not in no_ring and c not in asked_here)
    if dropped is not None:
        dropped.extend(left_off)
    drawn = [(c, g) for c, g in rings if c not in no_ring
             and (c in asked_here or (answered is None and not answered_rings))]
    if whole_map:
        # A ring part mostly off the map's edge, of a card asked elsewhere (`EDGE_RING_MAX_OFF`, 2026-11-20).
        mine = (asked if asked is not None else frozenset(names)) & frozenset(c for c, h in how.items()
                                                                              if h in ("whole", "ringed"))
        kept = []
        for c, g in drawn:
            if c in mine:
                kept.append((c, g))
                continue
            parts_g = list(shapely.get_parts(g))
            stay = []
            for p in parts_g:
                off = p.difference(view).area / p.area if p.area > 0 else 0.0
                if off > EDGE_RING_MAX_OFF:
                    if edge_dropped is not None:
                        edge_dropped.append((c, round(off, 3)))
                    if edge_rule:
                        continue
                stay.append(p)
            if len(stay) == len(parts_g):
                kept.append((c, g))         # nothing dropped: drawn exactly as before
            elif stay:
                kept.append((c, shapely.MultiPolygon(stay) if len(stay) > 1 else stay[0]))
        drawn = kept
    out += [f'<path class="rh" vector-effect="non-scaling-stroke" {attrs(c)} d="{_path_d(g)}"/>' for c, g in drawn]
    shapes = drawn_land(drawn_svg, no_ring, hits) if drawn_svg is not None and no_ring else None
    markers = speck_markers(regions, no_ring, s, view, [g for _, g in drawn], shapes)
    # The claimed-ground paint over a tagged card (`painted_over`): a subdivision map only.
    cover = painted_over(drawn_svg, names) if drawn_svg is not None and level != Level.COUNTRY else {}
    if shapes is not None and cover:
        # The floor on the land the paint leaves visible (the ruling of 2026-11-19: "the shape as drawn").
        seen = {c: (P.areal(shapely.make_valid(g.difference(cover[c][1]))) if c in cover else g)
                for c, g in shapes.items()}
        on_seen = speck_markers(regions, no_ring, s, view, [g for _, g in drawn], seen)
        if painted is not None:
            painted.extend(("mark", c) for c in sorted(set(on_seen) - set(markers)))
        if painted_rule:
            markers = on_seen
    if marker_cards is not None and set(markers) - marker_cards:
        raise ValueError(f"sharedmaps: the speck(s) {' '.join(sorted(set(markers) - marker_cards))} would take a "
                         "marker; measure them and add their rows to question_map_lists.tsv (speck-marker)")
    for c, (g, shown) in sorted(markers.items()):
        # An ordinary ring in the group's style, whose inside is the speck's tap area on its own question; no stroke
        # where another card's ring already holds it.
        out.append(f'<path class="mk" vector-effect="non-scaling-stroke"{"" if shown else " stroke=\"none\""} '
                   f'{attrs(c)} d="{_path_d(g)}"/>')
    # A card the drawing does not tag is outlined where the front shows the rings, dashed as a line on the ground
    # (ruled 2026-11-12 by Jens Nordmark (@nordmarj): the Antarctic claims, Abkhazia, Russia's claim cards had nothing
    # drawn to aim at); no ``data-code``, so a tap never lands on the line. Only where its land shown lies on another
    # state's (``dash_rule``, `DASH_OTHER_SHARE`, ruled 2026-11-20): elsewhere the dash pointed at the answer. A moved
    # card (`moved_land`) is never dashed: the drawing cuts its ground out of the row it lay in (Vatican City out of
    # Italy's), so it overlaps no other card's land - it is untagged only where too small to draw.
    if hits and (dash_rule or undashed is not None):
        land = [(lab, g) for lab, g in labelled if not g.is_empty]
        tree = shapely.STRtree([g for _, g in land])
        foreign = {}
        for code, g in hits:
            if code in moved:
                foreign[code] = False
                continue
            mine = store.state_of(code)
            others = [land[int(i)][1] for i in tree.query(g)
                      if land[int(i)][0] != code and store.state_of(land[int(i)][0]) != mine]
            share = 0.0
            if others and g.area > 0:
                share = g.intersection(shapely.union_all(others)).area / g.area
            foreign[code] = share >= DASH_OTHER_SHARE
        off = sorted(c for c, _ in hits if not foreign[c])
        if undashed is not None:
            undashed.extend(off)
        if dash_rule:
            hits = [(c, g) for c, g in hits if foreign[c]]
    outlined = list(hits)
    # A tagged card the claimed-ground paint covers at least `DASH_OTHER_SHARE` of: its land shown, as
    # drawn, outlined dashed as an untagged card's is - the paint drew its edge and the sibling lines away.
    for code in sorted(cover):
        if code not in tagged or code not in names:
            continue
        land, under = cover[code]
        shown = land.intersection(view)
        if shown.is_empty or shown.area <= 0 or under.intersection(view).area / shown.area < DASH_OTHER_SHARE:
            continue
        if painted is not None:
            painted.append(("dash", code))
        if painted_rule:
            outlined.append((code, shown))
    out += [f'<path class="ol" fill="none" stroke="{OUTLINE_COLOR}" stroke-dasharray="{OUTLINE_DASH}" '
            f'vector-effect="non-scaling-stroke" d="{_path_d(g, HIT_SIMPLIFY_PX)}"/>' for _, g in outlined]
    out.append("</g>")
    return "".join(out), how


def check_listed_rules(name: str, dash_rule: bool, undashed, edge_rings: bool = False, edge_off=(),
                       tagged=frozenset(), painted_rule: bool = False, painted=()) -> None:
    """Raise where the 2026-11-20 rules would change map ``name`` that their lists do not name: an outline the dash
    rule leaves off (``undashed``) or a `LUMPED_LEVEL0` card drawn tagged (``tagged``) without ``dash_rule``, a ring
    part dropped off the edge (``edge_off``) without ``edge_rings``; and a speck marked or a card outlined under the
    claimed-ground paint (``painted``) without ``painted_rule``."""
    if painted and not painted_rule:
        raise PaintedOverUnlisted(
            f"sharedmaps: {name}'s claimed-ground paint would "
            + "; ".join(f"{'mark' if w == 'mark' else 'outline'} {c}" for w, c in sorted(set(painted)))
            + "; measure it and add a row to question_map_lists.tsv (painted-over)")
    lumped = sorted(set(tagged) & LUMPED_LEVEL0)
    if (undashed or lumped) and not dash_rule:
        raise DashRuleUnlisted(
            f"sharedmaps: {name} would leave {' '.join(sorted(undashed)) or '-'} undashed and draws "
            f"{' '.join(lumped) or 'no lumped card'} tagged; measure it and add a row to question_map_lists.tsv (dash-rule)")
    if edge_off and not edge_rings:
        raise EdgeRingsUnlisted(
            f"sharedmaps: {name} would drop ring part(s) of {' '.join(sorted({c for c, _ in edge_off}))} off its edge; "
            "measure it and add a row to question_map_lists.tsv (edge-ring)")


def tagged_codes(svg_text: str) -> frozenset:
    """The card codes whose regions the base's drawing tags (`svgmap._tag_attr`)."""
    return frozenset(re.findall(r'class="rg" data-code="([^"]+)"', svg_text))


_SVG_SIZE = re.compile(r'<svg[^>]*?\swidth="([\d.]+)" height="([\d.]+)"')
_CLIP_RECT = re.compile(r'<clipPath id="(c\d+)"><rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)"/>')


def base_locator(svg_text: str) -> str | None:
    """The globe locator a shared base draws in its gutter, as ``"<width> <height> <x> <y> <w> <h>"`` - the base's
    size and the panel's box in its units - or None where it draws none. A click card's question map shows it beside
    the question (ruled 2026-11-21 by Jens Nordmark (@nordmarj): WF-AL's tile showed Futuna and no hint
    of where in the world it lies), read from the base the back already shows, so no map is re-rendered. The panel is
    the clip box right of the main map (the box at the origin; a base that is no question base has no ``data-wifq``);
    a base draws no detail panel, so it is the only one there.

    **A locator that marks nothing gets a dot for the whole country**: two more numbers, the dot's centre, which the
    card's script draws. A base outlines its main map on its locator only from `render.PANEL_FRAME_MIN_PX`; under that
    a card's own dot says where the region lies, but that dot is in the card's overlay, which a question map does not
    draw. The dot stands at the panel's centre: a base's locator is centred on its main map (`engine.Card.frame_locator`),
    and the whole map is under `PANEL_FRAME_MIN_PX` there. It is the same for every question of the country, so it
    tells the regions apart in none."""
    size = _SVG_SIZE.search(svg_text[:2000])
    rects = [(ident, *map(float, r)) for ident, *r in _CLIP_RECT.findall(svg_text[:4000])]
    main = [r for r in rects if r[1] == 0 and r[2] == 0]
    if not size or not main:
        return None
    right = [r for r in rects if r[1] >= main[0][3]]
    if not right:
        return None
    ident, x, y, w, h = max(right, key=lambda r: r[2])
    dot = () if _locator_framed(svg_text, ident) else (x + w / 2, y + h / 2)
    return " ".join(f"{v:.4f}".rstrip("0").rstrip(".")
                    for v in (float(size.group(1)), float(size.group(2)), x, y, w, h, *dot))


def _locator_framed(svg_text: str, clip_id: str) -> bool:
    """Whether a base outlines its main map on its locator, the panel clipped by ``clip_id``: a line there in the panel
    frame's colour (`render._draw_panel_frame`)."""
    from wif_map import render

    line = f'stroke="{render.DEFAULT_SPEC.highlight_ring_color}"'
    clip = f'<g clip-path="url(#{clip_id})">'
    drawn = svg_text.partition('<g class="wifq"')[0]
    return any(group.startswith(clip) and line in group for group in re.split(r'(?=<g clip-path=)', drawn))


def with_question_layer(svg_text: str, fragment: str, width: float, height: float, names: dict | None = None,
                        whole_width: float | None = None) -> str:
    """The base's SVG with the question layer drawn last, the main map's box on its root (``data-wifq``), which
    the front's script crops the view to, and each tagged region's name (``names``: code -> name) beside its code.
    A zoomed tile (``whole_width``, its drawing's width with the gutter) shows its gutter: ``data-wifq`` is the whole
    drawing and ``data-wifqtap`` the main map, the only part a tap may land on."""
    head, tail = svg_text.rstrip(), "</svg>"
    if not head.endswith(tail) or not head.startswith("<svg "):
        raise ValueError("sharedmaps: not a base written by svgmap")
    if names:
        head = re.sub(r'class="rg" data-code="([^"]+)"', lambda m: m.group(0) + ' data-name="'
                      + html.escape(names.get(m.group(1)) or m.group(1), quote=True) + '"', head)
    box = f'data-wifq="0 0 {width:g} {height:g}" '
    if whole_width is not None:
        box = f'data-wifq="0 0 {whole_width:g} {height:g}" data-wifqtap="0 0 {width:g} {height:g}" '
    return (f'<svg {box}' + head[len("<svg "):-len(tail)] + fragment + tail)


# --- phase 2: a frame's base and its members' checks, the unit of work a pool hands out ------------------------

@dataclass
class FrameJob:
    """Everything a worker needs to draw a frame's base and check its members, and nothing it cannot pickle."""

    iso3: str
    base_code: str
    base_out: str
    draw: bool                  # the base is stale: draw it
    checks: dict                # member code -> (standalone path, overlay path), the members to check
    config: object
    question: dict | None = None    # the country's question base: every subdivision card's code -> its name
    no_ring: tuple = ()             # its specks (`odd_tile_maps.tsv`), drawn with no ring
    answered_rings: bool = False    # listed in `questionmaps.ANSWERED_RING_MAPS`: rings only for the cards asked on it
    dash_rule: bool = False         # listed in `questionmaps.DASH_RULE_MAPS`: dashed only over another state's land
    edge_rings: bool = False        # listed in `questionmaps.EDGE_RING_MAPS`: ring parts mostly off the map dropped
    painted_rule: bool = False      # listed in `questionmaps.PAINTED_OVER_MAPS`: the claimed-ground paint rule


def render_frame(job: FrameJob) -> tuple:
    """`frame_drawn`, and in a drawn base's stats, under `worldreads.READS_KEY`, what it read of the other countries."""
    with worldreads.recording() as ledger:
        out, result = frame_drawn(job)
    if result["stats"] is not None:
        result["stats"][worldreads.READS_KEY] = ledger.as_stats()
    return out, result


def frame_drawn(job: FrameJob) -> tuple:
    """Draw the base where stale (the base card's plan, `Card.draw(part="base")`), then check each member listed.
    Returns ``(base path, {"stats": the base's draw stats or None, "checks": {code: compare}})``."""
    from . import engine

    out = Path(job.base_out)
    stats = None
    if job.draw:
        eng = engine.engine_for(job.config)
        card = engine.Card(eng, RegionCode(value=job.base_code, level=Level.ADM1, country=job.iso3))
        card.tag_regions = job.question is not None
        with engine._centroid_memo():
            plan = card.decide()
            stats = card.draw(plan, out, part="base")
        from .workers import CANVASES_KEY
        stats.pop(CANVASES_KEY, None)
        if job.question is not None:
            drawn = out.read_text(encoding="utf-8")
            regions, left_off, undashed, edge_off, painted = {}, [], [], [], []
            fragment, stats["question"] = question_layer(eng.today(), plan, job.iso3, job.question,
                                                          tagged_codes(drawn), collect=regions,
                                                          min_on_map=OFF_MAP_MIN_SHARE,
                                                          off_map_cards=OFF_MAP_CARDS,
                                                          no_ring=frozenset(job.no_ring),
                                                          no_ring_cards=SPECK_RING_CARDS,
                                                          marker_cards=SPECK_MARKER_CARDS,
                                                          answered_rings=job.answered_rings, dropped=left_off,
                                                          drawn_svg=drawn, dash_rule=job.dash_rule,
                                                          undashed=undashed, whole_map=True,
                                                          edge_rule=job.edge_rings, edge_dropped=edge_off,
                                                          painted_rule=job.painted_rule, painted=painted)
            check_listed_rules(out.name, job.dash_rule, undashed, job.edge_rings, edge_off,
                               painted_rule=job.painted_rule, painted=painted)
            stats["painted"] = sorted(f"{w}:{c}" for w, c in set(painted))   # read for a stale PAINTED_OVER_MAPS stem
            stats["undashed"] = sorted(undashed)          # read by `clickcheck` for a stale DASH_RULE_MAPS stem
            stats["edge_rings_off"] = sorted({c for c, _ in edge_off})
            if left_off and not job.answered_rings:
                raise AnsweredRingsUnlisted(
                    f"sharedmaps: {out.name} would ring {' '.join(left_off)}, asked on no tile of it; measure it and "
                    "add a row to question_map_lists.tsv (answered-rings)")
            stats["rings_left_off"] = sorted(left_off)    # read by `clickcheck` for a stale ANSWERED_RING_MAPS stem
            share = country_share(regions, float(plan["width_px"]))
            if (share < COUNTRY_MAP_SHARE and group_of(job.base_code) == ""
                    and job.iso3 not in COUNTRY_MAP_COUNTRIES):
                raise CountryMapUnlisted(
                    f"sharedmaps: {job.iso3}'s cards span {share:.1%} of {out.name}'s width, under COUNTRY_MAP_SHARE; "
                    "measure it and add a row to question_map_lists.tsv (country-map)")
            out.write_text(with_question_layer(drawn, fragment, plan["width_px"], plan["height_px"], job.question),
                           encoding="utf-8")
    checks = {}
    if job.checks:
        base_img = raster(out)
        for code, (standalone, overlay) in sorted(job.checks.items()):
            checks[code] = compare(standalone, base_img, overlay)
    return str(out), {"stats": stats, "checks": checks}


def render_frames(jobs: list) -> list:
    return [render_frame(job) for job in jobs]
