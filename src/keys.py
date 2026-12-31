"""Every key a card is known by: the entity register, the code history, and the key report.

    uv run python -m src.keys                       # the --status summary (reads everything, writes nothing)
    uv run python -m src.keys --write               # reports/keys.tsv
    uv run python -m src.keys --mint [--rev REV] [--apply]          # entities for codes with none
    uv run python -m src.keys --recode OLD NEW --reason "recoded: ..." [--ruling ...] [--evidence ...] [--apply]
    uv run python -m src.keys --retire CODE --reason "defunct: ..." [--ruling ...] [--evidence ...] [--apply]
    uv run python -m src.keys --candidates [--rev REV]              # code changes git history shows

Three things live here, all read-only over every other source.

The entities: ``assets/notes/entities.tsv``
-------------------------------------------

Ruled 2026-10-20 by Jens Nordmark (@nordmarj): **a stable internal master key per entity, with today's
GUIDs frozen.** Columns ``key code guid status #note``:

* ``key`` - a short opaque project key, minted once and never reused: ``T000001``... for a territorial
  card; ``P000001``... for a physical feature, a Physical Feature note, whose code is its Wikidata item
  (``Q4918``) or, with none, its own key, minted from ``assets/notes/physical_features.tsv`` by ``--mint``
  (ruled 2026-12-28 by Jens Nordmark (@nordmarj)); ``C000001``... for a currency, a Currency note (ruled
  2026-12-22 by Jens Nordmark (@nordmarj)), whose code is ``ISO4217:<code>`` or, with no ISO 4217 code, its
  own key, minted from ``assets/notes/currencies.tsv`` by ``--mint``. A key never changes and no row is ever
  deleted, so the next key is always one past the highest. Only their own builds read the ``C`` and ``P`` rows:
  :func:`load_entities` gives the cards' alone unless asked for every row.
* ``code`` - the card's current code. **A code change edits this cell and writes a code-history row**
  (:func:`recode`); the key and the GUID stay.
* ``guid`` - **frozen**: the value :func:`src.notes.derive_guid` gave the code when the row was minted.
  The seed of 2026-10-20 minted every code committed at HEAD, so every GUID is exactly what it was.
  :func:`src.notes.guid_for` reads this column and never recomputes it; a card with no row is refused.
* ``status`` - ``live`` or ``defunct`` (a unit ``defunct.tsv`` lists: rendered, never packaged).

**Same entity is continuity of the unit** (ruled 2026-10-20 by Jens Nordmark (@nordmarj)): renamed,
re-coded, boundary adjusted or ground lost to a new unit keeps its key; a new unit takes a new key;
a unit dissolved or split into equals is retired (``defunct``), its successors new.

The code history: ``assets/notes/code_history.tsv``
---------------------------------------------------

Columns ``old_code new_code date reason ruling evidence #note``, one row per card code ever changed
(approved 2026-10-20 by Jens Nordmark (@nordmarj)). ``reason`` opens with its kind, then ``: `` and
prose: ``recoded`` (the same unit under a new code - the entity row's code moves), ``merged`` (the
old unit's ground went into ``new_code`` with others'), ``split`` (one row per successor) or
``defunct`` (no successor card: ``new_code`` is ``-``). ``ruling`` names who ruled, as every
person-written table does (empty where a policy was followed); ``evidence`` is what the row rests on
(a commit, a table, a measured share). Read strictly (:func:`load_history`): an old code still an
entity's code, a chain that loops, a repeated old code that is not a split, or a ``recoded`` row whose
new code is neither an entity's code nor the old code of a later row is refused - only ``merged``,
``split`` and ``defunct`` rows may name a code that is no card's today.

The backfill of 2026-10-20 starts at the master file's first commit (d80023e, 2026-09-05), the day
every card first had a committed home; :func:`history_candidates` retraces it.

The report: ``reports/keys.tsv``
--------------------------------

One row per entity (the deck's cards, both levels, claimant and de facto cards, and defunct units
flagged), every column built from an existing join on codes or ids, **never a name**:

======================  =====================================================================================
column                  source
======================  =====================================================================================
``key``                 entities.tsv
``code``                entities.tsv (the card's current code)
``guid``                entities.tsv (frozen; equal to :func:`src.notes.guid_for`)
``card``                ``deck``, or ``defunct`` for a unit in ``assets/notes/defunct.tsv``
``level``               ``0`` or ``1``, from the code's shape (:func:`src.unitcodes.is_country`)
``kind``                ``country``, ``de-facto`` (``boundaries.NE_BREAKAWAY_UNITS``), ``antarctic``
                        (``boundaries.ANTARCTIC_SECTORS``); ``subdivision``, ``claimant``
                        (``boundaries.CLAIMANT_UNITS``), ``carved`` (``boundaries.GADM_CARVED``,
                        ``GADM_DIVIDED``, ``GADM_JOINED``)
``parent``              a subdivision's country (:func:`src.notedata.country_of`); empty at level 0
``dataset``             the dataset drawing the card: level 0 ``level0_sources.toml``; level 1
                        ``defunct_drawn_by`` for a defunct unit, ``recipe`` for a claimant card, else
                        ``subdivision_sources.toml``
``iso3166_1Alpha2``     :func:`src.unitcodes.generated` - exactly the note fields
``iso3166_1Alpha3``     the same
``iso3166_1Numeric``    the same
``iso3166_2``           the same (a ruled code, the card's own registered code, else the agreed key)
``crosswalk_key``       ``reports/crosswalk.json``'s ``key`` for a GADM-coded card (only those are matched)
``crosswalk_verdict``   its ``key_verdict``: ``agreed``, ``one-source``, ``disagreed``, ``no-key``
``crosswalk_from``      its ``key_from``: the datasets giving that key, space-separated
``iso_candidate``       the ISO 3166-2 code the card could be re-keyed to: ``iso3166_2`` where it differs
                        from the card's code
``iso_candidate_basis`` ``agreed`` / ``confirmed`` (``crosswalk.CONFIRMED_KEYS``) / ``ruled``
                        (``unitcodes.RULED_CODES``)
``gadm_unit``           per dataset: the unit ``reports/connections.json`` gives the card - its own unit in
``gadm_match``          the dataset that draws it (``own``), else the counterpart the geometry comparison
``ne_unit``             calls ``same`` or ``redrawn`` (``<verdict> <share>/<share back>``); a best match that
``ne_adm1_code``        does not draw the same unit gives no unit, its verdict and ``best <unit>`` in the
``ne_match``            match column; a dataset with no units for the country says ``missing: <reason>``.
``gb_unit``             Units are as the comparison keys them: GADM's GID; Natural Earth's ISO code, else
``gb_match``            its ``adm1_code`` (``ne_adm1_code``: the raw rows' ``adm1_code``, several where the
``ovt_region``          reader dissolved repeated codes); geoBoundaries' ``shapeISO``, else ``shapeID``;
``ovt_division``        Overture's region code (``ovt_region``) and division id(s) (``ovt_division``, read
``ovt_match``           from the pinned mirror, ``overture.RELEASE``); COD-AB's P-code (through
``cod_unit``            ``boundaries.CODAB_CODES``); the World Bank's ``ADM1CD_c`` (through
``cod_match``           ``boundaries.WORLDBANK_CODES``). Level 0 has no first-level unit: all empty.
``wb_unit``
``wb_match``
``wikidata``            ``reports/wikidata.json``: the ``item`` of the record with this ``code``
``geonames``            ``data/geonames/codes.tsv``: ``region_geonameids`` (GeoNames' own ``wkdt`` / ``link``
                        rows, :mod:`src.geonames`)
``capital_wikidata``    ``data/geonames/codes.tsv``: ``capital_items`` (the region item's ``P36``)
``capital_geonames``    ``data/geonames/codes.tsv``: ``capital_geonameids``
``fotw``                Flags of the World pages: ``data/fotw/index.tsv``'s ``codes`` join, and
                        ``assets/notes/fotw_links.tsv``'s usable rows
``hotw``                Heraldry of the World titles: ``data/hotw/index.tsv`` and ``assets/notes/hotw_links.tsv``
``vexilla``             Vexilla Mundi pages: ``data/vexilla/index.tsv``'s country pages for a level-0 card
                        (its ``iso3`` join; a list page joins a country, never a unit) and
                        ``assets/notes/vexilla_links.tsv``'s usable rows
``former_codes``        every code ``code_history.tsv`` leads to this one, oldest first
======================  =====================================================================================

Several values in a cell are ``" | "``-separated, as ``codes.tsv`` writes them.
"""

