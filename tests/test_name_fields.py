"""Guards on the shape of the name fields in the real master file.

These read `assets/notes/regions.tsv` itself rather than a fixture. That is deliberate: the
defects they catch are *data* defects, and a fixture cannot regress. The file is committed
and irreplaceable, so a test that reads it costs nothing and is the only thing standing
between a hand edit and a silent flip.

None of this decides how a place ought to be spelled - that is naming policy, and it lives
in the data. What these check is only that a value is in the *right field*.
"""

from __future__ import annotations

import io
import re
import unicodedata
from pathlib import Path

import pytest

from src import datasets
from src.language import (MORE, OTHER_LANGUAGES, OTHER_LANGUAGES_CAP, SEPARATOR,
                          other_languages_problems)
from src.config import DEFAULT_NOTES_FILE

PAIRS = (("placeEng", "placeOri"), ("capitalEng", "capitalOri"))

# An English name may legitimately carry a diacritic while its native form does not -
# Aland's English name is "Åland" and its Finnish name is the plain-ASCII "Ahvenanmaa".
# Anything added here needs a comment saying why it is not the flip the test is looking for.
DIACRITIC_ASYMMETRY_ALLOWED: frozenset[tuple[str, str]] = frozenset({
    # Haiti's capitals: English writes the French names (the English Wikipedia titles), while
    # capitalOri is the Haitian Creole spelling, which uses no diacritics.
    ("HT-GA", "capitalEng"),  # Jérémie / Jeremi
    ("HT-AR", "capitalEng"),  # Gonaïves / Gonayiv
    ("HT-ND", "capitalEng"),  # Cap-Haïtien / Kap Ayisyen
    # English writes Timor-Leste's municipality in Portuguese; placeOri is the Tetum form
    # every sibling uses.
    ("TL-LA", "placeEng"),  # Lautém / Lautein
    # The English Wikipedia titles accent the Uele provinces, the French titles do not; the
    # title decides the name itself (ruled 2026-10-01 by Jens Nordmark (@nordmarj)).
    ("CD-BU", "placeEng"),  # Bas-Uélé / Bas-Uele
    ("CD-HU", "placeEng"),  # Haut-Uélé / Haut-Uele
    # The English title accents Gabú; the Portuguese sources write Gabu.
    ("GW-GA", "capitalEng"),  # Gabú / Gabu
    # capitalEng keeps the English Wikipedia title, capitalOri takes the native (French)
    # Wikipedia's own form where no city-government page is reachable (ruled 2026-10-19 by
    # Jens Nordmark (@nordmarj)).
    ("CG-13", "capitalEng"),  # Ouésso / Ouesso (COG.12_1 until 2026-10-20)
})


def rows():
    text = io.open(datasets.resolve(DEFAULT_NOTES_FILE), encoding="utf-8-sig").read()
    lines = [ln for ln in text.split("\n") if ln.strip()]
    header = lines[0].split("\t")
    for line in lines[1:]:
        cells = line.split("\t")
        cells += [""] * (len(header) - len(cells))
        yield cells[0], dict(zip(header, cells))


def filled(row, name):
    value = row.get(name, "").strip()
    return "" if value == "-" else value


def dominant_script(text: str) -> str:
    for ch in text:
        if not ch.isalpha():
            continue
        try:
            name = unicodedata.name(ch)
        except ValueError:
            continue
        if name.startswith("MODIFIER LETTER"):
            continue    # the Polynesian ʻokina of `Manuʻa District`: no script of its own
        if not name.startswith("LATIN"):
            return name.split()[0]
    return "LATIN"


@pytest.mark.parametrize("eng,ori", PAIRS)
def test_an_english_field_never_holds_a_non_latin_script(eng, ori):
    # The wholesale swap. Nothing in the file trips this today, and nothing should: a name
    # in Cyrillic or Devanagari sitting in the English slot means the two were exchanged.
    bad = [(code, row[eng]) for code, row in rows()
           if filled(row, eng) and dominant_script(row[eng]) != "LATIN"]
    assert bad == [], f"non-Latin script in {eng}: {bad}"


def test_no_name_carries_an_invisible_direction_mark():
    # Datasets copy Arabic names out of Wikipedia with a trailing U+200E, and 18 cards did:
    # the answer looks right and never compares equal to a typed one.
    marks = set("‎‏‪‫‬‭‮")
    fields = [name for pair in PAIRS for name in pair]
    bad = [(code, name) for code, row in rows() for name in fields
           if marks & set(row.get(name, ""))]
    assert bad == [], f"invisible direction marks: {bad}"


def test_no_cell_holds_a_shell_converted_path():
    # Git Bash rewrites an argument that starts with `/` into a Windows path, and ten IPA cells
    # applied on 2026-10-02 read `C:/Program Files/Git/ˈɡɑːnə/`: an English IPA begins with a slash.
    bad = [(code, name) for code, row in rows() for name, value in row.items()
           if not name.startswith("#") and re.match(r"[A-Za-z]:/", value)]
    assert bad == [], f"cells holding a path where a value belongs: {bad}"


