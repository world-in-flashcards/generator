"""Fit a curved band (`maskband.Band`) to the lettering along a rough guide.

The guide is a few points along the name - its first letter, its last, and one or two between on
a curve - as fractions of the picture. The picture is **unrolled along the guide** (a ring's polar
unroll, generalised to any curve): each column of the strip is a cut across the line, each row an
offset from it. In the strip:

1. **The ground** is the candidate colour (`textmask.ground_candidates`, over the strip's middle
   third) that runs furthest along the strip in one piece - letters are broken into short
   pieces, the ribbon or ring they sit on is not.
2. **The letters** are what is not the ground, severed from the design by one pixel of erosion,
   in pieces that touch neither long edge of the strip, do not run its whole length (a ring's
   own lines do), and are centred between the guide's two ends - which is how the band stops at
   the name and leaves the next word standing.
3. **The band** follows the letters: every ``spacing`` px along the strip the letters' extent
   across it gives a centre and a half-width; the new centre line goes through those. The letters
   are chosen once, along the guide; the band's shape is then fitted three times to those same
   pixels, each time unrolled along the fit before it.

Needs opencv (connected components); it is a tool, like `--detect-text`, never the build.

    uv run --with opencv-python-headless python -m src.bandfit \
        picture.png --guide "0.20,0.80 0.50,0.95 0.80,0.80" [--search 0.06] [--uniform]
"""
from __future__ import annotations

import argparse
import math

import numpy as np
from PIL import Image

from . import textmask as tm
from .maskband import Band, normals

MAX_CUT_PX = 3           # the deepest cut tried to part a letter from the design it touches
LINE_THICK_PX = 4        # an outline taken out before the letters are found is at most this thick
MIN_AREA_PX = 3          # a smaller piece is noise, not a letter or a mark
LONG_SHARE = 0.85        # a piece running this share of the strip's length is a line of the design
MARGIN_PX = 0.0          # added to the letters extent on each side (the paint pads anyway)
SPACING_SHARE = 0.8      # control points about this many letter-heights apart ...
DEFAULT_SEARCH = 0.06      # half-width searched either side of the guide, as a share of the height
REFINE = False            # re-choose the letters on later passes (within the first choice); measured worse, kept off
PASSES = 3               # the first along the guide, each later one along the fit before it
MIN_SPACING_PX = 16      # ... and never closer than this


def unroll(pixels, points, tangents, half: int):
    """The strip: rows are offsets -half..half across the line, columns the samples along it."""
    nrm = normals(tangents)
    offsets = np.arange(-half, half + 1)[:, None]
    xs = points[None, :, 0] + offsets * nrm[None, :, 0]
    ys = points[None, :, 1] + offsets * nrm[None, :, 1]
    h, w = pixels.shape[:2]
    xi, yi = np.rint(xs).astype(int), np.rint(ys).astype(int)
    valid = (xi >= 0) & (xi < w) & (yi >= 0) & (yi < h)
    strip = np.zeros(xs.shape + pixels.shape[2:], dtype=pixels.dtype)
    strip[valid] = pixels[yi[valid], xi[valid]]
    unroll.where = (xi, yi, valid)   # the picture's pixel behind each strip pixel, for mapping back
    return strip, nrm


def extended_line(points, tangents, extra: float):
    """The sampled line continued ``extra`` px straight on at each end."""
    n = int(round(extra))
    if n <= 0:
        return points, tangents, 0
    before = points[0] - tangents[0] * np.arange(n, 0, -1)[:, None]
    after = points[-1] + tangents[-1] * np.arange(1, n + 1)[:, None]
    pts = np.vstack([before, points, after])
    tans = np.vstack([np.repeat(tangents[:1], n, 0), tangents, np.repeat(tangents[-1:], n, 0)])
    return pts, tans, n


