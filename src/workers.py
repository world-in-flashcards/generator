"""Rendering one region, in this process or another.

Rendering is the slow step and each region is independent of every other, so a deck of
any size is a fan-out. The awkward parts are all about keeping the result identical to
the sequential one:

* Workers never download. Validation has already touched every code in the parent, so
  every dataset is on disk before a worker starts; a worker that tried to fetch would
  race its siblings over the same partial file. They are built with downloads disabled,
  so a missing file is an error rather than a race.
* Results are collected into a dict and read back in input order, so the manifest and the
  deck do not depend on which worker finished first.
* Each process loads the prepared store's entries once and keeps them (`src/engine.py`),
  which is why the pool is worth having at all.
* A country's jobs go to one process as a batch. Every subdivision card of a
  country is drawn from the same store entries, which the process's engine keeps for the
  next card of the batch. Spread across ten processes, each would load them again.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

from .boundaries import (ANTARCTIC_SECTORS, ANTARCTICA, CLAIMANT_UNITS, BoundaryStore, added_lakes_path,
                         panel_water_path, subdivision_water_path)
# The mirror checks and the frame point a wrapped panel reads, as `src/engine.py` and `src/prepared.py` call them.
from .boundaries import (PANEL_ZOOM_FRAME_POINT, check_overture_base, check_overture_water,  # noqa: F401
                         parse_frame_point)
from .codes import Level, RegionCode
from .config import RunConfig
from wif_map.render import boxes_and_shapes_meet, frames_whole_within, is_overseas, overseas_frame, primary_frame


@dataclass(frozen=True)
class RenderJob:
    """Everything a worker needs, and nothing it cannot pickle."""

    code: str
    level: int
    country: str
    out_path: str
    config: RunConfig

    @property
    def region(self) -> RegionCode:
        return RegionCode(value=self.code, level=Level(self.level), country=self.country)


# One store per process, keyed by the datasets it reads. Building it is the expensive
# part of a worker's life; a render is cheap by comparison.
_STORES: dict[tuple[str, str], BoundaryStore] = {}


def _store_key(config: RunConfig) -> tuple:
    """What `store_for` keys a process's store on: the datasets and tables it reads."""
    return (
        str(config.data_dir),
        str(config.eez_path or ""),
        config.subdivision_default,
        tuple(sorted(config.subdivision_sources.items())),
        tuple(sorted(config.gadm_adm1_stale)),
        tuple(sorted(config.no_subdivisions)),
        str(panel_water_path(config)),
        str(subdivision_water_path(config)),
        str(added_lakes_path(config)),
        # The defunct table beside the notes file: which dataset still draws each listed unit.
        str(getattr(config, "notes_file", "") or ""),
        # Which dataset draws each country card's own outline.
        getattr(config, "level0", None).pairs() if getattr(config, "level0", None) is not None else (),
    )


def store_for(config: RunConfig) -> BoundaryStore:
    key = _store_key(config)
    if key not in _STORES:
        # No downloading here - see the module docstring: parents fetch, workers read.
        _STORES[key] = BoundaryStore.from_config(config, allow_download=False)
    return _STORES[key]


def eez_for(store: BoundaryStore, config: RunConfig, code: RegionCode):
    """Whether to draw this region's waters, and which.

    ``auto`` is the interesting case: waters are drawn only where the land is too small
    to build a card from, which is measured, not listed.

    A subdivision gets its **parent's whole** waters, not a share of them, and only where
    the parent is mostly sea - the same land threshold, applied to the country. That says
    "a part of this island nation" without claiming any particular water belongs to the
    part, which is what makes it safe: Tuvalu's atolls are unreadable on an empty ocean,
    and every card of the nation is then framed alike with a different atoll highlighted.

    Splitting the waters *between* subdivisions is not done: it would reach only seven
    territories, and attributing a zone to one subdivision is exactly the claim this does
    not make.
    """
    if config.eez_path is None or config.eez_mode == "never":
        return None
    if not code.is_country:
        if not _parent_is_mostly_sea(store, config, code):
            return None
        return store.own_waters(code.country)
    # The zone and the internal waters it encloses: tinted as one.
    geometry = store.own_waters(code.country)
    if geometry is None or geometry.is_empty:
        return None
    if config.eez_mode == "always":
        return geometry
    return geometry if store.land_area_km2(code) < config.eez_max_land_km2 else None


