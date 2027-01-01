"""The project's judgements on the boundary datasets, read from the data repo's tables (`assets/notes/`).

Ten tables hold the judgements `boundaries.py` exposes as constants (ruled 2026-11-23 by Jens Nordmark
(@nordmarj)): which dataset unit takes which card code (`dataset_codes.tsv`), which Wikidata item a unit is
(`unit_items.tsv`), the level-0 units no ISO code or plain dataset row gives (`level0_units.tsv`), the
claimant-subdivision cards (`claimant_units.tsv`), the units a reorganisation made (`reorganised_units.tsv`),
whose ground a polygon is (`held_ground.tsv`), the dataset defects repaired in geometry (`geometry_repairs.tsv`,
among them the ground cut out of an Overture county that a second level is drawn from)
and in text (`text_repairs.tsv`), the datasets' type words (`dataset_types.tsv`) and their licence terms
(`source_terms.tsv`).

Two more hold the judgements on codes that other modules read: the keys a reading confirmed,
the codes a dataset's are refused, the ISO codes ruled, for a card or for a dataset's unit, the provisional ones, and
the pairs of routes to a second level's codes a person accepted though they share a dataset (`code_keys.tsv`), and the codes a dataset or the register gets wrong (`code_repairs.tsv`); `unit_items.tsv` and
`dataset_codes.tsv` hold those modules' items and aliases too. Their constants are keyed `module.NAME`
(`crosswalk.CONFIRMED_KEYS`).

Four more hold rulings other modules read: which dataset draws a country card's outline where a
person ruled, and why some cards have no passing source (`level0_rulings.tsv`); rulings on single cards and the
country lists several modules read - no capital, a withheld capital, twin towns, capital affixes and scripts, refused
recordings, regions coextensive with their capital, the feature-tag lists, the IPA and masking country lists, PCGN's
romanisation notes, the register's glosses, refused FOTW cites, the detail panels drawing only the polygon parts of
their water or the line parts of their lake edges, the strips of a gap that are land, the currencies written without an ISO 4217 code (`card_rulings.tsv`); the seed's no-image rulings
dropped on evidence (`no_image_overturned.tsv`); and the lakes the lake rule gets wrong (`excluded_lakes.tsv`).

One more holds the question maps' measured lists: the maps and cards each question-map rule applies to,
as a measurement found them (`question_map_lists.tsv`).

`load` rebuilds each constant in the shape its module reads - the same types, the same order - so every name
`boundaries` exports, and every cache key hashed from one, is what the constant written in code gave. Each table is
read strictly, every problem at once; a missing table is an error, never an empty default. A row's `#why` is
for a reader, never for the build - except where a constant's value was its evidence (`PROSE`): there `#why` is
that evidence, and the value carries it.
"""
from __future__ import annotations

import csv
import functools
import re
from pathlib import Path
from . import datasets

NOTES = datasets.tables()

COLUMNS: dict[str, tuple[str, ...]] = {
    "dataset_codes.tsv": ("dataset", "kind", "country", "unit", "code"),
    "unit_items.tsv": ("source", "use", "code", "item", "note"),
    "level0_units.tsv": ("code", "kind", "source", "ref", "name", "lon", "lat", "value"),
    "claimant_units.tsv": ("code", "claimant", "over", "recipe", "source", "lon", "lat", "ground", "name",
                           "category", "less"),
    "reorganised_units.tsv": ("code", "kind", "country", "name", "native", "type", "item", "parts", "from",
                              "cut_by"),
    "held_ground.tsv": ("kind", "key", "card", "refs", "points", "box", "reach_m", "max_km2"),
    "geometry_repairs.tsv": ("dataset", "kind", "country", "unit", "to", "how", "source", "point", "points", "box",
                             "kept_points", "reach_m"),
    "text_repairs.tsv": ("dataset", "kind", "value", "replacement"),
    "dataset_types.tsv": ("dataset", "country", "word", "category"),
    "source_terms.tsv": ("dataset", "country", "level", "source", "licence"),
    "code_keys.tsv": ("kind", "code", "key", "dataset", "country", "codes"),
    "code_repairs.tsv": ("dataset", "kind", "country", "code", "name", "replacement"),
    "level0_rulings.tsv": ("kind", "code", "source"),
    "card_rulings.tsv": ("kind", "code", "key", "value"),
    "no_image_overturned.tsv": ("code", "date"),
    "excluded_lakes.tsv": ("overture_id", "label"),
    "question_map_lists.tsv": ("kind", "code", "host", "area"),
}

