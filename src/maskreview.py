"""The masking verdicts: one per drawn picture, current exactly while the picture, its masks and its names are.

Every flag and emblem a build draws should end with a recorded masking verdict (ruled
2026-09-26 by Jens Nordmark (@nordmarj)). The full sweep happens inside the reading: the
whole-row reader already looks at every picture to judge whether it is the region's right one, so
the same look records the verdict, as a review ruling on the slot (:mod:`src.reading`):

``clean``
    The right picture, and no name of the region - or a recognisable part of it - legible on the
    question side.
``name-legible``
    Lettering naming the region can still be read; ``value`` says which and where. Queues a mask fix.
``damaged``
    The paint has visibly damaged the design. Queues a mask fix.
``kept-unmasked``
    Confirms that a ruling by hand already on record keeps this picture unmasked, and that it is
    still intended. It writes nothing where no such ruling exists.

A reader records verdicts; it never edits `masks.tsv`. A wrong or outdated picture takes the
picture ``question`` as well.

The table
---------

::

    assets/notes/mask_review.tsv    sha, mask, names, asset, file, verdict, reviewer, date, #note

- ``sha`` - :func:`src.textmask.source_sha` of the source, as `masks.tsv` keys it.
- ``mask`` - the first 16 hex of the SHA-256 of :func:`src.textmask.fingerprint` over the painted
  quads; empty where nothing is painted. ``MASK_VERSION`` is inside the fingerprint, so a paint-rule
  change makes the verdict stale too.
- ``names`` - the first 16 hex of the SHA-256 of the card's sorted :func:`src.maskcheck.name_forms`:
  whether *this* name is legible does not survive a rename, and it covers an SVG's `<text>`
  redaction, which depends on the names.
- ``asset`` - the deck basename (``KE-12-e1``): the code and slot, and what separates the three
  source files two cards share.
- ``file`` - the source path, for a reader. ``reviewer`` - who looked: an agent's reading, or a
  person as ``Jens Nordmark (@nordmarj)``. ``date`` - absolute. ``#note`` - what was seen, and the fix or
  ruling it points to.

**A verdict is current exactly while ``sha``, ``mask`` and ``names`` match** the picture a build
draws for its ``asset``. Rows accumulate: a row that no longer matches is kept and **marked** in
``#note`` (``stale since <date>: <what changed>``), never deleted, so a re-run re-looks only at
what changed.

**The card's names** are the note's ``placeEng`` and ``placeOri`` - what the card shows, the reading's
own corrections included, since a reading may correct a name on the same visit and the verdict is
about the name the card will carry. A caller comparing against these keys must pass the same list.

The checks other commands wire in:

- `--check-masks` (:func:`gate`, :func:`gate_lines`): a current ``name-legible`` or ``damaged``
  verdict is a defect and holds the exit at 1 while one stands; every drawn picture with no current
  verdict is reported, and fails the check only with the opt-in `--require-review`; the miss rate -
  current ``name-legible`` verdicts on pictures the check found nothing on - goes into
  `reports/mask_check.json`'s ``review``.
- `--prepare-assets`: each `reports/assets.json` row gains ``review`` (:func:`state_of`), and the run
  prints :func:`summary_line`. It never changes the exit: the ordinary build does not refuse an
  unreviewed picture.

Both build their keys with :func:`picture` from what they already hold, never a second
:func:`drawn` (which re-walks every layer).

    uv run python -m src.maskreview --missing [ISO3 ...]     # drawn pictures with no current verdict
    uv run python -m src.maskreview --fixes                  # the fixes the current verdicts queue
"""

from __future__ import annotations

import collections
import csv
import hashlib
import io
from dataclasses import dataclass
from pathlib import Path

from . import textmask
from . import safewrite
from . import datasets

FILE = "mask_review.tsv"
COLUMNS = ("sha", "mask", "names", "asset", "file", "verdict", "reviewer", "date", "#note")
CLEAN, NAME_LEGIBLE, DAMAGED, KEPT_UNMASKED = "clean", "name-legible", "damaged", "kept-unmasked"
VERDICTS = (CLEAN, NAME_LEGIBLE, DAMAGED, KEPT_UNMASKED)
DEFECTS = (NAME_LEGIBLE, DAMAGED)
STALE_MARK = "stale since"
# Every slot a card can draw a picture in, and the (role, ordinal) the assets layer gives it.
SLOTS = {**{f"flag{n}": ("flag", n) for n in range(1, 6)}, "emblem1": ("emblem", 1), "emblem2": ("emblem", 2)}
FIELD_OF = {v: k for k, v in SLOTS.items()}