# **The mostly-sea test needs the sea at least the land** (ruled 2026-11-20 by Jens Nordmark (@nordmarj)): a
# country under the land threshold whose own waters (`BoundaryStore.own_waters`, what a
# card tints) are smaller than its land is not mostly sea, and its subdivisions draw no sea. Palestine's sea is 0.18x
# its land, and without the guard every one of its 18 subdivision cards tints Gaza's sea, the West Bank's too.
# **The bar is half the land** (ruled 2026-11-20 by Jens Nordmark (@nordmarj), `SEA_LAND_MIN_RATIO`): a bar at the
# land itself would also take Singapore's tint (0.93x), which the rule is not meant to touch; Palestine (0.18x) is still
# below it, and no other country under the land threshold lies between.
# Measured in the projection `land_area_km2` measures in. Only the subdivision cards of a country the guard turns off
# carry `SEA_LAND_ALGORITHM_VERSION` in their key (`prepared.own_card_parts`); bump it when the test changes.
SEA_LAND_ALGORITHM_VERSION = 2
SEA_LAND_MIN_RATIO = 0.5


def sea_below_land(store: BoundaryStore, iso3: str) -> bool:
    """Whether a country's own waters are under `SEA_LAND_MIN_RATIO` of its land: the guard `_parent_is_mostly_sea` adds. False where
    the country has no waters (nothing to tint either way). Cached on the store, per country."""
    memo = store.__dict__.setdefault("_sea_below_land", {})
    if iso3 not in memo:
        import geopandas as gpd

        from .boundaries import EQUAL_AREA

        parent = RegionCode(value=iso3, level=Level.COUNTRY, country=iso3)
        waters = store.own_waters(iso3)
        if waters is None or waters.is_empty:
            memo[iso3] = False
        else:
            sea = float(gpd.GeoSeries([waters], crs="EPSG:4326").to_crs(EQUAL_AREA).area.iloc[0]) / 1e6
            memo[iso3] = sea < SEA_LAND_MIN_RATIO * store.land_area_km2(parent)
    return memo[iso3]


def _parent_is_mostly_sea(store: BoundaryStore, config: RunConfig, code: RegionCode) -> bool:
    """Whether a subdivision is drawn over its country's waters: the country's land is under the
    threshold (`eez_for`) and its own waters are at least half its land (`sea_below_land`, ruled 2026-11-20).
    Whether the country has a zone at all is left to `own_waters`."""
    if config.eez_path is None or config.eez_mode == "never":
        return False
    parent = RegionCode(value=code.country, level=Level.COUNTRY, country=code.country)
    try:
        if store.land_area_km2(parent) >= config.eez_max_land_km2:
            return False
        return not sea_below_land(store, code.country)
    except (LookupError, FileNotFoundError, RuntimeError):
        return False


def sea_test_turns_off(store: BoundaryStore, config: RunConfig, code: RegionCode) -> bool:
    """Whether the sea-at-least-land guard is what keeps this subdivision card's sea untinted: what keys the guard
    (`prepared.own_card_parts`). False for a country card and wherever the land test alone decides."""
    if code.is_country or config.eez_path is None or config.eez_mode == "never":
        return False
    memo = store.__dict__.setdefault("_sea_test_turns_off", {})
    key = (code.country, config.eez_max_land_km2)
    if key not in memo:
        parent = RegionCode(value=code.country, level=Level.COUNTRY, country=code.country)
        try:
            memo[key] = (store.land_area_km2(parent) < config.eez_max_land_km2
                         and sea_below_land(store, code.country))
        except (LookupError, FileNotFoundError, RuntimeError):
            memo[key] = False
    return memo[key]


