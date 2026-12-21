"""`placeEng` - the card's answer - where Wikidata and Overture agree it is not what we emit.

A card's English name is the boundary dataset's unless `regions.tsv` overrides it, and the
datasets' English is often wrong: Latvia's municipalities read `Aizkraukles novads`,
Nicaragua's autonomous regions `North Carribean Coast` and the renamed `South Atlantic`, Djibouti's
region GADM's `Djiboutii`. Two sources answer the question independently of each other:

- **Wikidata**: the English label of the region's item, as `reports/wikidata.json` joined it by
  code (the geometry crosswalk's for a GADM unit), and its English Wikipedia title;
- **Overture Maps**: `names.common['en']` of the division that *is* the region - joined by code, or
  by geometry through `connections.counterpart` (`same`/`redrawn` only), never by name.

Neither is trusted alone - Overture writes `Ioanian Islands` - so a cell is filled only where both
give **the same name** and it is **not ours**, and each gate below stops a wrong fill that both
sources' agreement alone would let through:

- **A type word is not a difference.** `Helmand Province` and `Helmand` are one name; where ours
  differs from the sources only by a type word it stays (the naming policy keeps the unit type where
  English convention carries it, and no import drops a type word from ours), and
  where the two sources differ only by one they still agree. Type words are `types.tsv`'s own
  vocabulary, so the list is the file's, not a second one.
- **The written name carries a type word only as the country's cards do**: where ours carries one
  (`‘Adan Governorate`, or a native one most of the country shares, as Latvia's `novads`), or most
  of the country's cards do. Otherwise Afghanistan would read `Helmand Province` beside `Kabul`.
  A name left as a bare describing word (`Northern`, `Capital`) keeps the type word the sources give.
- **An established English name beats both.** Where English Wikipedia's title is ours less its
  type word - `Mogilev region`, `Chittagong Division` - ours stays.
- **Translate what describes, transliterate what names.** Where ours *is* the region's Latin-script
  native name and the agreed name is neither a respelling of it nor shares a word with it - Malta's
  `Bormla` against `Cospicua`, Iceland's `Suðurland` against `Southern Region` - an exonym or a
  translation would replace a name, and that is a question, not a fill.
- **The same place.** Where Overture's division names a Wikidata item and it is not the item the
  code join reached, the two sources describe different places however alike the names.
- **No collision `qualify.py` cannot separate**: Malta's `Żebbuġ Gozo` and `Żebbuġ Malta` would
  both be `Żebbuġ`, local councils of one country.
- **Level 0 follows the naming policy**: a country card takes the English Wikipedia title, so it is filled only
  where the title is the agreed name and is not shaped by disambiguation.

**Spelling**: where the two sources spell one name differently, the one English Wikipedia's title
uses, else Wikidata's - as `--fill-capitals` does. A spelling accented where the row's `placeOri`
is plain ASCII is left, since `tests/test_name_fields.py` reads that as a swap.
"""

from __future__ import annotations

import collections
import json
import re
import time
import unicodedata
from dataclasses import asdict, dataclass, replace
from difflib import SequenceMatcher
from pathlib import Path

from .qualify import base_name
from .text import fold_tight, fold_words

REPORT_FILE = "english.json"
BATCH = 150
PAUSE_SECONDS = 1.0

