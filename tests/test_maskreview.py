"""The masking verdicts: what keys a verdict, when it goes stale, and what the applier writes."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import pytest

from src import maskreview, notedata, reading, textmask

HEADER = list(notedata.COLUMNS) + list(notedata.EXTRA_COLUMNS)
COLS = ("code", "field", "ruling", "value", "cite", "quote", "note", "reader")
MASK_COLS = textmask.COLUMNS


def _tsv(path: Path, header, rows) -> Path:
    with io.open(path, "w", encoding="utf-8-sig", newline="") as handle:
        w = csv.writer(handle, delimiter="\t", lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)
    return path


@pytest.fixture
def world(tmp_path: Path):
    """One region with a flag and an emblem in a layer, a masks table, and the master file."""
    media = tmp_path / "media"
    media.mkdir()
    (media / "FI-18-f1.png").write_bytes(b"a flag")
    (media / "FI-18-e1.png").write_bytes(b"an emblem")
    emblem_sha = textmask.source_sha(media / "FI-18-e1.png")
    masks = _tsv(tmp_path / "masks.tsv", MASK_COLS, [
        [emblem_sha, "media/FI-18-e1.png", "0.1 0.1 0.5 0.1 0.5 0.2 0.1 0.2", "UUSIMAA", "0.95", "detected", "yes", ""]])
    row = [""] * len(HEADER)
    row[0], row[HEADER.index("placeEng")], row[HEADER.index("placeOri")] = "FI-18", "Uusimaa", "Uusimaa"
    notes = _tsv(tmp_path / "regions.tsv", HEADER, [row])
    return {"tmp": tmp_path, "media": media, "masks": masks, "notes": notes, "emblem_sha": emblem_sha}


def _drawn(world, names=("Uusimaa", "Uusimaa")):
    return maskreview.drawn([world["media"]], {"FI-18": list(names)}, world["masks"])


def test_a_picture_is_keyed_on_its_sha_its_masks_its_names_and_its_asset(world):
    d = _drawn(world)
    flag, emblem = d[("FI-18", "flag1")], d[("FI-18", "emblem1")]
    assert flag.asset == "FI-18-f1" and emblem.asset == "FI-18-e1"
    assert flag.mask == "" and len(emblem.mask) == 16          # nothing painted on the flag
    assert emblem.sha == world["emblem_sha"] and len(emblem.names) == 16


def _row(d, verdict="clean"):
    return {"sha": d.sha, "mask": d.mask, "names": d.names, "asset": d.asset, "file": d.file,
            "verdict": verdict, "reviewer": "test", "date": "2026-09-26", "#note": ""}


def test_a_verdict_holds_until_the_masks_change_and_is_then_marked_not_deleted(world):
    d = _drawn(world)
    path = world["tmp"] / maskreview.FILE
    maskreview.append(path, [_row(d[("FI-18", "emblem1")], maskreview.NAME_LEGIBLE)])
    rows = maskreview.load(path)
    assert maskreview.state_of(rows, d[("FI-18", "emblem1")]) == "current:name-legible"
    assert [r["asset"] for r in maskreview.defects(rows, d)] == ["FI-18-e1"]
    assert maskreview.check_exit(rows, d) == 1
    # a box turned on by a mask fix changes the fingerprint: the verdict no longer holds
    _tsv(world["masks"], MASK_COLS, [
        [world["emblem_sha"], "media/FI-18-e1.png", "0.1 0.1 0.5 0.1 0.5 0.2 0.1 0.2", "UUSIMAA", "0.95", "detected", "yes", ""],
        [world["emblem_sha"], "media/FI-18-e1.png", "0.1 0.6 0.5 0.6 0.5 0.7 0.1 0.7", "NYLAND", "0.9", "hand", "yes", "by hand"]])
    after = _drawn(world)
    assert after[("FI-18", "emblem1")].mask != d[("FI-18", "emblem1")].mask
    assert maskreview.state_of(rows, after[("FI-18", "emblem1")]) == "stale:masks"
    assert maskreview.check_exit(rows, after) == 0 and not maskreview.defects(rows, after)
    maskreview.append(path, [_row(after[("FI-18", "emblem1")])], after, "2026-09-27")
    kept = maskreview.load(path)
    assert len(kept) == 2 and "stale since 2026-09-27: masks changed" in kept[0]["#note"]
    assert maskreview.state_of(kept, after[("FI-18", "emblem1")]) == "current:clean"


def test_a_rename_makes_a_verdict_stale_too(world):
    d = _drawn(world)
    rows = [_row(d[("FI-18", "flag1")])]
    renamed = _drawn(world, names=("Nyland", "Nyland"))
    assert maskreview.state_of(rows, renamed[("FI-18", "flag1")]) == "stale:names"
    assert maskreview.missing(rows, renamed)[0].asset == "FI-18-e1"
    assert "2 of 2 pictures with no current verdict (1 stale: 1 names changed)" == \
        maskreview.summary_line(rows, renamed)
    assert maskreview.check_exit(rows, renamed, require_review=True) == 1


def test_a_reading_names_correction_on_the_same_visit_is_the_name_judged(world):
    ruling = reading.Ruling("FI-18", "placeEng", "value", "Nyland", ("wiki:en:1@2",), "Nyland", "")
    assert maskreview.card_names(world["notes"], ["FI-18"], [ruling]) == {"FI-18": ["Nyland", "Uusimaa"]}


def _rulings(world, *rows):
    path = _tsv(world["tmp"] / "rulings.tsv", COLS, [list(r) + [""] * (8 - len(r)) for r in rows])
    return reading.load(path)


def test_review_verdicts_have_their_own_shape(world):
    got, problems = _rulings(world,
                             ["FI-18", "emblem1", "clean", "", "", "", "", "r"],
                             ["FI-18", "flag3", "name-legible", "UUSIMAA on the scroll", "", "", "", "r"],
                             ["FI-18", "flag2", "clean", "all good", "", "", "", "r"],        # clean says nothing more
                             ["FI-18", "flag4", "name-legible", "", "", "", "", "r"],         # which lettering?
                             ["FI-18", "emblem2", "damaged", "", "", "", "", "r"],            # where?
                             ["FI-18", "flag5", "clean", "", "", "", "", ""],                 # who looked?
                             ["FI-18", "capitalEng", "clean", "", "", "", "", "r"])           # not a picture
    assert [(r.field, r.ruling) for r in got] == [("emblem1", "clean"), ("flag3", "name-legible")]
    text = " | ".join(problems)
    for expected in ("leave `value` empty", "which lettering is still readable", "where the paint damaged",
                     "no reader", "is on a picture slot"):
        assert expected in text, expected


def test_a_verdict_may_sit_beside_a_question_but_not_beside_a_choose(world):
    got, problems = _rulings(world,
                             ["FI-18", "flag1", "clean", "", "", "", "", "r"],
                             ["FI-18", "flag1", "question", "", "wiki:en:1@2", "", "an older design?", "r"],
                             ["FI-18", "emblem1", "name-legible", "UUSIMAA", "", "", "", "r"],
                             ["FI-18", "emblem1", "choose", "X.svg", "wiki:en:1@2", "q", "", "r"],
                             ["FI-18", "flag2", "clean", "", "", "", "", "r"],
                             ["FI-18", "flag2", "damaged", "a slab", "", "", "", "r"])
    assert not problems
    found = reading.verify(got, {}, {"FI-18"})
    assert any("beside a choose" in p for p in found)
    assert any("a second review verdict on FI-18 flag2" in p for p in found)
    assert not any("verdict beside a question" in p for p in found)     # flag1: clean beside a question


def _plan(world, rulings, drawn):
    header, rows = notedata.read_table(world["notes"])
    return reading.plan(rulings, header, rows, [], {}, "2026-09-26", drawn=drawn), header, rows


def test_the_applier_writes_the_verdicts_and_nothing_where_no_picture_is_drawn(world):
    rulings, _ = _rulings(world, ["FI-18", "emblem1", "name-legible", "UUSIMAA along the ring", "", "", "", "sonnet"],
                          ["FI-18", "flag1", "clean", "", "", "", "", "sonnet"],
                          ["FI-18", "emblem2", "clean", "", "", "", "", "sonnet"])      # nothing drawn there
    d = _drawn(world)
    plan, header, rows = _plan(world, rulings, d)
    assert [v["verdict"] for v in plan.reviews] == ["name-legible", "clean"]
    assert [c.kind for c in plan.pictures] == [reading.REVIEWED, reading.REVIEWED, reading.UNDRAWN]
    assert any("mask fixes queued" in n for n in plan.notices)
    reading.apply(plan, header, rows, world["notes"], world["tmp"] / "questions.tsv", None)
    written = maskreview.load(world["tmp"] / maskreview.FILE)
    assert [(r["asset"], r["verdict"], r["reviewer"]) for r in written] == [
        ("FI-18-e1", "name-legible", "an agent"), ("FI-18-f1", "clean", "an agent")]
    assert "by hand" not in written[0]["#note"] and "looked at" in written[0]["#note"]
    assert "UUSIMAA along the ring" in written[0]["#note"]
    assert written[0]["mask"] == d[("FI-18", "emblem1")].mask


def test_kept_unmasked_confirms_only_a_ruling_by_hand(world):
    rulings, _ = _rulings(world, ["FI-18", "flag1", "kept-unmasked", "", "", "", "", "r"])
    plan, _, _ = _plan(world, rulings, _drawn(world))
    assert not plan.reviews and plan.pictures[0].kind == reading.NOT_KEPT
    flag_sha = textmask.source_sha(world["media"] / "FI-18-f1.png")
    # A box turned off by hand rules on that box, not on the picture (2026-09-30): still no keep.
    with io.open(world["masks"], "a", encoding="utf-8", newline="") as handle:
        handle.write("\t".join([flag_sha, "media/FI-18-f1.png", "0.1 0.1 0.2 0.1 0.2 0.2 0.1 0.2", "X", "0.9",
                                "detected", "no", "turned off by hand 2026-09-17: the paint tore the scroll"]) + "\n")
    plan, _, _ = _plan(world, rulings, _drawn(world))
    assert not plan.reviews and plan.pictures[0].kind == reading.NOT_KEPT
    with io.open(world["masks"], "a", encoding="utf-8", newline="") as handle:
        handle.write("\t".join([flag_sha, "media/FI-18-f1.png", "", "", "", "none", "no",
                                "by hand 2026-09-17: the flag is kept unmasked"]) + "\n")
    plan, _, _ = _plan(world, rulings, _drawn(world))
    assert [v["verdict"] for v in plan.reviews] == ["kept-unmasked"]


def test_a_verdict_without_the_drawn_pictures_is_an_error(world):
    rulings, _ = _rulings(world, ["FI-18", "flag1", "clean", "", "", "", "", "r"])
    header, rows = notedata.read_table(world["notes"])
    with pytest.raises(ValueError, match="pass `drawn`"):
        reading.plan(rulings, header, rows, [], {}, "2026-09-26")


def test_a_pass_keys_a_picture_as_drawn_keys_it(world):
    """`--prepare-assets` and `--check-masks` build their keys from what they hold: the same
    key :func:`maskreview.drawn` gives, or a verdict they look up would never be current."""
    expected = _drawn(world)
    reviews = maskreview.Reviews(maskreview.card_names(world["notes"], ["FI-18"]), None,
                                 maskreview.rows_by_sha(world["masks"]), [])
    masks = textmask.load(world["masks"])
    for role, ordinal, name in (("flag", 1, "FI-18-f1.png"), ("emblem", 1, "FI-18-e1.png"), ("flag", 9, "x")):
        path = world["media"] / name
        if path.exists():
            reviews.picture("FI-18", role, ordinal, path, textmask.for_source(masks, path))
    assert reviews.pictures == expected
    assert maskreview.from_plain([maskreview.plain(d) for d in reviews.pictures.values()]) == expected


def test_the_gate_counts_defects_reports_the_unreviewed_and_measures_the_misses(world):
    d = _drawn(world)
    rows = [_row(d[("FI-18", "emblem1")], maskreview.NAME_LEGIBLE)]
    # the check read the name nowhere: the one name-legible verdict is a miss
    report = maskreview.gate(rows, d, found=set())
    assert [x["asset"] for x in report["defects"]] == ["FI-18-e1"] and report["exit"] == 1
    assert report["misses"] == ["FI-18-e1"] and report["miss_rate"] == 1.0
    assert [x["asset"] for x in report["no_current_verdict"]] == ["FI-18-f1"]
    assert report["no_current_verdict"][0]["review"] == "none"
    # the check read it on the emblem: no miss; no check at all: no rate
    assert maskreview.gate(rows, d, found={"FI-18-e1"})["misses"] == []
    assert maskreview.gate(rows, d)["miss_rate"] is None
    text = "\n".join(maskreview.gate_lines(report))
    assert "1 current defect verdict" in text and "verdict name-legible  FI-18-e1" in text and "missed by the check: 1 of 1" in text
    assert "--require-review makes them fail" in text


def test_an_unreviewed_picture_fails_the_check_only_with_require_review(world):
    d = _drawn(world)
    rows = [_row(d[("FI-18", "emblem1")])]                    # clean; the flag has none
    assert maskreview.gate(rows, d)["exit"] == 0
    strict = maskreview.gate(rows, d, require_review=True)
    assert strict["exit"] == 1
    assert "no verdict    FI-18-f1" in "\n".join(maskreview.gate_lines(strict))
    rows.append(_row(d[("FI-18", "flag1")], maskreview.KEPT_UNMASKED))
    assert maskreview.gate(rows, d, require_review=True)["exit"] == 0


def _cli_world(world, monkeypatch):
    from types import SimpleNamespace

    from src import cli

    monkeypatch.setattr(cli, "_asset_regions",
                        lambda cfg, countries: (["FI-18"], {"FI-18": ["Uusimaa"]}, notedata.EMPTY, {"FI": "FIN"}))
    reports = world["tmp"] / "reports"
    reports.mkdir(exist_ok=True)
    # masks.tsv and mask_review.tsv sit beside regions.tsv, as in assets/notes/
    return cli, SimpleNamespace(reports_dir=reports, notes_file=world["notes"], types_file=None,
                                asset_layers=[world["media"]])


def test_check_masks_fails_on_a_current_defect_verdict_and_records_the_gate(world, monkeypatch):
    cli, cfg = _cli_world(world, monkeypatch)
    d = _drawn(world)
    maskreview.append(world["tmp"] / maskreview.FILE, [_row(d[("FI-18", "emblem1")], maskreview.DAMAGED),
                                                        _row(d[("FI-18", "flag1")])])

    def part(cfg, countries, index, of, unmasked=False):          # the detector's half, read nothing
        return {"looked": 2, "seconds": 0.0, "findings": [], "table": [], "problems": [], "readings": {},
                "drawn": [maskreview.plain(x) for x in d.values()]}

    monkeypatch.setattr(cli, "_check_masks_part", part)
    assert cli._check_masks(cfg, ["FIN"]) == 1                  # the damaged verdict stands
    report = json.loads((cfg.reports_dir / "mask_check.json").read_text(encoding="utf-8"))["review"]
    assert [x["asset"] for x in report["defects"]] == ["FI-18-e1"] and report["no_current_verdict"] == []
    assert cli._check_masks(cfg, ["FIN"], unmasked=True) == 0  # the unmasked read never fails
    # a fix changes the masks: the verdict goes stale, the check passes, and the picture is reported
    with io.open(world["masks"], "a", encoding="utf-8", newline="") as handle:
        handle.write("\t".join([world["emblem_sha"], "media/FI-18-e1.png", "0.1 0.6 0.5 0.6 0.5 0.7 0.1 0.7",
                                "NYLAND", "0.9", "hand", "yes", "by hand"]) + "\n")
    d = _drawn(world)
    assert cli._check_masks(cfg, ["FIN"]) == 0
    assert cli._check_masks(cfg, ["FIN"], require_review=True) == 1
    report = json.loads((cfg.reports_dir / "mask_check.json").read_text(encoding="utf-8"))["review"]
    assert report["no_current_verdict"] == [{"asset": "FI-18-e1", "file": d[("FI-18", "emblem1")].file,
                                             "review": "stale:masks"}]


def test_prepare_assets_adds_a_review_to_every_row_and_never_fails_on_it(world, monkeypatch, capsys):
    from PIL import Image

    from src.config import RunConfig

    cli, _ = _cli_world(world, monkeypatch)
    for name, colour in (("FI-18-f1.png", (0, 0, 255, 255)), ("FI-18-e1.png", (255, 0, 0, 255))):
        image = Image.new("RGBA", (120, 80), colour)
        image.paste((255, 255, 255, 255), (10, 10, 60, 40))
        image.save(world["media"] / name)
    _tsv(world["media"] / "sources.tsv", ["file", "source", "licence", "credit", "note", "keyline"],
         [["FI-18-f1.png", "https://example.org/f", "", "", "", "no"], ["FI-18-e1.png", "https://example.org/e", "", "", "", ""]])
    emblem_sha = textmask.source_sha(world["media"] / "FI-18-e1.png")
    _tsv(world["masks"], MASK_COLS, [[emblem_sha, "media/FI-18-e1.png", "0.1 0.1 0.5 0.1 0.5 0.2 0.1 0.2", "UUSIMAA",
                                      "0.95", "detected", "yes", ""]])
    d = _drawn(world)
    maskreview.append(world["tmp"] / maskreview.FILE, [_row(d[("FI-18", "emblem1")], maskreview.NAME_LEGIBLE)])
    cfg = RunConfig(build_dir=world["tmp"] / "build", reports_dir=world["tmp"] / "reports",
                    notes_file=world["notes"], types_file=None, assets_dir=world["media"])
    assert cli._prepare_assets(cfg, ["FIN"]) == 0              # a defect verdict never fails the build
    rows = json.loads((cfg.reports_dir / "assets.json").read_text(encoding="utf-8"))["assets"]
    assert {r["asset"]: r["review"] for r in rows} == {"FI-18-f1.png": "none", "FI-18-e1.png": "current:name-legible"}
    assert "1 of 2 pictures with no current verdict" in capsys.readouterr().out
    # the renders are stamped with the key they were drawn under; a mask added since makes them stale
    assert not any(maskreview.render_stale(cfg.build_dir, x) for x in d.values())
    with io.open(world["masks"], "a", encoding="utf-8", newline="") as handle:
        handle.write("\t".join([emblem_sha, "media/FI-18-e1.png", "0.1 0.6 0.5 0.6 0.5 0.7 0.1 0.7",
                                "NYLAND", "0.9", "hand", "yes", "by hand"]) + "\n")
    after = _drawn(world)
    assert maskreview.render_stale(cfg.build_dir, after[("FI-18", "emblem1")])
    assert not maskreview.render_stale(cfg.build_dir, after[("FI-18", "flag1")])
    cli._prepare_assets(cfg, ["FIN"])
    assert not maskreview.render_stale(cfg.build_dir, after[("FI-18", "emblem1")])


def test_a_render_no_prepare_recorded_is_stale(world):
    d = _drawn(world)[("FI-18", "flag1")]
    assert maskreview.render_stale(world["tmp"] / "nowhere", d)
    maskreview.write_render_keys(world["tmp"] / "b", {("FI-18", "flag1"): d})
    other = maskreview.Drawn(**{**maskreview.plain(d), "asset": "FI-18-f2"})
    maskreview.write_render_keys(world["tmp"] / "b", {("FI-18", "flag2"): other})     # merged, not replaced
    assert not maskreview.render_stale(world["tmp"] / "b", d) and not maskreview.render_stale(world["tmp"] / "b", other)


def test_a_packet_shows_small_pictures_and_a_swapped_one_without_its_twin(tmp_path):
    from PIL import Image

    from src import readingbatch

    build = tmp_path / "build"
    build.mkdir()
    Image.new("RGBA", (1200, 800), (255, 0, 0, 255)).save(build / "FI-18-e1.png")
    Image.new("RGBA", (1200, 800), (0, 0, 255, 255)).save(build / "FI-18-e1u.png")
    layer = tmp_path / "layer"
    layer.mkdir()
    (layer / "FI-18-e1.png").write_bytes(b"x")
    out = tmp_path / "packet"
    plain = readingbatch._pictures("FI-18", [layer], {}, {}, out, build)
    e1 = plain["emblem1"]
    assert e1["question_side"] == "pictures/FI-18-e1.png" and e1["unmasked"] == "pictures/FI-18-e1u.png"
    with Image.open(out / e1["question_side"]) as img:
        assert max(img.size) == readingbatch.IMAGE_LONG_SIDE
    assert e1["image_tokens"] == 2 * readingbatch.image_tokens((300, 200))
    swapped = readingbatch._pictures("FI-18", [layer], {}, {}, tmp_path / "p2", build,
                                     swap={"emblem1": build / "FI-18-e1u.png"})
    assert swapped["emblem1"]["unmasked"] == ""
    with Image.open(tmp_path / "p2" / "pictures" / "FI-18-e1.png") as img:
        assert img.getpixel((5, 5))[:3] == (0, 0, 255)                # the twin, under the ordinary name
    assert json.dumps(swapped)                                        # nothing in it that is not data


def test_a_defect_on_a_picture_nothing_paints_is_named_a_source_defect(world):
    """On 2026-10-05 eight US seals arrived with their legends blanked; nothing in masks.tsv
    painted them, so the `damaged` verdict asks for another picture, not a mask fix."""
    d = _drawn(world)
    rows = [_row(d[("FI-18", "flag1")], maskreview.DAMAGED), _row(d[("FI-18", "emblem1")], maskreview.DAMAGED)]
    report = maskreview.gate(rows, d)
    assert {x["asset"]: x["painted"] for x in report["defects"]} == {"FI-18-f1": False, "FI-18-e1": True}
    lines = maskreview.gate_lines(report)
    assert any("FI-18-f1" in line and maskreview.SOURCE_DEFECT in line for line in lines)
    assert not any("FI-18-e1" in line and maskreview.SOURCE_DEFECT in line for line in lines)


def test_a_name_legible_verdict_on_an_unpainted_picture_is_not_a_source_defect():
    assert maskreview.source_defect(maskreview.DAMAGED, False)
    assert not maskreview.source_defect(maskreview.NAME_LEGIBLE, False)
    assert not maskreview.source_defect(maskreview.DAMAGED, True)
