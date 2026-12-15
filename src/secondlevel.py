"""Second-level subdivisions: a fourth level of cards, declared per country by one table.

**Second-level subdivisions get cards where the tier is region-like, Belgium's ten provinces the pilot** (ruled
2026-12-08 by Jens Nordmark (@nordmarj), all as recommended): a fourth level, tagged
`WiF::level::second-level-subdivision`, its captions `Flag of a second-level subdivision`, `Emblem of a second-level
subdivision` and `Capital of a second-level subdivision`; the first-level cards stay beside them; a second-level card
is also tagged under its first-level unit (`WiF::country::Belgium::Flemish_Region`), and that unit's own card gains the
same tag; ground no second-level unit holds is a grey gap on their maps and a miss on their tap card (the
Brussels-Capital Region, which belongs to no province); the tier gets shared bases of its own, numbered after the first
level's.

**The table** (`assets/notes/second_level_units.tsv`) is the whole declaration: one row per card, naming its code (an
ISO 3166-2 code), its country, the dataset and level that draw it, the dataset's own unit (its id there, GADM's
`GID_2`), the first-level card it lies in, its category, and a point inside its ground that guards the join: the
frame is refused where the unit no longer covers its point (the dataset was renumbered or redrawn). A country has one
dataset and level for its whole tier. Adding a country is adding its rows: measured by
`uv run python -m src.secondlevel --measure ISO3 --category WORD` and two routes to the codes (below), which joins
each unit to its first-level card on geometry, never on a name; `--apply` adds the rows the table lacks.

**A unit's code is found by two routes that must agree.** A route is one way of reading a unit's ISO 3166-2 code:
the drawing dataset's own code column (`--column CC_2`: GADM's holds France's department numbers, the part of the
code after `FR-`), or a join on geometry to another dataset's units that carry a code or lead to one
(`--reference`, `REFERENCES`), or GeoNames' admin-2 code of the unit, joined by the entry's point lying inside the
unit (`--reference gn2`, `ADMIN2_POINTS`: `ES.51.AL` gives `ES-AL`; the dump on disk, never fetched). The two must
read their codes from different datasets (`Route.reads`), each must
give the unit a code, the codes must be the same, and the ISO 3166-2 register must hold it (or
`iso3166_2.PROVISIONAL` name it); a code two units take keys neither. Every other unit is left out and listed with
what each route gave. A code the register has replaced is followed through `iso3166_2.current`, whichever route
read it. Geometry, codes and ids only: no route reads a name.

**Drawn as a first level of its own.** A second-level card is a first-level `RegionCode` to the map pipeline - framed
on its country, read, keyed and drawn as one - drawn apart from its country's first level as the other-area cards are
(`boundaries.BoundaryStore.apart_source`, `prepared.apart_entries`): its siblings are the other units of its tier, its
gap the country's ground none of them holds, its store entry one its whole tier shares
(`prepared.second_level_entry`). Only its level (`notes.card_level`), its region
tag and its shared bases' group (`sharedmaps.group_of`) say it is the second level.

**The first-level borders are drawn heavier on a second-level card's maps** (ruled 2026-12-09 by Jens Nordmark
(@nordmarj): "if the second level aligns with the first level boundaries, such that all second level units belong
exclusively to one first level unit for a particular nation, then we draw first order boundaries thicker on the
second level map"): the borders between first-level units drawn again at `REGION_BORDER_LINEWIDTH` points, three
times the tier's own edge, in the same colour, on the main map, in the detail panel and on the tap card's map alike.
The lines follow the tier's own geometry (`region_border_lines`): the pieces of one first-level group's outline that
lie along another group, a group being the units that share a `parent`, so no second dataset's line is drawn beside
the tier's; the coast and the country's outline are not redrawn, and no parent is tinted. Nesting is what the table
records: `measure` admits a unit only where one first-level card holds `PARENT_SHARE` of it.

**The edge of a gap is heavy too, where the gap is a first-level card** (the same ruling: the ring round the
Brussels-Capital Region), never a seam sliver between two datasets' outlines. The gaps that count are a measured
list, `assets/notes/second_level_gaps.tsv`: one row per first-level card that the tier's dataset holds as a unit of
its own and that holds no unit of the tier, with a point deep inside its ground. A part of the gap is that card's
ground where it holds the row's point (`gap_parts_listed`); every other part gets no line. The measurement writes
the rows beside the units' (`measure_tier`), and a tier's key holds them (`gap_stamp`).

**A unit that is a first-level card is no unit of the tier, and the gaps' table is the record of it.** The dataset
may hold a first-level card as a unit of the tier's level under the card's own code (Brussels, `BE-BRU`) or under
another (GADM's Madrid is the province `ES-M`, the card the community `ES-MD`). The measurement finds the second
kind by its ground: the unit lies `PARENT_SHARE` in the card, holds `MATCH_SHARE` of it, and is the only unit of the
dataset lying in it. Either kind is left out of the tier and written as a gap row with its measurement, and from
then on the two tables decide, not the measurement: a unit the gaps' table lists is that card and never a row of the
tier, a unit the units' table lists stays a unit of the tier, and the tables are refused where they contradict each
other (`parse_gaps`). So a gap row a person wrote, for a unit the measurement's shares do not reach, stands, and the
measurement says it read it.

    uv run python -m src.secondlevel --status
    uv run python -m src.secondlevel --measure BEL --category province --reference gb2 --reference ne [--apply]
    uv run python -m src.secondlevel --measure FRA --category department --column CC_2 --reference ne [--apply]
    uv run python -m src.secondlevel --measure ESP --category province --reference ne --reference gn2 [--apply]
    uv run python -m src.secondlevel --pull-items BIH --like Q18248 --in Q225
    uv run python -m src.secondlevel --measure BIH --category canton --reference ruled --reference gn2-wd [--apply]
"""
from __future__ import annotations

import argparse
import csv
import functools
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from . import datasets

TABLE = "second_level_units.tsv"
COLUMNS = ("code", "country", "dataset", "level", "unit", "parent", "category", "lon", "lat")
# The level's name in its tag, its captions and its shared bases' group (ruled 2026-12-08 by Jens Nordmark (@nordmarj)).
LEVEL_NAME = "second-level-subdivision"
# The name `BoundaryStore.apart_source` gives the tier's frame: never a dataset's name, so a key naming it names this
# table's frame (its dataset, level and rows), and no first-level source can be mistaken for it.
SOURCE = "level2"
# The datasets a second level may be drawn from, and the levels each has: GADM's `GID_n` units.
DATASETS = {"gadm": (2, 3)}
# Moves every second-level card's key: how the frame is read from the table and the dataset, and how its gap is drawn
# (2: the ground no unit of the tier holds grey, `engine.Card.land_layers`; 3: the borders between first-level units
# and the edge of a listed gap drawn heavier, `engine.Card.paint_claimed_ground`; 4: a listed gap kept where it
# touches the sea, `engine.Card.gap_keep`).
ALGORITHM_VERSION = 4
# The border between two listed gaps that touch (Asturias and Cantabria, Navarre and La Rioja on Spain's provinces),
# drawn like every other first-level border (ruled 2026-12-11 by Jens Nordmark (@nordmarj)). It is in the key of a
# country that lists two gaps or more, and of no other (`gap_stamp`); bump it when how the line is found changes.
GAP_DIVIDE_VERSION = 1
GAP_DIVIDE_SIMPLIFY_PX = 0.25
# The gaps whose edge is a first-level border: the first-level cards that hold no unit of the tier.
GAPS_TABLE = "second_level_gaps.tsv"
GAP_COLUMNS = ("country", "card", "dataset", "level", "unit", "lon", "lat")
# The first-level borders on a second-level card's maps (ruled 2026-12-09 by Jens Nordmark (@nordmarj): "2.4"): their
# weight in points, three times the tier's own edge (`RenderSpec.sibling_linewidth`, 0.8); how near another group or a
# listed gap a group's outline must lie to be their border, in canvas pixels (a drawn outline is simplified, punched
# and clipped, so two neighbours' edges are not always the same line; the gap is simplified apart from the units); and
# the shortest line drawn, in canvas pixels (a crumb where three outlines meet is no border).
REGION_BORDER_LINEWIDTH = 2.4
REGION_BORDER_TOLERANCE_PX = 0.75
REGION_BORDER_MIN_PX = 3.0
# The measurement's thresholds: a unit takes a reference code where each is the other's best match and both shares
# reach this; a unit lies in the first-level card holding at least this share of it.
MATCH_SHARE = 0.9
PARENT_SHARE = 0.9
# The ISO 3166-2-keyed datasets a measurement joins to (`BoundaryStore._iso_readers`), as a row's `#why` names
# them, and the dataset each reads its codes from. COD-AB's P-codes and the World Bank's codes are never ISO codes,
# and neither dataset is a reference.
REFERENCES = {"gb2": "geoBoundaries' ADM2", "ovt": "Overture's divisions", "gb": "geoBoundaries' ADM1",
              "ne": "Natural Earth's states and provinces"}
