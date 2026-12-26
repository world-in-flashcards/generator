"""What each source says a region's capital is, side by side.

There is no authoritative global list of subdivision capitals, and there cannot really be
one: the authority for a subdivision's capital is that country's own government, which
means roughly 200 sources in as many languages. Every global list is itself an aggregation.

So this does not look for an authority. It puts the sources beside each other and lets
agreement do the work:

- **the master file** - hand-entered, most of it imported from the `geosiwk` deck
- **Natural Earth** - 2,259 admin-1 capitals and 215 admin-0, public domain, as *points*
- **Wikidata** - `P36`, joined by code
- **Overture Maps** - `capital_division_ids` (OpenStreetMap's `admin_centre`), joined by code
  or through the connections report's geometry (:func:`overture_join`)

Natural Earth is matched **positionally**: which of our polygons contains the point. That
is the whole reason it is worth having. A name has forty transliterations - `Yakutsk`,
`Yakoutsk`, `Якутск` - and matching on one of them is how a check quietly confirms the
wrong thing. A point is either inside the region or it is not. Natural Earth's own
`ADM1NAME` column is unreliable (it spells one governorate "MUdenine"), and never used.

None of the three is an authority and the code must not pretend otherwise. Measured over
the current coverage, our data and Natural Earth disagree on 43 of 557 comparable units,
and the errors run in both directions: ours has `Punta Arenas` - a Chilean city - as the
capital of Huila in Colombia, while Natural Earth has `Miercurea Cuic` for a town our file
spells correctly. What this produces is a report for a person, never a correction.
"""

from __future__ import annotations

import collections
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import geopandas as gpd

from .text import fold_tight
from . import judgements as _judgements

REPORT_FILE = "capitals.json"

NOTES = "notes"
NATURAL_EARTH = "naturalearth"
WIKIDATA = "wikidata"
OVERTURE = "overture"
SOURCES = (NOTES, NATURAL_EARTH, WIKIDATA, OVERTURE)
OUTSIDE = (NATURAL_EARTH, WIKIDATA, OVERTURE)

# What to do about each row, which is the only reason to produce it.
AGREED = "agreed"          # ours matches another source; nothing to do
DISPUTED = "disputed"      # ours differs from every source that has one; a person decides
FILLABLE = "fillable"      # we have none, another source does
ONLY_OURS = "only-ours"    # we have one, nothing else covers this region
UNCOVERED = "uncovered"    # nobody has one; a candidate for the `-` sentinel
VERDICTS = (AGREED, DISPUTED, FILLABLE, ONLY_OURS, UNCOVERED)


def comparable(value: str) -> set[str]:
    """The set of names a cell actually asserts.

    Two conventions of this project's own would otherwise read as disagreements:

    - **A trailing qualifier is not part of the name.** `La Rioja (Argentina)` and
      `La Rioja` are the same place; the parenthetical exists to separate two *cards*.
    - **A `/` means the region has more than one capital.** Bolivia's `Sucre / La Paz` and
      Natural Earth's two separate points agree completely.

    Getting this wrong is not neutral. It inflates the dispute list with noise, and a
    dispute list nobody can read is a dispute list nobody reads.
    """
    from .qualify import base_name

    parts = [base_name(part) for part in str(value or "").split("/")]
    return {fold_tight(p) for p in parts if fold_tight(p)}


