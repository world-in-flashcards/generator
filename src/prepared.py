"""The prepared store: the world's geometry made valid, healed, lake-punched and simplified once, per country,
so that a card is only project, cull and draw (`src/engine.py`). Its build, its reader and its key.

    uv run python -m src.prepared --build [ISO3 ...] [--jobs 6]   # build what is stale (every country by default)
    uv run python -m src.prepared --status [ISO3 ...]             # what is built, and what is stale

`geo-deck` builds or validates it before every render (`ensure`), rebuilding only the entries whose key moved.
Ruled 2026-11-02 by Jens Nordmark (@nordmarj): the engine's maps are proved visually, not byte for byte; the
store's ~2.8 GB in `build/` is fine; **a map's cache key is an engine version plus its country's store digests**,
so a later data change moves only the cards whose store moved.

**Levels, lakes and healing** are the map renderer's (`wif_map.store`, whose docstring says how): the levels sqrt(2)
apart anchored on the locator's scale, each level's lake punching, and healing across 180 degrees. Its names are
re-exported here, so every caller and every entry pickled under these names still finds them under `src.prepared`.

**Entries**, under `build/store/` (beside the render cache):

| entry | holds |
|---|---|
| `world` | Natural Earth's countries as `BoundaryStore.countries` gives them (the shelves joined), the lakes and the shelf part, at every level |
| `sea` | the EEZ zones at every level and each zone's card; the world rows' lake crossings |
| `country/<ISO3>` | the world rows the country's cards drop or cut, the parent gap and its backfill table, every sibling row, each card's own row where it is not its sibling row |
| `supply/<ISO3>` | the gap as one row per part and its table parts, the lake crossings and shares, the country's own waters, and per card what the engine reads that is not a context layer |
| `panel/<CODE>` | for a wrapped detail panel (`panel_water.tsv`, or a `panel_zoom.tsv` row on Overture): its context layers cut to the panel's reach, those layers anonymised, the Overture rows the panel reads (`StoredBase`), the ice shelves near it |
| `disputed/<ISO3>` | the line changes and each listed card's overlays, for a country with a `disputed_cards.tsv` card |

Every geometry comes through the methods a render calls (`countries`, `lakes`, `ice_shelves`, `context`,
`subdivision_gap`, `record`, `drawn_geometry`, `eez`, `own_waters`, `held_elsewhere` ...) of
`BoundaryStore.from_config`, so every dataset-choice rule carries over; no dataset is read any other way.

**The key.** Each entry is keyed on what it is built from, never on a release string or a render rule:

    world    = H(the level spec and STORE_ALGORITHM_VERSION, datastamp's world and ice-shelf components)
    sea      = H(SUPPLY_ALGORITHM_VERSION, the world entry's digest, datastamp's world component)
    country  = H(the level spec, the world component, the backfill table's constants, and where they apply the
                coverage rule (`coverage_component`, a country with subdivisions), the country's subdivision, level-0, subdivision water/trim/land, held-claimant and claimant
                components, and every card's `media.geometry_key`)
    supply   = H(SUPPLY_ALGORITHM_VERSION, the country entry's digest, the world component, the run's
                `RunConfig.fingerprint` (the waters, the frame and the fallback it stores depend on it), and
                per card the components of `SUPPLY_PARTS` it carries); beside it, outside the digest, each card's
                framing component, without which a stored frame is not current (`supply_is_current`)
    disputed = H(DISPUTED_ENTRY_VERSION, the country entry's digest, each listed card's `datastamp.disputed_component`)
    panel    = H(PANEL_ENTRY_VERSION, the country, supply and disputed digests, the run's fingerprint, and the
                card's `PANEL_PARTS` - its `panel_zoom.tsv` and `panel_water.tsv` components)

and **a map's data key** (`map_key`, the cache index's ``data`` field) is

    H(engine.ENGINE_ALGORITHM_VERSION, svgmap.LEAN_SVG_VERSION, the world, sea, country and supply digests, the disputed digest on a listed
      card, the panel digest on a wrapped card, and the card's `MAP_PARTS` - the components of what the engine reads
      outside the store: the rule components the lists and framing rules key on, and the `panel_zoom.tsv` and
      `panel_water.tsv` rows of an unwrapped card; a wrapped card's are in its panel entry)

beside the run's `fingerprint` (the render constants, unchanged) and the card's `geometry` key, as before. Which
`datastamp.DatasetStamp.parts` component goes where is `STAGE1_PARTS`, `SUPPLY_PARTS` and `MAP_PARTS`; a
component in none of them is refused. A defunct card (`defunct.tsv`, three, rendered and never packaged) has entries of
its own, `country/<CODE>` and `supply/<CODE>` (`defunct_entries`): built from the dataset `defunct_drawn_by` names
(`country_key`'s ``source``), its siblings those its country has in that dataset, so no live card's entry moves.
So has a second tier's card (`boundaries.TIER_UNITS`, an other-area card, ruled 2026-11-16 by Jens Nordmark
(@nordmarj): drawn without the subdivisions inside it, as a country card is): `apart_entries` lists both. The cards of
such a tier that lie side by side as subdivisions do (`boundaries.TIER_JOINED`, England's ceremonial counties and
Bavaria's districts) share one a country, `country/GBR-a` (`tier_entry`).

**Every map is the engine's** (ruled 2026-11-02 by Jens Nordmark (@nordmarj): "port the 34 to the engine"), and
a run without the maritime zones is refused (`workers.NO_ZONES`).
"""

from __future__ import annotations

import argparse
import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import shapely
import shapely.affinity

from wif_map import render

# The store's geometry - the levels, the flat parts, healing, lakes, simplifying, the entry types, the view and
# the projection helpers - is the map renderer's (`wif_map.store`); re-exported here under the names every caller
# and every pickled entry already use.
from wif_map.store import (  # noqa: F401
    STORE_ALGORITHM_VERSION, BACKFILL_TABLE_VERSION, SQRT2, panel_px, locator_mpp, ANCHOR_M, K_MIN, K_MAX, LEVELS_M,
    LOCATOR_LEVELS, ALL_LEVELS, level_spec, level_for, punch_floor, tolerance_deg, CURVE_R_M, SAG_PX, segment_deg,
    Parts, _unit, _caps, flatten, densify, bounds, POLE_DEG, polar, bbox_distance_km, cull, gather, full_geometry,
    crosses, areal, heal, unheal, GEOD, geodesic_area, Lakes, build_lakes, LAKE_REPLACED_MIN_SHARE,
    LAKE_REPLACED_VERSION, LAKE_FILL_OVERLAP_PX, ne_lake_geoms, replaced_lakes, lake_shares, Layer, _punched_full,
    _simplify, ALIAS_SHARE, _alias, _simplified, COVERAGE_LAYERS, COVERAGE_ALGORITHM_VERSION, COVERAGE_GRID_DEG,
    coverage_component, _coverage_repaired, _coverage_simplified, build_layer, Crossings, crossings, BACKFILL_EPS,
    BACKFILL_ABS_SLACK_M, BACKFILL_AREA_MATCH, BACKFILL_DIST_CAP_M, BACKFILL_MERIDIAN_SNAP_M, BACKFILL_TILE_DEG,
    backfill_constants, local_laea, _angular_radius, _window, World, Sea, Country, Supply, _merge_orders,
    PANEL_REACH_SLACK, PANEL_REACH_EXTRA_KM, StoredBase, _haversine_km, panel_reach, panel_covers, _paths, entry_path,
    built_digest, save, load, _layer_meta, _WORLD_LAKES, _lakes_of, _FWD, _INV, fwd, inv, canvas_reach, PAD_PX,
    POLE_OPEN_PX, View, MANY_HOLES, make_valid_within, _repair_holed, project_parts, project_geoms, _CENTRE,
    centre_of, bbox_cull, _simple_parts, explode_polygons, union, Entries, lake_fractions, locator_extent_m,
    LOCATOR_MAIN_FLOOR,
)
from . import datasets

SUPPLY_ALGORITHM_VERSION = 2         # 2: list memberships read live, not stored
DISPUTED_ENTRY_VERSION = 1


_ZONES: dict = {}


def _zones(store):
    from .boundaries import EEZ_CARD_COLUMN

    key = id(store)
    if key not in _ZONES:
        zones = store.eez()
        zones = zones[~zones.geometry.isna() & ~zones.geometry.is_empty]
        geoms = list(shapely.make_valid(zones.geometry.values))
        _ZONES[key] = (geoms, list(zones[EEZ_CARD_COLUMN].values), shapely.STRtree(geoms))
    return _ZONES[key]


