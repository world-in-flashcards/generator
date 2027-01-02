"""A big country's second-level maps, drawn in parts (ruled 2026-12-26 by Jens Nordmark (@nordmarj)): a second-level
card of a country `second_level_parts.tsv` lists is framed on its part of the country - China's Northeast, its seven
parts whole provinces - where the whole country makes its units specks.

`second_level_parts.tsv`, beside the notes file: one row per first-level card, ``region`` (its code), ``country``,
``part``, the part's own name in lower case, and ``frame``: ``main``, framed as a country is, on the part's largest
landmass and what lies near it (`wif_map.render.primary_frame`), or ``whole``, on all of it, for a part whose units
have land that frame leaves off the map (measured by `--check`: Lampedusa, Mapun and the Turtle Islands). A country is listed whole: every first-level card holding a second-level
unit has a row, and one holding none (Beijing) may have one, whose ground then widens its part. **A row is what
switches the rule on**: a card of an unlisted country is framed on its country, drawn and keyed exactly as before.

**The other-area tier has parts of its own**, `other_area_parts.tsv`: England for its ceremonial counties (ruled
2026-12-29 by Jens Nordmark (@nordmarj): one map of England). The same columns and one more, ``map``, the letters the
part's tap map is named after the country's code (``a``: ``GBR-a``), ``-`` for a part that holds one card and so has
none. These rows and the second level's never meet, so neither tier's parts move a map of the other's or of the first
level's. **They need not cover the country**: a part is whichever first-level cards its rows name.

- **Which part a card is in is read from the ground** (`tier_homes`): the one its land lies in (`INSIDE_SHARE`). A card
  in no part is framed as any other-area card is; one that lies across a part's edge is refused, as is a part with no
  card.
- **A row may name an other-area card itself**: the card alone is then its part, framed on its own largest landmass
  (``main``) or on all of its land (``whole``) whatever the renderer would choose, its outline unchanged.
- **Its tap card asks on its part**, among the part's cards alone (`tier_stems`), never on the whole country's.

- **The card's map**: `ground` - the part's first-level cards joined - takes the country's place as the card's frame
  (`engine.Card.decide`), stored with the card (`prepared.build_supply`) and in its key (`component`). Everything else
  is as on any card: the units outside the part keep the sibling style, the detail panel and the locator are decided on
  the canvas.
- **The tap card keeps the whole country**: its question map and its zoomed tiles are drawn as before, on a base of the
  whole country that no card map uses (`with_country_bases`), and the locator beside the question is that base's. It
  is the first of the tier's bases, so it keeps the name and the key it had, and the parts' bases follow it.

    uv run --no-sync python -m src.mapparts --check [ISO3 ...]      # each part's map, and the land that falls off it
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import functools
import re
from pathlib import Path

from . import datasets

TABLE = "second_level_parts.tsv"
COLUMNS = ("region", "country", "part", "frame")
TIER_TABLE = "other_area_parts.tsv"
TIER_COLUMNS = (*COLUMNS, "map")
NO_MAP = "-"
# A card is in a part that holds this share of its land, and in none that holds less than the rest of it: two datasets
# may draw one coast apart, but a card between the two lies across a part's edge and is refused.
INSIDE_SHARE = 0.9
MAIN, WHOLE = FRAMES = ("main", "whole")
# `--check`: a unit with this much land off its part's map is one the part's ``main`` frame does not serve.
OFF_MAP_MIN_KM2 = 1.0
# Moves every card map framed on a part, and no other.
ALGORITHM_VERSION = 1
# A part's outline is only framed on, never drawn: its first-level cards simplified by this many degrees (about 2 km)
# before they are joined, a pixel or less on any part's canvas.
SIMPLIFY_DEG = 0.02
_PART_RE = re.compile(r"^[a-z]+(?:[ -][a-z]+)*$")
_MAP_RE = re.compile(r"^(?:a(?:[2-9]|[1-9][0-9]+)?|-)$")


class PartsTableError(ValueError):
    """A parts table is malformed or does not fit the cards of its tier: every problem at once."""


def table_path(notes_dir: Path | None = None) -> Path:
    return Path(notes_dir if notes_dir is not None else datasets.tables()) / TABLE


def tier_table_path(notes_dir: Path | None = None) -> Path:
    return Path(notes_dir if notes_dir is not None else datasets.tables()) / TIER_TABLE


def parse(text: str, where: str = TABLE, columns: tuple = COLUMNS) -> dict[str, tuple]:
    """``region -> (country, part, frame)``, strictly: the columns exactly, no empty cell, a region listed once,
    one frame per part. With `TIER_COLUMNS` the part's ``map`` too: one per part, and no two parts of a country one."""
    reader = csv.DictReader(text.lstrip("\ufeff").splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE)
    if tuple(reader.fieldnames or ()) != columns:
        raise PartsTableError(f"{where}: columns {reader.fieldnames} are not {list(columns)}")
    out: dict[str, tuple] = {}
    frame_of: dict[tuple[str, str], str] = {}
    map_of: dict[tuple[str, str], str] = {}
    problems = []
    for line, row in enumerate(reader, start=2):
        at = f"{where} line {line}"
        if None in row or any(not (v or "").strip() for v in row.values()):
            problems.append(f"{at}: not {len(columns)} filled cells")
            continue
        region, country, part, frame, *rest = (row[c].strip() for c in columns)
        if not re.fullmatch(r"[A-Z]{3}", country):
            problems.append(f"{at}: {country!r} is not an alpha-3 code")
        if not _PART_RE.match(part):
            problems.append(f"{at}: part {part!r} is not a lower-case name")
        if frame not in FRAMES:
            problems.append(f"{at}: frame {frame!r} is not one of {list(FRAMES)}")
        elif frame_of.setdefault((country, part), frame) != frame:
            problems.append(f"{at}: {country}'s part {part!r} has two frames")
        for letters in rest:
            if not _MAP_RE.match(letters):
                problems.append(f"{at}: map {letters!r} is not 'a', 'a2' and so on, nor {NO_MAP!r}")
            elif map_of.setdefault((country, part), letters) != letters:
                problems.append(f"{at}: {country}'s part {part!r} has two maps")
            elif letters != NO_MAP and any(m == letters for (c, p), m in map_of.items() if c == country and p != part):
                problems.append(f"{at}: {country} has two parts whose map is {letters!r}")
        if region in out:
            problems.append(f"{at}: {region} is listed twice")
        out[region] = (country, part, frame, *rest)
    if problems:
        raise PartsTableError("\n".join(problems))
    return out


