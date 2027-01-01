"""Deck assembly for the generator: the order new cards come in, the top-level deck's description, the build stamp,
and the manifest.

Knows nothing about map projections. The Region note type, its templates and the ``.apkg`` writer are the deck
writer's (`wif_deck`, https://github.com/world-in-flashcards/deck-writer), which the export Lambda installs too, so
there is one writer. Identity rules, in the order they matter:

1. ``MODEL_ID`` is a constant and must never change - a new id means a *second* note
   type in the user's collection rather than an update to the first.
2. Deck ids are derived deterministically from the deck name, so the same config always
   targets the same deck, and the default deck's id is pinned as a constant.
3. Note GUIDs come from :mod:`.notes`, read from ``assets/notes/entities.tsv``.

The world deck also carries the Currency notes (`src.currencies`) and the Physical Feature notes (`src.physical`), each in
their own subdeck under its pinned id, and is also written as AnkiWeb parts: three of the regions, one of the currencies and
one of the physical features.
"""

from __future__ import annotations

import json
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import wif_deck
from wif_deck.package import DEFAULT_DECK_NAME, FIXED_TIMESTAMP, Deck, Note, deck_id_for
from wif_deck.region import MODEL_ID, REGION

from .notes import SECOND_LEVEL, TAG_ROOT, NoteData, compose_named_cards


# --- packaging ----------------------------------------------------------------


def build_stamp(root: Path, *checkouts) -> tuple[int, str]:
    """The modification time a build stamps on its note type and notes, and how it was chosen.

    Anki's import updates an existing note type or note by default only where the file's copy is
    *newer*, so the fixed 2020 epoch left every rebuilt deck's changes unimported - the CSS of
    2026-11-08 among them. **The last commit's time** (ruled 2026-11-08 by Jens Nordmark
    (@nordmarj)): the same code and input still give a byte-identical deck, and each commit is newer
    than the last; a working tree with uncommitted changes to tracked files takes the build time,
    as does a tree git cannot read. ``checkouts`` are the sibling checkouts' states (`datalock.State`: the tables,
    then the pictures): where one is not the commit its lock pins, or has uncommitted changes, the build is not that
    commit's either, and takes the build time (2026-11-23, the data repo a sibling checkout; 2026-11-24, the media
    repo too)."""
    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                              check=True).stdout.strip()

    try:
        committed = int(git("log", "-1", "--format=%ct"))
        dirty = bool(git("status", "--porcelain", "--untracked-files=no"))
    except (OSError, subprocess.CalledProcessError, ValueError):
        return int(time.time()), "the build time (no git history readable)"
    if dirty:
        return int(time.time()), "the build time (uncommitted changes: not reproducible)"
    for checkout in checkouts:
        if checkout is not None and checkout.problem:
            return int(time.time()), f"the build time ({checkout.problem}: not reproducible)"
    return committed, "the last commit's time"


# The data sources behind the whole deck, for the top-level deck's description: what each card's own `source` does not
# name - the boundary datasets and the name, fact and code sources - with the per-picture and per-recording sources
# pointed to there. HTML, as Anki renders a description without its Markdown option.
SOURCES_LIST = """
<div><b>Maps</b></div>
<ul>
<li>Natural Earth - public domain - https://www.naturalearthdata.com/</li>
<li>GADM 4.1 - https://gadm.org/; Austria's data the Government of Austria's, CC BY-SA 2.0</li>
<li>geoBoundaries (gbOpen) - each country's file under its own licence (CC BY, CC BY-SA, ODbL, the Open Government
Licence or public domain),
named on its cards - https://www.geoboundaries.org/</li>
<li>Overture Maps Foundation, divisions and base (OpenStreetMap contributors, ODbL 1.0; Esri Community Maps, CC0) -
https://overturemaps.org/</li>
<li>OCHA Common Operational Datasets, administrative boundaries (COD-AB), via HDX - CC BY-IGO -
https://data.humdata.org/</li>
<li>World Bank Official Boundaries - CC BY 4.0 - https://datacatalog.worldbank.org/</li>
<li>Marine Regions: Maritime Boundaries (EEZ) v12, Global Oceans and Seas v1 and the gazetteer - CC BY 4.0; IHO Sea
Areas v3 - CC BY-NC-SA 4.0 - https://www.marineregions.org/</li>
<li>SeaVoX Salt and Fresh Water Body Gazetteer v19, British Oceanographic Data Centre, through Marine Regions - CC BY
4.0</li>
<li>HydroLAKES 1.0, Messager et al. (2016) - CC BY 4.0 - https://www.hydrosheds.org/products/hydrolakes</li>
</ul>
<div><b>Flags and emblems</b></div>
<ul>
<li>Wikimedia Commons and Wikipedia, government websites, and FOTW Flags Of The World - each picture's file, author
and licence under "Sources" on its card's back</li>
<li>Redrawn pictures: drawn by World in Flashcards Map Renderer, CC0</li>
</ul>
<div><b>Names, facts and codes</b></div>
<ul>
<li>Wikipedia and Wiktionary - CC BY-SA 4.0; Wikidata - CC0</li>
<li>GeoNames - CC BY 4.0 - https://www.geonames.org/</li>
<li>PCGN Toponymic Factfiles - Open Government Licence v3.0</li>
<li>UN M49 standard regions - UN Statistics Division</li>
<li>ISO 3166, ISO 4217 (List One), the ITU's country codes and IANA's root zone, for the codes</li>
</ul>
<div><b>Pronunciations</b></div>
<ul>
<li>Wikimedia Commons and Lingua Libre - each recording's file, author and licence under "Sources" on its card's
back</li>
<li>Voice of America Pronunciation Guide - public domain</li>
</ul>
""".strip()


