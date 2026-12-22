"""Planned second-level units: listed ahead of their cards, so that their sources can be fetched in advance.

**A planned unit is not a card.** `assets/notes/second_level_planned.tsv` lists the units of the second levels
that are planned and not yet built (ruled 2026-12-10 by Jens Nordmark (@nordmarj): "A planned table beside it"):
one row per unit, naming its ISO 3166-2 code where the register codes the tier, its country, its name as the
source gives it, its Wikidata item and the first-level card it lies in where that is known, each value's source
in `#why`. No key is minted for a row and nothing is built from it: the cards are the rows of
`second_level_units.tsv`, and a row moves there at its nation's turn. Nothing that reads the cards reads this
table.

**A unit is identified by its code, else by its item** (ruled the same day: "Wikidata item for now"): where
ISO 3166-2 has no code for the tier the code cell is empty, and everything fetched for the unit is stored under
its item until the nation's key is ruled. `Unit.key` is that identity; a name is for a person to read and joins
nothing.

**What reads it.** The source tools take `--planned [TABLE]` and fetch for these units as they fetch for cards,
into indexes of their own beside the cards' (`planned_*` files), so that no reader of a store's card index meets
a unit that is no card. A page, an item record or a listing is stored where a card's is, so the card's own run
finds it there when the unit gets its card:

    uv run python -m src.planned --status                      # the table, per nation
    uv run python -m src.planned --estimate                    # requests and time per source and nation; offline
    uv run python -m src.planned --list ITA --source ovt2 --codes ne [--apply]   # rows from the datasets on disk
    uv run python -m src.planned --pull-codes [ISO3 ...] [--apply]               # empty code cells, from Wikidata
    uv run python -m src.planned --pull-units GRC --class Q... [--apply]         # the units no dataset lists
    uv run python -m src.planned --pull-units SEN --class-of Q255486 [--apply]   # ... of a known unit's classes

**Where a row comes from.** `--list` reads only what is on disk: Overture's `county` divisions of the country
(`--source ovt2`: the division's primary name and its Wikidata id), or Natural Earth's states and provinces
(`--source ne`: the row's name, item and ISO 3166-2 code; `--type` keeps the rows of one `type_en`). A unit
listed from Overture takes a code with `--codes ne`, from the Natural Earth row naming the same item. A code is
written only where one row gives it, the ISO 3166-2 register holds it as an entry of the country with a parent
of its own (a second tier), no other unit takes it and no card has it; the parent is the register's parent of
the code, else Overture's region of the division, and only where that is a card. `--under CODE` keeps the units
of one parent, and `--items-only` leaves the code cells empty where a tier's key is not ruled. Joined on items
and codes, never on a name. `--pull-codes` fills the empty code cells from the items' `P300`, under the same
conditions, and lists every code the table has that Wikidata gives otherwise; `--pull-units` adds the units of
one Wikidata class that the table lacks. Both ask Wikidata's query service, one query at a time, keep each
answer as received, and write nothing without `--apply`. **Every run keeps its answers under names of its own**
(`run_stem`: the date, the run's number and the batch, `codes-2026-12-15-r002-001.json`), and an answer kept is
never overwritten, so a later run the same day leaves the earlier one's on disk. A row is only ever added, and only
an empty cell is filled.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import re
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from . import datasets

TABLE = "second_level_planned.tsv"
COLUMNS = ("code", "country", "name", "item", "parent")
WHY = "#why"
# Where the answers of `--pull-codes` and `--pull-units` are kept as received.
PULLS = datasets.path("wikidata/second_level/planned")
# The sources `--list` reads, as a row's `#why` names them.
SOURCES = {"ovt2": "Overture's county divisions", "ne": "Natural Earth's states and provinces"}
NOT_A_CARD = "A planned unit: no key is minted and no card is built from this row."
SPARQL_BATCH = 200
PAUSE_SECONDS = 1.0

# A card's code, its tail up to four characters (`secondlevel._CODE_RE`).
_CODE_RE = re.compile(r"^[A-Z]{2}-[A-Z0-9]{1,4}$")
_ISO3_RE = re.compile(r"^[A-Z]{3}$")
_ITEM_RE = re.compile(r"^Q[1-9]\d*$")
_PARENT_RE = re.compile(r"^(?:[A-Z]{2}-[A-Z0-9]{1,4}|[A-Z]{3}\.\d+_\d+)$")


class PlannedTableError(ValueError):
    """The planned table is missing, malformed or contradicts itself: every problem at once."""


@dataclass(frozen=True)
class Unit:
    """One planned unit. ``code`` and ``item`` may each be empty, never both."""

    code: str
    country: str
    name: str
    item: str
    parent: str
    why: str

    @property
    def key(self) -> str:
        """What a store files the unit's rows under: its code, else its item."""
        return self.code or self.item


def table_path(notes_dir: Path | None = None) -> Path:
    return Path(notes_dir if notes_dir is not None else datasets.tables()) / TABLE


