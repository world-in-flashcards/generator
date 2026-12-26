"""What Wikidata says about a region, joined on a code and never on a name.

Why a code
----------

**Article-title resolution is the failure mode at scale**: a lookup that silently resolves to
the wrong article produces a confident wrong correction, which is worse than no answer.
Wikidata removes that failure entirely, because every region is reached through an identifier
it publishes itself - ``P298`` for ISO 3166-1 alpha-3 and ``P300`` for ISO 3166-2. Nothing
here matches a name, guesses a title, or follows a redirect.

The ~2,900 units keyed on GADM's ``GID_1`` have no code Wikidata knows, so they arrive
through :mod:`src.crosswalk`, which earns them one by geometry. **Only its bidirectional
matches are used.** A tier mismatch would map several of our regions onto one Wikidata item
and write the wrong capital into every one of them with nothing to flag it.

What comes back
---------------

======  ======================================================================
P31     *instance of* - and it is already the phrase the schema wants:
        "prefecture of Japan", "region of Belgium", "department of Bolivia"
P36     capital, as a third opinion beside the master file and Natural Earth
P131    the parent, to cross-check ``admin``
P1705   the native label, to cross-check ``placeOri``
P37     the official language, for the ``language`` field
P1448   the official name, a second opinion on both name fields
P41     the flag, as a Commons filename
P94     the coat of arms, as a Commons filename
P2046   the area, with its unit and qualifiers - an independent scalar for weighing one
        boundary dataset's polygon against another's, which nothing in those datasets supplies
P1082   the population, with the date it is stated for
P2044   the elevation, with its unit
P47     what it shares a border with - the one property here that checks geometry
P610    the highest point
P206    the body of water it lies on

The last five are pulled for later use rather than for a field that exists today, on the
reasoning that a pull is one operation and another property costs almost nothing inside it.
Two of them are expected to be thin: `P2044` on an administrative region is ill-defined and
mostly absent, and `P206` is mainly carried by islands. The pull itself will say - `summary`
counts each property separately, so a property that answers for nobody is visible rather
than assumed, and can then be dropped.

`P41` and `P94` are worth naming plainly: flags and emblems for the subdivisions **can** be
found mechanically. Wikidata holds a flag for 2,273 ISO-coded subdivisions and an emblem for
2,324, against the 2,004 files a person sourced by hand. What it gives is a Commons
*filename*, a candidate to fetch and check, never an answer.
======  ======================================================================

Wikidata is crowd-sourced and can be stale or wrong, exactly like the other two sources.
Nothing here is written into the master file: this produces a report, and a person decides.

One query per batch of codes rather than one per region - a few dozen requests for the
world rather than several thousand - because the cost is per round trip, not per property.
Two, since 2026-09-25: the last six properties are many-valued, and asked beside the first
eight they multiplied into a query the service could not finish (see :data:`EXTRA_QUERY`).
"""

from __future__ import annotations

import argparse
import json
import re
import time
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

import requests
from . import datasets, inputs
from . import judgements as _judgements
from .inputs import ReportMissing

ENDPOINT = "https://query.wikidata.org/sparql"
REPORT_FILE = "wikidata.json"
# The command that writes the report; given codes, it refreshes those alone.
REPORT_COMMAND = "geo-deck --config config.toml --wikidata"

# The service asks for a descriptive User-Agent so it can contact whoever is responsible for a
# misbehaving client. Sending a default `python-requests` string is how a tool gets blocked.
# The contact is the public decks repository, where an issue reaches the project; it names the
# project and nothing about the person.
USER_AGENT = ("world-in-flashcards-map-renderer/1.0 (World in Flashcards, an Anki geography deck; "
              "https://github.com/world-in-flashcards/decks)")

ISO_ALPHA3 = "P298"     # a country
ISO_3166_2 = "P300"     # a subdivision
ITEM = "item"           # no code Wikidata publishes: joined on the item itself

# Regions no ISO code reaches, joined on their Wikidata item (ruled 2026-09-14 by Jens Nordmark
# (@nordmarj): "implement all the connections that can be made"). Level-0 units keyed on a
# dataset's own code - each item checked by its English label - and, filled at run time,
# subdivisions on provisional codes, whose item comes from Overture's `wikidata` field for the
# same polygon.
# The rows: assets/notes/unit_items.tsv, rows `wikidata by-code`.
ITEMS_BY_CODE = _judgements.loaded()['wikidata.ITEMS_BY_CODE']


