"""The open questions this project is carrying, in one file that survives a rerun.

Every report here regenerates from scratch: `--capitals` recomputes its 262 disagreements,
`--crosscheck` its 83, `--name-types` its 60 flagged rows. That is right for a *measurement*
and wrong for a *question*, because a question somebody has already thought about comes
back next run looking exactly like one nobody has touched. Nothing accumulates, so working
through a list is not possible - only reading it again.

``assets/notes/questions.tsv`` is the place a ruling sticks. It sits in `assets/` with the
other hand-made files, for the same reason: what it accumulates is human decisions, and no
script can rebuild them.

```
code  field  question  candidates  source  opened  verdict  note
```

- **`code` and `field`** are the identity. One question per cell, because `verdict` is one
  cell too: `infobox.rulings` and `--replace-outdated` read a ruling as ``(code, field) ->
  verdict``, and a second row for the same cell would make a `reject` on one question delete
  a file on the strength of a ruling made about the other. A second question about a cell
  therefore *enriches* the first rather than replacing it - see :func:`merge`.
- **`candidates`** are the answers the sources offered, ``|``-separated - the thing being
  chosen between, kept verbatim so a ruling can be made from this file alone.
- **`source`** names the report or the reading that raised it, so a stale question can be
  traced back, and - since 2026-09-16 - so that a report only speaks for its own questions.
  Several sources on one cell are ``+``-joined: `name-types+english`, `commons+infobox`.
- **`verdict`** is the only column a person writes: one of :data:`VERDICTS`. Empty means
  open.
- **`note`** is free text - the reasoning, which moves to `#why` when the answer is applied.

**Refreshing is additive.** A row whose `verdict` is filled is never rewritten, even if the
underlying report still disagrees: that is a settled question, and the report disagreeing
with a person is not news. (A reading that brings better evidence is: it opens the row again,
`reading.REOPENED`.) A row still open has its candidates refreshed, because the
sources move. A question the reports no longer raise is *kept* and marked, never deleted -
it may have gone away because somebody fixed it, and losing the record of that is losing
the work.

**A report speaks only for its own questions** (ruled 2026-09-16). Most rows are not
`--questions`' output: they are written directly - `reading`, `language`, `capital-search`,
`reading-pilot`, `english-reading`, `native-reading`, `images` - by sources `--questions` never
gathers. A merge keyed on the cell alone would do two wrong things at once: a report's question
would *overwrite* another source's wording and evidence on the same cell, and every question no
report raised - about 350 of them - would be stamped "no longer raised", the opposite of the
truth. So :func:`merge` takes the set of sources the run actually *gathered*, and a row it does
not own is neither rewritten nor marked.
"""

from __future__ import annotations

import collections
import csv
import dataclasses
import io
from dataclasses import dataclass, replace
from pathlib import Path
from . import safewrite

FILE = "questions.tsv"
COLUMNS = ("code", "field", "question", "candidates", "source", "opened", "verdict", "note")
SEPARATOR = "|"

# What a person may write in `verdict`. Anything else is reported when the file is read.
OPEN = ""
RESOLVED = "resolved"        # decided, and the value is in regions.tsv
NOT_A_PROBLEM = "not-a-problem"   # the sources differ and ours is right as it stands
NO_ANSWER = "no-answer"      # looked, and there is nothing to put here; the `-` sentinel
DEFERRED = "deferred"        # a real question, not now
# The staged flag or emblem is wrong: `geo-deck --infobox --apply` removes it and records the
# rejection so a later fetch does not bring it back. It exists because the image comparison
# cannot make that call - a high score also means a civil flag against a state flag, a lesser
# coat of arms against a greater one, or the same design drawn twice - so a person makes it.
REJECT = "reject"
# An imported flag or emblem is outdated: `geo-deck --replace-outdated --apply` puts the file
# Wikidata and the infobox agree on in its place. A person decides, because the evidence - a
# picture difference - is the same for a redrawing, a seal against arms, or a variant.
REPLACE = "replace"
# Both belong on the card - a US state's seal and its coat of arms: the imported image keeps its
# slot and the current file is added as the next one.
BOTH = "both"
VERDICTS = (OPEN, RESOLVED, NOT_A_PROBLEM, NO_ANSWER, DEFERRED, REJECT, REPLACE, BOTH)

