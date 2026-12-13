"""Mask rows proposed from what the check read, for a person to look at before anything is painted.

`geo-deck --check-masks` reads every picture three ways - as drawn, its outer ring unrolled about
the centre (*polar*), and enlarged in tiles - and reports where the card's own name is still legible.
`--detect-text` reads only the first way, so a name round a seal's ring or along a curling scroll is
found by the check and boxed by nobody: on 2026-10-02, 111 pictures were reviewed `name-legible`,
about half of them on rings and scrolls, and 119 `damaged`, most by a box holding more than the name.
This turns both into **proposals**, never into paint:

- **add** - a finding that spells (or is part of) the card's name where nothing paints it: the
  stretch of the line that holds the name (by its letters' share of the reading), as guide points
  along the lettering - a polar finding's arc chain, or a straight finding's mid-line - fitted with
  :func:`src.bandfit.fit` to the letters' own pixels. Where the fit finds no letters, the band is the
  guide itself at the line's height (``method`` = ``guide``), which a reviewer should look at closest.
- **recut** - a painted straight box on a picture reviewed `damaged` whose recorded text holds the
  name and other words: the box cut to the name's span (:func:`src.maskcheck.cut_line`), the way
  `--detect-text` narrows a line it reads today.

Each proposal is drawn on ``reports/mask_proposals/`` beside the unmasked picture. Accepting writes it
into `assets/notes/masks.tsv` with the reviewer's name and "by hand" in its note, so `--reread-text`
leaves it alone; a recut also turns its old row off as superseded. Nothing here is the build.

    uv run python -m src.maskpropose --propose            # from reports/mask_check.json
    uv run python -m src.maskpropose --recut              # damaged rows, from mask_review.tsv
    uv run python -m src.maskpropose --accept P0001 P0007 --by "Jens Nordmark (@nordmarj)"
    uv run python -m src.maskpropose --accept-all --except P0003 --by "..."
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .text import fold_tight
from . import safewrite
from . import datasets

REPORT = Path("reports/mask_check.json")
PROPOSALS = Path("reports/mask_proposals.tsv")
PREVIEWS = Path("reports/mask_proposals")
MASKS = datasets.resolve("assets/notes/masks.tsv")
REVIEW = datasets.resolve("assets/notes/mask_review.tsv")
COLUMNS = ("id", "action", "sha", "file", "asset", "line", "quad", "text", "method", "finding", "#note")

TAKE_KINDS = ("spells", "part")           # a finding that only resembles the name is a person's call
TAKE_WHERE = ("no-box", "unpainted-box")  # nothing paints it; `ruled` and `painted*` are left alone
VARIANT_RANK = {"polar": 0, "plain": 1, "tiles": 2}
SAME_PLACE = 0.5        # a finding mostly inside one already proposed for the asset is the same lettering
SEARCH_SHARE = 0.75     # the fit searches this share of the line's height either side of the guide
SEARCH_MIN, SEARCH_MAX = 0.02, 0.10
GUIDE_HALF_SHARE = 0.6  # the fallback band's half-width, as a share of the line's height
GUIDE_HALF_MAX = 0.04   # ... and never more than this share of the picture's height
PROPOSED_KIND = "proposed"
RECREATE = "recreate"
# A recreation that keeps the painted rows its bands do not cover: the recognisers read one script,
# so a recreation fitted to a Latin name dropped the hand rows over the same name in Arabic, Telugu
# or Devanagari (7 of the 21 recreations rejected on 2026-10-02 failed only that way).
RESHAPE = "reshape"
UNMASKED_REPORT = Path("reports/mask_check_unmasked.json")


@dataclass(frozen=True)
class Proposal:
    id: str
    action: str          # add | recut
    sha: str
    file: str
    asset: str
    line: int            # recut: the masks.tsv line it replaces (1 = header); add: 0
    quad: str            # as masks.tsv writes it
    text: str
    method: str          # fit | guide | cut
    finding: str
    note: str

    def row(self) -> list[str]:
        return [self.id, self.action, self.sha, self.file, self.asset, str(self.line), self.quad,
                self.text, self.method, self.finding, self.note]


# ---------------------------------------------------------------------------- geometry

def name_span(reading: str, form: str) -> tuple[float, float]:
    """The share ``(a, b)`` of a reading that holds the name ``form`` (folded), by letter count;
    the whole line where the form is not in it whole."""
    folded = fold_tight(reading)
    at = folded.find(form) if form else -1
    if at < 0 or not folded:
        return 0.0, 1.0
    return at / len(folded), (at + len(form)) / len(folded)


def _centre(quad) -> tuple[float, float]:
    return sum(quad[0::2]) / 4, sum(quad[1::2]) / 4


def _height(quad) -> float:
    p = [(quad[i], quad[i + 1]) for i in range(0, 8, 2)]
    return (math.dist(p[0], p[3]) + math.dist(p[1], p[2])) / 2


def guide_of(finding: dict, span: tuple[float, float], size=(1.0, 1.0)) -> tuple[list[tuple[float, float]], float]:
    """Guide points along the name's stretch of a finding's line (picture fractions), and the
    line's height (a fraction of the picture's height, near enough for a search width).

    A polar finding carries its arc as a chain of short quads in reading order; a straight one,
    its four corners (top left, top right, bottom right, bottom left, as the reader saw it) - unless
    the reader turned the line a quarter to read it (`maskcheck.rectify`, a line running down a
    ring), when the line runs from the first corner towards the fourth. ``size`` is the picture's
    (width, height) in pixels, which decides which side is the long one."""
    a, b = span
    w, h = size
    chain = [tuple(q) for q in finding.get("arc") or ()]
    if chain:
        n = len(chain)
        lo, hi = max(0, int(math.floor(a * n))), min(n, max(int(math.ceil(b * n)), int(math.floor(a * n)) + 1))
        part = chain[lo:hi]
        points = [_centre(q) for q in part]
        if len(points) == 1:
            q = part[0]
            left = ((q[0] + q[6]) / 2, (q[1] + q[7]) / 2)
            right = ((q[2] + q[4]) / 2, (q[3] + q[5]) / 2)
            points = [left, points[0], right]
        height = sum(_height(q) for q in part) / len(part)
        return points, height
    q = finding["quad"]
    p = [(q[i], q[i + 1]) for i in range(0, 8, 2)]
    px = [(x * w, y * h) for x, y in p]
    along = max(math.dist(px[0], px[1]), math.dist(px[3], px[2]))
    across = max(math.dist(px[0], px[3]), math.dist(px[1], px[2]))
    if along >= 2 and across / along >= 1.5:
        # turned a quarter: the line runs p0 -> p3 (and p1 -> p2), its thickness is p0 -> p1
        p = [p[0], p[3], p[2], p[1]]
        along, across = across, along
    start, end, end_low, start_low = p
    def mid(t):
        top = (start[0] + (end[0] - start[0]) * t, start[1] + (end[1] - start[1]) * t)
        bottom = (start_low[0] + (end_low[0] - start_low[0]) * t, start_low[1] + (end_low[1] - start_low[1]) * t)
        return (top[0] + bottom[0]) / 2, (top[1] + bottom[1]) / 2
    return [mid(a), mid((a + b) / 2), mid(b)], across / h


def band_along(points, half: float):
    from .maskband import Band

    return Band.of((x, y, half) for x, y in points)


def fit_band(pixels, points, height: float):
    """The band fitted to the letters along ``points``; the guide itself where no letters are found."""
    from . import bandfit

    search = min(SEARCH_MAX, max(SEARCH_MIN, SEARCH_SHARE * height))
    try:
        band, _ = bandfit.fit(pixels, points, search=search)
        return band, "fit"
    except (SystemExit, Exception):   # noqa: BLE001 - no letters along the guide, or too few points
        return band_along(points, min(GUIDE_HALF_MAX, max(0.004, GUIDE_HALF_SHARE * height))), "guide"


def _bbox(shape) -> tuple[float, float, float, float]:
    if hasattr(shape, "bounds"):
        return shape.bounds()
    xs, ys = shape[0::2], shape[1::2]
    return min(xs), min(ys), max(xs), max(ys)


def overlap(a, b) -> float:
    """Share of box ``a`` inside box ``b`` (bounding boxes)."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    area = (a[2] - a[0]) * (a[3] - a[1])
    return max(0.0, w) * max(0.0, h) / area if area > 0 else 0.0


