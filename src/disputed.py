"""Disputed areas on the map cards: who holds each, who claims it, and the border lines.

The policy, ruled 2026-10-08 by Jens Nordmark (@nordmarj): **fill
follows the ground; border lines follow international recognition.** A disputed area is drawn on
every claimant's card by who holds it - the holder's fill hatched, an outline-hatch over grey on the
other claimants' cards, a neutral style where no claimant holds it - and every card draws the most
internationally recognised border lines on top of the fills, the line on the ground dashed where no
border is recognised. This module owns the data side; `wif_map.render` owns how it looks.

Three tables beside the notes file, all hand-kept and committed:

    assets/notes/disputed_areas.tsv   one row per Natural Earth disputed feature (`BRK_A3`): who holds
                                      it, who claims it, the case, the live check's date and source
    assets/notes/disputed_units.tsv   the few subdivision cards that are their country's own unit for
                                      an area (Quneitra for the Golan): only these subdivision cards
                                      draw an overlay
    assets/notes/disputed_cards.tsv   **the cards that draw anything at all**, written by
                                      `python -m src.disputed --cards --apply` from every card's
                                      canvases: the list decides, never a threshold at run time

**Joined on codes only.** `held_by` and `claimed_by` hold card codes (an alpha-3, or a minted or
subdivision code); a feature is read from Natural Earth's layer by its `BRK_A3`, which must name
exactly one polygon. **Who holds an area comes from the live check's research, never from Natural
Earth's `NOTE_BRK`** (ruled 2026-10-08 by Jens Nordmark (@nordmarj)): Natural Earth's note is a lead, not a
finding.

**An area Natural Earth's layer lacks is an Overture part** (`O`-keys, `boundaries.OVERTURE_DISPUTED_PARTS`;
accepted 2026-10-22 by Jens Nordmark (@nordmarj)): the one polygon part of a pinned-release region, named by its
ISO 3166-2 code, that covers every guard point of the entry - **selected by code and geometry, never by name**,
and never the region's largest part. The exclaves of Armenia and Azerbaijan, which the World Bank draws as
their recognised border (Qazax's two and Karki held by Armenia, Artsvashen by Azerbaijan; the Qazax pair ruled
claimed-not-held 2026-10-22 by Jens Nordmark (@nordmarj)). **An `O`-area adds no line zone**
(`PART_KEYS_DRAW_NO_LINES`): its outline is the recognised border itself - the World Bank's own exclave
polygons, within 0.2 km2 of each part - so it changes no line (measured 2026-10-22: `lines_digest` identical
with and without the four rows), and it stays out of every other card's key.

**An area that is a whole card of ours is keyed on the card's code** (`K`-keys, `boundaries.CARD_DISPUTED_AREAS`;
ruled 2026-10-22 by Jens Nordmark (@nordmarj)): Donetsk, Luhansk, Zaporizhzhia and Kherson oblasts, **Russia's claim
not yet under its control**, each the Ukrainian oblast card's own drawn ground. Like Ceuta and Navassa they are
`whole-card` rows held by the Ukrainian card: drawn as claimed on Russia's card, never on Ukraine's or the oblast's.
Natural Earth's pre-2022 DPR and LPR polygons (C02, C03) stay `not-drawn`, superseded. **A `K`-area adds no line
zone either** (`PART_KEYS_DRAW_NO_LINES`): its outer edge is the Russia-Ukraine border the World Bank recognises,
which every fill already draws (measured 2026-10-22: `lines_digest` identical with the four areas in the zone and
without).

**Only a listed card changes** (`disputed_cards.tsv`), and only a listed card's cache key carries
the change (`datastamp.disputed_component`): a card the list leaves out renders byte-identically.

    uv run python -m src.disputed --lines              # the line changes, measured: km by class
    uv run python -m src.disputed --cards [--apply]    # which cards draw anything (records canvases, ~20 min)
    uv run python -m src.disputed --units [--apply]    # claimants' subdivisions that are claiming units, by geometry
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from shapely import get_parts, line_merge, make_valid, union_all
from shapely.geometry import GeometryCollection, MultiLineString
from shapely.geometry.base import BaseGeometry
from . import datasets

AREAS_FILE = "disputed_areas.tsv"
AREAS_COLUMNS = ("key", "name", "held_by", "claimed_by", "case", "checked", "source")
UNITS_FILE = "disputed_units.tsv"
UNITS_COLUMNS = ("key", "card")
# The claimant a unit acts for, where it is not the unit's own country (ruled 2026-11-20 by Jens Nordmark
# (@nordmarj)): Western Sahara's GADM provinces ESH.2_1 and ESH.4_1 act for Morocco on the ground east of the Berm
# (B28), as MA-11 and MA-12 do - their country, the territory ESH, neither holds nor claims it, so without the
# column `card_rows` would reach them through no row. Empty is the unit's own country. An optional column.
UNITS_ACTS_FOR = "acts_for"
CARDS_FILE = "disputed_cards.tsv"
CARDS_COLUMNS = ("code", "overlays", "lines", "measured")

# The cases a row may take. Only the first three are drawn.
HELD, NEUTRAL, WHOLE_CARD = "held", "neutral", "whole-card"
CASES = (HELD, NEUTRAL, "none", "settled", WHOLE_CARD, "not-drawn")
DRAWN_CASES = frozenset({HELD, NEUTRAL, WHOLE_CARD})

# How an overlay is drawn on a card - `render.py` styles each.
STYLE_HELD, STYLE_CLAIMED, STYLE_NEUTRAL = "held", "claimed", "neutral"
# A claimant-subdivision card's own ground (`boundaries.CLAIMANT_UNITS`), drawn as `held`
# or `claimed` is, but never left out for size and never a reason to widen the detail panel: it is the
# card's own region, already its subject.
STYLE_OWN_HELD, STYLE_OWN_CLAIMED = "own-held", "own-claimed"
OWN_STYLES = {STYLE_OWN_HELD: STYLE_HELD, STYLE_OWN_CLAIMED: STYLE_CLAIMED}


def own_style(ground: str) -> str:
    """The overlay style of a claimant card's own ground: `held` -> `own-held`, `claimed` -> `own-claimed`."""
    for own, style in OWN_STYLES.items():
        if style == ground:
            return own
    raise ValueError(f"a claimant card's ground is held or claimed, not {ground!r}")

