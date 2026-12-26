"""Which card answers need a qualifier, and what it should say.

The learner never sees a code. They see a map and type an answer, so two regions that share
a name produce two cards that are genuinely indistinguishable - and a region whose capital
has its own name produces a `capital -> place` card whose question and answer are the same
word. Measured over the current coverage, **290 units share a name with their own capital**
and 4 collide inside one country.

A qualifier fixes that, and this module decides **whether** one is needed. It never decides
**what it says**: the wording comes from ``assets/notes/types.tsv`` and from the country's
own card name, because that is a naming decision and naming decisions live in data.

Three collisions, three answers
-------------------------------

- **Against its own capital** - `Kagoshima` the prefecture against `Kagoshima` the city.
  Only the *type* separates them, so the type qualifier is the only one that works.
- **Against another unit in the same country** - Minsk city against Minsk region,
  Washington DC against Washington state. A country qualifier says nothing here; again the
  type.
- **Against a unit in another country** - `La Rioja` in Argentina and in Spain. Here the
  *country* is what distinguishes them, and the type usually does not: both are provinces.

Where both apply the parts are joined - `Córdoba (province, Argentina)` - because both
facts are needed: which Córdoba, and the province rather than the city.

Two rules keep it from making things worse
------------------------------------------

**A qualifier is only added where a collision is real.** Every one costs the learner
reading effort, so a unique name gets nothing.

**A type is never appended to a name that already carries it.** The settled naming policy
keeps the conventional English form, so `Kagoshima Prefecture` is the answer for 168 units -
and `Kagoshima Prefecture (prefecture)` would be the obvious way to ruin them.

A level-0 unit cannot take a country qualifier: its country is itself, and
`Georgia (Georgia)` helps nobody. It takes the type instead, which is where the existing
hand-written `Georgia (country)` and `Luxembourg (country)` come from.
"""

from __future__ import annotations

import collections
import re
from dataclasses import dataclass, field

from .text import fold_letters, fold_words

# A qualifier somebody typed into the master file. Recognised so it is not doubled: the
# base name is what collides, and the derived qualifier replaces whatever was there.
TRAILING_QUALIFIER_RE = re.compile(r"\s*\(([^)]*)\)\s*$")


@dataclass(frozen=True)
class Unit:
    """One card's identity, as far as collisions are concerned."""

    code: str
    country: str          # parent ISO 3166-1 alpha-3; its own code for a level-0 unit
    name: str             # resolved placeEng, qualifier included if one was typed
    category: str         # what the card says the unit is - its adjudicated `category` cell
    capital: str = ""     # resolved capitalEng, empty where none is known
    is_country: bool = False
    # The dataset's own word, kept only as the *fallback* key for the qualifier noun. The card's
    # own term is asked first, so `Chelyabinsk (oblast)` cannot sit under a card reading `oblast`
    # while the answer says `(region)`; but `types.tsv` has no row for every adjudicated word, and
    # falling through to its phrase verbatim would write `Astana (city of republican significance)`.
    # Where the term has no row, this does, and the run says so rather than quietly lengthening an
    # answer - a missing row is a word somebody has to choose, not a card to spoil.
    dataset_category: str = ""
    # A second-level card's first-level card, named in full as its own card names it (`cli.region_labeller`); empty
    # for every other card. The one thing that tells apart two units of one country alike in name and type.
    parent: str = ""

    @property
    def base(self) -> str:
        return base_name(self.name)


@dataclass
class Plan:
    """What to append, and what could not be fixed."""

    qualifiers: dict[str, str] = field(default_factory=dict)
    # Adjudicated category word -> the codes that wanted a qualifier for it and had to fall back
    # to the dataset's word, because `types.tsv` holds no row for it. Each is a qualifier noun
    # somebody has to choose; until then the card keeps the answer it had.
    no_qualifier_row: dict[str, list[str]] = field(default_factory=dict)
    # Collisions a qualifier cannot separate - two units alike in name *and* type. Reported
    # rather than papered over: a card that cannot be answered is worth a person knowing
    # about, and silently emitting two identical answers is the failure this module exists
    # to prevent.
    unresolved: list[tuple[str, ...]] = field(default_factory=list)


