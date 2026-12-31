"""The parts of a country's gap that are ground, kept on the maps that lose them.

A subdivision card draws its country's gap: the ground of the country's outline that none of its units holds. Where the
gap meets the sea, the renderer leaves out a wide part of it (`wif_map.engine.Card.gap_keep`), as the crescent a
coarser coastline draws over water. **Two kinds of part are ground however wide they are and wherever the sea is:**

- **a part in the ground of a listed first-level card.** `second_level_gaps.tsv` lists a first-level card that no
  second-level unit holds with one point, which names one part of the gap; the card's other parts, its islands and
  exclaves, fell to the sea test: Menorca and Ibiza on the maps of Spain's provinces, Chongming in the panels of
  Shanghai's neighbours. A gap that is a first-level card is kept grey on every canvas (the rule of 2026-12-11 for the
  listed part);
- **a part the country's own units enclose**, next to none of whose edge is the country's outline (`ENCLOSED_SHARE`):
  no coast runs there, so there is no coastline to draw it wrongly. It must be dry land by Overture too (`LAND_SHARE`):
  a bay or a reservoir the units leave out, as Bahrain's Tubli Bay or Singapore's Seletar, is enclosed as well.
  Shanghai's farm in Dafeng lies inside Yancheng, and a sea zone drawn over newly reclaimed shore came near enough to
  make it water.

**A part a person ruled to be land is ground too** (`RULED`: `card_rulings.tsv`, rows `gap-ground`): a strip between two
datasets' outlines along a land border, wide enough on a canvas and near enough to the sea to be taken for water, as
the one between Greater Lomé and Ghana on Greater Lomé's detail panel. The row names the canvas and a point in it.

**A card's own rim is no ground, and is left out** (:func:`rims`). Where the country's outline is a coarser copy of the
coast a card is drawn with, the strip between the two is in the gap, and thin enough on a close map to be kept: a pale rim
round Easter Island. Such a part touches the ground of one card and of no other unit, lies whole within `RIM_REACH_M` of
that card's coast, has no other country within the same distance, and has more than `ENCLOSED_SHARE` of its edge on the
country's outline: a neighbour on the same island, an islet no unit holds and a strip along a land border stay. ``rim``
holds a point inside each such part the card's maps show. The cards of one tier share their maps, so a row leaves out the
rims of all of them, and `--apply` takes a tier's cards together.

Such a part of ``main`` or ``panel`` takes the gap's own fill and edge as before: grey on a second-level map, the sibling
fill on a first-level one. Its edge is not drawn heavier, as a listed part's is.

**The list decides**: only a card `gap_ground_cards.tsv` lists keeps them, or leaves a rim out (`engine.Card.gap_keep`),
and carries them in its key (`prepared.own_card_parts`: ``gap_ground`` for the main map, which its frame's base and
question maps draw too, ``gap_ground_panel`` for the detail panel, ``gap_rim`` for the rims left out of both). ``main`` and
``panel`` hold a point (lon lat) inside each part the renderer leaves out there and that covers at least `MIN_PX2`. The
measurement asks the renderer's own test, never the list, so a listed card stays listed when it is measured again. Rerun
after anything that moves a canvas, a unit or the gaps:

    uv run --no-sync python -m src.gapground --cards [--apply] [--jobs 6] [--only CODE ...]
    uv run --no-sync python -m src.gapground --rims [--report FILE] [--jobs 6] [--only CODE ... [--apply]]

``--cards`` keeps the rims a row names; ``--rims`` measures every first-level and other-area card, and writes a row only
for the cards ``--only`` names.
"""

from __future__ import annotations

import argparse
import csv
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Sequence

from . import datasets, judgements