def archipelago_tint(config, code: RegionCode) -> bool:
    """Whether this subdivision card tints its country's waters by the archipelago rule (ruled 2026-11-20 by Jens
    Nordmark (@nordmarj); `src/archipelagosea.py`): its country is listed in `archipelago_sea_countries.tsv`. The tint
    only - the card is framed as `eez_for` frames it, so no canvas moves. False for a country card, which tints its
    waters already, and wherever no zone is drawn."""
    if code.is_country or getattr(config, "eez_path", None) is None or getattr(config, "eez_mode", "never") == "never":
        return False
    from . import archipelagosea

    return code.country in archipelagosea.countries(config)


def tinted_waters(store: BoundaryStore, config: RunConfig, code: RegionCode):
    """The waters a card tints: `eez_for`'s, else its country's own waters by the archipelago rule
    (`archipelago_tint`). Framing reads `eez_for` alone."""
    eez = eez_for(store, config, code)
    if eez is not None or not archipelago_tint(config, code):
        return eez
    waters = store.own_waters(code.country)
    return None if waters is None or waters.is_empty else waters


def frame_may_miss_region(store: BoundaryStore, config: RunConfig, code: RegionCode,
                          cache: dict | None = None) -> bool:
    """Whether this card may take `engine.Card.decide`'s off-canvas fallback (``may_detach``).

    A subdivision card is framed on its country's primary frame, and `choose_frame` detaches it
    when that frame misses what is drawn. **Where waters frame the card, what is drawn is the
    country's whole zone**, which the primary frame always touches, so the test cannot fire: Saba
    and Sint Eustatius would be framed on Bonaire, Rodrigues and Agaléga on Mauritius, Crozet on
    Kerguelen, each card showing none of its own region. So a card may fall back when its
    waters frame it and its country's primary frame misses its own land - and the render then
    falls back only where no part of that land is on the canvas. Measured 2026-09-27: 34 cards
    are such, and eight of them are off their canvas.

    It is also what keys the fallback (`datastamp`), so the cards that can take it re-render
    when it changes and no other card does. ``cache`` holds the per-country parts (the zone's
    presence, the primary frame) across calls, for the stamp's pass over every card.
    """
    spec = config.spec
    if code.is_country or not spec.frame_on_parent or not spec.frame_primary_cluster:
        return False
    cache = {} if cache is None else cache
    # `eez_for`'s own test less the zone's presence, which is the costly half (`own_waters`, 24 s
    # over the world): a country with no zone draws the card on its land, where `choose_frame`
    # already detaches it, so taking it here as well changes no picture.
    country = ("zone", code.country)
    if country not in cache:
        cache[country] = _parent_is_mostly_sea(store, config, code)
    if not cache[country]:
        return False
    if store.parent_code(code) is None:
        return False
    # A claimant card's parent frame is its claimant's ground with its claimant units, a claiming
    # unit's its state's claimed ground: cached apart (`_parent_frame`).
    frame = _parent_frame(store, config, code, cache)
    if frame is None or store.land_area_km2(code) >= config.eez_max_land_km2:
        return False
    land = store.drawn_geometry(code, store.record(code).geometry)
    return not frame.intersects(land)


def frame_span_moves(store: BoundaryStore, config: RunConfig, code: RegionCode,
                     cache: dict | None = None) -> bool:
    """Whether `render.FRAME_WHOLE_SPAN_KM` decides this card's frame.

    The span rule frames a region on all its significant parts where they lie within the span,
    and `choose_frame` applies it only where a card is framed on its own region: a country card
    (on its land, or on its zone where the zone frames it), and a subdivision framed on itself -
    detached from its parent's frame, or able to take the off-canvas fallback
    (`frame_may_miss_region`). So a card is named where the rule fires on what it can be framed
    on (`render.frames_whole_within`, the test `primary_frame` makes) and the card can be framed
    on it. **It is what keys the rule** (`datastamp.frame_span_component`): these cards
    re-render when it changes and no other card does. Measured 2026-10-06 over the 4,144 maps:
    seven cards.

    The own-region test comes first, as it settles nearly every card: a region of one part, or
    whose parts form one cluster, is never named. ``cache`` holds the per-country parts (the
    parent's primary frame) across calls, for the stamp's pass over every card.
    """
    spec = config.spec
    if not spec.frame_primary_cluster:
        return False
    cache = {} if cache is None else cache
    land = store.drawn_geometry(code, store.record(code).geometry)
    frame = frame_geometry_for(store, config, code)
    if frame is not None and not frames_whole_within(land, spec):
        return False  # framed on its parent, and the rule does not fire on its own land either

    def drawn():
        # `engine.Card.decide`'s ``drawn``: the waters where they frame the card, else the land.
        if store.land_area_km2(code) >= config.eez_max_land_km2:
            return land
        eez = eez_for(store, config, code)
        return land if eez is None else eez

    if frame is None:
        return frames_whole_within(drawn(), spec)
    # Framed on its own land only where it lies overseas from the frame it would share
    # (`choose_frame`) or the off-canvas fallback may take it. The parent's frame is the one
    # `frame_may_miss_region` caches under the same key.
    return _tests(store, config, code, cache)[1] or frame_may_miss_region(store, config, code, cache)