def backfill_table(store, country: str, gap) -> dict:
    """The table for one country's gap: per polygon part (lon/lat, unhealed) its area, perimeter, half-width,
    representative point, tile centre and angular radius, distances to the sea (capped), and whether it lies on
    180 degrees; and whether a card heals the gap as a whole."""
    import geopandas as gpd
    from shapely.geometry.polygon import orient

    t0 = time.perf_counter()
    zone_geoms, zone_cards, zone_tree = _zones(store)
    own = store.own_waters(country)
    flat = []
    for p in getattr(shapely.make_valid(gap), "geoms", [gap]):
        if p.geom_type == "Polygon" and not p.is_empty:
            flat.extend(getattr(p, "geoms", [p]))
    flat = [p for p in flat if not p.is_empty and p.geom_type == "Polygon"]
    rows = []
    for p in flat:
        area = abs(GEOD.geometry_area_perimeter(orient(p, 1.0))[0])
        perim = sum(GEOD.line_length(*zip(*ring.coords)) for ring in [p.exterior, *p.interiors])
        rp = p.representative_point()
        c = p.centroid
        rows.append({"area": area, "perim": perim, "w": 2 * area / perim if perim else 0.0,
                     "rep": (rp.x, rp.y), "centroid": (c.x, c.y), "d_plain": math.inf, "d_tint": math.inf,
                     "meridian": p.bounds[0] <= -179.99 or p.bounds[2] >= 179.99})
    tiles: dict = {}
    for i, r in enumerate(rows):
        lon, lat = r["centroid"]
        tiles.setdefault((math.floor(lon / BACKFILL_TILE_DEG), math.floor(lat / BACKFILL_TILE_DEG)), []).append(i)
    own_ok = own is not None and not own.is_empty
    for members in tiles.values():
        geoms = [flat[i] for i in members]
        lon0 = float(np.mean([rows[i]["centroid"][0] for i in members]))
        lat0 = float(np.mean([rows[i]["centroid"][1] for i in members]))
        for i in members:
            rows[i]["r_ang"] = _angular_radius(flat[i], lon0, lat0)
            rows[i]["tile_centre"] = (lon0, lat0)
        window = _window(min(g.bounds[0] for g in geoms), min(g.bounds[1] for g in geoms),
                         max(g.bounds[2] for g in geoms), max(g.bounds[3] for g in geoms))
        idx = zone_tree.query(window)
        crs = local_laea(lon0, lat0)
        proj_parts = gpd.GeoSeries(geoms, crs="EPSG:4326").to_crs(crs).make_valid().values

        def nearest(zgeoms):
            clipped = [g.intersection(window) for g in zgeoms]
            clipped = [g for g in clipped if not g.is_empty]
            if not clipped:
                return [math.inf] * len(geoms)
            proj = gpd.GeoSeries(clipped, crs="EPSG:4326").to_crs(crs).make_valid().values
            tree = shapely.STRtree(proj)
            (qi, _), dist = tree.query_nearest(proj_parts, max_distance=BACKFILL_DIST_CAP_M, return_distance=True,
                                               all_matches=False)
            out = [math.inf] * len(geoms)
            for q, d in zip(qi, dist):
                out[q] = min(out[q], float(d))
            return out

        plain = nearest([zone_geoms[i] for i in idx])
        tint = nearest([zone_geoms[i] for i in idx if zone_cards[i] != country] + ([own] if own_ok else []))
        for k, i in enumerate(members):
            rows[i]["d_plain"], rows[i]["d_tint"] = plain[k], tint[k]
    x0, _, x1, _ = gap.bounds
    return {"country": country, "parts": rows, "own_waters": own_ok, "healed": x0 < -179.5 and x1 > 179.5,
            "seconds": time.perf_counter() - t0, "constants": backfill_constants()}


def card_codes(store, iso3: str) -> list:
    """The country's cards as a world run lists them (`lakesurvey.world_codes`): the country card, then its first
    level - none where `subdivision_sources.toml` says it has none - less the cards drawn from entries of their own
    (`apart_entries`: the defunct units, a second tier's cards)."""
    from . import codes as codes_mod

    country = codes_mod.parse_one(iso3, store.alpha2_to_alpha3())
    out = [country]
    if iso3 not in getattr(store, "no_subdivisions", set()):
        try:
            out += store.adm1_codes(iso3, store.subdivision_source(iso3))
        except (LookupError, FileNotFoundError, RuntimeError):
            pass
    apart = {c.value for c, _, _ in apart_entries(store, iso3)} | set(getattr(store, "defunct", None) or {})
    return [c for c in out if c.value not in apart]


def build_world(store, cfg, key: dict) -> World:
    t = time.perf_counter()
    lakes = build_lakes(store).index()
    t_lakes = time.perf_counter() - t
    world = store.countries()
    t = time.perf_counter()
    countries = build_layer("world", list(world.index), list(world.geometry.values), lakes, ALL_LEVELS)
    t_world = time.perf_counter() - t
    t = time.perf_counter()
    shelves_geom = store.ice_shelves() if hasattr(store, "ice_shelves") else None
    shelves = None if shelves_geom is None or shelves_geom.is_empty else build_layer(
        "shelves", ["shelves"], [shelves_geom], None, ALL_LEVELS)
    return World(key, countries, list(world["iso3"]), lakes, shelves,
                 {"lakes": t_lakes, "world": t_world, "shelves": time.perf_counter() - t})


def build_sea(store, cfg, world: World, key: dict) -> Sea:
    from .boundaries import EEZ_CARD_COLUMN

    t0 = time.perf_counter()
    zones = store.eez()
    zones = zones[~zones.geometry.isna() & ~zones.geometry.is_empty]
    layer = build_layer("zones", list(zones.index), list(zones.geometry.values), None, ALL_LEVELS)
    t_zones = time.perf_counter() - t0
    t = time.perf_counter()
    lakes = world.lakes.index()
    healed = [heal(g)[0] for g in store.countries().geometry.values]
    wc = crossings(healed, lakes, shares=False)
    return Sea(key, layer, list(zones[EEZ_CARD_COLUMN].values), wc,
               {"zones": t_zones, "crossings": time.perf_counter() - t})


def build_country(store, cfg, lakes: Lakes, iso3: str, codes: list, key: dict) -> Country:
    from . import media

    seconds = {}
    country_code, subs = codes[0], list(codes[1:])
    notes = []

    # What every card of the country does to the world layer (`context`'s first land layer).
    t = time.perf_counter()
    world = store.countries()
    layers = store.context(country_code, eez_borders=False)
    world_layer = next(f for f, role in layers if role == render.WORLD)
    kept = set(world_layer.index)
    drop = [k for k in world.index if k not in kept]
    cut = [k for k in world_layer.index if not world_layer.geometry[k].equals_exact(world.geometry[k], 0.0)]
    seconds["context_world"] = time.perf_counter() - t

    gap = siblings_frame = None
    t = time.perf_counter()
    if subs:
        a = subs[0]
        ctx_a = store.context(a, eez_borders=False)
        gap_frame = next((f for f, role in ctx_a if role == render.PARENT), None)
        sib_a = next((f for f, role in ctx_a if role == render.SIBLINGS), None)
        if len(subs) > 1 and sib_a is not None:
            b = next((c for c in subs[1:] if c.value in sib_a.index), subs[1])
            sib_b = next((f for f, role in store.context(b, eez_borders=False) if role == render.SIBLINGS), None)
            order = _merge_orders(list(sib_a.index), list(sib_b.index))
            rows = {k: sib_a.geometry[k] for k in sib_a.index}
            rows.update({k: sib_b.geometry[k] for k in sib_b.index if k not in rows})
            siblings_frame = [(k, rows[k]) for k in order]
        elif sib_a is not None:
            own_a = store.drawn_geometry(a, store.record(a).geometry)
            siblings_frame = [(a.value, own_a)] + [(k, g) for k, g in zip(sib_a.index, sib_a.geometry.values)]
        gap = None if gap_frame is None or gap_frame.empty else gap_frame.geometry.values[0]
    seconds["context_rows"] = time.perf_counter() - t

    # Each card's own row; the sibling row where it is the same geometry.
    t = time.perf_counter()
    own_rows, own_of = [], {}
    sib_index = {k: i for i, (k, _) in enumerate(siblings_frame or [])}
    sib_wkb = {}
    for code in codes:
        geom = store.drawn_geometry(code, store.record(code).geometry)
        i = sib_index.get(code.value)
        if i is not None:
            if i not in sib_wkb:
                sib_wkb[i] = shapely.to_wkb(shapely.normalize(siblings_frame[i][1]))
            if shapely.to_wkb(shapely.normalize(geom)) == sib_wkb[i]:
                own_of[code.value] = ("siblings", i)
                continue
            notes.append(f"{code.value}: own row differs from its sibling row")
        own_of[code.value] = ("own", len(own_rows))
        own_rows.append((code.value, geom))
    seconds["own_rows"] = time.perf_counter() - t

    t = time.perf_counter()
    world_cut = None if not cut else build_layer("world_cut", cut, [world_layer.geometry[k] for k in cut], lakes,
                                                 ALL_LEVELS)
    seconds["world_cut"] = time.perf_counter() - t
    t = time.perf_counter()
    gap_layer = None if gap is None else build_layer("gap", ["gap"], [gap], lakes, ALL_LEVELS)
    seconds["gap"] = time.perf_counter() - t
    t = time.perf_counter()
    table = None if gap is None else backfill_table(store, iso3, gap)
    seconds["gap_table"] = time.perf_counter() - t
    t = time.perf_counter()
    sib_layer = None if not siblings_frame else build_layer(
        "siblings", [k for k, _ in siblings_frame], [g for _, g in siblings_frame], lakes, ALL_LEVELS, LOCATOR_LEVELS)
    seconds["siblings"] = time.perf_counter() - t
    t = time.perf_counter()
    own_layer = None if not own_rows else build_layer(
        "own", [k for k, _ in own_rows], [g for _, g in own_rows], lakes, ALL_LEVELS, LOCATOR_LEVELS)
    seconds["own"] = time.perf_counter() - t
    return Country(iso3, key, [c.value for c in codes], drop, world_cut, gap_layer, table, sib_layer, own_layer,
                   own_of, seconds, notes)


