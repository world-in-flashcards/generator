"""The Physical Feature notes: one note per natural feature, written as the ``World in Flashcards::Physical`` deck.

Ruled 2026-12-28 by Jens Nordmark (@nordmarj): a feature is an entity of its own, keyed ``P000001``... in
`assets/notes/entities.tsv` (`src.keys`), its map named after that key, its deck a subdeck of the world deck under a
pinned id. Today's features are waters: oceans, seas, gulfs, straits, bays, lakes, lagoons and reservoirs. The note type
is the deck writer's (`wif_deck.physical`), the maps `src/watermaps.py`'s.

The tables, in the data repository (`assets/notes/`):

- ``physical_features.tsv``: one row per feature, keyed on its entity key, its code the feature's Wikidata item (``-``
  where it has none). The values are typed and cited in ``#why``, except those measured on the outline drawn
  (`MEASURED`): ``countries``, the codes of the country cards on its shore, the largest share first; ``partOf``, the code
  of the smallest feature holding 90% of it; ``outlineArea``. ``-`` means deliberately blank.
- ``physical_feature_maps.tsv``: measured, by ``--measure``: which shared map each feature is tapped on, the share of the
  feature it shows and its size there on a phone, and, for a lake, the codes of the subdivision cards on its shore.

What the build generates:

- ``partOf``: the chain of features it lies in, smallest first, ending in its ocean;
- ``qualifier``: the countries of a feature that shares its name with another;
- ``area``: a lake's as its article states it, a sea's as measured on the outline drawn;
- ``kind``: the word the question asks by, `ocean`, `body of water` or `lake`;
- the tags: ``WiF::physical-type::water::<type>``; for a marine feature the tree of the features it lies in,
  ``WiF::ocean::atlantic::mediterranean-sea::adriatic-sea``; every country on its shore; for a lake its subdivisions and
  their UN M49 continents;
- the study order: the oceans, the other seas, the lakes, each the largest first;
- ``source``: the maps' credits and the links the row's ``#why`` cites.

    uv run python -m src.physical --measure --outlines FILE [--apply]       # physical_feature_maps.tsv
    uv run python -m src.physical --maps --outlines FILE [--jobs 4] [--only KEYS]
    uv run python -m src.physical --out out/physical/physical.apkg [--only KEYS]   # the deck alone, manifest.json beside it
"""

from __future__ import annotations

import argparse
import collections
import csv
import functools
import html
import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import genanki
import wif_deck
from wif_deck.package import (FIXED_TIMESTAMP, PARENT_DECK_NAME, PHYSICAL_DECK_ID, PHYSICAL_DECK_NAME, Deck, Note,
                              deck_id_for)
from wif_deck.physical import FIELD_NAMES, PHYSICAL

from . import attribution, citations, datasets, keys, m49, media, safewrite
from .notes import TAG_ROOT, admin_label, continent_tag, country_tag, region_tag, slug

TABLE = datasets.resolve("assets/notes/physical_features.tsv")
MAPS_TABLE = datasets.resolve("assets/notes/physical_feature_maps.tsv")
REGIONS = datasets.resolve("assets/notes/regions.tsv")
MAPS_DIR = Path("build/physical")
NONE, WHY, SEPARATOR = "-", "#why", " | "
KEY_RE = re.compile(r"P[0-9]{6}")
COUNTRY_RE = re.compile(r"[A-Z]{3}")
# The table's coarse kinds, and how the question names each.
KINDS = {"ocean": "ocean", "sea": "body of water", "lake": "lake"}
NOT_A_LAKE = ("lagoon", "salt pan")      # asked for as a body of water
MARINE = ("ocean", "sea")
COLUMNS = ("key", "code", "kind", "category", "placeEng", "placeOri", "language", "placeIPA", "countries", "partOf", "ocean",
           "flowsInto", "flowsIntoCode", "area", "outlineArea", "depth", "elevation", "length", "note", "geomSource",
           "geomId", "mrgid", "s23", "neId", WHY)
MAPS_COLUMNS = ("key", "code", "tapMap", "share", "phonePx", "subdivisions")
# What a program measured on the outline drawn, or read off another column: no `#why` of its own.
MEASURED = frozenset({"kind", "countries", "partOf", "outlineArea", "flowsIntoCode"})
VALUES = tuple(c for c in COLUMNS[2:19])
# The specific kind's tag, where it is not the category's own word.
TYPE_OF = {"bight": "bay", "salt lake": "lake", "salt pan": "lake", "lagoon": "lake", "channel": "strait",
           "passage": "strait", "sound": "bay", "fjord": "bay", "inlet": "bay", "estuary": "bay", "marine area": "sea",
           "basin": "sea"}
