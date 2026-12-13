"""A curved band: the mask shape for lettering on a ring, a scroll or a bent banner.

Written in a `masks.tsv` row's `quad` column as

    band x0 y0 h0  x1 y1 h1  ...  xn yn hn

- ``xk yk``: control points of the band's centre line, as fractions of the picture's width and
  height (like a quad's corners); the line is a centripetal Catmull-Rom spline *through* them, so
  every control point lies on the line;
- ``hk``: the band's half-width at that point, as a fraction of the picture's **height** (every
  asset is pinned by height, so this is a stable number of pixels); interpolated along the line.

Two points make a straight band - a rotated box, the old quad. Points taken along a circle or an
ellipse make the ring band (`from_arc`). The band is painted by the ordinary rule: `band_parts`
gives :func:`paint` the same five things `arc_parts` gives it for an arc.

Needs only numpy and Pillow, like the build. `src/bandfit.py` fits one from a guide line (a tool,
never the build's).
"""
from __future__ import annotations

import math

from .textmask import Clone, Keep

BAND_WORD = "band"
SAMPLE_PX = 1.0          # the centre line is resampled every this many pixels along its length
MIN_PAD_PX = 3           # as textmask.MIN_PAD_PX (checked by a test)
PAD_SHARE = 0.15         # as textmask.PAD_SHARE: padding is this share of the band's thickness


_CENTRELINES: dict = {}
_CENTRELINES_KEPT = 4096


class BandProblem(ValueError):
    pass


class Band(tuple):
    """A band as its flat numbers ``(x0, y0, h0, x1, y1, h1, ...)``; compares and sorts as a tuple."""

    @classmethod
    def parse(cls, parts, value: str = "") -> "Band":
        if parts and parts[0] == BAND_WORD:
            parts = parts[1:]
        try:
            numbers = tuple(float(p) for p in parts)
        except ValueError as exc:
            raise BandProblem(f"not a number in {value!r}") from exc
        if len(numbers) < 6 or len(numbers) % 3:
            raise BandProblem(f"a band is `band` and at least two `x y h` triples, got {value!r}")
        for k in range(0, len(numbers), 3):
            x, y, h = numbers[k:k + 3]
            if not (-0.5 <= x <= 1.5 and -0.5 <= y <= 1.5):
                raise BandProblem(f"a band's points are fractions of the picture, got {value!r}")
            if not (0 < h <= 0.5):
                raise BandProblem(f"a band's half-width is a fraction of the height in (0, 0.5], got {value!r}")
        return cls(numbers)

    @classmethod
    def of(cls, triples) -> "Band":
        return cls(tuple(float(v) for t in triples for v in t))

    def triples(self):
        return [tuple(self[k:k + 3]) for k in range(0, len(self), 3)]

    def text(self) -> str:
        return BAND_WORD + "  " + "  ".join(f"{x:.4f} {y:.4f} {h:.4f}" for x, y, h in self.triples())

    # --- geometry, in pixels -------------------------------------------------------------------

    def centreline(self, width: int, height: int, step: float = SAMPLE_PX):
        """``(points, tangents, half_widths)`` in pixels, resampled every ``step`` px of length.

        Kept for the next call (read-only arrays): `contains` asks it once a point, and a check
        measuring how much of a box a band covers asks it for a hundred points."""
        import numpy as np

        key = (tuple(self), width, height, step)
        got = _CENTRELINES.get(key)
        if got is None:
            control = np.array([(x * width, y * height) for x, y, _ in self.triples()])
            halves = np.array([h * height for _, _, h in self.triples()])
            dense, dense_h = _catmull_rom(control, halves)
            got = _resample(dense, dense_h, step)
            for array in got:
                array.setflags(write=False)
            if len(_CENTRELINES) >= _CENTRELINES_KEPT:
                _CENTRELINES.clear()
            _CENTRELINES[key] = got
        return got

    def pad(self, width: int, height: int) -> int:
        import numpy as np

        thick = 2 * float(np.median([h * height for _, _, h in self.triples()]))
        return max(MIN_PAD_PX, round(PAD_SHARE * thick))

    def contains(self, x: float, y: float, width: int = 1000, height: int = 1000) -> bool:
        """Whether the point ``(x, y)`` (fractions) lies in the band - within the half-width of the
        centre line, measured in pixels of a ``width`` x ``height`` picture (the band is not
        shape-invariant under a change of aspect, so pass the picture's own size where known)."""
        import numpy as np

        points, _, halves = self.centreline(width, height)
        d = np.hypot(points[:, 0] - x * width, points[:, 1] - y * height)
        k = int(d.argmin())
        return bool(d[k] <= halves[k] + 0.5)

    def bounds(self, width: int = 1000, height: int = 1000) -> tuple[float, float, float, float]:
        """x0, y0, x1, y1 as fractions: the band's box, half-width included."""
        import numpy as np

        points, _, halves = self.centreline(width, height)
        xs = np.concatenate([points[:, 0] - halves, points[:, 0] + halves]) / width
        ys = np.concatenate([points[:, 1] - halves, points[:, 1] + halves]) / height
        return float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())

    def to_frame(self, box) -> "Band":
        """The band in the frame of a picture that embeds this one undistorted in ``box`` =
        ``(x0, y0, w, h)``, as fractions of the embedding picture (an emblem on a composed flag)."""
        bx, by, bw, bh = box
        return Band.of((bx + x * bw, by + y * bh, hh * bh) for x, y, hh in self.triples())


