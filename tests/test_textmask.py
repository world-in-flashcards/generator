"""Painting out lettering: the table, the rule, the paint and the cache key. No detector needed."""

import pytest
from PIL import Image

from src import assets, textmask
from src.textmask import Box
from src import datasets


def test_the_rule_paints_words_and_leaves_shapes():
    quad = [(10, 10), (90, 10), (90, 30), (10, 30)]
    assert textmask.is_text(quad, 200, 200, "AQMOLA", 1.0)
    assert textmask.is_text(quad, 200, 200, "Llluunenf", 0.61)      # Shymkent's cursive, misread but read
    assert textmask.is_text(quad, 200, 200, "彰", 0.98)              # one CJK character is a word
    # Malta's arms: a row of stars, a lone ring, nothing read at all.
    assert not textmask.is_text(quad, 200, 200, "★★★", 0.99)
    assert not textmask.is_text(quad, 200, 200, "O", 0.88)
    assert not textmask.is_text(quad, 200, 200, "", 0.0)
    assert not textmask.is_text(quad, 200, 200, "AQMOLA", 0.4)


def test_a_chinese_reading_counts_only_where_chinese_is_written():
    quad = [(10, 10), (90, 10), (90, 30), (10, 30)]
    # Vanuatu's cross read as 十, Paraguay's sun as 米, a row of Albanian fleurs-de-lis as 号号号.
    for shape in ("十", "米", "号号号", "Hualien 花"):
        assert not textmask.is_text(quad, 200, 200, shape, 0.94, cjk=False)
    assert textmask.is_text(quad, 200, 200, "嘉義市", 1.0, cjk=True)
    assert textmask.is_text(quad, 200, 200, "AQMOLA", 1.0, cjk=False)


def test_a_box_covering_most_of_the_picture_is_never_text():
    assert not textmask.is_text([(0, 0), (180, 0), (180, 150), (0, 150)], 200, 200, "HUGE", 1.0)


def test_paint_uses_the_colour_around_the_box():
    image = Image.new("RGBA", (100, 50), (0, 128, 0, 255))
    for x in range(40, 60):
        for y in range(20, 30):
            image.putpixel((x, y), (255, 255, 255, 255))      # the "lettering"
    out = textmask.paint(image, [(0.4, 0.4, 0.6, 0.4, 0.6, 0.6, 0.4, 0.6)])
    assert out.getpixel((50, 25)) == (0, 128, 0, 255)
    assert image.getpixel((50, 25)) == (255, 255, 255, 255)   # the original is untouched


