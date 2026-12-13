"""Which English names conventionally carry their unit type, as a list to rule on.

The naming policy (settled 2026-09-07) keeps the unit type where English convention carries
it - `placeEng` is `Kagoshima Prefecture`, not `Kagoshima` - but no code applies it, because
applying it is a naming decision per row and those live in the master file. This builds the
candidate list a person rules on. **It never writes.**

The proxy is Natural Earth's own columns: a row where ``name_en`` is exactly ``name`` plus
``type_en`` is a row where that dataset's English editors thought the type belonged in the
name. It is a good proxy and not a proof, which is why the output is a list and not a fill.

Two things make the list smaller and more awkward than it first looks, and both are the
point of generating it rather than trusting a count:

- **Most of our units are not keyed the way Natural Earth is.** The candidates live on ISO
  3166-2 codes; our level-1 set is mostly GADM's `GID_1`. So the join runs through
  :mod:`src.crosswalk`, and only its bidirectional matches - a tier mismatch would hand a
  prefecture's name to a province. 42 candidates are unreachable, **28 of them Guinea's**,
  which is all but one of that country.
- **Some candidates contradict a decision already made.** `types.tsv` records that Saint
  Lucia's quarters are *districts* in its own census and that `quarter` is the FIPS and ISO
  term; Natural Earth would have us write `Anse-la-Raye Quarter`. Those are flagged rather
  than dropped, because the earlier decision is about the *type vocabulary* and this one is
  about the *name*, and they can legitimately differ.
"""

from __future__ import annotations

import collections
import csv
import io
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from . import safewrite

REPORT_FILE = "name_types.json"
TABLE_FILE = "name_types.tsv"

# Why a candidate needs a second look before the name is written.
TYPES_DISAGREES = "types.tsv calls this type something else"
ALREADY_TYPED = "the current name already ends with the type"
HAND_ENTERED = "placeEng is already set by hand; writing would overwrite it"
QUALIFIED = "the current answer carries a qualifier, which the type may replace"

COLUMNS = ("code", "country", "current", "proposed", "type_word", "category",
           "reached_by", "flags", "note")


@dataclass(frozen=True)
class Candidate:
    code: str
    country: str
    current: str
    proposed: str
    type_word: str
    category: str
    reached_by: str          # "direct" or "crosswalk"
    flags: tuple[str, ...] = ()

    @property
    def clean(self) -> bool:
        return not self.flags


def candidates_from(admin1_ne) -> dict[str, tuple[str, str, str, str]]:
    """``ISO 3166-2 -> (local name, English name, type word, country)``.

    The rows where Natural Earth's own English column is the local name plus the type. Keyed on
    the *corrected* code, because the crosswalk's join keys are corrected: keying on the raw one
    would look Kerman up under Chaharmahal's row (Natural Earth numbers Iran's provinces in an
    older scheme, valid codes on the wrong ground).
    """
    from .crosswalk import corrected_code

    out: dict[str, tuple[str, str, str, str]] = {}
    for _, row in admin1_ne.iterrows():
        name = str(row.get("name") or "").strip()
        english = str(row.get("name_en") or "").strip()
        type_word = str(row.get("type_en") or "").strip()
        code = corrected_code(row.get("iso_3166_2"), row.get("name_en")) or ""
        if not (code and name and english and type_word):
            continue
        if english.lower() == f"{name} {type_word}".lower():
            out[code] = (name, english, type_word, str(row.get("adm0_a3") or ""))
    return out


def flags_for(current: str, proposed: str, type_word: str, category: str,
              types, hand_entered: bool) -> tuple[str, ...]:
    """Everything about this row that a person should see before ruling on it."""
    found: list[str] = []
    term = types.get(category) if types else None
    if term and term.english and term.english.lower() != type_word.lower():
        found.append(f"{TYPES_DISAGREES}: {term.english}")
    if current.lower().endswith(type_word.lower()):
        found.append(ALREADY_TYPED)
    if hand_entered:
        found.append(HAND_ENTERED)
    if current.rstrip().endswith(")"):
        found.append(QUALIFIED)
    return tuple(found)


def summary(rows) -> dict:
    return {
        "candidates": len(rows),
        "clean": sum(1 for r in rows if r.clean),
        "flagged": sum(1 for r in rows if not r.clean),
        "by_country": dict(collections.Counter(r.country for r in rows).most_common()),
        "by_type": dict(collections.Counter(r.type_word for r in rows).most_common()),
        "reached_by": dict(collections.Counter(r.reached_by for r in rows).most_common()),
    }


def write_report(rows, unreachable, reports_dir) -> tuple[Path, Path]:
    """A JSON report and a TSV to open in a spreadsheet, which is how this gets ruled on."""
    directory = Path(reports_dir)
    directory.mkdir(parents=True, exist_ok=True)

    payload = {
        "summary": summary(rows),
        "unreachable": dict(collections.Counter(unreachable).most_common()),
        "rows": [asdict(r) for r in rows],
    }
    json_path = directory / REPORT_FILE
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
                         encoding="utf-8")

    tsv_path = directory / TABLE_FILE
    with safewrite.text_file(tsv_path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(COLUMNS)
        for row in sorted(rows, key=lambda r: (r.country, r.code)):
            writer.writerow([
                row.code, row.country, row.current, row.proposed, row.type_word,
                row.category, row.reached_by, "; ".join(row.flags), "",
            ])
    return json_path, tsv_path
