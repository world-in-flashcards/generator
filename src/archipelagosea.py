"""The archipelagos whose subdivision cards tint their country's sea without being framed on it (ruled 2026-11-20 by
Jens Nordmark (@nordmarj): "the five archipelagos (Bahamas, Jamaica, Solomons, Vanuatu, Fiji) are tinted later by a
sea/land test decoupled from framing"; confirmed 2026-11-21 by Jens Nordmark (@nordmarj), "yes, do it").

A subdivision card tints its country's whole waters only where the country is mostly sea (`workers.eez_for`: under
`max_land_km2` of land, and its waters at least half its land), and the same test frames it on those waters. That
test leaves island nations just over the land threshold out both ways: Fiji's, the Solomons' and Vanuatu's units would
sit in thousands of km of untinted ocean, beside tinted Tuvalu and Tonga. **The tint alone is added where a country's
own waters (`BoundaryStore.own_waters`, what a card tints) are at least `MIN_RATIO` times its land** and its land is
over the threshold - the framing test unchanged, so no canvas moves.

**The list decides**: only a country `archipelago_sea_countries.tsv` lists tints its subdivision cards so
(`workers.archipelago_tint`), and only those cards carry it in their key (`prepared.own_card_parts`, ``archipelago_sea``),
so every other card is drawn and keyed as before. Measured over every country card the land test leaves out, in the
projection `land_area_km2` measures in; a country with no subdivision cards is listed too, harmlessly. 2026-11-21: New
Caledonia 72x, Fiji 67x, the Solomons 59x, Vanuatu 51x, the Bahamas 49x, the Falklands 48x, Jamaica 25x; Svalbard
(18x) the next below.

    uv run --no-sync python -m src.archipelagosea [--apply]
"""

from __future__ import annotations

import argparse
import csv
import time
from pathlib import Path
from . import datasets

FILE = "archipelago_sea_countries.tsv"
COLUMNS = ("country", "land_km2", "sea_km2", "ratio", "measured")
MIN_RATIO = 20.0
ALGORITHM_VERSION = 1

_CACHE: dict = {}


def table_path(cfg) -> Path:
    """`archipelago_sea_countries.tsv`, beside the run's master file of note text (`assets/notes/`)."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / FILE


def load(path: Path) -> dict[str, dict[str, str]]:
    """``country -> row``; empty where there is no table. Read strictly: the columns, and no country twice."""
    path = Path(path)
    if not path.is_file():
        return {}
    with open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError(f"{path}: columns {reader.fieldnames}, expected {list(COLUMNS)}")
        rows: dict[str, dict[str, str]] = {}
        for row in reader:
            iso3 = (row["country"] or "").strip()
            if not iso3:
                continue
            if iso3 in rows:
                raise ValueError(f"{path}: {iso3} listed twice")
            rows[iso3] = row
    return rows


def countries(cfg) -> frozenset:
    """The listed countries, read once per table path. Empty without a run configuration."""
    if cfg is None:
        return frozenset()
    path = table_path(cfg)
    if path not in _CACHE:
        _CACHE[path] = frozenset(load(path))
    return _CACHE[path]


def measure(store, cfg) -> dict[str, dict[str, str]]:
    """Every country card over the land threshold whose own waters are at least `MIN_RATIO` times its land."""
    import geopandas as gpd

    from .boundaries import EQUAL_AREA
    from .codes import Level, RegionCode

    day = time.strftime("%Y-%m-%d")
    out = {}
    for iso3 in sorted(store.level0_codes()):
        rc = RegionCode(value=iso3, level=Level.COUNTRY, country=iso3)
        try:
            land = store.land_area_km2(rc)
        except (LookupError, FileNotFoundError, RuntimeError):
            continue
        if land < cfg.eez_max_land_km2:
            continue
        waters = store.own_waters(iso3)
        if waters is None or waters.is_empty:
            continue
        sea = float(gpd.GeoSeries([waters], crs="EPSG:4326").to_crs(EQUAL_AREA).area.iloc[0]) / 1e6
        if sea >= MIN_RATIO * land:
            out[iso3] = {"country": iso3, "land_km2": f"{land:.0f}", "sea_km2": f"{sea:.0f}",
                         "ratio": f"{sea / land:.1f}", "measured": day}
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="archipelagosea", description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    from dataclasses import replace

    from . import safewrite
    from .boundaries import BoundaryStore
    from .config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    cfg = replace(cfg, eez_path=datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip"))
    store = BoundaryStore.from_config(cfg)
    rows = measure(store, cfg)
    path = table_path(cfg)
    old = load(path)
    for iso3, row in rows.items():
        print(f"  {iso3}\t{row['ratio']}x\tland {row['land_km2']} km2\tsea {row['sea_km2']} km2")
    print(f"{FILE}: {len(rows)} countries; {len(set(rows) - set(old))} to add, {len(set(old) - set(rows))} to drop")
    if args.apply:
        text = "\t".join(COLUMNS) + "\n" + "".join("\t".join(rows[k][c] for c in COLUMNS) + "\n" for k in sorted(rows))
        safewrite.write_text(path, text)
        load(path)
        print(f"  wrote {path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