FILL = "fill"
TYPED = "typed-by-hand"
WITHHELD = "withheld"
NO_SOURCE = "no-source"
SEVERAL = "several-names-in-one-source"
ONE_SOURCE_AGREES = "one-source-agrees"
ONE_SOURCE_DIFFERS = "one-source-differs"
SAME = "same"
TYPE_WORD_ONLY = "differs-only-by-type-word"
BACKED = "one-source-backs-ours"
TITLE_BACKS_OURS = "wikipedia-title-backs-ours"
SOURCES_DISAGREE = "sources-disagree"
DIFFERENT_ITEMS = "different-wikidata-items"
EXONYM = "would-replace-the-native-name"
GENERIC = "bare-describing-word"
ACCENT = "accented-where-placeOri-is-plain"
COLLIDES = "would-collide"
COUNTRY_TITLE = "country-title-differs"
TITLE_DIFFERS = "wikipedia-title-names-another"
VERDICTS = (FILL, SAME, TYPE_WORD_ONLY, BACKED, TITLE_BACKS_OURS, ONE_SOURCE_AGREES, ONE_SOURCE_DIFFERS,
            SOURCES_DISAGREE, DIFFERENT_ITEMS, EXONYM, TITLE_DIFFERS, GENERIC, ACCENT, COLLIDES, COUNTRY_TITLE, SEVERAL,
            WITHHELD, NO_SOURCE, TYPED)

# The verdicts a person should see in questions.tsv: a disagreement that looks like a defect and
# that no two sources settle.
ASKED = {
    ONE_SOURCE_DIFFERS: "only one source answers, and its English name is not ours",
    SOURCES_DISAGREE: "Wikidata and Overture give different English names, and neither is ours",
    DIFFERENT_ITEMS: "Wikidata and Overture agree on a name that is not ours, but Overture's division "
                     "names a different Wikidata item",
    EXONYM: "Wikidata and Overture agree on an English name that would replace our Latin-script native "
            "name - an exonym or a translation, which is a naming decision under the naming policy of 2026-09-07",
    TITLE_DIFFERS: "Wikidata and Overture agree on an English name that is not ours, and English "
                   "Wikipedia's title is a third name",
    GENERIC: "Wikidata and Overture agree on a bare describing word with no type word to stand beside it",
    ACCENT: "Wikidata and Overture agree on a name accented where the row's placeOri is plain ASCII",
    COLLIDES: "Wikidata and Overture agree on a name another card of the country would share, "
              "which qualify.py cannot separate",
    COUNTRY_TITLE: "Wikidata and Overture agree on a country name that is not English Wikipedia's "
                   "title, or the title only disambiguates, under the naming policy of 2026-09-14",
}

WHY = ("the English name Wikidata's label and Overture's names.common['en'] agree on (Overture joined "
       "by code or by geometry, never by name), where ours differs by more than a type word and "
       "English Wikipedia's title does not back ours; a type word written only as the country's "
       "cards carry one")

# Words that describe *which* part rather than name it: a name made only of these is no answer.
GENERIC_WORDS = frozenset({
    "north", "south", "east", "west", "northern", "southern", "eastern", "western", "central", "centre",
    "center", "centrale", "northeast", "northwest", "southeast", "southwest", "northeastern",
    "northwestern", "southeastern", "southwestern", "far", "upper", "lower", "middle", "capital",
    "coast", "coastal", "interior", "inner", "outer", "greater", "new", "old", "the",
})
# Words `types.tsv` uses that are part of a name rather than its type: `Gilbert Islands`, `Johnston
# Atoll`, `Federation of Bosnia and Herzegovina`, `Free State`.
NOT_TYPE_WORDS = frozenset({"island", "islands", "atoll", "reef", "town", "village", "of", "the", "and",
                            "group", "park", "self", "governing"})
# Words that qualify a type word and go with it: `Autonomous Region`, `Special Municipality`.
#
# Only words that stand before a type word in an English name. `types.tsv` also has `union
# territory` and `local council`, and taking those words off turned El Salvador's `La Unión
# Department` into `La`.
MODIFIERS = frozenset({"autonomous", "special", "federal", "independent", "metropolitan", "indigenous",
                       "administrative", "statistical", "urban", "capital"})
# Type words that end a name without being its type: `Mexico City`, `Basque Country`, `Valencian
# Community`. Taken off only in front (`City of Kigali`).
NAME_ENDINGS = frozenset({"city", "country", "community"})
CONNECTORS = frozenset({"of", "de", "du", "des", "del"})


