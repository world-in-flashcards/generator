"""Antarctica's ice shelves drawn as land, and the cards that draw them.

**Ruled 2026-10-13 by Jens Nordmark (@nordmarj)**, variant B of the samples: Natural Earth's Antarctic
ice shelves (`ne_10m_antarctic_ice_shelves_polys`) are part of the land the deck draws for Antarctica -
its own card, every Antarctic claim card (the claim's share of the land, so `XQB` gains its shelves),
the unclaimed land `XQN`, and every card whose main map, detail panel or locator shows Antarctica - and
they are drawn in a lighter tint of whatever fill the land under them gets (`render.SHELF_TINT`).

Natural Earth's countries layer draws Antarctica to the grounding line, 12.36 M km2; its shelves layer
draws 1.57 M km2 more, and most atlases and OpenStreetMap-based maps draw the two as one continent.
The two layers were digitised apart, so their union is not clean, and this module makes it so,
deterministically (:func:`join_shelves`):

- **The Ross Ice Shelf is re-cut at 180 degrees.** The layer stores it as two pieces cut at the
  antimeridian whose cut edges do not share their vertices, so the renderer's seam repair
  (`render.project_healed`) cannot dissolve the cut and a line was drawn across the shelf. The two are
  joined (the western piece moved 360 degrees east) and cut again, so both halves carry the same
  meridian vertices.
- **The hairline gaps between shelf and grounded land are closed**: the union holds 4,339 holes and
  some 2,000 notches, slivers where the two layers' lines miss each other, and a hole is drawn as a
  coastline inside the continent. A morphological closing of :data:`CLOSE_DEG` (about half a kilometre
  of latitude) fills them; it is kept :data:`MERIDIAN_CLEAR_DEG` clear of the antimeridian and of the
  pole, where the cut must stay exact, and the union with the original keeps every vertex the closing
  would round off. Measured 2026-10-13: 6,379 pieces filled, 0 holes left.

**The shelf part stays identifiable** (:attr:`Joined.shelves`: the joined land less the grounded land),
so `render` can tint it on every canvas.

**Only the cards that draw it carry it in their cache key** (`datastamp.ice_shelf_component`):
`assets/notes/ice_shelf_cards.tsv`, written by ``--cards`` from every card's canvases, lists them; the
world component every map carries hashes the countries layer as published (`BoundaryStore.
countries_as_published`), so a card the list leaves out keeps its key, and renders byte-identically.

    uv run python -m src.iceshelf --cards [--apply] [--jobs 8]   # which cards draw Antarctica (~20 min)
"""

from __future__ import annotations

import argparse
import csv
import time
from dataclasses import dataclass
from pathlib import Path

from shapely import clip_by_rect, get_parts, make_valid, union, union_all
from shapely import transform as shapely_transform
from shapely.affinity import translate
from shapely.geometry import GeometryCollection, box
from shapely.geometry.base import BaseGeometry

from . import safewrite
from . import datasets

# Bump when how the shelves are joined to the land changes; it keys the listed cards' maps only
# (`datastamp.ice_shelf_component`).
ICE_SHELF_ALGORITHM_VERSION = 1
# The closing radius, in degrees: about 0.56 km of latitude, and less of longitude this far south.
# The widest gap the 4,339 holes leave is far under it; a shelf front or an inlet is far over it.
CLOSE_DEG = 0.005
# The closing is kept this far from +/-180 and from the pole, where the polygon's cut must stay
# exactly on the meridian for the renderer's seam repair (`render.snap_to_meridian`, 0.01 deg) to
# find it.
MERIDIAN_CLEAR_DEG = 0.1
# A vertex this near +/-180 is on the cut (`render`'s `meridian_snap_deg`, the same tolerance).
MERIDIAN_SNAP_DEG = 0.01

CARDS_FILE = "ice_shelf_cards.tsv"
CARDS_COLUMNS = ("code", "canvases", "measured")
# What a card's `canvases` cell may name: the canvases on which Antarctica's changed land is drawn or
# measured, and `own` for a card whose own region or frame is Antarctica's land.
CANVAS_KINDS = ("own", "growth", "main", "detail", "locator")


