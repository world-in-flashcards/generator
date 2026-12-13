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
"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import wif_deck
from wif_deck.package import DEFAULT_DECK_NAME, FIXED_TIMESTAMP, Deck, Note, deck_id_for
from wif_deck.region import MODEL_ID, REGION

from .notes import NoteData, compose_named_cards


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
<li>geoBoundaries (gbOpen) - each country's file under its own licence (CC BY, CC BY-SA, ODbL or public domain),
named on its cards - https://www.geoboundaries.org/</li>
<li>Overture Maps Foundation, divisions and base (OpenStreetMap contributors, Esri Community Maps) - ODbL 1.0 -
https://overturemaps.org/</li>
<li>OCHA Common Operational Datasets, administrative boundaries (COD-AB), via HDX - CC BY-IGO -
https://data.humdata.org/</li>
<li>World Bank Official Boundaries - CC BY 4.0 - https://datacatalog.worldbank.org/</li>
<li>Marine Regions, Maritime Boundaries (EEZ) v12 - CC BY 4.0 - https://www.marineregions.org/</li>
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
                "drawings), and the maps of Austria's and Greenland's subdivisions are CC BY-SA.</p>")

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
) -> Path:
    """Write one .apkg through the deck writer (`wif_deck`). ``media_paths`` is the explicit list of files referenced
    by the notes being written - never the whole cache directory, so a stale render cannot stow away in the
    deliverable.

    ``description`` is text a source's terms ask for on every copy (FOTW's copyright text, where a FOTW picture is
    in the deck; ruled 2026-10-19). It goes, with the list of data sources, on the top-level deck
    (:func:`top_description`), which is packaged beside the notes' deck; the notes' deck itself carries none. It
    changes no id: a deck's id comes from its name alone."""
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
    return wif_deck.write_package(package_notes, out_path, decks=decks, media_paths=media_paths, timestamp=timestamp)


def write_manifest(
    notes: list[NoteData],
    out_path: Path,
    deck_name: str,
    render_fingerprint: str,
    copyright: dict[str, str] | None = None,
    identity: dict[str, tuple[str, list[str]]] | None = None,
    data: dict[str, str] | None = None,
    media: dict[str, str] | None = None,
) -> Path:
    """Audit trail: the deck's contents without opening Anki, and the only record tying
    a flattened media basename back to its region code.

    ``copyright`` - source name -> the copyright text its terms ask a copy to carry - is
    written only when given, so a deck without such a source keeps its manifest bytes.

    ``identity`` - code -> (entity key, former codes oldest first), from ``assets/notes/entities.tsv`` and
    ``code_history.tsv`` (`src.keys`) - adds each note's ``key``, and ``former_codes`` where it has any.

    ``data`` - the tables the deck was built from (`src.datalock`: the pinned commit, and the checkout's state) - is
    written only when given, as is ``media``, the pictures' commit (`src.datalock`, ``media.lock``)."""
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
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=False) + "\n", encoding="utf-8")
    return out_path
