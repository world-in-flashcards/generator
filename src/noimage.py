"""Regions that have no flag, or no emblem, of their own: a ruling, kept where no card can see it.

A missing flag is ambiguous in the same way a blank capital was: nobody has looked yet, or there
is nothing to find. Uganda's districts have none; the Dominican Republic's provinces, by their Flags
of the World pages, have none either.
`regions.tsv` has the `-` sentinel for that, but the image fields are generated from the files on
disk and the master file refuses them, so the ruling for an image lives here:

```
assets/notes/no_image.tsv     code, role, reason, source, #note
```

**Nothing here reaches Anki, by construction**: the build never reads this file, and neither does
the Commons fetch. Only the **coverage** of flags and emblems does, counting a ruled role as
decided (`geo-deck --image-coverage`).

**A file always outranks a ruling.** The rows so far rest on one compiler's notes, which is weak
evidence, so no ruling removes, hides or blocks a flag: a region that already has one gets no row,
and a flag fetched later for a ruled region makes the pair a **contradiction**, which
`--image-coverage` lists for a person to read. A row needs a reason and a source.

## The first rows: iso3166-flags' notes, read per country

`amckenna41/iso3166-flags` publishes a per-country note on which subdivisions have official flags
(`iso3166-flags-metadata/iso3166_flag_notes.csv`). It is one compiler's reading, not an authority,
so it was read rather than parsed, into :data:`ISO3166_FLAGS_READINGS`:

- **Only a plain statement that no unit at our tier has an official flag** becomes rows. "Most do
  not", "only three provinces" without naming them, or a note about another tier (France's
  departments, Spain's provinces) is left out.
- **Every unit the note names as having a flag is excluded**, by its ISO 3166-2 code. A country
  keyed on GADM codes reaches those through the crosswalk; a unit with no trusted key is skipped
  in a country with exclusions, since it could be the excluded one.
- **A unit that already has a flag file gets no row** and is reported as a conflict instead -
  Karnataka's Kannada flag, the Tibetan snow lion, three Bahraini governorates: 38 on
  2026-09-14. Whether a card should teach an unofficial flag is a person's decision, and the
  note is not enough to take one away.

Seeded 2026-09-14 with `geo-deck --seed-no-image --apply`: 1,098 flag rows in 88 countries.

## A ruling dropped on evidence stays dropped

The seed was later tested against the units themselves, and rulings fell: 19 on 2026-09-17
and 93 on 2026-09-27, against each region's Flags of the World page. The notes behind them are
kept - each is still a fair reading of what its compiler wrote - and the dropped codes are named,
one by one with the date and the commit, in :data:`OVERTURNED`, which the seed skips. So a rerun of
`--seed-no-image --apply` cannot write back a ruling somebody took out on evidence.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from . import safewrite
from . import judgements as _judgements

NO_IMAGE_FILE = "no_image.tsv"
COLUMNS = ("code", "role", "reason", "source", "#note")
ROLES = ("flag", "emblem")

ISO3166_FLAGS_COMMIT = "b6806225d28dc0547c8cfb8f7db7c10713bd3b75"
ISO3166_FLAGS_NOTES = (f"https://github.com/amckenna41/iso3166-flags/blob/{ISO3166_FLAGS_COMMIT}/"
                       "iso3166-flags-metadata/iso3166_flag_notes.csv")


class NoImageProblem(ValueError):
    pass


@dataclass(frozen=True)
class Reading:
    """What the note for one country says about flags at our tier, in a few words, plus exclusions."""

    says: str                       # the note's claim, quoted or closely paraphrased
    except_codes: tuple[str, ...] = ()   # ISO 3166-2 codes the note names as having a flag


# Read 2026-09-14 from the notes at ISO3166_FLAGS_COMMIT, keyed on alpha-2 as the file is. Left out on
# purpose: AZ, CD, CU, CV, DO, GR, IQ, KW, KZ, MR, MU (hedged or unnamed exceptions); CZ, FR, ES,
# GB, IE, LK, NO, NZ, SD, SO, TH (flags exist, or another tier); VN (the note counts the 63 provinces
# before the 2025 merger, not our 34).
ISO3166_FLAGS_READINGS: dict[str, Reading] = {
    "AF": Reading("no officially adopted provincial flags; Kabul has a city flag", ("AF-KAB",)),
    "AG": Reading("no officially adopted flags for any of the parishes or dependencies"),
    "AM": Reading("no officially adopted provincial flags; cities like Yerevan have their own", ("AM-ER",)),
    "AO": Reading("no officially adopted provincial flags"),
    "BA": Reading("BA-BIH has no official subdivision flag", ()),
    "BB": Reading("no official flags for any parish"),
    "BD": Reading("no official flags for the districts or divisions"),
    "BF": Reading("no region or province has an official flag"),
    "BG": Reading("no official flags for the 28 provinces"),
    "BH": Reading("governorates have emblems but no flags"),
    "BI": Reading("no official flags for the provinces"),
    "BJ": Reading("no official flags for the departments"),
    "BN": Reading("no official flags for the districts"),
    "BS": Reading("no official flags for any district, island or settlement"),
    "BT": Reading("no official flags for any dzongkhag"),
    "BW": Reading("no official flags for the 10 districts; cities and towns have flags",
                  ("BW-FR", "BW-GA", "BW-JW", "BW-LO", "BW-SP", "BW-ST")),
    "BZ": Reading("no official flags for any district"),
    "CF": Reading("no official flags for any prefecture"),
    "CG": Reading("only department CG-16 has an official flag", ("CG-16",)),
    "CI": Reading("only Abidjan has a subdivision flag", ("CI-AB",)),
    "CM": Reading("no official flags for any region"),
    "CN": Reading("mainland provinces, regions and municipalities have no official flags"),
    "CY": Reading("no district has a flag; the national flag is used"),
    "DJ": Reading("the regions have no official flags; the capital city does", ("DJ-DJ",)),
    "DM": Reading("no parish has an official flag; only the national flag is recognised"),
    "ER": Reading("no official flags; each zoba is administered under the national flag"),
    "FJ": Reading("the provinces and divisions have no official flags"),
    "GD": Reading("no official flags for the parishes or dependencies"),
    "GM": Reading("only Banjul has an official flag", ("GM-B",)),
    "GN": Reading("no prefecture or region has an official flag"),
    "GQ": Reading("no official or semi-official subdivision flags"),
    "GW": Reading("no region has an official flag; the autonomous sector Bissau does", ("GW-BS",)),
    "HT": Reading("no department has an official flag"),
    "IL": Reading("only IL-JM and IL-TA have official flags", ("IL-JM", "IL-TA")),
    "IN": Reading("no state or union territory has an official flag"),
    "IR": Reading("no province has an official flag"),
    "IS": Reading("the 8 regions have no official flags"),
    "JM": Reading("no parish has an official flag"),
    "JO": Reading("none of the 12 governorates has an official flag"),
    "KH": Reading("no province or municipality has an official flag"),
    "KI": Reading("no island group has an official flag"),
    "KN": Reading("the parishes have no official flags; only Nevis does", ("KN-N",)),
    "KP": Reading("no province or special city has an official flag"),
    "LA": Reading("no province or prefecture has an official flag"),
    "LB": Reading("no governorate has an official flag"),
    "LC": Reading("no district or quarter has an official flag"),
    "LS": Reading("the districts have no official flags"),
    "LU": Reading("the cantons have no official flags, except Wiltz", ("LU-WI",)),
    "LY": Reading("no governorate or district has an official flag"),
    "MA": Reading("only Marrakech-Safi (MA-07) has an official flag", ("MA-07",)),
    "MC": Reading("no ward has an official flag"),
    "MG": Reading("no region has an official flag"),
    "MV": Reading("only the capital, Malé, has a flag", ("MV-MLE",)),
    "MW": Reading("neither the regions nor the districts have official flags"),
    "MZ": Reading("only Maputo City has a flag", ("MZ-MPM",)),
    "NA": Reading("no region has an official flag"),
    "NE": Reading("no subdivision has an official flag"),
    "NP": Reading("no province has an official flag"),
    "NR": Reading("the 14 districts have no official flags"),
    "OM": Reading("no governorate has a flag; the national flag is used"),
    "PA": Reading("every province has an official flag except PA-8, Panamá", ()),
    "PH": Reading("of the regions only PH-14 and PH-15 have official flags; the note predates the "
                  "Negros Island Region", ("PH-14", "PH-15", "PH-18")),
    "PK": Reading("every subdivision but Islamabad has an official flag", ()),
    "PS": Reading("no governorate has an officially adopted flag"),
    "QA": Reading("none of the 8 municipalities has an official flag"),
    "RW": Reading("the provinces have no official flags"),
    "SA": Reading("no official regional flags, only proposed or unofficial ones"),
    "SC": Reading("the 26 districts have no official flags"),
    "SG": Reading("no district has an official flag"),
    "SL": Reading("no official flags for the provinces or districts"),
    "SN": Reading("no region has an official flag"),
    "SR": Reading("no district has an official flag; no law or decree grants one"),
    "SY": Reading("no governorate has an official flag"),
    "SZ": Reading("none of the 4 regions has an official flag"),
    "TD": Reading("no region has an official flag"),
    "TG": Reading("no official regional flags"),
    "TJ": Reading("no region has an official flag"),
    "TL": Reading("no municipality has an official flag"),
    "TM": Reading("no province has an official flag"),
    "TN": Reading("no region or governorate has an official flag"),
    "TR": Reading("by law every province uses the national flag"),
    "TT": Reading("no official regional flags"),
    "TV": Reading("the islands have no official flags"),
    "TZ": Reading("no region has an official flag"),
    "UG": Reading("no region or district has an official flag"),
    "UM": Reading("no official regional flags; the United States flag is used"),
    "UZ": Reading("only UZ-QR and UZ-TK have regional flags", ("UZ-QR", "UZ-TK")),
    "VC": Reading("none of the 6 parishes has an official flag"),
    "YE": Reading("the governorates and the capital district have no official flags"),
    "ZW": Reading("the 10 provinces have no official flags"),
}
# Notes that name the only units WITHOUT a flag: rows for exactly these, and nothing else.
ISO3166_FLAGS_ONLY_THESE = {"BA": ("BA-BIH",), "PA": ("PA-8",), "PK": ("PK-IS",)}


@dataclass(frozen=True)
class Overturned:
    """A seed ruling dropped on evidence about the unit itself: when, where, and why."""

    date: str      # the day the ruling was dropped
    why: str       # the evidence that dropped it, in a sentence or two


# **The seed must not re-add a ruling that was dropped on evidence** (ruled 2026-09-27 by Jens
# Nordmark (@nordmarj)). A reading above is a sentence about a whole country; each code below is a
# unit where evidence about *that unit* showed a flag in use, and its row was removed from
# `no_image.tsv`. The country notes stay as they were read - they are still right about the other
# units - so the exception is per code, and `rows_from_readings` skips it. Without this table the
# next `--seed-no-image --apply` would quietly write every dropped ruling back, because `merge`
# adds any (code, role) the table lacks and a dropped ruling is exactly that.
# The rows: assets/notes/no_image_overturned.tsv.
OVERTURNED: dict[str, Overturned] = {code: Overturned(*row) for code, row
                                     in _judgements.loaded()['noimage.OVERTURNED'].items()}


def table_path(notes_file: Path | None) -> Path | None:
    return Path(notes_file).parent / NO_IMAGE_FILE if notes_file else None


def load(path: Path | None) -> dict[tuple[str, str], str]:
    """``(code, role) -> reason``. An absent file rules nothing; a malformed row is refused."""
    if path is None or not Path(path).exists():
        return {}
    out: dict[tuple[str, str], str] = {}
    problems = []
    with open(path, encoding="utf-8-sig", newline="") as fh:
        for number, row in enumerate(csv.DictReader(fh, delimiter="\t"), start=2):
            code, role = (row.get("code") or "").strip(), (row.get("role") or "").strip()
            if role not in ROLES:
                problems.append(f"line {number}: role must be one of {ROLES}, not {role!r}")
            elif not (row.get("reason") or "").strip():
                problems.append(f"line {number}: {code} {role} has no reason")
            elif "http" not in (row.get("source") or ""):
                problems.append(f"line {number}: {code} {role} has no source URL")
            elif (code, role) in out:
                problems.append(f"line {number}: {code} {role} is ruled twice")
            else:
                out[(code, role)] = row["reason"].strip()
    if problems:
        raise NoImageProblem(f"{path}: " + "; ".join(problems))
    return out


def rows_from_readings(units: dict[str, list[tuple[str, str]]], has_flag, today: str,
                       overturned=None):
    """Rows the readings support, and the conflicts they raise.

    ``units`` maps an alpha-2 to its ``(our code, ISO 3166-2 code or "")`` pairs; ``has_flag(code)``
    says whether any asset layer holds a flag for it. Returns ``(rows, conflicts)``. A code in
    ``overturned`` (:data:`OVERTURNED` by default) gets no row: its ruling was dropped on evidence.
    """
    rows, conflicts = [], []
    overturned = OVERTURNED if overturned is None else overturned
    for alpha2, reading in sorted(ISO3166_FLAGS_READINGS.items()):
        only = ISO3166_FLAGS_ONLY_THESE.get(alpha2)
        excluded = set(reading.except_codes)
        for code, iso in units.get(alpha2, []):
            if only is not None:
                if iso not in only:
                    continue
            elif excluded and (not iso or iso in excluded):
                continue
            if code in overturned:
                continue
            if has_flag(code):
                conflicts.append((code, iso, reading.says))
                continue
            rows.append({"code": code, "role": "flag",
                         "reason": f"no flag of its own: the iso3166-flags notes for {alpha2} say "
                                   f"\"{reading.says}\"",
                         "source": ISO3166_FLAGS_NOTES,
                         "#note": f"read {today} from the iso3166-flags notes; one compiler's "
                                  f"reading, not an authority" + (f"; joined on `{iso}`" if iso and iso != code else "")})
    return rows, conflicts


def drop(path: Path, keys, note_contains: str) -> list[dict]:
    """Remove rows for these ``(code, role)`` pairs **only where `#note` says so**, and return them.

    The one reversal this file allows, for `geo-deck --unreject`. A ruling a person typed for a
    reason of their own is not a command's to delete, and nothing in a row says who wrote it
    except the note - so the note is the test: only a row whose `#note` contains
    ``note_contains`` (the phrase `--reject` writes into its own rows) goes.
    """
    if not Path(path).exists():
        return []
    with open(path, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))
    wanted = set(keys)
    gone = [r for r in rows
            if (r.get("code"), r.get("role")) in wanted and note_contains in (r.get("#note") or "")]
    if not gone:
        return []
    kept = [r for r in rows if r not in gone]
    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(kept)
    return gone


def _existing(path: Path) -> list[dict]:
    if not Path(path).exists():
        return []
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def new_rows(path: Path, rows: list[dict]) -> list[dict]:
    """The rows :func:`merge` would add - those for (code, role) pairs the table lacks. Reads only."""
    known = {(r["code"], r["role"]) for r in _existing(path)}
    return [r for r in rows if (r["code"], r["role"]) not in known]


def merge(path: Path, rows: list[dict]) -> int:
    """Add rows for (code, role) pairs the table lacks; never rewrite one. Returns rows added."""
    existing = _existing(path)
    added = new_rows(path, rows)
    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(existing + added)
    return len(added)
