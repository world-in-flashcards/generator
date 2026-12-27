"""The maritime borders of the zones no card holds (ruled 2026-12-27 by Jens Nordmark (@nordmarj): "Draw all 14").

Every map draws the borders of the sea zones (`wif_map.engine.Card.zone_polys`), but `BoundaryStore.eez` keeps only the
zones a country card holds. The other 14 - Hawaii, Alaska, the Azores, Madeira, the Canaries, the Galapagos, the Andaman
and Nicobar Islands, Easter Island, Trindade, the Prince Edward Islands, Macquarie, Oecusse, and the Serrana and
Quitasueno banks (`BoundaryStore.unheld_zones`) - had a line on no map. They are drawn like every other zone's:

- **as a border only**: which card tints such a zone is unchanged (`BoundaryStore.outlying_zones`), and a card that
  tints one draws its outline with the tint, so the border is left out there;
- **in the drawing only**: the sea a country's gaps are measured against (`Card.sea`) reads the zones it read before,
  so no land moves;
- **from a store entry of their own** (`zone_borders`), so the sea entry, whose digest every map's key holds, stays.

**The list decides**: only a card or a question map `zone_border_maps.tsv` lists draws them and carries the rule in its
key; every other map is drawn and keyed as before. A row is a map where they add at least `MIN_NEW_PX` of line that no
land covers and no border beside it already draws. The measurement works on the geometry a render would draw, never on
the maps drawn, so a listed map stays listed when it is measured again. The question maps are measured on the views the
last build recorded. Rerun after anything that moves a canvas:

    uv run --no-sync python -m src.zoneborders --cards [--apply] [--jobs 8] [--report OUT.json]
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from . import datasets

LIST_FILE = "zone_border_maps.tsv"
COLUMNS = ("kind", "map", "new_px", "zones", "measured")
CARD, QUESTION = "card", "question"
# Bump when how the borders are drawn on a listed map changes.
ALGORITHM_VERSION = 1
# Bump when what the store entry holds changes.
ENTRY_VERSION = 1
ENTRY = "zone_borders"
# The least new line, in canvas pixels, that lists a map; and how near a border already drawn a line is no new one.
MIN_NEW_PX = 5.0
SAME_LINE_PX = 1.0

_CACHE: dict = {}


# --- the list ----------------------------------------------------------------------------------------------------

def table_path(cfg) -> Path:
    """`zone_border_maps.tsv`, beside the run's master file of note text (`assets/notes/`)."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / LIST_FILE


def load(path: Path) -> dict[tuple[str, str], dict[str, str]]:
    """``(kind, map) -> row``: a card's code, or a question map's stem (``M49-057``, ``MEX``). Empty where there is no
    table. Read strictly: the columns, the kinds, and no map twice."""
    path = Path(path)
    if not path.is_file():
        return {}
    with open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError(f"{path}: columns {reader.fieldnames}, expected {list(COLUMNS)}")
        rows: dict[tuple[str, str], dict[str, str]] = {}
        for row in reader:
            key = (row["kind"], row["map"])
            if key[0] not in (CARD, QUESTION) or not key[1]:
                raise ValueError(f"{path}: {key} is no card and no question map")
            if key in rows:
                raise ValueError(f"{path}: {key} listed twice")
            rows[key] = row
    return rows


def write(path: Path, rows: dict[tuple[str, str], dict[str, str]]) -> None:
    """The table, sorted by kind and map, through `safewrite`."""
    from . import safewrite

    safewrite.write_text(Path(path), "\t".join(COLUMNS) + "\n" + "".join(
        "\t".join(str(rows[key][c]) for c in COLUMNS) + "\n" for key in sorted(rows)))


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


def component() -> dict:
    """What a listed map's key holds. The zones themselves are in the sea entry's digest (its world component names the
    EEZ file and the rule that finds a zone's card), which every map's key holds already."""
    return {"algorithm": ALGORITHM_VERSION}


# --- the store entry ---------------------------------------------------------------------------------------------

def entry_key(sea_digest: str) -> dict:
    from . import prepared

    return prepared._keyed({"entry": ENTRY_VERSION, "sea_entry": sea_digest})