class IceShelfTableError(ValueError):
    """`ice_shelf_cards.tsv` cannot be read as written; every problem at once."""


@dataclass(frozen=True)
class Joined:
    """Antarctica's land with its shelves, the shelf part alone, and what the join did."""

    land: BaseGeometry
    shelves: BaseGeometry
    recut_pieces: int
    fill_pieces: int
    holes_before: int
    holes_after: int


def _polygons(geometry: BaseGeometry) -> BaseGeometry:
    """The polygons of a geometry, as one: `make_valid` can leave stray lines beside them."""
    geometry = make_valid(geometry)
    if geometry.geom_type in ("Polygon", "MultiPolygon"):
        return geometry
    parts = [p for p in get_parts(geometry) if p.geom_type in ("Polygon", "MultiPolygon")]
    return union_all(parts) if parts else GeometryCollection()


def _snapped(geometry: BaseGeometry) -> BaseGeometry:
    """Every longitude within :data:`MERIDIAN_SNAP_DEG` of +/-180 set to it."""
    def snap(coords):
        coords = coords.copy()
        x = coords[:, 0]
        x[x > 180.0 - MERIDIAN_SNAP_DEG] = 180.0
        x[x < -180.0 + MERIDIAN_SNAP_DEG] = -180.0
        return coords

    return shapely_transform(geometry, snap)


def recut_at_meridian(geometry: BaseGeometry) -> tuple[BaseGeometry, int]:
    """``geometry`` with its pieces cut at 180 degrees joined and cut again, so the two halves share
    their meridian vertices, and how many pieces were re-cut (0 where none touches the meridian from
    both sides)."""
    parts = [_polygons(_snapped(p)) for p in get_parts(geometry)]
    west = [p for p in parts if p.bounds[0] <= -180.0 and p.bounds[2] < 180.0]
    east = [p for p in parts if p.bounds[2] >= 180.0 and p.bounds[0] > -180.0]
    if not west or not east:
        return geometry, 0
    rest = [p for p in parts if not any(p is q for q in west + east)]
    joined = _polygons(union_all(east + [translate(p, xoff=360.0) for p in west]))
    left = _polygons(clip_by_rect(joined, -180.0, -90.0, 180.0, 90.0))
    right = _polygons(translate(clip_by_rect(joined, 180.0, -90.0, 540.0, 90.0), xoff=-360.0))
    return _polygons(union_all(rest + [left, right])), len(west) + len(east)


def _holes(geometry: BaseGeometry) -> int:
    return sum(len(p.interiors) for p in get_parts(geometry) if p.geom_type == "Polygon")


def join_shelves(land: BaseGeometry, shelves) -> Joined:
    """Antarctica's grounded ``land`` joined with its ice ``shelves`` (an iterable of lon/lat polygons):
    the Ross re-cut at 180 degrees, the hairline gaps closed (module docstring). Deterministic: the same
    inputs give the same geometry, vertex for vertex."""
    land = _polygons(land)
    ice = _polygons(union_all([_polygons(g) for g in shelves]))
    ice, recut = recut_at_meridian(ice)
    both = _polygons(union_all([land, ice]))
    closed = _polygons(both.buffer(CLOSE_DEG, join_style="mitre").buffer(-CLOSE_DEG, join_style="mitre"))
    clear = MERIDIAN_CLEAR_DEG
    inner = clip_by_rect(closed, -180.0 + clear, -90.0 + clear, 180.0 - clear, 0.0)
    joined = _polygons(union(both, inner))
    filled = _polygons(inner.difference(both)) if not inner.is_empty else GeometryCollection()
    return Joined(
        land=joined,
        shelves=_polygons(joined.difference(land)),
        recut_pieces=recut,
        fill_pieces=len(get_parts(filled)) if not filled.is_empty else 0,
        holes_before=_holes(both),
        holes_after=_holes(joined),
    )


# --- the cards that draw it ---------------------------------------------------------------------------


