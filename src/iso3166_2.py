"""ISO 3166-2's own subdivision category, which is what ``category`` wants.

Every entry in the ISO 3166-2 register carries a **subdivision category** - `Province`,
`Local council`, `Administrative atoll` - and that is the same question `category` asks.
It is per code, not per country, so Latvia's 35 municipalities and 7 state cities are
distinguished without anyone deciding which is which.

This exists because the geoBoundaries record builder had nothing to put there and wrote
the placeholder ``region`` for all 426 of its rows. The catalogue that was expected to fix
it does not: `boundaryCanonical` is `Unknown` for eleven of the 24 countries and not in
English for two more. The register answers **410 of the 426**.

The remaining 16 are not gaps in ISO - they are codes of ours the register does not hold,
which is a worse defect than this one (:data:`RENAMED`).

**Joined on the code, never on a name or a geometry.** The geoBoundaries layer is keyed on
`shapeISO`, so our code *is* the register's code, which makes this the strongest join
available - stronger than the geometric crosswalk, because there is nothing to infer.

Where the register and Wikidata's `P31` disagree - 148 of the 426 - each wins a different
kind of case, and the split is what :data:`GLOSSED` is for:

- Wikidata answers what a place *is*, so Malta's local councils come back as `town` and
  `village` and the Marshall Islands' municipalities as `atoll`. Those are true and are
  not the tier. **The register wins.**
- The register answers in plain English, so Ukraine's oblasts come back as `region` and
  Uganda's as `geographical region`. Those are glosses of a term English already has.
  **Wikidata wins**, and the term is written down here rather than derived.
"""

from __future__ import annotations

import re
from functools import lru_cache
from . import judgements as _judgements

# ISO writes a few categories with a parenthetical count or example rather than as a bare
# noun - Kiribati's is `group of islands (20 inhabited islands)`. The gloss is not part of
# the category.
PARENTHETICAL = re.compile(r"\s*\([^)]*\)")


# Where the register's plain-English wording is a gloss of a term English already carries.
# Keyed on **(country, the register's value)**, because the same word is a gloss in one
# country and the right answer in another: `region` is exactly right for Morocco's twelve
# and is what ISO writes for Ukraine's oblasts.
#
# Each entry is a naming decision, so each carries its reason. Nothing is added here to
# make a value tidier - only where the register's word loses a distinction English makes.
# The rows: assets/notes/card_rulings.tsv, rows `register-glossed`.
GLOSSED = _judgements.loaded()['iso3166_2.GLOSSED']


# Codes our boundary sources ship that ISO 3166-2 does not hold, and what the register
# calls the same unit now. Keyed on the **defective code**, like `GADM_TRUNCATIONS` and
# `GADM_TYPE_SPELLING` and for the same reason: it states a fact about a dataset rather
# than special-casing a place.
#
# This matters more than a category. The code is the join key to every source outside this
# project, so a code nothing external recognises fails at that job. A note's GUID is read from
# `entities.tsv`, never derived from the code, so correcting a code does not orphan the note;
# `src.keys --recode` moves the code and records the change.
#
# Applied where the layer is read, exactly as `boundaries.to_project_gid` is for GADM's
# `XKO`/`ZNC`, so no stale code ever reaches a `RegionCode`.
# The rows: assets/notes/code_repairs.tsv, rows `register renamed`.
RENAMED = _judgements.loaded()['iso3166_2.RENAMED']


def current(code: str) -> str:
    """The code ISO 3166-2 holds today, for a code a dataset still ships.

    The identity function for everything except the seventeen in :data:`RENAMED`.
    """
    return RENAMED.get(code, code)


@lru_cache(maxsize=1)
def _register() -> dict[str, str]:
    """``ISO 3166-2 code -> subdivision category``, lowercased and de-parenthesised.

    Imported lazily so that a missing `pycountry` is an error at the call rather than at
    module import, which keeps the rest of `boundaries` usable without it.
    """
    import pycountry

    out: dict[str, str] = {}
    for entry in pycountry.subdivisions:
        text = PARENTHETICAL.sub("", str(entry.type or "")).strip().lower()
        if text:
            out[entry.code] = text
    return out


def category(code: str, country: str) -> str:
    """The register's category for one code, or ``""`` where it holds none.

    ``country`` is the ISO 3166-1 alpha-3, needed only to read :data:`GLOSSED` - the
    register itself is keyed on the subdivision code alone.

    An empty string is the honest answer for a code the register does not hold. It is not
    a reason to invent a category, and the caller keeps whatever it had.
    """
    value = _register().get(code, "")
    if not value:
        return ""
    return GLOSSED.get((country, value), value)


# Codes in use before the register holds them (ruled 2026-09-14): a current source
# gives the unit this code, a second source confirms it, and ISO's data - as `pycountry` ships it -
# has not caught up. Each entry says where the code comes from. When the register publishes, the
# test that every entry is still absent from it fails, and the entry goes: kept if ISO chose the
# same code, moved to RENAMED if it chose another.
# The rows: assets/notes/code_keys.tsv, rows `provisional`.
PROVISIONAL = _judgements.loaded()['iso3166_2.PROVISIONAL']


def holds(code: str) -> bool:
    """Is this a code the ISO 3166-2 register actually contains?

    Separate from :func:`category` because the two questions have different answers for
    the seventeen codes in :data:`RENAMED`: those are absent from the register entirely, rather than
    present with no category.
    """
    return code in _register()