@dataclass(frozen=True)
class Row:
    """One region, and what each source says its capital is."""

    code: str
    country: str
    ours: str = ""
    natural_earth: tuple[str, ...] = ()
    wikidata: tuple[str, ...] = ()
    overture: tuple[str, ...] = ()
    # How the region reached its Overture division (see `overture_join`), and the ids that
    # evidence cites: the region's division(s), then each capital division.
    overture_join: str = ""
    overture_ids: tuple[str, ...] = ()
    overture_capital_ids: tuple[str, ...] = ()
    # Where each source's answer stands: ``(name, lon, lat)`` for every Natural Earth place inside
    # the polygon, ``(capital division id, name, lon, lat)`` for every Overture capital.
    natural_earth_points: tuple[tuple, ...] = ()
    overture_points: tuple[tuple, ...] = ()

    @property
    def others(self) -> tuple[str, ...]:
        return tuple(self.natural_earth) + tuple(self.wikidata) + tuple(self.overture)

    @property
    def distances(self) -> tuple["Distance", ...]:
        return distances(self.natural_earth_points, self.overture_points)

    @property
    def decision(self) -> "Decision":
        return decide(self.natural_earth, self.wikidata, self.overture,
                      same_place=same_place(self.distances, code=self.code))

    def _theirs(self, group) -> set[str]:
        return {name for value in group for name in comparable(value)}

    @property
    def verdict(self) -> str:
        mine = comparable(self.ours)
        theirs = self._theirs(self.others)
        if not mine and not theirs:
            return UNCOVERED
        if not mine:
            return FILLABLE
        if not theirs:
            return ONLY_OURS
        return AGREED if mine & theirs else DISPUTED

    @property
    def agreed_by(self) -> int:
        """How many *other* sources back our value. Two is worth acting on; one is not."""
        mine = comparable(self.ours)
        if not mine:
            return 0
        return sum(
            1 for group in (self.natural_earth, self.wikidata, self.overture)
            if mine & self._theirs(group)
        )


def natural_earth_places(store, level: int, polygons: gpd.GeoDataFrame,
                         code_column: str = "code") -> dict[str, list[tuple[str, float, float]]]:
    """``code -> (name, lon, lat)`` for every capital point inside it; a name standing at two points keeps both.

    A region may contain more than one: Rio de Janeiro state holds both Rio de Janeiro and
    Niterói, its capital until 1975, and Natural Earth marks both. Keeping every candidate
    is what stops an arbitrary first-match from inventing a disagreement: measured, a first match
    gave a 13.3% disagreement rate, every candidate 7.7%."""
    points = store.capital_points(level)
    if points.empty or polygons.empty:
        return {}
    hits = gpd.sjoin(points, polygons, how="inner", predicate="within")
    found: dict[str, list] = collections.defaultdict(list)
    for _, row in hits.iterrows():
        place = (str(row["capital"]), round(row.geometry.x, 6), round(row.geometry.y, 6))
        if place not in found[row[code_column]]:
            found[row[code_column]].append(place)
    return dict(found)


def overture_join(code: str, country: str, level: int, source: str, alpha2: str,
                  table, connections: dict | None) -> tuple[str, tuple]:
    """``(how, entries)``: the Overture division(s) that are this region, and how that was decided.

    **By code or by geometry, never by name**, in this order:

    - ``country`` - a level-0 region is the `country` or `dependency` division of its alpha-2;
    - ``overture-source`` - the country's subdivisions *are* Overture's, so the code is the one
      the Overture reader gave it (``boundaries.OVERTURE_ASSIGNED_CODES`` included);
    - ``iso-code`` - an ISO 3166-2-keyed region of another dataset, and Overture carries the
      same code - **unless the connections report draws the two differently**, which is then
      recorded as ``refused: ...`` with no join;
    - ``<dataset>~ovt <verdict>`` - the connections report's counterpart, `same` or `redrawn`
      only: the geometry says the two datasets draw one unit. This is how a GADM `GID_1` - a
      code nothing outside GADM knows - reaches Overture.

    ``entries`` is ``((division id, ((capital id, name), ...)), ...)``; empty where nothing joins.
    """
    from .connections import counterpart

    if level == 0:
        found = table.countries.get(alpha2 or "")
        return ("country", found) if found else ("", ())
    if source == "ovt":
        found = table.regions.get(code)
        return ("overture-source", found) if found else ("", ())

    from . import gadmiso

    units = ((connections or {}).get("countries", {}).get(country, {}).get("units", {})
             .get(source, {})) if source in ("gadm", "ne", "gb") else {}
    # A card `gadm_iso.tsv` keys on its ISO code (ruled 2026-10-21 by Jens Nordmark (@nordmarj)) reaches
    # Overture as its GADM unit did, on the geometry, never on the code: the code it carries now is the
    # crosswalk's key, not Overture's.
    gadm_card = source == "gadm" and gadmiso.is_rekeyed(code)
    own = gadmiso.dataset_unit(code, source)
    unit = own if own in units else next(
        (u for u, entry in sorted(units.items()) if entry.get("iso") == code), None)
    match = counterpart(connections, country, source, unit, "ovt") if unit else None

    if "." not in code and not gadm_card and table.regions.get(code):
        # A shared code is not enough where the geometry says otherwise: geoBoundaries'
        # `LV-073` is Rēzekne and Preiļi drawn as one polygon, while the register's and
        # Overture's `LV-073` is Preiļi alone - so the code joined a different place.
        if unit is None:
            return "iso-code", table.regions[code]
        if match and code in (match["unit"], match.get("iso")):
            return f"iso-code, {source}~ovt {match['verdict']}", table.regions[code]
        verdict = (units[unit]["to"].get("ovt") or [None, 0, 0, "absent"])[3]
        return f"refused: iso-code but {source}~ovt {verdict}", ()
    if match:
        found = table.regions.get(match["unit"]) or table.divisions.get(match["unit"])
        if found:
            return f"{source}~ovt {match['verdict']}", found
    return "", ()