CARDS_FILE = "gap_ground_cards.tsv"
COLUMNS = ("code", "main", "panel", "rim", "px2", "measured")
# Bump when what a listed card keeps, or how it draws it, changes. The points are in the key.
ALGORITHM_VERSION = 1
# The least ground, in square pixels of a canvas, that lists a card.
MIN_PX2 = 4.0
# A part this near the country's outline touches it (degrees: a metre).
OUTLINE_DEG = 1e-5
# At most this much of an enclosed part's edge is the outline: a tidal creek opens Shanghai's farm on 0.05 of it, and a
# coarser coast's crescent has it on one of its two sides.
ENCLOSED_SHARE = 0.1
# At least this much of an enclosed part is dry land by Overture's coastline and inland waters: Shanghai's farm 0.96, the
# bays and the reservoirs 0.15 at most.
LAND_SHARE = 0.8
# A rim lies whole within this of its card's coast, and no other country does.
RIM_REACH_M = 2000.0

# ``code -> {"main" or "panel": points}``: the parts ruled to be land (`card_rulings.tsv`, rows `gap-ground`).
RULED = judgements.loaded()["gapground.RULED"]

# The columns of points: the parts kept on the main map and on the panel, and the rims left out of both.
POINTS = ("main", "panel", "rim")

_CACHE: dict = {}


def table_path(cfg) -> Path:
    """`gap_ground_cards.tsv`, beside the run's master file of note text (`assets/notes/`)."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / CARDS_FILE


def points(cell: str) -> tuple[tuple[float, float], ...]:
    """A ``main`` or ``panel`` cell: ``lon lat; lon lat``."""
    out = []
    for pair in (cell or "").split(";"):
        if pair.strip():
            lon, lat = (float(v) for v in pair.split())
            if not (-180.0 <= lon <= 360.0 and -90.0 <= lat <= 90.0):
                raise ValueError(f"no longitude and latitude: {pair.strip()!r}")
            out.append((lon, lat))
    return tuple(out)


def load(path: Path) -> dict[str, dict[str, str]]:
    """``code -> row``; empty where there is no table. Read strictly: the columns, the points, no code twice."""
    path = Path(path)
    if not path.is_file():
        return {}
    with open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError(f"{path}: columns {reader.fieldnames}, expected {list(COLUMNS)}")
        rows: dict[str, dict[str, str]] = {}
        for row in reader:
            code = (row["code"] or "").strip()
            if not code or code in rows:
                raise ValueError(f"{path}: {code or 'a row'} listed twice or without a code")
            if not any([points(row[which]) for which in POINTS]):
                raise ValueError(f"{path}: {code} names no part")
            rows[code] = row
    return rows


def write(path: Path, rows: dict[str, dict[str, str]]) -> None:
    """The table, sorted by code, through `safewrite`."""
    from . import safewrite

    safewrite.write_text(Path(path), "\t".join(COLUMNS) + "\n" + "".join(
        "\t".join(str(rows[code][c]) for c in COLUMNS) + "\n" for code in sorted(rows)))


def cards(cfg) -> dict[str, dict[str, tuple]]:
    """``code -> {"main": points, "panel": points, "rim": points}`` of the listed cards, read once per table path."""
    if cfg is None:
        return {}
    path = table_path(cfg)
    if path not in _CACHE:
        _CACHE[path] = {code: {which: points(row[which]) for which in POINTS} for code, row in load(path).items()}
    return _CACHE[path]


def component(at: Sequence[tuple[float, float]]) -> dict:
    """What a listed map's key holds: the rule's version and the parts it keeps."""
    return {"algorithm": ALGORITHM_VERSION, "points": [list(p) for p in at]}


def _edges(ground) -> list:
    """The edge of ``ground`` (longitude and latitude) in lines of at most 50 sides, each a turn away too."""
    import shapely

    out = []
    for line in shapely.get_parts(shapely.get_rings(shapely.get_parts(shapely.make_valid(ground)))):
        at = shapely.get_coordinates(line)
        for turn in (0.0, 360.0, -360.0):
            out += [shapely.LineString(at[i:i + 51] + (turn, 0.0)) for i in range(0, len(at) - 1, 50)]
    return out


def outline_shares(parts: Sequence, outline) -> list[float]:
    """The share of each gap part's edge that is the country's outline: 0 where its units enclose it whole, 1 for an
    island no unit holds. Both may be written across the antimeridian, each on its own side of it, so the outline is
    looked for a turn away too."""
    import numpy as np
    import shapely
    from shapely.strtree import STRtree

    if not len(parts) or outline is None or outline.is_empty:
        return [1.0] * len(parts)
    pieces = _edges(outline)
    edges = shapely.boundary(np.asarray(list(parts), dtype=object))
    at, own = shapely.get_coordinates(edges, return_index=True)
    follows = own[1:] == own[:-1]
    step = (np.hypot(*(at[1:] - at[:-1]).T) * follows)
    # A shared edge has the same corners in both, so a side's middle lies on the outline or the side does not.
    middles = shapely.points((at[1:] + at[:-1]) / 2.0)
    on = np.zeros(len(middles), dtype=bool)
    on[STRtree(pieces).query(middles, predicate="dwithin", distance=OUTLINE_DEG)[0]] = True
    whole = np.bincount(own[1:], step, len(parts))
    shared = np.bincount(own[1:], step * on, len(parts))
    return [float(s / w) if w else 1.0 for s, w in zip(shared, whole)]


def enclosed(parts: Sequence, outline) -> set[int]:
    """The indexes of the gap's parts the country's units enclose: at most `ENCLOSED_SHARE` of the edge is its outline."""
    return {i for i, share in enumerate(outline_shares(parts, outline)) if share <= ENCLOSED_SHARE}


CARD_GROUND, ENCLOSED = "card", "enclosed"


# --- the measurement ---------------------------------------------------------------------------------------------

def ground_rows(card, least_m2: float = 0.0) -> dict[int, str]:
    """The rows of a card's gap, of at least ``least_m2``, that are ground by the two rules above: ``row -> CARD_GROUND``
    in a listed first-level card's ground, ``ENCLOSED`` where the units enclose it, which `is_land` has yet to confirm."""
    import shapely

    from . import secondlevel

    if card.is_country or card.sc is None or card.sc.gap_parts is None:
        return {}
    full, area = card.sc.gap_full, card.sc.gap_parts.area_m2
    large = [i for i in range(len(full)) if area[i] >= least_m2]
    parts = [full[i] for i in large]
    found = {large[k]: ENCLOSED for k in enclosed(parts, card.eng.today().country_geometry(card.iso3))}
    if secondlevel.is_unit(card.code):
        listed = [gap for gap in secondlevel.gaps_of(card.iso3) if gap.is_card]
        ground = card.eng.gap_units(card.iso3) if listed else {}
        for gap in listed:
            held = shapely.make_valid(ground[gap.key])
            shapely.prepare(held)
            found |= {large[k]: CARD_GROUND for k in secondlevel.gap_parts_within(parts, held)}
    return found