def _catmull_rom(control, halves, alpha: float = 0.5):
    """Centripetal Catmull-Rom through every control point, ends continued round the last turn; the
    half-width interpolated linearly along each span. Returns dense points and half-widths."""
    import numpy as np

    if len(control) == 2:
        control = np.array([control[0], (control[0] + control[1]) / 2, control[1]])
        halves = np.array([halves[0], (halves[0] + halves[1]) / 2, halves[1]])
    pts = np.vstack([_continued(control[1], control[0], control[2] if len(control) > 2 else None),
                     control,
                     _continued(control[-2], control[-1], control[-3] if len(control) > 2 else None)])
    out, out_h = [], []
    for i in range(1, len(pts) - 2):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[i + 1], pts[i + 2]
        t0 = 0.0
        t1 = t0 + max(np.linalg.norm(p1 - p0), 1e-6) ** alpha
        t2 = t1 + max(np.linalg.norm(p2 - p1), 1e-6) ** alpha
        t3 = t2 + max(np.linalg.norm(p3 - p2), 1e-6) ** alpha
        n = max(2, int(math.ceil(np.linalg.norm(p2 - p1) / 0.5)) + 1)
        ts = np.linspace(t1, t2, n)[:, None]
        a1 = (t1 - ts) / (t1 - t0) * p0 + (ts - t0) / (t1 - t0) * p1
        a2 = (t2 - ts) / (t2 - t1) * p1 + (ts - t1) / (t2 - t1) * p2
        a3 = (t3 - ts) / (t3 - t2) * p2 + (ts - t2) / (t3 - t2) * p3
        b1 = (t2 - ts) / (t2 - t0) * a1 + (ts - t0) / (t2 - t0) * a2
        b2 = (t3 - ts) / (t3 - t1) * a2 + (ts - t1) / (t3 - t1) * a3
        c = (t2 - ts) / (t2 - t1) * b1 + (ts - t1) / (t2 - t1) * b2
        u = np.linspace(0.0, 1.0, n)
        seg_h = halves[i - 1] * (1 - u) + halves[i] * u
        if out:
            c, seg_h = c[1:], seg_h[1:]
        out.append(c)
        out_h.append(seg_h)
    return np.vstack(out), np.concatenate(out_h)


def _continued(inner, end, beyond_inner):
    """The phantom point past ``end``: the last span repeated, turned by the angle the line turns
    through at ``inner`` - so a band along an arc ends still on the arc, where a reflection would
    straighten its last span (and tilt the letters there against it)."""
    import numpy as np

    step = end - inner
    if beyond_inner is None:
        return end + step
    before = inner - beyond_inner
    turn = math.atan2(before[0] * step[1] - before[1] * step[0], before @ step)
    c, s = math.cos(turn), math.sin(turn)
    return end + np.array([c * step[0] - s * step[1], s * step[0] + c * step[1]])


def _resample(dense, dense_h, step):
    import numpy as np

    seg = np.linalg.norm(np.diff(dense, axis=0), axis=1)
    s = np.concatenate([[0.0], np.cumsum(seg)])
    total = s[-1]
    n = max(2, int(round(total / step)) + 1)
    targets = np.linspace(0.0, total, n)
    xs = np.interp(targets, s, dense[:, 0])
    ys = np.interp(targets, s, dense[:, 1])
    hs = np.interp(targets, s, dense_h)
    points = np.stack([xs, ys], axis=1)
    tangents = np.gradient(points, axis=0)
    norms = np.linalg.norm(tangents, axis=1, keepdims=True)
    tangents = tangents / np.maximum(norms, 1e-9)
    return points, tangents, hs