from __future__ import annotations

import argparse
import collections
import csv
import datetime as _dt
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Iterable, Mapping
from . import datasets
from .codes import CURRENCY_CODE_RE, CURRENCY_KEY_RE, currency_code

ROOT = Path(__file__).resolve().parents[1]
NOTES_DIR = datasets.tables()
# The tables' path inside the generator's own history: its files until 2026-11-18, its submodule until 2026-11-23.
NOTES_REL = Path("assets/notes")
ENTITIES_FILE = NOTES_DIR / "entities.tsv"
HISTORY_FILE = NOTES_DIR / "code_history.tsv"
NOTES_FILE = NOTES_DIR / "regions.tsv"
DEFUNCT_FILE = NOTES_DIR / "defunct.tsv"
# The second-level cards (`src/secondlevel.py`): live cards whether or not regions.tsv has a row for them yet.
SECOND_LEVEL_FILE = NOTES_DIR / "second_level_units.tsv"
REPORT = Path("reports/keys.tsv")

ENTITY_COLUMNS = ("key", "code", "guid", "status", "#note")
LIVE, DEFUNCT = "live", "defunct"
STATUSES = (LIVE, DEFUNCT)
# A physical feature's entity (`P000001`..., the letter reserved 2026-10-20 and used since 2026-12-28, both ruled by Jens
# Nordmark (@nordmarj)): one per Physical Feature note, its code the feature's Wikidata item (`Q4918`) or, where it has
# none, its own key. It is no card either.
TERRITORIAL, PHYSICAL = "T", "P"
# The currencies (ruled 2026-12-22 by Jens Nordmark (@nordmarj)): one entity per Currency note, `C000001`..., in the
# same register. Its code is `ISO4217:<code>` (`codes.currency_code`), or, for a currency with no ISO 4217 code, its
# own key. A currency is no card: every reader of the cards' entities gets the T and P rows only (`load_entities`).
CURRENCY = "C"
KEY_DIGITS = 6
KEY_RE = re.compile(rf"^[{TERRITORIAL}{PHYSICAL}{CURRENCY}]\d{{{KEY_DIGITS}}}$")
CURRENCIES_FILE = NOTES_DIR / "currencies.tsv"
FEATURES_FILE = NOTES_DIR / "physical_features.tsv"
WIKIDATA_RE = re.compile(r"^Q[1-9][0-9]*$")

HISTORY_COLUMNS = ("old_code", "new_code", "date", "reason", "ruling", "evidence", "#note")
RECODED, MERGED, SPLIT = "recoded", "merged", "split"
KINDS = (RECODED, MERGED, SPLIT, DEFUNCT)
GONE = "-"                                 # new_code of a defunct row: no successor card
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CODE_RE = re.compile(r"^[A-Za-z0-9._-]+$")

SEP = " | "
DATASETS = ("gadm", "ne", "gb", "ovt", "cod", "wb")
OWN = "own"
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
ISO_SHAPE = re.compile(r"^[A-Z]{2}-[A-Z0-9]+$")

REPORT_COLUMNS = (
    "key", "code", "guid", "card", "level", "kind", "parent", "dataset",
    "iso3166_1Alpha2", "iso3166_1Alpha3", "iso3166_1Numeric", "iso3166_2",
    "crosswalk_key", "crosswalk_verdict", "crosswalk_from", "iso_candidate", "iso_candidate_basis",
    "gadm_unit", "gadm_match", "ne_unit", "ne_adm1_code", "ne_match", "gb_unit", "gb_match",
    "ovt_region", "ovt_division", "ovt_match", "cod_unit", "cod_match", "wb_unit", "wb_match",
    "wikidata", "geonames", "capital_wikidata", "capital_geonames", "fotw", "hotw", "vexilla",
    "former_codes",
)


class KeysError(ValueError):
    """A committed table that does not read; ``problems`` lists every one at once."""

    def __init__(self, path, problems: list[str]) -> None:
        self.problems = problems
        super().__init__(f"{path}: {len(problems)} problem(s):\n  " + "\n  ".join(problems))


# ===================================================================================== table plumbing

def _read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    text = Path(path).read_text(encoding="utf-8-sig")
    return _parse_tsv(text)


def _parse_tsv(text: str) -> tuple[list[str], list[dict[str, str]]]:
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines:
        return [], []
    header = lines[0].split("\t")
    rows = []
    for line in lines[1:]:
        cells = line.split("\t")
        cells += [""] * (len(header) - len(cells))
        rows.append({h: c.strip() for h, c in zip(header, cells)})
    return header, rows


def _render_tsv(columns: Iterable[str], rows: Iterable[Mapping[str, str]]) -> str:
    columns = list(columns)
    out = ["\t".join(columns)]
    for row in rows:
        cells = [str(row.get(c, "") or "") for c in columns]
        for c in cells:
            if "\t" in c or "\n" in c or "\r" in c:
                raise ValueError(f"a cell may not hold a tab or a newline: {c!r}")
        out.append("\t".join(cells))
    return "\n".join(out) + "\n"


def _write_table(path: Path, columns, rows) -> None:
    from . import safewrite

    Path(path).parent.mkdir(parents=True, exist_ok=True)
    safewrite.write_text(Path(path), _render_tsv(columns, rows), encoding="utf-8-sig")


# ======================================================================================== entities

@dataclass(frozen=True)
class Entity:
    key: str
    code: str
    guid: str
    status: str
    note: str = ""

    def row(self) -> dict[str, str]:
        return {"key": self.key, "code": self.code, "guid": self.guid, "status": self.status, "#note": self.note}


def parse_entities(text: str, path: Path | str = ENTITIES_FILE) -> list[Entity]:
    """The table, strictly: every problem at once. Keys, codes and GUIDs are each unique."""
    header, rows = _parse_tsv(text)
    problems: list[str] = []
    if tuple(header) != ENTITY_COLUMNS:
        raise KeysError(path, [f"header is {header}, expected {list(ENTITY_COLUMNS)}"])
    out: list[Entity] = []
    seen: dict[str, dict[str, int]] = {"key": {}, "code": {}, "guid": {}}
    for n, row in enumerate(rows, start=2):
        e = Entity(row["key"], row["code"], row["guid"], row["status"], row.get("#note", ""))
        if not KEY_RE.match(e.key):
            problems.append(f"line {n}: key {e.key!r} is not {TERRITORIAL}/{PHYSICAL}/{CURRENCY} and {KEY_DIGITS} "
                            "digits")
        elif is_currency(e):
            if not (CURRENCY_CODE_RE.match(e.code) or e.code == e.key):
                problems.append(f"line {n}: a currency's code {e.code!r} is neither ISO4217:<code> nor its own key")
        elif is_feature(e):
            if not (WIKIDATA_RE.match(e.code) or e.code == e.key):
                problems.append(f"line {n}: a physical feature's code {e.code!r} is neither a Wikidata item nor its own key")
        elif not e.code or not CODE_RE.match(e.code) or CURRENCY_KEY_RE.match(e.code):
            problems.append(f"line {n}: code {e.code!r} is not a code")
        if not e.guid:
            problems.append(f"line {n}: no guid")
        if e.status not in STATUSES:
            problems.append(f"line {n}: status {e.status!r} is not one of {', '.join(STATUSES)}")
        for column, value in (("key", e.key), ("code", e.code), ("guid", e.guid)):
            if value in seen[column]:
                problems.append(f"line {n}: {column} {value!r} repeats line {seen[column][value]}")
            else:
                seen[column][value] = n
        out.append(e)
    if problems:
        raise KeysError(path, problems)
    return out


def is_currency(entity: Entity) -> bool:
    return entity.key.startswith(CURRENCY)


def is_feature(entity: Entity) -> bool:
    return entity.key.startswith(PHYSICAL)


def is_card(entity: Entity) -> bool:
    """A region's entity, the only kind the readers of the cards' codes know."""
    return entity.key.startswith(TERRITORIAL)


def load_entities(path: Path | None = None, every: bool = False) -> list[Entity]:
    """The cards' entities (``T`` keys); ``every`` adds the currencies' (``C``) and the physical features' (``P``), as a
    writer of the table and those notes' own builds read it. Every row is checked either way."""
    path = Path(path) if path else ROOT / ENTITIES_FILE
    entities = parse_entities(path.read_text(encoding="utf-8-sig"), path)
    return entities if every else [e for e in entities if is_card(e)]


def currency_entities(path: Path | None = None) -> list[Entity]:
    """The currencies' entities (``C`` keys) alone."""
    return [e for e in load_entities(path, every=True) if is_currency(e)]


