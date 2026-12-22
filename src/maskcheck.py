"""Is a card's own name still legible on the picture it asks with?

The masking pipeline paints what `masks.tsv` says, and `masks.tsv` holds what one detector found
and one recogniser read. Nothing checked the *result*, so a card could pass through masking still
naming itself and nobody would know until somebody happened to look. Kericho's emblem is the case:
the table holds five boxes on it, none of them on `Kericho County` - the red arc along the top was
never detected at all, at the thresholds `--detect-text` uses - and the two it paints are the motto
underneath. **A check built from the table's readings cannot find that**, because the table has no
reading of the name to compare; measured on 2026-09-21, Kericho fell in a bucket of 278 files that
a table-only check cannot tell from a motto. So this check reads the **output**:

```
uv run --with rapidocr-onnxruntime geo-deck --config config.toml --check-masks [ISO3 ...]
```

- Every flag and emblem a build draws is rendered **as the card's question shows it** - masks
  painted, `<text>` removed, keyline drawn - into a scratch folder, never `build/media/`.
- The detector runs with **lower thresholds than detection** (:data:`SENSITIVE`), so it is not
  the same instrument checking itself: at RapidOCR's defaults Kericho's name is found at no size
  from 98 px to 1,200 px; at these it reads `KerichoCounty` at 0.99.
- Every line is read by the default recogniser **and** by the card's script recognisers
  (`textmask.scripts_for`: its country's, and those of its own native name - Tesseract's among
  them, a finder that counts here as it does everywhere, by matching the name), and every reading
  is compared with the card's names - `placeEng`
  and `placeOri` as the build resolves them, trailing qualifier stripped, `/` alternatives split,
  folded as `src/text.py` folds, each also **less its type words** (`english.core`), because
  `KAGOSHIMA` gives away `Kagoshima Prefecture` just as surely.

A reading **spells** a name when the folded name is inside it (a short name must stand as a word
of its own, or begin or end the reading: `Para` is not found inside `PREPARADOS`), and
**resembles** it when some stretch of the reading is within :data:`RESEMBLES_AT` of it. Each
finding is then placed against the table's rows by where it lies on the picture:

| where | meaning |
|---|---|
| `painted` | a painted box is there, and the name reads through or beside the paint |
| `unpainted-box` | a detected box is there, `use` = `no`, nobody ruled on it: turn it on |
| `no-box` | nothing in the table is there - the detector missed it: a hand box (2026-09-16) |
| `ruled` | a box there was turned off **by hand**: a ruling on record, counted apart |

The first three are the defect; the command exits 1 while any is left. **The table's own readings
are checked too** (`table` in the report): a `use` = `no` box, not ruled by hand, whose `text` or
a re-reading in its `#note` spells the name. It is the cheap half and it catches what the output
reading misreads; the output half catches what the table never read. Neither is a verdict - a
reading can be wrong both ways - and every finding is looked at on its before/after picture.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher

from .text import fold_tight, fold_words

REPORT_FILE = "mask_check.json"
UNMASKED_REPORT_FILE = "mask_check_unmasked.json"   # --check-masks --unmasked: the picture as published
# RapidOCR's detector at lower thresholds than `--detect-text` uses (its defaults, 0.3 and 0.5).
SENSITIVE = {"det_thresh": 0.2, "det_box_thresh": 0.3}
MIN_LATIN = 4          # folded letters; a shorter Latin name is found inside ordinary words
MIN_OTHER = 2          # a two-character CJK or Hangul name is a name
AFFIX_MIN = 2          # folded characters in a beginning or ending siblings share before it is a type word
BARE_MIN = 4           # folded characters a name keeps less that type word before it is a form of its own
ANYWHERE_AT = 6        # a folded name this long is found anywhere inside a reading
RESEMBLES_AT = 0.8     # SequenceMatcher ratio of the name against the best stretch of the reading
RESEMBLE_MIN = 7       # a name shorter than this is never matched loosely: `panama` resembled `SANTA MARIA`
SHORT_RESEMBLES_AT = 0.85   # a reading shorter than the name, against its beginning or end
# A non-Latin name resembles from five characters: a script's recogniser misreads one letter
# of a ring (`กวัตสมุตรปราการ` for สมุทรปราการ) or a window cuts one off (`сык-көл` for Ысык-Көл).
# Measured over 1,985 pictures read by the variants, it accepted nothing that was not the name.
RESEMBLE_MIN_OTHER = 5
SHORT_MIN = 2          # a Latin name of 2-3 folded letters is matched as a whole word only
# Words a name's initials skip, and initials too common as a token to be read as a name.
NOT_AN_INITIAL = frozenset({"of", "de", "du", "des", "del", "la", "le", "les", "el", "los", "las", "the",
                            "and", "et", "y", "e", "i", "do", "da", "dos", "das", "di", "von", "van", "und"})
COMMON_TOKENS = frozenset({"of", "de", "do", "da", "la", "le", "el", "et", "an", "in", "on", "to", "st",
                           "no", "co", "mt", "am", "as", "at", "be", "by", "he", "if", "is", "it", "me",
                           "my", "or", "so", "up", "us", "we", "al", "en", "es", "di", "du", "il", "un"})
PART_MIN = 5           # folded letters in one word of a longer name for that word alone to give it away
# What a native name in a script written without spaces ends with that is its type, not its name:
# Taipei's card is `臺北市` and its emblem says `臺北`; Bago's is `ပဲခူးတိုင်းဒေသကြီး` and its flag's
# legend is painted as `ပဲခူး` (Myanmar's region, state and union territory, added 2026-10-18: 7 of 15
# names each, short of the half `sibling_affixes` needs). `english.core` knows English type words only.
NATIVE_ENDINGS = ("特別自治道", "特別自治市", "特別市", "廣域市", "광역시", "특별시", "특별자치도", "특별자치시",
                  "ပြည်ထောင်စုနယ်မြေ", "တိုင်းဒေသကြီး", "ပြည်နယ်",
                  "市", "縣", "县", "県", "省", "道", "府", "都", "區", "区", "도", "시", "군")
# Folded as the names they end are (2026-10-18): `fold_tight` takes Hangul apart into its jamo and drops
# Myanmar's vowel signs, so `광역시` written as typed above never ended a folded Korean name.
_FOLDED_ENDINGS = tuple(fold_tight(e) for e in NATIVE_ENDINGS)
# Words of a longer name that name nothing on their own.
NOT_A_PART = frozenset({"saint", "sainte", "santa", "santo", "san", "sao", "nossa", "senhora", "port", "porto",
                        "puerto", "mount", "monte", "lake", "river", "bay", "cape", "grand", "grande", "little",
                        "great", "upper", "lower", "north", "south", "east", "west", "northern", "southern",
                        "eastern", "western", "central", "centre", "capital", "island", "islands", "coast",
                        "valley", "region", "province", "county", "state", "district", "city", "town", "nord",
                        "sud", "norte", "oeste", "leste", "este", "centro", "alto", "baja", "bajo", "nueva",
                        "nuevo", "novo", "nova", "maria", "juan", "jose", "francisco", "pedro", "united",
                        "states", "republic", "kingdom", "federal"})
# Articles, which name nothing, and the type words' modifiers in the Romance languages (English's are
# `english.MODIFIERS`): `REGION AUTONOMA DE LA` read off Nicaragua's arms is no part of a name.
ARTICLES = frozenset({"la", "le", "les", "las", "los", "el", "lo", "il", "di", "da", "do", "dos", "das",
                      "autonoma", "autonomo", "autonome", "autonomia", "especial", "speciale"})
SHARED_AT = 3          # sibling cards whose names hold a word before it is no part of any one name
OVERLAP_AT = 0.3       # share of a finding's box a table row's box must cover to be "there"
# Where a finding lies against the table, in the order a finding is classed.
PAINTED, UNPAINTED, NO_BOX, RULED = "painted", "unpainted-box", "no-box", "ruled"
DEFECTS = (PAINTED, UNPAINTED, NO_BOX)
# A table reading only: a box turned off whose name a painted row lying inside it covers - a line
# narrowed to the name's span (`--detect-text`'s `narrowed` row, or a `hand` row drawn over the name),
# or hand boxes drawn inside a detected one. Not a defect: the name is painted, by the row inside.
PAINTED_INSIDE = "painted-inside"
# Share of a painted row's box inside the turned-off box's for it to lie inside. Not 0.9: `MA-02`'s
# `الشرق`, drawn by hand from the source's own letters, stands 0.898 inside its detected line.
INSIDE_AT = 0.8
# How a picture was read: the plain pass, the two variants below, and the table's own readings.
PLAIN, POLAR, TILES, TABLE = "plain", "polar", "tiles", "table"
VARIANTS = (PLAIN, POLAR, TILES)
BY_HAND = "by hand"
# What a `#note` says of a box turned off, or narrowed, under the ruling that masks cover the name
# and nothing else (ruled 2026-09-26 by Jens Nordmark (@nordmarj)). :func:`ruled_by_hand`
# does not count such a row as a ruling on the name.
NOT_THE_NAME = "under the rule that masks cover the name"
# The forms older rows carry: the rule's bracketed reference, in either of its two spellings, and its words.
_NOT_THE_NAME_ANY = re.compile(r"masks cover the name \((?:#43|\[i43\])\)|under the rule that masks cover the name")


def says_not_the_name(note: str) -> bool:
    """Whether a `#note` turns its box off under the ruling that masks cover the name, in any form it was written."""
    return bool(_NOT_THE_NAME_ANY.search(note))
# What a `#note` adds where a person has looked at such a box and confirmed the claim (2026-10-18):
# Limerick's motto verb `Cuimhnigh`, which resembles the card's `Luimnigh`, ruled not the name by Jens
# Nordmark (@nordmarj). The check has tested the claim and a person has answered it, so the row rules.
CONFIRMED_NOT_THE_NAME = "confirmed not the name"
# What a `#note` says of a ruling by hand a later ruling replaced - Sagaing's 2026-09-17 keep, masked
# under the 2026-09-26 rule on 2026-09-28. The row stays, so the history does, but it rules nothing:
# :func:`ruled_by_hand` and :data:`KEPT` no longer see it.
SUPERSEDED = "superseded by a later ruling"
# A ruling by hand on the whole picture: kept as published, the name and all (Baghdad's flag, the
# Latin-legibility ruling of 2026-09-17, Vaud's `LIBERTE ET PATRIE`). Such a row need not lie where
# the name is - Baghdad's six turned-off boxes are the Arabic above the oval, the Latin name below
# was never boxed - so it covers every finding on its file.
KEPT = re.compile(r"\b(?:kept|left) (?:unmasked|as published|whole)\b|picture is kept", re.IGNORECASE)


def keeps_whole(row: dict) -> bool:
    """Does this `masks.tsv` row keep the whole picture as published? Its note says so (:data:`KEPT`),
    it is not superseded, **and it paints nothing** (ruled 2026-11-19 by Jens Nordmark (@nordmarj)): a
    painting row whose note says another line is "left whole" rules on that line, never on the picture -
    51 files, BR-PA-e1 among them, had read as kept through such a row, every finding on them covered."""
    from .textmask import paints

    note = row.get("#note", "")
    return bool(KEPT.search(note)) and SUPERSEDED not in note and not paints(row)
_SEPARATED = re.compile(r"\W*[^\W\d_]\W+[^\W\d_]\W*")
_QUOTED = re.compile(r"(?:\bas|\bwas) `([^`]*)`")


def _latin(form: str) -> bool:
    return all("LATIN" in unicodedata.name(c, "") or c.isdigit() for c in form)


def sibling_affixes(names_by_card) -> tuple[frozenset, frozenset]:
    """``(prefixes, suffixes)``: the folded beginnings and endings at least half of a country's
    cards' names share (two cards at least, :data:`AFFIX_MIN` characters at least) - the type word
    the native name carries since 2026-10-01 (`จังหวัด`, `محافظة`, `Provincia de`), found in the
    names themselves because Thai and Arabic write it without a space."""
    forms = sorted({fold_tight(part) for names in names_by_card for value in names if value
                    for part in re.split(r"\s*/\s*", str(value)) if fold_tight(part)})
    need = max(2, (len(forms) + 1) // 2)
    pre, suf = set(), set()
    for form in forms:
        for n in range(AFFIX_MIN, len(form)):
            head, tail = form[:n], form[-n:]
            if head not in pre and sum(f.startswith(head) for f in forms) >= need:
                pre.add(head)
            if tail not in suf and sum(f.endswith(tail) for f in forms) >= need:
                suf.add(tail)
    return frozenset(pre), frozenset(suf)


def name_forms(names, vocab=None, affixes=None) -> tuple[str, ...]:
    """The folded forms a reading is compared with: each name, qualifier off and `/` split, and
    each less its type words where ``vocab`` (`english.vocabulary`) is given - and, with
    ``affixes`` (:func:`sibling_affixes`), less the longest beginning or ending its siblings share,
    where at least :data:`BARE_MIN` characters are left: `เพชรบูรณ์` on Phetchabun's seal, whose
    card reads `จังหวัดเพชรบูรณ์` (measured 2026-10-03: 77 of 285 names drawn by hand were
    written on the picture without the type word the card's native name carries)."""
    from . import english
    from .qualify import base_name

    out = set()
    for value in names:
        for part in re.split(r"\s*/\s*", base_name(str(value or "")).strip()):
            candidates = [fold_tight(part)]
            if vocab is not None:
                candidates.append(english.core(part, vocab))
            if affixes is not None:
                tight = fold_tight(part)
                head = max((p for p in affixes[0] if tight.startswith(p)), key=len, default="")
                tail = max((s for s in affixes[1] if tight.endswith(s)), key=len, default="")
                for bare in (tight[len(head):] if head else "", tight[:-len(tail)] if tail else ""):
                    if len(bare) >= BARE_MIN:
                        candidates.append(bare)
            for form in list(candidates):
                for ending in _FOLDED_ENDINGS:
                    if not _latin(form) and form.endswith(ending) and len(form) - len(ending) >= MIN_OTHER:
                        candidates.append(form[:-len(ending)])
                        break
            for form in candidates:
                if len(form) >= (MIN_LATIN if _latin(form) else MIN_OTHER):
                    out.add(form)
    return tuple(sorted(out))


def shared_words(names_by_card) -> frozenset:
    """The folded words at least :data:`SHARED_AT` of a country's cards have in their names: a word
    its siblings share cannot tell one card's picture from theirs. Since the native name carries the
    type word (ruled 2026-10-01 by Jens Nordmark (@nordmarj)), `PROVINCIA` on an Ecuadorian arms and
    `DEPARTAMENTO` on a Salvadoran one had read as part of the card's name."""
    from .qualify import base_name

    seen = Counter()
    for names in names_by_card:
        seen.update({fold_tight(w) for value in names if value
                     for w in fold_words(base_name(str(value))) if fold_tight(w)})
    return frozenset(w for w, n in seen.items() if n >= SHARED_AT)


def name_parts(names, vocab=None, shared=()) -> tuple[str, ...]:
    """Runs of words of a longer Latin name that give it away on their own - `TARRAFAL` on
    Tarrafal de São Nicolau's card, `NZOIA` on Trans-Nzoia's - less runs of only type words,
    connectives, articles, the generic words many names share (:data:`NOT_A_PART`) and the words
    ``shared`` with the card's siblings (:func:`shared_words`)."""
    from . import english
    from .qualify import base_name

    skip = (set(NOT_A_PART) | set(english.GENERIC_WORDS) | set(english.CONNECTORS) | set(english.NOT_TYPE_WORDS)
            | set(english.MODIFIERS) | set(ARTICLES) | set(shared))
    if vocab is not None:
        skip |= set(vocab.types)
    out = set()
    for value in names:
        for part in re.split(r"\s*/\s*", base_name(str(value or "")).strip()):
            words = [fold_tight(w) for w in fold_words(part) if fold_tight(w)]
            for i in range(len(words)):
                for j in range(i + 1, len(words) + 1):
                    run = words[i:j]
                    if len(run) == len(words) or all(w in skip for w in run):
                        continue
                    form = "".join(run)
                    if len(form) >= PART_MIN and _latin(form):
                        out.add(form)
    return tuple(sorted(out - set(name_forms(names, vocab))))


def short_forms(names, vocab=None) -> tuple[str, ...]:
    """The Latin forms too short for :func:`name_forms` - `Uri`, `Zug`, `Yap`, `Oyo`, `Sal`, and
    `Huế`, which folds to three letters - that :func:`match` accepts only as a whole word of a
    reading: `OYO STATE` gives Oyo away, `COYOTE` does not."""
    from . import english
    from .qualify import base_name

    out = set()
    for value in names:
        for part in re.split(r"\s*/\s*", base_name(str(value or "")).strip()):
            candidates = [fold_tight(part)]
            if vocab is not None:
                candidates.append(english.core(part, vocab))
            for form in candidates:
                if SHORT_MIN <= len(form) < MIN_LATIN and _latin(form) and not form.isdigit():
                    out.add(form)
    return tuple(sorted(out))


def initials(names, vocab=None) -> tuple[str, ...]:
    """A name of two or more words as its initials - `rs` and `рс` for Republika Srpska /
    Република Српска, `sp` for São Paulo, `nc` for North Carolina - which :func:`match` accepts
    only as a whole word or the whole reading (`N★C` reads `nc`), and two Latin letters only written
    apart. Initials count as the name
    (ruled 2026-09-26 by Jens Nordmark (@nordmarj)). Connectives are not words
    of it, and initials that spell a common short word are left out: `OF` on a seal is not a name.
    With ``vocab`` its type words are not words of it either: measured over the world run, `MO`,
    `KO` and `AR` read off a curl or a crown were Moscow Oblast's, Kirovohrad Oblast's and Atyrau
    Region's initials. **But a unit's own seal does write them with its type's** (2026-10-05):
    `GPAA` on Greater Pibor Administrative Area's, `CERS` on Central Ethiopia Regional State's - the
    check passed both, and the detector turned `GPAA` off as "not the name". So the initials *with*
    the type words count too, where they run to :data:`TYPED_INITIALS_MIN` letters or more: the
    two-letter false readings above stay out."""
    from .qualify import base_name

    skip = set(NOT_AN_INITIAL) | (set(vocab.types) if vocab is not None else set())
    out = set()
    for value in names:
        for part in re.split(r"\s*/\s*", base_name(str(value or "")).strip()):
            every = [fold_tight(w) for w in fold_words(part)]
            every = [w for w in every if w and not w.isdigit() and w not in NOT_AN_INITIAL]
            words = [w for w in every if w not in skip]
            form = "".join(w[0] for w in words)
            if len(words) >= 2 and len(form) >= 2 and form not in COMMON_TOKENS:
                out.add(form)
            typed = "".join(w[0] for w in every)
            if len(words) >= 1 and len(typed) >= TYPED_INITIALS_MIN and typed != form and typed not in COMMON_TOKENS:
                out.add(typed)
    return tuple(sorted(out))


TYPED_INITIALS_MIN = 4   # letters the initials with type words must run to before they count


def match(reading: str, forms, parts=(), short=(), abbreviations=()) -> tuple[str, str] | None:
    """``(form, "spells" | "initials" | "resembles" | "part")`` for the best of ``forms`` in
    ``reading``, else None; ``short`` (:func:`short_forms`) spell the name only as a whole word,
    ``abbreviations`` (:func:`initials`) only as a whole word or the whole reading, and ``parts``
    (:func:`name_parts`) are tried last, as whole words.

    **An Arabic-script reading is also tried reversed**: the Arabic recogniser can hand a
    line back in visual order, `ةظفاحم` for `محافظة`, and read that way no Arabic name of more
    than one letter could ever be found. Measured on a re-read of the painted boxes, reading
    them reversed as well kept 36 names that would otherwise have been unpainted as mottos."""
    found = _match(reading, forms, parts, short, abbreviations)
    if found is None and any("ARABIC" in unicodedata.name(c, "") for c in reading):
        found = _match(reading[::-1], forms, parts, short, abbreviations)
    return found


def innermost(forms) -> tuple[str, ...]:
    """The forms holding no other form: the name less the type word and affix the longer forms add
    (`ภูเก็ต`, not `จังหวัดภูเก็ต`; `oyo...` less `state`).

    **Why** (2026-10-05): since the native name carries the type word (ruled 2026-10-01
    by Jens Nordmark (@nordmarj)), :func:`name_forms` holds the name both with it and without it, and
    every pass that took the longest form spelled took the one *with* it. `maskpropose` cut the line
    to that form's letters - "0.00-1.00 of the line" - and painted `จังหวัด` with the name on
    Phuket's and Surin's seals, `STATE` beside `OYO` and `UNITY`, `JUDETUL` beside `CARAS-SEVERIN`;
    :func:`narrow_to` found the type-word form spelled, then the short form's first letters in
    what was left, and refused to narrow at all. Masks cover the name and nothing else (ruled
    2026-09-26 by Jens Nordmark (@nordmarj))."""
    fs = set(forms)
    return tuple(sorted(f for f in fs if not any(g != f and g in f for g in fs)))


def innermost_in(form: str, forms) -> str:
    """The narrowest of ``forms`` inside ``form`` - ``form`` itself where it holds none."""
    inside = [f for f in forms if f != form and f in form]
    return min(inside, key=lambda f: (len(f), f)) if inside else form


def _match(reading: str, forms, parts=(), short=(), abbreviations=()) -> tuple[str, str] | None:
    tight = fold_tight(reading)
    if not tight:
        return None
    words = {fold_tight(w) for w in fold_words(reading)}
    for form in sorted(forms, key=len, reverse=True):
        if form in tight and (len(form) >= ANYWHERE_AT or not _latin(form) or form in words
                              or tight.startswith(form) or tight.endswith(form)):
            return innermost_in(form, forms), "spells"
    for form in sorted(short, key=len, reverse=True):
        if form in words:
            return form, "spells"
    for form in sorted(abbreviations, key=len, reverse=True):
        if len(form) > 2 or not _latin(form):
            if form in words or tight == form:
                return form, "initials"
        elif _SEPARATED.fullmatch(reading.strip()) and tight == form:
            # Two Latin letters are a fragment of any word (`ND` read off `AND`, `AA` off a V and an R),
            # so they count only written apart, as initials are: `N★C`, `V R`, `V.I.`.
            return form, "initials"
    best = None
    for form in forms:
        if len(form) < (RESEMBLE_MIN if _latin(form) else RESEMBLE_MIN_OTHER):
            continue
        ratio = max((SequenceMatcher(None, form, tight[i:i + size]).ratio()
                     for size in (len(form) - 1, len(form), len(form) + 1) if 0 < size <= len(tight)
                     for i in range(len(tight) - size + 1)), default=0.0)
        if len(tight) < len(form) - 1 and 3 * len(tight) >= 2 * len(form) and _latin(form) and form in innermost(forms):
            # A reading shorter than every window above would never be compared at all (2026-10-05):
            # a tile cut across a ring hands back `MANGIL` off `MANGILAO`. It is read against the
            # name's own beginning and end - a word cut short - where it holds two thirds of the
            # name, and only against the name less its type word: read whole against `basragovernorate`,
            # the type word `GOVERNORATE` on its own resembled the name (measured on the 2026-10-05 run).
            # Latin forms only: a native form keeps its type word (`محافظةقنا`, `세종특별자치시`), and
            # `محافظة` or `특별자치시` read alone matched its beginning or end.
            cut = max(SequenceMatcher(None, form[:len(tight)], tight).ratio(),
                      SequenceMatcher(None, form[-len(tight):], tight).ratio())
            if cut >= SHORT_RESEMBLES_AT:     # `LIBER` off `alberta`'s motto stays out at 0.8
                ratio = max(ratio, cut)
        if ratio >= RESEMBLES_AT and (best is None or ratio > best[0]):
            best = (ratio, form)
    if best:
        return best[1], "resembles"
    for form in sorted(parts, key=len, reverse=True):
        if form in words or tight == form or (form in tight and (tight.startswith(form) or tight.endswith(form))):
            return form, "part"
    return None


# --- Is a new box the name? `--detect-text` under the ruling that masks cover the name ------------
#
# Masks cover the name and nothing else (ruled 2026-09-26 by Jens Nordmark (@nordmarj)), so a
# box `--detect-text` finds on a new file is painted only where one of its readings is the card's
# name as "What counts as the name" defines it - the matcher above, reversed Arabic, initials and
# resemblance included. A box possibly the name is kept painted as *unsure* too, for three
# reasons: a reading close to the name but not close enough to call, lettering
# in a script the card's names are not in, and a card named in a script no recogniser here reads.

NEAR_AT = 0.6          # a stretch of a reading this close to a name form: possibly the name, misread
NEAR_MIN = 4           # folded characters, name form and reading alike, before closeness counts
# Scripts some recogniser here reads well enough to tell a name from a motto (the default model and
# the RapidOCR ones in `textmask.SCRIPT_MODELS`). A card whose name is in another cannot: Tifinagh
# and Meitei have no recogniser at all, and the scripts Tesseract reads - Khmer, Burmese, Ge'ez,
# Armenian, Georgian and the Indian ones - are **finders only** (ruled 2026-09-28 by Jens Nordmark
# (@nordmarj)): they read between none and 11 of 18 names, so a reading that is not the name
# says nothing, and lettering on such a card stays `unsure` and painted however it reads.
READABLE = frozenset({"LATIN", "CJK", "HIRAGANA", "KATAKANA", "HANGUL", "THAI", "ARABIC", "CYRILLIC",
                      "DEVANAGARI", "GREEK", "TAMIL", "TELUGU", "KANNADA"})
PAINTS = ("name", "unsure")     # the classes :func:`classify` paints; every other is left


def scripts_of(text: str) -> set[str]:
    """The scripts a text's letters are in, as the first word of each letter's Unicode name."""
    return {unicodedata.name(c, "?").split(" ")[0] for c in text if unicodedata.category(c).startswith("L")}


@dataclass(frozen=True)
class CardNames:
    """What a card's box is compared with: its names, its country's and its capital's."""
    forms: tuple = ()
    parts: tuple = ()
    short: tuple = ()
    abbreviations: tuple = ()
    own: tuple = ()             # name_forms of the names the card shows, for narrowing a line to them
    scripts: frozenset = frozenset()    # the scripts the card's names are written in
    country: tuple = ((), ())   # (forms, short) of the country's names, on a subdivision's picture
    capital: tuple = ((), ())   # (forms, short) of the capital's, where the region is not its capital


def card_names(names, shown=(), capital=(), country=(), coextensive=False, vocab=None, shared=(),
               affixes=None) -> CardNames:
    """The :class:`CardNames` of a card whose names are ``names`` (every name it goes by), which
    shows ``shown``, whose capital is ``capital`` and whose country is named ``country`` (empty for
    a country card). With ``coextensive`` the region *is* its capital, whose name then counts as
    the region's (the coextensive-capital ruling). ``shared`` are the words its siblings' names
    share (:func:`shared_words`), which are no part of its name; ``affixes`` the type word their
    native names share (:func:`sibling_affixes`), which the name is also found without."""
    names = [n for n in names if n]
    if coextensive:
        names += [c for c in capital if c]
    capital_names = () if coextensive else [c for c in capital if c]
    return CardNames(name_forms(names, vocab, affixes), name_parts(names, vocab, shared), short_forms(names, vocab),
                     initials(names, vocab), name_forms([s for s in shown if s] or names, vocab, affixes),
                     frozenset(set().union(*(scripts_of(n) for n in names)) if names else ()),
                     (name_forms(country, vocab), short_forms(country, vocab)),
                     (name_forms(capital_names, vocab), short_forms(capital_names, vocab)))


def _near(form: str, tight: str) -> float:
    sizes = [s for s in (len(form) - 1, len(form), len(form) + 1) if 0 < s <= len(tight)] or [len(tight)]
    return max(SequenceMatcher(None, form, tight[i:i + s]).ratio() for s in sizes
               for i in range(len(tight) - s + 1))


def classify(readings, card: CardNames, script_readings=(), finder_readings=()) -> tuple[str, str]:
    """``(class, why)`` for one detected box under the ruling that masks cover the name, from every reading of it.

    `name` - a reading is the card's name (:func:`match`); `unsure` - possibly the name: a reading
    within :data:`NEAR_AT` of a name form, a script recogniser's reading in a script the card's
    names are not in (Malaysia's Jawi), or a card named in a script nothing here reads. Both are
    painted (:data:`PAINTS`). Otherwise `country`, `capital`, `date` or `other`, left unpainted.
    ``script_readings`` are the readings a script recogniser made, a subset of ``readings``.
    ``finder_readings`` are a finder-only recogniser's (Tesseract's, ruled 2026-09-28): tried with
    :func:`match` for the name and for nothing else - not closeness, not a script, not the country.
    """
    readings = [r for r in readings if r and r.strip()]
    for text in readings:
        found = match(text, card.forms, card.parts, card.short, card.abbreviations)
        if found:
            return "name", f"{found[1]} `{found[0]}` in `{text}`"
    for text in (r for r in finder_readings if r and r.strip()):
        found = match(text, card.forms, card.parts, card.short, card.abbreviations)
        if found:
            return "name", f"{found[1]} `{found[0]}` in `{text}`, read by a finder"
    for text in readings:
        tight = fold_tight(text)
        for variant in (tight, fold_tight(text[::-1])) if scripts_of(text) & {"ARABIC"} else (tight,):
            if len(variant) < 3:
                continue
            for form in card.forms:
                if len(form) >= NEAR_MIN and _near(form, variant) >= NEAR_AT:
                    return "unsure", f"`{text}` is close to `{form}`, possibly the name misread"
    for text in script_readings:
        letters = scripts_of(text)
        if sum(1 for c in text if unicodedata.category(c).startswith("L")) >= 2 and letters \
                and not letters & card.scripts and not match(text, card.country[0], (), card.country[1]):
            return "unsure", (f"`{text}` is in {'/'.join(sorted(letters))}, a script the card's names "
                              "are not written in, so possibly the name")
    unread = set(card.scripts) - READABLE
    if unread:
        return "unsure", (f"the card's name is in {'/'.join(sorted(unread))}, which no recogniser here "
                          "reads, so any lettering may be it")
    for text in readings:
        found = match(text, card.country[0], (), card.country[1], ())
        if found:
            return "country", f"the country's name, `{text}`"
    for text in readings:
        found = match(text, card.capital[0], (), card.capital[1], ())
        if found:
            return "capital", f"the capital's name, `{text}`, and the region is not its capital"
    main = readings[0] if readings else ""
    if main and sum(c.isdigit() for c in main) >= max(1, sum(c.isalpha() for c in main)):
        return "date", f"a date or number, `{main}`"
    return "other", f"a motto, a type word or other lettering, `{main}`"


def narrow_to(own, spans) -> tuple[float, float] | None:
    """The stretch ``(a, b)`` of a line, as fractions of its length, that a per-character reading
    ``spans`` (``[(char, x0, x1), ...]``) gives the card's own name ``own`` - or None where the
    line is little more than the name, no form is spelled, or the rest names the place again
    (`TUZI/TUZ`, Tuzi in Montenegrin and Albanian)."""
    folded = [fold_tight(ch) for ch, _, _ in spans]
    joined = "".join(folded)
    own = innermost(own)    # the name less its type word, never the form that carries it
    for form in sorted(own, key=len, reverse=True):
        at = joined.find(form)
        if at < 0:
            continue
        if len(joined) - len(form) < NARROW_EXTRA:
            return None
        rest = joined.replace(form, " ", 1)
        if any(len(f) >= 3 and f[:3] in rest for f in own):
            return None
        index = [i for i, f in enumerate(folded) for _ in f]
        a, b = spans[index[at]][1], spans[index[at + len(form) - 1]][2]
        return None if b - a >= NARROW_MAX else (max(0.0, a), min(1.0, b))
    return None


NARROW_EXTRA = 3       # folded letters beside the name for a line to be narrowed at all
NARROW_MAX = 0.85      # a span wider than this share of the line: the line is the name


def cut_line(points, a: float, b: float, size) -> tuple[float, ...]:
    """The stretch ``[a, b]`` of a line's quad ``points`` (pixels), along the line as
    :func:`rectify` reads it, as a quad in fractions of a picture of ``size`` (width, height)."""
    import math

    w, h = size
    p = [tuple(map(float, q)) for q in points]
    width = max(math.dist(p[0], p[1]), math.dist(p[2], p[3]))
    height = max(math.dist(p[0], p[3]), math.dist(p[1], p[2]))
    if width >= 2 and height / width >= 1.5:
        # rectify turned the line a quarter: its x runs from p0 towards p3.
        corners = [_lerp(p[0], p[3], a), _lerp(p[1], p[2], a), _lerp(p[1], p[2], b), _lerp(p[0], p[3], b)]
    else:
        corners = [_lerp(p[0], p[1], a), _lerp(p[0], p[1], b), _lerp(p[3], p[2], b), _lerp(p[3], p[2], a)]
    return tuple(round(min(1.0, max(0.0, v)), 4) for x, y in corners for v in (x / w, y / h))


def _banded(shape) -> bool:
    """A curved band (`maskband.Band`)? Its box and its inside are the band's own."""
    return type(shape).__name__ in ("Band", "ExactBand")


def _bbox(quad) -> tuple[float, float, float, float]:
    from .textmask import Arc

    if isinstance(quad, Arc):
        return quad.bounds()
    if _banded(quad):
        return quad.bounds()
    xs, ys = quad[0::2], quad[1::2]
    return min(xs), min(ys), max(xs), max(ys)


def covered(quad, other) -> float:
    """Share of ``quad``'s bounding box inside ``other``'s - or, where either is an arc (a ring's
    lettering band, `textmask.Arc`), of ``quad``'s own area inside ``other``'s, sampled: an arc's
    bounding box is most of the disc it is cut from, and would cover everything in the ring."""
    from .textmask import Arc

    if isinstance(quad, Arc) or isinstance(other, Arc) or _banded(quad) or _banded(other):
        return covered_by(quad, [other])
    a, b = _bbox(quad), _bbox(other)
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    area = (a[2] - a[0]) * (a[3] - a[1])
    return max(0.0, w) * max(0.0, h) / area if area > 0 else 0.0


def ruled_by_hand(row: dict) -> bool:
    """A box a person ruled on - except one turned off because it is **not the name**.

    That ruling is a claim about the lettering, and the check is what tests the claim: the name
    read where such a box lies is the claim failing, a defect rather than a ruling on record. Taken
    as a ruling, it would have hidden exactly the unpaint it was run to catch - until a person has
    looked at what the check found there and confirmed the claim (:data:`CONFIRMED_NOT_THE_NAME`)."""
    note = row.get("#note", "")
    return BY_HAND in note and (not says_not_the_name(note) or CONFIRMED_NOT_THE_NAME in note)         and SUPERSEDED not in note


def where(quad, rows, arc=()) -> tuple[str, list[int]]:
    """Where a finding lies against a file's table rows ``[(line, row), ...]``, and the lines there.

    A row is there when it holds :data:`OVERLAP_AT` of the reading, or the reading holds that much
    of the row. A polar reading is measured by its ``arc`` (:meth:`Window.arc_of`), the chain of
    short quads along its letters, never by ``quad``, the upright box round the whole curve: that
    box is mostly the disc inside the ring and the lettering beside it, so a painted name at one
    end of an arc lies inside the box of the type phrase read along the rest of it - iLembe's
    `UMASIPALA WESIFUNDA`, left legible as a type phrase is, held 0.65 of the painted `ILEMBE`
    band in its box and 0.18 of it in its arc."""
    from .textmask import MaskProblem, paints, parse_quad

    there = []
    for line, row in rows:
        try:
            if not row.get("quad", "").strip():
                continue
            other = parse_quad(row["quad"])
            # Either way round: a whole line in the table over one word read here, or one word
            # boxed in the table inside a whole line read here.
            if arc:
                share = max(_chain_inside(arc, other), covered_by(other, arc))
            else:
                share = max(covered(quad, other), covered(other, quad))
            if share >= OVERLAP_AT:
                there.append((line, row))
        except MaskProblem:
            continue
    lines = [line for line, _ in there]
    if any(paints(row) for _, row in there):
        return PAINTED, lines
    if any(ruled_by_hand(row) for _, row in there):
        return RULED, lines
    kept = [line for line, row in rows if ruled_by_hand(row) and keeps_whole(row)]
    if kept:
        return RULED, lines or kept[:1]
    if there:
        return UNPAINTED, lines
    return NO_BOX, lines


def table_readings(row: dict) -> list[str]:
    """What the table says a box reads: its `text`, and every reading its `#note` quotes."""
    return [row.get("text", "")] + _QUOTED.findall(row.get("#note", ""))


@dataclass(frozen=True)
class Finding:
    code: str
    asset: str            # the deck basename: `KE-12-e1.png`
    file: str             # the source, as the table writes it
    sha: str
    reading: str
    reader: str
    score: float
    form: str             # the folded name it spells or resembles
    kind: str             # spells | resembles | part
    where: str            # painted | unpainted-box | no-box | ruled
    quad: tuple[float, ...]
    lines: tuple[int, ...]  # masks.tsv lines (1 = header) lying there
    variant: str = PLAIN    # how the picture was read: plain | polar | tiles | table
    # A polar finding's arc, as short quads following it (picture fractions): the shape a chain
    # of hand boxes over that lettering would take.
    arc: tuple[tuple[float, ...], ...] = ()

    def as_dict(self) -> dict:
        return asdict(self)


def table_findings(code: str, asset: str, file: str, sha: str, rows, forms, parts=(), short=(),
                   abbreviations=()) -> list[Finding]:
    """Unpainted boxes whose own recorded readings spell the name, ruled or not."""
    from .textmask import MaskProblem, parse_quad

    out = []
    # A ruling by hand keeping the whole picture as published (:data:`KEPT`) covers every finding on
    # its file, the table's own readings included: Fiorentino's flag, kept unmasked on 2026-10-13
    # (ruled by Jens Nordmark (@nordmarj)), still holds its superseded detector boxes
    # and the 2026-09-29 serif boxes, each recording `FIORENTINO`, which no paint covers any more.
    kept = any(ruled_by_hand(r) and keeps_whole(r) for _, r in rows)
    for line, row in rows:
        if row.get("use", "").strip().lower() != "no" or not row.get("quad", "").strip():
            continue
        if labels_only(row):
            continue
        for reading in table_readings(row):
            found = match(reading, forms, parts, short, abbreviations)
            if found:
                try:
                    quad = parse_quad(row["quad"])
                except MaskProblem:
                    quad = ()
                inside = painted_inside(quad, rows, forms, parts, short, abbreviations,
                                        reading=reading) if quad else []
                # A row a person replaced takes its replacement's state (:func:`painted_over`,
                # :func:`ruled_over`): painted where the file paints the card's name, ruled where the
                # replacement was itself turned off by a later ruling, else still unpainted.
                superseded = not inside and bool(quad) and replaced(row)
                if superseded:
                    inside = painted_over(quad, rows, forms, parts, short, abbreviations)
                ruled = ruled_by_hand(row) or kept or \
                    (superseded and bool(ruled_over(rows, forms, parts, short, abbreviations)))
                place = PAINTED_INSIDE if inside else RULED if ruled else UNPAINTED
                out.append(Finding(code, asset, file, sha, reading, "masks.tsv", float(row.get("score") or 0),
                                   found[0], found[1], place, _as_quad(quad), (line, *inside), TABLE))
                break
    return out


# A turned-off row whose `text` labels something other than what its own box reads (ruled
# 2026-10-07 by Jens Nordmark (@nordmarj)): a box of a letter-by-letter chain carries the whole
# chain's reading (Tokat's six letter boxes each say `TOKAT`, Kitui's giraffe heads `ERNMENT OF KITUI
# CO`), and a row the picture's recreated masks replaced is history. Neither says the name lies in
# its box, so the table check passes over it; the picture is still read three ways off the output.
RECREATED = "masks recreated from its unmasked reading"
_CHAIN = re.compile(r"\bbox \d+ of \d+ over\b|one letter of the card's own name|letter by letter")


def labels_only(row: dict) -> bool:
    """A turned-off row whose recorded text is a chain's or a replaced set's label, not a reading
    of its own box (:data:`RECREATED`, :data:`_CHAIN`)."""
    note = row.get("#note", "")
    return RECREATED in note or bool(_CHAIN.search(note))


def _as_quad(shape) -> tuple[float, ...]:
    """A finding's `quad`: the shape itself, or an arc's bounding box as a quad - the report keeps
    eight numbers a box, and says which line of the table the arc is."""
    from .textmask import Arc

    if isinstance(shape, Arc) or _banded(shape):
        x0, y0, x1, y1 = shape.bounds()
        return (x0, y0, x1, y0, x1, y1, x0, y1)
    return tuple(shape)


def painted_inside(quad, rows, forms, parts=(), short=(), abbreviations=(), reading="") -> list[int]:
    """The lines of painted rows lying inside ``quad`` whose own readings name the card - or, where
    none does, of the painted rows naming the card that together cover it.

    A line narrowed to the name's span is turned off and its name painted by a row of its own
    inside it - `--detect-text`'s `narrowed` row, or a `hand` row drawn over the name - so the
    turned-off line still reads the name while the name is painted. Both tests are needed: a
    painted row that lies elsewhere paints nothing of this box, and one inside it that does not
    read the name (a motto beside it) leaves the name standing.

    **The other way round is the same fact** (2026-09-29): a letter box turned off because a
    ring's whole lettering band is now painted over it (an `arc` row, ruled 2026-09-29 by Jens
    Nordmark (@nordmarj), or boxes painted exactly) lies *inside* the paint. So a box
    :data:`INSIDE_AT` covered by the union of painted rows naming the card is painted too -
    measured on the shapes themselves (:func:`covered_by`), since an arc's bounding box is most of
    its disc, and on the box's middle (:data:`CORE_SHARE`), where its letter is.

    **Initials painted letter by letter** (2026-10-07): North Carolina's `N★C` line is turned
    off and its N and C painted by two boxes of their own, the star between kept as design. Neither
    box reads the name alone, so where none of the above answers, the painted rows lying inside the
    box whose texts, read left to right, spell every letter of its ``reading`` paint it too."""
    from .textmask import MaskProblem, paints, parse_quad

    out, over, letters = [], [], []
    for line, row in rows:
        if not paints(row) or not row.get("quad", "").strip():
            continue
        try:
            other = parse_quad(row["quad"])
        except MaskProblem:
            continue
        if not any(match(text, forms, parts, short, abbreviations) for text in table_readings(row)):
            if reading and covered(other, quad) >= INSIDE_AT:
                letters.append((_left(other), line, row.get("text", "")))
            continue
        if covered(other, quad) >= INSIDE_AT:
            out.append(line)
        elif covered(quad, other) > 0:
            over.append((line, other))
    if out:
        return out
    if over and covered_by(_core(quad), [other for _, other in over]) >= INSIDE_AT:
        return [line for line, _ in over]
    if letters and fold_tight("".join(text for _, _, text in sorted(letters))) == fold_tight(reading):
        return [line for _, line, _ in sorted(letters)]
    return []


def _left(shape) -> float:
    """A shape's left edge, to read boxes in the order their letters stand."""
    return shape.bounds()[0] if hasattr(shape, "bounds") else min(shape[0::2])


REPLACED = ("superseded by a later ruling", "replaced by")


def replaced(row: dict) -> bool:
    """A row a person turned off and replaced with another (`superseded by a later ruling`, `replaced
    by ...` in its `#note`): a chain of hand boxes swapped for one arc or band, a whole line cut to
    the name."""
    note = row.get("#note", "")
    return BY_HAND in note and any(mark in note for mark in REPLACED)


def painted_over(quad, rows, forms, parts=(), short=(), abbreviations=()) -> list[int]:
    """The lines of the painted rows naming the card on the same file - the replacement.

    **For a replaced row only** (measured 2026-10-05): every box of a hand chain records the
    whole line it was drawn over (`จังหวัดสุรินท์`, `NORTHERN GOVERN`), so once the chain is
    replaced by a band over the name alone, the boxes standing on the type word still "read" the
    name and no painted row lies inside them, nor even touches them (a box on the type word) - 454
    table readings on 48 pictures, every one looked at with the name painted. A replacement naming
    the card on the same file is the record that the box was dealt with; whether the name is still
    legible is what the check's own three readings test, and a replaced row on a file holding no
    painted row naming the card still counts as unpainted.

    **Whatever the box recorded** (2026-10-18), not only a box that recorded more than the name: a
    box recording the name alone need not lie under the paint. The replaced boxes that do not were
    each moved for a reason their `#note` gives - a box that cut São Nicolau's ring, Kratovo's chain
    box over the date `1213`, Aguadilla's slab over the arms - and a box a person replaced *because*
    it was in the wrong place is exactly the one its replacement does not cover."""
    from .textmask import MaskProblem, paints, parse_quad

    out = []
    for line, row in rows:
        if not paints(row) or not row.get("quad", "").strip():
            continue
        try:
            other = parse_quad(row["quad"])
        except MaskProblem:
            continue
        if any(match(reading, forms, parts, short, abbreviations) for reading in table_readings(row)):
            out.append(line)
    return out


def ruled_over(rows, forms, parts=(), short=(), abbreviations=()) -> list[int]:
    """The lines of the rows naming the card on the same file that a later ruling by hand turned off.

    A replaced row's replacement may itself be turned off (2026-10-18): Kruševo's name, painted in
    two exact strips from 2026-10-02, has been dropped from the SVG by `assets.redact_text` since
    `REDACT_VERSION` 2, and the strips were turned off by hand on 2026-10-05 as painting nothing. The
    row they replaced is then as ruled as they are."""
    return [line for line, row in rows
            if row.get("use", "").strip().lower() == "no" and ruled_by_hand(row)
            and any(match(reading, forms, parts, short, abbreviations) for reading in table_readings(row))]


# The middle of a box, as a share of its size, that the union of painted rows must cover. A letter
# box is drawn round its letter with a margin, and the band that replaces a chain of them hugs the
# letters: over Turkey's rings the bands covered 0.51-0.80 of the letter boxes they replaced and
# all of every letter. Half a box covered is still half a box: its middle is half covered.
CORE_SHARE = 0.5


def _core(quad, share: float = CORE_SHARE):
    """``quad`` shrunk about its centre to ``share`` of its size (an arc or a band as it is)."""
    from .textmask import Arc

    if isinstance(quad, Arc) or _banded(quad):
        return quad
    cx, cy = sum(quad[0::2]) / 4, sum(quad[1::2]) / 4
    return tuple(c + (v - c) * share for v, c in zip(quad, (cx, cy) * 4))


COVER_GRID = 12   # points a side sampled in a box to measure how much of it painted quads cover


def covered_by(quad, others) -> float:
    """Share of ``quad``'s own area inside the union of the shapes ``others`` (quads or arcs),
    sampled on a :data:`COVER_GRID` grid over its bounding box (points outside ``quad`` itself do
    not count)."""
    x0, y0, x1, y1 = _bbox(quad)
    points = [(x0 + (x1 - x0) * (i + 0.5) / COVER_GRID, y0 + (y1 - y0) * (j + 0.5) / COVER_GRID)
              for i in range(COVER_GRID) for j in range(COVER_GRID)]
    points = [p for p in points if _in_quad(p, quad)]
    if not points:
        return 0.0
    return sum(any(_in_quad(p, other) for other in others) for p in points) / len(points)


def _chain_inside(chain, other) -> float:
    """Share of a chain of quads' own area (a polar reading's arc) inside the shape ``other``,
    sampled as :func:`covered_by` samples one quad, each piece weighted by its points."""
    inside = total = 0
    for piece in chain:
        x0, y0, x1, y1 = _bbox(piece)
        points = [(x0 + (x1 - x0) * (i + 0.5) / COVER_GRID, y0 + (y1 - y0) * (j + 0.5) / COVER_GRID)
                  for i in range(COVER_GRID) for j in range(COVER_GRID)]
        points = [p for p in points if _in_quad(p, piece)]
        total += len(points)
        inside += sum(_in_quad(p, other) for p in points)
    return inside / total if total else 0.0


def _in_quad(point, quad) -> bool:
    """Whether ``point`` lies inside the quad (either winding; a point on an edge counts), or inside
    the arc."""
    from .textmask import Arc

    if isinstance(quad, Arc) or _banded(quad):
        return quad.contains(*point)
    x, y = point
    corners = [(quad[i], quad[i + 1]) for i in range(0, 8, 2)]
    signs = []
    for (ax, ay), (bx, by) in zip(corners, corners[1:] + corners[:1]):
        cross = (bx - ax) * (y - ay) - (by - ay) * (x - ax)
        if cross:
            signs.append(cross > 0)
    return all(signs) or not any(signs)


# --- Reading a picture three ways -------------------------------------------------------------
#
# RapidOCR, read as `Detector.lines` reads it, finds nothing on most curved and ring lettering, for
# two reasons measured on 2026-09-26: its detector scores a box by the mean inside the box's
# bounding *rectangle* (`score_mode` "fast"), which on an arc is mostly background, so the line
# falls under the threshold; and a line it does find is cut out as that rectangle and read
# unstraightened, so an arc comes back as noise (`TOFHENE` for `NORTHERN GOVERNORATE`). So the
# check also reads each picture two more ways, and treats a reading from any of the three as a
# reading. Neither variant alone is enough: over the 904 pictures the plain pass read no line on,
# polar found 10 names and tiles 14, only 8 the same.
#
# - **polar**: the picture squared and unrolled about its centre (`cv2.warpPolar`), the outer part
#   of the radius kept, in both orientations - letter tops outward, for lettering over the top of a
#   ring, and inward read the other way round, for lettering along the foot - and cut into
#   overlapping windows, each of which holds a stretch of ring as a straight line.
# - **tiles**: the picture enlarged and cut into overlapping tiles, detected with the polygon
#   score (`det_score_mode` "slow"), each line cut out by a perspective-rectified crop (RapidOCR's
#   own `get_rotate_crop_image`) and read both ways up.
#
# Both detect at the check's own :data:`SENSITIVE` thresholds, and every line is read by the
# default recogniser and the country's script recognisers, as the plain pass is. The variants
# belong to the check, never to `--detect-text`, which is the instrument being checked.

POLAR_INNER = 0.25        # the inner share of the radius left out: the ring is in the outer part
# (measured 2026-10-03 on the 285 names drawn by eye: 0.25 reads 14 more than 0.45 - Thailand's
# seals 6 to 15 - for about a third more reading time and no more matches against other cards' names)
POLAR_WINDOW_DEG = 120    # one window's stretch of the ring
POLAR_STEP_DEG = 60       # windows start this far apart, so every word is whole in one of them
# The default `min`/736 limit blows each thin strip up about four-fold: 8-16 s a picture, same hits.
POLAR_DETECTION = {**SENSITIVE, "det_limit_type": "max", "det_limit_side_len": 960}
TILES_UP = 1200           # the long side a picture is enlarged to before tiling (never shrunk)
TILES_N = 2               # tiles per side
TILES_OVERLAP = 0.25      # of a tile's side, on each inner edge
TILES_DETECTION = {**SENSITIVE, "det_score_mode": "slow"}
ARC_SEGMENT = 1.0         # a polar finding's arc is cut into quads about this many line-heights long
ARC_MAX = 24


def rectify(rgb, points):
    """A line cut out along its own quad and warped upright - RapidOCR's `get_rotate_crop_image`,
    turned a quarter where the line stands on end. None for a degenerate quad."""
    import cv2
    import numpy as np

    pts = np.asarray(points, dtype=np.float32).reshape(4, 2)
    width = int(max(np.linalg.norm(pts[0] - pts[1]), np.linalg.norm(pts[2] - pts[3])))
    height = int(max(np.linalg.norm(pts[0] - pts[3]), np.linalg.norm(pts[1] - pts[2])))
    if width < 2 or height < 2:
        return None
    target = np.float32([[0, 0], [width, 0], [width, height], [0, height]])
    crop = cv2.warpPerspective(rgb, cv2.getPerspectiveTransform(pts, target), (width, height),
                               borderMode=cv2.BORDER_REPLICATE, flags=cv2.INTER_CUBIC)
    if height / width >= 1.5:
        crop = np.rot90(crop)
    return np.ascontiguousarray(crop)


@dataclass(frozen=True)
class Window:
    """A piece of a picture read on its own, and the map from its pixels back to the picture's
    fractions - which is what lets a finding in it be placed against `masks.tsv`."""
    image: object          # the RGB array read
    kind: str              # polar | tiles
    # polar: side of the squared picture, ring radius R, angle steps round it, first radius
    # column kept, rows of the band, top (letter tops outward) or bottom, first angle column
    # tiles: enlargement factor, the enlarged picture's size, the tile's offset in it
    params: tuple

    def to_fraction(self, x: float, y: float) -> tuple[float, float]:
        import math

        if self.kind == TILES:
            _, width, height, x0, y0 = self.params
            return (x + x0) / width, (y + y0) / height
        side, radius, steps, first, rows, top, start = self.params
        column = (start + x) % steps
        angle_step = column if top else steps - 1 - column
        radial = first + (rows - 1 - y if top else y)
        rho = radial * radius / int(radius)
        theta = angle_step * 2 * math.pi / steps
        return ((side / 2 + rho * math.cos(theta)) / side, (side / 2 + rho * math.sin(theta)) / side)

    def quad_of(self, points) -> tuple[float, ...]:
        """A window quad on the picture, in fractions: a tile maps straight back, corner for corner;
        a polar quad's corners alone would chord the arc it lies on, so its edges are sampled and
        the axis-aligned box round them is returned."""
        if self.kind == TILES:
            return tuple(round(min(1.0, max(0.0, v)), 4) for p in points
                         for v in self.to_fraction(float(p[0]), float(p[1])))
        xs, ys = [], []
        for x, y in self.along(points, 8):
            fx, fy = self.to_fraction(x, y)
            xs.append(fx)
            ys.append(fy)
        x0, y0 = max(0.0, min(xs)), max(0.0, min(ys))
        x1, y1 = min(1.0, max(xs)), min(1.0, max(ys))
        return tuple(round(v, 4) for v in (x0, y0, x1, y0, x1, y1, x0, y1))

    def arc_of(self, points) -> tuple[tuple[float, ...], ...]:
        """A polar quad as a chain of short quads following its arc on the picture."""
        import math

        p = [tuple(map(float, q)) for q in points]
        length = max(math.dist(p[0], p[1]), math.dist(p[3], p[2]))
        height = max(1.0, math.dist(p[0], p[3]), math.dist(p[1], p[2]))
        n = max(1, min(ARC_MAX, round(length / (height * ARC_SEGMENT))))
        out = []
        for i in range(n):
            a, b = i / n, (i + 1) / n
            corners = [_lerp(p[0], p[1], a), _lerp(p[0], p[1], b), _lerp(p[3], p[2], b), _lerp(p[3], p[2], a)]
            out.append(tuple(round(v, 4) for c in corners for v in self.to_fraction(*c)))
        return tuple(out)

    @staticmethod
    def along(points, n: int):
        p = [tuple(map(float, q)) for q in points]
        for i in range(4):
            for k in range(n):
                yield _lerp(p[i], p[(i + 1) % 4], k / n)


def _lerp(p, q, t: float) -> tuple[float, float]:
    return p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t


def polar_windows(rgb) -> list[Window]:
    """The picture's outer ring unrolled: squared, `cv2.warpPolar` about its centre, the outer
    ``1 - POLAR_INNER`` of the radius kept, in both orientations, cut into :data:`POLAR_WINDOW_DEG`
    windows every :data:`POLAR_STEP_DEG` - twelve windows."""
    import math

    import cv2
    import numpy as np
    from PIL import Image

    height, width = rgb.shape[:2]
    side = max(height, width)
    square = np.array(Image.fromarray(rgb).resize((side, side), Image.LANCZOS))
    radius = side / 2
    steps = int(round(2 * math.pi * radius))
    polar = cv2.warpPolar(square, (int(radius), steps), (side / 2, side / 2), radius,
                          cv2.WARP_POLAR_LINEAR + cv2.INTER_CUBIC)
    first = int(POLAR_INNER * radius)
    strip = np.ascontiguousarray(np.transpose(polar[:, first:], (1, 0, 2)))  # y radius out, x angle
    rows = strip.shape[0]
    size = int(steps * POLAR_WINDOW_DEG / 360)
    out = []
    for top, oriented in ((True, strip[::-1, :]), (False, strip[:, ::-1])):
        doubled = np.concatenate([oriented, oriented], axis=1)
        for start in range(0, steps, max(1, int(steps * POLAR_STEP_DEG / 360))):
            out.append(Window(np.ascontiguousarray(doubled[:, start:start + size]), POLAR,
                              (side, radius, steps, first, rows, top, start)))
    return out


def tile_windows(rgb) -> list[Window]:
    """The picture enlarged to :data:`TILES_UP` on its long side and cut into
    :data:`TILES_N` x :data:`TILES_N` tiles overlapping by :data:`TILES_OVERLAP`."""
    import numpy as np
    from PIL import Image

    height, width = rgb.shape[:2]
    factor = TILES_UP / max(height, width)
    if factor > 1:
        rgb = np.array(Image.fromarray(rgb).resize((round(width * factor), round(height * factor)), Image.LANCZOS))
        height, width = rgb.shape[:2]
    else:
        factor = 1.0
    th, tw = height / TILES_N, width / TILES_N
    out = []
    for i in range(TILES_N):
        for j in range(TILES_N):
            y0, y1 = max(0, int(i * th - TILES_OVERLAP * th)), min(height, int((i + 1) * th + TILES_OVERLAP * th))
            x0, x1 = max(0, int(j * tw - TILES_OVERLAP * tw)), min(width, int((j + 1) * tw + TILES_OVERLAP * tw))
            out.append(Window(np.ascontiguousarray(rgb[y0:y1, x0:x1]), TILES, (factor, width, height, x0, y0)))
    return out


@dataclass(frozen=True)
class Line:
    variant: str
    quad: tuple[float, ...]                   # picture fractions
    readings: tuple                           # textmask.Reading, every recogniser, every way up
    arc: tuple[tuple[float, ...], ...] = ()


class Reader:
    """The check's reader: the plain pass `textmask.Detector.lines` makes, and the two variants.

    Shares the detector's recognisers, so a script model is loaded once. Needs RapidOCR, as the
    detector does (`uv run --with rapidocr-onnxruntime`)."""

    def __init__(self, detector, variants=VARIANTS):
        from rapidocr_onnxruntime import RapidOCR

        self.detector = detector
        self.variants = tuple(variants)
        self._engines = {}
        threads = getattr(detector, "threads", {})
        if POLAR in self.variants:
            self._engines[POLAR] = RapidOCR(**POLAR_DETECTION, **threads)
        if TILES in self.variants:
            self._engines[TILES] = RapidOCR(**TILES_DETECTION, **threads)

    def lines(self, image, scripts: tuple[str, ...] = ()) -> list[Line]:
        from .textmask import composite

        out = []
        if PLAIN in self.variants:
            out += [Line(PLAIN, quad, tuple(readings)) for quad, readings in self.detector.lines(image, scripts)]
        rgb = composite(image)
        if POLAR in self.variants:
            out += self._read(POLAR, polar_windows(rgb), scripts, both_ways=False)
        if TILES in self.variants:
            out += self._read(TILES, tile_windows(rgb), scripts, both_ways=True)
        return out

    def _read(self, variant: str, windows, scripts, both_ways: bool) -> list[Line]:
        import numpy as np

        from .textmask import Reading, reader_name

        out = []
        for window in windows:
            found, _ = self._engines[variant](window.image, use_det=True, use_cls=False, use_rec=False)
            for points in found if found is not None else []:
                points = np.asarray(points, dtype=np.float32).reshape(4, 2)
                crop = rectify(window.image, points)
                if crop is None:
                    continue
                crops = [crop, np.ascontiguousarray(np.rot90(crop, 2))] if both_ways else [crop]
                readings = []
                for piece in crops:
                    for script in (None, *scripts):
                        text, score = self.detector.recognise(piece, script)
                        readings.append(Reading(reader_name(script) if script else "default", text, score, False))
                out.append(Line(variant, window.quad_of(points), tuple(readings),
                                window.arc_of(points) if variant == POLAR else ()))
        return out
