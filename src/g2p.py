"""IPA derived by rule from the spelling, for the four languages where the rule was measured right.

Adopted 2026-10-19 by Jens Nordmark (@nordmarj), after a measurement over every sourced IPA in
`regions.tsv`: **Spanish** (with its guard), **Macedonian**,
**Azerbaijani** and **Swahili in Tanzania**. It overturns "only from a source" (2026-09-15) for these
languages alone, and only for a cell no source pronounces. A derived cell is marked derived in its `#why`,
recorded in `imported.tsv`, never declared checked, and a sourced IPA replaces it.

Every other language was measured and left out: unwritten stress (Turkish, Romanian, Italian, Russian),
unwritten vowel length or pitch accent (Serbo-Croatian, Maltese, Estonian), unwritten vowel quality
(Portuguese, Italian, Indonesian `e`, Latvian `e`/`o`), unwritten vowels (Arabic script), and tones whose
sources disagree on notation (Vietnamese). Add a language only after measuring it the same way.

**Output is phonemic** (ruled 2026-10-18: phonemic over narrow), primary stress marked, in slashes:
`/ˈbaxo ˈnwebo/`. Pure and deterministic: a name and a country in, a transcription out, no data read.

Per language:

- **Spanish.** Stress from the written accent, else the penultimate syllable of a word ending in a vowel,
  `n` or `s`, else the last. Unstressed `i`/`u` beside another vowel are glides (`/j/`, `/w/`). `c` before
  e/i and `z` are `/θ/` in Spain and Equatorial Guinea (their sources write distinción) and `/s/` everywhere
  else (seseo); `ll` and consonantal `y` are `/ʝ/`; `r` is the trill `/r/` word-initially, after l, n, s and
  as `rr`, else the tap `/ɾ/`. Function words (`de`, `la`, `San` ...) carry no stress. **The guard**
  (:func:`refusal`) refuses `x` in Mexico and Central America (Nahuatl and Mayan `x`: México, Oaxaca,
  Xalapa), and spellings that are not Spanish: `tl`, `tz`, `sh`, `k`, `w`, a doubled consonant other than
  `rr`/`ll`/`cc`, an apostrophe, letters outside the Spanish alphabet (`ä`, `ë`), English and Latin names.
- **Macedonian.** The Cyrillic is phonemic; stress is fixed on the antepenultimate syllable (the first of
  a shorter word), obstruents assimilate in voicing and devoice at the end of a word.
- **Azerbaijani.** Stress on the last syllable; `k` is `/c/`, `g` `/ɟ/`, `q` `/ɡ/`. The type words the
  cards keep (`rayonu`, `şəhəri`) are left out of the IPA (ruled 2026-09-15: a kept type word need not be
  pronounced), so their stress never arises; a name carrying `Respublikası` (a loanword stressed
  elsewhere) is refused.
- **Swahili.** Stress on the penultimate syllable, every vowel a syllable, initial `m` before a consonant
  other than b, v, w, y syllabic (`Mtwara` `/m̩ˈtwara/`). **Tanzania only**: Kenya's and Uganda's names
  are mostly Kikuyu, Luo, Kalenjin, Maasai or Luganda written in Swahili spelling, so they are refused.
  `Mkoa wa`, `Kaunti ya`, `Wilaya ya`, `Jimbo la` are left out as type words.

`MEASURED` is what each language's rules scored on the sourced IPA (exact phonemes and stress, the guard
applied): the `#why` of every derived cell quotes it, and `tests/test_g2p.py` holds it from below.
"""

from __future__ import annotations

import itertools
import re
import unicodedata
from . import judgements as _judgements

LANGUAGES = ("Spanish", "Macedonian", "Azerbaijani", "Swahili")

#: language -> (exact-match rate, sourced names it was measured on), unique (name, IPA) pairs, guard applied.
#: Written from `tests/test_g2p.py`'s fixture on 2026-10-19; the test fails if a rule change lowers it.
MEASURED = {
    "Spanish": ("99%", 771),        # 764 exact
    "Macedonian": ("94%", 47),      # 44
    "Azerbaijani": ("93%", 42),     # 39
    "Swahili": ("100%", 8),         # 8
}