def test_merge_records_every_box_and_never_rewrites_a_row(tmp_path):
    table = tmp_path / "masks.tsv"
    quad = (0.1, 0.1, 0.9, 0.1, 0.9, 0.2, 0.1, 0.2)
    textmask.merge(table, {"aaa": ("data/commons/X-f1.svg", [Box(quad, "NAME", 0.99, True),
                                                             Box(quad, "★", 1.0, False)]),
                           "bbb": ("data/commons/Y-f1.svg", [])}, "2026-09-14")
    rows = textmask.read_rows(table)
    assert [(r["sha"], r["use"], r["kind"]) for r in rows] == [
        ("aaa", "yes", "detected"), ("aaa", "no", "detected"), ("bbb", "no", "none")]
    # A person turns the first box off; a rerun that finds it again must not undo that.
    rows[0]["use"] = "no"
    with open(table, "w", encoding="utf-8-sig", newline="") as fh:
        import csv

        writer = csv.DictWriter(fh, fieldnames=textmask.COLUMNS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    textmask.merge(table, {"aaa": ("data/commons/X-f1.svg", [Box(quad, "NAME", 0.99, True)])}, "2026-09-15")
    assert textmask.read_rows(table)[0]["use"] == "no"
    assert textmask.load(table) == {}


def test_a_file_with_no_row_is_named_as_never_scanned(tmp_path):
    # A file that arrives after the last --detect-text is drawn with no masks.tsv row (Samoa's
    # staged flag, Bermuda's two city flags), so --prepare-assets says so.
    table = tmp_path / "masks.tsv"
    quad = (0.1, 0.1, 0.9, 0.1, 0.9, 0.2, 0.1, 0.2)
    textmask.merge(table, {"aaa": ("data/commons/X-f1.svg", [Box(quad, "★", 1.0, False)]),
                           "bbb": ("data/commons/Y-f1.svg", [])}, "2026-09-28")
    # A row of any kind counts as scanned, a `none` row (no text found) included.
    assert textmask.scanned_shas(table) == {"aaa", "bbb"}
    assert textmask.scanned_shas(tmp_path / "absent.tsv") == set()
    assert textmask.unscanned_line([]) is None
    line = textmask.unscanned_line(["WSM-f1.svg", "BMU.3_1-f1.svg"])
    assert line.startswith("  2 drawn file(s) have no masks.tsv row") and "BMU.3_1-f1.svg, WSM-f1.svg;" in line
    many = textmask.unscanned_line([f"Z{i:02d}-f1.png" for i in range(12)])
    assert "12 drawn" in many and "Z09-f1.png ..." in many and "Z10-f1.png" not in many


def test_load_refuses_a_typo_in_use(tmp_path):
    table = tmp_path / "masks.tsv"
    table.write_text("\t".join(textmask.COLUMNS) + "\n"
                     "aaa\tf.svg\t0.1 0.1 0.2 0.1 0.2 0.2 0.1 0.2\tX\t1\tdetected\tyse\t\n", encoding="utf-8")
    with pytest.raises(textmask.MaskProblem, match="use must be yes or no"):
        textmask.load(table)


def test_masks_are_keyed_on_the_source_bytes(tmp_path):
    source = tmp_path / "X-f1.png"
    Image.new("RGBA", (40, 20), (0, 0, 255, 255)).save(source)
    quads = [(0.1, 0.1, 0.5, 0.1, 0.5, 0.5, 0.1, 0.5)]
    masks = {textmask.source_sha(source): quads}
    assert textmask.for_source(masks, source) == tuple(quads)
    Image.new("RGBA", (40, 20), (255, 0, 0, 255)).save(source)     # replaced: a different picture
    assert textmask.for_source(masks, source) == ()


def test_a_country_is_read_in_its_script_keyed_on_the_alpha3():
    from src import notedata

    assert textmask.scripts_for(notedata.country_of("THA.20_1")) == ("thai",)
    assert textmask.scripts_for(notedata.country_of("MA-02")) == ("arabic",)
    assert textmask.scripts_for(notedata.country_of("IN-UP")) == ("devanagari",)   # a state adds its own name's
    assert textmask.scripts_for(notedata.country_of("GR-A")) == ("greek",)
    assert textmask.scripts_for(notedata.country_of("ME-04")) == ("cyrillic",)
    assert textmask.scripts_for("FRA") == ()
    assert textmask.scripts_for("TH") == ()               # an alpha-2 is not a key
    for country, scripts in textmask.COUNTRY_SCRIPTS.items():
        assert len(country) == 3 and country.isupper()
        assert scripts and all(s in textmask.SCRIPT_MODELS for s in scripts)
    for model in textmask.SCRIPT_MODELS.values():
        assert len(model.sha256) == 64
        if model.engine == textmask.RAPIDOCR:
            assert model.file.endswith(".onnx") and model.url.startswith("https://www.modelscope.cn/models/RapidAI/")
        else:
            assert model.engine == textmask.TESSERACT and model.file.endswith(".traineddata")
            assert model.url == ("https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/"
                                 f"{textmask.TESSDATA_COMMIT}/{model.file}")
    assert textmask.MODEL_BASE_URL.startswith("https://www.modelscope.cn/models/RapidAI/")


def test_a_script_recogniser_counts_only_its_own_letters():
    quad = [(10, 10), (90, 10), (90, 30), (10, 30)]
    assert textmask.is_text(quad, 200, 200, "จังหวัดตาก", 0.95, script="thai")
    assert textmask.is_text(quad, 200, 200, "ةزيجلا ةظفاحم", 0.86, script="arabic")
    assert textmask.is_text(quad, 200, 200, "Хэнтий", 0.71, script="cyrillic")
    # Latin read by a script's model is the default recogniser's business; one letter is a shape.
    assert not textmask.is_text(quad, 200, 200, "ROMA", 0.99, script="thai")
    assert not textmask.is_text(quad, 200, 200, "ห", 0.99, script="thai")
    assert not textmask.is_text(quad, 200, 200, "๒๕๒๕", 0.99, script="thai")      # a year, in Thai digits
    assert not textmask.is_text(quad, 200, 200, "จังหวัด", 0.53, script="thai")


def _row(note="detected 2026-09-14; not read as lettering", use="no", text="", score="0.00", kind="detected"):
    return {"sha": "aaa", "file": "data/commons/THA.20_1-f1.svg", "quad": "0.1 0.1 0.9 0.1 0.9 0.2 0.1 0.2",
            "text": text, "score": score, "kind": kind, "use": use, "#note": note}


def test_a_reread_turns_on_lettering_and_keeps_what_the_row_said():
    rows = [_row(text="URAT", score="0.27"), _row(text="W", score="0.08")]
    turned = textmask.apply_rereads(rows, {
        0: [textmask.Reading("th_PP-OCRv5_rec_mobile", "จงหวดลาพูน", 1.0, True)],
        1: [textmask.Reading("th_PP-OCRv5_rec_mobile", "R5", 0.34, False)],
    }, "2026-09-14")
    assert turned == {"th_PP-OCRv5_rec_mobile": 1}
    assert len(rows) == 2
    assert (rows[0]["use"], rows[0]["text"], rows[0]["score"]) == ("yes", "จงหวดลาพูน", "1.00")
    assert rows[0]["#note"].startswith("detected 2026-09-14; not read as lettering; re-read 2026-09-14 by "
                                       "th_PP-OCRv5_rec_mobile as `จงหวดลาพูน` 1.00, lettering")
    assert rows[0]["#note"].endswith("was `URAT` 0.27")
    # Unchanged, but the reading is recorded, which is what lets a rerun skip it.
    assert (rows[1]["use"], rows[1]["text"], rows[1]["score"]) == ("no", "W", "0.08")
    assert "re-read 2026-09-14 by th_PP-OCRv5_rec_mobile as `R5` 0.34, not lettering" in rows[1]["#note"]
    assert not textmask.rereadable(rows[1], "th_PP-OCRv5_rec_mobile")
    assert textmask.rereadable(rows[1], "arabic_PP-OCRv5_rec_mobile")


def test_a_reread_never_touches_a_ruling_by_hand_a_painted_box_or_an_empty_file():
    hand = _row(note="detected 2026-09-14; turned off by hand 2026-09-14 after the before/after sheets: a crest",
                text="VR", score="1.00")
    painted = _row(use="yes", text="AQMOLA", score="1.00", note="detected 2026-09-14")
    empty = _row(kind="none", note="detected 2026-09-14: no text")
    empty["quad"] = ""
    rows = [dict(hand), dict(painted), dict(empty)]
    reading = textmask.Reading("th_PP-OCRv5_rec_mobile", "จังหวัด", 0.99, True)
    assert textmask.apply_rereads(rows, {0: [reading], 1: [reading], 2: [reading]}, "2026-09-15") == {}
    assert rows == [hand, painted, empty]


def test_a_reread_stops_at_the_first_recogniser_that_reads_letters():
    rows = [_row()]
    textmask.apply_rereads(rows, {0: [textmask.Reading("a_model", "xx", 0.9, True),
                                      textmask.Reading("b_model", "yy", 0.9, True)]}, "2026-09-14")
    assert "by a_model" in rows[0]["#note"] and "by b_model" not in rows[0]["#note"]


def test_the_rereads_round_trip_through_the_table(tmp_path):
    table = tmp_path / "masks.tsv"
    quad = (0.1, 0.1, 0.9, 0.1, 0.9, 0.2, 0.1, 0.2)
    textmask.merge(table, {"aaa": ("data/commons/X-f1.svg", [Box(quad, "", 0.0, False)])}, "2026-09-14")
    rows = textmask.read_rows(table)
    textmask.apply_rereads(rows, {0: [textmask.Reading("th_PP-OCRv5_rec_mobile", "จังหวัด", 0.9, True)]},
                           "2026-09-14")
    textmask.write_rows(table, rows)
    assert textmask.load(table) == {"aaa": [quad]}
    assert textmask.read_rows(table)[0]["text"] == "จังหวัด"


class _FakeEngine:
    """Stands in for RapidOCR: one detected box; the default model reads it as noise, the Thai one as a name."""

    def __init__(self, rec_model_path=None):
        self.model = rec_model_path

    def __call__(self, image, use_det=False, use_cls=False, use_rec=True):
        if use_det:
            return [[[10, 10], [90, 10], [90, 30], [10, 30]]], None
        if self.model and "th_" in self.model:
            return [["จังหวัดลำพูน", 0.97]], None
        return [["URAT", 0.27]], None


def test_detection_reads_a_box_again_in_the_country_script(tmp_path, monkeypatch):
    import sys
    import types

    monkeypatch.setitem(sys.modules, "rapidocr_onnxruntime", types.SimpleNamespace(RapidOCR=_FakeEngine))
    monkeypatch.setattr(textmask, "ensure_model", lambda script, models_dir: tmp_path / textmask.SCRIPT_MODELS[script].file)
    detector = textmask.Detector(tmp_path)
    image = Image.new("RGBA", (200, 100), (0, 0, 255, 255))

    [plain] = detector.boxes(image, cjk=False)                        # a country with no script entry
    assert (plain.text, plain.lettering, plain.tried) == ("URAT", False, ())
    [thai] = detector.boxes(image, cjk=False, scripts=textmask.scripts_for("THA"))
    assert (thai.text, thai.lettering, thai.reader) == ("จังหวัดลำพูน", True, "th_PP-OCRv5_rec_mobile")

    table = tmp_path / "masks.tsv"
    textmask.merge(table, {"aaa": ("data/commons/THA.20_1-f1.svg", [thai])}, "2026-09-14")
    [row] = textmask.read_rows(table)
    assert row["use"] == "yes"
    assert row["#note"] == "detected 2026-09-14; read by th_PP-OCRv5_rec_mobile, lettering"
    assert not textmask.rereadable(row, "th_PP-OCRv5_rec_mobile")


class _JawiEngine:
    """RapidOCR stand-in for a Malaysian state's arms: the default model reads the Jawi as noise, the
    Cyrillic one (standing for any other script listed first) as noise too, the Arabic one as Jawi."""

    def __init__(self, rec_model_path=None, **threads):
        self.model = rec_model_path or ""

    def __call__(self, image, use_det=False, use_cls=False, use_rec=True):
        if use_det:
            return [[[10, 10], [90, 10], [90, 30], [10, 30]]], None
        if "arabic_" in self.model:
            return [["قدح", 0.93]], None       # قدح, Kedah in Jawi
        if "cyrillic_" in self.model:
            return [["л", 0.40]], None
        return [["zlm", 0.31]], None


def test_malaysia_and_brunei_are_read_in_jawi_as_well_as_latin(tmp_path, monkeypatch):
    """Ruled 2026-09-26 by Jens Nordmark (@nordmarj): the state arms name the state in Jawi beside the Latin,
    so the two countries carry the Arabic recogniser; Latin stays the default model's."""
    import sys
    import types

    from src import notedata

    assert textmask.scripts_for(notedata.country_of("MYS.2_1")) == ("arabic",)
    assert textmask.scripts_for("BRN") == ("arabic",)
    monkeypatch.setitem(sys.modules, "rapidocr_onnxruntime", types.SimpleNamespace(RapidOCR=_JawiEngine))
    monkeypatch.setattr(textmask, "ensure_model", lambda script, models_dir: tmp_path / textmask.SCRIPT_MODELS[script].file)
    image = Image.new("RGBA", (200, 100), (0, 0, 255, 255))
    [jawi] = textmask.Detector(tmp_path).boxes(image, cjk=False, scripts=textmask.scripts_for("MYS"))
    assert (jawi.text, jawi.lettering, jawi.reader) == ("قدح", True, "arabic_PP-OCRv5_rec_mobile")
    # A country with two scripts besides Latin tries them in order, and the first that reads its own
    # letters wins; each reading still counts only its own script's letters.
    [second] = textmask.Detector(tmp_path).boxes(image, cjk=False, scripts=("cyrillic", "arabic"))
    assert second.reader == "arabic_PP-OCRv5_rec_mobile"
    assert second.tried == ("cyrillic_PP-OCRv5_rec_mobile", "arabic_PP-OCRv5_rec_mobile")
    quad = [(10, 10), (90, 10), (90, 30), (10, 30)]
    assert not textmask.is_text(quad, 200, 200, "KEDAH", 0.99, script="arabic")


def test_a_model_file_that_does_not_match_its_digest_is_refused(tmp_path):
    (tmp_path / textmask.SCRIPT_MODELS["thai"].file).write_bytes(b"not a model")
    with pytest.raises(textmask.MaskProblem, match="SHA-256"):
        textmask.ensure_model("thai", tmp_path)


def test_masks_change_the_cache_key_only_when_there_are_some(tmp_path):
    source = tmp_path / "X-f1.png"
    Image.new("RGBA", (40, 20), (0, 0, 255, 255)).save(source)
    plain = assets.source_fingerprint(source, assets.DEFAULT_ASSET_SPEC)
    assert assets.source_fingerprint(source, assets.DEFAULT_ASSET_SPEC, masks=()) == plain
    quad = (0.1, 0.1, 0.5, 0.1, 0.5, 0.5, 0.1, 0.5)
    assert assets.source_fingerprint(source, assets.DEFAULT_ASSET_SPEC, masks=(quad,)) != plain


def test_prepare_paints_before_it_saves(tmp_path):
    source = tmp_path / "X-f1.png"
    image = Image.new("RGBA", (200, 100), (0, 0, 255, 255))
    for x in range(80, 120):
        for y in range(40, 60):
            image.putpixel((x, y), (255, 255, 0, 255))
    image.save(source)
    target = tmp_path / "out.png"
    assets.prepare(source, target, masks=((0.4, 0.4, 0.6, 0.4, 0.6, 0.6, 0.4, 0.6),))
    with Image.open(target) as out:
        assert out.convert("RGBA").getpixel((100, 50)) == (0, 0, 255, 255)


def _ribbon(size=(200, 120), ribbon=(255, 220, 0, 255), field=(0, 40, 160, 255),
            top=50, bottom=70, ink=(0, 0, 0, 255), letters=((60, 100),)):
    """A horizontal ribbon on a field, with black lettering nearly filling its height."""
    image = Image.new("RGBA", size, field)
    for x in range(size[0]):
        for y in range(top, bottom):
            image.putpixel((x, y), ribbon)
    for x0, x1 in letters:
        for x in range(x0, x1, 6):
            for dx in range(3):
                for y in range(top + 3, bottom - 3):
                    image.putpixel((x + dx, y), ink)
    return image


def test_the_fill_is_the_ribbon_under_the_box_not_the_field_around_it():
    """The defect this rule exists for: the bounding box's border is off the ribbon entirely."""
    image = _ribbon()
    quad = (0.3, 50 / 120, 0.5, 50 / 120, 0.5, 70 / 120, 0.3, 70 / 120)
    out = textmask.paint(image, [quad])
    assert out.getpixel((62, 60)) == (255, 220, 0, 255)       # a letter, now ribbon
    assert out.getpixel((120, 60)) == (255, 220, 0, 255)      # the ribbon beyond the box
    assert out.getpixel((70, 30)) == (0, 40, 160, 255)        # the field above is untouched
    assert out.getpixel((70, 100)) == (0, 40, 160, 255)


def test_the_fill_stops_where_the_ribbon_does():
    """The padding is 15% of the box's short side, and on a ribbon that lands on the field."""
    image = _ribbon()
    quad = (0.3, 50 / 120, 0.5, 50 / 120, 0.5, 70 / 120, 0.3, 70 / 120)
    out = textmask.paint(image, [quad])
    for y in (47, 48, 49, 71, 72, 73):                        # inside the padding, off the ribbon
        assert out.getpixel((70, y)) == (0, 40, 160, 255), y


def test_a_box_on_flat_ground_is_painted_whole_with_its_padding_and_no_further():
    ground, ink = (200, 30, 30, 255), (255, 255, 255, 255)
    image = Image.new("RGBA", (100, 100), ground)
    for x in range(40, 60):                                    # the lettering, filling the 20 x 10 px box
        for y in range(45, 55):
            image.putpixel((x, y), ink)
    in_padding = [(38, 50), (61, 50), (50, 43), (50, 56), (37, 42)]    # strokes reaching past the box
    beyond = [(35, 50), (65, 50), (50, 40), (50, 60), (36, 41)]       # specks a few px past the padding
    for p in in_padding + beyond:
        image.putpixel(p, ink)
    out = textmask.paint(image, [(0.4, 0.45, 0.6, 0.45, 0.6, 0.55, 0.4, 0.55)])
    assert all(out.getpixel((x, y)) == ground for x in range(37, 63) for y in range(42, 58))
    assert [out.getpixel(p) for p in beyond] == [ink] * len(beyond)


def test_a_rotated_box_follows_the_ribbon_it_sits_on():
    """These quads are four x y pairs and are often not axis-aligned; that is the whole point."""
    import math
    image = Image.new("RGBA", (200, 200), (0, 40, 160, 255))
    centre, angle = (100, 100), math.radians(20)
    for t in range(-90, 90):
        for n in range(-12, 13):
            x = centre[0] + t * math.cos(angle) - n * math.sin(angle)
            y = centre[1] + t * math.sin(angle) + n * math.cos(angle)
            if 0 <= int(x) < 200 and 0 <= int(y) < 200:
                ink = abs(n) < 8 and -40 < t < 40 and int(t) % 8 < 3
                image.putpixel((int(x), int(y)), (0, 0, 0, 255) if ink else (255, 220, 0, 255))
    corners = []
    for t, n in ((-45, -10), (45, -10), (45, 10), (-45, 10)):
        corners += [(centre[0] + t * math.cos(angle) - n * math.sin(angle)) / 200,
                    (centre[1] + t * math.sin(angle) + n * math.cos(angle)) / 200]
    out = textmask.paint(image, [tuple(corners)])
    assert out.getpixel((100, 100)) == (255, 220, 0, 255)     # the lettering is gone
    assert out.getpixel((100, 160)) == (0, 40, 160, 255)      # the field below the ribbon stands
    assert out.getpixel((40, 40)) == (0, 40, 160, 255)


def test_a_box_that_runs_off_the_canvas_edge_paints_what_is_there():
    image = _ribbon(top=0, bottom=20, letters=((60, 100),))
    quad = (0.3, 0.0, 0.5, 0.0, 0.5, 20 / 120, 0.3, 20 / 120)
    out = textmask.paint(image, [quad])
    assert out.getpixel((62, 10)) == (255, 220, 0, 255)
    assert out.getpixel((70, 60)) == (0, 40, 160, 255)


def test_a_box_over_transparency_clears_and_leaves_the_seal_alone():
    image = Image.new("RGBA", (200, 120), (0, 0, 0, 0))
    for x in range(200):                                       # a seal's rim across the picture
        for y in range(20, 30):
            image.putpixel((x, y), (30, 30, 30, 255))
    for x in range(60, 140, 6):                                # a caption on nothing
        for dx in range(3):
            for y in range(70, 90):
                image.putpixel((x + dx, y), (0, 0, 0, 255))
    out = textmask.paint(image, [(0.3, 70 / 120, 0.7, 70 / 120, 0.7, 90 / 120, 0.3, 90 / 120)])
    assert out.getpixel((61, 80))[3] == 0                      # the caption is cleared
    assert out.getpixel((100, 25)) == (30, 30, 30, 255)        # the rim is untouched


def test_lettering_joined_to_the_design_still_goes():
    """Bold letters touch the ribbon's edging; sparing the edging must not spare the word."""
    image = _ribbon(top=50, bottom=70, letters=())
    for x in range(200):                                       # edging the letters will touch
        for y in (50, 51, 68, 69):
            image.putpixel((x, y), (0, 0, 0, 255))
    for x in range(62, 100, 10):
        for dx in range(3):
            for y in range(51, 69):                            # touching the edging at both ends
                image.putpixel((x + dx, y), (0, 0, 0, 255))
    out = textmask.paint(image, [(0.3, 50 / 120, 0.5, 50 / 120, 0.5, 70 / 120, 0.3, 70 / 120)])
    assert out.getpixel((63, 60)) == (255, 220, 0, 255)
    assert out.getpixel((150, 50)) == (0, 0, 0, 255)           # the edging beyond the box stands


def test_the_ends_of_the_line_of_text_are_where_the_ground_is_read():
    corners = [(10.0, 10.0), (50.0, 10.0), (50.0, 20.0), (10.0, 20.0)]
    ahead, behind = textmask.beyond_the_ends(corners, 4)
    assert ahead[0] == (14.0, 10.0) and behind[0] == (6.0, 10.0)


def _two_layers(tmp_path):
    """A checked layer holding a flag and a fallback layer holding the emblem the checked one lacks."""
    checked, staged = tmp_path / "assets" / "media", tmp_path / "data" / "commons"
    checked.mkdir(parents=True)
    staged.mkdir(parents=True)
    Image.new("RGBA", (200, 100), (0, 0, 255, 255)).save(checked / "THA.1_1-f1.png")
    Image.new("RGBA", (200, 200), (255, 0, 0, 255)).save(staged / "THA.1_1-e1.png")
    return checked, staged


def test_detection_is_shown_the_checked_layer_too(tmp_path, monkeypatch):
    # Every layer a build draws from is offered: skipping `assets/media/` on the claim that geosiwk's
    # images cover their names would miss lettering on 414 of its 2,416 files.
    import sys
    import types

    from src import cli
    from src.config import RunConfig

    monkeypatch.setitem(sys.modules, "rapidocr_onnxruntime", types.SimpleNamespace(RapidOCR=_FakeEngine))
    monkeypatch.setattr(textmask, "ensure_model", lambda script, models_dir: tmp_path / textmask.SCRIPT_MODELS[script].file)
    checked, staged = _two_layers(tmp_path)
    cfg = RunConfig(data_dir=tmp_path / "data" / "boundaries", assets_dir=checked, assets_fallback=[staged])
    table = tmp_path / "masks.tsv"
    cli._detect_text(cfg, ["THA.1_1"], cfg.asset_layers, table)
    rows = textmask.read_rows(table)
    assert sorted(r["file"].rsplit("/", 1)[-1] for r in rows) == ["THA.1_1-e1.png", "THA.1_1-f1.png"]
    assert all(r["use"] == "yes" for r in rows)
    assert textmask.for_source(textmask.load(table), checked / "THA.1_1-f1.png")


def test_a_reread_reaches_the_checked_layer_and_skips_what_the_build_does_not_draw(tmp_path, monkeypatch):
    import sys
    import types

    from src import cli
    from src.config import RunConfig

    monkeypatch.setitem(sys.modules, "rapidocr_onnxruntime", types.SimpleNamespace(RapidOCR=_FakeEngine))
    monkeypatch.setattr(textmask, "ensure_model", lambda script, models_dir: tmp_path / textmask.SCRIPT_MODELS[script].file)
    checked, staged = _two_layers(tmp_path)
    # A staged flag the checked one outranks: never drawn, so never read.
    Image.new("RGBA", (120, 80), (0, 255, 0, 255)).save(staged / "THA.1_1-f1.png")
    quad = (0.1, 0.1, 0.5, 0.1, 0.5, 0.3, 0.1, 0.3)
    table = tmp_path / "masks.tsv"
    textmask.merge(table, {textmask.source_sha(p): (p.name, [Box(quad, "URAT", 0.27, False)])
                           for p in (checked / "THA.1_1-f1.png", staged / "THA.1_1-f1.png")}, "2026-09-25")
    cfg = RunConfig(data_dir=tmp_path / "data" / "boundaries", assets_dir=checked, assets_fallback=[staged])
    cli._reread_text(cfg, ["THA.1_1"], cfg.asset_layers, table)
    rows = {r["sha"]: r for r in textmask.read_rows(table)}
    assert rows[textmask.source_sha(checked / "THA.1_1-f1.png")]["use"] == "yes"
    assert rows[textmask.source_sha(staged / "THA.1_1-f1.png")]["use"] == "no"
    assert "re-read" not in rows[textmask.source_sha(staged / "THA.1_1-f1.png")]["#note"]


# --- masks cover the name, for new files: `--detect-text` paints the name and nothing else ----


class _NameAndMottoEngine:
    """RapidOCR stand-in for a county's emblem: two lines, told apart by where they are - the name
    across the top, the motto along the foot."""

    def __init__(self, rec_model_path=None, **_):
        self.model = rec_model_path

    def __call__(self, image, use_det=False, use_cls=False, use_rec=True, **_):
        if use_det:
            return [[[20, 5], [180, 5], [180, 25], [20, 25]], [[20, 75], [180, 75], [180, 95], [20, 95]]], None
        red = int(image[:, :, 0].mean()) > 128
        return [["KERICHO", 0.99] if red else ["PEACE AND UNITY", 0.97]], None


def _kericho(vocab=None):
    from src import maskcheck

    return maskcheck.card_names(["Kericho County", "Kericho"], ["Kericho County"], ["Kericho"], ["Kenya"],
                                vocab=vocab)


def test_a_motto_is_detected_but_only_the_name_is_painted(tmp_path, monkeypatch):
    # Masks cover the name and nothing else (ruled 2026-09-26 by Jens Nordmark (@nordmarj)), a new
    # file's included: `--detect-text` paints only the reading that is the name, never the motto.
    import sys
    import types

    from src import maskcheck

    monkeypatch.setitem(sys.modules, "rapidocr_onnxruntime", types.SimpleNamespace(RapidOCR=_NameAndMottoEngine))
    detector = textmask.Detector(tmp_path)
    image = Image.new("RGBA", (200, 100), (0, 0, 255, 255))
    image.paste((255, 0, 0, 255), (0, 0, 200, 30))
    name, motto = detector.named_boxes(image, _kericho())
    assert (name.text, name.lettering, name.use) == ("KERICHO", True, True)
    assert (motto.text, motto.lettering, motto.use) == ("PEACE AND UNITY", True, False)

    table = tmp_path / "masks.tsv"
    textmask.merge(table, {"aaa": ("data/commons/KE-12-e1.svg", [name, motto])}, "2026-09-27")
    rows = textmask.read_rows(table)
    assert [r["use"] for r in rows] == ["yes", "no"]
    assert "the name (name)" in rows[0]["#note"] and maskcheck.NOT_THE_NAME not in rows[0]["#note"]
    assert maskcheck.NOT_THE_NAME in rows[1]["#note"] and "Jens Nordmark (@nordmarj)" in rows[1]["#note"]
    # Left unpainted, it is no ruling on the name - the check still tests the claim - and no
    # re-read turns it back on for reading as lettering.
    assert not maskcheck.ruled_by_hand(rows[1])
    assert not textmask.rereadable(rows[1], "arabic_PP-OCRv5_rec_mobile")
    assert textmask.load(table) == {"aaa": [name.quad]}


def test_the_name_rule_classes_what_the_carry_out_classed():
    from src import maskcheck

    card = maskcheck.card_names(["Kericho County"], capital=["Nairobi"], country=["Kenya"])
    assert maskcheck.classify(["KERICHO COUNTY"], card)[0] == "name"
    assert maskcheck.classify(["OUR COUNTY, OUR COUNTRY"], card)[0] == "other"
    assert maskcheck.classify(["REPUBLIC OF KENYA"], card)[0] == "country"
    assert maskcheck.classify(["NAIROBI"], card)[0] == "capital"
    assert maskcheck.classify(["1963"], card)[0] == "date"
    assert maskcheck.classify(["KXRIXHO COXNTY"], card)[0] == "unsure"            # close, not close enough
    # Arabic handed back in visual order is still the name, and a coextensive capital's is too.
    qena = maskcheck.card_names(["Qena", "قنا"])
    assert maskcheck.classify(["انق"], qena)[0] == "name"
    banaadir = maskcheck.card_names(["Banaadir"], capital=["Mogadishu"], coextensive=True)
    assert maskcheck.classify(["MOGADISHU"], banaadir)[0] == "name"
    # A card named in a script nothing here reads: any lettering may be it.
    assert maskcheck.classify(["QWXZ"], maskcheck.card_names(["Tavush", "Տավուշ"]))[0] == "unsure"
    assert set(maskcheck.PAINTS) == {"name", "unsure"}


def test_a_line_holding_the_name_is_narrowed_to_it():
    from src import maskcheck

    spans = [(c, i / 28, (i + 1) / 28) for i, c in enumerate("COUNTY GOVERNMENT OF KERICHO")]
    a, b = maskcheck.narrow_to(("kericho", "kerichocounty"), spans)
    assert (round(a, 3), round(b, 3)) == (round(21 / 28, 3), 1.0)
    assert maskcheck.narrow_to(("kericho",), [(c, i / 8, (i + 1) / 8) for i, c in enumerate("KERICHO.")]) is None
    tuzi = [(c, i / 8, (i + 1) / 8) for i, c in enumerate("TUZI/TUZ")]
    assert maskcheck.narrow_to(("tuzi", "tuz"), tuzi) is None      # the rest names it again
    quad = maskcheck.cut_line([(0, 0), (100, 0), (100, 10), (0, 10)], 0.5, 1.0, (200, 100))
    assert quad == (0.25, 0.0, 0.5, 0.0, 0.5, 0.1, 0.25, 0.1)


def test_a_narrowed_line_is_two_rows_the_line_off_and_the_name_on(tmp_path):
    from src import maskcheck

    line = Box((0.1, 0.1, 0.9, 0.1, 0.9, 0.2, 0.1, 0.2), "COUNTY GOVERNMENT OF KERICHO", 0.98, True,
               use=True, why="the name (name): spells `kericho`", narrowed=(0.7, 0.1, 0.9, 0.1, 0.9, 0.2, 0.7, 0.2))
    table = tmp_path / "masks.tsv"
    textmask.merge(table, {"aaa": ("data/commons/KE-12-e1.svg", [line])}, "2026-09-27")
    rows = textmask.read_rows(table)
    assert [(r["kind"], r["use"]) for r in rows] == [("detected", "no"), ("narrowed", "yes")]
    assert textmask.load(table)["aaa"] == [(0.7, 0.1, 0.9, 0.1, 0.9, 0.2, 0.7, 0.2)]
    assert maskcheck.NOT_THE_NAME in rows[0]["#note"]


def test_the_real_detector_paints_the_name_and_leaves_the_motto():
    pytest.importorskip("rapidocr_onnxruntime")
    from PIL import ImageDraw, ImageFont

    from src import english, maskcheck, notedata

    image = Image.new("RGBA", (1400, 600), (20, 90, 160, 255))
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=64)
    draw.ellipse((580, 180, 820, 400), fill=(230, 200, 40, 255))
    draw.text((60, 40), "COUNTY GOVERNMENT OF KERICHO", font=font, fill=(255, 255, 255, 255))
    draw.text((360, 470), "PEACE AND UNITY", font=font, fill=(255, 255, 255, 255))
    vocab = english.vocabulary(notedata.load_types(datasets.tables("types.tsv")))
    boxes = {b.text: b for b in textmask.Detector().named_boxes(image, _kericho(vocab)) if b.lettering}
    assert boxes["PEACE AND UNITY"].use is False
    line = boxes["COUNTY GOVERNMENT OF KERICHO"]
    assert line.use is True and line.narrowed and line.narrowed[0] > 0.5
    assert maskcheck.PAINTS


