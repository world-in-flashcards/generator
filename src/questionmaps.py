"""The click card's question maps beyond a country's whole base: zoomed tiles, and the M49 region maps.

**`place -> map` is built separately from `map -> place`** (ruled 2026-11-11 by Jens Nordmark (@nordmarj): "Maybe we
should simply retreat to building place->map and map->place separately since map->place was already acceptable for the
entire world"): the backs keep their maps as they are, and the click card asks on maps of its own.

- **A subdivision asks on its country's question base** (`sharedmaps.question_layer`, `NGA-b1.svg`) where a phone
  shows it clearly; **otherwise on a zoomed tile of that base**, `<ISO3>-q<zoom>-<col>-<row>.svg`: **a crop of the base
  in the base's own projection** (the same ruling, overturning "drawn north up in its own equal-area projection" of
  2026-11-10: a north-up tile turns against the base far from its centre, Kaliningrad's on Russia's), so a tile lines up
  with the map it zooms into. The tile is chosen on the base's grid (`plan_tiles`: the least zoom at which a phone shows
  the region clearly and a cell holds it inside its margin; the cells at each zoom a greedy cover, ties by a hash, never
  the cell that centres the target); a region no tile can show stays on the whole map. **The tile carries the whole
  question map in its gutter**, all land one neutral fill, the tile outlined in the ring's dark red
  (`engine.Card.draw_overview`); a tap there is no answer.
- **A subdivision off its country's question base gets an inset on it** (requested 2026-11-12 by Jens Nordmark
  (@nordmarj): "try the inset idea. Then the inset must be included on the mainland card for all questions on that
  country"): the country's own question map, `<ISO3>-q.svg` (`add_insets`), is its base with a box over the main map
  for each card the base leaves off - the card's own main map as its own card frames it, north up, scaled down - placed
  on the edge or corner toward where the card lies, clear of the country's own regions; every click card of the country
  asks on it (or on a tile of the base). **A country whose subdivisions share no base** (each framed on itself or on
  frames that differ: the French Southern Territories, the Caribbean Netherlands, Palestine, Svalbard and Jan Mayen,
  Saint Pierre and Miquelon) **asks on a map framed on its cards' own frames**, `<ISO3>-q.svg`, as a region map is.
- **A country card asks on its M49 region** (`region_jobs`), `M49-<code>-q.svg`: every country in view drawn alike in
  the world's style and tappable, only the region's members carrying a card; the frame is the union of the members'
  own frames (each as its own card frames it); the maritime borders as lines, no zone tinted; Antarctica's claims on
  one map of Antarctica, Antarctica itself no card. A card the world layer does not draw (a de facto state, a claim,
  an overseas department inside its country's row) is a transparent hit path over the drawing, tappable where it
  overlaps. Small members get tiles as a subdivision does.

Every question map is drawn by the engine (`engine.Card.draw(part="base")`): the back's map less the answer.
"""
from __future__ import annotations

import collections
import csv
import dataclasses
import hashlib
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

from wif_deck.markup import FINGERTIP_PX as MARKUP_FINGERTIP_PX

from . import media, sharedmaps
from . import worldreads
from .codes import Level, RegionCode
from . import judgements as _judgements
from . import datasets

# The version of the question maps this module draws: part of every tile's and region map's key.
QUESTION_MAPS_VERSION = 7   # 2: a spread region framed on its largest part; a region map's hit cards own their ground (2026-11-12)
                            # 3: tiles to MAX_ZOOM 1024, and none showing only the answer (2026-11-12)
                            # 4: a ringed neighbour clear of the card's ring counts; a region no zoom shows gets the
                            #    deepest tile showing a neighbour, ringed (Rockall, the Marshall Islands; 2026-11-12)
                            # 5: each candidate tile's layer simulated, not predicted; land no card holds a wrong
                            #    answer too; a ring overlapping another taken last (2026-11-12)
                            # 6: land no card holds counts only beyond a fingertip of the card (2026-11-13)
                            # 7: and only where a whole-map pixel wide (2026-11-13)
# The tile rule (ruled 2026-11-10 by Jens Nordmark (@nordmarj)): zoom 2 to `MAX_ZOOM`, a grid a
# quarter of a tile apart reaching `EDGE_STEPS` past the map's edge, a region held `TILE_MARGIN` inside its tile.
MAX_ZOOM = 1024     # ruled 2026-11-12 by Jens Nordmark (@nordmarj): 24x cannot show Vatican City or Nauru's districts
GRID_STEPS = 4
EDGE_STEPS = 1
TILE_MARGIN = 0.08
# The back's fingertip (the deck writer's click card): a tap this many phone px from the card, off any card's land, is a hit.
FINGERTIP_PX = MARKUP_FINGERTIP_PX   # the click card's own reach (`wif_deck.markup`)
# Land no card holds counts only where it is this many whole-map px wide: the planner reads it at the whole map's level
# (simplified to `render.RenderSpec.simplify_px`), where a sliver between a country's outline and its units' is noise a
# deeper tile, drawn finer, does not draw (2026-11-13: Prickly Pear Cays, Arno).
CONTEXT_MIN_WIDTH_PX = 1.0
# The odd one out (ruled 2026-11-18 by Jens Nordmark (@nordmarj), "Cluster tile + speck", on a measurement of every
# card that day): a card is **odd** on its question map where nothing else in view is comparable - no
# other card whole on the tap area (its land held `ODD_EDGE_PX` inside the edge) at least `ODD_MIN_SHOWN_PX` and at most
# `ODD_FACTOR` x the card's own visible area, nor, where the card is ringed, another ring centred on it - so the answer
# is the one small shape; **weak** with one comparable, **blends** with more. An odd card's tile becomes a **cluster
# tile** where cards of a size within `CLUSTER_SIZE` of its own on the whole map fit on one tile with it, at its zoom or
# one `CLUSTER_WIDER` shallower; otherwise it is a **speck**: it asks on the whole map (its country's base, its region's
# map), no tile and no ring added, where the back's fingertip judges the tap. Weak cards stay. Phone px throughout, as
# a 375 px phone shows the map. Only the question maps `odd_tile_maps.tsv` lists apply it and carry
# `ODD_TILE_VERSION` in their key (`job_key`): the rule raises on an unlisted map it would change (`render_question`).
ODD_FACTOR = 3.0
VIEW_CACHE = 512          # `plan_tiles`' simulated views kept at once: memory only, never a result
ODD_MIN_SHOWN_PX = 2.0
ODD_EDGE_PX = 0.5
CLUSTER_SIZE = 3.0
CLUSTER_WIDER = 1.5
CLUSTER_PAIRS = 6         # the nearest cluster members tried each with the card alone, where the group fails
ODD_TILE_VERSION = 1
ODD_TILE_FILE = "odd_tile_maps.tsv"
ODD_TILE_COLUMNS = ("stem", "cluster", "speck", "measured")
# The build's report of every asked card's class (`write_odd_report`): a report, never a gate.
ODD_REPORT = Path("reports/odd_one_out.tsv")
ODD_REPORT_COLUMNS = ("code", "stem", "file", "class", "comparables", "in_view", "zoom", "with")
# Antarctica asks on a south-polar map of its own (ruled 2026-11-18 by Jens Nordmark (@nordmarj), "Build it",
# overturning 2026-11-10's "no click card: its map would be its own answer"): framed on the pole out to
# `POLAR_VIEW_LAT`, so the southern tips of South America, Africa, Australia and New Zealand and the sub-Antarctic
# islands are in view and tappable; the claims' land is Antarctica's there (no claim is a tappable card on it).
# `POLAR_CARD`'s own map, `ATA-q.svg`; `POLAR_VIEW_VERSION` in its key only.
POLAR_CARD = "ATA"
POLAR_VIEW_LAT = -28.0
POLAR_VIEW_VERSION = 1
# A country card not asked about. Null Island, the easter-egg card, has the map
# card only (ruled 2026-11-19 by Jens Nordmark (@nordmarj)): no question map, so no `questionMap` and no tap card; it
# lies in the open ocean (`m49.OPEN_OCEAN`), on no M49 region's map. A card listed here is on no question map, not even
# as a wrong answer (`cli._question_jobs` leaves it out of every map's tappable cards).
# The rows: assets/notes/card_rulings.tsv, rows `no-click-card`.
NO_CLICK_CARD: frozenset = _judgements.loaded()['questionmaps.NO_CLICK_CARD']
ANTARCTICA_M49 = "010"
# A region map's margin round its members' frames, a share of its larger side (4%).
REGION_PAD = 0.04
# Insets (`add_insets`): their version, part of an inset country's key only; a box at most this share of the main map's
# width and of its height, shrunk by these factors where it does not fit the way the card lies; this far (canvas px)
# from the map's edge; a place covering more than this share of its box with the country's own regions (rings
# included) is taken only where every place does; an inset's land framed at least this wide (km).
INSET_VERSION = 2   # 2: hit paths and rings clipped to the box (2026-11-12)
MOVED_LAND_VERSION = 2   # 1: the copy cut and the card's land drawn (2026-11-13)
                         # 2: every other card's region loses them too, as the drawing does; and the cards
                         #    `level0_sources.toml` moved off a copy folded into another row (2026-11-18: Cocos)
# A region map whose host (its first member, drawn as its own card) is no Natural Earth row keeps the host's ground
# (`sharedmaps.question_layer`, 2026-11-18: Argentine Antarctica, wholly inside the British claim): part of that map's
# key only.
HOST_GROUND_VERSION = 1
# The remnants of a region map's moved-land cut (`engine.Card.cut_region_land`): a part of a cut row lying wholly within
# `CUT_REMNANT_PX` canvas px of the cut is the copy's edge drawn at the store's simplification, not land, and is
# dropped. Each is tagged, so a tap there would be judged "you tapped France": France leaves 22 slivers round Guadeloupe
# and
# Martinique on the Caribbean's map, 6 on South America's, 1 by Reunion; the Netherlands 4 and 1 by Bonaire. Measured
# 2026-11-19 over every country-level question map and its tiles, before drawing: 504 remnants on 8 maps, each lying
# wholly within 0.42 px of the cut (France's, the Netherlands', Australia's, New Zealand's and Antarctica's rows), no
# other part of a cut row under 400 px2; with KAB, USG, ESH and VAT in `sharedmaps.UNDER_OTHER_LEVEL0`, Western Sahara's
# cut leaves Morocco's and its own row 39 slivers on Northern Africa's map, 31 on Southern Europe's and 49 on Western
# Africa's, Guantanamo's Cuba's row 9 on the Caribbean's and 3 on Central America's, each within 0.40 px of the cut; the
# Vatican's and Baikonur's none. The parts of a cut row farther than that stay: Cuba itself on South America's map
# (22 px), two Italian islands 500 px off on Southern Europe's. Svalbard's cut (`sharedmaps.LUMPED_LEVEL0`, 2026-11-20)
# leaves Norway's row 269 slivers on Northern America's map, 262 on Eastern Europe's and 248 on Northern Europe's, each
# wholly within `CUT_REMNANT_PX` of the cut; French Guiana's, Bouvet's and Pratas' cuts leave none on maps not listed
# already. Only the maps listed apply it and carry `CUT_REMNANT_VERSION` in their key (`job_key`); a remnant on an
# unlisted map raises (`render_question`).
# Version 2 (2026-11-28): the tap regions and the land no card holds drop the same remnants (`sharedmaps.question_layer`
# ``remnant_px``): else Antarctica's slivers beside Peter I's cut, dropped from the drawing, are still tapped and ringed
# as Antarctica, the island card's only wrong answer.
CUT_REMNANT_PX = 1.0
CUT_REMNANT_VERSION = 2
# The rows: assets/notes/question_map_lists.tsv, rows `cut-remnant`.
CUT_REMNANT_MAPS = _judgements.loaded()['questionmaps.CUT_REMNANT_MAPS']


def remnant_px(job) -> float | None:
    """`CUT_REMNANT_PX` on a region map `CUT_REMNANT_MAPS` lists, where the drawing drops the cut's remnants; else None."""
    return CUT_REMNANT_PX if job.stem in CUT_REMNANT_MAPS and Level(job.level) == Level.COUNTRY else None


INSET_SHARE = 0.32
INSET_SHRINK = (1.0, 0.8, 0.64)
INSET_MARGIN_PX = 6
INSET_OWN_COVER = 0.02
INSET_MIN_KM = 40
INSET_STROKE = "#7a7a7a"
# The question maps the answered-rings rule changes (`sharedmaps.ANSWERED_RINGS_VERSION`, ruled 2026-11-19 by Jens
# Nordmark (@nordmarj), then "Whole maps only" the same day): a whole question map - a country's base, a tiny
# country's own map, a region's map - draws a ring only for a card asked on it, so the rings of the cards asked on its
# tiles go; every tile keeps every ring in view, as wrong answers, so no tile plan, speck or lonely card changes.
# Measured 2026-11-19 (`--odd --rings`): every stem whose whole map
# leaves a ring off: 63 stems, 358 rings left off. An unlisted map on which it would leave one off raises.
# The question maps whose tiles' gutter preview shows the tile's box at `render.OVERVIEW_FRAME_MIN_PX` because it is
# smaller than `render.PANEL_FRAME_MIN_PX` (ruled 2026-11-20 by Jens Nordmark (@nordmarj)). Measured 2026-11-20 on every
# tile of the planned state, the tiles with no frame: 38 tiles of five stems. They
# carry `render.OVERVIEW_FRAME_VERSION` in their key (`job_key`); an unlisted map whose tile needs it raises.
# The rows: assets/notes/question_map_lists.tsv, rows `preview-frame`.
PREVIEW_FRAME_MAPS = _judgements.loaded()['questionmaps.PREVIEW_FRAME_MAPS']


