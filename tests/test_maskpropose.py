"""Mask rows proposed from what the check read (`src/maskpropose.py`)."""
from __future__ import annotations

import csv
import io

import pytest

from src import maskpropose, textmask


def test_the_name_span_is_the_share_of_the_reading_its_letters_take():
    a, b = maskpropose.name_span("CIPALITY OF PITI", "piti")
    assert (round(a, 3), round(b, 3)) == (round(10 / 14, 3), 1.0)
    assert maskpropose.name_span("SOMETHING ELSE", "piti") == (0.0, 1.0)


def test_a_polar_guide_keeps_the_part_of_the_arc_chain_that_holds_the_name():
    chain = [(i / 10, 0.1, (i + 1) / 10, 0.1, (i + 1) / 10, 0.2, i / 10, 0.2) for i in range(10)]
    points, height = maskpropose.guide_of({"arc": chain, "quad": ()}, (0.5, 1.0))
    assert len(points) == 5 and points[0][0] == pytest.approx(0.55) and points[-1][0] == pytest.approx(0.95)
    assert height == pytest.approx(0.1)


def test_a_straight_guide_runs_along_the_line_and_a_quarter_turned_one_down_it():
    flat = {"quad": (0.1, 0.4, 0.9, 0.4, 0.9, 0.5, 0.1, 0.5)}
    points, height = maskpropose.guide_of(flat, (0.0, 0.5), (1000, 1000))
    assert points[0] == pytest.approx((0.1, 0.45)) and points[-1] == pytest.approx((0.5, 0.45))
    assert height == pytest.approx(0.1)
    # a line the reader turned a quarter to read: 0.04 wide, 0.25 tall - it runs down, not across
    down = {"quad": (0.61, 0.37, 0.65, 0.37, 0.65, 0.62, 0.61, 0.62)}
    points, height = maskpropose.guide_of(down, (0.0, 1.0), (1000, 1000))
    assert points[0] == pytest.approx((0.63, 0.37)) and points[-1] == pytest.approx((0.63, 0.62))
    assert height == pytest.approx(0.04)


def _finding(asset, variant, kind="spells", where="no-box", score=0.9, quad=(0.1, 0.1, 0.5, 0.1, 0.5, 0.2, 0.1, 0.2)):
    return {"asset": asset, "variant": variant, "kind": kind, "where": where, "score": score,
            "quad": list(quad), "arc": [], "reading": "X", "form": "x"}


def test_one_proposal_per_lettering_the_best_reading_first_and_none_for_what_is_painted_or_ruled():
    found = maskpropose.candidates([
        _finding("A-e1.png", "tiles", score=0.99),
        _finding("A-e1.png", "polar", score=0.80),                 # same place, polar wins
        _finding("A-e1.png", "plain", quad=(0.6, 0.6, 0.9, 0.6, 0.9, 0.7, 0.6, 0.7)),  # elsewhere: kept
        _finding("A-e1.png", "plain", where="ruled"),
        _finding("A-e1.png", "plain", where="painted"),
        _finding("A-e1.png", "plain", kind="resembles", quad=(0, 0.8, 0.2, 0.8, 0.2, 0.9, 0, 0.9)),
        _finding("A-e1.png", "table"),
    ])
    assert [(f["variant"], f["quad"][0]) for f in found] == [("polar", 0.1), ("plain", 0.6)]


def _masks(tmp_path, rows):
    path = tmp_path / "masks.tsv"
    textmask.write_rows(path, rows)
    return path


def _review(tmp_path, shas):
    path = tmp_path / "review.tsv"
    with io.open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(["sha", "mask", "names", "asset", "file", "verdict", "reviewer", "date", "#note"])
        for sha, verdict in shas:
            w.writerow([sha, "", "", "X-e1", "x.png", verdict, "r", "2026-10-02", ""])
    return path


ROW = {"sha": "aaa", "file": "data/commons/TR-34-e1.svg", "quad": "0.1000 0.1000 0.9000 0.1000 0.9000 0.2000 0.1000 0.2000",
       "text": "ISTANBUL VALILIGI", "score": "0.99", "kind": "detected", "use": "yes", "#note": "detected"}


def test_a_damaged_pictures_box_holding_more_than_the_name_is_cut_to_the_name(tmp_path):
    masks = _masks(tmp_path, [ROW, {**ROW, "sha": "bbb"}, {**ROW, "#note": "by hand"}])
    review = _review(tmp_path, [("aaa", "damaged"), ("bbb", "clean")])
    found = maskpropose.recut(masks, review, names=lambda sha, file: ("istanbul",))
    assert len(found) == 1                 # bbb is not damaged; a hand row is a person's to recut
    p = found[0]
    assert (p.action, p.line, p.method) == ("recut", 2, "cut")
    quad = [float(v) for v in p.quad.split()]
    assert quad[0] == pytest.approx(0.1) and quad[2] == pytest.approx(0.1 + 0.8 * 8 / 16, abs=1e-3)