@pytest.mark.parametrize("eng,ori", PAIRS)
def test_the_english_field_is_not_the_accented_one(eng, ori):
    # The flip that hides inside one script: `Áncash` in placeEng against a plain `Ancash`
    # in placeOri, or `Göteborg` in capitalEng against `Gothenburg` in capitalOri. English
    # exonyms drop diacritics that the native form keeps - Peru/Perú, Zurich/Zürich - so
    # the asymmetry running the other way is the signal.
    bad = []
    for code, row in rows():
        a, b = filled(row, eng), filled(row, ori)
        if not a or not b or a == b or (code, eng) in DIACRITIC_ASYMMETRY_ALLOWED:
            continue
        # Letters only: a title's en dash (`Taita–Taveta County`, kept by the title rule of
        # 2026-10-01) is punctuation, not a diacritic.
        if any(ord(c) > 127 and c.isalpha() for c in a) and all(ord(c) < 128 for c in b if c.isalpha()):
            bad.append((code, a, b))
    assert bad == [], f"{eng} is accented where {ori} is plain ASCII: {bad}"



# The qualifier vocabulary, settled 2026-09-07. A qualifier disambiguates either *which*
# place is meant - and then it names the parent in full - or *what kind* of thing it is,
# and then it is a type word. A two-letter code is neither: it is not information to the
# learner reading the answer, and it let the same country be written three ways ((ar),
# (ag), (Ar)) and two countries be written wrongly - (ne) is Niger, not the Netherlands,
# and (mo) is Macao, not Moldova.
TYPE_QUALIFIERS = frozenset({
    "country", "capital", "region", "county",
    # Written in the field's own language, which is deliberate: geosiwk paired
    # `Brussels (region)` with `Brussels (gewest)` and `Prague (region)` with
    # `Praha (kraj)`. A *country* qualifier in a native field is the country card's own
    # placeOri (2026-09-26).
    "gewest", "région", "kraj", "maakunta",
    "облыс", "қала",       # Kazakh region and city: Almaty (ruled 2026-09-15)
    "Yakutia", "Якутия",   # an alternative name for Sakha, not a disambiguator
})


@pytest.mark.parametrize("field", [f for pair in PAIRS for f in pair])
def test_no_qualifier_is_a_bare_country_code(field):
    import re

    qual = re.compile(r"\(([^)]+)\)\s*$")
    bad = []
    for code, row in rows():
        m = qual.search(filled(row, field))
        if not m:
            continue
        q = m.group(1)
        if q in TYPE_QUALIFIERS:
            continue
        # Anything else must name a place in full: capitalised, and longer than a code.
        if len(q) <= 3 or not q[:1].isupper():
            bad.append((code, filled(row, field)))
    assert bad == [], f"{field} carries a code-shaped qualifier: {bad}"


