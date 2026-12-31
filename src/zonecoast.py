"""The sea zones' landward edge: a copy of the coast, told apart from the waters' outer limit and from a reef's edge.

Marine Regions draws its zones down to the shore, on a coastline of its own, coarser than the land a map draws. The
renderer hides that edge only where the land covers it (`wif_map.engine.seaside_lines`), so where the two coasts part it
shows as a maritime border in the bays and round the islands. **The landward edge is the outline of what the zones leave
out**: the world less the union of every zone falls into parts, and each is one of four:

- **high seas**, at least `HIGH_SEAS_KM2` and mostly without land: its outline is the zones' outer limit;
- **a crack** between two zones whose shared border the dataset draws twice: a border, on its own (`is_crack`) or open on
  the land the border ends at, from which it is cut (`cracks`): else its two sides, however far out they run, are the
  land's outline;
- **a reef or a bank** the zones are drawn round, with no land in it and most of its edge farther than `COAST_KM` from any
  land: no copy of a coast. `zone_reefs.tsv` lists them, a point and the figures each, measured against Natural Earth's
  land and Overture's (`--reefs`), which knows the islets the first leaves out;
- **land**, everything else: its outline is a coast copied, river mouths and all.

A card whose waters are drawn as a line and not tinted has a second copy: those waters reach in behind the zone's baseline
to the country's own outline, coarser than its subdivisions' (`engine.Card.copied_coasts` adds it).

On a listed map the borders are drawn less what runs along the last kind's outline (`engine.Card.sea_border_lines`), so
the outer limits, the borders between zones and the reefs stay. A border between two zones ends within `SAME_LINE_PX` of
the coast, and is drawn whole up to there. **The rule draws a card's borders alone, never its tint**,
whose edge is the tint's own. Lists as elsewhere: only a card or a question map `zone_coast_maps.tsv` names applies it and
carries it in its key (`prepared.own_card_parts`, ``zone_coast``). **A list that is not there is a rule switched off**, and
`--apply` makes none unless `--switch-on` is given.

    uv run --no-sync python -m src.zonecoast --reefs [--apply]
    uv run --no-sync python -m src.zonecoast --cards [--apply [--switch-on]] [--jobs 6] [--only CODE ...]
"""

from __future__ import annotations

import argparse
import csv
import math
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from . import datasets

LIST_FILE = "zone_coast_maps.tsv"
COLUMNS = ("kind", "map", "px", "measured")
CARD, QUESTION = "card", "question"
REEFS_FILE = "zone_reefs.tsv"
REEF_COLUMNS = ("lon", "lat", "km2", "edge_km", "near_land", "measured")
# Bump when what a listed map draws changes; the parts themselves are in the entry's key.
ALGORITHM_VERSION = 2
ENTRY = "zone_coast"
ENTRY_VERSION = 3
# A part of the world outside every zone this large and mostly without land is the high seas: the smallest is 1,438 km2,
# the largest other part without land 389 km2 (Marine Regions v12).
HIGH_SEAS_KM2 = 1000.0
HIGH_SEAS_LAND = 0.5
# A crack is this narrow (twice its area over its outline) and this far from round (4 pi area / outline squared).
CRACK_KM = 0.3
CRACK_ROUND = 0.02
# An edge this near land follows it: a nautical mile. 87 % of the zones' landward edge lies nearer, most of it within
# 0.25 km; and a part most of whose edge lies farther is a reef.
COAST_KM = 1.852
# How far a reef's point, rounded to five decimals, can lie from its part, in degrees.
POINT_DEG = 2e-5
# A border this near a copied coast on the canvas is that coast, in pixels: the two are simplified apart. What is left of
# a border cut there is a crumb of the coast below `CRUMB_PX`, unless water of two zones lies beside it; a line that was
# never cut stays however short.
SAME_LINE_PX = 2.0
CRUMB_PX = 12.0
# How far to each side of a line its waters are looked for, in pixels.
ASIDE_PX = (0.25, 0.5, 1.0)
# The least border, in pixels, the rule takes from a map that lists it.
MIN_PX = 20.0