def overture_item_join(items, table, unit: str = "") -> tuple[str, tuple]:
    """``(how, entries)`` for a second-level card: the Overture `county` division(s) carrying the card's
    own Wikidata item; else, where that reaches none, the county the card is drawn from.

    A second-level unit is no Overture `region`: its division carries its parent region's ISO code, so
    neither the code nor the connections report (first-level units only) reaches it. The card's item is the
    one Wikidata's P300 gives its code (``reports/wikidata.json``), and Overture records the same item on
    the division: **a join on ids, never on a name**. A card whose code matched several items joins nothing
    by item. ``unit`` is the Overture division id `second_level_units.tsv` draws the card from (an
    Overture-drawn tier only): a county that names no Wikidata item is reached by it (``division-unit``)."""
    items = tuple(items or ())
    found = getattr(table, "items", {}).get(items[0]) if len(items) == 1 else None
    if found:
        return "wikidata-item", found
    found = getattr(table, "units", {}).get(unit) if unit else None
    return ("division-unit", found) if found else ("", ())


def overture_columns(entries) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """``(capital names, region division ids, capital division ids)``, each without repeats."""
    names, regions, capitals = [], [], []
    for division_id, caps in entries:
        regions.append(division_id)
        for capital_id, name in caps:
            capitals.append(capital_id)
            names.append(name)
    unique = lambda items: tuple(dict.fromkeys(items))  # noqa: E731
    return unique(names), unique(regions), unique(capitals)


# --- where the answers stand -------------------------------------------------------------------
#
# Natural Earth's spelling is the unreliable half of it (`Kondoz` where Wikidata and Overture write
# `Kunduz`), and a name comparison turns that into a dissent. Both Natural Earth's populated place
# and Overture's capital division are *points*, and two points a few hundred metres apart are one
# town however each is spelled. So a Natural Earth place close enough to an Overture capital is
# taken to name Overture's place - never Natural Earth's spelling of it.

# The distance under which a Natural Earth place and an Overture capital are one town. Measured
# 2026-09-14 over each Natural Earth place's nearest Overture capital. Where the names agree (1,833
# pairs, the ground truth for "same place") the median is 1.2 km, 90% lie within 3.5 km and 95% within
# 4.6 km, with a thin tail to 24 km (Muscat, Bayankhongor) - large towns whose two points sit at
# different centres, so that distribution has no gap of its own. The gap is in the pairs whose names
# differ (604): under 5.2 km they are transliterations and renames (`Kondoz`/`Kunduz`,
# `Loubomo`/`Dolisie`) apart from two twin towns named in NOT_SAME_PLACE; from 5.5 km different
# towns appear and keep coming - Huaura/Huacho 5.5, Baraki Barak/Pul-i-Alam 6.0, Diekirch/Vianden
# 6.3, Punta del Este/Maldonado 6.8, Nazran/Magas 7.6, Omdurman/Khartoum 8.3, Klang/Shah Alam 8.6.
# 5 km keeps 95% of the agreeing pairs and none of those.
SAME_PLACE_METRES = 5_000