def test_a_row_does_not_mix_unrelated_scripts_in_its_native_names():
    # Uttarakhand's capitalOri held Dehradun in Bengali while its placeOri was Devanagari.
    # A row using two scripts is usually correct and bilingual - Tibet writes Tibetan and
    # Chinese, Algeria Tifinagh and Arabic, Sri Lanka Sinhala and Tamil - so this pins the
    # known-good set rather than forbidding the shape.
    BILINGUAL = {
        "CN-XZ": {"TIBETAN", "CJK"},        # Tibetan and Chinese
        "CN-NM": {"MONGOLIAN", "CJK"},      # Mongolian and Chinese (2026-10-01)
        "CN-XJ": {"ARABIC", "CJK"},         # Uyghur and Chinese (the same day)
        "DZA": {"TIFINAGH", "ARABIC"},      # Tamazight and Arabic
        "ERI": {"ETHIOPIC", "ARABIC"},      # Tigrinya and Arabic (working languages count as official, 2026-10-03)
        "GE-AB": {"CYRILLIC", "GEORGIAN"},  # Abkhaz and Georgian (2026-10-02)
        "MAR": {"TIFINAGH", "ARABIC"},      # Arabic and Standard Moroccan Amazigh (2026-10-02)
        "LKA": {"SINHALA", "TAMIL"},        # Sinhala and Tamil
        # An Indian state in the order of its own official-language law (ruled 2026-10-04).
        "IN-AP": {"TELUGU", "ARABIC"},      # Telugu and Urdu
        "IN-TS": {"TELUGU", "ARABIC"},      # Telugu and Urdu
        "IN-BR": {"DEVANAGARI", "ARABIC"},  # Hindi and Urdu
        "IN-UP": {"DEVANAGARI", "ARABIC"},  # Hindi and Urdu
        "IN-HR": {"DEVANAGARI", "GURMUKHI"},  # Hindi and Punjabi
        "IN-DL": {"DEVANAGARI", "GURMUKHI"},  # Hindi and Punjabi
        "IN-DH": {"DEVANAGARI", "GUJARATI"},  # Hindi and Gujarati
        "IN-SK": {"DEVANAGARI", "TIBETAN"},   # Nepali and Sikkimese
    }
    # China's prefecture-level units, bilingual where a region-wide source makes the language official in them
    # (ruled 2026-12-23): Mongolian, Korean, Yi, Tibetan and Uyghur beside Chinese; or where the prefecture's own
    # regulation does (ruled 2026-12-27): Tibetan, Tai Lue, Tai Nuea and Lisu.
    for codes, script in (
        ("CN-1501 CN-1502 CN-1503 CN-1504 CN-1505 CN-1506 CN-1507 CN-1508 CN-1509 CN-1522 CN-1525 CN-1529 "
         "CN-6328", "MONGOLIAN"),
        ("CN-2224", "HANGUL"),
        ("CN-5134 CN-5325", "YI"),
        ("CN-5401 CN-5402 CN-5403 CN-5404 CN-5405 CN-5406 CN-5425 CN-6322 CN-6323 CN-6325 CN-6326 CN-6327 "
         "CN-5132 CN-5133 CN-5334 CN-6230", "TIBETAN"),
        ("CN-5328", "NEW"),   # NEW TAI LUE
        ("CN-5331", "TAI"),   # TAI LE
        ("CN-5333", "LISU"),
        ("CN-6501 CN-6502 CN-6504 CN-6505 CN-6523 CN-6527 CN-6528 CN-6529 CN-6530 CN-6531 CN-6532 CN-6540 "
         "CN-6542 CN-6543", "ARABIC"),
    ):
        BILINGUAL.update({code: {script, "CJK"} for code in codes.split()})
    from src.notedata import country_of

    mixed = []
    for code, row in rows():
        scripts = set()
        for _, ori in PAIRS:
            for ch in filled(row, ori):
                if not ch.isalpha():
                    continue
                try:
                    name = unicodedata.name(ch)
                except ValueError:
                    continue
                if not name.startswith("LATIN"):
                    scripts.add(name.split()[0])
        # The pinned pair holds for the unit and for its country's subdivisions (Sri Lanka's districts
        # are bilingual like the country card, since 2026-09-15).
        # Japanese is one writing system in three scripts: Saitama's capital is さいたま beside the
        # prefecture's 埼玉県 (2026-10-01).
        if scripts and scripts <= {"CJK", "HIRAGANA", "KATAKANA"}:
            continue
        if len(scripts) > 1 and scripts != BILINGUAL.get(code, BILINGUAL.get(country_of(code))):
            mixed.append((code, sorted(scripts)))
    assert not mixed, f"rows mixing scripts outside the pinned bilingual set: {mixed}"


# --- otherLanguages: four names, then `and N more` ------------------------------------
#
# Ruled 2026-09-26 by Jens Nordmark (@nordmarj): the region's official or major
# languages other than the one `language` names, in English, separated by ` / ` as
# `language` is. Four are named; past four the fifth part is `and N more`.

@pytest.mark.parametrize("value", [
    "",
    "-",
    "Swedish",
    "Swedish / Northern Sami",
    "Afrikaans / Xhosa / Zulu / Sotho",
    "Afrikaans / Xhosa / Zulu / Sotho / and 7 more",
    "Afrikaans / Xhosa / Zulu / Sotho / and 1 more",
    "Northern Sotho / Southern Ndebele",
])
def test_an_other_languages_value_of_the_right_shape_passes(value):
    assert other_languages_problems(value) == []


@pytest.mark.parametrize("value", [
    "Afrikaans / Xhosa / Zulu / Sotho / Tswana",            # five named: cap is four
    "Afrikaans / Xhosa / and 9 more",                       # the tail follows exactly four
    "Afrikaans / Xhosa / Zulu / Sotho / and 0 more",        # N is positive
    "Afrikaans / Xhosa / Zulu / Sotho / and -2 more",
    "Afrikaans / Xhosa / Zulu / Sotho / and seven more",    # N is a number
    "Afrikaans / Xhosa / Zulu / Sotho / and 07 more",
    "Afrikaans / Xhosa / Zulu / Sotho / and 7 more / Tswana",
    "and 3 more",
    "Swedish/Northern Sami",                                # the separator is ` / `
    "Swedish, Northern Sami / Finnish Kalo / Karelian / Russian / Estonian",
    "Swedish / Swedish",
    "Русский",                                              # an English-text field
    "Swedish‎",
])
def test_an_other_languages_value_of_the_wrong_shape_fails(value):
    assert other_languages_problems(value) != []


def test_other_languages_does_not_repeat_the_language_field():
    assert other_languages_problems("English / Irish", language="Irish / English")
    assert other_languages_problems("Ulster Scots", language="Irish / English") == []


def test_the_master_files_other_languages_cells_have_the_right_shape():
    # Reads the committed file, so every value written into the column is held to the ruling.
    committed = list(rows())
    assert committed and OTHER_LANGUAGES in committed[0][1], "the master file has no otherLanguages column"
    bad = [(code, row[OTHER_LANGUAGES], p) for code, row in committed
           for p in other_languages_problems(row[OTHER_LANGUAGES], row.get("language", ""))]
    assert bad == [], f"otherLanguages cells of the wrong shape: {bad}"


