"""IPA derived from a sourced vocalisation of an Arabic-script name (ruled 2026-10-20 by Jens Nordmark (@nordmarj)).

Arabic script leaves its short vowels and its doubled consonants unwritten, so no rule derives a
pronunciation from `placeOri` alone (src/g2p.py refused it on 2026-10-19). The ruling of 2026-10-20 lets
an Arabic-script name take IPA derived by rule from a **sourced vowelled form** of the same name. Two
sources count, each joined to a card on codes, never on a name:

- **(a) the PCGN Toponymic Factfile**: the BGN/PCGN romanisation printed beside the Arabic script
  (`Ad Daqahlīyah` beside `الدقهلية`), from the factfile's row for the card's ISO 3166-2 code
  (`data/pcgn/adm1.tsv`, extracted by :mod:`src.pcgn`, cited ``web:<sha16>``). BGN/PCGN writes the
  short and long vowels, a doubled consonant doubled, the assimilated article (`Ash Sharqīyah`) and
  `īy` for the doubled `yā'` of the nisba (`-iyya`).
- **(b) a fully vowel-marked subject in the stored Arabic Wikipedia page** the card's Wikidata sitelink
  names (`data/wikipedia/index.tsv`; the capital's page through `followup_index.tsv`), cited
  ``wiki:ar:<pageid>@<revid>``: a bold form in the lead whose letters are the card's name and in which
  every short vowel is written (:func:`fully_marked`). A partly marked form (`المحرّق`) is no answer.

Either way **the source's letters must be the card's**: the vowelled form is used only where its
consonantal skeleton (:func:`skeleton`) is the card's half less the type word it keeps - a check that
the vocalisation is of the name the card shows, never a join.

The rule (:func:`from_romanisation`, :func:`from_vowelled`) writes **Modern Standard Arabic,
phonemic, in slashes**, as src/g2p.py does: `/ad.daqahˈlijja/` is written `/addaqahˈlijja/` (no
syllable dots), the pausal form (no case ending; `tā' marbūṭa` is `-a`, `-at` only before a following
genitive noun without the article), the article assimilated before a sun letter, hamzat al-wasl
unwritten, `ج` /d͡ʒ/, `ق` /q/, the emphatics with `ˤ`. Stress by the standard rule: a final superheavy
syllable (CVVC, CVCC), else a heavy penult (CVV, CVC), else the antepenult. The type word the card
keeps (`محافظة`, `ولاية` ...) is left out (ruled 2026-09-15).

**Measured before use** against every sourced Arabic IPA in `regions.tsv` (:func:`measure`; frozen in
`tests/vocalised_pairs.tsv`, held from below by `tests/test_vocalised.py`).

**Adopted 2026-10-21 by Jens Nordmark (@nordmarj): the factfile route only, Standard Arabic the target,
Algeria left out.** The fill reads only :data:`FILL_SOURCES` (the page route stays measured, switched
off), and never a country :data:`EXCLUDED_COUNTRIES` names (Algeria: its factfile's romanisations partly
write the local pronunciation). A written cell's `#why` quotes both rates of :data:`MEASURED` and
:data:`MEASURED_STANDARD`; it is recorded in `imported.tsv`, never checked, and a sourced IPA replaces it.

    uv run python -m src.vocalised --measure                 # reports/vocalised_measure.json, offline
    uv run python -m src.vocalised --freeze                  # tests/vocalised_pairs.tsv from the measurement
    uv run geo-deck --config config.toml --fill-ipa-vocalised [--apply]
"""

from __future__ import annotations

import argparse
import collections
import csv
import io
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from . import judgements as _judgements
from . import datasets

NOTES = datasets.resolve("assets/notes/regions.tsv")
WIKI = datasets.path("wikipedia")
PCGN_TABLE = datasets.path("pcgn/adm1.tsv")
PAIRS = Path("tests/vocalised_pairs.tsv")
REPORT = Path("reports/vocalised_measure.json")

LANGUAGE = "Arabic"

#: source -> (exact-match rate, sourced names measured on), unique (name, IPA) pairs, from
#: `tests/vocalised_pairs.tsv` on 2026-10-21. The `#why` of a written cell quotes it, and
#: `tests/test_vocalised.py` holds the count from below.
MEASURED: dict[str, tuple[str, int]] = {
    "pcgn": ("69%", 175),     # 121 exact
    "arwiki": ("58%", 55),    # 32
}
#: The same on the pairs whose sourced IPA is itself Standard Arabic (:func:`dialect_marked` false): the
#: rate of the target the rule writes. On the pairs whose source writes a spoken dialect (Egyptian above
#: all) neither route matches one (the factfile 0 of 38, the page 0 of 16). Measured with
#: :func:`dialect_marked` reading the Standard /dʒ/ as no dialect's `ʒ` (ruled 2026-10-22 by Jens Nordmark
#: (@nordmarj)).
MEASURED_STANDARD: dict[str, tuple[str, int]] = {
    "pcgn": ("88%", 137),     # 121 exact
    "arwiki": ("82%", 39),    # 32
}

#: The sources the fill reads (adopted 2026-10-21 by Jens Nordmark (@nordmarj): the factfile route only).
FILL_SOURCES = ("pcgn",)

#: alpha-3 -> why the fill writes nothing there (ruled 2026-10-21 by Jens Nordmark (@nordmarj)).
# The rows: assets/notes/card_rulings.tsv, rows `ipa-vocalised-excluded`.
EXCLUDED_COUNTRIES: dict[str, str] = _judgements.loaded()['vocalised.EXCLUDED_COUNTRIES']

# --- the script ----------------------------------------------------------------------------------

FATHA, DAMMA, KASRA = "َ", "ُ", "ِ"
FATHATAN, DAMMATAN, KASRATAN = "ً", "ٌ", "ٍ"
SHADDA, SUKUN, DAGGER_ALEF = "ّ", "ْ", "ٰ"
MADDA, HAMZA_ABOVE, HAMZA_BELOW = "ٓ", "ٔ", "ٕ"
TATWEEL = "ـ"
VOWEL_OF = {FATHA: "a", DAMMA: "u", KASRA: "i"}
TANWIN = {FATHATAN: "a", DAMMATAN: "u", KASRATAN: "i"}
MARKS = set(VOWEL_OF) | set(TANWIN) | {SHADDA, SUKUN, DAGGER_ALEF, MADDA, HAMZA_ABOVE, HAMZA_BELOW, "ٖ", "ٗ"}

CONSONANT = {
    "ب": "b", "ت": "t", "ث": "θ", "ج": "dʒ", "ح": "ħ", "خ": "x", "د": "d", "ذ": "ð", "ر": "r", "ز": "z",
    "س": "s", "ش": "ʃ", "ص": "sˤ", "ض": "dˤ", "ط": "tˤ", "ظ": "ðˤ", "ع": "ʕ", "غ": "ɣ", "ف": "f", "ق": "q",
    "ك": "k", "ل": "l", "م": "m", "ن": "n", "ه": "h", "و": "w", "ي": "j", "ء": "ʔ", "أ": "ʔ", "إ": "ʔ",
    "ؤ": "ʔ", "ئ": "ʔ", "پ": "p", "چ": "tʃ", "ڤ": "v", "گ": "ɡ", "ڨ": "ɡ",
}
SUN = set("تثدذرزسشصضطظلن")