# --- `exact` rows: a box painted exactly as drawn --------------------------------------------------

def _ring_picture():
    """A white disc with a red band from radius 30 to 42 round it, black ring lines just outside
    the band on both sides, a black dot (a rope's bead) 2 px beyond the outer line, and white
    'letters' in the band at the top."""
    image = Image.new("RGBA", (100, 100), (255, 255, 255, 255))
    px = image.load()
    for x in range(100):
        for y in range(100):
            r = ((x - 50) ** 2 + (y - 50) ** 2) ** 0.5
            if 30 <= r < 42:
                px[x, y] = (200, 20, 20, 255)
            elif 28 <= r < 30 or 42 <= r < 44:
                px[x, y] = (0, 0, 0, 255)
    for x in range(47, 54):
        for y in range(10, 18):
            px[x, y] = (255, 255, 255, 255)        # a letter at the top of the band (r 32..40)
    px[50, 4] = (0, 0, 0, 255)                     # a bead of the rope, beyond the outer line (r 46)
    return image


def test_load_reads_an_exact_row_as_exact_and_the_key_says_so(tmp_path):
    table = tmp_path / "masks.tsv"
    quad = "0.4000 0.0800 0.6000 0.0800 0.6000 0.2000 0.4000 0.2000"
    rows = [{"sha": "aaa", "file": "f", "quad": quad, "text": "N", "score": "", "kind": "exact", "use": "yes",
             "#note": "exact"},
            {"sha": "bbb", "file": "g", "quad": quad, "text": "N", "score": "", "kind": "hand", "use": "yes",
             "#note": "hand"}]
    textmask.write_rows(table, rows)
    masks = textmask.load(table)
    assert isinstance(masks["aaa"][0], textmask.Exact) and not isinstance(masks["bbb"][0], textmask.Exact)
    assert masks["aaa"][0] == masks["bbb"][0]                       # the same quad ...
    assert textmask.fingerprint(masks["aaa"]) != textmask.fingerprint(masks["bbb"])   # ... painted differently
    assert textmask.fingerprint(masks["bbb"]).endswith("0.2000")    # a file with no exact box keeps its key