# ---------------------------------------------------------------------------- choosing

def candidates(findings, anywhere: bool = False) -> list[dict]:
    """The findings worth a proposal, best first per asset: spells before part, polar before plain
    before tiles, then by score; later ones lying mostly where an earlier one does are dropped.
    ``anywhere`` takes a finding whatever the table paints there (a recreation reads the picture
    unmasked, so every finding lies under its old paint)."""
    take = [f for f in findings if f.get("kind") in TAKE_KINDS and (anywhere or f.get("where") in TAKE_WHERE)
            and f.get("variant") != "table"]
    take.sort(key=lambda f: (f["asset"], TAKE_KINDS.index(f["kind"]), VARIANT_RANK.get(f["variant"], 9),
                             -float(f.get("score") or 0)))
    out, kept = [], {}
    for f in take:
        box = _bbox(_finding_shape(f))
        if any(overlap(box, other) >= SAME_PLACE or overlap(other, box) >= SAME_PLACE
               for other in kept.get(f["asset"], [])):
            continue
        kept.setdefault(f["asset"], []).append(box)
        out.append(f)
    return out


def _finding_shape(f) -> tuple[float, ...]:
    chain = f.get("arc") or ()
    if chain:
        xs = [v for q in chain for v in q[0::2]]
        ys = [v for q in chain for v in q[1::2]]
        return (min(xs), min(ys), max(xs), min(ys), max(xs), max(ys), min(xs), max(ys))
    return tuple(f["quad"])