# The rows: assets/notes/card_rulings.tsv, rows `ipa-distincion`.
DISTINCION = _judgements.loaded()['g2p.DISTINCION']
# The rows: assets/notes/card_rulings.tsv, rows `ipa-mesoamerica`.
MESOAMERICA = _judgements.loaded()['g2p.MESOAMERICA']
# The rows: assets/notes/card_rulings.tsv, rows `ipa-swahili`.
SWAHILI_COUNTRIES = _judgements.loaded()['g2p.SWAHILI_COUNTRIES']

VOWELS = set("aeiouyɑæøɛɔəɨɯɤʉɵœɒɐʊɪʏɜʌ")


# --- the guard ---------------------------------------------------------------------------------

ES_LETTERS = re.compile(r"^[a-záéíóúüñ .,\-]+$")
ES_FOREIGN = re.compile(r"tz|\btl|tla?\b|sh|k|w|\bdj|ng$|ng\b|nn|tt|ff|ss|pp|mm|gg|'|’|\bst\.|field|\bsan[ck]ti\b|ll(?=p|$)|^ng"
                        r"|y(?=[^aeiouáéíóú ])"
                        r"|[bcfghmpqtvx]\b")      # a word ending in a consonant Spanish words do not end in
MK_LETTERS = re.compile(r"^[абвгдѓежзѕијклљмнњопрстќуфхцчџшѐѝ \-]+$")
AZ_LETTERS = re.compile(r"^[abcçdeəfgğhxıijkqlmnoöprsştuüvyz \-]+$")
SW_LETTERS = re.compile(r"^[abcdefghijklmnoprstuvwyz' ’\-]+$")


def refusal(language: str, name: str, country: str) -> str:
    """Why this name's IPA may not be derived, or ``""`` where it may. ``country`` is the alpha-3."""
    low = unicodedata.normalize("NFC", name).lower().replace("i̇", "i")
    if language not in LANGUAGES:
        return f"no rules for {language}"
    if not low.strip():
        return "no name"
    if language == "Spanish":
        if country in MESOAMERICA and "x" in low:
            return "x in Mexico or Central America (Nahuatl or Mayan x)"
        if not ES_LETTERS.match(low):
            return "letters outside the Spanish alphabet"
        if ES_FOREIGN.search(low):
            return "a spelling that is not Spanish"
        return ""
    if language == "Macedonian":
        return "" if MK_LETTERS.match(low) else "letters outside the Macedonian alphabet"
    if language == "Azerbaijani":
        if "respublika" in low:
            return "Respublikası: a loanword stressed elsewhere"
        return "" if AZ_LETTERS.match(low) else "letters outside the Azerbaijani alphabet"
    if language == "Swahili":
        if country not in SWAHILI_COUNTRIES:
            return "Swahili outside Tanzania: names from other languages in Swahili spelling"
        return "" if SW_LETTERS.match(low) else "letters outside the Swahili alphabet"
    return ""


# --- type words --------------------------------------------------------------------------------

TYPE_PREFIX = {
    "Spanish": re.compile(r"^(?:región autónoma|provincia|departamento|región|estado|municipio|comarca)"
                          r"(?: (?:del|de))?\s+(?=\S)", re.I),
    "Macedonian": re.compile(r"^(?:општина|град)\s+(?=\S)", re.I),
    "Swahili": re.compile(r"^(?:mkoa wa|kaunti ya|wilaya ya|jimbo la)\s+(?=\S)", re.I),
}
TYPE_SUFFIX = {
    "Azerbaijani": re.compile(r"\s+(?:rayonu|şəhəri|şəhər)$", re.I),
}


def without_type_word(language: str, name: str) -> str:
    """The name the IPA pronounces: the half less a type word the card keeps (2026-09-15). A bare
    `Comarca` or `Distrito` with no `de` is kept where what follows is an adjective. A trailing qualifier
    (`Mérida (Venezuela)`) is no part of the name and is never pronounced."""
    out = re.sub(r"\s*\([^)]*\)\s*$", "", name.strip())
    p = TYPE_PREFIX.get(language)
    if p:
        m = p.match(out)
        if m and (language != "Spanish" or m.group(0).lower().rstrip().endswith(("de", "del"))
                  or m.group(0).lower().startswith("comarca")):
            out = out[m.end():]
    s = TYPE_SUFFIX.get(language)
    if s:
        out = s.sub("", out)
    return out.strip()


# --- shared machinery --------------------------------------------------------------------------


def _is_vowel(tok: str) -> bool:
    return bool(tok) and tok[0] in VOWELS


