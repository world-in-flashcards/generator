"""Is a sourced flag or emblem outdated? A question for a person, raised on two kinds of evidence.

The imported set is the one to prefer where it has a file: its images were checked picture by
picture (:mod:`src.reattribute`), and it covers the name on flags that spell it out - `KANSAS`
sits under a bar that the Commons original does not have. So a Commons file replaces one only
where there is evidence the imported image is outdated, and only on a person's ruling.

The evidence, both required:

- **Wikidata and English Wikipedia's infobox agree on a current file** that is not the
  imported image's own source. Two sources maintained by different people.
- **The pictures differ** - the imported image is further than :data:`reattribute.MATCH_AT`
  from that file.

Measured on 2026-09-14 that raised 47, and looking at them is why nothing here acts alone:
about 20 were the same design differently drawn (the Swiss cantons' "matt" arms), ten were the
US states' seals against their coats of arms - a choice, not an age - and a dozen looked
genuinely older (Nauru's arms before 2020, Syria's before 2025). A picture difference says the
two differ, never which one belongs on the card.

A ruling of `replace` in `questions.tsv` is carried out by `geo-deck --replace-outdated --apply`:
the current file is fetched into `assets/media/` under the same name, its attribution row takes
the new source, licence and credit, and the note records what it replaced. Git keeps the old
image.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import unquote
from . import safewrite

REPORT_FILE = "outdated.json"
FIELD = {"flag": "flag1", "arms": "emblem1"}
SUFFIX = {"flag": "f1", "arms": "e1"}


@dataclass(frozen=True)
class Candidate:
    file: str           # the asset, e.g. "NRU-e1.png"
    code: str
    role: str           # "flag" or "arms"
    source: str         # the filename its picture was matched to
    current: str        # the file Wikidata and the infobox agree on
    distance: float | None

    @property
    def field(self) -> str:
        return FIELD[self.role]


def find(table, records, infobox_rows, decisions, thumb_of, image_of, match_at: float):
    """Every first flag or emblem slot whose picture differs from an agreed current file.

    ``thumb_of(filename)`` and ``image_of(asset)`` give comparable thumbnails or ``None``;
    ``decisions`` maps an asset to the file :mod:`src.reattribute` matched it to.
    """
    from .infobox import normalise
    from .reattribute import distance, filename_of

    boxes = {(c.code, c.role): c.infobox for c in infobox_rows}
    out: list[Candidate] = []
    for file, row in sorted(table.items()):
        stem = Path(file).stem
        role = next((r for r, s in SUFFIX.items() if stem.endswith("-" + s)), None)
        if role is None:
            continue
        code = stem[: -len(SUFFIX[role]) - 1]
        source = decisions.get(file) or filename_of(row.get("source", ""))[1]
        named = {normalise(unquote(f)) for f in getattr(records.get(code), role, ()) if f}
        shown = boxes.get((code, role), "")
        current = shown if shown and shown in named else ""
        if not current or not source or current == source:
            continue
        mine, theirs = image_of(file), thumb_of(current)
        if mine is None or theirs is None:
            continue
        gap = distance(mine, theirs)
        if gap <= match_at:
            continue
        # The current file may already be one of the region's *other* slots. Eight US states
        # carry the seal as emblem1 and the coat of arms as emblem2; comparing emblem1 alone
        # against Wikidata's coat of arms called all eight outdated.
        letter = SUFFIX[role][0]
        siblings = [f for f in table if f != file
                    and re.fullmatch(rf"{re.escape(code)}-{letter}\d+\.\w+", f)]
        if any(decisions.get(f) == current
               or (image_of(f) is not None and distance(image_of(f), theirs) <= match_at)
               for f in siblings):
            continue
        out.append(Candidate(file, code, role, source, current, round(gap, 1)))
    return out


def write_report(candidates, reports_dir: Path) -> Path:
    path = Path(reports_dir) / REPORT_FILE
    path.write_text(json.dumps([asdict(c) for c in candidates], ensure_ascii=False, indent=1),
                    encoding="utf-8")
    return path


def load_report(reports_dir: Path) -> list[Candidate]:
    path = Path(reports_dir) / REPORT_FILE
    if not path.exists():
        return []
    return [Candidate(**row) for row in json.loads(path.read_text(encoding="utf-8"))]


def question(c: Candidate) -> str:
    return (f"the imported image may be outdated: Wikidata and English Wikipedia's infobox agree "
            f"on another file, and the pictures differ (distance {c.distance}). A difference is "
            f"not proof of age - a seal against arms, a redrawing and a variant all differ too. "
            f"Candidates: the imported image's source, then the current file. Rule `replace` to "
            f"use the current file with `geo-deck --replace-outdated --apply` (it may show a "
            f"name the imported image covers), or `not-a-problem` to keep it")


def replace(assets_dir: Path, candidate: Candidate, fetched: Path, page: dict, today: str,
            reason: str = "") -> Path:
    """Put the current file in the asset's place and rewrite its attribution row.

    ``reason`` says why the old image went, where it was not outdated - a checked copy that
    arrived with its legend blanked. The note keeps :data:`DONE_MARK` either way.
    """
    import csv
    import io

    from .assets import ATTRIBUTION_FILE
    from .notedata import read_table

    assets_dir = Path(assets_dir)
    old = assets_dir / candidate.file
    new = assets_dir / (Path(candidate.file).stem + fetched.suffix.lower())
    if old.exists():
        old.unlink()
    new.write_bytes(fetched.read_bytes())

    path = assets_dir / ATTRIBUTION_FILE
    header, rows = read_table(path)
    col = {name: i for i, name in enumerate(header)}
    for row in rows:
        row += [""] * (len(header) - len(row))
        if row[col["file"]] != candidate.file:
            continue
        before = row[col["source"]] or "no source"
        row[col["file"]] = new.name
        row[col["source"]] = page["page"]
        row[col["licence"]] = page.get("licence", "")
        row[col["credit"]] = page.get("credit", "")
        why = reason or (f"was outdated; Wikidata and the infobox agree on {candidate.current}")
        row[col["note"]] = (f"replaced {today} by `geo-deck --replace-outdated` on a ruling in "
                            f"questions.tsv: the imported image ({before}) {why}")
        if "keyline" in col:
            row[col["keyline"]] = ""        # a newly sourced flag gets the keyline
    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    return new


def add_slot(assets_dir: Path, candidate: Candidate, fetched: Path, page: dict, today: str) -> Path:
    """Keep the imported image and add the current file as the role's next free slot.

    For a ruling of `both`: Ohio's seal stays emblem1 and its coat of arms becomes emblem2, the
    shape eight other states already have. Refuses rather than overwrite when no slot is free.
    """
    import csv
    import io

    from .assets import ATTRIBUTION_FILE
    from .media import ASSET_EXTENSIONS, ROLE_SLOTS, asset_basename
    from .notedata import read_table

    assets_dir = Path(assets_dir)
    media_role = "flag" if candidate.role == "flag" else "emblem"
    ext = fetched.suffix.lower().lstrip(".")
    for ordinal in range(2, ROLE_SLOTS[media_role] + 1):
        taken = any((assets_dir / asset_basename(candidate.code, media_role, ordinal, e)).exists()
                    for e in ASSET_EXTENSIONS)
        if not taken:
            break
    else:
        raise FileExistsError(f"{candidate.code} has no free {media_role} slot")
    new = assets_dir / asset_basename(candidate.code, media_role, ordinal, ext)
    new.write_bytes(fetched.read_bytes())

    path = assets_dir / ATTRIBUTION_FILE
    header, rows = read_table(path)
    row = {name: "" for name in header}
    row.update(file=new.name, source=page["page"], licence=page.get("licence", ""),
               credit=page.get("credit", ""),
               note=(f"added {today} by `geo-deck --replace-outdated` on a ruling of `both` in "
                     f"questions.tsv: {candidate.file} stays, and {candidate.current} - the file "
                     f"Wikidata and the infobox agree on - joins it"))
    rows.append([row[name] for name in header])
    rows.sort(key=lambda r: r[0] if r else "")
    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    return new


DONE_MARK = "by `geo-deck --replace-outdated`"


def already_done(table, candidate: Candidate) -> bool:
    """Has a ruling for this cell been carried out? A rerun must not do it twice.

    Replacing again would overwrite the note that records which imported image was replaced,
    and adding again would put the same coat of arms in a third slot. Any slot of the role whose
    attribution row carries this command's note means the ruling stands done.
    """
    letter = SUFFIX[candidate.role][0]
    pattern = re.compile(rf"{re.escape(candidate.code)}-{letter}\d+\.\w+")
    return any(pattern.fullmatch(name) and DONE_MARK in row.get("note", "")
               for name, row in table.items())


# A `replace` that no outdated candidate covers: the checked copy arrived with its legend blanked
# (ruled 2026-10-06 by Jens Nordmark (@nordmarj)), so no age difference will ever raise it - the
# checked copy's source is often the very file that replaces it. A person's `choices.tsv` row for
# the cell names the file.
CHOSEN_REASON = ("arrived with its legend blanked, so no mask could cover only the name; "
                 "the file a person chose for the cell in choices.tsv, {current}, replaces it")


def chosen_replacements(ruled, choices, table, field_role) -> tuple[list[tuple[str, Candidate]], list[str]]:
    """The `replace` rulings to carry out with a person's choice, and why any other cannot be.

    ``ruled`` maps ``(code, field)`` to a verdict, already narrowed to the `replace` rulings no
    outdated candidate covers; ``choices`` is :func:`commons.load_choices` (a person's rows,
    ``(code, role) -> (filename, why)``); ``table`` the checked attribution table; and
    ``field_role`` :data:`commons.FIELD_ROLE`. Returns ``(field, candidate)`` pairs, and lines
    naming each ruling left alone: no choice, no checked file in the slot, or done already.
    """
    todo, skipped = [], []
    for (code, field), verdict in sorted(ruled.items()):
        role = field_role.get(field)
        choice = choices.get((code, role)) if role else None
        stem = f"{code}-{field[0]}{field[-1]}"
        held = [name for name in table if Path(name).stem == stem]
        if not choice:
            skipped.append(f"{code} {field}: no person's choices.tsv row names the file")
        elif not held:
            skipped.append(f"{code} {field}: no checked file {stem}.* to replace")
        elif DONE_MARK in table[held[0]].get("note", ""):
            skipped.append(f"{code} {field}: done already ({held[0]})")
        else:
            todo.append((field, Candidate(held[0], code, "flag" if field.startswith("flag") else "arms",
                                          table[held[0]].get("source", ""), choice[0], None)))
    return todo, skipped
