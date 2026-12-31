"""Writing a committed table so that a synced folder's brief lock does not cost the write.

A synced folder such as Google Drive briefly refuses a file it is uploading: on 2026-10-03
rewriting `assets/media/sources.tsv` several times a second, and then `questions.tsv`, failed with
``OSError: [Errno 22] Invalid argument`` half-way through a run. A few short waits ride that out;
anything longer is a real error and is raised.

Every writer of a table under `assets/` (and of the other committed tables) goes through here, so the
protection is one piece of code. The text is rendered first and written in one go: the open is the
step the lock refuses, and a run that fails before the write leaves the file as it was.

    safewrite.write_text(path, text, encoding="utf-8-sig")

    with safewrite.text_file(path, encoding="utf-8-sig") as handle:   # for a csv.writer
        csv.writer(handle, delimiter="\\t", lineterminator="\\n").writerows(rows)

**A table the data repo publishes (`assets/notes/`, not `held/`) refuses process text** (ruled 2026-11-17 by Jens
Nordmark (@nordmarj): "why refers to the content and its justification"): a write whose text holds a reference to
the private generator's issues (`#62`, `[i62]`, an issues or pull URL) or a link into the private repository or
claude.ai raises :class:`ProcessText`, naming the first offending lines, and nothing is written. The patterns
(`ISSUE_RX`, `PRIVATE_RX`) live here, so this module imports nothing of the project's but `datasets`;
`tests/test_safewrite.py` holds what they refuse and what they let through. In the columns of :data:`REASONS`, which
the website prints, a file path or a word of the work (:data:`WORK_RX`) is refused too.

The bytes written are those ``io.open(path, "w", encoding=..., newline=...)`` would have written:
the caller keeps its own encoding (``utf-8-sig`` for a BOM) and newline handling.
"""

from __future__ import annotations

import contextlib
import io
import re
import subprocess
import time
from pathlib import Path
from . import datasets

# Seconds to wait before each further attempt. Four retries, 7.5 s in all.
WRITE_RETRIES = (0.5, 1.0, 2.0, 4.0)

#: The generator's repositories, whose issues and files a public table may not point into: the private archive, the
#: generator's own repository (a table never points into it, even once it is public: `#why` states content, not
#: process), and the private working material's.
PRIVATE_REPOS = ("nordmarj/geo-deck-generator", "world-in-flashcards/generator", "world-in-flashcards/workshop")
PRIVATE_REPO = PRIVATE_REPOS[0]
_REPOS = "(?:" + "|".join(re.escape(r) for r in PRIVATE_REPOS) + ")"
#: An issue reference: a URL of the private repo's issues or pulls, a footnote key `[iNN]`, or a bare `#NN`.
ISSUE_RX = re.compile(
    rf"https?://github\.com/{_REPOS}/(?:issues|pull)/\d+(?:#[\w-]+)?"
    r"|\[i\d{1,3}\]"
    r"|(?<![\w&/#=?\[])#\d{1,3}(?![\w-])")
#: A link into one of those repositories or a private claude.ai page.
PRIVATE_RX = re.compile(rf"https?://(?:github\.com/{_REPOS}|claude\.ai/)[^\s,;'\"`<>]*[^\s,;.)'\"`<>]")

#: The data repo's checkout that `assets/notes/` names (`src/datasets.py`), wherever the process runs from; `held/` is
#: not published.
NOTES_ROOT = datasets.tables()
NOT_PUBLISHED = ("held",)  # held work lives outside the data repo; a stray `held/` copy in it is never published
PUBLISHED_SUFFIXES = (".tsv", ".toml", ".md")
#: How many offending lines a refusal names.
SHOWN = 5
#: A TSV's columns that never hold prose, where a reference-looking span is none: an entity's GUID (`H-922(Q+#4`),
#: a hash, a mask's quad, the OCR'd text and score, the name forms.
SKIP_COLUMNS = frozenset({"guid", "sha", "quad", "text", "names", "score"})
#: The published copies of the mirrors' indexes (`src.fetchlist`). Their addresses, titles and credits are the source's
#: own, where a `#4` is no issue reference; only these columns are this project's words, and those may hold no working
#: label either.
MIRRORS = "mirrors"
#: The columns a reader sees as a card's reasons: these name the source and the rule, never a file of this project or a
#: step of the work. Other tables still hold such words; a table is added here once it is free of them.
REASONS = {"regions.tsv": frozenset({"#why"}), "no_image.tsv": frozenset({"reason", "source", "#note"})}
#: A path or module of the generator, a command or an option, an automated reader, or a stage a picture went through.
#: An address on the web, `Jean-Claude`, `a coup was staged` and a published table's bare name are none.
WORK_RX = re.compile(
    r"file://"
    r"|(?<![\w/.:=%-])(?:reports|src|assets|data)/\w[\w./-]*"
    r"|\bsrc\.[a-z]\w*|\bconfig\.toml\b|\bdata bundle\b"
    r"|\bgeo-deck --[a-z-]+|(?<![\w-])--[a-z]+(?:-[a-z]+)+\b"
    r"|\bClaude(?:Bot|-(?:User|Web)| agents?)\b"
    r"|\b(?:the|this) packet\b|\bpacket source|\bcontact sheets?\b|\bapplier\b|\brun-C\b"
    r"|\b(?:the|its|nothing|not|already|files?|files are) staged\b"
    r"|\bstaged (?:files?|flags?|pictures?|emblems?|arms|seal)\b")
