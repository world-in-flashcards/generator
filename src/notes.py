"""Region record -> note fields, GUID and tags.

Knows nothing about projections or PNG internals; it receives a media *basename* and
writes an ``<img>`` tag around it.

The GUID rule is the single most consequential line in the project: a note's GUID is
**read from ``assets/notes/entities.tsv``, never recomputed** (ruled 2026-10-20 by Jens
Nordmark (@nordmarj)), so re-importing a regenerated deck **updates** the existing note
instead of duplicating it - and a card whose code changes keeps its GUID, its entity row
moving to the new code (``python -m src.keys --recode``). Each row's GUID was
:func:`derive_guid`'s value for the code when the row was minted, and is frozen there; the
seed of 2026-10-20 minted every committed code, so no GUID changed. Change
``GUID_NAMESPACE`` and every card minted afterwards becomes a stranger to the old rule.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Sequence

import genanki

from . import m49, unitcodes
from .text import fold_marks, fold_words
from .boundaries import TIER_UNITS, RegionRecord
from .codes import Level, RegionCode
from wif_deck.markup import MAP_STACK_CLASS, img, map_field  # noqa: F401
from wif_deck.region import FIELD_NAMES as _REGION_FIELDS, FULL_SUFFIX  # noqa: F401

# Never change. See module docstring.
GUID_NAMESPACE = "geo-deck-generator/v1"

# The Region note type's fields, in their fixed order (append only), and the suffix of an image field's
# unmasked twin: the deck writer's (`wif_deck.region`), re-exported for the generator.
FIELD_NAMES = list(_REGION_FIELDS)

# Ours, not a learner's `WiF::` (ruled 2026-11-09 by Jens Nordmark (@nordmarj)).
TAG_ROOT = "WiF"
# As the flag and emblem captions name the levels (ruled 2026-11-09 by Jens Nordmark (@nordmarj)); the second level's
# cards are named by `card_level` (`SECOND_LEVEL`), never by their `Level`.
LEVEL_TAG = {Level.COUNTRY: "country-or-territory", Level.ADM1: "subdivision", Level.ADM2: "adm2"}
# **A governed unit off the tier its country is drawn at takes a third level** (ruled 2026-11-16 by Jens Nordmark
# (@nordmarj)): its tag `WiF::level::other-area`, its captions `Flag of an area within a country`; its `category`
# still says what it is. Decided by code, never by name: the cards of a second tier on the level,
# `boundaries.TIER_UNITS` (the West Bank and Gaza beside Palestine's governorates).
OTHER_AREA = "other-area"
# **Second-level subdivisions get cards where the tier is region-like** (ruled 2026-12-08 by Jens Nordmark
# (@nordmarj)): a fourth level, its tag `WiF::level::second-level-subdivision`, its captions `Flag of a second-level
# subdivision`. Decided by code, never by name: the cards `second_level_units.tsv` lists (`src/secondlevel.py`).
SECOND_LEVEL = "second-level-subdivision"


def card_level(code: RegionCode) -> str:
    """The level a card names in its level tag and its captions: `country-or-territory`, `subdivision`,
    `other-area` for a unit off its country's tier (`boundaries.TIER_UNITS`), or `second-level-subdivision` for a
    second-level card (`second_level_units.tsv`). The code's own `Level` stays what it is - either is still read,
    framed and drawn as a first-level card."""
    from . import secondlevel

    if secondlevel.is_unit(code):
        return SECOND_LEVEL
    return OTHER_AREA if code.value in TIER_UNITS else LEVEL_TAG[code.level]
# One type facet per content set, so each set's types are a tree of their own: `region-type::sovereign-state` here,
# `physical-type::water::sea` and `built-type::highway` when those sets are built (ruled 2026-11-09 by Jens Nordmark
# (@nordmarj)).
TYPE_TAG = "region-type"

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_APOSTROPHE_RE = re.compile("['’ʻ`]")      # `fold_marks` drops these, which would join the letters beside them
_TAG_NAME_RE = re.compile(r"[^A-Za-z0-9-]+")


@dataclass
class NoteData:
    """A note, fully resolved and ready for both the deck and the manifest."""

    code: RegionCode
    guid: str
    fields: dict[str, str]
    tags: list[str]
    media_basenames: list[str] = field(default_factory=list)
    # What the render layer measured. Not a note field - it never reaches Anki - but it
    # belongs to the note in the manifest, which is where a deck is audited.
    frame: dict = field(default_factory=dict)
    # The capital's dots as the manifest records them (`capitaldot.manifest_entry`): each with its
    # real point, source, panel, position and the map's render key. Not a note field either.
    capital_dots: list = field(default_factory=list)
    # Each recording on the note as the manifest records it (`audio.attach`): field, half, basename, the
    # Commons file and the spelling it says. Not a note field.
    audio: list = field(default_factory=list)

    def ordered_fields(self) -> list[str]:
        return [self.fields.get(name, "") for name in FIELD_NAMES]


class UnknownEntity(KeyError):
    """A card whose code has no row in the entity table: it has no GUID until one is minted."""

    def __str__(self) -> str:  # KeyError would quote the message
        return str(self.args[0]) if self.args else ""


def derive_guid(code: RegionCode | str) -> str:
    """The derivation a GUID is minted with, once per entity (``python -m src.keys --mint``).

    Never called to build a note: a note's GUID is the frozen value :func:`guid_for` reads.
    """
    value = code.value if isinstance(code, RegionCode) else str(code)
    return genanki.guid_for(GUID_NAMESPACE, value)


def guid_for(code: RegionCode | str, entities: Mapping[str, str] | None = None) -> str:
    """The card's frozen GUID from ``assets/notes/entities.tsv`` (or ``entities``, ``code -> guid``).

    The re-import-is-an-update contract. A code with no entity row is refused, never derived:
    deriving would silently mint an identity nobody recorded.
    """
    value = code.value if isinstance(code, RegionCode) else str(code)
    if entities is None:
        from .keys import entity_guids

        entities = entity_guids()
    try:
        return entities[value]
    except KeyError:
        raise UnknownEntity(
            f"{value} has no row in assets/notes/entities.tsv, so no GUID: a new card is minted with "
            f"`uv run python -m src.keys --mint --apply`, a changed code moved with "
            f"`uv run python -m src.keys --recode OLD NEW --reason ... --evidence ... --apply`") from None


# Fields a card shows as a label, written in sentence case **on the card only** (ruled 2026-09-26
# by Jens Nordmark (@nordmarj)). The data keeps them lowercase because both are keys as well as
# labels: a category term is looked up in `types.tsv`, a level-1 status is composed from it, the
# recompose recognises its own sentences by their opening, and a level-0 category is its status
# less the sovereign. Casing them at the one point a note is built changes what a learner reads
# and nothing any of those depend on.
LABEL_FIELDS = ("category", "status")


def sentence_case(text: str) -> str:
    """The first letter upper case, the rest as written: `oblast of Russia` -> `Oblast of Russia`."""
    return text[:1].upper() + text[1:] if text else text


# A flag or emblem question must have one answer (ruled 2026-09-26 by Jens Nordmark
# (@nordmarj)). Every picture card therefore states its level in the caption under the
# picture, which settles every look-alike *across* levels - a country's flag against a
# subdivision's - so only a same-level look-alike is ever named in the caption cell. The level
# follows from the code, so it is composed here rather than stored: ~4,400 cells holding it
# would be a copy of the code that could drift from it.
#
# (picture field, caption field). An emblem slot reads `Emblem of ...` whatever it holds - arms
# or a seal - and the caption cell can still say `Seal`.
PICTURE_CAPTIONS = tuple((f"flag{n}", f"descFlag{n}") for n in range(1, 6)) + (
    ("emblem1", "descEmblem1"),
    ("emblem2", "descEmblem2"),
)
LEVEL_LABELS = {
    ("flag", "country-or-territory"): "Flag of a country or territory",
    ("flag", "subdivision"): "Flag of a subdivision",
    ("flag", OTHER_AREA): "Flag of an area within a country",
    ("flag", SECOND_LEVEL): "Flag of a second-level subdivision",
    ("emblem", "country-or-territory"): "Emblem of a country or territory",
    ("emblem", "subdivision"): "Emblem of a subdivision",
    ("emblem", OTHER_AREA): "Emblem of an area within a country",
    ("emblem", SECOND_LEVEL): "Emblem of a second-level subdivision",
}
# The captions' own common words: a caption whose first word is one of these continues the
# level label in lower case (`Flag of a subdivision; civil flag`), and any other first word -
# `Rautenflagge`, a place name - is kept as written, because it may be a proper noun. A closed
# vocabulary rather than a guess.
CAPTION_COMMON_WORDS = frozenset({
    "also", "alternative", "arms", "badge", "banner", "civil", "coast", "coat", "crest", "current", "de",
    "digital", "emblem", "ensign", "flag", "former", "government", "great", "greater", "historic", "historical",
    "lesser", "lighter", "lozenge", "middle", "military", "national", "naval", "near-identical", "obverse",
    "official", "old", "ornamental", "presidential", "previous", "reverse", "royal", "same", "seal", "shield",
    "small", "standard", "state", "symbol", "the", "traditional", "unofficial", "variant", "war",
    # ^ coast ... symbol: the 22 captions that would otherwise continue in capitals (counted 2026-11-22)
})
_FIRST_WORD_RE = re.compile(r"[^\s,;]+")


def level_label(picture_field: str, level: str | bool) -> str:
    """`Flag of a subdivision` for `flag2` on a level-1 card, and so on. ``level`` is a `card_level` name, or
    whether the card is a country's (`True`: `country-or-territory`, `False`: `subdivision`)."""
    role = "emblem" if picture_field.startswith("emblem") else "flag"
    if isinstance(level, bool):
        level = "country-or-territory" if level else "subdivision"
    return LEVEL_LABELS[(role, level)]


