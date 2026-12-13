"""`placeOri` from Wikidata's `P1705`, and the gates it has to pass first.

584 regions have no native name in any boundary dataset while Wikidata's `P1705` (native
label) has one. **Read side by side, a blind fill would have done real damage**, and each gate
below exists because the list contained its failure:

- **The code join points at another place.** Iran's provinces come back shifted - Kerman
  holds Lorestan's name, Lorestan Semnan's - Morocco's regions mix the 1997 and 2015 sets, and
  Afghanistan's Paktika and Paktya are swapped. :func:`same_place` requires the item's English
  label to be our English name, which catches every one.
- **The value is vandalism or a typo.** Najaf's `P1705` reads `النجف الأنجس`, "Najaf the
  impure"; Cusco's reads `Cuszo`; Marsa's has two strings run together. `P1705` and the item's
  label *in the same language* are separate fields edited separately, so :func:`label_agrees`
  requires them to agree.
- **The value is in the wrong language.** Vietnam's Mekong provinces come back in Khmer - true
  names, in Cambodia - so :func:`country_script` requires the country's script. Shan State
  comes back in Shan, in the same script as Burmese, so :func:`country_languages` also requires
  the language tag most of the country's values carry.
- **Brackets that do not pair** - Tunis's `ولاية تونس)`.
- **Several values** - Finland's Finnish and Swedish, Rwanda's four languages. Choosing is a
  naming decision, so nothing is written.

**The short form, as the file already writes it.** Where both exist, `placeOri` is
`Шумен` against Wikidata's `Област Шумен`, `Bayern` against `Freistaat Bayern`, `群馬` against
`群馬県` - 309 rows of it. So a type word Wikidata carries is dropped: an English one from
`types.tsv`'s own vocabulary, and a native one where most of a country's values share it in
the same place (`ولاية` before every Tunisian governorate, `область` after every Ukrainian
oblast). Derived from the values rather than typed, because a hand list of type words in
forty languages is exactly the kind of table that goes stale. **Only where the language leaves
the name intact** (:data:`UNINFLECTED`): in Georgian, Greek or Ukrainian the name next to the
type word is a genitive or an adjective, and the short form is left for a person.

**A native name the same as the English one is still written.** 610 of the 1,420 names already
in the file are - Cuba's `Pinar del Río`, Malta's `Birkirkara` - and Wikidata's spelling is
often the better one (`Għajnsielem` where the dataset had `Ghajnsielem`).
"""

from __future__ import annotations

import collections
import re
import time
import unicodedata

import requests

from .commons import _get
from .text import fold_tight
from .wikidata import ENDPOINT, current_code

BATCH = 150
PAUSE_SECONDS = 1.0

QUERY = """
SELECT ?code (STRAFTER(STR(?item), "entity/") AS ?qid) ?value (LANG(?value) AS ?lang) ?label ?english
WHERE {
  VALUES ?code { %s }
  ?item wdt:%s ?code .
  %s
  ?item wdt:P1705 ?value .
  OPTIONAL { ?item rdfs:label ?label . FILTER(LANG(?label) = LANG(?value)) }
  OPTIONAL { ?item rdfs:label ?english . FILTER(LANG(?english) = "en") }
}
"""

FILL = "fill"
SEVERAL = "several-values"
OTHER_PLACE = "names-another-place"
WRONG_SCRIPT = "script-differs-from-the-country"
LABEL_DISAGREES = "label-disagrees"
WRONG_LANGUAGE = "language-differs-from-the-country"
MALFORMED = "malformed"
INFLECTED = "short-form-would-be-inflected"
NO_VALUE = "no-value"
VERDICTS = (FILL, SEVERAL, OTHER_PLACE, WRONG_SCRIPT, WRONG_LANGUAGE, MALFORMED,
            LABEL_DISAGREES, INFLECTED, NO_VALUE)

# Languages where a type word sits beside a name without changing it: Turkish `Adana ili`,
# Arabic `ولاية تونس`, Hebrew `מחוז ירושלים`, Persian `استان قم`, Uzbek `Samarqand viloyati`,
# Mongolian `Архангай аймаг`, Tamil `கண்டி மாவட்டம்`, English `Delta State`. Removing the word
# leaves the name. Elsewhere it does not: Georgian `სამცხე-ჯავახეთის მხარე` is "region *of*
# Samtskhe-Javakheti", Greek `Επαρχία Λευκωσίας` "district *of* Nicosia", Ukrainian
# `Вінницька область` an adjective - and dropping the type word there writes a genitive or an
# adjective as if it were the name. A grammatical fact per language, so a table.
UNINFLECTED = {"tr", "ar", "he", "fa", "uz", "mn", "ta", "en"}

