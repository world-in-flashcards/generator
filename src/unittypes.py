"""What a unit's category is called on its card: the typed cell, else `types.tsv`, else the dataset.

Every level-1 row of `regions.tsv` carries its own `category` cell (since 2026-09-19),
weighed against its sources with the weighing in `#why`. So the precedence here is short:

1. **the unit's own `category` cell** - a value somebody weighed the sources for;
2. ``types.tsv``'s English term for the dataset's category word, as a fallback;
3. the dataset's word itself, where nothing answers.

**`assets/notes/unit_types.tsv` is retired from the build** (ruled 2026-09-19 by Jens Nordmark
(@nordmarj)). It keyed an English term on *(country, category)* and on a code, and it holds the research into
what English calls each country's units. Once every level-1 row carried its
own cell and a cell always wins, the table reached no level-1 card - so a correction made in it
was silently lost, which is the worst property a table in `assets/` can have. And at level 0 it
did harm: Saint Helena's country card read `constituent part`, because the ruling written for its
level-1 units Ascension and Tristan da Cunha shared the key *(SHN, dependency)* with the card.

The file stays where it is, **as the research archive**: 3,794 `#why` cells cite it by path, and
each row's `#note` is the reading behind a term. `tests/test_unittypes.py` freezes it, so an edit
fails the suite and says to change the `category` cell in `regions.tsv` instead.

**The raw category stays the key** for everything that is keyed on it - `types.tsv` and
:mod:`src.qualify` - so it is never overwritten. This module answers *what the card calls it*.
"""

from __future__ import annotations

from pathlib import Path
from . import datasets

# The retired table, kept as the research into each country's unit terms. Nothing in the build reads it.
ARCHIVE = datasets.resolve("assets/notes/unit_types.tsv")

# Which grain decided a unit's term, most specific first. Named so a `#why` can say it.
TYPED = "typed"        # the unit's own `category` cell in regions.tsv
BY_TYPES = "types"     # types.tsv's term for the category alone
RAW = "raw"            # nothing answered; the dataset's own word


def explain(category: str, types=None, typed: str = "") -> tuple[str, str]:
    """``(term, grain)``: what the card calls the unit, and which grain decided it.

    ``typed`` is the unit's own `category` cell in `regions.tsv`, and **it beats everything**
    (ruled 2026-09-18 by Jens Nordmark (@nordmarj)): the boundary datasets are sources, and a value somebody weighed them for is the
    answer, exactly as a typed `placeEng` beats the dataset's name. Every caller asks this - the
    note build, the `type::` tag, a level-1 `status` - so none can read a term the cell overruled.

    ``types`` is ``types.tsv``'s mapping, consulted only where there is no cell.
    """
    typed = (typed or "").strip()
    if typed:
        return typed, TYPED
    category = (category or "").lower()
    term = types.get(category) if types else None
    english = (term.english if term else "").strip()
    return (english, BY_TYPES) if english else (category, RAW)


def english(category: str, types=None, typed: str = "") -> str:
    """The term :func:`explain` gives, without the grain."""
    return explain(category, types, typed)[0]
