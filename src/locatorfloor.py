"""The cards whose locator is narrower than the floor on their main map (ruled 2026-11-20 by Jens Nordmark (@nordmarj)).

**The locator is at least `prepared.LOCATOR_MAIN_FLOOR` (1.5) times the main map's canvas, at most
`locator_max_extent_km` (18,000 km)** - the map design sweep's rulings: a locator no wider than the main map zoomed in
(the US Minor Outlying Islands' 15,600 km map over a 12,000 km locator; Russia's shared 10,800 km frame drawn as a
wedge or past the locator's edge on all its subdivision cards).

**Only the cards `assets/notes/locator_floor_cards.tsv` lists apply it and carry it in their key**
(`prepared.own_card_parts`): every other card's locator is drawn exactly as before. The list is measured from the
canvases the render recorded (`build/media/canvases.json`, each card's main canvas under its map's key) and the
locator width the region's area gives (`engine.Card.locator_canvas` without the floor), never a threshold at run time:

    uv run python -m src.locatorfloor --cards [--apply]      # dry run unless --apply; a few minutes

A card is listed where that width is narrower than the floor its main canvas sets. Rerun it after anything that moves
a main canvas (a world render records them again).
"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import replace
from pathlib import Path
from . import datasets

CANVASES = Path("build/media/canvases.json")
# A width within this many metres of the floor is the floor: the recorded extents are floats.
SAME_M = 1.0


def main_widths(record: dict) -> dict[str, float]:
    """``code -> main canvas width (m)`` for every card in the canvases record: the map's SVG entry, the format the
    deck ships, else its PNG's (an old PNG render's entry stays in the record after the card moved to SVG)."""
    out: dict[str, float] = {}
    for suffix in ("-m.svg", "-m.png"):
        for name, entry in sorted(record.items()):
            if not name.endswith(suffix):
                continue
            code = name[: -len(suffix)]
            main = (entry.get("canvases") or {}).get("main")
            if main and code not in out:
                e = main["extent"]
                out[code] = float(e[2] - e[0])
    return out


def floor_m(main_width_m: float, spec) -> float:
    """The width the floor sets on a card whose main canvas is ``main_width_m`` wide."""
    from . import prepared

    return min(prepared.LOCATOR_MAIN_FLOOR * main_width_m, spec.locator_max_extent_km * 1000.0)


def candidates(widths: dict[str, float], spec) -> list[str]:
    """The cards whose floor is wider than the narrowest locator any card has (`inset_extent_km`): only these can be
    narrower than their floor."""
    least = spec.inset_extent_km * 1000.0
    return sorted(code for code, w in widths.items() if floor_m(w, spec) > least + SAME_M)


def measure(cfg, record: dict, log=print) -> dict[str, dict[str, str]]:
    """``code -> row`` for every card whose locator, as its region's area makes it, is narrower than its floor."""
    from . import engine as engine_mod
    from . import workers
    from .lakesurvey import world_codes

    spec = cfg.spec
    widths = main_widths(record)
    wanted = set(candidates(widths, spec))
    log(f"{len(widths)} cards recorded; {len(wanted)} whose floor is past the narrowest locator")
    if not wanted:
        return {}
    store = workers.store_for(cfg)
    codes = {c.value: c for c in world_codes(store, cfg) if c.value in wanted}
    eng = engine_mod.Engine(cfg)
    day = time.strftime("%Y-%m-%d")
    out = {}
    for code in sorted(codes):
        card = engine_mod.Card(eng, codes[code])
        own = card.locator_canvas()[1]
        width = own[2] - own[0]
        floor = floor_m(widths[code], spec)
        if width < floor - SAME_M:
            out[code] = {"code": code, "main_km": f"{widths[code] / 1000:.0f}", "locator_km": f"{width / 1000:.0f}",
                         "measured": day}
    return out


def write(path: Path, rows: dict[str, dict[str, str]]) -> None:
    from . import prepared

    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(prepared.LOCATOR_FLOOR_COLUMNS) + "\n")
        for code in sorted(rows):
            fh.write("\t".join(rows[code][c] for c in prepared.LOCATOR_FLOOR_COLUMNS) + "\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="locatorfloor", description=__doc__.split("\n")[0])
    ap.add_argument("--cards", action="store_true", help="the cards whose locator is narrower than its floor")
    ap.add_argument("--canvases", type=datasets.resolve, default=CANVASES)
    ap.add_argument("--config", type=datasets.resolve, default=Path("config.toml"))
    ap.add_argument("--eez", type=datasets.resolve, default=datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip"),
                    help="the EEZ dataset a world run renders with")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    if not args.cards:
        ap.error("--cards")
    from . import prepared
    from .config import RunConfig

    cfg = replace(RunConfig.load(args.config), eez_path=args.eez, allow_download=False)
    record = json.loads(args.canvases.read_text(encoding="utf-8"))
    rows = measure(cfg, record)
    path = prepared.locator_floor_path(cfg)
    old = prepared.load_locator_floor(path)
    print(f"{len(rows)} cards whose locator is narrower than its floor; {len(set(rows) - set(old))} to add, "
          f"{len(set(old) - set(rows))} to drop")
    for code in sorted(rows):
        print(f"  {code}: main {rows[code]['main_km']} km, locator {rows[code]['locator_km']} km")
    if args.apply:
        write(path, rows)
        prepared.load_locator_floor(path)
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
