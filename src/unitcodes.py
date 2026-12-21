"""The codes and values international registries assign to a unit itself.

Seven note fields, appended after `otherLanguages` in this order (ruled 2026-09-29 by Jens
Nordmark (@nordmarj)):

====================  =========  ==========================================================
field                 kind       what
====================  =========  ==========================================================
``iso3166_1Alpha2``   generated  ISO 3166-1 alpha-2, country cards
``iso3166_1Alpha3``   generated  ISO 3166-1 alpha-3, country cards
``iso3166_1Numeric``  generated  ISO 3166-1 numeric, country cards: **a string of exactly
                                 three digits**, leading zeros kept (`004` Afghanistan)
``iso3166_2``         generated  ISO 3166-2, subdivision cards
``currency``          read       name and ISO 4217 code: `Swedish krona (SEK)`
``callingCode``       read       the ITU's assignment to the unit itself: `+46`, `+599 4`,
                                 `+1 264` (a NANP member: `+1` and its area code)
``ccTld``             read       a TLD of type *country-code* in IANA's Root Zone Database,
                                 ASCII only: `.se`
====================  =========  ==========================================================

**The four ISO fields are the code, or a lookup from it**, so they are derived when the deck is
built, like `admin`, and the master file may not set them: a copy of the code in `regions.tsv`
could drift from the code, the same reason a caption's level is composed at build time.
Each is empty where no code exists - the 16 non-ISO country cards (Kosovo, Northern Cyprus,
Somaliland ...) and a subdivision with no register code of its own and no agreed key. A reader
who finds one wrong raises a `question`; it is never corrected in a cell.

**`iso3166_2` shows only a code the register holds.** A card's own ISO-shaped code is shown when
`pycountry`'s register holds it; a code of :data:`src.iso3166_2.PROVISIONAL` is not, because it is
this project's until ISO publishes one - many are invented in the register's scheme (`MG-11`,
`ET-CE`) - and the field is named for the standard. The day the register publishes one, the
provisional test fails, the entry goes, and the field fills with no change here. A GADM-keyed
unit takes the **agreed** crosswalk key (two or more datasets drawing the same ground give the
same code), or a one-source key only where :data:`src.crosswalk.CONFIRMED_KEYS` records a
person's reading of it - never a disagreed, collided or unconfirmed one-source key. A key two of
our units would share names neither, as in :func:`src.fotw.load_regions`. A card with such a key is
keyed on its ISO code (`gadm_iso.tsv`), so **a build reads no crosswalk report** (ruled 2026-12-13 by
Jens Nordmark (@nordmarj)): the keys serve the reading's tools. Where the register
holds a unit under two codes, :data:`RULED_CODES` names the one shown: the Caribbean
Netherlands' islands show `BQ-BO`, `BQ-SA`, `BQ-SE`, not `NL-BQ1..3`, the code under the country
code the card sits under (ruled 2026-09-30 by Jens Nordmark (@nordmarj)). Where it holds one only
under another country's alpha-2, the table names that one: Svalbard (`SJM.2_1`) shows `NO-21`,
under Norway's NO, since the register holds no code under SJ (ruled the same day).

**The three read fields are facts about the place**, filled by the full reading from the
registries' own pages: IANA's root zone database, the ITU's national numbering plans, ISO 4217
List One or the central bank. `-` where the unit has none of its own, which is most
subdivisions. Several values are separated ` / `, as in `language`. :func:`value_problems` is
the shape a committed cell and a reading's value are both held to.
"""

from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Mapping

from . import iso3166_2
from . import judgements as _judgements

ALPHA2, ALPHA3, NUMERIC, ISO3166_2 = "iso3166_1Alpha2", "iso3166_1Alpha3", "iso3166_1Numeric", "iso3166_2"
CURRENCY, CALLING_CODE, CC_TLD = "currency", "callingCode", "ccTld"

GENERATED = (ALPHA2, ALPHA3, NUMERIC, ISO3166_2)
READ = (CURRENCY, CALLING_CODE, CC_TLD)
FIELDS = GENERATED + READ

SEPARATOR = " / "
SENTINEL = "-"
CROSSWALK_REPORT = "crosswalk.json"