def is_land(part, coast, water) -> bool:
    """Whether a part is dry land by a finer dataset: ``coast(box)`` and ``water(box)`` give its land and its inland waters
    in a lon/lat box."""
    import shapely

    part = shapely.make_valid(part)
    x0, y0, x1, y1 = part.bounds
    if x0 > 180.0 or x1 < -180.0:                 # written a turn away
        part = shapely.transform(part, lambda at: at + ((-360.0 if x0 > 180.0 else 360.0), 0.0))
        x0, y0, x1, y1 = part.bounds
    land = [shapely.make_valid(g) for g in coast((x0, y0, x1, y1))]
    if not land:
        return False
    dry = shapely.intersection(shapely.union_all(land), part)
    wet = [shapely.make_valid(g) for g in water((x0, y0, x1, y1))]
    if wet:
        dry = shapely.difference(dry, shapely.union_all(wet))
    return dry.area >= LAND_SHARE * part.area


def lost_on(card, view, rows) -> dict[int, float]:
    """``row -> px2`` of the parts of ``rows`` a canvas shows at `MIN_PX2` or more and the renderer leaves out."""
    import numpy as np
    import shapely

    from . import prepared as P

    rows = sorted(rows)
    if not rows:
        return {}
    canvas = shapely.box(*view.extent)
    shown = {}
    for row, geom in zip(rows, P.project_geoms([card.sc.gap_full[r] for r in rows], view.crs)):
        if geom.is_empty or not geom.intersects(canvas):
            continue
        px2 = shapely.make_valid(geom).intersection(canvas).area / view.mpp ** 2
        if px2 >= MIN_PX2:
            shown[row] = px2
    if not shown:
        return {}
    kept = card.gap_kept_unlisted(view, np.asarray(sorted(shown), dtype=np.int64))
    return {row: px2 for row, px2 in shown.items() if row not in kept}