class ReviewError(ValueError):
    pass


@dataclass(frozen=True)
class Drawn:
    """One picture a card draws, with everything its verdict is keyed on."""

    code: str
    field: str
    asset: str           # the deck basename less `.png`: `KE-12-e1`
    file: str            # the source path, relative to the working directory where it can be
    sha: str
    mask: str
    names: str
    kept_by_hand: bool = False    # masks.tsv holds a ruling by hand keeping it unmasked

    @property
    def key(self) -> tuple[str, str, str, str]:
        return (self.asset, self.sha, self.mask, self.names)


def path_for(notes_file: Path | None) -> Path | None:
    return Path(notes_file).with_name(FILE) if notes_file else None


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def mask_key(quads) -> str:
    """The ``mask`` column: a digest of :func:`textmask.fingerprint`, or empty where nothing is painted."""
    text = textmask.fingerprint(quads)
    return _digest(text) if text else ""


def names_key(names, vocab=None) -> str:
    """The ``names`` column: a digest of the card's sorted :func:`maskcheck.name_forms`."""
    from .maskcheck import name_forms

    return _digest("\n".join(sorted(name_forms([n for n in names if n], vocab))))


def _shown(path: Path) -> str:
    """A path as the committed tables and the reports write one (`datasets.label`)."""
    return datasets.label(path)


def kept_by_hand(rows_for_sha: list[dict]) -> bool:
    """Does `masks.tsv` hold a ruling by hand keeping this picture unmasked? A row whose note says it
    is kept (:data:`maskcheck.KEPT`), and nothing else.

    **A box turned off by hand is not a keep** (2026-09-30). It rules on that box - a motto, a
    country's name, paint that damaged the ring - and says nothing about the name elsewhere on the
    picture. Counting it would read 819 pictures as kept, 346 of them still painted, among them Hong
    Kong's emblem, whose `香港` is masked by hand beside two legend boxes turned off (measured
    2026-09-30). Every ruled keep carries a keep note.

    **Nor is a row that paints** (ruled 2026-11-19 by Jens Nordmark (@nordmarj)): a painting row whose note says
    another line is "left whole" rules on that line, not the picture (:func:`maskcheck.keeps_whole`)."""
    from .maskcheck import keeps_whole

    return any(keeps_whole(row) for row in rows_for_sha)


def picture(code: str, role: str, ordinal: int, path: Path, sha: str, painted, names: str,
            rows_for_sha=()) -> Drawn | None:
    """One drawn picture's :class:`Drawn`, from what a caller drawing it already holds: the source's
    ``sha``, the quads it paints (:func:`textmask.for_source`), the card's :func:`names_key` and the
    file's `masks.tsv` rows. None for a slot no verdict is kept on. `--prepare-assets` and
    `--check-masks` build their keys here, so a verdict they look up is keyed as :func:`drawn` keys it."""
    from .assets import deck_basename

    fld = FIELD_OF.get((role, ordinal))
    if fld is None:
        return None
    return Drawn(code, fld, deck_basename(code, role, ordinal).rsplit(".", 1)[0], _shown(path), sha,
                 mask_key(tuple(painted)), names, kept_by_hand(list(rows_for_sha)))


def rows_by_sha(masks_path: Path | None) -> dict[str, list[dict]]:
    """`masks.tsv`'s rows grouped by source sha, for :func:`kept_by_hand`."""
    by_sha: dict[str, list[dict]] = collections.defaultdict(list)
    if masks_path is not None and Path(masks_path).exists():
        for row in textmask.read_rows(Path(masks_path)):
            by_sha[row.get("sha", "").strip()].append(row)
    return by_sha


def drawn(layers, names_of: dict[str, list[str]], masks_path: Path | None, vocab=None,
          tables=None) -> dict[tuple[str, str], Drawn]:
    """``(code, field) -> Drawn`` for every picture the build draws for these regions.

    ``names_of`` maps each code to the card's names (:func:`card_names`)."""
    from .assets import find_layered

    masks = textmask.load(masks_path)
    by_sha = rows_by_sha(masks_path)
    out = {}
    for code in sorted(names_of):
        names = names_key(names_of[code], vocab)
        for role, ordinal, path in find_layered(layers, code, tables):
            sha = textmask.source_sha(path)
            d = picture(code, role, ordinal, path, sha, masks.get(sha, ()), names, by_sha.get(sha, []))
            if d is not None:
                out[(code, d.field)] = d
    return out