_CACHE: dict = {}
# `off_coast`'s answers kept at once, per process: memory only, never a result.
DRAWN_KEPT = 64
_DRAWN: dict = {}


def _table(cfg, name: str) -> Path:
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / name


def table_path(cfg) -> Path:
    """`zone_coast_maps.tsv`, beside the run's master file of note text (`assets/notes/`)."""
    return _table(cfg, LIST_FILE)


def reefs_path(cfg) -> Path:
    return _table(cfg, REEFS_FILE)


def _rows(path: Path, columns: tuple) -> list[dict[str, str]]:
    path = Path(path)
    if not path.is_file():
        return []
    with open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        if tuple(reader.fieldnames or ()) != columns:
            raise ValueError(f"{path}: columns {reader.fieldnames}, expected {list(columns)}")
        return list(reader)


def load(path: Path) -> dict[tuple[str, str], dict[str, str]]:
    """``(kind, map) -> row``; empty where there is no table. Read strictly: the columns, the kinds, no map twice."""
    rows: dict = {}
    for row in _rows(path, COLUMNS):
        key = (row["kind"], row["map"])
        if key[0] not in (CARD, QUESTION) or not key[1] or key in rows:
            raise ValueError(f"{path}: {key} is no card and no question map, or is listed twice")
        rows[key] = row
    return rows


def load_reefs(path: Path) -> list[tuple[float, float]]:
    """The points of `zone_reefs.tsv`."""
    out = [(float(row["lon"]), float(row["lat"])) for row in _rows(path, REEF_COLUMNS)]
    if len(set(out)) != len(out) or any(not (-180 <= x <= 180 and -90 <= y <= 90) for x, y in out):
        raise ValueError(f"{path}: a point listed twice, or no longitude and latitude")
    return out


def _write(path: Path, columns: tuple, rows: list[dict]) -> None:
    from . import safewrite

    safewrite.write_text(Path(path), "\t".join(columns) + "\n" + "".join(
        "\t".join(str(row[c]) for c in columns) + "\n" for row in rows))


def _listed(cfg, kind: str) -> frozenset:
    if cfg is None:
        return frozenset()
    path = table_path(cfg)
    if path not in _CACHE:
        _CACHE[path] = frozenset(load(path))
    return frozenset(name for k, name in _CACHE[path] if k == kind)


def cards(cfg) -> frozenset:
    """The listed cards, the table read once per path. Empty without a run configuration."""
    return _listed(cfg, CARD)


def questions(cfg) -> frozenset:
    """The stems of the listed question maps."""
    return _listed(cfg, QUESTION)


def component(cfg) -> dict:
    """What a listed map's key holds: the rule, and the reefs that stay. The zones are in every map's key already, in the
    sea entry's digest."""
    from . import prepared

    return {"algorithm": ALGORITHM_VERSION, "entry": ENTRY_VERSION, "same_line_px": [SAME_LINE_PX, CRUMB_PX],
            "reefs": prepared._digest([list(p) for p in load_reefs(reefs_path(cfg))])}


# --- the parts the zones leave out ------------------------------------------------------------------------------

def is_crack(km2: float, edge_km: float) -> bool:
    """Whether a part is a crack between two zones: thin, and far from round."""
    return (edge_km > 0 and 2.0 * km2 / edge_km < CRACK_KM
            and 4.0 * math.pi * km2 / edge_km ** 2 < CRACK_ROUND)