def table_path(cfg) -> Path:
    """`ice_shelf_cards.tsv`, beside the run's master file of note text (`assets/notes/`)."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / CARDS_FILE


def load_cards(path: Path) -> dict[str, dict[str, str]]:
    """`ice_shelf_cards.tsv`: code -> row. An absent file is no rows - every card keyed as before the
    shelves were drawn; a present one is read strictly, every problem at once."""
    path = Path(path)
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(text.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE)
    missing = [c for c in CARDS_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise IceShelfTableError(f"{path}: missing column(s) {', '.join(missing)}")
    out: dict[str, dict[str, str]] = {}
    problems: list[str] = []
    for line, raw in enumerate(reader, start=2):
        row = {k: (v or "").strip() for k, v in raw.items() if k is not None}
        code = row["code"]
        kinds = [k.strip() for k in row["canvases"].split(",") if k.strip()]
        if not code:
            problems.append(f"line {line}: no code")
        elif code in out:
            problems.append(f"line {line}: {code} is listed twice")
        elif not kinds or any(k not in CANVAS_KINDS for k in kinds):
            problems.append(f"line {line}: {code}: canvases {row['canvases']!r} is not a list of "
                            f"{', '.join(CANVAS_KINDS)}")
        else:
            out[code] = row
    if problems:
        raise IceShelfTableError(f"{path}: " + "; ".join(problems))
    return out


def write_cards(path: Path, rows: dict[str, dict[str, str]]) -> None:
    lines = ["\t".join(CARDS_COLUMNS)]
    for code in sorted(rows):
        lines.append("\t".join(rows[code][c].replace("\t", " ") for c in CARDS_COLUMNS))
    safewrite.write_text(path, "\n".join(lines) + "\n", encoding="utf-8", newline="\n")


class _Stop(Exception):
    """Raised by the observer once a card's canvases are known: nothing is drawn."""


def changed_parts(store) -> list[BaseGeometry]:
    """The parts of Antarctica's row in the world layer that the shelves changed or added: every part of
    the joined land that is not, vertex for vertex, a part of the row as published. An island no shelf
    touches is the same part in both, and a canvas that draws only it draws what it drew before."""
    from shapely import normalize, to_wkb

    from .boundaries import ANTARCTICA

    old = store.countries_as_published()
    new = store.countries()
    if ANTARCTICA not in new.index:
        return []
    before = {to_wkb(normalize(p)) for p in get_parts(old.loc[ANTARCTICA].geometry)}
    return [p for p in get_parts(new.loc[ANTARCTICA].geometry) if to_wkb(normalize(p)) not in before]


def _reaches(parts, spec, crs: str, extent, reach) -> bool:
    """Whether any of ``parts`` is drawn, or measured, on this canvas: selected by the renderer's own
    arc test (`render._parts_near`) and meeting the canvas once projected."""
    from shapely.geometry import box as _box
    import geopandas as gpd

    from wif_map import render

    lon, lat, km = reach
    near = []
    for part in parts:
        near.extend(render._parts_near(part, lon, lat, km))
    if not near:
        return False
    projected = render.project_healed(gpd.GeoSeries(near, crs=render.WGS84), crs, spec)
    return bool(projected.intersects(_box(*extent)).any())


