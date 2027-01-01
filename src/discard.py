"""Carrying out a ruling that discards a staged flag or emblem, in one command.

A ruling of `reject` on a staged picture is **four coordinated edits in four tables**. Carried
out from a report, a ruling reaches a cell only where the report happens to hold a row for it whose
file is still the one on disk: measured 2026-09-16 over 3,276 staged pairs, 723 had no row in the
infobox report - the countries fetched since Wikipedia was last read - and none of the 111 staged
seals had one. Which files a ruling can reach should not depend on when their country was fetched,
so the ruling has a carrier of its own.

```
uv run geo-deck --config config.toml --reject                     # every `reject` verdict with a staged file
uv run geo-deck --config config.toml --reject TLS.1_1 emblem1 \
    --reason "a cartographic map poster headed `Municipio Aileu`" --apply
uv run geo-deck --config config.toml --unreject NI-MD emblem2 --reason "..." --apply
```

## The ruling stays in `questions.tsv`

A second table of rulings would split the verdict vocabulary across two files, and
`questions.py`'s one-row-one-verdict-per-cell rule exists precisely so that a `reject` is
unambiguous about which file it condemns. `verdict = reject` already **is** the ruling; this
module is the carrier. Given a `<code> <field>` and a `--reason` it writes the ruling into
`questions.tsv` first, so a one-off leaves its ruling in the committed table rather than only
in the gitignored staging folder.

`<field>` is the note field - `flag1`, `emblem1`, `emblem2` - the vocabulary a person already
writes in `questions.tsv`; the role and its filename suffix are derived from it
(:data:`commons.ROLE_FIELD`, :data:`commons.ROLE_SUFFIX`), never typed.

## The four steps, per cell, and nothing written unless every check passes

1. **The staged file goes**, every extension of that `<code><suffix>` in the staging folders,
   and its `sources.tsv` row with it. That row is the fetch's own - `commons.write_sources`
   regenerates it from `imageinfo` every run - so dropping it breaks no hand work, and leaving
   it behind is the real hazard: `assets.py` refuses an asset with no attribution row, but
   nothing refuses an attribution row with no asset, so it simply rots.
2. **`rejected.tsv` gains a row**, with the person's *own* reason rather than a constant. A
   constant such as `ruled `reject` after comparison with English Wikipedia's infobox` says
   nothing of why Ireland's GAA colours went nor why a street-sign photograph did - and this
   table is the one that outlives the question. Without this row the next
   `--fetch-commons` stages the file again, which is why a removal with no row is the one state
   worth refusing outright.
3. **`no_image.tsv` gains a ruling, only on `--no-image` and only where the region then has
   nothing for that role.** The test runs *after* the removal, over every layer in
   `[paths] assets` + `assets_fallback`: "a file always outranks a ruling", enforced instead of
   remembered. It needs a `--source` URL, because `noimage.load` refuses a row without one -
   refused up front rather than writing a row the next read rejects.
4. **The `questions.tsv` row is stamped.** The verdict stays `reject` - it is a standing
   instruction, not a closed question - and the note gains `carried out <date>: removed <file>;
   rejected.tsv row written`, so reading the file tells a ruling that has been acted on from one
   still waiting. Re-running adds nothing: the stamp is written once per file removed.

Atomic in the sense that matters: every check for every cell runs before anything is written,
and a cell that fails one is reported and skipped while the others go. A partial discard - the
file gone, no `rejected.tsv` row - is exactly the state that makes the next fetch undo the work.

## What it refuses

- **A role whose only file is in `assets/media/`**. That layer is committed, irreplaceable and
  not a fetch's to discard; removing one is a person's job with git behind it.
- **A code with no staged file and no `rejected.tsv` row** - a typo must not pass silently, and
  must certainly not write a "has none" ruling about a region nobody looked at.
- **Any file outside the staging folders the run config names** (:func:`staging_folders`), and a
  config that names the checked layer as a staging folder. Hard refusals, not warnings.
- **A settled verdict that is not `reject`**: a cell somebody ruled `not-a-problem` is a cell
  somebody decided to keep.
- **A staged file with no attribution row**, because then there is no Commons filename to record
  and the ruling could not survive the next fetch.
- **`--no-image` with no `--source`**, and **`--no-image` where a file for that role survives** -
  there the removal still happens and the line says which file outranked the ruling.

**A second run over an already-rejected file is not an error**: the file is gone and the row is
there, so it reports `already rejected` and exits 0, and the whole command can be re-run after
any fetch. **Nor does a standing verdict reach a file staged since under another Commons name**
(2026-09-27): the ruling was about the picture it saw, and a fetch that fills the slot again
usually stages the candidate the ruling preferred. Such a file is named and left; naming the
cell with `--reason` is a new ruling and removes it. Three more cases read the same way
(2026-10-19): **a reconstruction** (a `data/reconstructed/` row with a recipe) whose `source` is
the rejected file it was drawn from - Limón's turned flag - is another picture, not the reject;
**an emblem field takes the other emblem role's row** (`seal` for `arms`), as the fetches read
`rejected.tsv`, unless the other emblem field has a `reject` of its own; and **a removal by
hand stamped in the question's note** (`carried out <date> by hand: removed <path>`), where the
attribution row named no Commons file to key a `rejected.tsv` row on, is carried out.

## A checked file, under one ruling only: `--checked`

The refusal of `assets/media/` has one exception, and it is narrow on purpose. **Ruled
2026-09-26 by Jens Nordmark (@nordmarj)**: a picture told apart from its country's other
subdivisions' only by lettering in a script the reader cannot read is dropped, masked or not,
and *"a drop under this rule is carried out by an agent, a checked file included"*. So
with ``checked`` a ruling may also remove the checked layer's file - **only where the
`questions.tsv` row for that cell has verdict `reject` and its note cites**
:data:`SCRIPT_RULING`. Any other `reject`, however well argued, still refuses: a checked file
was sourced by a person, and the one ruling that lets a command remove one is this one.

- **The removal is a `git rm`**, never an unlink, and a file git does not hold unchanged is
  refused: the justification for letting a command do it is that git keeps the file.
- **Its attribution row goes too**, edited line by line so the file's BOM and line endings stay
  as they were, and the `rejected.tsv` row is keyed on the Commons file that row names.
- **That row must name the picture** - the Samoa trap. `WSM-f1.png` was a locator map
  whose row cited `Flag_of_Samoa.svg`, and a rejection keyed on that name would block the
  real flag for good. So the checked picture is compared with a local copy of the file its row
  names (a staged file, the Commons store, the `--check-attribution` thumbnail cache) and the
  cell is refused, and listed, unless they are the same picture at
  :data:`reattribute.MATCH_AT` or closer. No local copy is a refusal too: unverified is not
  verified.
- **A staged copy of the same file goes with it**, each with its own `rejected.tsv` row, since
  otherwise the staged copy of the same logotype would supply the role the moment the checked
  one left. And without ``checked``, a ruling citing :data:`SCRIPT_RULING` whose checked file
  still fills the slot is refused rather than half carried out.
- **A reject removes only the rejected files** (ruled 2026-12-17 by Jens Nordmark (@nordmarj)):
  a staged file in the slot whose attribution row names another file - the replacement waiting
  in `fotw_images` or `government` for the checked file to leave, a person's choice - is not the
  file the verdict names, so it stays, and the decision lists it as kept (:attr:`Decision.kept`).
  The same holds without ``checked``: of the staged files in the slot, only those naming the
  file the verdict reaches go.

**A second warrant: a verdict a person gave on the cell itself** (ruled 2026-10-03 by Jens
Nordmark (@nordmarj), so that his `reject` on a checked picture is carried out).
A `reject` whose note carries :data:`CELL_RULING` followed by the person's name - "verdict given
on this cell by Jens Nordmark (@nordmarj), 2026-10-03" - lets ``checked`` remove the checked
file exactly as the script ruling does: a person looked at this picture and ruled, which is
what the refusal of `assets/media/` exists to require. Everything else holds: the `git rm`, the
attribution line, the Samoa check, the `rejected.tsv` row naming which warrant it was under.
A note that only says a policy points to a verdict is not this phrase, and refuses.

The checked layer also holds the geosiwk slots `flag2`..`flag5`, which no fetch fills, so a
ruling on one names its own suffix (`-f2`) and is recorded under the role `flag`: there is
never a staged file in those slots, so only the checked file can go.

## The inverse

`rejected.tsv` is what makes a discard permanent, so reversing one needs a command too, or the
only way back is to hand-edit tables. :func:`unreject` removes the `rejected.tsv` row, removes
the `no_image.tsv` row **only where that row's `#note` records this command wrote it**
(:data:`NO_IMAGE_MARKER`), and reopens the `questions.tsv` verdict with a note saying when and
why. It does not re-download: staging is the fetch's to fill, and the next `--fetch-commons`
stages the file again now that nothing sets it aside. **A checked file it does restore**, from
git, with its attribution row as it stood in the same revision - the `rejected.tsv` row's
evidence names the path (:data:`GIT_RM`), which is how it knows there is one.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field as dc_field, replace
from pathlib import Path

from .media import PICTURE_EXTENSIONS, basename_for
from . import infobox, noimage, safewrite
from . import questions as questions_mod
from . import datasets

# The `source` cell a ruling written here carries. `images` is the file's existing word for a
# question about a picture (66 rows), and - like every source a person writes rather than a
# report - `--questions` does not gather it, so no report owns or marks these rows.
SOURCE = "images"
CARRIED = "carried out"          # the word a stamp starts with, so a reader can find them
NO_IMAGE_MARKER = "the `reject` ruling carried out on"
# The same words as rows written before 2026-12-28 have them: still a ruling this module wrote.
NO_IMAGE_MARKERS = (NO_IMAGE_MARKER, "written by `geo-deck --reject`")
UNREJECTED = "unrejected"

# The phrase a `questions.tsv` note must carry before `--checked` may remove a checked file: the
# 2026-09-26 ruling that a picture told apart only by lettering the reader cannot read is dropped.
SCRIPT_RULING = "ruling 2026-09-26, script-only distinction"
# The other phrase that warrants it: the person's own verdict on the one cell, their name after it.
CELL_RULING = "verdict given on this cell by"
# One verdict given over many cells at once: the date follows, and no name.
BATCH_RULING = "verdict given on this cell in a batch"
CELL_RULINGS = (CELL_RULING, BATCH_RULING)
# The checked layer's further flag slots (geosiwk's), which no fetch fills: `flag2` -> `-f2`.
_EXTRA_FLAG = re.compile(r"^flag([2-5])$")
# How a `rejected.tsv` row's evidence names a checked file this command removed, so `--unreject`
# can find it again: "removed assets/media/KR-41-f1.png by `git rm`".
GIT_RM = "by `git rm`"
_GIT_RM_PATH = re.compile(r"removed (\S+) " + re.escape(GIT_RM))

STATE_REMOVE = "remove"
STATE_ALREADY = "already rejected"
STATE_REFUSED = "REFUSED"

# `noimage.ROLES` asks a coarser question than `commons.ROLE_SUFFIX` answers: a seal and a coat
# of arms are both the emblem a region either has or has not.
IMAGE_ROLE = {"flag": "flag", "arms": "emblem", "seal": "emblem"}


class DiscardProblem(ValueError):
    pass


@dataclass(frozen=True)
class Ruling:
    """One cell to discard: what a person ruled, and what they want recorded about it."""

    code: str
    field: str
    reason: str = ""
    evidence: str = ""
    source: str = ""            # a URL; only a `no_image.tsv` ruling needs one
    no_image: bool = False
    checked: bool = False       # may remove the checked layer's file, under a cited warrant only
    # A verdict standing in `questions.tsv` (:func:`from_questions`), rather than one named on
    # the command line. It was made about the file staged when it was ruled, so once that file
    # is in `rejected.tsv` it does not reach a different file staged since (:func:`decide`).
    standing: bool = False
    # The stamp in the question's note saying this cell's file was already removed
    # (:func:`carried_out`) - by this command or by hand - where `rejected.tsv` may hold no row.
    carried: str = ""


@dataclass(frozen=True)
class Checked:
    """One checked-layer file a ruling removes: where it is, what its row names, how close."""

    path: Path
    filename: str               # the Commons file its attribution row names
    distance: float             # the picture against a local copy of that file


@dataclass(frozen=True)
class Decision:
    """What would be done to one cell, decided before anything is written."""

    ruling: Ruling
    state: str
    role: str = ""
    files: tuple[Path, ...] = ()
    filename: str = ""          # the Commons file its attribution row names
    provenance: str = ""        # that row's `note`: which source staged it
    renders: tuple[str, ...] = ()
    rule_no_image: bool = False
    outranked_by: Path | None = None
    refusal: str = ""
    checked: tuple[Checked, ...] = dc_field(default=())
    # A file staged since the ruling was carried out, under another Commons name: no ruling
    # covers it, so it is named and left (:data:`STATE_ALREADY`).
    other: str = ""
    # The warrant a checked removal was made under: SCRIPT_RULING or CELL_RULING.
    under: str = ""
    # That warrant as the note words it, the person's name after CELL_RULING (:func:`cited_phrase`).
    cited: str = ""
    # Where the file went some other way than this command - by hand, with no rejected.tsv row
    # possible - the stamp in the question's note that says so (:data:`STATE_ALREADY`).
    carried: str = ""
    # Staged files in the slot that name another file than the one the verdict reaches - a
    # replacement waiting to ship - and so stay (ruled 2026-12-17: a reject removes only the
    # rejected files).
    kept: tuple[Path, ...] = ()

    @property
    def code(self) -> str:
        return self.ruling.code

    @property
    def field(self) -> str:
        return self.ruling.field

    @property
    def key(self) -> tuple[str, str]:
        return (self.ruling.code, self.ruling.field)

    @property
    def image_role(self) -> str:
        return IMAGE_ROLE.get(self.role, "")


def role_of(field: str) -> str:
    """The Commons role a note field names: ``emblem2`` -> ``seal``."""
    from .commons import FIELD_ROLE

    if _EXTRA_FLAG.match(field or ""):
        return "flag"
    role = FIELD_ROLE.get(field)
    if role is None:
        raise DiscardProblem(
            f"{field!r} is not a picture field; one of {', '.join(sorted(FIELD_ROLE))} "
            "or flag2..flag5")
    return role


def suffix_of(role: str) -> str:
    from .commons import ROLE_SUFFIX

    return "-" + ROLE_SUFFIX[role]


def suffix_for(field: str) -> str:
    """The filename suffix a note field draws from: ``emblem2`` -> ``-e2``, ``flag3`` -> ``-f3``."""
    extra = _EXTRA_FLAG.match(field or "")
    return f"-f{extra.group(1)}" if extra else suffix_of(role_of(field))


def cited_phrase(note: str) -> str:
    """The warrant as the note words it - :data:`SCRIPT_RULING`, or one of :data:`CELL_RULINGS` with
    the name or date after it, up to the next ``;`` - or ``""`` where the note cites neither.

    The constant alone is half a sentence: a message or a `rejected.tsv` row that quotes only it
    reads "under the verdict given on this cell by" and names nobody (55 rows of 2026-10-03..18)."""
    note = note or ""
    if SCRIPT_RULING in note:
        return SCRIPT_RULING
    form = next((f for f in CELL_RULINGS if f in note), "")
    if not form:
        return ""
    at = note.find(form)
    # The phrase goes on with who gave the verdict, or a batch's date: a bare phrase is no warrant.
    who = note[at + len(form):].split(";", 1)[0]
    # The name, the date and the bracketed reference; the reason a note goes on to give after
    # `): ` is the ruling's, not the warrant's (CN-XZ: "...2026-10-07 ('We will regard Tibet as
    # chinese'): the snow lion flag is ...").
    reason = re.search(r"\)\s*:\s", who)
    who = (who[:reason.start() + 1] if reason else who).strip(" :,")
    return f"{form}{' ' if form == CELL_RULING else ', '}{who}" if who else ""


def warrant(note: str) -> str:
    """The phrase in a `reject` note that lets ``checked`` remove a checked file, or ``""``."""
    phrase = cited_phrase(note)
    return next((f for f in CELL_RULINGS if phrase.startswith(f)), phrase)


def _warrant_of(phrase: str) -> str:
    """:func:`warrant` of a phrase :func:`cited_phrase` returned (or of the bare constant)."""
    phrase = phrase or ""
    if phrase.startswith(SCRIPT_RULING):
        return SCRIPT_RULING
    return next((f for f in CELL_RULINGS if phrase.startswith(f)), "")


# A stamp in a `questions.tsv` note saying the ruling was carried out and which file went, the
# tool's own (`carried out 2026-10-13: removed CRI.5_1-f1.svg (...)`) or a person's (`carried out
# 2026-10-03 by hand: removed assets/media/MEX.7_1-f1.png by `git rm``).
_CARRIED_OUT = re.compile(re.escape(CARRIED) + r" \d{4}-\d{2}-\d{2}[^:;]*: removed (\S+)")


def carried_out(note: str, code: str, field: str) -> str:
    """The stamp in ``note`` recording that this cell's file was removed, or ``""``."""
    try:
        slot = f"{code}{suffix_for(field)}."
    except DiscardProblem:
        return ""
    for match in _CARRIED_OUT.finditer(note or ""):
        if Path(match.group(1)).name.startswith(slot):
            return match.group(0)
    return ""