# Type words a card keeps before an Arabic name (src/wiktionary.py's, in Arabic script).
TYPE_WORDS = ("محافظة", "ولاية", "منطقة", "إقليم", "شعبية", "بلدية", "إمارة", "جهة", "مديرية", "لواء", "قضاء",
              "عمالة", "دائرة", "مقاطعة")


def _nfkc(text: str) -> str:
    """Presentation forms (Oman's factfile) to letters; tatweel, directional marks and stray spaces out."""
    text = unicodedata.normalize("NFKC", text or "")
    text = re.sub("[ـ‌‍‎‏‪-‮⁦-⁩]", "", text)
    return " ".join(text.split())


def skeleton(text: str) -> str:
    """The letters of an Arabic-script name, vowel marks off: what two spellings of one name share.
    Alef-hamza forms are one alef, `ى` and Persian `ی` one `ي`, Persian `ک` one `ك`."""
    text = _nfkc(text)
    text = "".join(ch for ch in unicodedata.normalize("NFD", text) if ch not in MARKS)
    text = unicodedata.normalize("NFC", text)
    for a in "أإآٱ":
        text = text.replace(a, "ا")
    return text.replace("ى", "ي").replace("ی", "ي").replace("ک", "ك")


def is_arabic(text: str) -> bool:
    return any("؀" <= ch <= "ۿ" for ch in text or "")


def less_type_word(name: str) -> tuple[str, str]:
    """``(the name the IPA pronounces, the type word taken off)``. A trailing qualifier goes too."""
    out = re.sub(r"\s*\([^)]*\)\s*$", "", _nfkc(name))
    first, _, rest = out.partition(" ")
    if rest and skeleton(first) in {skeleton(w) for w in TYPE_WORDS}:
        return rest.strip(), first
    return out, ""


def _units(word: str) -> list[tuple[str, set[str]]]:
    """``[(letter, marks)]``: each letter with the marks written on it."""
    out: list[tuple[str, set[str]]] = []
    for ch in unicodedata.normalize("NFD", _nfkc(word)):
        if ch in MARKS:
            if out:
                out[-1][1].add(ch)
        else:
            out.append((ch, set()))
    # NFD splits آ into ا + madda and أ into ا + hamza: put them back as the one letter
    fixed: list[tuple[str, set[str]]] = []
    for letter, marks in out:
        if letter == "ا" and MADDA in marks:
            letter = "آ"
        elif letter == "ا" and HAMZA_ABOVE in marks:
            letter = "أ"
        elif letter == "ا" and HAMZA_BELOW in marks:
            letter = "إ"
        elif letter == "و" and HAMZA_ABOVE in marks:
            letter = "ؤ"
        elif letter == "ي" and HAMZA_ABOVE in marks:
            letter = "ئ"
        fixed.append((letter, marks - {MADDA, HAMZA_ABOVE, HAMZA_BELOW}))
    return fixed


def _vowel(marks: set[str]) -> str:
    for m, v in VOWEL_OF.items():
        if m in marks:
            return v
    return ""


def _article(units) -> int:
    """How many units the article takes (``ال``/``ٱل`` and nothing between), 0 where there is none."""
    if len(units) > 3 and units[0][0] in "اٱ" and units[1][0] == "ل" and _vowel(units[1][1]) == "":
        return 2
    return 0


@dataclass
class Reading:
    """What the vowel marks of one word left unsaid: an empty list is a fully marked word."""
    unmarked: list[str] = field(default_factory=list)


def fully_marked(text: str) -> bool:
    """True where every short vowel of ``text`` is written: every letter carries a vowel, a sukun or a
    shadda with its vowel, except the article's alef and lām, a long-vowel letter (ا ى; و and ي after the
    matching vowel), `ة`, and the last letter of a word (whose case vowel the pausal form drops). A
    fatha before a long alif is implied by the alif. `إ` writes its own kasra."""
    words = [w for w in _nfkc(text).split() if w]
    if not words or not any(any(m in MARKS for m in w) for w in words):
        return False
    return all(not _word(w)[1].unmarked for w in words)


def _word(word: str, construct: bool = False) -> tuple[list[str], Reading]:
    """One vowelled word as phoneme tokens (pausal), and what was unmarked."""
    units = _units(word)
    reading = Reading()
    toks: list[str] = []
    k = _article(units)
    if k:
        nxt = units[k][0] if k < len(units) else ""
        toks.append("a")
        if nxt not in SUN:
            toks.append("l")
        elif SHADDA not in units[k][1]:
            toks.append(CONSONANT.get(nxt, nxt))          # the doubling the article's assimilation writes
    last = len(units) - 1
    for i in range(k, len(units)):
        letter, marks = units[i]
        v = _vowel(marks)
        prev_v = toks[-1] if toks and toks[-1] in ("a", "i", "u") else ""
        nxt = units[i + 1][0] if i < last else ""
        if letter in "اٱ":
            if i == 0:                                     # hamzat al-wasl without the article
                if v:
                    toks.append(v)
                else:
                    reading.unmarked.append(letter)
                continue
            if prev_v == "a":
                toks[-1] = "aː"
            elif toks and toks[-1] not in ("aː", "iː", "uː") and not prev_v:
                toks.append("aː")                          # the fatha the alif implies
            elif prev_v:
                toks[-1] = "aː"                            # a written kasra/damma before alif: trust the alif
            continue
        if letter == "آ":
            toks += ["ʔ", "aː"]
            continue
        if letter == "ى":
            if prev_v in ("a", ""):
                if prev_v:
                    toks[-1] = "aː"
                else:
                    toks.append("aː")
            else:
                toks[-1] = prev_v + "ː"
            continue
        if letter == DAGGER_ALEF:
            continue
        if letter == "ة":
            if i != last:
                reading.unmarked.append(letter)
            if toks and toks[-1] == "aː":
                toks.append("t" if construct else PAUSAL_H)  # -āh: Ḥamāh, stressed as a closed syllable
                continue
            if not prev_v and toks:
                toks.append("a")                           # the fatha before tā' marbūṭa
            if construct:
                toks.append("t")
            continue
        if letter in ("و", "ي") and not v and SHADDA not in marks and prev_v == {"و": "u", "ي": "i"}[letter]:
            toks[-1] = prev_v + "ː"                        # a long vowel
            continue
        c = CONSONANT.get(letter)
        if c is None:
            continue
        if letter == "إ" and not v:
            v = "i"
        if letter == "أ" and not v and i == 0 and not marks:
            reading.unmarked.append(letter)
        toks.append(c)
        if SHADDA in marks:
            toks.append(c)                                 # a final geminate is kept (تَعِزّ ta.ʕizz)
        if i == last:
            continue                                       # the pausal form drops the case vowel
        if v:
            toks.append(v)
        elif SUKUN in marks:
            pass
        elif letter in ("و", "ي") and prev_v == "a":
            pass                                           # a diphthong: aw, aj
        elif nxt in "اى" or (nxt == "ة" and i + 1 == last):
            pass                                           # the alif or tā' marbūṭa writes the vowel
        else:
            reading.unmarked.append(letter)
    for k2 in range(len(toks) - 1):                        # `ii`/`uu` from a vowel and its own letter
        if toks[k2] in ("i", "u") and toks[k2 + 1] == toks[k2] + "ː":
            toks[k2] = ""
    return [t for t in toks if t], reading


