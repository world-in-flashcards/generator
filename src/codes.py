"""Parse, validate and normalise region codes.

Pure syntax only: this module never touches the filesystem or a boundary dataset.
Existence checks ("is there a polygon for FIN.42_1?") belong to boundaries.py, which
reports back through :class:`CodeProblem` so that every bad entry can be listed at once.

Accepted forms
--------------
    FIN, fin                ISO 3166-1 alpha-3, country level
    FI                      ISO 3166-1 alpha-2, normalised to alpha-3 by the caller
    FIN.1_1                 GADM GID_1, first-level subdivision
    FI-18                   ISO 3166-2, first-level subdivision (Natural Earth)
    ZA-DC21                 a provisional code of ISO 3166-2's shape, its tail up to four characters
    # comment / blank       ignored in code files
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

ALPHA3_RE = re.compile(r"^[A-Za-z]{3}$")
ALPHA2_RE = re.compile(r"^[A-Za-z]{2}$")
# GADM's trailing "_n" is a version marker, not a level: 92 first-level codes end "_2",
# and 10482 second-level ones. It is part of the identity, so it is preserved verbatim
# rather than normalised - a code that expansion emits must be one a user can type back.
GID1_RE = re.compile(r"^([A-Za-z]{3})\.(\d+)_(\d+)$")
# GADM's second level extends the same scheme by one segment: FRA.11.3_1. Only GADM is
# accepted here - GID_2 is its identity, and the other two sources have no equivalent.
GID2_RE = re.compile(r"^([A-Za-z]{3})\.(\d+)\.(\d+)_(\d+)$")
# ISO 3166-2, as Natural Earth's admin-1 layer carries it: FI-18, ES-AN, US-CA; and a provisional code of its
# shape with a tail of four characters, which no ISO 3166-2 code has (South Africa's district municipalities keyed
# on the Municipal Demarcation Board's codes, ZA-DC21: ruled 2026-12-21 by Jens Nordmark (@nordmarj)).
ISO3166_2_RE = re.compile(r"^([A-Za-z]{2})-([A-Za-z0-9]{1,4})$")

# A currency where a table holds currencies and cards side by side (`assets/notes/entities.tsv`): its ISO 4217 code
# behind a prefix no region code has, since five currency codes are also card codes (MKD the denar, MKD North
# Macedonia). A currency's own identity is its entity key, `C000123` (`src.keys`); a currency with no ISO 4217 code has
# its key as its code there.
CURRENCY_CODE_PREFIX = "ISO4217:"
CURRENCY_CODE_RE = re.compile(r"^ISO4217:([A-Z]{3})$")
CURRENCY_KEY_RE = re.compile(r"^C[0-9]{6}$")

COUNTRY = "country"
SUBDIVISION = "subdivision"


def currency_code(iso4217: str) -> str:
    """``EUR`` -> ``ISO4217:EUR``: a currency's code in a table that holds cards too."""
    if not re.fullmatch(r"[A-Z]{3}", iso4217):
        raise ValueError(f"{iso4217!r} is not an ISO 4217 code")
    return CURRENCY_CODE_PREFIX + iso4217


class Level(int, Enum):
    """Administrative level. The value is the GADM ADM_n number."""

    COUNTRY = 0
    ADM1 = 1
    ADM2 = 2


@dataclass(frozen=True, order=True)
class RegionCode:
    """A validated region code.

    ``raw`` is what the user typed; ``value`` is the canonical form and is the only
    thing that may ever be used as an identity key (basenames, GUIDs, manifest keys).
    """

    value: str
    level: Level
    country: str  # ISO3 of the region itself, or of the parent for a subdivision

    @property
    def is_country(self) -> bool:
        return self.level is Level.COUNTRY

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.value


@dataclass(frozen=True)
class CodeProblem:
    """One rejected entry. Collected, never raised one at a time."""

    raw: str
    reason: str

    def __str__(self) -> str:  # pragma: no cover - trivial
        return f"{self.raw!r}: {self.reason}"