# ---------------------------------------------------------------------------- pictures

def unmasked_pixels(source: Path, scratch: Path):
    """The source at the deck's size, unmasked and without its keyline - the pixels a mask's
    fractions are laid on."""
    import numpy as np
    from PIL import Image

    from . import assets

    target = scratch / (Path(source).stem + ".png")
    assets.prepare(Path(source), target, assets.DEFAULT_ASSET_SPEC, False, (), ())
    with Image.open(target) as image:
        return np.array(image.convert("RGBA"))


def preview(source: Path, shapes, out: Path, scratch: Path, current=None) -> None:
    """The unmasked picture and the same with ``shapes`` painted, side by side - and, for a
    recreation, the picture as its ``current`` masks paint it between the two."""
    from PIL import Image

    from . import assets

    panels = [()] + ([tuple(current)] if current is not None else []) + [tuple(shapes)]
    images = []
    for i, masks in enumerate(panels):
        target = scratch / f"panel{i}.png"
        assets.prepare(Path(source), target, assets.DEFAULT_ASSET_SPEC, False, (), masks)
        with Image.open(target) as im:
            images.append(im.convert("RGBA"))
    gap = 16
    sheet = Image.new("RGBA", (sum(im.width for im in images) + gap * (len(images) - 1),
                               max(im.height for im in images)), (255, 255, 255, 255))
    x = 0
    for im in images:
        sheet.paste(im, (x, 0))
        x += im.width + gap
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)


# ---------------------------------------------------------------------------- the two passes

