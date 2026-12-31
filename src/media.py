"""Media naming, cache keys and collision detection.

``build/media/`` is a **flat** directory, and that is load-bearing rather than tidy:
``genanki`` embeds media by *basename only*, and an ``<img src="...">`` in a note field
must match that basename exactly. A nested tree lets two regions produce files that
flatten to the same name, and one silently overwrites the other inside the package. Flat
plus code-derived names makes the collision impossible - and this module raises if one
is ever attempted anyway.

The directory is a pure cache: keyed on region code *plus* the render fingerprint, so an
unchanged region is not re-rendered, but changing a colour or the projection invalidates
everything. Deleting it must cost time and nothing else.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .codes import CURRENCY_KEY_RE, RegionCode

INDEX_FILENAME = "index.json"

# Slots per role, mirroring the note type: one map, five flags, two emblems. A card
# template only fires when its field is filled, so a maps-only run simply leaves the
# other slots empty.
ROLE_SLOTS = {"map": 1, "flag": 5, "emblem": 2}

# Role letters. The grammar is borrowed from the geosiwk deck this note type comes from
# - ``-m`` for the map, ``-e`` for an emblem, a trailing digit for a numbered variant -
# with one deliberate change: there is no empty suffix and no bare ``-e``.
#
# geosiwk writes flag1 with no suffix at all and emblem1 as ``-e``, so a role can only be
# recovered from a basename by knowing every place name in the deck. That is already
# fragile there (``North_Rhine-Westphalia`` and ``Ida-Viru`` both end in something that
# looks like a suffix) and it would be worse here, because our stems are codes and ISO
# 3166-2 codes are full of hyphens: ``US-WA``, ``FI-18``, ``MT-49``. Always emitting a
# suffix keeps every basename parseable by regex alone, with no lookup table.
ROLE_LETTER = {"map": "m", "flag": "f", "emblem": "e"}

# The unmasked twin of a flag or emblem: the picture as published, for the *answer* side of
# the card, where the masked one - lettering painted out, a `<text>` naming the region
# removed - would be wrong. One trailing letter on the role suffix, so `FIN-f1u.png` sits
# beside `FIN-f1.png`.
#
# A map never carries it: nothing masks a map.
#
# Measured over the 7,962 basenames the two world manifests and `build/media/` hold: not
# one of them parses differently under the vocabulary below, the 3,824 new names collide
# with none of them even case-insensitively, every one round-trips to the slot it names,
# and none of them parses under the *old* regex at all - an older parser refuses one
# loudly rather than mistaking it for a slot.
#
# The two obvious alternatives were rejected on the same measurement. A case-only variant
# (`FIN-F1.png`) lands on its own twin on every case-insensitive filesystem - NTFS and
# APFS - and all 3,824 do: the silent overwrite the flat directory exists to prevent,
# produced by the guard against it. `-f1-full` parses just as unambiguously, but it makes
# the tail two tokens and adds four characters to 3,824 filenames for no added fact.
UNMASKED_SUFFIX = "u"

# A masked picture's overlay (ruled 2026-11-14 by Jens Nordmark (@nordmarj), as proposed): the painted pixels alone,
# transparent elsewhere, stacked over the unmasked twin in the question's field, so a masked picture ships once and
# its paint as a few kilobytes - `FIN-f1o.png` over `FIN-f1u.png`, and no `FIN-f1.png`. After the map overlay's `-o`;
# one trailing letter, as the twin's.
OVERLAY_SUFFIX = "o"

# A flag's or emblem's rendered file: PNG, or lossless WebP once the four Anki clients are shown to read it
# (`assets.AssetSpec.format`). One format per run, never chosen per picture.
PICTURE_EXTENSIONS = ("png", "webp")

# ``-m``, ``-f1`` and ``-e1`` are unchanged from what has already been rendered, so this
# vocabulary does not invalidate a single cached file; a name carrying the variant letter
# simply did not exist before. An *older* parser refuses one loudly rather than mistaking
# it for a slot, which is the property that matters if one ever escapes into a tree this
# version does not own.
DECK_BASENAME_RE = re.compile(
    r"^(?P<stem>.+)-(?:(?P<map>m)\.(?:png|svg)|(?P<overlay>o)\.svg|(?P<base>b)(?P<base_n>[1-9][0-9]*)\.svg"
    r"|(?P<waters>w)\.svg|(?P<qmap>q)\.svg|(?P<qtile>q)(?P<zoom>[1-9][0-9]*)-(?P<col>[0-9]+)-(?P<row>[0-9]+)\.svg"
    r"|(?P<role>[fe])(?P<ordinal>[1-9])(?P<variant>[uo])?\.(?:png|webp))$")

# A country's shared map and a card's overlay on it (ruled 2026-11-11 by Jens Nordmark (@nordmarj): "your file name
# suggestions are accepted"; `src/sharedmaps.py`): the subdivision cards framed on their country
# show one base, `<ISO3>-b<n>.svg` (`NGA-b1.svg`), with an overlay of their own stacked on it, `<code>-o.svg`
# (`NG-LA-o.svg`). SVG only, a map's two parts: a base is named for its frame, numbered per country, never for a card.
MAP_BASE_ROLE = "mapBase"
MAP_OVERLAY_ROLE = "mapOverlay"
# The click card's question maps (ruled 2026-11-10 and 2026-11-11 by Jens Nordmark (@nordmarj)), named for their
# frame, never for a card: a zoomed tile of a country's question base, `<ISO3>-q<zoom>-<col>-<row>.svg` (`MLT-q3-4-3.svg`), and the M49 region a country card asks on behind a prefix no
# card code has, `M49-<code>-q.svg` (`M49-011-q.svg`), its tiles `M49-011-q2-2-3.svg`. A whole country's question
# map is its shared base, `NGA-b1.svg`, unless the base needs insets or the country has none: `USA-q.svg`.
QUESTION_MAP_ROLE = "questionMap"
# The physical features' tap maps (ruled 2026-12-28 by Jens Nordmark (@nordmarj); src/watermaps.py): every water in the
# frame of an M49 region's map, `M49-039-w.svg`, and the oceans on the world's, `WLD-w.svg`. A feature's own map is
# `P000123-m.svg`, its stem the feature's key.
WATERS_MAP_ROLE = "watersMap"
M49_PREFIX = "M49"

# A map's SVG (ruled 2026-11-06 by Jens Nordmark (@nordmarj): "add the SVG file names"): the
# PNG's basename with `.svg` for `.png`, `FIN-m.svg` beside `FIN-m.png`, drawn from the same figure by the lean
# writer (`wif_map.svgmap`) when `[output] svg_maps` is on. Rendered into `build/media/` with the PNG under the
# PNG's key, and in no deck yet: a note names the PNG only. A flag or emblem has none.
MAP_SVG_EXTENSION = "svg"

# A pronunciation recording (ruled 2026-11-01 by Jens Nordmark (@nordmarj); src/audio.py): the native place
# name's half n is `-pa<n>.mp3`, the capital's half n `-ca<n>.mp3` - a bilingual name has two halves, a
# split capital a half per city. Its own extension, so no picture basename can parse as one or the other
# way round, and the suffix is two letters where a picture's role is one: `-pa1` can never read as a
# picture role, nor `-f1` as audio. The files are the source's own MP3 transcode, fetched into
# `data/audio/`, so `.mp3` is the only extension. Slots are a single digit, as a picture's are.
# The English names' recordings (ruled 2026-11-07 by Jens Nordmark (@nordmarj); src/audio_eng.py): `placeEng`'s
# half n is `-pe<n>.mp3`, `capitalEng`'s `-ce<n>.mp3`, two letters like the native ones and never a picture role.
# The currencies' English recordings (ruled 2026-12-06 by Jens Nordmark (@nordmarj); src/audio_currency.py): `-cu1.mp3`
# under the currency's ISO 4217 code (`SEK-cu1.mp3`), one file shared by every note whose cell names the currency.
# A Currency note's own files (ruled 2026-12-22 by Jens Nordmark (@nordmarj); src/currencies.py) take the currency's
# entity key as their stem, never its ISO code - `SLE` is both the leone and Sierra Leone, and two currencies have no
# code: `C000123-cu1.mp3` its recording, `C000123-su1.mp3` to `-su3.mp3` its subunits' native names'. No card code
# has a C key's shape, so a currency's file never lands on a card's.
AUDIO_ROLES = {"placeAudio": "pa", "capitalAudio": "ca", "placeEngAudio": "pe", "capitalEngAudio": "ce",
               "currencyAudio": "cu", "subunitAudio": "su"}
AUDIO_SLOTS = 9
AUDIO_EXTENSION = "mp3"
AUDIO_BASENAME_RE = re.compile(r"^(?P<stem>.+)-(?P<role>pa|ca|pe|ce|cu|su)(?P<ordinal>[1-9])\.mp3$")
# A currency's entity key (`codes.CURRENCY_KEY_RE`) is the stem of its own files, and the only stem a subunit
# recording takes. The subunit slots of the Currency note type (`wif_deck.currency.SUBUNIT_SLOTS`).
SUBUNIT_SLOTS = 3

# Characters a code may contribute to a basename: exactly what :mod:`src.codes` and ISO
# 3166-2 normalisation can produce, and nothing else.
#
# The tilde is deliberately absent. Natural Earth marks an ISO 3166-2 code it invented
# with a trailing "~", and those rows are dropped in :mod:`src.boundaries` because an
# invented code is not identity. A tilde arriving here therefore means that filter has
# been bypassed, and raising is the right answer - this is the second line of defence,
# not a place to accommodate it.
SAFE_CHARS_RE = re.compile(r"[^A-Za-z0-9._-]")

# Formats a hand-placed original may arrive in. SVG is preferred - it re-renders at any
# future output size, where a PNG saved at today's size cannot - but Commons does not
# have an SVG of everything, particularly detailed emblems.
ASSET_EXTENSIONS = ("svg", "png", "jpg", "jpeg", "gif", "webp")


class MediaCollision(RuntimeError):
    """Two different regions claimed one basename. Always a bug, never recoverable."""


def sanitize(code_value: str) -> str:
    """A guard, not a transformation: an unusable character raises rather than being
    rewritten.

    Substituting one would be worse than useless here. Rewriting ``~`` to ``_`` maps two
    distinct codes onto one basename, which is precisely the silent
    overwrite the flat directory and :class:`MediaCollision` exist to prevent, and it
    would happen inside the function meant to prevent it. Codes reaching this point come
    from :mod:`src.codes` or from ISO 3166-2 normalisation, both constrained, so a
    character outside the set means a dataset defect, and those fail loudly.
    """
    bad = sorted(set(SAFE_CHARS_RE.findall(code_value)))
    if bad:
        raise ValueError(
            f"code {code_value!r} contains {''.join(bad)!r}, which cannot appear in a media "
            "basename; a substitution would risk mapping two codes onto one file"
        )
    return code_value


def role_suffix(role: str, ordinal: int = 1, full: bool = False, overlay: bool = False) -> str:
    """``("map", 1)`` -> ``-m``; ``("flag", 2)`` -> ``-f2``; ``("emblem", 1)`` -> ``-e1``.

    ``full`` asks for the unmasked twin: ``("flag", 2, True)`` -> ``-f2u``; ``overlay`` for the
    masked picture's overlay, ``-f2o``. A map cannot have either, so asking raises rather than
    quietly returning ``-m``.
    """
    if full and overlay:
        raise ValueError("a basename names the unmasked twin or the overlay, not both")
    if role in AUDIO_ROLES:
        if full or overlay:
            raise ValueError("a recording is never masked, so it has no unmasked twin or overlay")
        slots = SUBUNIT_SLOTS if role == "subunitAudio" else AUDIO_SLOTS
        if not 1 <= ordinal <= slots:
            raise ValueError(f"{role} half {ordinal} out of range; a recording has {slots} slots")
        return f"-{AUDIO_ROLES[role]}{ordinal}"
    if role not in ROLE_SLOTS:
        raise ValueError(f"unknown media role {role!r}; expected one of "
                         f"{sorted(ROLE_SLOTS) + sorted(AUDIO_ROLES)}")
    slots = ROLE_SLOTS[role]
    if not 1 <= ordinal <= slots:
        raise ValueError(f"{role} ordinal {ordinal} out of range; {role} has {slots} slot(s)")
    if role == "map":
        if full or overlay:
            raise ValueError("a map is never masked, so it has no unmasked twin or overlay")
        return "-m"
    variant = UNMASKED_SUFFIX if full else OVERLAY_SUFFIX if overlay else ""
    return f"-{ROLE_LETTER[role]}{ordinal}{variant}"


def basename_for(code: RegionCode | str, role: str = "map", ordinal: int = 1,
                 full: bool = False, overlay: bool = False, ext: str = "png") -> str:
    """``FIN`` -> ``FIN-m.png``; ``FIN.1_1`` -> ``FIN.1_1-m.png``; ``US-WA`` flag 2 ->
    ``US-WA-f2.png``; the same flag's unmasked twin -> ``US-WA-f2u.png``; the place name's second
    half's recording (``"placeAudio", 2``) -> ``US-WA-pa2.mp3``. ``ext`` is a flag's or emblem's
    rendered format, :data:`PICTURE_EXTENSIONS`: ``US-WA-f2o.webp``.

    Derived from the code, never the display name. Names collide - measured across this
    tool's own level 0 and level 1 coverage, 186 of 3,746 regions share a name with
    another region, and eight of them are called "Central" - while codes do not.
    """
    value = code.value if isinstance(code, RegionCode) else str(code)
    if role == "subunitAudio" and not CURRENCY_KEY_RE.fullmatch(value):
        raise ValueError(f"a subunit's recording is named by its currency's key (C000123), not {value!r}")
    if role in AUDIO_ROLES:
        ext = AUDIO_EXTENSION
    elif role == "map":
        if ext != "png":
            raise ValueError("a map's PNG is named here; its SVG by map_basename")
    elif ext not in PICTURE_EXTENSIONS:
        raise ValueError(f"a {role} is rendered as {' or '.join(PICTURE_EXTENSIONS)}, not {ext!r}")
    return f"{sanitize(value)}{role_suffix(role, ordinal, full, overlay)}.{ext}"


def currency_audio_basename(key: str, role: str = "currencyAudio", ordinal: int = 1) -> str:
    """``("C000123", "currencyAudio")`` -> ``C000123-cu1.mp3``, a Currency note's recording of its English name;
    ``("C000123", "subunitAudio", 2)`` -> ``C000123-su2.mp3``, of its second subunit's native name. Only a currency's
    entity key is a stem here."""
    if not CURRENCY_KEY_RE.fullmatch(key):
        raise ValueError(f"{key!r} is not a currency's entity key (C000123)")
    if role not in ("currencyAudio", "subunitAudio"):
        raise ValueError(f"a currency's recording is currencyAudio or subunitAudio, not {role!r}")
    if role == "currencyAudio" and ordinal != 1:
        raise ValueError("a currency has one recording of its name")
    return basename_for(key, role, ordinal)


def map_basename(code: RegionCode | str, fmt: str = "png") -> str:
    """``("FIN", "png")`` -> ``FIN-m.png``; ``("FIN", "svg")`` -> ``FIN-m.svg``: a card's whole map in the run's
    format (`[output] map_format`)."""
    if fmt not in ("png", MAP_SVG_EXTENSION):
        raise ValueError(f"a map is png or svg, not {fmt!r}")
    name = basename_for(code, "map")
    return name if fmt == "png" else svg_twin(name)


def overlay_basename(code: RegionCode | str) -> str:
    """``NG-LA`` -> ``NG-LA-o.svg``: the card's own layers, stacked on its frame's base."""
    value = code.value if isinstance(code, RegionCode) else str(code)
    return f"{sanitize(value)}-o.{MAP_SVG_EXTENSION}"


# The tiers whose shared bases are named after the tier's stem, numbered within the tier (ruled 2026-12-08 by Jens
# Nordmark (@nordmarj)): a second level's `BEL-l2-b1.svg`, as its tiles and question map already were. The first
# level keeps `BEL-b1.svg`, and the other-area tier its shipped names (`PSE-b<n>`, numbered after the first level's).
STEM_BASE_TIERS = frozenset({"second-level-subdivision"})


def base_basename(iso3: str, n: int, group: str = "") -> str:
    """``("NGA", 1)`` -> ``NGA-b1.svg``: a country's n-th shared base, numbered from 1; ``("BEL", 1,
    "second-level-subdivision")`` -> ``BEL-l2-b1.svg``, a tier in `STEM_BASE_TIERS` named after its stem."""
    if n < 1:
        raise ValueError(f"a base is numbered from 1, not {n}")
    stem = tier_stem(iso3, group) if group in STEM_BASE_TIERS else sanitize(iso3)
    return f"{stem}-b{n}.{MAP_SVG_EXTENSION}"


_BASE_STEM_RE = re.compile(r"^(?P<iso3>[A-Z]{3})(?:-(?P<letters>[a-z][a-z0-9]*))?$")


def parse_base(basename: str) -> tuple[str, str, int]:
    """``NGA-b1.svg`` -> ``("NGA", "NGA", 1)``; ``BEL-l2-b1.svg`` -> ``("BEL", "BEL-l2", 1)``: a shared base's country,
    stem and number - the one reader of a base's name. Raises on anything that is not a base. An other-area tier's
    base (``PSE-b2``) carries no tier in its name; its host card's `sharedmaps.group_of` says it."""
    stem, role, n, _ = _parse(basename)
    m = _BASE_STEM_RE.match(stem)
    if role != MAP_BASE_ROLE or m is None:
        raise ValueError(f"{basename!r} is not a shared base")
    letters = m.group("letters")
    if letters is not None and letters not in {TIER_QUESTION_LETTERS[g] for g in STEM_BASE_TIERS}:
        raise ValueError(f"{basename!r} names no tier whose bases carry its stem")
    return m.group("iso3"), stem, n


