"""Surgical writes to `assets/notes/status.toml`: change the lines that change, and nothing else.

The file is read with `tomllib` (`notedata.load_status`). Rebuilding it from the parsed data
would throw away everything a parser does not keep - every comment, and the order of any table
somebody placed by hand - and `--apply-reading` and `--fill-status` write this file many times
over, so a rewrite-the-world writer would erase every note a person left in it.

So this edits text, not data. A key whose value changes is rewritten in place; a new key is
inserted in its table, in `FIELD_GROUPS` order where that order is followed; a new table goes at
its sorted position, ahead of any comment that belongs to the table after it. Every comment,
blank line and existing order is left exactly as it was, and a write that changes nothing leaves
the file byte-identical. A small line editor rather than a comment-preserving TOML library: the
file's grammar here is two line shapes, and a library would be a dependency for that.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import safewrite

HEADER = [
    "# How complete each country's note data is, per field group.",
    "#",
    "# `todo` is the default and is never written here. `imported` means the cells came",
    "# from another deck and nobody has checked them. `checked` means a person reviewed",
    "# the group and considers it finished. `n-a` means the group does not apply.",
    "#",
    "# `geo-deck --coverage` cross-checks this against the actual file and exits non-zero",
    "# when a group is declared finished while cells are still undecided. Mark a cell that",
    "# should stay empty with '-' rather than leaving it blank; that is the whole",
    "# difference between done and not started.",
    "",
]

_TABLE = re.compile(r"^\s*\[([^\]]+)\]\s*(#.*)?$")
_KEY = re.compile(r'^(\s*)([A-Za-z0-9_-]+)(\s*=\s*)"([^"]*)"(\s*(#.*)?)$')


def _order(groups) -> dict[str, int]:
    return {g: i for i, g in enumerate(groups)}


def _tables(lines: list[str]) -> list[tuple[str, int]]:
    """``(name, header line index)`` for every table, in file order."""
    return [(m.group(1).strip(), i) for i, line in enumerate(lines) if (m := _TABLE.match(line))]


def _attached_comment_start(lines: list[str], header: int) -> int:
    """The first line of the comment block sitting directly above a table header."""
    start = header
    while start > 0 and lines[start - 1].lstrip().startswith("#"):
        start -= 1
    return start


def update(path: Path, changes: dict[str, dict[str, str]], groups=()) -> bool:
    """Set ``changes`` (``country -> {group: value}``) in the file, surgically.

    ``groups`` is the preferred key order (`FIELD_GROUPS`), used only to place a key that is new
    to its table. Returns whether the file changed. A missing file is created with `HEADER`.
    """
    path = Path(path)
    order = _order(groups)
    if path.exists():
        raw = path.read_bytes().decode("utf-8")
        newline = "\r\n" if "\r\n" in raw else "\n"
        trailing = raw.endswith(("\n", "\r\n"))
        lines = raw.splitlines()
    else:
        raw, newline, trailing, lines = None, "\n", False, list(HEADER)

    for country in sorted(changes):
        wanted = {g: v for g, v in changes[country].items() if v}
        if not wanted:
            continue
        tables = _tables(lines)
        found = [i for name, i in tables if name == country]
        if found:
            header = found[0]
            following = [i for _, i in tables if i > header]
            end = following[0] if following else len(lines)
            # The table's body is its key lines; a comment block directly above the next header
            # belongs to that table, so it bounds this one.
            end = _attached_comment_start(lines, end) if following else end
            keys = {}
            for i in range(header + 1, end):
                m = _KEY.match(lines[i])
                if m:
                    keys[m.group(2)] = i
            for group, value in wanted.items():
                if group in keys:
                    m = _KEY.match(lines[keys[group]])
                    if m.group(4) != value:
                        lines[keys[group]] = f'{m.group(1)}{group}{m.group(3)}"{value}"{m.group(5)}'
                    continue
                # A new key: before the first existing key that comes later in `groups`, else
                # after the table's last key (or right under the header of an empty table).
                later = [keys[k] for k in keys if order.get(k, len(order)) > order.get(group, len(order))]
                # Never between a key and the comment written above it: go above that comment.
                at = (max(header + 1, _attached_comment_start(lines, min(later))) if later
                      else (max(keys.values()) + 1 if keys else header + 1))
                lines.insert(at, f'{group} = "{value}"')
                keys = {k: (i + 1 if i >= at else i) for k, i in keys.items()}
                keys[group] = at
                end += 1
        else:
            block = [f"[{country}]"] + [f'{g} = "{v}"' for g, v in
                                         sorted(wanted.items(), key=lambda kv: (order.get(kv[0], len(order)), kv[0]))]
            later = [i for name, i in tables if name > country]
            if later:
                at = _attached_comment_start(lines, min(later))
                lines[at:at] = block + [""]
            else:
                while lines and lines[-1] == "":
                    lines.pop()
                lines += ([""] if lines else []) + block
                trailing = True

    text = newline.join(lines) + (newline if trailing else "")
    if raw is not None and text == raw:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    safewrite.write_text(path, text, encoding="utf-8", newline="")
    return True
