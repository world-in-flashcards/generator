"""The cards the map rules of the whole-deck inspection of 2026-11-29 change, measured from every card's plan, never
decided at run time.

Three tables beside the notes file, each a person-readable list of the cards a rule changes; only a listed card
applies its rule and carries it in its key (`datastamp.part_rings_component`, `datastamp.frame_growth_component`,
`datastamp.lake_open_component`), so every other card's map is drawn and keyed exactly as before:

- `part_ring_cards.tsv` - **parts the main map's mark leaves out are ringed** (`render.PART_RINGS_ALGORITHM_VERSION`,
  `engine.Card.part_rings`): the cards whose main map has a group of their land too small to read that neither the
  detail frame drawn on it nor the card's ring covers, and that the rule finds room to ring whole and clear of its
  land, the frame and the other rings; and those whose own ring is so wide that its parts' rings replace it. ``rings``
  is how many rings the rule adds. Overlay only.
- `frame_growth_cards.tsv` - **growth counts the card's own region** (`render.FRAME_GROWTH_ALGORITHM_VERSION`): the
  subdivision cards on their country's frame whose canvas the rule changes, in a country whose cards on that frame do
  not all share one canvas today. ``canvas_km`` and ``grown_km`` are the main map's width without and with it.
- `lake_open_cards.tsv` - **a dendritic added lake is drawn without its sub-pixel arms**
  (`render.LAKE_OPEN_ALGORITHM_VERSION`): the cards drawing an added lake whose arms the rule drops on the main map or
  the detail panel, at least `LAKE_OPEN_LIST_PX2` pixels of them. ``lakes`` names them, ``removed_px2`` sums what is
  dropped.

    uv run --no-sync python -m src.maprules --cards [--apply [TABLE ...]] [--jobs 6] [--only CODE ...]
                                            [--report OUT.json]

**A table's existence is what switches its rule on**, since only a listed card applies it. So `--apply` alone rewrites
the tables that are there and never makes one: a rule with no table stays off however often the lists are measured. To
switch a rule on, name its table (`--apply lake_open_cards.tsv`); only the tables named are then written.

Each card's plan is decided by the engine (`engine.Card.decide`) on the prepared store, as a render decides it;
nothing is drawn. Rerun after anything that moves a canvas, a panel or an added lake.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from . import datasets

PART_RINGS = "part_ring_cards.tsv"
FRAME_GROWTH = "frame_growth_cards.tsv"
LAKE_OPEN = "lake_open_cards.tsv"
TABLES = (PART_RINGS, FRAME_GROWTH, LAKE_OPEN)
COLUMNS = {PART_RINGS: ("code", "rings", "measured"),
           FRAME_GROWTH: ("code", "canvas_km", "grown_km", "measured"),
           LAKE_OPEN: ("code", "lakes", "removed_px2", "measured")}
# A card is listed for the lake rule where the rule drops at least this many pixels of its lakes on one canvas: a
# few stray pixels of a lake's corners are no blot.
LAKE_OPEN_LIST_PX2 = 10.0
# Two canvases are the same where their widths differ by less than this share.
SAME_CANVAS = 0.01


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
    """The table, sorted by code, through `safewrite`."""
    from . import safewrite

    columns = COLUMNS[Path(path).name]
    buf = io.StringIO()
    buf.write("\t".join(columns) + "\n")
    for code in sorted(rows):
        buf.write("\t".join(str(rows[code][c]) for c in columns) + "\n")
    safewrite.write_text(path, buf.getvalue(), encoding="utf-8", newline="\n")


# --- the measurement ---------------------------------------------------------------------------------------------

def main_marks(card, plan) -> tuple[bool, bool]:
    """Whether the main map draws the detail frame, and the ring, as `wif_map.engine.Card.draw` decides them (the
    frame's clip at the map's edge aside, which keeps a frame)."""
    from wif_map import render

    framed = False
    if plan["with_detail"] and card.frame_wanted(plan):
        outline, _ = card._main_frame(plan)
        if outline is not None:
            b = outline.bounds
            framed = max(b[2] - b[0], b[3] - b[1]) / plan["main"].mpp >= render.PANEL_FRAME_MIN_PX
    ringed = plan["marker_radius"] is not None and not framed and card.coarse_ring_wanted(plan)
    return framed, ringed


def _views(card, plan) -> list:
    from wif_map import render
    from wif_map import store as WS

    views = [("main", plan["main"])]
    subj = plan.get("detail_subject")
    if plan["with_detail"] and subj is not None:
        subject, crs, extent = subj
        views.append(("panel", WS.View("detail", crs, extent, (extent[2] - extent[0]) / max(1.0, plan["panel_px"]),
                                       render.detail_reach(subject, extent))))
    return views


def lake_change(card, plan) -> tuple[list, float]:
    """The added lakes the lake rule changes on the card's canvases, and the most pixels it drops on one."""
    import shapely

    names = card.card.get("added_lakes") or []
    if not names:
        return [], 0.0
    changed, worst = set(), 0.0
    for _name, view in _views(card, plan):
        floor = (card.spec.lake_min_px * view.mpp) ** 2
        for name in names:
            keep = card.card.get("added_lakes"), card.card.get("lake_open")
            try:
                card.card["added_lakes"], card.card["lake_open"] = [name], False
                raw = card.added_lakes(view, floor)
                card.card["lake_open"] = True
                opened = card.added_lakes(view, floor)
            finally:
                card.card["added_lakes"], card.card["lake_open"] = keep
            if not raw:
                continue
            a = shapely.union_all(raw)
            b = shapely.union_all(opened) if opened else None
            gone = (a.area if b is None else shapely.symmetric_difference(a, b).area) / view.mpp ** 2
            if gone > 0:
                changed.add(name)
            worst = max(worst, gone)
    return sorted(changed), worst