# The shapes of one value, before ` / ` joins several. A ccTLD is ASCII only: internationalised
# ccTLDs (`.рф`, `.中国`) are country-code type too and are skipped (ruled 2026-09-29 by Jens Nordmark
# (@nordmarj)).
CC_TLD_RE = re.compile(r"\.[a-z]{2}")
# A country calling code (one to three digits, never a leading zero), then the groups of a range
# the ITU's plan gives a unit of its own: `+599 7` Bonaire, and - ruled 2026-09-30 by Jens Nordmark
# (@nordmarj) - a North American Numbering Plan member's area code after `+1`, `+1 264` Anguilla,
# `+1 809 / +1 829 / +1 849` the Dominican Republic. Never an ordinary area code inside a unit's
# plan, which is a judgement the shape cannot make and the reading does.
CALLING_CODE_RE = re.compile(r"\+[1-9][0-9]{0,2}(?: [0-9]{1,4})*")
# A name, then an ISO 4217-shaped code: three capital letters in brackets.
CURRENCY_RE = re.compile(r"(?P<name>[^()/]*[^()/\s]) \((?P<code>[A-Z]{3})\)")
# A currency ISO 4217 assigns no code is written by its English Wikipedia article title alone, on the card a person
# ruled it for (ruled 2026-12-17 by Jens Nordmark (@nordmarj)): (card code, name) -> why. A name with no code is
# refused anywhere else, so a reading that forgets a code is still caught. It has no origin or recording, both of
# which are keyed on the code.
# The rows: assets/notes/card_rulings.tsv, rows `currency-without-code`.
CODELESS_CURRENCIES: dict[tuple[str, str], str] = _judgements.loaded()['unitcodes.CODELESS_CURRENCIES']

SHAPES = {CC_TLD: CC_TLD_RE, CALLING_CODE: CALLING_CODE_RE, CURRENCY: CURRENCY_RE}
EXAMPLES = {CC_TLD: "`.se`", CALLING_CODE: "`+46` or `+599 7`", CURRENCY: "`Swedish krona (SEK)`"}


# --------------------------------------------------------------------------- generated: ISO 3166

@lru_cache(maxsize=1)
def _countries() -> dict[str, tuple[str, str, str]]:
    """``alpha-3 -> (alpha-2, alpha-3, numeric)`` from the register as `pycountry` ships it."""
    import pycountry

    return {c.alpha_3: (c.alpha_2, c.alpha_3, f"{int(c.numeric):03d}") for c in pycountry.countries}


def country_codes(alpha3: str) -> dict[str, str]:
    """The three ISO 3166-1 codes of a country card, from its alpha-3; empty where the register
    holds no such code (`KOS`, `CYN`, `XAD` ... - :data:`src.boundaries.NON_ISO_LEVEL0`)."""
    found = _countries().get(str(alpha3).upper())
    if found is None:
        return {ALPHA2: "", ALPHA3: "", NUMERIC: ""}
    return {ALPHA2: found[0], ALPHA3: found[1], NUMERIC: found[2]}


def registered(code: str) -> bool:
    """A code ISO 3166-2's register holds - never one of ours awaiting ISO's (`PROVISIONAL`)."""
    return bool(code) and iso3166_2.holds(code) and code not in iso3166_2.PROVISIONAL


def iso_shaped(code: str) -> bool:
    """Is a region code itself an ISO 3166-2 code (`SE-AB`, `SH-AC`) rather than GADM's (`SWE.1_1`)?"""
    return "-" in code and "." not in code


# A card whose unit the register holds under **two** codes shows the one a person ruled, whatever
# the crosswalk's key: our code -> (the code shown, the ruling). The crosswalk key stays what it is -
# it is a join key, and any code the register holds for the unit joins - so this table acts on the
# field alone, and :func:`subdivision_code` reads it before the key.
# The rows: assets/notes/code_keys.tsv, rows `ruled`.
RULED_CODES: dict[str, tuple[str, str]] = _judgements.loaded()['unitcodes.RULED_CODES']


def subdivision_code(code: str, keys: Mapping[str, str]) -> str:
    """The ISO 3166-2 code of a subdivision card: a ruled code (:data:`RULED_CODES`), else its own
    code where the register holds it, else the crosswalk key ``keys`` gives it (:func:`load_keys`),
    else empty."""
    if code in RULED_CODES:
        ruled = RULED_CODES[code][0]
        return ruled if registered(ruled) else ""
    if iso_shaped(code):
        return code if registered(code) else ""
    return keys.get(code, "")


# --------------------------------------------------------------------------- generated: a shared calling code

CALLING_SHARED = "callingCodeShared"