def _cell(card, rows) -> str:
    at = [card.sc.gap_full[r].representative_point() for r in sorted(rows)]
    return "; ".join(f"{p.x:.5f} {p.y:.5f}" for p in at)


def ruled_rows(card, which: str) -> set[int]:
    """The rows of a card's gap a person ruled to be land on a canvas (`RULED`). **Refuses** a point no part holds."""
    from . import secondlevel

    at = RULED.get(card.code, {}).get(which, ())
    found = secondlevel.gap_parts_listed(card.sc.gap_full, at)
    if None in found:
        raise LookupError(f"{card.code}: no part of {card.iso3}'s gap holds {at[found.index(None)]} (card_rulings.tsv, "
                          "gap-ground)")
    return {int(row) for row in found}


def measure_card(card, plan, rows: dict[int, str], day: str, seen: dict) -> dict | None:
    """The card's row, or None; ``seen`` holds the main canvases measured, which a frame's cards share, and the enclosed
    parts' land test (`is_land`, by Overture)."""
    from . import maprules

    lost = {}
    for name, view in maprules._views(card, plan):
        key = (name, view.crs, tuple(view.extent), plan["eez"])
        if key not in seen:
            seen[key] = {}
            for row, px2 in lost_on(card, view, rows).items():
                if rows[row] == ENCLOSED:
                    if row not in seen:
                        store = card.eng.today()
                        seen[row] = is_land(card.sc.gap_full[row], store.overture_coast,
                                            lambda at, store=store: list(store.overture_water(at).geometry))
                    if not seen[row]:
                        continue
                seen[key][row] = px2
        lost[name] = {**seen[key], **lost_on(card, view, ruled_rows(card, name))}
    if not any(lost.values()):
        return None
    return {"code": card.code, "main": _cell(card, lost["main"]), "panel": _cell(card, lost.get("panel", {})),
            "rim": "", "px2": f"{max(px2 for found in lost.values() for px2 in found.values()):.0f}", "measured": day}


# --- the rims ----------------------------------------------------------------------------------------------------