TYPES = ("ocean", "sea", "gulf", "bay", "strait", "lake", "reservoir")
LABELS = {"placeEng": "English name", "placeOri": "Native name", "language": "Native name", "placeIPA": "Pronunciation",
          "category": "Kind", "flowsInto": "Flows into", "area": "Area", "depth": "Depth", "elevation": "Surface",
          "length": "Length", "ocean": "Ocean", "note": "Note"}
SHOWN_COUNTRIES = 10            # a longer list folds after the first eight
FOLD_AT = 8
THIN = "\u202f"                 # between the thousands

LAND_CREDIT = "Natural Earth (public domain), https://www.naturalearthdata.com/"
MARINE_CREDIT = "Flanders Marine Institute, https://www.marineregions.org/"
OUTLINE_CREDITS = (
    ("Overture", "Overture Maps Foundation, overturemaps.org; © OpenStreetMap contributors (ODbL), "
                 "https://www.openstreetmap.org/copyright"),
    ("IHO S-23 v3", "Flanders Marine Institute (2018). IHO Sea Areas, version 3. https://doi.org/10.14284/323 (CC BY-NC-SA 4.0)"),
    ("SeaVoX", "British Oceanographic Data Centre, SeaVoX Salt and Fresh Water Body Gazetteer v19, through Marine Regions, "
               "https://www.marineregions.org/ (CC BY 4.0)"),
    ("GOaS", "Flanders Marine Institute (2021). Global Oceans and Seas, version 1. https://doi.org/10.14284/542 (CC BY 4.0)"),
    ("Marine Regions gazetteer", MARINE_CREDIT + " (CC BY 4.0)"),
    ("HydroLAKES", "HydroLAKES 1.0, Messager et al. (2016), https://www.hydrosheds.org/products/hydrolakes (CC BY 4.0)"),
    ("Natural Earth", LAND_CREDIT),
)


class FeatureTableError(ValueError):
    """The features' tables cannot be built from: every problem at once."""


# ------------------------------------------------------------------------------------------------- reading


def read_tsv(path: Path) -> list[dict[str, str]]:
    csv.field_size_limit(1 << 30)
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return [{k: (v or "") for k, v in row.items()} for row in csv.DictReader(fh, delimiter="\t", quoting=csv.QUOTE_NONE)]


def value(row: dict[str, str], name: str) -> str:
    """A cell as a card shows it: ``-`` is deliberately blank."""
    v = row.get(name, "").strip()
    return "" if v == NONE else v


def split(cell: str) -> list[str]:
    return [p.strip() for p in cell.split(SEPARATOR.strip()) if p.strip() and p.strip() != NONE]


def countries_of(path: Path = REGIONS) -> dict[str, str]:
    """``code -> English name`` of every card, the subdivisions' too, for the tags. A country's as the region cards' own
    `admin` label and tag write it: ``Georgia``, not ``Georgia (country)``."""
    return {r["code"]: admin_label(r["placeEng"]) if COUNTRY_RE.fullmatch(r["code"]) else r["placeEng"] for r in read_tsv(path)}


def load_table(path: Path = TABLE, names: dict[str, str] | None = None) -> list[dict[str, str]]:
    """The table's rows in key order; every problem reported at once."""
    rows, problems, seen = read_tsv(path), [], set()
    codes = {code_of(r) for r in rows}
    kinds = {code_of(r): r.get("kind") for r in rows}
    for n, row in enumerate(rows, start=2):
        at = f"line {n} {row.get('placeEng')}"
        key = row.get("key", "")
        if not KEY_RE.fullmatch(key):
            problems.append(f"{at}: {key!r} is not a feature's key (mint it: `python -m src.keys --mint --apply`)")
        if key in seen:
            problems.append(f"{at}: {key} twice")
        seen.add(key)
        if not row.get("placeEng") or not row.get("category") or row.get("kind") not in KINDS:
            problems.append(f"{at}: a name, a category and a kind ({', '.join(KINDS)}) are all needed")
        if feature_type(row) not in TYPES:
            problems.append(f"{at}: category {row.get('category')!r} has no type tag")
        for name in ("partOf", "ocean"):
            if value(row, name) and value(row, name) not in codes:
                problems.append(f"{at}: {name} {row[name]!r} is no feature's code")
        if value(row, "ocean") and kinds.get(value(row, "ocean")) != "ocean":
            problems.append(f"{at}: ocean {row['ocean']!r} is no ocean")
        for name in ("area", "outlineArea", "depth", "elevation", "length"):
            if value(row, name) and not re.fullmatch(r"-?[0-9]+(\.[0-9]+)?", value(row, name)):
                problems.append(f"{at}: {name} {row[name]!r} is not a number")
        if names is not None and (stray := [c for c in split(row.get("countries", "")) if c not in names]):
            problems.append(f"{at}: no card for {' '.join(stray)}")
        reasons = attribution.parse(row.get(WHY, ""))
        for name in VALUES:
            if row.get(name) and name not in MEASURED and not reasons.get(name):
                problems.append(f"{at}: {name} has a value and no `#why`")
    parents = {code_of(r): value(r, "partOf") for r in rows}
    for code in parents:
        seen_codes, at_code = set(), code
        while at_code:
            if at_code in seen_codes:
                problems.append(f"{code}: its `partOf` chain runs in a circle")
                break
            seen_codes.add(at_code)
            at_code = parents.get(at_code, "")
    if problems:
        raise FeatureTableError(f"{path}: {len(problems)} problem(s): " + "; ".join(problems))
    return sorted(rows, key=lambda r: r["key"])