WHY = ("from Wikidata P1705, where the item's English label is our English name, its "
       "same-language label agrees, and the script and language are the country's; a type "
       "word is dropped to the file's short form only where the language leaves the name intact")

# Part of a name rather than its type: `Gilbert Islands`, `Johnston Atoll`, `Rotuma Island`.
NAME_WORDS = {"island", "islands", "atoll", "reef", "city", "town", "village"}

STRESS = "\u0301"
# Arabic elongation, typographic only: Monastir's P1705 is `المنستــير`.
TATWEEL = "\u0640"


def plain(text: str) -> str:
    """NFC, without the stress accent Cyrillic dictionaries add, and single-spaced.

    Only the accent left *uncomposed* after NFC is removed: `Терно́пільська` carries one no
    Cyrillic letter precomposes, while Greek `ί` and Latin `ó` are single characters after NFC
    and are untouched. Stripping every combining mark instead - the obvious move - turns
    Cyrillic `й` into `и` and deletes the vowels of Khmer, Lao and Thaana. Arabic's
    typographic elongation goes too.
    """
    text = unicodedata.normalize("NFC", text).replace(STRESS, "").replace(TATWEEL, "")
    return re.sub(r"\s+", " ", text).strip()


def script_of(text: str) -> str:
    """The script most of a string's letters are in: `LATIN`, `CYRILLIC`, `ARABIC`..."""
    counts = collections.Counter(unicodedata.name(ch, "?").split()[0]
                                 for ch in text if ch.isalpha())
    return counts.most_common(1)[0][0] if counts else ""


def english_types(terms) -> set[str]:
    """The single English type words to drop, from `types.tsv`'s `english` and `qualifier`."""
    words = {t.strip().lower() for t in terms if t and " " not in t.strip()}
    return words - NAME_WORDS


def english_core(name: str, types: set[str]) -> str:
    """A name without its trailing qualifier or English type words, folded for comparing."""
    name = re.sub(r"\s*\([^)]*\)\s*$", "", name)
    kept = [w for w in re.split(r"\s+", name) if w.lower().strip(",.") not in types]
    return fold_tight(" ".join(kept))


def affixes(values_by_country: dict[str, list[str]], share: float = 0.5,
            least: int = 3) -> dict[str, tuple[int, str]]:
    """``country -> (position, word)``: a first or last word most of its values share."""
    out: dict[str, tuple[int, str]] = {}
    for country, values in values_by_country.items():
        split = [v.split() for v in values]
        best = None
        for position in (0, -1):
            words = collections.Counter(w[position] for w in split
                                        if len(w) > 1 and w[position].lower() not in NAME_WORDS)
            if not words:
                continue
            word, count = words.most_common(1)[0]
            if count >= least and count >= share * len(values):
                if best is None or count > best[2]:
                    best = (position, word, count)
        if best:
            out[country] = (best[0], best[1])
    return out


def shorten(value: str, lang: str, affix: tuple[int, str] | None, types: set[str]) -> str:
    """The short form: the country's type word, or an English one, removed."""
    words = value.split()
    if affix and len(words) > 1 and words[affix[0]] == affix[1]:
        words.pop(affix[0])
    elif lang == "en" and len(words) > 1 and words[-1].lower() in types:
        words.pop()
    return " ".join(words)


def same_place(name: str, english_labels, types: set[str]) -> bool:
    core = english_core(name, types)
    return bool(core) and any(english_core(e, types) == core for e in english_labels if e)


def label_agrees(short: str, label: str, affix, lang: str, types: set[str]) -> bool:
    if not label:
        return False
    mine = fold_tight(short)
    theirs = fold_tight(shorten(plain(label), lang, affix, types))
    return bool(mine) and (mine == theirs or mine in fold_tight(label))


def country_script(card_native: str, values, least: int = 3, share: float = 0.8) -> str:
    """The script a country's native names are in: its own card's, else most of its values'.

    Turkey's card has no native name of its own, and without a fallback its 81 provinces
    could not be checked at all. The fallback needs several values agreeing, so one stray
    value cannot define a country's script by itself.
    """
    if card_native.strip():
        return script_of(card_native)
    scripts = collections.Counter(script_of(v) for v in values if script_of(v))
    if not scripts:
        return ""
    script, count = scripts.most_common(1)[0]
    return script if count >= least and count >= share * sum(scripts.values()) else ""


