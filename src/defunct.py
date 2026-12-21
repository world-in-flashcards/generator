"""Units a boundary dataset still draws that no longer exist as drawn, kept out of the deck.

Ruled 2026-10-03 by Jens Nordmark (@nordmarj): a table separate from `regions.tsv` for defunct
entities. Libya's 22 shabiyat of 2007 went first and came back the same day - a reference tier
with no successor at its level is not defunct - so the table may be empty. A row keeps the unit's whole notes row as it was when it
left `regions.tsv`, so nothing curated is lost and a unit can be moved back; the first columns say
why it left.

`assets/notes/defunct.tsv`: `code`, `defunct_reason`, `defunct_successors`, `defunct_source`,
`defunct_ruled`, `defunct_drawn_by`, then every column of `regions.tsv` after `code` (its `#why`
included).

**`defunct_drawn_by` names the dataset that still draws the unit** (`gadm`, `gb`, `ne`, `ovt` or
`cod`; ruled 2026-10-03 by Jens Nordmark (@nordmarj) with North Korea's switch to Overture). A
country's first level can move to a dataset that no longer draws a defunct unit - Overture draws
neither the Sinuiju Special Administrative Region nor the Mount Kumgang Tourist Region - and the
unit's map is still to be rendered: `BoundaryStore` reads a listed code's record, its siblings and
its parent gap from that dataset (:func:`drawn_by`), `datastamp` keys its map on that dataset, and
`--level 1` adds a country's listed units to its expansion so the build renders them.

**A defunct unit is built but not packaged** (ruled 2026-10-03 by Jens Nordmark (@nordmarj): keep
the media for them and render their maps, but they are not part of the Anki deck): its map is
rendered and its flags and emblems prepared like any card's - into folders of its own,
`build/defunct/` and (for sourced pictures) `assets/defunct/media/`, so that a later unit given the
same code cannot collide with it (ruled the same day) - and only
:func:`for_package` leaves its note and its media out of the `.apkg` and the manifest. Nothing
else reads the table.
"""
from __future__ import annotations

import csv
import io
from pathlib import Path

from . import datasets

FILE = "defunct.tsv"
# A defunct unit's own folders (ruled 2026-10-03: stored apart, so a later unit given the same code
# cannot collide with it): its sourced pictures, with their own sources.tsv, and its renders.
MEDIA = ("defunct", "media")          # under assets/, beside assets/notes/
BUILD_DIR = "defunct"
LEAD = ("code", "defunct_reason", "defunct_successors", "defunct_source", "defunct_ruled", "defunct_drawn_by")
# The dataset keys a `defunct_drawn_by` cell may hold: the subdivision sources of
# `subdivision_sources.toml`.
DATASETS = ("gadm", "gb", "ne", "ovt", "cod", "wb")


def table_path(notes_file: Path | None) -> Path | None:
    return Path(notes_file).parent / FILE if notes_file else None


def load(path: Path | None) -> dict[str, dict[str, str]]:
    """code -> its row; empty where there is no table."""
    if path is None or not Path(path).exists():
        return {}
    with io.open(path, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    problems = [f"line {n}: no code" for n, r in enumerate(rows, start=2) if not (r.get("code") or "").strip()]
    problems += [f"line {n}: no defunct_reason" for n, r in enumerate(rows, start=2)
                 if (r.get("code") or "").strip() and not (r.get("defunct_reason") or "").strip()]
    # The dataset that still draws the unit: without it the build cannot render its map once its
    # country has moved to a dataset that does not draw it.
    problems += [f"line {n}: defunct_drawn_by {(r.get('defunct_drawn_by') or '').strip()!r} is not one of "
                 f"{', '.join(DATASETS)}" for n, r in enumerate(rows, start=2)
                 if (r.get("code") or "").strip() and (r.get("defunct_drawn_by") or "").strip() not in DATASETS]
    if problems:
        raise ValueError(f"{path}: " + "; ".join(problems))
    return {r["code"].strip(): r for r in rows}


def media_dir(notes_file: Path | None) -> Path | None:
    """`assets/defunct/media/`, found from the notes file: the generator's own where the notes file is the data
    checkout's (`src/datasets.py`, since 2026-11-23 a sibling of the generator), else beside the notes file's folder, as
    in a test's tree."""
    if not notes_file:
        return None
    try:
        Path(notes_file).resolve().relative_to(datasets.tables_root().resolve())
    except ValueError:
        return Path(notes_file).parent.parent.joinpath(*MEDIA)
    return datasets.REPO.joinpath("assets", *MEDIA)


def build_dir(build_dir: Path) -> Path:
    """`build/defunct/` beside the flat render cache `build/media/`."""
    return Path(build_dir).with_name(BUILD_DIR)


def codes(notes_file: Path | None) -> frozenset[str]:
    return frozenset(load(table_path(notes_file)))


def drawn_by(notes_file: Path | None) -> dict[str, str]:
    """code -> the dataset key that still draws it (`defunct_drawn_by`); empty where there is no
    table. `BoundaryStore.from_config` reads it, so a listed unit is drawn from that dataset
    whatever its country's first level now comes from."""
    return {code: row["defunct_drawn_by"].strip() for code, row in load(table_path(notes_file)).items()}


def for_package(notes, media_paths, gone) -> tuple[list, list, list[str]]:
    """``(notes, media_paths, left_out)``: what the `.apkg` gets, less every unit in ``gone`` -
    its note, and every file whose basename names it (map, pictures and unmasked twins alike,
    by `media.parse_basename`)."""
    from .media import parse_basename

    gone = set(gone)
    kept = [n for n in notes if n.code.value not in gone]
    left = sorted(n.code.value for n in notes if n.code.value in gone)

    def ours(path) -> bool:
        try:
            return parse_basename(Path(path).name)[0] not in gone
        except ValueError:
            return True
    return kept, [p for p in media_paths if ours(p)], left
