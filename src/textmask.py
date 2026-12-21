"""Lettering on a flag or emblem that names the answer, found by a text detector and painted out.

`assets.redact_text` removes a `<text>` element from an SVG, which reaches 6 of 2,307 files. Most
lettering is drawn as outlines or sits in a raster - Kazakhstan's `AQMOLA`, Thailand's
`จังหวัดลำพูน`, Taiwan's `臺北` - and the only thing that finds all of it is looking at the picture.

```
uv run --with rapidocr-onnxruntime geo-deck --config config.toml --detect-text [ISO3 ...]
```

**Detection is separate from applying, and only detection needs the detector.** RapidOCR runs
on onnxruntime from wheels, so it installs without a system library - but it brings OpenCV, so it is
not a dependency of the build. `--detect-text` writes what it finds to `assets/notes/masks.tsv`; the
build reads that table and paints with PIL alone.

**One row per box, keyed on the source file's bytes.** A replaced file is a different picture and
its old boxes no longer apply; keying on the hash rather than the filename is what makes that
automatic. `use` is the one column a person writes - `no` keeps a wrong box from being painted - and
a rerun never touches a file already in the table.

**What counts as text is what the recogniser reads as letters**, and that rule was measured against
two others. Detection alone boxes every script tried - and also a hoopoe's wing, scallop shells and
a spiral. Keeping only long, thin boxes fails on Malta's arms: a row of three stars, a zigzag and
a crenellated tower are long and thin, and were painted out. What separates them is reading: those
boxes come back as `★★★`, a lone `O` or `n`, or nothing at all, while lettering reads as words -
`AQMOLA` at 1.00, `嘉義市` at 1.00, even Shymkent's cursive `Шымкент` as `Llluunenf` at 0.61. So a
box is painted when it reads as at least :data:`MIN_LETTERS` letters at :data:`READ_AT` or better,
or as one CJK character, which is a word.

**CJK readings count only where CJK is written** (:data:`CJK_COUNTRIES`). Counted everywhere, they
painted a Palauan bird, a Paraguayan sun, Vanuatu's cross and Gabon's crown, and every one had been read as
Chinese: `十`, `米`, `土`, `春春`. A recogniser trained on Chinese finds a character in any shape.

**Scripts the default recogniser cannot read get a recogniser of their own**, chosen by the card
(:func:`scripts_for`: its country's, :data:`COUNTRY_SCRIPTS`, and its own native name's), never by
guessing from the picture. The default model
reads Latin and Chinese, and Cyrillic as look-alike Latin (`БЕРАНЕ` as `BEPAHE`); Thai, Arabic and
Devanagari came back empty. PaddleOCR's PP-OCRv5 recognisers for Thai, Arabic, Cyrillic,
Devanagari, Greek and Korean (:data:`SCRIPT_MODELS`) run on the same onnxruntime, and a box the
default model does not read as lettering is read again by its country's. Such a reading counts only
its **own script's** letters: the Chinese model found a character in a Palauan bird, and a Thai
model finds `ห` at 0.99 in a curl, so a lone letter stays a shape and Latin stays the default model's.

```
uv run --with rapidocr-onnxruntime geo-deck --config config.toml --prepare-assets --reread-text [ISO3 ...]
```

reads the boxes already in the table again - detection is not repeated, the quads are recorded.
It never deletes a row and never touches a ruling by hand; each reading is appended to `#note`, and
a box it turns on keeps its old `text` and `score` there. **Measured 2026-09-14** over the 959
Commons files: 482 unpainted boxes on 225 files read again, 66 read as lettering - Arabic 26,
Devanagari 21, Thai 14, Cyrillic 5, Greek and Korean none - and not one of the 66 was a shape.
Six were turned off by hand: each had hidden a word that is not the
answer (`حكومت`, governorate, India's motto on a seal's ring) and left a patch or a cut ring.

**Scripts PaddleOCR has no model for are read by Tesseract, as a finder** (ruled 2026-09-28 by Jens
Nordmark (@nordmarj)): Khmer, Burmese, Ge'ez, Armenian, Georgian and the Indian scripts. Its reading
counts only where it is the card's name - it misses as often as it reads, and invents letters in
designs at confident scores - so it never makes a box lettering and never unpaints one; see
:data:`SCRIPT_MODELS` for the measurements and :data:`TESSEROCR_WHEEL` for the pinned wheel.

**What still keeps its lettering**: Tifinagh (Morocco's Tamazight line) and Meitei, which nothing
reads, and lettering read just under :data:`READ_AT` (`ПОЛЕ` 0.56, `өлгий` 0.55, `พัทวัสิโซสย` 0.53), which was not lowered because
Thailand's dotted border reads as Thai at 0.57. Thai tone marks and vowels above and below the line
sit outside the detected box and are left as specks once the word goes.

**Only the name is painted** (ruled 2026-09-26 by Jens Nordmark (@nordmarj)): a motto or any
other lettering that does not name the answer stays. `--detect-text` reads each lettering box every way
(:meth:`Detector.named_boxes`) and paints it only where `maskcheck.classify` finds the card's name
there, or possibly the name. Other lettering is recorded with `use` = `no` and a note saying why,
and a line holding the name among other words is narrowed to the name's span in a row of its own.

**The paint is the ground the lettering is written on** (:func:`ground_colour`), never simply the
median of the opaque pixels on the box's *bounding box's* border. That is the same thing only
where the ground reaches round the box, and a ribbon is exactly where it does not: measured on
2026-09-17 over thirteen name-covering boxes, **the border's median chose a colour from outside
the ribbon every time** - Kericho's red scroll filled with the flag's green, Arroyo's white scroll
with black, Satun's yellow banner with dark green, Saint Saviour's white scroll with slate blue.

So the ground is read from the picture itself, as **the colour that carries on past the box** -
the lettering does not - weighed **both under the box and at the two ends of the line of text**.
And the fill covers the padded quad **less whatever crosses it** (:func:`paint_area`), so a rope,
a mural crown, an emblem's outer circle or the ribbon's own edging is left where it is, unless
sparing it would leave lettering standing, in which case the box is painted whole. On a flat
band none of this is visible; on a ribbon it is the difference between a ribbon and a slab. The
contact sheets in `reports/mask_sheets/` are what a person looks at.
"""

from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass
from pathlib import Path

from .maskcheck import NOT_THE_NAME, says_not_the_name
from . import safewrite
from . import judgements as _judgements
from . import datasets

MASKS_FILE = "masks.tsv"          # beside regions.tsv
# What a new row's `#note` cites for the rule that decided its `use`: masks cover the name and nothing else.
NAME_RULING = "ruled 2026-09-26 by Jens Nordmark (@nordmarj)"
COLUMNS = ["sha", "file", "quad", "text", "score", "kind", "use", "#note"]
MASK_VERSION = 2   # 2: the fill is the ground under the box, and stops where the ground does
READ_AT = 0.60         # recogniser confidence for a box to count as lettering
MIN_LETTERS = 2        # letters read in it; one CJK character is enough
# Where a CJK reading is lettering rather than a shape the recogniser mistook for a character.
# The rows: assets/notes/card_rulings.tsv, rows `cjk-lettering`.
CJK_COUNTRIES = _judgements.loaded()['textmask.CJK_COUNTRIES']

# Per-script recognisers, on two engines (:class:`ScriptModel`'s `engine`).
#
# RapidOCR: PaddleOCR's recognition models as RapidOCR converts them to ONNX, character dictionary
# embedded in the model's metadata. Downloaded on first use into `data/ocr_models/` and checked
# against the SHA-256 RapidOCR v3.9.2 publishes in its `default_models.yaml`
# (https://github.com/RapidAI/RapidOCR, python/rapidocr/default_models.yaml).
#
# Tesseract: `tessdata_best` LSTM models at a pinned commit, into `data/ocr_models/tessdata/`, read
# through tesserocr's pinned Windows wheel (:data:`TESSEROCR_WHEEL`). **A Tesseract reading is a
# finder only** (ruled 2026-09-28 by Jens Nordmark (@nordmarj)): it counts where `maskcheck.match`
# finds the card's name in it - a finding in `--check-masks`, paint in `--detect-text` - and
# nowhere else. It never makes a box lettering (:func:`is_text`), never turns a box on in a
# re-read, and its scripts stay out of `maskcheck.READABLE`, so lettering it cannot match is still
# `unsure` and painted. Measured 2026-09-28 on 40 Latin-script regions' emblems, it invented
# two or more letters of its script at 0.60 or better on 8 to 27 of them depending on the model,
# and its confidence cannot tell those from real readings: names it read correctly scored anywhere
# from 0.00 to 0.95.
MODEL_RELEASE = "RapidOCR v3.9.2"
MODEL_BASE_URL = "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.9.2/onnx/PP-OCRv5/rec/"
MODEL_V4_URL = "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.9.2/onnx/PP-OCRv4/rec/"
MODELS_DIR = "ocr_models"         # beside the boundary data, under data/
RAPIDOCR, TESSERACT = "rapidocr", "tesseract"
TESSDATA_COMMIT = "e12c65a915945e4c28e237a9b52bc4a8f39a0cec"    # tessdata_best main, 2024-03-09
TESSDATA_URL = f"https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/{TESSDATA_COMMIT}/"
TESSDATA_DIR = "tessdata"         # under data/ocr_models/
# tesserocr 2.10.0 with Tesseract 5.5.2 bundled, for CPython 3.13 on 64-bit Windows: a wheel with
# no installer, published by the build tesserocr's own README sends Windows users to. PyPI has no
# Windows wheel. `uv run --with <url>#sha256=...` does not check the fragment (measured
# 2026-09-28: a wrong digest installed), so the wheel is fetched and checked here
# (`python -m src.textmask --fetch-tesserocr`) and handed to uv as a local file.
TESSEROCR_WHEEL = ("https://github.com/simonflueckiger/tesserocr-windows_build/releases/download/"
                   "tesserocr-v2.10.0-tesseract-5.5.2/tesserocr-2.10.0-cp313-cp313-win_amd64.whl")
TESSEROCR_SHA256 = "a7f1a56f2c70095d108304e2e76fd6aebd06a42712cb87b8976d52d1e7faf6d8"
TESSEROCR_VERSION, TESSERACT_VERSION = "2.10.0", "5.5.2"
# A Tesseract line is enlarged to this height and thresholded (Otsu) to black on white before it
# is read: over the 50 legible pictures that raised Khmer from 9 to 11 of 18 names, Burmese from 3
# to 4 of 8 and Bengali from 0 to 1 of 1, and cost Odia its one (1 of 1 to 0 of 1).
TESSERACT_LINE_PX = 96
TESSERACT_BORDER_PX = 12


@dataclass(frozen=True)
class ScriptModel:
    file: str        # the file under data/ocr_models/ (Tesseract: under tessdata/, as its language name)
    sha256: str
    prefix: str      # the Unicode character-name prefix of the script's letters
    engine: str = RAPIDOCR
    base_url: str = MODEL_BASE_URL

    @property
    def url(self) -> str:
        return self.base_url + self.file

    @property
    def finder_only(self) -> bool:
        return self.engine == TESSERACT


def _tess(lang: str, sha256: str, prefix: str) -> ScriptModel:
    return ScriptModel(f"{lang}.traineddata", sha256, prefix, TESSERACT, TESSDATA_URL)