# ``code -> {Natural Earth name: why}``: a place close enough to count, read by a person as a
# different town. No distance separates twin towns, so these are named one by one, each read among
# every fill the position rule enabled on 2026-09-14, and each stays the dispute it was.
# The rows: assets/notes/card_rulings.tsv, rows `not-same-place`.
NOT_SAME_PLACE: dict[str, dict[str, str]] = _judgements.loaded()['capitals.NOT_SAME_PLACE']


@dataclass(frozen=True)
class Distance:
    """One Natural Earth place against one Overture capital, and how far apart they stand."""

    natural_earth: str
    natural_earth_lonlat: tuple[float, float]
    overture: str
    overture_id: str
    overture_lonlat: tuple[float, float]
    metres: int

    @property
    def names_agree(self) -> bool:
        return bool(comparable(self.natural_earth) & comparable(self.overture))


def distances(natural_earth_points, overture_points) -> tuple[Distance, ...]:
    """Every Natural Earth place against every Overture capital, geodesic on WGS84, nearest first."""
    if not natural_earth_points or not overture_points:
        return ()
    from pyproj import Geod

    geod = Geod(ellps="WGS84")
    found = []
    for ne_name, ne_lon, ne_lat in natural_earth_points:
        for ovt_id, ovt_name, ovt_lon, ovt_lat in overture_points:
            _, _, metres = geod.inv(ne_lon, ne_lat, ovt_lon, ovt_lat)
            found.append(Distance(str(ne_name), (ne_lon, ne_lat), str(ovt_name), str(ovt_id),
                                  (ovt_lon, ovt_lat), int(round(metres))))
    return tuple(sorted(found, key=lambda d: (d.metres, d.natural_earth, d.overture_id)))


def same_place(found, threshold: int | None = None, code: str = "") -> tuple[Distance, ...]:
    """The pairs close enough to be one town whose names do not already say so, less the ones
    :data:`NOT_SAME_PLACE` names for ``code``."""
    threshold = SAME_PLACE_METRES if threshold is None else threshold
    refused = NOT_SAME_PLACE.get(code, {})
    return tuple(d for d in found
                 if d.metres <= threshold and not d.names_agree and d.natural_earth not in refused)


def position_evidence(decision: "Decision", found) -> str:
    """The `#why` clause for a fill a Natural Earth place backed by position: each pair's names,
    coordinates, the Overture division id and the distance, and the threshold it was held to."""
    from .evidence import quoted

    used = set(decision.by_position)
    parts = []
    for d in found:
        if (d.natural_earth, d.overture) in used:
            parts.append(f"Natural Earth's {quoted(d.natural_earth)} at {d.natural_earth_lonlat[0]:.6f},"
                         f"{d.natural_earth_lonlat[1]:.6f} (lon,lat) stands {d.metres:,} m from Overture's "
                         f"capital division {d.overture_id} {quoted(d.overture)} at "
                         f"{d.overture_lonlat[0]:.6f},{d.overture_lonlat[1]:.6f}")
            used.discard((d.natural_earth, d.overture))
    return (f"{' and '.join(parts)}, within the {SAME_PLACE_METRES:,} m under which the two are taken to "
            "be one town, so Natural Earth counts as naming Overture's place; its spelling is not used")


# --- deciding a capital from the sources ------------------------------------------------------

FILL = "fill"
DISPUTE = "dispute"
NO_AGREEMENT = "no-agreement"