def normals(tangents):
    import numpy as np

    return np.stack([-tangents[:, 1], tangents[:, 0]], axis=1)


def stroke_mask(size, points, tangents, halves, grow: float = 0.0, extend: float = 0.0):
    """The band as a boolean mask: the union of the quads between consecutive samples of the
    offset lines, so a tight inner bend folds harmlessly instead of punching a hole (a single
    outline polygon would self-intersect there). ``grow`` px added to the half-width (negative
    shrinks it, never below half a pixel); ``extend`` px added along the tangent at each end."""
    import numpy as np
    from PIL import Image, ImageDraw

    width, height = size
    halves = np.maximum(halves + grow, 0.5)
    pts, tans = points, tangents
    if extend > 0:
        pts = np.vstack([pts[0] - tans[0] * extend, pts, pts[-1] + tans[-1] * extend])
        tans = np.vstack([tans[:1], tans, tans[-1:]])
        halves = np.concatenate([[halves[0]], halves, [halves[-1]]])
    nrm = normals(tans)
    left = pts + nrm * halves[:, None]
    right = pts - nrm * halves[:, None]
    stencil = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(stencil)
    for i in range(len(pts) - 1):
        draw.polygon([tuple(left[i]), tuple(left[i + 1]), tuple(right[i + 1]), tuple(right[i])], fill=255)
    return np.array(stencil) > 0


def outline(points, tangents, halves):
    """The band's outline polygon, for drawing it on a preview (never for painting)."""
    import numpy as np

    nrm = normals(tangents)
    left = points + nrm * halves[:, None]
    right = points - nrm * halves[:, None]
    return [tuple(p) for p in np.vstack([left, right[::-1]])]


def band_parts(band: Band, size):
    """What paint needs of a band - the counterparts of `arc_parts`, as masks:

    - ``inside``: the band;
    - ``grown``: the band widened by the padding and continued by as much at each end;
    - ``pad``: the padding (a share of the band's thickness, as a quad's);
    - ``ends``: the ground just beyond the two ends, along the line (the band continued by the
      padding, less the band);
    - ``middle``: the band clear of its two long edges (narrowed by the padding).
    """
    width, height = size
    points, tangents, halves = band.centreline(width, height)
    pad = band.pad(width, height)
    inside = stroke_mask(size, points, tangents, halves)
    grown = stroke_mask(size, points, tangents, halves, grow=pad, extend=pad)
    ends = stroke_mask(size, points, tangents, halves, extend=pad) & ~inside
    middle = stroke_mask(size, points, tangents, halves, grow=-pad)
    return inside, grown, pad, ends, middle


def from_arc(arc, width: int, height: int, max_step_deg: float = 20.0) -> Band:
    """An `arc cx cy rxi ryi rxo ryo a0 a1` (angles clockwise from 12 o'clock, radii as fractions of
    width and height) as a band: control points along the ring's middle, at most ``max_step_deg``
    apart, each with the ring's half-thickness there."""
    cx, cy, rxi, ryi, rxo, ryo, a0, a1 = arc
    steps = max(1, math.ceil((a1 - a0) / max_step_deg))
    triples = []
    for k in range(steps + 1):
        t = math.radians(a0 + (a1 - a0) * k / steps)
        xi, yi = cx * width + rxi * width * math.sin(t), cy * height - ryi * height * math.cos(t)
        xo, yo = cx * width + rxo * width * math.sin(t), cy * height - ryo * height * math.cos(t)
        triples.append(((xi + xo) / 2 / width, (yi + yo) / 2 / height,
                        math.hypot(xo - xi, yo - yi) / 2 / height))
    return Band.of(triples)