# Bump when what an overlay or a line change covers changes (`datastamp.disputed_component`), as
# `render.OVERLAY_ALGORITHM_VERSION` is bumped when how they are drawn changes.
# 2: a subdivision card's claim is clipped to its own outline (`overlays_for`'s ``clip_claims``).
# 3: ... also where the unit lies mostly in the area, though it holds little of it (Sevastopol in Crimea).
DISPUTED_ALGORITHM_VERSION = 3

# A subdivision card's claim is clipped to its own outline where that outline holds at least this share
# of the area, or the overlap is at least `UNIT_MIN_UNIT_SHARE` of the unit (`overlays_for`); below both the dataset draws the claim outside the unit, and the whole area
# is the claim.
CLAIM_CLIP_MIN_SHARE = 0.05

# **A recognised state's subdivision that covers ground its state claims and does not hold is a claiming
# unit of that area** (approved 2026-10-08 by Jens Nordmark (@nordmarj): "a recognised
# state's own subdivision follows the ground too"): its held part keeps its fill, the rest takes the
# claimed (or neutral) style. Found by geometry (`python -m src.disputed --units`) and written into
# `disputed_units.tsv`, the list deciding: a claimant's subdivision whose drawn ground holds at least
# `UNIT_MIN_AREA_SHARE` of the area, or whose own ground is at least `UNIT_MIN_UNIT_SHARE` the area, and
# at least `UNIT_MIN_KM2` - so a border digitised a few hundred metres apart is no claim.
UNIT_MIN_AREA_SHARE = 0.10
UNIT_MIN_UNIT_SHARE = 0.25
UNIT_MIN_KM2 = 1.0

# --- the border lines ------------------------------------------------------------------------------
#
# **Compared only near a drawn dispute.** Natural Earth's borders and the World Bank's are different
# digitisations, kilometres apart in places (Niger-Chad, Kazakhstan-Uzbekistan, the Orange River),
# and drawing the World Bank's line wherever they differ would change hundreds of cards for no change
# in recognition. So the lines are compared within `LINE_ZONE_KM` of a drawn row's feature, where the
# difference is one of recognition; everywhere else the line already drawn is taken as the recognised
# one: where the recognised line equals the line already drawn, nothing changes.
LINE_ZONE_KM = 60.0
# Two lines within this distance are the same line, differently digitised.
LINE_SAME_KM = 10.0
# A line change shorter than this, in one piece, is digitisation noise and is dropped.
LINE_MIN_KM = 10.0
KM_PER_DEG = 111.32

# The classes a line change takes.
LINE_SOLID = "solid"        # a recognised border no fill edge draws: drawn solid, on top
LINE_DASHED = "dashed"      # a line where no border is recognised, no fill edge draws it: dashed
LINE_RESTYLE = "restyle"    # a fill edge that is no recognised border: its stroke replaced by dashes

# The World Bank's codes that are not ours (`worldbank.CODE_ALIASES`, inverted).
WB_TO_CARD = {"XKX": "KOS"}


class DisputedTableError(ValueError):
    """A table that cannot be read as written; every problem at once."""


def table_path(cfg, name: str) -> Path:
    """A table beside the run's master file of note text (`assets/notes/`)."""
    notes = getattr(cfg, "notes_file", None)
    return (Path(notes).parent if notes else datasets.resolve("assets/notes")) / name


def codes(cell: str) -> tuple[str, ...]:
    """A `held_by` or `claimed_by` cell as card codes; `-` and empty are none."""
    cell = (cell or "").strip()
    if cell in ("", "-"):
        return ()
    return tuple(c.strip() for c in cell.split(",") if c.strip())


CODE_RE = re.compile(r"^[A-Z]{3}$|^[A-Z]{2}-[A-Z0-9]{1,4}$|^[A-Z]{3}\.\d+_\d+$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$|^-$")
KEY_RE = re.compile(r"^[BC]\d\d$|^[OK]\d\d$")
# Natural Earth's own keys (`BRK_A3`); an `O`-key is an Overture part (`boundaries.OVERTURE_DISPUTED_PARTS`), a
# `K`-key a whole card's ground (`boundaries.CARD_DISPUTED_AREAS`).
NE_KEY_RE = re.compile(r"^[BC]\d\d$")
PART_KEY_RE = re.compile(r"^O\d\d$")
CARD_KEY_RE = re.compile(r"^K\d\d$")
# Whether an Overture part's or a card's area widens the line comparison (`compute_lines`): no - see the module
# docstring.
PART_KEYS_DRAW_NO_LINES = True


def is_ne_key(key: str) -> bool:
    """Whether a key names a feature of Natural Earth's disputed layer, rather than an Overture part or a card."""
    return bool(NE_KEY_RE.match(key))


def is_part_key(key: str) -> bool:
    """Whether a key names an Overture part (`boundaries.OVERTURE_DISPUTED_PARTS`)."""
    return bool(PART_KEY_RE.match(key))


def is_card_key(key: str) -> bool:
    """Whether a key names a whole card's ground (`boundaries.CARD_DISPUTED_AREAS`)."""
    return bool(CARD_KEY_RE.match(key))


def _read(path: Path, columns: tuple[str, ...]) -> list[tuple[int, dict[str, str]]]:
    text = Path(path).read_text(encoding="utf-8-sig")
    reader = csv.DictReader(text.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE)
    missing = [c for c in columns if c not in (reader.fieldnames or [])]
    if missing:
        raise DisputedTableError(f"{path}: missing column(s) {', '.join(missing)}")
    return [(line, {k: (v or "").strip() for k, v in row.items() if k is not None})
            for line, row in enumerate(reader, start=2)]