REFERENCE_READS = {"gb2": "geoBoundaries", "gb": "geoBoundaries", "ovt": "Overture", "ne": "Natural Earth"}
# The reference that reaches a code through an item: Overture's counties carry no code of their own, but each names
# a Wikidata item, and Natural Earth's states and provinces name an item beside their code (`NE_ITEM_COLUMN`). Its
# geometry is Overture's and its codes Natural Earth's, so it is independent of neither.
COUNTY_ITEMS = "ovt2-ne"
NE_ITEM_COLUMN = "wikidataid"
# The reference that reads GeoNames' admin-2 codes (`admin2Codes.txt`: `ES.51.AL`, the country, GeoNames' own
# first-level code and the admin-2 code), each entry joined to the unit its feature's point lies in. GeoNames has no
# boundaries, so the join is a point in a polygon; the code is the part after the second dot, read as the part of
# the ISO 3166-2 code after the country's alpha-2 and the hyphen. Where a country's admin-2 codes are not ISO's,
# the other route and the register refuse them.
ADMIN2_POINTS = "gn2"
GEONAMES_ADMIN2_FILE = "admin2Codes.txt"
GEONAMES_FEATURE_FILE = "allCountries.txt"
# The reference that reads a code through a Wikidata item, for units GeoNames numbers by its own ids: the GeoNames
# admin-2 entry whose feature's point lies in the unit, the one item that names its geonameid (P1566), and that item's
# ISO 3166-2 code (P300), from the answer `pull_items` stored. Joined on the point and the id, never on a name.
POINT_ITEMS = "gn2-wd"
ITEM_PULLS = datasets.path("wikidata/second_level/items")
# The reference that is a person's: the provisional codes of `code_keys.tsv` whose row names the unit the code is for
# (`judgements.provisional_units`), for a tier the ISO 3166-2 register holds no codes of. The second route must still
# give the same code.
RULED_UNITS = "ruled"

_CODE_RE = re.compile(r"^[A-Z]{2}-[A-Z0-9]{1,3}$")
_ISO3_RE = re.compile(r"^[A-Z]{3}$")
_GID1_RE = re.compile(r"^[A-Z]{3}\.\d+_\d+$")


class SecondLevelTableError(ValueError):
    """The second-level table is missing, malformed or contradicts itself: every problem at once."""


@dataclass(frozen=True)
class Unit:
    """One second-level card: its code, its country, the dataset and level drawing it, the dataset's unit, its
    first-level card, its category and the point its ground covers (lon, lat)."""

    code: str
    country: str
    dataset: str
    level: int
    unit: str
    parent: str
    category: str
    point: tuple[float, float]


def table_path(notes_dir: Path | None = None) -> Path:
    return Path(notes_dir if notes_dir is not None else datasets.tables()) / TABLE


def parse(text: str, where: str = TABLE) -> dict[str, Unit]:
    """``code -> Unit``, in the table's order. **Strict**: the columns exactly, every cell well formed, a code, and
    a country's dataset unit, listed once, one dataset and level per country, a parent in the card's own country, a
    `#why` on every row. Raises `SecondLevelTableError` with every problem at once."""
    lines = text.lstrip("﻿").splitlines()
    reader = csv.DictReader(lines, delimiter="\t", quoting=csv.QUOTE_NONE)
    want = [*COLUMNS, "#why"]
    if reader.fieldnames != want:
        raise SecondLevelTableError(f"{where}: columns {reader.fieldnames} are not {want}")
    out: dict[str, Unit] = {}
    problems: list[str] = []
    tier: dict[str, tuple[str, int]] = {}
    units: set[tuple[str, str]] = set()
    for line, row in enumerate(reader, start=2):
        at = f"{where} line {line}"
        if None in row or any(v is None for v in row.values()):
            problems.append(f"{at}: not {len(want)} cells")
            continue
        r = {k: v.strip() for k, v in row.items()}
        code, country, dataset = r["code"], r["country"], r["dataset"]
        if not _CODE_RE.match(code):
            problems.append(f"{at}: {code!r} is not an ISO 3166-2 code")
        if not _ISO3_RE.match(country):
            problems.append(f"{at}: {country!r} is not an alpha-3 code")
        if dataset not in DATASETS:
            problems.append(f"{at}: dataset {dataset!r} is not one of {sorted(DATASETS)}")
        try:
            level = int(r["level"])
        except ValueError:
            problems.append(f"{at}: level {r['level']!r} is not a number")
            continue
        if dataset in DATASETS and level not in DATASETS[dataset]:
            problems.append(f"{at}: {dataset} has no level {level} a second level is drawn from")
        if not r["unit"]:
            problems.append(f"{at}: no dataset unit")
        if not _CODE_RE.match(r["parent"]) and not re.match(r"^[A-Z]{3}\.\d+_\d+$", r["parent"]):
            problems.append(f"{at}: parent {r['parent']!r} is not a first-level card code")
        elif r["parent"] == code:
            problems.append(f"{at}: {code} is its own parent")
        elif _CODE_RE.match(code) and _CODE_RE.match(r["parent"]) and r["parent"][:2] != code[:2]:
            problems.append(f"{at}: parent {r['parent']} is in another country than {code}")
        if not r["category"] or r["category"] != r["category"].lower():
            problems.append(f"{at}: category {r['category']!r} is not a lower-case term")
        try:
            lon, lat = float(r["lon"]), float(r["lat"])
        except ValueError:
            problems.append(f"{at}: point {r['lon']!r} {r['lat']!r} is not a pair of numbers")
            continue
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            problems.append(f"{at}: point {lon} {lat} is not a longitude and latitude")
        if not r["#why"]:
            problems.append(f"{at}: no #why")
        if country in tier and tier[country] != (dataset, level):
            problems.append(f"{at}: {country}'s second level is drawn from {tier[country][0]} level "
                            f"{tier[country][1]}, not also {dataset} level {level}")
        tier.setdefault(country, (dataset, level))
        if (country, r["unit"]) in units:
            problems.append(f"{at}: {country}'s unit {r['unit']} is listed twice")
        units.add((country, r["unit"]))
        if code in out:
            problems.append(f"{at}: {code} is listed twice")
            continue
        out[code] = Unit(code, country, dataset, level, r["unit"], r["parent"], r["category"], (lon, lat))
    if problems:
        raise SecondLevelTableError("\n".join(problems))
    return out