# script -> its model. Measured recall is on 2026-09-28's 57 pictures whose native name is legible
# (the unmasked renders, read three ways by `maskcheck.Reader`); a script with no legible name in
# the deck says so.
SCRIPT_MODELS = {
    "thai": ScriptModel("th_PP-OCRv5_rec_mobile.onnx",
                        "de541dd83161c241ff426f7ecfd602a0ba77d686cf3ab9a6c255ea82fd08006e", "THAI"),
    "arabic": ScriptModel("arabic_PP-OCRv5_rec_mobile.onnx",
                          "c1192e632d0baa9146ae5b756a0e635e3dc63c1733737ebfd1629e87144e9295", "ARABIC"),
    "cyrillic": ScriptModel("cyrillic_PP-OCRv5_rec_mobile.onnx",
                            "90f761b4bfcce0c8c561c0cb5c887b0971d3ec01c32164bdf7374a35b0982711", "CYRILLIC"),
    "devanagari": ScriptModel("devanagari_PP-OCRv5_rec_mobile.onnx",
                              "d6f0a906580e3fa6b324a318718f1f31f268b6ea8ef985f91c2012a37f52c91e", "DEVANAGARI"),
    "greek": ScriptModel("el_PP-OCRv5_rec_mobile.onnx",
                         "b4368bccd557123c702b7549fee6cd1e94b581337d1c9b65310f109131542b7f", "GREEK"),
    "korean": ScriptModel("korean_PP-OCRv5_rec_mobile.onnx",
                          "cd6e2ea50f6943ca7271eb8c56a877a5a90720b7047fe9c41a2e541a25773c9b", "HANGUL"),
    # Tamil 1 of 2 (Puducherry at 0.99; Tamil Nadu's spaced ring read `தமம்`), Telugu 0 of 1 but
    # close (`ఆం(ధ(పదేశ్`, 0.77 of the name, so `unsure`), Kannada no legible name. None of the
    # three invented a letter on the 40 Latin-script emblems, so they read as the others do.
    "tamil": ScriptModel("ta_PP-OCRv5_rec_mobile.onnx",
                         "a42448808b7dea87597336f12438935f40353f1949e8360acd9e06b4da21bfe1", "TAMIL"),
    "telugu": ScriptModel("te_PP-OCRv5_rec_mobile.onnx",
                          "a3690451b50028a09a3316a1274f7c05728151ea3f8fd392696397a7fefcbd92", "TELUGU"),
    # PaddleOCR's `ka` is Kannada; RapidOCR publishes no PP-OCRv5 model for it.
    "kannada": ScriptModel("ka_PP-OCRv4_rec_mobile.onnx",
                           "9c1e186ea1d13cf6c853e57b42d382c3961fdd6acc2409e0d0dc44defc9f152b", "KANNADA",
                           base_url=MODEL_V4_URL),
    # Tesseract, finder only. Khmer 11 of 18; Burmese 4 of 8; Ge'ez 2 of 7 (three more close);
    # Armenian 3 of 6 once `text.fold_letters` folds `և`; Bengali, Gujarati 1 of 1; Odia 0 of 1
    # at this preprocessing (1 of 1 at 48 px); Gurmukhi, Hebrew, Lao, Georgian, Tibetan 0 of 1
    # each; Malayalam, Sinhala, Thaana no legible name. `script/Khmer` and `script/Ethiopic` are
    # the script-wide models, read as well as `khm` and `amh` and cover every language written so.
    "khmer": _tess("script/Khmer", "a33d31337dc43523673053eab9d60806aedb6601409601ec2273969367494739", "KHMER"),
    "burmese": _tess("mya", "629dc3ab7adf4321f329d99f8c737d920308df7519734e36277b773c24df0699", "MYANMAR"),
    "geez": _tess("script/Ethiopic", "a49a13365360d58b1ef9097f0d6dd1d0928faeffe13218289dc83f77002d1ae6",
                  "ETHIOPIC"),
    "armenian": _tess("hye", "ca46afdca95b5436e9510fd2fc59aff45c306132433a4267eed2bd422cdd29f4", "ARMENIAN"),
    "georgian": _tess("kat", "557f48b753fdbbee2c77d83bae2542af249f915be6cf80883892a579ea2a81db", "GEORGIAN"),
    "bengali": _tess("ben", "1cd0129288d1f74f6661c35e638e487bd146a66bb732ecd9e011e48dcb0df623", "BENGALI"),
    "gujarati": _tess("guj", "8cbb1d139b63434b9e1154a3b51930a74ec1c9a6251b95d86d74d7f1cd706ed6", "GUJARATI"),
    "gurmukhi": _tess("pan", "6971b1f5c4094da3d73cd13bc79429de912a31919330324556a26e3b4802b905", "GURMUKHI"),
    "odia": _tess("ori", "90dfe91cea0b25cf96b2bb283905ba1452534776df3f00d47530939d56339534", "ORIYA"),
    "malayalam": _tess("mal", "b4a8b1b2fd8c5754aa0f543568626aad514d94a6c1e138ef0bf1a329aa189ef0", "MALAYALAM"),
    "sinhala": _tess("sin", "1d95b36e935c8c12cc890684fad15bd3ad8d904c3a6ffa2fccb81658eabd8454", "SINHALA"),
    "hebrew": _tess("heb", "dbaa827aea6bc21215638447f17783a1004987c2d0bf5573d111fee397abdae5", "HEBREW"),
    "tibetan": _tess("bod", "7b086e5d13fe9f04b873cfd0f71586717307cbbbe5eefb72a1d7a75d7fcf9da4", "TIBETAN"),
    "lao": _tess("lao", "12680f24af571909d69f0dd0151ecdf657a98f000c0ca011c11f8f9dc2bf69b7", "LAO"),
    "thaana": _tess("div", "7f923088b173b278ed9d27609fccc9b6571ef7dae11898825d934ed6a2998133", "THAANA"),
}
# The scripts a country's lettering is written in besides Latin, which the default recogniser reads.
# Keyed on the alpha-3 (`notedata.country_of`), never guessed from the picture. One entry per
# country, not per region - and a region adds the scripts of its own native name to it
# (:func:`scripts_for`, ruled 2026-09-28 by Jens Nordmark (@nordmarj)), which is how Tamil Nadu is
# read in Tamil and Gujarat in Gujarati without a per-state table a person would have to keep.
# A country whose names are written in Latin *and* another script carries that script too, and a
# country with two besides Latin lists both, in the order they are tried: Malaysia's and Brunei's
# state arms name the state in Jawi, the Arabic script, beside the Latin (ruled 2026-09-26 by Jens
# Nordmark (@nordmarj)).
# The rows: assets/notes/card_rulings.tsv, rows `mask-scripts`.
COUNTRY_SCRIPTS = _judgements.loaded()['textmask.COUNTRY_SCRIPTS']
MAX_AREA_SHARE = 0.20  # no box of lettering covers a fifth of the picture
PAD_SHARE = 0.15       # padding round a box, as a share of its short side
MIN_PAD_PX = 3
# The fill: the commonest colour *inside* the detected quad. Channels are quantised to
# GROUND_BUCKET levels before they are counted, so a scanned or dithered ground is one colour
# rather than a hundred near-misses, and the colour written is the median of the winning
# bucket's own pixels - an exact colour off the picture, not a bucket centre.
GROUND_BUCKET = 16
GROUND_ALPHA_AT = 128  # a pixel counts as opaque at or above this
GROUND_NEAR = 48       # how far off the fill colour a pixel may be and still be that ground
GROUND_CANDIDATES = 5  # colours of the box weighed up as its ground
GROUND_LEAST = 0.05    # a share of the box below which a colour is not a candidate at all
GROUND_MARGIN = 0.5    # how close to the best score a commoner candidate must come to take it
SEVER_PX = 2           # a join this wide between lettering and the design around it comes apart
LETTERING_LEFT = 0.01  # left unpainted in the middle of a box, this much of it is lettering
WINDOW_PAD_PX = 8      # the border round the grown quad that the "leaves the box" test reads


class MaskProblem(ValueError):
    pass


# A row of `kind` = `exact` is a quad painted **exactly as drawn** (2026-09-29): nothing outside
# it, however close, and inside it only what is not the ground, filled from the ground estimated
# round it (:func:`_paint_exact`). The ordinary paint grows every box by :data:`PAD_SHARE` of its
# short side and fills with one flat colour, and on two kinds of picture that is the damage and no
# box can avoid it: a design element a few pixels from the lettering,
# whole inside the grown box and so painted with the ground (the hairline horizon under Samsun's
# wordmark, the rule under Uşak's), and a shaded or textured ground a flat fill shows up on as a
# slab (Nevşehir's gradient panel, Ordu's shaded disc, the water under Shkodër's bridge).
EXACT_KIND = "exact"
EXACT_EDGE_PX = 2      # painted round what is not the ground: the lettering's anti-aliased edge
EXACT_INK_LEAST = 20   # pixels of loose lettering an ink colour is read from
EXACT_INK_NEAR = 60    # how near the ink a pixel is to be ink
EXACT_INK_SHARE = 0.25  # the ink overrides the design only where at most this much of the design is ink-coloured
EXACT_SEVER_PX = 3     # a join this wide between lettering and a border comes apart (letters drawn with outlines)


class Exact(tuple):
    """A quad painted exactly as drawn: see :data:`EXACT_KIND`. Compares, sorts and indexes as the
    plain quad; :func:`fingerprint` and :func:`paint` tell it apart."""


# Two kinds for the pictures neither the flat fill nor `exact` can mask without damage (ruled
# 2026-11-15 by Jens Nordmark (@nordmarj)): a row's
# shape - a quad, an arc or a band - is painted or spared exactly as drawn, nothing grown.
#
# `clone DX DY` fills the shape with the picture DX of its width and DY of its height away, as a
# clone stamp does: the ground beside the lettering carried over it whole, so stripes and hatching
# run on through the paint where `exact`'s smooth fill leaves a blur or a slab (Flores's stripes,
# Maine's hatching). The offset is chosen by a person, along the stripes, to a stretch of ground
# with no lettering in it. Clones are painted after every other shape, in row order, each from the
# picture as painted so far.
#
# `keep` restores the shape to the picture as it was, after everything else is painted: a thin
# line of the design the letters touch, which no paint can tell from them (New Zealand's scroll
# outline, the cog round Amazonas's map). It paints nothing, so it never counts as covering a name.
CLONE_KIND = "clone"
KEEP_KIND = "keep"
CLONE_MOST = 1.0       # an offset is at most the picture's whole width or height


class Clone:
    """A shape filled from :attr:`offset` away: see :data:`CLONE_KIND`. Mixed into the shape's own
    class by :func:`marked`, so it compares, sorts and draws as the plain shape."""
    offset: tuple[float, float] = (0.0, 0.0)


class Keep:
    """A shape restored unpainted: see :data:`KEEP_KIND`. Mixed in by :func:`marked`."""


class CloneQuad(Clone, tuple):
    pass


class KeepQuad(Keep, tuple):
    pass


def marked(shape, kind):
    """``shape`` as a :class:`Clone` or :class:`Keep`, from a row's `kind` split into words
    (``["clone", "0.12", "0"]``, ``["keep"]``). The classes are named, not made on the fly, so a
    shape crosses to a worker process."""
    clone = kind[0] == CLONE_KIND
    if _is_band(shape):
        from .maskband import CloneBand, KeepBand

        cls = CloneBand if clone else KeepBand
    elif isinstance(shape, Arc):
        cls = CloneArc if clone else KeepArc
    else:
        cls = CloneQuad if clone else KeepQuad
    out = cls(shape)
    if clone:
        if len(kind) != 3:
            raise MaskProblem(f"a clone is `clone DX DY`, got {' '.join(kind)!r}")
        try:
            dx, dy = float(kind[1]), float(kind[2])
        except ValueError as exc:
            raise MaskProblem(f"not a number in {' '.join(kind)!r}") from exc
        if not (abs(dx) <= CLONE_MOST and abs(dy) <= CLONE_MOST) or not (dx or dy):
            raise MaskProblem(f"a clone's offset is a fraction of the picture, not nothing, got {' '.join(kind)!r}")
        out.offset = (dx, dy)
    elif len(kind) != 1:
        raise MaskProblem(f"a keep is the word `keep` alone, got {' '.join(kind)!r}")
    return out


def paints(row) -> bool:
    """Whether a `masks.tsv` row paints: `use` = yes and not a `keep`."""
    return (row.get("use", "").strip().lower() == "yes"
            and (row.get("kind", "").split() or [""])[0] != KEEP_KIND)


def shape_mask(shape, size):
    """The pixels inside a quad, an arc or a band, exactly as drawn."""
    if _is_band(shape):
        from .maskband import band_parts

        return band_parts(shape, size)[0]
    width, height = size
    return _polygon_mask(size, quad_pixels(shape, width, height))[1]