def parse(text: str, where: str = TABLE) -> list[Unit]:
    """The table's units in its order. **Strict**: the columns exactly, a country, a name and a `#why` on every
    row, a code or an item (each well formed, each listed once), a parent of a card's shape in the unit's own
    country. Raises `PlannedTableError` with every problem at once."""
    lines = text.lstrip("﻿").splitlines()
    reader = csv.DictReader(lines, delimiter="\t", quoting=csv.QUOTE_NONE)
    want = [*COLUMNS, WHY]
    if reader.fieldnames != want:
        raise PlannedTableError(f"{where}: columns {reader.fieldnames} are not {want}")
    out: list[Unit] = []
    problems: list[str] = []
    codes: set[str] = set()
    items: set[str] = set()
    for line, row in enumerate(reader, start=2):
        at = f"{where} line {line}"
        if None in row or any(v is None for v in row.values()):
            problems.append(f"{at}: not {len(want)} cells")
            continue
        r = {k: v.strip() for k, v in row.items()}
        code, item, parent = r["code"], r["item"], r["parent"]
        if not _ISO3_RE.match(r["country"]):
            problems.append(f"{at}: {r['country']!r} is not an alpha-3 code")
        if code and not _CODE_RE.match(code):
            problems.append(f"{at}: {code!r} is not an ISO 3166-2 code")
        if item and not _ITEM_RE.match(item):
            problems.append(f"{at}: {item!r} is not a Wikidata item")
        if not code and not item:
            problems.append(f"{at}: neither a code nor an item identifies the unit")
        if not r["name"]:
            problems.append(f"{at}: no name")
        if parent and not _PARENT_RE.match(parent):
            problems.append(f"{at}: parent {parent!r} is not a first-level card code")
        elif parent and parent == code:
            problems.append(f"{at}: {code} is its own parent")
        elif parent and code and "-" in parent and parent[:2] != code[:2]:
            problems.append(f"{at}: parent {parent} is in another country than {code}")
        if not r[WHY]:
            problems.append(f"{at}: no #why")
        if code and code in codes:
            problems.append(f"{at}: {code} is listed twice")
        if item and item in items:
            problems.append(f"{at}: {item} is listed twice")
        codes.add(code)
        items.add(item)
        out.append(Unit(code, r["country"], r["name"], item, parent, r[WHY]))
    if problems:
        raise PlannedTableError("\n".join(problems))
    return out


def load(path: Path | None = None) -> list[Unit]:
    """The table read strictly (`parse`); a missing table is an error, never an empty plan."""
    path = table_path() if path is None else Path(path)
    if not path.exists():
        raise PlannedTableError(f"{path}: the table is missing")
    return parse(path.read_text(encoding="utf-8-sig"), str(path))


def render(units: Iterable[Unit]) -> str:
    out = io.StringIO(newline="")
    writer = csv.writer(out, delimiter="\t", quoting=csv.QUOTE_NONE, lineterminator="\n", escapechar=None)
    writer.writerow([*COLUMNS, WHY])
    for u in units:
        writer.writerow([u.code, u.country, u.name, u.item, u.parent, u.why])
    return out.getvalue()


def ordered(units: Iterable[Unit]) -> list[Unit]:
    """By country, then the coded units by code, then the others by item number."""
    return sorted(units, key=lambda u: (u.country, not u.code, u.code, int(u.item[1:]) if u.item else 0))


def card_codes(notes_dir: Path | None = None) -> set[str]:
    """Every code that is a card's: the rows of `regions.tsv` and of `second_level_units.tsv`."""
    root = Path(notes_dir if notes_dir is not None else datasets.tables())
    codes: set[str] = set()
    for name in ("regions.tsv", "second_level_units.tsv"):
        path = root / name
        if not path.exists():
            continue
        with open(path, encoding="utf-8-sig", newline="") as handle:
            for row in csv.reader(handle, delimiter="\t", quoting=csv.QUOTE_NONE):
                if row and row[0].strip() and row[0].strip() != "code" and not row[0].startswith("#"):
                    codes.add(row[0].strip())
    return codes


def waiting(units: Iterable[Unit], cards: set[str] | None = None) -> list[Unit]:
    """The units that are still planned: a unit whose code is a card's by now is the card's, and is left out."""
    cards = card_codes() if cards is None else cards
    return [u for u in units if not (u.code and u.code in cards)]


def select(units: Iterable[Unit], only: Iterable[str] | None) -> list[Unit]:
    """The units ``only`` names - by country (ISO3), code or item; every unit where it names none."""
    wanted = {w.strip() for w in only or () if w and w.strip()}
    if not wanted:
        return list(units)
    return [u for u in units if u.country in wanted or (u.code and u.code in wanted) or (u.item and u.item in wanted)]


def fetchable(units: Iterable[Unit]) -> tuple[list[Unit], list[Unit]]:
    """``(the units with an item, the units without)``: every source here is reached through the item."""
    units = list(units)
    return [u for u in units if u.item], [u for u in units if not u.item]


