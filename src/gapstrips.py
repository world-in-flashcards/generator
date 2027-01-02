"""The strips of a second-level map that no unit holds, in the country's own fill.

Two datasets draw one border, or one coast, differently, so along it a thin strip lies inside the country's outline and
in none of its units: Bangladesh's western border on its districts' maps. It belongs to the gap a second-level map draws
grey (`engine.Card.land_layers`), and grey is the fill of foreign land. **On a listed card the strips take the sibling
fill, like the rest of the country** (ruled 2026-12-28 by Jens Nordmark (@nordmarj), amending the rule of 2026-12-08 that
ground no second-level unit holds is a grey gap).

**What is ground of its own stays grey** (`grey_rows`): the first-level cards and the ground of no card that
`second_level_gaps.tsv` lists (Brussels on Belgium's provinces), every other part of the gap in such a first-level
card's ground (Menorca and Ibiza on Spain's), and every part `gap_ground_cards.tsv` names for a card of the tier. The
strips are kept and left out where they were: only their colour changes. The detail panel follows the main map; the
locator draws all land in one fill.

**On the maps of other areas joined from a dataset's units** (`boundaries.TIER_JOINED`) the rest of the country is grey
(ruled 2026-12-31 by Jens Nordmark (@nordmarj)), and a strip beside it or beside another country is grey with it
(`beside_land`): Germany's border with France beside the Palatinate. A strip that touches only the cards and the sea
keeps their fill: the Thames between Essex and Kent. No list decides it: every such card's key carries the rule
(`boundaries.JOINED_REST_VERSION`).

**The list decides**: only a card `gap_strip_cards.tsv` lists is drawn so (`engine.Card.strips_filled`), and only its key
carries the rule (`prepared.own_card_parts`): ``gap_strips`` where the main map shows a strip, which its frame's base and
question maps draw too, ``gap_strips_panel`` where the detail panel does. ``main`` and ``panel`` hold the strips' ground
there in square pixels, ``largest_km2`` the largest part shown. The measurement never asks the list, so a listed card
stays listed when it is measured again. Rerun after anything that moves a canvas, a unit or the gaps:

    uv run --no-sync python -m src.gapstrips --cards [--apply] [--jobs 6] [--only CODE ...]
"""

from __future__ import annotations

import argparse
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from . import maplist

CARDS_FILE = "gap_strip_cards.tsv"
COLUMNS = ("code", "main", "panel", "largest_km2", "measured")
# Bump when how a listed card is drawn, or which parts stay grey, changes.
ALGORITHM_VERSION = 1
# The least a row's figure can hold: a canvas showing less of a strip than this shows none of it.
MIN_PX2 = 0.05
# A part this near other land touches it (degrees: a metre).
TOUCH_DEG = 1e-5

_CACHE: dict = {}


def table_path(cfg) -> Path:
    """`gap_strip_cards.tsv`, beside the run's master file of note text (`assets/notes/`)."""
    return maplist.path(cfg, CARDS_FILE)


def cards(cfg) -> dict[str, frozenset]:
    """``code -> the canvases ("main", "panel") that show a strip``, read once per table path."""
    if cfg is None:
        return {}
    path = table_path(cfg)
    if path not in _CACHE:
        _CACHE[path] = {code: frozenset(which for which in ("main", "panel") if row[which])
                        for code, row in maplist.load(path, COLUMNS).items()}
    return _CACHE[path]


def named_points(cfg, iso3: str) -> tuple:
    """The points `gap_ground_cards.tsv` names for any second-level card of a country, sorted."""
    from . import gapground, secondlevel

    units = secondlevel.units()
    return tuple(sorted({point for code, at in gapground.cards(cfg).items()
                         if code in units and units[code].country == iso3
                         for which in ("main", "panel") for point in at[which]}))


def component(cfg, iso3: str) -> dict:
    """What a listed map's key holds: the rule's version and the parts of the gap that stay grey by name."""
    return {"algorithm": ALGORITHM_VERSION, "grey": [list(p) for p in named_points(cfg, iso3)]}