NAME_FIELDS = ("placeEng", "placeOri")


def card_names(notes_path: Path, codes, rulings=()) -> dict[str, list[str]]:
    """The names each card shows: its `placeEng` and `placeOri` in the master file - or, where a
    reading's own `value` ruling on the same visit gives one, that one, since the verdict is about
    the name the card will carry."""
    from . import notedata

    header, rows = notedata.read_table(notes_path)
    at = {h: i for i, h in enumerate(header)}
    proposed = {(r.code, r.field): r.value for r in rulings
                if r.field in NAME_FIELDS and r.ruling in ("value", "fill", "correct") and r.value}
    want = set(codes)
    out = {}
    for row in rows:
        code = row[0].strip() if row else ""
        if code in want:
            row = row + [""] * (len(header) - len(row))
            out[code] = [proposed.get((code, f), row[at[f]]) for f in NAME_FIELDS]
    return out


def vocabulary(types_file: Path | None):
    """The type-word vocabulary `--check-masks` folds names with (`english.vocabulary`)."""
    from . import english, notedata

    return english.vocabulary(notedata.load_types(types_file))


# ---------------------------------------------------------------------------- the table

def load(path: Path | None) -> list[dict[str, str]]:
    """Every verdict, stale ones included, in file order; every problem at once."""
    if path is None or not Path(path).exists():
        return []
    with io.open(path, encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    out, problems = [], []
    for n, row in enumerate(rows, start=2):
        row = {c: (row.get(c) or "").strip() for c in COLUMNS}
        if not any(row.values()):
            continue
        if not row["sha"] or not row["asset"] or not row["names"]:
            problems.append(f"line {n}: no sha, asset or names - a verdict is keyed on them")
        if row["verdict"] not in VERDICTS:
            problems.append(f"line {n}: verdict {row['verdict']!r} is not one of {', '.join(VERDICTS)}")
        out.append(row)
    if problems:
        raise ReviewError(f"{path}: " + "; ".join(problems))
    return out


def write(path: Path, rows: list[dict]) -> None:
    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows({c: " ".join(str(r.get(c, "")).split()) for c in COLUMNS} for r in rows)


def _key(row: dict) -> tuple[str, str, str, str]:
    return (row["asset"], row["sha"], row["mask"], row["names"])


def what_changed(row: dict, picture: Drawn) -> str:
    changed = [what for what, a, b in (("picture", row["sha"], picture.sha), ("masks", row["mask"], picture.mask),
                                       ("names", row["names"], picture.names)) if a != b]
    return "/".join(changed)


def mark_stale(rows: list[dict], pictures: dict[tuple[str, str], Drawn], today: str) -> int:
    """Mark in place every unmarked row whose asset is drawn with another sha, mask or names."""
    by_asset = {d.asset: d for d in pictures.values()}
    marked = 0
    for row in rows:
        d = by_asset.get(row["asset"])
        if d is None or _key(row) == d.key or STALE_MARK in row["#note"]:
            continue
        mark = f"{STALE_MARK} {today}: {what_changed(row, d)} changed"
        row["#note"] = f"{row['#note']}; {mark}" if row["#note"] else mark
        marked += 1
    return marked


def append(path: Path, new: list[dict], pictures: dict[tuple[str, str], Drawn] | None = None,
           today: str = "") -> int:
    """Add verdicts - never rewriting or deleting one - and mark the rows they make stale."""
    rows = load(path) + [{c: str(r.get(c, "")) for c in COLUMNS} for r in new]
    if pictures:
        mark_stale(rows, pictures, today)
    write(path, rows)
    return len(new)


def current(rows: list[dict], pictures: dict[tuple[str, str], Drawn]) -> dict[tuple[str, str], dict]:
    """``(code, field) -> the verdict that holds``: the last row on the picture's exact key."""
    by_key: dict[tuple, dict] = {}
    for row in rows:
        by_key[_key(row)] = row
    return {k: by_key[d.key] for k, d in pictures.items() if d.key in by_key}


def by_asset(rows: list[dict]) -> dict[str, list[dict]]:
    """The verdicts grouped by ``asset``, in file order: what :func:`state_of` looks in, built once
    for a whole deck rather than scanning every row per picture."""
    out: dict[str, list[dict]] = collections.defaultdict(list)
    for row in rows:
        out[row["asset"]].append(row)
    return out


def state_of(rows, picture: Drawn) -> str:
    """``current:<verdict>``, ``stale:<what changed>`` or ``none`` - the `review` field
    `--prepare-assets` adds to each `reports/assets.json` row. ``rows`` is the table, or
    :func:`by_asset` of it."""
    last_current, last_any = None, None
    for row in (rows.get(picture.asset, ()) if isinstance(rows, dict) else rows):
        if row["asset"] != picture.asset:
            continue
        last_any = row
        if _key(row) == picture.key:
            last_current = row
    if last_current is not None:
        return f"current:{last_current['verdict']}"
    if last_any is not None:
        return f"stale:{what_changed(last_any, picture)}"
    return "none"


def missing(rows: list[dict], pictures: dict[tuple[str, str], Drawn]) -> list[Drawn]:
    """The drawn pictures with no current verdict - never reviewed, or changed since."""
    held = current(rows, pictures)
    return [d for k, d in sorted(pictures.items()) if k not in held]


def summary_line(rows: list[dict], pictures: dict[tuple[str, str], Drawn]) -> str:
    """The line `--prepare-assets` prints: *N pictures with no current verdict (M stale: ...)*."""
    index = by_asset(rows)
    states = [state_of(index, d) for d in pictures.values()]
    stale = collections.Counter(s.split(":", 1)[1] for s in states if s.startswith("stale:"))
    gaps = sum(1 for s in states if not s.startswith("current:"))
    detail = ", ".join(f"{n} {what} changed" for what, n in sorted(stale.items()))
    return (f"{gaps} of {len(states)} pictures with no current verdict"
            + (f" ({sum(stale.values())} stale: {detail})" if stale else ""))


def defects(rows: list[dict], pictures: dict[tuple[str, str], Drawn]) -> list[dict]:
    """The current `name-legible` or `damaged` verdicts - what `--check-masks` counts as defects.
    A mask fix changes the fingerprint, so the verdict goes stale and asks for a re-look."""
    return [r for r in current(rows, pictures).values() if r["verdict"] in DEFECTS]


def check_exit(rows: list[dict], pictures: dict[tuple[str, str], Drawn], require_review: bool = False) -> int:
    """`--check-masks`' rule: 1 while a current defect verdict stands, or - with the opt-in
    ``require_review`` - while any drawn picture has no current verdict; else 0."""
    if defects(rows, pictures):
        return 1
    if require_review and missing(rows, pictures):
        return 1
    return 0


class Reviews:
    """The verdict keys of the pictures a pass draws, built as it draws them.

    `--prepare-assets` and each `--check-masks` process hold the source, its sha and its painted
    quads already; :meth:`picture` adds the card's names and its keep rows and records the
    :class:`Drawn`, so the gate needs no second walk of the layers."""

    def __init__(self, names_of: dict[str, list[str]], vocab=None, masks_by_sha=None, rows=None):
        self.names_of = names_of
        self.vocab = vocab
        self.masks_by_sha = masks_by_sha if masks_by_sha is not None else {}
        self.rows = rows
        self.pictures: dict[tuple[str, str], Drawn] = {}
        self._names: dict[str, str] = {}
        self._index = None

    @classmethod
    def for_config(cls, cfg, codes, with_rows: bool = True) -> "Reviews":
        return cls(card_names(cfg.notes_file, codes), vocabulary(cfg.types_file),
                   rows_by_sha(textmask.table_path(cfg.notes_file)),
                   load(path_for(cfg.notes_file)) if with_rows else None)

    def picture(self, code: str, role: str, ordinal: int, path: Path, painted, sha: str | None = None) -> Drawn | None:
        if code not in self._names:
            self._names[code] = names_key(self.names_of.get(code, []), self.vocab)
        sha = sha or textmask.source_sha(path)
        d = picture(code, role, ordinal, path, sha, painted, self._names[code], self.masks_by_sha.get(sha, []))
        if d is not None:
            self.pictures[(code, d.field)] = d
        return d

    def state(self, code: str, role: str, ordinal: int, path: Path, painted, sha: str | None = None) -> str:
        """:func:`state_of` the picture, or ``""`` for a slot no verdict is kept on."""
        d = self.picture(code, role, ordinal, path, painted, sha)
        if d is None:
            return ""
        if self._index is None:
            self._index = by_asset(self.rows or [])
        return state_of(self._index, d)

    def summary(self) -> str:
        return summary_line(self.rows or [], self.pictures)


RENDER_KEYS = "review_keys.json"   # beside the renders in build/media: what each was drawn under


def write_render_keys(build_media: Path, pictures: dict[tuple[str, str], Drawn]) -> Path:
    """Record, beside the renders, the verdict key each question-side render in `build/media` was
    drawn under - merged, so a run over some countries keeps the others' entries.

    **Why**: a verdict is keyed on the masks in `masks.tsv`, but a reader judges the render in
    `build/media`, which may be older than those masks. On 2026-10-03 renders from 2026-09-27 drew a
    `damaged` verdict on Panamá Oeste's emblem and a `name-legible` one on Bocas del Toro's flag, keyed
    on hand rows of 2026-10-02 the renders did not yet show; rebuilt, both pictures were clean. A packet
    builder asks :func:`render_stale` before
    showing a render, and a stale one is rebuilt (`--prepare-assets ISO3`) rather than judged."""
    import json

    path = Path(build_media) / RENDER_KEYS
    keys = {}
    if path.exists():
        try:
            keys = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            keys = {}
    for d in pictures.values():
        keys[d.asset] = {"sha": d.sha, "mask": d.mask, "names": d.names}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(sorted(keys.items())), indent=0), encoding="utf-8")
    return path


