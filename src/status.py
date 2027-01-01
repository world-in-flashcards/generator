"""Choosing one political status per region, from Wikidata and from what we already know.

`status` is the 31st note field: the political status as a phrase - `sovereign state`,
`oblast of Russia`, `unincorporated territory of the United States`. It exists because
`category` and `admin` compose only the easy cases; level 0 has four category values, far
too coarse for Greenland as a constituent country of the Kingdom of Denmark.

Wikidata's `P31` returns exactly that phrasing, but it is multi-valued and the extras are
often junk - Hong Kong has nine, including `nationality for sports`. So the value has to be
*chosen*, and this is the rule, measured before it was written:

======================  =====  =========================================================
one compound phrase     2,277  the only value containing "of" / "within" / "in"
sovereign state           194  level 0 only; a country is not "X of Y"
by specificity            121  the longest compound says strictly more
by our own category        46  where several compounds exist and one names our category
======================  =====  =========================================================

**2,638 of 2,840 records settle**, and 98.1% of the level-1 picks contain a parent name -
ours or Wikidata's own `P131` - which is the independent check that this is not just
plausible.

Two things the rule cannot do, and the two fallbacks that follow it:

- Some countries phrase the status with no "of" at all. `U.S. state` is fifty regions and
  one alias. :data:`ALIASES` covers those, keyed on the exact phrase.
- Where Wikidata gives a *settlement* type rather than an administrative one - Malta's
  local councils are genuinely towns and villages - our own `category` and `admin` compose
  the phrase instead.

Nothing invents a status. A region with no trustworthy source keeps an empty cell, which
is the honest state and can be filled later.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import judgements as _judgements
from .text import fold_tight

# Cards whose status is not "<category> of <country>", so it is typed and both fills leave it: a territory two
# countries claim, whose status names both, and the United Kingdom's ceremonial counties, council areas, counties, county
# boroughs and districts, whose status names England, Scotland, Wales or Northern Ireland.
# The rows: assets/notes/card_rulings.tsv, rows `status-kept`.
KEPT = _judgements.loaded()['status.KEPT']

# A phrase naming both the type and the parent. The junk values are bare nouns.
COMPOUND = re.compile(r"\b(of|within|in)\b", re.I)

# A status a region used to hold. Wikidata records what a place has ever been, so these
# sit beside the current one and win any "prefer the longest phrase" contest, being the
# more qualified of the two.
HISTORICAL = re.compile(r"\b(historical|historic|former|ancient|defunct|erstwhile)\b")
YEAR = re.compile(r"\b1[0-9]{3}\b|\b20[0-2][0-9]\b")

# A country's own status, which never takes the "X of Y" form.
SOVEREIGN = "sovereign state"

# Phrases that are correct but not compound, so the rule cannot see them. Keyed on the
# exact Wikidata string, and each one covers a whole class: `U.S. state` is fifty regions.
# Plurals are singularised - a status describes one region, not a category of them.
ALIASES = {
    "u.s. state": "state of the United States",
    "british overseas territories": "British Overseas Territory",
    "crown dependencies": "Crown Dependency",
    "unincorporated territory of the united states": "unincorporated territory of the United States",
}

# How a status was arrived at. Recorded per region so the fill can be audited, and so a
# later pass can revisit one class without touching the rest.
ONE_COMPOUND = "one-compound"
SOVEREIGN_STATE = "sovereign"
BY_CATEGORY = "by-category"
BY_SPECIFICITY = "by-specificity"
BY_ALIAS = "by-alias"
COMPOSED = "composed"
NONE = "none"
ORIGINS = (ONE_COMPOUND, SOVEREIGN_STATE, BY_CATEGORY, BY_SPECIFICITY, BY_ALIAS,
           COMPOSED, NONE)


# How a composed status's `#why` begins, and the only part of it anything may match on. The
# sentence after it has changed as the rule changed - it cited unit_types.tsv until that table was
# retired on 2026-09-19 - and 1,270 cells carry older wordings, so recognising a composed cell by
# the whole sentence would read every one of them as hand-written.
COMPOSED_MARK = "composed from this row's own category and admin"

# What each origin means, in the words the `#why` column records. Beside the rule rather
# than beside the writer, so a branch added here cannot ship without an explanation: the
# fill looks its origin up in this table and fails loudly if it is missing.
WHY = {
    ONE_COMPOUND: 'the only current "X of Y" value Wikidata P31 offers',
    SOVEREIGN_STATE: 'Wikidata P31 gives "sovereign state"; a country is not "X of Y"',
    BY_CATEGORY: ("the Wikidata P31 value naming the unit type this row's own category "
                  "already claims"),
    BY_SPECIFICITY: ('the most specific of several "X of Y" values in Wikidata P31, each '
                     "naming the parent P131 itself gives"),
    BY_ALIAS: ("a correct but non-compound Wikidata P31 phrase, mapped to its compound form through a "
               'fixed table of aliases - "U.S. state" is fifty regions and one table entry'),
    COMPOSED: (f"{COMPOSED_MARK}. Since 2026-09-18 this is "
               "the rule at level 1 rather than the fallback: once the category is adjudicated, "
               "the status is a phrase built from it, and Wikidata's P31 is not consulted. The "
               "English term is this row's own `category` cell, whose `#why` names every source "
               "weighed for it. The country is joined with `of`, or with `in` where "
               "the term already carries an of-phrase of its own"),
    NONE: "nothing chose this value",
}


@dataclass(frozen=True)
class Choice:
    status: str
    origin: str


def usable(value: str) -> bool:
    """Is this a status a region holds *now*?

    Wikidata records what a place has ever been. Bremen is an instance of `state of the
    German Confederation 1815-1848 & 1850-1866`; five Spanish autonomous communities are
    instances of `historical province of Spain`. Both are true and neither is the answer.

    Without this filter, preferring the longest phrase would reward exactly these, because a
    historical status carries more qualifying words than a current one.
    """
    folded = value.lower()
    if HISTORICAL.search(folded):
        return False
    return not YEAR.search(value)


def from_wikidata(values, level: int, category: str, types,
                  parents=()) -> Choice | None:
    """Pick one `P31` value, or ``None`` where the rule cannot choose.

    ``parents`` is Wikidata's own `P131`. It is the strongest filter available and costs
    nothing, because the phrase and the parent come from the same record: a status that
    does not name the parent Wikidata itself gives is describing something else. It is what
    separates `federated state of Germany` from `state in the Holy Roman Empire`, and what
    removes `data set of a specific country` from Goa.
    """
    values = [str(v).strip() for v in values if str(v).strip()]
    values = [v for v in values if usable(v)]
    if not values:
        return None

    if level == 0:
        for value in values:
            if fold_tight(value) == fold_tight(SOVEREIGN):
                return Choice(SOVEREIGN, SOVEREIGN_STATE)

    for value in values:
        alias = ALIASES.get(value.strip().lower())
        if alias:
            return Choice(alias, BY_ALIAS)

    compound = [v for v in values if COMPOUND.search(v)]
    if not compound:
        return None

    # Keep only the phrases that name the parent Wikidata itself gives. A status that does
    # not is describing something other than this region's place in its country.
    named = [v for v in compound
             if any(fold_tight(p) and fold_tight(p) in fold_tight(v) for p in parents)]
    if named:
        compound = named

    if len(compound) == 1:
        return Choice(compound[0], ONE_COMPOUND)

    # Several. Prefer the one naming the unit type we already believe it to be.
    term = types.get(category) if types else None
    wanted = fold_tight(term.english if term else category)
    matching = [v for v in compound if wanted and wanted in fold_tight(v)]
    if len(matching) == 1:
        return Choice(matching[0], BY_CATEGORY)

    # Otherwise the most specific phrase. Where one compound contains another the longer
    # says strictly more: `unincorporated territory of the United States` over
    # `territory of the United States`.
    pool = matching or compound
    longest = max(pool, key=len)
    if sum(1 for v in pool if len(v) == len(longest)) == 1:
        return Choice(longest, BY_SPECIFICITY)
    return None


def composed(term: str, admin: str, types=None) -> Choice | None:
    """``canton`` + ``Switzerland`` -> ``canton of Switzerland``.

    **`term` is the adjudicated English term, and is used as it stands.** It arrives from
    `unittypes.english`, which is the one place a unit's type is decided: the unit's own
    `category` cell, then `types.tsv`, then the raw word.

    **It is never resolved a second time through `types.tsv`**, because a term can itself be a
    category word somewhere else in the table, and a second pass silently replaces the answer -
    for 22 live units, measured 2026-09-18: Kiribati's `island group` would become
    `administrative division`, Aceh's `autonomous province` `autonomous okrug` - a Russian term
    for an Indonesian province - Yogyakarta's `special region` `province`, and North Korea's two
    categories, deliberately swapped, would swap back. The card's own `category` field is never
    resolved twice, so status and category would disagree on all 22.

    `types` is accepted and ignored, so the call sites in `choose` and the fills keep their
    shape; it is kept rather than removed because dropping it silently would turn a
    positional call into a wrong one.

    Refuses where either half is missing - a level-0 unit has no `admin`, and composing
    from nothing would invent a status rather than derive one.
    """
    english = (term or "").strip()
    if not english or not admin:
        return None
    return Choice(f"{english} {_joint(english)} {with_article(admin)}", COMPOSED)


# A term that already carries an of-phrase, where a second `of` is not English. Kazakhstan's
# Astana, Almaty and Shymkent are `cities of republican significance` - the country's own term,
# in English dress, used by its Bureau of National Statistics - and `city of republican
# significance of Kazakhstan` is a phrase nobody writes. Researched 2026-09-18; every
# candidate that composes with `of` discards the tier and files a first-level unit among the 87
# ordinary cities the Bureau counts separately.
_CARRIES_OF = re.compile(r"\bof\b")


def _joint(english: str) -> str:
    """``canton`` -> ``of``; ``city of republican significance`` -> ``in``.

    English joins a unit type to its country with `of` and switches to `in` when the type
    already spends its `of` - "one of three cities of republican significance **in**
    Kazakhstan", which is English Wikipedia's own wording. An `in` status is precedented
    here rather than novel: Kyiv and Sevastopol are each a `city in Ukraine`.

    It is a rule rather than a column because the condition is a fact about the phrase,
    visible in it, and a column would let one row say `of` where the words refuse it.
    """
    return "in" if _CARRIES_OF.search(english) else "of"


# A country whose English name takes "the" in running text. Composing without it would write
# `province of Democratic Republic of the Congo` and `municipality of Marshall Islands` into 105
# cells (measured 2026-09-15). A name that already carries its article (`The Bahamas`,
# `The Gambia`) is left as it is.
_TAKES_THE = re.compile(r"(?:Islands|Lands|Republic|Kingdom|States|Emirates|Federation)$|^(?:Republic|Democratic Republic|"
                        r"United|Central African|Federated States)\b|"
                        r"^(?:Netherlands|Philippines|Maldives|Comoros|Bahamas|Gambia)$|"
                        # 24 cards had none (2026-11-29 inspection, T2-295): `of the Caribbean Netherlands`, `of the Isle
                        # of Man`.
                        r"^(?:Caribbean Netherlands|Isle of Man)$")
# A name that is a unit type and what it is of - `Republic of Crimea`, `City of Zagreb`, `Department of La Libertad`,
# `Canton of Jura` - or a region named with its type word last - `Flemish Region`, `Tibet Autonomous Region` - takes
# "the" in running English (ruled 2026-11-29 by Jens Nordmark (@nordmarj), T7-475 and T1-270: `also the capital of the
# Republic of Crimea`, `the Flemish Region`). A closed list of type words, so `Port of Spain` and `Bay of Plenty` keep
# none; measured over every card name in the deck of 2026-11-29. A trailing qualifier is not part of the name.
# South Africa's `Sarah Baartman District Municipality` and `Buffalo City Metropolitan Municipality` take it too (ruled
# 2026-12-25 by Jens Nordmark (@nordmarj)): 48 card names, and no other; Latvia's `Cēsis Municipality` keeps none.
_TYPE_OF = re.compile(r"^(?:[A-Z][\w-]* )*(?:Arrondissement|Canton|City|Community|County|Department|Dependencies|"
                      r"District|Duchy|Emirate|Federation|Governorate|Kingdom|Municipality|Parish|Prefecture|"
                      r"Principality|Province|Region|Republic|State|States|Territory|Units) of ")
_REGION_LAST = re.compile(r"\b(?:Region|(?:District|Metropolitan) Municipality)$")
_QUALIFIER = re.compile(r"\s*\([^)]*\)\s*$")


def with_article(admin: str) -> str:
    """``Marshall Islands`` -> ``the Marshall Islands``, ``Republic of Crimea`` -> ``the Republic of Crimea``,
    ``Flemish Region`` -> ``the Flemish Region``; ``Seychelles``, ``Port of Spain`` and ``The Bahamas`` unchanged."""
    name = admin.strip()
    if name.lower().startswith("the "):
        return name
    bare = _QUALIFIER.sub("", name)
    if _TAKES_THE.search(bare) or _TYPE_OF.search(bare) or _REGION_LAST.search(bare):
        return f"the {name}"
    return name


def choose(values, level: int, category: str, admin: str, types,
           allow_composed: bool = True, parents=()) -> Choice:
    """The whole rule: composed at level 1, Wikidata at level 0, then nothing.

    **Level 1 derives, and does not read `P31` at all** (ruled 2026-09-18 by Jens Nordmark
    (@nordmarj)). `category` is adjudicated - every level-1 unit carries its own cell,
    with every source weighed for it in `#why` - so the status is a
    phrase built from two values this project defends, not a pick from a multi-valued source.
    It abolishes a whole class of defect rather than refusing it case by case: `administrative
    territorial entity of Georgia`, `town in Hungary`, `city or town in Armenia`, Argentina's
    `federal district` eight years after it was abolished, and Sevastopol's contested
    sovereignty are all `P31` answering a question this field does not ask. Measured first:
    2,951 of the 3,491 level-1 cells already held exactly the composed phrase, so the rule
    mostly makes explicit what was already true.

    **Level 0 still reads Wikidata**, and that is not a concession - it is why the field was
    added. A country card has an empty `admin` and one of three category values, so
    `unincorporated territory of the United States` and `special administrative region of
    China` cannot be composed from anything.

    A hand-typed cell in `regions.tsv` beats either, by the master file's one-cell precedence
    rule, so a unit whose political status genuinely exceeds its unit type can still say so.
    """
    if level == 0:
        picked = from_wikidata(values or (), level, category, types, parents)
        if picked:
            return picked
    if allow_composed:
        made = composed(category, admin, types)
        if made:
            return made
    # Level 1 with nothing to compose from: a category the register never answered, which is
    # the geoBoundaries placeholder case `allow_composed` already guards.
    picked = from_wikidata(values or (), level, category, types, parents) if level else None
    return picked or Choice("", NONE)