# The sources that must be among any agreeing two. Empty means any two of the three will do: none of
# them is an authority, and each was measured wrong somewhere, so none is required.
MUST_AGREE: tuple[str, ...] = ()


@dataclass(frozen=True)
class Decision:
    """What the outside sources settle between them, for a region with no capital of ours."""

    outcome: str = NO_AGREEMENT
    value: str = ""
    agreeing: tuple[str, ...] = ()      # the sources naming ``value``
    dissenting: tuple[str, ...] = ()    # a source with an answer, none of it ``value``
    candidates: tuple[str, ...] = ()    # where two pairs agree on different capitals
    # ``(Natural Earth name, Overture name)`` for each Natural Earth place counted as naming the
    # agreed capital by position rather than by name (see :func:`same_place`).
    by_position: tuple[tuple[str, str], ...] = ()


def decide(natural_earth, wikidata, overture=(), required: tuple[str, ...] | None = None,
           same_place=()) -> Decision:
    """Fill where at least two sources agree **and no source that has an answer names another**.

    Agreement is tested on :func:`comparable` forms. A source may hold several names - Natural
    Earth marks every capital point inside a polygon, Rio de Janeiro state holds Niterói too -
    and it backs a capital if any of them is it; it *dissents* only if it has an answer and none
    of it is the agreed capital. A dissent makes a dispute rather than a fill: two sources
    agreeing is the evidence, but a third that names somewhere else is evidence too, and the
    case it catches is the one that matters - two sources sharing a stale answer.

    **The spelling is Wikidata's** where Wikidata is one of the agreeing sources, else
    Overture's; Natural Earth's is the unreliable half (`Miercurea Cuic`, `St.  Paul`), and it
    can never be the only speller because a fill needs two. A trailing parenthetical is dropped:
    Wikidata's `Artashat (Armenia)` disambiguates an article title and is not part of the name.

    **``same_place``** is ``(Natural Earth name, Overture name)`` pairs whose points stand within
    :data:`SAME_PLACE_METRES` (:class:`Distance` objects will do). Such a Natural Earth name is
    read as *Overture's* name, so `Kondoz` a kilometre from Overture's `Kunduz` backs `Kunduz`, and
    its own spelling stops being an answer at all. Only where the names differ, and only for a
    Natural Earth name no Overture or Wikidata name already matches: position never unmakes a name
    agreement (Natural Earth and Wikidata both writing `Qabala` against Overture's `Gabala` stays the
    dispute it was, rather than becoming one between Wikidata and the other two).
    Nothing else changes - a Wikidata answer naming a third place still dissents, and a Natural
    Earth place too far from Overture's still does.
    """
    from .qualify import base_name

    required = MUST_AGREE if required is None else tuple(required)
    groups = {NATURAL_EARTH: tuple(natural_earth or ()), WIKIDATA: tuple(wikidata or ()),
              OVERTURE: tuple(overture or ())}
    folded = {k: {n for value in groups[k] for n in comparable(value)} for k in OUTSIDE}

    aliases: dict[str, set[str]] = collections.defaultdict(set)   # folded NE name -> folded Overture names
    pairs: dict[str, set[tuple[str, str]]] = collections.defaultdict(set)
    for pair in same_place or ():
        ne_name, ovt_name = ((pair.natural_earth, pair.overture) if isinstance(pair, Distance)
                             else (pair[0], pair[1]))
        ovt = comparable(ovt_name) & folded[OVERTURE]
        for name in comparable(ne_name) & folded[NATURAL_EARTH]:
            if name in folded[OVERTURE] or name in folded[WIKIDATA] or not ovt:
                continue
            aliases[name] |= ovt
            pairs[name].add((str(ne_name), str(ovt_name)))
    if aliases:
        folded[NATURAL_EARTH] = {m for n in folded[NATURAL_EARTH] for m in (aliases.get(n) or {n})}
    present = tuple(k for k in OUTSIDE if folded[k])

    choices: dict[str, set[str]] = {}
    for name in sorted(set().union(*folded.values())):
        backers = [k for k in present if name in folded[k]]
        if len(backers) < 2 or not set(required) <= set(backers):
            continue
        speller = WIKIDATA if WIKIDATA in backers else OVERTURE
        for value in groups[speller]:
            if name in comparable(value):
                choices.setdefault(base_name(str(value).strip()), set()).update(backers)
                break
    if not choices:
        return Decision()
    if len(choices) > 1:
        return Decision(outcome=DISPUTE, candidates=tuple(sorted(choices)))
    (value, backers), = choices.items()
    agreed = comparable(value)
    agreeing = tuple(k for k in OUTSIDE if k in backers)
    dissenting = tuple(k for k in present if k not in backers and not folded[k] & agreed)
    by_position = tuple(sorted(p for name, ps in pairs.items() if aliases[name] & agreed for p in ps))
    return Decision(outcome=DISPUTE if dissenting else FILL, value=value,
                    agreeing=agreeing, dissenting=dissenting, by_position=by_position)