def _tokenize(word: str, table: dict[str, str]) -> list[str]:
    """Longest-match graphemes to phoneme tokens; a character not in the table passes through."""
    keys = sorted(table, key=len, reverse=True)
    longest = max(len(k) for k in keys)
    out: list[str] = []
    i = 0
    while i < len(word):
        for size in range(min(longest, len(word) - i), 0, -1):
            g = word[i:i + size]
            if g in table:
                if table[g]:
                    out.extend(table[g].split(" "))
                i += size
                break
        else:
            ch = word[i]
            if unicodedata.combining(ch) and out:
                out[-1] += ch
            elif ch.isalpha() or ch == "@":
                out.append(ch)
            i += 1
    return out


def _nuclei(toks: list[str]) -> list[int]:
    return [i for i, t in enumerate(toks) if _is_vowel(t) or t.endswith("̩")]   # m̩, r̩ are syllables


_ONSET2 = re.compile(r"^[pbtdkɡfv][rɾl]$")


def _stress(toks: list[str], idx: int, clusters: bool = True) -> list[str]:
    """``ˈ`` before the onset of nucleus ``idx`` (negative counts from the end). ``clusters``: an
    obstruent and a liquid, or a consonant and a glide, open a syllable together (not in Azerbaijani)."""
    nuc = _nuclei(toks)
    if not nuc:
        return toks
    try:
        n = nuc[idx]
    except IndexError:
        n = nuc[0]
    prev = max([p for p in nuc if p < n], default=-1)
    cons = list(range(prev + 1, n))
    if prev == -1:
        start = 0
    elif not cons:
        start = n
    else:
        start = cons[-1]
        if not clusters:
            pass
        elif len(cons) >= 2 and toks[cons[-1]] in ("j", "w"):
            start = cons[-2]
            if len(cons) >= 3 and _ONSET2.match(toks[cons[-3]] + toks[cons[-2]]):
                start = cons[-3]
        elif len(cons) >= 2 and _ONSET2.match(toks[cons[-2]] + toks[cons[-1]]):
            start = cons[-2]
    return toks[:start] + ["ˈ"] + toks[start:]


_VOICED = {"p": "b", "t": "d", "k": "ɡ", "f": "v", "s": "z", "ʃ": "ʒ", "ts": "dz", "tʃ": "dʒ", "c": "ɟ", "x": "ɣ"}
_DEVOICED = {v: k for k, v in _VOICED.items()}


def _assimilate(toks: list[str]) -> list[str]:
    """Regressive voicing in obstruent clusters and final devoicing; `v` undergoes it but does not cause it."""
    t = list(toks)
    for i in range(len(t) - 1, -1, -1):
        x = t[i]
        if x not in _VOICED and x not in _DEVOICED:
            continue
        nxt = t[i + 1] if i + 1 < len(t) else None
        if nxt is None:
            t[i] = _DEVOICED.get(x, x)
        elif nxt == "v":
            continue
        elif nxt in _DEVOICED:
            t[i] = _VOICED.get(x, x)
        elif nxt in _VOICED:
            t[i] = _DEVOICED.get(x, x)
    return t


def _words(name: str) -> list[str]:
    return [w for w in re.split(r"[\s\-‐–,]+", unicodedata.normalize("NFC", name)) if w]


# --- Spanish -----------------------------------------------------------------------------------

ES_UNSTRESSED = {"de", "del", "la", "las", "los", "el", "y", "e", "o", "u", "en", "a", "al", "san", "por", "con"}
ES_TABLE = {"a": "a", "e": "e", "i": "i", "o": "o", "u": "u", "b": "b", "v": "b", "c": "k", "k": "k",
            "d": "d", "f": "f", "g": "ɡ", "ɡ": "ɡ", "j": "j", "w": "w", "x": "ks", "l": "l", "m": "m",
            "n": "n", "ñ": "ɲ", "p": "p", "q": "k", "r": "ɾ", "R": "r", "s": "s", "t": "t", "θ": "θ",
            "ʧ": "tʃ", "ʝ": "ʝ", "@": "@", "ü": "w", "ħ": "x", "W": "w"}