def is_reconstruction(provenance: str) -> bool:
    """Whether an attribution row's `note` carries a recipe: a picture this project drew or
    composed (`data/reconstructed/`), whose `source` names the file it was made *from*."""
    from .government import parse_recipe

    return bool(parse_recipe(provenance or ""))


# A rejected.tsv row's role, as the question an emblem field asks: `arms` and `seal` are both the
# emblem a region has or has not. The infobox offers read `image_seal` as an emblem and record it as
# `seal` (AGO.4_1's Cabinda logo), and the fetches read either as refusing the emblem
# (`government.REJECTED_ROLES`; `cli`'s infobox offers map `seal` to `arms`).
_SIBLING = {"arms": "seal", "seal": "arms"}


def _rejected_here(rejected, ruling: Ruling, role: str, verdicts=None) -> list[str]:
    """The `rejected.tsv` filenames recorded for this cell: its own role's first, then - for an
    emblem field - the other emblem role's, unless the other emblem field has a `reject` verdict
    of its own that the row may belong to."""
    from .commons import ROLE_FIELD

    own = [name for code, kind, name in rejected if code == ruling.code and kind == role]
    other = _SIBLING.get(role)
    if other is None or (verdicts or {}).get((ruling.code, ROLE_FIELD[other])) == questions_mod.REJECT:
        return own
    return own + [name for code, kind, name in rejected if code == ruling.code and kind == other]


