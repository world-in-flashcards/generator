"""Curved band masks (`src/maskband.py`): the shape, its paint, and where the table and the
check read it."""
from __future__ import annotations

import numpy as np
import pytest
from PIL import Image, ImageDraw

from src import maskcheck, textmask
from src.maskband import (MIN_PAD_PX, PAD_SHARE, Band, BandProblem, arc_mask, band_parts, from_arc,
                          stroke_mask)


def iou(a, b):
    return (a & b).sum() / max(1, (a | b).sum())


def test_the_band_pads_as_a_box_does():
    assert (MIN_PAD_PX, PAD_SHARE) == (textmask.MIN_PAD_PX, textmask.PAD_SHARE)


def test_parse_and_text_round_trip():
    text = "band  0.2000 0.8000 0.0300  0.5000 0.9000 0.0300  0.8000 0.8000 0.0250"
    band = textmask.parse_quad(text)
    assert isinstance(band, Band) and textmask.parse_quad(band.text()) == band
    assert textmask.shape_text(band) == band.text()


@pytest.mark.parametrize("bad", ["band 0.1 0.1 0.02", "band 0.1 0.1 0.02 0.2 0.2", "band 0.1 0.1 0 0.2 0.2 0.02",
                                 "band 3 0.1 0.02 0.2 0.2 0.02", "band 0.1 x 0.02 0.2 0.2 0.02"])
def test_parse_refuses(bad):
    with pytest.raises(BandProblem):
        Band.parse(bad.split(), bad)
    with pytest.raises(textmask.MaskProblem):
        textmask.parse_quad(bad)


def test_two_points_are_a_rotated_box():
    size = (400, 200)
    band = Band.of([(0.2, 0.3, 0.05), (0.7, 0.6, 0.05)])
    got = stroke_mask(size, *band.centreline(*size))
    (x0, y0), (x1, y1) = (80, 60), (280, 120)
    nx, ny = -(y1 - y0), (x1 - x0)
    n = (nx * nx + ny * ny) ** 0.5
    nx, ny = nx / n * 10, ny / n * 10
    box = Image.new("L", size, 0)
    ImageDraw.Draw(box).polygon([(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)], fill=255)
    assert iou(got, np.array(box) > 0) > 0.95


@pytest.mark.parametrize("arc,size", [
    ((0.5, 0.5, 0.26, 0.26, 0.33, 0.33, 16, 91), (512, 512)),
    ((0.5, 0.5, 0.30, 0.34, 0.42, 0.44, 200, 250), (339, 512)),
    ((0.5, 2.5, 1.9, 1.9, 2.0, 2.0, -12, 12), (500, 250)),
])
def test_an_arc_is_a_band(arc, size):
    band = from_arc(arc, *size)
    got = band_parts(band, size)[0]
    want = arc_mask(arc, size)
    assert iou(got, want) > 0.90
    stray = (got & ~textmask._spread(want, 2, True)).sum() + (want & ~textmask._spread(got, 2, True)).sum()
    assert stray <= 0.025 * want.sum()


def test_a_sharp_bend_does_not_punch_a_hole():
    size = (200, 200)
    band = Band.of([(0.2, 0.5, 0.08), (0.5, 0.45, 0.08), (0.52, 0.2, 0.08)])
    points, tangents, halves = band.centreline(*size)
    mask = stroke_mask(size, points, tangents, halves)
    xs, ys = np.rint(points[:, 0]).astype(int), np.rint(points[:, 1]).astype(int)
    assert mask[ys, xs].all()


def test_paint_leaves_a_hairline_the_band_runs_along():
    """Letters between two one-pixel rules: the band paints the letters and keeps both rules,
    which the quad rule (erosion by SEVER_PX) cannot see."""
    image = Image.new("RGBA", (300, 100), (255, 255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.line([(0, 30), (300, 30)], fill=(200, 0, 0, 255), width=1)
    draw.line([(0, 70), (300, 70)], fill=(200, 0, 0, 255), width=1)
    for x in range(80, 220, 20):
        draw.rectangle([x, 36, x + 10, 64], fill=(200, 0, 0, 255))
    band = Band.of([(0.25, 0.5, 0.15), (0.75, 0.5, 0.15)])
    out = np.array(textmask.paint(image, [band]))
    red = (out[:, :, 0] == 200) & (out[:, :, 1] == 0)
    assert red[30].all() and red[70].all()
    assert not red[36:65, 80:220].any()


def test_contains_and_bounds():
    band = Band.of([(0.2, 0.5, 0.05), (0.8, 0.5, 0.05)])
    assert band.contains(0.5, 0.52, 400, 400) and not band.contains(0.5, 0.60, 400, 400)
    x0, y0, x1, y1 = band.bounds(400, 400)
    assert abs(x0 - 0.15) < 0.01 and abs(y0 - 0.45) < 0.01 and abs(x1 - 0.85) < 0.01 and abs(y1 - 0.55) < 0.01


def test_to_frame_maps_an_emblem_band_onto_its_flag():
    band = Band.of([(0.0, 0.0, 0.1), (1.0, 1.0, 0.1)])
    on_flag = band.to_frame((0.3, 0.2, 0.4, 0.6))
    assert on_flag.triples() == [(0.3, 0.2, pytest.approx(0.06)), (pytest.approx(0.7), pytest.approx(0.8), pytest.approx(0.06))]


def test_load_reads_a_band_row_and_only_its_file_key_moves(tmp_path):
    table = tmp_path / "masks.tsv"
    band = "band  0.2000 0.5000 0.0500  0.8000 0.5000 0.0500"
    quad = "0.1000 0.1000 0.9000 0.1000 0.9000 0.2000 0.1000 0.2000"
    textmask.write_rows(table, [
        {"sha": "a", "file": "f", "quad": band, "text": "N", "score": "", "kind": "hand", "use": "yes", "#note": "by hand"},
        {"sha": "b", "file": "g", "quad": quad, "text": "N", "score": "", "kind": "hand", "use": "yes", "#note": "by hand"},
        {"sha": "c", "file": "h", "quad": band, "text": "N", "score": "", "kind": "exact", "use": "yes", "#note": "by hand"}])
    masks = textmask.load(table)
    assert isinstance(masks["a"][0], Band) and type(masks["c"][0]).__name__ == "ExactBand"
    assert textmask.fingerprint(masks["a"]).endswith(band)
    assert textmask.fingerprint(masks["b"]).endswith(quad)          # a file with no band keeps its key
    assert textmask.fingerprint(masks["c"]).endswith(" exact")


def test_the_check_places_a_reading_in_a_band_as_painted():
    band = "band  0.2000 0.5000 0.0500  0.8000 0.5000 0.0500"
    row = (5, {"quad": band, "text": "NAME", "use": "yes", "kind": "hand", "#note": "by hand"})
    inside = (0.45, 0.48, 0.55, 0.48, 0.55, 0.52, 0.45, 0.52)
    outside = (0.45, 0.70, 0.55, 0.70, 0.55, 0.75, 0.45, 0.75)
    assert maskcheck.where(inside, [row])[0] == maskcheck.PAINTED
    assert maskcheck.where(outside, [row])[0] == maskcheck.NO_BOX
