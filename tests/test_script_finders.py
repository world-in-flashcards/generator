"""Tesseract as a finder, the new PaddleOCR scripts, a card's script from its own native name, and the
Armenian ligature (ruled 2026-09-28 by Jens Nordmark (@nordmarj))."""

import sys
import types
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from src import maskcheck, textmask
from src.text import fold_letters
from src import datasets

KHMER_NAME = "កំពង់ធំ"                 # Kampong Thom, KHM.6_1
KHMER_LINE = "ខេត្តកំពង់ធំ"           # the ribbon: "province" and the name


# --- the engine column ---------------------------------------------------------------------------

def test_tesseract_models_are_finders_and_the_new_paddle_models_are_not():
    for script in ("khmer", "burmese", "geez", "armenian", "georgian", "bengali", "gujarati", "gurmukhi",
                   "odia", "malayalam", "sinhala", "hebrew", "tibetan", "lao", "thaana"):
        model = textmask.SCRIPT_MODELS[script]
        assert model.engine == textmask.TESSERACT and model.finder_only and textmask.finder_only(script)
    for script in ("thai", "arabic", "cyrillic", "devanagari", "greek", "korean", "tamil", "telugu", "kannada"):
        assert textmask.SCRIPT_MODELS[script].engine == textmask.RAPIDOCR
        assert not textmask.finder_only(script)
    # Kannada has no PP-OCRv5 model: RapidOCR publishes PaddleOCR's `ka` (Kannada) under v4.
    assert textmask.SCRIPT_MODELS["kannada"].url == textmask.MODEL_V4_URL + "ka_PP-OCRv4_rec_mobile.onnx"
    assert textmask.SCRIPT_MODELS["tamil"].url == textmask.MODEL_BASE_URL + "ta_PP-OCRv5_rec_mobile.onnx"
    assert textmask.reader_name("burmese") == "tesseract-mya"
    assert textmask.reader_name("khmer") == "tesseract-Khmer"
    assert textmask.reader_name("tamil") == "ta_PP-OCRv5_rec_mobile"
    assert textmask.model_path("khmer", Path("m")) == Path("m") / "tessdata" / "script" / "Khmer.traineddata"
    assert textmask.model_path("tamil", Path("m")) == Path("m") / "ta_PP-OCRv5_rec_mobile.onnx"
    # The script readable-set follows the engines: the Paddle scripts tell a name from a motto,
    # Tesseract's do not.
    for head in ("TAMIL", "TELUGU", "KANNADA"):
        assert head in maskcheck.READABLE
    for script, model in textmask.SCRIPT_MODELS.items():
        if model.finder_only:
            assert model.prefix not in maskcheck.READABLE, script


def test_a_tessdata_file_that_does_not_match_its_digest_is_refused(tmp_path):
    path = textmask.model_path("burmese", tmp_path)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"not a model")
    with pytest.raises(textmask.MaskProblem, match="SHA-256"):
        textmask.ensure_model("burmese", tmp_path)


def test_the_tesserocr_wheel_is_checked_against_its_pinned_digest(tmp_path):
    # A wheel already on disk is used only where its bytes are the pinned ones; a different
    # file under the pinned name is refused, never installed.
    name = "tesserocr-2.10.0-cp313-cp313-win_amd64.whl"
    (tmp_path / name).write_bytes(b"not the pinned wheel")
    with pytest.raises(textmask.MaskProblem, match="does not match"):
        textmask.tesserocr_wheel(tmp_path)
    # and the pinned digest is the wheel's own, where this machine has fetched it
    models = datasets.path(textmask.MODELS_DIR)
    if (models / name).exists():
        assert textmask.tesserocr_wheel(models) == models / name


def test_an_unpinned_tesserocr_is_refused(tmp_path, monkeypatch):
    fake = types.SimpleNamespace(__version__="2.9.1", tesseract_version=lambda: "tesseract 5.5.1\n leptonica",
                                 PSM=types.SimpleNamespace(SINGLE_LINE=7), PyTessBaseAPI=None)
    monkeypatch.setitem(sys.modules, "tesserocr", fake)
    with pytest.raises(textmask.MaskProblem, match="pinned 2.10.0"):
        textmask.TesseractReader(tmp_path, "mya")


def test_a_line_is_handed_to_tesseract_black_on_white_and_tall_enough():
    crop = np.full((20, 60, 3), (200, 30, 30), dtype=np.uint8)     # a red ribbon
    crop[6:14, 10:50] = (255, 255, 255)                            # white lettering on it
    line = textmask.tesseract_line(crop)
    assert line.mode == "L"
    assert line.height == textmask.TESSERACT_LINE_PX + 2 * textmask.TESSERACT_BORDER_PX
    pixels = np.asarray(line)
    assert (pixels == 255).mean() > 0.5                      # the ground is white
    assert (pixels == 0).any()                               # the lettering black


# --- finder only ---------------------------------------------------------------------------------