def region_question_basename(m49: str) -> str:
    """``"011"`` -> ``M49-011-q.svg``: the M49 region a country card's click card asks on."""
    if not re.fullmatch(r"[0-9]{3}", m49):
        raise ValueError(f"{m49!r} is not an M49 numeric code")
    return f"{M49_PREFIX}-{m49}-q.{MAP_SVG_EXTENSION}"


def country_question_basename(iso3: str) -> str:
    """``"USA"`` -> ``USA-q.svg``: a country's own question map, where its shared base will not do - a base with an
    inset for each subdivision off it, or a map of a country whose subdivisions share no base (2026-11-12)."""
    if not re.fullmatch(r"[A-Z]{3}", iso3):
        raise ValueError(f"{iso3!r} is not an alpha-3 code")
    return f"{iso3}-q.{MAP_SVG_EXTENSION}"


# The letters a tier's question maps carry after the alpha-3, by its group (`sharedmaps.group_of`).
TIER_QUESTION_LETTERS = {"other-area": "a", "second-level-subdivision": "l2"}
# A tier's stem (`tier_stem`), or that of one part of the other-area tier with a question map of its own, ``ESP-a2``
# (`mapparts.TIER_TABLE`).
TIER_STEM_RE = re.compile(r"[A-Z]{3}-(?:a[0-9]*|l2)")


