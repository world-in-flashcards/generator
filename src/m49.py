"""UN M49: the continent and region each card is tagged with (ruled 2026-10-29 by Jens Nordmark (@nordmarj)).

M49, the UN Statistics Division's "Standard country or area codes for statistical use", is the one
standard that groups countries below the continent. It is keyed on ISO 3166-1 codes, so a card joins it
on its country's alpha-3 and never on a name::

    uv run python -m src.m49 --fetch     # the overview page, through the polite fetcher: assets/notes/m49.tsv
    uv run python -m src.m49 --status    # every live card's continent and region; exits 1 on a card with none

**The region is M49's finest geographic level**: its intermediate region where it has one (Caribbean,
Central America, South America; Eastern, Middle, Southern and Western Africa), else its sub-region - 23
in all. **The continent is M49's region**, the Americas split by those same intermediate regions (South
America is South America, everything else in the Americas North America), Antarctica (010) a continent
with no region, so a card's continent and region never disagree. A region named as its continent
(South America) adds no second level.

**A card M49 does not list takes a row in `assets/notes/m49_placements.tsv`**: the M49 code of the
country or area its ground lies in, or of the M49 region where it lies in none or where naming a country
would read as a claim (Kosovo, Taiwan, the de facto states). The build refuses a card with neither.
**A row whose `m49` is `open ocean` places the card on no continent** (:data:`OPEN_OCEAN`, ruled
2026-11-19 by Jens Nordmark (@nordmarj) for Null Island, which lies on the high seas, in no M49 area): its
placement has no continent and no region, so the card carries no continent tag at all.

**Derived only, never stored per card** (ruled the same day): a subdivision takes its country's placement,
and the tag is computed at build time (`notes.tags_for`) - **except a subdivision listed in
`assets/notes/m49_subdivisions.tsv`**, which lies on another continent than its country's (ruled 2026-10-29
by Jens Nordmark (@nordmarj)): Asian Russia, the Ural, Siberian and Far Eastern federal districts, as
`Asia / Northern Asia` (:data:`PROJECT_REGIONS`, the one region M49 does not name); Hawaii; Indonesia's
Papua provinces; Sinai; East Thrace; the Canaries, Ceuta and Melilla; San Andres. A row names a continent
and region M49 places some card in, or a project region, and is never a country card.

The table is the page as published, every column, written once by `--fetch` and committed: the build
reads it, never the network. The raw page is kept under `data/m49/` and snapshotted as `web:<sha16>`
(:data:`SOURCE_CITE`), which pins the edition.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from dataclasses import dataclass
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from . import datasets

PAGE = "https://unstats.un.org/unsd/methodology/m49/overview/"
TABLE_ID = "downloadTableEN"
TABLE = datasets.resolve("assets/notes/m49.tsv")
PLACEMENTS = datasets.resolve("assets/notes/m49_placements.tsv")
RAW = datasets.path("m49")
SOURCE_CITE = "web:b9048114f6e7f2ab"      # the overview page as fetched 2026-10-29; --fetch prints the cite
SUBDIVISIONS = datasets.resolve("assets/notes/m49_subdivisions.tsv")

ANTARCTICA_M49 = "010"
AMERICAS = "Americas"
SOUTH_AMERICA = "South America"
NORTH_AMERICA = "North America"
ANTARCTICA = "Antarctica"
# The `m49` cell of a placements row for a card that lies in no M49 country, area or region at all - on the
# high seas (ruled 2026-11-19 by Jens Nordmark (@nordmarj), Null Island): no continent, no region, no tag.
OPEN_OCEAN = "open ocean"


class M49Problem(ValueError):
    """A card with no placement, or a table that does not say what the rule needs."""


@dataclass(frozen=True)
class Placement:
    continent: str       # "" for a card placed in the open ocean (`OPEN_OCEAN`): no continent tag
    region: str          # "" where the region is the continent itself, or there is none


# The regions this project names where M49 names none: Asian Russia, which M49 files under Eastern Europe
# with the rest of Russia (ruled 2026-10-29 by Jens Nordmark (@nordmarj)).
PROJECT_REGIONS = frozenset({Placement("Asia", "Northern Asia")})
# Where a card in the open ocean (`OPEN_OCEAN`) is placed: on no continent and in no region.
NOWHERE = Placement("", "")


# ------------------------------------------------------------------------------------ the page

class _Table(HTMLParser):
    """The rows of the page's English table, cell text only."""

    def __init__(self) -> None:
        super().__init__()
        self.depth, self.rows, self.row, self.cell = 0, [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "table" and (self.depth or dict(attrs).get("id") == TABLE_ID):
            self.depth += 1
        elif self.depth and tag == "tr":
            self.row = []
        elif self.depth and tag in ("td", "th"):
            self.cell = ""

    def handle_endtag(self, tag):
        if not self.depth:
            return
        if tag == "table":
            self.depth -= 1
        elif tag in ("td", "th") and self.cell is not None:
            self.row.append(self.cell.strip())
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell += data


def parse(html: str) -> list[list[str]]:
    table = _Table()
    table.feed(html)
    if len(table.rows) < 2 or "ISO-alpha3 Code" not in table.rows[0]:
        raise M49Problem(f"no table `{TABLE_ID}` with an ISO-alpha3 column on the page")
    return table.rows


def fetch(hosts, log=print) -> str:
    """Fetch the page once, keep it, and write the table. Returns the page's cite."""
    from . import snapshot

    got = hosts.get(PAGE)
    if got.status_code != 200:
        raise M49Problem(f"{PAGE} answered {got.status_code}")
    raw = got.content
    RAW.mkdir(parents=True, exist_ok=True)
    sha = hashlib.sha256(raw).hexdigest()
    (RAW / f"overview-{sha[:16]}.html").write_bytes(raw)
    record = snapshot.store_raw(raw, PAGE, getattr(got, "url", PAGE) or PAGE, "text/html", got.encoding,
                                scope="m49", why="UN M49 standard country or area codes: continent and region tags")
    rows = parse(raw.decode(got.encoding or "utf-8"))
    with TABLE.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f, delimiter="\t", lineterminator="\n").writerows(rows)
    log(f"{len(rows) - 1} entries -> {TABLE}; cite {record['cite']}")
    return record["cite"]


