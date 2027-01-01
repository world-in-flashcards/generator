"""The decided point of each capital city: `assets/notes/capital_points.tsv`.

    uv run python -m src.capitalpick --pick            # dry run: counts, every question, what would change (~3 min)
    uv run python -m src.capitalpick --pick --apply    # write assets/notes/capital_points.tsv
    uv run python -m src.capitalpick --pick --codes IQ-KR TZ-ZN --apply   # these cards' rows alone, the rest kept
    uv run python -m src.capitalpick --questions       # dry run: the questions as questions.tsv would take them
    uv run python -m src.capitalpick --questions --apply              # merge them into questions.tsv
    uv run python -m src.capitalpick --questions --questions-tsv FILE # or write them to FILE, questions.tsv's format

What it is for
--------------

R1's working table: what each source says of a capital's point and which one the rule takes. **Since
2026-10-19 it is not the authority** (ruled by Jens Nordmark (@nordmarj): "I think the real coordinate
should be in regions.tsv since its unchanging"): the decided coordinate is ``capitalCoord`` in `regions.tsv`,
which ``geo-deck --fill-capital-coord`` (src/capitalcoord.py) fills from this table's ``point`` rows, and
the capital's dot on the capital cards' map (src/capitaldot.py) reads that cell, never this table - the dot
only names this table's source and cite where its point is the cell's. Five sources place a capital, and none is an
authority: GeoNames' populated-place point of the card's current ``P36``
item (:func:`src.geonames.city_point`), Overture's and Natural Earth's capital points in
``reports/capitals.json`` (``geo-deck --capitals``), English Wikipedia's coordinates for the capitals
no other source places (:mod:`src.capitalpoints`), and **the PCGN Toponymic Factfiles' centre of the
card's first-level unit** (:func:`src.pcgn.centre_points`, added 2026-10-21 by Jens Nordmark (@nordmarj)):
the factfile row joined on the card's code, never a name, less the rows `assets/notes/pcgn_bad_rows.tsv`
names (a point the factfile prints wrongly, or one our extraction reads wrongly). This
module combines them by one rule and writes one row per capital city.

**A city whose capital is the city itself** (its `category` one of ``capitalpoints.CITY_ITSELF_CATEGORIES``; ruled
2026-12-24 by Jens Nordmark (@nordmarj): "the city itself is capital not some tiny subunits within the city") takes
GeoNames' populated place of the card's own item instead of its ``P36``'s, which names a district within the city;
a point its source ties to the card's own item counts, one tied to another item never does, one tied to none only
where it names the city, and none counts for standing near a named one (:func:`counting`).

The rule, R1 at 10 km
---------------------

Ruled 2026-10-19 by Jens Nordmark (@nordmarj), on the measurement of the four sources' agreement (3,799
points and 81 questions measured):

1. **Only a point that names the capital counts** (:func:`counting`): one of the names its source gives it
   folds to the city's name, or is a near-spelling of it (:func:`near_spelling`: ``Kochani``/``Kočani``,
   ``St Peter``/``Saint Peter``), **or it stands within 5 km (:data:`SAME_PLACE_KM`) of a point that does**.
   Two sources agreeing on a place of another name never make it our capital - a rule that let them would
   take Ouidah for Allada, Francistown for Masunga. A point that counts for nothing is
   "another place" - the source's own capital, or a namesake - and is reported, never used. Wikipedia's
   point is the ``capitalEng`` article's by construction, so it names the capital. The capital itself is
   already joined by code; the name only says which of a source's points is the one for it.
2. **With three sources or more, a source more than 10 km (:data:`AGREE_KM`) from every other is dropped**,
   where at least two remain (:func:`pick`'s ``outvoted``).
3. **Priority GeoNames > Overture > PCGN > English Wikipedia > Natural Earth** (:data:`PRIORITY`; PCGN third,
   ruled 2026-10-21 by Jens Nordmark (@nordmarj)), **preferring the first whose point is inside the card's
   region** (within :data:`INSIDE_KM`: a coast or a generalised edge).
4. **A question** where the chosen point is more than 10 km from another counting source (``disagree``),
   where a lone point lies more than 2 km outside its region (``outside``), or where every point the
   sources give the card names another place (``another-place``). **A point outside its region that two
   sources agree on stands** (``seat-outside``): the capital rule (ruled 2026-10-04 by Jens Nordmark
   (@nordmarj)) puts a capital where the unit's government actually sits, which may be outside the unit.
5. **A split capital (``Gwangju / Muan / Suncheon``) is one row per city**; ``-`` has none; a city no
   source places at all has no row (it is listed by the dry run).

The table
---------

``assets/notes/capital_points.tsv``, written with a BOM like the other tables::

    code  city  lat  lon  source  cite  outcome  #why

- ``source`` is ``geonames``, ``overture``, ``pcgn``, ``wikipedia`` or ``naturalearth``; ``cite`` the chosen point's
  own cite: ``geonames:<id> (GeoNames dump <date>, allCountries.zip sha256:<16>)``,
  ``overture:<division id> (release <release>)``, ``web:<sha16> (<factfile> p.<page>, <code> centre '<name>')``
  for PCGN, ``wiki:en:<pageid>@<revid> (<title>)``,
  ``naturalearth:ne_10m_populated_places <version> "<name>"``.
- ``outcome`` is ``point`` or ``question``. A question row keeps the point the rule would choose (empty
  where every point names another place), so a person answering it sees what is there; only a ``point``
  row is a decided point.
- ``#why`` names every source compared, its distance from the chosen point and outside the region, what
  was dropped and why, and the rule; it is impersonal, because the rows apply a ruling.
- **A row a person edited is never overwritten**: one whose ``#why`` names a person, as ``Jens Nordmark
  (@nordmarj)`` (:data:`PERSON`, as ``reading.PERSON``). A machine row for a city the card no longer has
  is dropped, a person's kept and reported. **A question is answered in `regions.tsv`** (since 2026-10-19): the
  card's ``capitalCoord`` cell written by a person, with a ``#why`` saying who decided and why - the fill
  never overwrites it. Editing a row here still works, and is kept, but reaches a card only through a fill
  into an empty ``capitalCoord`` cell.

The questions go to ``questions.tsv`` as ``(code, capitalPoint)``, source ``capital-points``, one row per card
(a cell holds one question), through :func:`src.questions.merge`, so a ruling there survives a rerun. Not on
``capitalEng`` (decided 2026-10-19): a point question is not a question about which city is the capital, it must
not hold back a ``capitalEng`` fill, and 27 cards' ``capitalEng`` already hold a settled question that a merge
would never rewrite. ``--field`` raises them on another name.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import difflib
import io
import json
import math
import re
import statistics
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import safewrite
from .qualify import base_name
from .text import fold_tight
from . import datasets

TABLE_FILE = "capital_points.tsv"
COLUMNS = ("code", "city", "lat", "lon", "source", "cite", "outcome", "#why")

GEONAMES = "geonames"
OVERTURE = "overture"
WIKIPEDIA = "wikipedia"
NATURAL_EARTH = "naturalearth"
PCGN = "pcgn"
#: R1's order (ruled 2026-10-19; PCGN's factfiles the fifth opinion, third in it, ruled 2026-10-21 by Jens
#: Nordmark (@nordmarj))
PRIORITY = (GEONAMES, OVERTURE, PCGN, WIKIPEDIA, NATURAL_EARTH)
SHORT = {GEONAMES: "GeoNames", OVERTURE: "Overture", PCGN: "PCGN", WIKIPEDIA: "Wikipedia",
         NATURAL_EARTH: "Natural Earth"}

POINT = "point"
QUESTION = "question"
NONE = "none"                 # not a table outcome: no source places the city
OUTCOMES = (POINT, QUESTION)

# What the rule found, the finer outcome written at the head of `#why`.
AGREED = "agreed"             # a point, every counting source within AGREE_KM of it
OUTVOTED = "outvoted"         # a point, after a third source more than AGREE_KM from both others was dropped
SEAT_OUTSIDE = "seat-outside" # a point outside the region that two sources agree on: it stands
DISAGREE = "disagree"         # a question: another counting source more than AGREE_KM from the chosen point
OUTSIDE = "outside"           # a question: a lone point more than INSIDE_KM outside the region
ANOTHER_PLACE = "another-place"  # a question: every point the sources give names another place
NO_POINT = "no-point"         # no source places the city: no row

SAME_PLACE_KM = 5.0           # as capitals.SAME_PLACE_METRES: two points this close are one town
AGREE_KM = 10.0               # R1's distance: the outlier and the disagreement
INSIDE_KM = 2.0               # a point this close to its region's edge is inside (coast, generalised line)
NEAR_SPELLING = 0.8           # difflib ratio on the loose folds that makes a near-spelling
SPLIT = " / "
ANOTHER_PLACE_SHOWN = 3       # the nearest points naming another place a row's `#why` lists; the rest counted

RULE = ("rule R1 of 2026-10-19: only points naming the capital, "
        "or within 5 km of one that does; a third source more than 10 km from both others dropped; "
        "GeoNames > Overture > PCGN > Wikipedia > Natural Earth (PCGN added 2026-10-21), a point inside the "
        "region preferred")
REDO = "redo: apply rule R1 to the sources listed"
# Impersonal on purpose: a row whose `#why` names a person is a person's row, never overwritten (`PERSON`).
CITY_ITSELF_RULE = ("the capital is the city itself (the city-itself rule of 2026-12-24): GeoNames' place of the "
                    "card's own Wikidata item, not of its P36; a point tied to the card's own item counts, a point "
                    "tied to another item (a district within the city) never does, a point tied to none only where "
                    "it names the city, and no point counts for standing near a named one")
SOURCE_NAME = "capital-points"   # questions.tsv's `source`
FIELD = "capitalPoint"           # the cell a question is raised on: not capitalEng, whose fills it must not hold back

# A cell names a person as `Jens Nordmark (@nordmarj)`; the same pattern as `reading.PERSON`.
PERSON = re.compile(r"\(@[A-Za-z0-9-]+\)")
# A point placed or accepted by hand under a rule: no pick replaces it either.
BY_HAND = re.compile(r"^point (?:\(written by hand\)|accepted \d{4}-)")

NOTES_FILE = datasets.resolve("assets/notes/regions.tsv")
CAPITALS_REPORT = Path("reports/capitals.json")
NE_VERSION_FILE = datasets.path("boundaries/ne_10m_populated_places/ne_10m_populated_places.VERSION.txt")


# ------------------------------------------------------------------------------------------ the rule

@dataclass(frozen=True)
class Candidate:
    """One point a source gives the card, with the names the source gives it."""

    source: str
    lat: float
    lon: float
    names: tuple[str, ...] = ()
    cite: str = ""
    outside_km: float | None = None     # km outside the card's region; 0.0 inside; None not measured
    item: str = ""                      # the Wikidata item the source ties the point to; "" where not read


@dataclass(frozen=True)
class Pick:
    """What R1 decides for one capital city."""

    code: str
    city: str
    outcome: str                        # POINT, QUESTION or NONE
    kind: str                           # AGREED, OUTVOTED, SEAT_OUTSIDE, DISAGREE, OUTSIDE, ANOTHER_PLACE, NO_POINT
    chosen: Candidate | None = None
    counting: dict = field(default_factory=dict)       # source -> Candidate, after the outlier was dropped
    dropped: dict = field(default_factory=dict)        # source -> Candidate, the outvoted outlier
    how: dict = field(default_factory=dict)            # source -> "named", "near-spelling", "same-place", "own item"
    another_place: tuple = ()                          # Candidates naming another place
    city_itself: bool = False                          # picked under the city-itself rule (:func:`counting`)

    @property
    def far(self) -> dict:
        """source -> km from the chosen point, for every counting source more than AGREE_KM from it."""
        if self.chosen is None:
            return {}
        return {s: d for s, c in self.counting.items()
                if (d := haversine_km(self.chosen.lat, self.chosen.lon, c.lat, c.lon)) > AGREE_KM}


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(min(1.0, a)))


def _km(a: Candidate, b: Candidate) -> float:
    return haversine_km(a.lat, a.lon, b.lat, b.lon)


_NOISE = re.compile(r"\b(city|village|ward|settlement|capital|town|municipality)\b", re.IGNORECASE)
_ARTICLE = re.compile(r"^(al|el|il|ad|at|as|an|ar|az|ash|ħal|ħaż|hal|haz|l)[-' ]+", re.IGNORECASE)


def loose(name: str) -> str:
    """A name folded for a near-spelling: ``St`` as ``Saint``, a type word and a leading article dropped."""
    text = re.sub(r"\bst\.?\s", "saint ", base_name(name), flags=re.IGNORECASE)
    return fold_tight(_ARTICLE.sub("", _NOISE.sub("", text).strip()))


def names_exactly(names, city: str) -> bool:
    """One of the names folds (``text.fold_tight``, a trailing qualifier dropped) to the city's name."""
    want = fold_tight(base_name(city))
    return bool(want) and any(fold_tight(base_name(n)) == want for n in names)