def units_for(path: Path | None = None, only: Iterable[str] | None = None, log=print) -> list[Unit]:
    """What a source tool fetches for under `--planned`: the table's waiting units that ``only`` names and that
    have an item, the others counted in one line."""
    chosen = select(waiting(load(path)), only)
    with_item, without = fetchable(chosen)
    if without:
        log(f"planned: {len(without)} of {len(chosen)} units name no Wikidata item and are left out: "
            + " ".join(u.key for u in without[:20]) + (" ..." if len(without) > 20 else ""))
    return with_item


def country_of(units: Iterable[Unit]) -> dict[str, str]:
    """``key -> ISO3``: a unit's country, which an item-keyed unit's key does not carry."""
    return {u.key: u.country for u in units}


def planned_file(name: str) -> str:
    """A store's file for the planned units, beside the cards' file of that name: ``index.tsv`` ->
    ``planned_index.tsv``."""
    return f"planned_{name}"


# ============================================================ finding a planned unit's stored rows again

def key_for(units: Iterable[Unit], code: str = "", item: str = "") -> str | None:
    """The key a unit's rows were stored under while it was planned, for the card it has become: the unit of
    that code, else the unit of that item (a unit keyed by its item until its nation's key was ruled). None
    where the table never listed it."""
    units = list(units)
    for u in units:
        if code and u.code == code:
            return u.key
    for u in units:
        if item and u.item == item:
            return u.key
    return None


def rekeyed(rows: Iterable[dict], keys: dict[str, str], column: str = "code") -> list[dict]:
    """The stored rows of the planned keys in ``keys`` (``planned key -> card code``), under the card's code;
    every other row is left out. How a planned index's rows become a card's, offline."""
    return [{**row, column: keys[row[column]]} for row in rows if row.get(column) in keys]


# ============================================================ listing units from the datasets on disk

def alpha2_of(iso3: str) -> str:
    import pycountry

    country = pycountry.countries.get(alpha_3=iso3)
    if country is None:
        raise ValueError(f"{iso3} is not an ISO 3166-1 alpha-3 code")
    return country.alpha_2


def register_entry(code: str):
    """The ISO 3166-2 register's entry for a code (read through `iso3166_2.current`), or None."""
    import pycountry

    from . import iso3166_2

    return pycountry.subdivisions.get(code=iso3166_2.current(code))


def code_problem(code: str, iso3: str, cards: set[str]) -> str:
    """Why ``code`` is not written as a planned unit's code; empty where it may be."""
    from . import iso3166_2

    code = iso3166_2.current(code)
    entry = register_entry(code)
    if not _CODE_RE.match(code) or entry is None:
        return f"{code}: the ISO 3166-2 register does not hold it"
    if entry.country_code != alpha2_of(iso3):
        return f"{code}: the register holds it for {entry.country_code}, not {iso3}"
    if not getattr(entry, "parent_code", None):
        return f"{code}: the register gives it no parent, so it is no second tier's code"
    if code in cards:
        return f"{code}: a card has this code"
    return ""


def register_parent(code: str, cards: set[str]) -> str:
    """The register's parent of a code, where that parent is a card."""
    entry = register_entry(code) if code else None
    parent = getattr(entry, "parent_code", None) or ""
    return parent if parent in cards else ""


def overture_counties(iso3: str) -> list[dict]:
    """Overture's `county` divisions of a country: ``id``, ``item``, ``name`` (the primary name), ``region``."""
    import duckdb

    from . import overture

    division = overture.parquet_glob("division")
    rows = duckdb.connect().execute(
        f"""SELECT id, wikidata, names."primary", region FROM read_parquet('{division}')
            WHERE subtype = 'county' AND country = ? ORDER BY id""", [alpha2_of(iso3)]).fetchall()
    return [{"id": i, "item": q or "", "name": n or "", "region": r or ""} for i, q, n, r in rows]


def natural_earth_rows(iso3: str, path: Path | None = None) -> list[dict]:
    """Natural Earth's states and provinces of a country: ``code``, ``item``, ``name``, ``type``, ``id``."""
    import pyogrio

    path = path or datasets.path("ne_10m_admin_1_states_provinces") / "ne_10m_admin_1_states_provinces.shp"
    frame = pyogrio.read_dataframe(path, read_geometry=False, where=f"iso_a2 = '{alpha2_of(iso3)}'")

    def text(value) -> str:
        return "" if value is None or value != value else str(value).strip()

    return [{"code": text(r["iso_3166_2"]).upper(), "item": text(r["wikidataid"]), "name": text(r["name"]),
             "type": text(r["type_en"]), "id": text(r["adm1_code"])} for _, r in frame.iterrows()]