@dataclass(frozen=True)
class Vocabulary:
    types: frozenset
    modifiers: frozenset = MODIFIERS

    def is_type(self, word: str, trailing: bool = False) -> bool:
        w = fold_tight(word)
        return w in self.types and not (trailing and w in NAME_ENDINGS)

    def is_affix(self, word: str, trailing: bool = False) -> bool:
        w = fold_tight(word)
        return self.is_type(word, trailing) or w in self.modifiers


def vocabulary(terms, extra=()) -> Vocabulary:
    """The type words: every word of `types.tsv`'s category, English term and qualifier, less the
    ones that are part of names; ``extra`` adds words (tests, and `rayon`-style categories)."""
    words = set(extra)
    for category, term in dict(terms).items():
        for text in (category, getattr(term, "english", ""), getattr(term, "qualifier", "")):
            words |= {fold_tight(w) for w in fold_words(text)}
    return Vocabulary(frozenset(w for w in words if w and w not in NOT_TYPE_WORDS and w not in MODIFIERS))


# --- names ---------------------------------------------------------------------------------------


def _tokens(name: str) -> list[str]:
    return unicodedata.normalize("NFC", str(name or "")).split()


def split(name: str, vocab: Vocabulary, country: str = "") -> tuple[str, str, str]:
    """``(leading, base, trailing)``: the name with its type words taken off either end.

    A trailing parenthetical or ``, <country>`` disambiguator goes first (`Rabat, Malta`); then
    `Municipality of` / `District of` before the name and `Autonomous Region` after it. A type word
    only counts as one next to another word, so `Province 1` keeps a name and `Capital` stays.
    """
    text = base_name(unicodedata.normalize("NFC", str(name or "")).strip())
    text = re.sub(r"\s*\[[^\]]*\]\s*$", lambda m: " " + m.group(0).strip()[1:-1], text).strip()
    if country and "," in text:
        head, _, tail = text.rpartition(",")
        if fold_tight(tail) and fold_tight(tail) == fold_tight(country):
            text = head.strip()
    words = _tokens(text)
    lead: list[str] = []
    # `Municipality of Kavadarci`, `Emirate of Ajman`, `Autonomous Republic of Adjara`.
    for n in range(1, len(words) - 1):
        if (fold_tight(words[n]) in CONNECTORS and all(vocab.is_affix(w) for w in words[:n])
                and any(vocab.is_type(w) for w in words[:n])):
            lead, words = words[:n + 1], words[n + 1:]
            break
    else:
        # `Canton Capellen`
        n = 0
        while n < len(words) - 1 and vocab.is_type(words[n]):
            n += 1
        lead, words = words[:n], words[n:]
    trail: list[str] = []
    while len(words) > 1 and vocab.is_affix(words[-1], trailing=True) and (
            vocab.is_type(words[-1], trailing=True) or any(vocab.is_type(w, trailing=True) for w in trail)):
        trail.insert(0, words.pop())
    # A modifier left dangling in front of a type word taken: `Autonomous` of `... Autonomous Region`.
    while len(words) > 1 and trail and fold_tight(words[-1]) in vocab.modifiers:
        trail.insert(0, words.pop())
    return " ".join(lead), " ".join(words), " ".join(trail)


def stripped(name: str, vocab: Vocabulary, country: str = "") -> str:
    return split(name, vocab, country)[1]


_SAINT = re.compile(r"\b(St|Ste)\.?(?=\s)")


def _saint(text: str) -> str:
    """`St Helier` and `Saint Helier` compare alike: an abbreviation is not a second name."""
    return _SAINT.sub(lambda m: "Saint" if m.group(1) == "St" else "Sainte", str(text or ""))


def core(name: str, vocab: Vocabulary, country: str = "") -> str:
    """The name for comparing: folded, less its type words and disambiguator."""
    return fold_tight(_saint(stripped(name, vocab, country)))