# A question the reports stopped raising. Kept, because it may have gone away *because*
# somebody fixed it, and deleting it deletes the evidence of that.
GONE = "no longer raised"

# The sources `geo-deck --questions` can write, one per section of `cli._report_questions`,
# each named after the report it reads. Listed here rather than inferred from a run, so that
# the set a merge may rewrite is readable next to the rules that use it - and so that adding a
# section to the gather is a deliberate edit here too. A run passes the subset whose report it
# actually found: a report that is not there owns nothing, and cannot mark its questions GONE.
GATHERED_SOURCES = (
    "capitals",     # reports/capitals.json
    "crosscheck",   # reports/crosscheck.json
    "language",     # recomputed from reports/wikidata.json and the master file
    "commons",      # reports/commons.json
    "infobox",      # reports/infobox.json
    "outdated",     # reports/outdated.json
    "name-types",   # reports/name_types.json
    "english",      # reports/english.json
)

# Several sources on one cell are `+`-joined, because a cell holds one question and one
# verdict (see the module docstring). `-` is part of a name (`name-types`, `english-reading`),
# so it never separates.
JOIN = "+"


def parts(source: str) -> tuple[str, ...]:
    """The sources a `source` cell names: ``"commons+infobox"`` -> ``("commons", "infobox")``."""
    return tuple(p for p in (s.strip() for s in source.split(JOIN)) if p)


def owns(source: str, gathered) -> bool:
    """May a run that gathered `gathered` rewrite a row whose source cell reads `source`?

    Only if it gathered *every* source named there. A `commons+infobox` row is not the commons
    report's to rewrite when the infobox report is absent - half its wording would go
    unchecked. A blank source is owned by nobody: nothing says where it came from, so nothing
    may claim it.
    """
    named = parts(source)
    return bool(named) and all(p in gathered for p in named)


@dataclass(frozen=True)
class Question:
    code: str
    field: str
    question: str
    candidates: tuple[str, ...] = ()
    source: str = ""
    opened: str = ""
    verdict: str = OPEN
    note: str = ""
    # The row's text as `load` read it, line ending included. `write` puts it back as it stands
    # while it still reads as this question, so a row nobody changed keeps its bytes. Not part
    # of a question's identity or equality.
    line: str = dataclasses.field(default="", compare=False, repr=False)

    @property
    def key(self) -> tuple[str, str]:
        return (self.code, self.field)

    @property
    def settled(self) -> bool:
        return bool(self.verdict.strip())


class QuestionsError(ValueError):
    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__(f"{len(problems)} problem(s) in {FILE}")


def load(path: Path | None) -> list[Question]:
    """Read the file, reporting every problem at once. An absent file is not an error."""
    if path is None or not Path(path).exists():
        return []
    with io.open(path, encoding="utf-8-sig", newline="") as handle:
        rows, lines = _records(handle)
    if not rows:
        return []
    header = [h.strip() for h in rows[0]]
    missing = [c for c in ("code", "field") if c not in header]
    if missing:
        raise QuestionsError([f"no {c!r} column" for c in missing])
    at = {name: header.index(name) for name in COLUMNS if name in header}
    # A row's own text is kept only under the header `write` writes: under any other, its
    # cells stand in other columns than the ones `write` puts above them.
    keep = lines[0] == _serialise(COLUMNS)

    out, problems = [], []
    seen: dict[tuple[str, str], int] = {}
    for number, (row, line) in enumerate(zip(rows[1:], lines[1:]), start=2):
        if not any(c.strip() for c in row):
            continue
        question = _question(row, at, line if keep else "")
        if question.verdict not in VERDICTS:
            problems.append(f"line {number}: verdict {question.verdict!r} is not one of "
                            f"{VERDICTS[1:]}")
            continue
        # One row per cell, and refused rather than resolved silently: `verdict` is read as
        # ``(code, field) -> verdict`` by `infobox.rulings` and `--replace-outdated`, so a
        # second row would let a `reject` on one question delete a file on the strength of a
        # ruling made about the other. Two questions about a cell are joined - see `enrich`.
        first = seen.setdefault(question.key, number)
        if first != number:
            problems.append(f"line {number}: a second row for {question.code} "
                            f"{question.field}, already on line {first} - one row per cell, "
                            f"because `verdict` is read as (code, field) -> verdict")
            continue
        out.append(question)
    if problems:
        raise QuestionsError(problems)
    return out