def list_units(iso3: str, source: str, codes_from: str | None = None, types: Sequence[str] = (),
               under: Sequence[str] = (), note: str = "", counties=None, ne=None,
               cards: set[str] | None = None, items_only: bool = False) -> tuple[list[Unit], list[str]]:
    """``(units, what was left out or left empty and why)`` for one country, from the datasets on disk.

    ``source`` is where the units are listed (`SOURCES`); ``codes_from`` (``ne``) gives a unit listed from
    Overture its code, through the item; ``types`` keeps the Natural Earth rows of those `type_en` values;
    ``under`` keeps the units whose parent is one of those codes; ``note`` is added to every `#why`;
    ``items_only`` leaves every code cell empty, for a tier whose key is not ruled: the unit is then identified
    by its item, and the code only gives the parent.
    """
    from . import iso3166_2, overture

    if source not in SOURCES:
        raise ValueError(f"{source!r} is not one of {sorted(SOURCES)}")
    cards = card_codes() if cards is None else cards
    ne = natural_earth_rows(iso3) if ne is None and (source == "ne" or codes_from == "ne") else (ne or [])
    by_item: dict[str, list[dict]] = {}
    for row in ne:
        if row["item"]:
            by_item.setdefault(row["item"], []).append(row)
    found: list[dict] = []
    notes: list[str] = []
    if source == "ovt2":
        release = f"Overture {overture.RELEASE}"
        for c in (overture_counties(iso3) if counties is None else counties):
            row = {"name": c["name"], "item": c["item"], "code": "", "region": c["region"],
                   "from": f"{release}'s county division {c['id']} (its primary name"
                           + (" and its Wikidata id)" if c["item"] else "; it names no Wikidata item)")}
            if codes_from == "ne" and c["item"]:
                named = by_item.get(c["item"], [])
                if len(named) == 1 and named[0]["code"]:
                    row["code"] = named[0]["code"]
                    row["code_from"] = (f"the ISO 3166-2 code of Natural Earth's states-and-provinces row "
                                        f"{named[0]['id']}, which names the same item")
                elif len(named) > 1:
                    notes.append(f"{c['item']} ({c['name']}): {len(named)} Natural Earth rows name the item; no code")
            found.append(row)
    else:
        for r in ne:
            if types and r["type"] not in types:
                continue
            found.append({"name": r["name"], "item": r["item"], "code": r["code"], "region": "",
                          "from": f"Natural Earth's states-and-provinces row {r['id']} (its name"
                                  + (" and its Wikidata id)" if r["item"] else "; it names no Wikidata item)"),
                          "code_from": "that row's ISO 3166-2 code"})
    taken = Counter(r["code"] for r in found if r["code"])
    units: list[Unit] = []
    seen_items: set[str] = set()
    for r in found:
        code, why_code = r["code"], ""
        problem = code and (code_problem(code, iso3, cards)
                            or (f"{code}: {taken[code]} units take it" if taken[code] > 1 else ""))
        code = "" if problem else iso3166_2.current(code) if code else ""
        parent = register_parent(code, cards)
        why_parent = "parent: the ISO 3166-2 register's parent of the code" if parent else ""
        if not parent and r["region"] in cards:
            parent, why_parent = r["region"], "parent: Overture's region of the division"
        if under and parent not in under:
            continue
        if problem:
            notes.append(f"{r['item'] or r['name']}: code left empty - {problem}")
        elif code and items_only:
            why_parent = why_parent and f"parent: the ISO 3166-2 register's parent of {code}, {r['code_from']}"
            code = ""
        elif code:
            why_code = f"code: {r['code_from']}, held by the ISO 3166-2 register as a second-tier entry of {iso3}"
        if not code and not r["item"]:
            notes.append(f"{r['name']}: left out - {r['from'].split(' (')[0]} gives it neither a usable code nor an item")
            continue
        if r["item"] and r["item"] in seen_items:
            notes.append(f"{r['item']} ({r['name']}): listed twice by the source; the second left out")
            continue
        seen_items.add(r["item"])
        why = "; ".join(x for x in (
            f"name and item: {r['from']}", why_code,
            why_parent + (", a card; not measured on geometry" if why_parent else ""),
            note.strip().rstrip("."))
            if x) + ". " + NOT_A_CARD
        units.append(Unit(code, iso3, r["name"], r["item"], parent, why))
    return units, notes


def merged(table: Sequence[Unit], new: Iterable[Unit]) -> tuple[list[Unit], list[Unit]]:
    """``(the table with the new units added, the units added)``: a unit the table already lists, by its code
    or its item, is left as the table has it."""
    codes = {u.code for u in table if u.code}
    items = {u.item for u in table if u.item}
    added = []
    for u in new:
        if (u.code and u.code in codes) or (u.item and u.item in items):
            continue
        added.append(u)
        codes.add(u.code)
        items.add(u.item)
    return ordered([*table, *added]), added


def write(path: Path, units: Iterable[Unit]) -> None:
    """The table, checked by its own reader first and written through `safewrite`."""
    from . import safewrite

    text = render(units)
    parse(text, str(path))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    safewrite.write_text(path, text, newline="")


# ============================================================ asking Wikidata for what no dataset on disk gives