def summary(rows: list[Row]) -> dict:
    counts = collections.Counter(r.verdict for r in rows)
    unfilled = [r.decision for r in rows if not comparable(r.ours)]
    return {
        "regions": len(rows),
        "verdicts": {v: counts.get(v, 0) for v in VERDICTS},
        "backed_by_two_sources": sum(1 for r in rows if r.agreed_by >= 2),
        "overture_joins": dict(sorted(collections.Counter(
            r.overture_join.split(" ")[0].strip(",:") or "none" for r in rows).items())),
        "unfilled_decisions": {
            FILL: dict(sorted(collections.Counter(
                "+".join(d.agreeing) for d in unfilled if d.outcome == FILL).items())),
            DISPUTE: dict(sorted(collections.Counter(
                "+".join(d.dissenting) or "two pairs" for d in unfilled if d.outcome == DISPUTE).items())),
            NO_AGREEMENT: sum(1 for d in unfilled if d.outcome == NO_AGREEMENT),
        },
        # Of the unfilled decisions, those where a Natural Earth place counted by position.
        "by_position": {
            outcome: sum(1 for d in unfilled if d.outcome == outcome and d.by_position)
            for outcome in (FILL, DISPUTE)
        },
    }


def disputes(rows: list[Row]) -> list[Row]:
    return sorted((r for r in rows if r.verdict == DISPUTED), key=lambda r: (r.country, r.code))


def fillable(rows: list[Row]) -> list[Row]:
    """Regions with no capital of ours where a source has one.

    Not an instruction to write it. `assets/notes/regions.tsv` holds what a person typed, and
    anything imported belongs in `imported.tsv` alongside, so a value that arrived
    unverified stays distinguishable from one somebody checked.
    """
    return sorted((r for r in rows if r.verdict == FILLABLE), key=lambda r: (r.country, r.code))


def write_report(rows: list[Row], directory: Path) -> Path:
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / REPORT_FILE
    payload = {
        "summary": summary(rows),
        "sources": list(SOURCES),
        "same_place_metres": SAME_PLACE_METRES,
        "rows": [dict(asdict(r), verdict=r.verdict, decision=asdict(r.decision),
                      distances=[asdict(d) for d in r.distances])
                 for r in sorted(rows, key=lambda r: r.code)],
    }
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=1, sort_keys=True)
    return path


def load_report(directory: Path) -> list[Row]:
    with open(Path(directory) / REPORT_FILE, encoding="utf-8") as handle:
        payload = json.load(handle)
    return [row_from_entry(r) for r in payload["rows"]]


def row_from_entry(r: dict) -> Row:
    """One row of the report's JSON as the :class:`Row` that wrote it."""
    return Row(code=r["code"], country=r["country"], ours=r.get("ours", ""),
               natural_earth=tuple(r.get("natural_earth") or ()), wikidata=tuple(r.get("wikidata") or ()),
               overture=tuple(r.get("overture") or ()), overture_join=r.get("overture_join", ""),
               overture_ids=tuple(r.get("overture_ids") or ()),
               overture_capital_ids=tuple(r.get("overture_capital_ids") or ()),
               natural_earth_points=points(r.get("natural_earth_points")),
               overture_points=points(r.get("overture_points")))


