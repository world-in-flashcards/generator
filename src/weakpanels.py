"""The detail panels a card declines as weak (ruled 2026-11-20 by Jens Nordmark (@nordmarj), on the map design sweep,
`reports/map_design_sweep_2026-11-20/REPORT.md` 11c: "declining the 111 weak panels"; carried out 2026-11-21 at the
owner's word, "drop weak detail panels"), measured from every card's plan, never decided at run time.

**A useful panel is at least 1.5x finer than the map** (ruled 2026-11-20 by Jens Nordmark (@nordmarj),
`render.PANEL_USEFUL_ZOOM`). A panel that magnifies its region less than that **and rings nothing** repeats the main
map and is declined: the card draws its main map and locator only, and the main map marks the region as a card
without a panel does (the ring, where the region is small enough for one). A panel under 1.5x that rings a part too
small to read keeps it - the rings are what it adds (the Maldives', Micronesia's and the Seychelles' chains).

**The list decides**: only a card `weak_panel_cards.tsv` lists declines its panel, and only its key carries the rule
(`datastamp.weak_panel_component`), so every other card is drawn and keyed exactly as before. Declining touches the
card's own drawing only - the detail panel and its frame or ring on the main map - never a frame's shared base, and
the gutter keeps its width (the locator holds it), so no base moves.

The measurement decides each candidate's plan as a render does (`engine.Card.decide`) with the decline turned off,
and for a panel under 1.5x draws the panel alone, counting the rings it draws (`contour_shapes`, the engine's and
`render._draw_detail_panel`'s). A listed card stays a candidate though its recorded canvases hold no panel, so a
re-measure keeps it. Rerun after anything that moves a canvas or a panel (a world render, a `panel_zoom.tsv` row):

    uv run --no-sync python -m src.weakpanels --cards [--apply] [--jobs 6] [--only CODE ...]
"""

from __future__ import annotations

import argparse
import csv
import json
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from . import datasets

CARDS_FILE = "weak_panel_cards.tsv"
COLUMNS = ("code", "zoom", "rings", "measured")


def table_path(cfg) -> Path:
    """`weak_panel_cards.tsv`, beside the run's master file of note text (`assets/notes/`)."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / CARDS_FILE


def load(path: Path) -> dict[str, dict[str, str]]:
    """``code -> row``; empty where there is no table. Read strictly: the columns, and no code twice."""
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
            if not code:
                continue
            if code in rows:
                raise ValueError(f"{path}: {code} listed twice")
            rows[code] = row
    return rows


def write(path: Path, rows: dict[str, dict[str, str]]) -> None:
    from . import safewrite

    text = "\t".join(COLUMNS) + "\n" + "".join(
        "\t".join(str(rows[code][c]) for c in COLUMNS) + "\n" for code in sorted(rows))
    safewrite.write_text(Path(path), text)


# --- the measurement ---------------------------------------------------------------------------------------------

def panel_rings(card, plan) -> int:
    """How many rings the card's detail panel draws, drawn alone on a canvas of the card's size and nothing written:
    the shapes every `contour_shapes` the panel calls returns."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from . import engine
    from wif_map import render

    # The engine calls the name in its own module (`wif_map.engine`): the generator's `engine.contour_shapes` is
    # that function re-exported, and wrapping the re-export alone would count nothing.
    renderer_engine = engine._engine
    counted = []
    eng_cs, ren_cs = renderer_engine.contour_shapes, render.contour_shapes

    def eng_wrap(*a, **k):
        out = eng_cs(*a, **k)
        counted.append(len(out))
        return out

    def ren_wrap(*a, **k):
        out = ren_cs(*a, **k)
        counted.append(len(out))
        return out

    layout = plan["layout"]
    fig = plt.figure(figsize=(layout["width"] / card.spec.dpi, plan["height_px"] / card.spec.dpi), dpi=card.spec.dpi)
    renderer_engine.contour_shapes, render.contour_shapes = eng_wrap, ren_wrap
    try:
        card._as_sibling = False
        card.draw_detail(fig, plan, tuple(layout["detail"]))
    finally:
        renderer_engine.contour_shapes, render.contour_shapes = eng_cs, ren_cs
        plt.close(fig)
    return sum(counted)


def measure_card(card, plan, day: str) -> dict | None:
    """The card's row where its panel is weak - under `render.PANEL_USEFUL_ZOOM` and ringing nothing - else None."""
    from wif_map import render

    if not plan["with_detail"]:
        return None
    detail_mpp = plan["canvases"]["detail"]["mpp"]
    zoom = plan["main"].mpp / detail_mpp
    if zoom >= render.PANEL_USEFUL_ZOOM:
        return None
    rings = panel_rings(card, plan)
    if rings:
        return None
    return {"code": card.code, "zoom": f"{zoom:.3f}", "rings": str(rings), "measured": day}


def _batch(args) -> list:
    cfg, codes, day = args
    from . import engine

    eng = engine.engine_for(cfg)
    out = []
    for rc in codes:
        try:
            card = engine.Card(eng, rc)
            card.card["weak_panel"] = False      # measured as the panel would be without the rule
            with engine._centroid_memo():
                plan = card.decide()
                out.append((rc.value, measure_card(card, plan, day), None))
        except Exception as exc:  # noqa: BLE001 - reported, never silent
            out.append((rc.value, None, f"{type(exc).__name__}: {exc}"))
    return out


def candidates(codes: list, canvases: dict | None, listed: dict) -> list:
    """A card whose recorded canvases hold a detail panel (or that has no record), and every listed card."""
    out = []
    for rc in codes:
        rec = (canvases or {}).get(f"{rc.value}-m.svg") or (canvases or {}).get(f"{rc.value}-m.png")
        if rec is None or (rec.get("canvases") or {}).get("detail") or rc.value in listed:
            out.append(rc)
    return out


def measure(cfg, codes: list, jobs: int) -> tuple[dict, list]:
    day = time.strftime("%Y-%m-%d")
    batches: dict = {}
    for rc in codes:
        batches.setdefault(rc.country, []).append(rc)
    found: dict = {}
    errors: list = []
    work = [(cfg, b, day) for b in sorted(batches.values(), key=len, reverse=True)]
    done = 0
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        for future in as_completed([pool.submit(_batch, w) for w in work]):
            for code, row, error in future.result():
                done += 1
                if error:
                    errors.append((code, error))
                elif row is not None:
                    found[code] = row
            print(f"  {done}/{len(codes)} cards measured", flush=True)
    return found, errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="weakpanels", description=__doc__.split("\n")[0])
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

    from . import overlaycards
    from .config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    cfg = replace(cfg, eez_path=datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip"))
    path = table_path(cfg)
    old = load(path)
    codes = overlaycards.world_codes(cfg)
    if args.only:
        codes = [c for c in codes if c.value in set(args.only)]
    else:
        canvases = json.loads(args.canvases.read_text(encoding="utf-8")) if args.canvases.is_file() else None
        codes = candidates(codes, canvases, old)
    print(f"{len(codes)} candidate cards", flush=True)
    found, errors = measure(cfg, codes, args.jobs)
    for code, error in sorted(errors):
        print(f"  error {code}: {error}")
    if args.report:
        args.report.write_text(json.dumps({"found": found, "errors": errors}, indent=1), encoding="utf-8")
    print(f"{CARDS_FILE}: {len(found)} cards; {len(set(found) - set(old))} to add, {len(set(old) - set(found))} to drop")
    for code in sorted(found):
        print(f"  {code}\t{found[code]['zoom']}")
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
