"""The master file of hand-entered note text.

Most note fields are derived from boundary data: the name, the region type, the parent
country, the attribution trail. This module owns everything that is *not* - capitals,
main cities, IPA, the local-language name where no dataset carries one, the per-image
descriptions, and free notes - plus overrides for the derived fields when the dataset is
wrong.

It is a **master file of hand-entered data, not a snapshot of the deck.** Storing derived
values here would let them drift silently from the datasets they came from, and the full
snapshot already exists on the output side as ``manifest.json``. Only what a person typed
lives here, which is also what makes it belong in ``assets/``: like the flag originals, it
cannot be regenerated from anything, so losing it costs the work rather than the time.

The file is **sparse**. A row exists only for a code someone has actually filled in;
everything else falls through to the derived value. That is what lets it cover level 2
later without carrying 35,701 blank rows.

One precedence rule, applied per cell: **a non-empty cell wins, otherwise the derived
value stands.** An empty cell is not an instruction to blank a field - it is the absence
of an opinion.

Tab-separated because the bulk of the work is data entry across thousands of rows, which
is a spreadsheet job. Written with a BOM so Excel reads the native scripts correctly, and
read back with or without one.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from . import attribution, unitcodes
from .codes import CodeProblem, parse_one
from .notes import FIELD_NAMES, FULL_SUFFIX
from . import safewrite

CODE_COLUMN = "code"

# Columns a person may not set, because the tool computes them on every run. Deriving the
# editable set by subtraction rather than listing it means the two can never drift: a
# field added to FIELD_NAMES becomes editable unless it is named here.
#
# **`category` is not in this list** (ruled 2026-09-18 by Jens Nordmark (@nordmarj)): the
# boundary datasets are sources, not the authority, so what a unit *is* is a value weighed and
# written down like `placeEng`, with its sources in `#why` - not a dataset's word patched
# afterwards. `types.tsv` is the fallback for a unit nobody has adjudicated (`unit_types.tsv` is
# retired), and `unittypes.english` takes the typed cell first, so the card,
# its `type::` tag and a level-1 `status` all read the one term.
GENERATED_FIELDS = frozenset(
    {"map", "admin", "source"}
    | {f"flag{i}" for i in range(1, 6)}
    | {"emblem1", "emblem2"}
    # The unmasked twins follow from a file being rendered, exactly as the image fields
    # they sit beside do, so the master file may not set one either.
    | {f"flag{i}{FULL_SUFFIX}" for i in range(1, 6)}
    | {f"emblem{i}{FULL_SUFFIX}" for i in (1, 2)}
    # The ISO 3166 codes are the card's code, or a lookup from it - a copy here could drift
    # from the code, so they are composed at build time like a caption's level (src/unitcodes.py).
    | set(unitcodes.GENERATED)
    # The capital's dot on the map (src/capitaldot.py) follows from the rendered map and the decided
    # point in capital_points.tsv, so it is computed on every build like `map` and never typed.
    | {"capitalDot"}
    # The recordings (src/audio.py) follow from `assets/notes/audio.tsv` and a fetched file, as a picture
    # field follows from a file, so the master file may not set them either.
    | {"placeAudio", "capitalAudio", "placeEngAudio", "capitalEngAudio", "currencyAudio"}
    # The click card's question map (src/questionmaps.py) follows from the rendered maps, as `map` does.
    | {"questionMap"}
    # The OpenStreetMap credit (src/citations.py) follows from the card's sources, as `source` does.
    | {"mapCredit"}
    # The capital card's caption (`notes.caption_capitals`) follows from the whole deck's capitals, as a qualifier does.
    | {"descCapital"}
    # The join keys and the area follow from the entity register and the drawn geometry, as `map` does.
    | {"wifKey", "regionCode", "area"}
    # The other places of a shared calling code follow from every note's `callingCode` (src/unitcodes.py), as
    # `descCapital` follows from the whole deck's capitals (ruled 2026-12-06).
    | {unitcodes.CALLING_SHARED}
    # What a currency is named after follows from `assets/notes/currency_origin.tsv`, one row per ISO 4217 code, as
    # `currencyAudio` follows from the currency recordings' table (src/currency_origin.py; ruled 2026-12-17).
    | {"currencyOrigin"}
)

EDITABLE_FIELDS = tuple(f for f in FIELD_NAMES if f not in GENERATED_FIELDS)

# A column whose name starts with this is carried for the human and ignored by the
# loader. The seed file uses one to show each code's current name, so a person editing a
# row can see which place it is without keeping the manifest open beside it.
IGNORED_PREFIX = "#"

COLUMNS = (CODE_COLUMN,) + EDITABLE_FIELDS

# A cell holding this means "there is nothing to put here", as opposed to "nobody has
# looked yet". The note sees it as empty either way; the difference is only visible to
# the coverage report, and it is the whole difference between *done* and *not started*.
# Without it an empty capitalEng for a Spanish province could mean not imported, not
# carried by the source, or genuinely capital-less, and nothing would distinguish them.
SENTINEL = "-"

# Columns the loader ignores but a person and the reports use. The note never sees them,
# so a flag can be raised without touching a card, and they survive every re-seed like any
# other cell.
#
# `#review` is where a fact-check records doubt about a row. `#why` is where the *reason*
# for each value lives, per field, in the format :mod:`src.attribution` documents - the
# column that makes a researched value checkable without redoing the research.
REVIEW_COLUMN = IGNORED_PREFIX + "review"
WHY_COLUMN = IGNORED_PREFIX + "why"
EXTRA_COLUMNS = (REVIEW_COLUMN, WHY_COLUMN)

#: What `#why` may attribute: the cells a person can actually set, plus the whole row.
ATTRIBUTABLE = frozenset(EDITABLE_FIELDS)

# Field groups, the unit the status file declares against. Working through this data
# happens a country and a kind at a time - "Sweden's capitals are done" - never one field
# of one region at a time.
FIELD_GROUPS: dict[str, tuple[str, ...]] = {
    "names": ("placeEng", "placeOri"),
    "capital": ("capitalEng", "capitalOri"),
    "ipa": ("placeIPA", "capitalIPA"),
    "descriptions": ("descFlag1", "descFlag2", "descFlag3", "descFlag4", "descFlag5",
                     "descEmblem1", "descEmblem2"),
    # Why each picture looks as it does (ruled 2026-12-01): one reading of a picture's sources writes its meaning, so
    # the seven slots are one group, apart from the captions, which share no source with them.
    "meanings": ("flagMeaning1", "flagMeaning2", "flagMeaning3", "flagMeaning4", "flagMeaning5",
                 "emblemMeaning1", "emblemMeaning2"),
    # `otherLanguages` (2026-09-26) sits with `language`: one reading of a region's languages
    # settles both, so a country's languages are done when both are.
    "language": ("language", "otherLanguages"),
    # Its own group, and before `status` because a level-1 status
    # is composed from it: a country's categories are settled first and its statuses follow.
    "category": ("category",),
    "status": ("status",),
    # The three values a registry assigns to the unit itself: read together, from the same three
    # registries' own pages. A group of their own rather than a place in an
    # existing one, because they share no source with any other field - and because joining a
    # group reopens every country declared `checked` in it, as `otherLanguages` reopened 14 under
    # `language`. A new group is `todo` everywhere, so `status.toml` needs no line for it.
    "facts": tuple(unitcodes.READ),
    # The capital's real coordinate (2026-10-19): a group of its own, for the reason `facts` has one -
    # joining `capital` would reopen every country declared `checked` there, and the point shares no
    # source with the capital's name: it is R1's combination of four sources (src/capitalcoord.py).
    "coordinates": ("capitalCoord",),
    "free": ("note", "mem"),
}

GROUP_OF = {f: g for g, fields in FIELD_GROUPS.items() for f in fields}

# What a country's group can be declared as. `todo` is the default and never written.
STATUSES = ("todo", "imported", "checked", "n-a")


class NoteDataError(ValueError):
    """The master file could not be read. Carries every problem, not just the first."""

    def __init__(self, problems: list[CodeProblem]) -> None:
        self.problems = problems
        super().__init__(f"{len(problems)} problem(s) in the note data file")


@dataclass(frozen=True)
class NoteData:
    """Hand-entered text, by region code.

    ``rows`` holds only values a note should actually use, so a sentinel never reaches a
    card. Cells marked with the sentinel are recorded separately in ``blanks``, which is
    what lets the coverage report tell a decided blank from an untouched one.
    """

    rows: dict[str, dict[str, str]]
    blanks: dict[str, frozenset[str]] = field(default_factory=dict)
    path: Path | None = None
    reasons: dict[str, dict[str, str]] = field(default_factory=dict)

    def for_code(self, code: str) -> dict[str, str]:
        return self.rows.get(code, {})

    def why(self, code: str, field_name: str | None = None) -> str | dict[str, str]:
        """The recorded reason for one cell, or every reason on the row.

        An explanation naming the whole row stands in for a field with none of its own,
        because "this region is disputed and every name on it is contested" is an
        explanation of each cell whether or not it repeats itself per field.
        """
        row = self.reasons.get(code, {})
        if field_name is None:
            return dict(row)
        return row.get(field_name) or row.get(attribution.ROW, "")

    def decided(self, code: str, field_name: str) -> bool:
        """True when someone has settled this cell, by filling it or marking it blank."""
        if self.rows.get(code, {}).get(field_name):
            return True
        return field_name in self.blanks.get(code, frozenset())

    def __len__(self) -> int:  # pragma: no cover - trivial
        return len(self.rows)


EMPTY = NoteData(rows={})


def load(path: Path | None, alpha2_to_alpha3: dict[str, str] | None = None) -> NoteData:
    """Read the master file, reporting every problem at once.

    Absent file is not an error: the deck is simply all-derived, which is the state the
    project starts in.
    """
    if path is None:
        return EMPTY
    path = Path(path)
    if not path.exists():
        return EMPTY

    problems: list[CodeProblem] = []
    rows: dict[str, dict[str, str]] = {}
    blanks: dict[str, frozenset[str]] = {}
    reasons: dict[str, dict[str, str]] = {}
    seen_at: dict[str, int] = {}

    with io.open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh, delimiter="\t")
        try:
            header = next(reader)
        except StopIteration:
            return NoteData(rows={}, path=path)
        header = [h.strip() for h in header]

        if CODE_COLUMN not in header:
            raise NoteDataError(
                [CodeProblem(raw=str(path), reason=f"no {CODE_COLUMN!r} column in the header")]
            )
        unknown = [
            h for h in header
            if h and not h.startswith(IGNORED_PREFIX) and h != CODE_COLUMN
            and h not in EDITABLE_FIELDS
        ]
        for name in unknown:
            reason = (
                f"column {name!r} is computed by the tool and may not be set here"
                if name in GENERATED_FIELDS
                else f"column {name!r} is not a note field"
            )
            problems.append(CodeProblem(raw=str(path), reason=reason))

        code_at = header.index(CODE_COLUMN)
        why_at = header.index(WHY_COLUMN) if WHY_COLUMN in header else None
        for lineno, cells in enumerate(reader, start=2):
            if not any(cell.strip() for cell in cells):
                continue
            if len(cells) <= code_at:
                problems.append(CodeProblem(raw=f"line {lineno}", reason="row has no code cell"))
                continue
            code = cells[code_at].strip()
            if not code or code.startswith(IGNORED_PREFIX):
                continue
            try:
                parsed = parse_one(code, alpha2_to_alpha3)
            except ValueError as exc:
                problems.append(CodeProblem(raw=code, reason=f"line {lineno}: {exc}"))
                continue
            if parsed.value in seen_at:
                problems.append(CodeProblem(
                    raw=code,
                    reason=f"line {lineno}: already given on line {seen_at[parsed.value]}",
                ))
                continue
            seen_at[parsed.value] = lineno

            values: dict[str, str] = {}
            marked: set[str] = set()
            for i, name in enumerate(header):
                if name in (CODE_COLUMN, "") or name.startswith(IGNORED_PREFIX):
                    continue
                if name not in EDITABLE_FIELDS or i >= len(cells):
                    continue
                cell = cells[i].strip()
                if not cell:
                    continue
                if "\n" in cell or "\r" in cell:
                    problems.append(CodeProblem(
                        raw=code,
                        reason=f"line {lineno}: {name} spans several lines; keep a value on one line",
                    ))
                    continue
                if cell == SENTINEL:
                    marked.add(name)
                    continue
                values[name] = cell
            # The `otherLanguages` shape (ruled 2026-09-26), refused here so the build never reads one.
            from .language import OTHER_LANGUAGES, other_languages_problems

            for problem in other_languages_problems(values.get(OTHER_LANGUAGES, ""), values.get("language", "")):
                problems.append(CodeProblem(raw=code, reason=f"line {lineno}: {OTHER_LANGUAGES}: {problem}"))
            # A row whose editable cells are all empty carries no opinion. Dropping it
            # keeps `len()` an honest count of what has actually been curated. A row of
            # nothing but sentinels *is* an opinion, so it is kept - with no values.
            if values or marked:
                rows[parsed.value] = values
            if marked:
                blanks[parsed.value] = frozenset(marked)

            # Parsed here rather than on demand so a malformed cell is reported alongside
            # every other problem in the file, before anything renders - the same contract
            # the rest of this loader keeps. An attribution nobody can parse is an
            # attribution nobody will read.
            if why_at is not None and why_at < len(cells) and cells[why_at].strip():
                try:
                    parsed_why = attribution.parse(cells[why_at].strip(), ATTRIBUTABLE)
                except attribution.AttributionError as exc:
                    for problem in exc.problems:
                        problems.append(CodeProblem(
                            raw=code, reason=f"line {lineno}: {WHY_COLUMN}: {problem}"))
                else:
                    if parsed_why:
                        reasons[parsed.value] = parsed_why

    if problems:
        raise NoteDataError(problems)
    return NoteData(rows=rows, blanks=blanks, path=path, reasons=reasons)


def apply(fields: dict[str, str], entry: dict[str, str]) -> dict[str, str]:
    """Overlay one code's hand-entered values onto its derived fields.

    A non-empty value wins; an absent or empty one leaves the derived value alone.
    Returns a new mapping rather than mutating, so a caller cannot half-apply a row.
    """
    if not entry:
        return fields
    merged = dict(fields)
    for name, value in entry.items():
        if name in EDITABLE_FIELDS and value:
            merged[name] = value
    return merged


def write_seed(path: Path, codes_and_names: list[tuple[str, str]]) -> tuple[int, int]:
    """Add a blank row for every code the file does not already have. Returns (kept, added).

    **Additive, never destructive.** Existing rows are copied through untouched - not
    re-derived, not reordered, not even re-quoted - so re-seeding after new codes appear
    cannot cost a single hand-typed cell. This matters more as the file fills: the import
    already refuses to overwrite a non-empty cell, so a re-import is safe, and rewriting
    the file from scratch here would be the one operation that could destroy work.

    A code that has *left* the coverage set keeps its row. Somebody may have curated it,
    and silently dropping that is exactly the loss this guards against; a stale row costs
    nothing but a line.

    The derived name goes in an ignored ``#name`` column purely so a row is identifiable
    while editing. It is deliberately *not* seeded into ``placeEng``: that would pin
    today's derived value as though a person had decided it, and a measured 247 of the
    comparable units hold a name in the wrong language.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    header = [CODE_COLUMN, IGNORED_PREFIX + "name"] + list(EDITABLE_FIELDS) + list(EXTRA_COLUMNS)
    existing_rows: list[list[str]] = []
    have: set[str] = set()
    if path.exists():
        old_header, old_rows = read_table(path)
        if old_header:
            header = old_header
            code_at = old_header.index(CODE_COLUMN) if CODE_COLUMN in old_header else 0
            for cells in old_rows:
                if len(cells) > code_at and cells[code_at].strip():
                    have.add(cells[code_at].strip())
                existing_rows.append(cells)
            # A column can arrive after the file exists - `status` did. Appending it here
            # is the only way a new editable field ever gets one, since the rest of this
            # function copies the old header through untouched. Appended, never inserted,
            # so no existing cell changes column and no hand-typed value moves.
            for missing in [c for c in list(EDITABLE_FIELDS) + list(EXTRA_COLUMNS)
                            if c not in header]:
                header.append(missing)

    width = len(header)
    name_at = header.index(IGNORED_PREFIX + "name") if IGNORED_PREFIX + "name" in header else None
    added = 0
    for code, name in codes_and_names:
        if code in have:
            continue
        row = [""] * width
        row[header.index(CODE_COLUMN)] = code
        if name_at is not None:
            row[name_at] = name
        existing_rows.append(row)
        added += 1

    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(existing_rows)
    return len(have), added


