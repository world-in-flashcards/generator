"""The table and the command two of the measured card lists share: `src/ownregions.py` and `src/gapstrips.py`.

A list is a table of one row per card, keyed on ``code``, beside the run's master file of note text (`assets/notes/`). It
is written whole by its measurement, never by hand.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Callable, Sequence

from . import datasets


def path(cfg, name: str) -> Path:
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / name


def load(table: Path, columns: Sequence[str]) -> dict[str, dict[str, str]]:
    """``code -> row``; empty where there is no table. Read strictly: the columns, and no code twice."""
    table = Path(table)
    if not table.is_file():
        return {}
    with open(table, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        if tuple(reader.fieldnames or ()) != tuple(columns):
            raise ValueError(f"{table}: columns {reader.fieldnames}, expected {list(columns)}")
        rows: dict[str, dict[str, str]] = {}
        for row in reader:
            code = (row["code"] or "").strip()
            if not code or code in rows:
                raise ValueError(f"{table}: {code or 'a row'} listed twice or without a code")
            rows[code] = row
    return rows


def write(table: Path, columns: Sequence[str], rows: dict[str, dict[str, str]]) -> None:
    """The table, sorted by code, through `safewrite`."""
    from . import safewrite

    safewrite.write_text(Path(table), "\t".join(columns) + "\n" + "".join(
        "\t".join(str(rows[code][c]) for c in columns) + "\n" for code in sorted(rows)))


def arguments(ap) -> None:
    ap.add_argument("--cards", action="store_true", help="measure every subdivision card the rule can reach")
    ap.add_argument("--only", nargs="*", help="measure these codes only; --apply then writes their rows and no other")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--apply", action="store_true")


def run(args, name: str, columns: Sequence[str], measure: Callable, reach: Callable = lambda code: True) -> int:
    """Measure the cards ``reach`` keeps, say what the list gains and loses, and write it with ``--apply``; never with an
    error in the measurement."""
    from dataclasses import replace

    from . import overlaycards
    from .config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    cfg = replace(cfg, eez_path=datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip"))
    table = path(cfg, name)
    old = load(table, columns)
    codes = [c for c in overlaycards.world_codes(cfg) if not c.is_country and reach(c)]
    if args.only:
        codes = [c for c in codes if c.value in set(args.only)]
    print(f"{len(codes)} cards", flush=True)
    found, errors = measure(cfg, codes, args.jobs)
    for code, error in sorted(errors):
        print(f"  error {code}: {error}")
    if args.only:
        measured = {c.value for c in codes}
        found = {**{code: row for code, row in old.items() if code not in measured}, **found}
    print(f"{name}: {len(found)} cards; {len(set(found) - set(old))} to add, {len(set(old) - set(found))} to drop")
    for code in sorted(set(found) - set(old))[:20]:
        print("  " + "  ".join(found[code].values()))
    if args.apply:
        if errors:
            print("  not written: errors above")
            return 1
        write(table, columns, found)
        load(table, columns)
        print(f"  wrote {table}")
    return 1 if errors else 0