_GUID_CACHE: dict[str, tuple[tuple[int, int], dict[str, str]]] = {}


def entity_guids(path: Path | None = None) -> dict[str, str]:
    """``code -> frozen GUID`` from the entity table, re-read only when the file changes."""
    path = Path(path) if path else ROOT / ENTITIES_FILE
    stat = path.stat()
    stamp = (stat.st_mtime_ns, stat.st_size)
    cached = _GUID_CACHE.get(str(path))
    if cached and cached[0] == stamp:
        return cached[1]
    table = {e.code: e.guid for e in load_entities(path)}
    _GUID_CACHE[str(path)] = (stamp, table)
    return table


def write_entities(path: Path, entities: list[Entity]) -> None:
    """Write the whole register. Refused where a key the file holds would be dropped: no row is ever deleted (and a
    list read without ``every`` lacks the currencies and the physical features)."""
    if Path(path).exists():
        held = {e.key for e in parse_entities(Path(path).read_text(encoding="utf-8-sig"), path)}
        dropped = sorted(held - {e.key for e in entities})
        if dropped:
            raise ValueError(f"writing {path} would drop {len(dropped)} row(s), e.g. {dropped[:5]}: no row is deleted")
    _write_table(path, ENTITY_COLUMNS, (e.row() for e in entities))


def next_key(entities: Iterable[Entity], prefix: str = TERRITORIAL) -> str:
    """One past the highest key of the prefix ever minted: a key is never reused."""
    numbers = [int(e.key[1:]) for e in entities if e.key.startswith(prefix)]
    return f"{prefix}{(max(numbers) if numbers else 0) + 1:0{KEY_DIGITS}d}"


def mint(entities: list[Entity], codes: Mapping[str, str], note: str = "") -> list[Entity]:
    """New rows for the codes (``code -> status``) no entity holds, in code order; existing rows untouched.

    The GUID is :func:`src.notes.derive_guid`'s value now, and frozen from here on.
    """
    from .notes import derive_guid

    held = {e.code for e in entities}
    out: list[Entity] = []
    current = list(entities)
    for code in sorted(c for c in codes if c not in held):
        status = codes[code]
        if status not in STATUSES:
            raise ValueError(f"{code}: status {status!r} is not one of {', '.join(STATUSES)}")
        entity = Entity(next_key(current), code, derive_guid(code), status, note)
        current.append(entity)
        out.append(entity)
    guids = collections.Counter(e.guid for e in current)
    clash = sorted(e.code for e in out if guids[e.guid] > 1)
    if clash:
        raise ValueError(f"minting would repeat an existing GUID: {' '.join(clash)}")
    return out


def currency_entity_code(row: Mapping[str, str]) -> str | None:
    """A currency table row's code in the register: ``ISO4217:<code>`` for an ISO 4217 code, None for a currency with
    none (``-``, empty, or a code its ``codeStatus`` marks unofficial), whose code is the key it is minted."""
    code, status = (row.get("code") or "").strip(), (row.get("codeStatus") or "").strip()
    if code in ("", "-") or status:
        return None
    return currency_code(code)


def mint_currencies(entities: list[Entity], rows: list[Mapping[str, str]], note: str = "") -> tuple[list[Entity],
                                                                                                    list[str]]:
    """New ``C`` rows for the currency table's rows with no key, and the key each row has after: ``(new rows, keys in
    the table's row order)``. Existing rows untouched; a key is never reused.

    The ISO-coded currencies are minted in code order, then those with no ISO 4217 code in the table's order, each
    taking its key as its code. A row's key must be a currency entity's, and an ISO-coded row's that entity's code; a
    row without a key whose ISO code an entity already holds is refused, not minted twice. The GUID is
    :func:`src.notes.derive_guid`'s value of the code, frozen from here on."""
    from .notes import derive_guid

    by_key = {e.key: e for e in entities}
    by_code = {e.code: e for e in entities}
    problems: list[str] = []
    for n, row in enumerate(rows, start=2):
        key, code = (row.get("key") or "").strip(), currency_entity_code(row)
        if key:
            held = by_key.get(key)
            if held is None or not is_currency(held):
                problems.append(f"line {n}: key {key!r} is no currency entity's")
            elif held.code != (code or key):
                problems.append(f"line {n}: {key} is {held.code} in the register, not {code or key}")
        elif code and code in by_code:
            problems.append(f"line {n}: {code} is already {by_code[code].key}'s; write its key in the row")
    codes = [currency_entity_code(r) for r in rows if not (r.get("key") or "").strip()]
    if len([c for c in codes if c]) != len({c for c in codes if c}):
        problems.append("an ISO 4217 code is on two rows without a key")
    if problems:
        raise ValueError("; ".join(problems))
    order = sorted((i for i, r in enumerate(rows) if not (r.get("key") or "").strip() and currency_entity_code(r)),
                   key=lambda i: currency_entity_code(rows[i]))
    order += [i for i, r in enumerate(rows) if not (r.get("key") or "").strip() and not currency_entity_code(r)]
    current, new = list(entities), []
    keys_after = [(r.get("key") or "").strip() for r in rows]
    for i in order:
        key = next_key(current, CURRENCY)
        code = currency_entity_code(rows[i]) or key
        entity = Entity(key, code, derive_guid(code), LIVE, note)
        current.append(entity)
        new.append(entity)
        keys_after[i] = key
    guids = collections.Counter(e.guid for e in current)
    clash = sorted(e.code for e in new if guids[e.guid] > 1)
    if clash:
        raise ValueError(f"minting would repeat an existing GUID: {' '.join(clash)}")
    return new, keys_after


def mint_features(entities: list[Entity], rows: list[Mapping[str, str]], note: str = "") -> tuple[list[Entity], list[str]]:
    """New ``P`` rows for the physical features' table's rows with no key, in the table's order, and the key each row has
    after: ``(new rows, keys in the table's row order)``. A row's code is its Wikidata item, ``-`` where it has none,
    and then its key is its code. A key is never reused; a row without one whose item an entity holds is refused."""
    from .notes import derive_guid

    by_key, by_code = {e.key: e for e in entities}, {e.code: e for e in entities}
    problems: list[str] = []
    current, new, keys_after = list(entities), [], []
    for n, row in enumerate(rows, start=2):
        key, code = (row.get("key") or "").strip(), (row.get("code") or "").strip()
        if key:
            held = by_key.get(key)
            if held is None or not is_feature(held):
                problems.append(f"line {n}: key {key!r} is no physical feature's")
            elif held.code != (key if code == "-" else code):
                problems.append(f"line {n}: {key} is {held.code} in the register, not {code}")
            keys_after.append(key)
            continue
        if code != "-" and not WIKIDATA_RE.match(code):
            problems.append(f"line {n}: code {code!r} is neither a Wikidata item nor `-`")
        elif code in by_code:
            problems.append(f"line {n}: {code} is already {by_code[code].key}'s; write its key in the row")
        key = next_key(current, PHYSICAL)
        code = key if code == "-" else code
        entity = Entity(key, code, derive_guid(code), LIVE, note)
        by_code[code] = entity
        current.append(entity)
        new.append(entity)
        keys_after.append(key)
    guids = collections.Counter(e.guid for e in current)
    problems += [f"{e.code}: its GUID repeats an existing one" for e in new if guids[e.guid] > 1]
    if problems:
        raise ValueError("; ".join(problems))
    return new, keys_after


def fill_keys(path: Path, keys_after: list[str]) -> int:
    """Write each minted key into its row's empty ``key`` cell of the currency or the features' table, and nothing else: every other
    byte of the file stays. Returns the number of cells written."""
    from . import safewrite

    text = Path(path).read_text(encoding="utf-8-sig")
    lines = text.split("\n")
    header = lines[0].split("\t")
    if header[0] != "key":
        raise ValueError(f"{path}: the first column is {header[0]!r}, not 'key'")
    body = [i for i, line in enumerate(lines[1:], start=1) if line.strip()]
    if len(body) != len(keys_after):
        raise ValueError(f"{path}: {len(body)} rows, {len(keys_after)} keys")
    written = 0
    for i, key in zip(body, keys_after):
        cells = lines[i].split("\t")
        if cells[0].strip():
            if cells[0].strip() != key:
                raise ValueError(f"{path} line {i + 1}: holds {cells[0]!r}, not {key!r}")
            continue
        cells[0] = key
        lines[i] = "\t".join(cells)
        written += 1
    if written:
        safewrite.write_text(Path(path), "\n".join(lines), encoding="utf-8-sig")
    return written