def tier_question_basename(iso3: str, group: str = "other-area") -> str:
    """``"PSE"`` -> ``PSE-a-q.svg``: the question map of a country's second tier on its first level (an other-area
    card, `boundaries.TIER_UNITS`) where its cards share no base: those cards alone, never its first level's
    (ruled 2026-11-16 by Jens Nordmark (@nordmarj)). Its stem, ``PSE-a``, names its tiles (`question_tile_basename`).
    A second level's (``group`` ``second-level-subdivision``) is ``BEL-l2-q.svg``, its stem ``BEL-l2``."""
    return f"{tier_stem(iso3, group)}-q.{MAP_SVG_EXTENSION}"


def tier_stem(iso3: str, group: str) -> str:
    """``("BEL", "second-level-subdivision")`` -> ``BEL-l2``, ``("PSE", "other-area")`` -> ``PSE-a``: the stem a
    tier's question maps, tiles and (`STEM_BASE_TIERS`) bases are named after."""
    if not re.fullmatch(r"[A-Z]{3}", iso3):
        raise ValueError(f"{iso3!r} is not an alpha-3 code")
    if group not in TIER_QUESTION_LETTERS:
        raise ValueError(f"{group!r} is no tier with question maps of its own")
    return f"{iso3}-{TIER_QUESTION_LETTERS[group]}"