def near_spelling(names, city: str) -> bool:
    """One of the names is a near-spelling of the city's: the loose folds equal, or a difflib ratio of at
    least :data:`NEAR_SPELLING`."""
    want = loose(city)
    if not want:
        return False
    for name in names:
        got = loose(name)
        if got and (got == want or difflib.SequenceMatcher(None, got, want).ratio() >= NEAR_SPELLING):
            return True
    return False


def _median_point(points: list[Candidate]) -> tuple[float, float]:
    ref = points[0].lon
    lat = statistics.median(p.lat for p in points)
    lon = statistics.median(((p.lon - ref + 180) % 360) - 180 + ref for p in points)
    return lat, ((lon + 180) % 360) - 180


def counting(city: str, cities: list[str], candidates: list[Candidate],
             own_items: tuple[str, ...] | None = None) -> tuple[dict, dict, list]:
    """``(source -> Candidate, source -> how, the candidates naming another place)`` for one city.

    A source's point counts where it names the city exactly, else as a near-spelling; of several, the one
    nearest the other sources' single named points. A source with none counts the point within
    :data:`SAME_PLACE_KM` of a named point - never one that names another city of a split capital.

    **A card whose capital is the city itself** (``own_items`` given: the card's own Wikidata items; ruled
    2026-12-24 by Jens Nordmark (@nordmarj)) counts only the city's own place: a point its source ties to one of
    the card's own items counts first ("own item"); a point tied to **another** item - a district within the
    city - never counts, whatever its name; a point tied to no item counts only where it names the city. No
    point counts for standing near a named one."""
    own = None if own_items is None else frozenset(own_items)

    def eligible(c: Candidate) -> bool:
        return own is None or not c.item or c.item in own

    by_source: dict[str, list[Candidate]] = {}
    for c in candidates:
        by_source.setdefault(c.source, []).append(c)
    named: dict[str, list[Candidate]] = {}
    how: dict[str, str] = {}
    for source, cands in by_source.items():
        if own is not None:
            hits = [c for c in cands if c.item and c.item in own]
            if hits:
                named[source], how[source] = hits, "own item"
                continue
        hits = [c for c in cands if eligible(c) and names_exactly(c.names, city)]
        if hits:
            named[source], how[source] = hits, "named"
            continue
        hits = [c for c in cands if eligible(c) and near_spelling(c.names, city)]
        if hits:
            named[source], how[source] = hits, "near-spelling"
    accepted = {s: hits[0] for s, hits in named.items() if len(hits) == 1}
    for source, hits in named.items():
        if source in accepted:
            continue
        others = [c for t, c in accepted.items() if t != source]
        if others:
            lat, lon = _median_point(others)
            accepted[source] = min(hits, key=lambda c: haversine_km(c.lat, c.lon, lat, lon))
        else:
            accepted[source] = hits[0]
        how[source] = f"{how[source]}, nearest of {len(hits)}"
    anchors = list(accepted.values())
    others = [o for o in cities if o != city]
    for source, cands in sorted(by_source.items()):
        if source in accepted or not anchors or own is not None:
            continue
        near = [(min(_km(c, a) for a in anchors), c) for c in cands
                if not any(names_exactly(c.names, o) or near_spelling(c.names, o) for o in others)]
        near = [(d, c) for d, c in near if d <= SAME_PLACE_KM]
        if near:
            accepted[source] = min(near, key=lambda x: x[0])[1]
            how[source] = "same-place"
    used = set(map(id, accepted.values()))
    another = [c for c in candidates if id(c) not in used
               and not any(names_exactly(c.names, o) or near_spelling(c.names, o) for o in others)]
    return accepted, {s: how[s] for s in accepted}, another