def rims(parts: Sequence, units: dict, outline, foreign: Sequence = ()) -> dict[int, tuple[str, float]]:
    """``index -> (card, metres)`` of the parts that are a card's own rim, with how far each reaches from its coast.

    ``units`` is ``code -> ground`` of every unit beside the gap, a row that is no card (`boundaries.UNION_REST_SUFFIX`)
    among them, ``foreign`` the other countries' land; longitude and latitude, a part perhaps a turn away."""
    import numpy as np
    import shapely
    from shapely.strtree import STRtree

    from . import prepared as P
    from .boundaries import UNION_REST_SUFFIX

    if not len(parts) or not units:
        return {}
    codes = list(units)
    # A part of the gap lies outside every unit, so it is as far from a unit as from the unit's edge.
    edges = [(line, n) for n, ground in enumerate(units.values()) for line in _edges(ground)]
    coasts, of = [line for line, _n in edges], [n for _line, n in edges]
    abroad = [line for ground in foreign for line in _edges(ground)]
    beside: dict[int, set] = {}
    for k, i in zip(*STRtree(list(parts)).query(coasts, predicate="dwithin", distance=OUTLINE_DEG).tolist()):
        beside.setdefault(i, set()).add(of[k])
    one = {i: next(iter(found)) for i, found in beside.items() if len(found) == 1}
    one = {i: n for i, n in one.items() if not codes[n].endswith(UNION_REST_SUFFIX)}
    land, tree = STRtree(coasts), STRtree(abroad)
    out = {}
    for i, n in one.items():
        x0, y0, x1, y1 = parts[i].bounds
        up = 1.5 * RIM_REACH_M / 110_000.0
        side = up / max(0.02, float(np.cos(np.radians(max(abs(y0), abs(y1))))))
        around = shapely.box(x0 - side, y0 - up, x1 + side, y1 + up)
        near = [coasts[k] for k in land.query(around) if of[k] == n]
        others = [abroad[k] for k in tree.query(around)]
        crs = f"+proj=laea +lat_0={(y0 + y1) / 2:.4f} +lon_0={(x0 + x1) / 2:.4f} +datum=WGS84 +units=m +no_defs"
        part, *drawn = P.project_geoms([parts[i], *near, *others], crs)
        edge = shapely.points(shapely.get_coordinates(shapely.segmentize(part, RIM_REACH_M / 20)))
        reach = float(shapely.distance(edge, shapely.multilinestrings(drawn[:len(near)])).max())
        if reach <= RIM_REACH_M and not any(shapely.distance(part, drawn[len(near):]) <= RIM_REACH_M):
            out[i] = (codes[n], reach)
    held = enclosed([parts[i] for i in out], outline)
    return {i: found for at, (i, found) in enumerate(out.items()) if at not in held}


def card_rims(card) -> dict[int, tuple[str, float]]:
    """`rims` of the gap a card's tier leaves, for the cards that share it."""
    import shapely
    from wif_map import render

    if card.is_country or card.sc is None or card.sc.gap_parts is None:
        return {}
    store = card.eng.today()
    frame = store.gap_siblings(card.rc)
    world = next(layer for layer, role in store.context(card.rc, eez_borders=False) if role == render.WORLD)
    return rims(card.sc.gap_full, {str(code): shapely.make_valid(g) for code, g in zip(frame.index, frame.geometry)},
                store.country_geometry(card.iso3), list(world.geometry))


def rims_on(card, view, rims) -> dict[int, float]:
    """``row -> px2`` of the ``rims`` a canvas draws: what the renderer keeps of them, whatever the list says."""
    import numpy as np
    import shapely

    polys, rows = card.gap_polys(view)
    mine = np.isin(rows, list(rims))
    if not mine.any():
        return {}
    mine &= np.isin(rows, list(card.gap_kept_unlisted(view, np.unique(rows[mine]))))
    out: dict = {}
    area = shapely.area(shapely.intersection(shapely.make_valid(polys[mine]), shapely.box(*view.extent)))
    for row, px2 in zip(rows[mine], area / view.mpp ** 2):
        out[int(row)] = out.get(int(row), 0.0) + float(px2)
    return {row: px2 for row, px2 in out.items() if px2 > 0}


def _points_in(card, rows) -> str:
    """`_cell` with as many decimals as each part needs to hold its point: a rim may be a few metres wide."""
    from shapely.geometry import Point

    out = []
    for row in sorted(rows):
        at = card.sc.gap_full[row].representative_point()
        for digits in range(5, 13):
            text = f"{at.x:.{digits}f} {at.y:.{digits}f}"
            if card.sc.gap_full[row].contains(Point(points(text)[0])):
                break
        out.append(text)
    return "; ".join(out)