def propose(report: Path = REPORT, codes=(), scratch: Path | None = None, shas=None,
            action: str = "add", start: int = 1) -> list[Proposal]:
    """`add` proposals from the check's report - or, with ``action`` = ``recreate``, from the
    `--unmasked` report for the pictures in ``shas``: their masks rebuilt from scratch."""
    import tempfile

    data = json.loads(Path(report).read_text(encoding="utf-8"))
    findings = [f for f in data.get("findings", [])
                if (not codes or f["code"] in codes) and (shas is None or f["sha"] in shas)]
    out: list[Proposal] = []
    pixels_of: dict[str, object] = {}
    with tempfile.TemporaryDirectory() as tmp:
        scratch = scratch or Path(tmp)
        for f in candidates(findings, anywhere=action in (RECREATE, RESHAPE)):
            source = datasets.resolve(f["file"])
            if not source.exists():
                continue
            if f["file"] not in pixels_of:
                pixels_of[f["file"]] = unmasked_pixels(source, scratch)
            span = name_span(f["reading"], f["form"]) if f["kind"] == "spells" else (0.0, 1.0)
            pixels = pixels_of[f["file"]]
            points, height = guide_of(f, span, (pixels.shape[1], pixels.shape[0]))
            band, method = fit_band(pixels, points, height)
            out.append(Proposal(
                f"P{start + len(out):04d}", action, f["sha"], f["file"], f["asset"], 0, band.text(),
                f["reading"], method, f"{f['variant']} `{f['reading']}` {f['kind']} {f['form']} {f['score']}",
                f"proposed {date.today().isoformat()} from a {f['variant']} reading of the masked picture, cut to "
                f"the name's letters ({span[0]:.2f}-{span[1]:.2f} of the line)"))
    return out


def damaged_shas(review: Path = REVIEW) -> set[str]:
    """Source hashes whose current masking verdict is `damaged`."""
    if not Path(review).exists():
        return set()
    rows = list(csv.DictReader(io.open(review, encoding="utf-8-sig"), delimiter="\t"))
    return {r["sha"] for r in rows if r.get("verdict") == "damaged"}


def recut(masks: Path = MASKS, review: Path = REVIEW, names=None, start: int = 1) -> list[Proposal]:
    """`recut` proposals: painted straight boxes on `damaged` pictures whose text holds the name and
    more. ``names(sha, file)`` gives the card's folded name forms; the default reads them from the
    asset's code."""
    from . import maskcheck, textmask

    shas = damaged_shas(review)
    rows = textmask.read_rows(masks) if Path(masks).exists() else []
    out: list[Proposal] = []
    for number, row in enumerate(rows, start=2):
        if row["sha"] not in shas or row.get("use", "").strip().lower() != "yes":
            continue
        text = row.get("text", "").strip()
        if not text or maskcheck.BY_HAND in row.get("#note", ""):
            continue                      # a person drew it; a recut is theirs to make
        try:
            quad = textmask.parse_quad(row["quad"])
        except textmask.MaskProblem:
            continue
        if hasattr(quad, "bounds") or len(quad) != 8:
            continue                      # arcs and bands are not cut here
        forms = (names or _names_for)(row["sha"], row["file"])
        folded = fold_tight(text)
        form = next((f for f in sorted(forms, key=len, reverse=True) if f and f in folded), None)
        if not form or len(folded) - len(form) < maskcheck.NARROW_EXTRA:
            continue
        a, b = name_span(text, form)
        if b - a >= maskcheck.NARROW_MAX:
            continue
        points = [(quad[i], quad[i + 1]) for i in range(0, 8, 2)]
        cut = maskcheck.cut_line(points, a, b, (1.0, 1.0))
        out.append(Proposal(
            f"P{start + len(out):04d}", "recut", row["sha"], row["file"], "", number,
            " ".join(f"{v:.4f}" for v in cut), text, "cut", f"masks.tsv line {number} `{text}`",
            f"proposed {date.today().isoformat()}: a box painting `{text}`, more than the name "
            f"`{form}`, under the rule that masks cover the name; cut to the name's letters ({a:.2f}-{b:.2f} of the line)"))
    return out


_NAMES_CACHE: dict[str, tuple[str, ...]] = {}
_NOTES: dict[str, dict[str, str]] = {}


