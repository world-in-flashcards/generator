"""The countries whose zone's holes near their land are tinted as internal water (ruled 2026-11-12 by Jens Nordmark
(@nordmarj): "Fix all").

Internal waters are tinted like the zone (ruled 2026-09-25 by Jens Nordmark (@nordmarj)): the holes of (land union
zone) that touch the land, less land and other maritime polygons (`boundaries.internal_waters`). Marine Regions cuts
its zones round reefs, drying banks and islets its own coastline draws and Natural Earth's land does not; those holes
touch no Natural Earth land, so without this rule they are taken for high-seas pockets and stay white inside the
tinted sea - Mayotte's barrier reef on all 17 of its subdivision cards, its contested sea tinted (MRGID 48944).
**A hole within a territorial sea of the land (`boundaries.ZONE_HOLE_REACH_NM`) is the country's too**: no high-seas
pocket comes within 200 nm of a coast.

**Only the countries `assets/notes/zone_hole_countries.tsv` lists apply it and carry it in their key**
(`datastamp.zone_holes_component`): those on one of whose cards the holes the rule adds cover at least `MIN_PX2`
pixels of the main map or the detail panel, a card counted only where it tints its waters (`workers.eez_for`).
Measured from the canvases the render recorded (`build/media/canvases.json`); every other country's waters are drawn
exactly as before.

    uv run python -m src.zoneholes --countries [--apply]     # dry run unless --apply; about 11 minutes

Rerun it after the EEZ file, Natural Earth's countries or `disputed_seas.tsv` change, or a world render moves the
canvases.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import time
from collections import defaultdict
from pathlib import Path
from . import datasets

FILE = "zone_hole_countries.tsv"
COLUMNS = ("country", "cards", "max_px2", "measured")
CANVASES = Path("build/media/canvases.json")
# A country is listed where the added holes cover at least this many pixels on one of its cards (ruled 2026-11-12
# by Jens Nordmark (@nordmarj): 16 px2 listed the USA, Russia and China for a speck on one card each).
MIN_PX2 = 200.0


def table_path(cfg) -> Path:
    """`zone_hole_countries.tsv`, beside the run's notes file."""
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


def added_holes(store, iso3: str):
    """What the rule adds to ``iso3``'s internal waters, in lon/lat, or None: its internal water with the reach
    less its internal water without, both computed afresh (the store's cache is the listed state)."""
    from shapely import make_valid


    listed = store.zone_hole_countries
    try:
        store.zone_hole_countries = {**listed, iso3: {}}
        store._internal_water.pop(iso3, None)
        wide = store.internal_water(iso3)
        store.zone_hole_countries = {k: v for k, v in listed.items() if k != iso3}
        store._internal_water.pop(iso3, None)
        narrow = store.internal_water(iso3)
    finally:
        store.zone_hole_countries = listed
        store._internal_water.pop(iso3, None)
    if wide is None or wide.is_empty:
        return None
    extra = make_valid(wide) if narrow is None or narrow.is_empty else make_valid(wide.difference(narrow))
    return None if extra.is_empty or extra.area <= 0 else extra


def measure(store, cfg, record: dict, t0: float) -> dict[str, dict[str, str]]:
    import geopandas as gpd
    from shapely import make_valid
    from shapely.geometry import box

    from . import workers
    from .boundaries import EEZ_CARD_COLUMN
    from .codes import Level, RegionCode

    countries = sorted(set(store.eez()[EEZ_CARD_COLUMN])
                       | {c for row in store.disputed_seas.values() for c in row["_held"]})
    added = {}
    for iso3 in countries:
        extra = added_holes(store, iso3)
        if extra is not None:
            added[iso3] = extra
    print(f"[{time.time() - t0:6.0f}s] {len(added)} countries' waters gain holes", flush=True)
    a2 = store.alpha2_to_alpha3()
    hits: dict[str, list[tuple[str, float]]] = defaultdict(list)
    maps = 0
    for name, entry in sorted(record.items()):
        if not name.endswith(("-m.svg", "-m.png")):     # the maps are SVG since 2026-11-11; PNG in older records
            continue
        maps += 1
        value = name[:-6]
        if re.fullmatch(r"[A-Z]{3}", value):
            country, level = value, 0
        else:
            country = value.split(".")[0] if "." in value else a2.get(value.split("-")[0], value.split("-")[0])
            level = 1
        if country not in added:
            continue
        code = RegionCode(value=value, level=Level(level), country=country)
        if workers.tinted_waters(store, cfg, code) is None:
            continue
        best = 0.0
        for role in ("main", "detail"):
            c = entry["canvases"].get(role)
            if not c:
                continue
            g = gpd.GeoSeries([added[country]], crs="EPSG:4326").to_crs(c["crs"]).iloc[0]
            best = max(best, make_valid(g).intersection(box(*c["extent"])).area / c["mpp"] ** 2)
        if best >= MIN_PX2:
            hits[country].append((value, best))
    if not maps:
        # A record naming no main map measures nothing; written, it would empty the list.
        raise SystemExit("the canvases record holds no main map (`<code>-m.svg`): nothing was measured")
    day = time.strftime("%Y-%m-%d")
    return {c: {"country": c, "cards": str(len(v)), "max_px2": f"{max(px for _, px in v):.0f}", "measured": day}
            for c, v in sorted(hits.items())}


def write(path: Path, rows: dict[str, dict[str, str]]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(COLUMNS) + "\n")
        for c in sorted(rows):
            fh.write("\t".join(rows[c][k] for k in COLUMNS) + "\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="zoneholes", description=__doc__.split("\n")[0])
    ap.add_argument("--countries", action="store_true", help="the countries the rule changes visibly")
    ap.add_argument("--canvases", type=datasets.resolve, default=CANVASES)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    if not args.countries:
        ap.error("--countries")
    from dataclasses import replace

    from . import workers
    from .config import RunConfig

    t0 = time.time()
    cfg = replace(RunConfig.load(Path("config.toml")), eez_path=datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip"))
    store = workers.store_for(cfg)
    record = json.loads(args.canvases.read_text(encoding="utf-8"))
    rows = measure(store, cfg, record, t0)
    path = table_path(cfg)
    old = load(path)
    print(f"[{time.time() - t0:6.0f}s] {len(rows)} countries; {len(set(rows) - set(old))} to add, "
          f"{len(set(old) - set(rows))} to drop")
    for c in sorted(rows):
        print(f"  {c}: {rows[c]['cards']} cards, up to {rows[c]['max_px2']} px2")
    if args.apply:
        write(path, rows)
        load(path)
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