_AT = {name: i for i, name in enumerate(COLUMNS)}


def _records(handle) -> tuple[list[list[str]], list[str]]:
    """Every record of a tab-separated file, beside the text it was read from (a quoted cell
    may span lines, so one record can be several lines)."""
    taken: list[str] = []

    def lines():
        for line in handle:
            taken.append(line)
            yield line

    rows, texts = [], []
    for row in csv.reader(lines(), delimiter="\t"):
        rows.append(row)
        texts.append("".join(taken))
        taken.clear()
    return rows, texts


def _question(row: list[str], at: dict[str, int], line: str = "") -> Question:
    def cell(name):
        i = at.get(name)
        return row[i].strip() if i is not None and i < len(row) else ""

    return Question(
        code=cell("code"), field=cell("field"), question=cell("question"),
        candidates=tuple(c.strip() for c in cell("candidates").split(SEPARATOR) if c.strip()),
        source=cell("source"), opened=cell("opened"), verdict=cell("verdict"),
        note=cell("note"), line=line,
    )


def _cells(q: Question) -> list[str]:
    return [q.code, q.field, q.question, SEPARATOR.join(q.candidates), q.source, q.opened,
            q.verdict, q.note]


def _serialise(cells) -> str:
    buffer = io.StringIO(newline="")
    csv.writer(buffer, delimiter="\t", lineterminator="\n").writerow(cells)
    return buffer.getvalue()


def _as_read(q: Question) -> str:
    """The row's text as read, while that text still reads as `q`; else ``""``."""
    if not q.line.endswith("\n"):
        return ""
    rows, _ = _records(io.StringIO(q.line, newline=""))
    return q.line if len(rows) == 1 and _question(rows[0], _AT) == q else ""


def enrich(old: Question, fresh: Question) -> Question:
    """Record `fresh` on a row that is not the fresh source's to rewrite.

    The row keeps its own wording, its `opened`, its `verdict` and its `note`; the fresh
    question is appended to the text, its candidates unioned in, and its source `+`-joined on.
    This is the idiom the gather already uses for a second report on one cell
    (`commons+infobox`, `name-types+english`), applied to the file's own rows.

    **It has to be idempotent**, because the reports run again next week: a source already
    named in the row has already had its question written there, so a rerun moves only the
    candidates. That is the half worth refreshing - the sources move - and it is a union, so
    it settles rather than growing.
    """
    named = parts(old.source)
    added = tuple(p for p in parts(fresh.source) if p not in named)
    candidates = tuple(dict.fromkeys(old.candidates + fresh.candidates))
    if not added:
        return replace(old, candidates=candidates)
    text = "; ".join(t for t in (old.question, fresh.question) if t)
    return replace(old, question=text, candidates=candidates,
                   source=JOIN.join(named + added))


def merge(existing: list[Question], raised: list[Question], today: str,
          gathered=None) -> list[Question]:
    """Fold a fresh set of questions into the file without losing a ruling.

    `gathered` names the sources this run actually read a report for - see
    :data:`GATHERED_SOURCES` and :func:`owns`. ``None`` means every source named anywhere in
    the two lists, a whole-file merge, which is only right when the caller knows it gathered
    everything.

    Four rules, and each answers a way a simpler version loses work:

    - **A settled question is left exactly as it is.** The report still disagreeing with a
      person is not news, and rewriting the row would erase the ruling.
    - **An open question this run owns keeps its original `opened` date** but takes the fresh
      wording and candidates, because the sources move and a ruling should be made against
      what they say now.
    - **An open question it does not own is never overwritten**, only enriched: another
      source's question about the same cell is its own work, and its wording and evidence are
      the parts a ruling is made from.
    - **A question no longer raised is kept and marked** - but only where this run owns it and
      so can tell. A `reading` question is not "no longer raised" because the capitals report
      did not raise it; no report ever did.
    """
    if gathered is None:
        gathered = {p for q in list(existing) + list(raised) for p in parts(q.source)}
    gathered = frozenset(gathered)

    by_key = {q.key: q for q in existing}
    fresh = {q.key: q for q in raised}
    out: list[Question] = []

    for key, old in by_key.items():
        if old.settled:
            out.append(old)
        elif key not in fresh:
            if not owns(old.source, gathered):
                out.append(old)
            else:
                note = old.note or GONE
                out.append(replace(old, note=note if GONE in note else f"{note}; {GONE}"))
        elif owns(old.source, gathered):
            out.append(replace(fresh[key], opened=old.opened or today,
                               verdict=old.verdict, note=old.note, line=old.line))
        else:
            out.append(enrich(old, fresh[key]))

    for key, new in fresh.items():
        if key not in by_key:
            out.append(replace(new, opened=new.opened or today))
    return sorted(out, key=lambda q: (q.code, q.field))