CODES_QUERY = """SELECT ?item ?code WHERE {
  VALUES ?item { %s }
  ?item wdt:P300 ?code .
}"""
# The units of one class in one country, not dissolved: instance of the class (P31), country (P17), no end
# (P576), with the English label and the ISO 3166-2 code (P300) where the item has them.
UNITS_QUERY = """SELECT ?item ?label ?code WHERE {
  ?item wdt:P31 wd:%(cls)s ; wdt:P17 wd:%(country)s .
  FILTER NOT EXISTS { ?item wdt:P576 ?end }
  OPTIONAL { ?item rdfs:label ?label . FILTER(LANG(?label) = "en") }
  OPTIONAL { ?item wdt:P300 ?code }
}"""


# The same, the class read off a unit already known: every item sharing a class (P31) with it.
UNITS_LIKE_QUERY = UNITS_QUERY.replace("?item wdt:P31 wd:%(cls)s ;", "wd:%(cls)s wdt:P31 ?cls .\n  ?item wdt:P31 ?cls ;")


def _ask(query: str, http=None, sparql=None) -> list[dict]:
    from . import wikipedia

    ask = sparql or wikipedia.sparql
    return ask(http if http is not None or sparql is not None else wikipedia._session(), query)


def run_stem(dest: Path | None, stem: str) -> str:
    """``stem`` with the number of a new run: one past the highest run whose answers are kept under it in ``dest``
    (``codes-2026-12-15-r002``), so that a run never takes another's file name. ``stem`` itself where nothing is kept."""
    if dest is None:
        return stem
    taken = [int(m.group(1)) for path in Path(dest).glob(f"{stem}-r*.json")
             if (m := re.match(rf"^{re.escape(stem)}-r(\d+)(?:-|$)", path.stem))]
    return f"{stem}-r{max(taken, default=0) + 1:03d}"


def _keep(dest: Path | None, name: str, query: str, bindings: list[dict], today: str) -> None:
    """Keeps one answer as received under ``name``. **Never overwrites**: an answer kept under that name already
    raises FileExistsError, and each run names its answers by `run_stem`."""
    if dest is None:
        return
    Path(dest).mkdir(parents=True, exist_ok=True)
    with (Path(dest) / f"{name}.json").open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps({"asked": today, "query": query, "bindings": bindings}, ensure_ascii=False, indent=1))


def pull_codes(table: Sequence[Unit], only: Iterable[str] | None = None, http=None, sparql=None,
               dest: Path | None = None, today: str = "", cards: set[str] | None = None, sleep=None
               ) -> tuple[list[Unit], list[str]]:
    """``(the table with empty code cells filled from the items' P300, what was not filled and why)``.

    A code is written only where the item has one `P300`, under `code_problem`'s conditions, and no other unit
    of the table has or takes it; a code the table already has is checked against the item's and a difference
    listed, never written; an empty parent is then filled as the register's parent of the code, where
    that is a card. Nothing else in a row changes but its `#why`, which gains the code's source."""
    import time

    cards = card_codes() if cards is None else cards
    chosen = [u for u in select(table, only) if u.item]
    asked = [u for u in chosen if not u.code]
    found: dict[str, set[str]] = {}
    run = run_stem(dest, f"codes-{today}")
    for start in range(0, len(chosen), SPARQL_BATCH):
        query = CODES_QUERY % " ".join(f"wd:{u.item}" for u in chosen[start:start + SPARQL_BATCH])
        bindings = _ask(query, http, sparql)
        _keep(dest, f"{run}-{start // SPARQL_BATCH + 1:03d}", query, bindings, today)
        for b in bindings:
            found.setdefault(b["item"]["value"].rsplit("/", 1)[-1], set()).add(b["code"]["value"].strip().upper())
        (sleep or time.sleep)(PAUSE_SECONDS)
    held = Counter(u.code for u in table if u.code)
    offered = Counter(next(iter(c)) for c in found.values() if len(c) == 1)
    out, notes = [], []
    for u in chosen:
        if u.code and found.get(u.item, {u.code}) != {u.code}:
            notes.append(f"{u.code} ({u.name}): Wikidata gives {u.item} the code "
                         f"{' '.join(sorted(found[u.item]))}, not the table's; the row is left as it is")
    for u in table:
        codes = sorted(found.get(u.item, ())) if u in asked else []
        if not codes:
            if u in asked:
                notes.append(f"{u.item} ({u.name}): Wikidata gives the item no ISO 3166-2 code")
            out.append(u)
            continue
        problem = (f"{len(codes)} codes ({' '.join(codes)})" if len(codes) > 1 else
                   code_problem(codes[0], u.country, cards)
                   or ("another unit has or takes it" if held[codes[0]] or offered[codes[0]] > 1 else ""))
        if problem:
            notes.append(f"{u.item} ({u.name}): code left empty - {problem}")
            out.append(u)
            continue
        parent = u.parent or register_parent(codes[0], cards)
        why = u.why.replace(" " + NOT_A_CARD, "").rstrip(".") + (
            f"; code: the item's ISO 3166-2 code in Wikidata (P300), read {today}, held by the ISO 3166-2 "
            f"register as a second-tier entry of {u.country}"
            + ("; parent: the ISO 3166-2 register's parent of the code, a card; not measured on geometry"
               if parent and not u.parent else "") + ". " + NOT_A_CARD)
        out.append(Unit(codes[0], u.country, u.name, u.item, parent, why))
    return out, notes