def code_of(row: dict[str, str]) -> str:
    return value(row, "code") or row.get("key", "")


def guids(rows: list[dict[str, str]], entities: list[keys.Entity]) -> dict[str, str]:
    """``key -> frozen GUID`` from the features' entities; a row whose key no live entity holds, or whose code is not its
    entity's, is refused (every problem at once)."""
    by_key = {e.key: e for e in entities if keys.is_feature(e)}
    out, problems = {}, []
    for row in rows:
        entity = by_key.get(row["key"])
        if entity is None:
            problems.append(f"{row['key']} {row['placeEng']}: no entities.tsv row (`python -m src.keys --mint`)")
        elif entity.code != code_of(row):
            problems.append(f"{row['key']} {row['placeEng']}: entities.tsv holds {entity.code}, the table {code_of(row)}")
        elif entity.status != keys.LIVE:
            problems.append(f"{row['key']} {row['placeEng']}: its entity is {entity.status}")
        else:
            out[row["key"]] = entity.guid
    if problems:
        raise FeatureTableError(f"{len(problems)} problem(s): " + "; ".join(problems))
    return out


def chain(row: dict[str, str], by_code: dict[str, dict[str, str]]) -> list[str]:
    """The codes of the features it lies in, smallest first, its ocean last."""
    out, at = [], value(row, "partOf")
    while at and at not in out:
        out.append(at)
        at = value(by_code[at], "partOf")
    ocean = value(row, "ocean")
    if ocean and ocean not in out:
        out.append(ocean)
    return out


# ------------------------------------------------------------------------------------------------- the fields


def number(v: str) -> str:
    """``389000`` -> ``389 000``, a thin space between the thousands; a decimal only under ten, a half rounded up
    (``20.5`` -> ``21``)."""
    x = abs(float(v))
    if x < 10 and x != int(x):
        return f"{x:g}"
    return f"{math.floor(x + 0.5):,}".replace(",", THIN)


def surface(v: str) -> str:
    x = float(v)
    return "Surface at sea level" if x == 0 else f"Surface {number(v)} m {'below' if x < 0 else 'above'} sea level"


def country_list(codes: list[str], names: dict[str, str]) -> str:
    """The countries by name, the largest share of the shore first; the tail of a long list folds."""
    shown = [html.escape(names[c], quote=False) for c in codes]
    if len(shown) <= SHOWN_COUNTRIES:
        return ", ".join(shown)
    rest = shown[FOLD_AT:]
    return (", ".join(shown[:FOLD_AT]) + f'<details class="more"><summary>and {len(rest)} more</summary>'
            + ", ".join(rest) + "</details>")


def feature_type(row: dict[str, str]) -> str:
    return TYPE_OF.get(row.get("category", ""), row.get("category", ""))


def tags_of(row: dict[str, str], by_code: dict[str, dict[str, str]], names: dict[str, str], subdivisions: list[str]) -> list[str]:
    tags = {f"{TAG_ROOT}::physical-type::water::{feature_type(row)}"}
    countries = split(row.get("countries", ""))
    if row["kind"] in MARINE:
        line = [row, *(by_code[c] for c in chain(row, by_code))][::-1]
        ocean = slug(re.sub(r"\s+Ocean$", "", line[0]["placeEng"]))
        tags.add("::".join([TAG_ROOT, "ocean", ocean, *(slug(r["placeEng"]) for r in line[1:])]))
    else:
        within = collections.defaultdict(list)
        for code in subdivisions:
            within[keys_country(code)].append(code)
        for iso3 in countries:
            tags |= {continent_tag(iso3, c) for c in within.get(iso3) or [None]}
        tags |= {region_tag(names[keys_country(c)], names[c]) for c in subdivisions if c in names}
    tags |= {country_tag(names[c]) for c in countries}
    return sorted(tags - {""})