def staging_folders(assets_dir: Path, fallbacks) -> list[Path]:
    """The folders this command may delete from, refusing a config that names the checked layer.

    `assets/media/` is the one tree here that cannot be rebuilt. Letting it appear as a staging
    folder - by a typo in `[paths] assets_fallback`, say - would turn a ruling about a fetched
    file into a deletion of a sourced one, so it is refused here rather than caught per file.
    """
    assets_dir = Path(assets_dir).resolve()
    folders = []
    for folder in fallbacks:
        if Path(folder).resolve() == assets_dir:
            raise DiscardProblem(
                f"{folder} is the checked asset layer and is also listed as a staging folder; "
                "a ruling never deletes from assets/media/")
        folders.append(Path(folder))
    return folders


def short(path) -> str:
    """A path as the committed tables and the reports write one: relative to the working dir."""
    return datasets.label(path)


def _within(path: Path, folders) -> bool:
    resolved = Path(path).resolve()
    return any(resolved.parent == Path(folder).resolve() for folder in folders)


def _attribution(directory: Path, basename: str) -> tuple[str, str]:
    """``(the Commons filename, the attribution row's note)`` for one staged file, or ``("", "")``."""
    import csv
    import io

    path = Path(directory) / "sources.tsv"
    if not path.exists():
        return ("", "")
    from . import fotw

    for row in csv.DictReader(io.open(path, encoding="utf-8-sig"), delimiter="\t"):
        if row.get("file") == basename:
            if fotw.is_image_layer(directory):
                # A FOTW picture is named by its file on FOTW's site (`gr-cr0.gif`), the name
                # `--stage-images` checks `rejected.tsv` for - never a Commons-style title.
                return (row.get("source", "").rsplit("/", 1)[-1], (row.get("note") or "").strip())
            return (infobox.normalise(row.get("source", "").rsplit("File:", 1)[-1]),
                    (row.get("note") or "").strip())
    return ("", "")


