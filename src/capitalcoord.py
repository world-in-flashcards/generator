"""The capital's real coordinate: `capitalCoord`, field 44, and its fill from R1's table.

    uv run geo-deck --config config.toml --fill-capital-coord          # dry run
    uv run geo-deck --config config.toml --fill-capital-coord --apply  # write regions.tsv and imported.tsv

**The coordinate lives in `regions.tsv`** (ruled 2026-10-19 by Jens Nordmark (@nordmarj): "I think the real
coordinate should be in regions.tsv since its unchanging"): an adjudicated fact like ``currency``, editable,
with its reason in ``#why``. `assets/notes/capital_points.tsv` (src/capitalpick.py) stays R1's working
table - what each source said, what was dropped and why - and **is no longer the authority**: the dot on
the map (src/capitaldot.py) reads ``capitalCoord``.

The cell
--------

``lat, lon`` in decimal degrees, six decimals (`DECIMALS`): ``59.329300, 18.068600``. A split capital's
cities are separated by `` / `` in ``capitalEng``'s order (``Gwangju / Muan / Suncheon``); ``-`` where the
card has no capital (``capitalEng`` ``-``). :func:`parse` reads it, :func:`format_cell` writes it, and
``tests/test_capital_coord.py`` holds the committed file to the shape and to ``capitalEng``'s city count.

The fill
--------

Writes **only an empty cell**, **only from rows whose ``outcome`` is ``point``**, and only where every city
the card's ``capitalEng`` names has one (a split capital is written whole or not at all); ``-`` where
``capitalEng`` is ``-``. A cell with an open ``capitalPoint`` question in `questions.tsv` is **held back**
(`questions.HoldBack`): the question is answered by a person writing the cell, and the person's value then
wins, since a fill never overwrites. Each write is recorded in `imported.tsv` and its ``#why`` names the
table, each city's source and cite, and the rule - impersonally, since the fill follows a policy: a
``#why`` naming a person (`reading.PERSON`) is a person's ruling, which no reading may correct.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path

from . import capitalpick

FIELD = "capitalCoord"
QUESTION_FIELD = capitalpick.FIELD     # `capitalPoint`: the cell R1's questions sit on
DECIMALS = 6
SPLIT = capitalpick.SPLIT              # ` / `, as in `capitalEng`
SENTINEL = "-"
_POINT = re.compile(r"^(-?\d{1,2}\.\d{6}), (-?\d{1,3}\.\d{6})$")

RULE = ("rule R1 of 2026-10-19: only points naming "
        "the capital, a third source more than 10 km from both others dropped, GeoNames > Overture > "
        "Wikipedia > Natural Earth, a point inside the region preferred")
TABLE = "assets/notes/capital_points.tsv"


def format_point(lat: float, lon: float) -> str:
    return f"{lat:.{DECIMALS}f}, {lon:.{DECIMALS}f}"


def format_cell(points: list[tuple[float, float]]) -> str:
    """A cell from ``[(lat, lon), ...]`` in ``capitalEng``'s city order; ``-`` for none."""
    return SPLIT.join(format_point(lat, lon) for lat, lon in points) if points else SENTINEL


def parse(cell: str) -> list[tuple[float, float]]:
    """``[(lat, lon), ...]`` from a cell; ``[]`` for ``-`` or empty. Raises ``ValueError`` on anything
    else - a point not in exactly the written shape, or out of range."""
    cell = (cell or "").strip()
    if not cell or cell == SENTINEL:
        return []
    out = []
    for part in cell.split(SPLIT):
        match = _POINT.match(part)
        if not match:
            raise ValueError(f"{part!r} is not `lat, lon` with {DECIMALS} decimals")
        lat, lon = float(match[1]), float(match[2])
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0) or not (math.isfinite(lat) and math.isfinite(lon)):
            raise ValueError(f"{part!r} is out of range")
        out.append((lat, lon))
    return out


@dataclass(frozen=True)
class Fill:
    """What the fill would write into one card's empty cell, or why it does not."""

    code: str
    verdict: str          # one of `VERDICTS`
    value: str = ""
    why: str = ""


FILL = "fill"
FILL_NONE = "fill: no capital (-)"
NO_CAPITAL_ENG = "left alone: no capitalEng"
PARTIAL = "left alone: a city has no decided point"
VERDICTS = (FILL, FILL_NONE, PARTIAL, NO_CAPITAL_ENG)