def test_an_exact_box_clears_the_letters_and_leaves_the_ring_lines_and_the_rope():
    image = _ring_picture()
    # the band's top stretch, drawn to the ring lines' inner edges: x 44..56, y 8..20 (r 30..42)
    band = textmask.Exact((0.44, 0.08, 0.56, 0.08, 0.56, 0.20, 0.44, 0.20))
    out = textmask.paint(image, [band])
    assert out.getpixel((50, 14)) == (200, 20, 20, 255)            # the letter is band now
    before, after = image.load(), out.load()
    changed = [(x, y) for x in range(100) for y in range(100) if before[x, y] != after[x, y]]
    assert changed and all(44 <= x <= 56 and 8 <= y <= 20 for x, y in changed)   # nothing outside the quad
    # The ordinary paint grows the same quad by its padding onto the bead and the lines; an exact box does not.
    assert after[50, 4] == (0, 0, 0, 255) and after[50, 7] == (0, 0, 0, 255)


def _striped(width=120, height=40, period=6):
    """Diagonal stripes - a hatched ground - with a block of white 'letters' in the middle."""
    image = Image.new("RGBA", (width, height))
    px = image.load()
    for x in range(width):
        for y in range(height):
            px[x, y] = (200, 30, 30, 255) if (x + y) // (period // 2) % 2 else (30, 30, 200, 255)
    for x in range(50, 70):
        for y in range(15, 25):
            px[x, y] = (255, 255, 255, 255)
    return image