def check(rows: dict[str, tuple[str, str, str]], units: dict) -> None:
    """The table against the second-level table (``units``: `secondlevel.units`): every listed country has a second
    level, each first-level card holding a unit of it has a row under it, and every part holds one. Raises
    `PartsTableError` with every problem."""
    parents: dict[str, set] = {}
    for u in units.values():
        parents.setdefault(u.country, set()).add(u.parent)
    problems = []
    for country in sorted({c for c, _, _ in rows.values()}):
        held = parents.get(country)
        if not held:
            problems.append(f"{TABLE}: {country} has no second level")
            continue
        listed = {region: part for region, (c, part, _) in rows.items() if c == country}
        missing = sorted(held - set(listed))
        if missing:
            problems.append(f"{TABLE}: {country}: no part for {' '.join(missing)}")
        for part in sorted(set(listed.values()) - {listed[r] for r in held if r in listed}):
            problems.append(f"{TABLE}: {country}: no second-level card lies in {part!r}")
    if problems:
        raise PartsTableError("\n".join(problems))


def load(path: Path | None = None) -> dict[str, tuple[str, str, str]]:
    """The table read strictly (`parse`); empty where there is none, which leaves every card on its country."""
    path = table_path() if path is None else Path(path)
    return parse(path.read_text(encoding="utf-8-sig"), str(path)) if path.exists() else {}


@functools.cache
def rows() -> dict[str, tuple[str, str, str]]:
    """:func:`load` of the data repo's table, checked against the second level (`check`), read once per process."""
    from . import secondlevel

    out = load()
    check(out, secondlevel.units())
    return out


@functools.cache
def tier_rows() -> dict[str, tuple[str, str, str, str]]:
    """``region -> (country, part, frame, map)`` of `other_area_parts.tsv`, read strictly once per process; empty where
    there is none. Whether the parts fit the tier's cards is read from the ground (`tier_homes`)."""
    path = tier_table_path()
    return parse(path.read_text(encoding="utf-8-sig"), str(path), TIER_COLUMNS) if path.exists() else {}