def load_areas(path: Path) -> dict[str, dict[str, str]]:
    """`disputed_areas.tsv`: key -> row. An absent file is no rows; a present one is read strictly."""
    path = Path(path)
    if not path.exists():
        return {}
    rows: dict[str, dict[str, str]] = {}
    problems: list[str] = []
    for line, row in _read(path, AREAS_COLUMNS):
        key = row["key"]
        if not KEY_RE.match(key):
            problems.append(f"line {line}: {key!r} is not a Natural Earth BRK_A3 or an Overture part's O-key")
            continue
        if key in rows:
            problems.append(f"line {line}: {key} is listed twice")
            continue
        if row["case"] not in CASES:
            problems.append(f"line {line}: {key} case {row['case']!r} is not one of {', '.join(CASES)}")
        for column in ("held_by", "claimed_by"):
            for code in codes(row[column]):
                if not CODE_RE.match(code):
                    problems.append(f"line {line}: {key} {column} {code!r} is not a card code")
        if not DATE_RE.match(row["checked"]):
            problems.append(f"line {line}: {key} checked {row['checked']!r} is not a date or -")
        if row["case"] in DRAWN_CASES:
            if not codes(row["claimed_by"]):
                problems.append(f"line {line}: {key} is drawn ({row['case']}) but names no claimant")
            if row["case"] in (HELD, WHOLE_CARD) and len(codes(row["held_by"])) < 1:
                problems.append(f"line {line}: {key} is {row['case']} but names no holder")
            if row["case"] == NEUTRAL and codes(row["held_by"]):
                problems.append(f"line {line}: {key} is neutral, held by no claimant, but names a holder")
            if set(codes(row["held_by"])) & set(codes(row["claimed_by"])):
                problems.append(f"line {line}: {key} names a card as both holder and claimant")
        rows[key] = row
    if problems:
        raise DisputedTableError(f"{path}: " + "; ".join(problems))
    return rows


class UnitTable(dict):
    """`load_units`' result: subdivision card -> the area keys it draws, a plain mapping, with ``acting``:
    ``(card, key) -> the claimant the unit acts for`` where a row names one (`UNITS_ACTS_FOR`)."""

    def __init__(self, *args, acting: dict | None = None, **kw):
        super().__init__(*args, **kw)
        self.acting: dict[tuple[str, str], str] = dict(acting or {})

    def __reduce__(self):
        return (self.__class__, (dict(self),), {"acting": self.acting})


def acting_for(units, card: str, key: str, country: str) -> str:
    """The code a subdivision card acts for on area ``key``: the claimant its `disputed_units.tsv` row names
    (`UNITS_ACTS_FOR`), else its own country."""
    return (getattr(units, "acting", None) or {}).get((card, key), country)


def load_units(path: Path, areas: dict[str, dict[str, str]] | None = None) -> dict[str, tuple[str, ...]]:
    """`disputed_units.tsv`: subdivision card -> the area keys it draws (a `UnitTable`, which also holds the
    claimant a row says the unit acts for, `UNITS_ACTS_FOR`). Absent is none."""
    path = Path(path)
    if not path.exists():
        return UnitTable()
    out: dict[str, list[str]] = {}
    acting: dict[tuple[str, str], str] = {}
    problems: list[str] = []
    for line, row in _read(path, UNITS_COLUMNS):
        key, card = row["key"], row["card"]
        claimant = row.get(UNITS_ACTS_FOR, "")
        if claimant:
            if not re.fullmatch(r"[A-Z]{3}", claimant):
                problems.append(f"line {line}: {card} {key} acts for {claimant!r}, not a country card code")
            elif areas is not None and key in areas and claimant not in (
                    set(codes(areas[key]["held_by"])) | set(codes(areas[key]["claimed_by"]))):
                problems.append(f"line {line}: {card} {key} acts for {claimant}, which neither holds nor claims it")
            acting[(card, key)] = claimant
        if not KEY_RE.match(key):
            problems.append(f"line {line}: {key!r} is not a Natural Earth BRK_A3 or an Overture part's O-key")
        if not CODE_RE.match(card) or re.fullmatch(r"[A-Z]{3}", card):
            problems.append(f"line {line}: {card!r} is not a subdivision card code")
        if areas is not None and key not in areas:
            problems.append(f"line {line}: {key} has no row in {AREAS_FILE}")
        if key in out.get(card, []):
            problems.append(f"line {line}: {card} {key} is listed twice")
        if not row.get("#note"):
            problems.append(f"line {line}: {card} {key} has no #note")
        out.setdefault(card, []).append(key)
    if problems:
        raise DisputedTableError(f"{path}: " + "; ".join(problems))
    return UnitTable({card: tuple(keys) for card, keys in out.items()}, acting=acting)


def load_cards(path: Path) -> dict[str, dict[str, str]]:
    """`disputed_cards.tsv`: code -> row, the cards that draw an overlay or a line change. Absent
    is none - every card drawn as before the table existed."""
    path = Path(path)
    if not path.exists():
        return {}
    out: dict[str, dict[str, str]] = {}
    problems: list[str] = []
    for line, row in _read(path, CARDS_COLUMNS):
        code = row["code"]
        if not code:
            problems.append(f"line {line}: no code")
        elif code in out:
            problems.append(f"line {line}: {code} is listed twice")
        elif not (row["overlays"] or row["lines"]):
            problems.append(f"line {line}: {code} draws neither an overlay nor a line")
        else:
            out[code] = row
    if problems:
        raise DisputedTableError(f"{path}: " + "; ".join(problems))
    return out