def cracks(zones) -> list:
    """The ground within `CRACK_KM` of two zones both, along every border two of them share: what lies there and in
    neither is the crack between them. In lon/lat, each stretch measured on a plane of its own latitude."""
    import numpy as np
    import shapely
    from shapely.strtree import STRtree

    pieces, owner = [], []
    for i, zone in enumerate(zones):
        own = _pieces(np.asarray([zone], dtype=object), step=0.25)
        pieces += own
        owner += [i] * len(own)
    if not pieces:
        return []
    pieces, owner = np.asarray(pieces, dtype=object), np.asarray(owner)
    bounds = shapely.bounds(pieces)
    narrow = np.cos(np.radians(np.minimum(np.abs(bounds[:, [1, 3]]).max(axis=1), 89.0)))
    reach = CRACK_KM / 111.2
    a, b = STRtree(pieces).query(pieces, predicate="dwithin", distance=reach / narrow)
    pair = owner[a] < owner[b]
    out = []
    for i, j in zip(a[pair], b[pair]):
        k = narrow[i]
        one, other = (shapely.buffer(shapely.transform(pieces[n], lambda xy: xy * (k, 1.0)), reach, quad_segs=4)
                      for n in (i, j))
        both = shapely.intersection(one, other)
        if not both.is_empty:
            out.append(shapely.transform(both, lambda xy: xy / (k, 1.0)))
    return out


def without_cracks(parts: list, zones) -> list:
    """The parts, each less the cracks between two zones that open on it, and what is left of it apart."""
    import numpy as np
    import shapely
    from shapely.strtree import STRtree

    found = np.asarray(cracks(zones), dtype=object)
    if not len(found):
        return parts
    tree = STRtree(found)
    out = []
    for part in parts:
        near = tree.query(part, predicate="intersects")
        left = shapely.difference(part, shapely.union_all(found[near])) if len(near) else part
        out += [g for g in shapely.get_parts(left) if g.geom_type == "Polygon" and not g.is_empty]
    return out


def left_out(zones, land) -> list[tuple]:
    """``[(part, km2, edge km, land's share)]``: the parts of the world outside every zone, the high seas and the cracks
    apart, and no crack left on a part it opens on (`without_cracks`). ``land`` is polygons; the share is measured only where it decides (a part of `HIGH_SEAS_KM2`), else None."""
    import numpy as np
    import shapely
    from pyproj import Geod
    from shapely.strtree import STRtree

    geod = Geod(ellps="WGS84")
    zones = shapely.make_valid(np.asarray(zones, dtype=object))
    parts = without_cracks([p for p in shapely.get_parts(shapely.difference(
        shapely.box(-180, -90, 180, 90), shapely.union_all(zones))) if p.geom_type == "Polygon"], zones)
    tree = STRtree(land)
    out = []
    for part in parts:
        km2, edge = (abs(v) for v in geod.geometry_area_perimeter(part))
        km2, edge = km2 / 1e6, sum(geod.geometry_length(r) for r in (part.exterior, *part.interiors)) / 1e3
        share = None
        if km2 >= HIGH_SEAS_KM2:
            held = sum(abs(geod.geometry_area_perimeter(shapely.intersection(land[j], part))[0]) / 1e6
                       for j in tree.query(part, predicate="intersects"))
            share = held / km2
            if share < HIGH_SEAS_LAND:
                continue
        if not is_crack(km2, edge):
            out.append((part, km2, edge, share))
    return out


def _land(store) -> list:
    """Natural Earth's land, polygon by polygon."""
    import shapely

    return [p for g in store.countries().geometry.values if g is not None
            for p in shapely.get_parts(shapely.make_valid(g)) if p.geom_type == "Polygon"]


def _zones(store) -> list:
    """Every polygon of the zone file, the disputed and the joint waters with the rest."""
    store.eez()
    return [g for g in store._eez_all.geometry.values if g is not None and not g.is_empty]


def entry_key(sea_digest: str, cfg) -> dict:
    from . import prepared

    return prepared._keyed({"entry": ENTRY_VERSION, "sea_entry": sea_digest,
                            "reefs": prepared._digest([list(p) for p in load_reefs(reefs_path(cfg))])})


def coasts(parts: list, reefs: list) -> list:
    """The parts whose outline is a copied coast: all but the reefs', each the part nearest its point, which the table
    rounds to a metre. **Refuses** a point with no part there."""
    import numpy as np
    import shapely
    from shapely.strtree import STRtree

    tree = STRtree(parts)
    at, found = tree.query_nearest(shapely.points(np.asarray(reefs, dtype=float).reshape(-1, 2)),
                                   max_distance=POINT_DEG, all_matches=False)
    if len(set(at.tolist())) != len(reefs):
        lost = [reefs[i] for i in sorted(set(range(len(reefs))) - set(at.tolist()))][:5]
        raise LookupError(f"{REEFS_FILE} no longer matches the zones: no part holds {lost} "
                          "(measure again: python -m src.zonecoast --reefs)")
    kept = set(found.tolist())
    return [p for i, p in enumerate(parts) if i not in kept]