_RENDER_KEYS_READ: dict[Path, tuple] = {}


def render_stale(build_media: Path, d: Drawn) -> bool:
    """Does the render of ``d`` in ``build_media`` predate its current key - drawn from another
    source, other masks or other names, or recorded by no `--prepare-assets` at all? A verdict
    recorded on such a render would be keyed on masks the reader never saw (:func:`write_render_keys`)."""
    import json

    path = Path(build_media) / RENDER_KEYS
    if not path.exists():
        return True
    st = path.stat()
    stamp = (st.st_mtime_ns, st.st_size)
    if _RENDER_KEYS_READ.get(path, (None,))[0] != stamp:
        _RENDER_KEYS_READ[path] = (stamp, json.loads(path.read_text(encoding="utf-8")))
    entry = _RENDER_KEYS_READ[path][1].get(d.asset)
    return entry != {"sha": d.sha, "mask": d.mask, "names": d.names}


def plain(d: Drawn) -> dict:
    """A :class:`Drawn` as data a process pool can hand back; :func:`from_plain` inverts it."""
    from dataclasses import asdict

    return asdict(d)


def from_plain(items) -> dict[tuple[str, str], Drawn]:
    return {(x["code"], x["field"]): Drawn(**x) for x in items}


GATE_NAMED = 20    # how many pictures a gate line names before it says "..."
# A defect verdict on a picture nothing paints: no mask made it, and no mask fixes it (2026-10-05).
# Eight US seals and Paraguay's arms were judged `damaged` - the ring legend blanked whole - and
# queued as mask fixes, but their masks.tsv rows paint nothing: the geosiwk PNGs arrived with the
# legend already removed. The fix is the picture (an unredacted original, masked to the name).
SOURCE_DEFECT = "nothing is painted: the source itself, a picture question rather than a mask fix"


