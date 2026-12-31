"""A country card's outline with the islands its own first-level units draw and its dataset leaves out.

A country card is drawn from Natural Earth unless `level0_sources.toml` names another dataset, and its subdivision cards
from the dataset `subdivision_sources.toml` names. Natural Earth is generalised for 1:10,000,000 and leaves out small
islands whole: half the atolls of the Marshall Islands, Kiribati's Caroline and Vostok, the Farquhar group of Seychelles.
Those islands are then red on their own subdivision's card and missing from the country's.

**The rule**: a listed country's outline is its dataset's, plus every polygon part of its first-level units
(`BoundaryStore.subdivision_frame`) with none of that outline within `APART_KM` of it (:func:`islands`). Nothing of the
outline is moved or replaced: a part nearer than that is the same island, or an islet of the same coast, drawn by two
datasets, and drawing both would double it. The units' ground opens no gap between the country and its units. **Where a
country has islands in no unit** (Seychelles' outer islands belong to no district) the row says `units+ovt`, and the
islands of Overture's own land of the country that neither draws are added after the units', by the same distance; on
its subdivision cards they are the country's ground outside its units.

**The list decides** (ruled 2026-12-28 by Jens Nordmark (@nordmarj): add the missing islands to the cards of the
Marshall Islands, Kiribati, Seychelles, the Solomon Islands and Taiwan): only a country `outline_island_countries.tsv`
lists is drawn so (`BoundaryStore.country_geometry`, `_country_record`), and only its cards carry the rule in their key
(`datastamp.outline_islands_component`): the country card and its subdivision cards, which are framed on the country's
outline and tint its waters. A region's question map, which draws the countries from Natural Earth's rows, gains the
same islands beside the row (`sharedmaps.moved_land`), and carries the country in its key where it is a member of the
region (`questionmaps.job_key`). With the table absent or empty every card is drawn and keyed as before.

    uv run python -m src.outlineislands [ISO3 ...]     # what the rule would add, per country; writes nothing
    uv run python -m src.outlineislands ISO3 ... [--from units+ovt] --why TEXT --apply     # write these countries' rows
"""

from __future__ import annotations

import argparse
import csv
import re
import time
from pathlib import Path

from . import datasets

FILE = "outline_island_countries.tsv"
COLUMNS = ("country", "islands_from", "groups", "km2", "largest_km2", "units_source", "measured", "#why")
UNITS, UNITS_AND_OVERTURE = "units", "units+ovt"
ISLANDS_FROM = (UNITS, UNITS_AND_OVERTURE)
# A unit's part farther than this from the country's outline is an island the outline lacks. Natural Earth draws an
# island up to about 2 km off its place and its coast 1-2 km between vertices.
APART_KM = 3.0
# Parts nearer to each other than this are one island group: the islets of an atoll's rim. Counting only.
GROUP_KM = 8.0
ALGORITHM_VERSION = 1

KM_PER_DEGREE = 111.32
MAX_LAT = 85.0


def table_path(cfg) -> Path:
    """`outline_island_countries.tsv`, beside the run's notes file."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / FILE


def load(path: Path) -> dict[str, dict[str, str]]:
    """``alpha-3 -> row``; empty where there is no table. Read strictly: the columns, no country
    twice, and a reason in every row."""
    path = Path(path)
    if not path.is_file():
        return {}
    with open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError(f"{path}: columns {reader.fieldnames}, expected {list(COLUMNS)}")
        rows: dict[str, dict[str, str]] = {}
        for row in reader:
            iso3 = (row["country"] or "").strip()
            if not re.fullmatch(r"[A-Z]{3}", iso3):
                raise ValueError(f"{path}: {iso3!r} is not an alpha-3")
            if iso3 in rows:
                raise ValueError(f"{path}: {iso3} listed twice")
            if row["islands_from"] not in ISLANDS_FROM:
                raise ValueError(f"{path}: {iso3} takes islands from {row['islands_from']!r}, not one of {ISLANDS_FROM}")
            if not (row["#why"] or "").strip():
                raise ValueError(f"{path}: {iso3} has no #why")
            rows[iso3] = row
    return rows


def _polygons(geometries) -> list:
    """The polygon parts of lon/lat ``geometries``, made valid."""
    import shapely

    kept = [shapely.make_valid(g) for g in geometries if g is not None and not g.is_empty]
    return [p for p in shapely.get_parts(shapely.get_parts(kept)) if p.geom_type == "Polygon" and not p.is_empty]


def _boxes(parts, km: float):
    """Each part's lon/lat bounding box grown by ``km``."""
    import numpy as np
    import shapely

    b = shapely.bounds(np.asarray(parts, dtype=object)).reshape(-1, 4)
    lat = np.minimum(np.maximum(abs(b[:, 1]), abs(b[:, 3])), MAX_LAT)
    dy = km / KM_PER_DEGREE
    dx = dy / np.cos(np.radians(lat))
    return shapely.box(b[:, 0] - dx, b[:, 1] - dy, b[:, 2] + dx, b[:, 3] + dy)


