"""A country's row of the shared world layer, drawn from the outline of its own card.

Every map draws the countries round its region from one layer, Natural Earth's countries
(`BoundaryStore.countries`). A country card may be drawn from another dataset (`level0_sources.toml`), so the same
country had two outlines: its own card's, and the one its neighbours' maps show. Natural Earth draws Ceuta at 42.9 km2
against the published 18.5, and on Morocco's maps it stood out past the provinces round it.

**The rule**: a listed country's row is taken from its own card's outline (`BoundaryStore.country_geometry`) part by
part. The parts of the two outlines that touch each other form one group (:func:`groups`):

- a group that touches no other country's row is replaced: the old parts leave the layer, the new ones enter it;
- **a group that touches another row keeps Natural Earth's parts.** The rows of that layer share their borders vertex
  for vertex, and a line from another dataset beside them opens gaps and overlaps along the whole border: 1,131 km2 of
  gap and 599 km2 of overlap for Spain, 2,672 and 1,726 for Malawi;
- unless the country's row names it by a point inside it (`border_parts`: Ceuta, Melilla). It is then replaced, every
  other row loses its new ground, and the ground it leaves goes to the neighbours as the card's own dataset draws them,
  then as GADM does (`level0.gap_fills`): the two outlines still meet, and what neither draws is water.

**The list decides** (`neighbour_outlines.tsv`): Spain, for Ceuta, Melilla and its islands, and every country whose own
card's outline differs from Natural Earth's row and touches no other country's (ruled 2026-12-28 by Jens Nordmark
(@nordmarj)). The rows as assembled here are what the world component of every map's
key hashes (`datastamp.countries_digest`): editing the table, or a dataset a listed row is drawn from, redraws every map.

    uv run python -m src.neighbouroutlines [ISO3 ...]    # what the rule would change, per country; writes nothing
    uv run python -m src.neighbouroutlines ISO3 ... [--border-parts "LON LAT; ..."] --why TEXT --apply
"""

from __future__ import annotations

import argparse
import csv
import re
import time
from dataclasses import dataclass
from pathlib import Path

from . import datasets

FILE = "neighbour_outlines.tsv"
# A border part is thinned to this many degrees (about 100 m) before it is drawn, and so is the neighbour's outline the
# ground it leaves is read from, which is grown by twice as much so that the two still meet. Natural Earth's rows have a
# vertex every kilometre or so, and a map is centred on the mean of its country's vertices: Ceuta's and Melilla's borders
# as published gave Morocco's row 2,400 vertices more than its 1,019, and turned every Moroccan map by about three degrees.
THIN_DEG = 0.001
COLUMNS = ("country", "border_parts", "ne_km2", "drawn_km2", "kept_km2", "measured", "#why")


def table_path(cfg) -> Path:
    """`neighbour_outlines.tsv`, beside the run's notes file."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / FILE


def points(text: str) -> tuple[tuple[float, float], ...]:
    """The ``lon lat`` points of a `border_parts` cell, separated by ``;``. **Raises ValueError** on anything else."""
    out = []
    for item in filter(None, (t.strip() for t in (text or "").split(";"))):
        parts = item.split()
        if len(parts) != 2:
            raise ValueError(f"{item!r} is not a `lon lat` point")
        lon, lat = map(float, parts)
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError(f"{item!r} is not a `lon lat` point")
        out.append((lon, lat))
    return tuple(out)


def load(path: Path) -> dict[str, dict[str, str]]:
    """``alpha-3 -> row``; empty where there is no table. Read strictly: the columns, no country twice, points that
    are points, and a reason in every row."""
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
            try:
                points(row["border_parts"])
            except ValueError as exc:
                raise ValueError(f"{path}: {iso3}: {exc}") from exc
            if not (row["#why"] or "").strip():
                raise ValueError(f"{path}: {iso3} has no #why")
            rows[iso3] = row
    return rows


@dataclass
class Group:
    """Parts of a country's two outlines that touch each other: ``old`` Natural Earth's, ``new`` its own card's, and
    ``beside`` the other rows they touch."""

    old: list
    new: list
    beside: list[str]


def _polygons(geometry) -> list:
    from .outlineislands import _polygons as polygons

    return polygons([geometry])


def groups(world, iso3: str, new) -> list[Group]:
    """The groups of Natural Earth's row ``iso3`` in ``world`` and the outline ``new``. A row that is a second copy of a
    sovereign's ground (``also_own``) is no neighbour."""
    import numpy as np
    import shapely

    old_parts, new_parts = _polygons(world.geometry.loc[iso3]), _polygons(new)
    parts = np.asarray([*old_parts, *new_parts], dtype=object)
    tree = shapely.STRtree(parts)
    parent = list(range(len(parts)))

    def root(i):
        while parent[i] != i:
            parent[i] = i = parent[parent[i]]
        return i

    # The few old parts against all: the parts of one outline touch no other of the same.
    for a, b in zip(*tree.query(parts[:len(old_parts)], predicate="intersects")):
        parent[root(int(a))] = root(int(b))
    rows = world[world.index != iso3]
    if "also_own" in rows.columns:
        rows = rows[~rows["also_own"].astype(bool)]
    rows = rows[rows.geometry.notna() & ~rows.geometry.is_empty]
    labels, beside = list(rows.index), {}
    for row, part in zip(*tree.query(np.asarray(rows.geometry.values, dtype=object), predicate="intersects")):
        beside.setdefault(root(int(part)), set()).add(str(labels[int(row)]))
    out: dict[int, Group] = {}
    for i, part in enumerate(parts):
        group = out.setdefault(root(i), Group([], [], sorted(beside.get(root(i), ()))))
        (group.old if i < len(old_parts) else group.new).append(part)
    return list(out.values())