def card_rows(areas: dict[str, dict[str, str]], units: dict[str, tuple[str, ...]], card: str,
              country: str, is_country: bool) -> list[tuple[str, str]]:
    """``[(key, style)]`` - the areas a card draws and how, from the tables alone.

    A country card draws every drawn row naming it: `held` where it holds the area, `claimed` where it
    claims it, `neutral` where the row is neutral. A row is never drawn on its holder's card when the
    row is a whole-card claim (ruled 2026-10-08 by Jens Nordmark (@nordmarj): a card claimed in its entirety
    by another is never hatched on its own card). **A subdivision card draws only the rows
    `disputed_units.tsv` gives it**, in its country's role - Quneitra the Golan, Syria's other governorates
    nothing (ruled 2026-10-08 by Jens Nordmark (@nordmarj)) - or in the role of the claimant its row names it acting for (`UNITS_ACTS_FOR`, ruled
    2026-11-20 by Jens Nordmark (@nordmarj): Western Sahara's provinces for Morocco).
    """
    out: list[tuple[str, str]] = []
    keys = sorted(areas) if is_country else sorted(units.get(card, ()))
    for key in keys:
        who = card if is_country else acting_for(units, card, key, country)
        row = areas.get(key)
        if row is None or row["case"] not in DRAWN_CASES:
            continue
        held, claimed = codes(row["held_by"]), codes(row["claimed_by"])
        if is_country and row["case"] == WHOLE_CARD and card in held:
            continue
        if not is_country and card in held:
            continue
        if who in held:
            out.append((key, STYLE_HELD))
        elif who in claimed:
            out.append((key, STYLE_NEUTRAL if row["case"] == NEUTRAL else STYLE_CLAIMED))
    return out


class Overlay(NamedTuple):
    """One area on one card, in lon/lat: `held` is clipped to the card, `claimed` and `neutral` are
    the whole area (the renderer paints the card's own fill out from under them). A tuple, so the
    renderer takes ``(key, style, geometry)`` without knowing this module."""

    key: str
    style: str
    geometry: BaseGeometry


def overlays_for(features: dict[str, BaseGeometry], rows: list[tuple[str, str]],
                 card_geometry: BaseGeometry, clip_claims: bool = False) -> list[Overlay]:
    """The overlays a card draws, from its rows (`card_rows`) and the features by `BRK_A3`.

    ``clip_claims`` is for a subdivision card (approved 2026-10-08 by Jens Nordmark
    (@nordmarj)): **a claiming unit's hatch is clipped to its own part of the claim** - the area as far
    as the unit's own outline, as its dataset draws it, reaches into it (Morocco's `MA-11` its share of
    the ground east of the wall, not `MA-12`'s; Sevastopol its 3% of Crimea, being itself wholly in it).
    Where the unit's outline holds less than `CLAIM_CLIP_MIN_SHARE` of the area, and the overlap is less than
    `UNIT_MIN_UNIT_SHARE` of the unit itself - its dataset draws the claim outside it, as Argentina's Tierra
    del Fuego and the Falklands - the whole area is the claim, as on a country card."""
    out: list[Overlay] = []
    card = make_valid(card_geometry)
    for key, style in rows:
        area = features.get(key)
        if area is None or area.is_empty:
            continue
        geometry = make_valid(area.intersection(card)) if style == STYLE_HELD else area
        if clip_claims and style != STYLE_HELD and area.area > 0:
            own = _polygonal(make_valid(area.intersection(card)))
            if own is not None and (own.area >= CLAIM_CLIP_MIN_SHARE * area.area
                                    or own.area >= UNIT_MIN_UNIT_SHARE * card.area):
                geometry = own
        geometry = _polygonal(geometry)
        if geometry is not None:
            out.append(Overlay(key, style, geometry))
    return out


def _polygonal(geometry: BaseGeometry) -> BaseGeometry | None:
    polys = [p for p in get_parts(geometry) if p.geom_type in ("Polygon", "MultiPolygon") and not p.is_empty]
    if not polys:
        return None
    return polys[0] if len(polys) == 1 else union_all(polys)


def read_features(path: Path) -> dict[str, BaseGeometry]:
    """Natural Earth's disputed areas by `BRK_A3`, each made valid. **Raises** where a key names more
    than one polygon - the key is the join, and a duplicate would make it a guess."""
    import geopandas as gpd

    frame = gpd.read_file(path, engine="pyogrio")
    keys = frame["BRK_A3"].astype(str).str.strip()
    dupes = sorted(set(keys[keys.duplicated()]))
    if dupes:
        raise LookupError(f"{path}: BRK_A3 names more than one polygon: {', '.join(dupes)}")
    return {k: make_valid(g) for k, g in zip(keys, frame.geometry)}


# --- the border lines ----------------------------------------------------------------------------


@dataclass(frozen=True)
class BorderLines:
    """The line changes, in lon/lat, one geometry per class (`LINE_SOLID`, `LINE_DASHED`, `LINE_RESTYLE`),
    possibly empty."""

    solid: BaseGeometry
    dashed: BaseGeometry
    restyle: BaseGeometry

    def by_class(self) -> dict[str, BaseGeometry]:
        return {LINE_SOLID: self.solid, LINE_DASHED: self.dashed, LINE_RESTYLE: self.restyle}

    @property
    def is_empty(self) -> bool:
        return all(g.is_empty for g in (self.solid, self.dashed, self.restyle))


EMPTY_LINES = BorderLines(GeometryCollection(), GeometryCollection(), GeometryCollection())


def _deg(km: float) -> float:
    return km / KM_PER_DEG


def _lines(geometry: BaseGeometry) -> BaseGeometry:
    """The line parts of a geometry, merged, or an empty collection."""
    parts = [p for p in get_parts(geometry) if p.geom_type in ("LineString", "MultiLineString") and not p.is_empty]
    if not parts:
        return GeometryCollection()
    return line_merge(union_all(parts))


def shared_edges(units: list[tuple[str, BaseGeometry]]) -> list[tuple[str, str, BaseGeometry]]:
    """``[(a, b, line)]``: the border each pair of touching polygons shares, a line per pair."""
    import shapely

    geoms = [g for _, g in units]
    tree = shapely.STRtree(geoms)
    left, right = tree.query(geoms, predicate="intersects")
    bounds = [g.boundary for g in geoms]
    out = []
    for i, j in zip(left, right):
        if i >= j:
            continue
        line = _lines(shapely.intersection(bounds[i], bounds[j]))
        if not line.is_empty:
            out.append((units[i][0], units[j][0], line))
    return sorted(out, key=lambda t: (t[0], t[1]))