def source_defect(verdict: str, painted: bool) -> bool:
    """A `damaged` verdict on a picture nothing paints: the damage is in the source. A `name-legible`
    one with nothing painted is only a name nobody has masked yet - or a keep a person is asked to rule
    on - and is not labelled (labelling it called eleven such pictures source defects on 2026-10-05)."""
    return verdict == DAMAGED and not painted


def gate(rows: list[dict], pictures: dict[tuple[str, str], Drawn], found: set[str] | None = None,
         require_review: bool = False) -> dict:
    """What `--check-masks` records of the verdicts, as plain data for `reports/mask_check.json`:

    - ``defects`` - the current `name-legible` and `damaged` verdicts; each holds the exit at 1;
    - ``no_current_verdict`` - every drawn picture without one, with its :func:`state_of`; the exit
      only with ``require_review``, an opt-in gate;
    - ``misses`` - the **miss rate**: pictures whose current verdict is `name-legible` while the check
      found nothing on them. ``found`` is the deck basenames, less `.png`, the check read the name
      on, in any place - painted, unpainted, ruled; None where the check did not read (no misses).
    """
    index = by_asset(rows)
    held = current(rows, pictures)
    named = sorted(r["asset"] for r in held.values() if r["verdict"] == NAME_LEGIBLE)
    misses = [a for a in named if found is not None and a not in found]
    return {"pictures": len(pictures),
            "current": len(held),
            "defects": [{"asset": r["asset"], "file": r["file"], "verdict": r["verdict"], "reviewer": r["reviewer"],
                         "date": r["date"], "note": r["#note"], "painted": bool(r["mask"])}
                        for r in sorted(defects(rows, pictures), key=lambda r: r["asset"])],
            "no_current_verdict": [{"asset": d.asset, "file": d.file, "review": state_of(index, d)}
                                   for d in missing(rows, pictures)],
            "summary": summary_line(rows, pictures),
            "name_legible": len(named),
            "misses": misses,
            "miss_rate": round(len(misses) / len(named), 3) if (named and found is not None) else None,
            "require_review": require_review,
            "exit": check_exit(rows, pictures, require_review)}