def pull_units(iso3: str, cls: str, country_item: str, note: str = "", http=None, sparql=None,
               dest: Path | None = None, today: str = "", cards: set[str] | None = None, like: bool = False,
               items_only: bool = False, without: frozenset[str] = frozenset()) -> tuple[list[Unit], list[str]]:
    """``(units, what was left empty and why)``: the items of one Wikidata class in one country, as rows.

    The name is the item's English label, as Wikidata gives it; the code its `P300` under `code_problem`'s
    conditions; an item with no English label is left out and listed. Which class is a tier's is for the caller
    to say: the class is read off a unit's own item, never guessed from a name. With ``like``, ``cls`` is such a
    unit, and the items sharing a class (`P31`) with it are listed. With ``items_only`` every code cell stays
    empty (a tier whose key is not ruled), the code giving only the parent. An item of ``without`` is left out
    and listed: one the class holds that is no unit of the tier (a dissolved council Wikidata gives no end)."""
    if not _ITEM_RE.match(cls) or not _ITEM_RE.match(country_item):
        raise ValueError(f"{cls!r} and {country_item!r} must be Wikidata items")
    cards = card_codes() if cards is None else cards
    query = (UNITS_LIKE_QUERY if like else UNITS_QUERY) % {"cls": cls, "country": country_item}
    bindings = _ask(query, http, sparql)
    _keep(dest, run_stem(dest, f"units-{iso3}-{'like-' if like else ''}{cls}-{today}"), query, bindings, today)
    rows: dict[str, dict] = {}
    for b in bindings:
        row = rows.setdefault(b["item"]["value"].rsplit("/", 1)[-1], {"label": "", "codes": set()})
        row["label"] = row["label"] or b.get("label", {}).get("value", "").strip()
        if "code" in b:
            row["codes"].add(b["code"]["value"].strip().upper())
    taken = Counter(next(iter(r["codes"])) for r in rows.values() if len(r["codes"]) == 1)
    units, notes = [], []
    for item, row in sorted(rows.items(), key=lambda kv: int(kv[0][1:])):
        if not row["label"]:
            notes.append(f"{item}: left out - the item has no English label")
            continue
        if item in without:
            notes.append(f"{item} ({row['label']}): left out - named as no unit of the tier")
            continue
        code = next(iter(row["codes"])) if len(row["codes"]) == 1 else ""
        problem = code and (code_problem(code, iso3, cards) or ("two items take it" if taken[code] > 1 else ""))
        if len(row["codes"]) > 1 or problem:
            notes.append(f"{item} ({row['label']}): code left empty - "
                         + (problem or f"{len(row['codes'])} codes ({' '.join(sorted(row['codes']))})"))
            code = ""
        parent = register_parent(code, cards)
        of_code = f"the ISO 3166-2 register's parent of {code}, the item's code in Wikidata (P300)"
        if items_only:
            code = ""
        why = "; ".join(x for x in (
            f"name and item: Wikidata, read {today}: "
            + (f"an item sharing a class (P31) with the unit {cls}" if like else f"an instance of {cls} (P31)")
            + f" in {country_item} (P17) with no end (P576), its English label",
            f"code: the item's ISO 3166-2 code in Wikidata (P300), held by the ISO 3166-2 register as a "
            f"second-tier entry of {iso3}" if code else "",
            (f"parent: {of_code if items_only else 'the ISO 3166-2 register' + chr(39) + 's parent of the code'}, a card; "
             "not measured on geometry") if parent else "",
            note.strip().rstrip(".")) if x) + ". " + NOT_A_CARD
        units.append(Unit(code, iso3, row["label"], item, parent, why))
    return units, notes


# ============================================================ status and estimates, offline

def status_lines(units: Sequence[Unit], cards: set[str] | None = None) -> list[str]:
    cards = card_codes() if cards is None else cards
    lines = [f"{len(units)} planned units in {len({u.country for u in units})} nations"]
    for iso3 in sorted({u.country for u in units}):
        mine = [u for u in units if u.country == iso3]
        lines.append(f"  {iso3}: {len(mine):4d} units, {sum(1 for u in mine if u.item):4d} with an item, "
                     f"{sum(1 for u in mine if u.code):4d} with a code, {sum(1 for u in mine if u.parent):4d} with a "
                     f"parent, {sum(1 for u in mine if u.code in cards):3d} cards by now")
    return lines


# What one request costs beside the tool's own pause: the answer's time, taken as this many seconds.
ANSWER_SECONDS = 1.5