def stem_question_basename(stem: str) -> str:
    """``"ESP-a2"`` -> ``ESP-a2-q.svg``: the whole question map a tier's stem names (`tier_stem`, or a part's own:
    `mapparts.tier_stems`)."""
    if not TIER_STEM_RE.fullmatch(stem):
        raise ValueError(f"{stem!r} is no tier's stem")
    return f"{stem}-q.{MAP_SVG_EXTENSION}"


def question_tile_basename(stem: str, zoom: int, col: int, row: int) -> str:
    """``("MLT", 3, 4, 3)`` -> ``MLT-q3-4-3.svg``: a zoomed tile of the question map ``stem`` names (a country's
    alpha-3, or ``M49-011``), at ``zoom`` times, column ``col`` and row ``row`` of its grid."""
    if zoom < 2 or col < 0 or row < 0:
        raise ValueError(f"no tile at zoom {zoom}, column {col}, row {row}")
    return f"{sanitize(stem)}-q{zoom}-{col}-{row}.{MAP_SVG_EXTENSION}"


def svg_twin(basename: str) -> str:
    """``FIN-m.png`` -> ``FIN-m.svg``: the map's SVG beside its PNG. Raises on anything but a map's PNG."""
    role = _parse(basename)[1]
    if role != "map" or not basename.endswith(".png"):
        raise ValueError(f"{basename!r} is not a map's PNG; only a map has an SVG twin")
    return f"{basename[:-len('.png')]}.{MAP_SVG_EXTENSION}"