def gate_lines(report: dict) -> list[str]:
    """The lines `--check-masks` prints of :func:`gate`'s report."""
    out = [f"masking verdicts: {report['current']} of {report['pictures']} pictures hold a current one; "
           f"{len(report['defects'])} current defect verdict(s)",
           f"  {report['summary']}" + ("" if report["require_review"] else " - reported; --require-review makes "
                                                                            "them fail the check")]
    for d in report["defects"]:
        out.append(f"  verdict {d['verdict']:<13} {d['asset']:<20} {d['file']} ({d['reviewer']}, {d['date']})"
                   + (f" - {SOURCE_DEFECT}" if source_defect(d["verdict"], d.get("painted", True)) else ""))
    if report["require_review"]:
        for d in report["no_current_verdict"][:GATE_NAMED]:
            out.append(f"  no verdict    {d['asset']:<20} {d['review']}")
        if len(report["no_current_verdict"]) > GATE_NAMED:
            out.append(f"  ... and {len(report['no_current_verdict']) - GATE_NAMED} more in the report")
    if report["miss_rate"] is not None:
        out.append(f"  missed by the check: {len(report['misses'])} of {report['name_legible']} pictures a "
                   f"current verdict calls name-legible ({report['miss_rate']:.0%})"
                   + (f": {', '.join(report['misses'][:GATE_NAMED])}" if report["misses"] else ""))
    return out


def main(argv: list[str] | None = None) -> int:
    import argparse

    from . import notedata
    from .config import RunConfig

    ap = argparse.ArgumentParser(prog="python -m src.maskreview", description=__doc__.split("\n\n")[0])
    ap.add_argument("--config", default="config.toml")
    ap.add_argument("--missing", nargs="*", metavar="ISO3", help="drawn pictures with no current verdict")
    ap.add_argument("--fixes", action="store_true", help="the mask fixes the current verdicts queue")
    args = ap.parse_args(argv)
    import sys

    if hasattr(sys.stdout, "reconfigure"):      # a note quoting Arabic or Georgian must not kill the listing
        sys.stdout.reconfigure(errors="backslashreplace")
    cfg = RunConfig.load(Path(args.config))
    rows = load(path_for(cfg.notes_file))
    _, table = notedata.read_table(cfg.notes_file)
    codes = [r[0].strip() for r in table if r and r[0].strip()
             and (not args.missing or notedata.country_of(r[0].strip()) in args.missing)]
    pictures = drawn(cfg.asset_layers, card_names(cfg.notes_file, codes), textmask.table_path(cfg.notes_file),
                     vocabulary(cfg.types_file))
    if args.fixes:
        for r in defects(rows, pictures):
            print(f"{r['verdict']:13} {r['asset']:14} {r['file']}  - "
                  + (f"[{SOURCE_DEFECT}] " if source_defect(r["verdict"], bool(r["mask"])) else "") + r["#note"][:120])
    if args.missing is not None:
        gaps = missing(rows, pictures)
        print(summary_line(rows, pictures))
        for iso3, n in sorted(collections.Counter(notedata.country_of(d.code) for d in gaps).items(),
                              key=lambda kv: (-kv[1], kv[0])):
            print(f"  {iso3} {n}")
        for d in gaps[:200]:
            print(f"  {d.asset} {state_of(rows, d)} {d.file}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