# Each table's kinds (the column that says which judgement a row is), and the constant each kind builds.
KINDS: dict[str, dict[tuple[str, str], str]] = {
    "dataset_codes.tsv": {("ovt", "assigned"): "OVERTURE_ASSIGNED_CODES", ("cod", "assigned"): "CODAB_CODES",
                          ("wb", "assigned"): "WORLDBANK_CODES", ("gb2", "repaired"): "GB_CODE_REPAIRS",
                          ("ovt2", "assigned"): "OVERTURE_COUNTY_CODES",
                          ("ovt", "not-a-unit"): "OVERTURE_COUNTRY_NOT_UNITS",
                          ("ne", "refiled"): "NE_REFILED_UNITS", ("ne", "merged"): "NE_MERGED_LEVEL0",
                          ("wb", "country-alias"): "worldbank.CODE_ALIASES", ("pcgn", "alpha2"): "pcgn.EXTRA_ALPHA2",
                          ("pcgn", "card-country"): "pcgn.CARD_COUNTRY",
                          ("fotw", "country-page"): "fotw.NON_ISO_COUNTRY_PAGES",
                          ("gadm", "kept"): "OVERTURE_KEPT_GADM",
                          ("cod", "tier-code"): "secondlevel.CODAB_TIER_CODES",
                          ("gb", "assigned"): "GB_ASSIGNED_CODES", ("gadm", "filed-in"): "GADM_FILED_IN"},
    "unit_items.tsv": {("cod", "yes"): "CODAB_ITEMS", ("wikidata", "yes"): "WIKIDATA_ITEMS",
                       ("wb", "yes"): "WORLDBANK_ITEMS", ("ovt", "refused"): "OVERTURE_ITEM_REFUSED",
                       ("ovt", "not-a-unit"): "OVERTURE_NOT_UNITS", ("wikidata", "by-code"): "wikidata.ITEMS_BY_CODE"},
    "level0_units.tsv": {("non-iso",): "NON_ISO_LEVEL0", ("antarctic-claim",): "ANTARCTIC_CLAIMS",
                         ("antarctic-unclaimed",): "ANTARCTIC_UNCLAIMED", ("overture-land",): "OVERTURE_LAND_UNITS",
                         ("territorial-sea-nm",): "TERRITORIAL_SEA_NM",
                         ("antarctic-overture-land",): "ANTARCTIC_OVERTURE_LAND",
                         ("overture-card-land",): "OVERTURE_CARD_LAND", ("ne-breakaway",): "NE_BREAKAWAY_UNITS",
                         ("ne-geography",): "NE_GEOGRAPHY_UNITS", ("ne-disputed-outline",): "NE_DISPUTED_OUTLINES",
                         ("ne-also-own",): "NE_ALSO_OWN_UNITS", ("ne-merged-name",): "NE_MERGED_NAMES",
                         ("iso-multi-unit",): "ISO_MULTI_UNIT", ("tier",): "TIER_UNITS",
                         ("sovereignty-refused",): "NE_SOVEREIGNTY_REFUSED"},
    "reorganised_units.tsv": {("gadm-carved",): "GADM_CARVED", ("gadm-divided",): "GADM_DIVIDED",
                              ("gadm-added",): "GADM_ADDED", ("gadm-joined",): "GADM_JOINED",
                              ("overture-cut",): "OVERTURE_UNITS_CUT",
                              ("overture-gathered",): "OVERTURE_GATHERED",
                              ("overture-carved-from",): "OVERTURE_CARVED_FROM",
                              ("overture-piece",): "OVERTURE_PIECES_MOVED",
                              ("overture-county",): "OVERTURE_COUNTY_UNITS"},
    "held_ground.tsv": {("card-area",): "CARD_DISPUTED_AREAS", ("overture-part",): "OVERTURE_DISPUTED_PARTS",
                        ("overture-held",): "OVERTURE_HELD_GROUND",
                        ("overture-unassigned",): "OVERTURE_UNASSIGNED_GROUND",
                        ("overture-unheld",): "OVERTURE_UNHELD_GROUND", ("level0-held",): "LEVEL0_HELD_GROUND",
                        ("own-zones",): "SUBDIVISION_OWN_ZONES"},
    "geometry_repairs.tsv": {("gadm", "ground-moved"): "GADM_GROUND_MOVED", ("gadm", "ground-added"): "GADM_GROUND_ADDED",
                             ("gadm", "misfiled"): "GADM_MISFILED_GROUND",
                             ("gadm", "misfiled-parts"): "GADM_MISFILED_PARTS",
                             ("gadm", "ground-dropped"): "GADM_GROUND_DROPPED",
                             ("gadm", "parts-dropped"): "GADM_PARTS_DROPPED",
                             ("gadm", "islands-from-overture"): "GADM_ISLANDS_FROM_OVERTURE",
                             ("gadm", "border-from-overture"): "GADM_BORDER_FROM_OVERTURE",
                             ("gb", "swapped"): "GB_SWAPPED_GEOMETRY", ("gb", "misfiled"): "GB_MISFILED_GROUND",
                             ("gb", "islands-from-overture"): "GB_ISLANDS_FROM_OVERTURE",
                             ("ne", "swapped"): "NE_SWAPPED_GEOMETRY",
                             ("ovt", "county-cut"): "OVERTURE_COUNTY_CUTS",
                             ("ovt", "ground-moved"): "OVERTURE_GROUND_MOVED",
                             ("ovt", "clipped-to-region"): "OVERTURE_CLIPPED_TO_REGION",
                             ("ovt", "islands-from-gadm"): "OVERTURE_ISLANDS_FROM_GADM",
                             ("ovt", "parts-dropped"): "OVERTURE_PARTS_DROPPED",
                             ("ovt", "gap-filled"): "OVERTURE_GAPS_FILLED"},
    "text_repairs.tsv": {("gadm", "truncation"): "GADM_TRUNCATIONS", ("gadm", "type-spelling"): "GADM_TYPE_SPELLING",
                         ("gadm", "native-separator"): "GADM_NATIVE_SEPARATOR",
                         ("gadm", "complete-at-32"): "GADM_COMPLETE_AT_32",
                         ("gadm", "non-admin-type"): "GADM_NON_ADMIN_TYPES",
                         ("gadm", "native-alternative"): "NATIVE_ALTERNATIVE",
                         ("gadm", "native-alternative-by-code"): "NATIVE_ALTERNATIVE_BY_CODE"},
    "dataset_types.tsv": {("ne",): "NE_TYPE_CATEGORY", ("cod",): "CODAB_CATEGORY", ("wb",): "WORLDBANK_CATEGORY",
                          ("gb",): "GB_CATEGORY"},
    "source_terms.tsv": {("gb",): "GEOBOUNDARIES_TERMS", ("ovt",): "OVERTURE_GEOBOUNDARIES_TERMS",
                         ("gadm",): "GADM_LICENCE_EXCEPTIONS"},
    "code_keys.tsv": {("confirmed",): "crosswalk.CONFIRMED_KEYS", ("refused",): "crosswalk.SOURCE_REFUSALS",
                      ("ruled",): "unitcodes.RULED_CODES", ("provisional",): "iso3166_2.PROVISIONAL",
                      ("kept-gid",): "gadmiso.KEPT_GID", ("ruled-unit",): "secondlevel.RULED_UNIT_CODES",
                      ("shared-pair",): "secondlevel.SHARED_PAIRS"},
    "code_repairs.tsv": {("ne", "wrong-code"): "crosswalk.NE_CODE_CORRECTIONS", ("register", "renamed"): "iso3166_2.RENAMED",
                         ("pcgn", "printed-code"): "pcgn.CODE_CORRECTIONS"},
    "level0_rulings.tsv": {("contested",): "level0_derive.CONTESTED", ("no-pass",): "level0_derive.NO_PASS",
                           ("ruled",): "level0_derive.RULED", ("note",): "level0_derive.NOTES",
                           ("island-hold",): "level0_derive.ISLAND_HOLDS", ("reading",): "level0_derive.READING",
                           ("outline-contested",): "outlines.CONTESTED",
                           ("gadm-code",): "outlines.GADM_STATED_IN_COMMENTS"},
    "card_rulings.tsv": {("no-capital",): "capitals.NO_CAPITAL", ("capital-withheld",): "capitals.WITHHELD",
                         ("not-same-place",): "capitals.NOT_SAME_PLACE",
                         ("capital-affix",): "capital_native.RULED_AFFIXES",
                         ("capital-script",): "capital_native.RULED_SCRIPTS", ("refused-recording",): "audio.REFUSED",
                         ("coextensive-capital",): "infobox.COEXTENSIVE_WITH_CAPITAL",
                         ("sovereign-base-area",): "features.SOVEREIGN_BASE_AREAS",
                         ("limited-recognition",): "features.LIMITED_RECOGNITION", ("enclave",): "features.ENCLAVES",
                         ("easter-egg",): "features.EASTER_EGGS", ("status-kept",): "status.KEPT",
                         ("joined-unit-name",): "secondlevel.JOINED_UNIT_NAMES",
                         ("no-click-card",): "questionmaps.NO_CLICK_CARD",
                         ("ipa-vocalised-excluded",): "vocalised.EXCLUDED_COUNTRIES",
                         ("ipa-distincion",): "g2p.DISTINCION", ("ipa-mesoamerica",): "g2p.MESOAMERICA",
                         ("ipa-swahili",): "g2p.SWAHILI_COUNTRIES", ("mask-scripts",): "textmask.COUNTRY_SCRIPTS",
                         ("cjk-lettering",): "textmask.CJK_COUNTRIES", ("pcgn-name-is-bgn",): "pcgn.NAME_IS_BGN",
                         ("pcgn-heading-not-bgn",): "pcgn.HEADING_NOT_BGN", ("register-glossed",): "iso3166_2.GLOSSED",
                         ("fotw-cite-refused",): "fotw.WIKI_CITES_REFUSED",
                         ("currency-without-code",): "unitcodes.CODELESS_CURRENCIES",
                         ("gap-ground",): "gapground.RULED",
                         ("panel-own-water",): "engine.PANEL_OWN_WATER_CARDS",
                         ("panel-lake-edge",): "engine.PANEL_LAKE_EDGE_CARDS"},
    "no_image_overturned.tsv": {(): "noimage.OVERTURNED"},
    "excluded_lakes.tsv": {(): "lakesurvey.EXCLUDED"},
    "question_map_lists.tsv": {
                               ("cut-remnant",): "questionmaps.CUT_REMNANT_MAPS",
                               ("island-zoom-out",): "questionmaps.ISLAND_ZOOM_OUT_MAPS",
                               ("land-shown",): "questionmaps.LAND_SHOWN_MAPS",
                               ("closer-tile",): "questionmaps.CLOSER_TILE_CARDS",
                               ("preview-frame",): "questionmaps.PREVIEW_FRAME_MAPS",
                               ("dash-rule",): "questionmaps.DASH_RULE_MAPS",
                               ("painted-over",): "questionmaps.PAINTED_OVER_MAPS",
                               ("edge-ring",): "questionmaps.EDGE_RING_MAPS",
                               ("answered-rings",): "questionmaps.ANSWERED_RING_MAPS",
                               ("host-ground-map",): "questionmaps.HOST_GROUND_MAPS",
                               ("off-map",): "sharedmaps.OFF_MAP_CARDS",
                               ("folded",): "sharedmaps.FOLDED_LEVEL0",
                               ("under-other",): "sharedmaps.UNDER_OTHER_LEVEL0",
                               ("lumped",): "sharedmaps.LUMPED_LEVEL0",
                               ("edge-asked",): "sharedmaps.EDGE_ASKED_CARDS",
                               ("host-ground",): "sharedmaps.HOST_GROUND_UNDER",
                               ("speck-no-ring",): "sharedmaps.SPECK_RING_CARDS",
                               ("country-map",): "sharedmaps.COUNTRY_MAP_COUNTRIES",
                               ("near-floor",): "sharedmaps.NEAR_FLOOR_CARDS",
                               ("speck-marker",): "sharedmaps.SPECK_MARKER_CARDS"},
}
# The columns a row's kind is read from.
KIND_COLUMNS = {"dataset_codes.tsv": ("dataset", "kind"), "unit_items.tsv": ("source", "use"),
                "level0_units.tsv": ("kind",), "reorganised_units.tsv": ("kind",), "held_ground.tsv": ("kind",),
                "geometry_repairs.tsv": ("dataset", "kind"), "text_repairs.tsv": ("dataset", "kind"),
                "dataset_types.tsv": ("dataset",), "source_terms.tsv": ("dataset",), "code_keys.tsv": ("kind",),
                "code_repairs.tsv": ("dataset", "kind"), "level0_rulings.tsv": ("kind",),
                "card_rulings.tsv": ("kind",), "no_image_overturned.tsv": (), "excluded_lakes.tsv": (),
                "question_map_lists.tsv": ("kind",)}