def _parse(basename: str) -> tuple[str, str, int, str]:
    """``(stem, role, ordinal, variant)``, the variant ``u`` for the unmasked twin, ``o`` for an overlay, else ``""``."""
    audio = AUDIO_BASENAME_RE.match(basename)
    if audio is not None:
        role = {v: k for k, v in AUDIO_ROLES.items()}[audio.group("role")]
        if role == "subunitAudio" and (not CURRENCY_KEY_RE.fullmatch(audio.group("stem"))
                                       or int(audio.group("ordinal")) > SUBUNIT_SLOTS):
            raise ValueError(f"{basename!r}: a subunit's recording is `C000123-su<1-{SUBUNIT_SLOTS}>.mp3`")
        return audio.group("stem"), role, int(audio.group("ordinal")), ""
    m = DECK_BASENAME_RE.match(basename)
    if m is None:
        raise ValueError(f"{basename!r} is not a deck media basename")
    if m.group("map"):
        return m.group("stem"), "map", 1, ""
    if m.group("overlay"):
        return m.group("stem"), MAP_OVERLAY_ROLE, 1, ""
    if m.group("base"):
        return m.group("stem"), MAP_BASE_ROLE, int(m.group("base_n")), ""
    if m.group("waters"):
        return m.group("stem"), WATERS_MAP_ROLE, 1, ""
    if m.group("qmap"):
        return m.group("stem"), QUESTION_MAP_ROLE, 1, ""
    if m.group("qtile"):
        return m.group("stem"), QUESTION_MAP_ROLE, int(m.group("zoom")), ""
    role = {"f": "flag", "e": "emblem"}[m.group("role")]
    ordinal = int(m.group("ordinal"))
    if ordinal > ROLE_SLOTS[role]:
        raise ValueError(f"{basename!r} names {role} slot {ordinal}, but there are only "
                         f"{ROLE_SLOTS[role]}")
    return m.group("stem"), role, ordinal, m.group("variant") or ""