def points(values) -> tuple[tuple, ...]:
    """A points column as the report's JSON gives it back, as the tuples a :class:`Row` holds."""
    return tuple(tuple(p) for p in values or ())


# Regions that have no capital at all, so the cell is *decided* rather than unfilled. This
# is the `-` sentinel's first use, and it is a hand-made table on purpose.
#
# The tempting rule was "no source has one, so write `-`", and **measuring it is what
# killed it**: 872 regions are uncovered by all three sources, and the concentrations are
# North Macedonia's 78 municipalities, Puerto Rico's 77 municipios, Malta's 67 local
# councils and Kenya's 40 counties - every one of which has a seat somebody simply has not
# catalogued. Silence from three sources is overwhelmingly evidence of *absent data*, not
# of an absent capital, and writing 872 sentinels would assert something false about most
# of them.
#
# Only 17 of the 872 are level 0, and even there the rule fails: the Caribbean Netherlands
# is administered from Kralendijk and Northern Cyprus from North Nicosia. Both are gaps.
# So each entry below names one region and says why it has no capital, which is the only
# form this can honestly take.
# The rows: assets/notes/card_rulings.tsv, rows `no-capital`.
NO_CAPITAL = _judgements.loaded()['capitals.NO_CAPITAL']


# Regions the fill leaves alone even where every source agrees, each with its reason. Hand-made
# like NO_CAPITAL, and for the opposite fact: here the sources *do* answer, and the answer is not
# evidence. Vietnam merged 63 provinces into 34 on 2025-07-01, and for An Giang all three sources
# still name Long Xuyên, the pre-merger capital - so agreement on a merged province shows only that
# the sources lag together, not that the capital is current. Each province below is `split` against
# GADM's pre-merger set in reports/connections.json (measured 2026-09-14: 22 of the 34; the other
# 12 are `same` and fill normally), so its capital may be either partner's.
# The rows: assets/notes/card_rulings.tsv, rows `capital-withheld`.
WITHHELD = _judgements.loaded()['capitals.WITHHELD']


def agreement(natural_earth, wikidata) -> str:
    """The capital both sources name, in Wikidata's spelling, or ``""`` where they differ.

    The two-source rule `--fill-capitals` used until 2026-09-14, kept because `--cite-sources`
    re-derives the cells it wrote; the fill itself now uses :func:`decide` over three sources.

    Two independently compiled sources naming the same place is the evidence this fill
    rests on - one a geographic dataset matched *positionally*, the other a code-joined
    knowledge base. Neither is an authority alone, and neither was trusted alone.

    **The surface form comes from Wikidata**, because Natural Earth's own spelling is
    measurably unreliable where its *position* is not: it ships `Miercurea Cuic`,
    `Vannersborg`, and `St.  Paul` with two spaces. Agreement is tested on the folded
    forms, so the choice of spelling is a choice between two renderings of one answer.

    A trailing parenthetical is dropped, because Wikidata's is the disambiguator of its own
    article title rather than part of the name: it answers Armenia's Ararat province with
    `Artashat (Armenia)` and Zambia's Eastern with `Chipata (Fort Jameson)`, a name the town
    dropped in 1964. This project's own trailing qualifiers look identical and are not the
    same thing - they separate two *cards* and are derived by :mod:`src.qualify` at build
    time, never imported from a source that had a different reason for writing one.
    """
    from .qualify import base_name

    theirs = {name for value in wikidata for name in comparable(value)}
    ours = {name for value in natural_earth for name in comparable(value)}
    if not theirs & ours:
        return ""
    for value in wikidata:
        if comparable(value) & ours:
            return base_name(str(value).strip())
    return ""