def recode(entities: list[Entity], history: list[dict[str, str]], old: str, new: str, reason: str,
           ruling: str = "", evidence: str = "", date: str | None = None) -> tuple[list[Entity], dict[str, str]]:
    """The entity ``old`` continues as ``new``: its ``code`` moves, its key and GUID stay, and a
    ``recoded`` history row says so. Refused where ``old`` has no row or ``new`` already has one."""
    by_code = {e.code: e for e in entities}
    problems = []
    if old not in by_code:
        problems.append(f"{old} has no entity row")
    if new in by_code:
        problems.append(f"{new} is already {by_code[new].key}'s code")
    if not CODE_RE.match(new or ""):
        problems.append(f"{new!r} is not a code")
    if kind_of(reason) != RECODED:
        problems.append(f"a recode's reason opens with `{RECODED}:` (got {reason!r})")
    if any(r["old_code"] == new for r in history):
        problems.append(f"{new} is already a former code in the history; reusing it would loop")
    if not evidence.strip():
        problems.append("a recode needs --evidence")
    if problems:
        raise ValueError("; ".join(problems))
    updated = [replace(e, code=new) if e.code == old else e for e in entities]
    row = {"old_code": old, "new_code": new, "date": date or _dt.date.today().isoformat(), "reason": reason,
           "ruling": ruling, "evidence": evidence, "#note": f"entity {by_code[old].key}"}
    return updated, row


def retire(entities: list[Entity], code: str, reason: str, ruling: str = "", evidence: str = "",
           new_code: str = GONE, date: str | None = None) -> tuple[list[Entity], dict[str, str] | None]:
    """Mark an entity ``defunct``. A ``merged``/``split``/``defunct`` reason also writes its history row;
    a unit that left the deck with its code unchanged (moved to defunct.tsv) needs none: pass ``reason=""``."""
    by_code = {e.code: e for e in entities}
    if code not in by_code:
        raise ValueError(f"{code} has no entity row")
    if by_code[code].status == DEFUNCT:
        raise ValueError(f"{code} is already defunct")
    updated = [replace(e, status=DEFUNCT) if e.code == code else e for e in entities]
    if not reason:
        return updated, None
    if kind_of(reason) not in (MERGED, SPLIT, DEFUNCT):
        raise ValueError(f"a retirement's reason opens with merged:, split: or defunct: (got {reason!r})")
    if not evidence.strip():
        raise ValueError("a retirement with a history row needs --evidence")
    row = {"old_code": code, "new_code": new_code, "date": date or _dt.date.today().isoformat(),
           "reason": reason, "ruling": ruling, "evidence": evidence, "#note": f"entity {by_code[code].key} retired"}
    return updated, row


# ==================================================================================== code history

def kind_of(reason: str) -> str:
    return (reason or "").split(":", 1)[0].strip()


def parse_history(text: str, entities: Mapping[str, str], path: Path | str = HISTORY_FILE) -> list[dict[str, str]]:
    """The code history, strictly (see the module docstring); every problem at once.

    ``entities`` is ``code -> status`` (:func:`statuses`): an old code may not be a live entity's code
    (a defunct one may: a retired unit keeps its code), and a ``recoded`` row lands on an entity's code.
    """
    header, rows = _parse_tsv(text)
    if tuple(header) != HISTORY_COLUMNS:
        raise KeysError(path, [f"header is {header}, expected {list(HISTORY_COLUMNS)}"])
    codes = set(entities)
    live = {c for c, st in entities.items() if st == LIVE}
    problems: list[str] = []
    olds = collections.defaultdict(list)
    for n, row in enumerate(rows, start=2):
        old, new, kind = row["old_code"], row["new_code"], kind_of(row["reason"])
        olds[old].append((n, kind))
        if not CODE_RE.match(old):
            problems.append(f"line {n}: old_code {old!r} is not a code")
        if new != GONE and not CODE_RE.match(new):
            problems.append(f"line {n}: new_code {new!r} is not a code")
        if old == new:
            problems.append(f"line {n}: {old} changes to itself")
        if not DATE_RE.match(row["date"]):
            problems.append(f"line {n}: date {row['date']!r} is not YYYY-MM-DD")
        if kind not in KINDS:
            problems.append(f"line {n}: reason must open with one of {', '.join(KINDS)} (got {row['reason']!r})")
        if (new == GONE) != (kind == DEFUNCT):
            problems.append(f"line {n}: new_code `-` belongs to a defunct row and a defunct row only")
        if not row["evidence"]:
            problems.append(f"line {n}: no evidence")
        if old in live:
            problems.append(f"line {n}: old code {old} is still a live entity's code")
    for old, uses in olds.items():
        if len(uses) > 1 and any(k != SPLIT for _, k in uses):
            problems.append(f"lines {', '.join(str(n) for n, _ in uses)}: {old} changes more than once, "
                            "which only a split may do")
    later_olds = set(olds)
    for n, row in enumerate(rows, start=2):
        new, kind = row["new_code"], kind_of(row["reason"])
        if kind == RECODED and new not in codes and new not in later_olds:
            problems.append(f"line {n}: {row['old_code']} -> {new}, a code that is no card's and no later "
                            f"row's old code (only merged, split or defunct may name one)")
    edges = collections.defaultdict(set)
    for row in rows:
        if row["new_code"] != GONE:
            edges[row["old_code"]].add(row["new_code"])
    for start in sorted(edges):
        stack, seen = list(edges[start]), set()
        while stack:
            node = stack.pop()
            if node == start:
                problems.append(f"{start}: the history loops back to it")
                break
            if node not in seen:
                seen.add(node)
                stack.extend(edges.get(node, ()))
    if problems:
        raise KeysError(path, problems)
    return rows


def statuses(entities: Iterable[Entity]) -> dict[str, str]:
    return {e.code: e.status for e in entities}


def load_history(path: Path | None = None, entities: Mapping[str, str] | None = None) -> list[dict[str, str]]:
    path = Path(path) if path else ROOT / HISTORY_FILE
    if entities is None:
        entities = statuses(load_entities(path.parent / ENTITIES_FILE.name))
    return parse_history(path.read_text(encoding="utf-8-sig"), entities, path)


def write_history(path: Path, rows: list[dict[str, str]]) -> None:
    _write_table(path, HISTORY_COLUMNS, rows)


def former_codes(history: list[dict[str, str]]) -> dict[str, list[str]]:
    """``code -> every code that leads to it``, transitively, oldest change first."""
    into = collections.defaultdict(list)
    for row in history:
        if row["new_code"] != GONE:
            into[row["new_code"]].append(row)
    out: dict[str, list[str]] = {}
    for code in list(into):
        found: list[tuple[str, str]] = []
        stack, seen = [code], {code}
        while stack:
            for row in into.get(stack.pop(), ()):
                if row["old_code"] not in seen:
                    seen.add(row["old_code"])
                    found.append((row["date"], row["old_code"]))
                    stack.append(row["old_code"])
        out[code] = [c for _, c in sorted(found)]
    return out


# ========================================================================================== sources

def _split(value: str) -> list[str]:
    return [v.strip() for v in re.split(r"\s*\|\s*", value or "") if v.strip()]


def _join(values: Iterable[str]) -> str:
    seen: list[str] = []
    for v in values:
        if v and v not in seen:
            seen.append(v)
    return SEP.join(seen)


def card_tables(rev: str | None = None, root: Path = ROOT) -> dict[str, str]:
    """``code -> live|defunct`` from regions.tsv, second_level_units.tsv and defunct.tsv: the working tree, or a git
    revision."""
    def text(path: Path) -> str:
        if rev is None:
            p = root / path
            return p.read_text(encoding="utf-8-sig") if p.exists() else ""
        return _show_at(root, rev, path)

    codes: dict[str, str] = {}
    for path, status in ((NOTES_FILE, LIVE), (SECOND_LEVEL_FILE, LIVE), (DEFUNCT_FILE, DEFUNCT)):
        _, rows = _parse_tsv(text(path))
        for row in rows:
            code = row.get("code", "").strip()
            if code and not code.startswith("#"):
                codes[code] = status
    return codes


def _usable_links(path: Path) -> dict[str, list[str]]:
    if not path.exists():
        return {}
    out = collections.defaultdict(list)
    for row in _read_tsv(path)[1]:
        if row.get("confidence") in ("high", "medium") and row.get("code") and row.get("page"):
            out[row["code"]].append(row["page"])
    return out