# --- the registry: what is complete, and what only looks complete ---------------------


def read_table(path: Path) -> tuple[list[str], list[list[str]]]:
    """Every row of the file, blanks included, exactly as written.

    :func:`load` is deliberately sparse - it drops rows that say nothing - which makes it
    the wrong lens for coverage: the rows it discards are precisely the work not yet done.
    This is the raw view the report counts against.
    """
    with io.open(path, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh, delimiter="\t"))
    if not rows:
        return [], []
    return [h.strip() for h in rows[0]], rows[1:]


@lru_cache(maxsize=1)
def _alpha2_to_alpha3() -> dict[str, str]:
    """ISO 3166-1 alpha-2 -> alpha-3, from the register rather than a hand-kept table."""
    import pycountry

    return {c.alpha_2: c.alpha_3 for c in pycountry.countries}


def country_of(code: str) -> str:
    """The ISO3 a code belongs to. Level 0 codes are their own country.

    A GADM-keyed code carries the alpha-3 already (`MLT.1_1` -> `MLT`), but an
    ISO-3166-2-keyed one carries the **alpha-2** (`MT-01` -> `MT`), so the prefix alone is
    not an identity. Returning the prefix would give Malta two entries in the completeness
    registry, `[MLT]` from its country card and `[MT]` from its 67 local councils, and 28
    countries would be in that state: the denominator of every "countries done" figure would
    read 291 against 263 real countries, and a country could be declared `checked` under one
    key while `todo` under the other - which is exactly the question the registry exists to
    answer.

    It would break `geosiwk` the same way and more quietly: that importer looks a region's
    *country* up in a map keyed on level-0 codes, so for those 28 the lookup would miss and
    a legitimate parent go unrecognised.

    A prefix the register does not know is returned unchanged, because there is nothing
    better to return - and `tests/test_coverage_registry.py` asserts every key the registry
    writes is three characters, so a new one surfaces as a failure rather than as a second
    silent duplicate.
    """
    if "." in code:
        return code.split(".")[0]
    if "-" in code:
        prefix = code.split("-")[0]
        return _alpha2_to_alpha3().get(prefix, prefix)
    return code