def build(store, cfg) -> dict:
    """``layer``, the parts whose outline is a copied coast, and ``waters``, every zone of the file, the waters two
    countries claim with the rest (`off_coast` asks them what lies beside a border), as layers of the store's levels,
    built as the zones are."""
    from . import prepared as P

    reefs = load_reefs(reefs_path(cfg))
    if not reefs:
        raise FileNotFoundError(f"{reefs_path(cfg)}: measure it first (python -m src.zonecoast --reefs --apply)")
    zones = _zones(store)
    parts = coasts([part for part, *_ in left_out(zones, _land(store))], reefs)
    return {"layer": P.build_layer(ENTRY, list(range(len(parts))), parts, None, P.ALL_LEVELS),
            "waters": P.build_layer("zone_waters", list(range(len(zones))), zones, None, P.ALL_LEVELS)}


# --- the drawing ------------------------------------------------------------------------------------------------

def between_zones(line, waters, tree, mpp: float) -> bool:
    """Whether water of two zones lies beside a line, one on each side: a border between them, however short. A piece of
    coast has land on one side. Asked at three places along it and at `ASIDE_PX`, since a zone two countries claim can be
    a pixel wide there."""
    import numpy as np
    import shapely

    for at in (0.25, 0.5, 0.75):
        a, b = (shapely.get_coordinates(shapely.line_interpolate_point(line, t, normalized=True))[0]
                for t in (at - 0.05, at + 0.05))
        along = np.hypot(*(b - a))
        if not along:
            continue
        aside = np.array([a[1] - b[1], b[0] - a[0]]) / along * mpp
        for px in ASIDE_PX:
            one, other = (set(tree.query(shapely.Point((a + b) / 2 + s * px * aside), predicate="intersects").tolist())
                          for s in (1, -1))
            if any(i != j for i in one for j in other):
                return True
    return False


def off_coast(lines: list, copies, mpp: float, waters) -> list:
    """The borders less what runs along a copied coast's outline. ``waters`` is every zone on the canvas, the tinted ones
    and those two countries claim too: they tell a short border between two of them from a crumb of the coast. Each piece
    of a zone's outline is judged by itself, so what is cut at one shore drops nothing elsewhere. A country's regions share
    one canvas and so one answer, kept in memory under its every input (`DRAWN_KEPT`)."""
    import hashlib

    import numpy as np
    import shapely

    if not len(lines) or not len(copies):
        return lines
    h = hashlib.blake2b(repr(float(mpp)).encode("utf-8"))
    for part in (lines, copies, waters):
        h.update(b"|")
        for wkb in shapely.to_wkb(np.asarray(list(part), dtype=object)):
            h.update(wkb)
    key = h.digest()
    if key not in _DRAWN:
        if len(_DRAWN) >= DRAWN_KEPT:
            _DRAWN.clear()
        _DRAWN[key] = _off_coast(lines, copies, mpp, waters)
    return list(_DRAWN[key])


def _off_coast(lines: list, copies, mpp: float, waters) -> list:
    """`off_coast`, worked out."""
    import numpy as np
    import shapely

    along = shapely.union_all(shapely.buffer(shapely.boundary(np.asarray(copies, dtype=object)), SAME_LINE_PX * mpp,
                                             quad_segs=2))
    shapely.prepare(along)
    whole = [shapely.line_merge(g) if g.geom_type == "MultiLineString" else g for g in lines]
    pieces = shapely.get_parts(np.asarray(whole, dtype=object))
    pieces = pieces[shapely.length(pieces) > 0]
    waters = np.asarray(waters, dtype=object)
    tree = shapely.STRtree(waters)
    out = []
    for line, left in zip(pieces, shapely.difference(pieces, along)):
        if left.length >= line.length * (1.0 - 1e-9):
            out.append(line)
            continue
        left = shapely.line_merge(left) if left.geom_type == "MultiLineString" else left
        out += [g for g in shapely.get_parts(left)
                if g.length >= CRUMB_PX * mpp or (g.length and between_zones(g, waters, tree, mpp))]
    return out