# The deck's licence statement (ruled 2026-11-15 by Jens Nordmark (@nordmarj)): the project's own work under the MIT
# License, every item keeping its source's own terms, the share-alike maps named. Shown above the fold.
LICENCE_NOTE = ("<p>This project's own work is under the MIT License (Copyright (c) 2026 Jens Nordmark). "
                "Every map, picture and recording also keeps its source's own terms, named under "
                "\"Sources\" on its card's back: some allow only non-commercial use (GADM's boundary data, FOTW's "
                "drawings, the IHO Sea Areas), and the maps of Austria's and Greenland's subdivisions are CC BY-SA.</p>")

# geosiwk credited as the deck's inspiration and model, and a minor data source (ruled 2026-11-16 by Jens Nordmark
# (@nordmarj)); wherever it was not the original source, the card credits the original instead.
ACKNOWLEDGEMENT = ("<p>World in Flashcards was inspired by and modelled on AlmePond's deck Geography Stuff I Wanna "
                   "Know, https://github.com/AlmePond/Geography_Stuff_I_Wanna_Know, which was also a minor data "
                   "source.</p>")


def top_description(terms: str = "") -> str:
    """The top-level deck's description: one line, the licence, the data sources folded away, and a source's terms."""
    terms_part = f"\n<p>{terms}</p>" if terms else ""
    return ("<p>Every card's own sources are under \"Sources\" on its back.</p>\n" + LICENCE_NOTE + "\n"
            + ACKNOWLEDGEMENT + "\n<details><summary>Data sources and licences</summary>\n" + SOURCES_LIST + terms_part + "\n</details>")


def _live_codes() -> set[str]:
    """Every card code of the deck (`assets/notes/entities.tsv`, live): read only where a caption names a card a
    build did not include."""
    from . import keys

    return {e.code for e in keys.load_entities() if e.status == keys.LIVE}


def compose_captions(notes: list[NoteData]) -> None:
    """The captions naming other cards, composed from the named cards' current answers before anything is written
    (`notes.compose_named_cards`; ruled 2026-11-29 by Jens Nordmark (@nordmarj)): a caption naming a card that is no
    longer in the deck, or no longer has that picture, refuses the build. Composing twice changes nothing, so the deck
    and its manifest each call it."""
    for notice in compose_named_cards(notes, live=_live_codes):
        print(notice)


def _area(note: NoteData) -> float:
    try:
        return float(note.fields.get("area") or 0)
    except ValueError:
        return 0.0


