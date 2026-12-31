"""The cards the map design sweep's overlay rules change (ruled 2026-11-20 by Jens Nordmark (@nordmarj), on
`reports/map_design_sweep_2026-11-20/REPORT.md`), measured from every card's plan, never decided at run time.

Two tables beside the notes file, each a person-readable list of the cards a rule changes; only a listed card applies
its rule and carries it in its key (`datastamp.frame_ring_component`, `datastamp.overlay_above_component`), so every
other card's map is drawn and keyed exactly as before:

- `frame_ring_cards.tsv` - **the ring returns where the detail frame would be smaller than it, nor is a frame drawn
  where the panel is no finer than the map** (`render.main_frame_drawn`, `engine.Card.frame_ring_change`): the cards
  whose main map draws the detail frame today and would not under the rule. ``why`` is ``coarse`` (the panel no finer
  than the map) or ``small`` (the frame's longer side under the ring's diameter).
- `overlay_above_cards.tsv` - **a line drawn above the highlight is drawn in the overlay too**
  (`render.ABOVE_HIGHLIGHT_ALGORITHM_VERSION`, `engine.Card.above_highlight`): the subdivision cards framed on their
  country (a stacked card) whose border lines or disputed overlays meet their own drawn land, grown by
  `render.above_highlight_reach_px`. No floor: any line or overlay the overlay would redraw lists the card.

    uv run --no-sync python -m src.overlaycards --cards [--apply] [--jobs 6]

Each candidate's plan is decided by the engine (`engine.Card.decide`) on the prepared store, as a render decides it;
nothing is drawn. Rerun after anything that moves a canvas, a ring or a disputed overlay (a world render, a
`disputed_cards.tsv` re-measure).
"""

from __future__ import annotations

import argparse
import csv
import json
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from . import datasets

FRAME_RING = "frame_ring_cards.tsv"
OVERLAY_ABOVE = "overlay_above_cards.tsv"
COLUMNS = {FRAME_RING: ("code", "why", "frame_px", "ring_px", "zoom", "measured"),
           OVERLAY_ABOVE: ("code", "lines_px", "overlays_px2", "measured")}
CODES_CACHE = Path("reports/map_fixes_2026-11-20/overlay/world_codes.json")


