"""What language the native-script fields of a note are written in.

`language` is **the language of `placeOri` and `capitalOri`** - settled
2026-09-11, and it needed settling because the field was in the schema with no definition
anywhere, which is why two cells had come to hold `Hungary` and `municipality`.

Wikidata's `P37` is the obvious source and it answers a **different question**: the official
language of the polity. The two coincide in a monolingual country and come apart exactly
where it matters -

    ZMB   ours=Bemba        P37=English        Zambia's official language *is* English
    MUS   ours=Morisyen     P37=English|French
    DEU.2_1  ours=German    P37=Standard High German

- so `P37` is usable only where it cannot disagree, and :func:`verdict` is the test for
that. Measured across the 408 rows where our file and `P37` both have an answer: 307 agree
exactly, 77 are compatible (ours lists several and `P37` names one of them), **24 disagree**.

The gate has two grains. **Disagreement is per country** - a country whose filled rows all
agree with `P37` is one where the official language and the native-name language are the
same language, and one row disagreeing disqualifies the whole country, which is
deliberately blunt. **Having a native name at all is per row**, and that ordering is the
correction that matters: per country, the test swallowed Nigeria's 31 states as verified on
the strength of one agreeing row, the country card, reading `English` beside a native name
of `Nigeria` - a row compatible with any language, evidencing none.

With the two grains right, **every fillable row today is `no-native-yet`**. Not one of the
200 is describing a native name that exists; each is a note for whoever writes one, which
is the honest description and not what the first version of this rule claimed.
"""

from __future__ import annotations

import collections
import re

# One P37 value, and every row of this country we can check agrees with it.
SAFE = "safe"
# One P37 value, and **this row has no native name**, so the question this field answers has
# not arisen for it. Filling it is a note for whoever writes that name later rather than a
# description of it, and it is marked unverified like any import.
#
# Decided per row and not per country, which is the correction that matters. Per country it
# swallowed Nigeria's 31 states as `safe` on the strength of one agreeing row - the country
# card, reading `English` beside a native name of `Nigeria`. A row whose native name is
# identical to its English one is compatible with any language and evidences none, and
# resting 31 fills on it is exactly the thin-evidence mistake this project keeps finding.
NO_NATIVE = "no-native-yet"
# One P37 value, nothing to check it against, and the country *does* have native names
# elsewhere. The question is live and we cannot answer it.
UNTESTED = "untested"
# Several P37 values. Afghanistan's provinces come back Pashto and Dari; which one the
# native name is in is a fact about the name, not about the province.
AMBIGUOUS = "ambiguous"
# Our file and P37 already disagree somewhere in this country.
CONTESTED = "contested"
VERDICTS = (SAFE, NO_NATIVE, UNTESTED, AMBIGUOUS, CONTESTED)

# The verdicts that may be written without a person looking first.
FILLABLE = (SAFE, NO_NATIVE)


def compatible(ours: str, theirs) -> bool:
    """Does what we already say sit comfortably with what Wikidata says?

    Ours may name several languages - `Irish / English` - and `P37` naming one of them is
    agreement, not conflict. The comparison is deliberately loose in that direction and
    strict in the other: `P37` offering a name ours does not contain is a disagreement even
    when it is merely more specific, because `Standard High German` against `German` is the
    shape that would quietly rewrite 45 cells.
    """
    mine = str(ours or "").strip().lower()
    if not mine:
        return True
    return any(str(t).strip().lower() in mine for t in theirs if str(t).strip())


def country_state(codes, ours, wikidata, natives, country_of):
    """``country -> (agreeing rows, disagreeing rows, rows with a native name)``."""
    state: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0, 0])
    for code in codes:
        country = country_of(code)
        theirs = wikidata.get(code) or ()
        mine = ours.get(code, "")
        if mine and theirs:
            state[country][0 if compatible(mine, theirs) else 1] += 1
        if natives.get(code):
            state[country][2] += 1
    return state


def verdict(code, ours, wikidata, state, country_of, natives=None) -> str | None:
    """What may be done about one empty `language` cell, or ``None`` if nothing applies.

    Order matters. A country that disagrees with `P37` anywhere disqualifies every row in
    it, however tidy the row looks; several values are ambiguous whatever else is true; and
    a row with no native name of its own is answered before any country-level evidence is
    consulted, because there is nothing for that evidence to be about.
    """
    if ours.get(code):
        return None
    theirs = [t for t in (wikidata.get(code) or ()) if str(t).strip()]
    if not theirs:
        return None
    agree, differ, _ = state.get(country_of(code), [0, 0, 0])
    if differ:
        return CONTESTED
    if len(theirs) > 1:
        return AMBIGUOUS
    if natives is not None and not natives.get(code):
        return NO_NATIVE
    return SAFE if agree else UNTESTED


WHY = {
    SAFE: ("Wikidata P37, the one official language it gives; every row of this country "
           "that already names a language agrees with it, which is the check that P37 and "
           "this field are asking the same question here"),
    NO_NATIVE: ("Wikidata P37, the one official language it gives. This row has no native "
                "name yet, so this is a note for whoever writes one rather than a "
                "description of it - and it should be rechecked when that name arrives"),
}


# --- otherLanguages: four names, then `and N more` ------------------------------------
#
# Ruled 2026-09-26 by Jens Nordmark (@nordmarj): the region's official or major languages other
# than the ones `language` names, in English, separated by ` / ` as `language` is. Four are named;
# past four the fifth part is `and N more`. `notedata.load` reports a cell that breaks the shape
# with every other problem in the file, before anything renders.

OTHER_LANGUAGES = "otherLanguages"
OTHER_LANGUAGES_CAP = 4
SEPARATOR = " / "
MORE = re.compile(r"and ([1-9][0-9]*) more")
MARKS = frozenset("‎‏‪‫‬‭‮")



def _dominant_script(text: str) -> str:
    """The first non-Latin script a letter of ``text`` is in, else ``LATIN``."""
    import unicodedata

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


def other_languages_problems(value: str, language: str = "") -> list[str]:
    """Every way `value` breaks the field's shape; empty and `-` are always fine."""
    value = value.strip()
    if not value or value == "-":
        return []
    problems = []
    if _dominant_script(value) != "LATIN":
        problems.append("not in the Latin script")
    if MARKS & set(value):
        problems.append("an invisible direction mark")
    parts = value.split(SEPARATOR)
    if any(not p or p != p.strip() or "/" in p for p in parts):
        problems.append(f"parts must be separated by exactly {SEPARATOR!r}")
    tail = MORE.fullmatch(parts[-1].strip())
    names = parts[:-1] if tail else parts
    for p in names:
        if p.strip().lower().startswith("and ") or p.strip().lower().endswith(" more"):
            problems.append(f"{p!r}: `and N more` must be the last part, N a positive integer")
    if tail and len(names) != OTHER_LANGUAGES_CAP:
        problems.append(f"`and N more` follows exactly {OTHER_LANGUAGES_CAP} names, not {len(names)}")
    if not tail and len(names) > OTHER_LANGUAGES_CAP:
        problems.append(f"{len(names)} names: name {OTHER_LANGUAGES_CAP}, then `and "
                        f"{len(names) - OTHER_LANGUAGES_CAP} more`")
    if len({n.strip().casefold() for n in names}) != len(names):
        problems.append("a language is named twice")
    own = {n.strip().casefold() for n in language.split(SEPARATOR) if n.strip() and n.strip() != "-"}
    overlap = sorted(n for n in names if n.strip().casefold() in own)
    if overlap:
        problems.append(f"{overlap} is already the `language` field's")
    return problems