def measure_rims(card, plan, found: dict, day: str) -> tuple[dict | None, dict | None]:
    """The card's table row for the rims its canvases show, or None, and what its **own** rim is there, or None: the
    canvas it is widest on, that width and its area in pixels, its width in metres."""
    from . import maprules

    shown, own = {}, None
    for name, view in maprules._views(card, plan):
        if name == "panel" and card.wrap_panel:
            continue                    # drawn from its own entry, on another coast
        on = rims_on(card, view, found)
        for row, px2 in on.items():
            shown[row] = max(px2, shown.get(row, 0.0))
        mine = [row for row in on if found[row][0] == card.code]
        if mine:
            metres = max(found[row][1] for row in mine)
            here = {"code": card.code, "canvas": name, "px": f"{metres / view.mpp:.1f}",
                    "px2": f"{sum(on[row] for row in mine):.0f}", "metres": f"{metres:.0f}"}
            if own is None or float(here["px"]) > float(own["px"]):
                own = here
    if sum(shown.values()) < MIN_PX2:
        return None, own
    return {"code": card.code, "main": "", "panel": "", "rim": _points_in(card, shown),
            "px2": f"{sum(shown.values()):.0f}", "measured": day}, own


def _rim_batch(args) -> list:
    """``[(code, row or None, own rim or None, error)]`` for the cards of one country and tier. A card whose tier has no
    rim is not decided."""
    cfg, codes, day, named = args
    from . import engine

    eng = engine.engine_for(cfg)
    found, out = None, []
    for rc in codes:
        try:
            card = engine.Card(eng, rc)
            if found is None:
                found = card_rims(card)
            row = own = None
            if any(code == rc.value for code, _reach in found.values()) or (found and rc.value in named):
                with engine._centroid_memo():
                    row, own = measure_rims(card, card.decide(), found, day)
            out.append((rc.value, row, own, None))
        except Exception as exc:  # noqa: BLE001 - reported, never silent
            out.append((rc.value, None, None, f"{type(exc).__name__}: {exc}"))
    return out


def _rims_main(args, cfg, path: Path) -> int:
    """``--rims``: the cards that show a rim of their own, and with ``--only`` and ``--apply`` the named cards' rows."""
    from . import maplist, overlaycards, secondlevel

    named = set(args.only or ())
    codes = [c for c in overlaycards.world_codes(cfg) if not c.is_country and not secondlevel.is_unit(c.value)]
    batches = _batches(cfg, codes)
    if named:
        batches = [batch for batch in batches if named & {c.value for c in batch}]
        partly = {c.value for batch in batches for c in batch} - named
        if args.apply and partly:
            print(f"  not written: the same maps show {', '.join(sorted(partly))}; name them too")
            return 1
    day, rows, own, errors, done = time.strftime("%Y-%m-%d"), {}, [], [], 0
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        for future in as_completed([pool.submit(_rim_batch, (cfg, b, day, named)) for b in batches]):
            for code, row, mine, error in future.result():
                done += 1
                rows |= {code: row} if row is not None else {}
                own += [mine] if mine is not None else []
                errors += [(code, error)] if error else []
            print(f"  {done}/{sum(map(len, batches))} cards measured", flush=True)
    for code, error in sorted(errors):
        print(f"  error {code}: {error}")
    own.sort(key=lambda row: (-float(row["px"]), row["code"]))
    print(f"{len(own)} cards show a rim of their own")
    for row in own[:20]:
        print("  " + "  ".join(row.values()))
    if args.report:
        maplist.write(args.report, ("code", "canvas", "px", "px2", "metres"), {row["code"]: row for row in own})
    if args.apply:
        if errors:
            print("  not written: errors above")
            return 1
        write(path, joined(load(path), {code: row for code, row in rows.items() if code in named}, named, ("rim",)))
        load(path)
        print(f"  wrote {path}")
    return 1 if errors else 0


def joined(old: dict, new: dict, measured: set, columns: Sequence[str]) -> dict:
    """The table after a measurement of ``columns`` for the cards ``measured``: their other points stay as they were, and
    a row that names no part any more goes."""
    out = {code: dict(row) for code, row in old.items()}
    for code in measured:
        row = {**dict.fromkeys(COLUMNS, ""), "code": code, **out.pop(code, {}), **dict.fromkeys(columns, "")}
        if code in new:
            others = any(row[c] for c in POINTS)
            px2 = max((row["px2"], new[code]["px2"]), key=float) if others else new[code]["px2"]
            row = {**row, **{c: new[code][c] for c in (*columns, "measured")}, "px2": px2}
        if any(row[c] for c in POINTS):
            out[code] = row
    return out


