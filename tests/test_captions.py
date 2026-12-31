"""A flag or emblem caption never names its own card's region.

The caption sits on the question side, above a picture the learner is asked to name, so a
caption naming the region answers its own card (captions ruled 2026-09-26 by Jens Nordmark
(@nordmarj): sentence case, written only where they tell the learner something, never
naming the region itself). The near-duplicate captions of the same day are the case that
makes this worth guarding: `Near-identical to Qatar's flag` belongs on Bahrain's card and
on no card called Qatar, and a script that swapped a pair would write exactly that.

Reads the committed master file, like tests/test_name_fields.py, because the defect is a
data defect and a fixture cannot regress.
"""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path

import pytest

from src.config import DEFAULT_NOTES_FILE
from src import datasets

CAPTION_FIELDS = tuple(f"descFlag{n}" for n in range(1, 6)) + ("descEmblem1", "descEmblem2")
_QUALIFIER = re.compile(r"\s*\([^)]*\)\s*$")


def rows():
    text = io.open(datasets.resolve(DEFAULT_NOTES_FILE), encoding="utf-8-sig", newline="").read()
    reader = csv.reader(io.StringIO(text.replace("\r\n", "\n")), delimiter="\t")
    header = next(reader)
    for cells in reader:
        if not cells or not cells[0].strip():
            continue
        cells += [""] * (len(header) - len(cells))
        yield dict(zip(header, cells))


def names_own_region(caption: str, place: str) -> bool:
    """Whether ``caption`` spells ``place`` - less any trailing qualifier - as a whole phrase."""
    name = _QUALIFIER.sub("", place).strip()
    if not name or not caption:
        return False
    return re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", caption) is not None


def test_the_check_catches_a_caption_naming_its_own_region():
    assert names_own_region("Near-identical to Qatar's flag", "Qatar")
    assert names_own_region("Civil flag; same design as the flag of Cesar, Colombia", "Cesar")
    assert names_own_region("Near-identical to the flag of Arauca (department), Colombia",
                            "Arauca (department)")
    # A qualifier is not the name, and part of a longer word is not the name either.
    assert not names_own_region("Near-identical to Bahrain's flag", "Qatar")
    assert not names_own_region("Also flown by the whole territory", "Saint Helena")
    assert not names_own_region("Near-identical to the flag of Ticino, Switzerland", "Tic")


def test_no_caption_names_its_own_region():
    offenders = []
    for row in rows():
        for field in CAPTION_FIELDS:
            caption = row.get(field, "")
            if names_own_region(caption, row.get("placeEng", "")) or row["code"] in referenced_codes(caption):
                offenders.append(f"{row['code']} {field}: {caption!r}")
    assert not offenders, "a caption names its own card's region:\n" + "\n".join(offenders)


# A caption names another card by its code (`{flag: EC-R}`; ruled 2026-11-29 by Jens Nordmark (@nordmarj)), composed
# into the card's current answer when the deck is built (`notes.compose_named_cards`), which refuses a card gone or
# without that picture. Here, on the committed file: every reference parses and names a card with a row of its own.

def referenced_codes(caption: str) -> set[str]:
    from src.notes import references

    try:
        return {code for ref in references(caption) for code, _ in ref.codes}
    except ValueError:
        return set()


def test_every_reference_in_a_caption_parses_and_names_a_card_of_the_table():
    from src.notes import references

    table = list(rows())
    codes, bad = {row["code"] for row in table}, []
    for row in table:
        for field in CAPTION_FIELDS:
            caption = row.get(field, "")
            if "{" not in caption and "}" not in caption:
                continue
            try:
                named = {code for ref in references(caption) for code, _ in ref.codes}
            except ValueError as exc:
                bad.append(f"{row['code']} {field}: {exc}")
                continue
            bad += [f"{row['code']} {field}: names {code}, no row of regions.tsv" for code in sorted(named - codes)]
    assert not bad, "\n".join(bad)


# --- one answer per question: the level, and same-level look-alikes (ruled 2026-09-26) -------
# Jens Nordmark (@nordmarj), 2026-09-26: a flag or emblem question must have one answer. Every
# card states its level (composed at build time by `notes.compose_caption`), which settles every
# look-alike across levels, so a caption names every near-duplicate at its own level and none at
# another. The pairs come from reports/near_duplicates.json, which is gitignored: without it
# these two checks have nothing to read and skip.