def continue_caption(caption: str) -> str:
    """A caption as it reads after the level label: its first letter lowered where the first
    word is one of the captions' common words, so a proper noun keeps its capital."""
    match = _FIRST_WORD_RE.match(caption)
    if match and match.group(0).lower() in CAPTION_COMMON_WORDS:
        return caption[:1].lower() + caption[1:]
    return caption


def compose_caption(picture_field: str, caption: str, level: str | bool) -> str:
    """The caption a picture card shows: the level label, then the caption cell if any.

    The label sits in a `lvl` span: it settles the picture question, so the `place -> flag` back,
    where the place is already named, hides it and shows the caption alone (ruled 2026-11-08 by
    Jens Nordmark (@nordmarj); `wif_deck.markup.NO_LEVEL`)."""
    label = level_label(picture_field, level)
    caption = caption.strip()
    if not caption:
        return f'<span class="lvl">{label}</span>'
    return f'<span class="lvl">{label}; </span>{continue_caption(caption)}'


def slug(text: str) -> str:
    """A tag's own form of a name: lower case, an accented letter as its base letter (`Mälaren` -> `malaren`), and
    every run of other characters, an apostrophe among them, a hyphen (`M'Clure Strait` -> `m-clure-strait`)."""
    return _SLUG_RE.sub("-", fold_marks(_APOSTROPHE_RE.sub("-", text)).lower()).strip("-")