def editions(units: Sequence[Unit], notes_file: Path | None = None, report_dir: Path = Path("reports")
             ) -> dict[str, list[str]]:
    """``key -> the Wikipedia editions a planned pull asks for``: English, and the editions of the languages
    the unit's first-level card is written in, else its country card's, else the country's official ones
    (`wikipedia.native_plan`, a planned unit having no row of its own)."""
    from . import wikidata, wikipedia

    languages = wikipedia.row_languages(Path(notes_file) if notes_file else datasets.resolve("assets/notes/regions.tsv"))
    records = {r.code: r for r in wikidata.load_report(report_dir)}
    out = {}
    for u in units:
        p37 = records[u.country].language if u.country in records else ()
        wanted, _ = wikipedia.native_plan(u.country, "", languages.get(u.country, ""), p37,
                                          parent_language=languages.get(u.parent, ""))
        out[u.key] = [w.wiki for w in wikipedia.merge_wanted([wikipedia.Wanted("en", wikipedia.WHY_ENGLISH)] + wanted)]
    return out


def estimate(units: Sequence[Unit], wikis: dict[str, list[str]] | None = None, followup_ratio: float = 1.0
             ) -> list[dict]:
    """One row per nation and source: the most requests a planned fetch makes and the time they take at the
    tool's own pause, from the table alone. ``followup_ratio`` is follow-up pages per stored unit page.

    Each figure is a ceiling under a stated assumption (`basis`): what Wikidata and the sites hold is not known
    until they are asked."""
    from . import commons, commonsdepicts, fotw, pronunciation, wikipedia

    wikis = wikis or {}
    rows = []
    for iso3 in sorted({u.country for u in units}):
        mine, _ = fetchable([u for u in units if u.country == iso3])
        n = len(mine)
        if not n:
            continue
        per_wiki = Counter(w for u in mine for w in wikis.get(u.key, ["en"]))
        pages = sum(per_wiki.values())
        batches = sum(math.ceil(c / wikipedia.TITLE_BATCH) for c in per_wiki.values())

        def row(source: str, requests: int, pause: float, basis: str, extra_seconds: float = 0.0) -> None:
            rows.append({"country": iso3, "source": source, "units": n, "requests": requests,
                         "seconds": round(requests * (pause + ANSWER_SECONDS) + extra_seconds), "basis": basis})

        row("wikipedia pages", math.ceil(n / wikipedia.ENTITY_BATCH) + 1 + 2 * batches, wikipedia.PAUSE_SECONDS,
            f"{pages} pages in {len(per_wiki)} editions if every unit has a page in each; sitelinks, the "
            f"sitematrix, then revision ids and wikitext {wikipedia.TITLE_BATCH} a request")
        follow = math.ceil(pages * followup_ratio)
        row("wikipedia follow-ups",
            math.ceil(n / wikipedia.SPARQL_BATCH) + 2 + math.ceil(3 * n / wikipedia.ENTITY_BATCH)
            + math.ceil(follow / wikipedia.TITLE_BATCH) + 2 * (4 * len(per_wiki) + math.ceil(follow / wikipedia.TITLE_BATCH)),
            wikipedia.PAUSE_SECONDS,
            f"about {follow} pages at {followup_ratio:.2f} a unit page; relations, sitelinks of capitals, flags "
            f"and arms, then four kinds fetched")
        both = 2 * n
        batch = pronunciation.BATCH
        row("wikidata pronunciation",
            math.ceil(n / batch) + (len(pronunciation.STATEMENT_PROPS) + 2) * math.ceil(both / batch) + 4
            + math.ceil(both / pronunciation.LABEL_BATCH), pronunciation.PAUSE_SECONDS,
            f"{n} unit items and as many capitals; statements, references, lexemes, terms, labels")
        row("commons listings",
            math.ceil(n / commons.ENTITY_BATCH) + 4 * n + 3 * math.ceil(2 * n / commons.METADATA_BATCH),
            commonsdepicts.PAUSE_SECONDS,
            "claims 50 items a request; at most four searches a unit (its flag's and arms' items, and the unit "
            "with the generic flag and arms items); categories, licence and size of two files a unit")
        row("fotw ids and pages", math.ceil(n / fotw.ID_BATCH) + n, fotw.DELAY_SECONDS,
            "one query per 200 items, then one page a unit if every unit's flag names a page")
    return rows


def estimate_lines(rows: list[dict]) -> list[str]:
    lines = ["country\tsource\tunits\trequests\tminutes\tbasis"]
    for r in rows:
        lines.append(f"{r['country']}\t{r['source']}\t{r['units']}\t{r['requests']}\t{r['seconds'] / 60:.1f}\t{r['basis']}")
    by_source: dict[str, list[int]] = {}
    for r in rows:
        total = by_source.setdefault(r["source"], [0, 0])
        total[0] += r["requests"]
        total[1] += r["seconds"]
    lines += [f"all\t{s}\t\t{t[0]}\t{t[1] / 60:.1f}\tthe nations run one by one" for s, t in by_source.items()]
    return lines


