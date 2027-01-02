"""A card's map from the prepared store (`src/prepared.py`): decide the canvases, then draw them.

**The engine is `wif_map.engine`** (the map renderer; ruled 2026-11-23 by Jens Nordmark (@nordmarj)): its `Card` and
drawing helpers decide and draw; this module is its host - the `Lists` the rules read, the hooks that reach today's
`BoundaryStore` and the run's tables (`Engine`), a `Card` made from a `RegionCode`, and one engine per process
(`engine_for`). The names below are re-exported, so callers name them here.

    eng = Engine(cfg)
    stats = eng.render(code, Path("build/media/AT-3-m.png"))   # what `workers.render_one` returns

The engine's maps are **proved visually and not byte for byte** (ruled 2026-11-02 by Jens Nordmark (@nordmarj)) -
edge differences under a pixel pass - and every map is keyed on `ENGINE_ALGORITHM_VERSION`. Measured on 37 cards
against the per-card renderer it replaced: the canvases and `FrameInfo` the same on all 37, 146 s against 3,277 s.

**decide** is `engine.Card.decide`'s framing, canvas, growth, off-canvas fallback, outlying rules, ring, detail offer
and locator, calling `wif_map.render`'s decide functions unchanged where they are pure and cheap, and on prepared
geometry where those are slow: the land share (`Card.land_share`, on the store's levels with the lakes it
punched added back), the locator's width (the region's stored geodesic area), the region's visible size and
`FrameInfo` (on the card's own full-detail region projected once, never on a context row).

**draw** is `engine.Card.decide`'s drawing and its three panels on the store's layers at the canvas's level: no row is
projected at full detail, healed or made valid per card; the backfill is decided from the store's table; the lakes
a level did not punch (the band and the added Overture lakes) are punched per canvas, their crossings drawn back
from the store's per-(row, lake) lines. Each layer is one matplotlib collection, one path per polygon in the
layer's order, so fills and strokes stack in that order. The disputed areas are drawn by `overlays_on_canvas`,
`lines_on_canvas`, `_draw_overlays`, `_draw_border_lines`, `_erase_strip` and `_paint_strip` on the shapes this
engine draws; the paint-out and the erase strips stay vector (ruled 2026-11-02 by Jens Nordmark (@nordmarj)).

**The Overture and panel-water detail panels are the engine's too** (ruled 2026-11-02 by Jens Nordmark (@nordmarj):
"port the 34 to the engine"). The detail panel of a `panel_zoom.tsv` card whose context is Overture and of a
`panel_water.tsv` card is `render._draw_detail_panel` on the engine's canvas - its `overture_panel`,
`panel_partition`, `atolls` and reef ownership as for any panel - fed from the card's panel entry
(`prepared.build_panel`: its context within the panel's reach, Overture's rows in the box its key reads), never
from a `BoundaryStore` (`Card.draw_detail_stored`). A defunct card (`defunct.tsv`, rendered and never packaged)
is drawn like any other, from entries of its own (`prepared.defunct_entries`: the dataset that still draws it
gives its siblings and gap). A `BoundaryStore` is built here (`Engine.today`) only for
the measuring tools' modes - `render.OUTLYING_EVERYWHERE`, which reads what the store keeps only for a listed
card, and `PANEL_RING_OBSERVER` on a panel drawn from the store's levels (`Engine.today_inputs`) - and where an
entry lags a list it reads live (a disputed card's overlays, an added lake's polygons).

**The lists are read live**, never stored: `panel_water.tsv`, `panel_zoom.tsv`, `added_lakes.tsv`,
`panel_ring_cards.tsv`, `outlying_cards.tsv`, `disputed_cards.tsv`, `frame_clip_cards.tsv`, `sea_tint_cards.tsv`,
`zone_border_maps.tsv` (`Lists`), each as `BoundaryStore.from_config`
loads it. What a listed rule needs from the data is in the store (`prepared.SUPPLY_PARTS`) and the rest keys the
map (`prepared.MAP_PARTS`).
"""

from __future__ import annotations

from pathlib import Path

import shapely
from wif_map import engine as _engine
from wif_map.engine import (  # noqa: F401  (re-exported: callers and tests name them here)
    CANVASES_KEY, ENGINE_ALGORITHM_VERSION, GAP_LAKE_ALGORITHM_VERSION, GAP_LAKE_COVER, LAKE_WHOLE_SLACK, SLIVER_M2,
    _centroid_memo, _digest, _parts_in_order, _robust, contour_shapes, describe, draw_lines, draw_polygons,
    polygon_paths, seaside_cover, seaside_fill, seaside_lines, signatures, visible_size)

from . import judgements as _judgements
from . import prepared as P
from . import worldreads
from wif_map import render

# The detail panels that draw only the polygon parts of their own water, and only the line parts of their lake
# edges (`render.panel_own_water`, `render.panel_lake_edges`): the data repo's `card_rulings.tsv` rows, measured
# 2026-11-20 and 2026-11-22. Each listed card's key holds the rule's version (`datastamp`).
PANEL_OWN_WATER_CARDS: frozenset = _judgements.loaded()["engine.PANEL_OWN_WATER_CARDS"]
PANEL_LAKE_EDGE_CARDS: frozenset = _judgements.loaded()["engine.PANEL_LAKE_EDGE_CARDS"]
# How far above the sibling layer's own paint a second-level card's first-level borders are drawn
# (`Card.paint_claimed_ground`): over the claimed ground the renderer paints there, under the next layer.
REGION_BORDER_Z = 0.05
# How many canvases' borders between listed gaps the engine keeps (`Card._divides_once`): a frame's main canvas and the
# detail panels of the cards drawn between two of its uses.
GAP_DIVIDES_KEPT = 16


# --- the lists ----------------------------------------------------------------------------------------------