#: Every match of WORK_RX holds one of these: looked for first, since the pattern alone takes 40 s over `regions.tsv`.
WORK_WORDS = ("file://", "reports/", "src/", "src.", "assets/", "data/", "config.toml", "data bundle", "--", "Claude",
              "packet", "contact sheet", "applier", "run-C", "staged")
MIRROR_PROSE = frozenset({"why", "detail", "note", "scope", "evidence", "mapped_by", "set_aside", "status"})


class ProcessText(ValueError):
    """A published table's text holds an issue reference or a private pointer."""


def published(path) -> bool:
    """Whether ``path`` is a table the data repo publishes: a .tsv, .toml or .md under `assets/notes/`, not `held/`."""
    p = Path(path).resolve()
    try:
        rel = p.relative_to(NOTES_ROOT)
    except ValueError:
        return False
    return p.suffix in PUBLISHED_SUFFIXES and len(rel.parts) > 0 and rel.parts[0] not in NOT_PUBLISHED


def published_tables(root: Path | None = None) -> list[Path]:
    """Every committed file of the data repo (the sibling checkout `assets/notes/` names) it publishes, as paths
    under it. Listed by the data repo's own git."""
    notes = NOTES_ROOT if root is None else Path(root)
    listed = subprocess.run(["git", "-C", str(notes), "ls-files", "-z"], capture_output=True, text=True,
                            check=True).stdout
    return [notes / p for p in listed.split(chr(0)) if p and published(notes / p)]


def mirror_index(path) -> bool:
    """Whether ``path`` is a published copy of a mirror's index."""
    p = Path(path).resolve()
    return published(p) and p.relative_to(NOTES_ROOT).parts[0] == MIRRORS


def mirror_lines(text: str) -> list[tuple[int, str]]:
    """``(line number, offending span)`` for each row of a mirror index whose :data:`MIRROR_PROSE` holds an issue
    reference, a private link or a working label."""
    lines = text.split("\n")
    names = lines[0].lstrip("\ufeff").rstrip("\r").split("\t")
    at = [j for j, name in enumerate(names) if name in MIRROR_PROSE]
    out = []
    for number, line in enumerate(lines[1:], start=2):
        cells = line.split("\t")
        prose = "\t".join(cells[j] for j in at if j < len(cells))
        m = ISSUE_RX.search(prose) or PRIVATE_RX.search(prose) or LABEL_RX.search(prose)
        if m:
            out.append((number, m.group(0)))
    return out


def published_lines(path, text: str) -> list[tuple[int, str]]:
    """The process text in one published file's ``text``, each kind of file read by its own rule."""
    if mirror_index(path):
        return mirror_lines(text)
    return process_lines(text, tsv=Path(path).suffix == ".tsv", reasons=REASONS.get(Path(path).name, frozenset()))


def work_word(cell: str) -> re.Match | None:
    """The first path or word of :data:`WORK_RX` in one cell."""
    return WORK_RX.search(cell) if any(word in cell for word in WORK_WORDS) else None


def process_lines(text: str, tsv: bool = True, reasons: frozenset[str] = frozenset()) -> list[tuple[int, str]]:
    """``(line number, offending span)`` for each line of ``text`` holding an issue reference or a private
    pointer, or, in a column of ``reasons``, a path or word of :data:`WORK_RX`, in order. As a TSV (``tsv``), the
    first line is its header and the :data:`SKIP_COLUMNS` are not read."""
    lines = text.split("\n")
    skip: set[int] = set()
    read: set[int] = set()
    if tsv and lines:
        names = [name.strip() for name in lines[0].lstrip("﻿").rstrip("\r").split("\t")]
        skip = {j for j, name in enumerate(names) if name in SKIP_COLUMNS}
        read = {j for j, name in enumerate(names) if name in reasons}
    out = []
    for number, line in enumerate(lines, start=1):
        cells = line.split("\t") if tsv else [line]
        prose = "\t".join(c for j, c in enumerate(cells) if j not in skip)
        m = (ISSUE_RX.search(prose) or PRIVATE_RX.search(prose)
             or next(filter(None, (work_word(cells[j]) for j in read if j < len(cells))), None))
        if m:
            out.append((number, m.group(0)))
    return out