def build(store) -> dict:
    """The unheld zones as a layer of the store's levels, built as the sea entry's zones are, with each zone's MRGID and
    its geometry made valid (what `BoundaryStore.outlying_zones` hands a card that tints it)."""
    import shapely

    from . import prepared as P

    zones = store.unheld_zones()
    zones = zones[~zones.geometry.isna() & ~zones.geometry.is_empty]
    geoms = list(zones.geometry.values)
    return {"layer": P.build_layer(ENTRY, list(zones.index), geoms, None, P.ALL_LEVELS),
            "mrgid": [int(m) for m in zones["MRGID"]], "geoms": list(shapely.make_valid(geoms))}


def tinted_rows(entry: dict, tinted_zones) -> list[int]:
    """The entry's zones among those a card tints, by their geometry: the tint draws their outline."""
    import shapely

    out = []
    for zone in tinted_zones or ():
        zone = shapely.make_valid(zone)
        out += [i for i, g in enumerate(entry["geoms"]) if g.bounds == zone.bounds and g.equals(zone)]
    return out


# --- the measurement ---------------------------------------------------------------------------------------------

def new_lines(card, view, plan: dict) -> dict[int, float]:
    """``MRGID -> px`` of border the unheld zones add on a canvas: inside it, under no land, and not along a border or a
    tint's edge drawn there already (`SAME_LINE_PX`). Whether the card is listed changes nothing."""
    import numpy as np
    import shapely

    from . import engine

    entry = card.eng.unheld_zones()
    drop = () if card.region_question or card.card.get("sea_untinted") else tinted_rows(entry, plan["tinted_zones"])
    polys, rows = card._layer_polys(entry["layer"], view, np.asarray(list(drop), dtype=np.int64))
    if not len(polys):
        return {}
    canvas = shapely.box(*view.extent)
    lines: dict = {}
    for poly, row in zip(polys, rows):
        line = shapely.intersection(shapely.boundary(poly), canvas)
        if line.length > 0:
            lines.setdefault(int(row), []).append(line)
    if not lines:
        return {}
    land = [p for _role, layer, _rows, _keys in card.land_layers(view, plan["detached"]) for p in layer]
    land += list(card.target_drawn(view))
    cover = engine.seaside_cover(land, view.mpp)
    beside = list(card.held_zone_polys(view)[0])
    own = card.own_waters_polys(view) if plan["eez"] and not card.region_question else None
    beside += [] if own is None else list(own)
    drawn = shapely.boundary(np.asarray(beside, dtype=object)) if beside else np.zeros(0, dtype=object)
    out = {}
    for row, parts in lines.items():
        line = shapely.union_all(parts)
        if cover is not None:
            line = shapely.difference(line, cover)
        near = drawn[shapely.dwithin(drawn, line, SAME_LINE_PX * view.mpp)] if len(drawn) else drawn
        if len(near):
            near = shapely.intersection(near, shapely.box(*view.padded()))
            line = shapely.difference(line, shapely.union_all(shapely.buffer(near, SAME_LINE_PX * view.mpp)))
        if line.length > 0:
            out[entry["mrgid"][row]] = line.length / view.mpp
    return out


def _card_batch(args) -> list:
    """``[(code, {MRGID: px}, error)]``; the cards of one frame that tint alike share one measurement."""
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
                       tuple(tinted_rows(eng.unheld_zones(), plan["tinted_zones"])), rc.is_country and rc.value)
                if key not in seen:
                    seen[key] = new_lines(card, main, plan)
            out.append((rc.value, seen[key], None))
        except Exception as exc:  # noqa: BLE001 - reported, never silent
            out.append((rc.value, {}, f"{type(exc).__name__}: {exc}"))
    return out


def _question(args) -> tuple:
    """One question map's stem, on the view and the tiles the build recorded: the most any of its files gains."""
    job, view, files = args
    from . import engine, prepared as P, questionmaps

    try:
        _eng, card = questionmaps._engine_card(job)
        crs, extent, w, h = view
        main = P.View("main", crs, extent, (extent[2] - extent[0]) / w)
        plan = {"tinted_zones": [], "eez": False, "detached": False}
        best: dict = {}
        with engine._centroid_memo():
            views = [main]
            for name in files:
                tile = re.search(r"-q(\d+)-(\d+)-(\d+)\.svg$", name)
                if tile:
                    _, box, tw, _ = questionmaps.tile_view(main, w, h, *map(int, tile.groups()))
                    views.append(P.View("main", crs, box, (box[2] - box[0]) / tw))
            for v in views:
                found = new_lines(card, v, plan)
                if sum(found.values()) > sum(best.values()):
                    best = found
        return job.stem, best, None
    except Exception as exc:  # noqa: BLE001 - reported, never silent
        return job.stem, {}, f"{type(exc).__name__}: {exc}"


