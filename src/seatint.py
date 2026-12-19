"""The cards whose main map is drawn without the sea tint, where it has become a background colour (ruled 2026-12-19 by
Jens Nordmark (@nordmarj): "The tint is fine where it actually shows us something. But we should try and write the
rules so that it doesn't become a background color").

A tint shows something where the zone's outline is seen against untinted sea. **Where the tinted waters take more than
`[eez] tint_max_frame_share` (0.70) of the main map's frame edge, the main map is drawn without the tint** (ruled the
same day). The rule names no region and no kind of card. Measured 2026-12-19 over every tinted card: the shares leave a
gap from 65% to 77%, so no card lies near the line.

**The share** (`frame_share`) is the length of the main map's edge, one pixel in, that lies on water the card tints -
its country's own waters and the outlying zones it shows - and on no land the map draws over it.

**The list decides**: only a card `sea_tint_cards.tsv` lists is drawn so (`engine.Card.draw`), and only its key carries
the rule (`prepared.own_card_parts`, ``sea_tint``), so every other card is drawn and keyed as before. What the rule
leaves alone, on a listed card:

- **the canvas and the land**: the waters still frame the card and still decide which slivers of its country's ground
  are coast, so only the sea's colour changes;
- **the maritime borders**: the outline of the country's waters stays where the tint drew it, as a line like every
  other zone's;
- **the detail panel and the locator**, which tint no sea on any card.

The measurement decides each tinted card's plan as a render does (`engine.Card.decide`), which no row of the list
changes: **the tint is measured as it would be drawn**, so a listed card stays listed when it is measured again. Rerun
after anything that moves a canvas or a card's waters, or when the share in `config.toml` changes:

    uv run --no-sync python -m src.seatint --cards [--apply] [--jobs 6] [--only CODE ...] [--report OUT.json]
"""

from __future__ import annotations

import argparse
import csv
import json
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from . import datasets

CARDS_FILE = "sea_tint_cards.tsv"
COLUMNS = ("code", "frame_share", "measured")
# Bump when how a listed card's main map is drawn changes. The share is not in the key: no drawing reads it.
ALGORITHM_VERSION = 1

_CACHE: dict = {}


def table_path(cfg) -> Path:
    """`sea_tint_cards.tsv`, beside the run's master file of note text (`assets/notes/`)."""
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
    """The table, sorted by code, through `safewrite`."""
    from . import safewrite

    text = "\t".join(COLUMNS) + "\n" + "".join(
        "\t".join(str(rows[code][c]) for c in COLUMNS) + "\n" for code in sorted(rows))
    safewrite.write_text(Path(path), text)


def cards(cfg) -> frozenset:
    """The listed cards, read once per table path. Empty without a run configuration."""
    if cfg is None:
        return frozenset()
    path = table_path(cfg)
    if path not in _CACHE:
        _CACHE[path] = frozenset(load(path))
    return _CACHE[path]


# --- the measurement ---------------------------------------------------------------------------------------------

def edge_share(extent, mpp: float, waters, land) -> float:
    """The share of a canvas's edge, one pixel in, that lies on ``waters`` and on no ``land`` (projected polygons)."""
    import numpy as np
    import shapely

    x0, y0, x1, y1 = extent
    edge = shapely.box(x0 + mpp, y0 + mpp, x1 - mpp, y1 - mpp).exterior

    def meeting(polys) -> list:
        polys = np.asarray([p for p in polys if p is not None and not p.is_empty], dtype=object)
        if not len(polys):
            return []
        return list(shapely.make_valid(polys[shapely.intersects(shapely.envelope(polys), edge)]))

    over = meeting(waters)
    if not over:
        return 0.0
    tinted = shapely.union_all(shapely.intersection(edge, np.asarray(over, dtype=object)))
    for ground in meeting(land):
        tinted = shapely.difference(tinted, ground)
    return float(tinted.length / edge.length)


def frame_share(card, plan) -> float | None:
    """The share of a decided card's main map's edge its tinted waters take; None for a card that tints none. From the
    plan as `engine.Card.decide` gives it, before `engine.Card.draw` applies the list: the tint as it would be drawn."""
    import shapely

    from . import prepared as P

    main = plan["main"]
    waters = []
    if plan["eez"]:
        own = card.own_waters_polys(main)
        waters += [] if own is None else list(own)
    waters += [shapely.make_valid(P.project_geoms([P.heal(zone)[0]], main.crs)[0]) for zone in plan["tinted_zones"]]
    if not waters:
        return None
    land = [poly for _role, polys, _rows, _keys in card.land_layers(main, plan["detached"]) for poly in polys]
    land += list(card.target_drawn(main))
    return edge_share(main.extent, main.mpp, waters, land)


def rows_over(shares: dict, limit: float, day: str) -> dict:
    """``code -> row`` for every card whose share is over ``limit``."""
    return {code: {"code": code, "frame_share": f"{share:.3f}", "measured": day}
            for code, share in shares.items() if share is not None and share > limit}


def _batch(args) -> list:
    cfg, codes = args
    from . import engine

    eng = engine.engine_for(cfg)
    out = []
    for rc in codes:
        try:
            card = engine.Card(eng, rc)
            share = None
            if card.card["eez"] or card.card.get("outlying_zones"):
                with engine._centroid_memo():
                    share = frame_share(card, card.decide())
            out.append((rc.value, share, None))
        except Exception as exc:  # noqa: BLE001 - reported, never silent
            out.append((rc.value, None, f"{type(exc).__name__}: {exc}"))
    return out


def measure(cfg, codes: list, jobs: int) -> tuple[dict, list]:
    """``code -> share`` (None where the card tints no sea), and the errors."""
    batches: dict = {}
    for rc in codes:
        batches.setdefault(rc.country, []).append(rc)
    shares: dict = {}
    errors: list = []
    work = [(cfg, b) for b in sorted(batches.values(), key=len, reverse=True)]
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        for future in as_completed([pool.submit(_batch, w) for w in work]):
            for code, share, error in future.result():
                shares[code] = share
                if error:
                    errors.append((code, error))
            print(f"  {len(shares)}/{len(codes)} cards measured", flush=True)
    return shares, errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="seatint", description=__doc__.split("\n")[0])
    ap.add_argument("--cards", action="store_true", help="measure every card")
    ap.add_argument("--only", nargs="*", help="measure these codes only (a dry run; never --apply)")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--report", type=datasets.resolve, help="write every tinted card's share here as JSON")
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
    print(f"{len(codes)} cards", flush=True)
    shares, errors = measure(cfg, codes, args.jobs)
    for code, error in sorted(errors):
        print(f"  error {code}: {error}")
    limit = cfg.eez_tint_max_frame_share
    found = rows_over(shares, limit, time.strftime("%Y-%m-%d"))
    tinted = {code: share for code, share in shares.items() if share is not None}
    if args.report:
        args.report.write_text(json.dumps({"limit": limit, "shares": dict(sorted(tinted.items())), "errors": errors},
                                          indent=1), encoding="utf-8")
    under = max((share for code, share in tinted.items() if code not in found), default=0.0)
    over = min((tinted[code] for code in found), default=1.0)
    print(f"{len(tinted)} cards tint a sea; nearest the line of {limit:.2f}: {under:.3f} under, {over:.3f} over")
    print(f"{CARDS_FILE}: {len(found)} cards; {len(set(found) - set(old))} to add, {len(set(old) - set(found))} to drop")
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