class _Engine:
    """RapidOCR stand-in: one box, which the default recogniser reads as noise."""

    def __init__(self, rec_model_path=None, **_):
        self.model = rec_model_path

    def __call__(self, image, use_det=False, use_cls=False, use_rec=True, **_):
        if use_det:
            return [[[10, 10], [190, 10], [190, 40], [10, 40]]], None
        return [["Ue", 0.27]], None


def _tesseract(text, score):
    class Reader:
        def __init__(self, tessdata, lang):
            self.lang = lang

        def read(self, crop):
            return text, score
    return Reader


def _detector(tmp_path, monkeypatch, text, score=0.9):
    monkeypatch.setitem(sys.modules, "rapidocr_onnxruntime", types.SimpleNamespace(RapidOCR=_Engine))
    monkeypatch.setattr(textmask, "ensure_model", lambda script, models_dir: textmask.model_path(script, models_dir))
    monkeypatch.setattr(textmask, "TesseractReader", _tesseract(text, score))
    return textmask.Detector(tmp_path)


def _khmer_card():
    return maskcheck.card_names(["Kampong Thom", KHMER_NAME], ["Kampong Thom", KHMER_NAME], ["Stueng Saen"],
                                ["Cambodia", "កម្ពុជា"])


def test_a_finder_reading_is_never_lettering():
    quad = [(10, 10), (90, 10), (90, 30), (10, 30)]
    # Good Khmer at a high score, and letters invented on a design (the 40-emblem control read
    # Georgian `წ წ` at 0.91 off Puerto Rico's arms): neither turns a box on.
    assert not textmask.is_text(quad, 200, 200, KHMER_LINE, 0.95, script="khmer")
    assert not textmask.is_text(quad, 200, 200, "წ წ", 0.91, script="georgian")
    assert textmask.is_text(quad, 200, 200, "தமிழ்நாடு", 0.90, script="tamil")      # Paddle reads as the others


def test_a_finder_reading_on_a_design_does_not_turn_a_box_on(tmp_path, monkeypatch):
    detector = _detector(tmp_path, monkeypatch, "ញយ", 0.74)     # KHM.13_1's lion, read as Khmer
    image = Image.new("RGBA", (200, 100), (0, 0, 255, 255))
    [box] = detector.boxes(image, cjk=False, scripts=("khmer",))
    assert (box.lettering, box.tried) == (False, ())              # boxes() does not ask a finder at all
    [named] = detector.named_boxes(image, _khmer_card(), cjk=False, scripts=("khmer",))
    assert (named.lettering, named.use) == (False, None)
    assert named.tried == ("tesseract-Khmer",)
    table = tmp_path / "masks.tsv"
    textmask.merge(table, {"aaa": ("data/commons/KHM.13_1-e1.png", [named])}, "2026-09-28")
    [row] = textmask.read_rows(table)
    assert row["use"] == "no"
    # A re-read never turns it on either.
    rows = [row]
    assert textmask.apply_rereads(rows, {0: [textmask.Reading("tesseract-Khmer", "ញយ", 0.74, False)]},
                                  "2026-09-28") == {}
    assert rows[0]["use"] == "no"


def test_a_finder_reading_that_is_the_name_is_painted(tmp_path, monkeypatch):
    detector = _detector(tmp_path, monkeypatch, KHMER_LINE, 0.76)
    image = Image.new("RGBA", (200, 100), (0, 0, 255, 255))
    [named] = detector.named_boxes(image, _khmer_card(), cjk=False, scripts=("khmer",))
    assert named.use is True and not named.lettering
    assert "read by tesseract-Khmer, a finder" in named.why
    table = tmp_path / "masks.tsv"
    textmask.merge(table, {"aaa": ("data/commons/KHM.6_1-e1.png", [named])}, "2026-09-28")
    [row] = textmask.read_rows(table)
    assert row["use"] == "yes" and "a finder whose reading counts only as the name" in row["#note"]


def test_a_finder_never_unpaints():
    card = _khmer_card()
    # Lettering the default model read, on a Khmer card: whatever Tesseract made of it, if it is not
    # the name the box stays painted - Khmer is not a script a reading can clear.
    assert maskcheck.classify(["Ue ue"], card, (), ["ញយ"])[0] == "unsure"
    assert maskcheck.classify(["Ue ue"], card, (), [KHMER_LINE])[0] == "name"
    # And a finder reading counts only by matching: close is not enough, nor another script.
    latin = maskcheck.card_names(["Kericho"], ["Kericho"], ["Kericho"], ["Kenya"])
    assert maskcheck.classify(["Kerxxho"], latin)[0] == "unsure"              # an ordinary reading, close
    assert maskcheck.classify(["PEACE AND UNITY"], latin, (), ["Kerxxho"])[0] == "other"
    assert maskcheck.classify(["PEACE AND UNITY"], latin, (), ["ញយញយ"])[0] == "other"