def spanish(name: str, seseo: bool) -> str:
    out = []
    for w in _words(re.sub(r"[jJ]", "ħ", name)):      # the letter j is /x/; `j` below is the glide
        o = w.lower()
        unstressed = o in ES_UNSTRESSED
        o = o.replace("á", "a@").replace("é", "e@").replace("í", "i@").replace("ó", "o@").replace("ú", "u@")
        o = re.sub(r"^y$", "i", o)
        o = re.sub(r"y(?![aeiou])", "i", o)
        o = re.sub(r"qu(?=[ei])", "k", o)
        o = re.sub(r"gu(?=[ei])", "ɡ", o)
        o = o.replace("gü", "ɡw")
        o = re.sub(r"c(?=[ei])", "s" if seseo else "θ", o)
        o = o.replace("z", "s" if seseo else "θ")
        o = re.sub(r"g(?=[ei])", "ħ", o)
        o = re.sub(r"^r|(?<=[lns])r|rr", "R", o)
        o = re.sub(r"(?<!c)hu(?=[aeio])", "W", o)
        o = o.replace("ch", "ʧ").replace("ll", "ʝ").replace("h", "")
        o = re.sub(r"y(?=[aeiou])", "ʝ", o)
        o = re.sub(r"(?<=[aeiou])i(?!@)", "j", o)
        o = re.sub(r"i(?!@)(?=[aeiou])", "j", o)
        o = re.sub(r"(?<=[aeo])u(?!@)", "w", o)
        o = re.sub(r"u(?!@)(?=[aeiou])", "w", o)
        toks = _tokenize(o, ES_TABLE)
        if "@" in toks:
            k = toks.index("@")
            toks.pop(k)
            nuc = _nuclei(toks)
            idx = nuc.index(k - 1) if (k - 1) in nuc else len(nuc) - 1
        else:
            idx = -2 if w.lower()[-1] in "aeiouns" else -1
        if not unstressed and len(_nuclei(toks)) > 1:
            toks = _stress(toks, idx)
        elif not unstressed:
            toks = _stress(toks, 0)
        out.append("".join(toks))
    return " ".join(out)


# --- Macedonian --------------------------------------------------------------------------------

MK = dict(zip("абвгдѓежзѕијклљмнњопрстќуфхцчџшѐѝ",
              ["a", "b", "v", "ɡ", "d", "ɟ", "ɛ", "ʒ", "z", "dz", "i", "j", "k", "l", "ʎ", "m", "n", "ɲ", "ɔ",
               "p", "r", "s", "t", "c", "u", "f", "x", "ts", "tʃ", "dʒ", "ʃ", "ɛ", "i"]))


MK_UNSTRESSED = {"и", "на", "во", "од", "со"}     # proclitics and the conjunction carry no stress


def macedonian(name: str) -> str:
    out = []
    for w in _words(name):
        toks = _assimilate([MK[ch] for ch in w.lower() if ch in MK])
        # r between consonants, or before one at the start, is a syllable: Брвеница /br̩ˈvɛnitsa/
        toks = [t + "̩" if t == "r" and (k == 0 or not _is_vowel(toks[k - 1]))
                and (k + 1 == len(toks) or not _is_vowel(toks[k + 1])) else t for k, t in enumerate(toks)]
        if w.lower() in MK_UNSTRESSED:
            out.append("".join(toks))
            continue
        nuc = _nuclei(toks)
        out.append("".join(_stress(toks, -3 if len(nuc) >= 3 else 0)))
    return " ".join(out)


# --- Azerbaijani -------------------------------------------------------------------------------

AZ_TABLE = {"a": "ɑ", "b": "b", "c": "dʒ", "ç": "tʃ", "d": "d", "e": "e", "ə": "æ", "f": "f", "g": "ɟ",
            "ğ": "ɣ", "h": "h", "x": "x", "ı": "ɯ", "i": "i", "j": "ʒ", "k": "c", "q": "ɡ", "l": "l",
            "m": "m", "n": "n", "o": "o", "ö": "ø", "p": "p", "r": "ɾ", "s": "s", "ş": "ʃ", "t": "t",
            "u": "u", "ü": "y", "v": "v", "y": "j", "z": "z"}


def azerbaijani(name: str) -> str:
    out = []
    for w in _words(name):
        o = w.replace("İ", "i").replace("I", "ı").lower().replace("i̇", "i")
        toks: list[str] = []
        for t in _tokenize(o, AZ_TABLE):          # a doubled vowel is one long one: Saatlı /sɑːtˈlɯ/
            if toks and t == toks[-1] and _is_vowel(t):
                toks[-1] = t + "ː"
            else:
                toks.append(t)
        out.append("".join(_stress(toks, -1, clusters=False)))
    return " ".join(out)


