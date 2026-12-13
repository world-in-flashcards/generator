"""What a `#why` cites for a value that came from somewhere else.

One sentence per rule - *"from Wikidata P1705, where the item's English label is our English
name..."* - explains how a value *could* have been chosen without saying where this one *was*.
A reader five years on cannot check `Adana` from it: which item, what it said before `ili` was
dropped, which code joined the row to it. The last of those matters most, because a join key
can be wrong while every rule applied to what it fetched is right (the crosswalk can match a
unit rightly under a wrong code: `crosswalk.NE_CODE_CORRECTIONS`).

So every fill that reads an outside source writes the rule **and** the evidence for the cell:

- **the item, as a bare URL**, so :func:`attribution.sources` finds it;
- **the join** - the property and code the row was matched on, and whether that code came
  from the geometry crosswalk or was corrected there;
- **the raw value** when the written one is not verbatim, and what was done to it.

Built here rather than in each fill, so four fills cannot cite four different ways.
"""

from __future__ import annotations

ITEM_URL = "https://www.wikidata.org/wiki/"
# Where a corrected join key is written down: a row of the data repo's `code_repairs.tsv`.
CODE_REPAIRS = "code_repairs.tsv"


def _clean(text: str) -> str:
    """One `#why` line: no tab, no newline, no `;;` - the three things a cell may not hold."""
    return " ".join(str(text).split()).replace(";;", "; ;").replace("`", "'")


def quoted(text: str) -> str:
    return f"`{_clean(text)}`"


def item_urls(record) -> str:
    return " ".join(ITEM_URL + q for q in getattr(record, "item", ()) if q)


def wikidata(record, corrected_from: str | None = None) -> str:
    """Where a value read from a Wikidata record came from, and how the row reached it."""
    level0 = "." not in record.code and "-" not in record.code
    prop = "P298" if level0 else "P300"
    urls = item_urls(record)
    parts = [f"source {urls}" if urls else "source: the Wikidata item was not recorded"]
    parts.append(f"joined on {prop} {quoted(record.external)}")
    if "." in record.code:
        parts.append("that code taken from the geometry crosswalk")
    if corrected_from and corrected_from != record.external:
        parts.append(f"corrected there from Natural Earth's {quoted(corrected_from)}, "
                     f"a code error in its dataset ({CODE_REPAIRS})")
    return ", ".join(parts)


def corrections(matches) -> dict[str, str]:
    """``our code -> the code Natural Earth wrote``, for the join keys the crosswalk corrected.

    Only where the key in use is Natural Earth's corrected code: once keys come from several
    datasets, a unit whose Natural Earth code was refused is not joined on it, and saying the
    join was "corrected from" it would cite a step that did not happen.
    """
    return {m.code: m.ne_code for m in matches
            if getattr(m, "ne_code", None) and m.iso_3166_2 and m.ne_code != m.iso_3166_2
            and (getattr(m, "key_verdict", None) is None or m.join_key == m.iso_3166_2)}


def has_source(text: str) -> bool:
    from .attribution import sources

    return bool(sources(text))


#: How a fill's own sentence begins: "filled by rule <date>" (since 2026-11-17, when `#why` became content-only),
#: and the command it named before then, which older cells may still carry.
FILLED_BY = "; filled by rule"
FILLED_BY_OLD = "; filled by `geo-deck"


def add(entry: str, cited: str, today: str) -> str:
    """One field's `#why` text with the evidence inserted before its "filled by" clause.

    Says the citation was added afterwards and checked against the data as it stood that day,
    because a source attached later is a different claim from one recorded at the time.
    """
    note = f"{cited}; source added {today}, the value re-derived from it"
    found = [at for at in (entry.find(FILLED_BY), entry.find(FILLED_BY_OLD)) if at >= 0]
    if not found:
        return f"{entry}; {note}"
    at = min(found)
    return f"{entry[:at]}; {note}{entry[at:]}"