def continent_tag(country: str, code: str | None = None) -> str:
    """`WiF::continent::africa::western-africa`: UN M49's continent and region for the card's country
    (`src/m49.py`, ruled 2026-10-29 by Jens Nordmark (@nordmarj)), the region nested under the continent
    so a search on the continent finds it - or the card's own, where ``code`` is a subdivision on another
    continent (`asia::northern-asia` for Asian Russia). Never Natural Earth's `CONTINENT`, which files ten
    countries under the open ocean. Empty for a card M49's placements table puts in the open ocean
    (`m49.OPEN_OCEAN`, ruled 2026-11-19 by Jens Nordmark (@nordmarj)): it carries no continent tag at all."""
    placed = m49.placement(country, code)
    if not placed.continent:
        return ""
    tag = f"{TAG_ROOT}::continent::{slug(placed.continent)}"
    return f"{tag}::{slug(placed.region)}" if placed.region else tag


def country_tag(name: str) -> str:
    """`WiF::country::Sao_Tome_and_Principe`: a country card's name as a tag, accents folded and
    every run of other characters an underscore (ruled 2026-11-08 by Jens Nordmark (@nordmarj):
    the name, nested, in place of the code a learner cannot read)."""
    return f"{TAG_ROOT}::country::{_tag_name(name)}"


def _tag_name(name: str) -> str:
    return _TAG_NAME_RE.sub('_', fold_marks(name)).strip('_')


def region_tag(country_name: str, region_name: str) -> str:
    """`WiF::country::Belgium::Flemish_Region`: a first-level unit's tag under its country's, its card's name folded
    as a country's is - carried by its second-level cards and by its own card (ruled 2026-12-08 by Jens Nordmark
    (@nordmarj))."""
    return f"{country_tag(country_name)}::{_tag_name(region_name)}"


# Dropped from both names before comparing, beside the card's own category words: `Emirate of Dubai`
# / `Dubai`, `Kuwait` / `Kuwait City`.
_EPONYMOUS_IGNORED = frozenset({"of", "the", "city"})
# The plain words for a kind of unit, dropped from the place's name whatever its category says (ruled 2027-01-02 by
# Jens Nordmark (@nordmarj)): the Province of Ragusa is a free municipal consortium, the Region of Murcia an autonomous
# community. Not from the capital's, where the word is part of a town's name (`Corozal Town`).
_PLAIN_TYPE_WORDS = frozenset({
    "borough", "canton", "commune", "county", "department", "district", "division", "emirate", "governorate", "krai",
    "municipality", "oblast", "parish", "prefecture", "province", "region", "republic", "state", "territory",
})
_QUALIFIER_RE = re.compile(r"\s*\([^)]*\)\s*$")


def is_eponymous(place: str, capital: str, category: str = "") -> bool:
    """Whether the capital is named like the place (ruled 2026-11-09 by Jens Nordmark (@nordmarj)):
    the English names equal once a trailing qualifier, the card's own category words, `of`, `the` and
    `city` are dropped - `Kabul Province` / `Kabul`, `Canillo (parish)` / `Canillo` - and from the place's
    a plain type word (`_PLAIN_TYPE_WORDS`) - `Province of Ragusa` / `Ragusa`. One half of a
    split capital is enough; a name only containing the other is not (`Andorra` / `Andorra la Vella`)."""
    ignored = _EPONYMOUS_IGNORED | set(fold_words(category))

    def words(name: str, dropped: frozenset[str] = frozenset()) -> list[str]:
        return [w for w in fold_words(_QUALIFIER_RE.sub("", name)) if w not in ignored and w not in dropped]

    own = words(place, _PLAIN_TYPE_WORDS)
    return bool(own) and any(words(half) == own for half in capital.split(" / ") if half.strip() not in ("", "-"))


# The `capital -> place` front's caption (`descCapital`, field 52; ruled 2026-11-20 by Jens Nordmark (@nordmarj):
# 205 subdivisions share their country's capital, and seven groups - Chandigarh, Sofia, Brussels,
# Oslo, Damascus, Zebbug, San Fernando - stay ambiguous even knowing the level, the country and the category). The
# level as the flag captions name it, then the other cards of the same level and country with a capital of the same
# name, as a shared flag names its other holders (`Also flown by Dubai`).
CAPITAL_LEVEL_LABELS = {
    "country-or-territory": "Capital of a country or territory",
    "subdivision": "Capital of a subdivision",
    OTHER_AREA: "Capital of an area within a country",
    SECOND_LEVEL: "Capital of a second-level subdivision",
}