class Lists:
    """The tables that switch a rule on for a card, as `BoundaryStore.from_config` loads them - read from the
    run's notes directory when the engine is made, never stored with the geometry."""

    def __init__(self, cfg):
        from . import boundaries, defunct as defunct_mod

        self.panel_water = boundaries.load_panel_water(boundaries.panel_water_path(cfg))
        self.panel_zoom = boundaries.load_panel_zoom(boundaries.panel_zoom_path(cfg))
        self.added_lakes = boundaries.load_added_lakes(boundaries.added_lakes_path(cfg))
        self.panel_ring_cards = boundaries._panel_ring_cards(cfg)
        self.outlying_cards = boundaries._outlying_cards(cfg)
        self.disputed_cards = boundaries._disputed_tables(cfg)["disputed_cards"]
        from . import frameclip

        self.frame_clip_cards = frameclip.load_cards(frameclip.table_path(cfg))
        from . import overlaycards

        self.frame_ring_cards = overlaycards.load(overlaycards.table_path(cfg, overlaycards.FRAME_RING))
        self.overlay_above_cards = overlaycards.load(overlaycards.table_path(cfg, overlaycards.OVERLAY_ABOVE))
        from . import weakpanels

        self.weak_panel_cards = weakpanels.load(weakpanels.table_path(cfg))
        from . import seatint

        self.sea_tint_cards = seatint.load(seatint.table_path(cfg))
        from . import zoneborders

        self.zone_border_cards = zoneborders.cards(cfg)
        from . import gapground, zonecoast

        # The maps whose sea borders leave out the zones' copy of the coast (`src/zonecoast.py`).
        self.zone_coast_cards = zonecoast.cards(cfg)
        # The parts of the gap that are ground, kept where the renderer takes them for water, and the rims round a card's
        # own coast, left out (`src/gapground.py`).
        self.gap_ground_cards = gapground.cards(cfg)
        from . import gapstrips, ownregions

        # The detached cards whose country's other regions take the sibling fill (`src/ownregions.py`).
        self.own_region_cards = ownregions.cards(cfg)
        # The second-level cards whose strips of no unit take it (`src/gapstrips.py`).
        self.gap_strip_cards = gapstrips.cards(cfg)
        from . import maprules

        # The map rules of the whole-deck inspection of 2026-11-29, each on the cards its list names.
        self.part_ring_cards = maprules.load(maprules.table_path(cfg, maprules.PART_RINGS))
        self.frame_growth_cards = maprules.load(maprules.table_path(cfg, maprules.FRAME_GROWTH))
        self.lake_open_cards = maprules.load(maprules.table_path(cfg, maprules.LAKE_OPEN))
        from . import gaplakes

        self.gap_lake_countries = gaplakes.load(gaplakes.table_path(cfg))
        # The countries whose sibling layer paints claimed-not-held ground grey (ruled 2026-11-20 by Jens Nordmark
        # (@nordmarj); `src/claimedground.py`), and the claiming units it is read from.
        from . import claimedground

        self.claimed_ground_countries = claimedground.load(claimedground.table_path(cfg))
        self.disputed_units = boundaries._disputed_tables(cfg)["disputed_units"]
        self.defunct = defunct_mod.codes(getattr(cfg, "notes_file", None))
        # The two detail-panel lists `render._draw_detail_panel` is handed (`wif_map.engine.Card.draw_detail_stored`).
        self.panel_own_water_cards = PANEL_OWN_WATER_CARDS
        self.panel_lake_edge_cards = PANEL_LAKE_EDGE_CARDS

    def added_lakes_for(self, code: str) -> tuple:
        """`BoundaryStore.added_lakes_for`."""
        return tuple(sorted(lake for lake, row in self.added_lakes.items() if code in row["_cards"]))

    def flags(self, code: str) -> dict:
        return {"added_lakes": list(self.added_lakes_for(code)),
                "panel_water": code in self.panel_water,
                "panel_zoom": self.panel_zoom.get(code),
                "panel_rings": code in self.panel_ring_cards,
                "panel_ring_edge": "edge" in (self.panel_ring_cards.get(code) or {}).get("changes", "").split(","),
                # `render_one` applies the outlying-part rules to a listed card, or to every card while they are
                # measured
                "outlying": code in self.outlying_cards or render.OUTLYING_EVERYWHERE,
                "disputed": code in self.disputed_cards,
                # a detail frame reaching past the main map is cut and closed there (ruled 2026-11-12)
                "frame_clip": code in self.frame_clip_cards,
                # the ring where the detail frame would be smaller than it, or the panel no finer (ruled 2026-11-20)
                "frame_ring": code in self.frame_ring_cards,
                # a stacked card's overlay draws the lines and overlays above its highlight (ruled 2026-11-20)
                "overlay_above": code in self.overlay_above_cards,
                # a weak detail panel declined (ruled 2026-11-20; `src/weakpanels.py`)
                "weak_panel": code in self.weak_panel_cards and render.WEAK_PANELS_DECLINED,
                # the main map drawn without its sea tint (ruled 2026-12-19; `src/seatint.py`)
                "sea_untinted": code in self.sea_tint_cards,
                # the borders of the zones no card holds (ruled 2026-12-27; `src/zoneborders.py`)
                "unheld_borders": code in self.zone_border_cards,
                # the sea borders less the zones' copy of the coast (`src/zonecoast.py`)
                "zone_coast": code in self.zone_coast_cards,
                # the parts of the gap kept as ground: points on the main map and on the panel (`src/gapground.py`)
                "gap_ground": self.gap_ground_cards.get(code),
                # a detached card's siblings drawn as any other card's (`src/ownregions.py`)
                "own_regions": code in self.own_region_cards,
                # the canvases whose strips of no unit take the sibling fill (`src/gapstrips.py`)
                "gap_strips": self.gap_strip_cards.get(code),
                # the parts the main map's frame or ring leaves out, ringed (2026-11-29; `src/maprules.py`)
                "part_rings": code in self.part_ring_cards,
                # growth on the frame measures the card's own region too (2026-11-29)
                "frame_growth": code in self.frame_growth_cards,
                # a dendritic added lake drawn without its sub-pixel arms (2026-11-29)
                "lake_open": code in self.lake_open_cards}


# --- the engine ---------------------------------------------------------------------------------------------