def _long_pieces(geometry: BaseGeometry, min_km: float) -> BaseGeometry:
    """The pieces of a line at least `min_km` long (measured on the ellipsoid)."""
    from pyproj import Geod

    geod = Geod(ellps="WGS84")
    merged = _lines(geometry)
    kept = [p for p in get_parts(merged) if geod.geometry_length(p) / 1000.0 >= min_km]
    if not kept:
        return GeometryCollection()
    return MultiLineString([list(p.coords) for p in kept]) if len(kept) > 1 else kept[0]


def compute_lines(world: list[tuple[str, BaseGeometry]], wb_units: list[tuple[str, str, bool, BaseGeometry]],
                  features: dict[str, BaseGeometry], areas: dict[str, dict[str, str]],
                  de_facto: set[str] = frozenset(), log=None) -> BorderLines:
    """The line changes near the drawn disputes.

    ``world`` is the fill every card draws, ``(code, polygon)`` (Natural Earth's countries);
    ``wb_units`` the World Bank's admin 0 with its Non-Determined Legal Status Areas,
    ``(unit, card code, is_ndlsa, polygon)``. Within `LINE_ZONE_KM` of a drawn row's feature:

    - **recognised**: a World Bank border between two states, or between an undetermined area and a
      state that neither holds nor claims it (Mauritania and Western Sahara);
    - **undetermined**: a World Bank border of an undetermined area with a state that holds or claims
      it, or between two undetermined areas (the Line of Control);
    - a fill edge within `LINE_SAME_KM` of a recognised line is that line, and nothing changes;
    - ``solid``: a recognised line no fill edge draws (the World Bank's China-Bhutan line, south of
      Natural Earth's across Bhutan's northwest valleys);
    - ``dashed``: an undetermined line no fill edge draws (Western Sahara's line across Morocco's fill),
      and the inner edge of a de facto state's ground (``de_facto``: Transnistria's, Abkhazia's), which
      no fill draws on any other card;
    - ``restyle``: a fill edge that is no recognised line (Perekop, the Line of Control, the Moroccan
      wall, Somaliland's line) - drawn dashed instead of solid.

    Pieces shorter than `LINE_MIN_KM` are dropped.
    """
    say = log or (lambda *a: None)
    drawn = {k: r for k, r in areas.items() if r["case"] in DRAWN_CASES and k in features}
    if not drawn:
        return EMPTY_LINES
    zone = make_valid(union_all([features[k].buffer(_deg(LINE_ZONE_KM)) for k in sorted(drawn)]))
    near = zone.buffer(_deg(LINE_SAME_KM))

    def clip(units):
        out = []
        for code, geom in units:
            piece = _polygonal(make_valid(geom.intersection(near)))
            if piece is not None:
                out.append((code, piece))
        return out

    fills = clip(world)
    fill_edges = shared_edges(fills)
    edges = _lines(union_all([l for _, _, l in fill_edges])) if fill_edges else GeometryCollection()
    say(f"{len(fill_edges)} fill edges near the disputes")

    # Each undetermined area's holders and claimants: the drawn rows whose feature lies mostly in it.
    ndlsa_parties: dict[str, set[str]] = {}
    for unit, _card, is_ndlsa, geom in wb_units:
        if not is_ndlsa or not geom.intersects(zone):
            continue
        parties: set[str] = set()
        # Measured against the area widened by a quarter of `LINE_SAME_KM`: a strip as thin as the
        # Cyprus buffer zone, digitised twice, overlaps itself by less than half.
        widened = geom.buffer(_deg(LINE_SAME_KM) / 4)
        for key, row in drawn.items():
            area = features[key]
            if area.area > 0 and make_valid(area.intersection(widened)).area >= 0.5 * area.area:
                parties |= set(codes(row["held_by"])) | set(codes(row["claimed_by"]))
        ndlsa_parties[unit] = parties
    cards = {unit: card for unit, card, _n, _g in wb_units}
    is_nd = {unit: n for unit, _c, n, _g in wb_units}
    wb_edges = shared_edges(clip([(unit, geom) for unit, _c, _n, geom in wb_units]))
    recognised, undetermined = [], []
    for a, b, line in wb_edges:
        if is_nd[a] and is_nd[b]:
            undetermined.append(line)
        elif is_nd[a] or is_nd[b]:
            nd, other = (a, b) if is_nd[a] else (b, a)
            (undetermined if cards[other] in ndlsa_parties.get(nd, set()) else recognised).append(line)
        elif cards[a] != cards[b]:
            recognised.append(line)
    recognised = _lines(union_all(recognised)) if recognised else GeometryCollection()
    undetermined = _lines(union_all(undetermined)) if undetermined else GeometryCollection()
    say(f"{len(wb_edges)} World Bank edges near the disputes")

    same = _deg(LINE_SAME_KM)
    edges_near = edges.buffer(same) if not edges.is_empty else GeometryCollection()
    recognised_near = recognised.buffer(same) if not recognised.is_empty else GeometryCollection()

    def less(line, mask):
        return line if mask.is_empty or line.is_empty else line.difference(mask)

    solid = less(recognised, edges_near).intersection(zone)
    dashed = less(undetermined, edges_near).intersection(zone)
    restyle = less(edges, recognised_near).intersection(zone)
    # A new line running along a drawn area's own outline is drawn on that outline: the World Bank's
    # Jammu and Kashmir and Natural Earth's are two digitisings of one line, and the dashes would
    # otherwise run a few pixels beside the hatch's edge, a second line where there is one.
    outlines = _lines(union_all([features[k].boundary for k in sorted(drawn)]))

    def snapped(line):
        if line.is_empty or outlines.is_empty:
            return line
        on_outline = outlines.intersection(line.buffer(same))
        return union_all([_lines(on_outline), less(line, outlines.buffer(same))])

    solid, dashed = snapped(solid), snapped(dashed)
    # A de facto state's ground is in no fill but its own card's: its inner edge is a line on the
    # ground no card draws. The edge along the coast or a border of the state it lies in is not.
    inner = []
    for key, row in sorted(drawn.items()):
        if not set(codes(row["held_by"])) & set(de_facto):
            continue
        outline = features[key].boundary
        on_fill = [g for code, g in fills if g.intersects(features[key])]
        rims = union_all([g.boundary for g in on_fill]) if on_fill else GeometryCollection()
        inner.append(less(outline, rims.buffer(same) if not rims.is_empty else rims))
    if inner:
        dashed = union_all([dashed, *inner])
    out = BorderLines(
        solid=_long_pieces(solid, LINE_MIN_KM),
        dashed=_long_pieces(dashed, LINE_MIN_KM),
        restyle=_long_pieces(restyle, LINE_MIN_KM),
    )
    return out