def _names_for(sha: str, file: str) -> tuple[str, ...]:
    """The card's name forms for a source file, from its basename's code and the notes."""
    from . import maskcheck, media
    from .config import DEFAULT_NOTES_FILE
    from .notedata import read_table

    code = media.parse_asset_basename(Path(file).name)[0]
    if code not in _NAMES_CACHE:
        if not _NOTES:
            header, rows = read_table(datasets.resolve(DEFAULT_NOTES_FILE))
            _NOTES.update({r[0]: dict(zip(header, r)) for r in rows})
        typed = _NOTES.get(code, {})
        _NAMES_CACHE[code] = maskcheck.name_forms([typed.get("placeEng", ""), typed.get("placeOri", "")])
    return _NAMES_CACHE[code]


# ---------------------------------------------------------------------------- files

def write(proposals, path: Path = PROPOSALS) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(COLUMNS)
        for p in proposals:
            w.writerow(p.row())


def read(path: Path = PROPOSALS) -> list[Proposal]:
    rows = list(csv.DictReader(io.open(path, encoding="utf-8-sig"), delimiter="\t"))
    return [Proposal(r["id"], r["action"], r["sha"], r["file"], r["asset"], int(r["line"] or 0), r["quad"],
                     r["text"], r["method"], r["finding"], r["#note"]) for r in rows]


def previews(proposals, masks: Path = MASKS, out_dir: Path = PREVIEWS) -> list[Path]:
    """One sheet per source file: unmasked | painted with its masks, the recut rows replaced and the
    proposals added. Named ``<ids>__<file>.png`` so a reviewer reads the ids off the sheet's name."""
    import tempfile

    from . import textmask

    current = textmask.load(masks) if Path(masks).exists() else {}
    rows = textmask.read_rows(masks) if Path(masks).exists() else []
    by_file: dict[str, list[Proposal]] = {}
    for p in proposals:
        by_file.setdefault(p.file, []).append(p)
    written = []
    with tempfile.TemporaryDirectory() as tmp:
        for file, group in by_file.items():
            dropped = {rows[p.line - 2]["quad"] for p in group if p.action == "recut" and p.line >= 2}
            keep = [q for q in current.get(group[0].sha, [])
                    if not any(textmask.parse_quad(d) == q for d in dropped)]
            bands = [textmask.parse_quad(p.quad) for p in group]
            if any(p.action == RECREATE for p in group):
                keep = []          # a recreation replaces every painted row of the picture
            elif any(p.action == RESHAPE for p in group):
                keep = [q for q in keep if not _under(q, bands)]   # ... a reshape only those its bands cover
            shapes = keep + bands
            extra = (current.get(group[0].sha, []) if any(p.action in (RECREATE, RESHAPE) for p in group)
                     else None)
            out = Path(out_dir) / f"{'_'.join(p.id for p in group)}__{Path(file).stem}.png"
            try:
                preview(Path(file), shapes, out, Path(tmp), extra)
                written.append(out)
            except Exception as exc:   # noqa: BLE001 - a picture that will not draw is reported
                print(f"  no preview for {file}: {type(exc).__name__}: {exc}")
    return written


def _under(shape, bands) -> bool:
    """Whether a painted shape lies under one of a reshape's new bands (`maskcheck.covered`)."""
    from . import maskcheck

    return any(maskcheck.covered(shape, band) >= maskcheck.OVERLAP_AT for band in bands)