def test_a_finder_reading_that_matches_is_a_check_finding(tmp_path, monkeypatch):
    detector = _detector(tmp_path, monkeypatch, KHMER_LINE, 0.0)   # Tesseract's confidence is no gate
    reader = maskcheck.Reader(detector, variants=(maskcheck.PLAIN,))
    image = Image.new("RGBA", (200, 100), (0, 0, 255, 255))
    [line] = reader.lines(image, ("khmer",))
    forms = maskcheck.name_forms(["Kampong Thom", KHMER_NAME])
    found = [(r.reader, maskcheck.match(r.text, forms)) for r in line.readings if maskcheck.match(r.text, forms)]
    assert found and found[0][0] == "tesseract-Khmer" and found[0][1][1] == "spells"


# --- a card's script from its own native name ----------------------------------------------------

def test_a_card_adds_the_scripts_of_its_own_native_name():
    assert textmask.scripts_for("IND", "தமிழ்நாடு") == ("devanagari", "tamil")
    assert textmask.scripts_for("IND", "ગુજરાત") == ("devanagari", "gujarati")
    assert textmask.scripts_for("KHM", KHMER_NAME) == ("khmer",)
    assert textmask.scripts_for("ARM", "Երևան") == ("armenian",)
    assert textmask.scripts_for("LKA", "ශ්‍රී ලංකා / இலங்கை") == ("tamil", "sinhala")
    # Unchanged where the native name adds nothing: Malaysia's and Brunei's Jawi stays theirs,
    # a Latin or empty native name leaves the country's, and a Hindi state is Devanagari as before.
    assert textmask.scripts_for("MYS", "Kedah") == ("arabic",)
    assert textmask.scripts_for("BRN", "") == ("arabic",)
    assert textmask.scripts_for("IND", "उत्तर प्रदेश") == ("devanagari",)
    assert textmask.scripts_for("THA", "จังหวัดลำพูน") == ("thai",)
    assert textmask.scripts_for("FRA", "Bretagne") == ()
    assert textmask.scripts_for("CHN", "北京") == ()                # the default model reads CJK
    assert textmask.scripts_in("") == ()


def test_the_native_name_is_the_typed_one_else_the_reports():
    from src import cli

    class Entered:
        def for_code(self, code):
            return {"placeOri": "ગુજરાત"} if code == "IN-GJ" else {}

    names = {"IN-GJ": ["Gujarat"], "IN-TN": ["Tamil Nadu", "தமிழ்நாடு"]}
    assert cli._native_name("IN-GJ", names, Entered()) == "ગુજરાત"
    assert cli._native_name("IN-TN", names, Entered()) == "Tamil Nadu தமிழ்நாடு"
    assert cli._native_name("FRA", None, None) == ""


# --- the Armenian ligature -----------------------------------------------------------------------

def test_the_armenian_ligature_folds_as_its_two_letters():
    # `Երևան` has no capital `և`: in capitals it is `ԵՐԵՎԱՆ`, as Yerevan's arms and flag write it.
    assert fold_letters("Երևան") == fold_letters("ԵՐԵՎԱՆ") == "երեվան"
    assert fold_letters("Իջևան") == fold_letters("ԻՋԵՎԱՆ")
    assert maskcheck.match("ԵՐԵՎԱՆ", maskcheck.name_forms(["Երևան"])) == ("երեվան", "spells")


# --- the real thing, where the pinned wheel and model are on this machine ------------------------

def test_tesseract_reads_kampong_thoms_ribbon():
    pytest.importorskip("rapidocr_onnxruntime")
    pytest.importorskip("tesserocr")
    model = textmask.model_path("khmer", datasets.path() / textmask.MODELS_DIR)
    source = datasets.path("commons/KHM.6_1-e1.png")
    if not model.exists() or not source.exists():
        pytest.skip("needs data/ocr_models/tessdata/script/Khmer.traineddata and the staged emblem")
    with Image.open(source) as image:
        picture = image.convert("RGBA")
    reader = maskcheck.Reader(textmask.Detector(detection=maskcheck.SENSITIVE), variants=(maskcheck.PLAIN,))
    forms = maskcheck.name_forms(["Kampong Thom", KHMER_NAME])
    readings = [r for line in reader.lines(picture, ("khmer",)) for r in line.readings
                if r.reader == "tesseract-Khmer"]
    assert any(maskcheck.match(r.text, forms) for r in readings)


# --- Magway: the infobox's copy of the rejected wordmark is refused too ---------------------------

def test_both_files_of_magways_burmese_wordmark_are_rejected():
    """Ruled 2026-09-28 by Jens Nordmark (@nordmarj) under the 2026-09-26 script-only ruling: the
    staged `Flag of Magway Division.svg` went, and English Wikipedia's infobox offers the same
    wordmark as `Flag of Magway Region.svg`, which no fetch may stage into the emptied role."""
    from src import infobox

    rejected = infobox.rejected_files(datasets.resolve("assets/notes/rejected.tsv"), None)
    for name in ("Flag of Magway Division.svg", "Flag of Magway Region.svg"):
        assert ("MM-03", "flag", infobox.normalise(name)) in rejected