@dataclass
class Sources:
    """Everything the report joins, loaded once; every field optional so a test can pass a fixture."""

    connections: dict = field(default_factory=dict)
    crosswalk: dict[str, dict] = field(default_factory=dict)      # code -> match
    keys: dict[str, str] = field(default_factory=dict)            # unitcodes.load_keys
    wikidata: dict[str, list[str]] = field(default_factory=dict)
    geonames: dict[str, dict[str, str]] = field(default_factory=dict)
    fotw: dict[str, list[str]] = field(default_factory=dict)
    hotw: dict[str, list[str]] = field(default_factory=dict)
    vexilla: dict[str, list[str]] = field(default_factory=dict)
    subdivision_default: str = "gadm"
    subdivision_sources: dict[str, str] = field(default_factory=dict)
    level0_source: object = None                                    # code -> dataset
    drawn_by: dict[str, str] = field(default_factory=dict)          # defunct.tsv
    ne_adm1: dict[str, list[str]] = field(default_factory=dict)     # NE unit key -> adm1_codes
    ovt_divisions: dict[str, list[str]] = field(default_factory=dict)  # region -> division ids
    ovt_units_of: dict[str, tuple[str, ...]] = field(default_factory=dict)  # our code -> Overture unit keys
    history: list[dict[str, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)                  # what could not be read


def load_sources(root: Path = ROOT, overture: bool = True) -> Sources:
    """Every source from disk; one that is absent is recorded in ``notes`` and left empty."""
    from . import config, crosswalk, defunct, level0, unitcodes

    s = Sources()
    reports = root / "reports"
    if (reports / "connections.json").exists():
        s.connections = json.loads((reports / "connections.json").read_text(encoding="utf-8"))
    else:
        s.notes.append("reports/connections.json absent: no dataset units")
    if (reports / "crosswalk.json").exists():
        matches = json.loads((reports / "crosswalk.json").read_text(encoding="utf-8")).get("matches", [])
        s.crosswalk = {m["code"]: m for m in matches if m.get("code")}
        s.keys = unitcodes.load_keys(reports) or {}
    else:
        s.notes.append("reports/crosswalk.json absent: no crosswalk keys")
    if (reports / "wikidata.json").exists():
        records = json.loads((reports / "wikidata.json").read_text(encoding="utf-8")).get("records", [])
        wd = collections.defaultdict(list)
        for r in records:
            for item in r.get("item") or ():
                if item not in wd[r["code"]]:
                    wd[r["code"]].append(item)
        s.wikidata = dict(wd)
    else:
        s.notes.append("reports/wikidata.json absent: no Wikidata items")
    geonames = datasets.under(root, "data/geonames/codes.tsv")
    if geonames.exists():
        s.geonames = {r["code"]: r for r in _read_tsv(geonames)[1]}
    else:
        s.notes.append("data/geonames/codes.tsv absent: no GeoNames ids")
    s.fotw = _store_joins(datasets.under(root, "data/fotw/index.tsv"), "page", _usable_links(datasets.under(root, "assets/notes/fotw_links.tsv")))
    s.hotw = _store_joins(datasets.under(root, "data/hotw/index.tsv"), "title", _usable_links(datasets.under(root, "assets/notes/hotw_links.tsv")))
    s.vexilla = _vexilla_joins(datasets.under(root, "data/vexilla/index.tsv"), _usable_links(datasets.under(root, "assets/notes/vexilla_links.tsv")))
    s.subdivision_default, s.subdivision_sources = config.load_subdivision_sources(root / "subdivision_sources.toml")
    s.level0_source = level0.load(root / level0.DEFAULT_FILE).source
    s.drawn_by = defunct.drawn_by(root / NOTES_FILE)
    s.ne_adm1 = _ne_adm1_codes(datasets.under(root, "data/boundaries"))
    if overture:
        try:
            s.ovt_divisions, s.ovt_units_of = _overture_index()
        except Exception as error:   # the mirror absent or half-pulled: say so, never guess
            s.notes.append(f"Overture mirror not read ({type(error).__name__}: {error}): no division ids")
    else:
        s.notes.append("Overture mirror not read (--no-overture): no division ids")
    history = root / HISTORY_FILE
    if history.exists():
        s.history = load_history(history)
    return s


def _store_joins(index: Path, column: str, links: dict[str, list[str]]) -> dict[str, list[str]]:
    out = collections.defaultdict(list)
    if index.exists():
        for row in _read_tsv(index)[1]:
            for code in (row.get("codes") or "").split():
                if row.get(column) and row.get("mapped_by") != "not-current":
                    out[code].append(row[column])
    for code, pages in links.items():
        out[code].extend(pages)
    return {code: sorted(set(pages)) for code, pages in out.items()}


def _vexilla_joins(index: Path, links: dict[str, list[str]]) -> dict[str, list[str]]:
    out = collections.defaultdict(list)
    if index.exists():
        for row in _read_tsv(index)[1]:
            if row.get("kind") == "country" and row.get("iso3") and row.get("mapped_by") not in ("", "none", "conflict"):
                out[row["iso3"]].append(row["page"])
    for code, pages in links.items():
        out[code].extend(pages)
    return {code: sorted(set(pages)) for code, pages in out.items()}


def _ne_adm1_codes(data_dir: Path) -> dict[str, list[str]]:
    """Natural Earth unit key (``iso3166_2.current`` of its ISO code) -> the raw rows' ``adm1_code``s."""
    shp = data_dir / "ne_10m_admin_1_states_provinces" / "ne_10m_admin_1_states_provinces.shp"
    if not shp.exists():
        return {}
    import pyogrio

    from . import iso3166_2

    table = pyogrio.read_dataframe(shp, columns=["iso_3166_2", "adm1_code"], read_geometry=False)
    out = collections.defaultdict(list)
    for iso, adm1 in zip(table["iso_3166_2"], table["adm1_code"]):
        code = iso3166_2.current(str(iso).strip().upper()) if iso else ""
        if code and adm1:
            out[code].append(str(adm1))
        if adm1:
            out[str(adm1)].append(str(adm1))
    return {k: sorted(set(v)) for k, v in out.items()}


def _overture_index() -> tuple[dict[str, list[str]], dict[str, tuple[str, ...]]]:
    """From the pinned mirror: region code -> division id(s), and our assigned codes -> unit keys."""
    import duckdb

    from . import overture
    from .boundaries import OVERTURE_ASSIGNED_CODES

    area = overture.parquet_glob("division_area")
    division = overture.parquet_glob("division")
    con = duckdb.connect()
    rows = con.execute(
        f"""SELECT a.country, a.region, a.division_id, d.wikidata
            FROM read_parquet('{area}') a JOIN read_parquet('{division}') d ON d.id = a.division_id
            WHERE a.subtype = 'region' AND a.is_land""").fetchall()
    con.close()
    divisions = collections.defaultdict(set)
    items = collections.defaultdict(set)
    for country, region, division_id, qid in rows:
        unit = region or division_id
        divisions[unit].add(str(division_id))
        if qid:
            items[(country, unit)].add(str(qid))
    items_of = {k: tuple(sorted(v)) for k, v in sorted(items.items())}
    units_of = overture.assigned_units(OVERTURE_ASSIGNED_CODES, items_of)
    return {k: sorted(v) for k, v in divisions.items()}, units_of


# ========================================================================================== the report

def kind_and_dataset(code: str, card: str, s: Sources) -> tuple[str, str, str]:
    """``(level, kind, dataset)`` of a card."""
    from . import boundaries, unitcodes

    if unitcodes.is_country(code):
        kind = ("de-facto" if code in boundaries.NE_BREAKAWAY_UNITS else
                "antarctic" if code in boundaries.ANTARCTIC_SECTORS else "country")
        return "0", kind, (s.level0_source(code) if s.level0_source else "")
    kind = ("claimant" if code in boundaries.CLAIMANT_UNITS else
            "carved" if code in boundaries.GADM_CARVED or code in boundaries.GADM_DIVIDED
            or code in boundaries.GADM_JOINED else "subdivision")
    if card == DEFUNCT and code in s.drawn_by:
        return "1", kind, s.drawn_by[code]
    if kind == "claimant":
        return "1", kind, "recipe"
    if code in boundaries.TIER_UNITS:      # a second tier on the level, drawn from its own dataset
        return "1", kind, boundaries.TIER_UNITS[code]
    from . import secondlevel

    if secondlevel.is_unit(code):          # a second-level card, drawn from its tier's dataset
        return "2", kind, secondlevel.units()[code].dataset
    from .notedata import country_of

    return "1", kind, s.subdivision_sources.get(country_of(code), s.subdivision_default)


def own_unit(code: str, iso3: str, dataset: str, s: Sources) -> tuple[str | None, str]:
    """The unit the drawing dataset gives the card, and why there is none where there is none."""
    from . import boundaries, connections
    from . import secondlevel

    if secondlevel.is_unit(code):          # the table names its dataset unit
        return secondlevel.units()[code].unit, connections.OK

    if dataset == "cod":
        found = [p for p, c in boundaries.CODAB_CODES.get(iso3, {}).items() if c == code]
        return (found[0], connections.OK) if len(found) == 1 else (None, connections.NO_UNIT)
    if dataset == "wb":
        found = [p for p, c in boundaries.WORLDBANK_CODES.get(iso3, {}).items() if c == code]
        return (found[0], connections.OK) if len(found) == 1 else (None, connections.NO_UNIT)
    if dataset == "gadm":
        from . import gadmiso

        units = s.connections.get("countries", {}).get(iso3, {}).get("units", {}).get("gadm", {})
        gid = gadmiso.gid_of(code)
        return (gid, connections.OK) if gid in units else (None, connections.NO_UNIT)
    if dataset in ("ne", "gb", "ovt"):
        return connections.unit_status(s.connections, iso3, dataset, code,
                                       s.ovt_units_of if dataset == "ovt" else None)
    return None, f"drawn from {dataset}"


def dataset_columns(code: str, iso3: str, dataset: str, s: Sources) -> dict[str, str]:
    from . import connections

    out = {f"{d}_{c}": "" for d in DATASETS for c in ("unit", "match")}
    out.update(ne_adm1_code="", ovt_region="", ovt_division="")
    if dataset not in DATASETS:          # a claimant card's recipe: no dataset unit is the card's
        return out
    country = s.connections.get("countries", {}).get(iso3, {})
    missing = country.get("missing", {})
    unit, why = own_unit(code, iso3, dataset, s)
    if dataset in DATASETS:
        out[f"{dataset}_unit"] = unit or ""
        out[f"{dataset}_match"] = OWN if unit else why
    entry = country.get("units", {}).get(dataset, {}).get(unit) if unit else None
    for other in DATASETS:
        if other == dataset:
            continue
        if other in missing:
            out[f"{other}_match"] = f"missing: {missing[other].get('reason', '')}"
            continue
        if not entry or other not in entry.get("to", {}):
            continue
        best, share, mutual, verdict = entry["to"][other]
        shares = f"{float(share):.3f}/{float(mutual):.3f}"
        if verdict in connections.DRAWS_THE_SAME and best:
            out[f"{other}_unit"] = best
            out[f"{other}_match"] = f"{verdict} {shares}"
        else:
            out[f"{other}_match"] = f"{verdict} {shares}" + (f" best {best}" if best else "")
    ne = out.pop("ne_unit")
    out["ne_unit"] = ne
    out["ne_adm1_code"] = _join(s.ne_adm1.get(ne, ())) if ne else ""
    ovt = out.pop("ovt_unit")
    out["ovt_region"] = "" if (not ovt or UUID_RE.match(ovt)) else ovt
    out["ovt_division"] = _join([ovt] if ovt and UUID_RE.match(ovt) else s.ovt_divisions.get(ovt, ())) if ovt else ""
    return out


def iso_candidate(code: str, generated_iso: str, s: Sources) -> tuple[str, str]:
    """The ISO 3166-2 code the card could take, and its basis; empty where it already has it or none exists."""
    from . import crosswalk, unitcodes

    if not generated_iso or generated_iso == code:
        return "", ""
    if code in unitcodes.RULED_CODES:
        return generated_iso, "ruled"
    if crosswalk.CONFIRMED_KEYS.get(code, ("",))[0] == generated_iso and \
            s.crosswalk.get(code, {}).get("key_verdict") != crosswalk.AGREED:
        return generated_iso, "confirmed"
    return generated_iso, "agreed"


def build_rows(entities: list[Entity], s: Sources) -> list[dict[str, str]]:
    from . import unitcodes
    from .notedata import country_of

    from .gadmiso import gid_of

    formers = former_codes(s.history)
    rows = []
    for e in sorted(entities, key=lambda e: e.key):
        card = "defunct" if e.status == DEFUNCT else "deck"
        level, kind, dataset = kind_and_dataset(e.code, e.status, s)
        iso3 = e.code if level == "0" else country_of(e.code)
        row = {"key": e.key, "code": e.code, "guid": e.guid, "card": card, "level": level, "kind": kind,
               "parent": "" if level == "0" else iso3, "dataset": dataset}
        row.update(unitcodes.generated(e.code, s.keys))
        match = s.crosswalk.get(gid_of(e.code), {})
        row["crosswalk_key"] = match.get("key") or ""
        row["crosswalk_verdict"] = match.get("key_verdict") or ""
        row["crosswalk_from"] = " ".join(match.get("key_from") or ())
        row["iso_candidate"], row["iso_candidate_basis"] = iso_candidate(e.code, row["iso3166_2"], s)
        if level == "1":
            row.update(dataset_columns(e.code, iso3, dataset, s))
        geo = s.geonames.get(e.code, {})
        row["wikidata"] = _join(s.wikidata.get(e.code, ()))
        row["geonames"] = _join(_split(geo.get("region_geonameids", "")))
        row["capital_wikidata"] = _join(_split(geo.get("capital_items", "")))
        row["capital_geonames"] = _join(_split(geo.get("capital_geonameids", "")))
        row["fotw"] = _join(s.fotw.get(e.code, ()))
        row["hotw"] = _join(s.hotw.get(e.code, ()))
        row["vexilla"] = _join(s.vexilla.get(e.code, ()) if level == "0" or e.code in s.vexilla else ())
        row["former_codes"] = _join(formers.get(e.code, ()))
        rows.append({c: row.get(c, "") for c in REPORT_COLUMNS})
    return rows


def write_report(rows: list[dict[str, str]], path: Path | None = None) -> Path:
    path = Path(path) if path else ROOT / REPORT
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_render_tsv(REPORT_COLUMNS, rows), encoding="utf-8")
    return path


