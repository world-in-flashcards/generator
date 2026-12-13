"""Every first-level unit of every boundary dataset, beside its counterpart in each of the others.

`src/agreement.py` measures, for each country and each ordered pair of the six datasets (GADM,
Natural Earth, geoBoundaries, Overture, COD-AB and the World Bank's Official Boundaries), every
unit's best match in the other layer with both shares. That report is organised for reading a
*pair*; this reorganises the same numbers for reading a *unit*, so that a later join - Overture's
Wikidata item for a GADM province, geoBoundaries' ``shapeID`` for a Natural Earth region - is a
lookup rather than a second overlay.

Nothing here reads geometry. The verdicts are agreement's own: **same** (each other's best match,
both shares at least 0.9) and **redrawn** (still each other's best match, both at least 0.75) are
the two that say two datasets draw one unit; **split** and **unmatched** say they do not.

Each unit of an ISO-keyed dataset also carries the ISO 3166-2 code it can be joined on, cleaned
exactly as the deck cleans its own codes - geoBoundaries' five spellings normalised,
``iso3166_2.RENAMED`` applied, Natural Earth's code corrections applied - and refused where the
register does not hold it (``iso3166_2.PROVISIONAL`` excepted). An identifier that is not an ISO
code at all (geoBoundaries' ``shapeID``, Overture's division id, Natural Earth's ``adm1_code``) is
kept as the unit and has no ``iso``.

Our own region code reaches a unit through :func:`unit_status`, which is also where the Overture
regions whose code *this project* assigns are handled - the comparison keys those on a division
UUID, so the code on the card finds nothing without it.

    uv run python -m src.crosswalk --combine     # writes this report and re-derives the join keys
"""

from __future__ import annotations

import json
import re
from pathlib import Path

REPORT = "connections.json"
DATASETS = ("gadm", "ne", "gb", "ovt", "cod", "wb")   # cod: OCHA COD-AB, keyed on P-codes, never ISO
# The datasets whose unit identifier can be an ISO 3166-2 code. COD-AB's P-codes and the World Bank's
# SALB-style `ADM1CD_c` (`UKR001`) are not, so neither is here and no join key ever comes from them.
ISO_DATASETS = ("ne", "gb", "ovt")
DRAWS_THE_SAME = ("same", "redrawn")

OK = "ok"
UNCODED = "uncoded"                 # the dataset's identifier is not an ISO 3166-2 code
NOT_IN_REGISTER = "not-in-register"  # ISO-shaped, but the register holds no such code

# Why our code reaches no unit of a dataset in the comparison. "Not comparable" and "no such
# unit" are different facts and a caller has to be able to tell them apart: the first says the
# comparison never held the unit the card draws, the second that this dataset does not draw it.
NO_UNIT = "no-unit"          # the dataset has no unit of this code, and no assigned item reaches one
GATHERED = "gathered"        # our unit is gathered from areas the comparison never compared as a unit
PIECES_MOVED = "pieces-moved"  # our unit takes lower-level pieces of its neighbours the comparison left in them
# Our code is assigned to several of the dataset's units, so none of them is the unit on the card.
# No live code is in that state (measured over all 515 Overture-sourced units, 2026-09-20); it is
# refused rather than resolved because picking one of two would be Baku's defect with no table
# naming it: `AZ-BA` is assigned to two Overture regions and reads as one unit here only because
# the uncoded core carries no item to join on, leaving Karadag alone in the map.
SEVERAL_UNITS = "several"

_ISO_SHAPE = re.compile(r"^[A-Z]{2}-\S+$")


def alpha2(iso3: str) -> str:
    """The alpha-2 prefix a country's subdivision codes carry, or ``""``."""
    import pycountry

    if iso3 == "KOS":
        return "XK"
    found = pycountry.countries.get(alpha_3=iso3)
    return found.alpha_2 if found else ""


def iso_code(dataset: str, unit, iso3: str, ne_name_en: dict[str, str] | None = None) -> tuple[str | None, str]:
    """The ISO 3166-2 code a dataset's unit identifier can be joined on, and why not where it cannot.

    ``ne_name_en`` maps a Natural Earth code (after ``RENAMED``) to that polygon's English name,
    which is half of the key :data:`crosswalk.NE_CODE_CORRECTIONS` is looked up on.
    """
    from . import iso3166_2
    from .boundaries import normalise_iso3166_2
    from .crosswalk import NE_CODE_CORRECTIONS, usable_code

    text = usable_code(unit)
    if text is None or dataset not in ISO_DATASETS:
        return None, UNCODED
    text = text.strip().upper()
    if dataset == "gb":
        text = normalise_iso3166_2(text, iso3, alpha2(iso3))
    if not _ISO_SHAPE.match(text):
        return None, UNCODED
    code = iso3166_2.current(text)
    if dataset == "ne":
        code = NE_CODE_CORRECTIONS.get((code, str((ne_name_en or {}).get(code, ""))), code)
    if not (iso3166_2.holds(code) or code in iso3166_2.PROVISIONAL):
        return None, NOT_IN_REGISTER
    return code, OK