def load(path: Path | None = None) -> dict[str, Unit]:
    """The table read strictly (`parse`); a missing table is an error, never an empty tier."""
    path = table_path() if path is None else Path(path)
    if not path.exists():
        raise SecondLevelTableError(f"{path}: the table is missing")
    return parse(path.read_text(encoding="utf-8-sig"), str(path))


@functools.cache
def units() -> dict[str, Unit]:
    """:func:`load` of the data repo's table, read once per process."""
    return load()


def is_unit(code) -> bool:
    """Whether a card code (or `RegionCode`) is a second-level card."""
    return str(getattr(code, "value", code)) in units()


def of_country(iso3: str) -> list[Unit]:
    """A country's second-level cards, sorted by code."""
    return sorted((u for u in units().values() if u.country == iso3), key=lambda u: u.code)


def parents() -> dict[str, list[str]]:
    """``first-level card -> its second-level cards``: the first-level cards that gain the region tag."""
    out: dict[str, list[str]] = {}
    for u in sorted(units().values(), key=lambda u: u.code):
        out.setdefault(u.parent, []).append(u.code)
    return out


def region_of(code) -> str | None:
    """The first-level card a card's region tag names: a second-level card's parent, or a first-level card's own code
    where it holds a second level; None for every other card (ruled 2026-12-08 by Jens Nordmark (@nordmarj))."""
    value = str(getattr(code, "value", code))
    if value in units():
        return units()[value].parent
    return value if value in parents() else None


def stamp(iso3: str) -> list[list]:
    """A country's rows as its second-level cards' key holds them: everything the frame is read from."""
    return [[u.code, u.dataset, u.level, u.unit, u.parent, list(u.point)] for u in of_country(iso3)]


# ============================================================ the gaps that are first-level cards, and the borders

@dataclass(frozen=True)
class Gap:
    """One first-level card that the tier's dataset holds as a unit of its own and that holds no unit of the tier
    (the Brussels-Capital Region among Belgium's provinces), or as several that together are the card (the seven units
    GADM draws in Republika Srpska): its country, the card, the dataset and level that hold it, the dataset's unit, or
    its units separated by spaces as the table's cell lists them, and a point deep inside its ground (lon, lat)."""

    country: str
    card: str
    dataset: str
    level: int
    unit: str
    point: tuple[float, float]

    @property
    def units(self) -> tuple[str, ...]:
        """The dataset's units that are the card: one, or every one the row's cell lists."""
        return tuple(self.unit.split())


def gaps_table_path(notes_dir: Path | None = None) -> Path:
    return Path(notes_dir if notes_dir is not None else datasets.tables()) / GAPS_TABLE


def parse_gaps(text: str, where: str = GAPS_TABLE, tier: dict[str, Unit] | None = None) -> dict[str, Gap]:
    """``card -> Gap``, in the table's order. **Strict**: the columns exactly, every cell well formed, a card, and a
    country's dataset unit, listed once, one dataset and level per country, a `#why` on every row. With ``tier`` (the
    units' table) a gap must also fit it: its country has a second level, drawn from the row's dataset and level,
    and the card is no unit of it, no unit's parent, and its dataset unit no unit's. Raises `SecondLevelTableError`
    with every problem at once."""
    lines = text.lstrip("﻿").splitlines()
    reader = csv.DictReader(lines, delimiter="\t", quoting=csv.QUOTE_NONE)
    want = [*GAP_COLUMNS, "#why"]
    if reader.fieldnames != want:
        raise SecondLevelTableError(f"{where}: columns {reader.fieldnames} are not {want}")
    out: dict[str, Gap] = {}
    problems: list[str] = []
    drawn: dict[str, tuple[str, int]] = {}
    seen: set[tuple[str, str]] = set()
    tiers: dict[str, tuple[str, int]] = {}
    for u in (tier or {}).values():
        tiers.setdefault(u.country, (u.dataset, u.level))
    held = {u.parent for u in (tier or {}).values()}
    taken = {(u.country, u.unit) for u in (tier or {}).values()}
    for line, row in enumerate(reader, start=2):
        at = f"{where} line {line}"
        if None in row or any(v is None for v in row.values()):
            problems.append(f"{at}: not {len(want)} cells")
            continue
        r = {k: v.strip() for k, v in row.items()}
        country, card, dataset = r["country"], r["card"], r["dataset"]
        if not _ISO3_RE.match(country):
            problems.append(f"{at}: {country!r} is not an alpha-3 code")
        if not _CODE_RE.match(card) and not _GID1_RE.match(card):
            problems.append(f"{at}: card {card!r} is not a first-level card code")
        if dataset not in DATASETS:
            problems.append(f"{at}: dataset {dataset!r} is not one of {sorted(DATASETS)}")
        try:
            level = int(r["level"])
        except ValueError:
            problems.append(f"{at}: level {r['level']!r} is not a number")
            continue
        if dataset in DATASETS and level not in DATASETS[dataset]:
            problems.append(f"{at}: {dataset} has no level {level} a second level is drawn from")
        if not r["unit"]:
            problems.append(f"{at}: no dataset unit")
        try:
            lon, lat = float(r["lon"]), float(r["lat"])
        except ValueError:
            problems.append(f"{at}: point {r['lon']!r} {r['lat']!r} is not a pair of numbers")
            continue
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            problems.append(f"{at}: point {lon} {lat} is not a longitude and latitude")
        if not r["#why"]:
            problems.append(f"{at}: no #why")
        if country in drawn and drawn[country] != (dataset, level):
            problems.append(f"{at}: {country}'s gaps are held by {drawn[country][0]} level {drawn[country][1]}, "
                            f"not also {dataset} level {level}")
        drawn.setdefault(country, (dataset, level))
        for unit in r["unit"].split():
            if (country, unit) in seen:
                problems.append(f"{at}: {country}'s unit {unit} is listed twice")
            seen.add((country, unit))
        if r["unit"] != " ".join(r["unit"].split()):
            problems.append(f"{at}: the units {r['unit']!r} are not separated by single spaces")
        if tier is not None:
            if country not in tiers:
                problems.append(f"{at}: {country} has no second level in {TABLE}")
            elif tiers[country] != (dataset, level):
                problems.append(f"{at}: {country}'s second level is drawn from {tiers[country][0]} level "
                                f"{tiers[country][1]}, not {dataset} level {level}")
            if card in tier:
                problems.append(f"{at}: {card} is a unit of the second level, not a gap of it")
            if card in held:
                problems.append(f"{at}: {card} holds units of the second level, and is no gap of it")
            problems += [f"{at}: {country}'s unit {unit} is a unit of the second level in {TABLE}"
                         for unit in r["unit"].split() if (country, unit) in taken]
        if card in out:
            problems.append(f"{at}: {card} is listed twice")
            continue
        out[card] = Gap(country, card, dataset, level, r["unit"], (lon, lat))
    if problems:
        raise SecondLevelTableError("\n".join(problems))
    return out


def load_gaps(path: Path | None = None, tier: dict[str, Unit] | None = None) -> dict[str, Gap]:
    """The gaps' table read strictly (`parse_gaps`); a missing table is an error, never a tier without gaps."""
    path = gaps_table_path() if path is None else Path(path)
    if not path.exists():
        raise SecondLevelTableError(f"{path}: the table is missing")
    return parse_gaps(path.read_text(encoding="utf-8-sig"), str(path), tier)


@functools.cache
def gaps() -> dict[str, Gap]:
    """:func:`load_gaps` of the data repo's table, checked against the units' (`units`), read once per process."""
    return load_gaps(tier=units())


def gaps_of(iso3: str) -> list[Gap]:
    """A country's listed gaps, sorted by card."""
    return sorted((g for g in gaps().values() if g.country == iso3), key=lambda g: g.card)