def folded(name: str) -> str:
    return fold_tight(_saint(base_name(name)))


def carries_type(name: str, vocab: Vocabulary, native_affix: str = "") -> bool:
    """Whether a name ends in a type word - an English one, or ``native_affix`` (Latvia's `novads`)."""
    words = _tokens(base_name(name))
    if len(words) < 2:
        return False
    last = fold_tight(words[-1].strip("[]"))
    return vocab.is_type(last, trailing=True) or bool(native_affix and last == fold_tight(native_affix))


def native_affixes(names_by_country: dict[str, list[str]], least: int = 3, share: float = 0.5) -> dict[str, str]:
    """``country -> last word`` most of its cards' names share: a type word in the country's own
    language, learned rather than listed, as :func:`native.affixes` does for native names."""
    out = {}
    for country, names in names_by_country.items():
        last = collections.Counter(fold_tight(n.split()[-1]) for n in names if len(n.split()) > 1)
        if last:
            word, count = last.most_common(1)[0]
            if word and count >= least and count >= share * len(names):
                out[country] = word
    return out


def conventions(names_by_country: dict[str, list[str]], vocab: Vocabulary,
                affixes: dict[str, str] | None = None) -> dict[str, bool]:
    """``country -> True`` where most of its first-level cards' names end in a type word."""
    affixes = affixes or {}
    return {country: sum(carries_type(n, vocab, affixes.get(country, "")) for n in names) * 2 > len(names)
            for country, names in names_by_country.items() if names}


def generic(name: str) -> bool:
    words = fold_words(name)
    return bool(words) and all(w in GENERIC_WORDS for w in words)


def naming_words(name: str, vocab: Vocabulary, country: str = "") -> list[str]:
    """The folded words of a name that name it: not type words, describing words or `Atoll`."""
    return [w for w in (fold_tight(x) for x in fold_words(stripped(name, vocab, country)))
            if len(w) >= 3 and w not in GENERIC_WORDS and w not in NOT_TYPE_WORDS and w not in vocab.types]


def respelling(a: str, b: str, vocab: Vocabulary, country: str = "") -> bool:
    """Whether two names are one name written two ways, or share a naming word: `Toshkent` /
    `Tashkent`, `Nord-Kivu` / `North Kivu`, `Dienvidkurzemes` / `South Kurzeme` - not an exonym or a
    translation of the whole name (`Bormla` / `Cospicua`).

    Compared on the naming words only, since `Seenu Atoll` and `Addu Atoll` are two names and
    alike by half their letters."""
    wa, wb = naming_words(a, vocab, country), naming_words(b, vocab, country)
    ca, cb = "".join(wa) or core(a, vocab, country), "".join(wb) or core(b, vocab, country)
    if ca and cb and SequenceMatcher(None, ca, cb).ratio() >= 0.6:
        return True
    return any(x == y or (min(len(x), len(y)) >= 4 and (x in y or y in x)) for x in wa for y in wb)


def script_is_latin(text: str) -> bool:
    letters = [unicodedata.name(ch, "?").split()[0] for ch in text if ch.isalpha()]
    return bool(letters) and collections.Counter(letters).most_common(1)[0][0] == "LATIN"


def ascii_only(text: str) -> bool:
    return all(ord(c) < 128 for c in text)


# --- one region ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Region:
    code: str
    level: int
    country: str               # ISO3 of the parent; its own for a level-0 unit
    ours: str                  # the emitted placeEng, before any qualifier
    typed: str = ""            # the master file's placeEng cell
    category: str = ""
    native: str = ""           # the emitted placeOri
    native_cell: str = ""      # the master file's placeOri cell
    capital: str = ""
    dataset: str = ""          # where `ours` came from: gadm, ne, gb, ovt, or the level-0 layer