def build(results: list[dict], ne_name_en: dict[str, str] | None = None) -> dict:
    """``agreement.json``'s results, re-indexed by unit.

    ``countries[iso3]["units"][dataset][unit]`` holds the unit's name, its ISO key where it has
    one, and ``to[other] = [best unit, share of this inside it, its share back, verdict]`` for
    every other dataset the country has. ``missing`` carries the agreement report's reason for each
    dataset that has no units here, so an absent source is not read as a source that agreed.
    """
    countries: dict[str, dict] = {}
    for result in results:
        iso3 = result["iso3"]
        if "error" in result:
            countries[iso3] = {"error": result["error"]}
            continue
        units: dict[str, dict] = {}
        names = result.get("names", {})
        types = result.get("types", {})
        for dataset, held in names.items():
            table = units.setdefault(dataset, {})
            said = types.get(dataset, {})
            for unit, name in held.items():
                entry = {"name": name, "to": {}}
                if dataset in ISO_DATASETS:
                    code, status = iso_code(dataset, unit, iso3, ne_name_en)
                    entry["iso"], entry["iso_status"] = code, status
                # What this dataset says the unit *is*: the type word as shipped, and any
                # repair or disagreement beside it. Absent - no key - where the dataset has none.
                entry.update(said.get(unit, {}))
                table[unit] = entry
        failed = []
        for pair in result.get("pairs", []):
            if "units" not in pair:
                failed.append({"a": pair.get("a"), "b": pair.get("b"), "error": pair.get("error", "")})
                continue
            table = units.setdefault(pair["a"], {})
            for unit, best, share, mutual, verdict in pair["units"]:
                entry = table.setdefault(unit, {"name": "", "to": {}})
                entry["to"][pair["b"]] = [best, share, mutual, verdict]
        countries[iso3] = {"deck_source": result.get("deck_source"), "datasets": result.get("datasets", {}),
                           "units": units}
        # Which editions the geometry was compared on, and which the type words were read from.
        # Absent from a result written before stamps existed - which says "not recorded",
        # never "unchanged".
        for key in ("editions", "type_editions"):
            if result.get(key):
                countries[iso3][key] = result[key]
        if result.get("missing"):  # why a dataset has no units here at all - absent, or it failed
            countries[iso3]["missing"] = result["missing"]
        if failed:
            countries[iso3]["failed_pairs"] = failed
    return {"datasets": list(DATASETS), "draws_the_same": list(DRAWS_THE_SAME), "countries": countries}


def counterpart(connections: dict, iso3: str, dataset: str, unit: str, other: str) -> dict | None:
    """The unit of ``other`` that draws the same ground as ``unit``, or ``None``.

    Only a **same** or **redrawn** verdict counts; a best match that is not mutual is not a
    counterpart, however large its share.
    """
    entry = connections.get("countries", {}).get(iso3, {}).get("units", {}).get(dataset, {}).get(unit)
    if not entry or other not in entry["to"]:
        return None
    best, share, mutual, verdict = entry["to"][other]
    if verdict not in DRAWS_THE_SAME or not best:
        return None
    theirs = connections["countries"][iso3]["units"].get(other, {}).get(best, {})
    return {"dataset": other, "unit": best, "name": theirs.get("name", ""), "iso": theirs.get("iso"),
            "iso_status": theirs.get("iso_status"), "share": share, "mutual": mutual, "verdict": verdict}


def unit_for(connections: dict, iso3: str, dataset: str, code: str,
             units_of: dict[str, tuple[str, ...]] | None = None) -> str | None:
    """The unit key ``dataset`` gives our region ``code``, or ``None``. See :func:`unit_status`."""
    return unit_status(connections, iso3, dataset, code, units_of)[0]