def cites_ruling(existing) -> dict[tuple[str, str], str]:
    """The cells whose `questions.tsv` row is `reject` and whose note cites a warrant
    (:func:`warrant`), each mapped to the warrant as the note words it (:func:`cited_phrase`):
    the constant and, for a person's verdict, their name and the date after it."""
    return {q.key: cited_phrase(q.note) for q in existing
            if q.verdict == questions_mod.REJECT and warrant(q.note)}


# --- git, for the one layer it keeps ----------------------------------------------


def _git(args, cwd) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True)


def _in_repo(path: Path) -> tuple[Path, str] | None:
    """``(the repository's top level, the path relative to it)``, or ``None`` outside one."""
    path = Path(path)
    folder = path.parent if path.parent.exists() else Path.cwd()
    out = _git(["rev-parse", "--show-toplevel"], folder)
    if out.returncode:
        return None
    top = Path(out.stdout.decode("utf-8").strip()).resolve()
    try:
        return top, path.resolve().relative_to(top).as_posix()
    except ValueError:
        return None


def _where(path: Path) -> tuple[Path, str]:
    where = _in_repo(path)
    if where is None:
        raise DiscardProblem(f"{short(path)} is not in a git repository")
    return where


def git_refusal(path: Path) -> str:
    """Why git would not keep this file if it were removed - or ``""`` when it would."""
    where = _in_repo(path)
    if where is None:
        return f"{short(path)} is not in a git repository, so nothing would keep it"
    top, rel = where
    if _git(["ls-files", "--error-unmatch", "--", rel], top).returncode:
        return f"git does not track {rel}, so nothing would keep it"
    if _git(["diff", "--quiet", "HEAD", "--", rel], top).returncode:
        return f"{rel} differs from HEAD; commit it first, so git keeps the version removed"
    return ""


def git_rm(path: Path) -> None:
    top, rel = _where(path)
    out = _git(["rm", "-q", "--", rel], top)
    if out.returncode:
        raise DiscardProblem(f"git rm {rel} failed: {out.stderr.decode('utf-8', 'replace')}")


def git_revision_holding(path: Path) -> str:
    """The latest revision that holds ``path``: HEAD while the removal is uncommitted, else the
    parent of the commit that removed it."""
    top, rel = _where(path)
    if _git(["cat-file", "-e", f"HEAD:{rel}"], top).returncode == 0:
        return "HEAD"
    commit = _git(["rev-list", "-n", "1", "HEAD", "--", rel], top).stdout.decode().strip()
    if not commit:
        raise DiscardProblem(f"git holds no revision of {rel}")
    return f"{commit}^"


def git_restore(path: Path) -> str:
    """Put a removed file back, in the index and the working tree. Returns the revision."""
    top, rel = _where(path)
    revision = git_revision_holding(path)
    out = _git(["checkout", revision, "--", rel], top)
    if out.returncode:
        raise DiscardProblem(f"git checkout {revision} -- {rel} failed: "
                             f"{out.stderr.decode('utf-8', 'replace')}")
    return revision


def _git_show(revision: str, path: Path) -> str:
    top, rel = _where(path)
    out = _git(["show", f"{revision}:{rel}"], top)
    return out.stdout.decode("utf-8") if out.returncode == 0 else ""


# --- an attribution row, edited as a line -----------------------------------------


def _lines(path: Path) -> list[str]:
    import io

    with io.open(path, encoding="utf-8", newline="") as handle:
        return re.split(r"(?<=\n)", handle.read())


def _first_cell(line: str) -> str:
    return line.split("\t", 1)[0].lstrip("﻿").strip()


# A synced folder (Google Drive, say) briefly refuses a file it is uploading: rewriting
# `assets/media/sources.tsv` several times a second can fail with EINVAL half-way through a run.
# The retries live in `safewrite`, which every table writer shares.
WRITE_RETRIES = safewrite.WRITE_RETRIES


def _write_lines(path: Path, lines, sleep=None) -> None:
    safewrite.write_text(path, "".join(lines), encoding="utf-8", newline="", sleep=sleep)


def drop_attribution_lines(directory: Path, basenames) -> dict[str, str]:
    """Remove several files' rows from ``directory``'s `sources.tsv` as lines, in a single write - one
    rewrite per folder rather than one per file - keeping the BOM and the line endings of every other
    line exactly as they were. Returns ``basename -> the line removed``."""
    path = Path(directory) / "sources.tsv"
    lines = _lines(path)
    wanted = set(basenames)
    drop = {i: _first_cell(line) for i, line in enumerate(lines) if i and _first_cell(line) in wanted}
    _write_lines(path, [line for i, line in enumerate(lines) if i not in drop])
    return {name: lines[i] for i, name in drop.items()}


def restore_attribution_line(directory: Path, basename: str, old_text: str) -> bool:
    """Put ``basename``'s row back where it stood in ``old_text`` (the table in the revision the
    file is restored from), before the first later row still present. False where there is
    none to restore or it is already there."""
    path = Path(directory) / "sources.tsv"
    lines = _lines(path)
    if any(_first_cell(line) == basename for line in lines[1:]):
        return False
    old = [line for line in re.split(r"(?<=\n)", old_text) if line]
    at = next((i for i, line in enumerate(old) if i and _first_cell(line) == basename), None)
    if at is None:
        return False
    ending = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"
    row = old[at].rstrip("\r\n") + ending
    present = {_first_cell(line): i for i, line in enumerate(lines) if i and line.strip()}
    after = next((present[_first_cell(line)] for line in old[at + 1:]
                  if _first_cell(line) in present), None)
    if lines and lines[-1] and not lines[-1].endswith("\n"):
        lines[-1] += ending
    lines = [line for line in lines if line]
    if after is None:
        lines.append(row)
    else:
        lines.insert(after, row)
    _write_lines(path, lines)
    return True