def gap_stamp(iso3: str) -> dict:
    """What a country's second-level cards' key holds of the heavier borders: its listed gaps, each with its unit
    and point, and the three numbers the lines are drawn by; and, for a country that lists two gaps or more, how the
    border between two of them is found (`gap_divide_lines`) - no other country's key holds that."""
    out = {"rows": [[g.card, g.dataset, g.level, g.unit, list(g.point)] for g in gaps_of(iso3)],
           "linewidth": REGION_BORDER_LINEWIDTH, "tolerance_px": REGION_BORDER_TOLERANCE_PX,
           "min_px": REGION_BORDER_MIN_PX}
    if len(out["rows"]) >= 2:
        out["between"] = [GAP_DIVIDE_VERSION, GAP_DIVIDE_SIMPLIFY_PX]
    return out


def gap_divide_lines(units: dict, tolerance: float, min_length: float, simplify: float = 0.0) -> list:
    """The borders between a country's listed gaps, as lines: ``units`` is ``first-level card -> its dataset unit as
    the canvas projects it`` (`second_level_gaps.tsv` names the unit), and a border is the piece of one unit's outline
    that lies within ``tolerance`` of another's, taken once (`region_border_lines`, each unit a group of its own).
    Two gaps that do not touch give no line, and one gap alone gives none: the gap's edge along the tier's units is
    the units' own, drawn already. ``simplify`` thins a line's points by that distance, never its course."""
    import shapely

    lines = region_border_lines({card: [geom] for card, geom in units.items()}, [], tolerance, min_length)
    if simplify > 0:
        lines = [shapely.simplify(line, simplify, preserve_topology=True) for line in lines]
    return [line for line in lines if not line.is_empty]


def gap_parts_listed(parts: Sequence, points: Sequence[tuple[float, float]]) -> list[int | None]:
    """For each listed point (lon, lat), the index of the gap's part that holds it, or None where none does.
    ``parts`` are the polygons of a tier's gap in longitude and latitude, as its store entry keeps them: a part cut at
    the antimeridian and joined again lies past 180 degrees, so a western point is also tried 360 degrees east."""
    from shapely.geometry import Point

    out: list[int | None] = []
    for lon, lat in points:
        tries = [Point(lon, lat), *([Point(lon + 360.0, lat)] if lon < 0 else [])]
        out.append(next((i for i, part in enumerate(parts) if any(part.covers(p) for p in tries)), None))
    return out


def region_border_lines(groups: dict, gaps: Sequence, tolerance: float, min_length: float) -> list:
    """The first-level borders of a second-level map, as lines along the tier's own drawn geometry.

    ``groups`` is ``first-level card -> the polygons of its units as the canvas draws them`` (projected, in the
    canvas's metres), ``gaps`` the parts of the tier's gap that are first-level cards, drawn the same way. A border is
    a piece of one group's outline that lies within ``tolerance`` of another group or of such a gap: the edge two
    groups share is taken from the first of them by name, so it is one line, never two; the outline along the sea, a
    neighbouring country or a part of the gap that is not listed lies along none of them and is left out, so one
    group with no listed gap gives no line at all. Pieces shorter than ``min_length`` are dropped. The order of the
    lines depends only on the geometry and the groups' names."""
    import shapely

    shapes = {}
    for name in sorted(groups):
        polys = [g for g in groups[name] if g is not None and not g.is_empty]
        if polys:
            shapes[name] = shapely.make_valid(shapely.union_all(polys))
    ground = [g for g in gaps if g is not None and not g.is_empty]
    names = list(shapes)
    pieces = []
    for n, name in enumerate(names):
        others = [shapes[other] for other in names[n + 1:]] + ground
        if not others:
            continue
        near = shapely.buffer(shapely.union_all(others), tolerance)
        pieces += _lines(shapely.intersection(shapely.boundary(shapes[name]), near))
    if not pieces:
        return []
    return [line for line in _lines(shapely.line_merge(shapely.union_all(pieces))) if line.length >= min_length]


def _lines(geometry) -> list:
    """Every line of a geometry, in its order, whatever collection holds it; its points and polygons left out."""
    import shapely

    if geometry.geom_type in ("LineString", "LinearRing"):
        return [] if geometry.is_empty else [geometry]
    if geometry.geom_type in ("MultiLineString", "GeometryCollection"):
        return [line for part in shapely.get_parts(geometry) for line in _lines(part)]
    return []


# ======================================================================================== the measurement

def _shares(left, right):
    """``{(i, j): (share of left i, share of right j)}`` for every overlapping pair, measured in an equal-area
    projection (EPSG:6933)."""
    a = left.to_crs(6933)
    b = right.to_crs(6933)
    out = {}
    for i, ga in zip(a.index, a.geometry):
        for j, gb in zip(b.index, b.geometry):
            if not ga.intersects(gb):
                continue
            inter = ga.intersection(gb).area
            if inter > 0:
                out[(i, j)] = (inter / ga.area, inter / gb.area)
    return out


@dataclass(frozen=True)
class Answer:
    """What one route says of one unit: its code and how the route found it (a clause of the row's `#why`), or no
    code and why not (a clause of the unit's "left out" line)."""

    code: str | None
    text: str


@dataclass(frozen=True)
class Route:
    """One way of finding the units' ISO 3166-2 codes: its name on the command line, the datasets it reads its codes
    from (two routes that share one are not independent), and the search,
    ``find(store, iso3, units) -> {unit: Answer}`` over the drawing dataset's frame, every unit answered."""

    name: str
    reads: frozenset[str]
    find: Callable


def _mutual(units, other) -> tuple[dict, dict]:
    """``({unit: (row, share of the unit, share of the row)}, {unit: why not})``: each unit of ``units`` joined to
    the row of ``other`` where each is the other's best match and both shares reach `MATCH_SHARE`; every other unit
    with the reason, naming the row it overlaps most."""
    shares = _shares(units, other)
    best_of_unit: dict = {}
    best_of_row: dict = {}
    for (i, j), (sa, sb) in shares.items():
        if sa > best_of_unit.get(i, (None, -1))[1]:
            best_of_unit[i] = (j, sa)
        if sb > best_of_row.get(j, (None, -1))[1]:
            best_of_row[j] = (i, sb)
    matched, unmatched = {}, {}
    for unit in units.index:
        j, sa = best_of_unit.get(unit, (None, 0.0))
        if j is None:
            unmatched[unit] = f"no mutual match of {MATCH_SHARE:.0%}: nothing overlaps the unit"
            continue
        sb = shares[(unit, j)][1]
        if best_of_row[j][0] != unit:
            unmatched[unit] = (f"no mutual match of {MATCH_SHARE:.0%}: the unit lies {sa:.1%} in {j}, whose own best "
                               f"match is {best_of_row[j][0]}")
        elif sa < MATCH_SHARE or sb < MATCH_SHARE:
            unmatched[unit] = (f"no mutual match of {MATCH_SHARE:.0%}: the unit lies {sa:.1%} in {j}, and {j} "
                               f"{sb:.1%} in the unit")
        else:
            matched[unit] = (j, sa, sb)
    return matched, unmatched