def _tests(store: BoundaryStore, config: RunConfig, code: RegionCode, cache: dict) -> tuple[bool, bool]:
    """For a card framed on a frame it shares (`_parent_frame`): whether that frame misses what the card
    draws - the detached test - and whether the card lies overseas from it (`render.is_overseas`).
    Cached per card, as the stamp, the span rule and the build's report all ask."""
    key = ("overseas", code.value)
    if key not in cache:
        frame = _parent_frame(store, config, code, cache)
        # The overseas distance is measured to the grounded frame (`render.overseas_frame`, ruled
        # 2026-10-13 by Jens Nordmark (@nordmarj): framing counts grounded land), which is the frame itself
        # wherever no ice shelf meets it; the detached test keeps the frame the canvas is framed on.
        measured = _overseas_frame(store, config, code, cache)
        land = store.drawn_geometry(code, store.record(code).geometry)
        drawn = _drawn(store, config, code, land, cache)
        largest = ("largest", id(measured))  # the frame is the cached object, so its id holds
        if largest not in cache:
            cache[largest] = max(getattr(measured, "geoms", [measured]), key=lambda part: part.area)
        if cache[largest].intersects(drawn):
            cache[key] = (False, False)     # on the mainland: neither test can detach it
        else:
            cache[key] = (not frame.intersects(drawn), is_overseas(drawn, measured))
    return cache[key]


def _overseas_frame(store: BoundaryStore, config: RunConfig, code: RegionCode, cache: dict):
    """The frame `_parent_frame` caches, on its grounded land where Antarctica's ice shelves meet it
    (`render.overseas_frame`): what `choose_frame` measures the overseas distance to. Cached beside it."""
    frame = _parent_frame(store, config, code, cache)
    key = ("grounded", id(frame))           # the frame is the cached object, so its id holds
    if key not in cache:
        shelves = store.ice_shelves() if hasattr(store, "ice_shelves") else None
        cache[key] = frame
        if shelves is not None and not shelves.is_empty and boxes_and_shapes_meet(frame, shelves):
            cache[key] = overseas_frame(frame_geometry_for(store, config, code), config.spec, shelves, frame)
    return cache[key]


def _parent_frame(store: BoundaryStore, config: RunConfig, code: RegionCode, cache: dict):
    """The primary frame of what a card is framed on when that is not its own region
    (`frame_geometry_for`): `choose_frame`'s candidate, which every card sharing it shares. Cached
    per parent and per kind of ground - a claimant card's (`claimant_ground`), a claiming unit's
    (`claimed_ground`) and the country's outline are three frames. None where there is none."""
    parent = None if code.is_country else store.parent_code(code)
    key = (("frame", _ground_kind(store, code), parent.value) if parent is not None
           else ("frame", "claim", code.value))
    if key not in cache:
        geometry = frame_geometry_for(store, config, code)
        cache[key] = None if geometry is None else primary_frame(geometry, config.spec)
    return cache[key]


def _ground_kind(store: BoundaryStore, code: RegionCode) -> str:
    """Which of a country's frames a subdivision card shares: its claimant's ground, its state's
    claimed ground, or the country's outline (`BoundaryStore.parent_geometry`)."""
    if code.value in CLAIMANT_UNITS:
        return "claimant"
    claimed = getattr(store, "frames_on_claimed_ground", None)
    return "claimed" if claimed is not None and claimed(code) else ""