def _checked_filename(directory: Path, basename: str) -> str:
    """The Commons file a checked asset's attribution row names, from any URL shape it recorded."""
    import csv
    import io

    from .reattribute import filename_of

    path = Path(directory) / "sources.tsv"
    if not path.exists():
        return ""
    for row in csv.DictReader(io.open(path, encoding="utf-8-sig"), delimiter="\t"):
        if (row.get("file") or "").strip() == basename:
            return filename_of(row.get("source", ""))[1]
    return ""


# --- the Samoa trap: does the row name this picture? ------------------------------


def local_copies(staging, store_dir: Path | None = None, thumbs_dir: Path | None = None):
    """A lookup, Commons filename -> a local copy of that file, or ``None``.

    Three places may hold one without a download: a staging folder whose `sources.tsv` names
    the file, the Commons store (every candidate a fetch saw, under its own name), and the
    `--check-attribution` thumbnail cache.
    """
    import csv
    import io

    from .commons import store_name

    staged: dict[str, Path] = {}
    for folder in staging:
        table = Path(folder) / "sources.tsv"
        if not table.exists():
            continue
        for row in csv.DictReader(io.open(table, encoding="utf-8-sig"), delimiter="\t"):
            name = infobox.normalise((row.get("source") or "").rsplit("File:", 1)[-1])
            if name and (Path(folder) / (row.get("file") or "")).is_file():
                staged.setdefault(name, Path(folder) / row["file"])

    def find(filename: str) -> Path | None:
        name = infobox.normalise(filename)
        if name in staged:
            return staged[name]
        candidates = []
        if store_dir is not None:
            candidates.append(Path(store_dir) / store_name(name))
        if thumbs_dir is not None:
            candidates.append(Path(thumbs_dir) / (re.sub(r"[^\w.\-]", "_", name) + ".png"))
        return next((p for p in candidates if p.is_file()), None)

    return find


def picture_distance(a: Path, b: Path) -> float | None:
    """`reattribute`'s distance between two pictures, or ``None`` where one cannot be read."""
    from .reattribute import distance, open_any, thumbnail

    first, second = open_any(a), open_any(b)
    if first is None or second is None:
        return None
    return distance(thumbnail(first), thumbnail(second))


def _checked(ruling: Ruling, protected, copies, compare) -> tuple[list[Checked], str]:
    """The checked files a ruling removes, or the reason it may not."""
    from .reattribute import MATCH_AT

    items = []
    for path in protected:
        why = git_refusal(path)
        if why:
            return [], why
        filename = _checked_filename(path.parent, path.name)
        if not filename:
            return [], (f"{short(path)} has no attribution row naming a Commons file, so there "
                        "is nothing to record in rejected.tsv")
        copy = copies(filename) if copies else None
        if copy is None:
            return [], (f"SAMOA TRAP UNCHECKED - no local copy of {filename}, the file "
                        f"{short(path)}'s attribution row names, to compare the picture with; "
                        "unverified is not verified")
        value = (compare or picture_distance)(path, copy)
        if value is None:
            return [], f"{short(path)} or {short(copy)} could not be read to compare"
        if value > MATCH_AT:
            return [], (f"SAMOA TRAP - {short(path)} is not the picture its attribution row "
                        f"names ({filename}, distance {value:.1f} > {MATCH_AT:g}); a rejection "
                        "by that name would block the real file. Correct the row first")
        items.append(Checked(path, filename, round(value, 1)))
    return items, ""