def _measure_batch(jobs) -> list[tuple[str, list[str], str | None]]:
    """One process: each job rendered up to the observer, every canvas checked on the way."""
    from wif_map import engine

    from . import workers
    from wif_map import render
    from .boundaries import ANTARCTIC_SECTORS, ANTARCTICA

    out = []
    if not jobs:
        return out
    store = workers.store_for(jobs[0].config)
    spec = jobs[0].config.spec
    parts = changed_parts(store)
    seen: set[str] = set()

    def grows(extent, crs):
        if "growth" not in seen and _reaches(parts, spec, crs, extent, render.canvas_reach(extent, crs)):
            seen.add("growth")

    def observe(canvases):
        main = canvases["main"]
        if _reaches(parts, spec, main["crs"], main["extent"], render.canvas_reach(main["extent"], main["crs"])):
            seen.add("main")
        for kind in ("detail", "locator"):
            c = canvases.get(kind)
            if c and _reaches(parts, spec, c["crs"], c["extent"], c["reach"]):
                seen.add(kind)
        raise _Stop()

    render.CANVAS_OBSERVER = observe
    engine.LAND_SHARE_OBSERVER = grows         # the engine's growth steps (`wif_map.engine`)
    try:
        for job in jobs:
            seen.clear()
            if job.code == ANTARCTICA or job.code in ANTARCTIC_SECTORS:
                seen.add("own")
            try:
                workers.render_one(job)
                out.append((job.code, [], "the card drew without reaching the observer"))
            except _Stop:
                out.append((job.code, [k for k in CANVAS_KINDS if k in seen], None))
            except Exception as exc:  # noqa: BLE001 - reported per card, the run goes on
                out.append((job.code, [], f"{type(exc).__name__}: {exc}"[:300]))
    finally:
        render.CANVAS_OBSERVER = None
        engine.LAND_SHARE_OBSERVER = None
    return out


def measure_cards(cfg, codes, jobs: int, scratch: Path) -> tuple[dict[str, list[str]], dict[str, str]]:
    """``code -> canvases`` for every card on which Antarctica's changed land is drawn or measured, and
    ``code -> problem``."""
    from concurrent.futures import ProcessPoolExecutor, as_completed

    from . import workers

    render_jobs = [workers.RenderJob(code=c.value, level=c.level.value, country=c.country,
                                     out_path=str(scratch / f"{c.value}-m.png"), config=cfg) for c in codes]
    batches = workers.plan_batches(render_jobs, jobs)
    found, problems = {}, {}
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=max(1, jobs)) as pool:
        futures = [pool.submit(_measure_batch, [render_jobs[i] for i in b]) for b in batches]
        for done, future in enumerate(as_completed(futures), start=1):
            for code, kinds, problem in future.result():
                if problem:
                    problems[code] = problem
                elif kinds:
                    found[code] = kinds
            print(f"[{time.time() - t0:7.1f}s] batch {done}/{len(batches)}: {len(found)} cards draw it, "
                  f"{len(problems)} problems", flush=True)
    return dict(sorted(found.items())), problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="iceshelf", description=__doc__.split("\n")[0])
    ap.add_argument("--cards", action="store_true", help="measure which cards draw Antarctica's changed land")
    ap.add_argument("--apply", action="store_true", help="write ice_shelf_cards.tsv")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--eez", type=datasets.resolve, default=datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip"))
    ap.add_argument("codes", nargs="*", help="only these cards (default: every card of a world run)")
    args = ap.parse_args(argv)
    if not args.cards:
        ap.error("nothing to do: pass --cards")
    import tempfile

    from . import lakesurvey, prepared, workers
    from .codes import parse_one

    cfg = lakesurvey._config(args.eez)
    store = workers.store_for(cfg)
    alpha2 = store.alpha2_to_alpha3()
    codes = [parse_one(c, alpha2) for c in args.codes] if args.codes else lakesurvey.world_codes(store, cfg)
    prepared.ensure_for(store, cfg, codes, jobs=args.jobs)    # the engine's store, where it draws the maps
    with tempfile.TemporaryDirectory() as scratch:
        found, problems = measure_cards(cfg, codes, args.jobs, Path(scratch))
    for code, problem in sorted(problems.items()):
        print(f"PROBLEM {code}: {problem}")
    print(f"{len(found)} of {len(codes)} cards draw Antarctica's changed land")
    for kind in CANVAS_KINDS:
        print(f"  {kind}: {sum(kind in k for k in found.values())}")
    if problems:
        print("not written: a card could not be measured")
        return 1
    if args.apply:
        if args.codes:
            print("not written: --apply measures every card, never a subset")
            return 1
        today = time.strftime("%Y-%m-%d")
        write_cards(table_path(cfg), {c: {"code": c, "canvases": ",".join(k), "measured": today}
                                      for c, k in found.items()})
        print(f"wrote {table_path(cfg)}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