def _drawn(store: BoundaryStore, config: RunConfig, code: RegionCode, land, cache: dict):
    """`engine.Card.decide`'s ``drawn``: the waters where they frame the card (`eez_for`; a subdivision's
    are its parent's), else its land. A subdivision's country half of the test is cached, as
    `frame_may_miss_region` caches it."""
    if not code.is_country:
        country = ("zone", code.country)
        if country not in cache:
            cache[country] = _parent_is_mostly_sea(store, config, code)
        if not cache[country]:
            return land
    if config.eez_path is None or store.land_area_km2(code) >= config.eez_max_land_km2:
        return land
    eez = eez_for(store, config, code)
    return land if eez is None else eez


def framing_moves(store: BoundaryStore, config: RunConfig, code: RegionCode,
                  cache: dict | None = None) -> bool:
    """Whether the framing rules decide this card's frame - **what keys them** (`datastamp.framing_component`).

    Two rules. **The overseas test** (`render.is_overseas`): a subdivision card is framed on itself
    where it lies more than `render.OVERSEAS_MIN_KM` from its parent's mainland, not wherever its
    parent's primary frame misses it, a test that turns on the parent's size. A card
    is named where the two disagree - Prince Edward Island and Pemba, which the frame missed and which
    lie within reach (and a card the frame misses is framed on the frame with itself,
    `render.near_frame`), or an island the frame touched that lies beyond it. **The claimed ground**
    (`BoundaryStore.claimed_ground`): a claiming unit of a recognised state is framed on its state's
    outline with the ground its claiming units claim; named where that frame is not the outline's.
    Every other card keeps the frame, and the key, it had. An Antarctic claim, framed on the
    continent (`claim_frame`), takes the overseas test too. ``cache`` holds the per-country frames
    across calls, for the stamp's pass over every card."""
    spec = config.spec
    if not spec.frame_primary_cluster:
        return False
    cache = {} if cache is None else cache
    frame = _parent_frame(store, config, code, cache)
    if frame is None:
        return False
    if _claimed_frame_differs(store, config, code, cache):
        return True
    misses, overseas = _tests(store, config, code, cache)
    return misses != overseas


def _claimed_frame_differs(store: BoundaryStore, config: RunConfig, code: RegionCode, cache: dict) -> bool:
    """Whether a claiming unit's frame, on its state's claimed ground (`claimed_ground`), is not the
    frame its state's outline alone gives (`primary_frame` of each) - where the claimed areas lie
    beyond the cluster rule's reach of the mainland the frames are one, and the card is framed and
    keyed as before."""
    if code.is_country or _ground_kind(store, code) != "claimed":
        return False
    frame = _parent_frame(store, config, code, cache)
    outline = ("outline", code.country)
    if outline not in cache:
        geometry = store.country_geometry(code.country)
        cache[outline] = None if geometry is None else primary_frame(geometry, config.spec)
    return frame is not None and (cache[outline] is None or not cache[outline].equals(frame))


def frame_detaches(store: BoundaryStore, config: RunConfig, code: RegionCode,
                   cache: dict | None = None) -> bool:
    """Whether `choose_frame` frames this subdivision card on itself, its parent anonymised: it lies
    overseas from the frame it would share (`render.is_overseas`). The off-canvas fallback, decided
    only on the canvas, is `frame_may_miss_region`'s."""
    if not config.spec.frame_primary_cluster:
        return False
    cache = {} if cache is None else cache
    frame = _parent_frame(store, config, code, cache)
    if frame is None:
        return False
    return _tests(store, config, code, cache)[1]


# What `framing_case` calls a first-level card, in the order the build reports them.
FRAMING_PARENT = "parent"               # framed on its parent, its siblings drawn
FRAMING_CLAIMED = "claimed-ground"      # framed on its state's claimed ground (`claimed_ground`)
FRAMING_OVERSEAS = "overseas"           # framed on itself, its parent anonymised: no sibling fill
FRAMING_NOT_DRAWN = "not-drawn"         # framed on itself, on ground the map draws as another country's
FRAMING_MAY_LEAVE = "may-leave-canvas"  # the off-canvas fallback may frame it on itself
FRAMING_CASES = (FRAMING_PARENT, FRAMING_CLAIMED, FRAMING_OVERSEAS, FRAMING_NOT_DRAWN, FRAMING_MAY_LEAVE)
# A card with at least this share of its land inside another country's outline sits on ground its
# parent's outline does not draw: Natural Earth follows who holds it (Somaliland, Crimea, northern
# Cyprus). Not an atoll the outline leaves out at 1:10m, whose ground is drawn as nobody's.
FOREIGN_GROUND_MIN_SHARE = 0.5