# --- Swahili -----------------------------------------------------------------------------------

SW_TABLE = {"a": "a", "e": "e", "i": "i", "o": "o", "u": "u", "b": "b", "ch": "tʃ", "d": "d", "dh": "ð",
            "f": "f", "g": "ɡ", "gh": "ɣ", "h": "h", "j": "dʒ", "k": "k", "kh": "x", "l": "l", "m": "m",
            "n": "n", "ng'": "ŋ", "ng’": "ŋ", "ng": "ŋ ɡ", "ny": "ɲ", "p": "p", "r": "r", "s": "s", "sh": "ʃ",
            "t": "t", "th": "θ", "v": "v", "w": "w", "y": "j", "z": "z", "c": "k", "M": "m̩"}


def swahili(name: str) -> str:
    out = []
    for w in _words(name):
        o = re.sub(r"^m(?=[^aeiouybvw])", "M", w.lower())
        toks = _tokenize(o, SW_TABLE)
        nuc = _nuclei(toks)
        out.append("".join(_stress(toks, -2) if len(nuc) >= 2 else _stress(toks, 0)))
    return " ".join(out)


# --- the entry points --------------------------------------------------------------------------


def transcribe(language: str, name: str, country: str) -> str:
    """The rules' transcription of ``name`` as it stands (no guard, no type word taken off, no slashes)."""
    if language == "Spanish":
        return spanish(name, seseo=country not in DISTINCION)
    if language == "Macedonian":
        return macedonian(name)
    if language == "Azerbaijani":
        return azerbaijani(name)
    if language == "Swahili":
        return swahili(name)
    raise ValueError(f"no rules for {language}")


def derive(language: str, name: str, country: str) -> str | None:
    """The derived IPA for a card's native-name half, ``/.../``, or None where the guard refuses it.
    The type word the card keeps is left out first, then the guard is asked about what remains."""
    spoken = without_type_word(language, name)
    if refusal(language, spoken, country):
        return None
    return f"/{transcribe(language, spoken, country)}/"


# --- measuring: what "exact" meant when the rules were adopted ----------------------------------
#
# The comparison the adoption was measured with, kept so the
# regression test measures the same thing. Both sides are normalised alike: brackets, ties, syllable
# dots, secondary stress and tone marks go; non-syllabic vowels become glides and glides vowels;
# gemination is length; a nasal before a consonant is `n`; and each language's allophones fold to
# the phoneme (Spanish β ð ɣ, ʝ/ʎ; Macedonian ɫ and vowel length). Stress is compared in every word
# whose stress the source marks.

_DROP = "̯̪̺̻̝̞̠̟̘̙̹̜̥̬̊̚" \
        "̴̩̰̤͇̍̆̈̽̀́̂̌̄͜͡" \
        "̱̏̑ˠˀˑ˞ʱ˺ʰ"
_LOW = {"ɑ": "a", "ä": "a", "ɒ": "a", "ɐ": "a"}
_MID = {"ɛ": "e", "ɔ": "o", "ɪ": "i", "ʊ": "u", "ʏ": "y"}
_RHOTIC = {"ɾ": "r", "ɹ": "r", "ɻ": "r"}
_FOLDS = {
    "Spanish": [_LOW, _MID, {"β": "b", "ð": "d", "ɣ": "ɡ", "ɟʝ": "j", "ʝ": "j", "ʎ": "j", "ʒ": "j", "ʃ": "j",
                             "ɸ": "f", "ɰ": "ɡ", "ɦ": "x", "h": "x", "χ": "x", "̃": ""}],
    "Macedonian": [_LOW, _MID, _RHOTIC, {"ʋ": "v", "ɫ": "l", "ː": ""}],
    "Azerbaijani": [_LOW, _MID, _RHOTIC, {"ʋ": "v", "ɫ": "l", "ç": "c", "c": "k", "ɲk": "nk"}],
    "Swahili": [_LOW, _MID, _RHOTIC, {"ʷ": "w", "ɓ": "b", "ɗ": "d", "ɠ": "ɡ", "ʄ": "dʒ", "ɟ": "dʒ", "ʋ": "v"}],
}
_V = "aeiouyɑæøɛɔəɨɯɤʉɵœɒɐʊɪʏɜʌ"