def load_status(path: Path | None) -> dict[str, dict[str, str]]:
    """Declared status per country per field group. Absent file means everything is todo."""
    if path is None or not Path(path).exists():
        return {}
    import tomllib

    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    out: dict[str, dict[str, str]] = {}
    for country, groups in data.items():
        if not isinstance(groups, dict):
            continue
        out[str(country)] = {str(g): str(v) for g, v in groups.items()}
    return out


@dataclass(frozen=True)
class GroupCoverage:
    country: str
    group: str
    cells: int          # rows x fields in the group
    decided: int        # filled, or explicitly marked blank
    filled: int         # filled only
    declared: str       # what the status file claims

    @property
    def complete(self) -> bool:
        return self.cells > 0 and self.decided == self.cells

    @property
    def contradicted(self) -> bool:
        """Declared finished while cells are still undecided.

        The point of the whole registry. A declaration nothing can contradict is a
        comment, not a record.
        """
        return self.declared in ("checked", "n-a") and not self.complete


def coverage(notes_path: Path, status_path: Path | None = None) -> list[GroupCoverage]:
    """Cross the file's actual fill against what the status file declares.

    Pure text analysis: it never parses a code or touches boundary data, so `--coverage`
    works on a machine with no datasets downloaded. Code validity is `load`'s job, and it
    is checked on every real run.
    """
    header, raw_rows = read_table(Path(notes_path))
    if not header:
        return []
    status = load_status(status_path)

    code_at = header.index(CODE_COLUMN)
    index_of = {name: i for i, name in enumerate(header) if name in EDITABLE_FIELDS}

    tally: dict[tuple[str, str], list[int]] = {}
    for cells in raw_rows:
        if len(cells) <= code_at:
            continue
        code = cells[code_at].strip()
        if not code or code.startswith(IGNORED_PREFIX):
            continue
        country = country_of(code)
        for group, fields in FIELD_GROUPS.items():
            slot = tally.setdefault((country, group), [0, 0, 0])
            for name in fields:
                slot[0] += 1
                i = index_of.get(name)
                cell = cells[i].strip() if i is not None and i < len(cells) else ""
                if cell == SENTINEL:
                    slot[1] += 1
                elif cell:
                    slot[1] += 1
                    slot[2] += 1

    out = []
    for (country, group), (cells_n, decided_n, filled_n) in sorted(tally.items()):
        out.append(GroupCoverage(
            country=country,
            group=group,
            cells=cells_n,
            decided=decided_n,
            filled=filled_n,
            declared=status.get(country, {}).get(group, "todo"),
        ))
    return out


