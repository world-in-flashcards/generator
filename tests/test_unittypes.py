"""What a card calls a unit: the typed cell, else `types.tsv`, else the dataset's word.

`assets/notes/unit_types.tsv` was retired from the build on 2026-09-19 (ruled by Jens Nordmark
(@nordmarj)): every level-1 row carries its own `category` cell, a cell always wins, so the table
reached no level-1 card - and at level 0 it put `constituent part` on Saint Helena's country card.
It stays as the archive of the type research of 2026-09-18, and is frozen here, so an edit fails
the suite instead of being silently lost.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from src import notedata, unittypes

TYPES = {"quarter": notedata.TypeTerm("district", "district"),
         "voivodeship": notedata.TypeTerm("province", "province")}


def test_a_typed_cell_beats_everything():
    assert unittypes.explain("quarter", TYPES, typed="parish") == ("parish", unittypes.TYPED)
    assert unittypes.english("quarter", TYPES, typed="parish") == "parish"


def test_types_tsv_answers_where_there_is_no_cell():
    assert unittypes.explain("quarter", TYPES) == ("district", unittypes.BY_TYPES)
    assert unittypes.explain("Quarter", TYPES, typed="  ") == ("district", unittypes.BY_TYPES)
    assert unittypes.english("quarter", TYPES) == "district"


def test_the_dataset_word_stands_where_nothing_answers():
    assert unittypes.explain("Canton", TYPES) == ("canton", unittypes.RAW)
    assert unittypes.english("canton", None) == "canton"


def test_saint_helenas_country_card_no_longer_reads_a_ruling_made_for_its_parts():
    # The leak that made retiring the table total rather than level 1 only: the ruling
    # `constituent part` was written for Ascension and Tristan da Cunha, and shared the key
    # (SHN, dependency) with the country card. With no table, each card reads its own cell.
    import pycountry

    from src import datasets
    from src.config import DEFAULT_NOTES_FILE

    data = notedata.load(datasets.resolve(DEFAULT_NOTES_FILE), {c.alpha_2: c.alpha_3 for c in pycountry.countries})
    types = notedata.load_types(datasets.resolve(DEFAULT_NOTES_FILE).parent / "types.tsv")
    card = unittypes.english("dependency", types, data.for_code("SHN").get("category", ""))
    parts = {unittypes.english("dependency", types, data.for_code(c).get("category", "")) for c in ("SH-AC", "SH-TA")}
    assert parts == {"constituent part"} and card not in ("constituent part", "")


def test_the_retired_table_is_not_read_by_the_build():
    # No loader is left to read it: a correction can only land in the cell that reaches a card.
    assert not hasattr(unittypes, "load") and not hasattr(unittypes, "UnitTypes")
    for path in Path("src").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "unittypes_mod.load" not in text and "unittypes.load" not in text, path


def test_the_research_archive_is_frozen():
    """`unit_types.tsv` holds the type research that 3,794 `#why` cells cite by path.

    An edit here reaches no card - the category cell in `regions.tsv` is where a correction goes, and
    `geo-deck --fill-status --rederive` then recomposes the status from it. So a change to this file
    is almost certainly a correction in the wrong place, and this fails rather than let it vanish.
    Hashed with the BOM and line endings normalised, so a checkout's line endings cannot trip it.
    Pinned on its content-only text of 2026-11-17: its prose states the content and its justification, never
    the development process. Pinned again on 2026-12-10, when 27 rows gained the cite of the stored page beside
    an address they already gave; nothing else in them changed.
    """
    text = unittypes.ARCHIVE.read_bytes().decode("utf-8").lstrip("﻿").replace("\r\n", "\n")
    assert hashlib.sha256(text.encode("utf-8")).hexdigest() == (
        "fa9e3942a2a45b1acbde2052393a122aa310bbd6747b14b2fb6906def8d482f9"), (
        "assets/notes/unit_types.tsv is a retired archive and changes nothing on a card: correct the "
        "unit's `category` cell in assets/notes/regions.tsv, then run `geo-deck --fill-status --rederive`")