# The question maps the dash rule changes (`sharedmaps.DASH_RULE_VERSION`, ruled 2026-11-20 by Jens Nordmark
# (@nordmarj): "no dashing pointing at the answer"): an untagged card's dashed outline drawn only where its land lies on
# another state's, and the cards lumped into their own state's row (`sharedmaps.LUMPED_LEVEL0`) drawn tagged. Measured
# 2026-11-20 on every map of the planned state: every stem
# one of whose maps outlines a card that rule leaves undashed, or shows a lumped card. An unlisted map it would change
# raises. Polynesia's (M49-061) joined with the zoom-out rule (`ZOOM_OUT_VERSION`, 2026-11-20): its new x2 tile
# outlines New Zealand's untagged land there.
# The rows: assets/notes/question_map_lists.tsv, rows `dash-rule`.
DASH_RULE_MAPS = _judgements.loaded()['questionmaps.DASH_RULE_MAPS']
# The question maps the claimed-ground paint rule changes (`sharedmaps.PAINTED_OVER_VERSION`, ruled 2026-11-26 by Jens
# Nordmark (@nordmarj), "Half, as shown"):
# a speck's floor measured on the land the paint leaves visible, and a tagged card at least
# `sharedmaps.DASH_OTHER_SHARE` under the paint outlined dashed. Measured 2026-11-26 on every built map of the
# countries `claimed_ground_countries.tsv` lists: six stems, the bases of Ukraine,
# Somalia, Georgia, Cyprus, India and Moldova and two of Moldova's tiles. An unlisted map it would change raises
# (`sharedmaps.PaintedOverUnlisted`).
# The rows: assets/notes/question_map_lists.tsv, rows `painted-over`.
PAINTED_OVER_MAPS = _judgements.loaded()['questionmaps.PAINTED_OVER_MAPS']
# The whole question maps the edge-ring rule changes (`sharedmaps.EDGE_RINGS_VERSION`, ruled 2026-11-20 by Jens
# Nordmark (@nordmarj)): a ring part of a card asked elsewhere more than `sharedmaps.EDGE_RING_MAX_OFF` off the map is
# dropped. Measured 2026-11-20 on every whole map of the planned state: 11 stems, 21 ring parts. The Azores' and
# Hawaii's main-map rings on Portugal's and the United States' own maps stay: each card is asked on that map, in its
# inset. An unlisted whole map on which it would drop one raises.
# The rows: assets/notes/question_map_lists.tsv, rows `edge-ring`.
EDGE_RING_MAPS = _judgements.loaded()['questionmaps.EDGE_RING_MAPS']
# The question maps that carry a host's ground under a moved card (`sharedmaps.HOST_GROUND_UNDER`, ruled 2026-11-20 by
# Jens Nordmark (@nordmarj): a tap on Svalbard, Baikonur or Western Sahara west of the Berm is Norway's, Kazakhstan's
# or Morocco's on that country's own question): the maps each host is asked on, Northern Europe's, Central Asia's and
# Northern Africa's (2026-11-20). They carry `sharedmaps.HOST_UNDER_VERSION` in their key (`job_key`);
# an unlisted map that would carry one raises (`sharedmaps.HostGroundUnlisted`).
# The rows: assets/notes/question_map_lists.tsv, rows `host-ground-map`.
HOST_GROUND_MAPS = _judgements.loaded()['questionmaps.HOST_GROUND_MAPS']
# **A country card zooms out** (ruled 2026-11-20 by Jens Nordmark (@nordmarj): "too much zoom on some cards so that few
# incorrect answers show. seems common in archipelagos. simply zooming out seems like a good solution for top level
# units"): a country card a phone cannot show on its M49 region's map asks on the shallowest view where its ring
# overlaps no other card's ring - the whole map, as a speck (no ring; the speck's ring mark where it is too small to
# see), where it can: the Maldives as a ringed archipelago on Southern Asia's map, as Vatican City on Southern Europe's,
# Nauru a ringed speck; else the shallowest tile that parts the rings (Sint Maarten and Saint-Martin share an island),
# the card ringed there; else the tile as before (`plan_tiles`' ``zoom_out``). **Two rings are parted where they share
# at most `ZOOM_OUT_RING_SHARE` of the smaller** (a third: two equal rings, each with the other's centre outside it):
# Jens Nordmark (@nordmarj)'s own examples need it - the Maldives' ring meets the ring of India's Lakshadweep (6% of
# it), Nauru's the ring of Kiribati's Banaba (24%) - while Sint Maarten's and Saint-Martin's share 94%, Guam's and the
# Northern Marianas' 69%. On the whole map every other small card counts as ringed (its speck mark, where it is moved
# there too); on a
# tile the other rings are drawn as the layer draws them. **No card is asked deeper than without the rule**: one the
# plan without it asks on a shallower view keeps that view (San Marino, Macao and four more stay whole-map specks,
# Timor-Leste its cluster tile kept 2026-11-19), so the rule only zooms out. Subdivisions as before. Every M49 region
# map carries `ZOOM_OUT_VERSION` in its key (`job_key`); no other map's key moves. Antarctica's polar map
# (`POLAR_CARD`) asks only Antarctica, which it shows whole, so the rule is not applied there.
ZOOM_OUT_VERSION = 1
ZOOM_OUT_RING_SHARE = 1 / 3


# The island countries' subdivision maps whose cards zoom out as country cards do (ruled 2026-11-28 by Jens Nordmark
# (@nordmarj), "All cards, 15 maps", on a measurement of that day: the countries whose cards came out weak on
# deep tiles; with the rule 57 of their 78 weak cards gain at least two alternatives in view, and no card is asked
# deeper; Japan left off the same day, "Drop Japan", the rule making Okinawa an unringed speck). The Philippine provinces joined them on 2026-12-19 (ruled by Jens
# Nordmark (@nordmarj), "The island rule"): Batanes and Tawi-Tawi had sat nearly alone on tiles of their own. The
# rows: assets/notes/question_map_lists.tsv, rows `island-zoom-out`, by the question map's stem.
ISLAND_ZOOM_OUT_MAPS = _judgements.loaded()['questionmaps.ISLAND_ZOOM_OUT_MAPS']


def zoom_out_applies(job) -> bool:
    """Whether ``job``'s cards zoom out (`ZOOM_OUT_VERSION`): an M49 region map's country cards, and the subdivision
    cards of an island country `ISLAND_ZOOM_OUT_MAPS` lists."""
    if job.stem in ISLAND_ZOOM_OUT_MAPS:
        return True
    return (job.members is not None and Level(job.level) == Level.COUNTRY
            and job.stem.startswith(f"{media.M49_PREFIX}-"))


# The land shown (ruled 2026-12-28 by Jens Nordmark (@nordmarj), by quiz, as recommended, "Show the land"): a card
# whose land no tile shows clearly as a whole is framed on its largest part, and its tile could leave off land that
# another tile at the same zoom shows, either drawn by hash among equals (the Northern Marianas) or taken because the
# land it left off is what makes the card's ring meet a neighbour's (Kili, Kaafu's capital, Hope Town's north-western
# cays). Such a card whose tile shows under `LAND_SHOWN_SHARE` of the most of its land any tile at that zoom holding
# its largest part and offering a wrong answer shows takes one that shows that share or more: a tile already chosen
# first, then the one showing the most, then the one with the most cards of its size in view, then by hash. **Showing
# the land comes before parting the rings**, for these cards alone: it narrows the ruling of 2026-11-20
# (`ZOOM_OUT_VERSION`), which still sets the zoom and every other card's tile. Applied last, along the card's own
# zoom, so no other card's tile moves with it. Measured 2026-12-28 over the 1,664 cards asked on a tile: four move, on
# the four maps listed; Okinawa's tile shows 60% of its land and no better one offers a wrong answer. Only the maps
# listed apply the rule and carry `LAND_SHOWN_VERSION` in their key (`job_key`); a map not listed on which it would
# move a card raises (`plan_question`).
LAND_SHOWN_SHARE = 0.95
LAND_SHOWN_VERSION = 1
# The rows: assets/notes/question_map_lists.tsv, rows `land-shown`, by the question map's stem.
LAND_SHOWN_MAPS = _judgements.loaded()['questionmaps.LAND_SHOWN_MAPS']


class LandShownUnlisted(ValueError):
    """The land-shown rule would move a card's tile on a question map `LAND_SHOWN_MAPS` does not list, whose key would
    not move."""


# The closer tiles (ruled 2026-12-29 by Jens Nordmark (@nordmarj), by quiz, as recommended, "Closer map for both"): a
# card the zoom-out rule asks on so shallow a view that its land spans less than two fingertips takes any tap within a
# fingertip, its neighbour's land included: 63% of Eastern District's for Western District, both on Tutuila. A listed
# card is asked where the plan without the rule asks it, on the tile that shows its land readably; every other card of
# the map keeps its view. Only a map asking a listed card carries `CLOSER_TILE_VERSION` in its key (`job_key`).
CLOSER_TILE_VERSION = 1
# The rows: assets/notes/question_map_lists.tsv, rows `closer-tile`, by card.
CLOSER_TILE_CARDS = _judgements.loaded()['questionmaps.CLOSER_TILE_CARDS']


class CloserTileIdle(ValueError):
    """A card `CLOSER_TILE_CARDS` lists that the plan without the zoom-out rule asks no closer: its row does nothing."""


class PreviewFrameUnlisted(ValueError):
    """A tile's gutter preview would grow the tile's box to `render.OVERVIEW_FRAME_MIN_PX` on a question map
    `PREVIEW_FRAME_MAPS` does not list."""


# The rows: assets/notes/question_map_lists.tsv, rows `answered-rings`.
ANSWERED_RING_MAPS = _judgements.loaded()['questionmaps.ANSWERED_RING_MAPS']


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def phone_scale(width: float, height: float) -> float:
    """Phone px per canvas px for a drawing ``width`` x ``height`` (`sharedmaps.PHONE_WIDTH_PX` wide, unless the
    phone's height caps a tall one first)."""
    return min(sharedmaps.PHONE_WIDTH_PX / width, sharedmaps.PHONE_HEIGHT_PX / height)


def _visible(geom, s: float) -> bool:
    x0, y0, x1, y1 = geom.bounds
    return geom.area * s * s >= sharedmaps.VISIBLE_AREA_PX and min(x1 - x0, y1 - y0) * s >= sharedmaps.VISIBLE_SIDE_PX


# How many parts of a view are told near its readable land one by one, before that land is widened whole.
NEAR_ALONE = 6