def read_wb_units(path: Path) -> list[tuple[str, str, bool, BaseGeometry]]:
    """The World Bank's admin 0 and undetermined areas: ``(unit, card code, is_ndlsa, polygon)``."""
    from . import worldbank

    frame = worldbank.read_admin0_all_file(path)
    out = []
    for unit, iso3, status, geom in zip(frame["unit"], frame["iso3"], frame["status"], frame.geometry):
        if geom is None or geom.is_empty:
            continue
        nd = status == worldbank.NDLSA_STATUS
        out.append((unit, WB_TO_CARD.get(iso3, iso3), nd, make_valid(geom)))
    return out


def lines_digest(lines: BorderLines) -> str:
    """The line changes as a short digest: what a measurement records beside them."""
    import hashlib

    import shapely

    digest = hashlib.sha256()
    for name, geom in sorted(lines.by_class().items()):
        digest.update(name.encode())
        digest.update(shapely.to_wkb(shapely.normalize(geom), output_dimension=2) if not geom.is_empty else b"")
    return digest.hexdigest()[:16]


# --- the command ---------------------------------------------------------------------------------


def _log(t0: float, *parts) -> None:
    print(f"[{time.time() - t0:7.1f}s]", *parts, flush=True)


def _config():
    from .config import RunConfig

    from dataclasses import replace

    cfg = RunConfig.load(Path("config.toml"))
    return replace(cfg, eez_path=datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip"))


def lines_report(store, t0: float) -> BorderLines:
    from pyproj import Geod

    geod = Geod(ellps="WGS84")
    lines = store.disputed_lines()
    for name, geom in lines.by_class().items():
        km = sum(geod.geometry_length(p) for p in get_parts(geom)) / 1000 if not geom.is_empty else 0.0
        _log(t0, f"{name}: {len(get_parts(geom)) if not geom.is_empty else 0} pieces, {km:,.0f} km")
    return lines


def measure_cards(store, cfg, record: dict, t0: float) -> dict[str, dict[str, str]]:
    """Which cards draw anything, from each card's recorded canvases: ``code -> row``."""
    from wif_map import render
    from . import mapparts
    from .codes import Level, RegionCode

    lines = store.disputed_lines()
    out: dict[str, dict[str, str]] = {}
    whole = mapparts.country_stems()
    for code_value, canvases in sorted(record.items()):
        if code_value in whole:
            # A whole country's second-level tap map draws the lines, and no card's own areas.
            main = canvases["main"]
            shown = [f"{name} {length:.0f} px (main)" for name, length, _g in render.lines_on_canvas(
                lines.by_class(), main["crs"], tuple(main["extent"]), main["mpp"], cfg.spec)]
            if shown:
                out[code_value] = {"code": code_value, "overlays": "", "lines": "; ".join(shown),
                                   "measured": time.strftime("%Y-%m-%d")}
            continue
        level = 0 if re.fullmatch(r"[A-Z]{3}", code_value) else 1
        country = code_value if level == 0 else store_country(store, code_value)
        code = RegionCode(value=code_value, level=Level(level), country=country)
        overlays = store.disputed_overlays(code)
        main = canvases.get("main")
        detail = canvases.get("detail")
        if detail and overlays:
            detail = widened_detail(store, cfg, code, overlays, main, detail) or detail
        shown_overlays, shown_lines = [], []
        for role, canvas in (("main", main), ("detail", detail)):
            if not canvas:
                continue
            for ov in render.overlays_on_canvas(overlays, canvas["crs"], tuple(canvas["extent"]),
                                                canvas["mpp"], cfg.spec):
                if "/" in ov[1] and not paints_own_land(store, cfg, code, canvas, ov[2]):
                    continue
                shown_overlays.append(f"{ov[0]} {ov[1]} ({role})")
            for name, length, _g in render.lines_on_canvas(lines.by_class(), canvas["crs"],
                                                           tuple(canvas["extent"]), canvas["mpp"], cfg.spec):
                shown_lines.append(f"{name} {length:.0f} px ({role})")
        if shown_overlays or shown_lines:
            out[code_value] = {"code": code_value, "overlays": "; ".join(shown_overlays),
                               "lines": "; ".join(shown_lines), "measured": time.strftime("%Y-%m-%d")}
    _log(t0, f"{len(out)} of {len(record)} cards draw something")
    return out


def paints_own_land(store, cfg, code, canvas: dict, projected) -> bool:
    """Whether an area under the floor (`render.PAINT_ONLY`, `BARE_ONLY`) draws anything on this card: it is painted
    out of the card's own land only (`render._draw_overlays`), so an area meeting none of it draws nothing and lists no
    card (measured 2026-11-20: JPN's B39 painted 0.0 px2). The card's land as its dataset draws
    it, before the canvas punches its lakes, so a card is listed wherever the drawing might paint."""
    import geopandas as gpd
    from shapely.geometry import box

    from wif_map import render

    memo = store.__dict__.setdefault("_own_land_projected", {})
    key = (code.value, canvas["crs"], tuple(canvas["extent"]))
    if key not in memo:
        land = store.drawn_geometry(code, store.record(code).geometry)
        own = render.project_healed(gpd.GeoSeries([land], crs=render.WGS84), canvas["crs"], cfg.spec).iloc[0]
        memo[key] = render._areal(render.make_valid(own.intersection(box(*canvas["extent"]))))
    own = memo[key]
    if own.is_empty:
        return False
    return render._areal(render.make_valid(projected.intersection(own))).area > 0.0


def store_country(store, code_value: str) -> str:
    """The alpha-3 a subdivision code belongs to."""
    if "." in code_value:
        return code_value.split(".")[0]
    alpha2 = code_value.split("-")[0]
    return store.alpha2_to_alpha3().get(alpha2, alpha2)


def widened_detail(store, cfg, code, overlays, main, detail) -> dict | None:
    """The detail panel's canvas as the render frames it once the claims may widen it."""
    from wif_map import render

    from .boundaries import PANEL_ZOOM_FRAME_POINT, parse_frame_point

    geometry = store.drawn_geometry(code, store.record(code).geometry)
    width_px = (main["extent"][2] - main["extent"][0]) / main["mpp"]
    panel_px = (detail["extent"][2] - detail["extent"][0]) / detail["mpp"]
    # A card `panel_zoom.tsv` lists frames its panel on the row's floor and point, as the render does.
    row = store.panel_zoom_for(code) if hasattr(store, "panel_zoom_for") else None
    zoom: dict = {}
    if row is not None:
        zoom["floor_m"] = float(row["floor_km"]) * 1000.0
        point = parse_frame_point(row.get(PANEL_ZOOM_FRAME_POINT, ""))
        if point is not None:
            zoom["frame_point"] = point
    subject = render.choose_detail_subject(geometry, panel_px, cfg.spec, width_px * main["mpp"],
                                           claims=render.panel_claims(overlays), **zoom)
    if subject is None:
        return None
    _s, crs, extent = subject
    return {"crs": crs, "extent": list(extent), "mpp": (extent[2] - extent[0]) / max(panel_px, 1.0)}


def _claimant_units(store, country: str, area) -> list[tuple[str, object]]:
    """``[(card, its frame)]``: a claimant's subdivision cards whose ground meets ``area`` - its first level's, then
    its second level's where it has one (`secondlevel`, `BoundaryStore.second_level_frame`), each tier measured as its
    own cards draw it - never a claimant-subdivision card."""
    from . import secondlevel
    from .boundaries import CLAIMANT_UNITS

    frames = [store.subdivision_frame(country)]
    if secondlevel.of_country(country):
        frames.append(store.second_level_frame(country))
    return [(code, frame) for frame in frames for code in frame.index[frame.geometry.intersects(area)]
            if str(code) not in CLAIMANT_UNITS]


# What the note of a row `measure_units` writes says, and no other row's does.
BY_GEOMETRY = "so the unit is a claiming unit by geometry"


def measured_ground(store, row: dict, feature):
    """The ground an area's claiming units are measured on: its polygon, except where the area **is** a subdivision card
    (``whole-card``, held by one): then the card's own ground as it is drawn. The area is that card by its row, and the
    dataset the areas are read from can draw it coarser than the card's: Natural Earth's Ceuta is 42.7 km2 against the
    card's 19.6, and its surplus lies on the land and the sea of the Moroccan units beside it, which hold none of Ceuta."""
    from .codes import Level, RegionCode

    held_by = row["held_by"]
    if row["case"] != "whole-card" or "-" not in held_by and "." not in held_by:
        return feature
    code = RegionCode(value=held_by, level=Level.ADM1, country=store_country(store, held_by))
    ground = make_valid(store.drawn_geometry(code, store.record(code).geometry))
    return feature if ground.is_empty else ground


def measure_units(store) -> list[tuple[str, str, str]]:
    """``[(key, card, #note)]``: every claimant's subdivision that is a claiming unit of a drawn area by
    the rule beside `UNIT_MIN_AREA_SHARE` - its drawn ground overlapping the area its state claims and does
    not hold (`measured_ground`: an area that is a card is measured on the card's ground). Joined on codes: the area's claimants are card codes, their subdivisions their own frames, the
    second level's cards among them (`_claimant_units`): a second-level card is hatched as a claiming unit by the
    same rule as a first-level one. A claimant-subdivision card (`boundaries.CLAIMANT_UNITS`) is never one: it draws
    its own ground."""
    import geopandas as gpd

    from . import secondlevel
    from .codes import Level, RegionCode

    def km2(geometry) -> float:
        return float(gpd.GeoSeries([geometry], crs="EPSG:4326").to_crs("ESRI:54009").area.iloc[0]) / 1e6

    features = store.disputed_features()
    countries = set(store.level0_codes())
    out = []
    for key, row in sorted(store.disputed_areas.items()):
        if row["case"] not in DRAWN_CASES or key not in features:
            continue
        area = measured_ground(store, row, features[key])
        area_km2 = km2(area)
        for country in codes(row["claimed_by"]):
            if country not in countries or country in store.no_subdivisions:
                continue
            for code, frame in _claimant_units(store, country, area):
                unit = RegionCode(value=str(code), level=Level.ADM1, country=country)
                ground = make_valid(store.drawn_geometry(unit, frame.loc[code].geometry))
                overlap = make_valid(ground.intersection(area))
                if overlap.is_empty:
                    continue
                o, u = km2(overlap), km2(ground)
                if o < UNIT_MIN_KM2 or (o < UNIT_MIN_AREA_SHARE * area_km2 and o < UNIT_MIN_UNIT_SHARE * u):
                    continue
                drawer = store.drawn_by(unit)
                if drawer == secondlevel.SOURCE:
                    drawer = f"{secondlevel.units()[str(code)].dataset} (the second level)"
                note = (f"{row['name']}: {drawer} draws {o:,.1f} km2 of it inside the unit "
                        f"({o / area_km2:.0%} of the area, {o / u:.0%} of the unit); {country} claims it and "
                        f"does not hold it, {BY_GEOMETRY} (approved "
                        f"2026-10-08 by Jens Nordmark (@nordmarj)), measured {time.strftime('%Y-%m-%d')}")
                out.append((key, str(code), note))
    return out


def stale_units(text: str, found: set) -> list[tuple[str, str]]:
    """The rows of `disputed_units.tsv` this measurement wrote (`BY_GEOMETRY` in the note) that it no longer finds,
    ``(key, card)``. A row a person or a source put there is never among them."""
    rows = csv.DictReader(text.splitlines(), delimiter="\t")
    return [(r["key"], r["card"]) for r in rows
            if BY_GEOMETRY in (r.get("#note") or "") and (r["key"], r["card"]) not in found]


def drop_units(path: Path, gone: set) -> None:
    """The table less the rows ``gone``, every other line as it stands."""
    from . import safewrite

    lines = Path(path).read_text(encoding="utf-8").splitlines(keepends=True)
    kept = [line for i, line in enumerate(lines) if i == 0 or tuple(line.split("\t")[:2]) not in gone]
    safewrite.write_text(path, "".join(kept))


def write_cards(path: Path, rows: dict[str, dict[str, str]]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write("\t".join(CARDS_COLUMNS) + "\n")
        for code in sorted(rows):
            row = rows[code]
            fh.write("\t".join(row[c].replace("\t", " ") for c in CARDS_COLUMNS) + "\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="disputed", description=__doc__.split("\n")[0])
    ap.add_argument("--lines", action="store_true", help="measure the line changes")
    ap.add_argument("--cards", action="store_true", help="which cards draw anything (dry run unless --apply)")
    ap.add_argument("--units", action="store_true", help="the claimants' subdivisions that are claiming units by geometry, added to disputed_units.tsv (dry run unless --apply)")
    ap.add_argument("--drop", nargs="+", metavar="KEY:CARD", default=[],
                    help="with --units --apply: take these rows out, each measured by geometry and holding no more")
    ap.add_argument("--canvases", type=datasets.resolve, help="a recorded canvases file (code -> main/detail), "
                                                  "instead of recording every card's (~20 min)")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    if not (args.lines or args.cards or args.units):
        ap.error("one of --lines, --cards, --units")
    from . import workers

    t0 = time.time()
    cfg = _config()
    store = workers.store_for(cfg)
    if args.lines:
        lines_report(store, t0)
    if args.units:
        path = table_path(cfg, UNITS_FILE)
        listed = {(key, card) for card, keys in store.disputed_units.items() for key in keys}
        found = measure_units(store)
        new = [(k, c, n) for k, c, n in found if (k, c) not in listed]
        _log(t0, f"{len(found)} claiming units by geometry; {len(new)} not yet in {path}")
        for key, card, note in new:
            print(f"  + {key} {card}: {note}")
        gone = stale_units(Path(path).read_text(encoding="utf-8-sig"), {(k, c) for k, c, _n in found})
        for key, card in gone:
            print(f"  - {key} {card}: no claiming unit by geometry any more; the row stays unless --drop names it")
        named = {tuple(name.split(":", 1)) for name in args.drop}
        if named - set(gone):
            raise SystemExit(f"--drop: not measured by geometry, or it still holds: {sorted(named - set(gone))}")
        if args.apply and named:
            drop_units(path, named)
            _log(t0, f"took {len(named)} rows out of {path}")
        if args.apply and new:
            text = Path(path).read_text(encoding="utf-8")
            header = text.lstrip("﻿").splitlines()[0].split("\t") if text else [*UNITS_COLUMNS, "#note"]
            with open(path, "a", encoding="utf-8", newline="") as fh:
                if text and not text.endswith("\n"):
                    fh.write("\n")
                for key, card, note in new:
                    cells = {"key": key, "card": card, "#note": note}
                    fh.write("\t".join(cells.get(c, "") for c in header) + "\n")
            load_units(path, store.disputed_areas)
            _log(t0, f"wrote {path}")
    if args.cards:
        if args.canvases:
            record = json.loads(args.canvases.read_text(encoding="utf-8"))
            if not any(isinstance(v, dict) and "main" in v for v in record.values()):
                # A render's file record (`build/media/canvases.json`, keyed `<code>-m.svg`) is not this: read as one,
                # no card would match, and written, the table would be emptied.
                raise SystemExit(f"{args.canvases} is not a code -> main/detail record "
                                 "(`lakesurvey --canvases` writes one: reports/lake_canvases.json)")
        else:
            import tempfile

            from . import lakesurvey

            codes_ = lakesurvey.world_codes(store, cfg)
            from . import prepared

            prepared.ensure_for(store, cfg, codes_, jobs=args.jobs)    # the engine's store, where it draws the maps
            with tempfile.TemporaryDirectory() as scratch:
                record, problems = lakesurvey.record_canvases(cfg, codes_, args.jobs, Path(scratch))
            if problems:
                for code, problem in sorted(problems.items()):
                    print(f"  {code}: {problem}")
                return 1
        from . import mapparts

        # A country drawn in parts has its tap card's map too, the whole country, listed under its own name.
        rows = measure_cards(store, cfg, {**record, **mapparts.country_canvases(cfg)}, t0)
        path = table_path(cfg, CARDS_FILE)
        old = load_cards(path)
        added = sorted(set(rows) - set(old))
        gone = sorted(set(old) - set(rows))
        _log(t0, f"{path}: {len(old)} listed now; {len(added)} to add, {len(gone)} to drop")
        for code in added:
            print(f"  + {code}: {rows[code]['overlays'] or '-'} | {rows[code]['lines'] or '-'}")
        for code in gone:
            print(f"  - {code}")
        if args.apply:
            write_cards(path, rows)
            load_cards(path)
            _log(t0, f"wrote {path}")
        else:
            _log(t0, "dry run; --apply writes the table")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