def build_supply(store, cfg, lakes: Lakes, pc: Country, codes: list, key: dict) -> Supply:
    from . import workers

    seconds = {}
    iso3 = pc.iso3
    lakes = lakes.index()

    # The gap as one row per healed part, and each part's backfill table parts (matched by representative point).
    t = time.perf_counter()
    gap_parts = None
    gap_full, gap_map = [], []
    gap_cross = None
    if pc.gap is not None:
        sub = next((c for c in codes if not c.is_country), None)
        gap = store.subdivision_gap(sub) if sub is not None else None
        if gap is not None and not gap.is_empty:
            healed, _ = heal(gap)
            gap_full = [p for p in shapely.get_parts(healed) if p.geom_type == "Polygon" and not p.is_empty]
            table = pc.gap_table or {"parts": []}
            reps = np.asarray([p["rep"] for p in table["parts"]]) if table["parts"] else np.zeros((0, 2))
            tree = shapely.STRtree(np.asarray(gap_full, dtype=object))
            gap_map = [[] for _ in gap_full]
            if len(reps):
                for shift in (0.0, 360.0):
                    pts = shapely.points(reps[:, 0] + shift, reps[:, 1])
                    pi, gi = tree.query(pts, predicate="within")
                    for p_, g_ in zip(pi, gi):
                        if shift == 0.0 or reps[p_, 0] < 0:
                            if int(p_) not in gap_map[g_]:
                                gap_map[g_].append(int(p_))
            gap_parts = build_layer("gap_parts", list(range(len(gap_full))), gap_full, lakes, ALL_LEVELS)
            gap_cross = crossings(gap_full, lakes, shares=False)
    seconds["gap_parts"] = time.perf_counter() - t

    # The lake crossings of the other rows.
    t = time.perf_counter()
    cut_cross = None
    if pc.world_cut is not None:
        ctx_world = next(f for f, role in store.context(codes[0], eez_borders=False) if role == render.WORLD)
        cut_cross = crossings([heal(ctx_world.geometry[k])[0] for k in pc.world_cut.labels], lakes, False)
    sib_geoms, own_geoms = {}, {}
    for code in codes:
        geom = store.drawn_geometry(code, store.record(code).geometry)
        which, row = pc.own_of[code.value]
        (sib_geoms if which == "siblings" else own_geoms)[row] = geom
    sib_cross = own_cross = None
    if pc.siblings is not None:
        # every sibling row, cards or not (held claimant units are rows too)
        rows = [sib_geoms.get(i) for i in range(len(pc.siblings.labels))]
        missing = [i for i, g in enumerate(rows) if g is None]
        if missing:
            sub = next(c for c in codes if not c.is_country)
            frame = next(f for f, role in store.context(sub, eez_borders=False) if role == render.SIBLINGS)
            for i in missing:
                label = pc.siblings.labels[i]
                if label in frame.index:
                    rows[i] = frame.geometry[label]
        sib_cross = crossings([heal(g)[0] if g is not None else None for g in rows], lakes, True)
    if pc.own is not None:
        own_cross = crossings([heal(own_geoms[i])[0] for i in range(len(pc.own.labels))], lakes, True)
    seconds["crossings"] = time.perf_counter() - t

    # The country's own waters: its zone and the internal waters it encloses.
    t = time.perf_counter()
    ow = store.own_waters(iso3) if cfg.eez_path is not None else None
    own_layer = raw = None
    if ow is not None and not ow.is_empty:
        own_layer = build_layer("own_waters", [iso3], [ow], None, ALL_LEVELS)
        raw = ow
    seconds["own_waters"] = time.perf_counter() - t

    # Per card, what the engine reads that is not a context layer. The lists that switch a rule on are read live
    # by the engine (`engine.Lists`); only what a rule needs from the data is stored here, for the cards a list
    # names: the outlying zones and reefs, the added lakes' polygons.
    t = time.perf_counter()
    from . import mapparts

    spec = cfg.spec
    outlying = getattr(store, "outlying_cards", None) or {}
    cards = {}
    added_names = set()
    for code in codes:
        geom = store.drawn_geometry(code, store.record(code).geometry)
        eez = workers.eez_for(store, cfg, code) is not None
        # An archipelago's subdivision tints its country's waters, never framed on them (`workers.archipelago_tint`).
        tint_only = not eez and workers.tinted_waters(store, cfg, code) is not None
        held = store.held_elsewhere(code) if hasattr(store, "held_elsewhere") else None
        cards[code.value] = {
            "geometry": geom,
            "healed": heal(geom)[0],
            "frame": workers.frame_geometry_for(store, cfg, code),
            "is_country": code.is_country,
            "eez": eez or tint_only,
            "frame_on_eez": eez and store.land_area_km2(code) < cfg.eez_max_land_km2,
            **({"tint_only": True} if tint_only else {}),
            "eez_owned": code.is_country,
            "min_canvas_km": spec.min_canvas_km if code.is_country else None,
            "may_detach": workers.frame_may_miss_region(store, cfg, code),
            "held_elsewhere": held,
            "own_row": pc.own_of[code.value],
        }
        part = mapparts.ground(store, code)
        if part is not None:
            # A card of a country drawn in parts: framed on its part (`engine.Card.decide`).
            cards[code.value]["part_frame"] = part
            # The lakes only its country's tap map draws (`mapparts.tap_map_of`), read live where an entry lacks them.
            tap_map = mapparts.tap_map_of(code)
            if tap_map is not None:
                added_names.update(store.added_lakes_for(tap_map))
        if code.value in outlying:
            cards[code.value]["outlying_zones"] = store.outlying_zones(code)
            cards[code.value]["reefs"] = store.reefs_for(code)
        added_names.update(store.added_lakes_for(code))
    seconds["cards"] = time.perf_counter() - t

    t = time.perf_counter()
    added = added_lake_parts(store, added_names)
    seconds["added"] = time.perf_counter() - t
    return Supply(iso3, key, gap_parts, gap_full, gap_map, gap_cross, cut_cross, sib_cross, own_cross, own_layer,
                  raw, cards, added, seconds)


def added_lake_parts(store, names) -> dict:
    """Each added lake's polygons as `BoundaryStore.added_lake` reads them, with their geodesic areas. **Only from the
    Overture mirror**, checked before anything is read: no fallback to Natural Earth's lakes, which a listed card was
    listed for getting wrong - the supply entry would be keyed as though Overture drew them."""
    from . import workers

    if names:
        workers.check_overture_water(store.overture_dir)
    out = {}
    for name in sorted(names):
        frame = store.added_lake(name)
        out[name] = [(g, geodesic_area(areal(shapely.make_valid(g)))) for g in frame.geometry.values]
    return out


def build_disputed(store, codes: list, key: dict) -> dict:
    """The disputed chain's inputs for a country's listed cards: the line changes near the drawn disputes
    (`BoundaryStore.disputed_lines().by_class()`, world-wide) and each listed card's overlays."""
    listed = getattr(store, "disputed_cards", None) or {}
    return {"key": key, "lines": store.disputed_lines().by_class(),
            "overlays": {c.value: [tuple(o) for o in store.disputed_overlays(c)] for c in codes if c.value in listed}}


# --- a drawn-from-the-dataset detail panel's own entry (the Overture panels, the panel water) ---------------
# The detail panel of a `panel_water.tsv` card and of a `panel_zoom.tsv` card whose context is `overture` is drawn by
# `render._draw_detail_panel` (ruled 2026-11-02 by Jens Nordmark (@nordmarj): "port the 34 to the engine") -
# `overture_panel`, `panel_partition`, `atolls`, the reef ownership, every rule of the near-empty panels - but fed
# from this entry, never from a `BoundaryStore`: the card's context layers within
# reach of every framing its panel can take, and Overture's coast, reef and water rows in the box its key reads
# (`BoundaryStore.detail_read_box`), each kept with its own bbox so a smaller box is answered exactly as the
# mirror's reader answers it.

PANEL_ENTRY_VERSION = 1
PANEL_PARTS = frozenset({"panel_zoom", "panel_water"})   # in the panel entry's key, not the map's, on a wrapped card


def wrapped_panel(store, code) -> bool:
    """Whether a card's detail panel is drawn by `render._draw_detail_panel` from a panel entry: a
    `panel_water.tsv` card, and a `panel_zoom.tsv` card whose context is `overture`."""
    value = code.value if hasattr(code, "value") else str(code)
    zoom = (getattr(store, "panel_zoom", None) or {}).get(value)
    return value in (getattr(store, "panel_water", None) or {}) or (zoom is not None
                                                                     and zoom.get("context") == "overture")