@dataclass(frozen=True)
class Box:
    quad: tuple[float, ...]   # x0 y0 x1 y1 x2 y2 x3 y3, as fractions of width and height
    text: str = ""
    score: float = 0.0
    lettering: bool = False   # what the rule decided; becomes the row's `use`
    reader: str = ""          # a script recogniser whose reading this is; empty for the default one
    tried: tuple[str, ...] = ()   # the script recognisers that read the box, in order
    # Under the only-the-name ruling of 2026-09-26 (:meth:`Detector.named_boxes`): whether the box is
    # painted - lettering *and* the card's name - and why, in words for the row's `#note`; None where
    # no names were given, and `lettering` alone decides.
    use: bool | None = None
    why: str = ""
    # A line holding the name and other words, cut to the name's span: the quad to paint instead.
    narrowed: tuple[float, ...] = ()


def source_sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]


def load(path: Path | None) -> dict[str, list[tuple[float, ...]]]:
    """sha -> the quads to paint (rows with `use` = yes). An absent file is no masks."""
    if path is None or not Path(path).exists():
        return {}
    masks: dict[str, list[tuple[float, ...]]] = {}
    problems = []
    for number, row in enumerate(read_rows(path), start=2):
        use = row.get("use", "").strip().lower()
        if not row.get("quad", "").strip():
            continue            # a file looked at and found to carry no text
        if use not in ("yes", "no"):
            problems.append(f"line {number}: use must be yes or no, not {use!r}")
            continue
        try:
            quad = parse_quad(row["quad"])
        except MaskProblem as exc:
            problems.append(f"line {number}: {exc}")
            continue
        if use == "yes":
            kind = row.get("kind", "").split()
            if kind and kind[0] in (CLONE_KIND, KEEP_KIND):
                try:
                    quad = marked(quad, kind)
                except MaskProblem as exc:
                    problems.append(f"line {number}: {exc}")
                    continue
            elif row.get("kind", "").strip() == EXACT_KIND:
                if isinstance(quad, Arc):
                    quad = ExactArc(quad)
                elif _is_band(quad):
                    from .maskband import ExactBand

                    quad = ExactBand(quad)
                else:
                    quad = Exact(quad)
            masks.setdefault(row["sha"].strip(), []).append(quad)
    if problems:
        raise MaskProblem(f"{path}: " + "; ".join(problems))
    return masks


def scanned_shas(path: Path | None) -> set[str]:
    """Every source hash the table holds a row for - painted, unpainted, or `none` (looked at and
    found to carry no text). A drawn file whose hash is not here was never given to the detector."""
    if path is None or not Path(path).exists():
        return set()
    return {row["sha"].strip() for row in read_rows(path)}


UNSCANNED_NAMED = 10   # how many never-scanned files the --prepare-assets line names


def unscanned_line(files: list[str], limit: int = UNSCANNED_NAMED) -> str | None:
    """The one line `--prepare-assets` prints about drawn files `masks.tsv` has no row for, or None.

    A file staged or promoted into a role after the last `--detect-text` is drawn unscanned and
    unmasked, and nothing else says so (Samoa's flag and Bermuda's two city flags were drawn so)."""
    if not files:
        return None
    named = ", ".join(sorted(files)[:limit]) + (" ..." if len(files) > limit else "")
    return (f"  {len(files)} drawn file(s) have no masks.tsv row - never scanned by --detect-text: {named}; "
            "run --prepare-assets <ISO3...> --detect-text")


def table_path(notes_file: Path | None) -> Path | None:
    return Path(notes_file).parent / MASKS_FILE if notes_file else None


def for_source(masks: dict, path: Path) -> tuple:
    """The quads for one source file; hashes it only when there is a table to look in."""
    if not masks:
        return ()
    return tuple(masks.get(source_sha(path), ()))