def calling_code_sharers(rows: Mapping[str, Mapping[str, str]], leave_out=()) -> dict[str, str]:
    """``code -> the other places whose calling code is this note's too``, by their English names, for
    `callingCodeShared` (ruled 2026-12-06 by Jens Nordmark (@nordmarj)): `+7` names Kazakhstan on Russia's note
    and Russia on Kazakhstan's, so `calling code -> place` becomes one-to-several with no card of its own.

    Read from **every** row of the table, never the codes being built, so a few-code build writes what the world
    build writes. A code is shared value by value (` / ` splits a cell): Saint Helena's `+247 / +290` shares
    `+247` with Ascension. Where the note has several values, each name carries the one it shares
    (`Ascension (+247)`), since the card shows them all. ``leave_out`` are codes that share with no one (the
    defunct units). Joined on the codes; the names are only what the card prints. A code the note holds alone
    is not in the result.
    """
    holders: dict[str, list[str]] = {}
    values: dict[str, list[str]] = {}
    for code, row in rows.items():
        cell = (row.get(CALLING_CODE) or "").strip()
        if code in leave_out or cell in ("", SENTINEL):
            continue
        values[code] = [v.strip() for v in cell.split(SEPARATOR) if v.strip()]
        for value in values[code]:
            holders.setdefault(value, []).append(code)
    out: dict[str, str] = {}
    for code, own in values.items():
        others: dict[str, list[str]] = {}
        for value in own:
            for other in holders[value]:
                if other != code:
                    others.setdefault(other, []).append(value)
        if not others:
            continue
        def name(other: str) -> str:
            return (rows[other].get("placeEng") or other).strip()
        shown = [name(o) + (f" ({SEPARATOR.join(v)})" if len(own) > 1 else "")
                 for o, v in sorted(others.items(), key=lambda kv: name(kv[0]).casefold())]
        out[code] = ", ".join(shown)
    return out


def is_country(code) -> bool:
    value = getattr(code, "value", code)
    return "." not in value and "-" not in value


def generated(code, keys: Mapping[str, str] | None = None) -> dict[str, str]:
    """All four generated fields for one card. ``code`` is a `RegionCode` or its string."""
    value = getattr(code, "value", code)
    if is_country(value):
        return {**country_codes(value), ISO3166_2: ""}
    return {ALPHA2: "", ALPHA3: "", NUMERIC: "", ISO3166_2: subdivision_code(value, keys or {})}


def load_keys(reports_dir: Path) -> dict[str, str] | None:
    """``our code -> ISO 3166-2`` from ``reports/crosswalk.json``: the agreed keys, and one-source
    keys a person confirmed, that the register holds; a key two of our units share keys neither.

    ``None`` where the report is not on disk, so the caller can say so rather than print an empty
    field as if no key existed.
    """
    path = Path(reports_dir) / CROSSWALK_REPORT
    if not path.exists():
        return None
    from .crosswalk import AGREED, CONFIRMED_KEYS

    with open(path, encoding="utf-8") as handle:
        matches = json.load(handle).get("matches", [])
    keys: dict[str, str] = {}
    for m in matches:
        key, code = m.get("key"), m.get("code")
        if not (key and code):
            continue
        confirmed = CONFIRMED_KEYS.get(code, ("",))[0] == key
        if (m.get("key_verdict") == AGREED or confirmed) and registered(key):
            keys[code] = key
    used: dict[str, int] = {}
    for key in keys.values():
        used[key] = used.get(key, 0) + 1
    return {code: key for code, key in keys.items() if used[key] == 1}


# --------------------------------------------------------------------------- read: the shapes

def _latin(text: str) -> bool:
    """Latin letters only; a modifier letter such as the ʻokina of "Tongan paʻanga" is a mark, not a letter."""
    return all(not ch.isalpha() or unicodedata.category(ch) == "Lm" or unicodedata.name(ch, "").startswith("LATIN")
               for ch in text)


def value_problems(field: str, value: str, code: str = "") -> list[str]:
    """Every way ``value`` breaks ``field``'s shape; empty and `-` are always fine. ``code`` is the card's: a
    currency with no code is fine only on the card it was ruled for (:data:`CODELESS_CURRENCIES`)."""
    if field not in SHAPES:
        raise ValueError(f"{field!r} is not one of {', '.join(READ)}")
    value = value or ""
    if not value.strip() or value.strip() == SENTINEL:
        return [] if value == value.strip() else ["leading or trailing space"]
    problems = []
    if value != value.strip():
        problems.append("leading or trailing space")
    parts = value.strip().split(SEPARATOR)
    if any(not p or p != p.strip() for p in parts):
        problems.append(f"values must be separated by exactly {SEPARATOR!r}")
    for part in parts:
        match = SHAPES[field].fullmatch(part)
        if not match and field == CURRENCY and (code, part) in CODELESS_CURRENCIES:
            if not _latin(part):
                problems.append(f"{part!r}: the currency's name is written in English")
        elif not match:
            problems.append(f"{part!r} is not of the shape {EXAMPLES[field]}")
        elif field == CURRENCY and not _latin(match.group("name")):
            problems.append(f"{part!r}: the currency's name is written in English")
    if SENTINEL in parts and len(parts) > 1:
        problems.append(f"{SENTINEL!r} stands alone")
    if len({p.strip() for p in parts}) != len(parts):
        problems.append("a value is given twice")
    return problems