def table_path(cfg, name: str) -> Path:
    """A table beside the run's notes file."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / name


def load(path: Path) -> dict[str, dict[str, str]]:
    """``code -> row``; empty where there is no table."""
    path = Path(path)
    if not path.is_file():
        return {}
    columns = COLUMNS[path.name]
    with open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        if tuple(reader.fieldnames or ()) != columns:
            raise ValueError(f"{path}: columns {reader.fieldnames}, expected {list(columns)}")
        rows = {}
        for row in reader:
            code = (row["code"] or "").strip()
            if not code:
                continue
            if code in rows:
                raise ValueError(f"{path}: {code} listed twice")
            rows[code] = row
    return rows


def write(path: Path, rows: dict[str, dict[str, str]]) -> None:
    columns = COLUMNS[Path(path).name]
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(columns) + "\n")
        for code in sorted(rows):
            fh.write("\t".join(str(rows[code][c]) for c in columns) + "\n")


# --- the measurement ---------------------------------------------------------------------------------------------

def world_codes(cfg, cache: Path = CODES_CACHE) -> list:
    """Every world card (`lakesurvey.world_codes`), kept in ``cache`` as (value, level, country): building the store
    for it takes about ten minutes. A cache that lacks a second-level card or a unit of a tier the tables declare was
    written before the card was, and is rebuilt."""
    from . import secondlevel
    from .boundaries import TIER_UNITS
    from .codes import Level, RegionCode

    rows = json.loads(cache.read_text(encoding="utf-8")) if cache.is_file() else None
    if rows is not None and not {*secondlevel.units(), *TIER_UNITS} <= {row[0] for row in rows}:
        rows = None
    if rows is None:
        from . import lakesurvey
        from .boundaries import BoundaryStore

        store = BoundaryStore.from_config(cfg)
        rows = [[c.value, c.level.value, c.country] for c in lakesurvey.world_codes(store, cfg)]
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(rows), encoding="utf-8")
    return [RegionCode(value=v, level=Level(lv), country=c) for v, lv, c in rows]


def measure_card(card, plan, day: str) -> dict:
    """``{table: row}`` for one decided card: the rows it takes, if any."""
    out = {}
    if card.frame_ring_change(plan):
        outline, detail_mpp = card._main_frame(plan)
        b = outline.bounds
        mpp = plan["main"].mpp
        frame_px = max(b[2] - b[0], b[3] - b[1]) / mpp
        coarse = detail_mpp is not None and detail_mpp >= mpp
        ring = plan["marker_radius"]
        out[FRAME_RING] = {"code": card.code, "why": "coarse" if coarse else "small", "frame_px": f"{frame_px:.1f}",
                           "ring_px": "-" if ring is None else f"{2 * ring:.1f}",
                           "zoom": "-" if not detail_mpp else f"{mpp / detail_mpp:.3f}", "measured": day}
    if not card.is_country and plan.get("on_frame") and (card.overlays is not None or card.border_lines is not None):
        px = card.above_highlight_px(plan)
        if px["lines"] > 0 or px["overlays"] > 0:
            out[OVERLAY_ABOVE] = {"code": card.code, "lines_px": f"{px['lines']:.1f}",
                                  "overlays_px2": f"{px['overlays']:.1f}", "measured": day}
    return out


def _batch(args) -> list:
    cfg, codes, day = args
    from . import engine

    eng = engine.engine_for(cfg)
    out = []
    for rc in codes:
        try:
            card = engine.Card(eng, rc)
            with engine._centroid_memo():
                plan = card.decide()
                out.append((rc.value, measure_card(card, plan, day), None))
        except Exception as exc:  # noqa: BLE001 - reported, never silent
            out.append((rc.value, {}, f"{type(exc).__name__}: {exc}"))
    return out


def candidates(codes: list, disputed: dict, canvases: dict | None) -> list:
    """The cards either rule can change: a card whose recorded canvases hold a detail panel (or that has no record),
    and a listed disputed subdivision card."""
    out = []
    for rc in codes:
        rec = (canvases or {}).get(f"{rc.value}-m.svg") or (canvases or {}).get(f"{rc.value}-m.png")
        detail = rec is None or bool((rec.get("canvases") or {}).get("detail"))
        if detail or (not rc.is_country and rc.value in disputed):
            out.append(rc)
    return out


def measure(cfg, codes: list, jobs: int) -> tuple[dict, list]:
    day = time.strftime("%Y-%m-%d")
    batches: dict = {}
    for rc in codes:
        batches.setdefault(rc.country, []).append(rc)
    found = {FRAME_RING: {}, OVERLAY_ABOVE: {}}
    errors = []
    work = [(cfg, b, day) for b in sorted(batches.values(), key=len, reverse=True)]
    done = 0
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        for future in as_completed([pool.submit(_batch, w) for w in work]):
            for code, rows, error in future.result():
                done += 1
                if error:
                    errors.append((code, error))
                for table, row in rows.items():
                    found[table][code] = row
            print(f"  {done}/{len(codes)} cards measured", flush=True)
    return found, errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="overlaycards", description=__doc__.split("\n")[0])
    ap.add_argument("--cards", action="store_true", help="measure every candidate card")
    ap.add_argument("--only", nargs="*", help="measure these codes only (a dry run; never --apply)")
    ap.add_argument("--canvases", type=datasets.resolve, default=Path("build/media/canvases.json"))
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--report", type=datasets.resolve, help="write the measured rows here as JSON too")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    if not args.cards:
        ap.error("--cards")
    if args.only and args.apply:
        ap.error("--only measures a few cards: never --apply")
    from dataclasses import replace

    from . import boundaries
    from .config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    cfg = replace(cfg, eez_path=datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip"))
    codes = world_codes(cfg)
    if args.only:
        codes = [c for c in codes if c.value in set(args.only)]
    else:
        canvases = json.loads(args.canvases.read_text(encoding="utf-8")) if args.canvases.is_file() else None
        disputed = boundaries._disputed_tables(cfg)["disputed_cards"]
        codes = candidates(codes, disputed, canvases)
    print(f"{len(codes)} candidate cards", flush=True)
    found, errors = measure(cfg, codes, args.jobs)
    for code, error in sorted(errors):
        print(f"  error {code}: {error}")
    if args.report:
        args.report.write_text(json.dumps({"found": found, "errors": errors}, indent=1), encoding="utf-8")
    for table in (FRAME_RING, OVERLAY_ABOVE):
        path = table_path(cfg, table)
        old = load(path)
        rows = found[table]
        print(f"{table}: {len(rows)} cards; {len(set(rows) - set(old))} to add, {len(set(old) - set(rows))} to drop")
        if args.apply:
            if errors:
                print("  not written: errors above")
                continue
            write(path, rows)
            load(path)
            print(f"  wrote {path}")
    return 1 if errors else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