# The constants whose value carried its evidence: the row's `#why` is that evidence.
PROSE = frozenset({"crosswalk.CONFIRMED_KEYS", "crosswalk.SOURCE_REFUSALS", "unitcodes.RULED_CODES",
                   "iso3166_2.PROVISIONAL", "gadmiso.KEPT_GID", "pcgn.CODE_CORRECTIONS", "level0_derive.RULED",
                   "level0_derive.NOTES", "level0_derive.ISLAND_HOLDS", "level0_derive.READING", "outlines.CONTESTED",
                   "capitals.NO_CAPITAL", "capitals.WITHHELD", "capitals.NOT_SAME_PLACE", "audio.REFUSED",
                   "infobox.COEXTENSIVE_WITH_CAPITAL", "vocalised.EXCLUDED_COUNTRIES", "pcgn.NAME_IS_BGN",
                   "pcgn.HEADING_NOT_BGN", "fotw.WIKI_CITES_REFUSED", "noimage.OVERTURNED", "lakesurvey.EXCLUDED",
                   "secondlevel.RULED_UNIT_CODES", "secondlevel.SHARED_PAIRS", "status.KEPT"})
# Every constant built, the set-valued ones as frozensets (GADM_GROUND_MOVED_GUARDS comes with GADM_GROUND_MOVED).
SETS = frozenset({"NON_ISO_LEVEL0", "SUBDIVISION_OWN_ZONES", "GADM_COMPLETE_AT_32", "GADM_NON_ADMIN_TYPES",
                  "features.SOVEREIGN_BASE_AREAS", "features.LIMITED_RECOGNITION", "features.ENCLAVES",
                  "features.EASTER_EGGS", "questionmaps.NO_CLICK_CARD", "textmask.CJK_COUNTRIES",
                  "engine.PANEL_OWN_WATER_CARDS", "engine.PANEL_LAKE_EDGE_CARDS",
                  "questionmaps.CUT_REMNANT_MAPS",
                  "questionmaps.ISLAND_ZOOM_OUT_MAPS",
                  "questionmaps.LAND_SHOWN_MAPS",
                  "questionmaps.CLOSER_TILE_CARDS",
                  "questionmaps.PREVIEW_FRAME_MAPS",
                  "questionmaps.DASH_RULE_MAPS",
                  "questionmaps.PAINTED_OVER_MAPS",
                  "questionmaps.EDGE_RING_MAPS",
                  "questionmaps.ANSWERED_RING_MAPS",
                  "questionmaps.HOST_GROUND_MAPS",
                  "sharedmaps.OFF_MAP_CARDS",
                  "sharedmaps.FOLDED_LEVEL0",
                  "sharedmaps.UNDER_OTHER_LEVEL0",
                  "sharedmaps.LUMPED_LEVEL0",
                  "sharedmaps.EDGE_ASKED_CARDS",
                  "sharedmaps.SPECK_RING_CARDS",
                  "sharedmaps.COUNTRY_MAP_COUNTRIES",
                  "sharedmaps.NEAR_FLOOR_CARDS",
                  "sharedmaps.SPECK_MARKER_CARDS"})