#: The working labels a mirror index's reason may not hold beside an issue reference or a private link: the name of a
#: batch, wave, run or phase, of a piece of research, or of who was to look. An index is published with its reasons.
LABEL_RX = re.compile(
    r"\b(?:batch|wave)[- ]?\d+\b|\brun[- ][A-Z]\b|\bphase [A-Z\d]\b"
    r"|\bresearch (?:flags?|pass|agent)\b|\(research [a-z]+\d+\)|\b[a-z]+_research\b|\bnoflag(?:_\w+)?\b"
    r"|\bowner(?:'s)? (?:look|call|pick|ruling|rulings|hand|request)\b|\bsubagent\b|\breading job\b|\bcoordinator's\b")


def refuse_reason(reason: str) -> None:
    """Raise :class:`ProcessText` where ``reason``, the text a mirror index keeps for why a page or file was stored,
    holds an issue reference, a private link or a working label. Asked before a fetch, so a refusal costs none."""
    for rx in (ISSUE_RX, PRIVATE_RX, LABEL_RX):
        m = rx.search(reason or "")
        if m:
            raise ProcessText(f"a mirror index's reason states what the page is for, never the work it was read in: "
                              f"{m.group(0)!r} in {reason!r}")


def refuse_process_text(path, text: str, whole: bool = True) -> None:
    """Raise :class:`ProcessText` where ``path`` is published and ``text`` holds process text. ``whole`` is false
    for an append, whose text has no header line of its own: the existing file's header is read for it."""
    if not published(path):
        return
    tsv = Path(path).suffix == ".tsv"
    if tsv and not whole:
        try:
            with io.open(path, encoding="utf-8-sig", newline="") as fh:
                header = fh.readline().rstrip("\r\n")
        except OSError:
            header = ""
        reasons = REASONS.get(Path(path).name, frozenset())
        found = [(n - 1, span) for n, span in process_lines(f"{header}\n{text}", reasons=reasons) if n > 1]
    else:
        found = published_lines(path, text)
    if found:
        shown = "; ".join(f"line {n}: {span!r}" for n, span in found[:SHOWN])
        more = f" (and {len(found) - SHOWN} more lines)" if len(found) > SHOWN else ""
        raise ProcessText(f"{path}: a published table may not hold an issue reference, a private pointer or a word of the work "
                          f"(#why states the content, never the development process): {shown}{more}")


def _write(path, text: str, mode: str, encoding: str, newline: str | None, sleep) -> None:
    sleep = time.sleep if sleep is None else sleep
    refuse_process_text(path, text, whole=mode == "w")
    for wait in (*WRITE_RETRIES, None):
        try:
            # `io.open`, looked up at call time: a test makes it fail and watches the retries.
            with io.open(path, mode, encoding=encoding, newline=newline) as handle:
                handle.write(text)
            return
        except OSError:
            if wait is None:
                raise
            sleep(wait)


def write_text(path, text: str, *, encoding: str = "utf-8", newline: str | None = "", sleep=None) -> None:
    """Replace ``path`` with ``text``, retrying an ``OSError`` after each of ``WRITE_RETRIES`` and
    raising the last. ``newline=""`` (the default) writes the text's line endings as they stand."""
    _write(Path(path), text, "w", encoding, newline, sleep)


def append_text(path, text: str, *, encoding: str = "utf-8", newline: str | None = "", sleep=None) -> None:
    """Append ``text`` to ``path`` under the same retries."""
    _write(Path(path), text, "a", encoding, newline, sleep)


@contextlib.contextmanager
def text_file(path, *, encoding: str = "utf-8", newline: str | None = "", mode: str = "w", sleep=None):
    """A handle to write a table to, as ``io.open(path, "w", ...)`` gave. The text collects in memory
    and is written when the block ends cleanly; an exception inside the block writes nothing."""
    buffer = io.StringIO(newline="")        # no translation here: the file's newline= decides
    yield buffer
    _write(Path(path), buffer.getvalue(), mode, encoding, newline, sleep)