def unit_status(connections: dict, iso3: str, dataset: str, code: str,
                units_of: dict[str, tuple[str, ...]] | None = None) -> tuple[str | None, str]:
    """The unit key ``dataset`` gives our region ``code``, and why there is none where there is none.

    The unit is the code itself, the unit carrying it as ISO key, or - for Overture, and only with
    ``units_of`` - the region an assigned Wikidata item reaches (:func:`src.overture.assigned_units`).
    That last case is 31 live units the comparison keys on a division UUID while the build keys them
    on a code this project assigns: Madagascar's 24, `DZ-63`, `ET-CE`, `ET-SE`, `KR-JG`, `LB-KJ`,
    `PH-18` and `AZ-BA`. ``units_of`` is an argument because building it reads the Overture
    mirror and nothing here reads a file.

    **A gathered code is refused before anything is looked up**, with :data:`GATHERED`. Overture
    draws Baku as a 165 km2 core plus one district, and the build gathers `AZ-BA` to 2,144 km2 from
    the city's lower-level areas (``boundaries.OVERTURE_GATHERED``); the comparison holds only the
    core, `unmatched` against every other dataset. Returning it - or Karadag, which is what the item
    join alone reaches - would answer a question about the card's unit with a fact about a fifth of
    it. The refusal is not optional for that reason: a caller that forgot to ask for it would get
    the wrong answer silently.

    **A unit taking pieces of its neighbours is refused the same way**, with :data:`PIECES_MOVED`:
    Overture draws Halabja Governorate as its 891 km2 county, and the build adds Bamo and the Sirwan
    strip from Sulaymaniyah's subdistricts (``boundaries.OVERTURE_PIECES_MOVED``) to about 1,162 km2 -
    the compared unit is three quarters of the card's, and its shares against every other dataset
    are shares of that. The units that give a piece keep their join: each is still the compared unit,
    less a lower-level division of it (Sulaymaniyah keeps 0.98 of its compared area).
    """
    from . import gadmiso
    from .boundaries import OVERTURE_GATHERED, OVERTURE_PIECES_MOVED

    # A card `gadm_iso.tsv` keys on its ISO code is GADM's unit under its GID, as the report keys it.
    code = gadmiso.dataset_unit(code, dataset)
    if dataset == "ovt" and code in OVERTURE_GATHERED:
        return None, GATHERED
    if dataset == "ovt" and code in OVERTURE_PIECES_MOVED:
        return None, PIECES_MOVED
    units = connections.get("countries", {}).get(iso3, {}).get("units", {}).get(dataset, {})
    if code in units:
        return code, OK
    found = next((u for u, entry in sorted(units.items()) if entry.get("iso") == code), None)
    if found:
        return found, OK
    if dataset == "ovt" and units_of:
        assigned = [u for u in units_of.get(code, ()) if u in units]
        if len(assigned) == 1:
            return assigned[0], OK
        if len(assigned) > 1:
            return None, SEVERAL_UNITS
    return None, NO_UNIT


def overture_items(connections: dict, regions: list[tuple[str, str, str]],
                   items_of: dict[tuple[str, str], tuple[str, ...]]) -> tuple[dict[str, str], dict[str, str]]:
    """``(joined, refused)``: the Wikidata item of the Overture region that draws each of our regions.

    ``regions`` is ``(our code, country alpha-3, the dataset the code comes from)``; ``items_of`` is
    :func:`src.overture.region_items`. **Geometry and a curated item, never a name**: the join is the
    report's `same` or `redrawn` counterpart, and the item is the one Overture's division carries.
    Refused, each with its reason: no counterpart, a counterpart with no item or several, and an item
    that two of our regions would share - a tier mismatch writing one place's facts into two cards.
    """
    import collections

    joined: dict[str, str] = {}
    refused: dict[str, str] = {}
    for code, iso3, dataset in regions:
        unit = unit_for(connections, iso3, dataset, code)
        match = counterpart(connections, iso3, dataset, unit, "ovt") if unit else None
        if not match:
            refused[code] = f"no {dataset}~ovt counterpart drawing the same unit"
            continue
        qids = items_of.get((alpha2(iso3), match["unit"]), ())
        if len(qids) != 1:
            refused[code] = (f"Overture's {match['unit']} carries {'no item' if not qids else 'several items: ' + ' '.join(qids)}")
            continue
        joined[code] = qids[0]
    holders = collections.defaultdict(list)
    for code, qid in joined.items():
        holders[qid].append(code)
    for qid, codes in holders.items():
        if len(codes) > 1:
            for code in codes:
                del joined[code]
                refused[code] = f"Overture's item {qid} would join {len(codes)} regions: {' '.join(sorted(codes))}"
    return joined, refused


def summary(connections: dict) -> dict:
    """Per ordered pair, how many units have a counterpart."""
    import collections

    held: collections.Counter = collections.Counter()
    linked: collections.Counter = collections.Counter()
    for country in connections["countries"].values():
        for dataset, table in country.get("units", {}).items():
            for entry in table.values():
                for other, (_, _, _, verdict) in entry["to"].items():
                    held[f"{dataset}~{other}"] += 1
                    linked[f"{dataset}~{other}"] += verdict in DRAWS_THE_SAME
    return {pair: {"units": held[pair], "with_counterpart": linked[pair]} for pair in sorted(held)}


def load_agreement(reports_dir: Path, overture_release: str | None = None) -> list[dict]:
    """The agreement report; for an Overture release other than the pinned one, its side report."""
    from .agreement import REPORT as AGREEMENT, report_name

    return json.loads((Path(reports_dir) / report_name(AGREEMENT, overture_release)).read_text(encoding="utf-8"))


def ne_english_names(store) -> dict[str, str]:
    """Natural Earth code -> the polygon's English name, from the same cleaned table the crosswalk reads."""
    table = store.admin1_ne_all()
    if table.empty:
        return {}
    return {str(c): str(n) for c, n in zip(table["iso_3166_2"], table["name_en"])}


def write(connections: dict, reports_dir: Path, overture_release: str | None = None) -> Path:
    """``connections.json``; for an Overture release other than the pinned one, a side report beside it."""
    from .agreement import report_name

    path = Path(reports_dir) / report_name(REPORT, overture_release)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"summary": summary(connections), **connections}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    return path


def load(reports_dir: Path, overture_release: str | None = None) -> dict:
    from .agreement import report_name

    return json.loads((Path(reports_dir) / report_name(REPORT, overture_release)).read_text(encoding="utf-8"))