class Engine(_engine.Engine):
    """One per worker process: `wif_map.engine.Engine` on this run's store (`prepared.store_dir`) and `Lists`, with
    today's `BoundaryStore` built only on a hook's first need, which answers the engine's hooks."""

    def __init__(self, cfg, root: Path | None = None):
        self.cfg = cfg
        super().__init__(cfg.spec, worldreads.Entries(root if root is not None else P.store_dir(cfg)), Lists(cfg))
        self._today = None
        self._today_inputs: dict = {}
        self._unheld: dict | None = None
        # The `RegionCode` of each card made here (`Card`), by code: the hooks ask today's store by it.
        self._rc: dict = {}

    def today(self):
        """Today's `BoundaryStore` (`workers.store_for`), built on first need: only the hooks below read it."""
        if self._today is None:
            from . import workers
            with worldreads.excused():           # making it is no read: what a map asks of it is
                self._today = workers.store_for(self.cfg)
        return self._today

    def entry_of(self, code: str, country: str) -> str:
        """The entries a card is drawn from (`prepared.Plan.entry_of`): its country's, or the own entries of a card
        drawn apart (`prepared.apart_entries`: a defunct card, a second tier's `boundaries.TIER_UNITS`)."""
        from . import prepared, secondlevel
        from .boundaries import TIER_UNITS

        if secondlevel.is_unit(code):
            return prepared.second_level_entry(country)
        if code in TIER_UNITS:
            return prepared.tier_entry(code, country)
        return code if code in self.lists.defunct else country

    def unheld_zones(self) -> dict:
        """The zones no card holds (`zoneborders.build`), from their store entry, built where it is absent or stale:
        read on a listed map alone, so a run that draws none never needs it."""
        if self._unheld is None:
            import os

            from . import zoneborders

            root = Path(self.entries.root)
            path = root / f"{zoneborders.ENTRY}.pkl"
            key = zoneborders.entry_key(P.built_digest(P.entry_path(root, "sea")))
            if P.built_digest(path) == key["digest"]:
                self._unheld = P.load(path)
            else:
                self._unheld = zoneborders.build(self.today())
                # Each process writes under its own name, then the names are swapped in: several may build it at once.
                mine = path.with_name(f"{path.stem}.{os.getpid()}{path.suffix}")
                P.save(self._unheld, mine, {"key": key})
                for suffix in (path.suffix, ".json"):
                    try:
                        os.replace(mine.with_suffix(suffix), path.with_suffix(suffix))
                    except PermissionError:      # another process has it open: the same entry, already there
                        mine.with_suffix(suffix).unlink(missing_ok=True)
        return self._unheld

    def zone_coast(self) -> dict:
        """The land the sea zones leave out, whose outline is a copied coast (`zonecoast.build`), from its store entry,
        built where it is absent or stale: read on a listed map alone, so a run that lists none never needs it."""
        if self.__dict__.get("_zone_coast") is None:
            import os

            from . import zonecoast

            root = Path(self.entries.root)
            path = root / f"{zonecoast.ENTRY}.pkl"
            key = zonecoast.entry_key(P.built_digest(P.entry_path(root, "sea")), self.cfg)
            if P.built_digest(path) == key["digest"]:
                self._zone_coast = P.load(path)
            else:
                self._zone_coast = zonecoast.build(self.today(), self.cfg)
                mine = path.with_name(f"{path.stem}.{os.getpid()}{path.suffix}")
                P.save(self._zone_coast, mine, {"key": key})
                for suffix in (path.suffix, ".json"):
                    try:
                        os.replace(mine.with_suffix(suffix), path.with_suffix(suffix))
                    except PermissionError:      # another process has it open: the same entry, already there
                        mine.with_suffix(suffix).unlink(missing_ok=True)
        return self._zone_coast

    # --- the hooks, from today's store and the run's tables -------------------------------------------------

    @staticmethod
    def frame_point(zoom_row: dict):
        """A `panel_zoom.tsv` row's ``frame_point`` (`boundaries.parse_frame_point`), or None."""
        from .boundaries import PANEL_ZOOM_FRAME_POINT, parse_frame_point

        return parse_frame_point(zoom_row.get(PANEL_ZOOM_FRAME_POINT, ""))

    def locator_floor_main_m(self, code: str, extent):
        """A card `locator_floor_cards.tsv` lists: its locator at least `prepared.LOCATOR_MAIN_FLOOR` times the main
        map (`prepared.locator_floor_main_m`)."""
        return P.locator_floor_main_m(self.cfg, code, extent)

    # Each of these may read the countries, and a later card the answer kept: the map then depends on the whole layer
    # (`src/worldreads.py`).

    def outlying_zones(self, code: str):
        worldreads.whole("outlying_zones")
        return self.today().outlying_zones(self._rc[code])

    def reefs_for(self, code: str):
        worldreads.whole("reefs_for")
        return self.today().reefs_for(self._rc[code])

    def disputed_overlays(self, code: str):
        worldreads.whole("disputed_overlays")
        return self.today().disputed_overlays(self._rc[code])

    def disputed_lines(self):
        worldreads.whole("disputed_lines")
        return self.today().disputed_lines()

    def added_lake(self, name: str):
        """One `added_lakes.tsv` lake the table gained since the store's entry was built, from today's store."""
        worldreads.whole("added_lake")
        return self.today().added_lake(name)

    def gap_units(self, iso3: str) -> dict:
        """``gap's key -> its dataset unit, or its units as one`` (longitude and latitude) for the gaps
        `second_level_gaps.tsv` lists for a country, from today's store (`secondlevel.gap_ground`; the key is the
        first-level card, or for ground that is no card its dataset and unit): the ground between two of them is where
        their border is drawn (`Card.gap_divides`). Read once a process, and only for a country that lists two gaps or
        more. **Raises LookupError** where a gap's unit is held by no dataset it names."""
        from . import secondlevel

        cache = self.__dict__.setdefault("_gap_units", {})
        if iso3 not in cache:
            cache[iso3] = {gap.key: secondlevel.gap_ground(self.today(), iso3, gap)
                           for gap in secondlevel.gaps_of(iso3)}
        return cache[iso3]

    def claimed_ground(self, card) -> dict:
        """``sibling row -> [lon/lat geometry]``: what each claiming unit of the card's country paints out of its own
        fill (`claimedground.painted`; ruled 2026-11-20 by Jens Nordmark (@nordmarj): ground a country's dataset draws
        inside its units but that it does not hold is grey on its siblings' maps), on a country
        `claimed_ground_countries.tsv` lists, from the country's disputed entry where it holds the unit, else from
        today's store; empty off the list, on a country card, or on a card whose siblings are dissolved."""
        from . import claimedground, disputed
        from .codes import Level, RegionCode

        out: dict = {}
        lists = self.lists
        if (not card.is_country and card.pc.siblings is not None
                and card.iso3 in getattr(lists, "claimed_ground_countries", {})):
            units = claimedground.claiming_units(lists.disputed_units, lambda c: card.iso3 if (
                c in card.pc.own_of) else None).get(card.iso3, [])
            stored = (card.disputed_entry or {}).get("overlays", {})
            for unit in units:
                which, row = card.pc.own_of[unit]
                if which != "siblings":
                    continue
                if unit in stored:
                    overlays = [disputed.Overlay(*o) for o in stored[unit]]
                else:
                    rc = RegionCode(value=unit, level=Level.ADM1, country=card.iso3)
                    worldreads.whole("claimed_ground")
                    overlays = list(self.today().disputed_overlays(rc))
                parts = claimedground.painted(overlays)
                if parts:
                    out.setdefault(int(row), []).extend(parts)
        return out

    def today_inputs(self, code: str) -> dict:
        """The inputs a detail panel drawn from a `BoundaryStore` takes for this card, from this process's
        `BoundaryStore`: for `PANEL_RING_OBSERVER`'s measurement (`src/panelrings.py`) of a panel the engine draws
        from the store's levels, where `panel_ring_change` wants those inputs. Never in a render."""
        if code in self._today_inputs:
            return self._today_inputs[code]
        rc = self._rc[code]
        from . import workers
        from wif_map.render import ContextLayer
        cfg, store = self.cfg, self.today()
        record = store.record(rc)
        eez_geometry = workers.tinted_waters(store, cfg, rc)
        layers = [ContextLayer(frame=gdf, role=role) for gdf, role in store.context(
            rc, eez_borders=cfg.eez_borders, own_zone_tinted=eez_geometry is not None)]
        panel_water = None
        if store.uses_panel_water(rc):
            workers.check_overture_water(store.overture_dir)
            panel_water = store.overture_water
        panel_zoom = None
        zoom_row = store.panel_zoom_for(rc) if hasattr(store, "panel_zoom_for") else None
        if zoom_row is not None:
            coast = reefs = None
            if zoom_row["context"] == "overture":
                workers.check_overture_base(store.overture_dir, "land")
                workers.check_overture_water(store.overture_dir)
                coast, reefs, panel_water = store.overture_coast, store.overture_reefs, store.overture_zoom_water
            frame_point = workers.parse_frame_point(zoom_row.get(workers.PANEL_ZOOM_FRAME_POINT, ""))
            panel_zoom = render.PanelZoom(floor_m=float(zoom_row["floor_km"]) * 1000.0, coast=coast, reefs=reefs,
                                          frame_point=frame_point)
        lakes = workers._lakes(store)
        if store.added_lakes_for(rc):
            workers.check_overture_water(store.overture_dir)
            lakes = store.with_added_lakes(rc, lakes)
        out = {"code": rc, "geometry": store.drawn_geometry(rc, record.geometry), "layers": layers,
               "eez_geometry": eez_geometry, "panel_water": panel_water, "panel_zoom": panel_zoom, "lakes": lakes,
               "ice_shelves": store.ice_shelves() if hasattr(store, "ice_shelves") else None,
               "panel_rings": rc.value in (getattr(store, "panel_ring_cards", None) or {})}
        self._today_inputs[code] = out
        return out

    def render(self, rc, out: Path, svg: Path | None = None, overlay: Path | None = None) -> dict:
        """One card's map (`wif_map.engine.Engine.render_card`) for a `RegionCode`: what `workers.render_one`
        returns - ``width``, ``height``, `FrameInfo`'s fields, the canvases under `workers.CANVASES_KEY`, and
        `signatures` - with its overlay where it is framed on its country (`sharedmaps`)."""
        return self.render_card(Card(self, rc), out, svg, overlay)