def accept(ids, by: str, path: Path = PROPOSALS, masks: Path = MASKS, today: str | None = None) -> int:
    """Write the accepted proposals into masks.tsv: an add as a new painted row, a recut as a new row
    with the old one turned off as superseded. ``by`` names the reviewer; the note says "by hand"."""
    from . import maskcheck, textmask

    today = today or date.today().isoformat()
    wanted = set(ids)
    chosen = [p for p in read(path) if p.id in wanted]
    missing = wanted - {p.id for p in chosen}
    if missing:
        raise SystemExit(f"no such proposal: {', '.join(sorted(missing))}")
    rows = textmask.read_rows(masks)
    for sha in sorted({p.sha for p in chosen if p.action in (RECREATE, RESHAPE)}):
        bands = [textmask.parse_quad(p.quad) for p in chosen if p.sha == sha]
        reshape = any(p.action == RESHAPE for p in chosen if p.sha == sha)
        for old in rows:
            if old["sha"] == sha and old.get("use", "").strip().lower() == "yes":
                if reshape and not _under(textmask.parse_quad(old["quad"]), bands):
                    continue
                old["use"] = "no"
                old["#note"] = (old.get("#note", "") + f"; {maskcheck.SUPERSEDED}: the picture's masks "
                                f"{'reshaped' if reshape else 'recreated'} from its unmasked reading ({today}, {by})")
    for p in chosen:
        note = f"{p.note}; looked at and accepted {today} {maskcheck.BY_HAND} by {by}"
        if p.action == "recut":
            old = rows[p.line - 2]
            if old["sha"] != p.sha:
                raise SystemExit(f"{p.id}: masks.tsv line {p.line} is no longer the row it was proposed for")
            old["use"] = "no"
            old["#note"] = (old.get("#note", "") + f"; {maskcheck.SUPERSEDED}: a new box paints the name alone "
                            f"({today}, {by})")
        rows.append({"sha": p.sha, "file": p.file, "quad": p.quad, "text": p.text, "score": "",
                     "kind": PROPOSED_KIND, "use": "yes", "#note": note})
    textmask.write_rows(masks, rows)
    return len(chosen)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.maskpropose", description=__doc__.split("\n\n")[0])
    ap.add_argument("--propose", action="store_true", help="add proposals from reports/mask_check.json")
    ap.add_argument("--recut", action="store_true", help="recut proposals for damaged pictures' boxes")
    ap.add_argument("--recreate", action="store_true",
                    help="rebuild the masks of pictures reviewed `damaged` from reports/mask_check_unmasked.json "
                         "(`geo-deck --check-masks --unmasked`)")
    ap.add_argument("--reshape", action="store_true",
                    help="as --recreate, but supersede only the painted rows the new bands cover")
    ap.add_argument("--codes", nargs="*", default=[], help="limit --propose to these region codes")
    ap.add_argument("--accept", nargs="*", default=None, metavar="ID")
    ap.add_argument("--accept-all", action="store_true")
    ap.add_argument("--except", dest="skip", nargs="*", default=[], metavar="ID")
    ap.add_argument("--by", default="", help="who looked at the previews (for --accept)")
    args = ap.parse_args(argv)
    if args.propose or args.recut or args.recreate or args.reshape:
        found = propose(codes=set(args.codes)) if args.propose else []
        found += recut(start=len(found) + 1) if args.recut else []
        if args.recreate or args.reshape:
            found += propose(UNMASKED_REPORT, codes=set(args.codes), shas=damaged_shas(),
                             action=RESHAPE if args.reshape else RECREATE, start=len(found) + 1)
        write(found)
        sheets = previews(found)
        print(f"{len(found)} proposal(s) in {PROPOSALS}: "
              f"{sum(p.action == 'add' for p in found)} add "
              f"({sum(p.method == 'fit' for p in found)} fitted, {sum(p.method == 'guide' for p in found)} "
              f"on the guide), {sum(p.action == 'recut' for p in found)} recut, "
              f"{sum(p.action in (RECREATE, RESHAPE) for p in found)} recreate or reshape "
              f"({len({p.sha for p in found if p.action in (RECREATE, RESHAPE)})} pictures); {len(sheets)} preview(s) "
              f"in {PREVIEWS}")
        return 0
    if args.accept is not None or args.accept_all:
        if not args.by.strip():
            raise SystemExit("--by is required: who looked at the previews")
        ids = [p.id for p in read()] if args.accept_all else args.accept
        ids = [i for i in ids if i not in set(args.skip)]
        n = accept(ids, args.by.strip())
        print(f"{n} proposal(s) written into {MASKS}")
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