def build_panel(store, cfg, code, key: dict) -> dict:
    """A wrapped detail panel's inputs (`engine.Card.draw_detail_stored`): what `render._draw_detail_panel`
    reads, kept within the panel's reach.

    ``layers`` and ``anon_layers`` are the card's context layers as `BoundaryStore.context` gives them (and as
    `render._anonymise` turns them for a detached card, dissolved before they are cut), each row cut to its parts
    within ``reach`` by `render.within_arc` - which the drawing applies again with the panel's own, smaller
    reach, getting the same parts; ``readers`` the Overture rows in the read box; ``ice_shelves`` the shelf part
    where it reaches the panel at all, else None (drawn as without it, as `_draw_ice_shelves` draws nothing far
    from it)."""
    from . import boundaries, workers
    from wif_map.render import ContextLayer

    t0 = time.perf_counter()
    spec = cfg.spec
    row = store.panel_zoom_for(code) or {}
    # The mirror first, before any work: no fallback to Natural Earth, whose lakes the card was listed for
    # getting wrong - the entry would be keyed as though Overture drew it.
    if store.uses_panel_water(code) or row.get("context") == "overture":
        workers.check_overture_water(store.overture_dir)
    if row.get("context") == "overture":
        workers.check_overture_base(store.overture_dir, "land")
    geometry = store.drawn_geometry(code, store.record(code).geometry)
    held = store.held_elsewhere(code) if hasattr(store, "held_elsewhere") else None
    floor_m = float(row["floor_km"]) * 1000.0 if row.get("floor_km") else None
    frame_point = boundaries.parse_frame_point(row.get(boundaries.PANEL_ZOOM_FRAME_POINT, ""))
    claims = None
    if code.value in (getattr(store, "disputed_cards", None) or {}):
        claims = render.panel_claims(list(store.disputed_overlays(code)))
    framings = render.detail_framings(render.held_ground(geometry, held), spec, floor_m, frame_point, claims)
    reach, core = panel_reach(framings)
    eez_geometry = workers.tinted_waters(store, cfg, code)
    context = [ContextLayer(frame=gdf, role=role) for gdf, role in store.context(
        code, eez_borders=cfg.eez_borders, own_zone_tinted=eez_geometry is not None)]

    def cut(layers):
        out = []
        for layer in layers:
            frame = render.within_arc(layer.frame, *reach)
            # The geometry alone: nothing a panel draws reads another column.
            out.append((layer.role, frame[[frame.geometry.name]]))
        return out

    box = store.detail_read_box(code, spec)
    readers = {}
    if store.uses_panel_water(code):
        readers["panel_water"] = StoredBase("water", box, boundaries.read_overture_base_rows(
            "water", box, store.overture_dir))
    if row.get("context") == "overture":
        for name, which in (("coast", "coast"), ("reefs", "reefs"), ("panel_water", "zoom_water")):
            readers[name] = StoredBase(which, box, boundaries.read_overture_base_rows(which, box, store.overture_dir))
    shelves = store.ice_shelves() if hasattr(store, "ice_shelves") else None
    if shelves is not None and not shelves.is_empty and not render._parts_near(shelves, *reach):
        shelves = None
    return {"key": key, "code": code.value, "reach": reach, "core_km": core, "box": box,
            "layers": cut(context), "anon_layers": cut([render._anonymise(x) for x in context]),
            "readers": readers, "ice_shelves": shelves, "seconds": time.perf_counter() - t0}


# --- the keys -----------------------------------------------------------------------------------------------
# Which `datastamp.DatasetStamp.parts` component a store entry holds, and which stays in the map's own key.
STAGE1_PARTS = frozenset({"base", "level0", "outline_islands", "subdivision_water", "subdivision_trim", "subdivision_land",
                          "held_claimants", "claimant", "ice_shelf"})
SUPPLY_PARTS = frozenset({"added_lakes", "held_ground", "outlying", "territorial_sea", "off_canvas", "sea_land",
                          "archipelago_sea",
                          "tap_lakes"})      # the lakes of a divided country's tap map, stored beside the cards' own
MAP_PARTS = frozenset({"frame_span", "framing", "disputed", "panel_zoom", "panel_ring", "panel_water",
                       "lake_replaced", "frame_clip", "gap_lakes", "locator_floor",
                       "claimed_ground",    # claimed-but-not-held ground grey, 2026-11-20 (`src/claimedground.py`)
                       "frame_ring", "overlay_above", "panel_own_water",    # the overlay rules, 2026-11-20
                       "weak_panel",                                        # weak panels declined, 2026-11-21
                       "sea_tint",                                          # the tint left off, 2026-12-19
                       "zone_borders",                                      # the unheld zones' borders, 2026-12-27
                       "zone_coast",                                        # the zones' copied coast left out, 2026-12-28
                       "gap_ground", "gap_ground_panel",                    # gap parts kept as ground, 2026-12-28
                       "gap_rim",                                           # a card's own rim left out, 2026-12-31
                       "gap_strips", "gap_strips_panel",                    # strips in the sibling fill, 2026-12-28
                       "own_regions",                                       # a detached card's siblings, 2026-12-28
                       "panel_lake_edge",                                   # lake-edge points, 2026-11-22
                       "part_rings", "frame_growth", "lake_open",           # the map rules, 2026-11-29
                       "map_part"})                                         # a country in parts (`src/mapparts.py`)
# The parts only a card's own drawing reads - its overlay, its detail frame, its detail panel - never a frame's
# shared base (`Card.draw(part="base")` draws none of them): left out of `map_key(..., base=True)`, the key a base and
# a question map are keyed on, so listing a frame's first card moves no base (ruled 2026-11-20). A card's part of its
# country (``map_part``) is among them: a base's key names its canvas, and the question maps stay on the country.
OVERLAY_ONLY_PARTS = frozenset({"frame_ring", "overlay_above", "panel_own_water", "weak_panel",
                                "panel_lake_edge", "part_rings", "map_part", "gap_ground_panel",
                                "gap_strips_panel", "own_regions"})


def _digest(payload) -> str:
    from . import datastamp

    return datastamp._digest(payload)


def _keyed(parts: dict) -> dict:
    return {"parts": parts, "digest": _digest(parts)}


def world_key(store, cfg) -> dict:
    from . import datastamp

    return _keyed({"spec": level_spec(), "world": datastamp.world_component(store, cfg),
                   "ice_shelves": datastamp.ice_shelf_component(store)})


def sea_key(store, cfg, world_digest: str) -> dict:
    from . import datastamp

    return _keyed({"supply": SUPPLY_ALGORITHM_VERSION, "world_entry": world_digest,
                   "world": datastamp.world_component(store, cfg)})


def country_key(store, cfg, iso3: str, codes: list, geometry_keys: dict, source: str | None = None,
                kind: str = "defunct") -> dict:
    """``source`` is the dataset of a card drawn from entries of its own (`apart_entries`: a defunct card's
    `defunct_drawn_by`, a second tier's `TIER_UNITS`), ``kind`` which: the country component then names that dataset,
    as `DatasetStamp.parts` keys the card."""
    from . import boundaries, datastamp, secondlevel

    subs = [c for c in codes if not c.is_country]
    parts = {"spec": level_spec(), "world": datastamp.world_component(store, cfg),
             "backfill_table": backfill_constants()}
    if source is not None:
        parts[kind] = {"cards": [c.value for c in subs], "drawn_by": store.source_in_key(iso3, source)}
    if subs:
        parts["coverage"] = coverage_component()
        parts["country"] = datastamp.country_component(store, cfg, iso3, source)
        second = any(secondlevel.is_unit(c) for c in subs)
        if datastamp.subdivision_water_rows(store, iso3, second):
            parts["subdivision_water"] = datastamp.subdivision_water_component(store, iso3, second)
        if iso3 in (getattr(store, "subdivision_trim", None) or {}):
            parts["subdivision_trim"] = datastamp.subdivision_trim_component(store, iso3)
        if iso3 in (getattr(store, "subdivision_land", None) or {}):
            parts["subdivision_land"] = datastamp.subdivision_land_component(store, iso3)
        if store.held_claimant_codes(iso3):
            parts["held_claimants"] = datastamp.held_claimants_component(store, iso3)
        claimants = [c.value for c in subs if c.value in boundaries.CLAIMANT_UNITS]
        if claimants:
            parts["claimants"] = {c: datastamp.claimant_component(store, c) for c in claimants}
    table = getattr(store, "level0", None)
    if table is not None and iso3 in table.rows:
        parts["level0"] = datastamp.level0_component(store, iso3)
    if iso3 in (getattr(store, "outline_island_countries", None) or {}):
        parts["outline_islands"] = datastamp.outline_islands_component(store, cfg, iso3)
    if getattr(cfg, "eez_path", None) is not None and getattr(store, "disputed_seas", None) \
            and store.held_sea_rows(iso3):
        # The contested and joint seas the country holds, in its own waters (`disputed_seas.tsv`).
        parts["held_seas"] = datastamp.held_seas_component(store, iso3)
    if getattr(cfg, "eez_path", None) is not None and iso3 in (getattr(store, "zone_hole_countries", None) or {}):
        # The holes of its zone within a territorial sea of its land, in its own waters (`zone_hole_countries.tsv`).
        parts["zone_holes"] = datastamp.zone_holes_component()
    parts["geometry"] = dict(sorted(geometry_keys.items()))
    return _keyed(parts)


def supply_key(cfg, country_digest: str, world_component: str, card_parts: dict) -> dict:
    """A supply entry's key. ``frames`` beside the digest holds each card's framing component: the entry stores the
    ground a card is framed on (`workers.frame_geometry_for`), so a claim that moves must rebuild it
    (`supply_is_current`). Not in the digest, which every map of the country carries: the one card whose frame moved
    has the component in its own map key (`MAP_PARTS`), and no other card's picture reads it. So with the part of its
    country a second-level card is framed on (`mapparts.component`), under the part's own name."""
    key = _keyed({"supply": SUPPLY_ALGORITHM_VERSION, "country_entry": country_digest, "world": world_component,
                  "fingerprint": cfg.fingerprint(),
                  "cards": {code: {n: v for n, v in parts if n in SUPPLY_PARTS}
                            for code, parts in sorted(card_parts.items())}})
    frames = {code: dict(parts)["framing"] for code, parts in sorted(card_parts.items()) if "framing" in dict(parts)}
    frames |= {f"{code} map_part": dict(parts)["map_part"] for code, parts in sorted(card_parts.items())
               if "map_part" in dict(parts)}
    return {**key, "frames": frames} if frames else key