def by_item(template: str, prop: str) -> str:
    """A code-join query rewritten to join on items when ``prop`` is :data:`ITEM`."""
    if prop != ITEM:
        return template
    # Whatever the indentation: EXTRA_QUERY is written flush left to keep its URL short.
    return re.sub(r"VALUES \?code \{\{ \{values\} \}\}(\n\s*)\?item wdt:\{prop\} \?code \.",
                  lambda m: ('VALUES ?item {{ {values} }}' + m.group(1)
                             + 'BIND(STRAFTER(STR(?item), "entity/") AS ?code)'), template)

# Small enough that one query stays well inside the service's 60-second budget, large
# enough that the world is a few dozen requests. Chosen to be polite rather than fast.
BATCH = 200
PAUSE_SECONDS = 1.0
TIMEOUT_SECONDS = 120
SEPARATOR = " | "

QUERY = """
SELECT ?code
       (GROUP_CONCAT(DISTINCT STRAFTER(STR(?item), "entity/"); separator="{sep}") AS ?item)
       (GROUP_CONCAT(DISTINCT ?capL;  separator="{sep}") AS ?capital)
       (GROUP_CONCAT(DISTINCT ?instL; separator="{sep}") AS ?status)
       (GROUP_CONCAT(DISTINCT ?parL;  separator="{sep}") AS ?parent)
       (GROUP_CONCAT(DISTINCT ?nat;   separator="{sep}") AS ?native)
       (GROUP_CONCAT(DISTINCT ?langL; separator="{sep}") AS ?language)
       (GROUP_CONCAT(DISTINCT ?off;   separator="{sep}") AS ?official)
       (GROUP_CONCAT(DISTINCT ?flagF; separator="{sep}") AS ?flag)
       (GROUP_CONCAT(DISTINCT ?armsF; separator="{sep}") AS ?arms)
WHERE {{
  VALUES ?code {{ {values} }}
  ?item wdt:{prop} ?code .
  {current}
  OPTIONAL {{ ?item wdt:P36   ?cap . ?cap rdfs:label ?capL  . FILTER(LANG(?capL)  = "en") }}
  OPTIONAL {{ ?item wdt:P31   ?ins . ?ins rdfs:label ?instL . FILTER(LANG(?instL) = "en") }}
  OPTIONAL {{ ?item wdt:P131  ?par . ?par rdfs:label ?parL  . FILTER(LANG(?parL)  = "en") }}
  OPTIONAL {{ ?item wdt:P1705 ?nat }}
  OPTIONAL {{ ?item wdt:P37   ?lang . ?lang rdfs:label ?langL . FILTER(LANG(?langL) = "en") }}
  OPTIONAL {{ ?item wdt:P1448 ?off }}
  # The image properties give a Commons *file*, which is the thing a person would otherwise
  # have to find by hand. Reduced to the bare filename here; building a URL from it is the
  # caller's business and depends on what it wants to do with it.
  OPTIONAL {{ ?item wdt:P41 ?flag . BIND(REPLACE(STR(?flag), "^.*/", "") AS ?flagF) }}
  OPTIONAL {{ ?item wdt:P94 ?arms . BIND(REPLACE(STR(?arms), "^.*/", "") AS ?armsF) }}
}}
GROUP BY ?code
"""