NEAR_DUPLICATES = Path("reports/near_duplicates.json")
_NEARDUP_PART = re.compile(r"^(near-identical to|same design as)\b", re.I)
# Pairs a learner tells apart on sight (a hue change, or a different central emblem), so neither rule
# names them.
DROPPED_ON_SIGHT = {
    frozenset(p) for p in (
        ("CR-C-f1.png", "NG-SO-f1.png"), ("EC-H-f1.png", "NG-SO-f1.png"),
        ("CIV-f1.png", "NI-JI-f1.png"), ("IRL-f1.png", "ITA-f1.png"),
        ("AR-L-f1.png", "HND-f2.png"), ("AR-L-f1.png", "NIC-f1.png"),
        ("PRY-f1.png", "SV-SM-f1.png"), ("PRY-f2.png", "SV-SM-f1.png"),
        ("ARG-f1.png", "HND-f2.png"), ("ARG-f1.png", "NIC-f1.png"),
    )
}


# The folders a picture is sourced from (config.toml's `assets/media` and `[paths] assets_fallback`).
PICTURE_LAYERS = tuple(datasets.resolve(d) for d in ("assets/media", "data/commons", "data/government",
                                         "data/reconstructed", "data/fotw_images"))


def still_sourced(picture: str) -> bool:
    """Whether a slot's picture still has a source file: the report is a measurement of an
    earlier day, and a picture removed since (GB-NIR's flags, rejected 2026-11-22) has no caption
    to check."""
    stem = picture.rsplit(".", 1)[0]
    return any(any(d.glob(f"{stem}.*")) for d in PICTURE_LAYERS if d.is_dir())


def near_duplicate_pairs():
    if not NEAR_DUPLICATES.exists():
        pytest.skip("reports/near_duplicates.json is not on disk")
    report = json.loads(NEAR_DUPLICATES.read_text(encoding="utf-8"))
    return [p for p in report["pairs"] if p["class"] in ("shade-or-ratio", "pixel-identical")
            and still_sourced(p["a"]) and still_sourced(p["b"])]


def caption_of(captions, picture):
    """The caption cell of the slot ``picture`` (a render basename) sits in."""
    m = re.match(r"^(.*)-(f|e)(\d)\.png$", picture)
    field = f"descFlag{m.group(3)}" if m.group(2) == "f" else f"descEmblem{m.group(3)}"
    return captions.get(m.group(1), {}).get(field, "")


def captions_by_code():
    return {row["code"]: row for row in rows()}


def test_no_caption_names_a_cross_level_look_alike():
    captions, offenders = captions_by_code(), []
    for p in near_duplicate_pairs():
        if p["level_a"] == p["level_b"]:
            continue
        for pic, name in ((p["a"], p["name_b"]), (p["b"], p["name_a"])):
            other = p["code_b"] if pic == p["a"] else p["code_a"]
            parts = [x for x in caption_of(captions, pic).split("; ") if _NEARDUP_PART.match(x)]
            if any(names_own_region(x, name) or other in referenced_codes(x) for x in parts):
                offenders.append(f"{pic} names {name!r} at another level")
    assert not offenders, "\n".join(offenders)


def test_every_same_level_look_alike_is_named():
    captions, missing = captions_by_code(), []
    for p in near_duplicate_pairs():
        if p["level_a"] != p["level_b"] or frozenset({p["a"], p["b"]}) in DROPPED_ON_SIGHT:
            continue
        # Held: a suspected wrong picture (Guyana's generically named staged flags) is named by no
        # caption until it is checked.
        if p.get("staged_file_suspect"):
            continue
        for pic, name, other in ((p["a"], p["name_b"], p["code_b"]), (p["b"], p["name_a"], p["code_a"])):
            caption = caption_of(captions, pic)
            if not names_own_region(caption, name) and other not in referenced_codes(caption):
                missing.append(f"{pic} does not name {name!r}")
    assert not missing, "\n".join(missing)


def slot(field: str) -> str:
    """The picture a caption field describes, as its file name says it: `descFlag2` -> `f2`."""
    return field[len("desc")].lower() + field[-1]


def test_no_caption_stands_without_its_picture():
    """A caption is shown with its picture; one whose picture was removed describes nothing."""
    listed = io.open(datasets.tables("pictures.tsv"), encoding="utf-8-sig", newline="").read().splitlines()[1:]
    pictures = {Path(line.split("\t")[0]).stem for line in listed}
    bare = [(row["code"], field) for row in rows() for field in CAPTION_FIELDS
            if row.get(field, "").strip() not in ("", "-") and f"{row['code']}-{slot(field)}" not in pictures]
    assert bare == []