def framing_case(store: BoundaryStore, config: RunConfig, code: RegionCode,
                 cache: dict | None = None) -> str | None:
    """Which way a first-level card is framed, for the build's report (a guard on the framing rules); None for any
    other card. A card with no sibling fill is `overseas` (genuinely detached), `not-drawn` (detached,
    and on ground the map draws as another country's - a case no rule frames, for a person to look
    at) or `may-leave-canvas` (the off-canvas fallback may take it); a claiming unit whose frame its
    state's claimed ground widens is `claimed-ground`, framed with its siblings. Asked of the store's
    geometry, never of a render, so it costs the build no drawing."""
    if code.level is not Level.ADM1 or frame_geometry_for(store, config, code) is None:
        return None
    cache = {} if cache is None else cache
    if frame_detaches(store, config, code, cache):
        return (FRAMING_NOT_DRAWN if foreign_share(store, code) >= FOREIGN_GROUND_MIN_SHARE
                else FRAMING_OVERSEAS)
    if frame_may_miss_region(store, config, code, cache):
        return FRAMING_MAY_LEAVE
    if _claimed_frame_differs(store, config, code, cache):
        return FRAMING_CLAIMED
    return FRAMING_PARENT


def foreign_share(store: BoundaryStore, code: RegionCode) -> float:
    """The share of a card's land the world layer draws inside another country's outline, on lon/lat
    areas: the measure of "its parent's outline does not draw its ground"."""
    from shapely import make_valid, union_all

    land = make_valid(store.drawn_geometry(code, store.record(code).geometry))
    if land.area <= 0:
        return 0.0
    world = store.countries()
    iso3 = world["iso3"] if "iso3" in world.columns else world.index.to_series(index=world.index)
    others = world[(iso3 != code.country) & world.geometry.intersects(land)]
    if "also_own" in others.columns:
        # A unit drawn twice (`NE_ALSO_OWN_UNITS`) is already inside its sovereign's polygon.
        others = others[~others["also_own"].astype(bool)]
    if others.empty:
        return 0.0
    covered = make_valid(union_all([make_valid(g) for g in others.geometry])).intersection(land)
    return float(covered.area / land.area)


def frame_geometry_for(store: BoundaryStore, config: RunConfig, code: RegionCode):
    """What a card is framed on when that is not its own region (`engine.Card.decide`'s
    ``frame_geometry``), or None."""
    if config.spec.frame_on_parent and not code.is_country:
        # The immediate parent, not the country: a French commune framed on France is a
        # speck, framed on its department it is a shape.
        return store.parent_geometry(code)
    if code.value in ANTARCTIC_SECTORS:
        # An Antarctic claim is a share of the continent's land (2026-10-03), as is the unclaimed
        # land (2026-10-04): framed on the continent, as a subdivision is on its country, so the
        # card is the polar view in which a sector reads as a sector. Framed on itself it would be a
        # wedge of ice with nothing to place it - Adelie Land a sliver on a 3000 km canvas of East Antarctica.
        return claim_frame(store)
    return None


def claim_frame(store: BoundaryStore):
    """What an Antarctic claim's card, or the unclaimed land's, is framed on: Antarctica as its own
    card draws it."""
    return store.country_geometry(ANTARCTICA)


def _lakes(store):
    """Inland water, or nothing if the layer is unavailable - a card without lakes is
    worse than one with them, but far better than a run that dies for want of them."""
    try:
        return store.lakes()
    except (FileNotFoundError, RuntimeError, OSError):
        return None