def parse_basename(basename: str) -> tuple[str, str, int]:
    """``US-WA-f2.png`` -> ``("US-WA", "flag", 2)``; ``US-WA-ca1.mp3`` -> ``("US-WA", "capitalAudio", 1)``.
    Raises on anything else.

    The inverse of :func:`basename_for`, and the reason every role carries a suffix. A
    twin names the same slot as the file it sits beside - ``US-WA-f2u.png`` is also
    ``("US-WA", "flag", 2)`` - which is what :func:`is_unmasked` is for.
    """
    stem, role, ordinal, _ = _parse(basename)
    return stem, role, ordinal


def is_unmasked(basename: str) -> bool:
    """Is this the unmasked twin rather than the picture a card asks the question with?"""
    return _parse(basename)[3] == UNMASKED_SUFFIX


def is_overlay(basename: str) -> bool:
    """Is this a masked picture's overlay (``-f1o``), stacked over its unmasked twin?"""
    return _parse(basename)[3] == OVERLAY_SUFFIX


def asset_basename(code: RegionCode | str, role: str, ordinal: int, ext: str) -> str:
    """Name for a hand-placed original under ``assets/media/``.

    ``SWE`` flag 1 saved as SVG -> ``SWE-f1.svg``.

    The deck basename's grammar with the original extension in place of ``.png``. There
    is no fetch pipeline and no source fingerprint in the name: flags and emblems are
    sourced by hand, because no repository covers the world's subdivisions with enough
    completeness to script it, and a person cannot type the hash of a URL. Provenance
    lives in the attribution file beside the assets instead, which is also where a
    licence and a credit can live - a fetch could never have supplied those.

    This is exactly where the decision to give *every* role a suffix earns itself back.
    These names are typed by a human, so ``SWE-f1.svg`` has to be checkable on sight; in
    the scheme this grammar came from a flag is written with no suffix at all, and a
    mistyped ``SWE.svg`` is indistinguishable from a correct one.
    """
    if role == "map":
        raise ValueError("maps are rendered from boundary data; they are not assets")
    if role in AUDIO_ROLES:
        raise ValueError("recordings are fetched into data/audio/ (src/audio.py); they are not assets")
    clean = ext.lower().lstrip(".")
    if clean not in ASSET_EXTENSIONS:
        raise ValueError(
            f"{ext!r} is not a supported asset format; expected one of "
            f"{', '.join(ASSET_EXTENSIONS)}"
        )
    value = code.value if isinstance(code, RegionCode) else str(code)
    return f"{sanitize(value)}{role_suffix(role, ordinal)}.{clean}"


def parse_asset_basename(basename: str) -> tuple[str, str, int, str]:
    """``SWE-f1.svg`` -> ``("SWE", "flag", 1, "svg")``. Raises on anything else.

    The inverse of :func:`asset_basename`. A person places these files by hand, so this
    is the validation that tells them which name they got wrong, rather than the file
    being silently ignored.
    """
    stem, dot, ext = basename.rpartition(".")
    if not dot:
        raise ValueError(f"{basename!r} has no extension")
    ext = ext.lower()
    if ext not in ASSET_EXTENSIONS:
        raise ValueError(
            f"{basename!r} is not a supported asset format; expected one of "
            f"{', '.join(ASSET_EXTENSIONS)}"
        )
    try:
        code, role, ordinal, variant = _parse(stem + ".png")
        if variant:
            # The variant letter is a *deck* basename only: the unmasked twin is rendered
            # from the source beside it, never placed. Refusing it here is what stops
            # somebody dropping `SWE-f1u.svg` into assets/media and wondering why nothing
            # reads it - `find` looks for `SWE-f1.svg` and would never see it.
            raise ValueError(
                f"{basename!r} names an unmasked twin or an overlay, which is rendered from the "
                "source asset rather than placed; drop the trailing "
                f"{variant!r}"
            )
    except ValueError as exc:
        # Reported against the name that was actually typed. The ".png" above is an
        # implementation detail of reusing the deck parser, and a message quoting it
        # would send someone looking for a mistake they did not make.
        raise ValueError(str(exc).replace(repr(stem + ".png"), repr(basename))) from None
    if role == "map":
        raise ValueError(f"{basename!r} names a map; maps are rendered, not placed")
    if role in AUDIO_ROLES:      # unreachable while the parse above is fed `.png`; kept as the guard
        raise ValueError(f"{basename!r} names a recording; recordings are fetched into data/audio/")
    return code, role, ordinal, ext