def grey_rows(card) -> frozenset:
    """The rows of a second-level card's gap that are ground of their own, and stay grey."""
    import shapely

    from . import secondlevel

    memo = card.eng.__dict__.setdefault("_grey_gap_rows", {})
    if card.entry not in memo:
        full, rows = card.sc.gap_full, set(card.listed_gap_rows())
        listed = [gap for gap in secondlevel.gaps_of(card.iso3) if gap.is_card]
        ground = card.eng.gap_units(card.iso3) if listed else {}
        for gap in listed:
            held = shapely.make_valid(ground[gap.key])
            shapely.prepare(held)
            rows |= set(secondlevel.gap_parts_within(full, held))
        rows |= {row for row in secondlevel.gap_parts_listed(full, named_points(card.eng.cfg, card.iso3))
                 if row is not None}
        memo[card.entry] = frozenset(int(row) for row in rows)
    return memo[card.entry]


def _gap_box(card) -> tuple:
    """The box round a tier's gap within which `_other_land` looks, in degrees."""
    import numpy as np
    import shapely

    x0, y0, x1, y1 = shapely.total_bounds(np.asarray(card.sc.gap_full, dtype=object))
    return x0 - 0.1, y0 - 0.1, x1 + 0.1, y1 + 0.1


def _world_near(card) -> tuple:
    """``(level, rows left out, indices)`` of the world layer's finest parts about the gap (`_gap_box`): all that can meet
    it, and a few beside. Asked for by every map that tells its strips by them, so its record holds the read
    (`src/worldreads.py`), the land itself being kept for the process."""
    import numpy as np
    from wif_map import store

    from . import worldreads

    world, cut = card.eng.entries.world.countries, card.pc.world_cut
    replaced = set(card.pc.world_drop) | (set(cut.labels) if cut is not None else set())
    out = np.asarray([i for i, label in enumerate(world.labels) if label in replaced], dtype=np.int64)
    x0, y0, x1, y1 = _gap_box(card)
    lon, lat = (x0 + x1) / 2, (y0 + y1) / 2
    edge = np.linspace(0.0, 1.0, 41)
    ring = np.concatenate([np.column_stack([x0 + edge * (x1 - x0), np.full(41, y)]) for y in (y0, y1)]
                          + [np.column_stack([np.full(41, x), y0 + edge * (y1 - y0)]) for x in (x0, x1)])
    # The farthest the box reaches from its centre, and a margin over what its edge's sampling misses.
    reach = float(store.bbox_distance_km(np.column_stack([ring, ring]), lon, lat).max()) * 1.05 + 20.0
    parts = world.levels[0]
    with worldreads.dropping(world, out, canvas=False):
        idx = store.cull(parts, lon, lat, reach)
    return parts, out, idx[~np.isin(parts.part_row[idx], out)]


def _other_land(card, near_world: tuple) -> list:
    """The polygons of the land round a tier of joined cards that is no card's: the rest of its country and the other
    countries, from the prepared entries at their finest level, in longitude and latitude, near the gap only.
    ``near_world``: `_world_near`."""
    import numpy as np
    import shapely

    from .boundaries import UNION_REST_SUFFIX

    from wif_map import store

    siblings, cut = card.pc.siblings, card.pc.world_cut
    layers = [(siblings, [label == card.iso3 + UNION_REST_SUFFIX for label in siblings.labels])]
    if cut is not None:
        layers.append((cut, [True] * len(cut.labels)))
    near = shapely.box(*_gap_box(card))
    coords, rings, parts_at = store.gather(near_world[0], near_world[2])
    polys = shapely.from_ragged_array(shapely.GeometryType.POLYGON, coords, (rings, parts_at)) if len(coords) else \
        np.zeros(0, dtype=object)
    out = list(polys[shapely.intersects(polys, near)])
    for layer, wanted in layers:
        parts = layer.levels[0]
        polys = shapely.from_ragged_array(shapely.GeometryType.POLYGON, parts.coords,
                                          (parts.ring_offsets, parts.part_offsets))
        polys = polys[np.asarray(wanted, dtype=bool)[parts.part_row]]
        out += list(polys[shapely.intersects(polys, near)])
    return out


