"""The cards whose panel frames reach past the view they are drawn on (ruled 2026-11-12 by Jens Nordmark (@nordmarj)).

Each view outlines the next closer one (`render.PANEL_FRAME_PX`, ruled 2026-11-01): the main map the detail panel's
canvas, the locator the main map's. Where the detail panel's frame reached past the main map the axes clipped the line
and left the rectangle open (LK-62: the panel reaches into the sea west of the main map). Such a frame is now cut at
the main map's edge and closed there, half its width inside (`render.frame_inside`). The main map's frame on the
locator is left as it was: the locator is a bordered panel, whose own edge closes it.

**Only the cards `assets/notes/frame_clip_cards.tsv` lists apply it and carry it in their key**
(`datastamp.frame_clip_component`): every other card's frames lie inside their views and are drawn exactly as
before. The list is measured from the canvases the render recorded (`build/media/canvases.json`, each card's main,
detail and locator canvas under its map's key), never a threshold at run time:

    uv run python -m src.frameclip --cards [--apply]      # dry run unless --apply; a few minutes

Rerun it after anything that moves a canvas (a world render records them again), and after
`frame_ring_cards.tsv` (`src/overlaycards.py`): a card listed there draws its ring, not the detail frame, where the
frame would be smaller than the ring or the panel no finer than the map (ruled 2026-11-20 by Jens Nordmark
(@nordmarj)), so it has no frame to cut and is left out here.
"""

from __future__ import annotations

import argparse
import csv
import json
import time
from pathlib import Path
from . import datasets

FILE = "frame_clip_cards.tsv"
COLUMNS = ("code", "frames", "measured")
CANVASES = Path("build/media/canvases.json")


def table_path(cfg) -> Path:
    """`frame_clip_cards.tsv`, beside the run's notes file."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / FILE


def load_cards(path: Path) -> dict[str, dict[str, str]]:
    """``code -> row``; empty where there is no table."""
    path = Path(path)
    if not path.is_file():
        return {}
    with open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError(f"{path}: columns {reader.fieldnames}, expected {list(COLUMNS)}")
        rows = {}
        for row in reader:
            code = (row["code"] or "").strip()
            if not code:
                continue
            if code in rows:
                raise ValueError(f"{path}: {code} listed twice")
            rows[code] = row
    return rows


def crossings(canvases: dict, spec) -> list[str]:
    """The frames of one card's recorded canvases that reach past their view: ``detail``, the detail panel's on the
    main map, drawn where the panel is and the frame is big enough to see (`engine.Card.draw`). The main map's frame
    on the locator is not cut: the locator is a bordered panel, whose own edge closes it (Russia's subdivisions)."""
    from wif_map import render

    out = []
    main, detail = canvases.get("main"), canvases.get("detail")
    pairs = [("detail", detail, main)] if main and detail else []
    for name, inner, view in pairs:
        mpp = view.get("mpp")
        if mpp is None:
            continue
        outline = render.frame_outline(tuple(inner["extent"]), inner["crs"], view["crs"])
        if outline is None:
            continue
        b = outline.bounds
        if max(b[2] - b[0], b[3] - b[1]) / mpp < render.PANEL_FRAME_MIN_PX:
            continue
        if render.frame_crosses(outline, tuple(view["extent"]), mpp):
            out.append(name)
    return out


def measure(record: dict, spec, no_frame=frozenset()) -> dict[str, dict[str, str]]:
    """``code -> row`` for every card in the canvases record whose frames cross their view; ``no_frame``, the cards
    `frame_ring_cards.tsv` lists, draw no detail frame on the main map and are left out."""
    out = {}
    day = time.strftime("%Y-%m-%d")
    for name, entry in sorted(record.items()):
        if not name.endswith("-m.png") and not name.endswith("-m.svg"):
            continue
        code = name.rsplit("-m.", 1)[0]
        if code in out or code in no_frame:
            continue
        frames = crossings(entry["canvases"], spec)
        if frames:
            out[code] = {"code": code, "frames": " ".join(frames), "measured": day}
    return out


def write(path: Path, rows: dict[str, dict[str, str]]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(COLUMNS) + "\n")
        for code in sorted(rows):
            fh.write("\t".join(rows[code][c] for c in COLUMNS) + "\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="frameclip", description=__doc__.split("\n")[0])
    ap.add_argument("--cards", action="store_true", help="the cards whose frames cross their view")
    ap.add_argument("--canvases", type=datasets.resolve, default=CANVASES)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    if not args.cards:
        ap.error("--cards")
    from .config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    record = json.loads(args.canvases.read_text(encoding="utf-8"))
    from . import overlaycards

    no_frame = set(overlaycards.load(overlaycards.table_path(cfg, overlaycards.FRAME_RING)))
    rows = measure(record, cfg.spec, no_frame)
    path = table_path(cfg)
    old = load_cards(path)
    print(f"{len(rows)} cards whose frames cross their view; {len(set(rows) - set(old))} to add, "
          f"{len(set(old) - set(rows))} to drop")
    for code in sorted(rows):
        print(f"  {code}: {rows[code]['frames']}")
    if args.apply:
        write(path, rows)
        load_cards(path)
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