def render_one(job: RenderJob) -> tuple[str, dict]:
    """Render a single region. The unit of work a pool hands out.

    Drawn by the prepared-store engine (`src/engine.py`, one per process) from the store built for the run
    (`prepared.ensure`); the stats are ``width``, ``height``, `FrameInfo`'s fields and the canvases under
    `CANVASES_KEY`. **A run without the maritime zones is refused** (`prepared.applies`: no `--eez`, or the zone
    borders off): the engine is built on them, and it draws every map (ruled 2026-11-02 by Jens Nordmark
    (@nordmarj): "port the 34 to the engine"). What the map read of the other countries is under
    `worldreads.READS_KEY`."""
    from . import media, prepared

    if not prepared.applies(job.config):
        raise RuntimeError(NO_ZONES)
    out = Path(job.out_path)
    if out.suffix == ".svg":
        # `[output] map_format = "svg"`: the whole map, and a card framed on its country its overlay from the same
        # plan (`src/sharedmaps.py`); a card that is not removes an older overlay.
        overlay = out.with_name(media.overlay_basename(job.code))
        return job.code, _recorded(job, out, overlay=overlay)
    # The map's SVG beside it (`[output] svg_maps`), from the same figure; without it an older SVG goes, so a
    # twin on disk is always the PNG's own render.
    svg = out.with_name(media.svg_twin(out.name))
    if not job.config.svg_maps:
        svg.unlink(missing_ok=True)
    return job.code, _recorded(job, out, svg=svg if job.config.svg_maps else None)


def _recorded(job: RenderJob, out: Path, **kwargs) -> dict:
    """`engine.Engine.render`'s stats and, under `worldreads.READS_KEY`, what the map read of the other countries."""
    from . import engine, worldreads

    eng = engine.engine_for(job.config)
    with worldreads.recording() as ledger:
        stats = eng.render(job.region, out, **kwargs)
    return {**stats, worldreads.READS_KEY: ledger.as_stats()}


# What a render without the zones is told (`render_one`, `geo-deck`).
NO_ZONES = ("maps are drawn on the maritime zones: pass --eez data/boundaries/World_EEZ_v12_20231025_LR.zip "
            "(and keep [eez] borders = true); a render without them is refused since render_region was retired "
            "(2026-11-02)")


# The key under which `render_one`'s stats carry the card's canvases (`engine.Card.decide`'s ``canvases``): the
# engine's (`wif_map.engine`).
from wif_map.engine import CANVASES_KEY  # noqa: E402, F401


def render_batch(jobs: list[RenderJob]) -> list[tuple[str, dict]]:
    """Render several jobs back to back in this process, in the order given.

    The unit of work the pool hands out: one country, or a slice of one, so its cards
    share the country's store entries, which the process's engine keeps while the batch is drawn,
    rather than each loading them again.
    """
    return [render_one(job) for job in jobs]


def plan_batches(jobs: list[RenderJob], workers: int) -> list[list[int]]:
    """Indices into ``jobs``, grouped one country to a batch, largest batch first.

    A country is split only where one batch would be the tail: when it holds more than a
    worker's fair share of the jobs, ``ceil(len(jobs) / workers)``, it is cut into that
    many-sized consecutive slices. In a world run the fair share is about 400 jobs and no
    country comes near it (Russia has 84), so every country is one batch; in a run of a
    few big countries it spreads each over the workers that would otherwise stand idle.

    Largest first, so a long batch is not started last; ties keep the order in which the
    countries first appear. Within a batch the jobs keep their input order. Which process
    renders a job never changes its pixels, so this decides only how long the run takes.
    """
    if not jobs:
        return []
    fair = max(1, math.ceil(len(jobs) / max(1, workers)))
    groups: dict[str, list[int]] = {}
    for index, job in enumerate(jobs):
        groups.setdefault(job.country, []).append(index)
    batches: list[list[int]] = []
    for members in groups.values():
        pieces = math.ceil(len(members) / fair)
        size, extra = divmod(len(members), pieces)
        start = 0
        for piece in range(pieces):
            end = start + size + (1 if piece < extra else 0)
            batches.append(members[start:end])
            start = end
    # sorted() is stable, so equal sizes stay in first-appearance order.
    return sorted(batches, key=len, reverse=True)