@dataclass(frozen=True)
class Division:
    id: str
    english: str = ""          # names.common['en']
    primary: str = ""
    wikidata: str = ""


@dataclass(frozen=True)
class Sources:
    items: tuple[str, ...] = ()                 # Wikidata items the code join reached
    labels: tuple[str, ...] = ()                # their English labels
    titles: tuple[str, ...] = ()                # their English Wikipedia titles
    overture: tuple[Division, ...] = ()
    overture_join: str = ""

    @property
    def overture_names(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(d.english for d in self.overture if d.english))


@dataclass(frozen=True)
class Verdict:
    verdict: str
    value: str = ""
    wikidata: str = ""
    overture: str = ""
    title: str = ""
    detail: str = ""


def _distinct(values) -> list[str]:
    """Distinct names, one per spelling once folded."""
    seen: dict[str, str] = {}
    for v in values:
        if folded(v):
            seen.setdefault(folded(v), v)
    return list(seen.values())


def choose_spelling(forms: list[str], titles, vocab: Vocabulary, country: str) -> str:
    """Of the sources' bases, the one English Wikipedia's title writes, else the first (Wikidata's)."""
    bases = [stripped(f, vocab, country) for f in forms]
    for title in titles:
        t = stripped(title, vocab, country)
        for b in bases:
            if b == t:
                return b
    return bases[0]


def with_type(base: str, forms: list[str], titles, vocab: Vocabulary, country: str) -> str:
    """``base`` with the type word one of the sources (or the title) puts after the same name."""
    for form in list(forms) + list(titles):
        lead, name, trail = split(form, vocab, country)
        if trail and fold_tight(name) == fold_tight(base):
            return f"{base} {trail}"
    for form in forms:
        lead, name, trail = split(form, vocab, country)
        if lead and fold_tight(name) == fold_tight(base):
            return f"{lead} {base}"
    return ""


def decide(region: Region, src: Sources, vocab: Vocabulary, convention: bool = False,
           native_affix: str = "", withheld: bool = False, country_name: str = "") -> Verdict:
    """One region's verdict, before the collision gate (:func:`plan`).

    ``convention`` is :func:`conventions` for the region's country; ``native_affix`` its learned
    native type word (:func:`native_affixes`); ``country_name`` the country card's name, for a
    ``, <country>`` disambiguator.
    """
    if region.typed.strip():
        return Verdict(TYPED)
    if withheld:
        return Verdict(WITHHELD)
    country = "" if region.level == 0 else country_name
    labels, names = _distinct(src.labels), _distinct(src.overture_names)
    titles = tuple(t for t in src.titles if t)
    common = dict(wikidata=" | ".join(labels), overture=" | ".join(names), title=" | ".join(titles))
    if len(labels) > 1 or len(names) > 1:
        return Verdict(SEVERAL, **common)
    ours = region.ours
    cmp_ = (lambda n: folded(n)) if region.level == 0 else (lambda n: core(n, vocab, country))  # noqa: E731
    title_backs = region.level > 0 and any(cmp_(t) and cmp_(t) == cmp_(ours) for t in titles)
    if not labels and not names:
        return Verdict(NO_SOURCE, **common)
    if not labels or not names:
        only = (labels or names)[0]
        if folded(only) == folded(ours) or cmp_(only) == cmp_(ours):
            return Verdict(ONE_SOURCE_AGREES, **common)
        if title_backs:
            return Verdict(TITLE_BACKS_OURS, **common)
        return Verdict(ONE_SOURCE_DIFFERS, **common)
    w, o = labels[0], names[0]
    if not cmp_(w) or cmp_(w) != cmp_(o):
        if cmp_(ours) in (cmp_(w), cmp_(o)) or folded(ours) in (folded(w), folded(o)):
            return Verdict(BACKED, **common)
        if title_backs:
            return Verdict(TITLE_BACKS_OURS, **common)
        return Verdict(SOURCES_DISAGREE, **common)
    if folded(ours) in (folded(w), folded(o)):
        return Verdict(SAME, **common)
    if region.level == 0:
        # The naming policy: a country card is named by its English Wikipedia title, unless the title only
        # disambiguates. The agreed name must be the title itself.
        title = next((t for t in titles if folded(t) == folded(w)), "")
        if not title or "(" in title or "," in title:
            return Verdict(COUNTRY_TITLE, **common)
        return _gated(region, src, Verdict(FILL, value=title, **common), vocab, country, native_affix)
    if cmp_(ours) == cmp_(w):
        return Verdict(TYPE_WORD_ONLY, **common)
    if title_backs:
        return Verdict(TITLE_BACKS_OURS, **common)

    base = choose_spelling([w, o], titles, vocab, country)
    keep = carries_type(ours, vocab, native_affix) or convention
    value, how = base, "no type word, as the country's cards"
    if keep or generic(base):
        typed_form = with_type(base, [w, o], titles, vocab, country)
        if typed_form:
            value = typed_form
            how = ("type word kept, as ours carries one" if carries_type(ours, vocab, native_affix)
                   else "type word kept, as most of the country's cards carry one" if convention
                   else "type word kept, since the name alone is a describing word")
        elif generic(base):
            return Verdict(GENERIC, **common)
    return _gated(region, src, Verdict(FILL, value=value, detail=how, **common), vocab, country, native_affix)