# The six properties added on 2026-09-25, asked in a query of their own over the same join.
#
# **Asked inside QUERY they time out** (504, on a probe of 20 countries). Every OPTIONAL there
# multiplies the rows of every other before GROUP_CONCAT folds them back, and these are the
# many-valued kind: Russia has 18 neighbours and 18 bodies of water,
# which times its P1448 names in dozens of languages times its P31 classes is a product the service
# cannot finish. So they are asked separately, and **as one UNION inside one OPTIONAL**, which gives
# the *sum* of their rows rather than the product: measured on the same 20 countries, 4.8 s against
# 18.5 s for six OPTIONALs, with identical values. The join and `current_code` are QUERY's exactly,
# so both queries answer for the same items; :func:`query` merges them per code.
#
# **Area is read from the best-ranked statements only** (ruled 2026-09-26 by Jens Nordmark
# (@nordmarj)), as population is. Keeping every P2046 statement, on the reasoning that an item
# may carry total and land area side by side, brings in Norway's and Latvia's land-use
# breakdowns - up to 26 values on one county beside NO-32's preferred total of 5,891.73 km2 -
# and stray statements beside the real one: LV-JEL at 60,000,000 km2 (square metres tagged as
# km2), Taiwan at 11,418,174 km2. The preferred rank is
# where an item's editors say which statement is the area, so it is the one read. Best rank can
# still give several values - statements sharing preferred rank, or all of them normal - and all
# of those are kept, for a reader to weigh.
#
# **Each area value keeps its qualifiers** (ruled 2026-09-26 by Jens Nordmark (@nordmarj)), so a
# reader can choose among several best-ranked values. After best rank, 159 records still carried
# several, told apart only by their qualifiers: P518 *applies to part* (Latvia's 42
# municipalities hold a preferred whole and a preferred land area; HKG, AUS.10_1, BIH, NO-39 too),
# P585 *point in time* (Turkey's 72 provinces, a 2014 value beside another) and P580/P582 start and
# end (Kolda, SEN.7_1, has starts in 1984 and 2008). The value and its qualifiers are ONE token,
# written by the query itself, so `GROUP_CONCAT(DISTINCT)` keeps the same number under different
# qualifiers apart and still folds identical statements into one - see :func:`area_parts` for the
# shape. A statement with two values of one qualifier comes back as two tokens, one each.
#
# The rest of the query, explained here because it cannot be explained inside it:
#
# - Area and elevation are quantities, and the unit is part of the value: items store square
#   kilometres, square metres and hectares alike, so `wdt:P2046` alone would mix 0.49 with 490000
#   and nothing in the number says which. The statement node carries both, and the unit is kept as
#   its Q-id for the reader to map - normalising here would be this module deciding something a
#   caller can check. Elevation is metres on most items, feet on some.
# - A population with no date is not a fact, so the statement node is asked for and `P585` kept
#   beside the number. `a wikibase:BestRank` takes the same statements `wdt:` would - so a census
#   series does not come back one row per year - while leaving the qualifier reachable, which
#   `wdt:` does not. Dates are cut to `YYYY-MM-DD`, whatever their precision.
# - The neighbours are the one property here that can check our GEOMETRY rather than our text:
#   every other field is compared against another dataset, while a border list is an independent
#   claim about topology that our polygons either satisfy or do not.
#
# **Keep explanations here, not inside the query.** The query goes as a GET URL, and a ten-line
# comment inside it takes a batch of 200 subdivision codes past the service's limit (HTTP 431).
# For the same reason the query is written without indentation and with short variable names.
EXTRA_QUERY = """
SELECT ?code
(GROUP_CONCAT(DISTINCT STRAFTER(STR(?item),"entity/");separator="{sep}") AS ?item)
(GROUP_CONCAT(DISTINCT ?areaQ;separator="{sep}") AS ?area)
(GROUP_CONCAT(DISTINCT ?popQ;separator="{sep}") AS ?population)
(GROUP_CONCAT(DISTINCT ?elevQ;separator="{sep}") AS ?elevation)
(GROUP_CONCAT(DISTINCT ?nbL;separator="{sep}") AS ?borders)
(GROUP_CONCAT(DISTINCT ?hpL;separator="{sep}") AS ?highest)
(GROUP_CONCAT(DISTINCT ?wbL;separator="{sep}") AS ?waters)
WHERE {{
VALUES ?code {{ {values} }}
?item wdt:{prop} ?code .
{current}
OPTIONAL {{
{{?item p:P2046 ?areaSt .
?areaSt a wikibase:BestRank;psv:P2046 ?areaVal .
?areaVal wikibase:quantityAmount ?aA;wikibase:quantityUnit ?aU .
OPTIONAL{{?areaSt pq:P585 ?aT}}
OPTIONAL{{?areaSt pq:P580 ?aF}}
OPTIONAL{{?areaSt pq:P582 ?aE}}
OPTIONAL{{?areaSt pq:P518 ?aP OPTIONAL{{?aP rdfs:label ?aL FILTER(LANG(?aL)="en")}}}}
BIND(CONCAT(STR(?aA)," ",STRAFTER(STR(?aU),"entity/"),
IF(BOUND(?aT),CONCAT(" @",SUBSTR(STR(?aT),1,10)),""),
IF(BOUND(?aF),CONCAT(" from ",SUBSTR(STR(?aF),1,10)),""),
IF(BOUND(?aE),CONCAT(" until ",SUBSTR(STR(?aE),1,10)),""),
IF(BOUND(?aP),CONCAT(" of ",STRAFTER(STR(?aP),"entity/"),COALESCE(CONCAT(" ",?aL),"")),"")) AS ?areaQ)}}
UNION{{?item p:P1082 ?popSt .
?popSt a wikibase:BestRank;ps:P1082 ?pA .
OPTIONAL{{?popSt pq:P585 ?pT}}
BIND(CONCAT(STR(?pA),IF(BOUND(?pT),CONCAT(" @",SUBSTR(STR(?pT),1,10)),"")) AS ?popQ)}}
UNION{{?item p:P2044 ?eS .
?eS psv:P2044 ?eV .
?eV wikibase:quantityAmount ?eA;wikibase:quantityUnit ?eU .
BIND(CONCAT(STR(?eA)," ",STRAFTER(STR(?eU),"entity/")) AS ?elevQ)}}
UNION{{?item wdt:P47 ?nb . ?nb rdfs:label ?nbL FILTER(LANG(?nbL)="en")}}
UNION{{?item wdt:P610 ?hp . ?hp rdfs:label ?hpL FILTER(LANG(?hpL)="en")}}
UNION{{?item wdt:P206 ?wb . ?wb rdfs:label ?wbL FILTER(LANG(?wbL)="en")}}
}}
}}
GROUP BY ?code
"""