def replaced(world, iso3: str, new, border_parts=(), outline_for=None):
    """``world`` with the row ``iso3`` drawn from ``new``, group by group (the module's rule). ``outline_for(neighbour,
    stage)`` is `level0.gap_fills`' reader of a neighbour's outline.

    **Raises LookupError** where a point of ``border_parts`` lies in no group, or in one that touches no other row (it
    is replaced without being named): the data moved under the table."""
    import shapely
    from shapely.geometry import Point

    from . import level0
    from wif_map.readers import cut_own_ground

    if iso3 not in world.index:
        raise LookupError(f"{FILE}: {iso3} has no row in the world layer")
    found = groups(world, iso3, new)
    named = []
    for lon, lat in border_parts:
        group = next((g for g in found if any(p.covers(Point(lon, lat)) for p in (*g.old, *g.new))), None)
        if group is None or not group.beside:
            raise LookupError(f"{FILE}: {iso3}: {lon:g} {lat:g} lies in no part that touches another country's row")
        named.append(group)

    def thinned(neighbour, stage):
        outline = outline_for(neighbour, stage)
        return outline if outline is None or outline.is_empty else shapely.make_valid(
            shapely.simplify(outline, THIN_DEG)).buffer(2 * THIN_DEG, join_style="mitre")

    out = world.copy()
    kept = []
    for group in found:
        if not group.beside:
            kept += group.new
        elif not any(group is g for g in named):
            kept += group.old
    for group in named:
        parts = [p for p in _polygons(shapely.simplify(shapely.union_all(group.new), THIN_DEG))] if group.new else []
        ground = shapely.union_all(parts) if parts else shapely.Polygon()
        gap = shapely.union_all(group.old).difference(ground) if group.old else shapely.Polygon()
        others = cut_own_ground(out[out.index != iso3], ground, min_share=0.0)
        out.loc[others.index, "geometry"] = others.geometry
        fills = {} if gap.is_empty or outline_for is None else level0.gap_fills(gap, group.beside, thinned)
        for neighbour, piece in sorted(fills.items()):
            own = shapely.make_valid(out.geometry.loc[neighbour])
            joined = shapely.make_valid(shapely.union_all([own, piece.buffer(level0.SEAM_DEG, join_style="mitre")])).difference(ground)
            # A crumb of the gap apart from the neighbour's ground, where two datasets' coasts cross, is no island of it.
            joined = [p for p in _polygons(joined) if p.intersects(own)]
            out.loc[neighbour, "geometry"] = shapely.multipolygons(joined) if len(joined) > 1 else joined[0]
        kept += parts
    out.loc[iso3, "geometry"] = shapely.multipolygons(kept) if len(kept) > 1 else kept[0]
    return out


def km2(geometry) -> float:
    from pyproj import Geod

    geod = Geod(ellps="WGS84")
    return sum(abs(geod.geometry_area_perimeter(p)[0]) for p in _polygons(geometry)) / 1e6 if geometry is not None else 0.0


def measure(store, iso3: str, border_parts: str = "") -> dict[str, str]:
    """The row of ``iso3``, less its reason, measured on Natural Earth's rows as published (`BoundaryStore`'s
    ``natural_earth_rows``): the land of its row there, as the rule draws it, and of its groups that keep it because
    they touch another country's."""
    world = store.natural_earth_rows()
    new = store.country_geometry(iso3)
    named = points(border_parts)
    after = replaced(world, iso3, new, named, store.neighbour_reader(iso3))
    from shapely.geometry import Point

    kept = [g for g in groups(world, iso3, new) if g.beside
            and not any(p.covers(Point(q)) for q in named for p in (*g.old, *g.new))]
    return {"country": iso3, "border_parts": "; ".join(f"{lon:g} {lat:g}" for lon, lat in named),
            "ne_km2": f"{km2(world.geometry.loc[iso3]):.1f}", "drawn_km2": f"{km2(after.geometry.loc[iso3]):.1f}",
            "kept_km2": f"{sum(km2(p) for g in kept for p in g.old):.1f}", "measured": time.strftime("%Y-%m-%d")}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="neighbouroutlines", description=__doc__.split("\n")[0])
    ap.add_argument("countries", nargs="*", metavar="ISO3",
                    help="only these countries (default: every country card drawn from another outline than its row)")
    ap.add_argument("--border-parts", default="", help='points inside the parts to replace that touch a neighbour: "LON LAT; ..."')
    ap.add_argument("--why", help="with --apply: the reason of the named countries' rows (default: the one they give)")
    ap.add_argument("--apply", action="store_true", help="write the named countries' rows into the table")
    args = ap.parse_args(argv)
    if args.apply and not args.countries:
        ap.error("--apply takes the countries to list: which rows are replaced is chosen, not measured")
    if args.border_parts and len(args.countries) != 1:
        ap.error("--border-parts takes one country")
    from . import safewrite
    from .boundaries import BoundaryStore
    from .config import RunConfig
    from .outlineislands import merged

    cfg = RunConfig.load(Path("config.toml"))
    store = BoundaryStore.from_config(cfg, allow_download=False)
    layer = set(store.natural_earth_rows().index)
    rows = {}
    for iso3 in args.countries or sorted((set(store.level0.rows) | set(store.outline_island_countries)) & layer):
        listed = store.neighbour_outlines.get(iso3, {})
        rows[iso3] = measure(store, iso3, args.border_parts or listed.get("border_parts", ""))
        print("  " + "\t".join(rows[iso3][c] for c in COLUMNS if c in rows[iso3]), flush=True)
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