def _gated(region: Region, src: Sources, v: Verdict, vocab: Vocabulary, country: str,
           native_affix: str = "") -> Verdict:
    """The gates a name both sources agree on still has to pass."""
    ours = region.ours
    if native_affix and len(ours.split()) > 1 and fold_tight(ours.split()[-1]) == native_affix:
        ours = " ".join(ours.split()[:-1])     # `Talsu novads` is compared as `Talsu`
    ovt_items = {d.wikidata for d in src.overture if d.wikidata}
    if ovt_items and src.items and not ovt_items & set(src.items):
        return replace(v, verdict=DIFFERENT_ITEMS, value="",
                       detail=f"Overture {', '.join(sorted(ovt_items))} / Wikidata {', '.join(src.items)}")
    if region.level > 0:
        # Ours is the local name where it is the row's placeOri or Overture's names.primary - most
        # rows have no placeOri, and Malta's `Bormla` is known to be native only from Overture.
        natives = [("placeOri", region.native.strip())] + [("Overture names.primary", d.primary.strip())
                                                           for d in src.overture]
        for where, native in natives:
            if (native and script_is_latin(native)
                    and (folded(native) == folded(region.ours)
                         or core(native, vocab, country) == core(region.ours, vocab, country))
                    and not respelling(v.value, ours, vocab, country)
                    # `Suðurland` is `Southern Region`: a describing word translates.
                    and not generic(stripped(v.value, vocab, country))):
                return replace(v, verdict=EXONYM, detail=f"ours is the local name: {where} {native!r}")
        # English Wikipedia naming a third name is a doubt the two sources' agreement does not settle:
        # Maldives' `Addu` is `Addu Atoll` in both and `Seenu Atoll` in the title.
        titles = [t for t in v.title.split(" | ") if t]
        if titles and not any(respelling(t, v.value, vocab, country) for t in titles):
            return replace(v, verdict=TITLE_DIFFERS, detail=f"English Wikipedia {v.title!r}")
    cell = region.native_cell.strip()
    if cell and cell != "-" and ascii_only(cell) and not ascii_only(v.value):
        plain = [f for f in (v.wikidata, v.overture) if ascii_only(f) and folded(f) == folded(v.value)]
        if not plain:
            return replace(v, verdict=ACCENT, detail=f"placeOri {cell!r}")
        base = stripped(plain[0], vocab, country)
        value = v.value.replace(stripped(v.value, vocab, country), base) if base else v.value
        if not ascii_only(value):
            return replace(v, verdict=ACCENT, detail=f"placeOri {cell!r}")
        v = replace(v, value=value, detail=f"{v.detail}; the unaccented spelling, as placeOri is plain")
    return v