def base_name(name: str) -> str:
    """The name without any trailing parenthetical."""
    return TRAILING_QUALIFIER_RE.sub("", str(name or "")).strip()


def _fold(text: str) -> str:
    return " ".join(fold_words(text))


def _already_says(name: str, word: str) -> bool:
    """Does the name already contain this qualifier as a whole word?

    ``Kagoshima Prefecture`` must not become ``Kagoshima Prefecture (prefecture)``. Whole
    words only - ``Cork`` does not contain ``county`` and ``Islands`` is not ``island``.
    """
    if not word:
        return False
    haystack = fold_words(name)
    needle = fold_words(word)
    if not needle:
        return False
    return any(haystack[i:i + len(needle)] == needle for i in range(len(haystack)))


def plan(units: list[Unit], types: dict, country_names: dict[str, str]) -> Plan:
    """Decide every unit's qualifier.

    ``types`` maps a category to something with a ``.qualifier`` - see
    :func:`src.notedata.load_types`. ``country_names`` maps an ISO 3166-1 alpha-3 to the
    label its own card carries, which is the same string ``admin`` uses, so a country reads
    the same everywhere in the deck.
    """
    by_name: dict[str, list[Unit]] = collections.defaultdict(list)
    for unit in units:
        by_name[_fold(unit.base)].append(unit)

    result = Plan()
    for unit in units:
        peers = [p for p in by_name[_fold(unit.base)] if p.code != unit.code]
        same_country = [p for p in peers if p.country == unit.country]
        other_country = [p for p in peers if p.country != unit.country]
        # Its own capital shares its name: the classic `capital -> place` card whose
        # question and answer are the same word.
        self_titled = bool(unit.capital) and _fold(base_name(unit.capital)) == _fold(unit.base)

        parts: list[str] = []
        term = types.get(unit.category)
        type_word = getattr(term, "qualifier", "") if term else ""

        # A level-0 unit cannot take a country qualifier - its country is itself.
        needs_type = self_titled or bool(same_country) or (unit.is_country and bool(other_country))
        if needs_type and not type_word and unit.dataset_category:
            fallback = types.get(unit.dataset_category)
            type_word = getattr(fallback, "qualifier", "") if fallback else ""
            if type_word:
                result.no_qualifier_row.setdefault(unit.category, []).append(unit.code)
        if needs_type and type_word and not _already_says(unit.base, type_word):
            parts.append(type_word)

        # Alike in name and type inside one country, the type separates nothing: a second-level card names the
        # first-level card it lies in, in full - `Suzhou (prefecture-level city, Jiangsu)` and `(..., Anhui)` (ruled
        # 2026-12-24 by Jens Nordmark (@nordmarj), by quiz, as recommended: "Add the province").
        if unit.parent and any(p.category == unit.category for p in same_country) \
                and not _already_says(unit.base, unit.parent):
            parts.append(unit.parent)

        if other_country and not unit.is_country:
            label = country_names.get(unit.country, "")
            if label and not _already_says(unit.base, label):
                parts.append(label)

        if parts:
            result.qualifiers[unit.code] = ", ".join(parts)

    _record_unresolved(units, by_name, result)
    return result


def _record_unresolved(units, by_name, result: Plan) -> None:
    """Units left with the same answer even after qualifying."""
    final: dict[str, list[str]] = collections.defaultdict(list)
    for unit in units:
        qualifier = result.qualifiers.get(unit.code, "")
        answer = f"{unit.base} ({qualifier})" if qualifier else unit.base
        final[_fold(answer)].append(unit.code)
    for codes in final.values():
        if len(codes) > 1:
            result.unresolved.append(tuple(sorted(codes)))
    result.unresolved.sort()


def apply(name: str, qualifier: str) -> str:
    """``Kagoshima`` + ``prefecture`` -> ``Kagoshima (prefecture)``.

    Replaces a typed qualifier rather than nesting inside it, so re-deriving is idempotent.
    """
    if not qualifier:
        return name
    return f"{base_name(name)} ({qualifier})"