def decide(ruling: Ruling, *, layers, staging, rejected=(), ruled_no_image=(), verdicts=None,
           tables=None, cited=(), copies=None, compare=None, chosen=None) -> Decision:
    """What carrying this ruling out would do - every refusal decided here, nothing written.

    ``layers`` is every asset layer, the checked one first (`RunConfig.asset_layers`);
    ``staging`` the subset this command may delete from (:func:`staging_folders`); ``rejected``
    the *(code, role, filename)* triples already in the ruling table; ``ruled_no_image`` the
    *(code, role)* pairs `no_image.tsv` already holds; ``verdicts`` the `questions.tsv` rulings.
    ``cited`` is :func:`cites_ruling` - the cells a `--checked` removal may touch - ``copies``
    :func:`local_copies`, and ``compare`` the picture distance (:func:`picture_distance`).
    ``chosen`` is a person's `choices.tsv` rows, *(code, role) -> (filename, why)*
    (`commons.load_choices`).
    """
    from . import assets as assets_mod

    refuse = lambda why: Decision(ruling, STATE_REFUSED, refusal=why)   # noqa: E731
    try:
        role = role_of(ruling.field)
        suffix = suffix_for(ruling.field)
    except DiscardProblem as exc:
        return refuse(str(exc))

    settled = (verdicts or {}).get((ruling.code, ruling.field), "")
    if settled and settled != questions_mod.REJECT:
        return refuse(f"questions.tsv rules {settled!r} for this cell, not `reject`")
    if ruling.no_image and "http" not in ruling.source:
        return refuse("--no-image needs a --source URL: noimage.load refuses a row without one")

    staged_dirs = {Path(folder).resolve() for folder in staging}
    found = [path for folder in staging
             for path in sorted(Path(folder).glob(f"{ruling.code}{suffix}.*"))
             if path.name != "sources.tsv"]
    protected = [path for folder in layers if Path(folder).resolve() not in staged_dirs
                 for path in sorted(Path(folder).glob(f"{ruling.code}{suffix}.*"))]
    # A reconstruction staged once the ruled file was in `rejected.tsv` is not that file, though
    # its attribution row names it: the row's `source` is what the drawing was made *from*. Limón's
    # verdict was on the upside-down Commons drawing; the project's turned copy in
    # data/reconstructed/, drawn from it, cites the same file, and a rerun would delete the
    # correction as the reject. Named and left, as a file staged since under another name is;
    # naming the cell removes it.
    drawn: list[Path] = []
    drawn_from = ""
    if ruling.standing:
        ruled_names = sorted({name for code, kind, name in rejected
                              if code == ruling.code and kind == role})
        if ruled_names:
            drawn = [p for p in found if is_reconstruction(_attribution(p.parent, p.name)[1])]
            found = [p for p in found if p not in drawn]
            drawn_from = ruled_names[0]
    phrase = (cited.get((ruling.code, ruling.field), "") if isinstance(cited, dict)
              else (SCRIPT_RULING if (ruling.code, ruling.field) in set(cited) else ""))
    under = _warrant_of(phrase)
    cites = bool(under)
    checked: list[Checked] = []
    kept: list[Path] = []
    if protected and ruling.standing:
        # A standing verdict already carried out on the file it was about - a staged copy, gone,
        # its rejected.tsv row written - says nothing about the checked file in the slot, a
        # different picture it never saw (French Guiana's and Reunion's own flags sat under
        # verdicts on a staged French flag already removed). Done, not refused - a
        # refusal there invites somebody to "confirm" the verdict onto the wrong picture.
        # A cited warrant changes nothing here: Guadeloupe's verdict on the UPLG flag, cited as a
        # person's, would otherwise remove the council's flag promoted into its slot after it -
        # and, without --checked, would be refused as though the council's flag were still to go -
        # so this is decided before either path.
        names = sorted({name for code, kind, name in rejected
                        if code == ruling.code and kind == role})
        ruled = {infobox.normalise(name) for name in names}
        mine = {infobox.normalise(_checked_filename(p.parent, p.name)) for p in protected}
        if ruled and not mine & ruled:
            # A staged copy of the rejected file itself, fetched back since, still goes (below);
            # the checked file beside it does not, with or without --checked.
            restaged = {infobox.normalise(_attribution(p.parent, p.name)[0])
                        for p in found} & ruled
            if not restaged:
                return Decision(ruling, STATE_ALREADY, role=role, filename=names[0],
                                other=", ".join(short(p) for p in protected)
                                + " (the checked file in the slot)")
            protected = []
    if protected and cites and not ruling.checked:
        return refuse(f"the question cites the {phrase or under} and {short(protected[0])} fills "
                      "the slot in the checked layer; carry it out with --checked, or the "
                      "picture ruled a drop keeps showing")
    if protected and ruling.checked:
        if not cites:
            return refuse(f"--checked removes a checked file only where the questions.tsv row is "
                          f"`reject` and its note cites {SCRIPT_RULING!r} or {CELL_RULING!r} "
                          f"and the person's name; {short(protected[0])} stays")
        checked, why = _checked(ruling, protected, copies, compare)
        if why:
            return refuse(why)
        # The staged file a person chose for this very slot is the replacement, not a copy of the
        # picture ruled out: it stays, and gets no rejected.tsv row (Ucayali's flag and arms, whose
        # verdict replaced the checked files with the staged ones Wikidata names, would otherwise both
        # be recorded as rejects, blocking the person's own choice for good).
        wanted = infobox.normalise(((chosen or {}).get((ruling.code, role)) or ("",))[0])
        if wanted:
            found = [p for p in found
                     if infobox.normalise(_attribution(p.parent, p.name)[0]) != wanted]
        # Only a staged copy of the checked file itself goes with it (ruled 2026-12-17: a reject
        # removes only the rejected files). A staged file naming another file - FOTW's drawing in
        # `fotw_images`, a government file, waiting for the checked file to leave - is the
        # replacement, and stays.
        named = {infobox.normalise(item.filename) for item in checked}
        kept = [p for p in found
                if infobox.normalise(_attribution(p.parent, p.name)[0]) not in named]
        found = [p for p in found if p not in kept]
    if not found and not checked:
        if drawn:
            return Decision(ruling, STATE_ALREADY, role=role, filename=drawn_from,
                            other=", ".join(f"{short(p)} (a reconstruction this project drew, "
                                            "its recipe in its attribution row)" for p in drawn))
        gone_already = _rejected_here(rejected, ruling, role, verdicts)
        if not gone_already and ruling.carried and not protected:
            # Removed some other way than this command - by hand, where the attribution row
            # named no Commons file to record (MEX.7_1's arms on white, 2026-10-03) - and the
            # question's note says so. Nothing is left to remove; the stamp is the record.
            return Decision(ruling, STATE_ALREADY, role=role, carried=ruling.carried)
        if gone_already:
            # The file has gone, but the *ruling* that the region has none of this role may
            # never have been written - `--no-image` was not asked for the first time, or was
            # refused for want of a `--source`. That ruling is a fact about the region rather
            # than about the file, so a rerun can still make it: a region whose file went with no
            # row counts as a gap rather than as decided (six regions after the discards of
            # 2026-09-17), and the alternative is the hand-edited table `--reject` exists to
            # end. Everything the ruling depends on is checked here as it is below - no layer
            # may still fill the role, and `no_image.tsv` may not already hold it.
            image_role = IMAGE_ROLE[role]
            survivor = next((path for name, _, path in assets_mod.find_layered(
                layers, ruling.code, tables) if name == image_role), None)
            rule = bool(ruling.no_image) and survivor is None \
                and (ruling.code, image_role) not in set(ruled_no_image)
            return Decision(ruling, STATE_ALREADY, role=role, filename=gone_already[0],
                            rule_no_image=rule,
                            outranked_by=survivor if ruling.no_image else None)
        if protected:
            return refuse(f"the only {role} is {short(protected[0])} - the checked layer is "
                          "not this command's to discard (except with --checked, under the "
                          f"{SCRIPT_RULING}); remove it by hand, with git behind you")
        return refuse(f"no staged {role} for {ruling.code} in "
                      f"{', '.join(short(folder) for folder in staging)}, and no ruling in "
                      f"{infobox.REJECTED_FILE}")
    outside = [p for p in found if not _within(p, staging)]
    if outside:
        return refuse(f"{short(outside[0])} is outside every staging folder")

    filename, provenance = ("", "")
    if found:
        filename, provenance = _attribution(found[0].parent, found[0].name)
        if not filename:
            return refuse(f"{short(found[0])} has no attribution row in sources.tsv, so there "
                          "is no Commons filename to record - the next fetch would stage it again")
        # A standing verdict was made about the file staged when it was ruled. Once that file is
        # in `rejected.tsv`, a file under another Commons name is a different picture the ruling
        # never saw - usually the very candidate it preferred: the four infobox rulings of
        # 2026-09-16/17 (MT-24, MT-58, TLS.3_1, UMI.4_1) removed a road sign, a street sign, a
        # fictitious flag and the US flag, and the fetch then staged the infobox's own files -
        # Lija's and Ta' Xbiex's arms among them - which a rerun would otherwise delete as rejects.
        ruled = {name for code, kind, name in rejected if code == ruling.code and kind == role}
        if ruling.standing and not checked and ruled and filename not in ruled:
            return Decision(ruling, STATE_ALREADY, role=role, filename=sorted(ruled)[0],
                            provenance=provenance, other=filename)
        if not checked:
            # The verdict reaches the file the card draws, the first staged; a file in a later
            # staging layer naming another file is a replacement, not that file, and stays.
            same = [p for p in found if _attribution(p.parent, p.name)[0] == filename]
            kept += [p for p in found if p not in same]
            found = same

    # What the deck actually draws from this file, so the right render is pruned: a lone `-e2`
    # is promoted to emblem1 by `find_layered`, and asking for `-e2`'s basename would miss it.
    gone = {p.resolve() for p in found} | {c.path.resolve() for c in checked}
    layered = assets_mod.find_layered(layers, ruling.code, tables)
    renders: list[str] = []
    for name, ordinal, path in layered:
        if Path(path).resolve() in gone:
            for ext in PICTURE_EXTENSIONS:
                for variant in ({}, {"full": True}, {"overlay": True}):
                    renders.append(basename_for(ruling.code, name, ordinal, ext=ext, **variant))
    image_role = IMAGE_ROLE[role]
    survivor = next((path for name, _, path in layered
                     if name == image_role and Path(path).resolve() not in gone), None)
    rule = bool(ruling.no_image) and survivor is None \
        and (ruling.code, image_role) not in set(ruled_no_image)
    return Decision(ruling, STATE_REMOVE, role=role, files=tuple(found), filename=filename,
                    provenance=provenance, renders=tuple(renders), rule_no_image=rule,
                    outranked_by=survivor if ruling.no_image else None, checked=tuple(checked),
                    under=under if checked else "", cited=phrase if checked else "",
                    kept=tuple(kept))