def study_order(notes: list[NoteData]) -> list[NoteData]:
    """The order a new learner meets the notes in, written as each note's new-card position (`due`; ruled 2026-11-22
    by Jens Nordmark (@nordmarj), "Countries, then by country"): every country or territory card first - sovereign
    states (no `admin`) before dependencies, each group largest `area` first - then every other card grouped by its
    country, the groups in the country cards' order, each group largest first. A note's own cards follow one another
    in template order. Ties fall back to the code, so the order is stable; a learner's deck options may override it."""
    def by_size(n: NoteData) -> tuple:
        return (-_area(n), n.code.value)

    countries = [n for n in notes if n.code.is_country]
    sovereign = sorted((n for n in countries if not n.fields.get("admin")), key=by_size)
    dependent = sorted((n for n in countries if n.fields.get("admin")), key=by_size)
    country_rank = {n.code.value: i for i, n in enumerate(sovereign + dependent)}
    rest = sorted((n for n in notes if not n.code.is_country),
                  key=lambda n: (country_rank.get(n.code.country, len(country_rank)), n.code.country) + by_size(n))
    return sovereign + dependent + rest


def write_package(
    notes: list[NoteData],
    media_paths: list[Path],
    out_path: Path,
    deck_name: str = DEFAULT_DECK_NAME,
    description: str = "",
    timestamp: int = FIXED_TIMESTAMP,
    currencies=None,
    features=None,
) -> Path:
    """Write one .apkg through the deck writer (`wif_deck`). ``media_paths`` is the explicit list of files referenced
    by the notes being written - never the whole cache directory, so a stale render cannot stow away in the
    deliverable.

    ``description`` is text a source's terms ask for on every copy (FOTW's copyright text, where a FOTW picture is
    in the deck; ruled 2026-10-19). It goes, with the list of data sources, on the top-level deck
    (:func:`top_description`), which is packaged beside the notes' deck; the notes' deck itself carries none. It
    changes no id: a deck's id comes from its name alone.

    ``currencies`` (a `src.currencies.CurrencySet`, the world build's) adds the Currency notes in their own subdeck
    beside the notes' deck, under the same top-level deck, their media with them, new after every Region card.
    ``features`` (a `src.physical.FeatureSet`) adds the Physical Feature notes the same way, after the currencies."""
    compose_captions(notes)
    top_name = deck_name.split("::", 1)[0]
    if top_name == deck_name:
        deck = Deck(deck_id_for(deck_name), deck_name, top_description(description))
        decks = [deck]
    else:
        # Anki's import matches a deck by name and replaces its description only with a non-empty one
        # (rslib import/decks.rs, `update_normal_with_other`): the top-level deck lands on the one a learner already
        # has, and the notes' deck gets a pointer, never an empty string, or its old text would stay.
        deck = Deck(deck_id_for(deck_name), deck_name, f"<p>Data sources and licences: see the {top_name} deck.</p>")
        decks = [Deck(deck_id_for(top_name), top_name, top_description(description)), deck]
    package_notes = [Note(guid=note.guid, fields=note.ordered_fields(), tags=note.tags, note_type=REGION, deck=deck,
                          due=position)
                     for position, note in enumerate(study_order(notes), start=1)]
    for what, beside in (("currencies", currencies), ("features", features)):
        if beside is None:
            continue
        own = beside.own_deck()
        if top_name != own.name.split("::", 1)[0] or top_name == deck_name:
            raise ValueError(f"the {what}' deck is {own.name}: not a subdeck of {top_name!r}")
        decks.append(own)
        package_notes += beside.package_notes(own, start=len(package_notes) + 1)
        media_paths = [*media_paths, *beside.media]
    return wif_deck.write_package(package_notes, out_path, decks=decks, media_paths=media_paths, timestamp=timestamp)


@dataclass(frozen=True)
class Part:
    """One of the decks the world deck is also written as: its frozen name and pinned id, what its file name adds to
    the world deck's, and the tags - of which a note carries one - that put a note in it."""

    name: str
    deck_id: int
    suffix: str
    tags: tuple[str, ...]