def arc_mask(arc, size, step_deg: float = 1.0):
    """The arc's own sector, rasterised the way `Arc.polygon` draws it - to
    measure how closely :func:`from_arc` reproduces it."""
    import numpy as np
    from PIL import Image, ImageDraw

    width, height = size
    cx, cy, rxi, ryi, rxo, ryo, a0, a1 = arc
    n = max(1, math.ceil((a1 - a0) / step_deg))
    ang = [math.radians(a0 + (a1 - a0) * k / n) for k in range(n + 1)]
    outer = [(cx * width + rxo * width * math.sin(t), cy * height - ryo * height * math.cos(t)) for t in ang]
    inner = [(cx * width + rxi * width * math.sin(t), cy * height - ryi * height * math.cos(t)) for t in reversed(ang)]
    stencil = Image.new("L", size, 0)
    ImageDraw.Draw(stencil).polygon(outer + inner, fill=255)
    return np.array(stencil) > 0


class ExactBand(Band):
    """A band painted exactly as drawn (`textmask.EXACT_KIND`): a row of kind `exact`."""


class CloneBand(Clone, Band):
    """A band filled from its offset away (`textmask.CLONE_KIND`)."""


class KeepBand(Keep, Band):
    """A band restored unpainted (`textmask.KEEP_KIND`)."""


LINE_SEVER_PX = 1   # a letter touching a ring line comes apart from it at this erosion


def band_lines(pixels, band, colour, reach, inside=None):
    """The lines of the design that run the band's whole length - a ring's own circles, a ribbon's
    edges - however thin: in the band's unrolled frame, what is not the ground and is joined, end to
    end, to both of the strip's ends. The quad rule spares only what survives its erosion by
    `textmask.SEVER_PX`, so a line thinner than five pixels is painted wherever a box reaches it
    (a "patch cuts the inner ring line" verdict); a band knows its own length, so it can
    tell the line from the letters by that instead."""
    import numpy as np

    from .textmask import _spread, is_ground, joined_to

    height, width = pixels.shape[:2]
    points, tangents, halves = band.centreline(width, height)
    n = int(round(reach)) + 2
    pts = np.vstack([points[0] - tangents[0] * np.arange(n, 0, -1)[:, None], points,
                     points[-1] + tangents[-1] * np.arange(1, n + 1)[:, None]])
    tans = np.vstack([np.repeat(tangents[:1], n, 0), tangents, np.repeat(tangents[-1:], n, 0)])
    across = int(np.ceil(halves.max() + 2 * reach)) + 4   # past the grown band, so a line there is whole
    nrm = normals(tans)
    offsets = np.arange(-across, across + 1)[:, None]
    xi = np.rint(pts[None, :, 0] + offsets * nrm[None, :, 0]).astype(int)
    yi = np.rint(pts[None, :, 1] + offsets * nrm[None, :, 1]).astype(int)
    valid = (xi >= 0) & (xi < width) & (yi >= 0) & (yi < height)
    strip = np.zeros(xi.shape + (4,), dtype=pixels.dtype)
    strip[valid] = pixels[yi[valid], xi[valid]]
    foreign = ~is_ground(strip, colour) & valid
    core = _spread(foreign, LINE_SEVER_PX, False)
    # The strip's border, in its first and its last third: a line of the design enters the strip
    # through one and leaves through the other, whether along the band or across it at a slant; a
    # letter lies inside the strip and touches neither.
    border = np.zeros_like(core)
    border[:2, :] = border[-2:, :] = True
    border[:, :2] = border[:, -2:] = True
    third = max(1, core.shape[1] // 3)
    left = border.copy()
    left[:, third:] = False
    right = border.copy()
    right[:, :-third] = False
    # Joined end to end as drawn, a hairline counts (Saraburi's banner edging is one pixel and
    # would vanish under any erosion); but a letter touching the line would count too, so the
    # letters are taken out first: the thick pieces that are *not* joined end to end once eroded.
    long_raw = joined_to(foreign, left) & joined_to(foreign, right)
    long_core = joined_to(core, left) & joined_to(core, right)
    letter_body = _spread(core & ~long_core, LINE_SEVER_PX + 1, True) & foreign
    long = long_raw & ~letter_body
    lines_raw = np.zeros((height, width), dtype=bool)
    lines_raw[yi[long_raw & valid], xi[long_raw & valid]] = True
    lines = np.zeros((height, width), dtype=bool)
    lines[yi[long & valid], xi[long & valid]] = True
    image_foreign = ~is_ground(pixels, colour)
    lines = _spread(lines, 1, True) & image_foreign
    if inside is not None:
        # Outside the band the letters are not (the fit puts every letter inside it), so there the
        # line is kept as drawn, even where a letter touched it and took the letter's cut with it.
        lines |= _spread(lines_raw, 1, True) & image_foreign & ~inside
    return lines