def plan_tiles(stem: str, regions: dict, codes, width: float, height: float, whole_width: float,
               zoomed_out: set | None = None, context: list | None = None, lonely: set | None = None,
               odd_rule: bool = False, classes: dict | None = None, whole_codes=(), answered_only: bool = False,
               zoom_out: bool = False, _floored: bool = True, land_rule: bool = False,
               short: set | None = None) -> dict:
    """``code -> (zoom, col, row)`` for each of ``codes`` some tile shows clearly. ``regions``: code -> its region in
    the main map's canvas pixels (y down), ``width`` x ``height``; a tile is drawn at the same size with its gutter,
    ``whole_width`` wide in all. A region no tile holds whole is framed on its largest part (2026-11-12: Puducherry's
    enclaves, the Caribbean Netherlands), the rest left off the tile; one no tile shows even so is ringed on the
    deepest tile that offers a wrong answer.

    **A tile offers a wrong answer** (ruled 2026-11-12 by Jens Nordmark (@nordmarj): Kinmen, Likoma and the Riau
    Islands' tiles showed nothing but the answer): another card a phone can read, or ringed clear of the card's ring
    with at least half its ring on the tile, or ``context`` land no card holds that a phone can read (the same day:
    "Can we use another states subdivisions as a distractor perhaps?" - a tap there is a miss). Which rings a tile
    draws is not guessed: each candidate tile's layer is simulated as `sharedmaps.question_layer` draws it (its parts
    cut at the tile's pad, readable land, the rings it leaves off near readable land), so the planner and the drawing
    cannot disagree (2026-11-12: a predicted ring the layer never drew left 14 cards with no wrong answer). A tile
    whose ring for the card overlaps another card's ring is taken only where no other offers a wrong answer. Where the
    least zoom showing the card offers none, the zoom steps down until one does, and the card, now perhaps too small to
    read, is added to ``zoomed_out`` for its tile to ring it; a card no tile serves is added to ``lonely``.

    **The odd one out** (``odd_rule``, ruled 2026-11-18 by Jens Nordmark (@nordmarj)): a card odd on its tile
    (`ODD_FACTOR`) moves to a cluster tile showing cards of its size beside it, else leaves the tiles as a speck on the whole map.
    ``classes`` receives ``code -> {"cls": odd | weak | blends | cluster | speck, "comp": comparables, "zoom": k}`` for
    every card of ``codes`` placed on a tile or made a speck, and for each of ``whole_codes`` (the cards asked on the
    whole map) on the whole map as the front crops it.

    **Rings only for the cards answered on the whole map** (``answered_only``, `ANSWERED_RING_MAPS`, "Whole maps
    only"): on the whole map another card's ring counts as a comparable only where that card is asked there (one of
    ``whole_codes``); every tile keeps every ring in view, as wrong answers and comparables, so the tiles are planned
    as without it.

    **A country card zooms out** (``zoom_out``, `ZOOM_OUT_VERSION`, ruled 2026-11-20 by Jens Nordmark (@nordmarj)):
    each of ``codes`` whose ring on the whole map (the card ringed wherever small) is parted from every other card's
    ring (sharing at most `ZOOM_OUT_RING_SHARE` of the smaller; every other of ``codes`` taken as ringed wherever small)
    is asked on the whole map as a speck (``classes``: ``{"cls": "speck", "zoom": 1, "rule": "zoom-out"}``, left out of
    the result); else on the shallowest tile whose ring for it is parted from every ring there, the card ringed there
    (``zoomed_out``); else as before. **Never deeper than without the rule**: a card the plan without it asks on a
    shallower view (a speck on the whole map, or a tile of less zoom: Timor-Leste's cluster tile, kept 2026-11-19) keeps
    that view (``classes``' ``"rule": "as-before"``), so the rule only ever zooms out.

    **The land shown** (``land_rule``, `LAND_SHOWN_SHARE`): a card framed on its largest part whose tile shows clearly
    less of its land than another tile at the same zoom that offers a wrong answer moves to that one, whether or not its
    ring there is parted from every other. ``short`` receives every card the rule moves, or would move where it is not
    applied."""
    if zoom_out and _floored:
        return _zoom_out_floored(stem, regions, codes, width, height, whole_width, zoomed_out, context, lonely,
                                 odd_rule, classes, whole_codes, answered_only, land_rule, short)
    import shapely
    from shapely.geometry import box

    WHOLE = (1, EDGE_STEPS, EDGE_STEPS)
    asked_whole = frozenset(whole_codes)

    s = phone_scale(whole_width, height)               # what a learner reads: the tile with its gutter
    s_layer = phone_scale(width, height)               # what `question_layer` measures on the tile it draws
    zoom_of, cells_of = {}, {}
    framed: dict = {}                                  # card -> its largest part, where it is framed on that alone

    def held_cells(g, k: int) -> list:
        x0, y0, x1, y1 = g.bounds
        tw, th = width / k, height / k
        sx, sy = tw / GRID_STEPS, th / GRID_STEPS
        n_i = int(math.ceil((width - tw) / sx)) + 2 * EDGE_STEPS + 1
        n_j = int(math.ceil((height - th) / sy)) + 2 * EDGE_STEPS + 1
        mx, my = tw * (0.5 - TILE_MARGIN), th * (0.5 - TILE_MARGIN)
        # A cell holds the region where its centre lies within the margins of the region's box: the index range by
        # arithmetic, one cell of slack each way, then the exact test, so a deep zoom (Vatican City's) stays quick.
        i_lo = max(0, int(math.floor((x1 - mx - tw / 2) / sx)) + EDGE_STEPS - 1)
        i_hi = min(n_i - 1, int(math.ceil((x0 + mx - tw / 2) / sx)) + EDGE_STEPS + 1)
        j_lo = max(0, int(math.floor((y1 - my - th / 2) / sy)) + EDGE_STEPS - 1)
        j_hi = min(n_j - 1, int(math.ceil((y0 + my - th / 2) / sy)) + EDGE_STEPS + 1)
        held = []
        for i in range(i_lo, i_hi + 1):
            cx = tw / 2 + (i - EDGE_STEPS) * sx
            if not (cx - mx <= x0 and x1 <= cx + mx):
                continue
            for j in range(j_lo, j_hi + 1):
                cy = th / 2 + (j - EDGE_STEPS) * sy
                if cy - my <= y0 and y1 <= cy + my:
                    held.append((i, j))
        return held

    def cells(g):
        x0, y0, x1, y1 = g.bounds
        for k in range(2, MAX_ZOOM + 1):
            if x1 - x0 > width / k or y1 - y0 > height / k:
                return None         # too large for this tile, so for every deeper one
            if not _visible(g, s * k):
                continue
            held = held_cells(g, k)
            if held:
                return k, held
        return None

    others = [(c, g) for c, g in sorted(regions.items()) if g is not None and not g.is_empty]
    tree = shapely.STRtree([g for _, g in others]) if others else None
    # Land no card holds (a neighbouring state, a gap in the cards' cover): a tap there is a miss.
    free = []
    if context:
        held_land = shapely.union_all([g for _, g in others]) if others else None
        for g in context:
            rest = g if held_land is None else g.difference(held_land)
            r = CONTEXT_MIN_WIDTH_PX / 2
            free += [p for p in shapely.get_parts(rest.buffer(-r).buffer(r)) if not p.is_empty]
    free_tree = shapely.STRtree(free) if free else None

    views: dict = {}

    def clip(g, reach):
        """``g`` cut to the box ``reach``; a ring GEOS's fast clip cannot rebuild (a sliver of three points, met by the
        zoom-out rule's shallower tiles) cut by an exact intersection instead."""
        try:
            return shapely.clip_by_rect(g, *reach)
        except shapely.errors.GEOSException:
            return shapely.make_valid(g).intersection(box(*reach))

    def simulate(code: str, k: int, i: int, j: int, ring_self: bool, read_scale: float | None = None):
        """The tile (zoom ``k``, col ``i``, row ``j``) as `sharedmaps.question_layer` draws its layer: ``(cell, reach,
        cut regions, free land, ring(c), phone px per whole-map px as one reads)``, the card ringed wherever small if
        ``ring_self``. ``read_scale`` (phone px per canvas px) where the map is read at another scale than a tile with
        its gutter (the whole map, which the front crops to its main map). The view is the same for every card asking
        on it, so it is built once (`views`); only the card's own ring depends on ``code``."""
        key = (k, i, j, read_scale)
        if key not in views:
            if len(views) >= VIEW_CACHE:
                views.clear()
            views[key] = (view_of(k, i, j, read_scale), {}, {}, {})
        (cell, reach, cut, ctx, near, sq, sl), rings, _stats, _shown = views[key]

        def ring(c, own=None):
            own = (ring_self and c == code) if own is None else own
            if (c, own) not in rings:
                rings[(c, own)] = ring_of(cut, near, sq, c, own)
            return rings[(c, own)]

        return cell, reach, cut, ctx, ring, sl

    def ring_of(cut, near, sq, c, own):
        discs = []
        for p in cut.get(c, ()):
            if p.area * sq * sq >= sharedmaps.VISIBLE_AREA_PX or (
                    not own and near(p)):
                continue
            x0, y0, x1, y1 = p.bounds
            r = max(math.hypot(x1 - x0, y1 - y0) / 2 + sharedmaps.RING_GAP_PX / sq, sharedmaps.RING_MIN_PX / sq)
            discs.append(shapely.Point((x0 + x1) / 2, (y0 + y1) / 2).buffer(r, 12))
        if not discs:
            return None
        return shapely.union_all([p.convex_hull for p in shapely.get_parts(shapely.union_all(discs))])

    def view_of(k: int, i: int, j: int, read_scale: float | None):
        tw, th = width / k, height / k
        cx, cy = tw / 2 + (i - EDGE_STEPS) * tw / GRID_STEPS, th / 2 + (j - EDGE_STEPS) * th / GRID_STEPS
        cell = box(cx - tw / 2, cy - th / 2, cx + tw / 2, cy + th / 2)
        pad = 0.05 * max(width, height) / k
        reach = (cx - tw / 2 - pad, cy - th / 2 - pad, cx + tw / 2 + pad, cy + th / 2 + pad)
        sq, sl = s_layer * k, (read_scale or s) * k     # phone px per whole-map px: as the layer measures, as one reads
        cut = {}
        for m in tree.query(box(*reach)):
            c, g = others[int(m)]
            g = clip(g, reach)
            if not g.is_empty:
                cut[c] = [p for p in shapely.get_parts(g) if not p.is_empty and p.area > 0]
        ctx = []
        if free_tree is not None:
            for m in free_tree.query(box(*reach)):
                g = clip(free[int(m)], reach)
                ctx += [p for p in shapely.get_parts(g) if not p.is_empty and p.area > 0]
        readable = [p for ps in cut.values() for p in ps if p.area * sq * sq >= sharedmaps.VISIBLE_AREA_PX]
        readable += [p for p in ctx if p.area * sq * sq >= sharedmaps.VISIBLE_AREA_PX]
        land: list = []
        widened: list = []

        reach_px = (sharedmaps.RING_GAP_PX + sharedmaps.RING_MIN_PX) / sq

        def near(p) -> bool:
            """Whether ``p`` meets the readable land widened by a ring. By distance; the widened land itself, whose
            arcs are drawn in straight steps, is made only for a part at about that distance: round it alone for a view's
            first `NEAR_ALONE`, then once for them all, since a coast of small islands asks thousands of times."""
            if not readable:
                return False
            if not land:
                land.append(shapely.STRtree(readable))
                shapely.prepare(readable)
            close = [readable[int(n)] for n in land[0].query(box(*p.bounds).buffer(1.03 * reach_px, join_style="mitre"))]
            if not shapely.dwithin(close, p, 1.03 * reach_px).any():
                return False
            if shapely.dwithin(close, p, 0.97 * reach_px).any():
                return True
            if len(widened) < NEAR_ALONE:
                around = box(*p.bounds).buffer(3 * reach_px, join_style="mitre").bounds      # no land farther off has a say
                widened.append(None)
                return p.intersects(shapely.union_all([clip(g, around) for g in close]).buffer(reach_px))
            if widened[-1] is None:
                widened.append(shapely.union_all(readable).buffer(reach_px))
                shapely.prepare(widened[-1])
            return p.intersects(widened[-1])

        return cell, reach, cut, ctx, near, sq, sl

    def view_ok(code: str, k: int, i: int, j: int, ring_self: bool, read_scale: float | None = None,
                ringed_too=frozenset(), parted: bool = False) -> tuple[bool, bool]:
        """``(offers a wrong answer, the card's ring overlaps none)`` on the tile (zoom ``k``, col ``i``, row ``j``),
        its layer simulated as `sharedmaps.question_layer` draws it, the card ringed wherever small if ``ring_self``,
        and each of ``ringed_too`` likewise (the zoom-out rule's other cards). ``read_scale`` as `simulate`'s. With
        ``parted`` (the zoom-out rule) a ring overlaps another only where they share more than `ZOOM_OUT_RING_SHARE`
        of the smaller."""
        cell, reach, cut, ctx, ring, sl = simulate(code, k, i, j, ring_self, read_scale)

        def readable_on(g) -> bool:
            shown = g.intersection(cell)
            return not shown.is_empty and _visible(shown, sl)

        shown_of = views[(k, i, j, read_scale)][3]      # per view, whichever card asks: card -> readable on the tile
        own = ring(code)
        offers, clear = False, True
        for c in cut:
            if c == code:
                continue
            theirs = ring(c, True) if c in ringed_too else ring(c)
            # `RING_OVERLAP_PX2` is in the tile's own px, k to a whole-map px
            if theirs is not None and own is not None and (
                    theirs.intersection(own).area > ZOOM_OUT_RING_SHARE * min(theirs.area, own.area) if parted
                    else theirs.intersection(own).area > sharedmaps.RING_OVERLAP_PX2 / (k * k)):
                clear = False
                continue
            if offers:
                continue                # only a ring overlapping the card's can still change the answer
            if c not in shown_of:
                shown_of[c] = readable_on(shapely.union_all(cut[c]))
            if shown_of[c]:
                offers = True
            elif theirs is not None and theirs.intersection(cell).area >= 0.5 * theirs.area:
                offers = True
        if not offers and ctx:
            # Land a fingertip from the card is no wrong answer: the back judges a tap there a hit (2026-11-13: slivers
            # of nobody's land on nine atolls' own coasts stood in for the siblings their tiles had shown).
            mine = regions.get(code)
            near_me = (clip(mine, reach).buffer(FINGERTIP_PX / sl)
                       if mine is not None and not mine.is_empty else None)
            offers = any(readable_on(p if near_me is None else p.difference(near_me)) for p in ctx)
        return offers, clear

    def zooms_below(k: int):
        """Deeper zooms first, each step at most a fifth wider, down to 2."""
        while k > 2:
            k = min(k - 1, int(k / 1.2)) if k > 6 else k - 1
            yield max(k, 2)

    def best(code, target, ks, ring_self, clear_only: bool = False, parted: bool = False) -> tuple | None:
        """The first zoom of ``ks`` with a cell holding ``target`` that offers a wrong answer: ``(zoom, cells)``,
        the cells whose ring is clear of every other ring where there are any (only those, if ``clear_only``);
        ``parted`` as `view_ok`'s."""
        for k in ks:
            seen = [(ij, view_ok(code, k, *ij, ring_self, parted=parted)) for ij in held_cells(target, k)]
            good = [ij for ij, (offers, clear) in seen if offers and clear]
            if not clear_only:
                good = good or [ij for ij, (offers, _) in seen if offers]
            if good:
                return k, good
        return None

    # The zoom-out rule (`ZOOM_OUT_VERSION`): the whole map first, where the card's ring is parted from every ring,
    # every other small card's taken as ringed (its speck mark, if it moves there too), so the test is symmetric.
    whole_scale = phone_scale(width, height)          # the whole map as the front crops it: its main map alone
    to_whole: set = set()
    if zoom_out:
        small = frozenset(c for c in codes if regions.get(c) is not None and not regions[c].is_empty)
        for code in sorted(small):
            offers, clear = view_ok(code, *WHOLE, True, whole_scale, ringed_too=small - {code}, parted=True)
            if offers and clear:
                to_whole.add(code)

    for code in sorted(codes):
        g = regions.get(code)
        if g is None or g.is_empty or code in to_whole:
            continue
        target, found = g, cells(g)
        parts = [p for p in shapely.get_parts(g) if not p.is_empty]
        if found is None and len(parts) > 1:
            target = max(parts, key=lambda p: (p.area, p.bounds))
            found = cells(target)
            framed[code] = target
        if zoom_out:
            # The shallowest tile on which its ring is parted from every ring there, up to the least zoom showing it
            # (or to `MAX_ZOOM` where none does), the card ringed there.
            top = found[0] if found is not None else MAX_ZOOM + 1
            ks = sorted({z for z in zooms_below(top)} | ({MAX_ZOOM} if found is None else set()))
            got = best(code, target, ks, True, clear_only=True, parted=True)
            if got is not None:
                zoom_of[code], cells_of[code] = got
                if zoomed_out is not None:
                    zoomed_out.add(code)
                continue
        if found is None:
            # No zoom shows it (Rockall): the deepest tile holding it that offers a wrong answer, the card ringed there.
            got = best(code, target, [MAX_ZOOM, *zooms_below(MAX_ZOOM)], True)
            if got is None:
                if lonely is not None:
                    lonely.add(code)
                continue
            zoom_of[code], cells_of[code] = got
            if zoomed_out is not None:
                zoomed_out.add(code)
            continue
        k, held = found
        got = best(code, target, [k], False)
        if got is None:
            got = best(code, target, zooms_below(k), True)
            if got is not None and zoomed_out is not None:
                zoomed_out.add(code)
        if got is None and lonely is not None:
            lonely.add(code)
        zoom_of[code], cells_of[code] = got or (k, held)
    out = {}
    for k in sorted(set(zoom_of.values())):
        todo = {c: set(cells_of[c]) for c, z in zoom_of.items() if z == k}
        while todo:
            counts: dict = {}
            for cells_ in todo.values():
                for ij in cells_:
                    counts[ij] = counts.get(ij, 0) + 1
            pick = max(counts, key=lambda ij: (counts[ij], hashlib.sha1(f"{stem}:{k}:{ij}".encode()).hexdigest()))
            for c in [c for c, cells_ in todo.items() if pick in cells_]:
                out[c] = (k, pick[0], pick[1])
                del todo[c]

    def comparables(code: str, k: int, i: int, j: int, ring_self: bool, read_scale: float | None = None,
                    cut_too: bool = False) -> set:
        """The cards comparable with ``code`` on the tile (`ODD_FACTOR`): whole on the tap area and at most
        `ODD_FACTOR` x its visible area, or, where it is ringed, ringed with their ring's centre on the tap area.
        ``cut_too`` also counts a card the tile's edge cuts, by the part it shows: the report's ``in_view``, never the
        rule's count."""
        cell, reach, cut, _ctx, ring, sl = simulate(code, k, i, j, ring_self, read_scale)
        stats = views[(k, i, j, read_scale)][2]     # per view, whichever card asks: (shown px2, whole on the tap area)
        if not stats:
            inner = cell.buffer(-ODD_EDGE_PX / sl, join_style="mitre")
            for c, ps in cut.items():
                stats[c] = (sum(p.intersection(cell).area for p in ps) * sl * sl,
                            bool(ps) and all(inner.contains(p) for p in ps))

        a0 = stats.get(code, (0.0, False))[0]
        own_ring = ring(code) is not None
        found = set()
        for c, ps in cut.items():
            if c == code or not ps:
                continue
            a, whole = stats[c]
            if (whole or cut_too) and ODD_MIN_SHOWN_PX <= a <= ODD_FACTOR * a0:
                found.add(c)
            elif own_ring and not (answered_only and (k, i, j) == WHOLE and c not in asked_whole):
                theirs = ring(c)
                if theirs is not None and cell.contains(theirs.centroid):
                    found.add(c)
        return found

    def show_land(tiles: dict) -> dict:
        """``tiles`` under the land-shown rule (`LAND_SHOWN_SHARE`), the last word on a tile, so it moves a card along
        its own zoom only and no other card with it. A card the odd-one-out rule placed elsewhere stays there, and none
        moves to a tile on which that rule finds it odd."""
        moves = {}
        for code in sorted(framed):
            if code not in tiles or tiles[code] != out.get(code):
                continue
            k, *ij = tiles[code]
            g = regions[code]
            # Every tile holding the part that offers a wrong answer, its rings parted or not: a tile parts them too by
            # leaving off the land whose ring meets another card's (ruled 2026-12-28, "Show the land").
            ring_self = code in (zoomed_out or ())
            held = [c for c in held_cells(framed[code], k) if view_ok(code, k, *c, ring_self, parted=zoom_out)[0]]
            shown = {c: g.intersection(box(*tile_box(width, height, k, *c))).area / g.area
                     for c in {*cells_of[code], *held}}
            enough = LAND_SHOWN_SHARE * max(shown.values())
            if shown[tuple(ij)] < enough:
                better = {c: share for c, share in shown.items() if share >= enough and (
                    not odd_rule or comparables(code, k, *c, code in (zoomed_out or ())))}
                if better:
                    moves[code] = (k, better)
        if short is not None:
            short.update(moves)
        if not land_rule:
            return tiles
        taken = {t for c, t in tiles.items() if c not in moves}
        for code, (k, shown) in moves.items():
            ring_self = code in (zoomed_out or ())
            ij = max(shown, key=lambda ij: ((k, *ij) in taken, round(shown[ij], 6),
                                            len(comparables(code, k, *ij, ring_self)),
                                            hashlib.sha1(f"{stem}:{k}:{ij}".encode()).hexdigest()))
            tiles[code] = (k, *ij)
        return tiles

    if not odd_rule and classes is None:
        return show_land(dict(out))

    canvas_of: dict = {}

    def on_canvas(c):
        if c not in canvas_of:
            g = regions.get(c)
            canvas_of[c] = None if g is None or g.is_empty else g.intersection(box(0, 0, width, height))
        return canvas_of[c]

    def cluster_tile(code: str, k: int, taken: set) -> tuple | None:
        """``((zoom, col, row), [the cards beside it])``: a tile at zoom ``k`` or `CLUSTER_WIDER` shallower holding
        ``code`` with cards of its size on the whole map (`CLUSTER_SIZE`), the nearest first, on which ``code`` is no
        longer odd and a wrong answer is offered; a tile already chosen first, then by hash. None where there is
        none."""
        mine = on_canvas(code)
        if mine is None or mine.is_empty:
            return None
        a0 = mine.area
        sizes = []
        for c in regions:
            if c == code:
                continue
            g = on_canvas(c)
            if g is None or g.is_empty or not (a0 / CLUSTER_SIZE <= g.area <= a0 * CLUSTER_SIZE):
                continue
            sizes.append((g.distance(mine), c, g))
        sizes.sort(key=lambda t: (t[0], t[1]))
        def union(a, b):
            return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])

        for z in dict.fromkeys([k, max(2, int(k / CLUSTER_WIDER))]):
            # The group: the nearest first, each kept only where some tile of the grid still holds the whole group
            # (a box that fits a tile's size need not sit inside one of the grid's tiles, a quarter tile apart).
            group, bounds, pairs = [], mine.bounds, []
            for _d, c, g in sizes:
                pair = union(mine.bounds, g.bounds)
                if not held_cells(box(*pair), z):
                    continue
                if len(pairs) < CLUSTER_PAIRS:
                    pairs.append(pair)
                u = union(bounds, g.bounds)
                if held_cells(box(*u), z):
                    group.append(c)
                    bounds = u
            if not group:
                continue
            # The whole group's tiles first, then each of the nearest members' with the card alone.
            for frame in dict.fromkeys([bounds, *pairs]):
                cells_ = held_cells(box(*frame), z)
                cells_.sort(key=lambda ij: ((z, *ij) not in taken,
                                            hashlib.sha1(f"{stem}:{z}:{ij}".encode()).hexdigest()))
                for ij in cells_:
                    offers, _clear = view_ok(code, z, *ij, False)
                    if offers:
                        beside = comparables(code, z, *ij, False)
                        if beside:
                            return (z, *ij), sorted(beside)
        return None

    final = dict(out)
    if classes is not None:
        for code in sorted(to_whole):
            classes[code] = {"cls": "speck", "zoom": 1, "rule": "zoom-out"}
    if odd_rule:
        for code in sorted(out):
            k, i, j = out[code]
            if comparables(code, k, i, j, code in (zoomed_out or ())):
                continue
            found = cluster_tile(code, k, set(final.values()))
            if found is not None:
                final[code] = found[0]
                if classes is not None:
                    classes[code] = {"cls": "cluster", "zoom": found[0][0], "with": found[1]}
            else:
                del final[code]
                if classes is not None:
                    classes[code] = {"cls": "speck", "zoom": 1}
            if zoomed_out is not None:
                zoomed_out.discard(code)
    final = show_land(final)
    if classes is not None:
        for code, (k, i, j) in sorted(final.items()):
            n = len(comparables(code, k, i, j, code in (zoomed_out or ())))
            entry = classes.setdefault(code, {"cls": "odd" if not n else "weak" if n == 1 else "blends", "zoom": k})
            entry["comp"] = n
            entry["view"] = len(comparables(code, k, i, j, code in (zoomed_out or ()), cut_too=True))
        whole_scale = phone_scale(width, height)
        for code in sorted(set(whole_codes) | {c for c, e in classes.items() if e["cls"] == "speck"}):
            if regions.get(code) is None or regions[code].is_empty:
                continue
            n = len(comparables(code, 1, EDGE_STEPS, EDGE_STEPS, False, whole_scale))
            entry = classes.setdefault(code, {"cls": "odd" if not n else "weak" if n == 1 else "blends", "zoom": 1})
            entry["comp"] = n
            entry["view"] = len(comparables(code, 1, EDGE_STEPS, EDGE_STEPS, False, whole_scale, cut_too=True))
    return final