def _name_list(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


# **The same city or a namesake, by distance** (ruled 2026-11-29 by Jens Nordmark (@nordmarj), "Split by distance"):
# another card's capital within this of this one's `capitalCoord` is the same city (`; also the capital of X`), a
# farther one a city of the same name. The ruling said "about 30 km"; measured over the deck of 2026-11-29 (109 pairs of
# same-level cards with a capital of one name) the same cities lie 0-4.9 km apart (Bogota's two cards the farthest)
# and the nearest namesakes 28.8 km (Zebbug on Malta and on Gozo, two villages) and 41.8 km (Saint Peter, Guernsey
# and Jersey), so 30 km would call the two Zebbugs one village: the threshold sits in the measured gap instead.
SAME_CITY_KM = 15.0


def _named(name: str) -> str:
    """A card's name as running text names it: ``Republic of Crimea`` -> ``the Republic of Crimea`` (`status.with_article`)."""
    from .status import with_article

    return with_article(name)


def end_sentence(text: str) -> str:
    """A note as a sentence (ruled 2026-11-29 by Jens Nordmark (@nordmarj): a note ends with a full stop, added at build
    time where the cell has none): a full stop after the last word, or after a closing bracket or quote, unless the
    text already ends in `.`, `?`, `!` or `…`, before or inside its closing brackets and quotes."""
    stripped = text.rstrip()
    if not stripped:
        return text
    core = stripped.rstrip(")]}\"'’”»")
    if core.endswith((".", "?", "!", "…")):
        return stripped
    return stripped + "."


def area_text(km2: float) -> str:
    """`area`'s value: whole km2 from 1 km2 up (`12345`), below it two significant figures in plain decimals
    (`0.42`, `0.000001` for Null Island's 1 m2), never an exponent, so a sort or a filter reads it as a number."""
    if km2 >= 1:
        return str(round(km2))
    if km2 <= 0:
        return "0"
    from decimal import Decimal

    digits = f"{Decimal(f'{km2:.2g}'):f}"
    return digits


def fill_identity(notes: Sequence["NoteData"], keys: Mapping[str, str], areas: Mapping[str, float]) -> None:
    """Fill `wifKey`, `regionCode` and `area` (fields 53-55, ruled 2026-11-22 by Jens Nordmark (@nordmarj)) on every
    packaged note. ``keys`` is code -> entity key (`keys.load_entities`), ``areas`` code -> km2; a note missing
    from ``keys`` is refused, as `guid_for` refuses one with no row."""
    missing = [n.code.value for n in notes if n.code.value not in keys]
    if missing:
        raise LookupError(f"{len(missing)} note(s) with no entities.tsv row: {', '.join(missing[:10])}")
    for note in notes:
        note.fields["wifKey"] = keys[note.code.value]
        note.fields["regionCode"] = note.code.value
        if note.code.value in areas:
            note.fields["area"] = area_text(areas[note.code.value])


def caption_capitals(notes: Sequence["NoteData"]) -> None:
    """Fill `descCapital` on every packaged note with a capital: the level label in a `lvl` span, then `; also the
    capital of X` naming each other card of the same level, in any country, whose capital shares a city's name with
    this one (folded, a trailing qualifier dropped, each half of a split capital counted; widened from the same
    `admin` on 2026-11-22 by Jens Nordmark (@nordmarj), when the capitals' country qualifiers went: `Victoria`, capital
    of a subdivision, is British Columbia's and Labuan's). Run across the whole deck after the defunct units are left
    out, since a collision is a property of the set, as a qualifier is.

    **The same city or a namesake** (ruled 2026-11-29 by Jens Nordmark (@nordmarj)): an other card whose capital lies
    within `SAME_CITY_KM` of this one's, by the two cards' `capitalCoord` (the matching halves of a split capital), has
    the same city - `; also the capital of X`; a farther one, or one whose distance cannot be measured, a city of the
    same name - `; a city of the same name is the capital of X` (`; cities of the same name are the capitals of X and
    Y`), which is true either way. Each named card is worded by its own distance. A name takes its article (`the
    Flemish Region`, `the Republic of Crimea`)."""
    from .capitalcoord import parse as parse_coord
    from .capitalpick import haversine_km

    def cities(note: "NoteData") -> list[tuple[str, tuple[float, float] | None]]:
        halves = note.fields.get("capitalEng", "").split(" / ")
        try:
            points = parse_coord(note.fields.get("capitalCoord", ""))
        except ValueError:
            points = []
        if len(points) != len(halves):
            points = [None] * len(halves)
        return [(" ".join(fold_words(re.sub(r"\s*\([^)]*\)$", "", half))), point)
                for half, point in zip(halves, points) if half.strip() not in ("", "-")]

    by_key: dict[tuple[str, str], list[tuple["NoteData", tuple[float, float] | None]]] = {}
    for note in notes:
        level = card_level(note.code)
        for city, point in cities(note):
            by_key.setdefault((level, city), []).append((note, point))
    for note in notes:
        own = cities(note)
        if not own:
            note.fields["descCapital"] = ""
            continue
        level = card_level(note.code)
        distances: dict[str, list[float]] = {}      # each other card's name -> its measured distances
        for city, point in own:
            for other, other_point in by_key[(level, city)]:
                name = other.fields.get("placeEng", "")
                if other is note or not name:
                    continue
                distances.setdefault(name, [])
                if point and other_point:
                    distances[name].append(haversine_km(*point, *other_point))
        same = sorted((n for n, kms in distances.items() if kms and min(kms) <= SAME_CITY_KM), key=fold_marks)
        namesakes = sorted((n for n in distances if n not in same), key=fold_marks)
        caption = f'<span class="lvl">{CAPITAL_LEVEL_LABELS[level]}</span>'
        if same:
            caption += "; also the capital of " + _name_list([_named(n) for n in same])
        if len(namesakes) == 1:
            caption += "; a city of the same name is the capital of " + _named(namesakes[0])
        elif namesakes:
            caption += "; cities of the same name are the capitals of " + _name_list([_named(n) for n in namesakes])
        note.fields["descCapital"] = caption


# --- captions naming other cards ---------------------------------------------------------------------------------
# **A caption naming other cards is composed at build time** (ruled 2026-11-29 by Jens Nordmark (@nordmarj)): a stored
# name went stale whenever the named card was renamed or lost its picture (`Los Rios`, Northern Ireland's dropped
# flags). The cell names each card by its **code** in braces, and the build writes the card's current answer:
#
#   `Also flown by {AE-DU}` (on Ajman)         -> `Also flown by the Emirate of Dubai`
#   `Near-identical to {flag: BO-S EC-R}`      -> `Near-identical to the flags of Santa Cruz Department (Bolivia) and
#                                                  Los Ríos Province (Ecuador)`
#   `Same design as {emblem: CH-SO}`           -> `Same design as the emblem of the Canton of Solothurn (Switzerland)`
#
# A bare `{...}` is the names alone; `{flag: ...}` and `{emblem: ...}` put `the flag(s) of` / `the emblem(s) of` before
# them, singular or plural by the count. Names are listed `Name (Country)`, joined by commas and a final `and`; a
# qualifier the answer already carries takes the country inside it (`Cartago (province, Costa Rica)`), or stays as it
# is where it names the country already (`Punjab (India)`); a country's own card is named alone (`the Netherlands`);
# a card in the captioned card's own country is named without it, since the front hides that country behind its hint.
# A code may name the slot of the picture it means, `DE-SN@flag2`; without one, any picture of the role.
#
# **The build refuses** a caption naming a code that is no card of the deck, its own card, or a card that no longer
# has a picture of that role (`{flag: ...}` a flag, `{emblem: ...}` an emblem, a bare `{...}` the role of the caption's
# own slot) - Northern Ireland's flags, dropped 2026-10-07 - and one whose composed name would spell the card's own
# answer, which a caption never does (captions ruled 2026-09-26).
_REFERENCE_RE = re.compile(r"\{(?:(flag|emblem):)?([^{}]*)\}")
_REFERENCE_CODE_RE = re.compile(r"^((?:[A-Z]{3}(?:\.\d+)+_\d+)|(?:[A-Z]{2}-[A-Z0-9]{1,4})|(?:[A-Z]{3}))"
                                r"(?:@((?:flag[1-5])|(?:emblem[12])))?$")
_LEVEL_SPAN_RE = re.compile(r'^<span class="lvl">(.*?)(?:; )?</span>(.*)$', re.S)


@dataclass(frozen=True)
class Reference:
    """One `{...}` in a caption cell: the role its words name (``None`` for the bare names) and the codes, each with
    the slot it means where it names one."""

    role: str | None
    codes: tuple[tuple[str, str | None], ...]
    span: tuple[int, int]


def references(caption: str) -> list[Reference]:
    """The `{...}` references in a caption cell, in order. Raises ``ValueError`` on a brace outside a well-formed
    reference, an empty one, or anything in one that is not a card code (`ABC`, `AB-CD`, `ABC.1_1`, with an optional
    `@flag2`)."""
    out: list[Reference] = []
    last = 0
    for match in _REFERENCE_RE.finditer(caption):
        if "{" in caption[last:match.start()] or "}" in caption[last:match.start()]:
            raise ValueError(f"a stray brace in {caption!r}")
        items = [c for c in re.split(r"[\s,]+", match.group(2).strip()) if c]
        if not items:
            raise ValueError(f"an empty reference in {caption!r}")
        codes = []
        for item in items:
            code = _REFERENCE_CODE_RE.match(item)
            if not code:
                raise ValueError(f"{item!r} is not a card code, in {caption!r}")
            codes.append((code.group(1), code.group(2)))
        out.append(Reference(match.group(1), tuple(codes), match.span()))
        last = match.end()
    if "{" in caption[last:] or "}" in caption[last:]:
        raise ValueError(f"a stray brace in {caption!r}")
    return out


def reference_name(note: "NoteData", viewer: "NoteData | None" = None) -> str:
    """A named card as a caption lists it: its current answer, with its country (`Name (Country)`) unless it is a
    country's own card, and its article (`the Canton of Solothurn (Switzerland)`). **A named card in the same country as
    the card carrying the caption (``viewer``) is written without its country** (ruled 2026-11-29 by the lead): every
    flag and emblem front hides the card's country behind its "Show country" hint (`admin`), and on a country's own card
    the country is the answer. Matched on the two cards' country codes, never their names: Ajman's flag is `Also flown
    by the Emirate of Dubai`, Bosnia and Herzegovina's `Also flown by Brcko District`."""
    name = note.fields.get("placeEng", "").strip()
    country = admin_label(note.fields.get("admin", ""))
    if card_level(note.code) == LEVEL_TAG[Level.COUNTRY] or not country:
        return _named(name)
    if viewer is not None and viewer.code.country == note.code.country:
        return _named(name)
    qualified = _QUALIFIER_RE.search(name)
    if not qualified:
        return _named(f"{name} ({country})")
    qualifier = qualified.group(0).strip()[1:-1]
    if fold_marks(country).lower() in {fold_marks(p.strip()).lower() for p in qualifier.split(",")}:
        return _named(name)
    return _named(f"{name[:qualified.start()]} ({qualifier}, {country})")


def _names_answer(text: str, note: "NoteData") -> bool:
    """Whether ``text`` spells the card's own answer, less its qualifier, as a whole phrase."""
    own = _QUALIFIER_RE.sub("", note.fields.get("placeEng", "")).strip()
    return bool(own) and re.search(r"(?<!\w)" + re.escape(own) + r"(?!\w)", text) is not None


def _has_picture(note: "NoteData", role: str, slot: str | None) -> bool:
    if slot:
        return bool(note.fields.get(slot))
    slots = range(1, 6) if role == "flag" else range(1, 3)
    return any(note.fields.get(f"{role}{n}") for n in slots)


def compose_named_cards(notes: Sequence["NoteData"], live=None) -> list[str]:
    """Write every caption's `{...}` references as the named cards' current answers, across the packaged deck (after
    the qualifiers, which decide each answer). Returns the notices for named cards left out of a partial build.

    A named card outside ``notes`` is refused unless ``live`` - a set of codes, or a callable returning one, read only
    when needed - holds it: a live card a partial build did not include is left out of the list with a notice, and a
    part of the caption left with no name is dropped. A slot with no picture shows no caption, so a referencing caption
    there is emptied rather than composed. Raises ``ValueError`` naming every refused caption."""
    by_code = {n.code.value: n for n in notes}
    problems: list[str] = []
    notices: list[str] = []
    live_codes: set[str] | None = None
    for note in notes:
        for picture_field, caption_field in PICTURE_CAPTIONS:
            text = note.fields.get(caption_field, "")
            if "{" not in text and "}" not in text:
                continue
            where = f"{note.code.value} {caption_field}"
            if not note.fields.get(picture_field):
                note.fields[caption_field] = ""
                continue
            labelled = _LEVEL_SPAN_RE.match(text)
            label, rest = (labelled.group(1), labelled.group(2)) if labelled else (None, text)
            own_role = "emblem" if picture_field.startswith("emblem") else "flag"
            parts = []
            for part in rest.split("; "):
                try:
                    refs = references(part)
                except ValueError as exc:
                    problems.append(f"{where}: {exc}")
                    continue
                pieces, at, dropped = [], 0, False
                for ref in refs:
                    role = ref.role or own_role
                    names = []
                    for code, slot in ref.codes:
                        other = by_code.get(code)
                        if other is None:
                            if live_codes is None:
                                live_codes = set(live() if callable(live) else (live or ()))
                            if code in live_codes:
                                notices.append(f"{where}: {code} is not in this build, left out of the caption")
                            else:
                                problems.append(f"{where}: names {code}, which is no card of the deck")
                            continue
                        if other is note:
                            problems.append(f"{where}: names its own card")
                        elif slot and not slot.startswith(role):
                            problems.append(f"{where}: {code}@{slot} is not a {role}")
                        elif not _has_picture(other, role, slot):
                            problems.append(f"{where}: names {code}, which has no {slot or role} in the deck")
                        elif _names_answer(reference_name(other, note), note):
                            problems.append(f"{where}: naming {code} would name the card's own answer")
                        else:
                            names.append(reference_name(other, note))
                    if not names:
                        dropped = True
                        break
                    listed = _name_list(names)
                    if ref.role:
                        listed = f"the {ref.role}{'s' if len(names) > 1 else ''} of {listed}"
                    pieces.append(part[at:ref.span[0]] + listed)
                    at = ref.span[1]
                if not dropped:
                    parts.append("".join(pieces) + part[at:])
            composed = "; ".join(p for p in parts if p)
            if label is None:
                note.fields[caption_field] = composed
            elif composed:
                note.fields[caption_field] = f'<span class="lvl">{label}; </span>{continue_caption(composed)}'
            else:
                note.fields[caption_field] = f'<span class="lvl">{label}</span>'
    if problems:
        raise ValueError(f"{len(problems)} caption(s) name a card they cannot:\n  " + "\n  ".join(problems))
    return notices


def feature_tags(fields: Mapping[str, str], features: Iterable[str] = ()) -> list[str]:
    """`WiF::feature::...` (ruled 2026-11-09 by Jens Nordmark (@nordmarj)): the two read off the note's
    own fields - `eponymous` and `split-capital`, a capital of several cities - and ``features``, the
    names `src/features.py` holds for the code."""
    names = set(features)
    if is_eponymous(fields["placeEng"], fields["capitalEng"], fields["category"]):
        names.add("eponymous")
    if " / " in fields["capitalEng"]:
        names.add("split-capital")
    return sorted(f"{TAG_ROOT}::feature::{name}" for name in names)


def tags_for(record: RegionRecord, category: str | None = None,
             country_names: Mapping[str, str] | None = None,
             sovereigns: Mapping[str, str] | None = None, region: str = "") -> list[str]:
    """Hierarchical and derived from the code, never hand-written.

    ``category`` is the resolved English term where the caller has one, so the type tag says
    what the card says: a Maltese card reading `local council` filed under `region-type::region`
    would be the sort of quiet disagreement this project keeps finding in its own data.

    ``country_names`` is ``ISO3 -> the name that country's own card carries`` (the `admin`
    label); a country with no name there is tagged by its code. ``sovereigns`` is the same for
    the sovereign of a subdivision's country, where that country is a dependency. ``region`` is the name of the
    first-level card whose tag the card carries under its country (`secondlevel.region_of`): a second-level card's
    first-level unit, or a first-level card's own name where it holds a second level; empty for every other card.
    """
    names = {**(sovereigns or {}), **(country_names or {})}

    def country(iso3: str) -> str:
        return country_tag(names.get(iso3) or iso3)

    tags = [f"{TAG_ROOT}::level::{card_level(record.code)}"]
    tags.append(country(record.code.country))
    if region:
        tags.append(region_tag(names.get(record.code.country) or record.code.country, region))
    # A dependency also carries its sovereign, so filtering on France finds French Guiana
    # and Reunion alongside France itself and its subdivisions.
    if record.sovereign_code and record.sovereign_code != record.code.country:
        tags.append(country(record.sovereign_code))
    # And so does every card under a dependency: Puerto Rico's municipalities under the United States
    # (ruled 2026-11-08 by Jens Nordmark (@nordmarj)).
    for sovereign in sorted(sovereigns or {}):
        if sovereign != record.code.country and country(sovereign) not in tags:
            tags.append(country(sovereign))
    continent = continent_tag(record.code.country, record.code.value)
    if continent:           # none for a card in the open ocean (`m49.OPEN_OCEAN`)
        tags.append(continent)
    # Every card carries its type: a country card's category is its polity type, so
    # `sovereign-state` and `crown-dependency` filter as a subdivision's `oblast` does (ruled
    # 2026-10-29 by Jens Nordmark (@nordmarj)).
    written = record.category if category is None else category
    if written:
        tags.append(f"{TAG_ROOT}::{TYPE_TAG}::{slug(written)}")
    return sorted(tags)


def resolve_name(record: RegionRecord, overrides: dict[str, str] | None = None) -> str:
    """English name policy: the dataset's value, unless the master file overrides it.

    ``overrides`` is one code's row from ``assets/notes/regions.tsv`` - see
    :mod:`src.notedata`. The policy lives in data rather than in code precisely because
    it is contested and changes; nothing here decides how a place ought to be spelled.
    """
    if overrides:
        override = overrides.get("placeEng")
        if override:
            return override
    return record.name_en


_QUALIFIER_RE = re.compile(r"\s*\([^)]*\)\s*$")


def admin_label(name: str) -> str:
    """A country's card name, as the ``admin`` filter label.

    The trailing qualifier comes off: ``Luxembourg (country)`` and ``Georgia (country)``
    become ``Luxembourg`` and ``Georgia``. A qualifier disambiguates a *card answer* -
    Georgia the country against Georgia the state, for a learner who never sees a code -
    and ``admin`` has nothing to disambiguate, because it only ever holds countries.
    """
    return _QUALIFIER_RE.sub("", name).strip()


def stacked_field(*basenames: str) -> str:
    """A flag's or emblem's field: one picture as a plain ``<img>``; a masked picture as its unmasked twin with the
    overlay of its paint over it, ``("FIN-f1u.png", "FIN-f1o.png")``, stacked as `map_field` stacks a map (ruled
    2026-11-14 by Jens Nordmark (@nordmarj)). The overlay is what keeps the answer off the
    question, so a stack without one is refused rather than written.
    """
    if len(basenames) == 1:
        return img(basenames[0])
    from .media import is_overlay, is_unmasked, parse_basename

    if len(basenames) != 2 or not is_unmasked(basenames[0]) or not is_overlay(basenames[1])             or parse_basename(basenames[0]) != parse_basename(basenames[1]):
        raise ValueError(f"a picture stack is an unmasked twin and its overlay, not {basenames!r}")
    return map_field(*basenames)


def build_note(
    record: RegionRecord,
    map_basename: str | None = None,
    entered: dict[str, str] | None = None,
    language: str = "",
    extra_sources: list[str] | None = None,
    frame: dict | None = None,
    assets: dict[str, str] | None = None,
    admin: str | None = None,
    qualifier: str = "",
    category: str | None = None,
    sovereigns: Mapping[str, str] | None = None,
    features: Iterable[str] = (),
    map_layers: Sequence[str] = (),
    question_map: str | None = None,
    question_locator: str | None = None,
    question_locator_map: str | None = None,
    region: str = "",
) -> NoteData:
    """One region record -> one note. Empty fields are left empty *on purpose*:
    a card template only fires when its source field is non-empty, so a maps-only run
    yields exactly one card per note rather than ten.

    ``entered`` is this code's row from the master file of hand-entered text, applied
    last so a typed value beats a derived one - see :mod:`src.notedata`. ``language`` is
    the run-wide default underneath it, which only means anything for a single-country
    run; a world deck sets the language per code in the master file or not at all.

    ``sovereigns`` is ``ISO3 -> name`` of the sovereign of a subdivision's country, where that
    country is a dependency, resolved by the caller from the code: a tag, nothing else. ``region`` is the
    first-level card's name its region tag carries (`tags_for`), resolved by the caller likewise.
    """
    fields = {name: "" for name in FIELD_NAMES}
    fields["placeEng"] = resolve_name(record, entered)
    fields["placeOri"] = record.name_native
    # The **derived** term: the dataset's own word unless the caller resolved it through
    # `unittypes.english`, which is the same shape as `admin` below - a value the caller derives
    # because it needs tables this function has no business loading. A typed `category` cell is
    # *not* applied here: it arrives in `entered` and `notedata.apply` overlays it below, like
    # every other editable field. Resolving the cell in the caller as well would make two paths set
    # one value, a duplication that lasts unseen for as long as the two agree.
    fields["category"] = record.category.lower() if category is None else category
    # `admin` is what lets a learner filter to one country's subdivisions, so it has to be
    # the name that country's own card carries. Resolved by the caller from the parent
    # *code* and passed in; the dataset's own string is only the fallback for a parent this
    # project has no card for. Copying the dataset string directly would make 200 rows
    # unfilterable - GADM says `Côte d'Ivoire` where our card says `Ivory Coast`.
    fields["admin"] = record.admin if admin is None else admin
    fields["language"] = language
    # The ISO 3166 codes, derived from the code and nothing else a person typed: generated
    # fields, so `notedata.apply` below cannot overwrite them and the master file may not hold them.
    fields.update(unitcodes.generated(record.code))

    sources = list(record.sources) + list(extra_sources or [])
    fields["source"] = "<br>".join(dict.fromkeys(s for s in sources if s))

    media: list[str] = []
    if map_layers:
        # An SVG deck: the stacked pictures (`map_field`), ``map_basename`` only the card's own name for its map.
        fields["map"] = map_field(*map_layers)
        media.extend(map_layers)
    elif map_basename:
        fields["map"] = img(map_basename)
        media.append(map_basename)
    if question_map:
        # The card's code beside the file: the question map tags each region with its card code, and the card's
        # script finds the answer by it (no other field holds the card code itself).
        # A subdivision's question shows its country's globe locator, borrowed from the shared base its answer map
        # draws (``question_locator``, `sharedmaps.base_locator`; ruled 2026-11-21 by Jens Nordmark (@nordmarj)).
        # On a country drawn in parts it is the whole country's base, not the one the answer map draws
        # (``question_locator_map``, `mapparts.country_base`).
        # The base is named by an `<img src>` of its own, hidden, never in an attribute Anki does not read: an update
        # import that meets a changed file of the same name stores it under a new name and rewrites only the media
        # references it knows (`src`, `[sound:]`), so a name in `data-loc` would keep pointing at the old file.
        loc = ""
        if question_locator and (question_locator_map or len(map_layers) == 2):
            locator_map = question_locator_map or map_layers[0]
            loc = f'<img class="qlocsrc" src="{locator_map}" data-loc="{question_locator}">'
            if locator_map not in media:
                media.append(locator_map)
        fields["questionMap"] = f'<img src="{question_map}" data-code="{record.code.value}">{loc}'
        media.append(question_map)

    # Flags and emblems, as (field name, basename). A card only exists where its field is
    # filled, so a region with one flag and no emblem yields one extra card rather than
    # seven empty ones - the same property that makes maps-only a config switch.
    # A masked picture is a tuple, its unmasked twin and the overlay of its paint (`stacked_field`).
    for field_name, basename in sorted(assets.items() if assets else ()):
        if field_name not in FIELD_NAMES:
            raise ValueError(f"{field_name!r} is not a note field")
        stack = (basename,) if isinstance(basename, str) else tuple(basename)
        fields[field_name] = stacked_field(*stack)
        media.extend(stack)

    # Applied last, and only over fields the tool does not compute: a typed value beats
    # a derived one, an empty cell leaves the derived value alone. `notedata.apply`
    # ignores anything generated, so a stray `map` or `source` column in the master file
    # cannot reach into the note here - it is refused when the file is read.
    if entered:
        # Imported here, not at module scope: notedata needs FIELD_NAMES from this
        # module, so a top-level import would be a cycle.
        from .notedata import apply as _apply_entered

        fields = _apply_entered(fields, entered)
    # A note is a sentence and ends with a full stop (ruled 2026-11-29 by Jens Nordmark (@nordmarj)): added here, so the
    # cell may hold it or not.
    if fields.get("note"):
        fields["note"] = end_sentence(fields["note"])

    # Last, and after the typed value: the qualifier attaches to whatever the answer
    # finally is, and `qualify.apply` replaces a typed qualifier rather than nesting inside
    # it, so `La Rioja (Argentina)` cannot become `La Rioja (Argentina) (Argentina)`.
    # Whether one is needed is decided across the whole run - see :mod:`src.qualify` - so
    # it arrives here already computed.
    if qualifier:
        from .qualify import apply as _apply_qualifier

        fields["placeEng"] = _apply_qualifier(fields["placeEng"], qualifier)

    # Every picture states its level, composed from the code (see `PICTURE_CAPTIONS`). After
    # the typed values, since the caption cell is one of them; a slot with no picture is left
    # as it was, because no card shows its caption.
    for picture_field, caption_field in PICTURE_CAPTIONS:
        if fields[picture_field]:
            fields[caption_field] = compose_caption(
                picture_field, fields[caption_field], card_level(record.code))

    # The type tag is taken from the term as the data holds it, before the card's own casing.
    # The country tags name the country as its own card does: a country card by its own name, the
    # qualifier off; a subdivision, and a dependency's sovereign, by `admin`, resolved from the code.
    country_names = {record.code.country: admin_label(fields["placeEng"]) if record.code.is_country
                     else fields["admin"]}
    if record.code.is_country and record.sovereign_code:
        country_names.setdefault(record.sovereign_code, fields["admin"])
    tags = tags_for(record, fields["category"], country_names, sovereigns, region)
    tags = sorted({*tags, *feature_tags(fields, features)})
    for field_name in LABEL_FIELDS:
        fields[field_name] = sentence_case(fields[field_name])

    return NoteData(
        code=record.code,
        guid=guid_for(record.code),
        fields=fields,
        tags=tags,
        media_basenames=media,
        frame=dict(frame or {}),
    )