# --- carrying it out ---------------------------------------------------------------


def acted(decisions) -> list[Decision]:
    return [d for d in decisions if d.state == STATE_REMOVE]


def remove_files(decisions) -> list[Path]:
    """Unlink the staged files and drop their `sources.tsv` rows, per staging folder - and
    `git rm` a checked file, dropping its attribution row as a line."""
    gone: list[Path] = []
    cells: dict[Path, set[tuple[str, str]]] = {}
    rows: dict[Path, list[str]] = {}
    for decision in acted(decisions):
        for item in decision.checked:
            if item.path.exists():
                git_rm(item.path)
            rows.setdefault(item.path.parent, []).append(item.path.name)
            gone.append(item.path)
        for path in decision.files:
            if path.exists():
                path.unlink()
            gone.append(path)
            cells.setdefault(path.parent, set()).add((decision.code, decision.role))
    for directory, names in rows.items():
        drop_attribution_lines(directory, names)
    for directory, pairs in cells.items():
        infobox._drop_source_rows(directory, pairs)
    return gone


def rejected_rows(decisions, today: str) -> list[dict]:
    """The `rejected.tsv` rows, each carrying the person's own reason rather than a constant.

    A checked file removed with `git rm` gets a row of its own, keyed on the Commons file its
    attribution row names, and its evidence names the path (:data:`GIT_RM`) - `--unreject`
    reads it back from there. Where a staged file names the same Commons file, the one row says
    both went: `record_rejections` keys on *(code, role, filename)*, and two rows for one key
    would be one too many.
    """
    rows: dict[tuple[str, str, str], dict] = {}
    for decision in acted(decisions):
        reason = decision.ruling.reason or infobox.REASON_REJECTED
        for item in decision.checked:
            evidence = (f"removed {short(item.path)} {GIT_RM} (the repository's history keeps it); "
                        f"the picture matches {item.filename}, the file its "
                        f"attribution row named, at distance {item.distance:.1f}; ruled in "
                        f"{questions_mod.FILE} on {decision.code} {decision.field} under the "
                        f"{decision.cited or decision.under or SCRIPT_RULING}"
                        + (f"; {decision.ruling.evidence}" if decision.ruling.evidence else ""))
            key = (decision.code, decision.role, infobox.normalise(item.filename))
            rows.setdefault(key, {"code": decision.code, "role": decision.role,
                                  "filename": item.filename, "reason": reason,
                                  "evidence": evidence, "date": today})
        if not decision.files:
            continue
        staged = (f"removed from the {Path(decision.files[0].parent).name} staging layer"
                  + (f"; staged as: {decision.provenance}" if decision.provenance else ""))
        key = (decision.code, decision.role, infobox.normalise(decision.filename))
        if key in rows:
            rows[key]["evidence"] += f"; the staged copy {decision.files[0].name} was also {staged}"
            continue
        evidence = decision.ruling.evidence or (
            staged + f"; ruled in {questions_mod.FILE} on {decision.code} {decision.field}")
        rows[key] = {"code": decision.code, "role": decision.role,
                     "filename": decision.filename, "reason": reason,
                     "evidence": evidence, "date": today}
    return list(rows.values())


def no_image_rows(decisions, today: str) -> list[dict]:
    """The `no_image.tsv` rulings - only for the cells where nothing was left for the role.

    Every decision is considered, not only the removals: a code whose file went in an earlier
    run still has a region to rule about, and `decide` has checked the same two conditions for
    it - no layer fills the role, and no row exists yet.
    """
    return [{"code": d.code, "role": d.image_role, "reason": d.ruling.reason,
             "source": d.ruling.source,
             "#note": f"{NO_IMAGE_MARKER} {today}, on "
                      f"{d.field}: {d.filename or ', '.join(c.filename for c in d.checked)} "
                      + ("was removed and recorded in" if d.state == STATE_REMOVE else
                         "had already been removed and is recorded in")
                      + f" {infobox.REJECTED_FILE}, and no {d.image_role} picture is left "
                        "for this region"}
            for d in decisions if d.rule_no_image]


def stamp(decision: Decision, today: str) -> str:
    """What the questions row's note gains: which file went, and which tables recorded it."""
    return (f"{CARRIED} {today}: {_removed(decision)}; {infobox.REJECTED_FILE} row written"
            + ("; no_image.tsv ruling written" if decision.rule_no_image else ""))


def _removed(decision: Decision) -> str:
    """The part of a stamp that names the file - date-free, so a rerun can recognise its own."""
    parts = [f"{short(item.path)} ({item.filename}) {GIT_RM}" for item in decision.checked]
    if decision.files:
        parts.append(f"{decision.files[0].name} ({decision.filename})")
    return "removed " + " and ".join(parts)