def _batches(cfg, codes: list) -> list[list]:
    """The subdivision cards by country and tier, the largest first: the cards of one entry share one gap."""
    from . import defunct, prepared, secondlevel
    from .boundaries import TIER_UNITS

    gone = set(defunct.codes(cfg.notes_file))
    batches: dict = {}
    for rc in codes:
        if not rc.is_country:
            # A card drawn from entries of its own has a gap of its own.
            tier = (rc.value if rc.value in gone else prepared.tier_entry(rc.value, rc.country)
                    if rc.value in TIER_UNITS else secondlevel.is_unit(rc.value))
            batches.setdefault((rc.country, tier), []).append(rc)
    return sorted(batches.values(), key=len, reverse=True)


def _batch(args) -> list:
    """``[(code, row or None, error)]`` for the cards of one country and tier, which share one gap."""
    cfg, codes, day = args
    from . import engine

    eng = engine.engine_for(cfg)
    rows, seen, out = None, {}, []
    for rc in codes:
        try:
            card = engine.Card(eng, rc)
            if rows is None:
                rows = ground_rows(card)
            row = None
            if rows or rc.value in RULED:
                with engine._centroid_memo():
                    row = measure_card(card, card.decide(), rows, day, seen)
            out.append((rc.value, row, None))
        except Exception as exc:  # noqa: BLE001 - reported, never silent
            out.append((rc.value, None, f"{type(exc).__name__}: {exc}"))
    return out


def measure(cfg, codes: list, jobs: int) -> tuple[dict, list]:
    """``code -> row`` for the cards that lose ground, and the errors."""
    day = time.strftime("%Y-%m-%d")
    batches = _batches(cfg, codes)
    found, errors, done = {}, [], 0
    work = [(cfg, b, day) for b in batches]
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        for future in as_completed([pool.submit(_batch, w) for w in work]):
            for code, row, error in future.result():
                done += 1
                if row is not None:
                    found[code] = row
                if error:
                    errors.append((code, error))
            print(f"  {done}/{sum(map(len, batches))} cards measured", flush=True)
    return found, errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="gapground", description=__doc__.split("\n")[0])
    ap.add_argument("--cards", action="store_true", help="measure every subdivision card")
    ap.add_argument("--rims", action="store_true", help="measure the rims of the first-level and other-area cards")
    ap.add_argument("--report", type=Path, help="with --rims: write every card's own rim to this file")
    ap.add_argument("--only", nargs="*", help="measure these codes only; --apply then writes their rows and no other")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    if args.cards == args.rims:
        ap.error("one of --cards, --rims")
    if args.rims and args.apply and not args.only:
        ap.error("--rims --apply writes the rows of the cards --only names")
    from dataclasses import replace

    from . import overlaycards
    from .config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    cfg = replace(cfg, eez_path=datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip"))
    path = table_path(cfg)
    if args.rims:
        return _rims_main(args, cfg, path)
    old = load(path)
    codes = [c for c in overlaycards.world_codes(cfg) if not c.is_country]
    if args.only:
        codes = [c for c in codes if c.value in set(args.only)]
    print(f"{len(codes)} cards", flush=True)
    found, errors = measure(cfg, codes, args.jobs)
    for code, error in sorted(errors):
        print(f"  error {code}: {error}")
    found = joined(old, found, {c.value for c in codes} if args.only else set(old) | set(found), ("main", "panel"))
    print(f"{CARDS_FILE}: {len(found)} cards; {len(set(found) - set(old))} to add, {len(set(old) - set(found))} to drop")
    for code in sorted(set(found) - set(old))[:20]:
        print(f"  {found[code]}")
    if args.apply:
        if errors:
            print("  not written: errors above")
            return 1
        write(path, found)
        load(path)
        print(f"  wrote {path}")
    return 1 if errors else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