# --- the whole run -------------------------------------------------------------------------------


def plan(regions: dict[str, Region], sources: dict[str, Sources], vocab: Vocabulary, types,
         withheld=frozenset(), country_names: dict[str, str] | None = None) -> dict[str, Verdict]:
    """Every region's verdict, the collision gate included.

    ``types`` is `types.tsv` as :func:`notedata.load_types` reads it, for :func:`qualify.plan`;
    ``country_names`` the English name each country's card carries, for the ``, <country>``
    disambiguator.
    """
    from . import qualify

    country_names = country_names or {}
    by_country: dict[str, list[str]] = collections.defaultdict(list)
    for r in regions.values():
        if r.level == 1:
            by_country[r.country].append(r.ours)
    affixes = native_affixes(by_country)
    convention = conventions(by_country, vocab, affixes)

    verdicts = {}
    for code, r in sorted(regions.items()):
        verdicts[code] = decide(r, sources.get(code, Sources()), vocab, convention.get(r.country, False),
                                affixes.get(r.country, ""), code in withheld, country_names.get(r.country, ""))

    def units(names):
        return [qualify.Unit(code=r.code, country=r.country, name=names.get(r.code, r.ours),
                             category=r.category.lower(), capital=r.capital, is_country=r.level == 0)
                for r in regions.values()]

    labels = {c: base_name(r.ours) for c, r in regions.items() if r.level == 0}
    before = {tuple(g) for g in qualify.plan(units({}), types, labels).unresolved}
    while True:
        proposed = {c: v.value for c, v in verdicts.items() if v.verdict == FILL}
        names = {**labels, **{c: base_name(v) for c, v in proposed.items() if regions[c].level == 0}}
        after = qualify.plan(units(proposed), types, names).unresolved
        new = [g for g in after if tuple(g) not in before]
        hit = {c for g in new for c in g if c in proposed}
        if not hit:
            return verdicts
        for c in hit:
            others = sorted({x for g in new if c in g for x in g} - {c})
            verdicts[c] = replace(verdicts[c], verdict=COLLIDES, detail=f"with {', '.join(others)}")


def cite(region: Region, src: Sources, v: Verdict, release: str) -> str:
    """The evidence for one filled cell: ours before, both raw values, the item and the division."""
    from .evidence import ITEM_URL, quoted

    parts = [f"ours before {quoted(region.ours)} ({region.dataset or 'dataset'} English name)",
             f"Wikidata label {quoted(v.wikidata)} " + " ".join(ITEM_URL + q for q in src.items)]
    if v.title:
        parts.append(f"English Wikipedia title {quoted(v.title)}")
    ids = " ".join(d.id for d in src.overture)
    parts.append(f"Overture {release} division {ids} names.common en {quoted(v.overture)}, "
                 f"joined {src.overture_join or 'by code'}")
    if v.value not in (v.wikidata, v.overture):
        parts.append(f"written {quoted(v.value)}: {v.detail}")
    elif v.detail:
        parts.append(v.detail)
    return "; ".join(parts)


# --- reading the sources -------------------------------------------------------------------------


NAMES_QUERY = """
SELECT (STRAFTER(STR(?item), "entity/") AS ?qid) ?label ?title WHERE {
  VALUES ?item { %s }
  OPTIONAL { ?item rdfs:label ?label . FILTER(LANG(?label) = "en") }
  OPTIONAL { ?article schema:about ?item ; schema:isPartOf <https://en.wikipedia.org/> ; schema:name ?title }
}
"""