def beside_land(card, rows) -> frozenset:
    """Those of ``rows`` of a joined card's gap that touch land no card of its tier holds (`_other_land`). A part is
    decided once a process, at full detail, so every canvas gives it one colour."""
    import numpy as np
    import shapely
    from wif_map import store

    memo = card.eng.__dict__.setdefault("_gap_beside_land", {}).setdefault(card.entry, {"land": None, "rows": {}})
    near_world = _world_near(card)
    new = sorted({int(row) for row in rows} - set(memo["rows"]))
    if new:
        if memo["land"] is None:
            memo["land"] = _other_land(card, near_world)
        tree = shapely.STRtree(np.asarray([card.sc.gap_full[row] for row in new], dtype=object))
        reach = 2 * store.tolerance_deg(0) + TOUCH_DEG       # both outlines may be simplified to the finest level
        beside = {int(k) for land in memo["land"] for k in tree.query(land, predicate="dwithin", distance=reach)}
        memo["rows"].update({row: k in beside for k, row in enumerate(new)})
    return frozenset(int(row) for row in rows if memo["rows"][int(row)])


def strips_on(card, view) -> dict[int, float]:
    """``row -> px2`` of the strips a canvas shows."""
    import numpy as np
    import shapely

    if card.sc.gap_parts is None:
        return {}
    polys, rows = card.gap_polys(view)
    if not len(rows):
        return {}
    shown = np.asarray(sorted(set(card.gap_keep(view, rows)) - grey_rows(card)), dtype=np.int64)
    mine = np.isin(rows, shown)
    out: dict = {}
    if mine.any():
        area = shapely.area(shapely.intersection(shapely.make_valid(polys[mine]), shapely.box(*view.extent)))
        for row, px2 in zip(rows[mine], area / view.mpp ** 2):
            out[int(row)] = out.get(int(row), 0.0) + float(px2)
    return {row: px2 for row, px2 in out.items() if px2 > 0}


def measure_card(card, plan, day: str, seen: dict) -> dict | None:
    """The card's row, or None; ``seen`` holds the main canvases measured, which a frame's cards share."""
    from . import maprules

    found = {"main": {}, "panel": {}}
    for name, view in maprules._views(card, plan):
        if name == "panel" and card.wrap_panel:
            continue                    # drawn from its own entry, the gap in the country's fill already
        key = (name, view.crs, tuple(view.extent), plan["eez"])
        if key not in seen:
            seen[key] = strips_on(card, view)
        found[name] = seen[key]
    cell = {name: f"{sum(rows.values()):.1f}" if sum(rows.values()) >= MIN_PX2 else "" for name, rows in found.items()}
    if not any(cell.values()):
        return None
    area = card.sc.gap_parts.area_m2
    largest = max(area[row] for name, rows in found.items() if cell[name] for row in rows) / 1e6
    return {"code": card.code, **cell, "largest_km2": f"{largest:.2f}", "measured": day}


def _batch(args) -> list:
    """``[(code, row or None, error)]`` for the cards of one country, which share one gap."""
    cfg, codes, day = args
    from . import engine

    eng = engine.engine_for(cfg)
    seen, out = {}, []
    for rc in codes:
        try:
            card = engine.Card(eng, rc)
            with engine._centroid_memo():
                out.append((rc.value, measure_card(card, card.decide(), day, seen), None))
        except Exception as exc:  # noqa: BLE001 - reported, never silent
            out.append((rc.value, None, f"{type(exc).__name__}: {exc}"))
    return out


def measure(cfg, codes: list, jobs: int) -> tuple[dict, list]:
    """``code -> row`` for the second-level cards that show a strip, and the errors."""
    batches: dict = {}
    for rc in codes:
        batches.setdefault(rc.country, []).append(rc)
    day = time.strftime("%Y-%m-%d")
    found, errors, done = {}, [], 0
    work = [(cfg, b, day) for b in sorted(batches.values(), key=len, reverse=True)]
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        for future in as_completed([pool.submit(_batch, w) for w in work]):
            for code, row, error in future.result():
                done += 1
                if row is not None:
                    found[code] = row
                if error:
                    errors.append((code, error))
            print(f"  {done}/{len(codes)} cards measured", flush=True)
    return found, errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="gapstrips", description=__doc__.split("\n")[0])
    maplist.arguments(ap)
    args = ap.parse_args(argv)
    if not args.cards:
        ap.error("--cards")
    from . import secondlevel

    return maplist.run(args, CARDS_FILE, COLUMNS, measure, lambda code: secondlevel.is_unit(code.value))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