def _apart(a, b, box) -> float:
    """The distance in km between ``a`` and the part of ``b`` inside ``box``, on the plane at ``a``'s latitude."""
    import numpy as np
    import shapely

    x0, y0, x1, y1 = a.bounds
    scale = np.array([KM_PER_DEGREE * np.cos(np.radians(min(abs((y0 + y1) / 2), MAX_LAT))), KM_PER_DEGREE])
    near = shapely.intersection(b, box)
    return float(shapely.distance(shapely.transform(a, lambda c: c * scale),
                                  shapely.transform(near, lambda c: c * scale)))


def islands(units, outline, apart_km: float = APART_KM) -> list:
    """The polygon parts of the lon/lat geometries ``units`` with none of ``outline`` within ``apart_km``, in the units'
    order. A part beside 180 degrees is compared with the outline across it too."""
    import numpy as np
    import shapely

    parts, own = _polygons(units), _polygons([outline])
    if not parts or not own:
        return parts
    own = np.asarray(own, dtype=object)
    shapely.prepare(own)
    tree = shapely.STRtree(own)
    near = set()
    for shift in (0.0, 360.0, -360.0):
        moved = parts if not shift else [shapely.transform(p, lambda c: c + (shift, 0.0)) for p in parts]
        boxes = _boxes(moved, apart_km)
        for i, j in zip(*tree.query(boxes, predicate="intersects")):
            if i not in near and _apart(moved[i], own[j], boxes[i]) <= apart_km:
                near.add(i)
    return [p for i, p in enumerate(parts) if i not in near]


def with_islands(units, outline):
    """``outline`` joined with the islands of ``units`` it lacks (:func:`islands`); itself where it lacks none."""
    import shapely

    added = islands(units, outline)
    if not added:
        return outline
    return shapely.union_all([shapely.make_valid(outline), *added])


def groups(parts) -> list[list]:
    """``parts`` gathered into island groups: parts whose boxes, grown by half `GROUP_KM`, form one shape."""
    import shapely

    if not parts:
        return []
    boxes = _boxes(parts, GROUP_KM / 2)
    blobs = shapely.get_parts(shapely.union_all(boxes))
    tree = shapely.STRtree(blobs)
    out: dict[int, list] = {}
    for part, box in zip(parts, boxes):
        out.setdefault(int(tree.query(box, predicate="intersects")[0]), []).append(part)
    return list(out.values())


def merged(rows: dict[str, dict[str, str]], measured: dict[str, dict[str, str]],
           why: str | None = None) -> dict[str, dict[str, str]]:
    """The table's ``rows`` with the ``measured`` ones in their place, each under ``why`` or, without one, the reason
    its row already gives. **Raises ValueError** where a row would have none."""
    out = dict(rows)
    for iso3, row in measured.items():
        reason = why or rows.get(iso3, {}).get("#why")
        if not reason:
            raise ValueError(f"{iso3} is not in the table: its row needs a reason (--why)")
        out[iso3] = {**row, "#why": reason}
    return out


def measure(store, iso3: str, islands_from: str = UNITS) -> dict[str, str] | None:
    """The row of ``iso3``, less its reason: the island groups the rule adds to its card, or None where it adds none."""
    from pyproj import Geod

    geod = Geod(ellps="WGS84")
    outline = store.published_outline(iso3)
    if outline is None or outline.is_empty:
        return None
    whole = store.outline_with_islands(iso3, outline, islands_from)
    found = groups(islands([whole], outline))
    if not found:
        return None
    areas = [sum(abs(geod.geometry_area_perimeter(p)[0]) for p in group) / 1e6 for group in found]
    return {"country": iso3, "islands_from": islands_from, "groups": str(len(found)), "km2": f"{sum(areas):.2f}",
            "largest_km2": f"{max(areas):.2f}", "units_source": store.subdivision_source(iso3), "measured": time.strftime("%Y-%m-%d")}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="outlineislands", description=__doc__.split("\n")[0])
    ap.add_argument("countries", nargs="*", metavar="ISO3", help="only these countries (default: every country card)")
    ap.add_argument("--from", dest="islands_from", choices=ISLANDS_FROM, default=UNITS,
                    help="where the islands come from: the country's units, or those and then Overture's land of it")
    ap.add_argument("--why", help="with --apply: the reason of the named countries' rows (default: the one they give)")
    ap.add_argument("--apply", action="store_true", help="write the named countries' rows into the table")
    args = ap.parse_args(argv)
    if args.apply and not args.countries:
        ap.error("--apply takes the countries to list: which outlines gain islands is chosen, not measured")
    from . import safewrite
    from .boundaries import BoundaryStore
    from .config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    store = BoundaryStore.from_config(cfg, allow_download=False)
    rows = {}
    for iso3 in args.countries or sorted(store.level0_codes()):
        try:
            store._refuse_if_no_subdivisions(iso3)
            row = measure(store, iso3, args.islands_from)
        except (LookupError, FileNotFoundError, RuntimeError, ValueError):
            continue                                             # a card with no first-level units
        if row is not None:
            rows[iso3] = row
            print("  " + "\t".join(row[c] for c in COLUMNS if c in row), flush=True)
    print(f"{len(rows)} countries whose units draw islands their outline lacks")
    if args.apply:
        path = table_path(cfg)
        rows = merged(load(path), rows, args.why)
        text = "\t".join(COLUMNS) + "\n" + "".join("\t".join(rows[k][c] for c in COLUMNS) + "\n" for k in sorted(rows))
        safewrite.write_text(path, text)
        load(path)
        print(f"  wrote {path}: {len(rows)} countries")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