def _zoom_out_floored(stem, regions, codes, width, height, whole_width, zoomed_out, context, lonely, odd_rule,
                      classes, whole_codes, answered_only, land_rule: bool = False, short: set | None = None) -> dict:
    """`plan_tiles` with the zoom-out rule, no card deeper than the plan without it: each card takes the plan in which
    its view is shallower (the whole map is zoom 1; a card neither plan places keeps the rule's), its tile, class,
    ``zoomed_out`` and ``lonely`` membership with it. **A card `CLOSER_TILE_CARDS` lists takes the plan without the
    rule**; `CloserTileIdle` where that asks it no closer."""
    plans = {}
    for rule in (False, True):
        zo, lo, cl, sh = set(), set(), {}, set()
        tiles = plan_tiles(stem, regions, codes, width, height, whole_width, zo, context, lo, odd_rule=odd_rule,
                           classes=cl, whole_codes=whole_codes, answered_only=answered_only, zoom_out=rule,
                           _floored=False, land_rule=land_rule, short=sh)
        plans[rule] = (tiles, zo, lo, cl, sh)

    def depth(plan, code):
        tiles, _zo, _lo, cl, _sh = plan
        if code in tiles:
            return tiles[code][0]
        return 1 if (cl.get(code) or {}).get("cls") == "speck" else None

    out = {}
    for code in sorted(codes):
        before, after = depth(plans[False], code), depth(plans[True], code)
        closer = code in CLOSER_TILE_CARDS
        if closer and (code not in plans[False][0] or after is None or before <= after):
            raise CloserTileIdle(f"questionmaps: {stem}: {code} is asked no closer without the zoom-out rule ({before} "
                                 f"against {after}); question_map_lists.tsv lists it (closer-tile)")
        keep = closer or before is not None and (after is None or before < after)
        tiles, zo, lo, cl, sh = plans[not keep]
        if code in tiles:
            out[code] = tiles[code]
        if zoomed_out is not None and code in zo:
            zoomed_out.add(code)
        if lonely is not None and code in lo:
            lonely.add(code)
        if short is not None and code in sh:
            short.add(code)
        if classes is not None and code in cl:
            classes[code] = (dict(cl[code], rule="closer" if closer else "as-before") if keep and before != after
                             else dict(cl[code]))
    if classes is not None:
        for code, entry in plans[True][3].items():
            classes.setdefault(code, dict(entry))
    return out


def tile_box(width: float, height: float, k: int, i: int, j: int) -> tuple:
    """The tile's box in the canvas px of a ``width`` x ``height`` map (y down): ``(x0, y0, x1, y1)``."""
    tw, th = width / k, height / k
    cx, cy = tw / 2 + (i - EDGE_STEPS) * tw / GRID_STEPS, th / 2 + (j - EDGE_STEPS) * th / GRID_STEPS
    return cx - tw / 2, cy - th / 2, cx + tw / 2, cy + th / 2


def tile_view(main, width: int, height: int, k: int, i: int, j: int) -> tuple:
    """The tile (zoom ``k``, column ``i``, row ``j``) of a main map ``main`` (a `prepared.View`) of ``width`` x
    ``height`` px, as an engine main view: its crop of the extent in the map's own projection, at the same size."""
    e0, e1, e2, e3 = main.extent
    mx, my = (e2 - e0) / width, (e3 - e1) / height
    tw, th = width / k, height / k
    cx = tw / 2 + (i - EDGE_STEPS) * tw / GRID_STEPS
    cy = th / 2 + (j - EDGE_STEPS) * th / GRID_STEPS
    x0, x1 = e0 + (cx - tw / 2) * mx, e0 + (cx + tw / 2) * mx
    y1, y0 = e3 - (cy - th / 2) * my, e3 - (cy + th / 2) * my
    return main.crs, (x0, y0, x1, y1), width, height


# --- M49 regions --------------------------------------------------------------------------------------------------