def _inside(c: Candidate) -> bool:
    return c.outside_km is not None and c.outside_km <= INSIDE_KM


def _off(c: Candidate) -> bool:
    return c.outside_km is not None and c.outside_km > INSIDE_KM


def pick(code: str, city: str, candidates: list[Candidate], cities: list[str] | None = None,
         order: tuple[str, ...] = PRIORITY, own_items: tuple[str, ...] | None = None) -> Pick:
    """R1 for one capital city: ``candidates`` are every point the four sources give the card, ``cities``
    every city of its capital (a split capital has several; one by default); ``own_items`` the card's own
    Wikidata items where its capital is the city itself (:func:`counting`), else None."""
    cities = list(cities or [city])
    itself = own_items is not None
    accepted, how, another = counting(city, cities, candidates, own_items)
    if not accepted:
        if another:
            return Pick(code, city, QUESTION, ANOTHER_PLACE, another_place=tuple(another), city_itself=itself)
        return Pick(code, city, NONE, NO_POINT, city_itself=itself)
    points = dict(accepted)
    dropped: dict[str, Candidate] = {}
    if len(points) >= 3:
        far = [s for s, c in points.items() if min(_km(c, o) for t, o in points.items() if t != s) > AGREE_KM]
        if far and len(points) - len(far) >= 2:
            dropped = {s: points.pop(s) for s in far}
    ranked = [s for s in order if s in points] + sorted(s for s in points if s not in order)
    chosen_source = next((s for s in ranked if _inside(points[s])), ranked[0])
    chosen = points[chosen_source]
    result = Pick(code, city, POINT, OUTVOTED if dropped else AGREED, chosen, points, dropped, how,
                  tuple(another), itself)
    if result.far:
        return replace(result, outcome=QUESTION, kind=DISAGREE)
    if _off(chosen):
        if len(points) == 1:
            return replace(result, outcome=QUESTION, kind=OUTSIDE)
        return replace(result, kind=SEAT_OUTSIDE)
    return result


