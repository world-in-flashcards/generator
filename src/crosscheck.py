"""Two derived fields, checked against Wikidata: `admin` and `placeOri`.

The data was already on disk - `reports/wikidata.json` carries 2,618 `P131` parents and
1,438 `P1705` native labels - so this costs nothing but the comparison, and it uses the
triangulation that found the capital errors.

**Neither property asks quite the question our field asks**, and both mismatches read as
disagreements until the comparison is taught otherwise. Measuring first is what separated
271 apparent `admin` disagreements from the two that are real:

- **`P131` is the *immediate* parent; `admin` is the sovereign country.** Cape Verde's
  municipalities come back `Sotavento Islands`, Botswana's cities their districts,
  Brazil's Tocantins `North Region`. Every one is correct and none is about `admin`. A
  sub-national parent is therefore reported as :data:`PARENT_BELOW_COUNTRY` and is not a
  dispute; only a parent that names a *different country* is.
- **`P1705` is the official name; `placeOri` is the common one.** Albania is `Shqiperi`
  against `Republika e Shqiperise`, Estonia `Eesti` against `Eesti Vabariik`. 315 rows are
  that shape, and calling them errors would bury the 96 that are not.

What is left is small enough to read, which is the only reason to produce it. Nothing here
writes: a name is a naming decision and belongs in the master file, and two of the sources
are demonstrably wrong in places - Wikidata answers Bulgaria's Burgas with `Burgaz ili`,
which is Turkish, and Austria's Styria with `Stajerska`, which is Slovene.
"""

from __future__ import annotations

import collections
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from .text import fold_tight

REPORT_FILE = "crosscheck.json"

ADMIN = "admin"
NATIVE = "placeOri"
FIELDS = (ADMIN, NATIVE)

# GADM's `NL_NAME_1` and Natural Earth's `name_local` both store alternatives separated by
# a pipe, and unlike `category` - which has taken the first alternative since it was
# written - `placeOri` passes the raw cell through to the card.
SEPARATOR = "|"

AGREED = "agreed"                            # ours is what Wikidata says
AGREED_LOOSELY = "agreed-loosely"            # one contains the other; same answer, longer
PARENT_BELOW_COUNTRY = "parent-below-country"  # P131 names a sub-national parent: not about `admin`
OFFICIAL_FORM = "official-form"              # P1705 gives the long official name of ours
SEPARATOR_IN_OURS = "separator-in-ours"      # our cell is two names and a raw pipe
DISPUTED = "disputed"                        # a real disagreement; a person decides
FILLABLE = "fillable"                        # we have none, Wikidata does
ONLY_OURS = "only-ours"                      # we have one, Wikidata has none
UNCOVERED = "uncovered"                      # neither has one
NO_RECORD = "no-record"                      # no Wikidata record for this code at all
VERDICTS = (AGREED, AGREED_LOOSELY, PARENT_BELOW_COUNTRY, OFFICIAL_FORM,
            SEPARATOR_IN_OURS, DISPUTED, FILLABLE, ONLY_OURS, UNCOVERED, NO_RECORD)

# The verdicts a person has to look at. The rest are accounted for.
ACTIONABLE = (SEPARATOR_IN_OURS, DISPUTED, FILLABLE)


@dataclass(frozen=True)
class Row:
    code: str
    field: str
    ours: str
    wikidata: tuple[str, ...]
    verdict: str
    name: str = ""


def alternatives(value: str) -> list[str]:
    """The names one cell actually asserts.

    A `/` means the region genuinely has two names, which is this project's own convention
    and predates the comparison; a trailing qualifier is not part of the name. Both read as
    disagreements until they are taken apart - the capitals report had to learn the same
    two things.
    """
    out = []
    for part in str(value).replace(SEPARATOR, "/").split("/"):
        part = part.split(" (")[0].strip()
        if part:
            out.append(part)
    return out


def _match(ours: list[str], theirs: list[str]) -> str | None:
    folded_ours = [fold_tight(o) for o in ours if fold_tight(o)]
    folded_theirs = [fold_tight(t) for t in theirs if fold_tight(t)]
    if any(o == t for o in folded_ours for t in folded_theirs):
        return AGREED
    if any(o in t or t in o for o in folded_ours for t in folded_theirs):
        return AGREED_LOOSELY
    return None


def compare_admin(ours: str, parents, countries) -> str:
    """`admin` against `P131`.

    ``countries`` is every name a country card answers to. It is what decides whether a
    parent Wikidata gives is a *country* - and so a real disagreement about the sovereign -
    or a tier below one, which says nothing about this field.
    """
    theirs = [str(p).strip() for p in parents if str(p).strip()]
    if not ours and not theirs:
        return UNCOVERED
    if not ours:
        return FILLABLE
    if not theirs:
        return ONLY_OURS
    matched = _match(alternatives(ours), theirs)
    if matched:
        return matched
    if any(fold_tight(t) in countries for t in theirs):
        return DISPUTED
    return PARENT_BELOW_COUNTRY


def compare_native(ours: str, natives) -> str:
    """`placeOri` against `P1705`."""
    theirs = [str(n).strip() for n in natives if str(n).strip()]
    if SEPARATOR in ours:
        # A defect in our own cell regardless of what Wikidata says, so it is reported
        # before anything is compared: the card shows the pipe.
        return SEPARATOR_IN_OURS
    if not ours and not theirs:
        return UNCOVERED
    if not ours:
        return FILLABLE
    if not theirs:
        return ONLY_OURS
    matched = _match(alternatives(ours), theirs)
    if matched == AGREED:
        return AGREED
    if matched == AGREED_LOOSELY:
        return OFFICIAL_FORM
    return DISPUTED


def build(notes, records, countries) -> list[Row]:
    """One row per (region, field).

    ``notes`` maps a code to ``(name, admin, placeOri)`` - what this project would put on
    the card - and ``records`` maps a code to its Wikidata record.
    """
    rows: list[Row] = []
    for code in sorted(notes):
        name, admin, native = notes[code]
        record = records.get(code)
        for field, ours in ((ADMIN, admin), (NATIVE, native)):
            if record is None:
                rows.append(Row(code, field, ours, (), NO_RECORD, name))
                continue
            if field == ADMIN:
                theirs = tuple(record.parent)
                verdict = compare_admin(ours, theirs, countries)
            else:
                theirs = tuple(record.native)
                verdict = compare_native(ours, theirs)
            rows.append(Row(code, field, ours, theirs, verdict, name))
    return rows


def summary(rows) -> dict:
    per: dict[str, collections.Counter] = {f: collections.Counter() for f in FIELDS}
    for row in rows:
        per[row.field][row.verdict] += 1
    return {
        "regions": len({r.code for r in rows}),
        "verdicts": {f: dict(per[f]) for f in FIELDS},
        "actionable": {f: sum(per[f][v] for v in ACTIONABLE) for f in FIELDS},
    }


def actionable(rows, field: str) -> list[Row]:
    return [r for r in rows if r.field == field and r.verdict in ACTIONABLE]


def write_report(rows, reports_dir) -> Path:
    path = Path(reports_dir) / REPORT_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"summary": summary(rows), "rows": [asdict(r) for r in rows]}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
                    encoding="utf-8")
    return path