def supply_is_current(path: Path, key: dict) -> bool:
    """Whether the supply entry at ``path`` was built from this key: its digest, and the frames it stores."""
    if built_digest(path) != key["digest"]:
        return False
    built = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))["key"]
    return built.get("frames", {}) == key.get("frames", {})


def panel_key(cfg, entries: dict, parts: list) -> dict:
    """A wrapped panel's entry: the digests of the entries its context and framing come from (the card's country
    and supply entries, the disputed entry on a listed card - the claims frame the panel), the run's
    `RunConfig.fingerprint` (the panel's framing and the context's roles), and the card's `PANEL_PARTS`: the
    `panel_zoom.tsv` / `panel_water.tsv` row and the Overture rows in the read box (`datastamp.panel_overture_rows`)."""
    return _keyed({"panel": PANEL_ENTRY_VERSION, "entries": dict(sorted(entries.items())),
                   "fingerprint": cfg.fingerprint(),
                   "card": {n: v for n, v in parts if n in PANEL_PARTS}})


def disputed_key(card_parts: dict, country_digest: str) -> dict | None:
    """None for a country with no listed card: it has no disputed entry. ``country_digest`` is the country entry's: the
    line changes are computed on the world layer (`BoundaryStore.disputed_lines`), whose component that key holds, and
    the areas a card holds are clipped to its own outline (`disputed_overlays`), whose geometry key it holds."""
    comps = {code: dict(parts)["disputed"] for code, parts in sorted(card_parts.items()) if "disputed" in dict(parts)}
    return _keyed({"version": DISPUTED_ENTRY_VERSION, "country_entry": country_digest, "cards": comps}) if comps else None


# --- the plan, the build ------------------------------------------------------------------------------------

def store_dir(cfg) -> Path:
    """`build/store/`, beside the render cache (`[paths] build`, `build/media/`)."""
    return Path(cfg.build_dir).parent / "store"


def applies(cfg) -> bool:
    """Whether the engine draws this run's maps: it is built on the maritime zones (the borders, the sea a
    backfill reads, the waters a card tints), so a run with no EEZ dataset, or with the borders off, is refused
    (`workers.NO_ZONES`)."""
    return getattr(cfg, "eez_path", None) is not None and bool(getattr(cfg, "eez_borders", False))


@dataclass
class CountryPlan:
    iso3: str
    codes: list                    # RegionCode
    country: dict                  # its key
    supply: dict
    disputed: dict | None
    stale: list                    # which of "country", "supply", "disputed", "panel:<code>" to build
    weight: int = 0                # its cards' vertices: the build's order where no entry says how long it took
    entry: str = ""                # the entries' file name: the iso3, or the code of a card drawn apart
    source: str | None = None      # that card's dataset (`apart_entries`); None for a country's entries
    panels: dict = field(default_factory=dict)   # code -> its panel entry's key, for each wrapped panel

    def __post_init__(self):
        self.entry = self.entry or self.iso3


@dataclass
class Plan:
    """What the store should be for a run, against what is on disk."""
    root: Path
    world: dict
    sea: dict
    world_stale: bool
    sea_stale: bool
    countries: dict                # entry name (iso3, or the code of a card drawn apart) -> CountryPlan
    card_parts: dict               # code -> [(name, component)]
    defunct: dict = field(default_factory=dict)   # a card drawn apart's code (`apart_entries`) -> its entry name
    rest: str = ""                 # the world component without the countries' outlines (`narrow_key`)

    @property
    def stale(self) -> list[str]:
        return [name for name, cp in self.countries.items() if cp.stale]

    def entry_of(self, code) -> str:
        """The entries a card is drawn from: its country's, or the own entries of a card drawn apart."""
        return self.defunct.get(code.value, code.country)

    def digests(self, code) -> dict:
        """The store digests a card's map key carries."""
        cp = self.countries[self.entry_of(code)]
        out = {"world": self.world["digest"], "sea": self.sea["digest"], "country": cp.country["digest"],
               "supply": cp.supply["digest"]}
        if cp.disputed is not None and "disputed" in dict(self.card_parts[code.value]):
            out["disputed"] = cp.disputed["digest"]
        if code.value in cp.panels:
            out["panel"] = cp.panels[code.value]["digest"]
        return out


def defunct_entries(store, iso3: str) -> list:
    """``[(code, dataset)]``: the country's defunct cards (`defunct.tsv`), each drawn from its own entries - the
    dataset that still draws it (`defunct_drawn_by`) gives its siblings and its gap, which no country entry
    holds - beside the country's (`card_codes` leaves them out)."""
    lister = getattr(store, "defunct_codes", None)
    if lister is None:
        return []
    drawn_by = getattr(store, "defunct", None) or {}
    return [(c, drawn_by.get(c.value) or store.subdivision_source(iso3)) for c in lister(iso3)]


def tier_entries(store, iso3: str) -> list:
    """``[(code, dataset)]``: the country's second tier on the level (`boundaries.TIER_UNITS`), each an other-area card
    drawn from its own entries, as a defunct card is - its dataset's units its siblings and its gap, so none of the
    subdivisions inside it is drawn (ruled 2026-11-16 by Jens Nordmark (@nordmarj)) and no other card's entry moves."""
    from .boundaries import Level, RegionCode, TIER_UNITS

    country_of = getattr(store, "_country_of", None)
    if country_of is None:
        return []
    return [(RegionCode(value=value, level=Level.ADM1, country=iso3), dataset)
            for value, dataset in sorted(TIER_UNITS.items()) if country_of(value) == iso3]


def tier_entry(code: str, iso3: str) -> str:
    """The entry an other-area card is drawn from: its own, named after it, or for a card that is a dataset's units
    taken as one (`boundaries.TIER_JOINED`) the one entry its country's such cards share, ``GBR-a`` (`media.tier_stem`),
    as a second level's cards share theirs: each is the others' sibling."""
    from . import media
    from .boundaries import TIER_JOINED

    return media.tier_stem(iso3, "other-area") if code in TIER_JOINED else code


def second_level_entry(iso3: str) -> str:
    """``"BEL"`` -> ``BEL-l2``: the one entry a country's second-level cards are drawn from (`second_level_entries`),
    named so no card code or alpha-3 can be it."""
    return f"{iso3}-l2"


def second_level_entries(store, iso3: str) -> list:
    """``[(code, frame)]``: the country's second-level cards (`second_level_units.tsv`), drawn apart from its first
    level as an other-area card is - the tier's units their siblings and their gap (`secondlevel.SOURCE`), so the
    first level is not drawn on them and no other card's entry moves (ruled 2026-12-08 by Jens Nordmark
    (@nordmarj)). Unlike a defunct or other-area card they share one entry, `second_level_entry`, as a country's
    first level shares the country's: each is the others' sibling, tagged on their shared base."""
    from . import secondlevel
    from .boundaries import Level, RegionCode

    return [(RegionCode(value=unit.code, level=Level.ADM1, country=iso3), secondlevel.SOURCE)
            for unit in secondlevel.of_country(iso3)]


def apart_entries(store, iso3: str) -> list:
    """``[(code, dataset, kind)]``: every card of the country drawn from entries of its own - its defunct cards
    (`defunct_entries`), its second tier (`tier_entries`) and its second level (`second_level_entries`); ``kind`` names
    the key part that says so."""
    return ([(c, s, "defunct") for c, s in defunct_entries(store, iso3)]
            + [(c, s, "tier") for c, s in tier_entries(store, iso3)]
            + [(c, s, "second_level") for c, s in second_level_entries(store, iso3)])


def plan(store, cfg, countries, stamp=None, root: Path | None = None, parts: dict | None = None) -> Plan:
    """Every entry's key for these countries - and for their defunct cards' own entries, and each wrapped panel's
    - and which are stale on disk. Keys only; nothing is built. ``parts``: a country's `plan_country` made in another
    process from the same data (`startup.warm`), taken where it is given."""
    from . import datastamp

    root = Path(root) if root is not None else store_dir(cfg)
    stamp = stamp if stamp is not None else datastamp.dataset_stamp(store, cfg)
    wk = world_key(store, cfg)
    sk = sea_key(store, cfg, wk["digest"])
    out, card_parts, defunct = {}, {}, {}
    for iso3 in sorted(set(countries)):
        made = (parts or {}).get(iso3) or plan_country(store, cfg, iso3, stamp, root)
        for whole, own in zip((out, card_parts, defunct), made):
            whole.update(own)
    return Plan(root, wk, sk, built_digest(entry_path(root, "world")) != wk["digest"],
                built_digest(entry_path(root, "sea")) != sk["digest"], out, card_parts, defunct,
                datastamp.world_component(store, cfg, outlines=False))