def plan(code: str, capital_eng: str, rows: dict[str, dict[str, str]], today: str) -> Fill:
    """The fill for one card with an empty cell: ``rows`` is ``city -> capital_points.tsv row``."""
    capital_eng = (capital_eng or "").strip()
    if not capital_eng:
        return Fill(code, NO_CAPITAL_ENG)
    done = f"filled by rule {today}; nobody has checked it"
    if capital_eng == SENTINEL:
        return Fill(code, FILL_NONE, SENTINEL,
                    f"capitalEng is '-': no capital, so no point; {done}")
    points, cited = [], []
    for city in capitalpick.cities_of(capital_eng):
        row = rows.get(city)
        if row is None or row.get("outcome") != capitalpick.POINT:
            return Fill(code, PARTIAL)
        lat, lon = float(row["lat"]), float(row["lon"])
        points.append((lat, lon))
        cited.append(f"{city} {format_point(lat, lon)} from {capitalpick.SHORT.get(row['source'], row['source'])}, "
                     f"{row['cite']}")
    return Fill(code, FILL, format_cell(points),
                f"from {Path(TABLE).name}: " + "; ".join(cited) + f"; {RULE}; {done}")


# The deck's capital points, published beside each release under the ODbL (ruled 2026-11-15 by Jens Nordmark
# (@nordmarj), on the OSM Foundation's guidelines read the same day): every capital in the world is a systematic
# extraction, so the points R1 took from Overture (OpenStreetMap's data) are no insubstantial extract, and R1 chose
# every point by comparing it with Overture's - so the whole table, every source's points with them, is offered as
# the derivative database ODbL 4.4 and 4.6 ask for. Each source allows it: GeoNames' CC BY 4.0 with its credit kept,
# Natural Earth's public domain, the coordinates English Wikipedia and PCGN give.
ODBL_FILE = "capital_points.tsv"
ODBL_README = "capital_points.README.txt"
ODBL_COLUMNS = ("code", "city", "lat", "lon", "source", "cite")
#: A point the table does not give - one a person wrote into the cell - is credited to the cell, its reason in `#why`.
HAND_SOURCE = "regions.tsv"
ODBL_TEXT = """\
capital_points.tsv - every capital point the World in Flashcards deck shows, one row per city:
the card code, the city, its latitude and longitude (WGS 84, decimal degrees), the source the point
was taken from, and that source's own id for it.

This table is made available under the Open Database License (ODbL) 1.0:
https://opendatacommons.org/licenses/odbl/1-0/
Individual contents are under the licences of their sources:

- OpenStreetMap, via Overture Maps (source "overture"): (c) OpenStreetMap contributors, ODbL 1.0,
  https://www.openstreetmap.org/copyright - Overture Maps Foundation, https://overturemaps.org/
- GeoNames (source "geonames"): CC BY 4.0, https://www.geonames.org/
- Natural Earth (source "naturalearth"): public domain, https://www.naturalearthdata.com/
- PCGN Toponymic Factfiles (source "pcgn"): Permanent Committee on Geographical Names, UK
- English Wikipedia (source "wikipedia"): the article's coordinates, cited by revision
- Wikidata (source "wikidata"): the item's coordinate location (P625), CC0, https://www.wikidata.org/
- An official source (source "official"): the point a government's own page publishes, cited by its stored snapshot
- "regions.tsv": a point written by hand, its reason in the project's notes
"""


def odbl_rows(notes, table: dict[tuple[str, str], dict[str, str]]) -> list[tuple[str, ...]]:
    """One row per city of every note with a point, sorted by code, in ``capitalEng``'s order. ``notes`` are
    `notes.NoteData`; ``table`` is :func:`src.capitalpick.load`'s. A point is joined to the table on its code and
    its coordinates as written, never on the city's name, so a qualified ``capitalEng`` still finds its row."""
    by_point: dict[tuple[str, str], dict[str, str]] = {}
    for (code, _city), row in table.items():
        if row.get("outcome") == capitalpick.POINT:
            by_point[(code, format_point(float(row["lat"]), float(row["lon"])))] = row
    out = []
    for note in sorted(notes, key=lambda n: n.code.value):
        code = note.code.value
        points = parse(note.fields.get(FIELD, ""))
        cities = (note.fields.get("capitalEng") or "").split(SPLIT)
        for i, (lat, lon) in enumerate(points):
            written = format_point(lat, lon)
            row = by_point.get((code, written))
            city = row["city"] if row else (cities[i].strip() if i < len(cities) else "")
            lat_s, lon_s = written.split(", ")
            out.append((code, city, lat_s, lon_s, row["source"] if row else HAND_SOURCE, row["cite"] if row else "-"))
    return out


def write_odbl(notes, table: dict[tuple[str, str], dict[str, str]], out_dir) -> Path:
    """The table and its licence note beside the deck; byte-stable for unchanged notes."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = ["\t".join(ODBL_COLUMNS)] + ["\t".join(row) for row in odbl_rows(notes, table)]
    path = out_dir / ODBL_FILE
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    (out_dir / ODBL_README).write_text(ODBL_TEXT, encoding="utf-8", newline="\n")
    return path