def cities_of(capital: str) -> list[str]:
    """The cities of a ``capitalEng`` cell: one, several for a split capital, none for ``-`` or empty."""
    capital = (capital or "").strip()
    if not capital or capital == "-":
        return []
    return [base_name(p.strip()) for p in capital.split(SPLIT) if p.strip()]


# -------------------------------------------------------------------------------------------- the why

def _fmt(value: float) -> str:
    return f"{value:.6f}"


def _where(c: Candidate) -> str:
    if c.outside_km is None:
        return "region not measured"
    return "inside" if c.outside_km == 0 else f"{c.outside_km:g} km outside"


def why(p: Pick) -> str:
    """The row's ``#why``: the outcome, every source compared with its distance and place, the rule."""
    parts = [f"{p.outcome} ({p.kind})"]
    if p.chosen is not None:
        chosen_source = next(s for s, c in p.counting.items() if c is p.chosen)
        parts.append(f"chosen {SHORT[chosen_source]} {_fmt(p.chosen.lat)},{_fmt(p.chosen.lon)}, "
                     f"{_where(p.chosen)}, {p.how.get(chosen_source, '')}")
        for s in PRIORITY:
            c = p.counting.get(s)
            if c is not None and c is not p.chosen:
                parts.append(f"{SHORT[s]} {_km(c, p.chosen):.2f} km from it, {_where(c)}, {p.how.get(s, '')}, "
                             f"{c.cite}")
        for s, c in p.dropped.items():
            parts.append(f"{SHORT[s]} dropped, {_km(c, p.chosen):.1f} km from it and more than "
                         f"{AGREE_KM:g} km from both others, {c.cite}")
    others = list(p.another_place)
    if p.chosen is not None:
        others.sort(key=lambda c: _km(c, p.chosen))
    for c in others[:ANOTHER_PLACE_SHOWN]:
        name = c.names[0] if c.names else "?"
        if p.city_itself and c.item:
            name = f"{name!r} (Wikidata {c.item}, not the card's own item)"
        else:
            name = repr(name)
        at = f", {_km(c, p.chosen):.1f} km from it" if p.chosen is not None else ""
        parts.append(f"{SHORT.get(c.source, c.source)} names another place, {name}{at}, {_where(c)}, {c.cite}")
    if len(others) > ANOTHER_PLACE_SHOWN:
        parts.append(f"and {len(others) - ANOTHER_PLACE_SHOWN} more points naming other places")
    if p.kind == DISAGREE:
        parts.append("question: " + ", ".join(f"{SHORT[s]} {d:.1f} km from the chosen point"
                                             for s, d in p.far.items()))
    elif p.kind == OUTSIDE:
        parts.append(f"question: the only point lies {p.chosen.outside_km:g} km outside the region")
    elif p.kind == ANOTHER_PLACE:
        parts.append("question: no source's point names the capital")
    elif p.kind == SEAT_OUTSIDE:
        parts.append("outside the region, and the sources agree: the seat stands outside the unit")
    if p.city_itself:
        parts.append(CITY_ITSELF_RULE)
    parts.append(RULE)
    parts.append(REDO)
    return "; ".join(x.replace("\t", " ").replace("\n", " ") for x in parts if x)


def row_of(p: Pick) -> dict[str, str]:
    """The table row of a pick (never of a NONE)."""
    chosen_source = next((s for s, c in p.counting.items() if c is p.chosen), "")
    return {"code": p.code, "city": p.city,
            "lat": _fmt(p.chosen.lat) if p.chosen else "", "lon": _fmt(p.chosen.lon) if p.chosen else "",
            "source": chosen_source, "cite": p.chosen.cite if p.chosen else "",
            "outcome": p.outcome, "#why": why(p)}


# ------------------------------------------------------------------------------------------ the table

class CapitalPointsError(ValueError):
    """`capital_points.tsv` is malformed: every problem, at once."""


def table_path(notes: Path = NOTES_FILE) -> Path:
    return Path(notes).parent / TABLE_FILE