def status(rows: list[dict[str, str]], entities: list[Entity], cards: Mapping[str, str]) -> dict:
    """How many cards have each key, and the ISO re-keying count."""
    from . import iso3166_2

    deck = [r for r in rows if r["card"] == "deck"]
    fill = {c: sum(1 for r in rows if r[c]) for c in REPORT_COLUMNS}
    fill_deck = {c: sum(1 for r in deck if r[c]) for c in REPORT_COLUMNS}
    cand = [r for r in deck if r["iso_candidate"]]
    live_codes = {r["code"] for r in rows}
    clashes = sorted(r["code"] for r in cand if r["iso_candidate"] in live_codes)
    by_cand = collections.Counter(r["iso_candidate"] for r in cand)
    shared = sorted(r["code"] for r in cand if by_cand[r["iso_candidate"]] > 1)
    per_country = collections.defaultdict(lambda: [0, 0, 0])   # subdivision cards, non-ISO codes, candidates
    for r in deck:
        if r["level"] != "1" or r["kind"] == "claimant":
            continue
        own_iso = bool(ISO_SHAPE.match(r["code"])) and r["code"] not in iso3166_2.PROVISIONAL
        c = per_country[r["parent"]]
        c[0] += 1
        c[1] += not own_iso
        c[2] += bool(r["iso_candidate"])
    whole = sorted(k for k, (n, non, can) in per_country.items() if non and can == non)
    partial = sorted(k for k, (n, non, can) in per_country.items() if non and 0 < can < non)
    none = sorted(k for k, (n, non, can) in per_country.items() if non and can == 0)
    gadm_cards = [r for r in deck if r["level"] == "1" and "." in r["code"]]
    from . import gadmiso

    rekeyed = [r for r in deck if gadmiso.is_rekeyed(r["code"])]
    entity_codes = {e.code: e.status for e in entities}
    return {
        "cards": len(rows), "deck": len(deck), "defunct": len(rows) - len(deck),
        "by_level_kind": dict(sorted(collections.Counter(f"{r['level']}:{r['kind']}" for r in rows).items())),
        "fill_all": fill, "fill_deck": fill_deck,
        "iso_rekey": {
            "candidates": len(cand),
            "by_basis": dict(collections.Counter(r["iso_candidate_basis"] for r in cand)),
            "by_dataset": dict(collections.Counter(r["dataset"] for r in cand)),
            "candidate_is_a_live_code": clashes, "candidate_shared": shared,
            "gadm_coded_cards": len(gadm_cards),
            "gadm_iso_cards": len(rekeyed),
            "gadm_iso_by_basis": dict(collections.Counter(
                gadmiso.basis_of(r["code"]) for r in rekeyed)),
            "gadm_coded_by_verdict": dict(collections.Counter(r["crosswalk_verdict"] or "not-in-crosswalk"
                                                              for r in gadm_cards)),
            "provisional_codes": sorted(r["code"] for r in deck if r["code"] in iso3166_2.PROVISIONAL),
            "countries_whole": whole, "countries_partial": partial, "countries_none": none,
        },
        "entities_without_card": sorted(c for c in entity_codes if c not in cards),
        "cards_without_entity": sorted(c for c in cards if c not in entity_codes),
        "status_mismatch": sorted(c for c, st in cards.items() if c in entity_codes and entity_codes[c] != st),
    }