def test_a_clone_carries_the_stripes_across_where_lettering_was():
    image = _striped()
    box = (45 / 120, 12 / 40, 75 / 120, 12 / 40, 75 / 120, 28 / 40, 45 / 120, 28 / 40)
    # 36 px to the right: along the diagonal stripes a shift by a whole period (6) leaves them in step
    out = textmask.paint(image, [textmask.marked(box, ["clone", "0.3", "0"])])
    for x in range(45, 76):
        for y in range(12, 29):
            want = (200, 30, 30, 255) if (x + y) // 3 % 2 else (30, 30, 200, 255)
            assert out.getpixel((x, y)) == want, (x, y)     # the hatching runs on, no slab, no letter
    assert out.getpixel((10, 5)) == image.getpixel((10, 5))         # nothing outside the shape


def test_a_clone_reads_what_is_painted_before_it_and_leaves_a_source_off_the_picture_alone():
    image = Image.new("RGBA", (100, 20), (0, 200, 0, 255))
    image.paste((255, 0, 0, 255), (90, 0, 100, 20))
    box = (85 / 100, 0, 1, 0, 1, 1, 85 / 100, 1)
    out = textmask.paint(image, [textmask.marked(box, ["clone", "0.1", "0"])])
    assert out.getpixel((85, 10)) == (255, 0, 0, 255)              # from x 95
    assert out.getpixel((95, 10)) == (255, 0, 0, 255)              # its source (105) is off the picture: as it was