def rows_over(found: dict, day: str) -> dict:
    """The rows of the maps some zone adds at least `MIN_NEW_PX` to; ``found``: (kind, map) -> {MRGID: px}."""
    out = {}
    for (kind, name), px in found.items():
        zones = {m: v for m, v in px.items() if v >= MIN_NEW_PX}
        if zones:
            out[kind, name] = {"kind": kind, "map": name, "new_px": f"{sum(zones.values()):.0f}",
                               "zones": " ".join(str(m) for m in sorted(zones)), "measured": day}
    return out


def measure(cfg, codes: list, question_work: list, jobs: int) -> tuple[dict, list]:
    """``(kind, map) -> {MRGID: px}`` for every card and question map, and the errors."""
    batches: dict = {}
    for rc in codes:
        batches.setdefault(rc.country, []).append(rc)
    found: dict = {}
    errors: list = []
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        # The heavy countries first, so none is left running alone at the end.
        futures = [pool.submit(_card_batch, (cfg, b)) for b in sorted(batches.values(), key=len, reverse=True)]
        questions_ = [pool.submit(_question, work) for work in question_work]
        for future in as_completed(futures):
            for code, px, error in future.result():
                found[CARD, code] = px
                errors += [(code, error)] if error else []
        print(f"  {len(codes)} cards measured", flush=True)
        for future in as_completed(questions_):
            stem, px, error = future.result()
            found[QUESTION, stem] = px
            errors += [(stem, error)] if error else []
    return found, errors


def question_work(cfg, codes: list) -> list:
    """``[(job, view, files)]`` for every question map the last build recorded (`cli.SHARED_MAPS_STATE`)."""
    from types import SimpleNamespace

    from . import cli, defunct

    state = json.loads((Path(cfg.build_dir) / cli.SHARED_MAPS_STATE).read_text(encoding="utf-8"))
    recorded = state.get("qmaps") or {}
    dead = set(defunct.codes(cfg.notes_file))
    live = [c for c in codes if c.value not in dead]
    jobs, _ = cli._question_jobs(cfg, live, SimpleNamespace(dir=Path(cfg.build_dir)), lambda c: "", {}, state)
    return [(job, recorded[job.stem]["view"], recorded[job.stem]["files"]) for job, _ in jobs
            if (recorded.get(job.stem) or {}).get("view")]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="zoneborders", description=__doc__.split("\n")[0])
    ap.add_argument("--cards", action="store_true", help="measure every card and question map")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--report", type=datasets.resolve, help="write every map's new line per zone here as JSON")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    if not args.cards:
        ap.error("--cards")
    from dataclasses import replace

    from . import engine, overlaycards
    from .config import RunConfig

    t0 = time.time()
    cfg = RunConfig.load(Path("config.toml"))
    cfg = replace(cfg, eez_path=datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip"))
    path = table_path(cfg)
    old = load(path)
    codes = overlaycards.world_codes(cfg)
    work = question_work(cfg, codes)
    engine.engine_for(cfg).unheld_zones()       # built once here, not by every worker
    print(f"[{time.time() - t0:.0f} s] {len(codes)} cards, {len(work)} question maps", flush=True)
    found, errors = measure(cfg, codes, work, args.jobs)
    for name, error in sorted(errors):
        print(f"  error {name}: {error}")
    rows = rows_over(found, time.strftime("%Y-%m-%d"))
    if args.report:
        args.report.write_text(json.dumps({f"{k} {n}": px for (k, n), px in sorted(found.items()) if px}, indent=1),
                               encoding="utf-8")
    print(f"[{time.time() - t0:.0f} s] {LIST_FILE}: {sum(k == CARD for k, _ in rows)} cards, "
          f"{sum(k == QUESTION for k, _ in rows)} question maps; {len(set(rows) - set(old))} to add, "
          f"{len(set(old) - set(rows))} to drop")
    if args.apply:
        if errors:
            print("  not written: errors above")
            return 1
        write(path, rows)
        load(path)
        print(f"  wrote {path}")
    return 1 if errors else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
