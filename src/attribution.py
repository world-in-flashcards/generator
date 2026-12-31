"""Why each cell of the master file says what it says.

`assets/notes/regions.tsv` records *what* a person decided. This is the column that records
**why**, per field, in prose - the source consulted, the reasoning, the doubt. It exists
because the file is about to be filled from web research, and a value whose basis nobody
wrote down is a value nobody can check later without doing the research again.

It is `#why`, so the note builder ignores it like `#name` and `#review`: an attribution is
for a person and for an audit, never for a card. Only the sources it cites reach the card, as
plain links in `source` (:mod:`src.citations`, ruled 2026-11-15 by Jens Nordmark (@nordmarj)).

## The format

One cell, one line, entries separated by ``;;``::

    placeEng: Kagoshima Prefecture per the naming policy, section 12 ;; capitalEng, capitalIPA: \
    corrected 2026-09-08, ours read Kingstone; https://en.wikipedia.org/wiki/Kingston

- An entry is **one or more field names**, comma-separated, then ``:``, then free text.
- Naming several fields is not a shorthand, it is the common case: one import wrote eight
  cells of a row for one reason, and repeating the sentence eight times would treble the
  size of the file for no added fact.
- ``*`` names the whole row, for something true of the region rather than of a cell.
- Field names come from the editable-field vocabulary, so a typo is caught when the file is
  read rather than silently attributing nothing. ``#why`` itself and the generated fields
  are not addressable - there is no hand-entered value there to explain.

``;;`` is the separator because a single ``;`` is ordinary prose and already appears in
this file's own review notes - *"typo; capitalOri already correct"*. A cell may hold any
character except a tab, a newline, or that pair.

## Retrieving it

:func:`parse` gives ``field -> text``; :func:`sources` pulls the bare URLs back out of one
text, which is the part a later check actually needs. Nothing else is imposed on the prose:
a rigid schema would be filled in by rote, and the sentence that matters here - *"ours and
Natural Earth disagree and ours is backed by its own capitalOri"* - has no fields.

Two conventions, both learned from defects this project has already paid for:

- **Write dates absolute.** "last year" in a file that lives for years is not information.
- **Write the URL bare**, not as prose describing it, so :func:`sources` can find it.
"""

from __future__ import annotations

import re

SEPARATOR = ";;"

#: An entry naming the whole row rather than one field.
ROW = "*"

#: A character a URL may end with: not whitespace, not one no URL holds raw (``"``, ``<``, ``>``, ``|``,
#: a backtick), and not the punctuation prose puts after a URL.
_LAST = r"[^\s\"<>|`.,;:!?'()]"
#: A bracket pair inside the URL, kept whole with any comma in it: `.../Sal_(island)`,
#: `...?pdffile=CDL-AD(2014)002-e`, `.../File:Flag_of_Honduras_(1949-2022,_2026-present).svg`.
_PAIR = r"\([^\s\"<>|`()]*\)"
#: An opening bracket the URL never closes, kept where the URL goes on after it: `.../a_(b`.
_OPEN = rf"\((?={_LAST})"
#: Punctuation inside the URL, kept only where more of the URL follows it: the comma of
#: `.../Aberdeen,_Hong_Kong`, the colon of `File:`, the semicolon of `...decreto:2026-08-04;183`, a
#: closing bracket with no opening one (`.../flags/cr).html`). Never the `;;` between entries.
_INNER = rf"(?:(?!{re.escape(SEPARATOR)})[.,;:!?')])+(?={_LAST}|{_PAIR}|{_OPEN})"

#: Bare URLs, which is what a later check needs back out of the prose. A URL ends at whitespace, at
#: ``;;``, at the ``|`` of a quoted template, and before what the prose put after it: a full stop,
#: comma, semicolon, colon or quote that ends a sentence or a clause, and a closing bracket that closes the
#: prose's own bracket
#: (`(see https://en.wikipedia.org/wiki/Aberdeen,_Hong_Kong).` gives `.../Aberdeen,_Hong_Kong`).
URL = re.compile(rf"https?://(?:{_PAIR}|{_LAST}|{_OPEN}|{_INNER})+")

_ENTRY = re.compile(r"^\s*([A-Za-z0-9_*]+(?:\s*,\s*[A-Za-z0-9_*]+)*)\s*:\s*(.*)$", re.S)


class AttributionError(ValueError):
    """A `#why` cell that cannot be parsed, carrying every problem in it."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("; ".join(problems))


def parse(cell: str, known: frozenset[str] | None = None) -> dict[str, str]:
    """``field -> explanation`` for one `#why` cell.

    ``known`` is the field vocabulary to validate against; omit it to accept any name,
    which is what a caller that only wants to read does. A field named twice in one cell is
    a problem rather than a silent overwrite - two reasons for one value means one of them
    is stale, and picking either is guessing.
    """
    out: dict[str, str] = {}
    problems: list[str] = []
    for chunk in str(cell or "").split(SEPARATOR):
        if not chunk.strip():
            continue
        match = _ENTRY.match(chunk)
        if not match:
            problems.append(f"no `field: text` in {chunk.strip()[:40]!r}")
            continue
        names, text = match.group(1), match.group(2).strip()
        if not text:
            problems.append(f"{names.strip()} has no explanation")
            continue
        for name in (n.strip() for n in names.split(",")):
            if known is not None and name != ROW and name not in known:
                problems.append(f"{name} is not a field that can be attributed")
                continue
            if name in out:
                problems.append(f"{name} is attributed twice")
                continue
            out[name] = text
    if problems:
        raise AttributionError(problems)
    return out


def format(entries) -> str:
    """The inverse of :func:`parse`, grouping fields that share an explanation.

    Grouping is what keeps the column readable and the file small; it also means a
    round trip through ``parse`` and back is stable, which the tests rely on.
    """
    grouped: dict[str, list[str]] = {}
    for name, text in entries.items():
        grouped.setdefault(str(text).strip(), []).append(name)
    parts = []
    for text, names in grouped.items():
        if not text:
            continue
        ordered = sorted(names, key=lambda n: (n == ROW, n))
        parts.append(f"{', '.join(ordered)}: {text}")
    return f" {SEPARATOR} ".join(parts)


def sources(text: str) -> list[str]:
    """Every bare URL in one explanation, in the order written."""
    return URL.findall(str(text or ""))


def check(cell: str) -> list[str]:
    """Every problem in one cell, or an empty list. Never raises."""
    try:
        parse(cell)
    except AttributionError as exc:
        return list(exc.problems)
    return []