def test_a_short_clone_carries_the_ground_in_from_the_shapes_edge():
    """Lettering the band's whole width leaves no clean stretch as long beside it (Flores's): an
    offset of a few pixels fills the shape step by step from its end."""
    image = Image.new("RGBA", (100, 20))
    px = image.load()
    for x in range(100):
        for y in range(20):
            px[x, y] = (40, 80, 200, 255) if y // 2 % 2 else (255, 255, 255, 255)   # horizontal stripes
    for x in range(10, 95):
        for y in range(4, 16):
            px[x, y] = (0, 0, 0, 255)                                              # the letters
    box = (8 / 100, 2 / 20, 96 / 100, 2 / 20, 96 / 100, 18 / 20, 8 / 100, 18 / 20)
    out = textmask.paint(image, [textmask.marked(box, ["clone", "-0.03", "0"])])
    for x in range(8, 96):
        for y in range(2, 18):
            assert out.getpixel((x, y)) == ((40, 80, 200, 255) if y // 2 % 2 else (255, 255, 255, 255)), (x, y)


def test_a_keep_spares_a_line_the_paint_would_take():
    image = Image.new("RGBA", (120, 40), (240, 220, 160, 255))     # a scroll
    px = image.load()
    for x in range(120):
        px[x, 30] = (0, 0, 0, 255)                                 # its outline, which ...
    for x in range(50, 70):
        for y in range(15, 31):
            px[x, y] = (0, 0, 0, 255)                              # ... the letters run into
    box = (45 / 120, 12 / 40, 75 / 120, 12 / 40, 75 / 120, 33 / 40, 45 / 120, 33 / 40)
    plain = textmask.paint(image, [box])
    assert plain.getpixel((60, 30)) != (0, 0, 0, 255)              # the paint took the outline with the letters
    line = (0, 29.5 / 40, 1, 29.5 / 40, 1, 30.5 / 40, 0, 30.5 / 40)
    out = textmask.paint(image, [box, textmask.marked(line, ["keep"])])
    assert all(out.getpixel((x, 30)) == (0, 0, 0, 255) for x in range(40, 80))   # the outline kept
    assert out.getpixel((60, 20)) == plain.getpixel((60, 20))      # the letters still painted


def test_load_reads_clone_and_keep_rows_and_the_key_says_so(tmp_path):
    import pickle

    from src import maskband

    table = tmp_path / "masks.tsv"
    quad = "0.4000 0.0800 0.6000 0.0800 0.6000 0.2000 0.4000 0.2000"
    band = "band 0.1 0.5 0.05 0.9 0.5 0.05"
    row = {"sha": "aaa", "file": "f", "text": "", "score": "", "use": "yes", "#note": "by hand"}
    textmask.write_rows(table, [{**row, "quad": quad, "kind": "clone 0.2500 -0.1"},
                                {**row, "quad": band, "kind": "keep"},
                                {**row, "sha": "bbb", "quad": quad, "kind": "hand"}])
    masks = textmask.load(table)
    clone, keep = masks["aaa"]
    assert isinstance(clone, textmask.Clone) and clone.offset == (0.25, -0.1) and clone == masks["bbb"][0]
    assert isinstance(keep, textmask.Keep) and isinstance(keep, maskband.Band)
    key = textmask.fingerprint(masks["aaa"])
    assert "clone 0.2500 -0.1000" in key and " keep" in key
    assert textmask.fingerprint(masks["bbb"]).endswith("0.2000")    # a file with neither keeps its key
    again = pickle.loads(pickle.dumps(masks["aaa"]))               # crosses to a worker process
    assert again[0].offset == (0.25, -0.1) and isinstance(again[1], maskband.KeepBand)
    assert not textmask.paints({**row, "kind": "keep"}) and textmask.paints({**row, "kind": "clone 0.1 0"})


@pytest.mark.parametrize("kind", ["clone 0.1", "clone a 0", "clone 0 0", "clone 2 0", "keep now"])
def test_a_bad_clone_or_keep_row_is_refused(tmp_path, kind):
    table = tmp_path / "masks.tsv"
    textmask.write_rows(table, [{"sha": "aaa", "file": "f", "quad": "0.4 0.1 0.6 0.1 0.6 0.2 0.4 0.2", "text": "",
                                 "score": "", "kind": kind, "use": "yes", "#note": "by hand"}])
    with pytest.raises(textmask.MaskProblem):
        textmask.load(table)


def test_an_exact_box_on_a_shaded_ground_keeps_the_shading():
    image = Image.new("RGBA", (120, 40), (0, 0, 0, 255))
    px = image.load()
    for x in range(120):
        for y in range(40):
            px[x, y] = (60 + x // 2, 20, 20, 255)  # a ground shading from dark to light red
    for x in range(50, 70):
        for y in range(15, 25):
            px[x, y] = (255, 255, 255, 255)        # the letters
    out = textmask.paint(image, [textmask.Exact((40 / 120, 10 / 40, 80 / 120, 10 / 40, 80 / 120, 30 / 40,
                                                40 / 120, 30 / 40))])
    for x in (52, 60, 68):
        r = out.getpixel((x, 20))[0]
        assert abs(r - (60 + x // 2)) <= 2           # the shading carried across, not one flat colour
    assert out.getpixel((45, 12)) == image.getpixel((45, 12))     # the ground itself untouched


def test_a_tilted_box_keeps_the_padding_of_its_bounding_box():
    """Padding in a tilted box's own frame was measured and refused (see `quad_points`): the
    generous axis-aligned padding is what spares a ring's lines on a tilted box."""
    import math
    angle, quad = math.radians(45), []
    for t, n in ((-40, -6), (40, -6), (40, 6), (-40, 6)):
        quad += [(100 + t * math.cos(angle) - n * math.sin(angle)) / 200,
                 (100 + t * math.sin(angle) + n * math.cos(angle)) / 200]
    corners, grown, pad = textmask.quad_points(tuple(quad), 200, 200)
    assert pad == 10                                     # 0.15 of the bounding box's 65 px


# --- `arc` shapes: a ring's lettering band as one row (ruled 2026-09-29 by Jens Nordmark (@nordmarj)) --

ARC = "arc 0.5000 0.5000 0.3000 0.3000 0.4200 0.4200 300.00 420.00"


def test_an_arc_reads_writes_and_keys_as_itself(tmp_path):
    arc = textmask.parse_quad(ARC)
    assert isinstance(arc, textmask.Arc) and arc.text() == ARC and textmask.shape_text(arc) == ARC
    assert "arc 0.5000" in textmask.fingerprint([arc])
    # a quad reads as it always did: a plain tuple, keyed as before
    quad = textmask.parse_quad("0.1000 0.1000 0.9000 0.1000 0.9000 0.2000 0.1000 0.2000")
    assert type(quad) is tuple
    assert textmask.fingerprint([quad]) == f"mask-v{textmask.MASK_VERSION}:0.1000 0.1000 0.9000 0.1000 0.9000 0.2000 0.1000 0.2000"
    table = tmp_path / "masks.tsv"
    textmask.write_rows(table, [{"sha": "a", "file": "f", "quad": ARC, "text": "N", "score": "", "kind": "hand",
                                 "use": "yes", "#note": "by hand"}])
    assert textmask.load(table) == {"a": [arc]} and isinstance(textmask.load(table)["a"][0], textmask.Arc)


def test_a_malformed_arc_is_refused():
    import pytest
    for bad in ("arc 0.5 0.5 0.3 0.3 0.4 0.4 10", "arc 0.5 0.5 0.4 0.4 0.3 0.3 0 90", "arc 0.5 0.5 0.3 0.3 0.4 0.4 90 10",
                "arc 0.5 0.5 0.3 0.3 0.4 0.4 0 400", "arc 4.5 0.5 0.3 0.3 0.4 0.4 0 90"):
        with pytest.raises(textmask.MaskProblem):
            textmask.parse_quad(bad)


def test_an_arc_contains_its_band_and_not_its_disc():
    arc = textmask.parse_quad(ARC)                     # 300..420 clockwise from 12: over the top
    assert arc.contains(0.5, 0.14)                     # at 0 degrees, radius 0.36
    assert not arc.contains(0.5, 0.86)                 # at 180 degrees
    assert not arc.contains(0.5, 0.5) and not arc.contains(0.5, 0.25)   # the middle, and inside the band
    oval = textmask.parse_quad("arc 0.5000 0.5000 0.2000 0.3000 0.3000 0.4500 0.00 360.00")
    assert oval.contains(0.5, 0.13) and not oval.contains(0.15, 0.5)    # tall: 0.37 up is in, 0.35 across is out


def test_an_arc_clears_the_lettering_in_the_band_and_spares_the_ring_lines():
    """A red band between two black ring lines, white letters over the top; the arc is drawn to the
    band's edges, and the paint spares the lines, which leave it at its two ends."""
    image = Image.new("RGBA", (200, 200), (255, 255, 255, 255))
    px = image.load()
    for x in range(200):
        for y in range(200):
            r = ((x - 100) ** 2 + (y - 100) ** 2) ** 0.5
            if 60 <= r < 84:
                px[x, y] = (200, 20, 20, 255)
            elif 56 <= r < 60 or 84 <= r < 88:
                px[x, y] = (0, 0, 0, 255)
    for x in range(95, 106):
        for y in range(22, 36):
            px[x, y] = (255, 255, 255, 255)                       # a letter at the top
    arc = textmask.parse_quad("arc 0.5000 0.5000 0.3000 0.3000 0.4200 0.4200 330.00 390.00")
    out = textmask.paint(image, [arc])
    assert out.getpixel((100, 28)) == (200, 20, 20, 255)          # the letter is band now
    assert out.getpixel((100, 14)) == (0, 0, 0, 255)              # the outer line stands
    assert out.getpixel((100, 42)) == (0, 0, 0, 255)              # and the inner
    assert out.getpixel((100, 100)) == (255, 255, 255, 255)       # nothing in the disc


def test_an_exact_arc_keeps_a_shaded_band_shaded(tmp_path):
    """An arc of kind `exact` (Samsun's ring, red at the top and black at the foot): the letters go
    and the band's shading is continued from the band beyond the arc's ends, never from across its
    ring lines, where the white disc lies."""
    table = tmp_path / "masks.tsv"
    arc = "arc 0.5000 0.5000 0.3000 0.3000 0.4200 0.4200 70.00 110.00"
    textmask.write_rows(table, [{"sha": "a", "file": "f", "quad": arc, "text": "N", "score": "", "kind": "exact",
                                 "use": "yes", "#note": "by hand"}])
    shape = textmask.load(table)["a"][0]
    assert isinstance(shape, textmask.ExactArc) and isinstance(shape, textmask.Arc)
    assert textmask.fingerprint([shape]).endswith(" exact")
    image = Image.new("RGBA", (200, 200), (255, 255, 255, 255))
    px = image.load()
    for x in range(200):
        for y in range(200):
            r = ((x - 100) ** 2 + (y - 100) ** 2) ** 0.5
            if 60 <= r < 84:
                px[x, y] = (120 + y // 4, 20, 20, 255)            # shaded down the picture
    for x in range(164, 176):
        for y in range(94, 106):
            px[x, y] = (255, 255, 255, 255)                       # a letter at 3 o'clock
    out = textmask.paint(image, [shape])
    r, g, b, a = out.getpixel((170, 100))
    assert abs(r - (120 + 100 // 4)) <= 6 and g < 60             # the band's shade there, not white
    assert out.getpixel((100, 100)) == (255, 255, 255, 255)      # the disc untouched