def column_route(column: str) -> Route:
    """The route through the drawing dataset's own code column: a cell is the code, or the part of it after the
    country's alpha-2 and the hyphen (GADM's `CC_2` holds `01` for `FR-01`). An empty cell, GADM's `NA` and a value
    that makes no code of ISO 3166-2's shape give nothing; whether the register holds the code is the measurement's
    question, asked of both routes."""

    def find(store, iso3: str, units) -> dict:
        from . import iso3166_2
        from .boundaries import _text

        if column not in units.columns:
            raise LookupError(f"{iso3}'s units have no column {column!r}; they have "
                              f"{', '.join(c for c in units.columns if c != 'geometry')}")
        alpha2 = store.alpha3_to_alpha2().get(iso3, "")
        if not alpha2:
            raise LookupError(f"no ISO 3166-1 alpha-2 code for {iso3}, which its ISO 3166-2 codes open with")
        out = {}
        for unit, cell in zip(units.index, units[column]):
            value = _text(cell).upper()
            if not value:
                out[unit] = Answer(None, f"its `{column}` is empty")
                continue
            whole = value.startswith(f"{alpha2}-")
            read = value if whole else f"{alpha2}-{value}"
            code = iso3166_2.current(read)
            if not _CODE_RE.match(code):
                out[unit] = Answer(None, f"its `{column}` holds {value!r}, which makes no code of ISO 3166-2's shape")
                continue
            text = (f"GADM's own `{column}`, which holds {value}, "
                    + ("the code" if whole else f"the part of the code after `{alpha2}-`")
                    + ("" if code == read else f" ({read}, which the register has replaced by {code})"))
            out[unit] = Answer(code, text)
        return out

    return Route(column, frozenset({"GADM"}), find)


def _find_by_county_item(store, iso3: str, units) -> dict:
    """`COUNTY_ITEMS`' search: each unit joined on geometry to Overture's county, the county's Wikidata item looked
    up among the items Natural Earth's states and provinces name, and that row's code taken where one row names the
    item. Joined on the item's id, never on a name."""
    from . import overture
    from .boundaries import _text

    counties = store.admin2_ovt(iso3)
    coded = store.admin1_ne(iso3)
    codes_of: dict[str, list[str]] = {}
    if NE_ITEM_COLUMN in coded.columns:
        for code, cell in zip(coded.index, coded[NE_ITEM_COLUMN]):
            if _text(cell):
                codes_of.setdefault(_text(cell), []).append(str(code))
    matched, unmatched = _mutual(units, counties)
    out = {unit: Answer(None, why) for unit, why in unmatched.items()}
    for unit, (division, sa, sb) in matched.items():
        county = f"Overture {overture.RELEASE}'s county {division}"
        item = counties.loc[division, "wikidata"]
        codes = sorted(codes_of.get(item, []))
        if not item:
            out[unit] = Answer(None, f"{county}, its match, names no Wikidata item")
        elif len(codes) != 1:
            out[unit] = Answer(None, f"{county}, its match, names {item}, to which Natural Earth gives "
                                     + (f"the codes {', '.join(codes)}" if codes else "no code"))
        else:
            out[unit] = Answer(codes[0], f"a join on geometry to {county} ({sa:.1%} of the unit, {sb:.1%} of the "
                                         f"county, each the other's best match), whose Wikidata item {item} is the "
                                         f"item of {codes[0]} in {REFERENCES['ne']}")
    return out


@dataclass(frozen=True)
class Admin2Entry:
    """One admin-2 entry of GeoNames' dump: its code (`ES.51.AL`), its geonameid, its feature's point (lon, lat; None
    where the dump holds no feature of that id) and the feature's cite."""

    code: str
    geonameid: int
    point: tuple[float, float] | None
    cite: str


def geonames_admin2(alpha2: str, dest: Path | None = None, inbox: Path | None = None) -> list[Admin2Entry]:
    """A country's admin-2 entries in GeoNames' dump on disk (``dest``, `geonames.DEST`; ``inbox`` its downloads),
    sorted by code: `GEONAMES_ADMIN2_FILE` lists each code with its geonameid, `GEONAMES_FEATURE_FILE` holds that
    feature's point. **Read from the disk only** (GeoNames is never fetched): raises FileNotFoundError where either
    file is missing and LookupError where the dump lists no admin-2 code for the country, never an empty list."""
    from . import geonames

    dest = Path(geonames.DEST if dest is None else dest)
    inbox = Path(geonames.INBOX if inbox is None else inbox)
    listing, features = dest / GEONAMES_ADMIN2_FILE, dest / GEONAMES_FEATURE_FILE
    for path in (listing, features):
        if not path.exists():
            raise FileNotFoundError(f"{path}: GeoNames' dump is not on disk; it is downloaded by hand, never fetched")
    ids: dict[int, str] = {}
    with listing.open(encoding="utf-8", newline="") as handle:
        for line in handle:
            cells = line.rstrip("\r\n").split("\t")
            if len(cells) >= 4 and cells[0].startswith(f"{alpha2}.") and cells[0].count(".") == 2 \
                    and cells[3].isdigit():
                ids[int(cells[3])] = cells[0]
    if not ids:
        raise LookupError(f"GeoNames' {GEONAMES_ADMIN2_FILE} lists no admin-2 code for {alpha2}")
    rows = geonames.feature_rows([features], set(ids))
    date, sha = geonames.dump_date(dest, inbox), geonames.sha_of(GEONAMES_FEATURE_FILE, dest)
    return sorted((Admin2Entry(code, gid,
                               (rows[gid]["longitude"], rows[gid]["latitude"]) if gid in rows else None,
                               geonames.cite(gid, GEONAMES_FEATURE_FILE, date, sha))
                   for gid, code in ids.items()), key=lambda e: (e.code, e.geonameid))


def _find_by_admin2_point(store, iso3: str, units) -> dict:
    """`ADMIN2_POINTS`' search: each GeoNames admin-2 entry of the country joined to the unit that covers its
    feature's point, and the unit's code read from the entry's where one entry's point lies in it. Joined on the
    point and the geonameid, never on a name."""
    import shapely

    from . import iso3166_2

    alpha2 = store.alpha3_to_alpha2().get(iso3, "")
    if not alpha2:
        raise LookupError(f"no ISO 3166-1 alpha-2 code for {iso3}, which GeoNames' admin-2 codes open with")
    entries = geonames_admin2(alpha2)
    placed = [e for e in entries if e.point is not None]
    points = shapely.points([e.point for e in placed]) if placed else []
    out = {}
    for unit, geometry in zip(units.index, units.geometry):
        inside = [e for e, point in zip(placed, points) if geometry.covers(point)]
        if not inside:
            out[unit] = Answer(None, f"no GeoNames admin-2 entry of {alpha2} has its point in the unit "
                                     f"({len(entries)} entries, {len(placed)} with a point in the dump)")
            continue
        if len(inside) > 1:
            out[unit] = Answer(None, f"the points of {len(inside)} GeoNames admin-2 entries lie in the unit: "
                                     + ", ".join(e.code for e in inside))
            continue
        (entry,) = inside
        part = entry.code.split(".", 2)[2].upper()
        read = f"{alpha2}-{part}"
        code = iso3166_2.current(read)
        found = (f"GeoNames' admin-2 code {entry.code}, whose feature {entry.cite} has its point (longitude "
                 f"{entry.point[0]}, latitude {entry.point[1]}) inside the unit")
        if not _CODE_RE.match(code):
            out[unit] = Answer(None, f"{found}, makes no code of ISO 3166-2's shape")
            continue
        out[unit] = Answer(code, f"{found}: {part}, the part of the code after `{alpha2}-`"
                                 + ("" if code == read else f" ({read}, which the register has replaced by {code})"))
    return out


# Every item sharing a class (P31) with a unit already known, in one country, with the codes and the GeoNames ids it
# has. An item Wikidata gives an end (P576) is left out.
ITEMS_QUERY = """SELECT ?item ?label ?code ?geonames WHERE {
  wd:%(like)s wdt:P31 ?cls .
  ?item wdt:P31 ?cls ; wdt:P17 wd:%(country)s .
  FILTER NOT EXISTS { ?item wdt:P576 ?end }
  OPTIONAL { ?item rdfs:label ?label . FILTER(LANG(?label) = "en") }
  OPTIONAL { ?item wdt:P300 ?code }
  OPTIONAL { ?item wdt:P1566 ?geonames }
}"""


