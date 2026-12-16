"""Claimed-but-not-held ground on a country's own subdivision maps: grey, as foreign land (ruled 2026-11-20 by Jens
Nordmark (@nordmarj)).

A country's subdivision dataset draws some ground inside its units that the country claims and does not hold:
Gilgit-Baltistan, Azad Kashmir and Aksai Chin inside India's Ladakh and Jammu and Kashmir, Transnistria inside
Moldova's units, Abkhazia and South Ossetia inside Georgia's, Somaliland inside Somalia's, Crimea inside Ukraine's.
A claiming unit's own card paints it out of its fill and hatches it as claimed (`disputed.overlays_for`), but every
sibling card, the country's shared base and its question map would draw it as the claimant's own unit, as if held,
while a claimant card such as Taiwan Province is grey on all of China's cards. **So that ground is
painted in the foreign land's fill (`context_fill`), with no hatch and no edge, in the sibling layer of every
subdivision card of the country** - its standalone map and its shared base alike, so a base's members still match
it - **over the unit's own tagged fill**, which stays under it: on the click card a tap there still answers the
claiming unit (Gilgit-Baltistan answers Ladakh), matching the claiming unit's own back, which hatches it as its
claim. The border lines are unchanged: they are drawn above every fill, and the paint has no edge, so a restyled
edge's erased stroke stays erased.

**The ground** is what each claiming unit's own card paints out (`disputed.overlays_for` with ``clip_claims``, the
`claimed` and `neutral` overlays of `BoundaryStore.disputed_overlays`), on that unit's own row of the sibling layer
as drawn (`engine.Card.paint_claimed_ground`): the claiming units of `disputed_units.tsv`, never a claimant card
(`boundaries.CLAIMANT_UNITS`), whose ground no dataset draws among the siblings.

**Only the countries `assets/notes/claimed_ground_countries.tsv` lists apply it and carry it in their key**
(`datastamp.claimed_ground_component`, on their subdivision cards): those where the ground covers at least
`MIN_PX2` canvas px2 on some subdivision card's main map, measured from the recorded canvases
(`build/media/canvases.json`), its second-level cards' among them (`tier_codes`). Every other country's cards are drawn
unchanged. **A claiming unit is painted on its own tier's cards**: a second-level card's siblings are the units of its
tier, so it paints the second level's claiming units and its key holds theirs alone, a first-level card the first
level's (`datastamp.claimed_ground_component`).

    uv run python -m src.claimedground --countries [--apply]   # dry run unless --apply (~2 min)

Rerun it after `disputed_units.tsv` or `disputed_areas.tsv` changes, or a canvas moves.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import time
from pathlib import Path
from . import datasets

FILE = "claimed_ground_countries.tsv"
COLUMNS = ("country", "units", "km2", "max_px2", "cards", "measured")
# Bump when what is painted, or how, changes: part of the listed countries' subdivision cards' keys.
CLAIMED_GROUND_VERSION = 1
# A country is listed where the ground covers at least this many canvas px2 on one of its subdivision cards' main maps.
MIN_PX2 = 1.0


def table_path(cfg) -> Path:
    """`claimed_ground_countries.tsv`, beside the run's notes file."""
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


def claiming_units(units, store_country) -> dict[str, list[str]]:
    """``alpha-3 -> [card]``: the claiming units `disputed_units.tsv` names, by the country whose sibling layer draws
    them (``store_country(card)``), never a claimant card."""
    from .boundaries import CLAIMANT_UNITS

    out: dict[str, list[str]] = {}
    for card in sorted(units):
        if card in CLAIMANT_UNITS:
            continue
        out.setdefault(store_country(card), []).append(card)
    return out


def tier_codes(iso3: str) -> set[str]:
    """A country's second-level cards (`secondlevel`), whose main maps are measured beside its first level's: a claiming
    unit of the second level paints its ground in its own tier's sibling layer (`engine.Card.claimed_ground`)."""
    from . import secondlevel

    return {u.code for u in secondlevel.of_country(iso3)}


def painted(overlays) -> list:
    """The lon/lat geometries of a claiming unit's overlays it paints out of its fill: `claimed` and `neutral`."""
    from . import disputed

    return [g for _key, style, g in overlays
            if style in (disputed.STYLE_CLAIMED, disputed.STYLE_NEUTRAL) and g is not None and not g.is_empty]