# --- the measurement of the reefs --------------------------------------------------------------------------------

def _pieces(polygons, step: float | None = None) -> list:
    """The polygons' outlines in pieces of thirty vertices, for a tree; with ``step``, a vertex at least that often."""
    import shapely

    out = []
    for ring in shapely.get_rings(shapely.get_parts(polygons)):
        at = shapely.get_coordinates(ring if step is None else shapely.segmentize(ring, step))
        out += [shapely.LineString(at[i:i + 31]) for i in range(0, len(at) - 1, 30)]
    return out


def distance_km(points, pieces: list):
    """Each point's distance to the nearest piece, on a plane of its own latitude; infinite beyond about 0.4 degrees."""
    import numpy as np
    import shapely
    from shapely.strtree import STRtree

    out = np.full(len(points), np.inf)
    if not pieces:
        return out
    geoms, lines = shapely.points(points), np.asarray(pieces, dtype=object)
    at, near = STRtree(lines).query_nearest(geoms, max_distance=0.4, all_matches=False)
    foot = shapely.get_coordinates(shapely.line_interpolate_point(
        lines[near], shapely.line_locate_point(lines[near], geoms[at])))
    here = points[at]
    out[at] = np.hypot((foot[:, 0] - here[:, 0]) * np.cos(np.radians(here[:, 1])), foot[:, 1] - here[:, 1]) * 111.2
    return out


def overture_land(store, boxes) -> list:
    """Overture's `base` land (its islands, islets and coast) whose bounding box meets one of ``boxes``."""
    import duckdb
    import numpy as np
    import shapely
    from shapely.strtree import STRtree
    from wif_map import readers

    from . import boundaries

    where = readers.check_overture_base(store.overture_dir, "land", boundaries._release())
    source = f"read_parquet('{(where / '*.parquet').as_posix()}')"
    classes = ", ".join(f"'{c}'" for c in sorted(readers.OVERTURE_COAST_CLASSES))
    kept = f"subtype = '{readers.OVERTURE_COAST_SUBTYPE}' and class in ({classes})"
    con = duckdb.connect()
    con.execute("set threads = 2")
    con.execute("set enable_geoparquet_conversion = false")
    t = con.execute(f"select id, bbox.xmin x0, bbox.ymin y0, bbox.xmax x1, bbox.ymax y1 from {source} where {kept}"
                    ).fetchnumpy()
    own = shapely.box(*(np.asarray(t[c], dtype=float) for c in ("x0", "y0", "x1", "y1")))
    hit = np.unique(STRtree(boxes).query(own, predicate="intersects")[0])
    con.execute("create temp table wanted (id varchar)")
    for i in range(0, len(hit), 50000):
        ids = ", ".join("('" + str(v).replace("'", "''") + "')" for v in np.asarray(t["id"])[hit[i:i + 50000]])
        con.execute(f"insert into wanted values {ids}")
    rows = con.execute(f"select l.geometry from {source} l join wanted using (id) where {kept}").fetchall()
    return [g for g in shapely.get_parts(shapely.from_wkb([bytes(r[0]) for r in rows])) if g.geom_type == "Polygon"]