#: One area token: ``<amount> <unit>[ @<P585>][ from <P580>][ until <P582>][ of <P518 item>[ <label>]]``.
#: ``56.97 Q712226 of Q11081619 land area`` - the part last, because its English label may hold spaces.
AREA_TOKEN = re.compile(r"(?P<amount>\S+) (?P<unit>\S+)(?: @(?P<when>\S+))?(?: from (?P<start>\S+))?"
                        r"(?: until (?P<end>\S+))?(?: of (?P<part>Q\d+)(?: (?P<part_label>.+))?)?")


def area_parts(token: str) -> dict[str, str]:
    """One :attr:`Record.area` value, read back into the statement it was written from.

    ``amount`` and ``unit`` always; ``when`` (P585), ``start`` (P580), ``end`` (P582), ``part``
    (P518's item) and ``part_label`` (its English label) only where the statement carries them.
    A token that does not have the shape raises, rather than coming back half read.
    """
    match = AREA_TOKEN.fullmatch(token)
    if not match:
        raise ValueError(f"not an area value: {token!r}")
    return {k: v for k, v in match.groupdict().items() if v is not None}


def current_code(prop: str) -> str:
    """A SPARQL filter dropping an item whose claim to ``?code`` has an end date.

    Wikidata keeps a code on the item that used to hold it. Morocco's twelve 2015 regions reuse
    `MA-01`...`MA-12`, and the 1997 regions still carry the same codes with the claim ended in
    2018 - so a join by code returned both, and `MA-04` answered Oujda *and* Rabat. The ended
    claim is the precise signal: it says this code no longer belongs to this item, where a
    dissolution date says something about the place.

    **A dissolved item gives way to a current one holding the same code** (added 2026-09-15). Latvia's
    2021 reform kept 23 municipality codes on new items while the pre-2021 items, dissolved (P576)
    on 2021-06-30, still carry them with no end date on the claim; Zanzan's 1997 region (dissolved
    2011) and 2011 district share `CI-ZZ` the same way. Both came back, and a record of two items is
    one nobody can use. The item is dropped only where another item holds the code with neither a
    dissolution nor an ended claim - a dissolved item alone keeps its code, since a region of ours
    may be the stale one.

    Every query that joins on a code uses it, so none of them can drift from the others.
    """
    if prop == ITEM:
        return ""
    return (f"FILTER NOT EXISTS {{ ?item p:{prop} ?claim . "
            f"?claim ps:{prop} ?code ; pq:P582 ?ended }} "
            f"FILTER NOT EXISTS {{ ?item wdt:P576 ?dissolved . ?successor wdt:{prop} ?code . "
            f"FILTER(?successor != ?item) "
            f"FILTER NOT EXISTS {{ ?successor wdt:P576 ?alsoDissolved }} "
            f"FILTER NOT EXISTS {{ ?successor p:{prop} ?successorClaim . "
            f"?successorClaim ps:{prop} ?code ; pq:P582 ?successorEnded }} }}")