def plan_country(store, cfg, iso3: str, stamp, root: Path) -> tuple[dict, dict, dict]:
    """One country's share of a :class:`Plan`: its ``countries``, ``card_parts`` and ``defunct``."""
    from . import codes as codes_mod, datastamp, media

    world_comp = datastamp.world_component(store, cfg)
    out, card_parts, defunct = {}, {}, {}

    def one(iso3, codes, name, source=None, cards=None, kind="defunct"):
        """The entries named ``name`` for these codes; ``cards`` the ones drawn from them (default all)."""
        drawn = {c.value: store.drawn_geometry(c, store.record(c).geometry) for c in codes}
        geometry_keys = {code: media.geometry_key(g) for code, g in drawn.items()}
        weight = int(sum(shapely.get_num_coordinates(g) for g in drawn.values() if g is not None))
        ck = country_key(store, cfg, iso3, codes, geometry_keys, source, kind)
        # The datastamp's components, and those of the rules whose list or test is this module's (`own_card_parts`).
        parts = {c.value: list(stamp.parts(c)) + own_card_parts(store, cfg, c) for c in codes}
        for code, named in parts.items():
            unknown = [n for n, _ in named if n not in STAGE1_PARTS | SUPPLY_PARTS | MAP_PARTS]
            if unknown:
                raise RuntimeError(f"{code}: datastamp component(s) {unknown} are in no store entry and no map key "
                                   f"(src/prepared.py, STAGE1_PARTS / SUPPLY_PARTS / MAP_PARTS)")
        drawn_here = [c for c in codes if cards is None or c.value in cards]
        card_parts.update({c.value: parts[c.value] for c in drawn_here})
        su = supply_key(cfg, ck["digest"], world_comp, parts)
        dk = disputed_key(parts, ck["digest"])
        stale = []
        if built_digest(entry_path(root, "country", name)) != ck["digest"]:
            stale.append("country")
        if not supply_is_current(entry_path(root, "supply", name), su):
            stale.append("supply")
        if dk is not None and built_digest(entry_path(root, "disputed", name)) != dk["digest"]:
            stale.append("disputed")
        panels = {}
        for c in drawn_here:
            if wrapped_panel(store, c):
                used = {"country": ck["digest"], "supply": su["digest"]}
                if dk is not None and "disputed" in dict(parts[c.value]):
                    used["disputed"] = dk["digest"]
                panels[c.value] = panel_key(cfg, used, parts[c.value])
                if built_digest(entry_path(root, "panel", c.value)) != panels[c.value]["digest"]:
                    stale.append(f"panel:{c.value}")
        out[name] = CountryPlan(iso3, codes, ck, su, dk, stale, weight, name, source, panels)

    one(iso3, card_codes(store, iso3), iso3)
    country = None
    shared: dict = {}
    for code, source, kind in apart_entries(store, iso3):
        country = country or codes_mod.parse_one(iso3, store.alpha2_to_alpha3())
        if kind == "second_level":
            continue
        name = tier_entry(code.value, iso3) if kind == "tier" else code.value
        defunct[code.value] = name
        if name != code.value:
            shared.setdefault((name, source, kind), []).append(code)
            continue
        one(iso3, [country, code], code.value, source, cards={code.value}, kind=kind)
    for (name, source, kind), group in shared.items():
        one(iso3, [country, *group], name, source, cards={c.value for c in group}, kind=kind)
    # The second level: one entry for all of a country's second-level cards (`second_level_entry`).
    tier = [code for code, _ in second_level_entries(store, iso3)]
    if tier:
        from . import secondlevel

        name = second_level_entry(iso3)
        one(iso3, [country, *tier], name, secondlevel.SOURCE, cards={c.value for c in tier}, kind="second_level")
        defunct.update({c.value: name for c in tier})
    return out, card_parts, defunct


def map_key(plan_: Plan, code, base: bool = False) -> str:
    """A map's data key under the engine (see the module docstring): its entries' store digests and the
    components of what the engine reads outside the store - less those its panel entry holds (`PANEL_PARTS`), and
    with ``base`` less those only the card's own overlay draws (`OVERLAY_ONLY_PARTS`): the key of the frame's base
    the card draws first. A card listed for none of them has the same key either way."""
    versions = _map_versions()
    return _digest({"engine": versions["engine"], "svg": versions["svg"],
                    "store": plan_.digests(code), "card": _direct_parts(plan_, code, base)})


def _map_versions() -> dict:
    """The engine's version and the SVG writer's: without the writer's a change to `svgmap` would leave every cached SVG
    in place."""
    from . import engine
    from wif_map import svgmap

    return {"engine": engine.ENGINE_ALGORITHM_VERSION, "svg": svgmap.LEAN_SVG_VERSION}


def _direct_parts(plan_: Plan, code, base: bool) -> list:
    """The card's components of what the engine reads outside the store (`map_key`)."""
    held = {"disputed"} | (PANEL_PARTS if code.value in plan_.countries[plan_.entry_of(code)].panels else set())
    if base:
        held |= OVERLAY_ONLY_PARTS
    return [(n, v) for n, v in plan_.card_parts[code.value] if n in MAP_PARTS and n not in held]


def narrow_digests(plan_: Plan, code) -> dict:
    """`Plan.digests` with the countries' outlines left out of the world component each key holds, in turn: everything a
    card's entries are built from but those outlines."""
    cp, rest = plan_.countries[plan_.entry_of(code)], plan_.rest
    if not rest:
        raise ValueError("prepared: a plan without its world component less the outlines (`plan`) gives no narrow key")
    world = _digest({**plan_.world["parts"], "world": rest})
    out = {"world": world, "sea": _digest({**plan_.sea["parts"], "world_entry": world, "world": rest})}
    country = out["country"] = _digest({**cp.country["parts"], "world": rest})
    supply = out["supply"] = _digest({**cp.supply["parts"], "country_entry": country, "world": rest})
    if cp.disputed is not None and "disputed" in dict(plan_.card_parts[code.value]):
        out["disputed"] = _digest({**cp.disputed["parts"], "country_entry": country})
    if code.value in cp.panels:
        parts = cp.panels[code.value]["parts"]
        now = {"country": country, "supply": supply, "disputed": out.get("disputed")}
        out["panel"] = _digest({**parts, "entries": {k: now[k] for k in parts["entries"]}})
    return out


def narrow_contents(plan_: Plan, code) -> dict:
    """What the entries a card is drawn from hold, as built (`contents`): the countries' outlines reach a card through
    them too, where its country's entry drops or cuts a row. The world layer's own are left to the card's reads
    (`src/worldreads.py`). Of its country's cards, the supply entry's share is its own."""
    cp = plan_.countries[plan_.entry_of(code)]
    world, sea = contents(plan_.root, "world"), contents(plan_.root, "sea")
    out = {"world": {k: v for k, v in world.items() if k != "countries"},
           "sea": {k: v for k, v in sea.items() if k != "world_crossings"},
           "country": contents(plan_.root, "country", cp.entry)}
    derived = derived_contents(plan_.root, [n for n, _ in plan_.card_parts[code.value]])
    if derived:
        out["derived"] = derived
    supply = contents(plan_.root, "supply", cp.entry)
    out["supply"] = {**supply, "cards": supply["cards"][code.value]}
    if cp.disputed is not None and "disputed" in dict(plan_.card_parts[code.value]):
        out["disputed"] = contents(plan_.root, "disputed", cp.entry)
    if code.value in cp.panels:
        out["panel"] = contents(plan_.root, "panel", code.value)
    return out


def narrow_key(plan_: Plan, code, base: bool = False) -> str:
    """`map_key` without the countries' outlines: what those its map reads are compared beside (`worldreads.Book.key`).
    Every part of `map_key` stands, each entry's key with the outlines left out (`narrow_digests`), and beside them what
    the entries hold (`narrow_contents`), so an outline that moves a card's own entries moves its key. Only once the
    card's entries are built (`build_stale`). Every card of its country is in it at full detail (`country_key`'s
    ``geometry``), as its frame's base and its tap maps ring and tap them."""
    return _digest({"versions": _map_versions(), "store": narrow_digests(plan_, code),
                    "contents": narrow_contents(plan_, code), "card": _direct_parts(plan_, code, base)})


_CONTENTS: dict = {}


def contents(root: Path, kind: str, name: str | None = None) -> dict:
    """``field -> digest`` of an entry on disk (`worldreads.entry_content`), from the file beside it. They are
    worked out once, from the entry as it is read back, and written there: in the process that builds it an entry also
    carries what it was built with."""
    return _contents_at(entry_path(Path(root), kind) if name is None else entry_path(Path(root), kind, name))


def _contents_at(path: Path) -> dict:
    from . import worldreads

    meta_path = path.with_suffix(".json")
    stamp = _file_stamp(meta_path)
    if _CONTENTS.get(str(path), (None,))[0] != stamp:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("content_version") != worldreads.CONTENT_VERSION:
            meta |= {"content_version": worldreads.CONTENT_VERSION, "content": worldreads.entry_content(load(path))}
            _write_meta(meta_path, meta)
            stamp = _file_stamp(meta_path)
        _CONTENTS[str(path)] = (stamp, meta["content"])
    return _CONTENTS[str(path)][1]


def _file_stamp(path: Path) -> tuple[int, int, int]:
    """What tells a file from the one it replaced. Its time alone does not: two writes within one tick of the clock bear the
    same. An entry saved anew has no contents beside it yet, so its file is the shorter one."""
    st = path.stat()
    return st.st_mtime_ns, st.st_size, st.st_ino


def _write_meta(path: Path, meta: dict) -> None:
    import os

    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(meta, indent=1, default=str), encoding="utf-8")
    os.replace(tmp, path)


# The entries built from the sea entry on a listed map's need (`engine.Engine.unheld_zones`, `zone_coast`), named as the key
# part that says a card is listed (`own_card_parts`).
DERIVED = ("zone_borders", "zone_coast")


def derived_contents(root: Path, names) -> dict:
    """`contents` of those of `DERIVED` that ``names`` has, as `build_derived` built them."""
    return {name: _contents_at(Path(root) / f"{name}.pkl") for name in DERIVED if name in names}