def region_codes(table: Path | None = None) -> dict:
    """``Placement -> M49 numeric code`` of every region a card can be placed in (`m49.placement`): the intermediate
    region where there is one, else the sub-region; Antarctica's own code where the continent has no region."""
    from . import m49

    table = Path(table or m49.TABLE)
    out = {}
    with table.open(encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            placed = m49._placement(row)
            code = row["Intermediate Region Code"] or row["Sub-region Code"] or row["M49 Code"]
            out.setdefault(placed, code)
    out.setdefault(m49.Placement(m49.ANTARCTICA, ""), ANTARCTICA_M49)
    return out


def group_by_region(codes) -> dict:
    """``M49 code -> [country card codes]``: each country card under the region its continent tag names, Antarctica's
    claims under Antarctica, Antarctica itself under none (it asks on its own polar map, `POLAR_CARD`)."""
    from . import m49

    of = region_codes()
    out: dict = {}
    for code in sorted(codes):
        if code in NO_CLICK_CARD or code == POLAR_CARD:
            continue
        placed = m49.placement(code)
        out.setdefault(of[placed], []).append(code)
    return out


# --- the work a pool hands out ---------------------------------------------------------------------------------

@dataclass
class QuestionJob:
    """One question map and its tiles. ``stem`` names them (``NGA``, ``M49-011``); ``host`` is the card whose engine
    draws them - a country's question base's card, or a region's first member; ``members``, for a region map, the cards
    whose own frames make its frame (None: the host's own plan, the country's base); ``names`` every tappable card ->
    its name; ``cards`` the codes that get a click card; ``how`` how each shows on the whole map where already known
    (a country's base). Paths are strings, so the job pickles."""

    stem: str
    host: str
    host_country: str
    host_level: int
    names: dict
    cards: tuple
    out_dir: str
    config: object
    members: tuple | None = None
    how: dict | None = None
    draw_whole: bool = False
    level: int = 1
    reuse: dict = field(default_factory=dict)   # tile name -> True: already drawn under this key
    whole_name: str | None = None               # the whole map's file, where not the M49 region's
    insets: tuple = ()                          # the cards off the base, each drawn in an inset on it
    odd_rule: bool = False                      # listed in `odd_tile_maps.tsv`: the odd-one-out rule applies
    specks: tuple = ()                          # its specks as `odd_tile_maps.tsv` lists them: drawn with no ring
    polar_lat: float | None = None              # framed on the south pole out to this latitude (`POLAR_CARD`'s map)
    answered_rings: bool = False                # listed in `ANSWERED_RING_MAPS`: rings only for the cards asked there
    country_map: bool = False                   # a tiny country's own map (`sharedmaps.COUNTRY_MAP_COUNTRIES`)


def _engine_card(job: QuestionJob):
    from . import engine

    eng = engine.engine_for(job.config)
    card = engine.Card(eng, RegionCode(value=job.host, level=Level(job.host_level), country=job.host_country))
    card.tag_regions = True
    from . import zoneborders, zonecoast

    # The borders of the zones no card holds (ruled 2026-12-27; `src/zoneborders.py`): on a listed question map, and on
    # the tiles of a country's base whose own card is listed; a map of its own frame never takes its host's row.
    listed = job.stem in zoneborders.questions(job.config)
    if job.members is not None or listed:
        card.card = {**card.card, "unheld_borders": listed}
    # The sea borders less the zones' copy of the coast, by the same rule (`src/zonecoast.py`).
    off_coast = job.stem in zonecoast.questions(job.config)
    if job.members is not None or off_coast:
        card.card = {**card.card, "zone_coast": off_coast}
    if job.members is not None:
        card.region_question = Level(job.level) == Level.COUNTRY
        card.overlays = card.border_lines = None
    card.cut_remnant_px = CUT_REMNANT_PX
    card.drop_cut_remnants = job.stem in CUT_REMNANT_MAPS
    return eng, card


def listed_specks(table: dict, stem: str) -> tuple:
    """The specks `odd_tile_maps.tsv` lists for ``stem`` (``table``: `load_odd_table`), sorted."""
    return tuple(sorted(((table.get(stem) or {}).get("speck") or "").split()))


class SpeckUnlisted(ValueError):
    """A question map asks a speck `odd_tile_maps.tsv` does not list for it, so its map would still ring it."""


class CutRemnantUnlisted(ValueError):
    """A region map's moved-land cut leaves remnants on a map `CUT_REMNANT_MAPS` does not list."""


class UnderOtherUnlisted(ValueError):
    """A region map's member is a country card Natural Earth paints mostly as another country's row
    (`sharedmaps.under_other_rows`) that `sharedmaps.UNDER_OTHER_LEVEL0` does not list."""


def region_view(eng, members, spec, level: Level = Level.COUNTRY, country: str | None = None,
                polar_lat: float | None = None, min_extent_m: float | None = None) -> tuple:
    """A region map's main view (ruled 2026-11-10 by Jens Nordmark (@nordmarj)): the members' own frames - each one's
    land within `render.FRAME_WHOLE_SPAN_KM` of its largest part, as its own card frames it (`render.primary_frame`),
    never its card's grown canvas - joined in an equal-area projection centred on them, sized as a card's canvas
    (`render._canvas`). A country with no shared base asks the same way on its subdivisions (``level``, ``country``).
    With ``polar_lat`` (Antarctica's map, `POLAR_CARD`): the south pole's projection, as Antarctica's own card turns
    it (`render.centred_on`), framed on the parallel at ``polar_lat``. ``min_extent_m``: the floor of the frame in
    place of the card's `RenderSpec.min_extent_m` (a tiny country's own map, `sharedmaps.COUNTRY_MAP_MIN_EXTENT_M`)."""
    import shapely

    from . import engine
    from wif_map import render
    from . import prepared as P

    if polar_lat is not None:
        crs = render.centred_on(0.0, -90.0)
        ring = shapely.multipoints([(lon, polar_lat) for lon in range(-180, 180)])
        bounds = shapely.total_bounds(P.project_geoms([ring], crs)[0])
        extent, width_px, height_px = render._canvas(tuple(float(v) for v in bounds),
                                                     dataclasses.replace(spec, pad_fraction=0.0))
        return crs, extent, width_px, height_px

    frames = []
    for code in members:
        card = engine.Card(eng, RegionCode(value=code, level=level,
                                           country=code if level == Level.COUNTRY else country))
        frames.append(own_frame(render.held_ground(card.card["geometry"], card.card.get("held_elsewhere"))))
    # The centre of the members' own centres, on the sphere: an envelope in lon/lat spans the globe across 180 degrees.
    vx = vy = vz = 0.0
    for f in frames:
        lo, la = (math.radians(v) for v in render.spherical_centroid(f))
        vx, vy, vz = vx + math.cos(la) * math.cos(lo), vy + math.cos(la) * math.sin(lo), vz + math.sin(la)
    lon, lat = math.degrees(math.atan2(vy, vx)), math.degrees(math.atan2(vz, math.hypot(vx, vy)))
    crs = render.centred_on(lon, lat)
    projected = [shapely.make_valid(P.project_geoms([P.heal(f)[0]], crs)[0]) for f in frames]
    bounds = shapely.total_bounds(shapely.union_all(projected))
    if min_extent_m is not None:
        spec = dataclasses.replace(spec, min_extent_m=min_extent_m)
    extent, width_px, height_px = render._canvas(tuple(float(v) for v in bounds),
                                                 dataclasses.replace(spec, pad_fraction=REGION_PAD))
    return crs, extent, width_px, height_px


def own_frame(geom):
    """A country as its own card frames it: its largest part and every part
    within `render.FRAME_WHOLE_SPAN_KM` of it - so Saint Helena with Ascension and without Tristan da Cunha."""
    import shapely

    from wif_map import render
    from . import prepared as P

    parts = [p for p in shapely.get_parts(geom) if not p.is_empty]
    if len(parts) <= 1:
        return geom
    crs = render.laea(*render.spherical_centroid(geom))
    projected = [shapely.make_valid(g) for g in P.project_geoms([P.heal(p)[0] for p in parts], crs)]
    big = max(range(len(parts)), key=lambda i: projected[i].area)
    reach = render.FRAME_WHOLE_SPAN_KM * 1000.0
    return shapely.union_all([parts[i] for i, g in enumerate(projected) if g.distance(projected[big]) <= reach])


class OddTileUnlisted(ValueError):
    """The odd-one-out rule would change a question map `odd_tile_maps.tsv` does not list, whose key would not move."""


def odd_table_path(cfg) -> Path:
    """`odd_tile_maps.tsv`, beside the run's notes file."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / ODD_TILE_FILE


def load_odd_table(path: Path) -> dict[str, dict[str, str]]:
    """``stem -> row`` of `odd_tile_maps.tsv`: the question maps the odd-one-out rule changes, as measured (`--odd`);
    empty where there is no table."""
    import re

    path = Path(path)
    if not path.is_file():
        return {}
    with open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        if tuple(reader.fieldnames or ()) != ODD_TILE_COLUMNS:
            raise ValueError(f"{path}: columns {reader.fieldnames}, expected {list(ODD_TILE_COLUMNS)}")
        rows = {}
        for row in reader:
            stem = (row["stem"] or "").strip()
            # A country's map, its other areas' (`PSE-a`), its second level's (`BEL-l2`), or an M49 region's.
            if not re.fullmatch(r"[A-Z]{3}|M49-\d{3}", stem) and not media.TIER_STEM_RE.fullmatch(stem):
                raise ValueError(f"{path}: {stem!r} is not a question map's stem")
            if stem in rows:
                raise ValueError(f"{path}: {stem} listed twice")
            rows[stem] = row
    return rows


# `plan_tiles`' results, kept beside the rendered maps (``build/media/question_plans/<stem>-<key>.pkl``): a cache, which
# deleting costs time and never a result. A plan of a few hundred cards takes hours (China's prefectures, 2.5 h on
# 2026-12-25); kept, a refusal (`OddTileUnlisted`), the measurement (`--odd`) and the rerun plan it once. The key holds
# every input of the plan and the source of this module and `sharedmaps`, so any change to them plans afresh.
PLAN_CACHE_DIR = "question_plans"


def _plan_code_digest() -> str:
    import shapely

    h = hashlib.sha256()
    for module in (__file__, sharedmaps.__file__):
        h.update(Path(module).read_bytes())
    h.update(f"{shapely.__version__} {shapely.geos_version_string}".encode("utf-8"))
    return h.hexdigest()


def plan_cache_key(stem: str, regions: dict, codes, width: float, height: float, whole_width: float, context: list,
                   odd_rule: bool, whole_codes, answered_only: bool, zoom_out: bool, land_rule: bool = False) -> str:
    """The key of one `plan_tiles` call: its every input, each geometry by its WKB, and the code that plans."""
    import shapely

    h = hashlib.sha256(_plan_code_digest().encode("utf-8"))
    h.update(json.dumps([stem, list(codes), repr(float(width)), repr(float(height)), repr(float(whole_width)),
                         bool(odd_rule), list(whole_codes), bool(answered_only), bool(zoom_out),
                         bool(land_rule)]).encode("utf-8"))
    h.update(json.dumps(sorted(set(codes) & CLOSER_TILE_CARDS)).encode("utf-8"))

    def wkb(g) -> bytes:
        return b"-" if g is None else shapely.to_wkb(g, byte_order=1, output_dimension=2, include_srid=False)

    for code in sorted(regions):
        h.update(b"\0r" + code.encode("utf-8") + b"\0" + wkb(regions[code]))
    for g in context or ():
        h.update(b"\0c" + wkb(g))
    return h.hexdigest()[:32]


def planned_tiles(job: QuestionJob, regions: dict, small: list, width: float, height: float, whole_width: float,
                  context: list, on_whole: list) -> tuple[dict, set, set, dict, set]:
    """`plan_tiles` for ``job``: ``(tiles, zoomed_out, lonely, classes, short)``, read from the build's plan cache
    (`PLAN_CACHE_DIR`) where this very plan was made before, else planned and kept there."""
    import os
    import pickle

    args = dict(odd_rule=job.odd_rule, whole_codes=on_whole, answered_only=job.answered_rings,
                zoom_out=zoom_out_applies(job), land_rule=job.stem in LAND_SHOWN_MAPS)
    build_dir = getattr(job.config, "build_dir", None)
    path = None
    if build_dir is not None:
        key = plan_cache_key(job.stem, regions, small, width, height, whole_width, context, **args)
        path = Path(build_dir) / PLAN_CACHE_DIR / f"{job.stem}-{key}.pkl"
        if path.exists():
            try:
                return pickle.loads(path.read_bytes())
            except Exception:
                pass                # a damaged entry is planned again
    zoomed_out: set = set()
    lonely: set = set()
    classes: dict = {}
    short: set = set()
    tiles = plan_tiles(job.stem, regions, small, width, height, whole_width, zoomed_out, context, lonely,
                       classes=classes, short=short, **args)
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_bytes(pickle.dumps((tiles, zoomed_out, lonely, classes, short), protocol=4))
        os.replace(tmp, path)
    return tiles, zoomed_out, lonely, classes, short


def plan_question(job: QuestionJob, eng=None, card=None, measure: dict | None = None) -> dict:
    """What `render_question` plans before it draws a tile: the whole map drawn where ``job`` draws it, the regions and
    land in its canvas px, how each card shows there, and the tiles (`plan_tiles`) with the odd-one-out classes - the
    rule applied where ``job.odd_rule``, and **raising `OddTileUnlisted`** where it is not and would change a tile.
    ``measure`` (`main`'s ``--rings``): raises nothing for the answered-rings rule and receives ``dropped``, the rings
    the whole map leaves off; the tiles are planned only where ``measure["plan"]`` is set (a tiny country's own map,
    whose plan is new)."""
    from . import engine
    from .workers import CANVASES_KEY

    if eng is None or card is None:
        eng, card = _engine_card(job)
    store = eng.today()
    out_dir = Path(job.out_dir)
    level = Level(job.level)
    if job.members is not None and level == Level.COUNTRY:
        worldreads.note("checks", sorted(job.members))
        under = sharedmaps.under_other_rows(store, job.members)
        unlisted = sorted(set(under) - sharedmaps.moved_land_codes())
        if unlisted:
            raise UnderOtherUnlisted(
                f"questionmaps: {job.stem}: Natural Earth paints most of {' '.join(unlisted)}'s own land as other "
                f"countries' rows ({', '.join(f'{c} {under[c]:.0%}' for c in unlisted)}); measure it and add a row "
                "to question_map_lists.tsv (under-other)")
        lumped = sorted(set(sharedmaps.lumped_rows(store, job.members)) - sharedmaps.moved_land_codes())
        if lumped:
            raise sharedmaps.DashRuleUnlisted(
                f"questionmaps: {job.stem}: {' '.join(lumped)} lie(s) inside a row of their own state with no row of "
                "their own; measure it and add a row to question_map_lists.tsv (lumped)")
        card.region_land = sharedmaps.moved_land(store, job.names)
    with engine._centroid_memo():
        main_view = (region_view(eng, job.members, card.spec, level, job.host_country, job.polar_lat,
                                 sharedmaps.COUNTRY_MAP_MIN_EXTENT_M if job.country_map else None)
                     if job.members is not None else None)
        plan = card.decide(main_view=main_view)
        w, h = int(plan["width_px"]), int(plan["height_px"])
        files = []
        regions: dict = {}
        context: list = []
        how = dict(job.how or {})
        if job.draw_whole:
            whole = out_dir / (job.whole_name or media.region_question_basename(job.stem.split("-", 1)[1]))
            stats = card.draw(plan, whole, part="base")
            stats.pop(CANVASES_KEY, None)
            drawn = whole.read_text(encoding="utf-8")
            left_off: list = []
            undashed: list = []
            edge_off: list = []
            painted: list = []
            fragment, how = sharedmaps.question_layer(store, plan, job.host_country, job.names,
                                                      sharedmaps.tagged_codes(drawn), level, regions,
                                                      collect_context=context, no_ring=frozenset(job.specks),
                                                      no_ring_cards=sharedmaps.SPECK_RING_CARDS,
                                                      marker_cards=sharedmaps.SPECK_MARKER_CARDS,
                                                      answered_rings=job.answered_rings, dropped=left_off,
                                                      drawn_svg=drawn, dash_rule=job.stem in DASH_RULE_MAPS,
                                                      undashed=undashed, whole_map=True,
                                                      asked=frozenset(job.cards),
                                                      edge_rule=job.stem in EDGE_RING_MAPS, edge_dropped=edge_off,
                                                      painted_rule=job.stem in PAINTED_OVER_MAPS, painted=painted,
                                                      remnant_px=remnant_px(job), near_floor=near_floor_cards(job))
            if measure is None:
                sharedmaps.check_listed_rules(whole.name, job.stem in DASH_RULE_MAPS, undashed,
                                              job.stem in EDGE_RING_MAPS, edge_off, sharedmaps.tagged_codes(drawn),
                                              job.stem in PAINTED_OVER_MAPS, painted)
            if measure is not None:
                measure["dropped"] = sorted(left_off)
            elif left_off and not job.answered_rings:
                raise sharedmaps.AnsweredRingsUnlisted(
                    f"questionmaps: {whole.name} would ring {' '.join(left_off)}, asked on no tile of it; measure it "
                    "(python -m src.questionmaps --odd --rings) and add a row to question_map_lists.tsv (answered-rings)")
            if job.insets:
                drawn, fragment, shown = add_insets(eng, job, plan, drawn, fragment, regions)
                how.update(shown)
            host = host_ground_for(store, plan, drawn, job, job.cards, whole.name)     # a host's ground (2026-11-20)
            whole.write_text(sharedmaps.with_host_ground(sharedmaps.with_question_layer(drawn, fragment, w, h,
                                                                                        job.names), host),
                             encoding="utf-8")
            files.append(whole.name)
        else:
            left_off = []
            sharedmaps.question_layer(store, plan, job.host_country,
                                      {c: job.names[c] for c in job.cards if c in job.names}, frozenset(), level,
                                      regions, collect_context=context, dropped=left_off,
                                      remnant_px=remnant_px(job))
            if measure is not None:
                measure["dropped"] = sorted(left_off)     # the base's (`render_frame`), drawn alike
        small = [c for c in job.cards if how.get(c) == "tile"]
        on_whole = [c for c in job.cards if how.get(c) in ("whole", "ringed")]
        whole_width = plan["layout"]["width"]
        if measure is not None and not measure.get("plan"):
            # The rule leaves the tiles' plan as it is: what it changes is the whole map's rings alone.
            return {"plan": plan, "regions": regions, "how": how, "files": files}
        tiles, zoomed_out, lonely, classes, short = planned_tiles(job, regions, small, w, h, whole_width, context,
                                                                  on_whole)
        if short and job.stem not in LAND_SHOWN_MAPS:
            raise LandShownUnlisted(
                f"questionmaps: {job.stem} asks {' '.join(sorted(short))} on a tile that leaves off land another tile "
                "at its zoom shows; add a row to question_map_lists.tsv (land-shown)")
        on_whole_too = sorted(c for c in small if c not in tiles and classes.get(c, {}).get("cls") != "speck")
        if measure is not None:
            measure["whole_too"] = on_whole_too
        elif job.answered_rings and on_whole_too:
            # A card no tile serves is asked on the whole map, whose ring the rule left off.
            raise sharedmaps.AnsweredRingsUnlisted(
                f"questionmaps: {job.stem} asks {' '.join(on_whole_too)} on its whole map with no tile, and the "
                "answered-rings rule left its ring off; measure it (python -m src.questionmaps --odd --rings)")
    odd = sorted(c for c, e in classes.items() if c in tiles and e["cls"] == "odd")
    if odd and not job.odd_rule:
        raise OddTileUnlisted(f"questionmaps: the odd-one-out rule would move {' '.join(odd)} on {job.stem}'s question "
                              f"maps, which {ODD_TILE_FILE} does not list; measure it (python -m src.questionmaps "
                              "--odd --apply)")
    return {"plan": plan, "regions": regions, "context": context, "how": how, "files": files, "tiles": tiles,
            "zoomed_out": zoomed_out, "lonely": lonely, "classes": classes, "store": store, "level": level,
            "left_off": sorted(left_off)}


def render_question(job: QuestionJob) -> dict:
    """`question_drawn`, with what the whole map and its tiles read of the other countries under `worldreads.READS_KEY`."""
    with worldreads.recording() as ledger:
        result = question_drawn(job)
    return {**result, worldreads.READS_KEY: ledger.as_stats()}


def question_drawn(job: QuestionJob) -> dict:
    """Draw ``job``'s whole map where it is a region's (`draw_whole`), then the tiles its small cards need. Returns
    ``{"how": {code: how on the whole map}, "tiles": {code: tile basename}, "files": [every file drawn or kept],
    "view": the whole map's main view, "classes": the odd-one-out classes (`plan_tiles`), "specks": [cards asked on
    the whole map as a speck]}``."""
    from . import engine

    eng, card = _engine_card(job)
    planned = plan_question(job, eng, card)
    plan, how, files, tiles = planned["plan"], planned["how"], planned["files"], planned["tiles"]
    specks = sorted(c for c, e in planned["classes"].items() if e["cls"] == "speck")
    # A speck the odd-one-out rule or the zoom-out rule makes must be listed, so its map draws it as one.
    if (job.odd_rule or zoom_out_applies(job)) and set(specks) - set(job.specks):
        raise SpeckUnlisted(f"questionmaps: {job.stem} asks {' '.join(sorted(set(specks) - set(job.specks)))} as a "
                            f"speck, which {ODD_TILE_FILE} does not list; measure it (python -m src.questionmaps --odd "
                            "--apply)")
    zoomed_out, lonely, store, level = planned["zoomed_out"], planned["lonely"], planned["store"], planned["level"]
    main = plan["main"]
    w, h = int(plan["width_px"]), int(plan["height_px"])
    out_dir = Path(job.out_dir)
    with engine._centroid_memo():
        names_of = {}
        for code, (k, i, j) in sorted(tiles.items()):
            names_of[code] = media.question_tile_basename(job.stem, k, i, j)
        for name in sorted(set(names_of.values())):
            k, i, j = next(t for c, t in tiles.items() if names_of[c] == name)
            out = out_dir / name
            files.append(name)
            if job.reuse.get(name) and out.exists():
                continue
            tplan = card.decide(main_view=tile_view(main, w, h, k, i, j))
            card.overview_frame_px = None
            stats = card.draw(tplan, out, part="base", overview=(main.crs, main.extent))
            from wif_map import render

            if (card.overview_frame_px is not None and card.overview_frame_px < render.PANEL_FRAME_MIN_PX
                    and job.stem not in PREVIEW_FRAME_MAPS):
                raise PreviewFrameUnlisted(
                    f"questionmaps: {name}'s gutter preview shows its tile's box at {card.overview_frame_px:.1f} px, "
                    "under render.PANEL_FRAME_MIN_PX; measure it and add a row to question_map_lists.tsv (preview-frame)")
            drawn = out.read_text(encoding="utf-8")
            tw, th = int(tplan["width_px"]), int(tplan["height_px"])
            here = frozenset(c for c in names_of if names_of[c] == name)
            # Every ring in view, as wrong answers ("Whole maps only", 2026-11-19).
            undashed = []
            painted = []
            fragment, _ = sharedmaps.question_layer(store, tplan, job.host_country, job.names,
                                                    sharedmaps.tagged_codes(drawn), level,
                                                    ring_always=frozenset(c for c in zoomed_out if c in here),
                                                    dash_rule=job.stem in DASH_RULE_MAPS, undashed=undashed,
                                                    drawn_svg=drawn, painted_rule=job.stem in PAINTED_OVER_MAPS,
                                                    painted=painted, remnant_px=remnant_px(job))
            sharedmaps.check_listed_rules(name, job.stem in DASH_RULE_MAPS, undashed,
                                          tagged=sharedmaps.tagged_codes(drawn),
                                          painted_rule=job.stem in PAINTED_OVER_MAPS, painted=painted)
            host = host_ground_for(store, tplan, drawn, job, here, name)     # a host's ground (2026-11-20)
            out.write_text(sharedmaps.with_host_ground(
                sharedmaps.with_question_layer(drawn, fragment, tw, th, job.names,
                                               whole_width=tplan["layout"]["width"]), host), encoding="utf-8")
    if card.cut_remnants and not card.drop_cut_remnants:
        raise CutRemnantUnlisted(f"questionmaps: {job.stem}'s moved-land cut leaves {card.cut_remnants} remnant(s); "
                                 "measure it and add a row to question_map_lists.tsv (cut-remnant)")
    classes = {c: {k: v for k, v in e.items()} for c, e in sorted(planned["classes"].items())}
    return {"how": how, "tiles": names_of, "files": files, "lonely": sorted(lonely),
            "view": [main.crs, [float(v) for v in main.extent], w, h], "classes": classes,
            "specks": sorted(c for c, e in classes.items() if e["cls"] == "speck"),
            # What the listed rules did here, so a list naming a map they no longer change shows as stale
            # (`clickcheck.stale_hand_lists`): the rings the whole map leaves off, the cut's remnants.
            "rings_left_off": planned.get("left_off", []), "cut_remnants": card.cut_remnants}


# --- insets: the cards off a country's question base ------------------------------------------------------------

def _split_fragment(fragment: str) -> tuple[str, str]:
    """A question layer's ``(hit paths, ring paths)``, each its group's inside."""
    import re

    m = re.fullmatch(r'<g class="wifq"[^>]*>(.*?)</g><g class="wifrings"[^>]*>(.*?)</g>', fragment, re.S)
    if m is None:
        raise ValueError("questionmaps: not a question layer")
    return m.group(1), m.group(2)


def _join_fragment(fragment: str, hits: str, rings: str) -> str:
    """``fragment`` with ``hits`` and ``rings`` added last to its two groups."""
    i = fragment.index('</g><g class="wifrings"')
    return fragment[:i] + hits + fragment[i:-len("</g>")] + rings + "</g>"


def _embedded(svg_text: str, prefix: str) -> tuple[str, float, float]:
    """An engine drawing's inside, its ids prefixed so they cannot meet the map's own, and its width and height."""
    import re

    head = re.match(r'<svg [^>]*width="([0-9.]+)" height="([0-9.]+)"[^>]*>', svg_text)
    if head is None or not svg_text.rstrip().endswith("</svg>"):
        raise ValueError("questionmaps: not a drawing written by svgmap")
    inner = svg_text[head.end():svg_text.rstrip().rindex("</svg>")]
    inner = re.sub(r'(?<=\s)id="([^"]+)"', lambda m: f'id="{prefix}{m.group(1)}"', inner)
    inner = re.sub(r'url\(#([^)]+)\)', lambda m: f'url(#{prefix}{m.group(1)})', inner)
    inner = re.sub(r'href="#([^"]+)"', lambda m: f'href="#{prefix}{m.group(1)}"', inner)
    return inner, float(head.group(1)), float(head.group(2))


def place_insets(sizes: list, bearings: list, own, land, width: float, height: float) -> list:
    """``[(x, y, shrink)]``: where each inset box (``sizes``, canvas px) sits on a main map ``width`` x ``height``, in
    turn, and the factor of `INSET_SHRINK` it is drawn at: along the map's edges (each corner, and a quarter of the way
    along each side), `INSET_MARGIN_PX` in, clear of the boxes already placed. The place covering the least of the
    country's own regions (``own``) where every place covers more than `INSET_OWN_COVER` of its box; else the one nearest
    in direction to the card (``bearings``: radians from the map's centre, counter-clockwise from east, in steps of 45
    degrees), then the largest, then the one covering least other land (``land``)."""
    from shapely.geometry import box

    m = INSET_MARGIN_PX
    steps = (0.0, 0.25, 0.5, 0.75, 1.0)
    spots = sorted({(fx, fy) for fx in steps for fy in steps if fx in (0.0, 1.0) or fy in (0.0, 1.0)})
    taken: list = []
    out = []
    for (bw0, bh0), bearing in zip(sizes, bearings):
        best = None
        for n, shrink in enumerate(INSET_SHRINK):
            bw, bh = bw0 * shrink, bh0 * shrink
            for fx, fy in spots:
                x, y = m + fx * (width - bw - 2 * m), m + fy * (height - bh - 2 * m)
                b = box(x, y, x + bw, y + bh)
                if any(b.intersects(t.buffer(m)) for t in taken):
                    continue
                cover = b.intersection(own).area / b.area if own is not None else 0.0
                spread = math.atan2(-(y + bh / 2 - height / 2), x + bw / 2 - width / 2) - bearing
                turn = round(abs((spread + math.pi) % (2 * math.pi) - math.pi) / (math.pi / 4))
                rank = (cover > INSET_OWN_COVER, round(cover, 3) if cover > INSET_OWN_COVER else 0.0, turn, n,
                        round(b.intersection(land).area / b.area, 3) if land is not None else 0.0, fx, fy)
                if best is None or rank < best[0]:
                    best = (rank, x, y, b, shrink)
        if best is None:
            raise ValueError("questionmaps: no room for another inset")
        taken.append(best[3])
        out.append((best[1], best[2], best[4]))
    return out


def inset_view(geom, spec) -> tuple:
    """An inset's ``(crs, extent, width px, height px)``: the card's land as its own card frames it (`own_frame`),
    north up in its own equal-area projection, padded and sized as a card's canvas, at least `INSET_MIN_KM` wide."""
    import shapely

    from wif_map import render
    from . import prepared as P

    frame = own_frame(geom)
    crs = render.projection_for(frame)
    projected = shapely.make_valid(P.project_geoms([P.heal(frame)[0]], crs)[0])
    extent, width_px, height_px = render._canvas(tuple(float(v) for v in projected.bounds), spec)
    return crs, render.widen_to_minimum(extent, INSET_MIN_KM), int(width_px), int(height_px)