@dataclass(frozen=True)
class Record:
    """One region as Wikidata has it, keyed by *our* code rather than theirs."""

    code: str                 # this project's code, e.g. "FIN.1_1"
    external: str             # the code we joined on, e.g. "FI-10"
    capital: tuple[str, ...] = ()
    status: tuple[str, ...] = ()
    parent: tuple[str, ...] = ()
    native: tuple[str, ...] = ()
    language: tuple[str, ...] = ()   # P37, the official language(s)
    official: tuple[str, ...] = ()   # P1448, the official name
    flag: tuple[str, ...] = ()       # P41, a Commons filename
    arms: tuple[str, ...] = ()       # P94, a Commons filename
    # P2046, as `<amount> <unit Q-id>` - `0.49 Q712226` is 0.49 square kilometres. An
    # independent scalar the boundary datasets do not supply, for weighing one dataset's
    # polygon against another's. Best-ranked statements only (ruled 2026-09-26, see
    # EXTRA_QUERY); several values remain possible where several share the best rank, so each
    # carries its qualifiers - `56.97 Q712226 @2021-07-01 of Q11081619 land area` - in the
    # shape population uses for its date. :func:`area_parts` reads one back.
    area: tuple[str, ...] = ()
    population: tuple[str, ...] = ()  # P1082, as `<count> @<date>` where P585 gives one
    elevation: tuple[str, ...] = ()   # P2044, as `<amount> <unit Q-id>`
    borders: tuple[str, ...] = ()     # P47, the neighbours' English labels
    highest: tuple[str, ...] = ()     # P610, the highest point's English label
    waters: tuple[str, ...] = ()      # P206, the bodies of water it lies on
    # The item every value above was read from, `Q...`. What a `#why` cites, so a value can be
    # checked against its source without redoing the join. Several means the code matched
    # several items - itself a thing worth seeing.
    item: tuple[str, ...] = ()


def _split(value: str) -> tuple[str, ...]:
    return tuple(v.strip() for v in str(value or "").split(SEPARATOR.strip()) if v.strip())


def _values(found: dict[str, dict], external: str, name: str) -> tuple[str, ...]:
    """One field of one answer, sorted: the service's own order is not stable (:func:`_sorted_values`)."""
    return tuple(sorted(_split(found.get(external, {}).get(name, ""))))


def _batches(items: list, size: int):
    for start in range(0, len(items), size):
        yield items[start:start + size]


def _ask(template: str, codes: list[str], prop: str, http: requests.Session) -> dict[str, dict]:
    """One query over one batch. Returns ``external code -> fields``."""
    values = " ".join(f"wd:{c}" if prop == ITEM else f'"{c}"' for c in codes)
    body = by_item(template, prop).format(values=values, prop=prop, sep=SEPARATOR, current=current_code(prop))
    # The retrying client the Commons fetch uses: a world pull is ~20 requests, and the query
    # service answers overload with 502 - one of them killed a full pull on 2026-09-13.
    from .commons import _get

    response = _get(http, ENDPOINT, params={"query": body, "format": "json"},
                    accept="application/sparql-results+json")
    rows = response.json()["results"]["bindings"]
    return {
        row["code"]["value"]: {k: v["value"] for k, v in row.items() if k != "code"}
        for row in rows
    }


def merge(base: dict[str, dict], extra: dict[str, dict]) -> dict[str, dict]:
    """QUERY's answer with EXTRA_QUERY's fields added, per external code.

    Both join the same way, so both name the same items; where they somehow do not, the items are
    unioned rather than one silently kept - a record naming two items is one a reader can see.
    """
    merged = {code: dict(values) for code, values in base.items()}
    for code, values in extra.items():
        target = merged.setdefault(code, {})
        for key, value in values.items():
            if key == "item" and target.get("item"):
                known = _split(target["item"])
                target["item"] = SEPARATOR.join(known + tuple(q for q in _split(value) if q not in known))
            else:
                target[key] = value
    return merged