def pull_items(iso3: str, like: str, country_item: str, today: str, http=None, sparql=None,
               dest: Path | None = None) -> Path:
    """Asks Wikidata for the items sharing a class with the unit ``like`` in a country, with their ISO 3166-2 codes
    and GeoNames ids, and stores the answer with its query and date; `item_codes` reads the newest. Raises
    LookupError for an empty answer, which is never stored."""
    import json

    from . import wikipedia

    for item in (like, country_item):
        if not re.match(r"^Q\d+$", item):
            raise ValueError(f"{item!r} is not a Wikidata item")
    query = ITEMS_QUERY % {"like": like, "country": country_item}
    ask = sparql or wikipedia.sparql
    bindings = ask(http if http is not None or sparql is not None else wikipedia._session(), query)
    if not bindings:
        raise LookupError(f"Wikidata lists no item like {like} in {country_item}")
    path = Path(ITEM_PULLS if dest is None else dest) / f"{iso3}-{today}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"asked": today, "query": query, "bindings": bindings}, ensure_ascii=False, indent=1),
                    encoding="utf-8", newline="\n")
    return path


def item_codes(iso3: str, dest: Path | None = None) -> tuple[dict[str, set[str]], dict[str, set[str]], str]:
    """``({geonameid: items}, {item: codes}, the day Wikidata was asked)`` from a country's newest stored answer
    (`pull_items`). Raises FileNotFoundError where none is stored."""
    import json

    dest = Path(ITEM_PULLS if dest is None else dest)
    stored = sorted(dest.glob(f"{iso3}-????-??-??.json"))
    if not stored:
        raise FileNotFoundError(f"{dest}: no Wikidata answer stored for {iso3}; run --pull-items {iso3} first")
    answer = json.loads(stored[-1].read_text(encoding="utf-8"))
    items: dict[str, set[str]] = {}
    codes: dict[str, set[str]] = {}
    for b in answer["bindings"]:
        item = b["item"]["value"].rsplit("/", 1)[-1]
        if "geonames" in b:
            items.setdefault(b["geonames"]["value"].strip(), set()).add(item)
        if "code" in b:
            codes.setdefault(item, set()).add(b["code"]["value"].strip().upper())
    return items, codes, answer["asked"]


def _find_by_point_item(store, iso3: str, units) -> dict:
    """`POINT_ITEMS`' search: the one GeoNames admin-2 entry whose feature's point lies in the unit, the one Wikidata
    item naming its geonameid, and the item's one ISO 3166-2 code."""
    import shapely

    alpha2 = store.alpha3_to_alpha2().get(iso3, "")
    if not alpha2:
        raise LookupError(f"no ISO 3166-1 alpha-2 code for {iso3}, which GeoNames' admin-2 codes open with")
    items, codes, asked = item_codes(iso3)
    placed = [e for e in geonames_admin2(alpha2) if e.point is not None]
    points = shapely.points([e.point for e in placed]) if placed else []
    out = {}
    for unit, geometry in zip(units.index, units.geometry):
        inside = [e for e, point in zip(placed, points) if geometry.covers(point)]
        if len(inside) != 1:
            out[unit] = Answer(None, f"the points of {len(inside)} GeoNames admin-2 entries lie in the unit"
                                     + (": " + ", ".join(e.code for e in inside) if inside else ""))
            continue
        (entry,) = inside
        found = (f"GeoNames' admin-2 entry {entry.cite}, whose point (longitude {entry.point[0]}, latitude "
                 f"{entry.point[1]}) is inside the unit")
        named = sorted(items.get(str(entry.geonameid), ()))
        given = sorted(codes.get(named[0], ())) if len(named) == 1 else []
        if len(named) != 1:
            out[unit] = Answer(None, f"{found}, is named by {len(named)} Wikidata items (P1566) of the tier")
        elif len(given) != 1:
            out[unit] = Answer(None, f"{found}, is Wikidata's {named[0]}, which has {len(given)} ISO 3166-2 codes (P300)")
        else:
            out[unit] = Answer(given[0], f"{found}, and whose geonameid Wikidata's {named[0]} names (P1566), the item "
                                         f"with the ISO 3166-2 code {given[0]} (P300), read {asked}")
    return out


def _find_ruled(store, iso3: str, units) -> dict:
    """`RULED_UNITS`' search: the provisional code whose row in `code_keys.tsv` names the unit. A row naming a unit
    the dataset does not have is refused: the table no longer matches it."""
    from . import judgements

    ruled = {unit: code for (country, dataset, unit), code in judgements.provisional_units().items()
             if (country, dataset) == (iso3, "gadm")}
    lost = sorted(set(ruled) - set(units.index))
    if lost:
        raise LookupError(f"code_keys.tsv names units of {iso3} the dataset does not have: {', '.join(lost)}")
    return {unit: Answer(ruled[unit], f"the provisional code `code_keys.tsv` gives the unit, {ruled[unit]}")
            if unit in ruled else Answer(None, "no provisional code of `code_keys.tsv` names the unit")
            for unit in units.index}


def reference_route(reference: str) -> Route:
    """The route through another dataset's units, joined on geometry (`_mutual`): an ISO 3166-2-keyed dataset
    (`REFERENCES`), whose row's code the unit takes, or Overture's counties and their items (`COUNTY_ITEMS`); or
    through GeoNames' admin-2 codes, each joined by its point lying inside the unit (`ADMIN2_POINTS`), or through the
    Wikidata item of such an entry (`POINT_ITEMS`); or the units a person's provisional codes name (`RULED_UNITS`).
    Raises ValueError for any other name."""
    if reference == COUNTY_ITEMS:
        return Route(reference, frozenset({"Overture", "Natural Earth"}), _find_by_county_item)
    if reference == ADMIN2_POINTS:
        return Route(reference, frozenset({"GeoNames"}), _find_by_admin2_point)
    if reference == POINT_ITEMS:
        return Route(reference, frozenset({"GeoNames", "Wikidata"}), _find_by_point_item)
    if reference == RULED_UNITS:
        return Route(reference, frozenset({"code_keys.tsv"}), _find_ruled)
    if reference not in REFERENCES:
        raise ValueError(f"{reference!r} is no reference: one of "
                         f"{', '.join([*REFERENCES, COUNTY_ITEMS, ADMIN2_POINTS, POINT_ITEMS, RULED_UNITS])}")

    def find(store, iso3: str, units) -> dict:
        matched, unmatched = _mutual(units, store._iso_readers()[reference](iso3))
        out = {unit: Answer(None, why) for unit, why in unmatched.items()}
        for unit, (code, sa, sb) in matched.items():
            out[unit] = Answer(str(code), f"a join on geometry to {code} of {REFERENCES[reference]} ({sa:.1%} of the "
                                          f"unit, {sb:.1%} of {code}, each the other's best match)")
        return out

    return Route(reference, frozenset({REFERENCE_READS[reference]}), find)


def check_routes(routes: Sequence[Route]) -> None:
    """Raises ValueError unless ``routes`` are two that read their codes from different datasets."""
    if len(routes) != 2:
        raise ValueError(f"a measurement takes two routes to the codes, not {len(routes)}: --column and --reference, "
                         f"or --reference twice")
    shared = routes[0].reads & routes[1].reads
    if shared:
        raise ValueError(f"{routes[0].name} and {routes[1].name} both read their codes from "
                         f"{' and '.join(sorted(shared))}: the two routes must be independent")


def measure(store, iso3: str, category: str, routes: Sequence[Route]) -> tuple[list[dict], list[str]]:
    """The rows a country's second level would take, and what the measurement left out (`measure_tier`, less its
    gaps)."""
    rows, _gaps, left_out = measure_tier(store, iso3, category, routes)
    return rows, left_out