def add_insets(eng, job: QuestionJob, plan: dict, drawn: str, fragment: str, regions: dict) -> tuple:
    """``(drawing, question layer, {code: "inset" or "tile"})``: the country's question base with a box over its main
    map for each of ``job.insets`` (the cards the base leaves off): the card's land in its own view (`inset_view`),
    drawn by the base's card without its panels and scaled into the box (at most `INSET_SHARE` of the map each way,
    placed by `place_insets`); its tagged regions tappable, its rings joined to the map's. ``regions``: the main map's
    regions in canvas px, which the boxes keep clear of. A card a phone still cannot show in its inset is ``tile``."""
    import shapely

    from . import engine
    from . import prepared as P

    store = eng.today()
    main = plan["main"]
    w, h = float(plan["width_px"]), float(plan["height_px"])
    e0, e1, e2, e3 = main.extent
    s_main = phone_scale(w, h)
    host = RegionCode(value=job.host, level=Level(job.host_level), country=job.host_country)
    views, sizes, bearings = [], [], []
    for code in job.insets:
        rc = RegionCode(value=code, level=Level.ADM1, country=job.host_country)
        with worldreads.excused():          # a card of the host's country: its land is in the map's narrow key
            geom = store.drawn_geometry(rc, store.record(rc).geometry)
        view = inset_view(geom, eng.spec)
        f = min(INSET_SHARE * w / view[2], INSET_SHARE * h / view[3])
        views.append((code, view, f))
        sizes.append((view[2] * f, view[3] * f))
        q = P.project_geoms([geom.representative_point()], main.crs)[0]
        bearings.append(math.atan2((q.y - (e1 + e3) / 2) * h / (e3 - e1), (q.x - (e0 + e2) / 2) * w / (e2 - e0)))
    parts = [g for g in regions.values() if not g.is_empty]
    ring = (sharedmaps.RING_GAP_PX + sharedmaps.RING_MIN_PX) / s_main
    own = shapely.union_all([g.buffer(ring) for g in parts]) if parts else None
    land = shapely.union_all(parts) if parts else None
    places = place_insets(sizes, bearings, own, land, w, h)
    boxes, hits, rings, shown = [], [], [], {}
    for n, ((code, view, f0), (x, y, shrink)) in enumerate(zip(views, places), start=1):
        f = f0 * shrink
        bw, bh = view[2] * f, view[3] * f
        card = engine.Card(eng, host)
        card.tag_regions = True
        card.spec = dataclasses.replace(card.spec, inset_enabled=False, detail_enabled=False)
        iplan = card.decide(main_view=view)
        tmp = Path(job.out_dir) / f".inset-{job.host_country}-{n}.svg"
        try:
            card.draw(iplan, tmp, part="base")
            text = tmp.read_text(encoding="utf-8")
        finally:
            tmp.unlink(missing_ok=True)
        inner, vw, vh = _embedded(text, f"i{n}")
        undashed: list = []
        layer, how = sharedmaps.question_layer(store, iplan, job.host_country, job.names,
                                               sharedmaps.tagged_codes(text), Level.ADM1, phone_scale=s_main * f,
                                               dash_rule=job.stem in DASH_RULE_MAPS, undashed=undashed)
        sharedmaps.check_listed_rules(f"{job.stem}'s inset of {code}", job.stem in DASH_RULE_MAPS, undashed)
        shown[code] = "inset" if how.get(code) in ("whole", "ringed") else "tile"
        ih, ir = _split_fragment(layer)
        # The inset's own viewport, so its hit paths and rings end at its box (Hawaii's ring ran out of it).
        move = f'x="{x:.2f}" y="{y:.2f}" width="{bw:.2f}" height="{bh:.2f}" viewBox="0 0 {vw:g} {vh:g}"'
        boxes.append(f'<g class="wifinset" data-inset="{code}">'
                     f'<rect x="{x:.2f}" y="{y:.2f}" width="{bw:.2f}" height="{bh:.2f}" fill="#fff"/>'
                     f'<svg x="{x:.2f}" y="{y:.2f}" width="{bw:.2f}" height="{bh:.2f}" viewBox="0 0 {vw:g} {vh:g}">'
                     f'{inner}</svg>'
                     f'<rect x="{x:.2f}" y="{y:.2f}" width="{bw:.2f}" height="{bh:.2f}" fill="none" '
                     f'stroke="{INSET_STROKE}" stroke-width="1.5"/></g>')
        if ih:
            hits.append(f"<svg {move}>{ih}</svg>")
        if ir:
            rings.append(f"<svg {move}>{ir}</svg>")
    tail = "</svg>"
    body = drawn.rstrip()
    return body[:-len(tail)] + "".join(boxes) + tail, _join_fragment(fragment, "".join(hits), "".join(rings)), shown