# ------------------------------------------------------------------------------------ the rule

def _continent(row: dict) -> str:
    region = row["Region Name"]
    if not region:
        if row["M49 Code"] != ANTARCTICA_M49:
            raise M49Problem(f"{row['Country or Area']}: no M49 region")
        return ANTARCTICA
    if region == AMERICAS:
        return SOUTH_AMERICA if row["Intermediate Region Name"] == SOUTH_AMERICA else NORTH_AMERICA
    return region


def _placement(row: dict) -> Placement:
    continent = _continent(row)
    region = row["Intermediate Region Name"] or row["Sub-region Name"]
    return Placement(continent, "" if region == continent else region)


@lru_cache(maxsize=1)
def _tables(table: Path = TABLE, placements: Path = PLACEMENTS) -> tuple[dict, dict]:
    """``alpha-3 -> Placement`` for every card M49 lists or the placements table places."""
    if not table.exists():
        raise M49Problem(f"{table} is missing: `uv run python -m src.m49 --fetch`")
    with table.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    by_alpha3, by_m49 = {}, {}
    for row in rows:
        placed = _placement(row)
        by_alpha3[row["ISO-alpha3 Code"]] = placed
        by_m49[row["M49 Code"]] = placed
        # A region's own code places as its members do: the intermediate region where there is one,
        # else the sub-region. A sub-region holding intermediate regions (Sub-Saharan Africa) is no
        # placement, as it is no tag.
        if row["Intermediate Region Code"]:
            by_m49[row["Intermediate Region Code"]] = placed
        elif row["Sub-region Code"]:
            by_m49[row["Sub-region Code"]] = placed
    problems, placed_codes = [], {}
    with placements.open(encoding="utf-8-sig") as f:
        for line, row in enumerate(csv.DictReader(f, delimiter="\t"), start=2):
            code, m49 = row["code"].strip(), row["m49"].strip()
            if code in by_alpha3:
                problems.append(f"line {line}: {code} is in M49 itself")
            elif m49 == OPEN_OCEAN:
                if code in placed_codes:
                    problems.append(f"line {line}: {code} placed twice")
                placed_codes[code] = NOWHERE
            elif m49 not in by_m49:
                problems.append(f"line {line}: {code}: {m49!r} is no M49 country, area or finest region")
            elif code in placed_codes:
                problems.append(f"line {line}: {code} placed twice")
            else:
                placed_codes[code] = by_m49[m49]
    if problems:
        raise M49Problem(f"{placements}: " + "; ".join(problems))
    return by_alpha3, placed_codes