# ============================================================================== history candidates

def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, check=True).stdout.decode("utf-8-sig")


def _data_commit(root: Path, rev: str) -> str | None:
    """The data repo's commit the generator's ``rev`` pins - in ``data.lock`` since 2026-11-23, as the submodule at
    `assets/notes/` from 2026-11-18 - or None before the move of 2026-11-18, when the tables were the generator's own
    files."""
    from . import datalock

    locked = datalock.at(root, rev)
    if locked:
        return locked
    # A gitlink's commit lives in the data repo, so the generator can only name it: `ls-tree` gives its mode
    # (160000) and type without looking the object up.
    out = subprocess.run(["git", "ls-tree", rev, "--", NOTES_REL.as_posix()], cwd=root, capture_output=True,
                         text=True)
    fields = out.stdout.split()
    return fields[2] if out.returncode == 0 and len(fields) >= 3 and fields[1] == "commit" else None


def _show_at(root: Path, rev: str, path: Path) -> str:
    """A data-repo table as the generator's ``rev`` had it: through the pinned data commit after the move, the
    generator's own copy before it; "" where it did not exist."""
    pinned, rel = _data_commit(root, rev), Path(path).relative_to(NOTES_DIR).as_posix()
    if pinned:
        cmd = ["git", "-C", str(NOTES_DIR), "show", f"{pinned}:{rel}"]
    else:
        cmd = ["git", "show", f"{rev}:{(NOTES_REL / rel).as_posix()}"]
    out = subprocess.run(cmd, cwd=root, capture_output=True)
    return out.stdout.decode("utf-8-sig") if out.returncode == 0 else ""


def removal_events(root: Path = ROOT, rev: str = "HEAD") -> list[dict]:
    """Per commit touching regions.tsv up to ``rev``: the codes it removed and added, oldest first - the generator's
    commits from before the move of 2026-11-18, then the data repo's up to the commit ``rev`` pins."""
    fmt = "--format=%H%x09%ad%x09%s"
    log = [(root, line) for line in _git(root, "log", "--reverse", fmt, "--date=short", rev, "--",
                                         (NOTES_REL / NOTES_FILE.name).as_posix()).splitlines()]
    data_root, pinned = NOTES_DIR, _data_commit(root, rev)
    if pinned:
        log += [(data_root, line) for line in _git(data_root, "log", "--reverse", fmt, "--date=short", pinned, "--",
                                                    NOTES_FILE.name).splitlines()]
    events, previous = [], set()
    for repo, line in log:
        commit, date, subject = line.split("\t", 2)
        name = (NOTES_REL / NOTES_FILE.name).as_posix() if repo == root else NOTES_FILE.name
        shown = subprocess.run(["git", "-C", str(repo), "show", f"{commit}:{name}"], capture_output=True)
        if shown.returncode != 0:
            continue                     # the move of 2026-11-18: the path is the data repo's gitlink there
        _, rows = _parse_tsv(shown.stdout.decode("utf-8-sig"))
        codes = {r["code"] for r in rows if r.get("code") and not r["code"].startswith("#")}
        removed, added = sorted(previous - codes), sorted(codes - previous)
        if removed and previous:
            body = _git(repo, "show", "-s", "--format=%B", commit)
            ruled = re.search(r"(?:Both r|R)uled (\d{4}-\d{2}-\d{2}) by ([^()\n]+\(@[\w-]+\))", body)
            events.append({"commit": commit[:7], "date": date, "subject": subject, "removed": removed,
                           "added": added, "ruling": (f"ruled {ruled.group(1)} by {ruled.group(2).strip()}"
                                                      if ruled else "")})
        previous = codes
    return events


def _card_for_unit(iso3: str, dataset: str, unit: str, s: Sources, live: set[str]) -> str | None:
    """Our current card code for a unit of ``dataset``, by the same tables the build uses."""
    from . import boundaries

    if dataset == "cod":
        code = boundaries.CODAB_CODES.get(iso3, {}).get(unit)
    elif dataset == "wb":
        code = boundaries.WORLDBANK_CODES.get(iso3, {}).get(unit)
    elif dataset == "gadm":
        from . import gadmiso

        code = gadmiso.code_of(unit)
    else:
        entry = s.connections.get("countries", {}).get(iso3, {}).get("units", {}).get(dataset, {}).get(unit, {})
        code = entry.get("iso") or unit
        if code not in live:
            reached = [c for c, units in s.ovt_units_of.items() if unit in units] if dataset == "ovt" else []
            code = reached[0] if len(reached) == 1 else code
    return code if code in live else None


def history_candidates(s: Sources, live: Mapping[str, str], events: list[dict],
                       recorded: Iterable[str] = ()) -> tuple[list[dict], list[dict]]:
    """``(established, uncertain)`` code-history rows for every removed code that is no card's today.

    Established: a prefix ``GADM_CODE_ALIASES`` rewrote; a code ``iso3166_2.RENAMED`` replaced; a GADM
    unit whose geometry counterpart (``same``/``redrawn``) in the dataset now drawing its country is a
    card (``recoded``); a unit lying at least 0.9 inside one card's unit that another removed unit went
    into too (``merged``). Everything else - splits, a lone unit inside a larger card, units with no
    counterpart - is uncertain, for a person. ``--candidates --apply`` appends the established rows.
    """
    from . import boundaries, iso3166_2
    from .notedata import country_of

    alias_back = {v: k for k, v in boundaries.GADM_CODE_ALIASES.items()}
    done = set(recorded)
    live_codes = set(live)
    est, unsure = [], []
    for ev in events:
        for old in ev["removed"]:
            if old in live_codes or old in done:
                continue
            base = {"old_code": old, "date": ev["date"], "ruling": ev["ruling"]}
            # The commit that removed the code: for a person weighing an uncertain row, never in an established
            # one, which `--candidates --apply` writes into the published history, whose cells state content only.
            git = f"git {ev['commit']} {ev['date']} '{ev['subject']}'"
            prefix = old.split(".")[0]
            if "." in old and prefix in alias_back:
                new = alias_back[prefix] + old[len(prefix):]
                if new in live_codes:
                    est.append({**base, "new_code": new, "reason": f"{RECODED}: GADM files {alias_back[prefix]} as "
                                f"{prefix}; the card is the same GADM unit under the project's prefix",
                                "evidence": "same GADM unit, prefix rewritten"})
                    continue
            if old in iso3166_2.RENAMED and iso3166_2.RENAMED[old] in live_codes:
                est.append({**base, "new_code": iso3166_2.RENAMED[old], "reason": f"{RECODED}: ISO 3166-2 "
                            "replaced the code", "evidence": f"the ISO 3166-2 register replaced {old} with "
                            f"{iso3166_2.RENAMED[old]}"})
                continue
            iso3 = country_of(old)
            now = s.subdivision_sources.get(iso3, s.subdivision_default)
            units = s.connections.get("countries", {}).get(iso3, {}).get("units", {})
            old_ds = "gadm" if "." in old else next((d for d in ("gb", "ne", "ovt") if old in units.get(d, {})), None)
            entry = units.get(old_ds, {}).get(old) if old_ds else None
            if not entry or now not in entry.get("to", {}):
                unsure.append({**base, "new_code": "?", "reason": "no counterpart unit matched on geometry",
                               "evidence": f"{git}; drawn now from {now}"})
                continue
            best, share, mutual, verdict = entry["to"][now]
            card = _card_for_unit(iso3, now, best, s, live_codes) if best else None
            shares = f"{old_ds}:{old}~{now}:{best} {verdict} {float(share):.3f}/{float(mutual):.3f}"
            if card and verdict in ("same", "redrawn"):
                est.append({**base, "new_code": card, "reason": f"{RECODED}: {iso3} drawn from {now}, the same "
                            "unit under that dataset's code", "evidence": f"the units matched on geometry: {shares}"})
            elif card and float(share) >= 0.9:
                est.append({**base, "new_code": card, "reason": f"{MERGED}: {float(share):.0%} of its ground lies "
                            f"in {card}", "evidence": f"the units matched on geometry: {shares}"})
            else:
                inside = []
                for unit, theirs in units.get(now, {}).items():
                    b = theirs.get("to", {}).get(old_ds)
                    if b and b[0] == old and float(b[1]) >= 0.9:
                        inside.append((_card_for_unit(iso3, now, unit, s, live_codes) or unit, float(b[1])))
                unsure.append({**base, "new_code": _join(c for c, _ in sorted(inside)) or (card or "?"),
                               "reason": (f"split? {len(inside)} unit(s) of {now} lie >=0.9 inside it"
                                          if inside else "no counterpart"),
                               "evidence": f"{git}; the units matched on geometry: {shares}"})
    # A merger takes two units or more: a unit that alone went into a larger card may be that card
    # with ground added (the same entity, recoded) - a judgement, so it is left for a person.
    into = collections.Counter(r["new_code"] for r in est)
    lone = [r for r in est if kind_of(r["reason"]) == MERGED and into[r["new_code"]] < 2]
    for r in lone:
        est.remove(r)
        unsure.append({**r, "reason": f"merged or recoded? the only removed unit going into {r['new_code']}; "
                                     + r["reason"]})
    return est, unsure