def render_questions(jobs: list) -> list:
    return [(job.stem, render_question(job)) for job in jobs]


def report_class(entry: dict) -> str:
    """The report's class of one card: the rule's (`plan_tiles`), except that odd, weak and blends are counted on
    ``in_view`` where it is recorded - every comparable card in view, a card the tile's edge cuts included (ruled
    2026-11-28 by Jens Nordmark (@nordmarj): a card among cut siblings of its size is no weak card; report only, the
    rule's own count unchanged)."""
    cls = entry["cls"]
    if cls not in ("odd", "weak", "blends") or "view" not in entry:
        return cls
    n = entry["view"]
    return "odd" if not n else "weak" if n == 1 else "blends"


def write_odd_report(path: Path, entries: list, out: dict) -> str:
    """Write the odd-one-out report (ruled 2026-11-18 by Jens Nordmark (@nordmarj): "A's measure becomes a build report,
    written each build, never a gate"): one row per card a question map asks on, its class on the map it asks on
    (`report_class`: odd, weak, blends, cluster, speck), the rule's comparables, those in view (``in_view``) and its
    zoom. ``entries`` is ``[(job, its state entry)]``; a map drawn before the classes were recorded is ``unmeasured``
    until it is drawn again. Returns the tally as one line."""
    path = Path(path)
    rows, tally = [], collections.Counter()
    for job, done in entries:
        classes = done.get("classes")
        for code in job.cards:
            if code not in out:
                continue
            entry = (classes or {}).get(code)
            cls = report_class(entry) if entry else ("unmeasured" if classes is None else "-")
            tally[cls] += 1
            rows.append((code, job.stem, out[code], cls, str(entry.get("comp", "")) if entry else "",
                         str(entry.get("view", "")) if entry else "",
                         str(entry.get("zoom", "")) if entry else "", " ".join((entry or {}).get("with", ()))))
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(ODD_REPORT_COLUMNS) + "\n")
        for row in sorted(rows):
            fh.write("\t".join(row) + "\n")
    return f"{path}: " + ", ".join(f"{n} {cls}" for cls, n in sorted(tally.items()))


def measure_odd_job(job: QuestionJob, out_dir: str) -> tuple[str, dict, dict]:
    """``(stem, classes, tiles)`` of ``job`` planned under the odd-one-out rule, its whole map drawn into ``out_dir``
    (a scratch folder, never the build's media): what `--odd` lists."""
    planned = plan_question(dataclasses.replace(job, odd_rule=True, out_dir=out_dir))
    return job.stem, planned["classes"], {c: list(t) for c, t in planned["tiles"].items()}


def measure_odd_jobs(jobs: list, out_dir: str) -> list:
    return [measure_odd_job(job, out_dir) for job in jobs]


def measure_rings_job(job: QuestionJob, out_dir: str) -> tuple[str, dict]:
    """``(stem, what the answered-rings rule changes on job's maps)``: the rings its whole map leaves off
    (``dropped``), and for a tiny country's own map (`sharedmaps.COUNTRY_MAP_COUNTRIES`, a new plan) its tiles,
    classes and lonely cards: what `--rings` lists."""
    m: dict = {"plan": bool(job.country_map)}
    planned = plan_question(dataclasses.replace(job, odd_rule=True, answered_rings=True, out_dir=out_dir), measure=m)
    if job.country_map:
        m["classes"] = planned["classes"]
        m["tiles"] = {c: list(t) for c, t in planned["tiles"].items()}
        m["lonely"] = sorted(planned["lonely"])
    return job.stem, m


def measure_rings_jobs(jobs: list, out_dir: str) -> list:
    return [measure_rings_job(job, out_dir) for job in jobs]


def classes_job(job: QuestionJob, out_dir: str) -> tuple[str, dict, dict]:
    """``(stem, classes, tiles as basenames)`` of ``job`` planned as the build plans it, its whole map drawn into
    ``out_dir`` (a scratch folder): what `--classes` records."""
    planned = plan_question(dataclasses.replace(job, out_dir=out_dir))
    tiles = {c: media.question_tile_basename(job.stem, *t) for c, t in planned["tiles"].items()}
    return job.stem, planned["classes"], tiles


def classes_jobs(jobs: list, out_dir: str) -> list:
    return [classes_job(job, out_dir) for job in jobs]