def choose_ground(strip, half, lo, hi, end_reach=True, ink=False):  # end_reach: see letters()
    """The ground is the candidate colour under which the most lettering stands out: each colour
    commonest in the strip's middle third is tried as the ground, and the letters it leaves
    (:func:`letters`) are counted. Taking the lettering's colour as the ground leaves the real
    ground as one long piece running the strip, which is refused, so almost nothing is left."""
    rows = np.zeros(strip.shape[:2], dtype=bool)
    third = max(2, half // 3)
    rows[half - third:half + third + 1] = True
    best, best_score = None, 0
    for colour in tm.ground_candidates(strip, rows):
        # judged with the shallow cut only: cut deep enough, a ground mistaken for lettering
        # falls into letter-sized pieces too
        score = int(letters(strip, colour, half, lo, hi, max_cut=1, end_reach=end_reach).sum())
        if score > best_score:
            best, best_score = colour, score
    if best is None:
        return None, 0, None
    found = letters(strip, best, half, lo, hi, end_reach=end_reach)
    ink = ink_colour(strip, found) if ink else None
    if ink is not None:
        # Opt-in (--ink). The letters again, as the ink's colour rather than as not-the-ground: a
        # letter joined to the design (Retalhuleu's run into the ribbon's edge and on into the field
        # beyond) comes apart from it wherever the design is another colour than the ink. Off by
        # default because where the outlines are drawn in the ink (Braga's, Maio's black scroll
        # edges) it takes them for letters.
        near = ~tm.is_ground(strip, best) & tm.is_ground(strip, ink)
        found = found | letters(strip, best, half, lo, hi, end_reach=end_reach, foreign=near)
    return best, int(found.sum()), found


SLIVER_SHARE = 0.3       # a piece a letter long and this share of a letter thick is a line, not text
END_REACH_SHARE = 0.35   # a piece centred this share of a letter beyond a guide end is still the word's
OFF_LINE_SHARE = 0.5     # a whole letter centred this far off the others is another line
MARK_REACH_SHARE = 0.4   # a mark (dot, accent, Thai vowel) lies within this of its letter


def ink_colour(strip, found):
    """The colour most of the letters found are written in, or None: the commonest colour among
    them, by the ground rule's own candidates."""
    if found is None or found.sum() < 4 * MIN_AREA_PX:
        return None
    found_opaque = found & (strip[:, :, 3] >= tm.GROUND_ALPHA_AT)
    if found_opaque.sum() < 4 * MIN_AREA_PX:
        return None
    candidates = tm.ground_candidates(strip, found_opaque)
    solid = [c for c in candidates if c[3]]
    return solid[0] if solid else None


def letters(strip, ground, half, lo, hi, max_cut=None, end_reach=True, foreign=None):
    """The letter pixels in the strip.

    Pieces of what is not the ground, severed from the design by one pixel of erosion. Refused:
    a piece touching a long edge of the strip (the ribbon, a ring line), one running the strip's
    length, one smaller than :data:`MIN_AREA_PX`. Of the rest:

    - **the word** is the pieces centred between the guide's ends, or up to
      :data:`END_REACH_SHARE` of a letter's height beyond them - so the guide runs from the first
      letter's middle to the last's, and the next letter, a letter's width on, is left;
    - **the line**: a whole letter (at least half the upper-quartile height) whose middle is more than
      :data:`OFF_LINE_SHARE` of a letter off the median of the word's letters around it is another
      line of text (Denizli's `T.C.` over `DENIZLI`); a mark - a piece shorter than that - is
      kept with the nearest whole letter above or below it that shares its columns, if that
      letter is kept and no more than :data:`MARK_REACH_SHARE` of a letter away.
    """
    import cv2

    if foreign is None:
        foreign = ~tm.is_ground(strip, ground)
    rows, cols = strip.shape[:2]
    # A ribbon's outline runs along the unrolled strip; a letter that fills the ribbon touches it
    # broadly (Braga's, Retalhuleu's), and no one-pixel cut parts them. So the outline goes first:
    # whatever an opening with a run longer than a letter is tall keeps is line, not lettering.
    run = max(9, half)
    lines = cv2.morphologyEx(foreign.astype(np.uint8), cv2.MORPH_OPEN, np.ones((1, run), np.uint8))
    # only thin runs are an outline: a colour tried as the ground that is really the lettering
    # leaves the true ground as a thick run, and taking that away would make the trial look good
    n, lab, stats, _ = cv2.connectedComponentsWithStats(lines, connectivity=8)
    thin = np.zeros(n, dtype=bool)
    for k in range(1, n):
        thin[k] = stats[k, cv2.CC_STAT_AREA] <= LINE_THICK_PX * stats[k, cv2.CC_STAT_WIDTH]
    lines = thin[lab].astype(np.uint8)
    whole_foreign = foreign
    foreign = foreign & ~cv2.dilate(lines, np.ones((3, 3), np.uint8)).astype(bool)

    def usable(x, y, w, h, area):
        return area >= MIN_AREA_PX and y > 0 and y + h < rows and w < LONG_SHARE * cols

    # Pieces as drawn, so a thin-stroked letter stays one piece; only a piece refused because it is
    # joined to the design (a long line, the strip's edge) is broken by one pixel of erosion, and
    # its parts judged again - that is where a letter touching a ring line comes apart from it.
    labels = np.zeros((rows, cols), dtype=np.int32)
    pieces, count = [], 1
    broken = set()   # pieces cut from something joined to the design: a letter, never a mark
    depths = {}      # how deep each cut piece was cut, so as much is given back
    n, lab, stats, _ = cv2.connectedComponentsWithStats(foreign.astype(np.uint8), connectivity=8)
    for k in range(1, n):
        x, y, w, h, area = stats[k]
        if usable(x, y, w, h, area):
            labels[lab == k] = count
            pieces.append((count, x, x + w - 1, y, y + h - 1, (y + y + h - 1) / 2))
            count += 1
            continue
        if area < MIN_AREA_PX:
            continue
        # cut deeper until something letter-shaped comes free: one pixel parts a letter that
        # grazes a ring line, Retalhuleu's letters stand on the ribbon's edge and need three
        rest = (lab == k).astype(np.uint8)
        for depth in range(1, (MAX_CUT_PX if max_cut is None else max_cut) + 1):
            part = cv2.erode(rest, np.ones((2 * depth + 1, 2 * depth + 1), np.uint8))
            m, plab, pstats, _ = cv2.connectedComponentsWithStats(part, connectivity=8)
            freed = False
            for j in range(1, m):
                x, y, w, h, area = pstats[j]
                # an eroded hairline breaks into one-pixel crumbs; a letter keeps some thickness
                if usable(x, y, w, h, area) and min(w, h) >= 2 and area >= 2 * MIN_AREA_PX:
                    labels[plab == j] = count
                    pieces.append((count, x, x + w - 1, y, y + h - 1, (y + y + h - 1) / 2))
                    broken.add(count)
                    depths[count] = depth
                    count += 1
                    freed = True
                    # what came free is taken out of what is cut again
                    rest[cv2.dilate((plab == j).astype(np.uint8), np.ones((2 * depth + 3,) * 2, np.uint8)) > 0] = 0
            if not rest.any():
                break
    if not pieces:
        return np.zeros_like(foreign)
    word = [p for p in pieces if lo <= (p[1] + p[2]) / 2 <= hi]
    if not word:
        return np.zeros_like(foreign)
    # a letter's height: the upper quartile, since marks and dots are many and short
    tall = float(np.percentile([p[4] - p[3] + 1 for p in word], 75))
    # a guide ending near, not exactly on, the last letter's middle still takes it; the next
    # letter's middle is a letter's width further on, and a script with no spaces (Thai) has
    # nothing else to stop at
    reach = END_REACH_SHARE * tall if end_reach else 0.0
    word = [p for p in pieces if lo - reach <= (p[1] + p[2]) / 2 <= hi + reach]
    # a stretch of a ring line or a ribbon's edge the strip cut short: at least a letter long and
    # a sliver thick (a letter, or an Arabic word, is as thick as the line of text is tall)
    word = [p for p in word if not (p[2] - p[1] + 1 >= tall and p[4] - p[3] + 1 <= SLIVER_SHARE * tall)]
    if not word:
        return np.zeros_like(foreign)
    keep = np.zeros(count, dtype=bool)
    full = [p for p in word if p[4] - p[3] + 1 >= 0.5 * tall]
    kept_whole, dropped_whole = [], []
    for p in full:
        centre = (p[1] + p[2]) / 2
        near = [q[5] for q in full if abs((q[1] + q[2]) / 2 - centre) <= 3 * tall and q is not p] or [p[5]]
        (dropped_whole if abs(p[5] - float(np.median(near))) > OFF_LINE_SHARE * tall else kept_whole).append(p)
    for p in kept_whole:
        keep[p[0]] = True
    slack = 0.2 * tall
    for p in word:
        if p in full:
            continue
        # a piece cut from something joined to the design is a mark only if it is mark-shaped -
        # compact, as Thai's u-vowel touching the banner's edging is; a stretch of ring line the
        # cut left over a letter (Bartin's) is long and thin
        w, h = p[2] - p[1] + 1, p[4] - p[3] + 1
        if p[0] in broken and not (max(w, h) <= 0.6 * tall and max(w, h) <= 2.5 * min(w, h)):
            continue
        # a mark belongs to the whole letter it sits over or under: the nearest one, up or down,
        # among those whose columns it shares - kept if that letter is
        over = [q for q in full + [r for r in pieces if r not in word and r[4] - r[3] + 1 >= 0.5 * tall]
                if q[1] - slack <= p[2] and p[1] <= q[2] + slack]
        if not over:
            continue
        nearest = min(over, key=lambda q: max(q[3] - p[4], p[3] - q[4], 0))
        gap_rows = max(nearest[3] - p[4], p[3] - nearest[4], 0)
        if nearest in kept_whole and gap_rows <= MARK_REACH_SHARE * tall:
            keep[p[0]] = True
    found = np.zeros((rows, cols), dtype=bool)
    for depth in sorted(set(depths.values()) | {0}):
        ids = [p[0] for p in pieces if keep[p[0]] and depths.get(p[0], 0) == depth]
        if ids:
            grown = cv2.dilate(np.isin(labels, ids).astype(np.uint8), np.ones((2 * depth + 3,) * 2, np.uint8))
            found |= grown.astype(bool) & whole_foreign
    return found


def envelope(found, spacing: int):
    """The letters' first and last column, and at control columns between them their extent
    across the strip (``lo``, ``hi`` rows), filling a gap between words from its neighbours."""
    cols = np.flatnonzero(found.any(axis=0))
    if len(cols) == 0:
        return None
    first, last = cols[0] - MARGIN_PX, cols[-1] + MARGIN_PX
    n = max(2, math.ceil((last - first) / spacing) + 1)
    at = np.linspace(first, last, n)
    reach = max(spacing * 0.75, 4)
    lo, hi = np.full(n, np.nan), np.full(n, np.nan)
    for i, c in enumerate(at):
        a, b = int(max(0, c - reach)), int(min(found.shape[1], c + reach + 1))
        rows = np.flatnonzero(found[:, a:b].any(axis=1))
        if len(rows):
            lo[i], hi[i] = rows[0], rows[-1]
    good = ~np.isnan(lo)
    lo = np.interp(np.arange(n), np.flatnonzero(good), lo[good])
    hi = np.interp(np.arange(n), np.flatnonzero(good), hi[good])
    return at, lo, hi


def select(pixels, guide: Band, half: int, ink: bool = False):
    """The letters, once, along the guide: a mask over the picture. Later passes re-fit the band's
    shape to these pixels and never choose again, so a pass cannot drift a letter further along."""
    import cv2

    height, width = pixels.shape[:2]
    points, tangents, _ = guide.centreline(width, height)
    pts, tans, n0 = extended_line(points, tangents, half)
    strip, _ = unroll(pixels, pts, tans, half)
    xi, yi, valid = unroll.where
    ground, count, found = choose_ground(strip, half, n0, n0 + len(points) - 1, ink=ink)
    if ground is None or found is None or not found.any():
        raise SystemExit("no letters found along the guide - is it on the name, and --search wide enough?")
    mask = np.zeros((height, width), dtype=np.uint8)
    take = found & valid
    mask[yi[take], xi[take]] = 1
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)).astype(bool)
    return mask, {"ground": ground, "letter_px": int(mask.sum()), "strip": strip, "found": found}