def build_derived(cfg, names) -> None:
    """Those of `DERIVED` that ``names`` has, built once here where they are stale, before a key reads what they hold."""
    from . import engine

    eng = engine.engine_for(cfg)
    if "zone_borders" in names:
        eng.unheld_zones()
    if "zone_coast" in names:
        eng.zone_coast()


def fill_contents(p: Plan, jobs: int | None = None, log=print, countries=None) -> None:
    """`contents` of every entry of a plan (of ``countries``, default every one planned) that has none yet, in a pool."""
    from concurrent.futures import ProcessPoolExecutor

    from . import worldreads

    missing = []
    for name, cp in p.countries.items():
        if countries is not None and cp.iso3 not in countries:
            continue
        wanted = [("country", name), ("supply", name), *([("disputed", name)] if cp.disputed is not None else []),
                  *(("panel", code) for code in cp.panels)]
        for kind, of in wanted:
            path = entry_path(p.root, kind, of)
            if not path.exists():
                continue
            meta = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
            if meta.get("content_version") != worldreads.CONTENT_VERSION:
                missing.append((path.stat().st_size, kind, of))
    if not missing:
        return
    t = time.perf_counter()
    missing.sort(reverse=True)
    jobs = max(1, min(jobs or 1, len(missing)))
    if jobs == 1:
        for _, kind, of in missing:
            contents(p.root, kind, of)
    else:
        with ProcessPoolExecutor(max_workers=jobs) as pool:
            list(pool.map(contents, [p.root] * len(missing), [k for _, k, _ in missing], [o for *_, o in missing]))
    log(f"store: the contents of {len(missing)} entries digested in {time.perf_counter() - t:.0f} s")


def _build_world_entries(cfg, root: Path, world: dict | None, sea: dict | None) -> dict:
    """The world entry and/or the sea entry, in one process."""
    from . import workers

    store = workers.store_for(cfg)
    seconds = {}
    w = None
    if world is not None:
        t = time.perf_counter()
        w = build_world(store, cfg, world)
        seconds["world"] = time.perf_counter() - t
        save(w, entry_path(root, "world"), {"key": world, "seconds": {**w.seconds, "total": seconds["world"]},
                                            **_layer_meta(w)})
    if sea is not None:
        w = w if w is not None else load(entry_path(root, "world"))
        t = time.perf_counter()
        s = build_sea(store, cfg, w, sea)
        seconds["sea"] = time.perf_counter() - t
        save(s, entry_path(root, "sea"), {"key": sea, "seconds": {**s.seconds, "total": seconds["sea"]},
                                          **_layer_meta(s)})
    return seconds


def build_country_entries(cfg, root: str, iso3: str, codes: list[str], keys: dict, stale: list[str],
                          entry: str | None = None) -> dict:
    """One country's stale entries, in this process (a pool's unit of work): the country entry, then the supply
    (it reads the country entry), then the disputed entry, then each stale panel entry. ``entry`` names the files
    (default ``iso3``; a defunct card's code for its own entries). Returns the seconds each took."""
    from . import codes as codes_mod, workers

    root = Path(root)
    name = entry or iso3
    store = workers.store_for(cfg)
    alpha2 = store.alpha2_to_alpha3()
    region_codes = [codes_mod.parse_one(c, alpha2) for c in codes]
    lakes = _lakes_of(root)
    seconds = {}
    pc = None
    if "country" in stale:
        t = time.perf_counter()
        pc = build_country(store, cfg, lakes, iso3, region_codes, keys["country"])
        seconds["country"] = time.perf_counter() - t
        save(pc, entry_path(root, "country", name),
             {"iso3": iso3, "entry": name, "key": keys["country"], "codes": pc.codes, "notes": pc.notes,
              "seconds": {**pc.seconds, "total": seconds["country"]}, **_layer_meta(pc)})
    if "supply" in stale:
        pc = pc if pc is not None else load(entry_path(root, "country", name))
        t = time.perf_counter()
        sc = build_supply(store, cfg, lakes, pc, region_codes, keys["supply"])
        seconds["supply"] = time.perf_counter() - t
        save(sc, entry_path(root, "supply", name),
             {"iso3": iso3, "entry": name, "key": keys["supply"], "codes": sorted(sc.cards),
              "seconds": {**sc.seconds, "total": seconds["supply"]}, **_layer_meta(sc)})
    if "disputed" in stale:
        t = time.perf_counter()
        d = build_disputed(store, region_codes, keys["disputed"])
        seconds["disputed"] = time.perf_counter() - t
        save(d, entry_path(root, "disputed", name), {"iso3": iso3, "entry": name, "key": keys["disputed"],
                                                     "codes": sorted(d["overlays"]), "seconds": seconds["disputed"]})
    by_code = {c.value: c for c in region_codes}
    for item in stale:
        if not item.startswith("panel:"):
            continue
        code = item.split(":", 1)[1]
        t = time.perf_counter()
        entry_ = build_panel(store, cfg, by_code[code], keys["panels"][code])
        seconds[item] = time.perf_counter() - t
        save(entry_, entry_path(root, "panel", code),
             {"code": code, "entry": name, "key": keys["panels"][code], "seconds": seconds[item],
              "reach": entry_["reach"], "core_km": entry_["core_km"], "box": entry_["box"],
              "rows": {k: len(v.frame if hasattr(v, "frame") else v) for k, v in entry_["layers"]},
              "readers": {k: len(v.rows) for k, v in entry_["readers"].items()},
              "ice_shelves": entry_["ice_shelves"] is not None})
    return seconds


def _cost(root: Path, cp: CountryPlan) -> float:
    """How long a country's entries took last time (largest first), else its cards' vertices: on the first build
    of 2026-11-02 the card count put Canada (13 cards, 875 s) 276th of 276 and the run waited 9 minutes on it."""
    return sum(1e-4 * cp.weight if seconds is None else seconds for seconds in entry_seconds(root, cp.entry))


def entry_seconds(root: Path, name: str) -> list[float | None]:
    """How long the country and the supply entry named ``name`` took to build; None for one not on disk."""
    out: list[float | None] = []
    for kind in ("country", "supply"):
        meta = entry_path(root, kind, name).with_suffix(".json")
        try:
            out.append(float(json.loads(meta.read_text(encoding="utf-8"))["seconds"]["total"]))
        except (OSError, ValueError, KeyError, TypeError):
            out.append(None)
    return out


def ensure(store, cfg, countries, stamp=None, jobs: int | None = None, log=print, root: Path | None = None) -> Plan:
    """Validate the store for these countries and build every stale entry (`plan`, then `build_stale`). Returns
    the plan, whose digests key the maps (`map_key`)."""
    t0 = time.perf_counter()
    p = plan(store, cfg, countries, stamp, root)
    log(f"store: {len(p.countries)} countries planned in {time.perf_counter() - t0:.0f} s")
    return build_stale(p, cfg, jobs, log)


def ensure_for(store, cfg, codes, jobs: int | None = None, log=print) -> Plan | None:
    """`ensure` for the countries of these cards, where the engine draws this run's maps (`applies`); None
    otherwise. What a tool that renders through `workers.render_one` calls before its pool starts."""
    if not applies(cfg):
        return None
    return ensure(store, cfg, sorted({c.country for c in codes}), jobs=jobs, log=log)


def build_stale(p: Plan, cfg, jobs: int | None = None, log=print, countries=None) -> Plan:
    """Build a plan's stale entries - the world and sea entries first, then each stale country (of ``countries``,
    default every one planned) in at most ``jobs`` processes, largest first."""
    from concurrent.futures import ProcessPoolExecutor, as_completed

    wanted = set(p.countries) if countries is None else {name for name, cp in p.countries.items()
                                                         if cp.iso3 in set(countries)}
    stale = sorted((p.countries[i] for i in p.stale if i in wanted), key=lambda cp: -_cost(p.root, cp))
    if not (p.world_stale or p.sea_stale or stale):
        return p
    log(f"store: {'world ' if p.world_stale else ''}{'sea ' if p.sea_stale else ''}"
        f"{len(stale)} countries stale in {p.root}")
    if p.world_stale or p.sea_stale:
        t = time.perf_counter()
        _build_world_entries(cfg, p.root, p.world if p.world_stale else None,
                             p.sea if (p.sea_stale or p.world_stale) else None)
        p.world_stale = p.sea_stale = False
        log(f"store: world entries built in {time.perf_counter() - t:.0f} s")
    if not stale:
        return p
    jobs = max(1, min(jobs or 1, len(stale)))
    t = time.perf_counter()
    args = [(cfg, str(p.root), cp.iso3, [c.value for c in cp.codes],
             {"country": cp.country, "supply": cp.supply, "disputed": cp.disputed, "panels": cp.panels}, cp.stale,
             cp.entry) for cp in stale]

    def done_line(done, iso3, secs):
        return (f"store: [{time.perf_counter() - t:6.0f} s] {done}/{len(args)} {iso3} "
                + " ".join(f"{k} {v:.0f} s" for k, v in secs.items()))

    if jobs == 1:
        for done, a in enumerate(args, start=1):
            log(done_line(done, a[6], build_country_entries(*a)))
    else:
        with ProcessPoolExecutor(max_workers=jobs) as pool:
            futures = {pool.submit(build_country_entries, *a): a[6] for a in args}
            for done, future in enumerate(as_completed(futures), start=1):
                log(done_line(done, futures[future], future.result()))
    for cp in stale:
        cp.stale = []
    return p