def write(path: Path, questions: list[Question]) -> Path:
    """Write the whole file. A row `load` read and nobody changed is written as the text it was
    read from, byte for byte, whatever quoting or spacing that text has; a new or changed row
    is written in the csv module's minimal quoting."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as handle:
        handle.write(_serialise(COLUMNS))
        for q in questions:
            handle.write(_as_read(q) or _serialise(_cells(q)))
    return path


def changes(before: list[Question], after: list[Question]) -> list[tuple[Question | None, Question]]:
    """Every row a merge would alter, old beside new - what a dry run has to be able to say.

    A merge that touches a row whose source this run does not own is the defect to watch for,
    and the only way to see that before `--apply` is to list what moved and where it came from.
    """
    was = {q.key: q for q in before}
    return [(was.get(q.key), q) for q in after if was.get(q.key) != q]


# --- what an open question holds back --------------------------------------------------
#
# An open question holds back what would settle it (since 2026-09-25): were `verdict` consulted
# only where a ruling acts, an empty verdict would be indistinguishable from no row at all, and a
# question would hold nothing back - a note, not a question. Three tables already say three of
# the four things a person can say about a candidate (`rejected.tsv` never again, `choices.tsv`
# this file, `no_image.tsv` the region has none); the fourth, *not yet decided*, is this file, and
# it is read here rather than copied into a fourth mechanism.

# The verdicts that leave a cell undecided. `deferred` is "a real question, not now": settled as
# far as `merge` is concerned - no report may rewrite it - but nobody has answered it either, so
# it holds back exactly as an open question does.
UNDECIDED = (OPEN, DEFERRED)


def pending(questions) -> dict[tuple[str, str], Question]:
    """``(code, field) -> question`` for every cell nobody has decided yet."""
    return {q.key: q for q in questions if q.verdict.strip() in UNDECIDED}


def describe(question: Question) -> str:
    """One line naming a pending question, for a dry run or an offers row: the cell, where it came
    from and since when - enough to find the row in `questions.tsv` and rule on it."""
    state = f", {question.verdict}" if question.verdict else ""
    return (f"{question.code} {question.field}, opened {question.opened or '?'} by "
            f"{question.source or '?'}{state}")


class HoldBack:
    """The one gate every `--fill-*` passes a write through.

    A fill writes only into an empty cell, and a cell somebody has asked about is exactly the one
    it must not settle by itself: the question was raised because a person, or a reading, could
    not take the sources' word for it, and a fill *is* the sources' word. So a write onto a cell
    with a pending question is held back and recorded, and the dry run lists every one - the
    fill still says what it would have written, the question says why it did not.

    `--apply-reading` does not take this gate, deliberately: a reading is how a question gets
    answered, and it closes the question on the cell it writes (``reading._questions``).
    """

    def __init__(self, questions=()) -> None:
        self.pending = pending(questions)
        self.held: list[Question] = []

    def __call__(self, code: str, field: str) -> bool:
        """True where the write must not happen; the question is remembered for the report."""
        question = self.pending.get((code, field))
        if question is None:
            return False
        self.held.append(question)
        return True

    def lines(self, limit: int = 20) -> list[str]:
        out = [describe(q) for q in self.held[:limit]]
        if len(self.held) > limit:
            out.append(f"... and {len(self.held) - limit} more")
        return out


def summary(questions: list[Question]) -> dict:
    return {
        "questions": len(questions),
        "open": sum(1 for q in questions if not q.settled),
        "settled": sum(1 for q in questions if q.settled),
        "by_source": dict(collections.Counter(q.source for q in questions).most_common()),
        "by_field": dict(collections.Counter(q.field for q in questions).most_common()),
        "by_verdict": dict(collections.Counter(q.verdict or OPEN for q in questions).most_common()),
    }