# --- one card -----------------------------------------------------------------------------------------------

class Card(_engine.Card):
    """`wif_map.engine.Card` made from a `RegionCode`: the code registered with the engine, so its hooks ask today's
    store with the card's level."""

    def __init__(self, eng: Engine, rc):
        self.rc = rc
        eng._rc[rc.value] = rc
        super().__init__(eng, rc.value, rc.country)
        # Frame a card of a country drawn in parts on its whole country (`decide`): set by `mapparts` to measure it.
        self.on_country = False

    def decide(self, *args, **kwargs) -> dict:
        """`wif_map.engine.Card.decide`, except on a second-level card of a country `second_level_parts.tsv` lists, whose
        map is framed on its part of the country (ruled 2026-12-26 by Jens Nordmark (@nordmarj); `src/mapparts.py`).
        **A question map keeps the whole country** (``tag_regions``, its base and every tile), with the lakes and the
        disputed border lines listed for the country's own map (`mapparts.country_stem`), never those of the card it is
        drawn from, whose own map is closer: the tap card stays as it was. **An other-area card** drawn on a part
        (England's ceremonial counties) asks its tap card on the part too: all its tier lies there
        (`mapparts.tap_map_of`)."""
        part = self.card.get("part_frame")
        if part is None:
            return super().decide(*args, **kwargs)
        from . import mapparts

        stem = mapparts.tap_map_of(self.rc) if self.tag_regions else None
        if stem is not None:
            lists = self.eng.lists
            self.card = {**self.card, "added_lakes": list(lists.added_lakes_for(stem)),
                         "disputed": stem in lists.disputed_cards}
            self.overlays = self.border_lines = None
            if self.card["disputed"]:
                stored = (self.disputed_entry or {}).get("lines")
                self.overlays = []
                self.border_lines = stored if stored is not None else self.eng.disputed_lines().by_class()
        country = self.card["frame"]
        self.card["frame"] = country if stem is not None or self.on_country else part
        try:
            return super().decide(*args, **kwargs)
        finally:
            self.card["frame"] = country

    def _layer_polys(self, layer, view, drop_rows=None, *args, **kwargs):
        """`wif_map.engine.Card._layer_polys`, the rows it leaves out told to the record of what the map reads
        (`src/worldreads.py`)."""
        with worldreads.dropping(layer, drop_rows):
            return super()._layer_polys(layer, view, drop_rows, *args, **kwargs)

    def _pieces_of(self, kind: str, row: int) -> list:
        """`wif_map.engine.Card._pieces_of`, except where it refuses: a world, cut or gap row that holds a replaced
        Natural Earth lake only in part, and stores no share of it. There each such lake is split by the row's own
        outline at full detail, the geometry its stored lake areas were measured on (`store.build_layer`): the row
        takes the lake within it. Ruled 2026-12-24 by Jens Nordmark (@nordmarj), "Split it, in the generator":
        Shuifeng Reservoir replaces Supung Reservoir, 61% in China and 39% in North Korea, on 69 cards that drew one
        of them as context. Every card the renderer draws is drawn as before."""
        try:
            return super()._pieces_of(kind, row)
        except LookupError:
            if kind not in ("world", "cut", "gap"):
                raise
        layer = {"world": self.eng.entries.world.countries, "cut": self.pc.world_cut,
                 "gap": self.sc.gap_parts}[kind]
        if kind == "gap":
            geom = self.sc.gap_full[int(row)]
        else:
            with worldreads.excused():
                geom = self.eng.today().countries().geometry[layer.labels[int(row)]]
            worldreads.note("full", str(layer.labels[int(row)]))
        ground = shapely.make_valid(P.heal(geom)[0])
        replaced, full, out = self.replaced(), self.eng.entries.world.lakes.full, []
        for li, a, ai in layer.lakes[int(row)]:
            if li not in replaced:
                continue
            g = full[li]
            if layer.healed[int(row)] and shapely.bounds(g)[2] < 0:
                g = shapely.affinity.translate(g, xoff=360.0)
            if ai < (1.0 - _engine.LAKE_WHOLE_SLACK) * a:
                g = P.areal(shapely.intersection(ground, shapely.make_valid(g)))
                if g.is_empty:
                    continue
            out.append(g)
        self._pieces[(kind, int(row))] = out
        return out

    def draw(self, plan: dict, out: Path, *args, **kwargs) -> dict:
        """`wif_map.engine.Card.draw`, except on a card `sea_tint_cards.tsv` lists, whose main map draws no sea tint
        (ruled 2026-12-19 by Jens Nordmark (@nordmarj); `src/seatint.py`). The plan is decided as before, so the waters
        still frame the card, and the detail panel and the locator, which tint no sea, are drawn as before. While it draws,
        a map `zone_border_maps.tsv` lists has the borders of the zones no card holds (`zone_polys`), less those this
        plan tints, whose outline the tint draws."""
        if self.card.get("unheld_borders"):
            from . import zoneborders

            tints = not self.region_question and not self.card.get("sea_untinted")
            self._unheld_drop = zoneborders.tinted_rows(self.eng.unheld_zones(), plan["tinted_zones"]) if tints else []
        if self.card.get("sea_untinted"):
            plan = {**plan, "eez": False, "tinted_zones": []}
        return super().draw(plan, out, *args, **kwargs)

    def sea(self, view):
        """`wif_map.engine.Card.sea`, which decides the gaps, on the zones a card holds alone: a border is a line drawn,
        and moves no land (`src/zoneborders.py`)."""
        self._sea_read = True
        try:
            return super().sea(view)
        finally:
            self._sea_read = False

    def zone_polys(self, view):
        """The maritime borders: the zones a card holds (`held_zone_polys`) and, on a map `zone_border_maps.tsv` lists,
        those no card holds (ruled 2026-12-27 by Jens Nordmark (@nordmarj): "Draw all 14"; `src/zoneborders.py`)."""
        import numpy as np

        polys, rows = self.held_zone_polys(view)
        if not self.card.get("unheld_borders") or getattr(self, "_sea_read", False):
            return polys, rows
        drop = np.asarray(getattr(self, "_unheld_drop", []), dtype=np.int64)
        more, _ = self._layer_polys(self.eng.unheld_zones()["layer"], view, drop)
        return np.concatenate([polys, more]), np.concatenate([rows, np.full(len(more), -1, dtype=np.int64)])

    def copied_coasts(self, view):
        """The land whose outline a canvas's sea borders copy: what the sea zones leave out (`src/zonecoast.py`) and, on a
        card `sea_tint_cards.tsv` lists, whose own waters' outline is drawn as a border, its country as the world layer
        draws it: those waters reach in to that outline, behind the zone's baseline (`BoundaryStore.own_waters`)."""
        import numpy as np

        polys = self._layer_polys(self.eng.zone_coast()["layer"], view)[0]
        world = self.eng.entries.world.countries
        if not self.card.get("sea_untinted") or self.iso3 not in world.labels:
            return polys
        others = np.asarray([i for i, label in enumerate(world.labels) if label != self.iso3], dtype=np.int64)
        return np.concatenate([polys, self._layer_polys(world, view, others)[0]])

    def sea_border_lines(self, view, polys, cover) -> list:
        """`wif_map.engine.Card.sea_border_lines` and, on a map `zone_coast_maps.tsv` lists, less the borders that only
        repeat a coast: the outer limits, the borders between zones and the edges round reefs and banks stay."""
        from . import zonecoast

        lines = super().sea_border_lines(view, polys, cover)
        if not self.card.get("zone_coast"):
            return lines
        return zonecoast.off_coast(lines, self.copied_coasts(view), view.mpp, self.all_waters(view))

    def all_waters(self, view):
        """Every zone of the zone file on a canvas (`src/zonecoast.py`): the card's own country's too, which `zone_polys`
        leaves to its tint, and the waters two countries claim, which no layer of the sea draws."""
        return self._layer_polys(self.eng.zone_coast()["waters"], view)[0]

    def held_zone_polys(self, view):
        """`wif_map.engine.Card.zone_polys`: the maritime borders, less the card's own country's zones, whose outline
        its tint draws. On a card `sea_tint_cards.tsv` lists, which has no tint, **that same outline stays, as a
        maritime border like the others**: its country's waters as the tint took them, internal waters and held seas
        with the zone, so no line appears where there was none (a lagoon's, which the zone alone leaves out)."""
        import numpy as np

        polys, rows = super().zone_polys(view)
        if not self.card.get("sea_untinted") or not self.card["eez"] or self.region_question:
            return polys, rows
        own = self.own_waters_polys(view)
        if own is None or not len(own):
            return polys, rows
        return np.concatenate([polys, own]), np.concatenate([rows, np.full(len(own), -1, dtype=np.int64)])

    def land_layers(self, view, detached: bool = False):
        """`wif_map.engine.Card.land_layers`, except on a second-level card (`second_level_units.tsv`): its parent gap
        - its country's ground no unit of its tier holds, the Brussels-Capital Region on Belgium's provinces - is drawn
        as `render.ANON_PARENT`, the detached card's gap, in the foreign land's grey (ruled 2026-12-08 by Jens Nordmark
        (@nordmarj): ground no second-level unit holds is a grey gap on their maps and a miss on their tap card). It is
        kept and backfilled as the gap always is, and stays untagged on the question maps, so a tap there answers no
        card; the siblings are drawn as before. On a card `gap_strip_cards.tsv` lists the strips between two datasets'
        outlines leave that layer for the sibling fill (`strips_filled`), and on a detached one `own_region_cards.tsv`
        lists the siblings are drawn as on any other card (`regions_apart`). On an other-area card that is a dataset's
        units taken as one (`boundaries.TIER_JOINED`) the rest of the country is grey likewise (`rest_apart`), and so is
        the gap where it lies beside grey land (`gap_beside_land`). Every other card's layers are the renderer's
        unchanged."""
        from . import boundaries, secondlevel

        layers = super().land_layers(view, detached and not self.regions_apart(view))
        if self.code in boundaries.TIER_JOINED:
            return [part for layer in layers for part in
                    (self.gap_beside_land(layer) if layer[0] == render.PARENT else self.rest_apart(layer))]
        if not secondlevel.is_unit(self.code):
            return layers
        filled = self.strips_filled(view)
        return [part for layer in layers for part in
                ((layer,) if layer[0] != render.PARENT else self.gap_by_ground(layer) if filled else
                 ((render.ANON_PARENT, *layer[1:]),))]

    def rest_apart(self, layer) -> tuple:
        """A sibling layer with the row that is no card, the rest of the country (`boundaries.joined_frame`), taken out
        of it and drawn under it as `render.ANON_PARENT`, in the foreign land's grey: ground no card of the tier holds,
        and a miss on their tap cards (ruled 2026-12-31 by Jens Nordmark (@nordmarj)). Every other layer unchanged."""
        import numpy as np

        from . import boundaries

        role, polys, rows, keys = layer
        name = self.iso3 + boundaries.UNION_REST_SUFFIX
        if role != render.SIBLINGS or name not in self.pc.siblings.labels:
            return (layer,)
        rest = np.asarray(rows) == list(self.pc.siblings.labels).index(name)
        return tuple((as_role, polys[mine], rows[mine], [key for key, own in zip(keys, mine) if own])
                     for as_role, mine in ((render.ANON_PARENT, rest), (render.SIBLINGS, ~rest)))

    def gap_beside_land(self, layer) -> tuple:
        """The gap of a tier of joined cards as two layers: the parts that touch no land but the cards', in the sibling
        fill as before, then the parts beside the rest of the country or another country, in grey
        (`gapstrips.beside_land`): left cream, they read as one more answer along the grey."""
        import numpy as np

        from . import gapstrips

        _role, polys, rows, keys = layer
        grey = np.isin(rows, list(gapstrips.beside_land(self, rows)))
        return tuple((role, polys[mine], rows[mine], [key for key, own in zip(keys, mine) if own])
                     for role, mine in ((render.PARENT, ~grey), (render.ANON_PARENT, grey)))

    def regions_apart(self, view) -> bool:
        """Whether a detached card draws its country's other regions one by one in the sibling fill here, not dissolved
        into foreign land (`src/ownregions.py`): on a listed card's main map and detail panel, never on its locator."""
        return bool(self.card.get("own_regions")) and view.kind != "locator"

    def panel_inputs(self, detached: bool) -> dict:
        """`wif_map.engine.Card.panel_inputs`: a listed card's own regions as `regions_apart` draws them."""
        return super().panel_inputs(detached and not self.card.get("own_regions"))

    def strips_filled(self, view) -> bool:
        """Whether this canvas draws the strips no unit holds in the sibling fill (`src/gapstrips.py`)."""
        listed = self.card.get("gap_strips")
        return bool(listed) and view.kind != "locator" and ("panel" if view.kind == "detail" else "main") in listed

    def gap_by_ground(self, layer) -> tuple:
        """The tier's gap as two layers: its strips in the sibling fill, then the ground of its own in grey
        (`gapstrips.grey_rows`)."""
        import numpy as np

        from . import gapstrips

        _role, polys, rows, keys = layer
        grey = np.isin(rows, list(gapstrips.grey_rows(self)))
        return tuple((role, polys[mine], rows[mine], [key for key, own in zip(keys, mine) if own])
                     for role, mine in ((render.PARENT, ~grey), (render.ANON_PARENT, grey)))

    def gap_keep(self, view, rows) -> set:
        """What `gap_kept_unlisted` keeps and, on a card `gap_ground_cards.tsv` lists, the parts of the gap its row names:
        the islands and exclaves of a listed first-level card, ground the country's units enclose, and a strip a person
        ruled to be land, which the renderer takes for water (`src/gapground.py`). The main map's parts are kept on its
        question maps and their previews too, the panel's on the panel; the locator is drawn as before. The rims its row
        names, the country's coarser copy of a card's own coast, are left out of all of these."""
        keep = self.gap_kept_unlisted(view, rows)
        named = self.card.get("gap_ground")
        if not named or view.kind == "locator":
            return keep
        which = "panel" if view.kind == "detail" else "main"
        keep = keep | (self._ground_rows(named[which], which) & {int(r) for r in rows})
        return keep - self._ground_rows(named["rim"], "rim") if named["rim"] else keep

    def _ground_rows(self, at, which: str) -> frozenset:
        """The gap's rows holding the points a `gap_ground_cards.tsv` row names. **Refuses** a point no part holds: the
        list no longer matches the ground, and a part would silently go undrawn."""
        from . import gapground, secondlevel

        memo = self.__dict__.setdefault("_ground_rows_of", {})
        if which not in memo:
            found = secondlevel.gap_parts_listed(self.sc.gap_full, at)
            if None in found:
                raise LookupError(f"{self.code}: {gapground.CARDS_FILE} no longer matches {self.iso3}'s gap: no part holds "
                                  f"{at[found.index(None)]} (measure again: python -m src.gapground)")
            memo[which] = frozenset(found)
        return memo[which]

    def gap_kept_unlisted(self, view, rows) -> set:
        """`wif_map.engine.Card.gap_keep`, except on a second-level card (`second_level_units.tsv`): **a part of the
        tier's gap that is a first-level card (`listed_gap_rows`) is kept on every canvas, whatever its width and
        wherever the sea is.** The renderer drops a wide piece of a gap that touches the sea, as a coarser
        coastline's crescent that is really water; a listed gap is ground - Asturias, Cantabria, Murcia and the
        Balearic Islands on Spain's provinces - and is the grey gap the tier's maps show (ruled 2026-12-08 by Jens
        Nordmark (@nordmarj): ground no second-level unit holds is a grey gap on their maps). So is a listed part that
        is no card (`secondlevel.NO_CARD`: the Philippines' independent cities, 16 of them on the coast; ruled
        2026-12-15 by Jens Nordmark (@nordmarj)). Every other part of the gap, and every other card, is decided by the
        renderer as before."""
        from . import secondlevel

        keep = set(super().gap_keep(view, rows))
        if not secondlevel.is_unit(self.code):
            return keep
        listed = self.listed_gap_rows()
        return keep | {int(r) for r in rows if int(r) in listed}

    def paint_claimed_ground(self, ax, view, punched, rows, z):
        """**The renderer's call over the sibling layer as drawn**: `wif_map.engine.Card` calls this once per canvas
        that draws its siblings by role - the main map, whole or as a frame's base (and so a question map and its
        tiles), and the detail panel - straight after the layer's fills and edges, with its polygons as the canvas
        draws them (``punched``, one sibling row each in ``rows``) and the z-order ``z`` between that layer and the
        next. The renderer names it for what it paints there itself, the ground a claiming unit claims and does not
        hold, which is painted first and exactly as before (``super()``).

        On a second-level card (`second_level_units.tsv`) the first-level borders are then drawn heavier (ruled
        2026-12-09 by Jens Nordmark (@nordmarj); `secondlevel.region_border_lines`), in the sibling edge's colour and
        alpha at `secondlevel.REGION_BORDER_LINEWIDTH`, `REGION_BORDER_Z` above the paint: over the tier's own edges,
        under the card's highlight. Every other card draws nothing more here."""
        from . import secondlevel

        super().paint_claimed_ground(ax, view, punched, rows, z)
        if not secondlevel.is_unit(self.code):
            return
        lines = self.region_borders(view, punched, rows)
        if lines:
            draw_lines(ax, lines, self.spec.sibling_edge, secondlevel.REGION_BORDER_LINEWIDTH,
                       render._context_alpha(render.SIBLINGS, self.spec), z + REGION_BORDER_Z)
        ordinary = self.no_card_divides(view)
        if ordinary:
            draw_lines(ax, ordinary, self.spec.sibling_edge, self.spec.sibling_linewidth,
                       render._context_alpha(render.SIBLINGS, self.spec), z + REGION_BORDER_Z)

    def region_borders(self, view, punched, rows) -> list:
        """The first-level borders a second-level card's canvas draws heavier (`secondlevel.region_border_lines`), from
        the sibling layer as drawn: its polygons grouped by their units' first-level card, with the parts of the tier's
        gap on this canvas that are first-level cards (`listed_gap_rows`).

        Where the card's own unit is not in the sibling layer - the whole card and its detail panel, which draw it
        above as the highlight - it joins its group as the card draws it (`target_drawn`, punched by the canvas's
        lakes): the same polygons the frame's base holds in its sibling layer, so base and overlay stay the whole
        card, and a border along the card's own unit runs on under its highlight's edge."""
        import numpy as np

        from . import secondlevel

        units = secondlevel.units()
        code_of = {row: code for code, (which, row) in self.pc.own_of.items() if which == "siblings"}
        groups: dict = {}
        for geom, row in zip(punched, rows):
            code = code_of.get(int(row))
            if code in units:
                groups.setdefault(units[code].parent, []).append(geom)
        which, _row = self.card["own_row"]
        if which == "siblings" and not self._as_sibling:
            own = self.target_drawn(view)
            own = self.punch(own, np.zeros(len(own), dtype=np.int64), self.water(view)["band"])
            groups.setdefault(units[self.code].parent, []).extend(own)
        listed = self.card_gap_rows()
        gaps = []
        if listed:
            polys, gap_rows = self.gap_polys(view)
            gaps = [geom for geom, row in zip(polys, gap_rows) if int(row) in listed]
        return secondlevel.region_border_lines(groups, gaps, secondlevel.REGION_BORDER_TOLERANCE_PX * view.mpp,
                                               secondlevel.REGION_BORDER_MIN_PX * view.mpp) + self.gap_divides(view)

    def gap_divides(self, view) -> list:
        """The borders between two of the tier's listed gaps that touch, on this canvas (`secondlevel.gap_divide_lines`,
        ruled 2026-12-11 by Jens Nordmark (@nordmarj)): Asturias from Cantabria, Navarre from La Rioja, which the
        tier's gap holds as one part each. From the gaps' own dataset units, the tier's dataset, projected as the
        canvas is; none, and nothing read, for a country that lists fewer than two gaps."""
        import shapely

        from . import secondlevel

        listed = secondlevel.gaps_of(self.iso3)
        if len(listed) < 2:
            return []
        cards = [gap.key for gap in listed if gap.is_card]
        if not cards:
            return []
        return self._divides_once("cards", view, cards, [gap.key for gap in listed if not gap.is_card])

    def no_card_divides(self, view) -> list:
        """The borders between two listed gaps that are no card and touch (Cebu City and Mandaue), on this canvas,
        drawn at the tier's own weight (ruled 2026-12-15 by Jens Nordmark (@nordmarj): "Grey, ordinary border";
        `secondlevel.gap_divide_lines`); none, and nothing read, for a country that lists fewer than two."""
        from . import secondlevel

        others = [gap.key for gap in secondlevel.gaps_of(self.iso3) if not gap.is_card]
        if len(others) < 2:
            return []
        return self._divides_once("no card", view, others)

    def _divides_once(self, which: str, view, keys: list, other: tuple | list = ()) -> list:
        """`secondlevel.gap_divide_lines` between the listed gaps ``keys``, beside ``other``, on this canvas. The lines
        depend on the country's gaps, the canvas's projection and its scale and on nothing of the card, so the cards of
        one frame, whose main maps share both, find them once: the last `GAP_DIVIDES_KEPT` canvases' lines are kept on
        the engine (two minutes a card for Germany's 15 states)."""
        from collections import OrderedDict

        from . import secondlevel

        kept = self.eng.__dict__.setdefault("_gap_divides", OrderedDict())
        canvas = (which, self.iso3, str(view.crs), float(view.mpp))
        if canvas not in kept:
            projected = self._gap_units_projected(view)
            kept[canvas] = secondlevel.gap_divide_lines(
                {key: projected[key] for key in keys},
                secondlevel.REGION_BORDER_TOLERANCE_PX * view.mpp, secondlevel.REGION_BORDER_MIN_PX * view.mpp,
                secondlevel.GAP_DIVIDE_SIMPLIFY_PX * view.mpp, other=[projected[key] for key in other])
            while len(kept) > GAP_DIVIDES_KEPT:
                kept.popitem(last=False)
        kept.move_to_end(canvas)
        return list(kept[canvas])

    def _gap_units_projected(self, view) -> dict:
        """The listed gaps' ground (`Engine.gap_units`) projected as the canvas is, by key. Ground that is no card is
        first cut to the tier's gap as it is drawn (`gap_full`): its dataset may draw it out into the sea (an Overture
        locality), and only the gap's ground is grey on the map. The ground in longitude and latitude is cut once per
        country and engine, and projected once per canvas: `gap_divides` and `no_card_divides` both read it."""
        for seen, projected in getattr(self, "_gap_units_by_view", []):
            if seen is view:
                return projected
        keys, lonlat = self._gap_units_lonlat()
        projected = P.project_geoms(lonlat, view.crs)
        projected = {key: shapely.make_valid(geom) for key, geom in zip(keys, projected)}
        self._gap_units_by_view = [*getattr(self, "_gap_units_by_view", []), (view, projected)]
        return projected

    def _gap_units_lonlat(self) -> tuple:
        """The listed gaps' keys, sorted, and their ground in longitude and latitude, healed, as `_gap_units_projected`
        projects it; kept on the engine by country, since it is the same for every card of the country."""
        from . import secondlevel

        cache = self.eng.__dict__.setdefault("_gap_units_lonlat", {})
        if self.iso3 not in cache:
            units = self.eng.gap_units(self.iso3)
            keys = sorted(units)
            no_card = {gap.key for gap in secondlevel.gaps_of(self.iso3) if not gap.is_card}
            ground = None
            if no_card:
                ground = shapely.make_valid(shapely.union_all(list(self.sc.gap_full)))
            lonlat = [shapely.make_valid(units[key]).intersection(ground) if key in no_card else units[key]
                      for key in keys]
            cache[self.iso3] = (keys, [P.heal(geom)[0] for geom in lonlat])
        return cache[self.iso3]

    def listed_gap_rows(self) -> frozenset:
        """The rows of the tier's gap that are listed - first-level cards, and ground that is no card
        (`secondlevel.NO_CARD`; `card_gap_rows` tells the cards'): the parts holding a point `second_level_gaps.tsv`
        lists for the card's country (`secondlevel.gap_parts_listed`), found on the gap at full detail, so no canvas's
        simplification decides it; none, and no ground read, for a country the table lists no gap of. Ground that is no
        card may fall in several parts: every part whose representative point it covers is listed too
        (`secondlevel.gap_parts_within`, its ground from `Engine.gap_units`). **Refuses** a
        listed point that no part of the gap holds: the table no longer matches the tier's ground, and its border would
        silently go undrawn."""
        from . import secondlevel

        if getattr(self, "_listed_gap_rows", None) is None:
            listed = secondlevel.gaps_of(self.iso3)
            found = secondlevel.gap_parts_listed(self.sc.gap_full, [gap.point for gap in listed]) if listed else []
            lost = [gap.key for gap, part in zip(listed, found) if part is None]
            if lost:
                raise LookupError(f"{self.code}: {secondlevel.GAPS_TABLE} no longer matches {self.iso3}'s second "
                                  f"level: no part of its gap holds the point of {', '.join(lost)} (measure the "
                                  f"tier again: python -m src.secondlevel --measure {self.iso3})")
            within = set()
            if any(not gap.is_card for gap in listed):
                units = self.eng.gap_units(self.iso3)
                for gap in listed:
                    if not gap.is_card:
                        within |= secondlevel.gap_parts_within(self.sc.gap_full, shapely.make_valid(units[gap.key]))
            self._card_gap_rows = frozenset(part for gap, part in zip(listed, found) if gap.is_card)
            self._listed_gap_rows = frozenset(found) | frozenset(within - self._card_gap_rows)
        return self._listed_gap_rows

    def card_gap_rows(self) -> frozenset:
        """The rows of the tier's gap that are first-level cards, whose edge is heavy (`region_borders`): the parts
        `listed_gap_rows` finds for a card's row. A part that holds only ground that is no card (`secondlevel.NO_CARD`)
        is kept as a card's is, with the ordinary edge (ruled 2026-12-15 by Jens Nordmark (@nordmarj)); a part that
        holds both a card's point and such ground is the card's."""
        from . import secondlevel

        listed = self.listed_gap_rows()
        if getattr(self, "_card_gap_rows", None) is None:
            gaps = secondlevel.gaps_of(self.iso3) if listed else []
            cards = [gap for gap in gaps if gap.is_card]
            self._card_gap_rows = listed if len(cards) == len(gaps) else frozenset(
                part for part in secondlevel.gap_parts_listed(self.sc.gap_full, [gap.point for gap in cards])
                if part is not None)
        return self._card_gap_rows


# --- one per process ----------------------------------------------------------------------------------------

_ENGINES: dict = {}


def engine_for(cfg) -> Engine:
    """The process's engine for this run config (keyed as `workers.store_for` keys its store)."""
    from . import workers

    key = (workers._store_key(cfg), str(P.store_dir(cfg)))
    if key not in _ENGINES:
        _ENGINES[key] = Engine(cfg)
    return _ENGINES[key]
