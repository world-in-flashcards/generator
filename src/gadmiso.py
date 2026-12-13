"""The GADM-drawn cards keyed on their ISO 3166-2 code: ``assets/notes/gadm_iso.tsv``.

Ruled 2026-10-21 by Jens Nordmark (@nordmarj): **cards move to ISO codes wherever possible** - a
GADM-drawn subdivision card whose ISO 3166-2 code is an **agreed** crosswalk key, a **confirmed** one
(`crosswalk.CONFIRMED_KEYS`) or a **ruled** one (`unitcodes.RULED_CODES`) is the card of that code; a
one-source or no-key card keeps its GADM ``GID_1``.

The table is the only thing that says so. Columns ``iso_code gadm_gid basis evidence``:

* ``iso_code`` - the card's code, ISO 3166-2 as the register holds it (never a `PROVISIONAL` code);
* ``gadm_gid`` - the GADM ``GID_1`` (this project's prefix, `boundaries.to_project_gid`) the card is
  drawn from. **The GID stays the join key** to the GADM file, the crosswalk (`reports/crosswalk.json`,
  `CONFIRMED_KEYS`, `SOURCE_REFUSALS`), the agreement and `reports/connections.json`, and to the
  repairs keyed on a GADM unit (`GADM_MISFILED_GROUND`, `GADM_GROUND_MOVED`, `GADM_CARVED`'s units,
  `NATIVE_ALTERNATIVE_BY_CODE`);
* ``basis`` - ``agreed``, ``confirmed`` or ``ruled``;
* ``evidence`` - the crosswalk key's datasets, or the confirmation or ruling it rests on.

**Written once, by `python -m src.rekey --apply`, never re-derived silently**, as `level0_sources.toml`
is written by `src/level0_derive.py`: a crosswalk recombined later does not move a card's code. A row
is added or changed only by a run of `src.rekey` a person asked for, its code change recorded in
`code_history.tsv` like any other.

Read strictly (:func:`parse`): every problem at once - the header, an ISO code that is not ISO-shaped,
is `PROVISIONAL` or has an alpha-2 that is not its GID's country, a GID that is not a ``GID_1``, a
basis outside the three, an empty evidence cell, and an ISO code or GID that repeats.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Mapping
from . import datasets
from . import judgements as _judgements

ROOT = Path(__file__).resolve().parents[1]
FILE = datasets.resolve("assets/notes/gadm_iso.tsv")
COLUMNS = ("iso_code", "gadm_gid", "basis", "evidence")
AGREED, CONFIRMED, RULED = "agreed", "confirmed", "ruled"
BASES = (AGREED, CONFIRMED, RULED)
ISO_RE = re.compile(r"^([A-Z]{2})-([A-Z0-9]{1,3})$")
GID_RE = re.compile(r"^([A-Z]{3})\.\d+_\d+$")

# Cards a person kept on their GADM code although the crosswalk gives an ISO code: code -> why. The rows:
# assets/notes/code_keys.tsv, rows `kept-gid`.
KEPT_GID: dict[str, str] = _judgements.loaded()['gadmiso.KEPT_GID']


class GadmIsoError(ValueError):
    """The table does not read; ``problems`` lists every one at once."""

    def __init__(self, path, problems: list[str]) -> None:
        self.problems = problems
        super().__init__(f"{path}: {len(problems)} problem(s):\n  " + "\n  ".join(problems))


def _alpha2_to_alpha3() -> dict[str, str]:
    import pycountry

    return {c.alpha_2: c.alpha_3 for c in pycountry.countries}


def parse(text: str, path: Path | str = FILE) -> list[dict[str, str]]:
    """The rows, strictly (see the module docstring)."""
    from . import iso3166_2

    lines = [l for l in text.lstrip("﻿").splitlines() if l.strip()]
    if not lines:
        return []
    header = tuple(lines[0].split("\t"))
    if header != COLUMNS:
        raise GadmIsoError(path, [f"header is {list(header)}, expected {list(COLUMNS)}"])
    alpha3 = _alpha2_to_alpha3()
    problems: list[str] = []
    rows: list[dict[str, str]] = []
    seen: dict[str, dict[str, int]] = {"iso_code": {}, "gadm_gid": {}}
    for n, line in enumerate(lines[1:], start=2):
        cells = line.split("\t")
        if len(cells) != len(COLUMNS):
            problems.append(f"line {n}: {len(cells)} cells, expected {len(COLUMNS)}")
            continue
        row = dict(zip(COLUMNS, (c.strip() for c in cells)))
        iso, gid = row["iso_code"], row["gadm_gid"]
        m_iso, m_gid = ISO_RE.match(iso), GID_RE.match(gid)
        if not m_iso:
            problems.append(f"line {n}: iso_code {iso!r} is not ISO 3166-2-shaped")
        if not m_gid:
            problems.append(f"line {n}: gadm_gid {gid!r} is not a GADM GID_1")
        if m_iso and m_gid and alpha3.get(m_iso.group(1)) != m_gid.group(1):
            problems.append(f"line {n}: {iso}'s alpha-2 is not {gid}'s country {m_gid.group(1)}: the card would "
                            "change country")
        if iso in iso3166_2.PROVISIONAL:
            problems.append(f"line {n}: {iso} is a provisional code (iso3166_2.PROVISIONAL), not the register's")
        if row["basis"] not in BASES:
            problems.append(f"line {n}: basis {row['basis']!r} is not one of {', '.join(BASES)}")
        if not row["evidence"]:
            problems.append(f"line {n}: no evidence")
        for column in ("iso_code", "gadm_gid"):
            value = row[column]
            if value in seen[column]:
                problems.append(f"line {n}: {column} {value} repeats line {seen[column][value]}")
            else:
                seen[column][value] = n
        rows.append(row)
    if problems:
        raise GadmIsoError(path, problems)
    return rows


def render(rows: Iterable[Mapping[str, str]]) -> str:
    out = ["\t".join(COLUMNS)]
    for row in sorted(rows, key=lambda r: (r["gadm_gid"].split(".")[0], r["iso_code"])):
        cells = [str(row.get(c, "") or "") for c in COLUMNS]
        if any(("\t" in c or "\n" in c) for c in cells):
            raise ValueError(f"a cell may not hold a tab or a newline: {cells}")
        out.append("\t".join(cells))
    return "\n".join(out) + "\n"


def load(path: Path | None = None) -> list[dict[str, str]]:
    """The table's rows; empty where the file is absent (a tree from before the re-key)."""
    path = Path(path) if path else ROOT / FILE
    if not path.exists():
        return []
    return parse(path.read_text(encoding="utf-8-sig"), path)