def pull_names(items, session=None) -> dict[str, dict[str, str]]:
    """``item -> {label, title}``: the English label and English Wikipedia title, batched."""
    import requests

    from .commons import _get
    from .wikidata import ENDPOINT

    http = session or requests.Session()
    out: dict[str, dict[str, str]] = {}
    items = sorted(set(items))
    for start in range(0, len(items), BATCH):
        body = NAMES_QUERY % " ".join(f"wd:{q}" for q in items[start:start + BATCH])
        response = _get(http, ENDPOINT, params={"query": body, "format": "json"},
                        accept="application/sparql-results+json")
        for row in response.json()["results"]["bindings"]:
            qid = row["qid"]["value"]
            found = out.setdefault(qid, {"label": "", "title": ""})
            found["label"] = found["label"] or row.get("label", {}).get("value", "")
            found["title"] = found["title"] or row.get("title", {}).get("value", "")
        time.sleep(PAUSE_SECONDS)
    return out


def read_divisions(dest=None, release=None, assigned=None):
    """``(table, divisions)``: every country, dependency and region division of the release, in the
    shape :func:`capitals.overture_join` reads (``(division id, ())`` entries), and ``id ->
    Division``. Unlike `--capitals`' table, a division with no capital is here too."""
    import duckdb

    from . import overture

    assigned = assigned or {}
    glob = overture.parquet_glob("division", dest or overture.DEST, release or overture.RELEASE)
    con = duckdb.connect()
    con.execute("SET enable_geoparquet_conversion = false")
    rows = con.execute(f"""SELECT id, subtype, country, region, wikidata, names."primary", names.common['en']
                           FROM read_parquet('{glob}') WHERE subtype IN ('country', 'dependency', 'region')""").fetchall()
    con.close()
    info = {}
    countries, regions, divisions = (collections.defaultdict(list) for _ in range(3))
    for id_, subtype, country, region, qid, primary, english in rows:
        info[id_] = Division(id_, english or "", primary or "", qid or "")
        entry = (id_, ())
        divisions[id_].append(entry)
        if subtype in ("country", "dependency"):
            countries[country].append(entry)
            continue
        for code in {region, assigned.get(qid or ""), assigned.get(id_)} - {None, ""}:
            regions[code].append(entry)
    freeze = lambda table: {k: tuple(sorted(v)) for k, v in sorted(table.items())}  # noqa: E731
    return overture.Capitals(freeze(countries), freeze(regions), freeze(divisions)), info


def as_row(region: Region, src: Sources, v: Verdict) -> dict:
    return {"code": region.code, "level": region.level, "country": region.country, "ours": region.ours,
            "typed": region.typed, "category": region.category, "native": region.native,
            "native_cell": region.native_cell, "capital": region.capital, "dataset": region.dataset,
            "verdict": v.verdict, "value": v.value, "wikidata": v.wikidata, "overture": v.overture,
            "title": v.title, "detail": v.detail, "items": list(src.items), "labels": list(src.labels),
            "titles": list(src.titles), "overture_join": src.overture_join,
            "divisions": [asdict(d) for d in src.overture]}


def from_row(row: dict) -> tuple[Region, Sources]:
    """A report row back as the inputs that decided it, so the rules can be re-run offline."""
    region = Region(**{k: row.get(k, "") if k not in ("level",) else row.get(k, 0)
                       for k in Region.__dataclass_fields__})
    src = Sources(tuple(row.get("items") or ()), tuple(row.get("labels") or ()), tuple(row.get("titles") or ()),
                  tuple(Division(**d) for d in row.get("divisions") or ()), row.get("overture_join", ""))
    return region, src


def write_report(rows: list[dict], directory: Path, extra: dict | None = None) -> Path:
    path = Path(directory) / REPORT_FILE
    counts = collections.Counter(r["verdict"] for r in rows)
    payload = {"summary": {v: counts.get(v, 0) for v in VERDICTS}, **(extra or {}), "rows": rows}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def load_report(directory: Path) -> dict:
    path = Path(directory) / REPORT_FILE
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))