def status_problems(rows: list[GroupCoverage]) -> list[CodeProblem]:
    """Every declaration the data does not support."""
    problems = []
    for r in rows:
        if r.declared not in STATUSES:
            problems.append(CodeProblem(
                raw=f"{r.country}.{r.group}",
                reason=f"unknown status {r.declared!r}; expected one of {', '.join(STATUSES)}",
            ))
        elif r.contradicted:
            problems.append(CodeProblem(
                raw=f"{r.country}.{r.group}",
                reason=(f"declared {r.declared!r} but {r.cells - r.decided} of {r.cells} cells "
                        f"are still undecided; fill them or mark them {SENTINEL!r}"),
            ))
    return problems


# --- the English name of an entity type, and the noun a card uses to disambiguate ------

TYPES_COLUMNS = ("category", "english", "qualifier")


@dataclass(frozen=True)
class TypeTerm:
    """What an entity type is called, and what a colliding card answer appends."""

    english: str      # the established English term, singular: "urban prefecture"
    qualifier: str    # the short noun for parentheses: "prefecture"


def load_types(path: Path | None) -> dict[str, TypeTerm]:
    """``assets/notes/types.tsv``: ``category -> (english, qualifier)``.

    Two columns because they answer different questions, and conflating them makes one of
    them wrong. ``english`` is what the type *is* - Tokyo is a metropolis, Hokkaido is a
    circuit, and those are the established English terms rather than translations somebody
    invented. ``qualifier`` is what a learner needs to tell two answers apart, where the
    precise term is often the worse one: nobody needs ``Tokyo (metropolis)`` when the
    collision is with a prefecture.

    Hand-maintained, and the only place the wording lives. Deriving a qualifier means
    computing *whether* one is needed - which names collide - and then reading *what to
    say* from here. The first is mechanical and belongs in code; the second is a naming
    decision and belongs in data, exactly as ``regions.tsv`` holds the names themselves.

    A row whose ``english`` differs from its ``category`` is a claim that GADM's term is
    not the established one. Sixteen do, covering 58 units: Saint Lucia's *quarters* are
    districts in its own census, Poland's *voivodeship* is a calque that dictionaries
    mostly omit, and Colombia's *commissary* and *intendancy* name unit types the country
    abolished in 1991.
    """
    if path is None or not Path(path).exists():
        return {}
    header, rows = read_table(Path(path))
    missing = [c for c in TYPES_COLUMNS if c not in header]
    if missing:
        raise NoteDataError([CodeProblem(
            raw=str(path), reason=f"types file is missing column(s): {', '.join(missing)}"
        )])
    index = {name: header.index(name) for name in TYPES_COLUMNS}
    table: dict[str, TypeTerm] = {}
    problems: list[CodeProblem] = []
    for number, row in enumerate(rows, start=2):
        if not any(cell.strip() for cell in row):
            continue
        cells = list(row) + [""] * (len(header) - len(row))
        category = cells[index["category"]].strip().lower()
        english = cells[index["english"]].strip()
        qualifier = cells[index["qualifier"]].strip()
        if not category:
            continue
        if category in table:
            problems.append(CodeProblem(
                raw=category, reason=f"{path} line {number}: duplicate category"))
            continue
        if not english or not qualifier:
            problems.append(CodeProblem(
                raw=category,
                reason=f"{path} line {number}: both english and qualifier are required"))
            continue
        table[category] = TypeTerm(english=english, qualifier=qualifier)
    if problems:
        raise NoteDataError(problems)
    return table