def tier_homes(store, country: str) -> dict[str, tuple[str, str]]:
    """``other-area card -> (country, part)`` for the country's cards of that tier (`boundaries.TIER_UNITS`) that lie in
    a part `other_area_parts.tsv` lists, read from the ground each card draws: the part a row names the card itself for,
    else the one whose first-level cards hold `INSIDE_SHARE` of its land. A card in none is left out. Read once per
    store. Raises `PartsTableError` with every card that lies across a part's edge and every part that holds no card."""
    import shapely

    from .boundaries import TIER_UNITS

    listed = {region: row for region, row in sorted(tier_rows().items()) if row[0] == country}
    if not listed:
        return {}
    cache = store.__dict__.setdefault("_tier_homes", {})
    if country not in cache:
        cards = [c for c in sorted(TIER_UNITS) if store._country_of(c) == country]
        out = {c: listed[c][:2] for c in cards if c in listed}
        grounds: dict[tuple[str, str], list] = {}
        for region, row in listed.items():
            if region not in TIER_UNITS:
                grounds.setdefault(row[:2], []).append(shapely.make_valid(_drawn(store, region, country)))
        problems = []
        for card in cards:
            if card in out:
                continue
            land = shapely.make_valid(_drawn(store, card, country))
            for part, pieces in grounds.items():
                near = [shapely.make_valid(shapely.clip_by_rect(g, *land.bounds)) for g in pieces]
                share = shapely.union_all([shapely.intersection(land, g) for g in near]).area / land.area
                if share >= INSIDE_SHARE:
                    out[card] = part
                elif share > 1 - INSIDE_SHARE:
                    problems.append(f"{TIER_TABLE}: {card} lies across the edge of {country}'s part {part[1]!r}, which "
                                    f"holds {share:.0%} of its land")
        for part in sorted({row[:2] for row in listed.values()} - set(out.values())):
            problems.append(f"{TIER_TABLE}: {country}: no other-area card lies in {part[1]!r}")
        if problems:
            raise PartsTableError("\n".join(problems))
        cache[country] = dict(sorted(out.items()))
    return cache[country]


def _drawn(store, value: str, country: str):
    """A subdivision card's land as it is drawn, in lon/lat."""
    from .codes import Level, RegionCode

    rc = RegionCode(value=value, level=Level.ADM1, country=country)
    return store.drawn_geometry(rc, store.record(rc).geometry)


def tier_stems(store, codes) -> dict[str, str]:
    """``other-area card -> the stem of the tap map it asks on`` (`media.tier_stem`), for those of ``codes`` in a part
    (`tier_homes`) whose map is not the tier's own: ``ESP-a2``, or ``ESP--`` for a part that has none. Every other
    card of the tier asks on ``ESP-a``. Raises `PartsTableError` for a part with several cards and no map."""
    from . import media
    from .boundaries import TIER_UNITS

    out, problems = {}, set()
    # Where every part of a country asks on the tier's own map, no card's ground need be read.
    named = {row[0] for row in tier_rows().values() if f"{row[0]}-{row[3]}" != media.tier_stem(row[0], "other-area")}
    for code in codes:
        if code.is_country or code.value not in TIER_UNITS or code.country not in named:
            continue
        homes = tier_homes(store, code.country)
        if code.value not in homes:
            continue
        part = homes[code.value]
        letters = next(row[3] for row in tier_rows().values() if row[:2] == part)
        if letters == NO_MAP and sum(home == part for home in homes.values()) > 1:
            problems.add(f"{TIER_TABLE}: {part[0]}'s part {part[1]!r} holds several cards, so it needs a map")
        stem = f"{code.country}-{letters}"
        if stem != media.tier_stem(code.country, "other-area"):
            out[code.value] = stem
    if problems:
        raise PartsTableError("\n".join(sorted(problems)))
    return out


def part_of(code, store=None) -> tuple[str, str] | None:
    """``(country, part)`` of a second-level card whose country is drawn in parts, or of an other-area card in a part of
    its tier's (`tier_homes`, which needs the ``store``); None for every other card."""
    from . import secondlevel
    from .boundaries import TIER_UNITS

    value = str(getattr(code, "value", code))
    unit = secondlevel.units().get(value)
    if unit is not None:
        row = rows().get(unit.parent)
        return None if row is None else row[:2]
    if value not in TIER_UNITS or not tier_rows():
        return None
    if store is None:
        raise ValueError(f"{value} is an other-area card: its part is read from the ground, so it needs the store")
    return tier_homes(store, store._country_of(value)).get(value)


def _tier_of(code) -> tuple[str, dict]:
    """The parts table a card's part is a row of, by name, and its rows."""
    from . import secondlevel

    return (TABLE, rows()) if secondlevel.is_unit(str(getattr(code, "value", code))) else (TIER_TABLE, tier_rows())


