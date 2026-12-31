"""A country's own regions in the sibling fill on a detached card.

A subdivision far from the rest of its country is framed on itself (`render.choose_frame`: the
Azores, the Galápagos), and the renderer then draws the country's other regions as foreign land (`render._anonymise`:
the siblings dissolved into one shape in the world's grey, the ground no unit holds grey with them). **On a listed card
they are drawn as on every other subdivision card instead**: each region in the sibling fill with its own border, and
the ground none of them holds in the same fill (ruled 2026-12-28 by Jens Nordmark (@nordmarj): a country's own regions
are cream on every card that shows them, first and second level, one framed on itself too).

**Only the fill and the borders between those regions change**, on the main map and the detail panel. The frame, the
smallest canvas a detached card takes and the locator, which draws all land in one neutral fill, stay as they are.

**The list decides**: only a card `own_region_cards.tsv` lists is drawn so (`engine.Card.regions_apart`), and only its key
carries the rule (`prepared.own_card_parts`, ``own_regions``). A detached card shares its base with no other card and hosts
no question map, so the part is the card's alone (`prepared.OVERLAY_ONLY_PARTS`). Without the table every card is drawn
and keyed as before. A row holds how many of the country's other regions the card shows and the most ground they cover
on its main map or its panel. The measurement never asks the list, so a listed card stays listed when it is measured
again. Rerun after anything that moves a canvas or a unit:

    uv run --no-sync python -m src.ownregions --cards [--apply] [--jobs 6] [--only CODE ...]
"""

from __future__ import annotations

import argparse
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from . import maplist

CARDS_FILE = "own_region_cards.tsv"
COLUMNS = ("code", "regions", "px2", "measured")
# Bump when how a listed card is drawn changes.
ALGORITHM_VERSION = 1
# The least of the other regions' ground, in square pixels of a canvas, that lists a card.
MIN_PX2 = 4.0

_CACHE: dict = {}


def table_path(cfg) -> Path:
    """`own_region_cards.tsv`, beside the run's master file of note text (`assets/notes/`)."""
    return maplist.path(cfg, CARDS_FILE)


def cards(cfg) -> frozenset:
    """The listed cards, read once per table path."""
    if cfg is None:
        return frozenset()
    path = table_path(cfg)
    if path not in _CACHE:
        _CACHE[path] = frozenset(maplist.load(path, COLUMNS))
    return _CACHE[path]


def component() -> dict:
    """What a listed card's key holds."""
    return {"algorithm": ALGORITHM_VERSION}


def shown(card, plan) -> tuple[int, float]:
    """How many of the country's other regions a detached card shows, and the most ground they cover on a canvas; (0, 0.0)
    for a card that is not detached."""
    import shapely

    from . import maprules

    if card.is_country or not plan["detached"]:
        return 0, 0.0
    seen, most = set(), 0.0
    for _name, view in maprules._views(card, plan):
        canvas = shapely.box(*view.extent)
        px2: dict = {}
        for poly, row in zip(*card.sibling_polys(view)):
            px2[int(row)] = px2.get(int(row), 0.0) + poly.intersection(canvas).area / view.mpp ** 2
        if sum(px2.values()) >= MIN_PX2:
            seen |= {row for row, area in px2.items() if area > 0}
            most = max(most, sum(px2.values()))
    return len(seen), most


def _batch(args) -> list:
    cfg, codes = args
    from wif_map import render

    from . import engine

    eng = engine.engine_for(cfg)
    out = []
    for rc in codes:
        try:
            card = engine.Card(eng, rc)
            held = render.held_ground(card.card["geometry"], card.card.get("held_elsewhere"))
            zone = card.own_zone()
            drawn = zone if zone is not None and card.card["frame_on_eez"] else held
            # Asked before the plan, which costs far more: a card neither rule can detach has none to look at.
            if not card.card.get("may_detach") and not render.choose_frame(drawn, card.card["frame"], card.spec,
                                                                          eng.shelves_geometry())[1]:
                out.append((rc.value, (0, 0.0), None))
                continue
            with engine._centroid_memo():
                out.append((rc.value, shown(card, card.decide()), None))
        except Exception as exc:  # noqa: BLE001 - reported, never silent
            out.append((rc.value, (0, 0.0), f"{type(exc).__name__}: {exc}"))
    return out


def measure(cfg, codes: list, jobs: int) -> tuple[dict, list]:
    """``code -> row`` for the detached cards that show another region of their country, and the errors."""
    batches: dict = {}
    for rc in codes:
        if not rc.is_country:
            batches.setdefault(rc.country, []).append(rc)
    day = time.strftime("%Y-%m-%d")
    found, errors, done = {}, [], 0
    work = [(cfg, b) for b in sorted(batches.values(), key=len, reverse=True)]
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        for future in as_completed([pool.submit(_batch, w) for w in work]):
            for code, (regions, px2), error in future.result():
                done += 1
                if regions:
                    found[code] = {"code": code, "regions": str(regions), "px2": f"{px2:.0f}", "measured": day}
                if error:
                    errors.append((code, error))
            print(f"  {done}/{sum(map(len, batches.values()))} cards measured", flush=True)
    return found, errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ownregions", description=__doc__.split("\n")[0])
    maplist.arguments(ap)
    args = ap.parse_args(argv)
    if not args.cards:
        ap.error("--cards")
    return maplist.run(args, CARDS_FILE, COLUMNS, measure)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