class MediaCache:
    """Flat cache directory plus its index. One instance per run."""

    def __init__(self, build_dir: Path, fingerprint: str) -> None:
        self.dir = Path(build_dir)
        self.fingerprint = fingerprint
        self.index_path = self.dir / INDEX_FILENAME
        self._index: dict[str, dict[str, str]] = {}
        self._claimed: dict[str, str] = {}  # basename -> code, this run only
        if self.index_path.exists():
            try:
                self._index = json.loads(self.index_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                self._index = {}

    # --- naming -----------------------------------------------------------

    def claim(self, code: RegionCode, role: str = "map", fmt: str = "png") -> str:
        """Reserve a basename for a code, failing loudly on any collision; a map's in ``fmt``."""
        basename = map_basename(code, fmt) if role == "map" else basename_for(code, role)
        owner = self._claimed.get(basename)
        if owner is not None and owner != code.value:
            raise MediaCollision(
                f"basename {basename!r} claimed by both {owner!r} and {code.value!r}; "
                "build/media must stay flat, so basenames have to be globally unique"
            )
        self._claimed[basename] = code.value
        return basename

    def path(self, basename: str) -> Path:
        return self.dir / basename

    # --- cache ------------------------------------------------------------

    def is_fresh(self, basename: str, code: RegionCode, fingerprint: str | None = None,
                 geometry: str | None = None, data: str | None = None) -> bool:
        """True when a usable file for this exact code and render spec already exists.

        An entry without recorded stats is treated as stale: the manifest reports those
        stats on every run, so a cache hit has to be able to reproduce them.

        ``fingerprint`` overrides the run's own, and exists because not everything in this
        directory depends on the same things. A rendered map depends on 74 render
        constants and the algorithm version; a flag depends on its source bytes and the
        two constants that resize it. Sharing one key would throw away every flag in the
        deck whenever a lake threshold moved - work that has nothing to do with lakes.

        ``geometry`` is :func:`geometry_key` of what a map draws as its own. The render constants
        alone missed a boundary change: on 2026-09-14 France, China and the United States kept
        maps drawing Clipperton, the Paracels and Midway after those were refiled as cards of
        their own, because nothing any key covered had changed.

        ``data`` is :meth:`datastamp.DatasetStamp.key` - what the *rest* of the map draws: the
        world layer, the waters, the lakes, and that country's own subdivisions. A map's own
        geometry can sit still while every one of those moves, and measured that way 7 of 188
        zip members differed between a warm build and a cold one, all maps,
        with identical stats and an identical ``geometry``.

        **A missing key invalidates; it is never adopted.** Adopting a key an older entry
        lacks - and :meth:`flush` then writing the adopted value out - would launder an
        unverified entry into one that looks verified, and leave unnoticed the very drift the
        key exists to catch. So an entry recorded before either key exists is stale, and
        re-renders once.

        A caller that passes neither - every asset call, :func:`assets.prepare_cached` - is not
        asked about either, and is unaffected. That is what keeps the asset cache key separate
        from the map's by construction rather than by care.
        """
        entry = self._index.get(basename)
        if entry is None:
            return False
        if entry.get("fingerprint") != (self.fingerprint if fingerprint is None else fingerprint):
            return False
        if geometry is not None and entry.get("geometry") != geometry:
            return False
        if data is not None and entry.get("data") != data:
            return False
        if not isinstance(entry.get("stats"), dict):
            return False
        if entry.get("code") != code.value:
            raise MediaCollision(
                f"cached {basename!r} belongs to {entry.get('code')!r}, not {code.value!r}"
            )
        return self.path(basename).exists()

    def record(self, basename: str, code: RegionCode, stats: dict,
               fingerprint: str | None = None, geometry: str | None = None,
               data: str | None = None) -> None:
        """``stats`` is whatever the render layer measured; this module does not
        interpret it, it only has to hand the same values back on a cache hit.

        ``fingerprint`` must match whatever :meth:`is_fresh` will be asked for later.
        """
        self._index[basename] = {
            "code": code.value,
            "fingerprint": self.fingerprint if fingerprint is None else fingerprint,
            "stats": dict(stats),
        }
        if geometry is not None:
            self._index[basename]["geometry"] = geometry
        if data is not None:
            self._index[basename]["data"] = data

    def forget(self, basenames) -> list[str]:
        """Drop these cached renders and their index entries. Returns what was actually there.

        For a source picture that has gone: a ruling removed the flag this render was made
        from, and nothing will ask for it again, so the entry would sit in the index for ever
        naming a file whose source no longer exists. It is a cache, so losing an entry costs
        only the time to render it again - but a stale render is not harmless here, because the
        contact sheets and `reports/assets.json` are read *by a person* deciding what a card
        shows, and a picture a ruling discarded must not appear in either.

        :meth:`flush` still writes the index; this only changes it in memory, like every other
        method here.
        """
        gone = []
        for basename in basenames:
            path = self.path(basename)
            removed = self._index.pop(basename, None) is not None
            if path.exists():
                path.unlink()
                removed = True
            if removed:
                gone.append(basename)
        return gone

    def unreferenced(self, stems, keep, roles=("flag", "emblem")) -> list[str]:
        """Cached files of these ``stems`` and ``roles`` that ``keep`` does not name.

        The sweep behind :meth:`forget`, and the whole of its safety is in the two arguments.
        A cached file goes only when the caller has just *established* that nothing refers to
        it: ``stems`` are the region codes this run actually looked at, and ``keep`` is every
        basename it found a source for. Anything else in the directory is left alone.

        **That is not a nicety, it is the trap.** ``--prepare-assets`` takes a subset of
        countries and routinely runs that way, so "everything this run did not touch" would
        mean most of the cache, and a partial run would empty it. Scoping to the visited
        stems makes a partial sweep exactly as correct as a whole-world one - it simply
        reaches less.

        ``roles`` keeps maps out by default, for the same reason: the asset pass renders no
        maps, so it knows nothing about them and has no business deleting one.

        What this reaches, each from a way the directory grew:

        - **An orphaned unmasked twin.** A mask turned off, or a `<text>` the redaction no
          longer takes out, and the asset stops having a twin - but last run's ``…u.png``
          is still there and `prepare_cached` simply stops naming it. Seven were orphaned on
          2026-09-17 and had to be pruned by hand.
        - **A render whose slot moved.** Bahrain's four logos became emblems on 2026-09-17,
          so `BHR.1_1-f1.png` names a flag the region no longer has; a lone `-e2` promoted to
          `-e1` does the same thing one slot along.
        - **A render whose picture went** without `--reject` (which prunes its own, through
          :meth:`forget`) - a staged file removed by hand, or a layer dropped from the config.

        An entry with no file on disk counts: it is still an index row naming a render that
        does not exist, and `reports/assets.json` and the contact sheets are read by a person.
        """
        keep = set(keep)
        stems = set(stems)
        names = set(self._index)
        if self.dir.exists():
            names |= {p.name for ext in PICTURE_EXTENSIONS for p in self.dir.glob(f"*.{ext}")}
        out = []
        for basename in sorted(names):
            if basename in keep:
                continue
            try:
                stem, role, _, _ = _parse(basename)
            except ValueError:
                continue          # not ours to judge; a stray file is left where it is
            if role in roles and stem in stems:
                out.append(basename)
        return out

    def flush(self) -> None:
        """Written once at the end of a run; sorted, so the index itself is stable."""
        self.dir.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(dict(sorted(self._index.items())), indent=2, sort_keys=True)
        self.index_path.write_text(payload + "\n", encoding="utf-8")

    def stats(self, basename: str) -> dict:
        """The recorded measurements for a cached file, or empty if there are none."""
        entry = self._index.get(basename) or {}
        recorded = entry.get("stats")
        return dict(recorded) if isinstance(recorded, dict) else {}


def geometry_key(*geometries) -> str:
    """A short hash of the shapes a map depends on, stable across runs for the same data.

    Normalised before hashing, so the same polygon read twice in a different vertex order or
    part order keys the same. Empty or missing shapes count as empty.
    """
    import hashlib

    digest = hashlib.sha256()
    for geometry in geometries:
        digest.update(geometry if isinstance(geometry, bytes) else geometry_bytes(geometry))
    return digest.hexdigest()[:16]


def geometry_bytes(geometry) -> bytes:
    """What :func:`geometry_key` hashes of one shape, and takes in its place: for a shape many keys hold, such as a
    country's outline beside each of its subdivisions."""
    import shapely

    if geometry is None or geometry.is_empty:
        return b"empty"
    return shapely.to_wkb(shapely.normalize(geometry), output_dimension=2)