def keys_country(code: str) -> str:
    from . import notedata

    return notedata.country_of(code)


def map_credits(*sources: str) -> list[str]:
    """The credits of the outlines the maps draw, the land's first."""
    lines = [LAND_CREDIT]
    for mark, credit in OUTLINE_CREDITS:
        if any(mark in s for s in sources) and credit not in lines:
            lines.append(credit)
    return lines


def value_links(reasons: dict[str, str], fields: dict[str, str], resolver) -> list[str]:
    grouped: dict[tuple, list[str]] = {}
    for name, label in LABELS.items():
        if fields.get(name) and reasons.get(name) and (links := tuple(resolver.links(reasons[name]))):
            labels = grouped.setdefault(links, [])
            if label not in labels:
                labels.append(label)
    return [f"<i>{html.escape(', '.join(labels), quote=False)}</i>: " + ", ".join(
        f'<a href="{html.escape(url)}">{html.escape(text, quote=False)}</a>' for text, url in links)
        for links, labels in grouped.items()]


# ------------------------------------------------------------------------------------------------- the build


@dataclass
class FeatureNote:
    key: str
    guid: str
    fields: dict[str, str]
    tags: list[str]
    media: list[Path] = field(default_factory=list)

    def ordered_fields(self) -> list[str]:
        return [self.fields.get(name, "") for name in FIELD_NAMES]