def query(codes: list[str], prop: str, session: requests.Session | None = None,
          sleep=time.sleep) -> dict[str, dict]:
    """Ask for one batch of codes - both queries, with the usual pause between. ``external code -> fields``."""
    if not codes:
        return {}
    http = session or requests.Session()
    base = _ask(QUERY, codes, prop, http)
    sleep(PAUSE_SECONDS)
    return merge(base, _ask(EXTRA_QUERY, codes, prop, http))


def fetch(keys: dict[str, str], prop: str, progress=None) -> list[Record]:
    """``our code -> external code`` for one property, in batches.

    A code Wikidata does not answer for is simply absent from the result rather than an
    error: a region with no item, or an item with no ISO code, is a gap to report and not a
    failure to stop on.
    """
    session = requests.Session()
    pairs = sorted(keys.items())
    found: dict[str, dict] = {}
    for number, batch in enumerate(_batches(pairs, BATCH), start=1):
        found.update(query([external for _, external in batch], prop, session))
        if progress:
            progress(number, -(-len(pairs) // BATCH), len(found))
        time.sleep(PAUSE_SECONDS)
    return [
        Record(
            code=ours,
            external=external,
            capital=_values(found, external, "capital"),
            status=_values(found, external, "status"),
            parent=_values(found, external, "parent"),
            native=_values(found, external, "native"),
            language=_values(found, external, "language"),
            official=_values(found, external, "official"),
            flag=_values(found, external, "flag"),
            arms=_values(found, external, "arms"),
            area=_values(found, external, "area"),
            population=_values(found, external, "population"),
            elevation=_values(found, external, "elevation"),
            borders=_values(found, external, "borders"),
            highest=_values(found, external, "highest"),
            waters=_values(found, external, "waters"),
            item=_values(found, external, "item"),
        )
        for ours, external in pairs
        if external in found
    ]


def fallback_joins(by_code: dict[str, Record], fallback: dict[str, str]) -> dict[str, str]:
    """``code -> why`` for the code joins a region's fallback item should replace.

    Two cases, both where the code failed and the item did not come from a name: the code answered
    nothing, or it answered several items and the fallback is one of them - Santa Cruz's `AR-Z` is
    also claimed by a national park, and the Overture region drawing the province names the province.
    A fallback that is none of several items settles nothing, and the ambiguity stays visible.
    """
    retry = {}
    for code, qid in fallback.items():
        record = by_code.get(code)
        if record is None:
            retry[code] = "the code answered nothing"
        elif len(record.item) > 1 and qid in record.item:
            retry[code] = f"the code answered {' '.join(record.item)}"
    return retry


#: Not counted: the two codes are the join itself, and `item` is where every value came from.
NOT_A_PROPERTY = ("code", "external", "item")


def summary(records: list[Record]) -> dict:
    """How many regions each property answered for.

    Derived from :class:`Record`'s own fields rather than listed, because this is the thing
    that says whether a newly pulled property is worth keeping - and a hand-kept list is
    exactly what leaves a new one uncounted, so the pull would report nothing about it and
    the silence would read as an answer.
    """
    counted = [f.name for f in fields(Record) if f.name not in NOT_A_PROPERTY]
    return {"records": len(records),
            **{f"with_{name}": sum(1 for r in records if getattr(r, name)) for name in counted}}


def _sorted_values(record: Record) -> dict:
    """The record with every many-valued field in sorted order.

    `GROUP_CONCAT` returns a field's values in whatever order the query service happens to
    produce, and it is not the same between pulls: on 2026-09-26 two pulls an hour apart differed
    in order alone on 2,025 records (1,805 border lists) with not one value changed. Sorted, an
    unchanged answer writes an unchanged file, so a diff between two reports shows only what
    Wikidata changed. Nothing reads meaning into the order - where a record names several items,
    which one comes first was already the service's accident.
    """
    return {name: (sorted(value) if isinstance(value, (tuple, list)) else value)
            for name, value in asdict(record).items()}


def write_report(records: list[Record], directory: Path, unanswered=()) -> Path:
    """Write the report: the records, and under ``unanswered`` the regions Wikidata was asked for and gave nothing.
    Without those a region with no record could as well be one the report was made before."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / REPORT_FILE
    payload = {
        "summary": summary(records),
        "records": [_sorted_values(r) for r in sorted(records, key=lambda r: r.code)],
        "unanswered": sorted(unanswered),
    }
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=1, sort_keys=True)
    return path


def load_report(directory: Path) -> list[Record]:
    path = Path(directory) / REPORT_FILE
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as handle:
        payload = json.load(handle)
    return [
        Record(code=r["code"], external=r["external"],
               capital=tuple(r["capital"]), status=tuple(r["status"]),
               parent=tuple(r["parent"]), native=tuple(r["native"]),
               # Added after the first pulls, so a report written before them loads with
               # these empty rather than failing - the file is a cache, not a schema.
               language=tuple(r.get("language", ())), official=tuple(r.get("official", ())),
               flag=tuple(r.get("flag", ())), arms=tuple(r.get("arms", ())),
               area=tuple(r.get("area", ())), population=tuple(r.get("population", ())),
               elevation=tuple(r.get("elevation", ())), borders=tuple(r.get("borders", ())),
               highest=tuple(r.get("highest", ())), waters=tuple(r.get("waters", ())),
               item=tuple(r.get("item", ())))
        for r in payload["records"]
    ]


def load_unanswered(directory: Path) -> set[str]:
    """The regions the report was asked for and Wikidata did not answer. Empty for a report written before it named
    them, as for one that is not there."""
    path = Path(directory) / REPORT_FILE
    if not path.exists():
        return set()
    return set(json.loads(path.read_text(encoding="utf-8")).get("unanswered", ()))


def _refuse_unread(path: Path, why: str) -> ReportMissing:
    return ReportMissing(f"{path} {why}; write it with `{REPORT_COMMAND}`, or name the folder that holds it")


def require_report(directory: Path, codes=()) -> list[Record]:
    """:func:`load_report` for a run that writes from the report: a missing, empty or cut-off report is refused, never
    read as a report that knows no region, and so is one without a record for one of ``codes``
    (:func:`require_codes`)."""
    path = Path(directory) / REPORT_FILE
    try:
        records = load_report(directory)
    except json.JSONDecodeError as exc:
        raise _refuse_unread(path, f"is not a whole report ({exc})") from exc
    if not records:
        raise _refuse_unread(path, "is missing or holds no record")
    require_codes(directory, {r.code for r in records}, codes)
    return records


def require_records(path: Path, codes=()) -> list[dict]:
    """:func:`require_report` for a tool that reads the report's own records, from the file it is given."""
    path = Path(path)
    try:
        records = json.loads(path.read_text(encoding="utf-8")).get("records") if path.is_file() else None
    except json.JSONDecodeError as exc:
        raise _refuse_unread(path, f"is not a whole report ({exc})") from exc
    if not records:
        raise _refuse_unread(path, "is missing or holds no record")
    require_codes(path.parent, {r["code"] for r in records}, codes)
    return records


def require_codes(directory: Path, recorded, codes) -> None:
    """Refuse a run on ``codes`` some of which have neither a record nor a place among the unanswered: the report was
    made before them, and what a store holds of theirs would leave it. ``codes`` are the regions the run names, or for
    a run on every card those the store holds something for."""
    codes = list(codes)
    if codes:
        inputs.require_codes(Path(directory) / REPORT_FILE, set(recorded) | load_unanswered(directory), codes,
                             REPORT_COMMAND)


def add_report_options(ap: argparse.ArgumentParser) -> None:
    """``--config`` and ``--reports``: where a tool of its own finds the report (:func:`report_dir`)."""
    ap.add_argument("--config", type=datasets.resolve, default=Path("config.toml"),
                    help="the run config whose reports folder holds wikidata.json (default config.toml)")
    ap.add_argument("--reports", type=datasets.resolve,
                    help="the folder that holds wikidata.json, in place of the config's reports folder")


def report_dir(ap: argparse.ArgumentParser, args: argparse.Namespace) -> Path:
    """The folder :func:`add_report_options`' arguments name. A config that is not there is an error, never a
    default."""
    if args.reports is not None:
        return args.reports
    from .config import RunConfig

    if not Path(args.config).exists():
        ap.error(f"no run config at {args.config}: name one with --config, or the report's folder with --reports")
    return RunConfig.load(args.config).reports_dir


def capitals_by_code(records: list[Record]) -> dict[str, tuple[str, ...]]:
    """For :mod:`src.capitals`, which wants only the third column."""
    return {r.code: r.capital for r in records if r.capital}