# The world deck in three parts, for AnkiWeb, which takes at most 250 MB a shared deck (ruled 2026-12-19 by Jens Nordmark
# (@nordmarj): "Three parts", built beside the world deck "from now on"; the names are the ruling's). Each is a top-level
# deck, so the three import side by side, and AnkiWeb updates a shared deck only from the name it was shared under: never
# change a name or an id. Null Island, on no continent, goes with Africa.
PARTS = (
    Part("World in Flashcards: Europe", 1333282479, "Europe", (f"{TAG_ROOT}::continent::europe",)),
    Part("World in Flashcards: Asia and Oceania", 1809469380, "Asia_and_Oceania",
         (f"{TAG_ROOT}::continent::asia", f"{TAG_ROOT}::continent::oceania")),
    Part("World in Flashcards: Africa and the Americas", 1669108785, "Africa_and_the_Americas",
         (f"{TAG_ROOT}::continent::africa", f"{TAG_ROOT}::continent::north-america",
          f"{TAG_ROOT}::continent::south-america", f"{TAG_ROOT}::continent::antarctica",
          f"{TAG_ROOT}::feature::easter-egg")),
)
# The second-level subdivisions of every other country in one part of their own; the world deck has them all (ruled 2026-12-30
# and 2026-12-31 by Jens Nordmark (@nordmarj)). Read off the level tag before the continent's: a card whose level is
# `other-area`, as England's ceremonial counties, stays on its continent. Frozen once shared, as the three are.
SECOND_LEVEL_PART = Part("World in Flashcards: More Second-Level Subdivisions", 1640320613, "More_Second_Level_Subdivisions",
                         (f"{TAG_ROOT}::level::{SECOND_LEVEL}",))
# The countries whose second level the three parts already held when they were first shared, on 2026-12-19: it stays there, so
# that a learner's part goes on being updated (ruled 2026-12-31 by Jens Nordmark (@nordmarj)). Never add a country.
SECOND_LEVEL_ON_CONTINENT = frozenset({"BEL", "BGD", "BIH", "CIV", "ESP", "FJI", "FRA", "ITA", "LKA", "MAR", "PHL"})
# The currencies as a fourth part of their own (ruled 2026-12-22 by Jens Nordmark (@nordmarj): "In the world build + own
# part"), taken by no tag: every Currency note, and only those. Frozen once shared, as the three are.
CURRENCY_PART = Part("World in Flashcards: Currencies", 2128700835, "Currencies", ())
# The physical features likewise, by the same rule. Frozen once shared.
PHYSICAL_PART = Part("World in Flashcards: Physical Geography", 1412906353, "Physical_Geography", ())
PART_LIMIT_BYTES = 250_000_000


def part_of(note: NoteData) -> Part:
    """The one part a note belongs to: :data:`SECOND_LEVEL_PART` by its level tag, unless its country is one of
    :data:`SECOND_LEVEL_ON_CONTINENT`, else the continent's by its tag. A note in none or in two is refused."""
    if note.code.country not in SECOND_LEVEL_ON_CONTINENT and any(t in SECOND_LEVEL_PART.tags for t in note.tags):
        return SECOND_LEVEL_PART
    found = [p for p in PARTS if any(t == tag or t.startswith(tag + "::") for t in note.tags for tag in p.tags)]
    if len(found) != 1:
        raise ValueError(f"{note.code.value} belongs to {len(found)} parts of the deck, not one: {note.tags}")
    return found[0]


def is_world(notes: list[NoteData], live: set[str] | None = None) -> bool:
    """Whether these notes are the whole deck: every live card code of the entity table."""
    return (_live_codes() if live is None else live) <= {n.code.value for n in notes}


def write_parts(
    notes: list[NoteData],
    media_paths: list[Path],
    world_path: Path,
    description: str = "",
    timestamp: int = FIXED_TIMESTAMP,
    currencies=None,
    features=None,
) -> list[tuple[Part, Path, int]]:
    """Write the world deck's :data:`PARTS` and :data:`SECOND_LEVEL_PART` beside it, one ``.apkg`` each; returns each part's
    file and note count.
    ``currencies`` (`src.currencies.CurrencySet`) adds :data:`CURRENCY_PART`, the Currency notes alone, and
    ``features`` (`src.physical.FeatureSet`) :data:`PHYSICAL_PART`.

    The same notes as the world deck's - GUID, fields, note type - in the same order, so a learner may import any of the
    files over another and get updates, never duplicates. Each file carries only its own notes' media; a picture or map
    two parts share is in both."""
    compose_captions(notes)
    paths = {Path(p).name: p for p in media_paths}
    members: dict[Part, list[NoteData]] = {p: [] for p in (*PARTS, SECOND_LEVEL_PART)}
    for note in study_order(notes):
        members[part_of(note)].append(note)
    missing = sorted({m for n in notes for m in n.media_basenames} - set(paths))
    if missing:
        raise FileNotFoundError(f"{len(missing)} file(s) the notes use are not among the deck's media: {missing[:5]}")
    written = []
    for part, own in members.items():
        if part is SECOND_LEVEL_PART and not own:
            continue
        deck = Deck(part.deck_id, part.name, top_description(description))
        out = world_path.with_name(f"{world_path.stem}_{part.suffix}{world_path.suffix}")
        wif_deck.write_package(
            [Note(guid=n.guid, fields=n.ordered_fields(), tags=n.tags, note_type=REGION, deck=deck, due=position)
             for position, n in enumerate(own, start=1)],
            out, decks=[deck], media_paths={paths[m] for n in own for m in n.media_basenames}, timestamp=timestamp)
        written.append((part, out, len(own)))
    for part, beside in ((CURRENCY_PART, currencies), (PHYSICAL_PART, features)):
        if beside is None:
            continue
        deck = Deck(part.deck_id, part.name, top_description(description))
        out = world_path.with_name(f"{world_path.stem}_{part.suffix}{world_path.suffix}")
        wif_deck.write_package(beside.package_notes(deck), out, decks=[deck], media_paths=beside.media,
                               timestamp=timestamp)
        written.append((part, out, len(beside.notes)))
    return written