def study_order(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    kinds = list(KINDS)
    return sorted(rows, key=lambda r: (kinds.index(r["kind"]), -float(value(r, "area") or value(r, "outlineArea") or 0), r["key"]))


def waters_on(path: Path) -> dict[str, set[str]]:
    """``code -> the codes it lies in`` of every water a tap map holds."""
    return {code: set(inside.split()) for code, inside in
            re.findall(r'data-code="([^"]+)"[^>]*data-in="([^"]*)"', path.read_text(encoding="utf-8"))}


def build_notes(rows: list[dict[str, str]], placed: dict[str, dict[str, str]], guid_of: dict[str, str], names: dict[str, str],
                maps_dir: Path, resolver=None, only=None) -> list[FeatureNote]:
    """One note per row (of ``only``'s keys, where given), in study order. Refused, every problem at once: a map that is
    not drawn, a feature its tap map does not show, a tap map with no wrong answer to give."""
    by_code = {code_of(r): r for r in rows}
    twice = {n for n, k in collections.Counter(r["placeEng"] for r in rows).items() if k > 1}
    tap_waters: dict[str, dict[str, set[str]]] = {}
    problems, notes = [], []
    for row in study_order(rows):
        if only is not None and row["key"] not in only:
            continue
        key, code, name = row["key"], code_of(row), row["placeEng"]
        lake = row["kind"] == "lake"
        fields = {n: html.escape(value(row, n), quote=False) for n in ("placeEng", "placeOri", "placeIPA", "language", "category",
                                                                        "flowsInto", "note")}
        codes = split(row.get("countries", ""))
        lies_in = chain(row, by_code)
        area = value(row, "area") if lake else value(row, "area") or value(row, "outlineArea")
        fields |= {"kind": KINDS["sea" if row["category"] in NOT_A_LAKE else row["kind"]], "countries": country_list(codes, names),
                   "partOf": ", ".join(html.escape(by_code[c]["placeEng"], quote=False) for c in lies_in),
                   "ocean": html.escape(by_code[value(row, "ocean")]["placeEng"], quote=False) if value(row, "ocean") else "",
                   "area": number(area) if area else "", "depth": number(row["depth"]) if value(row, "depth") else "",
                   "length": number(row["length"]) if value(row, "length") else "",
                   "elevation": surface(row["elevation"]) if value(row, "elevation") else "",
                   "wifKey": key, "featureCode": code}
        if name in twice:
            fields["qualifier"] = ", ".join(html.escape(names[c], quote=False) for c in codes)
        note = FeatureNote(key, guid_of[key], fields, [])
        own, place = maps_dir / f"{key}-m.svg", placed.get(key)
        if place is None:
            problems.append(f"{key} {name}: no row in {MAPS_TABLE.name} (`python -m src.physical --measure --apply`)")
            continue
        tap = maps_dir / place["tapMap"]
        for path in (own, tap):
            if not path.exists():
                problems.append(f"{key} {name}: {path.name} is not drawn (`python -m src.physical --maps`)")
        if own.exists() and tap.exists():
            if tap.name not in tap_waters:
                tap_waters[tap.name] = waters_on(tap)
            there = tap_waters[tap.name]
            if code not in there:
                problems.append(f"{key} {name}: {tap.name} does not show it")
            elif not any(c != code and code not in inside for c, inside in there.items()):
                problems.append(f"{key} {name}: {tap.name} offers no wrong answer")
            fields["map"] = f'<img src="{own.name}">'
            fields["questionMap"] = f'<img src="{tap.name}" data-code="{code}">'
            note.media = [own, tap]
            drawn = [by_code[c]["geomSource"] for c in there if c in by_code]
            if any("Overture" in s for s in (row["geomSource"], *drawn)):
                fields["mapCredit"] = citations.MAP_CREDIT
            mine, others = map_credits(row["geomSource"]), map_credits(*drawn)
            credits = mine + [f"On the map to tap: {c}" for c in others if c not in mine]
            links = value_links(attribution.parse(row.get(WHY, "")), {n: value(row, n) for n in LABELS}, resolver) if resolver else []
            fields["source"] = citations.headed([("Map", [html.escape(c, quote=False) for c in credits]), (citations.HEADING, links)])
        note.tags = tags_of(row, by_code, names, split(place["subdivisions"]))
        notes.append(note)
    if problems:
        raise FeatureTableError(f"{len(problems)} problem(s): " + "; ".join(problems))
    return notes


def own_deck() -> Deck:
    return Deck(PHYSICAL_DECK_ID, PHYSICAL_DECK_NAME, f"<p>Data sources and licences: see the {PARENT_DECK_NAME} deck.</p>")


def package_notes(notes: list[FeatureNote], deck: Deck | None = None, start: int = 1) -> list[Note]:
    deck = deck or own_deck()
    return [Note(guid=n.guid, fields=n.ordered_fields(), tags=n.tags, note_type=PHYSICAL, deck=deck, due=i)
            for i, n in enumerate(notes, start=start)]


def write_deck(notes: list[FeatureNote], out: Path, timestamp: int = FIXED_TIMESTAMP) -> Path:
    """The features alone: the top-level deck, as the world build packages it, and their own subdeck."""
    from .deck import top_description

    top, own = Deck(deck_id_for(PARENT_DECK_NAME), PARENT_DECK_NAME, top_description()), own_deck()
    return wif_deck.write_package(package_notes(notes, own), out, decks=[top, own],
                                  media_paths=sorted({p for n in notes for p in n.media}), timestamp=timestamp)


@dataclass
class FeatureSet:
    """The built feature notes, ready to package beside the regions."""

    notes: list[FeatureNote]

    @property
    def media(self) -> list[Path]:
        return sorted({p for n in self.notes for p in n.media})

    @staticmethod
    def own_deck() -> Deck:
        return own_deck()

    def package_notes(self, deck: Deck | None = None, start: int = 1) -> list[Note]:
        return package_notes(self.notes, deck, start)


def build(store: Path, shared_maps: Path, maps_dir: Path, names: dict[str, str] | None = None, resolver=None, jobs: int = 4,
          log=print) -> FeatureSet:
    """Every feature's note, its outline rebuilt and its maps drawn where their inputs moved: the world build's."""
    from . import wateroutlines

    names = names or countries_of()
    rows = load_table(TABLE, names)
    placed = {r["key"]: r for r in read_tsv(MAPS_TABLE)}
    outlines = load_outlines(wateroutlines.ensure(maps_dir / "outlines.gpkg", rows, jobs=jobs, log=log), rows)
    draw(rows, placed, outlines, region_views(shared_maps), store, maps_dir, jobs=jobs, log=log)
    return FeatureSet(build_notes(rows, placed, guids(rows, keys.load_entities(every=True)), names, maps_dir,
                                  resolver or citations.Resolver.load(), None))


def card_counts(notes: list[FeatureNote]) -> dict[str, int]:
    model = PHYSICAL.model()
    counts = {t["name"]: 0 for t in PHYSICAL.templates}
    for n in notes:
        for card in genanki.Note(model=model, fields=n.ordered_fields(), guid=n.guid).cards:
            counts[PHYSICAL.templates[card.ord]["name"]] += 1
    return counts


def manifest_section(notes: list[FeatureNote]) -> dict:
    return {"deck": {"name": PHYSICAL_DECK_NAME, "deck_id": PHYSICAL_DECK_ID, "model_id": PHYSICAL.model_id,
                     "model_name": PHYSICAL.name},
            "table": datasets.label(TABLE), "note_count": len(notes), "card_counts": card_counts(notes),
            "notes": [{"key": n.key, "guid": n.guid, "tags": n.tags, "media": [p.name for p in n.media],
                       "fields": {k: v for k, v in n.fields.items() if v}} for n in sorted(notes, key=lambda n: n.key)]}


# ------------------------------------------------------------------------------------------------- the maps


def load_outlines(path: Path, rows: list[dict[str, str]]) -> dict[str, tuple]:
    """``key -> (outline, the world layer's lake it replaces or None)`` from a GeoPackage: a layer ``outlines`` and a layer
    ``replaced``, each with a ``key``. A row with no outline is refused."""
    import geopandas as gpd

    frame, old = gpd.read_file(path, layer="outlines"), gpd.read_file(path, layer="replaced")
    replaced = dict(zip(old["key"], old.geometry))
    out = {k: (g, replaced.get(k)) for k, g in zip(frame["key"], frame.geometry)}
    if missing := [f"{r['key']} {r['placeEng']}" for r in rows if r["key"] not in out]:
        raise FeatureTableError(f"{path}: no outline for " + ", ".join(missing))
    return out


def waters(rows: list[dict[str, str]], outlines: dict[str, tuple]) -> list:
    from .watermaps import Water

    by_code = {code_of(r): r for r in rows}
    return [Water(r["key"], code_of(r), r["placeEng"], r["kind"] == "lake", outlines[r["key"]][0],
                  tuple(chain(r, by_code)), outlines[r["key"]][1]) for r in rows]


def region_views(shared_maps: Path) -> dict[str, tuple]:
    """``M49-039 -> (crs, extent, width, height)`` of the country cards' shared region maps (`shared_maps.json`)."""
    maps = json.loads(Path(shared_maps).read_text(encoding="utf-8"))["qmaps"]
    return {stem: tuple(entry["view"]) for stem, entry in sorted(maps.items()) if stem.startswith(media.M49_PREFIX + "-")}


def sample(geom, side: int = 50):
    """Points spread evenly by area over an outline, in lon/lat: the share of them on a map is the share of its area."""
    import numpy as np
    import shapely

    b = geom.bounds
    g = shapely.make_valid(shapely.simplify(geom, 0.02, preserve_topology=False) if geom.area > 1 else geom)
    shapely.prepare(g)
    z = np.linspace(math.sin(math.radians(b[1])), math.sin(math.radians(b[3])), side + 2)[1:-1]
    x, z = np.meshgrid(np.linspace(b[0], b[2], side + 2)[1:-1], z)
    x, y = x.ravel(), np.degrees(np.arcsin(z)).ravel()
    inside = shapely.contains_xy(g, x, y)
    if inside.sum() >= 5:
        return x[inside], y[inside]
    c = shapely.get_coordinates(geom)
    return c[:, 0], c[:, 1]


@functools.cache
def _projection(crs: str) -> tuple:
    """``(its centre's longitude, latitude, lon/lat -> map)`` of a region map's projection."""
    import pyproj

    from .watermaps import _centre

    return (*_centre(crs), pyproj.Transformer.from_crs(4326, crs, always_xy=True).transform)


def best_map(points, views: dict[str, tuple], phone_px: float = 375.0) -> tuple[str, float, float]:
    """The region map that shows most of a feature (to a tenth of its area), and among those the one that shows it
    largest: ``(stem, share, its longer side in px on a phone)``."""
    import numpy as np

    x, y = points
    best = []
    for stem, (crs, extent, width, _) in views.items():
        lon, lat, project = _projection(crs)
        near = (np.sin(np.radians(y)) * math.sin(math.radians(lat))
                + np.cos(np.radians(y)) * math.cos(math.radians(lat)) * np.cos(np.radians(x - lon))) > 0
        u, v = project(x, y)
        on = near & (u > extent[0]) & (u < extent[2]) & (v > extent[1]) & (v < extent[3])
        if on.any():
            px = max(np.ptp(u[on]), np.ptp(v[on])) / (extent[2] - extent[0]) * phone_px
            best.append((round(float(on.mean()), 1), round(float(px), 1), stem, float(on.mean())))
    _, px, stem, share = max(best, key=lambda t: (t[0], t[1], t[2]))
    return stem, share, px


def shore_subdivisions(geom, countries: list[str], layers, reach: float = 0.02) -> list[str]:
    """The subdivision cards of ``countries`` on a lake's shore, the largest share first: those whose land meets the lake
    grown by ``reach`` degrees. ``layers``: ``iso3 -> (polygons, their cards' codes)``."""
    import numpy as np
    import shapely

    lake = shapely.make_valid(shapely.simplify(geom, 0.005)).buffer(reach, quad_segs=2)
    b, share = lake.bounds, collections.Counter()
    for iso3 in countries:
        polys, codes = layers(iso3)
        if not len(polys):
            continue
        box = shapely.bounds(polys)
        for i in np.nonzero((box[:, 0] < b[2]) & (box[:, 2] > b[0]) & (box[:, 1] < b[3]) & (box[:, 3] > b[1]))[0]:
            share[codes[i]] += shapely.intersection(shapely.make_valid(shapely.clip_by_rect(polys[i], *b)), lake).area
    return sorted((c for c, area in share.items() if area > 0), key=lambda c: (-share[c], c))


def subdivision_layers(store: Path):
    """``iso3 -> (polygons, codes)`` of a country's subdivision cards from the prepared store, each country read once."""
    import numpy as np
    import shapely

    from .watermaps import host

    entries = host(store).entries

    @functools.cache
    def layer(iso3: str) -> tuple:
        held = entries.country(iso3)[0].siblings
        if held is None:
            return np.zeros(0, dtype=object), []
        parts = held.levels[sorted(held.levels)[len(held.levels) // 2]]
        return (shapely.from_ragged_array(shapely.GeometryType.POLYGON, parts.coords, (parts.ring_offsets, parts.part_offsets)),
                [held.labels[r] for r in parts.part_row])

    return layer


def measure(rows, outlines, views, store: Path, live: set[str], log=print) -> list[dict[str, str]]:
    from .watermaps import WORLD_STEM

    layers = subdivision_layers(store)
    out = []
    for r in rows:
        geom = outlines[r["key"]][0]
        if r["kind"] == "ocean":
            stem, share, px = WORLD_STEM, 1.0, 375.0
        else:
            stem, share, px = best_map(sample(geom), views)
        subs = [c for c in shore_subdivisions(geom, split(r["countries"]), layers) if c in live] if r["kind"] == "lake" else []
        out.append({"key": r["key"], "code": code_of(r), "tapMap": f"{stem}-w.svg", "share": f"{share:.2f}",
                    "phonePx": f"{px:.0f}", "subdivisions": SEPARATOR.join(subs)})
    log(f"{len(out)} features on {len({m['tapMap'] for m in out})} tap maps; "
        f"{sum(1 for m in out if float(m['share']) < 0.9)} shown less than nine tenths")
    return out


def _draw(job: tuple) -> tuple[str, dict]:
    """One map, in a worker: ``(kind, name, waters, view, store, out)``; with its name, what it read of the countries
    (`src/worldreads.py`)."""
    from . import watermaps, worldreads

    kind, name, given, view, store, out = job
    eng = _HOSTS.setdefault(store, None) or _HOSTS.__setitem__(store, watermaps.host(Path(store))) or _HOSTS[store]
    path = Path(out) / name
    with worldreads.recording() as ledger:
        if kind == "own":
            watermaps.WaterCard(eng, given).draw_map(path)
        else:
            svg = watermaps.world_tap_map(eng, given) if kind == "world" else watermaps.region_tap_map(eng, given, view)
            path.write_text(svg, encoding="utf-8", newline="")
    return name, {worldreads.READS_KEY: ledger.as_stats()}


_HOSTS: dict = {}


def draw(rows, placed, outlines, views, store: Path, out: Path, only=None, jobs: int = 4, log=print) -> int:
    """The maps of ``only``'s features (every one, where not given) and the tap maps they are asked on; one drawn from the
    same outline, land and code before is kept (``index.json`` beside them). The land is the store's world entry; a map none
    of whose reads of it moved is kept too (`worldreads.Book`, beside them)."""
    import shapely
    from concurrent.futures import ProcessPoolExecutor, as_completed

    from . import prepared, watermaps, worldreads

    out.mkdir(parents=True, exist_ok=True)
    index_path = out / media.INDEX_FILENAME
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {}
    held = {"world": prepared.contents(Path(store), "world"), "sea": prepared.contents(Path(store), "sea")}
    # The land whole, and without the countries' outlines and crossings, which a map's record holds as it read them.
    land, rest = watermaps.digest(held), watermaps.digest(
        {kind: {k: v for k, v in of.items() if k not in ("countries", "world_crossings")} for kind, of in held.items()})
    book = worldreads.Book(out, lambda: worldreads.Now(Path(store)))
    every = waters(rows, outlines)
    ident = {w.key: watermaps.digest(shapely.to_wkb(w.geom), shapely.to_wkb(w.old) if w.old is not None else b"", w.code, w.name,
                                     list(w.inside)) for w in every}
    want = [w for w in every if only is None or w.key in only]

    def keyed(*parts) -> tuple[str, str]:
        """A map's keys as everything stands and without the countries' outlines."""
        return watermaps.digest(land, *parts), watermaps.digest(rest, *parts)

    keys = {f"{w.key}-m.svg": keyed(ident[w.key]) for w in want}
    tasks = {f"{w.key}-m.svg": ("own", w, None) for w in want}
    for name in sorted({placed[w.key]["tapMap"] for w in want}):
        stem = name[:-len("-w.svg")]
        if stem == watermaps.WORLD_STEM:
            oceans = [w for w, r in zip(every, rows) if r["kind"] == "ocean"]
            keys[name], tasks[name] = keyed([ident[w.key] for w in oceans]), ("world", oceans, None)
        else:
            keys[name] = keyed([ident[w.key] for w in every], views[stem])
            tasks[name] = ("region", every, views[stem])
    todo = {n: t for n, t in tasks.items()
            if index.get(n) != book.key(n, keys[n][0], lambda n=n: keys[n][1]) or not (out / n).exists()}
    log(f"{len(tasks)} maps, {len(todo)} to draw")
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        running = [pool.submit(_draw, (t[0], n, t[1], t[2], str(store), str(out)))
                   for n, t in sorted(todo.items(), key=lambda i: i[1][0] == "own")]
        for k, done in enumerate(as_completed(running), start=1):
            name, stats = done.result()
            index[name] = keys[name][0]
            book.put(name, *keys[name], stats[worldreads.READS_KEY])
            index_path.write_text(json.dumps(index, indent=1, sort_keys=True) + "\n", encoding="utf-8")
            if k % 10 == 0 or k == len(running):
                log(f"{k}/{len(running)}")
    book.flush()
    return len(todo)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.physical", description="The Physical Feature notes: their maps, and their deck alone.")
    ap.add_argument("--out", type=Path, help="the .apkg to write; manifest.json is written beside it")
    ap.add_argument("--maps", action="store_true", help="draw the maps into --maps-dir")
    ap.add_argument("--measure", action="store_true", help=f"{MAPS_TABLE.name}: each feature's tap map and subdivisions")
    ap.add_argument("--outlines", type=Path, help="with --maps, --measure: the features' outlines (a GeoPackage)")
    ap.add_argument("--store", type=Path, default=Path("build/store"), help="the prepared store")
    ap.add_argument("--shared-maps", type=Path, default=Path("build/media/shared_maps.json"))
    ap.add_argument("--maps-dir", type=Path, default=MAPS_DIR)
    ap.add_argument("--only", type=Path, help="a file of keys, one a line: these features alone")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--apply", action="store_true", help="with --measure: write the table (else a dry run)")
    args = ap.parse_args(argv)
    if not (args.out or args.maps or args.measure):
        ap.error("--out, --maps or --measure")
    if (args.maps or args.measure) and not args.outlines:
        ap.error("--maps and --measure need --outlines")
    try:
        names = countries_of()
        rows = load_table(TABLE, names)
        entities = keys.load_entities(every=True)
        guid_of = guids(rows, entities)
        only = None
        if args.only:
            only = {k.split()[0] for k in args.only.read_text(encoding="utf-8").splitlines() if k.strip()}
            if stray := only - set(guid_of):
                raise FeatureTableError(f"{args.only}: no such feature: {' '.join(sorted(stray))}")
        if args.measure or args.maps:
            outlines, views = load_outlines(args.outlines, rows), region_views(args.shared_maps)
        if args.measure:
            live = {e.code for e in entities if keys.is_card(e) and e.status == keys.LIVE}
            table = measure(rows, outlines, views, args.store, live)
            if args.apply:
                safewrite.write_text(MAPS_TABLE, "\t".join(MAPS_COLUMNS) + "\n" + "".join(
                    "\t".join(r[c] for c in MAPS_COLUMNS) + "\n" for r in table), encoding="utf-8-sig")
                print(f"wrote {MAPS_TABLE}")
        if not (args.maps or args.out):
            return 0
        placed = {r["key"]: r for r in read_tsv(MAPS_TABLE)}
        if args.maps:
            draw(rows, placed, outlines, views, args.store, args.maps_dir, only, args.jobs)
        if not args.out:
            return 0
        notes = build_notes(rows, placed, guid_of, names, args.maps_dir, citations.Resolver.load(), only)
    except (FeatureTableError, keys.KeysError, m49.M49Problem) as exc:
        print(exc, file=sys.stderr)
        return 2
    from . import datalock
    from .deck import build_stamp

    data_state, media_state = datalock.state(datalock.DATA), datalock.state(datalock.MEDIA)
    stamp, stamped = build_stamp(Path(__file__).resolve().parent.parent, data_state, media_state)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    write_deck(notes, args.out, timestamp=stamp)
    args.out.with_name("manifest.json").write_text(json.dumps(manifest_section(notes), indent=2, ensure_ascii=False) + "\n",
                                                   encoding="utf-8")
    counts = card_counts(notes)
    print(f"stamped {stamp} ({stamped})\n{len(notes)} notes, {sum(counts.values())} cards -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