def country_languages(country_statements, region_statements) -> set[str]:
    """The language tags a country's native names should carry; empty means unchecked.

    The country item's own P1705 decides where it has one - Myanmar's is Burmese, which is
    what shows Shan State's `မိူင်းတႆး` to be Shan. Its regions cannot decide it by majority:
    each of Myanmar's states answers in its own language, a four-way tie. Where the country
    has no P1705, a clear majority of its regions' tags stands in, and a tie checks nothing.
    """
    own = {s["lang"] for s in country_statements if s.get("lang")}
    if own:
        return own
    tags = collections.Counter(s["lang"] for found in region_statements
                               for s in found if s.get("lang"))
    if not tags:
        return set()
    ranked = tags.most_common(2)
    if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
        return set()
    return {ranked[0][0]}


def malformed(value: str) -> bool:
    """Brackets that do not pair: Tunis's P1705 is `ولاية تونس)`."""
    return value.count("(") != value.count(")") or value.count("[") != value.count("]")


def decide(name: str, want: str, statements, affix, types: set[str], languages=()):
    """``(verdict, value)`` for one region.

    ``want`` is :func:`country_script`; ``languages`` is :func:`country_languages` for the
    region's country, and empty means it is not checked.
    """
    values = {plain(s["value"]): s for s in statements if plain(s.get("value", ""))}
    if not values:
        return NO_VALUE, ""
    if len(values) > 1:
        return SEVERAL, " | ".join(sorted(values))
    value, statement = next(iter(values.items()))
    lang = statement.get("lang", "")
    if not same_place(name, {s.get("english", "") for s in statements}, types):
        return OTHER_PLACE, value
    if not want or script_of(value) != want:
        return WRONG_SCRIPT, value
    # A name spelled the same as our English one - `Gaborone`, `Muyinga` - is the same in every
    # language, and its tag says nothing.
    if (languages and lang not in languages
            and english_core(value, types) != english_core(name, types)):
        return WRONG_LANGUAGE, value
    if malformed(value):
        return MALFORMED, value
    short = shorten(value, lang, affix, types)
    if not label_agrees(short, statement.get("label", ""), affix, lang, types):
        return LABEL_DISAGREES, value
    if short != value and lang.split("-")[0] not in UNINFLECTED and not (
            script_of(short) == "LATIN" and english_core(short, types) == english_core(name, types)):
        return INFLECTED, value
    return FILL, short


def cite(statements, written: str) -> str:
    """The evidence for one filled cell: the raw value, its language, its label, and the item.

    ``written`` is what went into the cell, so a shortened value says what it was shortened
    from - `Adana` reads as `Adana ili` in Wikidata, and a reader should not have to guess.
    """
    from . import evidence

    found = [s for s in statements if plain(s.get("value", ""))]
    if not found:
        return ""
    s = found[0]
    raw = plain(s["value"])
    parts = [f"P1705 {evidence.quoted(raw)} ({s.get('lang', '')})"]
    if written != raw:
        parts.append(f"type word dropped: {evidence.quoted(raw)} -> {evidence.quoted(written)}")
    if s.get("label"):
        parts.append(f"same-language label {evidence.quoted(plain(s['label']))}")
    return "; ".join(parts)


def pull(keys: dict[str, tuple[str, str]], session=None) -> dict[str, list[dict]]:
    """``our code -> statements``. ``keys`` maps our code to ``(property, external code)``."""
    http = session or requests.Session()
    by_external: dict[tuple[str, str], list[dict]] = collections.defaultdict(list)
    for prop in sorted({p for p, _ in keys.values()}):
        externals = sorted({e for p, e in keys.values() if p == prop})
        for start in range(0, len(externals), BATCH):
            batch = externals[start:start + BATCH]
            body = QUERY % (" ".join(f'"{c}"' for c in batch), prop, current_code(prop))
            response = _get(http, ENDPOINT, params={"query": body, "format": "json"},
                            accept="application/sparql-results+json")
            for row in response.json()["results"]["bindings"]:
                found = {k: v["value"] for k, v in row.items()}
                by_external[(prop, found["code"])].append(found)
            time.sleep(PAUSE_SECONDS)
    return {code: by_external.get(key, []) for code, key in keys.items()}