def main(argv: list[str] | None = None) -> int:
    """``--odd [--apply]``: every question map of a world deck planned under the odd-one-out rule, from the build's
    shared-map state; the stems it changes written into `odd_tile_maps.tsv` with ``--apply``, every class into
    ``--report``. Draws only into ``--scratch``."""
    import argparse
    import time
    from concurrent.futures import ProcessPoolExecutor, as_completed

    ap = argparse.ArgumentParser(prog="questionmaps")
    ap.add_argument("--odd", action="store_true", help="measure the odd-one-out rule on every question map")
    ap.add_argument("--apply", action="store_true", help="write odd_tile_maps.tsv")
    ap.add_argument("--scratch", default="reports/map_rulings_2026-11-18/odd_scratch")
    ap.add_argument("--report", default="reports/map_rulings_2026-11-18/odd_measure.json")
    ap.add_argument("--eez", type=datasets.resolve, default=datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip"))
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--stems", nargs="*", help="only these stems")
    ap.add_argument("--tiled-only", action="store_true",
                    help="only the maps with a card on a tile as the build recorded them (the only ones the rule moves)")
    ap.add_argument("--rings", action="store_true",
                    help="with --odd: also the answered-rings rule; --report then lists every map it changes")
    ap.add_argument("--classes", action="store_true",
                    help="re-plan the maps as built (--stems, else every map with a weak or odd card in the report) "
                         "and record their classes, in_view included, in the build's shared-map state and the report; "
                         "a map whose plan would differ from the recorded one is refused, never written")
    args = ap.parse_args(argv)
    if args.classes and (args.odd or args.apply or args.rings):
        ap.error("--classes stands alone")
    if not (args.odd or args.classes):
        ap.error("--odd or --classes")
    if args.rings and args.apply:
        ap.error("--rings plans only the tiny countries' maps: it cannot rewrite odd_tile_maps.tsv")
    from . import cli, lakesurvey, notedata
    from .boundaries import BoundaryStore
    from .config import RunConfig
    from types import SimpleNamespace

    t0 = time.time()
    cfg = dataclasses.replace(RunConfig.load(Path("config.toml")), eez_path=Path(args.eez))
    store = BoundaryStore.from_config(cfg)
    alpha2 = store.alpha2_to_alpha3()
    defunct = set(getattr(store, "defunct", None) or {})
    codes = [c for c in lakesurvey.world_codes(store, cfg) if c.value not in defunct]
    entered = notedata.load(cfg.notes_file, alpha2)
    names = {}
    for c in codes:
        name = (entered.for_code(c.value) or {}).get("placeEng")
        if not name:
            try:
                name = store.record(c).name_en
            except Exception:
                name = c.value
        names[c.value] = name
    cache = SimpleNamespace(dir=Path(cfg.build_dir))     # read only: the shared-map state
    state_path = cache.dir / cli.SHARED_MAPS_STATE
    state = json.loads(state_path.read_text(encoding="utf-8"))
    jobs, _keys = cli._question_jobs(cfg, codes, cache, lambda c: "", names, state)
    recorded = state.get("qmaps") or {}
    if args.classes:
        return _record_classes(args, [job for job, _ in jobs], state, state_path, recorded, t0)
    jobs = [job for job, _ in jobs if not args.stems or job.stem in args.stems]
    if args.tiled_only:
        # The rule moves only a card asked on a tile: a map whose cards are all whole, as recorded, keeps its plan.
        jobs = [job for job in jobs if (recorded.get(job.stem) or {}).get("tiles")]
    # The maps with most cards first, so the longest plans do not start last.
    jobs.sort(key=lambda job: (-len((recorded.get(job.stem) or {}).get("how") or {}), job.stem))
    scratch = Path(args.scratch)
    scratch.mkdir(parents=True, exist_ok=True)
    print(f"[{time.time() - t0:.0f}s] {len(jobs)} question map set(s)", flush=True)
    results = {}
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        if args.rings:
            futures = [pool.submit(measure_rings_jobs, [job], str(scratch)) for job in jobs]
        else:
            futures = [pool.submit(measure_odd_jobs, [job], str(scratch)) for job in jobs]
        for n, future in enumerate(as_completed(futures), 1):
            if args.rings:
                for stem, m in future.result():
                    results[stem] = m
            else:
                for stem, classes, tiles in future.result():
                    results[stem] = {"classes": classes, "tiles": tiles}
            if n % 20 == 0:
                print(f"[{time.time() - t0:.0f}s] {n} of {len(jobs)}", flush=True)
    Path(args.report).write_text(json.dumps(dict(sorted(results.items())), indent=0, sort_keys=True), encoding="utf-8")
    day = time.strftime("%Y-%m-%d")
    rows = {}
    tally = collections.Counter()
    for stem, r in sorted(results.items()):
        got = r.get("classes") or {}     # --rings plans only a tiny country's own map
        cluster = sorted(c for c, e in got.items() if e["cls"] == "cluster")
        speck = sorted(c for c, e in got.items() if e["cls"] == "speck")
        tally.update(e["cls"] for e in got.values())
        if cluster or speck:
            rows[stem] = {"stem": stem, "cluster": " ".join(cluster), "speck": " ".join(speck), "measured": day}
    print(f"[{time.time() - t0:.0f}s] {len(rows)} stem(s) the rule changes; classes: "
          + ", ".join(f"{n} {k}" for k, n in sorted(tally.items())), flush=True)
    if args.rings:
        moved = sorted(stem for stem, m in results.items() if m["dropped"])
        print(f"answered rings: {len(moved)} stem(s) change: {' '.join(moved)}", flush=True)
        whole_too = {stem: m["whole_too"] for stem, m in results.items() if m.get("whole_too")}
        if whole_too:
            print(f"  asked on the whole map with no tile: {whole_too}", flush=True)
    if args.apply:
        path = odd_table_path(cfg)
        # A stem this run did not measure keeps its row (`--stems`, `--tiled-only`): only the measured stems' rows move.
        for stem, row in load_odd_table(path).items():
            if stem not in results:
                rows[stem] = {k: row[k] or "" for k in ODD_TILE_COLUMNS}
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write("\t".join(ODD_TILE_COLUMNS) + "\n")
            for stem in sorted(rows):
                fh.write("\t".join(rows[stem][k] for k in ODD_TILE_COLUMNS) + "\n")
        load_odd_table(path)
        print(f"wrote {path}")
    return 0



def near_floor_cards(job: QuestionJob) -> frozenset:
    """The cards ``job``'s whole map shows as readable from just under the floor (`sharedmaps.NEAR_FLOOR_CARDS`): those
    listed, on their country's own map."""
    return sharedmaps.NEAR_FLOOR_CARDS & frozenset(job.cards) if job.country_map else frozenset()


def job_key(job: QuestionJob, keys: dict) -> str:
    """A question job's cache key: this module's and the question layer's versions, its stem, host, members, names
    and cards, and ``keys`` (the render keys of the cards its frame is drawn from - the host, a region's members, or a
    country's base key)."""
    parts = [QUESTION_MAPS_VERSION, sharedmaps.QUESTION_LAYER_VERSION, job.stem, job.host,
             list(job.members or ()), sorted(job.names.items()), sorted(job.cards),
             sorted((job.how or {}).items()), sorted(keys.items())]
    if job.insets or (job.whole_name and Level(job.level) != Level.COUNTRY):
        # Only a country's own question map carries these, so no other map's key moves.
        parts += [INSET_VERSION, job.whole_name, list(job.insets)]
    from . import outlineislands
    from .boundaries import ANTARCTIC_SECTORS, NE_BREAKAWAY_UNITS, OVERTURE_LAND_UNITS

    moved = []
    if Level(job.level) == Level.COUNTRY:
        # The moved cards, and the countries whose card draws islands its Natural Earth row lacks.
        drawn_beside = sharedmaps.moved_land_codes() | set(outlineislands.load(outlineislands.table_path(job.config)))
        moved = sorted(set(job.members or ()) & drawn_beside)
    if moved:
        # Only the region map a moved card belongs to (`sharedmaps.moved_land`): Antarctica's, the Caribbean's,
        # Australia and New Zealand's, Polynesia's, Eastern Africa's. A neighbouring region's map showing the card a
        # few pixels from its copy takes the cut at its next redraw.
        parts += [MOVED_LAND_VERSION, moved]
    no_row = set(ANTARCTIC_SECTORS) | set(NE_BREAKAWAY_UNITS) | set(OVERTURE_LAND_UNITS) | sharedmaps.FOLDED_LEVEL0
    if Level(job.level) == Level.COUNTRY and job.host in no_row:
        # Only a region map whose host is no Natural Earth row (Antarctica's, hosted by XQA).
        parts += [HOST_GROUND_VERSION]
    if job.polar_lat is not None:
        # Only Antarctica's own map (ruled 2026-11-18): no other map's key moves.
        parts += [POLAR_VIEW_VERSION, job.polar_lat]
    if job.odd_rule:
        # Only a question map `odd_tile_maps.tsv` lists (ruled 2026-11-18): no other map's key moves.
        parts += [ODD_TILE_VERSION, ODD_FACTOR, ODD_MIN_SHOWN_PX, ODD_EDGE_PX, CLUSTER_SIZE, CLUSTER_WIDER,
                  CLUSTER_PAIRS]
    unringed = sorted(set(job.specks) & set(job.names) & sharedmaps.SPECK_RING_CARDS) if job.draw_whole else []
    if unringed:
        # Only a map this job draws whole that asks a speck it would ring (`sharedmaps.SPECK_RING_CARDS`); a base's
        # specks move the base's key (`sharedmaps.base_key`).
        parts += [sharedmaps.SPECK_RING_VERSION, unringed]
    marked = sorted(set(job.specks) & set(job.names) & sharedmaps.SPECK_MARKER_CARDS) if job.draw_whole else []
    if marked:
        # Only a map this job draws whole that marks a speck (`sharedmaps.SPECK_MARKER_CARDS`); a base's markers move
        # the base's key (`sharedmaps.base_key`).
        parts += [sharedmaps.SPECK_MARKER_VERSION, list(sharedmaps.SPECK_MARKER_SPEC), marked]
    if job.answered_rings:
        # Only a map `ANSWERED_RING_MAPS` lists: no other map's key moves.
        parts += [sharedmaps.ANSWERED_RINGS_VERSION]
    if job.country_map:
        # Only a tiny country's own map (`sharedmaps.COUNTRY_MAP_COUNTRIES`), new with the rule.
        parts += [sharedmaps.COUNTRY_MAP_SHARE, sharedmaps.COUNTRY_MAP_MIN_EXTENT_M]
    near = sorted(near_floor_cards(job))
    if near:
        # Only a country's own map asking a card listed just under the floor (ruled 2026-12-19).
        parts += [sharedmaps.NEAR_FLOOR_VERSION, sharedmaps.NEAR_FLOOR_SHARE, near]
    if job.stem in CUT_REMNANT_MAPS and Level(job.level) == Level.COUNTRY:
        # Only the region maps whose moved-land cut leaves remnants (`CUT_REMNANT_MAPS`).
        parts += [CUT_REMNANT_VERSION, CUT_REMNANT_PX]
    if job.stem in DASH_RULE_MAPS:
        # Only the maps the dash rule changes (ruled 2026-11-20), the lumped cards with them.
        parts += [sharedmaps.DASH_RULE_VERSION, sharedmaps.DASH_OTHER_SHARE, sorted(sharedmaps.LUMPED_LEVEL0)]
    if job.stem in PAINTED_OVER_MAPS:
        # Only the maps the claimed-ground paint rule changes (ruled 2026-11-26 by Jens Nordmark (@nordmarj)).
        parts += [sharedmaps.PAINTED_OVER_VERSION, sharedmaps.DASH_OTHER_SHARE]
    if job.stem in EDGE_RING_MAPS and job.draw_whole:
        # Only a whole map this job draws that the edge-ring rule changes (ruled 2026-11-20); a base's moves its key.
        parts += [sharedmaps.EDGE_RINGS_VERSION, sharedmaps.EDGE_RING_MAX_OFF]
    edge_asked = sorted(set(job.names) & sharedmaps.EDGE_ASKED_CARDS) if job.draw_whole else []
    if edge_asked:
        # Only a map this job draws whole naming a card the edge-asked rule moves (2026-11-22); a base's moves the
        # base's key (`sharedmaps.base_key`), and with it ``how`` here.
        parts += [sharedmaps.EDGE_ASKED_VERSION, sharedmaps.EDGE_RING_MAX_OFF, edge_asked]
    if job.stem in PREVIEW_FRAME_MAPS:
        # Only the maps whose tiles' preview box is grown to its floor (ruled 2026-11-20).
        from wif_map import render

        parts += [render.OVERVIEW_FRAME_VERSION, render.OVERVIEW_FRAME_MIN_PX]
    if job.stem in HOST_GROUND_MAPS:
        # Only the maps that carry a host's ground under a moved card (ruled 2026-11-20).
        parts += [sharedmaps.HOST_UNDER_VERSION, sorted(sharedmaps.HOST_GROUND_UNDER.items()),
                  sharedmaps.HOST_UNDER_STYLE]
    from . import zoneborders, zonecoast

    if job.stem in zonecoast.questions(job.config):
        # Only the maps the zones' copy of the coast is left out of (`src/zonecoast.py`).
        parts += [zonecoast.LIST_FILE, zonecoast.component(job.config)]
    if job.stem in zoneborders.questions(job.config):
        # Only the maps the borders of the zones no card holds add a line to (ruled 2026-12-27).
        parts += [zoneborders.LIST_FILE, zoneborders.ALGORITHM_VERSION]
    if zoom_out_applies(job):
        # Only the M49 region maps, whose country cards zoom out (ruled 2026-11-20), and the island countries' maps
        # listed to (`ISLAND_ZOOM_OUT_MAPS`, 2026-11-28): no other subdivision map's key moves.
        parts += [ZOOM_OUT_VERSION]
        closer = sorted(set(job.cards) & CLOSER_TILE_CARDS)
        if closer:
            # Only a map asking a card listed for a closer tile (ruled 2026-12-29).
            parts += [CLOSER_TILE_VERSION, closer]
    if job.stem in LAND_SHOWN_MAPS:
        # Only the maps on which a card's tile left off land another tile at its zoom shows.
        parts += [LAND_SHOWN_VERSION, LAND_SHOWN_SHARE]
    return _digest(parts)


def host_ground_for(store, plan: dict, drawn: str, job: QuestionJob, asked, name: str) -> str:
    """The host-ground layer (`sharedmaps.host_ground_layer`) a map ``name`` of ``job`` carries, ``""`` where none;
    **raises `sharedmaps.HostGroundUnlisted`** where it would carry one and `HOST_GROUND_MAPS` does not list the stem."""
    if Level(job.level) != Level.COUNTRY:
        return ""
    ground = sharedmaps.host_ground(store, plan, drawn, job.names, frozenset(asked))
    if ground and job.stem not in HOST_GROUND_MAPS:
        raise sharedmaps.HostGroundUnlisted(
            f"questionmaps: {name} would carry {' '.join(sorted(ground))}'s ground under a moved card; measure it and "
            "add a row to question_map_lists.tsv (host-ground-map)")
    return sharedmaps.host_ground_layer(ground, job.names)


def _record_classes(args, jobs: list, state: dict, state_path: Path, recorded: dict, t0: float) -> int:
    """`main --classes`: the maps re-planned as built, their classes (``in_view`` included) written into the build's
    shared-map state and the odd-one-out report rewritten from it, so a map drawn before ``in_view`` was recorded
    reports it without being drawn again. Only a map whose plan gives the recorded tiles and specks is written."""
    import time
    from concurrent.futures import ProcessPoolExecutor, as_completed

    report = {}
    if ODD_REPORT.exists():
        with open(ODD_REPORT, encoding="utf-8") as fh:
            report = {r["code"]: r for r in csv.DictReader(fh, delimiter="\t")}
    if args.stems:
        stems = set(args.stems)
    else:
        stems = {r["stem"] for r in report.values() if r["class"] in ("weak", "odd")}
    todo = [job for job in jobs if job.stem in stems and job.stem in recorded]
    print(f"[{time.time() - t0:.0f}s] {len(todo)} question map set(s) to re-plan", flush=True)
    scratch = Path(args.scratch)
    scratch.mkdir(parents=True, exist_ok=True)
    got, refused = {}, []
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(classes_jobs, [job], str(scratch)) for job in todo]
        for n, future in enumerate(as_completed(futures), 1):
            for stem, classes, tiles in future.result():
                done = recorded[stem]
                specks = sorted(c for c, e in classes.items() if e["cls"] == "speck")
                if tiles != (done.get("tiles") or {}) or specks != sorted(done.get("specks") or ()):
                    refused.append(stem)
                else:
                    got[stem] = classes
            if n % 10 == 0:
                print(f"[{time.time() - t0:.0f}s] {n} of {len(todo)}", flush=True)
    if refused:
        print(f"refused (the plan differs from the recorded one; draw them with a build): {' '.join(sorted(refused))}")
    # Read the state again just before writing, so a build that ran meanwhile is not undone.
    state = json.loads(state_path.read_text(encoding="utf-8"))
    qmaps = state.get("qmaps") or {}
    for stem, classes in got.items():
        if stem in qmaps:
            qmaps[stem]["classes"] = {c: dict(e) for c, e in sorted(classes.items())}
    state_path.write_text(json.dumps({**state, "qmaps": dict(sorted(qmaps.items()))}, indent=1, sort_keys=True),
                          encoding="utf-8")
    out = {code: r["file"] for code, r in report.items()}
    line = write_odd_report(ODD_REPORT, [(job, qmaps.get(job.stem) or {}) for job in jobs], out)
    print(f"[{time.time() - t0:.0f}s] recorded {len(got)} map set(s); {line}", flush=True)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