def measure_tier(store, iso3: str, category: str, routes: Sequence[Route],
                 listed: dict[str, Gap] | None = None) -> tuple[list[dict], list[dict], list[str]]:
    """The rows a country's second level would take, the rows of its gaps that are first-level cards, and what the
    measurement left out: each of GADM's level-2 units coded where the two ``routes`` give it one code and the
    register holds it (the module's docstring), and joined to the first-level card holding `PARENT_SHARE` of it.

    **A unit that is a first-level card is no unit of the tier.** It is one by its code, where the two routes give it
    a first-level card's (Brussels, `BE-BRU`); or by its ground under another code, where it lies `PARENT_SHARE` in a
    first-level card, holds `MATCH_SHARE` of it and is the only unit of the dataset lying `PARENT_SHARE` in it
    (GADM's Madrid, the province `ES-M`, is the community's card `ES-MD`) - whatever the routes say of its own code,
    and never a unit the units' table already holds as a unit of the tier. Either is a gap row (`GAPS_TABLE`) where
    the unit lies `PARENT_SHARE` in that card, holds `MATCH_SHARE` of it, and no unit of the tier lies in the card -
    its point the centre of the largest circle inside the unit, so the gap as drawn at any scale holds it.

    **``listed`` is the record**: the gaps' table as it stands (``card -> Gap``). A unit it lists is that card and no
    unit of the tier, whether or not this measurement would give the row: where it would not (a row a person wrote),
    the unit is left out on the table's word, with what was measured. Geometry, codes and ids only."""
    from collections import Counter

    import shapely
    from shapely.geometry import Point

    from . import iso3166_2

    check_routes(routes)
    level = 2
    gadm = store.adm2(iso3)
    answers = [route.find(store, iso3, gadm) for route in routes]
    # The store lists a country's second-level cards after its first level's: a tier already in the table is no
    # first-level card of its own.
    first = {c.value for c in store.adm1_codes(iso3, store.subdivision_source(iso3))} - set(units())
    parents_frame = store.subdivision_frame(iso3)
    parent_shares = _shares(gadm, parents_frame)
    # The records: the units the units' table holds as units of the tier, and the units the gaps' table lists.
    in_tier = {u.unit for u in units().values() if u.country == iso3}
    listed_as = {unit: g.card for g in (listed or {}).values() for unit in g.units
                 if (g.country, g.dataset, g.level) == (iso3, "gadm", level)}
    # The units that are a first-level card by their ground: `unit -> (card, share of the unit, share of the card)`.
    lying: dict[str, list] = {}
    for (g, p), s in parent_shares.items():
        if s[0] >= PARENT_SHARE:
            lying.setdefault(str(p), []).append(g)
    whole = {g: (str(p), *s) for (g, p), s in parent_shares.items()
             if s[0] >= PARENT_SHARE and s[1] >= MATCH_SHARE and lying[str(p)] == [g]
             and str(p) in first and g not in in_tier}
    rows, left_out = [], []
    # The units that are first-level cards: (unit, card, whether by its code, its own code where the routes agree).
    cards: list[tuple] = []
    said: dict = {}                 # unit -> what each route said of it
    for gid in gadm.index:
        one, two = (found[gid] for found in answers)
        said[gid] = (one, two, ", ".join(
            f"{route.name} gives {answer.code}" if answer.code else f"{route.name} gives nothing ({answer.text})"
            for route, answer in zip(routes, (one, two))))
        code = one.code if one.code is not None and one.code == two.code else None
        by_code = code is not None and code in first
        measured = code if by_code else whole.get(gid, (None,))[0]
        if gid in listed_as and listed_as[gid] != measured:
            card = listed_as[gid]
            share = next((s for (g, p), s in parent_shares.items() if g == gid and str(p) == card), None)
            left_out.append(
                f"{gid}: the first-level card {card} by its row in {GAPS_TABLE}, no unit of the tier; this "
                f"measurement does not give the row ("
                + ("the unit does not overlap the card" if share is None else
                   f"the unit lies {share[0]:.1%} in the card and holds {share[1]:.1%} of it")
                + f"; {said[gid][2]})")
            continue
        if by_code:
            cards.append((gid, code, True, code))
            left_out.append(f"{gid}: {code}, a first-level card, no unit of the tier")
            continue
        if measured is not None:
            _card, share_in, share_of = whole[gid]
            cards.append((gid, measured, False, code))
            left_out.append(
                f"{gid}: the first-level card {measured} under another code, no unit of the tier: the unit lies "
                f"{share_in:.1%} in the card and holds {share_of:.1%} of it, the only unit lying in it; "
                + (f"{code} by both routes" if code is not None else said[gid][2]))
            continue
        if code is None:
            left_out.append(f"{gid}: {said[gid][2]}")
            continue
        if iso3166_2.holds(code):
            register = f"The ISO 3166-2 register holds {code}."
        elif code in iso3166_2.PROVISIONAL:
            register = f"{code} is a provisional code, which the ISO 3166-2 register does not hold."
        else:
            left_out.append(f"{gid}: {code} by both routes, a code the ISO 3166-2 register does not hold")
            continue
        held = sorted(((s[0], p) for (g, p), s in parent_shares.items() if g == gid), reverse=True)
        if not held or held[0][0] < PARENT_SHARE:
            left_out.append(f"{gid} ({code}): no first-level card holds {PARENT_SHARE:.0%} of it")
            continue
        geometry = gadm.loc[gid].geometry
        point = geometry.representative_point()
        for digits in (4, 5, 6):
            lon, lat = round(point.x, digits), round(point.y, digits)
            if geometry.covers(Point(lon, lat)):
                break
        parent = str(held[0][1])
        rows.append({"code": code, "country": iso3, "dataset": "gadm", "level": str(level), "unit": str(gid),
                     "parent": parent, "category": category, "lon": f"{lon}", "lat": f"{lat}",
                     "#why": (f"GADM 4.1 level {level} unit {gid}, coded {code} by two routes that agree: {one.text}; "
                              f"and {two.text}. {register} The unit lies {held[0][0]:.1%} in the first-level card "
                              f"{parent}; the point is inside the unit and guards the join. Its category is "
                              f"{category}, the tier's term. Second-level subdivisions get cards where the tier is "
                              f"region-like (ruled 2026-12-08 by Jens Nordmark (@nordmarj))."),
                     })
    # A code two units take keys neither.
    taken = Counter(r["code"] for r in rows)
    for r in rows:
        if taken[r["code"]] > 1:
            others = ", ".join(o["unit"] for o in rows if o["code"] == r["code"] and o is not r)
            left_out.append(f"{r['unit']}: {r['code']} by both routes, as {others}: a code two units take keys neither")
    rows = [r for r in rows if taken[r["code"]] == 1]
    # The gaps that are first-level cards: a card the dataset holds as a unit of its own, holding no unit of the tier.
    held_cards = {r["parent"] for r in rows} | {u.parent for u in units().values() if u.country == iso3}
    twice = Counter(card for _gid, card, *_ in cards)
    gap_rows = []
    for gid, code, by_code, own in cards:
        one, two, routes_said = said[gid]
        share = next((s for (g, p), s in parent_shares.items() if g == gid and str(p) == code), None)
        if code in held_cards:
            why_not = "units of the tier lie in the card"
        elif twice[code] > 1:
            why_not = "the dataset holds the card as more than one unit"
        elif share is None or share[0] < PARENT_SHARE or share[1] < MATCH_SHARE:
            why_not = ("the unit does not overlap the card" if share is None else
                       f"the unit lies {share[0]:.1%} in the card and holds {share[1]:.1%} of it")
        else:
            why_not = None
        if why_not is not None:
            left_out.append(f"{gid} ({code}): no gap row: {why_not}")
            continue
        geometry = gadm.loc[gid].geometry
        centre = shapely.get_point(shapely.maximum_inscribed_circle(geometry), 0)
        for digits in (4, 5, 6):
            lon, lat = round(centre.x, digits), round(centre.y, digits)
            if geometry.covers(Point(lon, lat)):
                break
        point = ("The point is the centre of the largest circle inside the unit: the part of the gap that holds it "
                 "is the card's ground, and its edge is drawn as a first-level border; a seam sliver between two "
                 "datasets' outlines holds no point and gets no line (ruled 2026-12-09 by Jens Nordmark (@nordmarj)).")
        if by_code:
            why = (f"GADM 4.1 level {level} unit {gid} is the first-level card {code}, by two routes "
                   f"that agree: {one.text}; and {two.text}. The unit lies {share[0]:.1%} in the card "
                   f"and holds {share[1]:.1%} of it, and no unit of {iso3}'s second level lies in the "
                   f"card, so its ground is a gap on the second level's maps. {point}")
        else:
            if not parents_frame.loc[code].geometry.covers(Point(lon, lat)):
                left_out.append(f"{gid} ({code}): no gap row: the card does not cover the unit's point {lon} {lat}")
                continue
            coded = (f"The two routes that agree give the unit the code {own}, not the card's: {one.text}; and "
                     f"{two.text}." if own is not None else
                     f"The two routes give the unit no one code: {routes_said}.")
            why = (f"GADM 4.1 level {level} unit {gid} is the first-level card {code} under another code, by its "
                   f"ground: the unit lies {share[0]:.1%} in the card and holds {share[1]:.1%} of it, and no other "
                   f"unit of the dataset lies {PARENT_SHARE:.0%} in the card. {coded} A unit that is a first-level "
                   f"card is no unit of the second level, and no unit of {iso3}'s second level lies in the card, so "
                   f"its ground is a gap on the second level's maps (ruled 2026-12-08 by Jens Nordmark (@nordmarj): "
                   f"ground no second-level unit holds is a grey gap). {point}")
        gap_rows.append({"country": iso3, "card": code, "dataset": "gadm", "level": str(level), "unit": str(gid),
                         "lon": f"{lon}", "lat": f"{lat}", "#why": why})
    return sorted(rows, key=lambda r: r["code"]), sorted(gap_rows, key=lambda r: r["card"]), left_out