@lru_cache(maxsize=1)
def _subdivisions(table: Path = SUBDIVISIONS) -> dict[str, Placement]:
    """``card code -> Placement`` for a subdivision on another continent than its country's."""
    listed, placed = _tables()
    known = set(listed.values()) | PROJECT_REGIONS
    problems, rows = [], {}
    with table.open(encoding="utf-8-sig") as f:
        for line, row in enumerate(csv.DictReader(f, delimiter="	"), start=2):
            code = row["code"].strip()
            where = Placement(row["continent"].strip(), row["region"].strip())
            if code in listed or code in placed:
                problems.append(f"line {line}: {code} is a country card")
            elif where not in known:
                problems.append(f"line {line}: {code}: {where.continent} / {where.region} is no M49 or project region")
            elif code in rows:
                problems.append(f"line {line}: {code} placed twice")
            else:
                rows[code] = where
    if problems:
        raise M49Problem(f"{table}: " + "; ".join(problems))
    return rows


def placement(country: str, code: str | None = None) -> Placement:
    """The continent and region of a card whose country (alpha-3, or a non-ISO card code) is ``country``;
    ``code``, the card's own code, first, where the subdivision table lists it, or the first-level card a
    second-level card lies in (`secondlevel.region_of`): Las Palmas is where the Canary Islands are."""
    if code is not None:
        from . import secondlevel

        listed_here = _subdivisions()
        if own := listed_here.get(code) or listed_here.get(secondlevel.region_of(code) or ""):
            return own
    listed, placed = _tables()
    try:
        return listed.get(country) or placed[country]
    except KeyError:
        raise M49Problem(f"{country} is not in M49 and has no row in {PLACEMENTS}") from None


# ------------------------------------------------------------------------------------ command line

def status() -> int:
    import collections

    from .boundaries import BoundaryStore
    from .codes import parse_one
    from .config import RunConfig
    from .keys import entity_guids

    store = BoundaryStore.from_config(RunConfig.load(Path("config.toml")))
    alpha2 = store.alpha2_to_alpha3()
    counts, problems = collections.Counter(), []
    for code in sorted(entity_guids()):
        try:
            placed = placement(parse_one(code, alpha2).country, code)
        except (M49Problem, ValueError) as exc:
            problems.append(f"{code}: {exc}")
            continue
        counts[(placed.continent, placed.region)] += 1
    stray = sorted(set(_subdivisions()) - set(entity_guids()))
    problems += [f"{code}: in {SUBDIVISIONS} but no card" for code in stray]
    for (continent, region), n in sorted(counts.items()):
        print(f"{n:6}  {continent or '(' + OPEN_OCEAN + ', no continent)'}{' / ' + region if region else ''}")
    print(f"{sum(counts.values())} cards placed, {len(problems)} not")
    for problem in problems:
        print("  ", problem)
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.m49", description=__doc__.splitlines()[0])
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--fetch", action="store_true", help="fetch the overview page and write the table")
    action.add_argument("--status", action="store_true", help="every live card's continent and region")
    args = parser.parse_args(argv)
    if args.fetch:
        from .government import Hosts

        fetch(Hosts())
        return 0
    return status()


if __name__ == "__main__":
    sys.exit(main())