def reef_rows(parts: list, land: list, more_land, day: str) -> list[dict]:
    """`zone_reefs.tsv`'s rows: the parts with none of ``land`` in them and most of whose edge lies farther than `COAST_KM`
    from it and from ``more_land(boxes)``, the land a finer dataset has near them."""
    import numpy as np
    import shapely
    from shapely.strtree import STRtree

    tree = STRtree(land)
    empty = [row for row in parts if not len(tree.query(row[0], predicate="intersects"))]
    if not empty:
        return []
    geoms = np.asarray([row[0] for row in empty], dtype=object)
    at, own = shapely.get_coordinates(shapely.segmentize(shapely.boundary(geoms), 0.01), return_index=True)
    km = distance_km(at, _pieces(np.asarray(land, dtype=object)))
    far = np.unique(own[km > COAST_KM])
    boxes = shapely.buffer(shapely.envelope(geoms[far]), 0.05, cap_style="square", join_style="mitre")
    km = np.minimum(km, distance_km(at, _pieces(np.asarray(more_land(boxes), dtype=object)) if len(far) else []))
    step = np.zeros(len(at))
    follows = own[1:] == own[:-1]
    step[1:][follows] = (np.hypot((at[1:, 0] - at[:-1, 0]) * np.cos(np.radians(at[1:, 1])), at[1:, 1] - at[:-1, 1])
                         * 111.2)[follows]
    total = np.bincount(own, step, len(empty))
    near = np.bincount(own, step * (km <= COAST_KM), len(empty))
    out = []
    for i, (part, km2, edge, _share) in enumerate(empty):
        share = near[i] / total[i] if total[i] else 1.0
        if share < 0.5:
            p = part.representative_point()
            out.append({"lon": f"{p.x:.5f}", "lat": f"{p.y:.5f}", "km2": f"{km2:.2f}", "edge_km": f"{edge:.1f}",
                        "near_land": f"{share:.2f}", "measured": day})
    return sorted(out, key=lambda r: (float(r["lon"]), float(r["lat"])))


# --- the measurement of the maps ---------------------------------------------------------------------------------

def taken(card, view, plan: dict) -> float:
    """The pixels of border the rule takes from a canvas. Whether the card is listed changes nothing."""
    import shapely

    from . import engine

    land = [p for _role, layer, _rows, _keys in card.land_layers(view, plan["detached"]) for p in layer]
    land += list(card.target_drawn(view))
    cover = engine.seaside_cover(land, view.mpp)
    if cover is None:
        return 0.0
    canvas = shapely.box(*view.extent)
    lines = [g for g in shapely.intersection(engine.seaside_lines(card.zone_polys(view)[0], cover), canvas)
             if not g.is_empty]
    kept = off_coast(lines, card.copied_coasts(view), view.mpp, card.all_waters(view))
    union = [shapely.union_all(x).length if len(x) else 0.0 for x in (lines, kept)]
    return max(0.0, union[0] - union[1]) / view.mpp


def _card_batch(args) -> list:
    cfg, codes = args
    from . import engine

    eng = engine.engine_for(cfg)
    seen: dict = {}
    out = []
    for rc in codes:
        try:
            card = engine.Card(eng, rc)
            with engine._centroid_memo():
                plan = card.decide()
                main = plan["main"]
                key = (main.crs, main.extent, plan["eez"], plan["detached"], bool(card.card.get("sea_untinted")),
                       bool(card.card.get("unheld_borders")), rc.is_country and rc.value)
                if key not in seen:
                    seen[key] = taken(card, main, plan)
            out.append((rc.value, seen[key], None))
        except Exception as exc:  # noqa: BLE001 - reported, never silent
            out.append((rc.value, 0.0, f"{type(exc).__name__}: {exc}"))
    return out


def _question(args) -> tuple:
    """A question map's stem, on the view and the tiles the build recorded: the most any of its files loses."""
    import re

    job, view, files = args
    from . import engine, prepared as P, questionmaps

    try:
        _eng, card = questionmaps._engine_card(job)
        crs, extent, w, h = view
        main = P.View("main", crs, extent, (extent[2] - extent[0]) / w)
        views = [main]
        for name in files:
            tile = re.search(r"-q(\d+)-(\d+)-(\d+)\.svg$", name)
            if tile:
                _, box, tw, _ = questionmaps.tile_view(main, w, h, *map(int, tile.groups()))
                views.append(P.View("main", crs, box, (box[2] - box[0]) / tw))
        with engine._centroid_memo():
            return job.stem, max(taken(card, v, {"detached": False}) for v in views), None
    except Exception as exc:  # noqa: BLE001 - reported, never silent
        return job.stem, 0.0, f"{type(exc).__name__}: {exc}"