def write_manifest(
    notes: list[NoteData],
    out_path: Path,
    deck_name: str,
    render_fingerprint: str,
    copyright: dict[str, str] | None = None,
    identity: dict[str, tuple[str, list[str]]] | None = None,
    data: dict[str, str] | None = None,
    media: dict[str, str] | None = None,
    currencies=None,
    features=None,
) -> Path:
    """Audit trail: the deck's contents without opening Anki, and the only record tying
    a flattened media basename back to its region code.

    ``copyright`` - source name -> the copyright text its terms ask a copy to carry - is
    written only when given, so a deck without such a source keeps its manifest bytes.

    ``identity`` - code -> (entity key, former codes oldest first), from ``assets/notes/entities.tsv`` and
    ``code_history.tsv`` (`src.keys`) - adds each note's ``key``, and ``former_codes`` where it has any.

    ``data`` - the tables the deck was built from (`src.datalock`: the pinned commit, and the checkout's state) - is
    written only when given, as is ``media``, the pictures' commit (`src.datalock`, ``media.lock``), and
    ``currencies``, the Currency notes packaged beside the regions (`src.currencies.manifest_section`), and
    ``features``, the Physical Feature notes (`src.physical.manifest_section`)."""
    compose_captions(notes)
    payload = {
        "deck": {"name": deck_name, "deck_id": deck_id_for(deck_name), "model_id": MODEL_ID},
        **({"copyright": dict(sorted(copyright.items()))} if copyright else {}),
        **({"data": dict(sorted(data.items()))} if data else {}),
        **({"media": dict(sorted(media.items()))} if media else {}),
        "render_fingerprint": render_fingerprint,
        "note_count": len(notes),
        "notes": [
            {
                "code": n.code.value,
                "level": n.code.level.value,
                "guid": n.guid,
                **({"key": identity[n.code.value][0]} if identity and n.code.value in identity else {}),
                **({"former_codes": identity[n.code.value][1]}
                   if identity and identity.get(n.code.value, ("", []))[1] else {}),
                "tags": n.tags,
                "media": list(dict.fromkeys(n.media_basenames)),   # each file once, in first-use order
                # How much of the region its map actually shows. Framing on the dominant
                # landmass can leave real territory off the canvas, and that decision is
                # invisible in the PNG.
                # Sorted: these values reach us in insertion order from a fresh render
                # and in key order from the cache index, and the manifest must not
                # depend on which run produced them.
                "frame": dict(sorted(n.frame.items())),
                "fields": {k: v for k, v in n.fields.items() if v},
                # Each capital dot with its real point, source, panel, position and the render key of
                # the map it was placed on (src/capitaldot.py); only where the note has one.
                **({"capital_dots": n.capital_dots} if n.capital_dots else {}),
                # Each recording with its half, basename and Commons file (src/audio.py); only where it has one.
                **({"audio": n.audio} if n.audio else {}),
            }
            for n in sorted(notes, key=lambda n: n.code.value)
        ],
    }
    if currencies is not None:
        from .currencies import manifest_section

        payload["currencies"] = manifest_section(currencies)
    if features is not None:
        from .physical import manifest_section as features_section

        payload["features"] = features_section(features.notes)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=False) + "\n", encoding="utf-8")
    return out_path