def from_vowelled(text: str) -> str:
    """The IPA of a fully vowel-marked Arabic name, without slashes. A word ending in `ة` is in
    construct (`-at`) only where it has no article and another word follows."""
    words = [w for w in _nfkc(text).split() if w]
    out = []
    for n, w in enumerate(words):
        construct = w.endswith("ة") and not _article(_units(w)) and n + 1 < len(words)
        toks, _ = _word(w, construct)
        out.append(_stressed(toks, article=bool(_article(_units(w)))))
    return " ".join(out)


# --- BGN/PCGN romanisation ------------------------------------------------------------------------

ARTICLES = {"al", "ad", "adh", "ar", "az", "as", "ash", "aş", "aḑ", "aţ", "az̧", "at", "ath", "an", "el"}
_ROM = {
    "kh": "x", "gh": "ɣ", "sh": "ʃ", "th": "θ", "dh": "ð", "ḩ": "ħ", "ḥ": "ħ", "ş": "sˤ", "ṣ": "sˤ",
    "ḑ": "dˤ", "ḍ": "dˤ", "ţ": "tˤ", "ṭ": "tˤ", "z̧": "ðˤ", "ẓ": "ðˤ", "j": "dʒ", "y": "j", "ā": "aː", "á": "aː",
    "ī": "iː", "ū": "uː", "ʔ": "ʔ", "ʕ": "ʕ", "b": "b", "t": "t", "d": "d", "r": "r", "z": "z", "s": "s",
    "f": "f", "q": "q", "k": "k", "l": "l", "m": "m", "n": "n", "h": "h", "w": "w", "a": "a", "i": "i",
    "u": "u", "g": "ɡ", "v": "v", "p": "p", "ș": "sˤ", "ț": "tˤ",
}
_ROM_KEYS = sorted(_ROM, key=len, reverse=True)


def _rom_clean(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "")
    text = re.sub(r"\([^)]*\)", " ", text)
    text = re.sub(r"(?<=[^\W\d_])\d+\b", "", text)          # a footnote marker glued to a word
    text = text.replace("ʼ", "ʔ").replace("’", "ʔ").replace("'", "ʔ").replace("ʾ", "ʔ")
    text = text.replace("ʻ", "ʕ").replace("‘", "ʕ").replace("`", "ʕ").replace("ʿ", "ʕ")
    return " ".join(text.replace("-", " ").split())


def _rom_word(word: str) -> list[str]:
    w = word.lower().replace("·", "|")
    if re.search(r"[eoéèêô]", w):
        raise ValueError(f"not a BGN/PCGN Arabic romanisation (e/o): {word!r}")
    w = re.sub("īy(?=[aāiīuū])", "iyy", w)                  # the nisba's doubled yā': -iyya
    w = re.sub("ūw(?=[aāiīuū])", "uww", w)
    toks: list[str] = []
    i = 0
    while i < len(w):
        if w[i] == "|":
            i += 1
            continue
        for key in _ROM_KEYS:
            if w.startswith(key, i):
                toks.extend(_ROM[key].split())
                i += len(key)
                break
        else:
            raise ValueError(f"no rule for {w[i]!r} in {word!r}")
    return toks


def from_romanisation(romanised: str, script: str = "") -> str:
    """The IPA of a BGN/PCGN romanisation, without slashes. ``script`` (the Arabic beside it) tells a
    final `-ah` that is `tā' marbūṭa` (pausal `-a`) from a written `ه`; without it every `-ah` is taken as
    `tā' marbūṭa`. Raises ValueError on a letter the system does not write."""
    words = _rom_clean(romanised).split()
    script_words = _nfkc(script).split() if script else []
    out: list[list[str]] = []
    articled: list[bool] = []
    pending: list[str] = []
    for n, w in enumerate(words):
        low = w.lower()
        if low in ARTICLES and n + 1 < len(words):
            pending = _rom_word(low)
            continue
        toks = _rom_word(low)
        if not any(t in ("a", "aː", "i", "iː", "u", "uː") for t in toks):
            raise ValueError(f"a word with no vowel (a word split in the text layer?): {w!r}")
        if len(toks) > 1 and toks[0] not in _VOWELS and toks[1] not in _VOWELS and toks[0] != toks[1]:
            # Standard Arabic opens no word on two consonants: `Ash Shlaf`, `Skīkdah` write a Maghrebi
            # pronunciation, which the Standard Arabic stress rule would misplace
            raise ValueError(f"an initial consonant cluster, not Standard Arabic: {w!r}")
        if toks and toks[0] in ("a", "aː", "i", "iː", "u", "uː"):
            toks = ["ʔ"] + toks                            # an Arabic word opens on a consonant
        articled.append(bool(pending))
        toks = pending + toks
        pending = []
        out.append(toks)
    if script_words and len(script_words) != len(out):
        script_words = []
    for n, toks in enumerate(out):
        marbuta = (script_words[n].endswith("ة") if script_words else True)
        if len(toks) >= 2 and toks[-1] == "h" and toks[-2] == "a" and marbuta:
            toks.pop()
        elif len(toks) >= 2 and toks[-1] == "h" and toks[-2] == "aː" and marbuta:
            toks[-1] = PAUSAL_H
    return " ".join(_stressed(t, article=a) for t, a in zip(out, articled))


# --- stress ----------------------------------------------------------------------------------------

_VOWELS = ("a", "i", "u", "e", "o", "aː", "iː", "uː", "eː", "oː")
PAUSAL_H = "H"      # the tā' marbūṭa after ā in pausa (Ḥamāh): it closes the syllable but is not written


def _stressed(toks: list[str], article: bool = False) -> str:
    """``ˈ`` before the stressed syllable's onset: a final superheavy syllable, else a heavy penult, else
    the antepenult (a two-syllable word: the penult). Arabic syllables open on one consonant. The
    article is a proclitic and never takes the stress: where the rule lands on it, the next syllable does
    (`al-Karak` /alˈkarak/, not /ˈalkarak/)."""
    nuclei = [i for i, t in enumerate(toks) if t in _VOWELS]
    if not nuclei:
        return "".join(t for t in toks if t != PAUSAL_H)
    syl = []
    for n, i in enumerate(nuclei):
        end = nuclei[n + 1] - 1 if n + 1 < len(nuclei) else len(toks)   # exclusive; the next onset excluded
        coda = toks[i + 1:end]
        long = toks[i].endswith("ː")
        syl.append((i, len(coda) + (1 if long else 0)))
    if len(syl) == 1:
        target = 0
    elif syl[-1][1] >= 2:
        target = len(syl) - 1
    elif syl[-2][1] >= 1 or len(syl) == 2:
        target = len(syl) - 2
    else:
        target = len(syl) - 3
    if article and target == 0 and len(syl) > 1:
        target = 1
    if len(syl) == 1:
        return "".join(t for t in toks if t != PAUSAL_H)
    i = syl[target][0]
    onset = i - 1 if i > 0 and toks[i - 1] not in _VOWELS else i
    return ("".join(toks[:onset]) + "ˈ" + "".join(toks[onset:])).replace(PAUSAL_H, "")


def derive_vowelled(name: str) -> str:
    return f"/{from_vowelled(less_type_word(name)[0])}/"


def derive_romanised(romanised: str, script: str = "") -> str:
    return f"/{from_romanisation(romanised, script)}/"