def asks_on_country(code) -> bool:
    """Whether a card's tap card asks on a base of the whole country beside its part's: a second-level card's does; an
    other-area card asks on its part's own."""
    from . import secondlevel

    return secondlevel.is_unit(code) and part_of(code) is not None


def ground(store, code):
    """What a card in a part (`part_of`) is framed on: the cards its part's rows name as they are drawn,
    simplified (`SIMPLIFY_DEG`) and joined, in lon/lat; None for every other card. One geometry per part and store. A
    ``whole`` part's is the hull of it: one piece, which the renderer frames on entire."""
    import shapely

    part = part_of(code, store)
    if part is None:
        return None
    table, listed = _tier_of(code)
    cache = store.__dict__.setdefault("_map_part_grounds", {})
    if (table, *part) not in cache:
        pieces, frame = [], MAIN
        for region in sorted(r for r, row in listed.items() if row[:2] == part):
            frame = listed[region][2]
            pieces.append(shapely.make_valid(_drawn(store, region, part[0]).simplify(SIMPLIFY_DEG)))
        joined = shapely.make_valid(shapely.union_all(pieces))
        cache[(table, *part)] = shapely.convex_hull(joined) if frame == WHOLE else joined
    return cache[(table, *part)]


def component(store, code) -> dict | None:
    """What a card framed on its part holds in its key: the rule's version and the ground itself; None for every other
    card. A base's key leaves it out (`prepared.OVERLAY_ONLY_PARTS`), as the base names its canvas."""
    from . import media

    framed_on = ground(store, code)
    if framed_on is None:
        return None
    cache = store.__dict__.setdefault("_map_part_keys", {})
    part = (_tier_of(code)[0], *part_of(code, store))
    if part not in cache:
        cache[part] = {"algorithm": ALGORITHM_VERSION, "ground": media.geometry_key(framed_on)}
    return cache[part]


# --- the whole country's base, for the tap card ---------------------------------------------------------------

def country_base(code) -> str | None:
    """The base of the whole country a card in a part asks its tap card on, and takes the locator beside it from."""
    from . import media, secondlevel

    return media.base_basename(part_of(code)[0], 1, secondlevel.LEVEL_NAME) if asks_on_country(code) else None


def country_stem(country: str) -> str:
    """``CHN-l2``: the whole country's second-level tap map, as `added_lakes.tsv` and `disputed_cards.tsv` name it among
    their cards. A part's map is closer than the country's, draws more lakes and reaches fewer disputed borders, so the
    tap map has listings of its own, measured on its own canvas (`country_canvases`), and not those of the card its base
    is drawn from."""
    from . import media, secondlevel

    return media.tier_stem(country, secondlevel.LEVEL_NAME)


def country_stems() -> dict[str, str]:
    """``{stem: ISO3}`` of every country drawn in parts."""
    return {country_stem(c): c for c in sorted({c for c, _, _ in rows().values()})}


def tap_map_of(code) -> str | None:
    """The name the lists give the whole country's map a card in a part asks its tap card on (`country_stem`); None for
    every other card, which asks on the map its own is drawn on."""
    return country_stem(part_of(code)[0]) if asks_on_country(code) else None


def shows(code, listed) -> bool:
    """Whether a card draws what a list of cards names, on its own map or on the map its tap card asks on."""
    return code.value in listed or tap_map_of(code) in listed


def country_lakes(cfg, country: str) -> dict:
    """``{lake: its points}`` of the lakes `added_lakes.tsv` lists for a whole country's tap map: in that base's key,
    beside its card's, whose own lakes it does not draw."""
    from . import boundaries

    stem = country_stem(country)
    return {lake: row["points"] for lake, row in sorted(boundaries.load_added_lakes(boundaries.added_lakes_path(cfg)).items())
            if stem in row["_cards"]}


def country_lines(cfg, country: str) -> str | None:
    """`datastamp.disputed_component` of a whole country's tap map, where `disputed_cards.tsv` lists it as drawing the
    redrawn border lines; None where it does not. In that base's key, as `country_lakes` is."""
    from types import SimpleNamespace

    from . import boundaries, datastamp

    stem, tables = country_stem(country), boundaries._disputed_tables(cfg)
    if stem not in tables["disputed_cards"]:
        return None
    return datastamp.disputed_component(SimpleNamespace(**tables, data_dir=cfg.data_dir),
                                        SimpleNamespace(value=stem, country=country, is_country=False))