# Built as sets and kept mutable, as their readers expect; and the tuple-valued ones, in the table's row order.
PLAIN_SETS = frozenset({"g2p.DISTINCION", "g2p.MESOAMERICA", "g2p.SWAHILI_COUNTRIES"})
TUPLES = frozenset({"level0_derive.CONTESTED", "level0_derive.NO_PASS"})
NAMES = frozenset(v for kinds in KINDS.values() for v in kinds.values()) | {"CLAIMANT_UNITS",
                                                                           "GADM_GROUND_MOVED_GUARDS",
                                                                           "TIER_UNIONS", "TIER_DIVISIONS",
                                                                           "TIER_CLAIMS", "TIER_JOINED"}

# What a `tier` row of `level0_units.tsv` calls a card that is several of a dataset's units taken as one: the dataset
# whose units its `ref` names by id, whatever level they are of (`boundaries.TIER_JOINED`).
JOINED_SOURCES: dict[str, str] = {"ovt-union": "ovt", "gadm-union": "gadm"}


class JudgementTableError(ValueError):
    """A judgement table is missing, malformed or contradicts itself: every problem at once."""


def _f(cell: str) -> float:
    return float(cell)


def _point(cell: str) -> tuple[float, float]:
    lon, lat = cell.split()
    return (float(lon), float(lat))


def _points(cell: str) -> tuple[tuple[float, float], ...]:
    return () if cell == "-" else tuple(_point(p) for p in cell.split(";"))


def _box(cell: str) -> tuple[float, float, float, float]:
    west, south, east, north = (float(v) for v in cell.split())
    return (west, south, east, north)


def _items(cell: str) -> tuple[str, ...]:
    return tuple(v.strip() for v in cell.split(","))


def _read(notes: Path, table: str) -> list[tuple[int, dict[str, str]]]:
    path = notes / table
    if not path.exists():
        raise JudgementTableError(f"{path}: the table is missing")
    text = path.read_text(encoding="utf-8-sig")
    reader = csv.DictReader(text.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE)
    want = list(COLUMNS[table]) + ["#why"]
    if reader.fieldnames != want:
        raise JudgementTableError(f"{path}: columns {reader.fieldnames} are not {want}")
    return [(line, {k: (v or "").strip() for k, v in row.items()}) for line, row in enumerate(reader, start=2)]


@functools.cache
def loaded() -> dict[str, object]:
    """:func:`load` of the data repo's tables, read once per process: what each module's constants are."""
    return load(NOTES)