LOCATOR_FLOOR_ALGORITHM_VERSION = 1   # bump when how a listed card's locator is widened changes
LOCATOR_FLOOR_FILE = "locator_floor_cards.tsv"
LOCATOR_FLOOR_COLUMNS = ("code", "main_km", "locator_km", "measured")
_LOCATOR_FLOOR_TABLES: dict = {}


def locator_floor_path(cfg) -> Path:
    """`locator_floor_cards.tsv`, beside the run's notes file (`assets/notes/`)."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / LOCATOR_FLOOR_FILE


def load_locator_floor(path: Path) -> dict[str, dict[str, str]]:
    """``code -> row``; empty where there is no table. Refuses other columns and a code listed twice."""
    import csv

    path = Path(path)
    if not path.is_file():
        return {}
    with open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        if tuple(reader.fieldnames or ()) != LOCATOR_FLOOR_COLUMNS:
            raise ValueError(f"{path}: columns {reader.fieldnames}, expected {list(LOCATOR_FLOOR_COLUMNS)}")
        rows: dict[str, dict[str, str]] = {}
        for row in reader:
            code = (row["code"] or "").strip()
            if not code:
                continue
            if code in rows:
                raise ValueError(f"{path}: {code} listed twice")
            rows[code] = row
    return rows


def locator_floor_cards(cfg) -> dict[str, dict[str, str]]:
    """The run's `locator_floor_cards.tsv`, read once per process per path (the lists are read live, never stored)."""
    path = locator_floor_path(cfg)
    stamp = (str(path), path.stat().st_mtime_ns if path.is_file() else None)
    if stamp not in _LOCATOR_FLOOR_TABLES:
        _LOCATOR_FLOOR_TABLES.clear()
        _LOCATOR_FLOOR_TABLES[stamp] = load_locator_floor(path)
    return _LOCATOR_FLOOR_TABLES[stamp]


def locator_floor_main_m(cfg, code: str, extent) -> float | None:
    """The main canvas's width that floors this card's locator (`locator_extent_m`'s ``main_width_m``), for a card
    `locator_floor_cards.tsv` lists; None for every other card, whose locator is then drawn as before, and on an engine
    with no run configuration (a test's stand-in)."""
    if cfg is None or code not in locator_floor_cards(cfg):
        return None
    return float(extent[2] - extent[0])


def locator_floor_component() -> dict:
    """What keys a listed card's locator floor: the rule's version and its constant."""
    return {"algorithm": LOCATOR_FLOOR_ALGORITHM_VERSION, "share": LOCATOR_MAIN_FLOOR}


def own_card_parts(store, cfg, code) -> list:
    """The components this module adds to a card's `datastamp.DatasetStamp.parts`, for the rules whose list or test
    lives here and in `src/workers.py`: ``locator_floor`` on a card `locator_floor_cards.tsv` lists (`MAP_PARTS`),
    ``sea_land`` on a subdivision card the sea-at-least-land guard leaves untinted (`workers.sea_test_turns_off`,
    `SUPPLY_PARTS`: the stored card's ``eez`` flag moves), ``sea_tint`` on a card `sea_tint_cards.tsv` lists
    (`MAP_PARTS`), ``zone_borders`` on a card `zone_border_maps.tsv` lists (`MAP_PARTS`; its frame's base draws them,
    so the base's key holds it too), ``map_part`` on a second-level card framed on its part of the country (`mapparts.component`,
    `MAP_PARTS`), ``zone_coast`` on a card `zone_coast_maps.tsv` lists (`MAP_PARTS`, its base too), ``gap_ground`` and
    ``gap_ground_panel`` on a card `gap_ground_cards.tsv` lists for its main map or its detail panel
    (`gapground.component`, `MAP_PARTS`), ``gap_rim`` on one it lists for its own rim (`MAP_PARTS`), ``tap_lakes`` on a card of a country drawn in parts whose tap map
    `added_lakes.tsv` lists (`SUPPLY_PARTS`: the entry stores those lakes too), ``gap_strips`` and ``gap_strips_panel``
    on a card `gap_strip_cards.tsv` lists
    for them (`gapstrips.component`, `MAP_PARTS`), ``own_regions`` on a card `own_region_cards.tsv` lists (`MAP_PARTS`).
    Empty on every other card, whose key is unchanged."""
    from . import gapground, gapstrips, mapparts, ownregions, seatint, workers, zoneborders, zonecoast

    out = []
    if code.value in locator_floor_cards(cfg):
        out.append(("locator_floor", locator_floor_component()))
    if workers.sea_test_turns_off(store, cfg, code):
        out.append(("sea_land", {"algorithm": workers.SEA_LAND_ALGORITHM_VERSION}))
    if workers.archipelago_tint(cfg, code):
        # A subdivision of a country `archipelago_sea_countries.tsv` lists tints its country's waters, framed as before
        # (`SUPPLY_PARTS`: the stored card's ``eez`` and ``tint_only`` flags move).
        from . import archipelagosea

        out.append(("archipelago_sea", {"algorithm": archipelagosea.ALGORITHM_VERSION,
                                        "min_ratio": archipelagosea.MIN_RATIO}))
    if code.value in seatint.cards(cfg):
        # A card whose main map leaves its sea tint off (ruled 2026-12-19): the drawing alone moves, the store's flags
        # and the canvas stay. In its frame's base too, which draws the tint.
        out.append(("sea_tint", {"algorithm": seatint.ALGORITHM_VERSION}))
    if code.value in zoneborders.cards(cfg):
        out.append(("zone_borders", zoneborders.component()))
    if code.value in zonecoast.cards(cfg):
        out.append(("zone_coast", zonecoast.component(cfg)))
    ground = gapground.cards(cfg).get(code.value)
    if ground is not None:
        # The parts of the gap kept as ground (`src/gapground.py`): the main map's in its frame's base too.
        if ground["main"]:
            out.append(("gap_ground", gapground.component(ground["main"])))
        if ground["panel"]:
            out.append(("gap_ground_panel", gapground.component(ground["panel"])))
        if ground["rim"]:                   # left out of the main map, so of its frame's base, and of the panel
            out.append(("gap_rim", gapground.component(ground["rim"])))
    strips = gapstrips.cards(cfg).get(code.value, ())
    # The strips no unit holds in the sibling fill (`src/gapstrips.py`): the main map's in its frame's base too.
    if "main" in strips:
        out.append(("gap_strips", gapstrips.component(cfg, code.country)))
    if "panel" in strips:
        out.append(("gap_strips_panel", gapstrips.component(cfg, code.country)))
    if code.value in ownregions.cards(cfg):
        out.append(("own_regions", ownregions.component()))
    part = mapparts.component(store, code)
    if part is not None:
        out.append(("map_part", part))
        lakes = _tap_lakes_component(store, mapparts.country_stem(code.country))
        if lakes is not None:
            out.append(("tap_lakes", lakes))
    return out


def _tap_lakes_component(store, stem: str) -> str | None:
    """`datastamp.added_lakes_component` of a divided country's tap map, once per store; None where it lists no lake."""
    from . import datastamp

    memo = store.__dict__.setdefault("_tap_lakes_keys", {})
    if stem not in memo:
        memo[stem] = datastamp.added_lakes_component(store, stem) if store.added_lakes_for(stem) else None
    return memo[stem]


# --- the command --------------------------------------------------------------------------------------------

def _status(p: Plan) -> int:
    def size(path: Path) -> int:
        return path.stat().st_size if path.exists() else 0

    total = size(entry_path(p.root, "world")) + size(entry_path(p.root, "sea"))
    for name, cp in p.countries.items():
        for kind in ("country", "supply", "disputed"):
            total += size(entry_path(p.root, kind, name))
        for code in cp.panels:
            total += size(entry_path(p.root, "panel", code))
    print(f"{p.root}: world {'stale' if p.world_stale else 'fresh'}, sea {'stale' if p.sea_stale else 'fresh'}; "
          f"{len(p.countries) - len(p.stale)} of {len(p.countries)} entry sets fresh (countries, defunct cards; panels with their country); {total / 1e9:.2f} GB")
    for name in p.stale:
        print(f"  {name}: {', '.join(p.countries[name].stale)} stale")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="prepared", description=__doc__.split("\n")[0])
    ap.add_argument("--build", action="store_true", help="build every stale entry")
    ap.add_argument("--status", action="store_true", help="what is built, and what is stale")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--config", type=datasets.resolve, default=Path("config.toml"))
    ap.add_argument("--eez", type=datasets.resolve, default=datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip"),
                    help="the EEZ dataset a world run renders with (every render passes it)")
    ap.add_argument("iso3", nargs="*", help="only these countries (default: every country of a world run)")
    args = ap.parse_args(argv)
    if args.build == args.status:
        ap.error("one of --build, --status")
    from dataclasses import replace

    from . import workers
    from .config import RunConfig

    cfg = replace(RunConfig.load(args.config), eez_path=args.eez, allow_download=False)
    store = workers.store_for(cfg)
    countries = args.iso3 or list(store.level0_codes())
    if args.status:
        return _status(plan(store, cfg, countries))
    t0 = time.perf_counter()
    p = ensure(store, cfg, countries, jobs=args.jobs)
    print(f"store built in {time.perf_counter() - t0:.0f} s")
    return _status(p)


if __name__ == "__main__":
    # Run as `python -m src.prepared`: hand over to the module proper, so the entries' classes pickle under
    # `src.prepared` rather than `__main__`, and the pool's workers find them.
    from src import prepared as _prepared

    raise SystemExit(_prepared.main())

