"""IPA derived from a sourced vocalisation (src/vocalised.py; ruled 2026-10-20 by Jens Nordmark (@nordmarj),
the PCGN factfile route adopted 2026-10-21 by Jens Nordmark (@nordmarj) on its measured rate).

The regression is the measurement itself, as in tests/test_g2p.py: every sourced Arabic IPA a source
vowels, frozen with its vowelled form in `tests/vocalised_pairs.tsv`, must keep matching at least as often
as when it was measured."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from src import vocalised as v

PAIRS = Path(__file__).with_name("vocalised_pairs.tsv")
#: source -> exact matches on the frozen pairs when they were measured (2026-10-21), all pairs and the
#: pairs whose sourced IPA is itself Standard Arabic. The factfile route was adopted on these
#: (2026-10-21, Jens Nordmark (@nordmarj)): a rule change that lowers either fails here. The Standard
#: counts were restated 2026-10-22 (ruled by Jens Nordmark (@nordmarj)) when `dialect_marked` stopped
#: reading /dʒ/ as a dialect sign: 121 of 137 and 32 of 39, from 108 of 122 and 29 of 36.
EXACT_AT_MEASUREMENT: dict[str, int] = {"pcgn": 121, "arwiki": 32}
EXACT_STANDARD_AT_MEASUREMENT: dict[str, int] = {"pcgn": 121, "arwiki": 32}


def _pairs():
    with PAIRS.open(encoding="utf-8", newline="") as fh:
        rows = [r for r in csv.reader(fh, delimiter="\t") if r and not r[0].startswith("#")]
    return [dict(zip(rows[0], r)) for r in rows[1:]]


def _measure(standard_only: bool = False):
    uniq = {}
    for p in _pairs():
        if standard_only and v.dialect_marked(p["sourced"]):
            continue
        form = v.Vowelled(p["source"], p["vowelled"], p["script"], p["cite"], "", p["whole"], p["whole_script"])
        uniq[(p["source"], p["name"], p["sourced"])] = any(v.matches(p["sourced"], x) for x in form.ipas())
    out = {}
    for (src, _, _), ok in uniq.items():
        hit, n = out.get(src, (0, 0))
        out[src] = (hit + ok, n + 1)
    return out


@pytest.mark.skipif(not PAIRS.exists(), reason="no frozen pairs")
def test_no_source_matches_fewer_sourced_names_than_when_measured():
    measured = _measure()
    for src, floor in EXACT_AT_MEASUREMENT.items():
        hit, n = measured[src]
        assert hit >= floor, f"{src}: {hit} of {n} exact, {floor} when measured"


@pytest.mark.skipif(not PAIRS.exists(), reason="no frozen pairs")
def test_measured_is_what_the_why_quotes():
    measured = _measure()
    for src, (rate, n) in v.MEASURED.items():
        hit, total = measured[src]
        assert total == n
        assert f"{round(100 * EXACT_AT_MEASUREMENT[src] / n)}%" == rate


@pytest.mark.skipif(not PAIRS.exists(), reason="no frozen pairs")
def test_the_standard_arabic_rate_holds_and_is_what_the_why_quotes():
    measured = _measure(standard_only=True)
    for src, (rate, n) in v.MEASURED_STANDARD.items():
        hit, total = measured[src]
        assert total == n
        assert hit >= EXACT_STANDARD_AT_MEASUREMENT[src], f"{src}: {hit} of {n}"
        assert f"{round(100 * EXACT_STANDARD_AT_MEASUREMENT[src] / n)}%" == rate


def test_the_fill_reads_the_factfile_only_and_leaves_algeria_out():
    assert v.FILL_SOURCES == ("pcgn",)
    assert "DZA" in v.EXCLUDED_COUNTRIES
    w = {"source": "pcgn", "form": "An Najaf", "cite": "web:x", "label": "", "dropped": False}
    why = v.why_text(w, "2026-10-21")
    assert "88% exact on the 137" in why and "69% on all 175" in why and "adopted 2026-10-21" in why


# --- the vowelled script --------------------------------------------------------------------------

@pytest.mark.parametrize("form,ipa", [
    ("عَمَّان", "/ʕamˈmaːn/"),                     # shadda doubles; final superheavy stressed
    ("الإسْكَنْدَرِيَّة", "/alʔiskandaˈrijja/"),     # the nisba -iyya; tā' marbūṭa pausal -a
    ("الدَّوْحَة", "/adˈdawħa/"),                   # the article assimilated to a sun letter; a diphthong
    ("ٱلْكُوَيْتُ", "/alkuˈwajt/"),                 # alef wasla; the case ending dropped in pausa
    ("المَغْرِبُ", "/alˈmaɣrib/"),                  # a heavy penult
    ("طَرَابُلُس", "/tˤaˈraːbulus/"),               # the antepenult
    ("حَمَاة", "/ħaˈmaː/"),                         # -āh closes the last syllable
    ("محافظة كَرْبَلَاء", "/karbaˈlaːʔ/"),           # the type word the card keeps is not pronounced
    ("تَعِزّ", "/taˈʕizz/"),                         # a final geminate kept, the syllable superheavy
])
def test_from_vowelled(form, ipa):
    assert v.derive_vowelled(form) == ipa


@pytest.mark.parametrize("form,full", [
    ("عَمَّان", True), ("كَسَلَا", True), ("وِلَايَةُ التَّرَارِزَةِ", True),
    ("المحرّق", False),                              # only a shadda: partly marked is no answer
    ("بَنغازي", False),                              # a sukun left out is a vowel left out
    ("انْجَمِينا", False),                            # an initial alif with no vowel
    ("الدقهلية", False),
])
def test_fully_marked(form, full):
    assert v.fully_marked(v.less_type_word(form)[0]) is full


def test_construct_before_an_indefinite_noun_only():
    assert v.from_vowelled("مَدِينَة الكُوَيْت").split()[0].endswith("t")     # idafa: an indefinite first term
    assert v.from_vowelled("جُمْهُورِيَّة تَشَاد").split()[0].endswith("t")
    assert not v.from_vowelled("المَدِينَة المُنَوَّرَة").split()[0].endswith("t")  # noun and adjective


# --- the BGN/PCGN romanisation --------------------------------------------------------------------

@pytest.mark.parametrize("rom,script,ipa", [
    ("Ad Daqahlīyah", "الدقهلية", "/addaqahˈlijja/"),
    ("Al Baḩr al Aḩmar", "البحر الاحمر", "/alˈbaħr alˈʔaħmar/"),   # hamza after the article
    ("Al Fayyūm", "الفيوم", "/alfajˈjuːm/"),
    ("Al Manşūrah", "المنصورة", "/almanˈsˤuːra/"),
    ("Al Qāhirah", "القاهرة", "/alˈqaːhira/"),
    ("Aswān", "أسوان", "/ʔasˈwaːn/"),
    ("Şan‘ā’", "صنعاء", "/sˤanˈʕaːʔ/"),
    ("Dimashq", "دمشق", "/diˈmaʃq/"),
    ("Al Karak", "الكرك", "/alˈkarak/"),             # the article never takes the stress
    ("Al Jabal al Akhḑar", "الجبل الأخضر", "/alˈdʒabal alˈʔaxdˤar/"),
])
def test_from_romanisation(rom, script, ipa):
    assert v.derive_romanised(rom, script) == ipa


def test_a_written_h_is_kept_where_the_script_writes_ha():
    assert v.from_romanisation("Allāh", "الله").endswith("h")
    assert not v.from_romanisation("Ţubrah", "طبرة").endswith("h")


def test_a_letter_the_system_does_not_write_is_refused():
    with pytest.raises(ValueError):
        v.from_romanisation("Ñandú", "")


@pytest.mark.parametrize("rom", [
    "Beyrouth",          # a French conventional form, not BGN/PCGN: e and o are no Arabic vowels
    "Ash Shlaf",         # a Maghrebi initial cluster: no Standard Arabic word opens on two consonants
    "Skīkdah",
    "Dumyā ţ",           # a word split in the PDF's text layer
])
def test_forms_the_rule_cannot_read_are_refused(rom):
    with pytest.raises(ValueError):
        v.from_romanisation(rom, "")


def test_the_long_form_is_a_second_variant():
    form = v.Vowelled("pcgn", "Dhī Qār", "ذي قار", "web:x", "", "Muḩāfaz̧at Dhī Qār", "محافظة ذي قار")
    assert v.matches("[muħaːfaðˤat ðiː qaːr]", form.ipas()[1])
    assert not v.matches("[muħaːfaðˤat ðiː qaːr]", form.ipas()[0])


def test_persian_is_measured_only():
    assert v.persian_from_romanisation("Khorāsān-e Raẕavī") == "xorɒːˈsɒːne ræzæˈviː"
    assert v.persian_matches("[ʔiː.lɒːm]", "/ʔiːˈlɒːm/")


# --- the checks -----------------------------------------------------------------------------------

def test_skeleton_ignores_marks_presentation_forms_and_alef_hamza():
    assert v.skeleton("ﺍﻟﺪﺍﺧﻠﻴﺔ") == v.skeleton("الدَّاخِلِيَّة") == "الداخلية"
    assert v.skeleton("الأحمر") == v.skeleton("الاحمر")


def test_less_type_word():
    assert v.less_type_word("محافظة الدقهلية") == ("الدقهلية", "محافظة")
    assert v.less_type_word("ولاية عنابة") == ("عنابة", "ولاية")
    assert v.less_type_word("عمان") == ("عمان", "")


@pytest.mark.parametrize("sourced,derived,ok", [
    ("[ʕam.maːn]", "/ʕamˈmaːn/", True),               # stress unmarked in the source: phonemes only
    ("[ar.riˈjaːdˤ]", "/arriˈjaːdˤ/", True),
    ("[ˈmæɾsæ mɑtˤˈɾuːħ]", "/ˈmarsaː matˤˈruːħ/", True),   # allophones, the tap, pausal final length
    ("[ħaˈmaː]", "/ˈħamaː/", False),                   # a stress the source marks must agree
    ("/al.ɡa.sˤiːm/", "/alqaˈsˤiːm/", False),          # a dialect's ɡ for q is an error, not a fold
    ("[elˈmenjæ]", "/alˈminjaː/", False),
])
def test_matches(sourced, derived, ok):
    assert v.matches(sourced, derived) is ok


def test_dialect_marked():
    assert v.dialect_marked("[elˈɡiːzæ]")
    assert v.dialect_marked("[ˈnɛːbɪl]")
    assert not v.dialect_marked("[ar.riˈjaːdˤ]")
    assert not v.dialect_marked("[nad͡ʒ.raːn]")          # the Standard jīm is not a dialect's ʒ
    assert not v.dialect_marked("[al.d͡ʒazaːʔir]")
    assert v.dialect_marked("[ʒazaːjir]")