def measure_card(card, plan, day: str) -> dict:
    """``{table: row}`` for one decided card (the growth rule's canvas aside), and ``_canvas`` for the growth pass."""
    out = {}
    framed, ringed = main_marks(card, plan)
    # A card's own ring wider than a part ring may be gives way to its parts' (`engine.Card.ring_parted`), listed or not
    # yet; the card keeps it where its parts have no ring.
    from wif_map import render

    rings = card.part_rings(plan, framed, ringed and plan["marker_radius"] <= render.PART_RING_MAX_PX)
    if rings:
        out[PART_RINGS] = {"code": card.code, "rings": str(len(rings)), "measured": day}
    lakes, worst = lake_change(card, plan)
    if lakes and worst >= LAKE_OPEN_LIST_PX2:
        out[LAKE_OPEN] = {"code": card.code, "lakes": "; ".join(lakes), "removed_px2": f"{worst:.1f}",
                          "measured": day}
    main = plan["main"]
    if not card.is_country and plan.get("on_frame") and not plan.get("detached"):
        out["_canvas"] = round((main.extent[2] - main.extent[0]) / 1000.0, 3)
    return out


def _batch(args) -> list:
    cfg, codes, day, grow = args
    from . import engine

    eng = engine.engine_for(cfg)
    out = []
    for rc in codes:
        try:
            card = engine.Card(eng, rc)
            with engine._centroid_memo():
                if grow is not None:
                    # The growth pass decides the card with the rule on; the base pass with it off, for a card the
                    # table lists, whose first-pass canvas has already grown.
                    card.card["frame_growth"] = grow
                    plan = card.decide()
                    main = plan["main"]
                    rows = {"_canvas": round((main.extent[2] - main.extent[0]) / 1000.0, 3)}
                else:
                    plan = card.decide()
                    rows = measure_card(card, plan, day)
            out.append((rc.value, rows, None))
        except Exception as exc:  # noqa: BLE001 - reported, never silent
            out.append((rc.value, {}, f"{type(exc).__name__}: {exc}"))
    return out


def _run(cfg, codes: list, day: str, jobs: int, grow: bool | None) -> tuple[dict, list]:
    batches: dict = {}
    for rc in codes:
        batches.setdefault(rc.country, []).append(rc)
    found, errors, done = {}, [], 0
    work = [(cfg, b, day, grow) for b in sorted(batches.values(), key=len, reverse=True)]
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        for future in as_completed([pool.submit(_batch, w) for w in work]):
            for code, rows, error in future.result():
                done += 1
                if error:
                    errors.append((code, error))
                found[code] = rows
            mode = {True: " (growth)", False: " (without growth)"}.get(grow, "")
            print(f"  {done}/{len(codes)} cards measured{mode}", flush=True)
    return found, errors