def _named_units(notes: Path | None) -> dict[tuple[str, str, str], tuple[str, str]]:
    """``(country, dataset, the dataset's unit) -> (kind, code)``: the rows of `code_keys.tsv` that give a code to a
    dataset's unit - a `provisional` row that names one (country, dataset and key), and every `ruled-unit` row. A card
    drawn as several units (`secondlevel.joined`) has them all in its key, separated by single spaces. A row naming
    part of the three, or a unit or a code named twice, is refused."""
    out: dict[tuple[str, str, str], tuple[str, str]] = {}
    codes: set[str] = set()
    named: set[tuple[str, str, str]] = set()
    problems = []
    for line, r in _read(Path(NOTES if notes is None else notes), "code_keys.tsv"):
        cells = (r["country"], r["dataset"], r["key"])
        if r["kind"] not in ("provisional", "ruled-unit") or (r["kind"] == "provisional" and set(cells) == {"-"}):
            continue
        if "-" in cells or not all(cells):
            problems.append(f"code_keys.tsv line {line}: {r['code']} names a unit by part of country, dataset and key")
            continue
        units = [(*cells[:2], unit) for unit in cells[2].split()]
        if cells[2] != " ".join(unit for *_, unit in units):
            problems.append(f"code_keys.tsv line {line}: {r['code']}'s units are not separated by single spaces")
        elif len(set(units)) < len(units) or named & set(units) or r["code"] in codes:
            problems.append(f"code_keys.tsv line {line}: {r['code']} or its unit {cells[2]} is named twice")
        else:
            out[cells] = (r["kind"], r["code"])
            codes.add(r["code"])
            named.update(units)
    if problems:
        raise JudgementTableError("; ".join(problems))
    return out


def provisional_units(notes: Path | None = None) -> dict[tuple[str, str, str], str]:
    """``(country, dataset, the dataset's unit) -> code``: the provisional codes of `code_keys.tsv` whose row names
    the unit the code is for, as a tier's codes the ISO 3166-2 register does not hold must (`_named_units`)."""
    return {cells: code for cells, (kind, code) in _named_units(notes).items() if kind == "provisional"}


def ruled_units(notes: Path | None = None) -> dict[tuple[str, str, str], str]:
    """``(country, dataset, the dataset's unit) -> code``: the codes the ISO 3166-2 register holds that a person ruled
    are a unit's, where one route alone gives the unit its code (`code_keys.tsv`, rows `ruled-unit`)."""
    return {cells: code for cells, (kind, code) in _named_units(notes).items() if kind == "ruled-unit"}


def load(notes: Path = NOTES) -> dict[str, object]:
    """Every judgement constant, rebuilt from the ten tables in ``notes``."""
    notes = Path(notes)
    out: dict[str, object] = {name: (set() if name in SETS | PLAIN_SETS else {}) for name in NAMES}
    problems: list[str] = []

    def put(name: str, key, value, where: str) -> None:
        target = out[name]
        if key in target:
            problems.append(f"{where}: {name} {key!r} is listed twice")
        elif isinstance(target, set):
            target.add(key)
        else:
            target[key] = value

    for table in COLUMNS:
        for line, row in _read(notes, table):
            where = f"{table} line {line}"
            if table == "claimant_units.tsv":
                name = "CLAIMANT_UNITS"
            else:
                kind = tuple(row[c] for c in KIND_COLUMNS[table])
                name = KINDS[table].get(kind)
                if name is None:
                    problems.append(f"{where}: no judgement is {kind!r}")
                    continue
            try:
                _one(table, name, row, put, out, where)
            except (ValueError, KeyError) as exc:
                problems.append(f"{where}: {exc}")
    if problems:
        raise JudgementTableError("; ".join(problems))
    for name in SETS:
        out[name] = frozenset(out[name])
    for name in TUPLES:
        out[name] = tuple(out[name])
    return out