@lru_cache(maxsize=4)
def _rows(path: str, stamp: tuple[int, int]) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    rows = load(Path(path))
    return ({r["iso_code"]: r["gadm_gid"] for r in rows}, {r["gadm_gid"]: r["iso_code"] for r in rows},
            {r["iso_code"]: r["basis"] for r in rows})


def _read(path: Path | None):
    path = Path(path) if path else ROOT / FILE
    if not path.exists():
        return {}, {}, {}
    st = path.stat()
    return _rows(str(path), (st.st_mtime_ns, st.st_size))


def tables(path: Path | None = None) -> tuple[dict[str, str], dict[str, str]]:
    """``(iso -> gid, gid -> iso)``, re-read only when the file changes."""
    iso_gid, gid_iso, _ = _read(path)
    return iso_gid, gid_iso


def basis_of(code: str) -> str:
    """``agreed``, ``confirmed`` or ``ruled`` for a re-keyed card; empty for any other code."""
    return _read(None)[2].get(code, "")


def gid_of(code: str) -> str:
    """The GADM ``GID_1`` a card code is drawn from: the table's GID for a re-keyed card, else the
    code itself (a GADM-coded card's code is its GID; any other code is returned unchanged)."""
    return tables()[0].get(code, code)


def code_of(gid: str) -> str:
    """The card code of a GADM ``GID_1``: its ISO code where the table re-keys it, else the GID."""
    return tables()[1].get(gid, gid)


def is_rekeyed(code: str) -> bool:
    """Is this card code an ISO code the table draws from GADM?"""
    return code in tables()[0]


def dataset_unit(code: str, dataset: str) -> str:
    """The unit key ``dataset`` gives a card in the reports keyed on dataset units (`connections.json`,
    `crosswalk.json`): for GADM, the GID behind a re-keyed card; the code itself otherwise."""
    return gid_of(code) if dataset == "gadm" else code
