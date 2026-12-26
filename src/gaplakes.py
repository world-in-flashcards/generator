"""The countries whose parent gap holds rows the lakes cover whole (ruled 2026-11-18 by Jens Nordmark (@nordmarj)).

A subdivision card draws its country's parent gap - the country's ground its subdivisions leave out - one row per
polygon part (`prepared.Supply.gap_parts`). A row the lakes empty is kept whole (`prepared._punched_full`,
`engine.Card.punch`: "A row left empty is kept whole", so a dataset that models a lake as a region stays drawable). A
gap row is no region anyone asked to draw, so kept whole it is land drawn over the lake: Malawi's gap around
Chizumulu (the World Bank outline's enclave disc in Lake Malawi less GADM's island) was a beige disc with the island as
a white hole on MW-LK's map, its question tile and its siblings'. **A gap row the canvas's drawn lakes cover whole
(`engine.GAP_LAKE_COVER`) is not drawn** (`engine.Card.gap_polys`).

**Only the countries `assets/notes/gap_lake_countries.tsv` lists apply it and carry it in their key**
(`datastamp.gap_lakes_component`, on their subdivision cards; a country card draws no gap): those whose supply entry
has a gap row covered by lakes of any size, measured from the prepared store - a superset of the canvases the rule
changes, since a lake is drawn only from `lake_min_px` across. Every other country's cards are drawn exactly as before.

    uv run python -m src.gaplakes --countries [--apply]     # dry run unless --apply; reads build/store/supply/

Rerun it after the store's supply entries move: a world render's store build, a boundary repair, a lake change.
"""

from __future__ import annotations

import argparse
import csv
import re
import time
from pathlib import Path
from . import datasets

FILE = "gap_lake_countries.tsv"
COLUMNS = ("country", "rows", "max_km2", "measured")


def table_path(cfg) -> Path:
    """`gap_lake_countries.tsv`, beside the run's notes file."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / FILE


def load(path: Path) -> dict[str, dict[str, str]]:
    """``alpha-3 -> row``; empty where there is no table."""
    path = Path(path)
    if not path.is_file():
        return {}
    with open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError(f"{path}: columns {reader.fieldnames}, expected {list(COLUMNS)}")
        rows = {}
        for row in reader:
            iso3 = (row["country"] or "").strip()
            if not re.fullmatch(r"[A-Z]{3}", iso3):
                raise ValueError(f"{path}: {iso3!r} is not an alpha-3")
            if iso3 in rows:
                raise ValueError(f"{path}: {iso3} listed twice")
            rows[iso3] = row
    return rows


def covered_rows(layer, floor: float = 0.0) -> list[int]:
    """The rows of a gap layer (`prepared.Layer`) the lakes of at least ``floor`` m2 cover whole
    (`engine.GAP_LAKE_COVER` of the row's area), by the lake areas the store recorded inside each row."""
    from .engine import GAP_LAKE_COVER

    if layer is None or layer.lakes is None:
        return []
    out = []
    for r, lakes in enumerate(layer.lakes):
        area = float(layer.area_m2[r])
        if area > 0 and lakes and sum(ai for _, a, ai in lakes if a >= floor) >= GAP_LAKE_COVER * area:
            out.append(r)
    return out


def tally(entries, day: str) -> dict[str, dict[str, str]]:
    """The table's rows from ``(alpha-3, gap layer)`` pairs, one per supply entry. A country can have several entries
    (its first-level entry, ``<ISO3>-l2`` and one per first-level unit with second-level cards), and they share gap
    rows: a row is counted once per country, known by its area and the lake areas inside it."""
    found: dict[str, dict[tuple, float]] = {}
    for iso3, layer in entries:
        for r in covered_rows(layer):
            area = float(layer.area_m2[r])
            found.setdefault(iso3, {})[(area, tuple(tuple(x) for x in layer.lakes[r]))] = area / 1e6
    return {c: {"country": c, "rows": str(len(v)), "max_km2": f"{max(v.values()):.3f}", "measured": day}
            for c, v in sorted(found.items())}


def measure(root: Path) -> dict[str, dict[str, str]]:
    from . import prepared as P

    def entries():
        for path in sorted((Path(root) / "supply").glob("*.pkl")):
            sc = P.load(path)
            yield sc.iso3, sc.gap_parts

    return tally(entries(), time.strftime("%Y-%m-%d"))


def write(path: Path, rows: dict[str, dict[str, str]]) -> None:
    from . import safewrite

    lines = ["\t".join(COLUMNS)] + ["\t".join(rows[c][k] for k in COLUMNS) for c in sorted(rows)]
    safewrite.write_text(path, "\n".join(lines) + "\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="gaplakes", description=__doc__.split("\n")[0])
    ap.add_argument("--countries", action="store_true", help="the countries with a gap row the lakes cover whole")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    if not args.countries:
        ap.error("--countries")
    from . import prepared
    from .config import RunConfig

    t0 = time.time()
    cfg = RunConfig.load(Path("config.toml"))
    rows = measure(prepared.store_dir(cfg))
    path = table_path(cfg)
    old = load(path)
    print(f"[{time.time() - t0:6.0f}s] {len(rows)} countries; {len(set(rows) - set(old))} to add, "
          f"{len(set(old) - set(rows))} to drop")
    for c in sorted(rows):
        print(f"  {c}: {rows[c]['rows']} rows, up to {rows[c]['max_km2']} km2")
    if args.apply:
        write(path, rows)
        load(path)
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