def disagreeing(codes: list, canvases: dict) -> list:
    """The countries whose cards on the country's frame do not all share one canvas width."""
    widths: dict = {}
    for rc in codes:
        if rc.value in canvases:
            widths.setdefault(rc.country, []).append(canvases[rc.value])
    return sorted(c for c, w in widths.items() if len(w) > 1 and max(w) > min(w) * (1 + SAME_CANVAS))


def measure(cfg, codes: list, jobs: int) -> tuple[dict, list]:
    day = time.strftime("%Y-%m-%d")
    first, errors = _run(cfg, codes, day, jobs, grow=None)
    found = {t: {} for t in TABLES}
    canvases = {}
    for code, rows in first.items():
        for t in (PART_RINGS, LAKE_OPEN):
            if t in rows:
                found[t][code] = rows[t]
        if "_canvas" in rows:
            canvases[code] = rows["_canvas"]
    # The first pass decides each card as a render does, so a card the table lists has its grown canvas already: its
    # country would look settled and the card would drop out. Its canvas without the rule is the one compared.
    listed = set(load(table_path(cfg, FRAME_GROWTH)))
    base_codes = [rc for rc in codes if rc.value in listed]
    if base_codes:
        base, errors_base = _run(cfg, base_codes, day, jobs, grow=False)
        errors += errors_base
        for code, rows in base.items():
            if "_canvas" in rows:
                canvases[code] = rows["_canvas"]
            else:
                canvases.pop(code, None)
    countries = disagreeing(codes, canvases)
    print(f"countries whose frame's cards differ in canvas: {countries}", flush=True)
    grow_codes = [rc for rc in codes if rc.country in countries and rc.value in canvases]
    second, errors2 = _run(cfg, grow_codes, day, jobs, grow=True)
    errors += errors2
    for code, rows in second.items():
        if "_canvas" not in rows:
            continue
        before, after = canvases[code], rows["_canvas"]
        if abs(after - before) > SAME_CANVAS * before:
            found[FRAME_GROWTH][code] = {"code": code, "canvas_km": f"{before:.0f}", "grown_km": f"{after:.0f}",
                                         "measured": day}
    return found, errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="maprules", description=__doc__.split("\n")[0])
    ap.add_argument("--cards", action="store_true", help="measure every card")
    ap.add_argument("--only", nargs="*", help="measure these codes only (a dry run; never --apply)")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--report", type=datasets.resolve, help="write the measured rows here as JSON too")
    ap.add_argument("--codes", type=datasets.resolve, help="a keys JSON (``cards``) whose codes alone are measured")
    ap.add_argument("--apply", nargs="*", metavar="TABLE",
                    help="write the measured lists: every table that is there, or only those named. A table that is "
                         "not there is a rule switched off, and is made only when it is named: "
                         + ", ".join(TABLES))
    args = ap.parse_args(argv)
    if not args.cards:
        ap.error("--cards")
    if args.only and args.apply is not None:
        ap.error("--only measures a few cards: never --apply")
    unknown = sorted(set(args.apply or ()) - set(TABLES))
    if unknown:
        ap.error(f"--apply: no such table: {' '.join(unknown)} (one of {', '.join(TABLES)})")
    from dataclasses import replace

    from . import overlaycards
    from .config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    cfg = replace(cfg, eez_path=datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip"))
    codes = overlaycards.world_codes(cfg)
    if args.codes:
        keep = set(json.loads(args.codes.read_text(encoding="utf-8"))["cards"])
        codes = [c for c in codes if c.value in keep]
    if args.only:
        codes = [c for c in codes if c.value in set(args.only)]
    print(f"{len(codes)} cards", flush=True)
    found, errors = measure(cfg, codes, args.jobs)
    for code, error in sorted(errors):
        print(f"  error {code}: {error}")
    if args.report:
        args.report.write_text(json.dumps({"found": found, "errors": errors}, indent=1), encoding="utf-8")
    for table in TABLES:
        path = table_path(cfg, table)
        old = load(path)
        rows = found[table]
        print(f"{table}: {len(rows)} cards; {len(set(rows) - set(old))} to add, {len(set(old) - set(rows))} to drop")
        if args.apply is not None:
            if args.apply and table not in args.apply:
                print("  not written: not named")
                continue
            if not args.apply and not path.is_file():
                print(f"  not written: no such table, so its rule is off; `--apply {table}` switches it on")
                continue
            if errors:
                print("  not written: errors above")
                continue
            write(path, rows)
            load(path)
            print(f"  wrote {path}")
    return 1 if errors else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