def test_accepting_writes_painted_rows_by_hand_and_turns_a_recut_rows_old_box_off(tmp_path):
    masks = _masks(tmp_path, [ROW])
    proposals = tmp_path / "proposals.tsv"
    maskpropose.write([
        maskpropose.Proposal("P0001", "recut", "aaa", ROW["file"], "", 2,
                             "0.1000 0.1000 0.5000 0.1000 0.5000 0.2000 0.1000 0.2000", ROW["text"], "cut", "f", "n"),
        maskpropose.Proposal("P0002", "add", "ccc", "data/commons/X-e1.svg", "X-e1.png", 0,
                             "band  0.2 0.5 0.02  0.5 0.5 0.02", "NAME", "fit", "f", "n"),
        maskpropose.Proposal("P0003", "add", "ddd", "data/commons/Y-e1.svg", "Y-e1.png", 0,
                             "band  0.2 0.5 0.02  0.5 0.5 0.02", "NAME", "fit", "f", "n"),
    ], proposals)
    assert maskpropose.accept(["P0001", "P0002"], "A Reviewer", proposals, masks, today="2026-10-02") == 2
    rows = textmask.read_rows(masks)
    assert [(r["sha"], r["use"], r["kind"]) for r in rows] == [
        ("aaa", "no", "detected"), ("aaa", "yes", "proposed"), ("ccc", "yes", "proposed")]
    assert "superseded by a later ruling" in rows[0]["#note"]
    assert all("by hand by A Reviewer" in r["#note"] for r in rows[1:])
    assert textmask.load(masks)["ccc"]                    # the band parses and paints
    with pytest.raises(SystemExit):
        maskpropose.accept(["P0009"], "A Reviewer", proposals, masks)


def test_accepting_a_recreation_turns_off_every_painted_row_of_the_picture_once(tmp_path):
    masks = _masks(tmp_path, [ROW, {**ROW, "quad": "0.1 0.5 0.2 0.5 0.2 0.6 0.1 0.6", "#note": "drawn by hand"},
                              {**ROW, "use": "no"}, {**ROW, "sha": "zzz"}])
    proposals = tmp_path / "proposals.tsv"
    maskpropose.write([
        maskpropose.Proposal("P0001", "recreate", "aaa", ROW["file"], "TR-34-e1.png", 0,
                             "band  0.2 0.5 0.02  0.5 0.5 0.02", "ISTANBUL", "fit", "f", "n"),
        maskpropose.Proposal("P0002", "recreate", "aaa", ROW["file"], "TR-34-e1.png", 0,
                             "band  0.2 0.7 0.02  0.5 0.7 0.02", "ISTANBUL", "fit", "f", "n"),
    ], proposals)
    maskpropose.accept(["P0001", "P0002"], "A Reviewer", proposals, masks, today="2026-10-02")
    rows = textmask.read_rows(masks)
    assert [(r["sha"], r["use"]) for r in rows] == [
        ("aaa", "no"), ("aaa", "no"), ("aaa", "no"), ("zzz", "yes"), ("aaa", "yes"), ("aaa", "yes")]
    assert sum("recreated" in r["#note"] for r in rows) == 2      # the two painted rows, each once


def test_accepting_a_reshape_keeps_the_painted_rows_its_bands_do_not_cover(tmp_path):
    """The recognisers read one script: a band fitted to the Latin name leaves the hand row over the
    same name in Arabic where it is."""
    arabic = {**ROW, "quad": "0.1 0.7 0.4 0.7 0.4 0.8 0.1 0.8", "text": "", "#note": "drawn by hand: the Arabic name"}
    masks = _masks(tmp_path, [ROW, arabic])
    proposals = tmp_path / "proposals.tsv"
    maskpropose.write([maskpropose.Proposal("P0001", maskpropose.RESHAPE, "aaa", ROW["file"], "TR-34-e1.png", 0,
                                            "band  0.1 0.15 0.05  0.9 0.15 0.05", "ISTANBUL", "fit", "f", "n")],
                      proposals)
    maskpropose.accept(["P0001"], "A Reviewer", proposals, masks, today="2026-10-02")
    rows = textmask.read_rows(masks)
    assert [(r["quad"][:7], r["use"]) for r in rows] == [("0.1000 ", "no"), ("0.1 0.7", "yes"), ("band  0", "yes")]
    assert "reshaped" in rows[0]["#note"]