# --- the same word in the country's own language ---------------------------------------

TYPE_WORDS_FILE = "type_words.tsv"
TYPE_WORDS_COLUMNS = ("country", "word", "#note")


def type_words_path(types_file: Path | None) -> Path | None:
    """The native type words, beside `types.tsv` - the file that owns the English ones."""
    return Path(types_file).parent / TYPE_WORDS_FILE if types_file else None


def load_type_words(path: Path | None) -> dict[str, tuple[str, ...]]:
    """``assets/notes/type_words.tsv``: ``alpha-3 -> the type words that country's files use``.

    `types.tsv` answers what a unit type is called **in English**, which is what a card needs.
    A Commons filename is written in the country's own language, and often in a case English
    does not have: the register writes `Jēkabpils novads` and Commons writes `Jēkabpils novada
    ģerbonis.svg`. Without `novada` known as a type word, five Latvian municipalities' own arms
    and flags read as their capital's and are refused (measured 2026-09-17).

    **Hand-maintained, like `types.tsv`, and for the same reason**: which word a country calls
    its units by, and which forms that word takes, is a fact about a language and not something
    to derive. A row is *(country, word)* with a `#note` saying where the word was seen, and
    `*` as the country means every country - used for nothing today, and there so that a word
    that really is language-wide does not have to be repeated per country.

    A word is compared folded, so diacritics and case do not have to be repeated either.
    """
    if path is None or not Path(path).exists():
        return {}
    header, rows = read_table(Path(path))
    missing = [c for c in TYPE_WORDS_COLUMNS if c not in header]
    if missing:
        raise NoteDataError([CodeProblem(
            raw=str(path), reason=f"type words file is missing column(s): {', '.join(missing)}"
        )])
    index = {name: header.index(name) for name in TYPE_WORDS_COLUMNS}
    table: dict[str, list[str]] = {}
    problems: list[CodeProblem] = []
    for number, row in enumerate(rows, start=2):
        if not any(cell.strip() for cell in row):
            continue
        cells = list(row) + [""] * (len(header) - len(row))
        country = cells[index["country"]].strip().upper()
        word = cells[index["word"]].strip()
        note = cells[index["#note"]].strip()
        if not country and not word:
            continue
        if country != "*" and not re.fullmatch(r"[A-Z]{3}", country):
            problems.append(CodeProblem(
                raw=country, reason=f"{path} line {number}: country must be an alpha-3 or '*'"))
        elif not word:
            problems.append(CodeProblem(
                raw=country, reason=f"{path} line {number}: no word"))
        elif not note:
            problems.append(CodeProblem(
                raw=f"{country} {word}",
                reason=f"{path} line {number}: a word needs a #note saying where it was seen"))
        elif word in table.get(country, ()):
            problems.append(CodeProblem(
                raw=f"{country} {word}", reason=f"{path} line {number}: listed twice"))
        else:
            table.setdefault(country, []).append(word)
    if problems:
        raise NoteDataError(problems)
    return {country: tuple(words) for country, words in table.items()}


def type_words_for(table, country: str) -> tuple[str, ...]:
    """The words for one country, plus the ones every country shares."""
    return tuple(table.get(country, ())) + tuple(table.get("*", ()))