# ============================================================================================== CLI

def _print_status(st: dict, source_notes: list[str]) -> None:
    print(f"{st['cards']} entities: {st['deck']} deck cards, {st['defunct']} defunct; {st['by_level_kind']}")
    print("column fill (all / deck):")
    for c in REPORT_COLUMNS:
        print(f"  {c:20} {st['fill_all'][c]:5} / {st['fill_deck'][c]}")
    iso = st["iso_rekey"]
    print(f"ISO re-keying: {iso['candidates']} deck cards could take an ISO 3166-2 code they do not carry "
          f"{iso['by_basis']}, by dataset {iso['by_dataset']}")
    print(f"  GADM-coded subdivision cards: {iso['gadm_coded_cards']} {iso['gadm_coded_by_verdict']}")
    print(f"  GADM-drawn cards keyed on ISO (gadm_iso.tsv): {iso['gadm_iso_cards']} {iso['gadm_iso_by_basis']}")
    print(f"  candidate already a live code: {iso['candidate_is_a_live_code'] or 'none'}; "
          f"shared by two cards: {iso['candidate_shared'] or 'none'}")
    print(f"  provisional codes awaiting ISO: {len(iso['provisional_codes'])}")
    print(f"  countries re-keyable whole: {len(iso['countries_whole'])}; partly: {len(iso['countries_partial'])} "
          f"{iso['countries_partial']}; not at all: {len(iso['countries_none'])}")
    for label in ("cards_without_entity", "entities_without_card", "status_mismatch"):
        if st[label]:
            print(f"{label}: {len(st[label])}: {' '.join(st[label][:30])}{' ...' if len(st[label]) > 30 else ''}")
    for note in source_notes:
        print(f"note: {note}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.keys", description=__doc__.split("\n\n")[0])
    ap.add_argument("--write", action="store_true", help="write reports/keys.tsv")
    ap.add_argument("--status", action="store_true", help="the summary (the default)")
    ap.add_argument("--no-overture", action="store_true", help="do not read the Overture mirror")
    ap.add_argument("--mint", action="store_true", help="add entities for codes with none")
    ap.add_argument("--code", action="append", default=[], metavar="CODE",
                    help="with --mint: also this card, which no table of cards has a row for yet (repeatable)")
    ap.add_argument("--rev", help="with --mint/--candidates: read the card tables at this git revision")
    ap.add_argument("--recode", nargs=2, metavar=("OLD", "NEW"))
    ap.add_argument("--retire", metavar="CODE")
    ap.add_argument("--new-code", default=GONE, help="with --retire: the successor (merged/split)")
    ap.add_argument("--reason", default="")
    ap.add_argument("--ruling", default="")
    ap.add_argument("--evidence", default="")
    ap.add_argument("--date", help="the change's date (default today)")
    ap.add_argument("--candidates", action="store_true", help="code changes git history shows")
    ap.add_argument("--apply", action="store_true", help="write the tables (else a dry run)")
    args = ap.parse_args(argv)

    entities_path, history_path = ROOT / ENTITIES_FILE, ROOT / HISTORY_FILE
    # Every row, the currencies' too: the writers below write the whole register back.
    entities = load_entities(entities_path, every=True) if entities_path.exists() else []
    cards = [e for e in entities if is_card(e)]
    history = load_history(history_path, statuses(entities)) if history_path.exists() else []

    if args.mint:
        codes = {**dict.fromkeys(args.code, LIVE), **card_tables(args.rev)}
        rev = _git(ROOT, "rev-parse", "--short", args.rev).strip() if args.rev else ""
        note = f"minted {_dt.date.today().isoformat()}" + (f" at {rev}" if rev else "")
        new = mint(entities, codes, note=note)
        # The currencies: a row of the currency table with no key (the working tree's table; `--rev` reads cards only).
        currency_rows, keys_after = [], []
        currency_path = ROOT / CURRENCIES_FILE
        if currency_path.exists():
            currency_rows = _read_tsv(currency_path)[1]
            new_currencies, keys_after = mint_currencies(entities + new, currency_rows, note=note)
            new += new_currencies
        feature_path, feature_keys = ROOT / FEATURES_FILE, []
        if feature_path.exists():
            new_features, feature_keys = mint_features(entities + new, _read_tsv(feature_path)[1], note=note)
            new += new_features
        for e in new:
            print(f"mint {e.key} {e.code} {e.guid} {e.status}")
        print(f"{len(new)} new entit{'y' if len(new) == 1 else 'ies'}; {len(entities)} existing untouched"
              + ("" if args.apply else " (dry run; --apply to write)"))
        if args.apply and new:
            write_entities(entities_path, entities + new)
            if currency_rows:
                written = fill_keys(currency_path, keys_after)
                print(f"{written} key(s) written into {CURRENCIES_FILE.name}")
            if feature_keys:
                print(f"{fill_keys(feature_path, feature_keys)} key(s) written into {FEATURES_FILE.name}")
        return 0
    if args.recode:
        updated, row = recode(entities, history, *args.recode, reason=args.reason, ruling=args.ruling,
                              evidence=args.evidence, date=args.date)
        parse_history(_render_tsv(HISTORY_COLUMNS, history + [row]), statuses(updated), history_path)
        print(f"recode {args.recode[0]} -> {args.recode[1]}: {row}" + ("" if args.apply else " (dry run)"))
        if args.apply:
            write_entities(entities_path, updated)
            write_history(history_path, history + [row])
        return 0
    if args.retire:
        updated, row = retire(entities, args.retire, args.reason, args.ruling, args.evidence, args.new_code, args.date)
        if row:
            parse_history(_render_tsv(HISTORY_COLUMNS, history + [row]), statuses(updated), history_path)
        print(f"retire {args.retire}: {row or 'no history row'}" + ("" if args.apply else " (dry run)"))
        if args.apply:
            write_entities(entities_path, updated)
            if row:
                write_history(history_path, history + [row])
        return 0

    s = load_sources(ROOT, overture=not args.no_overture)
    if args.candidates:
        live = card_tables(args.rev or "HEAD")
        est, unsure = history_candidates(s, live, removal_events(ROOT, args.rev or "HEAD"),
                                         recorded={r["old_code"] for r in history})
        print("\t".join(HISTORY_COLUMNS[:-1]))
        for r in est:
            print("\t".join(r.get(c, "") for c in HISTORY_COLUMNS[:-1]))
        print(f"\n{len(est)} established; {len(unsure)} uncertain:")
        for r in unsure:
            print(f"  {r['old_code']} -> {r['new_code']}  {r['reason']}  [{r['evidence']}]")
        if args.apply and est:
            note = f"backfilled {_dt.date.today().isoformat()} by python -m src.keys --candidates"
            rows = history + [{**r, "#note": note} for r in est]
            parse_history(_render_tsv(HISTORY_COLUMNS, rows), statuses(entities), history_path)
            write_history(history_path, rows)
            print(f"appended {len(est)} rows to {history_path}")
        return 0
    rows = build_rows(cards, s)
    if args.write:
        print(f"wrote {write_report(rows)} ({len(rows)} rows)")
    _print_status(status(rows, cards, card_tables()), s.notes)
    return 0


if __name__ == "__main__":
    sys.exit(main())