def parse_one(raw: str, alpha2_to_alpha3: dict[str, str] | None = None) -> RegionCode:
    """Parse a single entry. Raises :class:`ValueError` with a one-line reason.

    ``alpha2_to_alpha3`` comes from the boundary dataset rather than a hardcoded table,
    so the accepted alpha-2 set is exactly the set the tool can actually render.
    """
    token = raw.strip()
    if not token:
        raise ValueError("empty entry")

    m = GID2_RE.match(token)
    if m:
        iso3 = m.group(1).upper()
        first, second = m.group(2), m.group(3)
        if any(i.lstrip("0") == "" and i != "0" for i in (first, second)):
            raise ValueError("subdivision index must be a positive integer")
        return RegionCode(
            value=f"{iso3}.{int(first)}.{int(second)}_{int(m.group(4))}",
            level=Level.ADM2,
            country=iso3,
        )

    m = GID1_RE.match(token)
    if m:
        iso3 = m.group(1).upper()
        index = m.group(2)
        if index.lstrip("0") == "" and index != "0":  # "00" and friends
            raise ValueError("subdivision index must be a positive integer")
        return RegionCode(
            value=f"{iso3}.{int(index)}_{int(m.group(3))}", level=Level.ADM1, country=iso3
        )

    m = ISO3166_2_RE.match(token)
    if m:
        alpha2 = m.group(1).upper()
        iso3 = (alpha2_to_alpha3 or {}).get(alpha2)
        if iso3 is None:
            raise ValueError(f"unknown ISO 3166-1 alpha-2 code {alpha2!r} in subdivision code")
        return RegionCode(
            value=f"{alpha2}-{m.group(2).upper()}", level=Level.ADM1, country=iso3
        )

    if ALPHA3_RE.match(token):
        iso3 = token.upper()
        return RegionCode(value=iso3, level=Level.COUNTRY, country=iso3)

    if ALPHA2_RE.match(token):
        alpha2 = token.upper()
        table = alpha2_to_alpha3 or {}
        iso3 = table.get(alpha2)
        if iso3 is None:
            raise ValueError(f"unknown ISO 3166-1 alpha-2 code {alpha2!r}")
        return RegionCode(value=iso3, level=Level.COUNTRY, country=iso3)

    if CURRENCY_CODE_RE.match(token) or CURRENCY_KEY_RE.match(token):
        raise ValueError("a currency, not a region: currencies are built from assets/notes/currencies.tsv")

    if "." in token and not (GID1_RE.match(token) or GID2_RE.match(token)):
        raise ValueError("looks like a subdivision code but is not GADM GID_1 form <ISO3>.<n>_1")

    raise ValueError("not an ISO 3166-1 alpha-2/alpha-3 or GADM GID_1 code")


def parse_many(
    raws: list[str],
    alpha2_to_alpha3: dict[str, str] | None = None,
) -> tuple[list[RegionCode], list[CodeProblem]]:
    """Parse a whole list, returning the good ones and every problem found.

    Duplicates collapse to a single entry; input order is otherwise preserved so that
    output is reproducible for a given input file.
    """
    good: list[RegionCode] = []
    problems: list[CodeProblem] = []
    seen: set[str] = set()

    for raw in raws:
        token = raw.strip()
        if not token or token.startswith("#"):
            continue
        try:
            code = parse_one(token, alpha2_to_alpha3)
        except ValueError as exc:
            problems.append(CodeProblem(raw=token, reason=str(exc)))
            continue
        if code.value in seen:
            continue
        seen.add(code.value)
        good.append(code)

    return good, problems


def read_code_file(path: Path) -> list[str]:
    """Read a code list: one entry per line, ``#`` comments and blank lines ignored."""
    text = Path(path).read_text(encoding="utf-8")
    return [line for line in text.splitlines()]


def check_levels(codes: list[RegionCode], expected: Level | None) -> list[CodeProblem]:
    """Flag codes whose level does not match an explicitly requested one."""
    if expected is None:
        return []
    return [
        CodeProblem(raw=c.value, reason=f"is level {c.level.value}, but --level {expected.value} was requested")
        for c in codes
        if c.level is not expected
    ]