def followup_ratio(mirror: Path | None = None) -> float:
    """Follow-up pages stored per unit page stored, over the second-level cards the mirror holds: what the
    planned units' follow-ups are sized by. 1.0 where the mirror holds none."""
    from . import secondlevel, wikipedia

    mirror = Path(mirror) if mirror else wikipedia.DEST
    second = set(secondlevel.units())
    pages = sum(1 for r in wikipedia.read_tsv(mirror / wikipedia.INDEX_FILE) if r.get("code") in second)
    follow = sum(1 for r in wikipedia.read_tsv(mirror / wikipedia.FOLLOWUP_INDEX_FILE)
                 if r.get("file") and set(r.get("scope", "").split()) & second)
    return follow / pages if pages else 1.0


# ============================================================ the command

def main(argv: list[str] | None = None) -> int:
    import datetime as dt

    ap = argparse.ArgumentParser(prog="python -m src.planned", description=__doc__.split("\n\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--status", action="store_true", help="the table, per nation")
    mode.add_argument("--estimate", action="store_true",
                      help="requests and time per source and nation at each tool's pace; asks nothing")
    mode.add_argument("--list", metavar="ISO3", help="the rows the datasets on disk give for a country")
    mode.add_argument("--pull-codes", nargs="*", metavar="ISO3",
                      help="fill empty code cells from the items' ISO 3166-2 code in Wikidata (the nations named)")
    mode.add_argument("--pull-units", metavar="ISO3", help="add the units of --class in the country from Wikidata")
    ap.add_argument("--table", type=datasets.resolve, default=None, help=f"the planned table (default: the data repo's {TABLE})")
    ap.add_argument("--source", choices=sorted(SOURCES), help="with --list: where the units are listed")
    ap.add_argument("--codes", choices=["ne"], help="with --list --source ovt2: the codes, through the item")
    ap.add_argument("--type", action="append", default=[], metavar="TYPE",
                    help="with --list --source ne: keep the rows of this type_en (repeatable)")
    ap.add_argument("--under", action="append", default=[], metavar="CODE",
                    help="with --list: keep the units whose parent is this code (repeatable)")
    ap.add_argument("--items-only", action="store_true",
                    help="with --list or --pull-units: leave the code cells empty; the units are identified by "
                         "their items")
    ap.add_argument("--class", dest="cls", metavar="QID", help="with --pull-units: the Wikidata class of the tier's units")
    ap.add_argument("--class-of", metavar="QID",
                    help="with --pull-units, in place of --class: a unit of the tier, whose classes (P31) are taken")
    ap.add_argument("--country-item", metavar="QID",
                    help="with --pull-units: the country's Wikidata item (default: the one reports/wikidata.json "
                         "joins the country's code to)")
    ap.add_argument("--without", action="append", default=[], metavar="QID",
                    help="with --pull-units: an item of the class that is no unit of the tier (repeatable)")
    ap.add_argument("--note", default="", help="with --list or --pull-units: a sentence added to every row's #why")
    ap.add_argument("--pulls", type=datasets.resolve, default=PULLS, help="where Wikidata's answers are kept (default: %(default)s)")
    ap.add_argument("--apply", action="store_true", help="write the table; without it a dry run prints the rows")
    args = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    path = args.table or table_path()
    today = dt.date.today().isoformat()
    if args.status or args.estimate:
        units = load(path)
        if args.status:
            print("\n".join(status_lines(units)))
            return 0
        chosen = waiting(units)
        print("\n".join(estimate_lines(estimate(chosen, editions(chosen), followup_ratio()))))
        return 0
    table = load(path) if Path(path).exists() else []
    if args.list:
        if not args.source:
            ap.error("--list needs --source")
        new, notes = list_units(args.list.upper(), args.source, args.codes, args.type, args.under, args.note,
                                items_only=args.items_only)
        table, added = merged(table, new)
    elif args.pull_units:
        if bool(args.cls) == bool(args.class_of):
            ap.error("--pull-units needs --class or --class-of, not both")
        country_item = args.country_item
        if not country_item:
            from . import wikidata

            items = [r.item for r in wikidata.load_report(Path("reports")) if r.code == args.pull_units.upper()]
            if len(items) != 1 or len(items[0]) != 1:
                ap.error(f"reports/wikidata.json joins {args.pull_units.upper()} to no one item: give --country-item")
            country_item = items[0][0]
        new, notes = pull_units(args.pull_units.upper(), args.cls or args.class_of, country_item, args.note,
                                dest=args.pulls, today=today, like=bool(args.class_of), items_only=args.items_only,
                                without=frozenset(args.without))
        table, added = merged(table, new)
    else:
        before = list(table)
        table, notes = pull_codes(table, [w.upper() for w in args.pull_codes], dest=args.pulls, today=today)
        new = added = [now for was, now in zip(before, table) if was != now]
        table = ordered(table)
    for line in notes:
        print(f"  {line}")
    print(render(added), end="")
    print(f"{len(new)} units read, {len(added)} rows {'written' if args.apply else 'to write (dry run; --apply writes)'}"
          f" - {path}")
    if args.apply and added:
        write(path, table)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