def _variants(src: str) -> list[str]:
    groups = ["".join(g) for g in re.findall(r"\[([^\]]*)\]|/([^/]*)/|\\([^\\]*)\\", src)] or [src]
    out = []
    for g in groups:
        for p in re.split(r",|;|~| or |\s/\s", g):
            p = p.strip()
            if p:
                parts = re.split(r"(\([^)]*\))", p)
                opts = [[x] if not x.startswith("(") else [x[1:-1], ""] for x in parts]
                out.extend("".join(c) for c in itertools.islice(itertools.product(*opts), 16))
    return out


def _norm(s: str, language: str, keep_words: bool = False) -> str:
    s = unicodedata.normalize("NFD", s)
    s = s.replace("'", "ˈ").replace(":", "ː").replace("g", "ɡ").replace("ʦ", "ts").replace("ʧ", "tʃ").replace("ʤ", "dʒ")
    s = s.replace("i̯", "j").replace("u̯", "w").replace("ɪ̯", "j").replace("ʊ̯", "w")
    s = s.replace("ⁿ", "n").replace("ᵐ", "m").replace("ᵑ", "ŋ")
    s = re.sub(r"[\d¹²³⁴⁵⁶˥˦˧˨˩]", "", s)
    s = "".join(ch for ch in s if ch not in _DROP)
    for fold in _FOLDS.get(language, []):
        for a in sorted(fold, key=len, reverse=True):
            s = s.replace(a, fold[a])
    s = s.replace("ɫ", "l")
    s = re.sub(r"[\s\-‿]+", "#" if keep_words else "", s)
    s = re.sub(r"[\.‖|]", "", s)
    s = s.replace("j", "i").replace("w", "u").replace("ɥ", "y")
    s = re.sub(rf"[mnŋɱ](?=#?[ˈˌ]?#?[^#{_V}̃ːˈˌ])", "n", s)
    if language == "Spanish":
        s = re.sub(rf"[ɡk](?=#?[ˈˌ]?#?[^#{_V}ˈˌ])", "k", s)
        s = re.sub(rf"[bp](?=#?[ˈˌ]?#?[^#{_V}ˈˌrɾl])", "p", s)
        s = re.sub(rf"[dt](?=#?[ˈˌ]?#?[^#{_V}ˈˌrɾ])", "t", s)
        s = s.replace("z", "s")
    s = unicodedata.normalize("NFC", s)
    s = re.sub(r"([^#ˈˌ])(#?[ˈˌ]?#?)\1", r"\1ː\2", s)
    return s.replace("ːː", "ː")


def _split(s: str):
    prim, sec, run_word, seg = set(), set(), [], []
    runs, in_v, word = 0, False, 0
    for k, ch in enumerate(s):
        if ch == "#":
            word += 1
            continue
        if ch in "ˈˌ":
            nxt = re.sub(r"[#ˈˌ]", "", s[k + 1:])[:1]
            (prim if ch == "ˈ" else sec).add(runs - 1 if (in_v and nxt and nxt in _V) else runs)
            continue
        v = ch in _V
        if v and not in_v:
            runs += 1
            run_word.append(word)
        in_v = v or (in_v and ch in "ː̃")
        seg.append(ch)
    return "".join(seg), prim, sec, run_word


def _stress_agrees(sp, ss, dp, ds, run_word) -> bool:
    for w in sorted(set(run_word)):
        runs = {i for i, x in enumerate(run_word) if x == w}
        if len(runs) <= 1:
            continue
        S, Ss, D, Ds = sp & runs, ss & runs, dp & runs, ds & runs
        if not S and not Ss:
            continue
        if S == D or (not S and Ss == D) or (S <= D | Ds and D <= S | Ss):
            continue
        return False
    return True


def matches(sourced: str, derived: str, language: str) -> bool:
    """True where ``derived`` has the phonemes of one of ``sourced``'s variants and its stress in every
    word the source marks - the "exact" of the 2026-10-19 measurement."""
    dseg, dp, ds, run_word = _split(_norm(derived.strip("/[]"), language, keep_words=True))
    for v in _variants(sourced):
        sseg, sp, ss, _ = _split(_norm(v, language))
        if sseg == dseg and _stress_agrees(sp, ss, dp, ds, run_word):
            return True
    return False