def _render(columns: Sequence[str], rows: list[dict]) -> str:
    names = [*columns, "#why"]
    return "\n".join(["\t".join(names), *("\t".join(r[c] for c in names) for r in rows)]) + "\n"


def render_rows(rows: list[dict]) -> str:
    return _render(COLUMNS, rows)


def render_gap_rows(rows: list[dict]) -> str:
    return _render(GAP_COLUMNS, rows)


def _added(path: Path, new: list[dict], render: Callable[[list[dict]], str]) -> str:
    """A table's text with ``new`` rows added below the rows it has, none of which is touched; a table not there yet
    starts with its header."""
    old = path.read_text(encoding="utf-8-sig") if path.exists() else render([])
    return old.rstrip("\n") + "\n" + render(new).split("\n", 1)[1]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.secondlevel", description=__doc__.split("\n\n")[0])
    ap.add_argument("--status", action="store_true", help="the table, per country")
    ap.add_argument("--measure", metavar="ISO3", help="a country's rows: each unit coded by two routes that agree, "
                                                      "and joined to its first-level card on geometry")
    ap.add_argument("--category", help="with --measure: the tier's category, the term its law gives the units")
    ap.add_argument("--column", help="with --measure, a route to the codes: the drawing dataset's own code column "
                                     "(GADM's CC_2)")
    ap.add_argument("--reference", action="append", default=[], metavar="NAME",
                    help=f"with --measure, a route to the codes: a dataset joined on geometry "
                         f"({', '.join([*REFERENCES, COUNTY_ITEMS])}), GeoNames' admin-2 codes joined "
                         f"by their points ({ADMIN2_POINTS}) or through their Wikidata items ({POINT_ITEMS}), or the "
                         f"provisional codes that name a unit ({RULED_UNITS}); twice for two")
    ap.add_argument("--pull-items", metavar="ISO3", help="ask Wikidata for a country's items like one unit, with their "
                                                         "codes and GeoNames ids, and store the answer")
    ap.add_argument("--like", metavar="ITEM", help="with --pull-items: one unit of the tier")
    ap.add_argument("--in", dest="country_item", metavar="ITEM", help="with --pull-items: the country's item")
    ap.add_argument("--apply", action="store_true", help="with --measure: add the rows (never touching one there)")
    args = ap.parse_args(argv)
    if args.pull_items:
        import datetime

        if not args.like or not args.country_item:
            ap.error("--pull-items needs --like and --in")
        path = pull_items(args.pull_items.upper(), args.like, args.country_item,
                          datetime.date.today().isoformat())
        print(f"stored {path}")
        return 0
    if args.measure:
        if not args.category:
            ap.error("--measure needs --category")
        try:
            routes = [*([column_route(args.column)] if args.column else []),
                      *(reference_route(name) for name in args.reference)]
            check_routes(routes)
        except ValueError as error:
            ap.error(str(error))
        from .boundaries import BoundaryStore
        from .config import RunConfig

        store = BoundaryStore.from_config(RunConfig.load(Path("config.toml")))
        iso3 = args.measure.upper()
        path, gaps_path = table_path(), gaps_table_path()
        listed = load_gaps(gaps_path) if gaps_path.exists() else {}
        rows, gap_rows, left_out = measure_tier(store, iso3, args.category, routes, listed)
        for r in rows:
            print("\t".join(r[c] for c in [*COLUMNS, "#why"]))
        for line in left_out:
            print(f"  left out: {line}")
        for r in gap_rows:
            print("  gap: " + "\t".join(r[c] for c in [*GAP_COLUMNS, "#why"]))
        existing = load(path) if path.exists() else {}
        new = [r for r in rows if r["code"] not in existing]
        new_gaps = [r for r in gap_rows if r["card"] not in listed]
        # The rows of the gaps' table this measurement does not give: a person's, which stand as they are.
        kept = sorted(g.card for g in listed.values()
                      if g.country == iso3 and g.card not in {r["card"] for r in gap_rows})
        dry = "" if args.apply else " (dry run; --apply to write)"
        print(f"{len(new)} new row(s), {len(rows) - len(new)} already in {TABLE}{dry}")
        print(f"{len(new_gaps)} new gap row(s), {len(gap_rows) - len(new_gaps)} already in {GAPS_TABLE}{dry}")
        if kept:
            print(f"{len(kept)} gap row(s) of {GAPS_TABLE} the measurement does not give, left as they are: "
                  f"{', '.join(kept)}")
        if args.apply and (new or new_gaps):
            from . import safewrite

            # Both tables checked before either is written, the gaps against the units as they will stand.
            text = _added(path, new, render_rows)
            tier = parse(text, str(path))
            gaps_text = _added(gaps_path, new_gaps, render_gap_rows)
            parse_gaps(gaps_text, str(gaps_path), tier)
            if new:
                safewrite.write_text(path, text, encoding="utf-8")
            if new_gaps:
                safewrite.write_text(gaps_path, gaps_text, encoding="utf-8")
        return 0
    found = units()
    by_country: dict[str, list[Unit]] = {}
    for u in found.values():
        by_country.setdefault(u.country, []).append(u)
    for iso3, us in sorted(by_country.items()):
        cards = [g.card for g in gaps_of(iso3)]
        print(f"{iso3}: {len(us)} card(s), {us[0].dataset} level {us[0].level}, "
              f"under {', '.join(sorted({u.parent for u in us}))}"
              + (f"; a gap that is a first-level card: {', '.join(cards)}" if cards else ""))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