def shape(pixels, line: Band, mask, half: int, spacing: int | None, uniform: bool, refine: bool = False):
    """The band through ``mask``'s letters, unrolled along ``line``."""
    height, width = pixels.shape[:2]
    points, tangents, _ = line.centreline(width, height)
    pts, tans, n0 = extended_line(points, tangents, half)
    strip, nrm = unroll(pixels, pts, tans, half)
    chosen, _ = unroll(mask[:, :, None].astype(np.uint8), pts, tans, half)
    chosen = chosen[:, :, 0].astype(bool)
    found = chosen
    if refine:
        # Chosen again along this line, where the letters stand straighter - and kept only where
        # they were chosen the first time: this can drop a stretch of scroll outline the slanted
        # first strip took for a letter (Braga's fold), never add a letter beyond the name.
        _, _, again = choose_ground(strip, half, n0, n0 + len(points) - 1, end_reach=False)
        if again is not None and (again & chosen).any():
            found = again & chosen
    rows = np.flatnonzero(found.any(axis=1))
    if len(rows) == 0:
        raise SystemExit("the letters are not along the line")
    tall = rows[-1] - rows[0] + 1
    step = spacing or max(MIN_SPACING_PX, int(SPACING_SHARE * tall))
    at, lo, hi = envelope(found, step)
    centre = (lo + hi) / 2 - half
    halfw = (hi - lo + 1) / 2 + MARGIN_PX
    if uniform:
        halfw[:] = halfw.max()
    idx = np.clip(np.rint(at).astype(int), 0, len(pts) - 1)
    # between integer samples: interpolate the point on the unrolled line
    frac = at - np.floor(at)
    base = pts[np.clip(np.floor(at).astype(int), 0, len(pts) - 1)] * (1 - frac)[:, None]         + pts[np.clip(np.floor(at).astype(int) + 1, 0, len(pts) - 1)] * frac[:, None]
    xy = base + nrm[idx] * centre[:, None]
    band = Band.of((x / width, y / height, h / height) for (x, y), h in zip(xy, halfw))
    return band, {"letter_rows": int(tall), "spacing": step, "points": len(at), "strip": strip, "found": found}