def measure(cfg, codes: list, question_work: list, jobs: int) -> tuple[dict, list]:
    """``(kind, map) -> px`` for every card and question map, and the errors."""
    batches: dict = {}
    for rc in codes:
        batches.setdefault(rc.country, []).append(rc)
    found: dict = {}
    errors: list = []
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        work = [pool.submit(_card_batch, (cfg, b)) for b in sorted(batches.values(), key=len, reverse=True)]
        asked = [pool.submit(_question, w) for w in question_work]
        for future in as_completed(work):
            for code, px, error in future.result():
                found[CARD, code] = px
                errors += [(code, error)] if error else []
        for future in as_completed(asked):
            stem, px, error = future.result()
            found[QUESTION, stem] = px
            errors += [(stem, error)] if error else []
    return found, errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="zonecoast", description=__doc__.split("\n")[0])
    ap.add_argument("--reefs", action="store_true", help="measure the parts that are a reef's or a bank's")
    ap.add_argument("--cards", action="store_true", help="measure every card and question map")
    ap.add_argument("--only", nargs="*", help="measure these cards only (a dry run)")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--apply", action="store_true", help="write the table; the maps' list only where there is one")
    ap.add_argument("--switch-on", action="store_true", help="with --cards --apply: make the maps' list where there is none")
    args = ap.parse_args(argv)
    if args.reefs == args.cards:
        ap.error("one of --reefs, --cards")
    if args.only and args.apply:
        ap.error("--only measures a few cards: never --apply")
    from dataclasses import replace

    from . import engine, overlaycards, zoneborders
    from .config import RunConfig

    t0 = time.time()
    day = time.strftime("%Y-%m-%d")
    cfg = RunConfig.load(Path("config.toml"))
    cfg = replace(cfg, eez_path=datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip"), allow_download=False)
    if args.reefs:
        from . import workers

        store = workers.store_for(cfg)
        land = _land(store)
        rows = reef_rows(left_out(_zones(store), land), land, lambda boxes: overture_land(store, boxes), day)
        print(f"[{time.time() - t0:.0f} s] {REEFS_FILE}: {len(rows)} reefs and banks, "
              f"{sum(float(r['edge_km']) for r in rows):,.0f} km of edge")
        if args.apply:
            _write(reefs_path(cfg), REEF_COLUMNS, rows)
            print(f"  wrote {reefs_path(cfg)}")
        return 0
    path = table_path(cfg)
    old = load(path)
    codes = overlaycards.world_codes(cfg)
    if args.only:
        codes = [c for c in codes if c.value in set(args.only)]
    work = [] if args.only else zoneborders.question_work(cfg, codes)
    engine.engine_for(cfg).zone_coast()       # built once here, not by every worker
    print(f"[{time.time() - t0:.0f} s] {len(codes)} cards, {len(work)} question maps", flush=True)
    found, errors = measure(cfg, codes, work, args.jobs)
    for name, error in sorted(errors):
        print(f"  error {name}: {error}")
    rows = {key: {"kind": key[0], "map": key[1], "px": f"{px:.0f}", "measured": day}
            for key, px in found.items() if px >= MIN_PX}
    print(f"[{time.time() - t0:.0f} s] {LIST_FILE}: {sum(k == CARD for k, _ in rows)} cards, "
          f"{sum(k == QUESTION for k, _ in rows)} question maps; {len(set(rows) - set(old))} to add, "
          f"{len(set(old) - set(rows))} to drop")
    if args.only:
        for key in sorted(found):
            print(f"  {key[1]}: {found[key]:.0f} px")
    if args.apply:
        if errors:
            print("  not written: errors above")
            return 1
        if not path.is_file() and not args.switch_on:
            print("  not written: no such table, so the rule is off; --switch-on makes it")
            return 0
        _write(path, COLUMNS, [rows[key] for key in sorted(rows)])
        load(path)
        print(f"  wrote {path}")
    return 1 if errors else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