def load(path: Path) -> dict[tuple[str, str], dict[str, str]]:
    """``(code, city) -> row``. An absent file is no rows; a present one is read strictly."""
    path = Path(path)
    if not path.exists():
        return {}
    with io.open(path, encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t", quoting=csv.QUOTE_NONE)
        missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise CapitalPointsError(f"{path}: missing column(s) {', '.join(missing)}")
        out: dict[tuple[str, str], dict[str, str]] = {}
        problems: list[str] = []
        for line, raw in enumerate(reader, start=2):
            row = {c: (raw.get(c) or "").strip() for c in COLUMNS}
            key = (row["code"], row["city"])
            if not row["code"] or not row["city"]:
                problems.append(f"line {line}: no code or no city")
                continue
            if key in out:
                problems.append(f"line {line}: {row['code']} {row['city']!r} is listed twice")
                continue
            if row["outcome"] not in OUTCOMES:
                problems.append(f"line {line}: outcome {row['outcome']!r} is not one of {OUTCOMES}")
            if row["outcome"] == POINT or row["lat"] or row["lon"]:
                try:
                    lat, lon = float(row["lat"]), float(row["lon"])
                    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                        raise ValueError
                except ValueError:
                    problems.append(f"line {line}: {row['code']}: lat/lon {row['lat']!r},{row['lon']!r} "
                                    "is not a point")
            if row["outcome"] == POINT and row["source"] not in PRIORITY and not is_person(row):
                problems.append(f"line {line}: {row['code']}: source {row['source']!r} is not one of {PRIORITY}")
            out[key] = row
    if problems:
        raise CapitalPointsError(f"{path}: " + "; ".join(problems))
    return out


def write(path: Path, rows: dict[tuple[str, str], dict[str, str]], order: dict[str, list[str]]) -> None:
    """The table, sorted by code and then by the city's place in the capital (``order``)."""
    def key(k):
        code, city = k
        cities = order.get(code, [])
        return (code, cities.index(city) if city in cities else len(cities), city)

    lines = ["\t".join(COLUMNS)]
    for k in sorted(rows, key=key):
        lines.append("\t".join(rows[k].get(c, "").replace("\t", " ") for c in COLUMNS))
    safewrite.write_text(path, "\n".join(lines) + "\n", encoding="utf-8-sig", newline="\n")


def is_person(row: dict[str, str]) -> bool:
    why = row.get("#why", "")
    return bool(PERSON.search(why) or BY_HAND.match(why))


def merge(existing: dict, fresh: dict, cities: dict[str, list[str]] | None = None) -> tuple[dict, dict]:
    """``(rows to write, report)``. A person's row is kept whatever the rule says now; a machine row is
    replaced by the fresh pick, dropped where the card no longer has that city (``cities``), and kept,
    reported, where the card still has it but no input placed it this time."""
    out, report = {}, {"kept_person": [], "person_differs": [], "person_stale": [], "dropped": [],
                       "kept_no_point": [], "added": [], "changed": []}
    for key, row in existing.items():
        if is_person(row):
            out[key] = row
            report["kept_person"].append(key)
            if key not in fresh:
                report["person_stale"].append(key)
            elif (fresh[key]["lat"], fresh[key]["lon"], fresh[key]["outcome"]) != (row["lat"], row["lon"],
                                                                                    row["outcome"]):
                report["person_differs"].append(key)
        elif key not in fresh and cities is not None and key[1] in cities.get(key[0], ()):
            out[key] = row
            report["kept_no_point"].append(key)
        elif key not in fresh:
            report["dropped"].append(key)
    for key, row in fresh.items():
        if key in out:
            continue
        if key not in existing:
            report["added"].append(key)
        elif existing[key] != row:
            report["changed"].append(key)
        out[key] = row
    return out, report


def merge_codes(existing: dict, fresh: dict, cities: dict[str, list[str]], codes
                ) -> tuple[dict, dict[str, list[str]], dict]:
    """``(rows to write, their order, report)`` for a pick narrowed to ``codes``: those cards' rows merged as a
    whole pick merges them (:func:`merge`), every other row kept as it stands and where it stands. A narrowed pick
    reads the same sources as a whole one; it only leaves the other cards' rows to their own last pick."""
    codes = set(codes)
    mine, report = merge({k: v for k, v in existing.items() if k[0] in codes},
                         {k: v for k, v in fresh.items() if k[0] in codes},
                         {c: v for c, v in cities.items() if c in codes})
    rows = {k: v for k, v in existing.items() if k[0] not in codes}
    order: dict[str, list[str]] = {}
    for code, city in rows:
        order.setdefault(code, []).append(city)
    for code in sorted(codes):
        order[code] = list(cities.get(code, []))
    rows.update(mine)
    return rows, order, report


def _of_codes(item: str, codes: set[str]) -> bool:
    """Whether a gather note (``"AD-03 Q989558: not-joined"``, ``"LY-JI: fetched ..."``, ``"BE-VAN"``) is about one
    of ``codes``."""
    return re.split(r"[\s:]", item, maxsplit=1)[0] in codes


def out_of_date(table: dict[tuple[str, str], dict[str, str]], cities: dict[str, list[str]]
                ) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """``(stale machine rows, cities with no row)``: what says the table was not picked again after a card's
    capital changed. A machine row whose city its card no longer names is one a pick would drop (:func:`merge`),
    and the renamed city beside it has no row; a person's row is kept whatever the card says, so it is not
    listed. A city no source places has no row either, so the second list is evidence only beside the first:
    a renamed capital shows as one of each on the same card."""
    stale = sorted(key for key, row in table.items()
                   if not is_person(row) and key[1] not in cities.get(key[0], ()))
    cards = {code for code, _ in stale}
    missing = sorted((code, city) for code in cards for city in cities.get(code, ()) if (code, city) not in table)
    return stale, missing


# ----------------------------------------------------------------------------------------- the inputs

def ne_version(path: Path = NE_VERSION_FILE) -> str:
    try:
        return Path(path).read_text(encoding="utf-8").strip() or "version unknown"
    except OSError:
        return "version unknown"


def _gn_names(record: dict, place: dict) -> tuple[str, ...]:
    """The names GeoNames gives the point: its name, ascii name and every current alternate name."""
    names = {place.get("name", "")}
    for entry in record.get("geonames", ()):
        if entry["geonameid"] != place["geonameid"]:
            continue
        names.add(entry.get("asciiname", ""))
        for n in entry.get("names", ()):
            if not n.get("historic") and n.get("lang") not in _GN_CODE_TAGS:
                names.add(n["name"])
    return tuple(sorted(n for n in names if n))


_GN_CODE_TAGS = frozenset({"link", "wkdt", "post", "iata", "icao", "unlc", "lauc", "uicn", "faac", "fr_1793",
                           "abbr"})


def overture_items(ids, release: str | None = None) -> dict[str, str]:
    """``Overture division id -> its Wikidata item`` ("" where it names none), read from the pinned mirror. A
    missing mirror is an error, never an empty answer."""
    import duckdb

    from . import overture

    ids = sorted(set(ids))
    if not ids:
        return {}
    glob = overture.parquet_glob("division", release=release or overture.RELEASE)
    con = duckdb.connect()
    try:
        con.execute("CREATE TEMP TABLE wanted (id VARCHAR)")
        con.executemany("INSERT INTO wanted VALUES (?)", [(i,) for i in ids])
        got = con.execute(f"SELECT d.id, d.wikidata FROM read_parquet('{glob}') d JOIN wanted w ON d.id = w.id"
                          ).fetchall()
    finally:
        con.close()
    return {i: (q or "") for i, q in got}


CITY_ITSELF_NOTE = "city_itself"     # gather's note: `<code>: <own items>` for each card whose capital is itself


def own_items_of(notes_out: dict) -> dict[str, tuple[str, ...]]:
    """``code -> its own Wikidata items`` for each card :func:`gather` found to be a city whose capital is itself."""
    out = {}
    for line in notes_out.get(CITY_ITSELF_NOTE) or ():
        code, _, items = line.partition(":")
        out[code] = tuple(items.split())
    return out


def gather(notes: Path = NOTES_FILE, capitals_report: Path = CAPITALS_REPORT, geonames_dest: Path | None = None,
           wikipedia_dest: Path | None = None, pcgn_adm1: Path | None = None
           ) -> tuple[dict[str, list[str]], dict[str, list[Candidate]], dict]:
    """``(code -> its cities, code -> every candidate point, notes)``: offline, from the stored sources.

    ``notes`` says what was left out and why (a stale Wikipedia row, a GeoNames item with several places), and
    under :data:`CITY_ITSELF_NOTE` each card whose capital is the city itself (``capitalpoints.city_itself``),
    with its own items. For such a card GeoNames' place is that of the card's own item, not its P36's, and each
    GeoNames and Overture point carries the item its source ties it to (the city-itself rule of 2026-12-24)."""
    from . import capitalpoints, geonames, pcgn
    from .overture import RELEASE

    gn_dest = geonames.DEST if geonames_dest is None else Path(geonames_dest)
    wp_dest = capitalpoints.DEST if wikipedia_dest is None else Path(wikipedia_dest)
    cells = geonames.note_cells(notes)
    report = json.loads(Path(capitals_report).read_text(encoding="utf-8"))
    rows = {r["code"]: r for r in report["rows"]}
    wp = capitalpoints.read_table(wp_dest)
    pcgn_points = pcgn.centre_points() if pcgn_adm1 is None else pcgn.centre_points(pcgn_adm1)
    gn_items, _, _ = geonames.load(str(gn_dest))
    version = ne_version()
    itself = {code for code, cell in cells.items() if capitalpoints.city_itself(cell)}
    ovt_items = overture_items(p[0] for code in sorted(itself)
                               for p in ((rows.get(code) or {}).get("overture_points") or ()))
    cities: dict[str, list[str]] = {}
    found: dict[str, list[Candidate]] = {}
    notes_out: dict[str, list[str]] = {"not_in_capitals_report": [], "capitals_report_stale": [],
                                       "wikipedia_stale": [], "geonames_no_point": [], CITY_ITSELF_NOTE: []}
    for code, cell in sorted(cells.items()):
        capital = (cell.get("capitalEng") or "").strip()
        parts = cities_of(capital)
        if not parts:
            continue
        cities[code] = parts
        cands: list[Candidate] = []
        own, capital_items = geonames.items_for(code, gn_dest)
        if code in itself:
            notes_out[CITY_ITSELF_NOTE].append(f"{code}: {' '.join(own)}".rstrip())
        for qid in (own if code in itself else capital_items):
            place, reason = geonames.city_point(qid, gn_dest)
            if place is None:
                notes_out["geonames_no_point"].append(f"{code} {qid}: {reason}")
                continue
            cands.append(Candidate(GEONAMES, float(place["latitude"]), float(place["longitude"]),
                                   _gn_names(gn_items.get(qid, {}), place), place["cite"],
                                   item=qid if code in itself else ""))
        row = rows.get(code)
        if row is None:
            notes_out["not_in_capitals_report"].append(code)
        else:
            if (row.get("ours") or "") != capital:
                notes_out["capitals_report_stale"].append(f"{code}: report {row.get('ours')!r}, notes {capital!r}")
            for ovt_id, name, lon, lat in row.get("overture_points") or ():
                cands.append(Candidate(OVERTURE, float(lat), float(lon), (name,),
                                       f"overture:{ovt_id} (release {RELEASE})",
                                       item=ovt_items.get(ovt_id, "") if code in itself else ""))
            for name, lon, lat in row.get("natural_earth_points") or ():
                cands.append(Candidate(NATURAL_EARTH, float(lat), float(lon), (name,),
                                       f"naturalearth:ne_10m_populated_places {version} \"{name}\""))
        for c in pcgn_points.get(code, ()):
            cands.append(Candidate(PCGN, c["lat"], c["lon"], c["names"], c["cite"]))
        w = wp.get(code)
        if w and w.get("status") == capitalpoints.POINT and len(parts) == 1:
            if w.get("capitalEng", "") != capital:
                notes_out["wikipedia_stale"].append(f"{code}: fetched for {w.get('capitalEng')!r}, now {capital!r}")
            else:
                cands.append(Candidate(WIKIPEDIA, float(w["lat"]), float(w["lon"]), (capital,),
                                       f"{capitalpoints.cite(w['pageid'], w['revid'])} ({w['title_used']})"))
        found[code] = cands
    return cities, found, notes_out


def measure_inside(found: dict[str, list[Candidate]], config: Path = Path("config.toml"),
                   log=print) -> tuple[dict[str, list[Candidate]], dict[str, str]]:
    """Every candidate with its distance outside the card's own region, from ``BoundaryStore.from_config``
    as the build reads it; ``code -> error`` for a card the store cannot draw (its points unmeasured)."""
    from . import codes as codes_mod
    from .boundaries import BoundaryStore
    from .capitalpoints import outside_km
    from .config import RunConfig

    store = BoundaryStore.from_config(RunConfig.load(config), allow_download=False)
    alpha2 = store.alpha2_to_alpha3()
    out, failed = {}, {}
    for n, (code, cands) in enumerate(sorted(found.items())):
        if not cands:
            out[code] = cands
            continue
        try:
            geometry = store.record(codes_mod.parse_one(code, alpha2)).geometry
        except Exception as error:          # reported, not guessed: the points stay unmeasured
            failed[code] = f"{type(error).__name__}: {error}"[:200]
            out[code] = cands
            continue
        out[code] = [replace(c, outside_km=outside_km(geometry, c.lat, c.lon)) for c in cands]
        if n and n % 500 == 0:
            log(f"  {n} cards measured")
    return out, failed


def pick_all(cities: dict[str, list[str]], found: dict[str, list[Candidate]],
             own_items: dict[str, tuple[str, ...]] | None = None) -> list[Pick]:
    """Every city's pick; ``own_items`` the cards whose capital is the city itself, with their own items."""
    own_items = own_items or {}
    return [pick(code, city, found.get(code, []), parts, own_items=own_items.get(code))
            for code, parts in sorted(cities.items()) for city in parts]


# -------------------------------------------------------------------------------------- the questions

def questions_of(picks: list[Pick], table: dict | None = None, today: str = "", field: str = FIELD):
    """One ``questions.tsv`` question per card with a question row, skipping a city a person's row
    answers."""
    from .questions import Question

    table = table or {}
    by_code: dict[str, list[Pick]] = {}
    for p in picks:
        if p.outcome == QUESTION and not is_person(table.get((p.code, p.city), {})):
            by_code.setdefault(p.code, []).append(p)
    out = []
    for code, ps in sorted(by_code.items()):
        texts, candidates = [], []
        for p in ps:
            if p.kind == DISAGREE:
                what = ("the sources place it apart: " + ", ".join(
                    f"{SHORT[s]} {d:.1f} km from {SHORT[next(t for t, c in p.counting.items() if c is p.chosen)]}"
                    for s, d in p.far.items()))
            elif p.kind == OUTSIDE:
                what = f"its only point lies {p.chosen.outside_km:g} km outside the card's region"
            else:
                what = "no source's point names it; every point given names another place"
            texts.append(f"Where is {p.city}? {what}")
            others = list(p.another_place)
            if p.chosen is not None:      # beside a point, only the nearest few other places
                others = sorted(others, key=lambda c: _km(c, p.chosen))[:ANOTHER_PLACE_SHOWN]
            for c in [*p.counting.values()] + others:
                label = (f"{SHORT.get(c.source, c.source)} {_fmt(c.lat)},{_fmt(c.lon)} "
                         f"{(c.names[0] if c.names else '')!r} {_where(c)} {c.cite}").replace("|", "/")
                if label not in candidates:
                    candidates.append(label)
        note = ("rule R1 of 2026-10-19; answer it in regions.tsv: the card's capitalCoord cell "
                "(lat, lon to 6 decimals, in capitalEng's order) and a #why naming who decided")
        out.append(Question(code=code, field=field, question="Capital point: " + " ; ".join(texts),
                            candidates=tuple(candidates), source=SOURCE_NAME, opened=today, note=note))
    return out


# -------------------------------------------------------------------------------------------- the CLI

def _print(text: str) -> None:
    sys.stdout.buffer.write((text + "\n").encode("utf-8"))
    sys.stdout.flush()


def counts(picks: list[Pick]) -> dict:
    from collections import Counter

    by_kind = Counter(p.kind for p in picks)
    return {"cities": len(picks), "cards": len({p.code for p in picks}),
            "points": sum(p.outcome == POINT for p in picks),
            "questions": sum(p.outcome == QUESTION for p in picks),
            "no_point": by_kind[NO_POINT], "by_kind": dict(sorted(by_kind.items())),
            "point_from": dict(sorted(Counter(next(s for s, c in p.counting.items() if c is p.chosen)
                                              for p in picks if p.outcome == POINT).items()))}


def run(config: Path, notes: Path, capitals_report: Path, log=_print, codes=None
        ) -> tuple[list[Pick], dict, dict]:
    """Every capital city's pick, or only those of ``codes`` (each must be a card with a capital city)."""
    log("gathering the five sources...")
    cities, found, notes_out = gather(notes, capitals_report)
    if codes:
        wanted = set(codes)
        unknown = sorted(wanted - set(cities))
        if unknown:
            raise SystemExit(f"no capital city on the card(s) {', '.join(unknown)}: not a card, or its capitalEng "
                             "is empty or `-`")
        cities = {c: cities[c] for c in sorted(wanted)}
        found = {c: found.get(c, []) for c in cities}
        notes_out = {k: [i for i in v if _of_codes(i, wanted)] for k, v in notes_out.items()}
    log(f"  {len(cities)} capital cards, {sum(map(len, cities.values()))} cities; measuring each point against "
        "its region...")
    found, failed = measure_inside(found, config, log)
    notes_out["not_drawable"] = [f"{c}: {e}" for c, e in sorted(failed.items())]
    return pick_all(cities, found, own_items_of(notes_out)), cities, notes_out


def lost_by_geonames(existing: dict, cities, geonames_dest: Path | None = None) -> list[str]:
    """The cards of ``cities`` whose stored point is GeoNames' and to whom the GeoNames extract joins no item at all:
    it was built from a Wikidata report without them. A row a person wrote is kept whatever the sources say."""
    from . import geonames

    dest = geonames.DEST if geonames_dest is None else Path(geonames_dest)
    return sorted({code for (code, _), row in existing.items() if code in cities and row.get("source") == GEONAMES
                   and not is_person(row) and not geonames.items_for(code, dest)[0]})


def unready(notes_out: dict) -> str:
    """Why the table may not be written from these inputs, or "". A capital card `reports/capitals.json` has no
    row for was added after the report was made: Overture's and Natural Earth's points never reach it, so its
    row would rest on fewer sources than the rule compares - and be written as if they had been asked. So would a
    card's that the GeoNames extract has lost (:func:`lost_by_geonames`)."""
    def some(codes: list[str]) -> str:
        return f"{len(codes)} capital card(s) %s ({', '.join(codes[:12])}{' ...' if len(codes) > 12 else ''})"

    why = []
    absent, lost = notes_out.get("not_in_capitals_report") or [], notes_out.get("lost_by_geonames") or []
    if absent:
        why.append(some(absent) % "are not in the capitals report" + ": it was made before they existed - run `uv run "
                   "geo-deck --capitals` (after `--wikidata` for the new codes), then pick again")
    if lost:
        why.append(some(lost) % "have a GeoNames point and no item in the GeoNames extract" + ": it was built from a "
                   "Wikidata report without them - run `geo-deck --config config.toml --wikidata` for them and `python "
                   "-m src.geonames --build`, then pick again")
    return "; ".join(why)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.capitalpick", description=__doc__.split("\n\n")[0])
    ap.add_argument("--pick", action="store_true", help="decide every capital city's point (dry run)")
    ap.add_argument("--questions", action="store_true", help="the questions, merged into questions.tsv (dry run)")
    ap.add_argument("--apply", action="store_true", help="write the table (--pick) or questions.tsv (--questions)")
    ap.add_argument("--questions-tsv", type=datasets.resolve, help="write the raised questions to this file instead")
    ap.add_argument("--field", default=FIELD, help=f"the questions' field (default {FIELD})")
    ap.add_argument("--config", type=datasets.resolve, default=Path("config.toml"))
    ap.add_argument("--notes", type=datasets.resolve, default=NOTES_FILE)
    ap.add_argument("--capitals-report", type=datasets.resolve, default=CAPITALS_REPORT)
    ap.add_argument("--report", type=datasets.resolve, help="write every pick as JSON here")
    ap.add_argument("--codes", nargs="+", metavar="CODE",
                    help="pick these cards alone; every other row of the table is kept as it stands")
    args = ap.parse_args(argv)
    if not (args.pick or args.questions):
        ap.error("nothing to do: pass --pick or --questions")
    if args.codes and args.questions:
        ap.error("--codes narrows --pick only: a narrowed --questions would read every other card's question "
                 "as answered")

    from .pcgn import KeysMissing

    try:
        picks, cities, notes_out = run(args.config, args.notes, args.capitals_report, codes=args.codes)
    except KeysMissing as error:
        ap.exit(2, f"{ap.prog}: {error}\n")
    path = table_path(args.notes)
    existing = load(path)
    placed = {p.code for p in picks if p.outcome != NONE and row_of(p)["source"] == GEONAMES}
    notes_out["lost_by_geonames"] = lost_by_geonames(existing, set(cities) - placed)
    c = counts(picks)
    _print(json.dumps(c, indent=1))
    for name, items in notes_out.items():
        if items:
            _print(f"{name}: {len(items)}" + "".join(f"\n  {i}" for i in items[:12])
                   + (f"\n  ... and {len(items) - 12} more" if len(items) > 12 else ""))
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps([{"code": p.code, "city": p.city, "outcome": p.outcome, "kind": p.kind,
                                            "row": row_of(p) if p.outcome != NONE else None} for p in picks],
                                          ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    status = 0
    if args.pick:
        for p in picks:
            if p.outcome == QUESTION:
                _print(f"  question {p.code:<12} {p.city:<28} {p.kind}")
        for p in picks:
            if p.outcome == NONE:
                _print(f"  no point {p.code:<12} {p.city}")
        fresh = {(p.code, p.city): row_of(p) for p in picks if p.outcome != NONE}
        if args.codes:
            rows, order, report = merge_codes(existing, fresh, cities, args.codes)
        else:
            (rows, report), order = merge(existing, fresh, cities), cities
        _print(", ".join(f"{k} {len(v)}" for k, v in report.items()))
        for key in report["person_differs"] + report["person_stale"] + report["dropped"] + report["kept_no_point"]:
            _print(f"  {key[0]} {key[1]!r}: " + ("a person's row kept" if key in report["kept_person"]
                                                 else "machine row kept (no input placed it this run)"
                                                 if key in report["kept_no_point"]
                                                 else "machine row dropped (no longer a city of the card)"))
        refused = unready(notes_out)
        if refused:
            _print(("refused: " if args.apply else "an --apply would be refused: ") + refused)
        if args.apply and refused:
            status = 2
        elif args.apply:
            write(path, rows, order)
            _print(f"wrote {path} ({len(rows)} rows)")
        else:
            _print(f"dry run: {path} not written; pass --apply")
    if args.questions:
        from . import questions as questions_mod

        today = dt.date.today().isoformat()
        raised = questions_of(picks, existing, today, args.field)
        _print(f"{len(raised)} cards with a capital-point question")
        if args.questions_tsv:
            questions_mod.write(args.questions_tsv, raised)
            _print(f"wrote {args.questions_tsv}")
        qpath = Path(args.notes).parent / questions_mod.FILE
        before = questions_mod.load(qpath)
        after = questions_mod.merge(before, raised, today, gathered={SOURCE_NAME})
        moved = questions_mod.changes(before, after)
        settled = {q.key: q for q in before if q.settled}
        swallowed = [q for q in raised if q.key in settled]
        if swallowed:
            _print(f"{len(swallowed)} would not appear: their cell already holds a settled question, which a "
                   "merge never rewrites (one row per cell)")
            for q in swallowed:
                old = settled[q.key]
                _print(f"  {q.code} {q.field}: {old.verdict} [{old.source}]")
        _print(f"questions.tsv: {len(moved)} rows would change")
        for old, new in moved[:20]:
            _print(f"  {'new ' if old is None else 'edit'} {new.code} {new.field} [{new.source}]")
        if args.apply:
            questions_mod.write(qpath, after)
            _print(f"wrote {qpath}")
        elif not args.questions_tsv:
            _print("dry run: questions.tsv not written; pass --apply")
    return status


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