def country_canvases(cfg) -> dict:
    """``{stem: {"main": canvas}}`` for every country drawn in parts: the whole country's main map as its tap card's base
    is drawn on, for the lake survey (`src/lakesurvey.py`) and the disputed lines (`src/disputed.py`). No detail panel:
    a base has none."""
    from . import engine, secondlevel
    from .codes import Level, RegionCode

    out = {}
    for stem, country in country_stems().items():
        first = min(u.code for u in secondlevel.of_country(country))
        card = engine.Card(engine.engine_for(cfg), RegionCode(value=first, level=Level.ADM1, country=country))
        card.on_country = True
        with engine._centroid_memo():
            out[stem] = {"main": card.decide()["canvases"]["main"]}
    return out


def country_signatures(cfg, code) -> dict:
    """`wif_map.engine.signatures` of a card's plan on its whole country: the frame and locator its country's base is
    drawn on. Decides one plan and draws nothing; what it read of the other countries is under `worldreads.READS_KEY`."""
    from . import engine, worldreads

    with worldreads.recording() as ledger:
        card = engine.Card(engine.engine_for(cfg), code)
        card.on_country = True
        with engine._centroid_memo():
            found = engine.signatures(card.decide(), code.is_country)
    return {**found, worldreads.READS_KEY: ledger.as_stats()}


def with_country_bases(frames: list, own_layer: frozenset, signatures_of) -> tuple[list, dict]:
    """``(frames, {(ISO3, group): the whole country's frame})``: `sharedmaps.frames`' result with, for each country
    drawn in parts, the whole country's frame first and the parts' numbered after it. That frame has no members - no
    card map lies on it - and is drawn from the tier's first card not in ``own_layer``, as a shared base is;
    ``signatures_of`` gives its frame and locator (`country_signatures`)."""
    from .sharedmaps import Frame

    out, whole = [], {}
    for f in frames:
        if not asks_on_country(f.base_code):
            out.append(f)
            continue
        key = (f.iso3, f.group)
        if key not in whole:
            members = sorted(c for g in frames if (g.iso3, g.group) == key for c in g.members)
            host = next(c for c in members if c not in own_layer)
            sig = signatures_of(host)
            whole[key] = Frame(f.iso3, 1, sig["frame"], (), host, sig["locator"], f.group)
            out.append(whole[key])
        out.append(dataclasses.replace(f, n=f.n + 1))
    return out, whole


# --- the check ------------------------------------------------------------------------------------------------

def off_the_map(cfg, countries=()) -> list[tuple[str, str, str, float, dict[str, float]]]:
    """``[(country, part, frame, the main map's width in km, {unit: its land off the map in km2})]`` of every listed
    part of either tier, from the engine's own plan on the prepared store; land under `OFF_MAP_MIN_KM2` left out. Draws
    nothing."""
    import shapely
    from wif_map import store as P

    from . import engine, secondlevel, workers
    from .codes import Level, RegionCode

    eng = engine.engine_for(cfg)
    out = []
    listed = [(TABLE, *row) for row in set(rows().values())] + [(TIER_TABLE, *row[:3]) for row in set(tier_rows().values())]
    for table, country, part, frame in sorted(listed, key=lambda row: (row[1], row[0] != TABLE, row[2])):
        if countries and country not in countries:
            continue
        homes = {u.code: part_of(u.code) for u in secondlevel.of_country(country)} if table == TABLE \
            else tier_homes(workers.store_for(cfg), country)
        members = [c for c, home in homes.items() if home == (country, part)]
        cards = [engine.Card(eng, RegionCode(value=c, level=Level.ADM1, country=country)) for c in members]
        with engine._centroid_memo():
            main = cards[0].decide()["canvases"]["main"]
        canvas, off = shapely.box(*main["extent"]), {}
        for card in cards:
            land = card.target_full(main["crs"])
            lost = (land.area - land.intersection(canvas).area) / 1e6
            if lost >= OFF_MAP_MIN_KM2:
                off[card.code] = lost
        out.append((country, part, frame, (main["extent"][2] - main["extent"][0]) / 1000.0, off))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.mapparts", description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", required=True, help="each part's map, and the land off it")
    ap.add_argument("countries", nargs="*", metavar="ISO3")
    args = ap.parse_args(argv)
    from . import lakesurvey

    cfg = lakesurvey._config(datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip"))
    bad = 0
    for country, part, frame, km, off in off_the_map(cfg, set(args.countries)):
        bad += bool(off)
        lost = ", ".join(f"{c} {v:.1f} km2" for c, v in sorted(off.items())) or "nothing"
        print(f"{country} {part}: {frame} frame, {km:.0f} km wide; off the map: {lost}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