# --- comparing: what "exact" means for Arabic ------------------------------------------------------
#
# As src/g2p.py's measurement: both sides normalised alike, phonemes and the stress of every word the
# source marks. Arabic's own folds: the vowel allophones of /a i u/ (æ ɑ ä ɐ ʌ, ɪ, ʊ) fold to the
# phoneme, but e/ɛ and o/ɔ stay (no MSA phoneme: a dialect's imāla or monophthong, counted as an error);
# velarised l (ɫ, lˤ in Allāh) is l; ˠ and ̴ are ˤ; a word-initial glottal stop before a vowel is
# optional (hamzat al-wasl: sources write it or not); dental and aspiration marks go.

_AR_VOWEL_FOLD = {"æ": "a", "ɑ": "a", "ä": "a", "ɐ": "a", "ʌ": "a", "ɒ": "a", "ɪ": "i", "ʊ": "u", "ɛ": "e", "ɔ": "o",
                  "ɨ": "i", "ə": "a", "ɾ": "r", "ɹ": "r"}


def _norm(s: str, keep_words: bool = False) -> str:
    from . import g2p

    s = unicodedata.normalize("NFD", s)
    s = s.replace("ˠ", "ˤ").replace("̴", "ˤ").replace("ɫ", "lˤ").replace("ʶ", "ˤ")
    s = s.replace("'", "ˈ").replace(":", "ː").replace("g", "ɡ").replace("ʤ", "dʒ").replace("ʧ", "tʃ")
    s = s.replace("͡", "").replace("͜", "")
    s = s.replace("lˤ", "l")
    s = "".join(ch for ch in s if ch not in g2p._DROP or ch in "ˤ")
    for a, b in _AR_VOWEL_FOLD.items():
        s = s.replace(a, b)
    s = re.sub(r"[\s\-‿_]+", "#", s)
    s = re.sub(r"[\.‖|]", "", s)
    s = re.sub(r"(^|#)([ˈˌ]?)ʔ(?=[aeiou])", r"\1\2", s)    # hamzat al-wasl, written or not
    s = s.replace("j", "i").replace("w", "u")
    s = re.sub(r"([aiu])ː(?=#|$)", r"\1", s)              # a word-final long vowel: sources split on pausal length
    s = unicodedata.normalize("NFC", s)
    s = re.sub(r"([^#ˈˌ])([ˈˌ]?)\1", r"\1ː\2", s)           # a doubled consonant is a long one
    s = s.replace("ːː", "ː")
    s = re.sub(r"([^aiueoː#ˈˌ]ˤ?)ː(?=#|$)", r"\1", s)       # so is a word-final geminate (al-ʔurdun, ta.ʕizz)
    return s if keep_words else s.replace("#", "")


def matches(sourced: str, derived: str) -> bool:
    """True where ``derived`` has the phonemes of one of ``sourced``'s variants and its stress in every
    word the source marks stress."""
    from . import g2p

    dseg, dp, ds, run_word = g2p._split(_norm(derived.strip("/[]"), keep_words=True))
    for v in g2p._variants(sourced):
        sseg, sp, ss, _ = g2p._split(_norm(v))
        if sseg == dseg and g2p._stress_agrees(sp, ss, dp, ds, run_word):
            return True
    return False


def error_kind(sourced: str, derived: str) -> str:
    """Why a pair fails, for the report: `stress` (the phonemes agree), `length` (only vowel or
    consonant length differs), `vowel` (the consonants agree), else `consonant`."""
    from . import g2p

    d = g2p._split(_norm(derived.strip("/[]")))[0]
    seg = [g2p._split(_norm(v))[0] for v in g2p._variants(sourced)]
    if d in seg:
        return "stress"
    if any(d.replace("ː", "") == x.replace("ː", "") for x in seg):
        return "length"
    def consonants(x: str) -> str:
        return re.sub(r"[aiueoː]", "", x)
    if any(consonants(d) == consonants(x) for x in seg):
        return "vowel"
    return "consonant"


def dialect_marked(sourced: str) -> bool:
    """True where the sourced IPA itself shows a spoken dialect rather than Modern Standard Arabic: a
    mid vowel (e, o: imāla, a monophthong), `ɡ` or `ʒ` (Egyptian, Maghrebi ج; Gulf ق), the article as
    `el`/`il`. The derived IPA is Standard Arabic, so these pairs measure the source's dialect. The
    Standard jīm /dʒ/ is not a dialect's `ʒ` (ruled 2026-10-22 by Jens Nordmark (@nordmarj): read as `ʒ`, it
    counts 18 Standard pairs - Jerash, Najran, Al Jawf, Algiers - as dialect)."""
    from . import g2p

    for v in g2p._variants(sourced):
        n = _norm(v, keep_words=True).replace("dʒ", "J")
        if re.search(r"[eoɡʒ]", n) or re.search(r"(^|#)[ˈˌ]?[ei]l", n):
            return True
    return False


# --- the sources, joined on codes ------------------------------------------------------------------

REGIONS = {
    "Maghreb": {"DZA", "MAR", "TUN", "LBY", "MRT", "ESH", "XSH"},
    "Gulf": {"SAU", "ARE", "KWT", "QAT", "BHR", "OMN"},
    "Egypt and Sudan": {"EGY", "SDN"},
    "Levant": {"SYR", "LBN", "JOR", "PSE", "ISR"},
    "Iraq": {"IRQ"},
    "Yemen": {"YEM"},
}


def region_of(country: str) -> str:
    for name, members in REGIONS.items():
        if country in members:
            return name
    return "other"


def _read_tsv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with io.open(path, encoding="utf-8-sig", newline="") as fh:
        rows = [r for r in csv.reader(fh, delimiter="\t") if r and not r[0].startswith("#")]
    if not rows:
        return []
    return [dict(zip(rows[0], r + [""] * (len(rows[0]) - len(r)))) for r in rows[1:]]


@dataclass(frozen=True)
class Vowelled:
    """One sourced vowelled form for a card's name: the form, how it was read, and its cite."""
    source: str          # pcgn | arwiki
    form: str            # the romanisation (pcgn) or the vowel-marked Arabic (arwiki)
    script: str          # the Arabic letters the form is of
    cite: str
    note: str = ""
    whole: str = ""      # the same source's form with the type word, where the card's half carries one
    whole_script: str = ""

    def ipa(self) -> str:
        if self.source == "pcgn":
            return derive_romanised(self.form, self.script)
        return f"/{from_vowelled(self.form)}/"

    def ipas(self) -> list[str]:
        """The IPA, and the IPA with the type word pronounced: a source may pronounce it (`muħaːfaðˤat
        ðiː qaːr`), and the measurement tries both, as tests/test_g2p.py does."""
        out = [self.ipa()]
        if self.whole and self.source == "pcgn":
            try:
                out.append(derive_romanised(self.whole, self.whole_script))
            except ValueError:
                pass
        return out


def _wikitext(path: Path) -> tuple[str, str]:
    try:
        rec = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "", ""
    return rec.get("wikitext", ""), f"wiki:ar:{rec.get('pageid')}@{rec.get('revid')}"