def stamped(existing, decisions, today: str) -> list[questions_mod.Question]:
    """The questions file after the ruling: the verdict stays `reject`, the note records the act.

    A row that is not there is written - the ruling belongs in the committed table, not only in
    `data/` - and a row that is already stamped for this file is left alone, so a rerun after
    another fetch changes nothing.
    """
    by_key = {q.key: q for q in existing}
    out = list(existing)
    for decision in acted(decisions):
        note = stamp(decision, today)
        old = by_key.get(decision.key)
        if old is None:
            # `--evidence` is what the ruling rests on, so it belongs in both tables: the
            # `evidence` column of `rejected.tsv` and the note of the question it settles.
            evidence = decision.ruling.evidence
            out.append(questions_mod.Question(
                code=decision.code, field=decision.field,
                question=decision.ruling.reason,
                candidates=(decision.filename or ", ".join(c.filename for c in decision.checked),),
                source=SOURCE, opened=today,
                verdict=questions_mod.REJECT,
                note=f"{evidence}; {note}" if evidence else note))
            continue
        if _removed(decision) in old.note:
            fresh = replace(old, verdict=questions_mod.REJECT)
        else:
            fresh = replace(old, verdict=questions_mod.REJECT,
                            note=f"{old.note}; {note}" if old.note else note)
        out[out.index(old)] = fresh
    return sorted(out, key=lambda q: (q.code, q.field))


def reopened(existing, ruling: Ruling, today: str) -> list[questions_mod.Question]:
    """`--unreject`: the verdict goes back to open, and the note says when and why."""
    out = []
    for question in existing:
        if question.key != (ruling.code, ruling.field):
            out.append(question)
            continue
        note = f"{UNREJECTED} {today}: {ruling.reason}" if ruling.reason else \
            f"{UNREJECTED} {today}"
        out.append(replace(question, verdict=questions_mod.OPEN,
                           note=f"{question.note}; {note}" if question.note else note))
    return out


def unreject(ruling: Ruling, *, table: Path, notes_file: Path, today: str, apply: bool,
             old: Path | None = infobox.OLD_REJECTED_PATH, filename: str = "") -> dict:
    """Undo a discard across the three tables. Returns what it would change, or did.

    It never re-downloads: staging is the fetch's to fill, and the next `--fetch-commons` stages
    the file again now that nothing sets it aside. A checked file removed with `git rm` - the
    path a dropped row's evidence names (:data:`GIT_RM`) - it does restore, from the latest
    revision git holds it in, and its attribution row from the same revision.

    A ruling is on one picture, not a slot: where the cell has `rejected.tsv` rows for several
    files, ``filename`` names the one whose rejection is lifted, and without it the call is
    refused with the files listed - lifting one ruling must never lift another file's.
    """
    import csv
    import io

    role = role_of(ruling.field)
    image_role = IMAGE_ROLE[role]
    rows = infobox.load_rejected(table, old)
    slot = f"{ruling.code}{suffix_for(ruling.field)}."

    def in_cell(r) -> bool:
        if r["code"] != ruling.code or r["role"] != role:
            return False
        # flag2..flag5 share the role `flag` with flag1: only the row whose removed path is
        # this slot's file is this cell's.
        if _EXTRA_FLAG.match(ruling.field):
            return any(Path(m).name.startswith(slot)
                       for m in _GIT_RM_PATH.findall(r.get("evidence") or ""))
        return True
    cell = [r for r in rows if in_cell(r)]
    files = list(dict.fromkeys(r["filename"] for r in cell))
    if filename:
        if filename not in files:
            raise DiscardProblem(
                f"{ruling.code} {ruling.field}: no {infobox.REJECTED_FILE} row for {filename!r}"
                + (f"; the cell's rejected files are: {', '.join(files)}" if files else
                   "; the cell has none"))
    elif len(files) > 1:
        raise DiscardProblem(
            f"{ruling.code} {ruling.field} has {infobox.REJECTED_FILE} rows for {len(files)} "
            f"files: {', '.join(files)} - name the one to lift with --filename; lifting one "
            "ruling must not lift another file's")

    def ruled_here(r) -> bool:
        return in_cell(r) and (not filename or r["filename"] == filename)
    kept = [r for r in rows if not ruled_here(r)]
    dropped = [r for r in rows if r not in kept]
    restore = [Path(m) for r in dropped for m in _GIT_RM_PATH.findall(r.get("evidence") or "")]
    restored: list[Path] = []
    for path in restore:
        if path.exists():
            continue                     # already back: a rerun, or restored by hand
        try:
            git_revision_holding(path)
        except DiscardProblem as exc:
            raise DiscardProblem(f"cannot restore {short(path)}: {exc}")
        restored.append(path)
    if apply:
        for path in restored:
            revision = git_revision_holding(path)
            old_table = _git_show(revision, path.parent / "sources.tsv")
            git_restore(path)
            restore_attribution_line(path.parent, path.name, old_table)
    no_image_path = noimage.table_path(notes_file)
    ours = [r for r in _no_image_rows(no_image_path)
            if (r.get("code"), r.get("role")) == (ruling.code, image_role)
            and any(m in (r.get("#note") or "") for m in NO_IMAGE_MARKERS)]
    path = Path(notes_file).with_name(questions_mod.FILE)
    before = questions_mod.load(path)
    after = reopened(before, ruling, today)
    if apply:
        if dropped:
            with safewrite.text_file(table, encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=infobox.REJECTED_COLUMNS,
                                        delimiter="\t", lineterminator="\n")
                writer.writeheader()
                writer.writerows(kept)
        for marker in NO_IMAGE_MARKERS:
            noimage.drop(no_image_path, [(ruling.code, image_role)], marker)
        if after != before:
            questions_mod.write(path, after)
    return {"rejected": dropped, "no_image": ours, "restored": restored,
            "questions": [q for q in after if q.key == (ruling.code, ruling.field)]}


def _no_image_rows(path) -> list[dict]:
    import csv

    if path is None or not Path(path).exists():
        return []
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def from_questions(existing, checked: bool = False) -> list[Ruling]:
    """Every `reject` verdict on a picture field, as rulings - what `--reject` runs with no code.

    The reason comes from the row itself: its `question` is the short statement of what is wrong
    with the file (`the staged flag is the county's GAA colours, not a civic flag`), which is
    exactly what `rejected.tsv` should say, and its `note` is the fallback.
    """
    from .commons import FIELD_ROLE

    out = []
    for question in existing:
        if question.verdict != questions_mod.REJECT or not (
                question.field in FIELD_ROLE or _EXTRA_FLAG.match(question.field)):
            continue
        reason = question.question.strip() or question.note.strip()
        out.append(Ruling(code=question.code, field=question.field, reason=reason,
                          checked=checked, standing=True,
                          carried=carried_out(question.note, question.code, question.field)))
    return sorted(out, key=lambda r: (r.code, r.field))
