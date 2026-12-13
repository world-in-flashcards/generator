"""Rows a reader thinks need a deeper pass: a work queue, not a question.

A reading has a budget - one reader, the stored mirror, a quote per value - and some rows need
more than that: sources that conflict with no page of standing to settle them, a unit the mirror
has no page for, a value only the country's own government or statistics office, or a
native-language source, can give, a unit that may be stale or redrawn. **Ruled 2026-09-26 by Jens
Nordmark (@nordmarj): the reading pipeline must note where it thinks a more thorough research pass
is needed.** A reader says so with a ``research`` ruling (:mod:`src.reading`), and it lands here:

```
assets/notes/research.tsv     code, field, kind, reason, successors, cite, reader, opened, status, #note
```

**Two kinds share the one queue** (``kind``), so a later pass can take either:

- ``research`` - the row needs a deeper pass than a reading's budget.
- ``stale`` - the reader found the **unit itself** not current: abolished, merged, split, renamed
  or re-tiered, so it needs to be dropped and, hopefully, replaced by a current one (ruled
  2026-09-26 by Jens Nordmark (@nordmarj)). ``field`` is ``*``, since it is about the unit; the
  reason says what changed and when, and ``successors`` names the unit(s) that replaced it where
  the page names them. It rests on a cited, quoted page like any value. **The reader flags it and
  does nothing else**: acting on it - a boundary source switched, a row retired - is a person's
  call after an investigation.

**Deliberately not `questions.tsv`.** A question waits on a person's ruling and holds a fill
back; a research flag waits on a later, deeper research pass and holds nothing back. A
reader may fill a cell and still flag it - the value stands while the flag says it deserves a
harder look - which is why a flag may sit beside a value ruling on the same cell.

- ``field`` is a field the master file may set, a picture field, or ``*`` for the whole row.
- ``status`` is empty while the flag is open and ``done`` once a later pass has handled it.
- **Append-only.** A new flag on a cell with an open one enriches it - the reason and the cites
  appended - rather than adding a second row; a flag on a cell whose only row is ``done`` opens a
  new row beside it, so the history stays. No row is ever deleted.

`geo-deck --research` lists the open queue per country.
"""

from __future__ import annotations

import collections
import csv
import io
from pathlib import Path
from . import safewrite

FILE = "research.tsv"
COLUMNS = ("code", "field", "kind", "reason", "successors", "cite", "reader", "opened", "status",
           "#note")
RESEARCH, STALE = "research", "stale"
KINDS = (RESEARCH, STALE)
OPEN, DONE = "", "done"
STATUSES = (OPEN, DONE)


class ResearchError(ValueError):
    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__(f"{len(problems)} problem(s) in {FILE}: " + "; ".join(problems))


def path_for(notes_file: Path | None) -> Path | None:
    return Path(notes_file).with_name(FILE) if notes_file else None


def load(path: Path | None) -> list[dict]:
    """Every row, in file order, every problem reported at once. An absent file is empty."""
    if path is None or not Path(path).exists():
        return []
    with io.open(path, encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    problems = []
    open_keys: dict[tuple[str, str], int] = {}
    out = []
    for number, row in enumerate(rows, start=2):
        row = {c: (row.get(c) or "").strip() for c in COLUMNS}
        if not any(row.values()):
            continue
        if not row["code"] or not row["field"]:
            problems.append(f"line {number}: no code or field")
        if not row["reason"]:
            problems.append(f"line {number}: no reason - a flag says what the deeper pass is for")
        if row["kind"] not in KINDS:
            problems.append(f"line {number}: kind {row['kind']!r} is not one of {', '.join(KINDS)}")
        if row["status"] not in STATUSES:
            problems.append(f"line {number}: status {row['status']!r} is neither empty (open) "
                            f"nor {DONE!r}")
        key = (row["code"], row["field"], row["kind"])
        if row["status"] == OPEN:
            if key in open_keys:
                problems.append(f"line {number}: a second open {key[2]} flag on {key[0]} {key[1]}, "
                                f"already at line {open_keys[key]}")
            open_keys.setdefault(key, number)
        out.append(row)
    if problems:
        raise ResearchError(problems)
    return out


def _join(old: str, new: str, sep: str) -> str:
    if not new or new in old.split(sep):
        return old
    return f"{old}{sep}{new}" if old else new


def merge(existing: list[dict], flags: list[dict]) -> list[dict]:
    """The table after adding ``flags``: an open row of the same kind on the same cell is
    enriched - reason, cites, successors and reader appended - never doubled."""
    out = [dict(r) for r in existing]
    for flag in flags:
        key = (flag["code"], flag["field"], flag["kind"])
        row = next((r for r in out if (r["code"], r["field"], r["kind"]) == key
                    and r["status"] == OPEN), None)
        if row is None:
            out.append({c: flag.get(c, "") for c in COLUMNS})
            continue
        if flag["reason"] not in row["reason"]:
            row["reason"] = f"{row['reason']}; {flag['opened']}: {flag['reason']}"
        row["successors"] = _join(row["successors"], flag.get("successors", ""), "; ")
        for cite in flag.get("cite", "").split():
            row["cite"] = _join(row["cite"], cite, " ")
        row["reader"] = _join(row["reader"], flag.get("reader", ""), "; ")
        row["#note"] = _join(row["#note"], flag.get("#note", ""), "; ")
    return out


def write(path: Path, rows: list[dict]) -> None:
    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows({c: r.get(c, "") for c in COLUMNS} for r in rows)


def queue(rows: list[dict]) -> dict[str, collections.Counter]:
    """``country alpha-3 -> Counter((kind, field))`` over the open flags."""
    from .notedata import country_of

    out: dict[str, collections.Counter] = {}
    for row in rows:
        if row["status"] == OPEN:
            out.setdefault(country_of(row["code"]), collections.Counter())[
                (row["kind"], row["field"])] += 1
    return out