def lead_bolds(wikitext: str) -> list[str]:
    """The bold forms of a page's lead (before its first section), links and references taken off."""
    lead = re.split(r"\n==[^=]", wikitext, maxsplit=1)[0]
    lead = re.sub(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>", "", lead, flags=re.S)
    out = []
    for b in re.findall(r"'''(.+?)'''", lead):
        b = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", b)
        b = re.sub(r"<[^>]+>|\{\{[^{}]*\}\}", "", b)
        b = _nfkc(b)
        if b:
            out.append(b)
    return out


class Sources:
    """The two vowelled sources, read once: the Arabic Wikipedia pages by code (region) and by scope
    (capital), and the factfile rows by the card codes their ISO 3166-2 code joins to."""

    def __init__(self, wiki: Path = WIKI, pcgn: Path = PCGN_TABLE, keys: Path = Path("reports/keys.tsv")):
        self.region_pages: dict[str, list[Path]] = collections.defaultdict(list)
        self.capital_pages: dict[str, list[Path]] = collections.defaultdict(list)
        for r in _read_tsv(wiki / "index.tsv"):
            if r.get("wiki") == "ar" and r.get("file"):
                self.region_pages[r["code"]].append(wiki / r["file"])
        for r in _read_tsv(wiki / "followup_index.tsv"):
            if r.get("wiki") == "ar" and r.get("kind") == "capital" and r.get("status") == "stored" and r.get("file"):
                self.capital_pages[r["scope"]].append(wiki / r["file"])
        self.pcgn_rows: dict[str, list[dict[str, str]]] = collections.defaultdict(list)
        self.pcgn_join: collections.Counter = collections.Counter()
        rows = _read_tsv(pcgn)
        if rows:
            by_iso = _card_by_iso(keys)
            for r in rows:
                code = (r.get("iso_fixed") or r.get("iso3166_2") or "").strip()
                card = by_iso.get(code)
                if card:
                    self.pcgn_rows[card].append(r)
                    self.pcgn_join["joined"] += 1
                else:
                    self.pcgn_join["unjoined"] += 1

    def wikipedia(self, code: str, field_name: str, half: str) -> tuple[Vowelled | None, str]:
        """The page's vowelled form of ``half`` (less its type word), or None and why not."""
        pages = (self.region_pages if field_name == "placeIPA" else self.capital_pages).get(code, [])
        if not pages:
            return None, "no stored Arabic page"
        spoken, _ = less_type_word(half)
        want = {skeleton(spoken), skeleton(half)}
        seen_partial = False
        for path in pages:
            text, cite = _wikitext(path)
            for b in lead_bolds(text):
                cand = less_type_word(b)[0]
                if skeleton(cand) not in want and skeleton(b) not in want:
                    continue
                form = cand if skeleton(cand) == skeleton(spoken) else b
                if skeleton(form) != skeleton(spoken):
                    form = less_type_word(form)[0]
                if fully_marked(form):
                    return Vowelled("arwiki", form, spoken, cite), ""
                seen_partial = True
        return None, ("partly marked: no answer" if seen_partial else "no bold form of the name")

    def factfile(self, code: str, field_name: str, half: str) -> tuple[Vowelled | None, str]:
        rows = self.pcgn_rows.get(code, [])
        if not rows:
            return None, "no factfile row joined on the code"
        spoken, _ = less_type_word(half)
        for r in rows:
            if field_name == "placeIPA":
                pairs = [(r.get("name_bgn", ""), r.get("name_script", "")),
                         (r.get("long_form_bgn", ""), r.get("long_form_script", ""))]
            else:
                pairs = [(r.get("centre_bgn", ""), r.get("centre_script", ""))]
            for rom, script in pairs:
                if not rom or not script:
                    continue
                if _rom_words(rom) != len(_nfkc(script).split()):
                    continue        # the romanisation is of more words than the script: not the same form
                if skeleton(script) == skeleton(spoken):
                    long_ok = skeleton(r.get("long_form_script", "")) == skeleton(half) and spoken != half
                    whole = (r.get("long_form_bgn", ""), r.get("long_form_script", "")) \
                        if field_name == "placeIPA" and long_ok else ("", "")
                    return Vowelled("pcgn", rom, script, r.get("cite", ""), r.get("note", ""), *whole), ""
                if skeleton(_reversed_words(script)) == skeleton(spoken):
                    return Vowelled("pcgn", rom, _reversed_words(script), r.get("cite", ""),
                                    "script word order restored"), ""
        printed = any(r.get("centre_script" if field_name == "capitalIPA" else "name_script") for r in rows)
        return None, ("the factfile's script is not the card's name" if printed
                      else "the factfile prints no script form")


def _rom_words(romanised: str) -> int:
    """The words of a romanisation, the article (written as a word of its own) not counted."""
    return len([w for w in _rom_clean(romanised).split() if w.lower() not in ARTICLES])


def _reversed_words(script: str) -> str:
    return " ".join(reversed(_nfkc(script).split()))


def _card_by_iso(keys: Path) -> dict[str, str]:
    """ISO 3166-2 code -> card code: the card's register code, else its crosswalk key, else its ISO
    candidate, else a former code; a code keying two cards keys neither."""
    from . import iso3166_2

    hits: dict[str, set[str]] = collections.defaultdict(set)
    for r in _read_tsv(keys):
        if r.get("level") != "1":
            continue
        for col in ("iso3166_2", "crosswalk_key", "iso_candidate"):
            if r.get(col):
                hits[r[col]].add(r["code"])
        if re.fullmatch(r"[A-Z]{2}-[A-Z0-9]{1,4}", r["code"]):
            hits[r["code"]].add(r["code"])
        for old in (r.get("former_codes") or "").replace(",", " ").split():
            hits[old].add(r["code"])
    out = {k: next(iter(v)) for k, v in hits.items() if len(v) == 1}
    for old, new in getattr(iso3166_2, "RENAMED", {}).items():
        if old not in out and new in out:
            out[old] = out[new]
    return out


# --- the cells -------------------------------------------------------------------------------------

_LABEL = re.compile(r"(?:^|\s+-\s+)([^\[\]/:]+?)\s+:\s+")


def ipa_parts(cell: str) -> list[tuple[str, str]]:
    """``[(label, transcription)]`` of an IPA cell; one ``("", cell)`` where it carries no label
    (src/cli.py's `_ipa_parts`)."""
    found = list(_LABEL.finditer(cell))
    if not found or found[0].start() != 0:
        return [("", cell.strip())]
    return [(m.group(1).strip(), cell[m.end():(found[k + 1].start() if k + 1 < len(found) else len(cell))].strip())
            for k, m in enumerate(found)]


@dataclass
class Half:
    code: str
    field: str
    country: str
    half: str            # the card's Arabic half, as written
    sourced: str         # its sourced IPA, "" where empty
    derived_cell: bool   # the cell's #why says it was derived by rule


SOURCE_OF = {"placeIPA": "placeOri", "capitalIPA": "capitalOri"}


def arabic_halves(notes: Path = NOTES) -> list[Half]:
    """Every Arabic-script half of a native name on a row whose `language` names Arabic, with the
    Arabic part of its IPA cell."""
    from . import attribution, notedata, wiktionary

    header, rows = notedata.read_table(notes)
    ix = {n: i for i, n in enumerate(header)}
    why_col = ix.get(notedata.WHY_COLUMN)
    out = []
    for row in rows:
        row = row + [""] * (len(header) - len(row))
        code = row[0].strip()
        if not code or code.startswith(notedata.IGNORED_PREFIX):
            continue
        language = row[ix["language"]]
        if LANGUAGE not in language:
            continue
        entries = attribution.parse(row[why_col], notedata.ATTRIBUTABLE) if why_col is not None else {}
        for fld, src in SOURCE_OF.items():
            native = row[ix[src]].strip()
            cell = row[ix[fld]].strip()
            if not native or native == notedata.SENTINEL or cell == notedata.SENTINEL:
                continue
            for half, langs in wiktionary.halves(native, language):
                if LANGUAGE not in langs or not is_arabic(half):
                    continue
                parts = ipa_parts(cell) if cell else []
                sourced = ""
                for label, ipa in parts:
                    if label and LANGUAGE in [l.strip() for l in label.split("/")]:
                        sourced = ipa
                if not sourced and len(parts) == 1 and parts[0][0] == "" and \
                        [l for l in wiktionary.wikipedia.split_languages(language) if l != "English"] == [LANGUAGE]:
                    sourced = parts[0][1]
                derived = "derived by rule" in (entries.get(fld, "") or "") or \
                          "derived from a sourced vocalisation" in (entries.get(fld, "") or "")
                out.append(Half(code, fld, notedata.country_of(code), half, sourced, derived))
    return out


# --- measuring -------------------------------------------------------------------------------------


def measure(notes: Path = NOTES, sources: Sources | None = None) -> dict:
    """Every sourced Arabic half that a source vowels, derived and compared; and what a fill could reach."""
    sources = sources or Sources()
    halves = arabic_halves(notes)
    pairs, reach = [], collections.Counter()
    misses: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for h in halves:
        for src in ("pcgn", "arwiki"):
            v, why_not = (sources.factfile if src == "pcgn" else sources.wikipedia)(h.code, h.field, h.half)
            if v is None:
                misses[src][why_not] += 1
                continue
            try:
                ipa = v.ipa()
            except ValueError as exc:
                misses[src][f"no rule: {str(exc).split(':')[0]}"] += 1
                continue
            if h.sourced and not h.derived_cell:
                ok = any(matches(h.sourced, x) for x in v.ipas())
                pairs.append({"code": h.code, "field": h.field, "country": h.country, "name": h.half,
                              "source": src, "vowelled": v.form, "script": v.script, "cite": v.cite,
                              "whole": v.whole, "whole_script": v.whole_script,
                              "sourced": h.sourced, "derived": ipa, "match": ok,
                              "kind": "" if ok else error_kind(h.sourced, ipa), "region": region_of(h.country),
                              "dialect_source": dialect_marked(h.sourced)})
            elif not h.sourced:
                reach[src] += 1
    summary: dict = {"sourced_halves": sum(1 for h in halves if h.sourced and not h.derived_cell),
                     "empty_halves": sum(1 for h in halves if not h.sourced), "by_source": {}}
    for src in ("pcgn", "arwiki"):
        mine = _unique([p for p in pairs if p["source"] == src])
        hit = sum(p["match"] for p in mine)
        by_region = collections.defaultdict(lambda: [0, 0])
        for p in mine:
            by_region[p["region"]][0] += p["match"]
            by_region[p["region"]][1] += 1
        summary["by_source"][src] = {
            "names": len(mine), "exact": hit, "rate": f"{round(100 * hit / len(mine))}%" if mine else "-",
            "kinds": collections.Counter(p["kind"] for p in mine if not p["match"]).most_common(),
            "standard_sourced": _rate([p for p in mine if not p["dialect_source"]]),
            "dialect_sourced": _rate([p for p in mine if p["dialect_source"]]),
            "by_region": {k: {"exact": v[0], "names": v[1]} for k, v in sorted(by_region.items())},
            "no_vowelled_form": misses[src].most_common(), "empty_cells_reached": reach[src]}
    both = _unique(pairs)
    summary["either"] = _rate(both) | {"standard_sourced": _rate([p for p in both if not p["dialect_source"]])}
    return {"summary": summary, "pairs": pairs}


def _rate(pairs: list[dict]) -> dict:
    hit = sum(p["match"] for p in pairs)
    return {"names": len(pairs), "exact": hit, "rate": f"{round(100 * hit / len(pairs))}%" if pairs else "-"}


def _unique(pairs: list[dict]) -> list[dict]:
    """One pair per (source, name, sourced IPA), as tests/test_g2p.py counts."""
    seen = {}
    for p in pairs:
        seen.setdefault((p["source"], p["name"], p["sourced"]), p)
    return list(seen.values())


def freeze(result: dict, path: Path = PAIRS) -> int:
    """Write the measured pairs as the test's fixture: the form the source gave and the sourced IPA."""
    cols = ("code", "field", "country", "source", "name", "vowelled", "script", "whole", "whole_script", "cite",
            "sourced")
    rows = sorted({tuple(p[c] for c in cols) for p in result["pairs"]})
    with io.open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write("# The sourced Arabic IPA the vocalised-form rule of src/vocalised.py was measured against on "
                 "2026-10-20: every sourced Arabic placeIPA/capitalIPA half a source vowels, frozen with the "
                 "vowelled form. Read by tests/test_vocalised.py.\n")
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(cols)
        w.writerows(rows)
    return len(rows)


# --- the fill ------------------------------------------------------------------------------------


def plan_fill(notes: Path = NOTES, sources: Sources | None = None) -> tuple[list[dict], collections.Counter]:
    """The cells `--fill-ipa-vocalised` would write: an empty `placeIPA`/`capitalIPA`, or the missing
    Arabic half of a labelled one, where a source vowels the card's Arabic half. The factfile is
    preferred to the page (a romanisation names every vowel by system; a page's marks are an editor's).
    Left alone, and counted: a name a stored Wiktionary entry pronounces in Arabic (the reading's to
    source; not an entry the cell's own none-found cites, `wiktionary.refused_titles`), and a half no
    source vowels."""
    from . import notedata, wikipedia, wiktionary

    sources = sources or Sources()
    header, rows = notedata.read_table(notes)
    ix = {n: i for i, n in enumerate(header)}
    stored = _stored_wiktionary_arabic()
    titles = wiktionary.index_titles()
    tally: collections.Counter = collections.Counter()
    writes = []
    for row in rows:
        row = row + [""] * (len(header) - len(row))
        code = row[0].strip()
        if not code or code.startswith(notedata.IGNORED_PREFIX) or LANGUAGE not in row[ix["language"]]:
            continue
        country = notedata.country_of(code)
        if country in EXCLUDED_COUNTRIES:
            tally[f"rows left out, {country}: {EXCLUDED_COUNTRIES[country].split(';')[0]}"] += 1
            continue
        languages = wikipedia.split_languages(row[ix["language"]])
        for fld, src in SOURCE_OF.items():
            native = row[ix[src]].strip()
            cell = row[ix[fld]].strip()
            if not native or native == notedata.SENTINEL or cell == notedata.SENTINEL:
                continue
            halves = wiktionary.halves(native, row[ix["language"]])
            parts = ipa_parts(cell) if cell else []
            if cell and parts[0][0] == "":
                continue
            have = {label for label, _ in parts}
            for half, langs in halves:
                if LANGUAGE not in langs or not is_arabic(half) or LANGUAGE in have:
                    continue
                spoken, dropped = less_type_word(half)
                refused = wiktionary.refused_titles(row[ix[notedata.WHY_COLUMN]] if notedata.WHY_COLUMN in ix else "", fld, titles)
                if ({half, spoken} - refused) & stored:
                    tally["left for the reading: a stored Wiktionary entry pronounces it in Arabic"] += 1
                    continue
                v, why_not = sources.factfile(code, fld, half) if "pcgn" in FILL_SOURCES else (None, "off")
                if v is None and "arwiki" in FILL_SOURCES:
                    v, why_not = sources.wikipedia(code, fld, half)
                if v is None:
                    tally[f"no vowelled form: {why_not}"] += 1
                    continue
                try:
                    ipa = v.ipa()
                except ValueError as exc:
                    tally[f"no rule: {exc}"] += 1
                    continue
                non_english = [l for l in languages if l != "English"]
                label = "" if (len(halves) == 1 and non_english == [LANGUAGE] and not cell) else LANGUAGE
                tally[f"would write, from {v.source}"] += 1
                writes.append({"code": code, "field": fld, "half": half, "spoken": spoken, "dropped": dropped,
                               "label": label, "ipa": ipa, "source": v.source, "form": v.form, "cite": v.cite,
                               "cell": cell, "languages": languages})
    return writes, tally


def why_text(w: dict, today: str) -> str:
    rate, n = MEASURED[w["source"]]
    srate, sn = MEASURED_STANDARD[w["source"]]
    what = ("the BGN/PCGN romanisation `{form}` the PCGN Toponymic Factfile prints beside the Arabic, {cite}"
            if w["source"] == "pcgn" else "the vowel-marked form `{form}` in the lead of {cite}").format(**w)
    half = "the Arabic half " if w["label"] else ""
    return (f"{half}derived from a sourced vocalisation {today}: {what}; the Modern Standard Arabic rules, "
            f"measured {srate} exact on the {sn} sourced names whose IPA is Standard Arabic and {rate} on all {n}; "
            f"a sourced IPA replaces it (adopted 2026-10-21 by Jens Nordmark (@nordmarj))"
            + ("; the type word the card keeps is not pronounced (ruled 2026-09-15)" if w["dropped"] else ""))


def fill(notes: Path = NOTES, apply: bool = False, today: str | None = None, status_file: Path | None = None) -> int:
    """`--fill-ipa-vocalised`: written like `geo-deck --fill-ipa-derived` - only an empty cell or a
    missing labelled half, through `questions.HoldBack`, `#why` and `imported.tsv` written with it."""
    from . import attribution, notedata, questions, safewrite

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    import datetime as dt

    today = today or dt.date.today().isoformat()
    writes, tally = plan_fill(notes)
    hold = questions.HoldBack(questions.load(Path(notes).with_name(questions.FILE)))
    header, rows = notedata.read_table(notes)
    rows = [r + [""] * (len(header) - len(r)) for r in rows]
    index = {r[0].strip(): r for r in rows if r and r[0].strip()}
    col = {n: header.index(n) for n in ("placeIPA", "capitalIPA")}
    why_column = header.index(notedata.WHY_COLUMN)
    written: list[tuple[str, str]] = []
    by_cell: dict[tuple[str, str], list[dict]] = collections.defaultdict(list)
    for w in writes:
        by_cell[(w["code"], w["field"])].append(w)
    samples = []
    for (code, fld), ws in sorted(by_cell.items()):
        if hold(code, fld):
            continue
        row = index[code]
        cell = row[col[fld]].strip()
        if not cell and len(ws) == 1 and not ws[0]["label"]:
            value = ws[0]["ipa"]
        else:
            labelled = ipa_parts(cell) if cell else []
            labelled += [(w["label"] or LANGUAGE, w["ipa"]) for w in ws]
            order = {l: k for k, l in enumerate(ws[0]["languages"])}
            labelled.sort(key=lambda p: order.get(p[0].split(" / ")[0], len(order)))
            value = " - ".join(f"{label} : {ipa}" for label, ipa in labelled)
        row[col[fld]] = value
        entries = attribution.parse(row[why_column], notedata.ATTRIBUTABLE)
        for w in ws:
            text = why_text(w, today)
            entries[fld] = f"{entries[fld]}; {text}" if entries.get(fld) else text
        row[why_column] = attribution.format(entries)
        written.append((code, fld))
        if len(samples) < 25:
            samples.append(f"{code} {fld} {ws[0]['half']} -> {value}   [{ws[0]['source']}: {ws[0]['form']}]")
    for key, n in sorted(tally.items(), key=lambda kv: -kv[1]):
        print(f"  {n:5d}  {key}")
    print()
    for line in samples:
        print(f"  {line}")
    print(f"\n{len(written)} cells would be written{'' if apply else ' (dry run; pass --apply to write)'}")
    print(f"{len(hold.held)} held back: an open question in questions.tsv sits on the cell")
    if not apply:
        return 0
    with safewrite.text_file(notes, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    record_path = Path(notes).with_name("imported.tsv")
    existing = set()
    if record_path.exists():
        _, existing_rows = notedata.read_table(record_path)
        existing = {(r[0], r[1]) for r in existing_rows if len(r) >= 2}
    with safewrite.text_file(record_path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(["code", "field"])
        writer.writerows(sorted(existing | set(written)))
    from .geosiwk import update_status

    update_status(status_file or Path(notes).with_name("status.toml"), sorted(existing | set(written)))
    print(f"wrote {notes}, {record_path}")
    return 0


def _stored_wiktionary_arabic() -> set[str]:
    """Titles a stored Wiktionary entry pronounces in an Arabic section (src/cli.py's
    `_stored_wiktionary_ipa`): a name one of these pronounces is the reading's to source, never a rule's."""
    from .cli import _stored_wiktionary_ipa

    return {title for title, heads in _stored_wiktionary_ipa().items()
            if any(LANGUAGE in head for head in heads)}


# --- Persian: measured only, no fill reads it -------------------------------------------------------
#
# BGN/PCGN's Persian romanisation writes every vowel (a e o ā ī ū, ey, ow), so it is a vowelled form too.
# Rule: a /æ/, e /e/, o /o/, ā /ɒː/, ī /iː/, ū /uː/, ey /ej/, ow /ow/; kh /x/, gh /ɣ/ (غ and ق alike),
# zh /ʒ/, ch /tʃ/, sh /ʃ/, j /dʒ/, y /j/; the Arabic letters' marked forms (ẕ z̧ ż ş s̄ ţ ḩ) their Persian
# value; ’ ‘ /ʔ/; a hyphened `-e` is the ezafe, unstressed; stress on a noun's last syllable.

_FA = {"kh": "x", "gh": "ɣ", "zh": "ʒ", "ch": "tʃ", "sh": "ʃ", "j": "dʒ", "y": "j", "ā": "ɒː", "á": "ɒː",
       "ī": "iː", "ū": "uː", "ō": "oː", "ē": "eː", "a": "æ", "e": "e", "o": "o", "i": "i", "u": "u", "ẕ": "z", "z̧": "z", "ż": "z",
       "ẓ": "z", "ş": "s", "s̄": "s", "ṣ": "s", "ţ": "t", "ṭ": "t", "ḩ": "h", "ḥ": "h", "ḑ": "z", "ʔ": "ʔ",
       "ʕ": "ʔ", "b": "b", "p": "p", "t": "t", "d": "d", "r": "r", "z": "z", "s": "s", "f": "f", "q": "ɣ",
       "k": "k", "g": "ɡ", "l": "l", "m": "m", "n": "n", "h": "h", "v": "v", "w": "v"}
_FA_KEYS = sorted(_FA, key=len, reverse=True)
_FA_VOWELS = ("æ", "e", "o", "i", "u", "ɒː", "iː", "uː", "oː", "eː")


def persian_from_romanisation(romanised: str) -> str:
    """The IPA of a BGN/PCGN Persian romanisation (measured only; no fill reads it)."""
    out = []
    for word in _rom_clean(romanised).split():
        if word.lower() in ("e", "ye"):                   # the ezafe, written `-e`: unstressed
            out[-1:] = [(out[-1] if out else "") + ("e" if word.lower() == "e" else "je")]
            continue
        w = word.lower().replace("·", "")
        toks: list[str] = []
        i = 0
        while i < len(w):
            for key in _FA_KEYS:
                if w.startswith(key, i):
                    toks.append(_FA[key])
                    i += len(key)
                    break
            else:
                raise ValueError(f"no rule for {w[i]!r} in {word!r}")
        if toks and toks[0] in _FA_VOWELS:
            toks = ["ʔ"] + toks
        if len(toks) > 2 and toks[-2:] == ["e", "h"]:
            toks.pop()                                     # a final -eh is the silent he: Orūmīyeh
        nuc = [k for k, t in enumerate(toks) if t in _FA_VOWELS]
        if len(nuc) > 1:
            k = nuc[-1]
            k = k - 1 if k > 0 and toks[k - 1] not in _FA_VOWELS else k
            toks = toks[:k] + ["ˈ"] + toks[k:]
        out.append("".join(toks))
    return " ".join(out)


_FA_FOLD = {"ɑ": "ɒ", "ä": "a", "ɐ": "æ", "ɛ": "e", "ɪ": "e", "ʊ": "o", "ɔ": "o", "ɾ": "r", "ɹ": "r", "ʁ": "ɣ",
            "q": "ɣ", "ɢ": "ɣ", "ɦ": "h", "ʋ": "v"}


def _norm_fa(s: str, keep_words: bool = False) -> str:
    from . import g2p

    s = unicodedata.normalize("NFD", s)
    s = s.replace("'", "ˈ").replace(":", "ː").replace("g", "ɡ").replace("͡", "").replace("͜", "")
    s = "".join(ch for ch in s if ch not in g2p._DROP)
    for a, b in _FA_FOLD.items():
        s = s.replace(a, b)
    s = s.replace("ʲ", "")                                    # k, g palatalised before front vowels: allophonic
    s = re.sub("(?<=[aæeiouɒ])ː", "", s)                      # vowel length is no contrast in modern Persian
    s = re.sub(r"[\s\-‿_]+", "#", s)
    s = re.sub(r"[\.‖|]", "", s)
    s = re.sub(r"(^|#)([ˈˌ]?)ʔ(?=[aæeiouɒ])", r"\1\2", s)
    s = s.replace("j", "i").replace("w", "u")
    s = unicodedata.normalize("NFC", s)
    s = re.sub(r"([^#ˈˌː])([ˈˌ]?)\1", r"\1ː\2", s)
    return s if keep_words else s.replace("#", "")


def persian_matches(sourced: str, derived: str) -> bool:
    from . import g2p

    dseg, dp, ds, run_word = g2p._split(_norm_fa(derived.strip("/[]"), keep_words=True))
    for var in g2p._variants(sourced):
        sseg, sp, ss, _ = g2p._split(_norm_fa(var))
        if sseg == dseg and g2p._stress_agrees(sp, ss, dp, ds, run_word):
            return True
    return False


def measure_persian(notes: Path = NOTES, sources: Sources | None = None) -> dict:
    """Every sourced Persian (and Dari) half whose card the factfile joins, derived from the BGN/PCGN form."""
    from . import attribution, notedata, wiktionary

    sources = sources or Sources()
    header, rows = notedata.read_table(notes)
    ix = {n: i for i, n in enumerate(header)}
    pairs, misses = [], collections.Counter()
    for row in rows:
        row = row + [""] * (len(header) - len(row))
        code = row[0].strip()
        language = row[ix["language"]]
        if not code or not any(l in language for l in ("Persian", "Dari")):
            continue
        for fld, src in SOURCE_OF.items():
            native, cell = row[ix[src]].strip(), row[ix[fld]].strip()
            if not native or not cell or cell == notedata.SENTINEL:
                continue
            for half, langs in wiktionary.halves(native, language):
                lang = next((l for l in langs if l in ("Persian", "Dari")), "")
                if not lang:
                    continue
                parts = ipa_parts(cell)
                sourced = next((ipa for label, ipa in parts if label == lang), "")
                if not sourced and len(parts) == 1 and not parts[0][0]:
                    sourced = parts[0][1]
                if not sourced:
                    continue
                spoken = re.sub(r"^(?:استان|ولایت)\s+", "", _nfkc(half))
                spoken = re.sub(r"\s+(?:ولایت|ولايت)$", "", spoken)
                rom, whole = "", ""
                for r in sources.pcgn_rows.get(code, []):
                    cands = [(r.get("name_bgn") or r.get("name"), r.get("name_script"))] if fld == "placeIPA" else \
                        [(r.get("centre_bgn") or r.get("centre"), r.get("centre_script"))]
                    for rr, script in cands:
                        if rr and script and skeleton(script) == skeleton(spoken):
                            rom, cite = rr, r.get("cite", "")
                            if fld == "placeIPA" and skeleton(r.get("long_form_script", "")) == skeleton(half):
                                whole = r.get("long_form_bgn", "")  # the type word pronounced: a second variant
                if not rom:
                    misses["no factfile form of the name"] += 1
                    continue
                try:
                    ipas = [f"/{persian_from_romanisation(x)}/" for x in (rom, whole) if x]
                except ValueError as exc:
                    misses[f"no rule: {exc}"] += 1
                    continue
                pairs.append({"code": code, "field": fld, "language": lang, "name": half, "romanised": rom,
                              "cite": cite, "sourced": sourced, "derived": ipas[0],
                              "match": any(persian_matches(sourced, x) for x in ipas)})
    uniq = {(p["language"], p["name"], p["sourced"]): p for p in pairs}.values()
    by_lang = collections.defaultdict(list)
    for p in uniq:
        by_lang[p["language"]].append(p)
    return {"summary": {lang: _rate(ps) for lang, ps in by_lang.items()} | {"misses": misses.most_common()},
            "pairs": pairs}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.vocalised", description=__doc__.split("\n\n")[0])
    ap.add_argument("--measure", action="store_true", help="derive and compare every sourced Arabic IPA")
    ap.add_argument("--measure-persian", action="store_true",
                    help="the same for Persian and Dari from the factfiles' BGN/PCGN forms: reports/vocalised_persian.json")
    ap.add_argument("--freeze", action="store_true", help="write tests/vocalised_pairs.tsv from the measurement")
    ap.add_argument("--fill-ipa-vocalised", action="store_true", help="what the fill would write (dry run)")
    ap.add_argument("--apply", action="store_true", help="write the fill (only once a person has ruled)")
    args = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    if args.fill_ipa_vocalised:
        return fill(apply=args.apply)
    if args.measure_persian:
        result = measure_persian()
        out = REPORT.with_name("vocalised_persian.json")
        out.parent.mkdir(exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps(result["summary"], ensure_ascii=False, indent=1))
        return 0
    if args.measure or args.freeze:
        result = measure()
        REPORT.parent.mkdir(exist_ok=True)
        REPORT.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps(result["summary"], ensure_ascii=False, indent=1))
        if args.freeze:
            print(f"{freeze(result)} pairs frozen into {PAIRS}")
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