def unit_ground(store, card: str, iso3: str):
    """A claiming unit's painted ground in lon/lat, as far as the unit's drawn geometry reaches (an overlay whose
    unit holds too little of it is the whole area, `disputed.overlays_for`), or None."""
    from shapely import make_valid, union_all

    from .codes import Level, RegionCode
    from .disputed import _polygonal

    rc = RegionCode(value=card, level=Level.ADM1, country=iso3)
    parts = painted(store.disputed_overlays(rc))
    if not parts:
        return None
    unit = make_valid(store.drawn_geometry(rc, store.record(rc).geometry))
    return _polygonal(make_valid(make_valid(union_all(parts)).intersection(unit)))


def _px2(geometry, canvas: dict) -> float:
    """The geometry's area on a recorded main canvas (`canvases.json`'s ``main``), px2."""
    import shapely
    from shapely.geometry import box

    from . import prepared as P

    g = shapely.make_valid(P.project_geoms([P.heal(geometry)[0]], canvas["crs"])[0])
    g = g.intersection(box(*canvas["extent"]))
    return float(g.area) / float(canvas["mpp"]) ** 2


def measure(store, canvases: dict) -> dict[str, dict[str, str]]:
    """The countries whose subdivision cards' main maps draw at least `MIN_PX2` of the ground."""
    import geopandas as gpd
    from shapely import union_all

    from . import disputed

    by_country = claiming_units(store.disputed_units, lambda c: disputed.store_country(store, c))
    day = time.strftime("%Y-%m-%d")
    out = {}
    for iso3, cards in sorted(by_country.items()):
        grounds = [g for g in (unit_ground(store, c, iso3) for c in cards) if g is not None]
        if not grounds:
            continue
        ground = union_all(grounds)
        km2 = float(gpd.GeoSeries([ground], crs="EPSG:4326").to_crs("ESRI:54009").area.iloc[0]) / 1e6
        frame = store.subdivision_frame(iso3)
        codes = sorted({str(c) for c in frame.index} | set(cards) | tier_codes(iso3))
        px = {}
        for code in codes:
            rec = canvases.get(f"{code}-m.svg") or canvases.get(f"{code}-m.png")
            main = ((rec or {}).get("canvases") or {}).get("main")
            if main:
                px[code] = _px2(ground, main)
        seen = {c: v for c, v in px.items() if v >= MIN_PX2}
        print(f"  {iso3}: {' '.join(cards)}; {km2:,.1f} km2; on {len(seen)} of {len(px)} main maps, "
              f"up to {max(px.values(), default=0):,.1f} px2", flush=True)
        if seen:
            out[iso3] = {"country": iso3, "units": " ".join(cards), "km2": f"{km2:.1f}",
                         "max_px2": f"{max(seen.values()):.1f}", "cards": str(len(seen)), "measured": day}
    return out


def write(path: Path, rows: dict[str, dict[str, str]]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(COLUMNS) + "\n")
        for c in sorted(rows):
            fh.write("\t".join(rows[c][k] for k in COLUMNS) + "\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="claimedground", description=__doc__.split("\n")[0])
    ap.add_argument("--countries", action="store_true", help="the countries whose subdivision maps draw the ground")
    ap.add_argument("--canvases", type=datasets.resolve, help="the recorded canvases (default build/media/canvases.json)")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    if not args.countries:
        ap.error("--countries")
    from . import workers
    from .config import RunConfig

    t0 = time.time()
    cfg = RunConfig.load(Path("config.toml"))
    cfg.eez_path = datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip")
    store = workers.store_for(cfg)
    canvases = json.loads((args.canvases or Path(cfg.build_dir) / "canvases.json").read_text(encoding="utf-8"))
    rows = measure(store, canvases)
    path = table_path(cfg)
    old = load(path)
    print(f"[{time.time() - t0:6.0f}s] {len(rows)} countries; {len(set(rows) - set(old))} to add, "
          f"{len(set(old) - set(rows))} to drop")
    if args.apply:
        write(path, rows)
        load(path)
        print(f"wrote {path}")
    else:
        print("dry run; --apply writes the table")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