def read_rows(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def parse_quad(value: str) -> tuple[float, ...]:
    """A row's `quad`: eight numbers, four `x y` corners as fractions of width and height - or an
    :class:`Arc`, written `arc cx cy rxi ryi rxo ryo a0 a1`, or a curved band
    (`maskband.Band`), written `band x0 y0 h0 x1 y1 h1 ...`."""
    parts = value.split()
    if parts and parts[0] == ARC_WORD:
        return Arc.parse(parts[1:], value)
    if parts and parts[0] == BAND_WORD:
        from .maskband import Band, BandProblem

        try:
            return Band.parse(parts, value)
        except BandProblem as exc:
            raise MaskProblem(str(exc)) from exc
    if len(parts) != 8:
        raise MaskProblem(f"a quad is eight numbers, got {value!r}")
    try:
        numbers = tuple(float(p) for p in parts)
    except ValueError as exc:
        raise MaskProblem(f"not a number in {value!r}") from exc
    if not all(-0.01 <= n <= 1.01 for n in numbers):
        raise MaskProblem(f"a quad is fractions of the picture, got {value!r}")
    return numbers


ARC_WORD = "arc"
BAND_WORD = "band"     # a curved band (`maskband.Band`): `band x0 y0 h0 x1 y1 h1 ...`
ARC_STEP_DEG = 2.0     # an arc is drawn as a polygon with a point at least every this many degrees


class Arc(tuple):
    """A mask in the shape of a stretch of ring: an annular sector, painted by the same rule as a
    quad. For the ruling of 2026-09-29 by Jens Nordmark (@nordmarj): where
    letter-by-letter paint damages a ring, the ring's lettering band is painted whole - and the
    shape to paint it with is the band itself, not a chain of quads.

    Written in a row's `quad` column as `arc cx cy rxi ryi rxo ryo a0 a1`:

    - ``cx cy``: the centre, as fractions of the picture's width and height, like a quad's corners -
      outside the picture where the ring is a gently curved ribbon (Retalhuleu's, centred below);
    - ``rxi ryi``: the inner edge's radii - across as a fraction of the width, up and down as a
      fraction of the height - so a circle on a picture that is not square has ``rxi != ryi``, an
      ellipse (a ring drawn oval, Denizli's) is the same four numbers, and reading one needs no
      picture size;
    - ``rxo ryo``: the outer edge's radii, the same way;
    - ``a0 a1``: where the stretch starts and ends, in degrees **clockwise from 12 o'clock**, as the
      angle ``t`` of the point ``(cx + rx sin t, cy - ry cos t)`` - on a circle the plain angle;
      ``a0 < a1``, ``a1`` may pass 360 to run over the top, and they are at most 360 apart.

    Compares, sorts and indexes as its eight numbers; :func:`fingerprint` writes the word too."""

    @classmethod
    def parse(cls, parts, value: str = "") -> "Arc":
        if len(parts) != 8:
            raise MaskProblem(f"an arc is `arc` and eight numbers, got {value!r}")
        try:
            cx, cy, rxi, ryi, rxo, ryo, a0, a1 = (float(p) for p in parts)
        except ValueError as exc:
            raise MaskProblem(f"not a number in {value!r}") from exc
        if not (-3 <= cx <= 4 and -3 <= cy <= 4):
            raise MaskProblem(f"an arc's centre is fractions of the picture, got {value!r}")
        if not (0 <= rxi < rxo <= 5 and 0 <= ryi < ryo <= 5):
            raise MaskProblem(f"an arc's inner radii must be under its outer ones, got {value!r}")
        if not (a0 < a1 <= a0 + 360):
            raise MaskProblem(f"an arc runs from a0 to a1, clockwise, at most 360 degrees, got {value!r}")
        return cls((cx, cy, rxi, ryi, rxo, ryo, a0, a1))

    def text(self) -> str:
        return ARC_WORD + " " + " ".join(f"{n:.4f}" if i < 6 else f"{n:.2f}" for i, n in enumerate(self))

    def polygon(self, width: float = 1.0, height: float = 1.0, grow: float = 0.0, extend: float = 0.0,
                a0: float | None = None, a1: float | None = None) -> list[tuple[float, float]]:
        """The sector as polygon points in pixels of a ``width`` x ``height`` picture (fractions when
        both are 1): out along the outer edge, back along the inner. ``grow`` pixels are added to the
        outer radii and taken from the inner; ``extend`` degrees are added at each end; ``a0`` and
        ``a1`` draw another stretch of the same ring."""
        import math

        cx, cy, rxi, ryi, rxo, ryo, b0, b1 = self
        start = (b0 if a0 is None else a0) - extend
        end = (b1 if a1 is None else a1) + extend
        if end - start > 360:
            start, end = (start + end) / 2 - 180, (start + end) / 2 + 180
        steps = max(1, math.ceil((end - start) / ARC_STEP_DEG))
        angles = [start + (end - start) * k / steps for k in range(steps + 1)]

        def point(rx, ry, t):
            t = math.radians(t)
            return (cx * width + rx * math.sin(t), cy * height - ry * math.cos(t))

        outer = [point(rxo * width + grow, ryo * height + grow, t) for t in angles]
        inner = [point(max(0.0, rxi * width - grow), max(0.0, ryi * height - grow), t) for t in reversed(angles)]
        return outer + inner

    def pad(self, width: int, height: int) -> int:
        """The padding a quad as thick would get: :data:`PAD_SHARE` of the band's width, at least
        :data:`MIN_PAD_PX`."""
        thick = min((self[4] - self[2]) * width, (self[5] - self[3]) * height)
        return max(MIN_PAD_PX, round(PAD_SHARE * thick))

    def degrees(self, pixels: float, width: int, height: int) -> float:
        """``pixels`` along the band's middle, in degrees."""
        import math

        middle = ((self[2] + self[4]) / 2 * width + (self[3] + self[5]) / 2 * height) / 2
        return math.degrees(pixels / max(middle, 1.0))

    def contains(self, x: float, y: float) -> bool:
        """Whether the point ``(x, y)`` (fractions) lies in the sector."""
        import math

        cx, cy, rxi, ryi, rxo, ryo, a0, a1 = self
        dx, dy = x - cx, cy - y
        if (dx / rxo) ** 2 + (dy / ryo) ** 2 > 1:
            return False
        if rxi > 0 and ryi > 0 and (dx / rxi) ** 2 + (dy / ryi) ** 2 < 1:
            return False
        t = math.degrees(math.atan2(dx / rxo, dy / ryo)) % 360
        return any(a0 <= t + turn <= a1 for turn in (-360, 0, 360, 720))

    def bounds(self) -> tuple[float, float, float, float]:
        points = self.polygon()
        xs, ys = [x for x, _ in points], [y for _, y in points]
        return min(xs), min(ys), max(xs), max(ys)


class ExactArc(Arc, Exact):
    """An arc painted exactly as drawn (:data:`EXACT_KIND`): for a ring whose band is shaded, where
    the ordinary flat fill would wipe the shading out along the whole band (Samsun's ring, red at
    the top and black at the foot)."""


class CloneArc(Clone, Arc):
    pass


class KeepArc(Keep, Arc):
    pass


def _is_band(quad) -> bool:
    from .maskband import Band

    return isinstance(quad, Band)


def shape_text(quad) -> str:
    """A shape as the `quad` column writes it."""
    if isinstance(quad, Arc) or _is_band(quad):
        return quad.text()
    return " ".join(f"{v:.4f}" for v in quad)


def fingerprint(quads) -> str:
    """The masks' part of an asset's cache key; empty when there are none, so unmasked keys stay put.
    An :class:`Exact`, an :class:`Arc`, a band, a :class:`Clone` and a :class:`Keep` add a word of their own, so
    a file with none of them keeps the key it had."""
    if not quads:
        return ""
    return f"mask-v{MASK_VERSION}:" + "|".join(
        (q.text() if (isinstance(q, Arc) or _is_band(q)) else " ".join(f"{n:.4f}" for n in q))
        + (" exact" if (isinstance(q, Exact) or type(q).__name__ == "ExactBand") else "")
        + (f" clone {q.offset[0]:.4f} {q.offset[1]:.4f}" if isinstance(q, Clone) else "")
        + (" keep" if isinstance(q, Keep) else "") for q in sorted(quads))


def quad_points(quad, width: int, height: int):
    """The quad's four corners in pixels, the padding round it, and the grown quad it paints.

    **Taken in the picture's axes, and deliberately so** (measured 2026-09-29). The short side
    is the shorter of the bounding box's width and height, and each corner is pushed ``pad`` in x
    and in y by which side of the centre it lies - so a thin box tilted towards 45 degrees is padded
    as though it were thick, and grown lopsidedly. Padding in the quad's own frame (a share of its
    shorter edge, each edge moved out along its normal) was tried and refused: over the 330 files
    with a tilted painted box it changed 307, and the ones that moved visibly got worse - Guadalcanal's,
    Tuyên Quang's and Garissa's rings went from clean to a slab across the ring. The generous padding
    is what lets :func:`paint_area` spare a ring's lines on a tilted box: eroding the box by it
    leaves too little "middle" for the lettering-left test to fire, so the careful area stands,
    where a tight padding leaves the letters' joins to the ring in the middle and paints the quad
    whole. A ring's lettering is better painted as an arc or a band than as tilted quads anyway.
    """
    xs = [quad[i] * width for i in range(0, 8, 2)]
    ys = [quad[i] * height for i in range(1, 8, 2)]
    short = min(max(xs) - min(xs), max(ys) - min(ys))
    pad = max(MIN_PAD_PX, round(PAD_SHARE * short))
    cx, cy = sum(xs) / 4, sum(ys) / 4
    corners = list(zip(xs, ys))
    grown = [(x + (pad if x > cx else -pad), y + (pad if y > cy else -pad)) for x, y in corners]
    return corners, grown, pad


def beyond_the_ends(corners, distance: float):
    """The two polygons the box becomes when slid along the line of text, forwards and back.

    Less the box itself, they are the ground **before the first letter and after the last** -
    which is the one direction a ground is certain to carry on in. Above and below a word the
    ribbon it is written on may stop at once: Saint Saviour's scroll is barely taller than its
    name, so a rim drawn all round the box is mostly the blue field beyond the scroll.
    """
    return _slid(corners, distance, across=False)


def _slid(corners, distance: float, across: bool):
    import math

    along = 0 if (math.dist(corners[0], corners[1]) >= math.dist(corners[1], corners[2])) else 1
    start, end = corners[along], corners[along + 1]
    length = math.dist(start, end) or 1.0
    step = ((end[0] - start[0]) / length * distance, (end[1] - start[1]) / length * distance)
    if across:
        step = (-step[1], step[0])
    return [[(x + sign * step[0], y + sign * step[1]) for x, y in corners] for sign in (1, -1)]


def ends_mask(size, corners, distance: float):
    """:func:`beyond_the_ends` as one boolean mask."""
    import numpy as np

    mask = np.zeros((size[1], size[0]), dtype=bool)
    for ahead in beyond_the_ends(corners, distance):
        mask |= _polygon_mask(size, ahead)[1]
    return mask


def clear_of_the_edges(size, corners, distance: float):
    """The box less a band along the *long* edges alone - the two the box overhangs the ribbon by.

    The short ends are not trimmed. A word's first and last letter sit against them, and
    `MKD.48_1`'s `МОГИЛА` kept its `М` and its `А` while the rest went, because a band drawn all
    the way round put them where the ribbon's own edge is expected to be.
    """
    import numpy as np

    mask = np.ones((size[1], size[0]), dtype=bool)
    for shifted in _slid(corners, distance, across=True):
        mask &= _polygon_mask(size, shifted)[1]
    return mask


def _polygon_mask(size, polygon):
    import numpy as np
    from PIL import Image, ImageDraw

    stencil = Image.new("L", size, 0)
    ImageDraw.Draw(stencil).polygon([(float(x), float(y)) for x, y in polygon], fill=255)
    return stencil, np.array(stencil) > 0


def _with_neighbours(counts):
    """Each colour bucket counted together with the twenty-six around it.

    A ground shaded from light to dark falls across several buckets and would otherwise lose
    to solid lettering, which falls in one: Zavkhan's white letters beat its blue field that
    way, and the fill wrote the letters' own colour over the field.
    """
    import numpy as np

    near = counts.astype("int64")
    for axis in range(3):
        padded = np.pad(near, [(1, 1) if a == axis else (0, 0) for a in range(3)])
        window = []
        for step in range(3):
            cut = [slice(None)] * 3
            cut[axis] = slice(step, step + near.shape[axis])
            window.append(padded[tuple(cut)])
        near = window[0] + window[1] + window[2]
    return near


def ground_candidates(pixels, *regions):
    """The colours that cover most of the box, commonest first, transparency among them.

    Colours are *counted* with their neighbouring buckets, so a shaded ground is one candidate
    and not six, but the colour written is the median of the single fullest bucket among them.
    Taking the median of the whole neighbourhood instead writes the blend down the middle of an
    edge - Saint Andrew's yellow ribbon and its black lettering averaged to olive.

    A bucket a candidate has taken is struck out before the next is chosen.
    """
    import numpy as np

    got = np.concatenate([pixels[region] for region in regions])
    if len(got) == 0:
        return []
    found = []
    if (got[:, 3] < GROUND_ALPHA_AT).mean() >= GROUND_LEAST:
        found.append((0, 0, 0, 0))
    seen = got[got[:, 3] >= GROUND_ALPHA_AT]
    if len(seen):
        levels = 256 // GROUND_BUCKET
        buckets = (seen[:, :3] // GROUND_BUCKET).astype("int32")
        keys = (buckets[:, 0] * levels + buckets[:, 1]) * levels + buckets[:, 2]
        counts = np.bincount(keys, minlength=levels ** 3).reshape((levels,) * 3)
        near = _with_neighbours(counts)
        while len(found) < GROUND_CANDIDATES:
            best = np.array(np.unravel_index(near.argmax(), near.shape))
            if near[tuple(best)] < GROUND_LEAST * len(got):
                break
            low, high = np.maximum(best - 1, 0), best + 2
            around = counts[low[0]:high[0], low[1]:high[1], low[2]:high[2]]
            if around.max():
                fullest = low + np.array(np.unravel_index(around.argmax(), around.shape))
                close = (buckets == fullest).all(axis=1)
                found.append(tuple(int(v) for v in np.median(seen[close], axis=0)))
            near[low[0]:high[0], low[1]:high[1], low[2]:high[2]] = 0
            counts[low[0]:high[0], low[1]:high[1], low[2]:high[2]] = 0
    return found


def ground_colour(pixels, inside, grown, window, rim):
    """The colour the lettering is written on, and ``None`` where the box holds no pixel.

    **The ground carries on past the box; the lettering does not** - which is the same test the
    paint itself uses, one level up. So each candidate colour is scored by how much of the box
    it covers *with the part of itself that reaches outside the box*, and the best wins.

    **And the ground is both under the box and around it**, so the score is the smaller of the
    two shares it covers that way. Each half answers a case the other gets wrong. Under the box
    alone: bold display type fills more than half of it, and `TW-TPE-f1`'s `TAIPEI` chose its own
    black - as did every letter of `MG-13-e1`'s `REGION ITASY`, which a person had boxed one
    letter at a time. Around the box alone: a ground no wider than the box is not in the rim at
    all, and Satun's yellow banner chose the blue ring beyond it.

    **The score chooses between candidates; it does not rank them.** A colour halfway between a
    ground and its lettering covers both and so scores highest of all - Kisii's ring offers a
    blue at 0.79 and the blend along its letters' edge at 0.84 - while being a colour that is
    nowhere in the picture. So the commonest candidate that scores within :data:`GROUND_MARGIN`
    of the best wins, and a blend never has the pixels to be that.

    ``None`` where nothing reaches out of the box at all, which is a box with no ground to find:
    `CCK-e1`'s scroll is drawn in folds and one fold is exactly one word wide. The caller then
    falls back to :func:`bbox_colour`.
    """
    x0, y0, x1, y1 = window
    parts = [inside[y0:y1, x0:x1], rim[y0:y1, x0:x1]]
    away = ~grown[y0:y1, x0:x1]
    scored = []
    for colour in ground_candidates(pixels, inside, rim):
        reaching = joined_to(is_ground(pixels[y0:y1, x0:x1], colour), away)
        scored.append((colour, min(float((reaching & part).sum()) / max(1, int(part.sum()))
                                   for part in parts)))
    if not scored or max(share for _, share in scored) <= 0:
        return None
    enough = max(share for _, share in scored) * GROUND_MARGIN
    return next(colour for colour, share in scored if share >= enough)


def _spread(mask, radius: int, grow: bool):
    """Dilate (``grow``) or erode a boolean mask by a square of the given radius.

    Beyond the window every pixel counts as set, so eroding does not eat the window's border:
    the border is what the "leaves the box" test reads.
    """
    import numpy as np

    if radius <= 0:
        return mask
    for axis in (0, 1):
        pad = [(0, 0), (0, 0)]
        pad[axis] = (radius, radius)
        padded = np.pad(mask, pad, constant_values=True if not grow else False)
        length = mask.shape[axis]
        parts = [padded[i:i + length] if axis == 0 else padded[:, i:i + length]
                 for i in range(2 * radius + 1)]
        mask = np.logical_or.reduce(parts) if grow else np.logical_and.reduce(parts)
    return mask


def is_ground(pixels, colour, near: int = GROUND_NEAR):
    """Which pixels are the ground the lettering is written on: the fill colour, ``near`` enough."""
    import numpy as np

    if colour[3] == 0:
        return pixels[:, :, 3] < GROUND_ALPHA_AT
    difference = pixels[:, :, :3].astype("int16") - np.array(colour[:3], dtype="int16")
    return (np.abs(difference).max(axis=2) <= near) & (pixels[:, :, 3] >= GROUND_ALPHA_AT)


def joined_to(mask, seeds):
    """Every part of ``mask`` joined, eight ways, to a pixel that ``seeds`` marks.

    Run-length connected components: each row's spans of ``mask`` are one item, and a span is
    joined to the spans it touches in the row above. That is a few hundred items where a flood
    fill is tens of thousands of pixels, and it needs no library this project lacks.
    """
    import numpy as np

    height, _ = mask.shape
    parent: list[int] = []

    def root(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    rows, seeded, previous = [], [], []
    for y in range(height):
        edges = np.flatnonzero(np.diff(np.concatenate(([False], mask[y], [False])).astype("int8")))
        current = []
        for start, end in zip(edges[0::2], edges[1::2]):
            start, end = int(start), int(end)
            here = len(parent)
            parent.append(here)
            current.append((start, end, here))
            if seeds[y, start:end].any():
                seeded.append(here)
            for before, after, other in previous:
                if before <= end and start <= after:      # touching, corners included
                    a, b = root(other), root(here)
                    if a != b:
                        parent[b] = a
        rows.append(current)
        previous = current
    wanted = {root(s) for s in seeded}
    found = np.zeros(mask.shape, dtype=bool)
    for y, current in enumerate(rows):
        for start, end, here in current:
            if root(here) in wanted:
                found[y, start:end] = True
    return found


def paint_area(pixels, inside, grown, colour, window, middle):
    """Which pixels the fill covers: the grown quad, less whatever crosses it - unless sparing
    that would leave lettering standing, in which case the detected quad is painted in full.

    Everything that is not the ground - the lettering, but also the ribbon's own outline, the
    rope round a seal, the field the ribbon lies on - is told apart by whether it *leaves* the
    box. Lettering does not: the detector drew the box round it. The outline of the thing the
    lettering is written on always does, and so is left alone, which is what keeps a ribbon
    the shape of a ribbon. **A letter often touches that outline**, and joined to it the whole
    word would be spared, so the test is put to the *eroded* region: a join :data:`SEVER_PX`
    wide or less comes apart, each letter keeps a core of its own, and what the test finds is
    dilated back onto the pixels it came from, so the outline keeps its own width. The erosion
    is of the picture alone, never of the box's own edge: eroding across that edge severs a
    design from itself where the box merely clips it - the outer circle of `IN-AP-e1`.

    **Where that is not enough, the box wins.** Bold lettering can be joined to the design by
    more than two pixels - `CCK-e1`'s `MAJU PULU KITA` touches the scroll's fold lines, the
    letters of `MG-13-e1`'s `REGION ITASY` touch the mural crown's edging - and sparing it
    leaves the answer on the card, which is the one outcome worth nothing. So what the careful
    area would leave is looked at: **left in the middle of the box, it is lettering** and the
    quad is painted whole; **left along the box's own edge, it is
    the ribbon the box overhangs** and the careful area stands. The two are separated by
    eroding the quad by its own padding, which is the width the box overhangs by.
    """
    import numpy as np

    x0, y0, x1, y1 = window
    foreign = ~is_ground(pixels[y0:y1, x0:x1], colour)
    design = joined_to(_spread(foreign, SEVER_PX, False), ~grown[y0:y1, x0:x1])
    design = _spread(design, SEVER_PX, True) & foreign
    careful = np.zeros(pixels.shape[:2], dtype=bool)
    careful[y0:y1, x0:x1] = ~design
    careful &= grown
    left = int((inside & ~careful & middle).sum())
    if left > LETTERING_LEFT * max(1, int(inside.sum())):
        return careful | inside
    return careful


def bbox_colour(pixels, corners):
    """The fallback fill: the median opaque pixel on the padded bounding box's border, or
    transparency where that border is mostly transparent.

    Used only for a box whose ground :func:`ground_colour` cannot find at all, so that box is
    painted by a fixed rule rather than on a guess.
    """
    import numpy as np

    height, width = pixels.shape[:2]
    xs, ys = [x for x, _ in corners], [y for _, y in corners]
    short = min(max(xs) - min(xs), max(ys) - min(ys))
    pad = max(MIN_PAD_PX, round(PAD_SHARE * short))
    x0, y0 = max(0, int(min(xs)) - pad), max(0, int(min(ys)) - pad)
    x1, y1 = min(width, int(max(xs)) + pad + 1), min(height, int(max(ys)) + pad + 1)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    ring = np.concatenate([pixels[y0, x0:x1], pixels[y1 - 1, x0:x1],
                           pixels[y0:y1, x0], pixels[y0:y1, x1 - 1]])
    opaque = ring[ring[:, 3] >= GROUND_ALPHA_AT]
    if len(opaque) * 2 < len(ring):
        return (0, 0, 0, 0)
    return tuple(int(v) for v in np.median(opaque, axis=0))


def paint(image, quads):
    """Paint every quad with the colour the box already is, over the ground it is written on.

    `image` is RGBA; returns a new image.
    """
    import numpy as np
    from PIL import Image

    if not quads:
        return image
    pixels = np.array(image)
    height, width = pixels.shape[:2]
    painted = pixels.copy()
    groups = exact_groups(quads, image.size)
    done = set()
    for number, quad in enumerate(quads):
        if isinstance(quad, (Clone, Keep)):
            continue            # after everything else, below
        if number in groups:
            group = groups[number]
            if group not in done:
                done.add(group)
                _paint_exact(painted, image.size, [quads[k] for k in group])
            continue
        band = _is_band(quad)
        if band:
            from .maskband import band_parts

            inside, grown, pad, ends, middle = band_parts(quad, image.size)
            ys, xs = np.nonzero(grown)
            if not len(xs):
                continue
            corners = [(xs.min(), ys.min()), (xs.max(), ys.min()), (xs.max(), ys.max()), (xs.min(), ys.max())]
            xs, ys = [int(xs.min()), int(xs.max())], [int(ys.min()), int(ys.max())]
        else:
            if isinstance(quad, Arc):
                corners, grown_points, pad, ends, middle = arc_parts(quad, image.size)
            else:
                corners, grown_points, pad = quad_points(quad, width, height)
                ends = middle = None
            _, inside = _polygon_mask(image.size, corners)
            _, grown = _polygon_mask(image.size, grown_points)
            xs = [x for x, _ in grown_points]
            ys = [y for _, y in grown_points]
        x0, y0 = max(0, int(min(xs)) - WINDOW_PAD_PX), max(0, int(min(ys)) - WINDOW_PAD_PX)
        x1 = min(width, int(max(xs)) + WINDOW_PAD_PX + 1)
        y1 = min(height, int(max(ys)) + WINDOW_PAD_PX + 1)
        if x1 - x0 < 2 or y1 - y0 < 2:
            continue
        window = (x0, y0, x1, y1)
        if ends is None:
            ends = ends_mask(image.size, corners, pad)
        colour = ground_colour(painted, inside, grown, window, ends & ~inside)
        if colour is None:
            colour = bbox_colour(painted, corners)
            if colour is not None:
                painted[grown] = colour
            continue
        middle = inside & (clear_of_the_edges(image.size, corners, pad) if middle is None else middle)
        area = paint_area(painted, inside, grown, colour, window, middle)
        if band:
            # A line of the design runs along a band's edges, never through its middle, where the
            # letters are (`maskband.band_lines`): a ring's circles and a banner's edging stay whole
            # however thin, which the erosion above cannot see.
            from .maskband import band_lines

            area &= ~(band_lines(painted, quad, colour, pad, inside) & ~middle)
        painted[area] = colour
    for quad in quads:
        if isinstance(quad, Clone):
            _paint_clone(painted, image.size, quad)
    for quad in quads:
        if isinstance(quad, Keep):
            kept = shape_mask(quad, image.size)
            painted[kept] = pixels[kept]
    return Image.fromarray(painted, "RGBA")


def _paint_clone(painted, size, shape) -> None:
    """A :class:`Clone`: every pixel of the shape takes the pixel its offset away, read from the
    picture as painted so far. **A source inside the shape is taken once it is filled itself**, so an
    offset shorter than the shape carries the ground in from its edge step by step - Flores's
    stripes, with lettering the band's whole width and no clean stretch as long beside it, filled
    from the band's end. A pixel whose source lies off the picture is left as it is. In place."""
    import numpy as np

    width, height = size
    inside = shape_mask(shape, size)
    dx, dy = round(shape.offset[0] * width), round(shape.offset[1] * height)
    if not (dx or dy):
        return
    ys, xs = np.nonzero(inside)
    sx, sy = xs + dx, ys + dy
    on = (sx >= 0) & (sx < width) & (sy >= 0) & (sy < height)
    ys, xs, sy, sx = ys[on], xs[on], sy[on], sx[on]
    pending = np.zeros((height, width), dtype=bool)
    pending[ys, xs] = True
    while len(ys):
        ready = ~pending[sy, sx]
        if not ready.any():
            break
        painted[ys[ready], xs[ready]] = painted[sy[ready], sx[ready]]
        pending[ys[ready], xs[ready]] = False
        ys, xs, sy, sx = ys[~ready], xs[~ready], sy[~ready], sx[~ready]


def arc_parts(arc, size):
    """What :func:`paint` needs of an :class:`Arc`, the counterparts of a quad's: its polygon; the
    grown polygon (the outer radii out and the inner in by the padding, each end on by as much);
    the padding; the ground beyond its two ends (a stretch of the same ring as long as the padding);
    and the part clear of its two long edges (the radii drawn in by the padding)."""
    width, height = size
    pad = arc.pad(width, height)
    step = arc.degrees(pad, width, height)
    corners = arc.polygon(width, height)
    grown = arc.polygon(width, height, grow=pad, extend=step)
    if arc[7] - arc[6] + 2 * step < 360:
        ends = _polygon_mask(size, arc.polygon(width, height, a0=arc[6] - step, a1=arc[6]))[1]
        ends |= _polygon_mask(size, arc.polygon(width, height, a0=arc[7], a1=arc[7] + step))[1]
    else:
        import numpy as np

        ends = np.zeros((height, width), dtype=bool)
    middle = _polygon_mask(size, arc.polygon(width, height, grow=-pad))[1]
    return corners, grown, pad, ends, middle


def exact_groups(quads, size) -> dict[int, tuple[int, ...]]:
    """The exact shapes of ``quads`` in groups that touch or overlap - a chain of boxes along one
    ribbon is one group - as ``{index: (indices of its group)}``. A group is painted as one shape
    (:func:`_paint_exact`): painted link by link, a letter straddling two links runs out of each and
    was spared by both as design (Al-Muthanna's name along its band)."""
    import numpy as np

    index = [k for k, q in enumerate(quads) if isinstance(q, Exact) or type(q).__name__ == "ExactBand"]
    if not index:
        return {}
    width, height = size
    masks = {k: _spread(_polygon_mask(size, quad_pixels(quads[k], width, height))[1], 1, True) for k in index}
    # (a band's outline polygon is good enough to tell which shapes touch)
    parent = {k: k for k in index}

    def root(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for a, k in enumerate(index):
        for j in index[a + 1:]:
            if root(k) != root(j) and np.logical_and(masks[k], masks[j]).any():
                parent[root(j)] = root(k)
    groups: dict[int, list[int]] = {}
    for k in index:
        groups.setdefault(root(k), []).append(k)
    return {k: tuple(groups[root(k)]) for k in index}


def _paint_exact(painted, size, shapes) -> None:
    """A group of :class:`Exact` shapes (:func:`exact_groups`), painted as one: whatever in them is
    not their ground, and a little round it, filled from the ground beside it - nothing outside
    the shapes, however close.

    **The ground** is the colour covering most of a thin strip beyond the quad's two ends along the
    line of text (:func:`exact_colour`, :data:`EXACT_ARC_RIM_PX`) - an arc's too, along its band:
    what the lettering's ground continues into, the ribbon beyond a word.

    **The ground under the lettering is estimated first** (:func:`inpaint`): the quad filled from
    the ground round it, ring by ring from its edge inwards, so a shaded ground - Nevşehir's panel,
    Ordu's disc - is continued across the quad rather than stamped with one flat colour.
    **What is repainted** is every pixel of the quad further than :data:`EXACT_DIFF` from that
    estimate, and :data:`EXACT_EDGE_PX` round it: the letters with their soft shadow and
    anti-aliased edge, which a test against one colour left standing as a ghost of the word
    (Ordu's shadowed white letters, Uşak's wordmark), while the ground's own shading and noise
    stay as they are. On a transparent ground the letters are simply cleared, a half-transparent
    edge included (alpha from :data:`EXACT_ALPHA_AT`). In place on ``painted``."""
    import numpy as np

    width, height = size
    if not isinstance(shapes, list):
        shapes = [shapes]
    inside = np.zeros((height, width), dtype=bool)
    xs, ys = [], []
    for shape in shapes:
        corners = quad_pixels(shape, width, height)
        if _is_band(shape):
            from .maskband import band_parts

            inside |= band_parts(shape, size)[0]
        else:
            inside |= _polygon_mask(size, corners)[1]
        xs += [x for x, _ in corners]
        ys += [y for _, y in corners]
    if not inside.any():
        return
    # All the work is in a window round the shapes: the shapes, their ends, and the margin of
    # ground the estimate is made from.
    x0, y0 = max(0, int(min(xs)) - EXACT_WINDOW_PX), max(0, int(min(ys)) - EXACT_WINDOW_PX)
    x1, y1 = min(width, int(max(xs)) + EXACT_WINDOW_PX + 1), min(height, int(max(ys)) + EXACT_WINDOW_PX + 1)
    window = painted[y0:y1, x0:x1]
    here = inside[y0:y1, x0:x1]
    # The ground is read just beyond the shape's two ends, along the line of text or the band: across
    # it the ribbon may stop at once (Maio's scroll over the white field), and across an arc are its
    # ring lines and what lies beyond them.
    ends = []
    for shape in shapes:
        if _is_band(shape):
            from .maskband import normals

            points, tangents, halves = shape.centreline(width, height)
            for sign, k in ((-1, 0), (1, -1)):
                p, t, h = points[k], tangents[k] * sign, halves[k]
                n = normals(tangents[k:k + 1] if k == 0 else tangents[-1:])[0]
                far = p + t * EXACT_ARC_RIM_PX
                ends.append(_polygon_mask(size, [tuple(p + n * h), tuple(far + n * h), tuple(far - n * h),
                                                 tuple(p - n * h)])[1])
        elif isinstance(shape, Arc):
            step = shape.degrees(EXACT_ARC_RIM_PX, width, height)
            ends += [_polygon_mask(size, shape.polygon(width, height, a0=a0, a1=a1))[1]
                     for a0, a1 in ((shape[6] - step, shape[6]), (shape[7], shape[7] + step))]
        else:
            ends += [_polygon_mask(size, ahead)[1]
                     for ahead in beyond_the_ends(quad_pixels(shape, width, height), EXACT_ARC_RIM_PX)]
    ends = [end[y0:y1, x0:x1] & ~here for end in ends]
    rim = np.logical_or.reduce(ends)
    colour = exact_colour(window, ends, here)
    if colour is None:
        return
    if colour[3] == 0:
        region = _spread(here & (window[:, :, 3] >= EXACT_ALPHA_AT), EXACT_EDGE_PX, True) & here
        window[region] = colour
        return
    near = exact_near(window[rim], colour)
    # How far off the estimate a pixel may be and still be ground: as far as the ground beside the
    # box strays, within bounds - so on a flat panel a soft drop shadow goes to its faint edge
    # (Nevşehir's), while a shaded ring keeps its shading.
    tolerance = max(EXACT_DIFF_LEAST, min(EXACT_DIFF, near - EXACT_NEAR_SLACK))
    ground = is_ground(window, colour, near)
    # Known ground: the ground less a margin round everything that is not, so the letters'
    # anti-aliased edge and soft drop shadow (Nevşehir's, Ordu's) never set the estimate.
    known = ground & ~_spread(~ground, EXACT_KNOWN_PX, True)
    if any(isinstance(shape, Arc) for shape in shapes):
        # An arc's ground is estimated from the band alone: across its ring lines is another colour
        # (Samsun's white disc), which must not bleed in.
        known &= here | rim
    else:
        known &= _spread(here, EXACT_WINDOW_PX, True)
    for _ in range(EXACT_ROUNDS):
        # Filled from the known ground alone, ring by ring from both sides of the letters, then
        # smoothed: nothing beyond the ground - the field past a ribbon's edge - is ever a source.
        free = here & ~known
        estimate = relax(inpaint(window, free, known, colour), known, free)
        far = np.abs(window.astype("int16") - estimate.astype("int16")).max(axis=2) > tolerance
        # A soft shadow wider than the margin still pulls the estimate towards itself; what the
        # estimate finds far from the ground, and a margin round it, is taken out and the ground
        # estimated again.
        known &= ~_spread(far, EXACT_KNOWN_PX, True)
    # What crosses the shape's edge is design, not lettering - a band's border the letters touch
    # (Imbabura's green band under its name), a ribbon's outline - as in :func:`paint_area`: the
    # test is put to the eroded picture, so a letter joined to the border by a pixel or two comes
    # apart and goes.
    foreign = ~is_ground(window, colour, near)
    design = joined_to(_spread(foreign, EXACT_SEVER_PX, False), ~here)
    design = _spread(design, EXACT_SEVER_PX, True) & foreign
    # The ink: the colour of what the erosion found standing on its own inside the shape - the
    # letters. A letter touching the design by more than the erosion severs is still ink, and goes
    # (Retalhuleu's red letters pressed against their ribbon's black outline); where the ink and the
    # design are one colour nothing changes.
    loose = foreign & here & ~design
    if loose.sum() >= EXACT_INK_LEAST:
        ink = np.median(window[loose][:, :3], axis=0)
        if np.abs(ink - np.array(colour[:3])).max() > GROUND_NEAR:
            inked = (np.abs(window[:, :, :3].astype("int16") - ink.astype("int16")).max(axis=2) <= EXACT_INK_NEAR)
            # Only where the design is mostly another colour: a black outline round black letters
            # (St. Saviour's scroll) is design, whatever the ink.
            if not design.any() or (design & inked).sum() <= EXACT_INK_SHARE * design.sum():
                # What is not ink and runs out of the shape is design however thin - the outline the
                # erosion above cannot see - and the ink is not, however it is joined; nor is the
                # ink's anti-aliased edge, where it is not the outline's.
                outline = joined_to(foreign & ~inked, ~here) & ~inked
                near_ink = _spread(inked, EXACT_EDGE_PX, True) & foreign
                # An outline pixel beside the ink is the outline only where it has the colour the
                # outline has away from the ink; otherwise it is the ink's own anti-aliased edge
                # (Laikipia's yellow letters on green have no outline, only that edge).
                away = outline & ~near_ink
                if away.sum() >= EXACT_INK_LEAST:
                    line = np.median(window[away][:, :3], axis=0)
                    lined = (np.abs(window[:, :, :3].astype("int16") - line.astype("int16")).max(axis=2)
                             <= EXACT_INK_NEAR)
                    outline = away | (outline & near_ink & lined)
                else:
                    outline = away
                blurred = near_ink & ~outline
                design = (design | outline) & ~inked & ~blurred
    region = _spread(here & far & ~design, EXACT_EDGE_PX, True) & here & ~design
    window[region] = estimate[region]


def exact_colour(pixels, ends, inside=None):
    """An exact shape's ground: of the colours at its two ends (:func:`ground_candidates` over the
    strips in ``ends``) and under it, the one covering most of **one end and of the shape itself** -
    the smaller of the two shares, the end being the better of the two - so a ribbon that turns off
    at one end (Maio's, onto the white field; Chiquimula's, into a dark fold) still gives the
    ribbon's colour, and a short link of a chain whose ends hold the next letters, or a band beside
    it, does not take their colour (Imbabura's name between a green band and its blue letters).
    An empty strip (a shape at the picture's edge) is left out."""
    import numpy as np

    ends = [end for end in ends if end.any()]
    if not ends:
        return None
    parts = ends + ([inside] if inside is not None and inside.any() else [])
    best, most = None, -1.0
    for colour in ground_candidates(pixels, np.logical_or.reduce(parts)):
        # Scored with a tight tolerance: at the loose one the blend round dark letters on a light
        # ribbon matches half the picture's shades at once and outscores the ribbon (Saint Andre's
        # olive against its yellow scroll).
        ground = is_ground(pixels, colour, EXACT_SCORE_NEAR)
        at_ends = max(float((ground & end).sum()) / int(end.sum()) for end in ends)
        under = float((ground & inside).sum()) / int(inside.sum()) if inside is not None and inside.any() else at_ends
        share = min(at_ends, under)
        if share > most:
            best, most = colour, share
    return best


EXACT_DIFF = 12          # a pixel this far off the ground estimated under it is lettering ...

EXACT_SCORE_NEAR = 24    # how near a colour a pixel must be to count for it when an exact shape's ground is chosen
EXACT_ARC_RIM_PX = 6     # an exact shape's ground is read this far beyond each end, along the text
EXACT_DIFF = 12          # a pixel of an exact box this far off the ground estimated under it is lettering ...
EXACT_DIFF_LEAST = 6     # ... or, where the ground beside it is flat, as little as this
EXACT_ALPHA_AT = 16      # on a transparent ground, a pixel is lettering from this alpha
EXACT_NEAR_LEAST = 16    # its ground is at least this near its colour ...
EXACT_NEAR_SLACK = 8     # ... and this beyond how far the ground beside it strays from it
EXACT_KNOWN_PX = 4       # ground this near anything that is not ground does not set the estimate
EXACT_ROUNDS = 3         # estimates of the ground, each without what the last found far from it
EXACT_WINDOW_PX = 12     # the ground round an exact box its estimate is made from, at most this far off
EXACT_RELAX = 300        # smoothing passes over the estimated ground, at most ...
EXACT_SETTLED = 0.02     # ... stopping once no pixel moves this much in a pass


def exact_near(pixels, colour) -> int:
    """How near ``colour`` a pixel must be to count as an exact box's ground: as near as the ground
    beside it strays from it - the 90th percentile of the distance (largest channel) of those of
    ``pixels`` (the ground beyond its two ends) within :data:`GROUND_NEAR` of it - plus
    :data:`EXACT_NEAR_SLACK`, between :data:`EXACT_NEAR_LEAST` and :data:`GROUND_NEAR`. A flat ground
    so gets a tight test, which the lettering's soft shadow fails; a shaded one a loose test,
    which its shading passes."""
    import numpy as np

    opaque = pixels[pixels[:, 3] >= GROUND_ALPHA_AT]
    if not len(opaque):
        return GROUND_NEAR
    distance = np.abs(opaque[:, :3].astype("int16") - np.array(colour[:3], dtype="int16")).max(axis=1)
    distance = distance[distance <= GROUND_NEAR]
    if not len(distance):
        return GROUND_NEAR
    return int(min(GROUND_NEAR, max(EXACT_NEAR_LEAST, float(np.percentile(distance, 90)) + EXACT_NEAR_SLACK)))


def relax(start, known, free, passes: int = EXACT_RELAX):
    """``start`` smoothed over the ``free`` pixels: each pass sets every free pixel to the mean of
    those of its four neighbours that are ``known`` or free (a discrete Laplace fill with nothing
    else taken in), the known pixels holding their values, until no pixel moves by
    :data:`EXACT_SETTLED` of a level or ``passes`` are done. A shading is continued smoothly across
    the free pixels. Returns a new array."""
    import numpy as np

    if not free.any():
        return start.copy()
    grid = np.pad(start.astype("float64"), ((1, 1), (1, 1), (0, 0)))
    inside = np.pad(known | free, 1)
    weight = inside.astype("float64")
    counts = weight[:-2, 1:-1] + weight[2:, 1:-1] + weight[1:-1, :-2] + weight[1:-1, 2:]
    use = free & (counts > 0)
    core = grid[1:-1, 1:-1]
    w = weight[:, :, None]
    for _ in range(passes):
        g = grid * w
        total = g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:]
        mean = total[use] / counts[use][:, None]
        moved = np.abs(mean - core[use]).max()
        core[use] = mean
        if moved < EXACT_SETTLED:
            break
    return np.clip(np.rint(core), 0, 255).astype(start.dtype)


def inpaint(pixels, region, known, fallback):
    """``pixels`` with every ``region`` pixel filled from the ``known`` pixels round it: ring by
    ring from the edge inwards, each taking the mean of its known neighbours (the eight round it),
    and becoming known itself for the next ring. A pixel no ring reaches takes ``fallback``.
    Returns a new array."""
    import numpy as np

    out = pixels.astype("float64")
    known = known.copy()
    todo = region.copy()
    height, width = todo.shape
    while todo.any():
        total = np.zeros(out.shape, dtype="float64")
        count = np.zeros(todo.shape, dtype="float64")
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if not dy and not dx:
                    continue
                ys = slice(max(0, dy), height + min(0, dy))
                xs = slice(max(0, dx), width + min(0, dx))
                yt = slice(max(0, -dy), height + min(0, -dy))
                xt = slice(max(0, -dx), width + min(0, -dx))
                have = known[ys, xs]
                total[yt, xt] += out[ys, xs] * have[:, :, None]
                count[yt, xt] += have
        ready = todo & (count > 0)
        if not ready.any():
            break
        out[ready] = total[ready] / count[ready][:, None]
        known |= ready
        todo &= ~ready
    out[todo] = fallback
    return np.clip(np.rint(out), 0, 255).astype(pixels.dtype)


def is_text(quad_px, width: int, height: int, text: str, score: float, cjk: bool = True,
            script: str | None = None) -> bool:
    """The rule measured in the module docstring: it reads as letters, and is not most of the picture.

    With ``script`` (a key of :data:`SCRIPT_MODELS`) only letters of that script count: a script's
    recogniser is asked for its own script's lettering, and Latin read by it is the default
    recogniser's business - which has already had its look at the box.
    """
    import math
    import unicodedata

    sides = [math.dist(quad_px[i], quad_px[(i + 1) % 4]) for i in range(4)]
    if (max(sides[0], sides[2]) * max(sides[1], sides[3])) / (width * height) > MAX_AREA_SHARE:
        return False
    if score < READ_AT:
        return False
    letters = [c for c in text if unicodedata.category(c).startswith("L")]
    if script is not None:
        model = SCRIPT_MODELS[script]
        if model.finder_only:
            return False    # a finder's reading is never lettering; it counts only as the name
        return sum(1 for c in letters if unicodedata.name(c, "").startswith(model.prefix)) >= MIN_LETTERS
    if any("CJK" in unicodedata.name(c, "") for c in letters):
        return cjk and len(letters) >= 1
    return len(letters) >= MIN_LETTERS


def scripts_in(text: str) -> tuple[str, ...]:
    """The :data:`SCRIPT_MODELS` whose letters ``text`` is written in, in the table's order."""
    import unicodedata

    heads = {unicodedata.name(c, "") for c in str(text or "") if unicodedata.category(c).startswith("L")}
    return tuple(script for script, model in SCRIPT_MODELS.items()
                 if any(head.startswith(model.prefix) for head in heads))


def scripts_for(country: str, native: str = "") -> tuple[str, ...]:
    """The script recognisers a card's boxes are read with after the default one: its country's
    (:data:`COUNTRY_SCRIPTS`), then any other script its own native name ``native`` (the card's
    `placeOri`) is written in (ruled 2026-09-28 by Jens Nordmark (@nordmarj)). A card whose native
    name adds nothing is read exactly as its country is."""
    own = COUNTRY_SCRIPTS.get(country, ())
    return own + tuple(s for s in scripts_in(native) if s not in own)


def finder_only(script: str) -> bool:
    """Whether a script's readings count only where they match the card's name (Tesseract's)."""
    return SCRIPT_MODELS[script].finder_only


def reader_name(script: str) -> str:
    """How a `#note` names a script's recogniser: the model file's stem, and a Tesseract model's
    language with the engine's name before it (`tesseract-mya`, `tesseract-Khmer`)."""
    model = SCRIPT_MODELS[script]
    stem = Path(model.file).name.split(".")[0]
    return f"tesseract-{stem}" if model.engine == TESSERACT else stem


def model_path(script: str, models_dir: Path) -> Path:
    model = SCRIPT_MODELS[script]
    base = Path(models_dir) / TESSDATA_DIR if model.engine == TESSERACT else Path(models_dir)
    return base / model.file


def ensure_model(script: str, models_dir: Path) -> Path:
    """The model file for a script, downloaded from its pinned URL if absent and checked against its
    published SHA-256 either way. Lives under `data/`, which is never committed."""
    model = SCRIPT_MODELS[script]
    path = model_path(script, models_dir)
    source = MODEL_RELEASE if model.engine == RAPIDOCR else f"tessdata_best {TESSDATA_COMMIT[:12]}"
    return _fetch_checked(model.url, path, model.sha256, source)


def _fetch_checked(url: str, path: Path, digest: str, source: str) -> Path:
    import urllib.request

    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(url, headers={"User-Agent": "world-in-flashcards-map-renderer"})
        with urllib.request.urlopen(request, timeout=300) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise MaskProblem(f"{url} does not match the SHA-256 {source} publishes")
        tmp = path.with_suffix(path.suffix + ".part")
        tmp.write_bytes(data)
        tmp.replace(path)
    elif hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise MaskProblem(f"{path} does not match the SHA-256 {source} publishes; delete it to fetch again")
    return path


def tesserocr_wheel(models_dir: Path) -> Path:
    """The pinned tesserocr wheel (:data:`TESSEROCR_WHEEL`), fetched into ``models_dir`` and checked
    against :data:`TESSEROCR_SHA256`; `uv run --with <this path>` then installs exactly it."""
    return _fetch_checked(TESSEROCR_WHEEL, Path(models_dir) / TESSEROCR_WHEEL.rsplit("/", 1)[1],
                          TESSEROCR_SHA256, "this project's pin")


def _otsu(values) -> int:
    """Otsu's threshold for an 8-bit grey array: the level that best splits it in two."""
    import numpy as np

    hist = np.bincount(np.asarray(values, dtype=np.uint8).ravel(), minlength=256).astype(float)
    levels = np.arange(256, dtype=float)
    weight = np.cumsum(hist)
    total = weight[-1]
    mass = np.cumsum(hist * levels)
    with np.errstate(divide="ignore", invalid="ignore"):
        between = (mass[-1] * weight - mass * total) ** 2 / (weight * (total - weight))
    between[~np.isfinite(between)] = -1
    return int(np.argmax(between))


def tesseract_line(crop):
    """A line crop as Tesseract reads it best here: grey, enlarged to :data:`TESSERACT_LINE_PX`,
    black lettering on white by Otsu's threshold (the commoner side is the ground), bordered."""
    import numpy as np
    from PIL import Image, ImageOps

    image = Image.fromarray(np.asarray(crop)).convert("L")
    if image.height < TESSERACT_LINE_PX:
        scale = TESSERACT_LINE_PX / image.height
        image = image.resize((max(1, round(image.width * scale)), TESSERACT_LINE_PX), Image.LANCZOS)
    grey = np.asarray(image)
    ink = grey > _otsu(grey)
    if ink.mean() < 0.5:
        ink = ~ink
    return ImageOps.expand(Image.fromarray((ink * 255).astype("uint8")), border=TESSERACT_BORDER_PX, fill=255)


def tesserocr_api(tessdata: Path, lang: str, psm: str, command: str = "geo-deck ..."):
    """A tesserocr API for one Tesseract language and page-segmentation mode (a `tesserocr.PSM`
    name), refused unless the pinned wheel is the one installed. ``command`` is what the hint on a
    missing tesserocr tells the caller to run."""
    import os

    os.environ.setdefault("OMP_THREAD_LIMIT", "1")    # several check processes share the cores
    try:
        import tesserocr
    except ImportError as exc:
        raise MaskProblem(
            "a Tesseract recogniser needs tesserocr: fetch the pinned wheel with "
            "`uv run python -m src.textmask --fetch-tesserocr` and run with "
            f"`uv run --with rapidocr-onnxruntime --with data/{MODELS_DIR}/"
            f"{TESSEROCR_WHEEL.rsplit('/', 1)[1]} {command}`") from exc
    version = tesserocr.tesseract_version().split()[1] if tesserocr.tesseract_version() else ""
    if getattr(tesserocr, "__version__", "") != TESSEROCR_VERSION or version != TESSERACT_VERSION:
        raise MaskProblem(f"tesserocr {getattr(tesserocr, '__version__', '?')} with Tesseract {version} is "
                          f"not the pinned {TESSEROCR_VERSION} with {TESSERACT_VERSION}; install "
                          f"{TESSEROCR_WHEEL.rsplit('/', 1)[1]} from data/{MODELS_DIR}/")
    return tesserocr.PyTessBaseAPI(path=str(tessdata), lang=lang, psm=getattr(tesserocr.PSM, psm))


class TesseractReader:
    """One Tesseract language, reading one line at a time (`PSM.SINGLE_LINE`), through tesserocr."""

    def __init__(self, tessdata: Path, lang: str):
        self._api = tesserocr_api(tessdata, lang, "SINGLE_LINE")

    def read(self, crop) -> tuple[str, float]:
        self._api.SetImage(tesseract_line(crop))
        return " ".join(self._api.GetUTF8Text().split()), max(0.0, self._api.MeanTextConf() / 100.0)


@dataclass(frozen=True)
class Reading:
    reader: str               # the recogniser: a model stem
    text: str
    score: float
    lettering: bool


def composite(image):
    """An RGBA picture on white, as a card shows it, as the RGB array the detector reads."""
    import numpy as np
    from PIL import Image

    ground = Image.new("RGBA", image.size, (255, 255, 255, 255))
    ground.alpha_composite(image.convert("RGBA"))
    return np.array(ground.convert("RGB"))


def quad_pixels(quad: tuple[float, ...], width: int, height: int) -> list[tuple[float, float]]:
    if isinstance(quad, Arc):
        return quad.polygon(width, height)
    if _is_band(quad):
        from .maskband import outline

        return outline(*quad.centreline(width, height))
    return [(quad[i] * width, quad[i + 1] * height) for i in range(0, 8, 2)]


class Detector:
    """RapidOCR, loaded on first use; `uv run --with rapidocr-onnxruntime` provides it.

    The default engine detects and reads Chinese and Latin; a script's recogniser
    (:data:`SCRIPT_MODELS`) is loaded the first time a country written in it is read.
    """

    def __init__(self, models_dir: Path | None = None, detection: dict | None = None, threads: int | None = None):
        """``detection`` overrides RapidOCR's detector thresholds - `maskcheck.SENSITIVE` for the
        check, which must find lettering the table's own detection did not. ``threads`` caps each
        engine's onnxruntime threads, for a caller running several detectors side by side."""
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError as exc:
            raise MaskProblem("text detection needs RapidOCR: run with "
                              "`uv run --with rapidocr-onnxruntime geo-deck ... --detect-text`") from exc
        self.threads = {"intra_op_num_threads": threads} if threads else {}
        self._factory = RapidOCR
        self._engine = RapidOCR(**(detection or {}), **self.threads)
        self._models_dir = Path(models_dir) if models_dir else datasets.path() / MODELS_DIR
        self._scripts: dict[str, object] = {}

    def boxes(self, image, cjk: bool = True, scripts: tuple[str, ...] = ()) -> list[Box]:
        """Every box the detector finds in an RGBA picture, composited on white as a card shows it,
        each marked with whether the rule counts it as lettering. A box the default recogniser does
        not read as lettering is read again by each of ``scripts``, and the first that does wins.
        A finder-only script (Tesseract's) is not asked here: its reading is never lettering."""
        rgb = composite(image)
        found, _ = self._engine(rgb, use_det=True, use_cls=False, use_rec=False)
        width, height = image.size
        scripts = tuple(s for s in scripts if not finder_only(s))
        kept = []
        for quad in found or []:
            quad = [tuple(float(v) for v in point) for point in (quad.tolist() if hasattr(quad, "tolist") else quad)]
            text, score = self.read(rgb, quad)
            box = Box(tuple(round(v, 4) for x, y in quad for v in (x / width, y / height)), text, score,
                      is_text(quad, width, height, text, score, cjk))
            if not box.lettering and scripts:
                tried = []
                for script in scripts:
                    reading = self.reread(rgb, quad, (script,))[0]
                    tried.append(reading.reader)
                    if reading.lettering:
                        box = Box(box.quad, reading.text, reading.score, True, reading.reader)
                        break
                box = Box(box.quad, box.text, box.score, box.lettering, box.reader, tuple(tried))
            kept.append(box)
        return kept

    def named_boxes(self, image, card, cjk: bool = True, scripts: tuple[str, ...] = ()) -> list[Box]:
        """:meth:`boxes`, each lettering box then classed against the card's names.

        **Masks cover the name and nothing else** (ruled 2026-09-26 by Jens Nordmark (@nordmarj)),
        so a box that reads as lettering is painted only where `maskcheck.classify` finds the
        card's name in one of its readings, or possibly the name (`unsure`). Every lettering box
        is read every way first - the default recogniser and each of ``scripts``, on the box as
        cut and on the perspective-rectified line - because one reading misses names the others
        find: read every way, the masked pictures gave 59 names one recogniser had misread
        (`МОГИЛА` as `MOTWAA`) and 36 Arabic ones read in visual order. A line holding the name
        and other words is narrowed to the name's span where a per-character reading gives one
        (:attr:`Box.narrowed`). ``card`` is a `maskcheck.CardNames`.

        **A finder-only script's reading counts only as the name** (ruled 2026-09-28 by Jens
        Nordmark (@nordmarj)): it is handed to `maskcheck.classify` apart from the others, which
        tries it with `maskcheck.match` alone; and a box nothing else read as lettering is painted
        where it, and only it, reads the card's name there."""
        from . import maskcheck

        rgb = composite(image)
        width, height = image.size
        finders = tuple(s for s in scripts if finder_only(s))
        out = []
        for box in self.boxes(image, cjk, scripts):
            quad = quad_pixels(box.quad, width, height)
            if not box.lettering:
                hit = None
                if finders:
                    for reading in self.every_reading(rgb, quad, finders, default=False):
                        found = maskcheck.match(reading.text, card.forms, card.parts, card.short,
                                                card.abbreviations)
                        if found:
                            hit = (reading, found)
                            break
                tried = tuple(dict.fromkeys((*box.tried, *(reader_name(s) for s in finders))))
                if hit:
                    (reading, found) = hit
                    why = (f"the name (name): {found[1]} `{found[0]}` in `{_clean(reading.text)}`, read by "
                           f"{reading.reader}, a finder whose reading counts only as the name")
                    out.append(Box(box.quad, box.text, box.score, False, box.reader, tried, True, why))
                else:
                    out.append(Box(box.quad, box.text, box.score, box.lettering, box.reader, tried))
                continue
            readings = self.every_reading(rgb, quad, scripts)
            found_by = [r for r in readings if r.reader in {reader_name(s) for s in finders}]
            ordinary = [r for r in readings if r not in found_by]
            texts = [_clean(box.text)] + [_clean(r.text) for r in ordinary]
            script_texts = [_clean(r.text) for r in ordinary if r.reader != "default" and r.lettering]
            kind, why = maskcheck.classify(texts, card, script_texts, [_clean(r.text) for r in found_by])
            narrowed = ()
            if kind == "name":
                narrowed, how = self.narrowed(rgb, quad, card.own, scripts)
                if narrowed:
                    why += f"; narrowed to the name's span from {how}"
            seen = sorted({f"as `{_clean(r.text)}`" for r in readings if r.text.strip()})
            why = (f"{'the name' if kind == 'name' else 'possibly the name' if kind == 'unsure' else 'not the name'}"
                   f" ({kind}): {why}" + (f"; read every way {', '.join(seen)}" if seen else ""))
            tried = tuple(dict.fromkeys((*box.tried, *(reader_name(s) for s in scripts))))
            out.append(Box(box.quad, box.text, box.score, box.lettering, box.reader, tried,
                           kind in maskcheck.PAINTS, " ".join(why.split("\t")).replace("\n", " "), narrowed))
        return out

    def every_reading(self, rgb, quad, scripts: tuple[str, ...] = (), default: bool = True) -> list[Reading]:
        """A box read by the default recogniser (unless ``default`` is false) and each script's,
        as cut and rectified."""
        from .maskcheck import rectify

        height, width = rgb.shape[:2]
        try:
            crop = rectify(rgb, quad)
        except ImportError:     # OpenCV comes with RapidOCR; a stand-in engine may come without it
            crop = None
        out = []
        for script in ((None,) if default else ()) + tuple(scripts):
            name = reader_name(script) if script else "default"
            texts = [self.read(rgb, quad, script)]
            if crop is not None:
                texts.append(self.recognise(crop, script))
            for text, score in texts:
                out.append(Reading(name, text, score, is_text(quad, width, height, text, score, script=script)))
        return out

    def narrowed(self, rgb, quad, own, scripts: tuple[str, ...] = ()) -> tuple[tuple[float, ...], str]:
        """The line's quad cut to the card's own name, from RapidOCR's per-character boxes on the
        rectified line (`return_word_box`), and how - or ``((), "")``."""
        try:
            import cv2
        except ImportError:     # as in every_reading: no OpenCV, no per-character boxes
            return (), ""

        from .maskcheck import cut_line, narrow_to, rectify

        crop = rectify(rgb, quad)
        if crop is None:
            return (), ""
        h, w = crop.shape[:2]
        pad = max(4, h // 2)
        padded = cv2.copyMakeBorder(crop, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
        found = []
        for script in (None, *(s for s in scripts if not finder_only(s))):   # Tesseract gives no word boxes here
            try:
                result, _ = self._engine_for(script)(padded, use_det=True, use_cls=False, use_rec=True,
                                                     return_word_box=True)
            except Exception:  # noqa: BLE001 - a recogniser without word boxes narrows nothing
                continue
            for line in result or []:
                if len(line) >= 5:
                    spans = [(ch, min(p[0] for p in b) / w - pad / w, max(p[0] for p in b) / w - pad / w)
                             for b, ch in zip(line[3], line[4])]
                    found.append((float(line[2]), reader_name(script) if script else "default", line[1], spans))
        for score, reader, text, spans in sorted(found, key=lambda f: -f[0]):
            span = narrow_to(own, spans)
            if span:
                height, width = rgb.shape[:2]
                return cut_line(quad, *span, (width, height)), f"`{_clean(text)}` {score:.2f} by {reader}"
        return (), ""

    def lines(self, image, scripts: tuple[str, ...] = ()) -> list[tuple[tuple[float, ...], list[Reading]]]:
        """Every line the detector finds, as ``(quad as fractions, readings)``: the default
        recogniser's reading and each of ``scripts``'s, all of them, whatever they count as.
        What `maskcheck` asks - is the name legible anywhere? - wants every reading, not the first
        that passes the painting rule."""
        rgb = composite(image)
        found, _ = self._engine(rgb, use_det=True, use_cls=False, use_rec=False)
        width, height = image.size
        out = []
        for quad in found or []:
            quad = [tuple(float(v) for v in point) for point in (quad.tolist() if hasattr(quad, "tolist") else quad)]
            text, score = self.read(rgb, quad)
            readings = [Reading("default", text, score, is_text(quad, width, height, text, score))]
            readings += self.reread(rgb, quad, scripts)
            out.append((tuple(round(v, 4) for x, y in quad for v in (x / width, y / height)), readings))
        return out

    def reread(self, rgb, quad, scripts: tuple[str, ...]) -> list[Reading]:
        """The box read by each script's recogniser, in order, each judged by that script's letters."""
        height, width = rgb.shape[:2]
        readings = []
        for script in scripts:
            text, score = self.read(rgb, quad, script)
            readings.append(Reading(reader_name(script), text, score,
                                    is_text(quad, width, height, text, score, script=script)))
        return readings

    def read(self, rgb, quad, script: str | None = None) -> tuple[str, float]:
        xs, ys = [p[0] for p in quad], [p[1] for p in quad]
        crop = rgb[max(0, int(min(ys))):int(max(ys)) + 1, max(0, int(min(xs))):int(max(xs)) + 1]
        return self.recognise(crop, script)

    def recognise(self, crop, script: str | None = None) -> tuple[str, float]:
        """One crop, already cut out (and straightened, if the caller did), read by the default
        recogniser or ``script``'s: what `maskcheck`'s reading variants share with this class."""
        if crop.size == 0:
            return "", 0.0
        if script is not None and finder_only(script):
            return self._engine_for(script).read(crop)
        result, _ = self._engine_for(script)(crop, use_det=False, use_cls=False, use_rec=True)
        if not result:
            return "", 0.0
        text, score = result[0][0], result[0][1]
        return str(text), float(score)

    def _engine_for(self, script: str | None):
        if script is None:
            return self._engine
        if script not in self._scripts:
            path = ensure_model(script, self._models_dir)
            if finder_only(script):
                lang = SCRIPT_MODELS[script].file.rsplit(".", 1)[0]
                self._scripts[script] = TesseractReader(Path(self._models_dir) / TESSDATA_DIR, lang)
            else:
                self._scripts[script] = self._factory(rec_model_path=str(path), **self.threads)
        return self._scripts[script]


def write_rows(path: Path, rows: list[dict[str, str]]) -> None:
    with safewrite.text_file(path, encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _clean(text: str) -> str:
    return text.replace("\t", " ").replace("\n", " ").replace("`", "'")


def rereadable(row: dict[str, str], reader: str) -> bool:
    """A detected box nobody painted, nobody ruled on by hand, and this recogniser has not read.

    Nor one left unpainted as not the name (masks cover the name and nothing else, ruled 2026-09-26):
    the re-read turns a box on because it reads as lettering, which would paint a motto back."""
    note = row.get("#note", "")
    return (row.get("kind") == "detected" and row.get("use", "").strip().lower() == "no"
            and bool(row.get("quad", "").strip()) and "by hand" not in note and f" by {reader}" not in note
            and not says_not_the_name(note))


def apply_rereads(rows: list[dict[str, str]], readings: dict[int, list[Reading]], today: str) -> dict[str, int]:
    """Fold script recognisers' readings into the table's rows, in place. Returns boxes turned on per reader.

    Never deletes a row and never touches one :func:`rereadable` refuses - above all a ruling by hand.
    Every reading is appended to the row's `#note`, so a rerun skips a recogniser that has had its
    look. A box turns on at the first reading that is lettering; its `text` and `score` become that
    reading's, and the note keeps what they were.
    """
    turned: dict[str, int] = {}
    for index, found in sorted(readings.items()):
        row = rows[index]
        for reading in found:
            if not rereadable(row, reading.reader):
                continue
            note = row.get("#note", "")
            said = f"`{_clean(reading.text)}` {reading.score:.2f}"
            if reading.lettering:
                note += (f"; re-read {today} by {reading.reader} as {said}, lettering; "
                         f"was `{_clean(row.get('text', ''))}` {row.get('score', '')}")
                row["text"], row["score"], row["use"] = _clean(reading.text), f"{reading.score:.2f}", "yes"
                turned[reading.reader] = turned.get(reading.reader, 0) + 1
            else:
                note += f"; re-read {today} by {reading.reader} as {said}, not lettering"
            row["#note"] = note
    return turned


def merge(path: Path, found: dict[str, tuple[str, list[Box]]], today: str) -> tuple[int, int]:
    """Add rows for every source hash the table lacks; never rewrite a row. Returns (files, boxes) added."""
    rows = read_rows(path) if Path(path).exists() else []
    known = {row["sha"] for row in rows}
    files = boxes = 0
    for sha, (name, detected) in sorted(found.items()):
        if sha in known:
            continue
        files += 1
        if not detected:
            # A row with no quad records that the file was looked at and carries nothing to paint,
            # so a rerun does not look again.
            rows.append({"sha": sha, "file": name, "quad": "", "text": "", "score": "", "kind": "none",
                         "use": "no", "#note": f"detected {today}: no text"})
            continue
        for box in detected:
            boxes += 1
            note = f"detected {today}"
            for reader in box.tried:
                note += f"; read by {reader}" + (", lettering" if reader == box.reader else "")
            if not box.lettering:
                note += "; not read as lettering"
            use = box.lettering if box.use is None else box.use
            if box.narrowed:
                note += "; the line holds the name and other words, so the next row paints the name alone"
                use = False
            if box.use is not None and (box.lettering or box.use):
                note += f"; {box.why}"
                if not use:
                    note += f"; left unpainted - {NOT_THE_NAME}, {NAME_RULING}"
            rows.append({"sha": sha, "file": name, "quad": " ".join(f"{v:.4f}" for v in box.quad),
                         "text": box.text.replace("\t", " ").replace("\n", " "), "score": f"{box.score:.2f}",
                         "kind": "detected", "use": "yes" if use else "no", "#note": note})
            if box.narrowed:
                boxes += 1
                rows.append({"sha": sha, "file": name, "quad": " ".join(f"{v:.4f}" for v in box.narrowed),
                             "text": box.text.replace("\t", " ").replace("\n", " "), "score": "",
                             "kind": "narrowed", "use": "yes",
                             "#note": f"narrowed {today} from the line above to the name's span, "
                                      f"{box.why} - {NOT_THE_NAME}, {NAME_RULING}"})
    write_rows(path, rows)
    return files, boxes


def main(argv=None) -> int:
    """`python -m src.textmask --fetch-tesserocr`: the pinned tesserocr wheel into data/ocr_models/,
    checked against its SHA-256, for `uv run --with <that file>` to install."""
    import argparse

    parser = argparse.ArgumentParser(prog="python -m src.textmask")
    parser.add_argument("--fetch-tesserocr", action="store_true", help=main.__doc__)
    parser.add_argument("--models-dir", default=str(datasets.path(MODELS_DIR)))
    args = parser.parse_args(argv)
    if not args.fetch_tesserocr:
        parser.print_help()
        return 2
    path = tesserocr_wheel(Path(args.models_dir))
    print(f"{path} matches {TESSEROCR_SHA256}; run with `uv run --with rapidocr-onnxruntime --with "
          f"{path.as_posix()} geo-deck ...`")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