def fit(pixels, guide_points, search: float | None = None, spacing: int | None = None,
        uniform: bool = False, ink: bool = False):
    """A band fitted to the lettering along ``guide_points`` ([(x, y)] as fractions)."""
    height, width = pixels.shape[:2]
    half = int(round((search or DEFAULT_SEARCH) * height))
    guide = Band.of((x, y, half / height) for x, y in guide_points)
    mask, info = select(pixels, guide, half, ink)
    band, geometry = shape(pixels, guide, mask, half, spacing, uniform)
    for _ in range(PASSES - 1):
        # unrolled along the last fit, the letters stand straight in the strip and their extent
        # across it is their height, not their height swollen by a slant
        widest = max(h for _, _, h in band.triples()) * height
        band, geometry = shape(pixels, band, mask, int(math.ceil(widest * 1.8 + 3)), spacing, uniform, refine=REFINE)
    info.update({k: v for k, v in geometry.items() if k not in ("strip", "found")})
    info["strip"], info["found"] = geometry["strip"], geometry["found"]
    return band, info


def parse_points(text: str):
    return [tuple(float(v) for v in p.split(",")) for p in text.split()]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("picture")
    parser.add_argument("--guide", required=True, help='"x,y x,y ..." as fractions, along the name')
    parser.add_argument("--search", type=float, default=None, help="half-width searched, fraction of height")
    parser.add_argument("--spacing", type=int, default=None, help="control points this many px apart")
    parser.add_argument("--uniform", action="store_true", help="one half-width for the whole band")
    parser.add_argument("--ink", action="store_true", help="also take pixels of the letters' own colour (letters touching a differently coloured design)")
    args = parser.parse_args(argv)
    pixels = np.array(Image.open(args.picture).convert("RGBA"))
    band, info = fit(pixels, parse_points(args.guide), args.search, args.spacing, args.uniform, args.ink)
    print(band.text())
    print({k: v for k, v in info.items() if k not in ("strip", "found")})


if __name__ == "__main__":
    main()