def _one(table, name, r, put, out, where) -> None:
    """One row into the constant it belongs to, in the shape that constant had."""
    if table == "dataset_codes.tsv":
        if name in ("CODAB_CODES", "WORLDBANK_CODES", "OVERTURE_COUNTY_CODES", "secondlevel.CODAB_TIER_CODES",
                    "GB_ASSIGNED_CODES"):
            inner = out[name].setdefault(r["country"], {})
            if r["unit"] in inner:
                raise ValueError(f"{name} {r['country']}/{r['unit']} is listed twice")
            inner[r["unit"]] = r["code"]
        elif name == "GB_CODE_REPAIRS":
            inner = out[name].setdefault((r["country"], int(r["dataset"][2:] or 1)), {})
            inner[r["unit"]] = r["code"]
        elif name in ("worldbank.CODE_ALIASES", "fotw.NON_ISO_COUNTRY_PAGES"):
            put(name, r["code"], r["unit"], where)
        elif name == "pcgn.EXTRA_ALPHA2":
            put(name, r["country"], r["unit"], where)
        elif name == "GADM_FILED_IN":
            # GADM files the country's first level under this unit of another country's file: the unit *is* the
            # country, so its code is the country's own.
            if r["code"] != r["country"]:
                raise ValueError(f"the unit {r['unit']} is the country {r['country']}, so its code is {r['country']}, "
                                 f"not {r['code']!r}")
            put(name, r["country"], r["unit"], where)
        elif name == "OVERTURE_COUNTRY_NOT_UNITS":
            if r["code"] != "-":
                raise ValueError(f"a unit that is no unit takes no code, not {r['code']!r}")
            inner = out[name].setdefault(r["country"], ())
            if r["unit"] in inner:
                raise ValueError(f"{name} {r['country']}/{r['unit']} is listed twice")
            out[name][r["country"]] = inner + (r["unit"],)
        else:
            put(name, r["unit"], r["code"], where)
    elif table == "unit_items.tsv":
        if name == "OVERTURE_ITEM_REFUSED":
            put(name, r["code"], f"{r['item']} {r['note']}", where)
        elif name == "OVERTURE_NOT_UNITS":
            put(name, r["item"], r["note"], where)
        else:
            put(name, r["code"], r["item"], where)
    elif table == "level0_units.tsv":
        code, lon, lat = r["code"], r["lon"], r["lat"]
        if name == "NON_ISO_LEVEL0":
            put(name, code, None, where)
        elif name == "ANTARCTIC_CLAIMS":
            put(name, code, (r["source"], r["ref"], _f(lon), _f(lat)), where)
        elif name == "ANTARCTIC_UNCLAIMED":
            put(name, code, (r["name"], _f(lon), _f(lat)), where)
        elif name == "OVERTURE_LAND_UNITS":
            put(name, code, (r["source"], r["ref"], _f(lon), _f(lat)), where)
        elif name == "TERRITORIAL_SEA_NM":
            put(name, code, _f(r["value"]), where)
        elif name == "ANTARCTIC_OVERTURE_LAND":
            put(name, code, (r["source"], _f(lon), _f(lat)), where)
        elif name == "OVERTURE_CARD_LAND":
            out[name][code] = out[name].get(code, ()) + ((r["source"], _f(lon), _f(lat)),)
        elif name == "NE_BREAKAWAY_UNITS":
            put(name, code, (r["source"], r["ref"], _f(lon), _f(lat)), where)
        elif name == "NE_GEOGRAPHY_UNITS":
            put(name, code, (int(r["source"]), r["ref"], _f(lon), _f(lat)), where)
        elif name == "NE_DISPUTED_OUTLINES":
            out[name][code] = out[name].get(code, ()) + ((r["source"], _f(lon), _f(lat)),)
        elif name == "NE_ALSO_OWN_UNITS":
            put(name, code, (r["source"], r["ref"]), where)
        elif name == "NE_MERGED_NAMES":
            put(name, code, r["name"], where)
        elif name == "ISO_MULTI_UNIT":
            put(name, code, {"units": list(_items(r["source"])), "name": r["name"]}, where)
        elif name == "TIER_UNITS":
            # A card drawn as the union of listed cards (`union`) names its members in `ref`, one drawn as an Overture
            # division (`ovt-division`) that division's id, one that is a claim (`ne-disputed`) the disputed area's
            # `BRK_A3` with a point it covers, one that is a dataset's units taken as one (`JOINED_SOURCES`) their ids with
            # a point their ground covers; a card read from a dataset's own frame names none.
            if r["source"] == "union":
                members = tuple(m for m in _items(r["ref"]) if m)
                if not members or "-" in members:
                    raise ValueError(f"{code} is drawn as a union but names no member cards in ref")
                if r["name"] in ("", "-") or r["value"] in ("", "-"):
                    raise ValueError(f"{code} is drawn as a union, so it needs its name and its category (value)")
                put("TIER_UNIONS", code, (r["name"], r["value"], members), where)
            elif r["source"] == "ovt-division":
                if any(r[c] in ("", "-") for c in ("ref", "name", "value")):
                    raise ValueError(f"{code} is drawn as an Overture division, so it needs the division's id (ref), "
                                     "its name and its category (value)")
                put("TIER_DIVISIONS", code, (r["name"], r["value"], r["ref"]), where)
            elif r["source"] == "ne-disputed":
                if any(r[c] in ("", "-") for c in ("ref", "name", "lon", "lat", "value")):
                    raise ValueError(f"{code} takes a disputed area's shape, so it needs the area's key (ref), a point "
                                     "it covers (lon, lat), its name and its category (value)")
                put("TIER_CLAIMS", code, (r["name"], r["value"], r["ref"], _f(lon), _f(lat)), where)
            elif r["source"] in JOINED_SOURCES:
                units = _items(r["ref"])
                if any(r[c] in ("", "-") for c in ("name", "lon", "lat", "value")) or {"", "-"} & set(units):
                    raise ValueError(f"{code} is drawn as a dataset's units taken as one, so it needs their ids (ref), a "
                                     "point their ground covers (lon, lat), its name and its category (value)")
                holder = {unit: card for card, entry in out["TIER_JOINED"].items() for unit in entry[2]}
                twice = [f"{unit} ({holder.get(unit, code)})" for unit in dict.fromkeys(units)
                         if unit in holder or units.count(unit) > 1]
                if twice:
                    raise ValueError(f"{code}: a unit is part of one card only, and is listed already: "
                                     + ", ".join(twice))
                put("TIER_JOINED", code, (r["name"], r["value"], units, _f(lon), _f(lat)), where)
            elif r["ref"] != "-":
                raise ValueError(f"{code} is read from {r['source']}, so ref names no member cards")
            put(name, code, r["source"], where)
        elif name == "NE_SOVEREIGNTY_REFUSED":
            put(name, code, r["value"], where)
    elif table == "claimant_units.tsv":
        put(name, r["code"], (r["claimant"], r["over"], r["recipe"], r["source"], _f(r["lon"]), _f(r["lat"]),
                              r["ground"], r["name"], r["category"], _points(r["less"])), where)
    elif table == "reorganised_units.tsv":
        if name in ("GADM_CARVED", "GADM_JOINED"):
            put(name, r["code"], (r["country"], r["name"], r["type"], _items(r["from"])), where)
        elif name == "GADM_DIVIDED":
            ds, division = r["cut_by"].split(" ")
            if ds != "ovt":
                raise ValueError(f"cut_by {r['cut_by']!r} is not `ovt <division id>`")
            put(name, r["code"], (r["country"], r["name"], r["type"], r["from"], division), where)
        elif name == "GADM_ADDED":
            ds, division = r["parts"].split(" ")
            if ds != "ovt":
                raise ValueError(f"parts {r['parts']!r} is not `ovt <division id>`")
            put(name, r["code"], (r["country"], r["name"], r["type"], division), where)
        elif name == "OVERTURE_UNITS_CUT":
            ds, level, units = r["cut_by"].split(" ", 2)
            put(name, r["code"], (r["name"], r["native"], r["item"], _items(r["from"]),
                                  (ds, int(level), _items(units))), where)
        elif name == "OVERTURE_COUNTY_UNITS":
            ds, division = r["parts"].split(" ")
            if ds != "ovt":
                raise ValueError(f"parts {r['parts']!r} is not `ovt <division id>`")
            put(name, r["code"], (r["country"], r["name"], r["native"], r["type"], r["item"], r["from"], division), where)
        elif name == "OVERTURE_GATHERED":
            put(name, r["code"], (r["parts"], r["name"], r["native"], r["item"]), where)
        elif name == "OVERTURE_CARVED_FROM":
            put(name, r["item"], r["from"], where)
        elif name == "OVERTURE_PIECES_MOVED":
            if r["cut_by"] == "-":
                cut = None
            else:
                ds, level, unit = r["cut_by"].split(" ")
                cut = (ds, int(level), unit)
            out[name][r["code"]] = out[name].get(r["code"], ()) + ((r["parts"], cut),)
    elif table == "held_ground.tsv":
        card = r["card"]
        if name == "CARD_DISPUTED_AREAS":
            put(name, r["key"], (card, _point(r["points"])), where)
        elif name == "OVERTURE_DISPUTED_PARTS":
            put(name, r["key"], (card, _points(r["points"])), where)
        elif name == "OVERTURE_HELD_GROUND":
            put(name, card, _items(r["refs"]), where)
        elif name == "OVERTURE_UNASSIGNED_GROUND":
            put(name, card, (_point(r["points"]), _box(r["box"])), where)
        elif name == "OVERTURE_UNHELD_GROUND":
            put(name, card, (_point(r["points"]), _f(r["reach_m"]), _f(r["max_km2"])), where)
        elif name == "LEVEL0_HELD_GROUND":
            put(name, card, _points(r["points"]), where)
        elif name == "SUBDIVISION_OWN_ZONES":
            put(name, card, None, where)
    elif table == "geometry_repairs.tsv":
        unit, iso3 = r["unit"], r["country"]
        if name == "GADM_GROUND_MOVED":
            ds, ref = r["source"].split(" ", 1)
            put(name, unit, (r["to"], (ds, ref)), where)
            if r["points"] != "-":
                out["GADM_GROUND_MOVED_GUARDS"][unit] = _points(r["points"])
        elif name == "GADM_GROUND_ADDED":
            ds, ref = r["source"].split(" ", 1)
            put(name, unit, ((ds, ref), _points(r["points"])), where)
        elif name in ("GADM_MISFILED_GROUND", "GB_MISFILED_GROUND"):
            lon, lat = _point(r["point"])
            out[name][iso3] = out[name].get(iso3, ()) + ((unit, r["to"], r["how"], lon, lat),)
        elif name == "GADM_MISFILED_PARTS":
            out[name][iso3] = out[name].get(iso3, ()) + (
                (unit, r["to"], _box(r["box"]), _points(r["points"]), _points(r["kept_points"])),)
        elif name == "GADM_GROUND_DROPPED":
            put(name, unit, (_point(r["point"]), _f(r["reach_m"]), _points(r["points"])), where)
        elif name == "GADM_PARTS_DROPPED":
            put(name, unit, (_points(r["points"]), _points(r["kept_points"])), where)
        elif name in ("GADM_ISLANDS_FROM_OVERTURE", "GADM_BORDER_FROM_OVERTURE"):
            put(name, unit, (r["source"], _points(r["points"])), where)
        elif name == "GB_SWAPPED_GEOMETRY":
            lon, lat = _point(r["point"])
            out[name].setdefault(iso3, {})[unit] = (r["to"], lon, lat)
        elif name == "GB_ISLANDS_FROM_OVERTURE":
            out[name].setdefault(iso3, {})[unit] = _points(r["points"])
        elif name == "NE_SWAPPED_GEOMETRY":
            put(name, unit, r["to"], where)
        elif name in ("OVERTURE_COUNTY_CUTS", "OVERTURE_GROUND_MOVED"):
            ds, *rest = r["source"].split(" ")
            if name == "OVERTURE_GROUND_MOVED" and r["how"] == "part":
                if r["source"] != "-":
                    raise ValueError(f"the giver's own part takes no source, not {r['source']!r}")
                clip = ("part", None, unit)
            elif ds == "ovt" and len(rest) == 1:
                clip = (ds, None, rest[0])
            elif ds in ("cod", "gadm") and len(rest) == 2:
                clip = (ds, int(rest[0]), rest[1])
            else:
                raise ValueError(f"source {r['source']!r} is not `ovt <division id>`, `cod <level> <P-code>` or "
                                 "`gadm <level> <GID>`")
            if name == "OVERTURE_COUNTY_CUTS":
                out[name][unit] = out[name].get(unit, ()) + ((iso3, clip, _point(r["point"])),)
            else:
                if r["to"] in ("", "-") or r["to"] == unit:
                    raise ValueError(f"ground moved from {unit} names no other county to move it to")
                out[name][unit] = out[name].get(unit, ()) + ((iso3, r["to"], clip, _point(r["point"])),)
        elif name == "OVERTURE_CLIPPED_TO_REGION":
            if not re.match(r"^[A-Z]{2}-[A-Z0-9]{1,3}$", r["to"]):
                raise ValueError(f"county {unit} is clipped to {r['to']!r}, which is no region's code")
            put(name, unit, (iso3, r["to"], _point(r["point"])), where)
        elif name == "OVERTURE_PARTS_DROPPED":
            if not _points(r["points"]) or not _points(r["kept_points"]):
                raise ValueError(f"{unit} names no part it drops, or none it keeps")
            water = "" if r["source"] in ("", "-") else r["source"].removeprefix("ovt water ")
            if water and (water == r["source"] or " " in water):
                raise ValueError(f"source {r['source']!r} is neither `-` nor `ovt water <id>`")
            put(name, unit, (iso3, _points(r["points"]), _points(r["kept_points"]), water), where)
        elif name == "OVERTURE_GAPS_FILLED":
            put(name, unit, (iso3, _point(r["point"])), where)
        elif name == "OVERTURE_ISLANDS_FROM_GADM":
            ds, level, gid = r["source"].split(" ")
            if ds != "gadm" or level not in ("1", "2", "3"):
                raise ValueError(f"source {r['source']!r} is not `gadm <level> <GID>`")
            if not _points(r["points"]):
                raise ValueError(f"{unit} names no island: its points are empty")
            out[name][unit] = out[name].get(unit, ()) + ((iso3, (ds, int(level), gid), _points(r["points"])),)
    elif table == "text_repairs.tsv":
        if name in ("GADM_COMPLETE_AT_32", "GADM_NON_ADMIN_TYPES"):
            put(name, r["value"], None, where)
        elif name in ("NATIVE_ALTERNATIVE", "NATIVE_ALTERNATIVE_BY_CODE"):
            put(name, r["value"], int(r["replacement"]), where)
        else:
            put(name, r["value"], r["replacement"], where)
    elif table == "dataset_types.tsv":
        put(name, r["word"] if name == "NE_TYPE_CATEGORY" else r["country"], r["category"], where)
    elif table == "source_terms.tsv":
        if name in ("GEOBOUNDARIES_TERMS", "OVERTURE_GEOBOUNDARIES_TERMS"):
            put(name, (r["country"], int(r["level"])), (r["source"], r["licence"]), where)
        else:
            put(name, r["country"], f"{r['source']}, {r['licence']}", where)
    elif table == "code_keys.tsv":
        why = r["#why"]
        if name in ("crosswalk.CONFIRMED_KEYS", "unitcodes.RULED_CODES"):
            put(name, r["code"], (r["key"], why), where)
        elif name == "crosswalk.SOURCE_REFUSALS":
            codes = None if r["codes"] == "all" else frozenset(_items(r["codes"]))
            put(name, (r["dataset"], r["country"]), (codes, why), where)
        elif name == "secondlevel.SHARED_PAIRS":
            pair = frozenset(_items(r["codes"]))
            if len(pair) != 2:
                raise ValueError(f"codes {r['codes']!r} is not two routes")
            put(name, (r["country"], pair), why, where)
        else:
            put(name, r["code"], why, where)
    elif table == "code_repairs.tsv":
        if name == "crosswalk.NE_CODE_CORRECTIONS":
            put(name, (r["code"], "" if r["name"] == "-" else r["name"]), r["replacement"], where)
        elif name == "pcgn.CODE_CORRECTIONS":
            put(name, (r["country"], r["code"]), (r["replacement"], r["#why"]), where)
        else:
            put(name, r["code"], r["replacement"], where)
    elif table == "level0_rulings.tsv":
        code, why = r["code"], r["#why"]
        if name in TUPLES:
            put(name, code, None, where)
        elif name == "level0_derive.RULED":
            put(name, code, {"source": None if r["source"] == "ne" else r["source"], "ruling": why}, where)
        elif name == "outlines.GADM_STATED_IN_COMMENTS":
            put(name, code, r["source"], where)
        else:
            put(name, code, why, where)
    elif table == "card_rulings.tsv":
        code, key, value, why = r["code"], r["key"], r["value"], r["#why"]
        if name in SETS | PLAIN_SETS:
            put(name, code, None, where)
        elif name == "capitals.NOT_SAME_PLACE":
            inner = out[name].setdefault(code, {})
            if key in inner:
                raise ValueError(f"{name} {code}/{key} is listed twice")
            inner[key] = why
        elif name == "capital_native.RULED_AFFIXES":
            inner = out[name].setdefault(code, set())
            if (int(key), value) in inner:
                raise ValueError(f"{name} {code}/{key} is listed twice")
            inner.add((int(key), value))
        elif name == "capital_native.RULED_SCRIPTS":
            put(name, code, value, where)
        elif name == "secondlevel.JOINED_UNIT_NAMES":
            if key != "-" or value in ("", "-"):
                raise ValueError(f"{name} {code}: the key is `-` and the value the English name, not {key!r} {value!r}")
            put(name, code, value, where)
        elif name == "gapground.RULED":
            if key not in ("main", "panel"):
                raise ValueError(f"{name} {code}: the key is `main` or `panel`, not {key!r}")
            at = tuple(tuple(float(v) for v in pair.split()) for pair in value.split(";"))
            if any(len(p) != 2 or not (-180.0 <= p[0] <= 360.0 and -90.0 <= p[1] <= 90.0) for p in at):
                raise ValueError(f"{name} {code}: {value!r} is not `lon lat; lon lat`")
            inner = out[name].setdefault(code, {})
            if key in inner:
                raise ValueError(f"{name} {code}/{key} is listed twice")
            inner[key] = at
        elif name == "textmask.COUNTRY_SCRIPTS":
            put(name, code, tuple(value.split()), where)
        elif name == "audio.REFUSED":
            put(name, (code, key, value), why, where)
        elif name == "iso3166_2.GLOSSED":
            put(name, (code, key), value, where)
        elif name == "fotw.WIKI_CITES_REFUSED":
            put(name, (code, key), why, where)
        elif name == "unitcodes.CODELESS_CURRENCIES":
            if key != "currency":
                raise ValueError(f"{name} {code}: the key is `currency`, not {key!r}")
            put(name, (code, value), why, where)
        else:
            put(name, code, why, where)
    elif table == "no_image_overturned.tsv":
        put(name, r["code"], (r["date"], r["#why"]), where)
    elif table == "excluded_lakes.tsv":
        put(name, r["overture_id"], (r["label"], r["#why"]), where)
    elif table == "question_map_lists.tsv":
        if name == "sharedmaps.HOST_GROUND_UNDER":
            put(name, r["code"], (r["host"], None if r["area"] == "-" else r["area"]), where)
        else:
            if (r["host"], r["area"]) != ("-", "-"):
                raise ValueError(f"{name} takes no host or area")
            put(name, r["code"], None, where)
