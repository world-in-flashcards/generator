"""Command line entry point.

    uv run geo-deck --config config.toml
    uv run geo-deck FIN NOR SWE --out out/nordics.apkg --deck "Geography::Nordics"
    uv run geo-deck FIN --level 1            # every first-level subdivision of Finland
    uv run geo-deck --config config.toml --validate-only

Validation of the whole input list happens before a single pixel is rendered, and every
bad entry is reported at once.
"""

from __future__ import annotations

import argparse
import collections
import dataclasses
import functools
import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from . import datasets

# The default number of render processes. Each keeps its own boundary datasets (1.9-3.4 GB
# measured on the heaviest countries), but on a 6-core, 128 GB machine that is not what
# binds: cores are. --jobs overrides it.
MAX_WORKERS = 8


def _drawn_areas(store, notes, records) -> dict[str, float]:
    """code -> km2 of each packaged note's region as its map draws it (`BoundaryStore.drawn_geometry`), measured in
    the equal-area projection `land_area_km2` uses, all at once."""
    import geopandas as gpd

    from .boundaries import EQUAL_AREA

    codes = [n.code for n in notes if n.code.value in records]
    shapes = [store.drawn_geometry(c, records[c.value].geometry) for c in codes]
    measured = gpd.GeoSeries(shapes, crs="EPSG:4326").to_crs(EQUAL_AREA).area / 1e6
    return {c.value: float(a) for c, a in zip(codes, measured)}


def _today() -> str:
    """Today, absolute. An attribution reading "last week" is not information."""
    from datetime import date

    return date.today().isoformat()

from . import codes as codes_mod
from . import datastamp
from . import assets as assets_mod
from . import attribution
from . import citations
from . import inputs
from . import iso3166_2
from . import notedata
from . import noimage
from . import readtrace
from . import safewrite
from . import startup
from . import textmask
from . import unitcodes
from . import disputed as disputed_mod
from . import features as features_mod
from .boundaries import ANTARCTIC_SECTORS, EEZ_ATTRIBUTION, BoundaryStore, RegionRecord
from .codes import CodeProblem, Level, RegionCode
from .config import RunConfig
from .deck import write_manifest, write_package
from .media import MediaCache, geometry_bytes, geometry_key, overlay_basename, svg_twin
from .notes import FULL_SUFFIX, NoteData, admin_label, build_note, resolve_name
from . import unittypes as unittypes_mod
from .text import fold_tight
from .worldreads import READS_KEY
from .workers import (CANVASES_KEY, RenderJob, claim_frame, tinted_waters as _tinted_waters, plan_batches, render_batch,
                      render_one)


def country_labeller(store: BoundaryStore, entered) -> "callable":
    """``ISO3 -> the name that country's own card carries``, memoised.

    This is the whole of the fix for ``admin``. It has to run here rather than in
    :mod:`src.boundaries` because it needs both halves: the country's level-0 record *and*
    the master file's override of its ``placeEng``. Resolving it any earlier would give a
    country's subdivisions a different name from the country itself the moment somebody
    corrected one - which is exactly the drift the master file exists to prevent.
    """
    cache: dict[str, str] = {}

    def label(iso3: str) -> str:
        if not iso3:
            return ""
        if iso3 not in cache:
            try:
                record = store.record(codes_mod.parse_one(iso3))
                name = resolve_name(record, entered.for_code(iso3))
            except (LookupError, ValueError):
                # No card for this parent. Kashmir is the real case: Natural Earth gives
                # the Siachen Glacier a SOVEREIGNT no country code answers to. The caller
                # falls back to the dataset's own string, which is better than blank.
                name = ""
            cache[iso3] = admin_label(name)
        return cache[iso3]

    return label


def region_labeller(store: BoundaryStore, entered) -> "callable":
    """``card -> the name of the first-level card its region tag names`` (`secondlevel.region_of`), memoised: that
    card's `placeEng` as the master file has it, else its record's, the qualifier off as `admin`'s; "" for a card
    with no region tag (ruled 2026-12-08 by Jens Nordmark (@nordmarj))."""
    from . import secondlevel

    cache: dict[str, str] = {}

    def label(code: RegionCode) -> str:
        value = secondlevel.region_of(code)
        if not value:
            return ""
        if value not in cache:
            record = store.record(RegionCode(value=value, level=Level.ADM1, country=code.country))
            cache[value] = admin_label(resolve_name(record, entered.for_code(value)))
        return cache[value]

    return label


def sovereign_finder(store: BoundaryStore) -> "callable":
    """``ISO3 -> its sovereign's ISO3``, empty for a state or a country with no card, memoised: a
    dependency's subdivisions carry the sovereign's tag as the dependency does."""
    cache: dict[str, str] = {}

    def sovereign(iso3: str) -> str:
        if iso3 not in cache:
            try:
                cache[iso3] = store.record(codes_mod.parse_one(iso3)).sovereign_code
            except (LookupError, ValueError):
                cache[iso3] = ""
        return cache[iso3]

    return sovereign


def plan_qualifiers(store, parsed, entered, cfg, label_country) -> dict[str, str]:
    """Which answers need a qualifier, decided across the whole run at once.

    A pre-pass rather than something the note loop can do, because a collision is a fact
    about the *set*: nothing about Kagoshima on its own says another card answers to the
    same word. Records are already cached by the store, so resolving them twice costs
    nothing.

    Collisions a qualifier cannot separate are printed rather than swallowed. Two cards
    with the same answer is the failure this exists to prevent, and one it cannot fix is
    worth a person seeing.
    """
    from . import qualify

    types = notedata.load_types(cfg.types_file)
    if not types:
        return {}

    from . import secondlevel

    units = []
    region = region_labeller(store, entered)
    # A defunct unit is built but never packaged, so it must not qualify a card that is.
    gone = getattr(store, "defunct", None) or {}
    for code in parsed:
        if code.value in gone:
            continue
        try:
            record = store.record(code)
        except LookupError:
            continue          # already reported by validation
        row = entered.for_code(code.value) or {}
        units.append(qualify.Unit(
            code=code.value,
            country=code.country,
            name=resolve_name(record, row),
            # What the card says the unit is: the adjudicated cell, not the dataset's word,
            # so a qualifier cannot contradict the `category` printed beside it.
            category=unittypes_mod.english(record.category, types,
                                           typed=row.get("category", "")),
            dataset_category=record.category.lower(),
            capital=row.get("capitalEng", ""),
            is_country=code.is_country,
            parent=region(code) if secondlevel.is_unit(code.value) else "",
        ))

    names = {unit.country: label_country(unit.country) for unit in units}
    result = qualify.plan(units, types, names)
    if result.qualifiers:
        print(f"{len(result.qualifiers)} answer(s) qualified to keep them distinct.")
    if result.unresolved:
        print(f"{len(result.unresolved)} collision(s) a qualifier cannot separate:",
              file=sys.stderr)
        for codes in result.unresolved[:10]:
            print(f"  - {', '.join(codes)}", file=sys.stderr)
    if result.no_qualifier_row:
        # Loud, because each one is a qualifier noun nobody has chosen: the answer keeps the word
        # the dataset's own category gave it until `types.tsv` has a row for the adjudicated one.
        total = sum(len(codes) for codes in result.no_qualifier_row.values())
        print(f"{total} answer(s) in {len(result.no_qualifier_row)} categories took the dataset's "
              f"qualifier: types.tsv has no row for the adjudicated word. Add one per line to give "
              f"the card its own:", file=sys.stderr)
        for word, codes in sorted(result.no_qualifier_row.items(),
                                  key=lambda kv: (-len(kv[1]), kv[0])):
            print(f"  {word!r}: {len(codes)} - {' '.join(sorted(codes)[:6])}", file=sys.stderr)
    return result.qualifiers


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="geo-deck", description="Render region maps into an Anki .apkg.")
    p.add_argument("codes", nargs="*", help="region codes: ISO 3166-1 (FIN, FI), ISO 3166-2 (FI-18), or a GADM GID_1 where ISO has none (AIA.1_1)")
    p.add_argument("--config", type=datasets.resolve, help="TOML run config")
    p.add_argument("--codes-file", type=datasets.resolve, help="file with one code per line")
    p.add_argument(
        "--level",
        type=int,
        choices=[0, 1, 2],
        help="0 country, 1 first-level subdivisions, 2 second-level (GADM only, opt-in)",
    )
    p.add_argument("--out", type=datasets.resolve, help="output .apkg path")
    p.add_argument("--deck", help="deck name")
    p.add_argument("--validate-only", action="store_true", help="check codes and exit")
    p.add_argument(
        "--coverage",
        action="store_true",
        help="report how much of the note-data master file is filled in, and exit",
    )
    p.add_argument(
        "--crosswalk",
        action="store_true",
        help="match GADM's level-1 units to ISO 3166-2 by geometry, write the report, and exit",
    )
    p.add_argument(
        "--capitals",
        action="store_true",
        help="compare every source's answer for each region's capital, write the report, and exit",
    )
    p.add_argument(
        "--wikidata",
        action="store_true",
        help="pull what Wikidata has for every region reachable by code, write the report, and exit; "
             "given codes (an ISO3 means the country and its subdivisions), pull only those and "
             "merge them into the existing report",
    )
    p.add_argument(
        "--crosscheck",
        action="store_true",
        help="check the derived `admin` and `placeOri` against Wikidata, write the report, and exit",
    )
    p.add_argument(
        "--questions",
        action="store_true",
        help="gather every open question the reports raise into assets/notes/questions.tsv, "
             "where a ruling sticks; reports what it would write unless --apply",
    )
    p.add_argument(
        "--name-types",
        action="store_true",
        help="list the units whose English name conventionally carries its type, for a "
             "person to rule on; writes a report and nothing else",
    )
    p.add_argument(
        "--infobox",
        action="store_true",
        help="compare staged flags and emblems against English Wikipedia's infobox - for the "
             "given countries only, merged into the saved report, if any are named; with "
             "--apply, remove from data/commons/ the files a question ruled `reject`",
    )
    p.add_argument(
        "--infobox-offers",
        action="store_true",
        help="list every region whose card has no flag or emblem while its stored English "
             "Wikipedia article names one; offline, writes reports/infobox_offers.tsv",
    )
    p.add_argument(
        "--fetch-infobox",
        action="store_true",
        help="stage the files from that list into data/commons/, through the same currency, "
             "licence and ruling checks a Wikidata file passes; dry run unless --apply. Any "
             "codes given narrow it, by country (VNM) or by region (VN-01)",
    )
    p.add_argument(
        "--commons-categories",
        action="store_true",
        help="walk each undecided region's own Commons category (P373, else its sitelink) for a "
             "flag or emblem nothing links to; resumable, stores candidates in "
             "data/commons_store/, stages nothing, writes reports/commons_category_offers.tsv",
    )
    p.add_argument(
        "--reject",
        action="store_true",
        help="carry out `reject` rulings on staged flags and emblems: remove the file, drop its "
             "attribution row, record it in assets/notes/rejected.tsv and stamp the question. "
             "With no arguments, every `reject` verdict; with `<code> <field>`, that one cell, "
             "writing the ruling into questions.tsv first. Dry run unless --apply",
    )
    p.add_argument(
        "--unreject",
        action="store_true",
        help="reverse a discard: `<code> <field>` drops its assets/notes/rejected.tsv row, the "
             "no_image.tsv ruling --reject wrote (never one a person typed), and reopens the "
             "question. Does not re-download; dry run unless --apply",
    )
    p.add_argument("--filename", help="with --unreject: the rejected file whose row to drop, as "
                                      "rejected.tsv names it; required where the cell has rows "
                                      "for several files")
    p.add_argument("--reason", help="with --reject/--unreject: why, in a person's own words - it "
                                    "goes into rejected.tsv instead of a constant")
    p.add_argument("--evidence", help="with --reject: what the ruling rests on - who ruled it and "
                                      "against what. It goes into both tables that outlive the "
                                      "file; the default names the staging folder and the question")
    p.add_argument("--source", help="with --reject --no-image: the URL the ruling rests on, which "
                                    "noimage.load requires")
    p.add_argument("--no-image", action="store_true",
                   help="with --reject: also rule in assets/notes/no_image.tsv that the region has "
                        "none of that role - written only where no layer still fills it")
    p.add_argument("--checked", action="store_true",
                   help="with --reject: also remove the checked layer's file (assets/media/) with "
                        "`git rm`, and its attribution row - only where the questions.tsv row is "
                        "`reject` and its note cites the ruling 2026-09-26, script-only "
                        "distinction, and only where that row names the picture")
    p.add_argument(
        "--fetch-commons",
        action="store_true",
        help="fetch the flags and emblems Wikidata names for the given countries into "
             "data/commons/, a staging folder - never into assets/media/; a card's own code "
             "(a first-level or second-level unit) names that card alone. Dry run unless --apply",
    )
    p.add_argument(
        "--item-statements",
        action="store_true",
        help="with --fetch-commons: read the flag and emblem statements from each region's own "
             "Wikidata item through api.php (wbgetentities), not from the query service; with "
             "--commons-categories: read each item's Commons category the same way",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="with --fetch-commons: ask and decide as a run would, print every decision, and "
             "download, remove and write nothing - the default without --apply, and a dry run "
             "even with it",
    )
    p.add_argument(
        "--outdated",
        action="store_true",
        help="list imported flags and emblems whose picture differs from a file Wikidata "
             "and the infobox agree on; writes reports/outdated.json",
    )
    p.add_argument(
        "--replace-outdated",
        action="store_true",
        help="carry out `replace` rulings from questions.tsv in assets/media/; dry run "
             "unless --apply",
    )
    p.add_argument(
        "--check-attribution",
        action="store_true",
        help="compare every sourced flag and emblem with the files its source could be; "
             "with --apply, correct sources.tsv where the picture settles it",
    )
    p.add_argument(
        "--cite-sources",
        action="store_true",
        help="add the Wikidata item and raw value to every `#why` a fill wrote without one, "
             "only where today's data reproduces the cell; dry run unless --apply",
    )
    p.add_argument(
        "--fill-native",
        action="store_true",
        help="write `placeOri` from Wikidata's P1705 where the place, the label, the script "
             "and a single value all check out; reports what it would write unless --apply",
    )
    p.add_argument(
        "--fill-language",
        action="store_true",
        help="write `language` from Wikidata's P37 where that asks the same question as "
             "this field; reports what it would write unless --apply",
    )
    p.add_argument(
        "--fill-capitals",
        action="store_true",
        help="write capitalEng where Natural Earth and Wikidata agree, and the `-` sentinel "
             "where a region has no capital; reports what it would write unless --apply",
    )
    p.add_argument(
        "--fill-capital-native",
        action="store_true",
        help="write capitalOri where Overture's capital division and Wikidata's P36 give the same "
             "native name for our capitalEng; writes reports/capital_native.json, dry run unless --apply",
    )
    p.add_argument(
        "--fill-capital-coord",
        action="store_true",
        help="write capitalCoord from the decided points of assets/notes/capital_points.tsv (R1), "
             "`-` where capitalEng is `-`; empty cells only, dry run unless --apply",
    )
    p.add_argument(
        "--fill-ipa-derived",
        action="store_true",
        help="write placeIPA/capitalIPA derived by rule (src/g2p.py: Spanish, Macedonian, Azerbaijani, "
             "Tanzanian Swahili) where no source pronounces the name; empty cells or an empty half only, "
             "dry run unless --apply",
    )
    p.add_argument(
        "--fill-ipa-vocalised",
        action="store_true",
        help="write Arabic-script placeIPA/capitalIPA derived from a sourced vowelled form - the PCGN "
             "factfile's BGN/PCGN romanisation or a fully vowel-marked Arabic Wikipedia subject "
             "(src/vocalised.py); empty cells or an empty half only, dry run unless --apply",
    )
    p.add_argument(
        "--fill-ipa-joined",
        action="store_true",
        help="write placeIPA/capitalIPA joined word by word, WikiPron as the index and every word confirmed "
             "by its stored English Wiktionary entry (src/wikipron.py); empty cells or an empty half only, "
             "dry run unless --apply",
    )
    p.add_argument(
        "--capital-dots",
        action="store_true",
        help="for the given codes, place each capitalCoord on its card's rendered map (no map is "
             "rendered): record missing canvases into build/media/canvases.json and write "
             "reports/capital_dots.tsv; no deck",
    )
    p.add_argument(
        "--fill-english",
        action="store_true",
        help="write placeEng where Wikidata's English label and Overture's English name agree on a name "
             "that is not ours; writes reports/english.json, dry run unless --apply",
    )
    p.add_argument(
        "--fill-status",
        action="store_true",
        help="choose a political status for every region from Wikidata and what we know; "
             "reports what it would write unless --apply is given",
    )
    p.add_argument(
        "--rederive",
        action="store_true",
        help="with --fill-status: recompose every level-1 status from its category and admin, "
             "overwriting a cell that differs - the step after a category is edited; level 0 untouched",
    )
    p.add_argument(
        "--prepare-assets",
        action="store_true",
        help="render every flag and emblem (optionally only for the named countries) into the cache "
             "without maps, and report failures and blank-looking results; honours [paths] assets_fallback",
    )
    p.add_argument(
        "--image-coverage",
        action="store_true",
        help="flag and emblem fill per level, counting roles ruled in assets/notes/no_image.tsv as decided, "
             "and every ruling that contradicts a file",
    )
    p.add_argument(
        "--seed-no-image",
        action="store_true",
        help="rows for assets/notes/no_image.tsv from the iso3166-flags notes as read in "
             "noimage.ISO3166_FLAGS_READINGS; reports what it would write unless --apply is given",
    )
    p.add_argument(
        "--detect-text",
        action="store_true",
        help="with --prepare-assets: find lettering on the flags and emblems a build draws, from every layer, "
             "and add it to "
             "assets/notes/masks.tsv, to be painted out (needs `uv run --with rapidocr-onnxruntime`)",
    )
    p.add_argument(
        "--reread-text",
        action="store_true",
        help="with --prepare-assets: read the unpainted boxes already in assets/notes/masks.tsv again with "
             "the recogniser for each country's script (Thai, Arabic, Cyrillic, Devanagari, Greek, Korean); "
             "models go to data/ocr_models/ (needs `uv run --with rapidocr-onnxruntime`)",
    )
    p.add_argument(
        "--check-masks",
        action="store_true",
        help="render every flag and emblem as its card's question shows it and report where the card's own "
             "name is still legible (reports/mask_check.json; exits 1 while any is, or while a current "
             "masking verdict in mask_review.tsv is name-legible or damaged; "
             "needs `uv run --with rapidocr-onnxruntime`)",
    )
    p.add_argument(
        "--unmasked",
        action="store_true",
        help="with --check-masks: read every picture without its masks, into reports/mask_check_unmasked.json "
             "(where the name lies on the picture as published - what `python -m src.maskpropose --recreate` "
             "rebuilds a damaged picture's masks from); never fails",
    )
    p.add_argument(
        "--require-review",
        action="store_true",
        help="with --check-masks: also fail while any drawn picture has no current masking verdict in "
             "assets/notes/mask_review.tsv (the gate to turn on once the reading has finished)",
    )
    p.add_argument(
        "--apply-reading",
        nargs="+",
        metavar="RULINGS",
        help="check a reading's rulings files against the stored mirror and write them into the "
             "master file, imported.tsv, questions.tsv and status.toml, a picture ruling into "
             "choices.tsv or no_image.tsv, and a research or stale flag into research.tsv (see "
             "src/reading.py); stages nothing; the whole run is refused on any problem; dry run "
             "unless --apply",
    )
    p.add_argument(
        "--research",
        action="store_true",
        help="list the open research and stale flags in assets/notes/research.tsv per country",
    )
    p.add_argument(
        "--no-corrections",
        action="store_true",
        help="with --apply-reading: turn every ruling that contradicts a filled cell into a "
             "question instead of writing it",
    )
    p.add_argument("--apply", action="store_true", help="with a --fill-* flag, --fetch-infobox, "
                                                        "--fetch-commons or another mode that is a "
                                                        "dry run by default, actually write")
    p.add_argument("--no-download", action="store_true", help="fail instead of fetching boundary data")
    p.add_argument("--force-render", action="store_true", help="ignore the render cache")
    p.add_argument("--maps-only", action="store_true",
                   help="render the maps the cache holds stale for the given codes, then stop: "
                        "no flags or emblems, no deck")
    p.add_argument("--record-reads", action="store_true",
                   help="with the maps rendered as --maps-only does, draw every cached map without a record of what it "
                        "reads of the other countries into a scratch folder and keep that record, so that a country's "
                        "outline that moves redraws only the maps that read it (src/worldreads.py)")
    p.add_argument("--map-format", choices=("svg", "png"), default=None,
                   help="the maps' format in the deck (`[output] map_format`, svg by default): svg shares a "
                        "country's subdivision maps (src/sharedmaps.py); png draws each map whole, as before")
    p.add_argument("--svg", action="store_true",
                   help="also write each map as <code>-m.svg beside its PNG, from the same figure "
                        "(`[output] svg_maps`; in no deck)")
    p.add_argument(
        "--jobs",
        type=int,
        default=None,
        help="render this many regions at once (default: all cores, capped; 1 = serial)",
    )
    p.add_argument("--eez", type=datasets.resolve, help="Marine Regions EEZ dataset (zip, directory or file)")
    p.add_argument("--eez-mode", choices=["auto", "always", "never"], help="when to draw waters")
    p.add_argument(
        "--no-eez-borders", action="store_true", help="do not draw maritime boundaries as context"
    )
    return p


def _tolerate_unprintable_names() -> None:
    """Never let a place name kill a run.

    The Windows console is cp1252 here, and a great many region names are not: a command
    printing one - the crosswalk, reporting `Nišavski` - would die with UnicodeEncodeError
    *after* twenty seconds of work, having already computed the answer.

    Unprintable characters become "?" rather than changing the stream's encoding, because
    writing UTF-8 bytes at a cp1252 console produces mojibake, which is worse than a
    question mark: it looks like a data problem. The authoritative copy is the JSON report,
    which is written as UTF-8 regardless: verify non-ASCII by reading the file, never by
    reading the terminal.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):      # not a reconfigurable stream
            pass


def main(argv: list[str] | None = None) -> int:
    try:
        return _run(argv)
    except inputs.ReportMissing as exc:
        return inputs.refused(exc)


def _run(argv: list[str] | None) -> int:
    _tolerate_unprintable_names()
    args = build_parser().parse_args(argv)
    cfg = RunConfig.load(args.config)

    if args.deck:
        cfg.deck_name = args.deck
    if args.out:
        cfg.apkg_path = args.out
        cfg.manifest_path = args.out.with_name("manifest.json")
    if args.codes_file:
        cfg.codes_file = args.codes_file
    if args.level is not None:
        cfg.level = args.level
    if args.no_download:
        cfg.allow_download = False
    if args.svg:
        cfg.svg_maps = True
    if args.map_format is not None:
        cfg.map_format = args.map_format
    if args.codes:
        cfg.codes = args.codes
    if args.eez:
        cfg.eez_path = args.eez
    if args.eez_mode:
        cfg.eez_mode = args.eez_mode
    if args.no_eez_borders:
        cfg.eez_borders = False

    if args.coverage:
        return _report_coverage(cfg)

    if args.crosswalk:
        return _report_crosswalk(cfg)

    if args.capitals:
        return _report_capitals(cfg)

    if args.wikidata:
        return _report_wikidata(cfg, [c.upper() for c in args.codes])

    if args.crosscheck:
        return _report_crosscheck(cfg)

    if args.questions:
        return _report_questions(cfg, apply=args.apply)

    if args.name_types:
        return _report_name_types(cfg)

    if args.infobox:
        return _report_infobox(cfg, apply=args.apply, only=[c.upper() for c in args.codes])

    if args.reject or args.unreject:
        # The positionals are a code and a note field here, not a code list, so they are passed
        # through as typed: `emblem1` must not be upper-cased into a code.
        return _reject(cfg, args.codes, reason=args.reason, evidence=args.evidence,
                       source=args.source, no_image=args.no_image, apply=args.apply,
                       undo=args.unreject, checked=args.checked, filename=args.filename)

    if args.image_coverage:
        return _image_coverage(cfg)

    if args.seed_no_image:
        return _seed_no_image(cfg, apply=args.apply)

    if args.prepare_assets:
        return _prepare_assets(cfg, [c.upper() for c in args.codes], detect=args.detect_text,
                               reread=args.reread_text)

    if args.check_masks:
        return _check_masks(cfg, [c.upper() for c in args.codes], args.jobs, args.unmasked,
                            require_review=args.require_review)

    if args.infobox_offers:
        return _infobox_offers(cfg, [c.upper() for c in args.codes])

    if args.fetch_infobox:
        return _fetch_infobox(cfg, [c.upper() for c in args.codes], datasets.path("commons"),
                              apply=args.apply)

    if args.fetch_commons:
        # A dry run unless --apply, as every other fetch and fill: a run stages, removes and
        # rewrites the staging folder's attribution rows, and a picture held out of the layers
        # with no table row comes back with it. `--dry-run` keeps its meaning, and wins.
        return _fetch_commons(cfg, [c.upper() for c in args.codes], datasets.path("commons"),
                              item_statements=args.item_statements,
                              dry_run=args.dry_run or not args.apply)

    if args.commons_categories:
        return _commons_categories(cfg, [c.upper() for c in args.codes],
                                   item_statements=args.item_statements)

    if args.fill_language:
        return _fill_language(cfg, apply=args.apply)
    if args.fill_native:
        return _fill_native(cfg, apply=args.apply)
    if args.cite_sources:
        return _cite_sources(cfg, apply=args.apply)
    if args.check_attribution:
        return _check_attribution(cfg, apply=args.apply)
    if args.outdated:
        return _report_outdated(cfg)
    if args.replace_outdated:
        return _replace_outdated(cfg, apply=args.apply)

    if args.apply_reading:
        return _apply_reading(cfg, [Path(p) for p in args.apply_reading], apply=args.apply,
                              corrections=not args.no_corrections)
    if args.research:
        return _research_queue(cfg)
    if args.fill_capitals:
        return _fill_capitals(cfg, apply=args.apply)
    if args.fill_capital_native:
        return _fill_capital_native(cfg, apply=args.apply)
    if args.fill_english:
        return _fill_english(cfg, apply=args.apply)
    if args.fill_capital_coord:
        return _fill_capital_coord(cfg, apply=args.apply)
    if args.fill_ipa_derived:
        return _fill_ipa_derived(cfg, apply=args.apply)
    if args.fill_ipa_joined:
        return _fill_ipa_joined(cfg, apply=args.apply)
    if args.fill_ipa_vocalised:
        from . import vocalised

        return vocalised.fill(Path(cfg.notes_file), apply=args.apply, status_file=Path(cfg.status_file))

    if args.fill_status:
        if args.rederive:
            return _rederive_status(cfg, apply=args.apply)
        return _fill_status(cfg, apply=args.apply)

    raw_codes = list(cfg.codes)
    if cfg.codes_file:
        raw_codes += codes_mod.read_code_file(cfg.codes_file)
    if not raw_codes:
        print("no codes given: pass them as arguments, --codes-file, or [input].codes", file=sys.stderr)
        return 2

    # The command's own build traces what it reads (`src/readtrace.py`), so the fetch lists can be held to it. A call
    # with arguments of its own, a test's, is not traced: the trace cannot be switched off again in its process.
    reads = readtrace.start(Path(cfg.reports_dir) / "reads") if argv is None else None
    if argv is None:
        from . import fetch

        fetch.warn_maps()

    store = BoundaryStore.from_config(cfg)
    # One line, in the run's own log, so a store that lost its policy file is visible
    # without anyone remembering to check a particular country. Counted from the policy,
    # not the datasets, so it costs nothing and prints before any file is read.
    print(f"subdivisions: {store.subdivision_policy()}")

    # --- validate everything before rendering anything ---------------------
    try:
        alpha2 = store.alpha2_to_alpha3()
    except Exception as exc:  # noqa: BLE001 - surfaced verbatim, it is fatal
        print(f"could not load country boundaries: {exc}", file=sys.stderr)
        return 1

    parsed, problems = codes_mod.parse_many(raw_codes, alpha2)

    expected_level = Level(cfg.level) if cfg.level is not None else None
    if expected_level is Level.ADM2:
        parsed, expansion_problems = _expand_to_adm2(store, parsed)
        problems += expansion_problems
    elif expected_level is Level.ADM1:
        parsed, expansion_problems = _expand_to_adm1(store, parsed, cfg)
        problems += expansion_problems
    elif expected_level is Level.COUNTRY:
        problems += codes_mod.check_levels(parsed, Level.COUNTRY)
        parsed = [c for c in parsed if c.is_country]

    # The outlines every code is read from and each country's plan, made one country to a process (src/startup.py): the
    # validation below, the map keys and the notes find the outlines in the store. A list already known to be bad is
    # refused below, and one only to be validated draws nothing: neither needs a plan.
    from . import prepared

    made = startup.warm(store, cfg, parsed, _worker_count(args.jobs, len(parsed)),
                        planned=not (problems or args.validate_only) and prepared.applies(cfg))
    problems += store.validate(parsed)

    # Every card's GUID is read from the entity table, never derived: a code with no row is refused here,
    # with every other bad entry, rather than when its note is built after the render.
    from . import keys as keys_mod

    entity_guids = keys_mod.entity_guids()
    problems += [CodeProblem(raw=c.value, reason="no row in assets/notes/entities.tsv (mint it with "
                             "`uv run python -m src.keys --mint --apply`, or move a changed code with `--recode`)")
                 for c in parsed if c.value not in entity_guids]

    # Fail up front on an unreadable EEZ dataset rather than half way through rendering.
    if cfg.eez_path and cfg.eez_mode != "never":
        try:
            store.eez()
        except (LookupError, FileNotFoundError, OSError) as exc:
            problems.append(CodeProblem(raw=str(cfg.eez_path), reason=str(exc)))

    # The master file of hand-entered text, read with the codes so a typo in it is
    # reported in the same list rather than after an hour of rendering. Absent is fine:
    # the deck is then entirely derived, which is where the project starts.
    try:
        entered = notedata.load(cfg.notes_file, alpha2)
    except notedata.NoteDataError as exc:
        entered = notedata.EMPTY
        problems += exc.problems

    label_country = country_labeller(store, entered)
    label_region = region_labeller(store, entered)
    sovereign_of = sovereign_finder(store)

    if problems:
        print(f"{len(problems)} problem(s) with the input list:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 2

    print(f"{len(parsed)} region(s) validated.")
    if args.validate_only:
        return 0

    qualifier_of = plan_qualifiers(store, parsed, entered, cfg, label_country)

    # What English calls each unit type, per country and where needed per code. The raw
    # category stays the lookup key - `types.tsv` and `qualify` are both keyed on it - so this
    # only changes what a card says and the type tag beside it.
    types = notedata.load_types(cfg.types_file)

    # The feature tags held by code (`src/features.py`, ruled 2026-11-09).
    features_of = features_mod.by_code(disputed_mod.table_path(cfg, disputed_mod.AREAS_FILE))

    # --- render ------------------------------------------------------------
    cache = MediaCache(cfg.build_dir, cfg.fingerprint())
    # A defunct unit (assets/notes/defunct.tsv, ruled 2026-10-03) is rendered and prepared like
    # any card but into folders of its own - build/defunct/ and, for its sourced pictures,
    # assets/defunct/media/ - so a later unit given the same code cannot collide with it.
    from . import defunct

    gone = defunct.codes(cfg.notes_file)
    # The other places of each shared calling code, from the whole table, so a few-code build agrees (2026-12-06).
    calling_shared = unitcodes.calling_code_sharers(entered.rows, leave_out=gone)
    defunct_cache = MediaCache(defunct.build_dir(cfg.build_dir), cfg.fingerprint())

    def cache_of(code: RegionCode) -> MediaCache:
        return defunct_cache if code.value in gone else cache

    defunct_media = defunct.media_dir(cfg.notes_file)
    defunct_layer = [defunct_media] if gone and defunct_media and defunct_media.exists() else []

    def layers_of(code: RegionCode) -> list:
        return [*defunct_layer, *cfg.asset_layers] if code.value in gone else list(cfg.asset_layers)

    # One attribution table per asset folder: a staged Commons file's row lives beside it, and
    # looking it up in assets/media/sources.tsv would refuse it.
    attribution = {Path(d): assets_mod.load_attribution(d) for d in [*cfg.asset_layers, *defunct_layer]}
    masks = textmask.load(textmask.table_path(cfg.notes_file))
    assets_prepared = assets_reused = 0
    asset_problems: list[str] = []
    notes: list[NoteData] = []
    media_paths: list[Path] = []
    # The codes whose notes carry a FOTW picture: FOTW's terms put its copyright text on the deck.
    fotw_codes: set[str] = set()
    rendered = reused = 0

    # Claim every basename first, so a collision fails before any work is done, and
    # collect the jobs that actually need rendering.
    basenames = {code.value: cache_of(code).claim(code, role="map", fmt=cfg.map_format) for code in parsed}
    svg_deck = cfg.map_format == "svg"
    # What each map draws as its own - the region, and for a subdivision its country - is part of
    # its cache key (media.geometry_key), so a boundary change re-renders it.
    records: dict[str, RegionRecord] = {code.value: store.record(code) for code in parsed}
    country_shapes: dict[str, bytes] = {}

    def shapes_of(code: RegionCode) -> str:
        own = records[code.value].geometry
        if code.value in ANTARCTIC_SECTORS:
            # Framed on Antarctica as its card draws it (`workers.claim_frame`), so that is drawn too.
            return geometry_key(own, claim_frame(store))
        if code.is_country:
            return geometry_key(own)
        if code.country not in country_shapes:
            try:
                shape = store.record(codes_mod.parse_one(code.country, alpha2)).geometry
            except (LookupError, CodeProblem):
                shape = None
            country_shapes[code.country] = geometry_bytes(shape)
        return geometry_key(own, country_shapes[code.country])

    geometry_keys = {code.value: shapes_of(code) for code in parsed}
    # What the *rest* of the map draws - the world layer, the waters, the lakes, and for a
    # subdivision its own country's first level. A map's own geometry can sit still while all
    # of that moves, so it is a second key beside `geometry`, computed once here from
    # what is on disk and never from the code list. See src/datastamp.py.
    stamp = datastamp.dataset_stamp(store, cfg)
    # Maps are drawn by the prepared-store engine (`src/engine.py`), on the maritime zones: a map's data key is the
    # engine's version and its entries' store digests (`prepared.map_key`) - a defunct card's own entries, a
    # wrapped panel's entry - planned here from the same stamp. A run without the zones has no engine key, and
    # renders nothing (`workers.NO_ZONES`, below).
    stamp._framing.update(made.framing)
    store_plan = None
    if prepared.applies(cfg):
        store_plan = prepared.plan(store, cfg, sorted({c.country for c in parsed}), stamp, parts=made.plans)
    full_keys = {code.value: (prepared.map_key(store_plan, code) if store_plan is not None else stamp.key(code))
                 for code in parsed}
    # A frame's base and a question map are keyed on their cards' keys less what only a card's own overlay draws
    # (`prepared.OVERLAY_ONLY_PARTS`): listing a card for an overlay rule moves no base. The same key wherever a
    # card is listed for none.
    base_full_keys = {code.value: (prepared.map_key(store_plan, code, base=True) if store_plan is not None
                                   else full_keys[code.value]) for code in parsed}

    def build_store(codes) -> None:
        """The store's stale entries for these cards' countries, built before anything renders them."""
        if store_plan is not None:
            prepared.build_stale(store_plan, cfg, args.jobs, countries={c.country for c in codes})

    # A map drawn from data of which only other countries' outlines moved keeps the key it was drawn under while none of
    # what it read of them moved (`src/worldreads.py`), so an outline redraws the maps that draw it and no other.
    reads = None
    if store_plan is not None:
        from . import worldreads, zoneborders, zonecoast

        def narrow_ready(codes) -> None:
            countries = {c.country for c in codes}
            build_store(codes)
            listed = {name for c in codes for name, _ in store_plan.card_parts[c.value]}
            if svg_deck:
                listed |= ({"zone_borders"} if zoneborders.questions(cfg) else set()) | (
                    {"zone_coast"} if zonecoast.questions(cfg) else set())
            prepared.build_derived(cfg, listed)
            prepared.fill_contents(store_plan, args.jobs, countries=countries)

        book = worldreads.Book(cache.dir, lambda: worldreads.Now(
            store_plan.root, store, [c.value for c in parsed if c.is_country and c.value not in gone]))
        reads = worldreads.Keys(book, lambda code, base=False: (base_full_keys if base else full_keys)[code.value],
                                lambda code, base=False: prepared.narrow_key(store_plan, code, base), narrow_ready,
                                recording=args.record_reads)
        if not args.force_render:
            reads.ready([c for c in parsed if book.asks(basenames[c.value], full_keys[c.value])])
    data_keys = {code.value: (full_keys[code.value] if reads is None or args.force_render else
                              reads.key(basenames[code.value], full_keys[code.value],
                                        functools.partial(reads.narrow, code))) for code in parsed}

    _report_framing(store, cfg, parsed, stamp._framing)
    jobs: list[RenderJob] = []
    for code in parsed:
        basename = basenames[code.value]
        if not args.force_render and cache_of(code).is_fresh(basename, code, geometry=geometry_keys[code.value],
                                                             data=data_keys[code.value]) \
                and (svg_deck or not cfg.svg_maps or cache_of(code).path(svg_twin(basename)).exists()) \
                and (not svg_deck or _overlay_ready(cache_of(code), code, basename)):
            reused += 1
            continue
        data_keys[code.value] = full_keys[code.value]           # what it is drawn from now
        jobs.append(
            RenderJob(
                code=code.value,
                level=code.level.value,
                country=code.country,
                out_path=str(cache_of(code).path(basename)),
                config=cfg,
            )
        )

    if args.capital_dots:
        build_store(parsed)
        return _capital_dots(cfg, args, parsed, entered, cache_of, basenames, geometry_keys, data_keys)

    print(f"{len(jobs)} of {len(parsed)} map(s) stale.")
    if jobs and store_plan is None:
        from .workers import NO_ZONES

        print(f"error: {len(jobs)} map(s) to render, and {NO_ZONES}", file=sys.stderr)
        return 2
    build_store([job.region for job in jobs])
    render_error = None
    try:
        fresh_stats = _render_all(jobs, workers=args.jobs)
    except RenderFailed as exc:
        # The maps that were drawn are kept (recorded below), then the failure is raised.
        fresh_stats, render_error = exc.finished, exc
    rendered = len(fresh_stats)
    # Each fresh map's canvases, for the capital's dot (src/capitaldot.py), kept under the map's own key
    # beside the cache and taken out of the stats, which the index and the manifest's `frame` record.
    from . import capitaldot

    canvas_stores = {id(c): capitaldot.CanvasStore(c.dir) for c in (cache, defunct_cache)}

    def render_key_of(code: RegionCode) -> str:
        return capitaldot.render_key(cache_of(code).fingerprint, geometry_keys[code.value], data_keys[code.value])

    def base_render_key_of(code: RegionCode) -> str:
        return capitaldot.render_key(cache_of(code).fingerprint, geometry_keys[code.value], base_full_keys[code.value])

    def base_narrow_key_of(code: RegionCode) -> str:
        return capitaldot.render_key(cache_of(code).fingerprint, geometry_keys[code.value], reads.narrow(code, base=True))

    if reads is not None:
        reads.ready([c for c in parsed if c.value in fresh_stats])
        for code in parsed:
            if code.value in fresh_stats:
                reads.put(basenames[code.value], full_keys[code.value], reads.narrow(code), fresh_stats[code.value])
        if args.record_reads:
            _record_map_reads(cfg, args, [c for c in parsed if c.value not in fresh_stats], reads, cache_of, basenames,
                              full_keys, data_keys)
    for code in parsed:
        canvases = (fresh_stats.get(code.value) or {}).pop(CANVASES_KEY, None)
        if canvases is not None:
            canvas_stores[id(cache_of(code))].put(basenames[code.value], render_key_of(code), canvases)
    # Every fresh map recorded in the render cache, and the cache written, before the shared and question maps: a step
    # after this that refuses (a measured list out of date for a new frame) then costs that step and not the whole
    # render, which the next run finds fresh. The same entries are recorded again below with the same values.
    for code in parsed:
        if code.value in fresh_stats:
            cache_of(code).record(basenames[code.value], code, fresh_stats[code.value],
                                  geometry=geometry_keys[code.value], data=data_keys[code.value])
    if fresh_stats:
        for store_ in canvas_stores.values():
            store_.flush()
        cache.flush()
        defunct_cache.flush()
    if reads is not None:
        reads.book.flush()
    if render_error is not None:
        raise render_error.error

    # An SVG deck shares a country's subdivision maps (`src/sharedmaps.py`, ruled 2026-11-11 by Jens Nordmark
    # (@nordmarj)): each frame's base drawn once, every member checked against its whole map. A defunct card is not
    # packaged, so it shares nothing.
    shared: dict[str, str] = {}
    question_maps: dict[str, str] = {}
    if svg_deck:
        stats_of = {c.value: fresh_stats.get(c.value) or cache_of(c).stats(basenames[c.value]) for c in parsed}
        # The click card's names (`sharedmaps.question_layer`): the master file's placeEng, else the dataset's.
        names = {c.value: (entered.for_code(c.value) or {}).get("placeEng") or records[c.value].name_en
                 for c in parsed if c.value in records}
        from . import mapparts

        live = [c for c in parsed if c.value not in gone]
        shared = _share_maps(cfg, args, live, cache, basenames, stats_of, render_key_of, build_store, names,
                             base_render_key_of, mapparts.tier_stems(store, live), reads, base_narrow_key_of)
        # The click card's question maps (src/questionmaps.py): the bases' zoomed tiles and the M49 region maps.
        question_maps = _question_maps(cfg, args, [c for c in parsed if c.value not in gone], cache,
                                       base_render_key_of, build_store, names, geometry_keys, reads,
                                       base_narrow_key_of)

    if args.maps_only or args.record_reads:
        for store_ in canvas_stores.values():
            store_.flush()
        # The render cache brought up to date, and nothing else: no flags, no notes, no package.
        for code in parsed:
            if code.value in fresh_stats:
                cache_of(code).record(basenames[code.value], code, fresh_stats[code.value],
                                      geometry=geometry_keys[code.value], data=data_keys[code.value])
        cache.flush()
        defunct_cache.flush()
        print(f"rendered {rendered}, reused {reused} from cache; no deck written (--maps-only).")
        return 0

    # The capital's dot (src/capitaldot.py): every card with a `capitalCoord` needs its map's canvases
    # under the map's current key - kept from the render that drew it, else recorded now by running the
    # render up to its canvases, which draws nothing.
    try:
        dot_evidence = capitaldot.load_evidence(cfg.notes_file)
    except ValueError as exc:
        print(f"capital points: {exc}", file=sys.stderr)
        return 2
    build_store([c for c in parsed if _capital_coord(entered, c)])
    canvases_of = _canvases_of(cfg, [c for c in parsed if _capital_coord(entered, c)], cache_of, basenames,
                               render_key_of, canvas_stores, args.jobs)
    dot_tally: collections.Counter = collections.Counter()
    # The pronunciation recordings (src/audio.py): the chosen file per half from assets/notes/audio.tsv, beside
    # the notes file, and the fetched MP3s in `[paths] audio`. Opt-in: no folder configured, no audio.
    from . import audio as audio_mod
    from . import audio_eng as audio_eng_mod
    from . import audio_currency as audio_currency_mod

    audio_table: dict = {}
    # The English names' recordings (src/audio_eng.py; ruled 2026-11-07 by Jens Nordmark (@nordmarj)): the same
    # folder and attribution file, the choice in assets/notes/audio_eng.tsv beside the notes file.
    audio_eng_table: dict = {}
    # The currencies' English recordings (src/audio_currency.py; ruled 2026-12-06 by Jens Nordmark (@nordmarj)): their
    # own folder beside the audio folder, the choice in assets/notes/audio_currency.tsv beside the notes file.
    currency_table: dict = {}
    currency_dir = currency_sources = None
    audio_sources: dict = {}
    audio_tally: collections.Counter = collections.Counter()
    if cfg.audio_dir is not None and cfg.notes_file is not None:
        try:
            audio_table = audio_mod.load(Path(cfg.notes_file).parent / audio_mod.TABLE.name)
            audio_eng_table = audio_eng_mod.load(Path(cfg.notes_file).parent / audio_eng_mod.TABLE.name)
            currency_table = audio_currency_mod.load(Path(cfg.notes_file).parent / audio_currency_mod.TABLE.name)
        except ValueError as exc:
            print(f"audio: {exc}", file=sys.stderr)
            return 2
        audio_sources = audio_mod.load_sources(cfg.audio_dir)
        currency_dir = Path(cfg.audio_dir).parent / audio_currency_mod.AUDIO_DIR.name
        currency_sources = audio_mod.load_sources(currency_dir)
    # What each currency is named after (src/currency_origin.py; ruled 2026-12-17 by Jens Nordmark (@nordmarj)): one
    # sentence per ISO 4217 code in assets/notes/currency_origin.tsv beside the notes file, as the recordings are keyed.
    from . import currency_origin as currency_origin_mod

    origin_table: dict = {}
    origin_tally: collections.Counter = collections.Counter()
    if cfg.notes_file is not None:
        try:
            origin_table = currency_origin_mod.load(Path(cfg.notes_file).parent / currency_origin_mod.TABLE.name)
        except ValueError as exc:
            print(f"currency origins: {exc}", file=sys.stderr)
            return 2
    # The sources each card's `#why` cites, listed under `source`'s "Values" (ruled 2026-11-15 by Jens Nordmark
    # (@nordmarj)); the prose itself stays off the card.
    cite_resolver = citations.Resolver.load()
    # A card whose border lines the World Bank's recognised borders redraw (`disputed_cards.tsv`'s `lines`)
    # draws the Bank's data, so its map credits it (CC BY 4.0).
    from . import worldbank

    wb_line_cards = {c for c, row in disputed_mod.load_cards(disputed_mod.table_path(cfg, disputed_mod.CARDS_FILE))
                     .items() if row["lines"]}

    from . import mapparts, sealines, sharedmaps
    # A card whose map draws a line of a sea zone draws the Flanders Marine Institute's data, so its map credits it (CC BY
    # 4.0; ruled 2026-12-30 by Jens Nordmark (@nordmarj)), as a card that tints its own zone does.
    sea_lines = sealines.Reader(cfg)
    base_locators: dict = {}                              # a base's path -> its globe locator, read once
    lent_bases = _lent_bases(question_maps, shared, lambda b: cache.path(b).read_text(encoding="utf-8"))
    for code in parsed:
        record: RegionRecord = records[code.value]
        basename = basenames[code.value]
        stats = fresh_stats.get(code.value) or cache_of(code).stats(basename)
        if code.value in fresh_stats:
            cache_of(code).record(basename, code, stats, geometry=geometry_keys[code.value],
                                  data=data_keys[code.value])

        if code.value in shared:
            map_layers = (shared[code.value], overlay_basename(code))
        elif svg_deck:
            map_layers = (basename,)
        else:
            map_layers = ()
        media_paths.extend(cache_of(code).path(b) for b in (map_layers or (basename,)))
        question_map = question_maps.get(code.value)
        shown_maps = [cache_of(code).path(b) for b in (map_layers or (basename,))] + \
            ([cache.path(question_map)] if question_map else [])
        if _tinted_waters(store, cfg, code) is not None or sea_lines.shown(shown_maps):
            record.sources.append(EEZ_ATTRIBUTION)
        if mapparts.shows(code, wb_line_cards) and worldbank.ATTRIBUTION not in record.sources:
            record.sources.append(worldbank.ATTRIBUTION)
        map_sources = list(record.sources)
        question_locator = question_locator_map = None
        if question_map:
            media_paths.append(cache.path(question_map))
            # The country's globe locator beside a subdivision's question, read from its shared base (ruled 2026-11-21
            # by Jens Nordmark (@nordmarj): a tile alone gives no hint of where in the world it lies).
            question_locator_map = mapparts.country_base(code)
            if (code.value in shared or question_locator_map) and not code.is_country:
                # On a country drawn in parts the question keeps the whole country, and its locator (`mapparts`), even
                # where the card's own map is drawn whole.
                base_path = cache_of(code).path(question_locator_map or shared[code.value])
                if question_locator_map:
                    media_paths.append(base_path)
                if base_path not in base_locators:
                    base_locators[base_path] = sharedmaps.base_locator(base_path.read_text(encoding="utf-8"))
                question_locator = base_locators[base_path]
            if question_locator is None and not code.is_country:
                # A card whose own map has none borrows the base its country's other cards take theirs from.
                question_locator_map, question_locator = lent_bases.get(_question_stem(question_map), (None, None))
                if question_locator_map:
                    media_paths.append(cache.path(question_locator_map))

        # Flags and emblems, if any have been sourced for this code. Prepared into the
        # same flat directory as the maps, under the same naming grammar, but keyed on
        # their own fingerprint so a map constant never invalidates them.
        note_assets: dict[str, str | tuple[str, ...]] = {}
        typed = entered.for_code(code.value) or {}
        redact = assets_mod.redaction_names(record.name_en, record.name_native,
                                            typed.get("placeEng", ""), typed.get("placeOri", ""))
        for role, ordinal, path in assets_mod.find_layered(layers_of(code), code.value, attribution):
            field_name = f"{role}{ordinal}"
            table = attribution[Path(path).parent]
            try:
                url = assets_mod.attribution_for(table, path)
                keyline = assets_mod.wants_keyline(table, path, role)
                painted = textmask.for_source(masks, path)
                made = assets_mod.prepare_cached(cache_of(code), code, path, role, ordinal, cfg.asset_spec,
                                                 keyline, redact, painted)
                if made.rendered:
                    assets_prepared += 1
                else:
                    assets_reused += 1
            except assets_mod.AssetProblem as exc:
                asset_problems.append(str(exc))
                continue
            if url and not assets_mod.from_fotw(path):
                url = assets_mod.with_terms(url, table[path.name], keyline, bool(made.unmasked_basename))
            # The question's picture: one file, or the unmasked twin with the overlay of its paint.
            shown = made.shown
            note_assets[field_name] = shown[0] if len(shown) == 1 else shown
            media_paths.extend(made.files)
            # The unmasked twin, where the picture the question asks with is not the picture
            # the flag really is. Its own field and its own file, both only where they differ.
            if made.unmasked_basename:
                note_assets[field_name + FULL_SUFFIX] = made.unmasked_basename
            if url:
                record.sources.append(url)
            if assets_mod.from_fotw(path):
                fotw_codes.add(code.value)

        # A subdivision's parent is its own country; a level-0 dependency's is its
        # sovereign. Both are codes, which is the point - the dataset's display string is
        # only the fallback for a parent with no card of its own.
        parent = record.sovereign_code if record.code.is_country else record.code.country
        above = "" if record.code.is_country else sovereign_of(parent)
        notes.append(
            build_note(
                record,
                map_basename=basename,
                entered=entered.for_code(record.code.value),
                language=cfg.language,
                frame=stats,
                assets=note_assets,
                admin=label_country(parent) or record.admin,
                qualifier=qualifier_of.get(code.value, ""),
                # The *derived* term only. The typed cell is applied once, by `notedata.apply`
                # inside `build_note`, exactly as it is for every other editable field.
                category=unittypes_mod.english(record.category, types),
                sovereigns={above: label_country(above) or above} if above else None,
                features=features_of.get(code.value, ()),
                map_layers=map_layers,
                question_map=question_map,
                question_locator=question_locator,
                question_locator_map=question_locator_map,
                region=label_region(record.code),
            )
        )
        note = notes[-1]
        dots, misses = capitaldot.dots_for(note.fields["capitalEng"], note.fields["capitalCoord"],
                                           canvases_of.get(code.value), dot_evidence.get(code.value))
        # The map file the dots sit on as shipped: a shared card's base, its overlay drawn in the same box; else the
        # whole map: a shared card's package holds no `-m.svg` (on 2026-11-22, 3,638 entries would have named one).
        capitaldot.attach(note, dots, (map_layers or (basename,))[0], render_key_of(code))
        dot_tally["dots"] += len(dots)
        dot_tally["cards with a dot"] += bool(dots)
        for miss in misses:
            dot_tally[f"no dot: {miss.reason}"] += 1
        if audio_table:
            attached = audio_mod.attach(note, audio_table, cfg.audio_dir, audio_sources)
            media_paths.extend(attached.paths)
            asset_problems.extend(attached.problems)
            audio_tally["recordings"] += len(attached.paths)
            audio_tally["cards with audio"] += bool(attached.paths)
            audio_tally["not fetched"] += len(attached.missing)
            audio_tally["stale spelling"] += len(attached.stale)
            for line in attached.stale:
                print(f"  audio: {line}", file=sys.stderr)
        if audio_eng_table:
            attached = audio_eng_mod.attach(note, audio_eng_table, cfg.audio_dir, audio_sources)
            media_paths.extend(attached.paths)
            asset_problems.extend(attached.problems)
            audio_tally["English recordings"] += len(attached.paths)
            audio_tally["cards with English audio"] += bool(attached.paths)
            audio_tally["English not fetched"] += len(attached.missing)
            audio_tally["English stale spelling"] += len(attached.stale)
            for line in attached.stale:
                print(f"  audio: {line}", file=sys.stderr)
        note.fields[unitcodes.CALLING_SHARED] = calling_shared.get(code.value, "")
        if currency_table:
            attached = audio_currency_mod.attach(note, currency_table, currency_dir, currency_sources)
            media_paths.extend(attached.paths)
            asset_problems.extend(attached.problems)
            audio_tally["currency recordings"] += len(attached.paths)
            audio_tally["cards with currency audio"] += bool(attached.paths)
            audio_tally["currency not fetched"] += len(attached.missing)
            audio_tally["currency stale spelling"] += len(attached.stale)
            for line in attached.stale:
                print(f"  audio: {line}", file=sys.stderr)
        origin = currency_origin_mod.attach(note, origin_table)
        origin_tally["cards with a currency origin"] += bool(origin.shown)
        origin_tally["stale"] += len(origin.stale)
        for line in origin.stale:
            print(f"  currency origin: {line}", file=sys.stderr)
        # `source` under its headings: what the map is drawn from, then the pictures' and the recordings' credits
        # (everything else the note's lines hold, appended by `build_note` and the two `attach`es), then the values'.
        lines = [s for s in note.fields["source"].split("<br>") if s]
        picture_sources = {s for s in record.sources if s not in map_sources}
        note.fields["source"] = citations.headed([
            ("Map", [s for s in lines if s in map_sources]),
            ("Pictures", [s for s in lines if s in picture_sources]),
            ("Audio", [s for s in lines if s not in map_sources and s not in picture_sources]),
            (citations.HEADING, citations.values_lines(entered.why(code.value), note.fields, cite_resolver)
             + [currency_origin_mod.values_line(origin, cite_resolver)]),
        ])
        note.fields["mapCredit"] = citations.map_credit(note.fields["source"])

    if cite_resolver.unresolved:
        print("value citations left out: " + ", ".join(
            f"{n} {kind}" for kind, n in sorted(cite_resolver.unresolved.items())))
    for store_ in canvas_stores.values():
        store_.flush()
    if dot_tally:
        print("capital dots: " + ", ".join(f"{v} {k}" for k, v in sorted(dot_tally.items())))
    if audio_tally:
        print("audio: " + ", ".join(f"{v} {k}" for k, v in sorted(audio_tally.items()) if v))
    if origin_tally:
        print("currency origins: " + ", ".join(f"{v} {k}" for k, v in sorted(origin_tally.items()) if v))
    cache.flush()
    defunct_cache.flush()
    print(f"rendered {rendered}, reused {reused} from cache.")
    if assets_prepared or assets_reused:
        print(f"flags and emblems: prepared {assets_prepared}, reused {assets_reused}.")
    if asset_problems:
        # Reported, never skipped quietly: an asset with no attribution row is a licence
        # problem, and one this tool cannot rasterise is a gap somebody has to close.
        print(f"{len(asset_problems)} asset problem(s):", file=sys.stderr)
        for problem in asset_problems[:20]:
            print(f"  - {problem}", file=sys.stderr)
        if len(asset_problems) > 20:
            print(f"  ... and {len(asset_problems) - 20} more", file=sys.stderr)
        return 2

    # --- package -----------------------------------------------------------
    from . import datalock
    from .deck import build_stamp

    data_state, media_state = datalock.state(datalock.DATA), datalock.state(datalock.MEDIA)
    for checkout in (data_state, media_state):
        if checkout.problem:
            print(f"{checkout.checkout.name}: {checkout.problem}", file=sys.stderr)
    stamp, stamped = build_stamp(Path(__file__).resolve().parent.parent, data_state, media_state)
    print(f"stamped {stamp} ({stamped}): Anki updates notes and the note type only from a newer file")
    # A defunct unit is rendered and prepared like any card, and left out here only
    # (`assets/notes/defunct.tsv`, ruled 2026-10-03).
    from . import defunct

    notes, media_paths, left_out = defunct.for_package(notes, media_paths, defunct.codes(cfg.notes_file))
    if left_out:
        print(f"{len(left_out)} defunct unit(s) rendered but not packaged ({defunct.FILE})")
    # The capital card's caption, across the packaged deck (ruled 2026-11-20 by Jens Nordmark (@nordmarj)).
    from .notes import caption_capitals, fill_identity

    caption_capitals(notes)
    # The join keys and the area (fields 53-55, ruled 2026-11-22 by Jens Nordmark (@nordmarj)).
    from . import keys as keys_mod

    fill_identity(notes, {e.code: e.key for e in keys_mod.load_entities()}, _drawn_areas(store, notes, records))
    # FOTW's terms: its copyright text on every copy, only where a packaged note carries its picture.
    from . import fotw

    fotw_text = fotw.COPYRIGHT_TEXT if any(n.code.value in fotw_codes for n in notes) else ""
    from . import deck as deck_mod

    world = cfg.deck_name == deck_mod.DEFAULT_DECK_NAME and deck_mod.is_world(notes)
    currencies = _world_currencies(cfg, cite_resolver) if world else None
    features = _world_features(cfg, cite_resolver, args.jobs) if world else None
    if currencies is False or features is False:
        return 2
    write_package(notes, media_paths, cfg.apkg_path, deck_name=cfg.deck_name, description=fotw_text,
                  timestamp=stamp, currencies=currencies, features=features)
    formers = keys_mod.former_codes(keys_mod.load_history())
    identity = {e.code: (e.key, formers.get(e.code, [])) for e in keys_mod.load_entities()}
    write_manifest(notes, cfg.manifest_path, cfg.deck_name, cfg.fingerprint(),
                   copyright={"fotw": fotw_text} if fotw_text else None, identity=identity,
                   data={"commit": data_state.pinned or "-", "repo": "https://github.com/world-in-flashcards/data",
                         **({"state": data_state.problem} if data_state.problem else {})},
                   # The private picture repository: its commit only, never a link in a published manifest.
                   media={"commit": media_state.pinned or "-",
                          **({"state": media_state.problem} if media_state.problem else {})},
                   currencies=currencies, features=features)
    # The capital points under the ODbL beside the deck (ruled 2026-11-15 by Jens Nordmark (@nordmarj)).
    from . import capitalcoord, capitalpick

    points = capitalpick.load(capitalpick.table_path(cfg.notes_file)) if cfg.notes_file else {}
    capitalcoord.write_odbl(notes, points, cfg.manifest_path.parent)
    size_kb = cfg.apkg_path.stat().st_size / 1024
    print(f"wrote {cfg.apkg_path} ({size_kb:.0f} KB) and {cfg.manifest_path}")
    # The whole deck is also written in parts, for AnkiWeb (`deck.PARTS`, `deck.SECOND_LEVEL_PART`,
    # `deck.CURRENCY_PART`, `deck.PHYSICAL_PART`).
    if world:
        for part, path, count in deck_mod.write_parts(notes, media_paths, cfg.apkg_path, fotw_text, stamp,
                                                      currencies=currencies, features=features):
            size = path.stat().st_size
            print(f"wrote {path} ({size / 1e6:.0f} MB, {count} notes): {part.name}")
            if size > deck_mod.PART_LIMIT_BYTES:
                print(f"{part.name} is over AnkiWeb's {deck_mod.PART_LIMIT_BYTES / 1e6:.0f} MB for a shared deck",
                      file=sys.stderr)
    if reads:
        from . import fetchlist

        trace = readtrace.summary(reads)
        new = fetchlist.unlisted(trace)
        if new:
            print(f"{len(new)} file(s) this build read are on no fetch list ({new[0]} first): "
                  f"`python -m src.fetchlist --update --trace {datasets.label(reads)} --apply`", file=sys.stderr)
    return 0


def _world_features(cfg, resolver, jobs: int):
    """The Physical Feature notes of a world build (`src.physical`), None where the tables have none, False (reported) where
    they are refused. As the currencies: in the world deck, in their own subdeck, and as a part of their own. Their maps are drawn
    from the store and the region tap maps this build has just used."""
    from . import keys as keys_mod
    from . import m49, physical, prepared

    if not physical.TABLE.exists():
        return None
    try:
        features = physical.build(prepared.store_dir(cfg), Path(cfg.build_dir) / SHARED_MAPS_STATE,
                                  Path(cfg.build_dir).parent / "physical", resolver=resolver, jobs=jobs)
    except (physical.FeatureTableError, keys_mod.KeysError, m49.M49Problem) as exc:
        print(f"the physical features: {exc}", file=sys.stderr)
        return False
    print(f"{len(features.notes)} Physical Feature notes in {physical.PHYSICAL_DECK_NAME}")
    return features


def _world_currencies(cfg, resolver):
    """The Currency notes of a world build (`src.currencies`), None where the tables have no currency table, False
    (reported) where it is refused. They go in the world deck only, in their own subdeck, and as a part of their own
    (ruled 2026-12-22 by Jens Nordmark (@nordmarj)): a build of a few codes, or under another deck name, leaves them
    out."""
    from . import currencies as currencies_mod
    from . import keys as keys_mod

    tables = Path(cfg.notes_file).parent if cfg.notes_file else currencies_mod.TABLE.parent
    if not (tables / currencies_mod.TABLE.name).exists():
        return None
    try:
        currencies = currencies_mod.build(tables, resolver=resolver)
    except (currencies_mod.CurrencyTableError, keys_mod.KeysError) as exc:
        print(f"the currencies: {exc}", file=sys.stderr)
        return False
    print(f"{len(currencies.notes)} Currency notes in {currencies_mod.CURRENCY_DECK_NAME}")
    return currencies


def _capital_coord(entered, code: RegionCode) -> str:
    """The card's typed `capitalCoord`, or empty: the only source of a capital's dot."""
    return ((entered.for_code(code.value) or {}).get("capitalCoord") or "").strip()


def _canvases_of(cfg, codes: list[RegionCode], cache_of, basenames, render_key_of, stores, jobs) -> dict:
    """``code -> canvases`` for these cards' maps, under each map's current key: from
    `build/media/canvases.json` where the render kept them, else recorded now through the render's own
    observer (`capitaldot.record`) and kept. A card whose canvases cannot be recorded has none, and the
    problem is printed."""
    from . import capitaldot

    out, missing = {}, []
    for code in codes:
        got = stores[id(cache_of(code))].get(basenames[code.value], render_key_of(code))
        if got is None:
            missing.append(code)
        else:
            out[code.value] = got
    if missing:
        print(f"recording the canvases of {len(missing)} map(s) for the capital's dot (nothing is drawn)...")
        recorded, problems = capitaldot.record(cfg, missing, jobs)
        for code in missing:
            if code.value in recorded:
                out[code.value] = recorded[code.value]
                stores[id(cache_of(code))].put(basenames[code.value], render_key_of(code), recorded[code.value])
        for code_value, problem in sorted(problems.items()):
            print(f"  {code_value}: no canvases: {problem}", file=sys.stderr)
    return out


def _capital_dots(cfg, args, parsed: list[RegionCode], entered, cache_of, basenames, geometry_keys,
                  data_keys) -> int:
    """`--capital-dots`: every listed card's capital dots on the map the cache holds, written to
    `reports/capital_dots.tsv`; renders nothing. A map the cache holds stale - the next build renders it
    again - has no canvases under its current key, and its points are listed as `no-canvas`."""
    from . import capitaldot

    stores = {}

    def store_of(code):
        cache = cache_of(code)
        return stores.setdefault(id(cache), capitaldot.CanvasStore(cache.dir))

    def render_key_of(code: RegionCode) -> str:
        return capitaldot.render_key(cache_of(code).fingerprint, geometry_keys[code.value], data_keys[code.value])

    try:
        evidence = capitaldot.load_evidence(cfg.notes_file)
    except ValueError as exc:
        print(f"capital points: {exc}", file=sys.stderr)
        return 2
    wanted = [c for c in parsed if _capital_coord(entered, c)]
    fresh = [c for c in wanted if cache_of(c).is_fresh(basenames[c.value], c, geometry=geometry_keys[c.value],
                                                        data=data_keys[c.value])]
    for code in fresh:
        store_of(code)
    canvases = _canvases_of(cfg, fresh, cache_of, basenames, render_key_of,
                            {k: v for k, v in stores.items()}, args.jobs) if fresh else {}
    rows, tally = [], collections.Counter()
    for code in wanted:
        typed = entered.for_code(code.value) or {}
        dots, misses = capitaldot.dots_for(typed.get("capitalEng", ""), typed.get("capitalCoord", ""),
                                           canvases.get(code.value), evidence.get(code.value))
        rows += capitaldot.report_rows(code.value, dots, misses, basenames[code.value], render_key_of(code))
        tally["cards with a coordinate"] += 1
        tally["cards with a dot"] += bool(dots)
        for dot in dots:
            tally[f"dots on the {dot.panel}"] += 1
        for miss in misses:
            tally[f"no dot: {miss.reason}"] += 1
    for store_ in stores.values():
        store_.flush()
    path = Path(cfg.reports_dir) / capitaldot.REPORT_FILE
    capitaldot.write_report(path, rows)
    print(f"{len(parsed)} card(s), {len(wanted) - len(fresh)} with a coordinate on a stale map")
    for name, count in sorted(tally.items()):
        print(f"  {count:5d}  {name}")
    print(f"wrote {path}")
    return 0


def _report_framing(store, cfg, parsed: list[RegionCode], cache: dict) -> None:
    """The framing guard: say which first-level cards have no sibling fill from their parent, and why
    the build thinks so - `overseas` (more than `render.OVERSEAS_MIN_KM` from the parent's mainland),
    `not-drawn` (detached, and on ground the parent's outline leaves out: a case no rule frames) or
    `may-leave-canvas` (the off-canvas fallback may take it) - and which claiming units are framed on
    their state's claimed ground. A report, never a failure; the per-country frames come from the
    stamp's own cache, so the pass costs little beyond it."""
    from . import workers as workers_mod

    cases: dict[str, list[str]] = {}
    for code in parsed:
        try:
            case = workers_mod.framing_case(store, cfg, code, cache)
        except (LookupError, FileNotFoundError, RuntimeError):
            continue
        if case is not None:
            cases.setdefault(case, []).append(code.value)
    if not cases:
        return
    counts = ", ".join(f"{len(cases.get(c, []))} {c}" for c in workers_mod.FRAMING_CASES if cases.get(c))
    print(f"framing of {sum(map(len, cases.values()))} first-level card(s): {counts}.")
    for case in workers_mod.FRAMING_CASES[1:]:
        if cases.get(case):
            shown = cases[case][:40]
            more = f" ... and {len(cases[case]) - 40} more" if len(cases[case]) > 40 else ""
            print(f"  {case}: {' '.join(shown)}{more}")


class RenderFailed(Exception):
    """A render that failed on some job: ``finished`` holds every map that was drawn (code -> stats; for the question
    maps, ``(stem, result)`` pairs in job order), so the caller can keep them before raising ``error``, the first
    failure."""

    def __init__(self, finished, error: BaseException) -> None:
        super().__init__(str(error))
        self.finished, self.error = finished, error


def _store_seconds(config, name: str) -> float:
    """How long the prepared store took over the entries of this name; 0 where it has none."""
    from . import prepared

    return sum(s or 0.0 for s in prepared.entry_seconds(prepared.store_dir(config), name))


def _batch_cost(batch: list[RenderJob]) -> tuple[float, int]:
    """What orders the batches of maps, the largest first: how long the prepared store took over the country, which
    measures its coast and borders, once for its canvas and once more for each card; then the cards."""
    from . import prepared

    job = batch[0]
    drawn = sum(_store_seconds(job.config, name) for name in (job.country, prepared.second_level_entry(job.country)))
    return drawn * (1 + len(batch)), len(batch)


def _render_all(jobs: list[RenderJob], workers: int | None) -> dict[str, dict]:
    """Render every job, in parallel unless there is nothing to gain.

    Results come back keyed by code and are read in input order afterwards, so a deck
    does not depend on which worker finished first. One job, or ``--jobs 1``, stays in
    this process: a pool would cost more in dataset loading than it saves.

    **Raises `RenderFailed`** where a job fails, holding every map that was drawn: the other batches run to the end,
    so one card's refusal costs its batch and not the whole render. An interrupt stops at once.
    """
    if not jobs:
        return {}

    workers = _worker_count(workers, len(jobs))
    total = len(jobs)
    stats: dict[str, dict] = {}

    if workers == 1:
        for done, job in enumerate(jobs, start=1):
            try:
                code, measured = render_one(job)
            except Exception as exc:
                raise RenderFailed(stats, exc) from exc
            stats[code] = measured
            _report(done, total, code, measured)
        return stats

    # One country to a batch, largest first: its cards share one canvas, and the
    # process that renders them keeps that canvas's work from card to card.
    batches = sorted(plan_batches(jobs, workers), key=lambda batch: _batch_cost([jobs[i] for i in batch]),
                     reverse=True)
    print(f"rendering {total} region(s) across {workers} processes, "
          f"in {len(batches)} batch(es)...")
    finished: dict[str, dict] = {}
    failed: list[BaseException] = []
    reported = 0
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(render_batch, [jobs[i] for i in batch]) for batch in batches]
        try:
            for future in as_completed(futures):
                try:
                    done = future.result()
                except Exception as exc:
                    if not failed:
                        print(f"error: a render batch failed, the others run on: {exc}", file=sys.stderr)
                    failed.append(exc)
                    continue
                for code, measured in done:
                    finished[code] = measured
                # Reported in input order: a job is reported once every job before it is.
                while reported < total and jobs[reported].code in finished:
                    code = jobs[reported].code
                    reported += 1
                    _report(reported, total, code, finished[code])
        except BaseException:
            # An interrupt: do not sit out every batch not yet started.
            for future in futures:
                future.cancel()
            raise
    if failed:
        raise RenderFailed({job.code: finished[job.code] for job in jobs if job.code in finished}, failed[0])
    # Built in input order, so nothing downstream depends on which process finished first.
    for job in jobs:
        stats[job.code] = finished[job.code]
    return stats


# What `_share_maps` last drew and checked, beside the render cache: each base's key and the card it was drawn from,
# each member's check under its key. Rebuildable, like everything in `build/`.
SHARED_MAPS_STATE = "shared_maps.json"


def _overlay_ready(cache: MediaCache, code: RegionCode, basename: str) -> bool:
    """An SVG deck's cached map is reused only with its stats saying whether it is framed on its country, and its
    overlay beside it where it is (`sharedmaps.signatures`)."""
    stats = cache.stats(basename)
    if "frame" not in stats:
        return False
    return stats["frame"] is None or cache.path(overlay_basename(code)).exists()


def _share_maps(cfg, args, codes: list[RegionCode], cache: MediaCache, basenames: dict, stats_of: dict,
                render_key_of, build_store, names: dict, base_render_key_of=None,
                tier_stems: dict | None = None, reads=None, base_narrow_key_of=None) -> dict[str, str]:
    """``code -> base basename`` for every card that shares its frame's base (`src/sharedmaps.py`): the frames found
    among ``codes``' stats, each stale base drawn and each unchecked member checked against its whole map, in a pool;
    the rest read from `SHARED_MAPS_STATE`. A card absent from the result shows its whole map. Each country's
    question base (`sharedmaps.question_frames`) carries the click card's layer, naming every subdivision card by
    ``names``; how each card shows on it is kept in the state's ``questions``, and the other-area cards that ask on
    their part's own map (``tier_stems``: `mapparts.tier_stems`) in its ``stems``. With ``reads`` (`worldreads.Keys`) a
    base, and a whole country's frame, keeps its key while nothing it read of the other countries moved;
    ``base_narrow_key_of`` is ``base_render_key_of`` without their outlines."""
    import json

    from . import mapparts, sharedmaps

    base_render_key_of = base_render_key_of or render_key_of   # a base's key: `prepared.OVERLAY_ONLY_PARTS` left out
    by_code = {c.value: c for c in codes}
    subs = [c for c in codes if not c.is_country]
    state_path = cache.dir / SHARED_MAPS_STATE
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    built = {c.value for c in subs}
    stems = dict(sorted(({c: s for c, s in state.pop("stems", {}).items() if c not in built} | (tier_stems or {})).items()))
    if stems:
        state["stems"] = stems
    frames = sharedmaps.frames({c.value: stats_of[c.value] for c in subs}, {c.value: c.country for c in subs},
                               sharedmaps.own_layer_cards(Path(cfg.notes_file).parent), stems)
    # A country whose second-level maps are drawn in parts (`src/mapparts.py`): its tap cards ask on a base of the whole
    # country, whose frame is decided once and kept under the key of the card it is drawn from.
    wholes = state.setdefault("country_frames", {})

    def country_signatures(host: str) -> dict:
        code, name = by_code[host], f"frame:{host}"
        full = of = base_render_key_of(code)
        if reads is not None:
            of = reads.key(name, full, lambda: base_narrow_key_of(code), [code])
        if (wholes.get(host) or {}).get("of") != of or (reads is not None and reads.unrecorded(name)):
            build_store([code])
            found = mapparts.country_signatures(cfg, code)
            if reads is not None:
                reads.put(name, full, base_narrow_key_of(code), found)
            found.pop(READS_KEY, None)
            wholes[host] = {"of": full, **found}
        return wholes[host]

    frames, on_country = mapparts.with_country_bases(
        frames, sharedmaps.own_layer_cards(Path(cfg.notes_file).parent), country_signatures)
    # A tiny country's cards ask on a map of their own (`sharedmaps.COUNTRY_MAP_COUNTRIES`), so its base asks nothing.
    asked = {f.name: f for f in {**sharedmaps.question_frames(frames, stems), **on_country}.values()
             if not (f.group == "" and f.iso3 in sharedmaps.COUNTRY_MAP_COUNTRIES)}
    question_of = {name: {c.value: names.get(c.value, c.value) for c in subs
                          if sharedmaps.set_of(c.value, c.country, stems) == sharedmaps.set_of(f.base_code, f.iso3, stems)}
                   for name, f in asked.items()}
    stem_of = {name: sharedmaps.question_stem(f.base_code, f.iso3, stems) for name, f in asked.items()}
    bases, checks = state.setdefault("bases", {}), state.setdefault("checks", {})
    questions = state.setdefault("questions", {})
    # The specks each question base asks (`odd_tile_maps.tsv`), drawn with no ring (`sharedmaps.SPECK_RING_CARDS`).
    from . import questionmaps

    odd = questionmaps.load_odd_table(questionmaps.odd_table_path(cfg))
    no_ring_of = {name: questionmaps.listed_specks(odd, stem) for name, stem in stem_of.items()}
    answered_of = {name: stem in questionmaps.ANSWERED_RING_MAPS for name, stem in stem_of.items()}
    # The rules of 2026-11-20 (ruled by Jens Nordmark (@nordmarj)), each on the bases its list names
    # (`questionmaps.DASH_RULE_MAPS`, `EDGE_RING_MAPS`).
    dash_of = {name: stem in questionmaps.DASH_RULE_MAPS for name, stem in stem_of.items()}
    edge_of = {name: stem in questionmaps.EDGE_RING_MAPS for name, stem in stem_of.items()}
    # The claimed-ground paint rule (ruled 2026-11-26 by Jens Nordmark (@nordmarj)), on the bases
    # `questionmaps.PAINTED_OVER_MAPS` names.
    painted_of = {name: stem in questionmaps.PAINTED_OVER_MAPS for name, stem in stem_of.items()}
    jobs, base_keys, check_keys = [], {}, {}
    of_country = {f.name for f in on_country.values()}
    for frame in frames:
        host = by_code[frame.base_code]

        def keyed(key_of, frame=frame, host=host) -> str:
            card_key = key_of(host)
            if frame.name in of_country:
                # It draws the lakes and border lines listed for the whole country's map, not its card's.
                lines = mapparts.country_lines(cfg, frame.iso3)
                card_key = json.dumps([card_key, mapparts.country_lakes(cfg, frame.iso3), *([lines] if lines else [])],
                                      sort_keys=True)
            return sharedmaps.base_key(frame, card_key, question_of.get(frame.name), no_ring_of.get(frame.name, ()),
                                       answered_of.get(frame.name, False), dash_of.get(frame.name, False),
                                       edge_of.get(frame.name, False), painted_of.get(frame.name, False))

        full = key = keyed(base_render_key_of)
        if reads is not None:
            reads.bases[frame.name] = (full, functools.partial(keyed, base_narrow_key_of), [host])
            key = reads.key(frame.name, full, functools.partial(keyed, base_narrow_key_of), [host])
        draw = (args.force_render or (bases.get(frame.name) or {}).get("key") != key
                or not cache.path(frame.name).exists())
        if draw:
            key = full                      # what it is drawn from now
        base_keys[frame.name] = key
        todo = {}
        for code in frame.members:
            check_keys[code] = sharedmaps.check_key(render_key_of(by_code[code]), key)
            prior = checks.get(code) or {}
            if draw or prior.get("key") != check_keys[code] or prior.get("base") != frame.name:
                todo[code] = (str(cache.path(basenames[code])), str(cache.path(overlay_basename(code))))
        if draw or todo:
            jobs.append(sharedmaps.FrameJob(frame.iso3, frame.base_code, str(cache.path(frame.name)), draw, todo,
                                            cfg, question_of.get(frame.name), no_ring_of.get(frame.name, ()),
                                            answered_of.get(frame.name, False), dash_of.get(frame.name, False),
                                            edge_of.get(frame.name, False), painted_of.get(frame.name, False)))
    if reads is not None and reads.recording:
        drawn = {Path(job.base_out).name for job in jobs if job.draw}
        _record_base_reads(cfg, args, [f for f in frames if f.name not in drawn and reads.unrecorded(f.name)], reads, cache,
                           question_of, no_ring_of, (answered_of, dash_of, edge_of, painted_of))
    if jobs:
        build_store([by_code[job.base_code] for job in jobs if job.draw])
        by_out = {job.base_out: job for job in jobs}
        for out, result in _render_frames(jobs, args.jobs):
            job = by_out[out]
            name = Path(out).name
            if job.draw:
                if reads is not None:
                    reads.put(name, base_keys[name], reads.bases[name][1](), result["stats"])
                (result["stats"] or {}).pop(READS_KEY, None)
                bases[name] = {"key": base_keys[name], "base": job.base_code}
                # A card the redrawn base no longer asks about (a second tier moved to a base of its own) leaves it.
                for code in [c for c, q in questions.items() if q.get("base") == name]:
                    del questions[code]
                for code, how in ((result["stats"] or {}).get("question") or {}).items():
                    questions[code] = {"base": name, "how": how}
            for code, measured in result["checks"].items():
                checks[code] = {"key": check_keys[code], "base": name, **measured}
    shared = {code: frame.name for frame in frames for code in frame.members
              if (checks.get(code) or {}).get("key") == check_keys[code] and sharedmaps.shares(checks[code])}
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps({**state, "bases": dict(sorted(bases.items())),
                                      "checks": dict(sorted(checks.items())),
                                      "questions": dict(sorted(questions.items()))},
                                     indent=1, sort_keys=True) + "\n", encoding="utf-8")
    if reads is not None:
        reads.book.flush()
    members = sum(len(f.members) for f in frames)
    print(f"shared maps: {len(frames)} base(s), {len(shared)} of {members} card(s) on one; "
          f"{sum(j.draw for j in jobs)} base(s) drawn, {sum(len(j.checks) for j in jobs)} card(s) checked")
    fell_back = sorted(c for f in frames for c in f.members if c not in shared)
    if fell_back:
        print(f"  shown whole (failed the check): {' '.join(fell_back[:40])}"
              + (f" ... and {len(fell_back) - 40} more" if len(fell_back) > 40 else ""))
    return shared


def _question_jobs(cfg, codes: list[RegionCode], cache: MediaCache, render_key_of, names: dict,
                   state: dict, outlines: dict[str, str] | None = None) -> tuple[list, dict]:
    """``([(job, the file a card on the whole map asks on)], {stem: key})``: every question map set of a deck of
    ``codes`` (src/questionmaps.py), from `_share_maps`' state (``bases``, ``questions``). A job is under the
    odd-one-out rule where `odd_tile_maps.tsv` lists its stem (ruled 2026-11-18 by Jens Nordmark (@nordmarj)).

    ``outlines`` (code -> `media.geometry_key` of a card's own land): a region's map is judged and tapped on the own
    land of every country card in view (`sharedmaps.question_layer`), its members' and its neighbours', so its key
    holds them all. The members' render keys alone missed a neighbour's outline taken from another dataset.

    An other-area card asks among the cards its set holds (`sharedmaps.set_of`), on its part's own map where the
    state's ``stems`` name one."""
    from . import media, questionmaps, sharedmaps

    stems = state.get("stems", {})

    def whole_of(iso3: str, group: str, stem: str) -> str:
        return media.country_question_basename(iso3) if not group else media.stem_question_basename(stem)

    odd = questionmaps.load_odd_table(questionmaps.odd_table_path(cfg))
    bases, questions = state.get("bases", {}), state.get("questions", {})
    by_code = {c.value: c for c in codes}
    jobs, keys = [], {}
    # The subdivisions: each country's question base, its tiles for the cards a phone cannot show on it.
    per_base: dict = {}
    for code, q in questions.items():
        if code in by_code and not by_code[code].is_country and q["base"] in bases:
            per_base.setdefault(q["base"], {})[code] = q["how"]
    asked = set()
    for base, how in sorted(per_base.items()):
        iso3 = media.parse_base(base)[0]
        host = bases[base]["base"]
        if host not in by_code:
            continue
        group = sharedmaps.group_of(host)
        if group == "" and iso3 in sharedmaps.COUNTRY_MAP_COUNTRIES:
            continue        # asks on a map of its own, below
        asked.add(sharedmaps.set_of(host, iso3, stems))
        stem = sharedmaps.question_stem(host, iso3, stems)
        # A card off the base gets an inset on the country's own question map, which all its cards then ask on.
        off = tuple(sorted(c for c, h in how.items() if h == "off-map"))
        job = questionmaps.QuestionJob(stem, host, iso3, Level.ADM1.value,
                                       {c: names.get(c, c) for c in sorted(how)}, tuple(sorted(how)), str(cache.dir),
                                       cfg, how=dict(sorted(how.items())), draw_whole=bool(off),
                                       whole_name=whole_of(iso3, group, stem) if off else None, insets=off,
                                       odd_rule=stem in odd, specks=questionmaps.listed_specks(odd, stem),
                                       answered_rings=stem in questionmaps.ANSWERED_RING_MAPS)
        keys[stem] = questionmaps.job_key(job, {"base": bases[base]["key"]})
        jobs.append((job, job.whole_name or base))
    # A country whose subdivision cards share no base - or a second tier whose cards share none of their own
    # (`sharedmaps.group_of`), or a tiny country (`sharedmaps.COUNTRY_MAP_COUNTRIES`, ruled 2026-11-19 by Jens
    # Nordmark (@nordmarj)) - asks on a map framed on their own frames, as a region map is.
    asked -= {(iso3, "") for iso3 in sharedmaps.COUNTRY_MAP_COUNTRIES}
    alone: dict = {}
    for c in codes:
        if not c.is_country:
            among = sharedmaps.set_of(c.value, c.country, stems)
            if among not in asked:
                alone.setdefault(among, []).append(c.value)
    for (iso3, group, *_), members in sorted(alone.items()):
        if len(members) < 2:
            continue
        members = sorted(members)
        stem = sharedmaps.question_stem(members[0], iso3, stems)
        job = questionmaps.QuestionJob(stem, members[0], iso3, Level.ADM1.value, {c: names.get(c, c) for c in members},
                                       tuple(members), str(cache.dir), cfg, members=tuple(members), draw_whole=True,
                                       level=Level.ADM1.value, whole_name=whole_of(iso3, group, stem), odd_rule=stem in odd,
                                       specks=questionmaps.listed_specks(odd, stem),
                                       answered_rings=stem in questionmaps.ANSWERED_RING_MAPS,
                                       country_map=group == "" and iso3 in sharedmaps.COUNTRY_MAP_COUNTRIES)
        keys[stem] = questionmaps.job_key(job, {c: render_key_of(by_code[c]) for c in members})
        jobs.append((job, job.whole_name))
    twice = sorted(s for s, n in collections.Counter(job.stem for job, _ in jobs).items() if n > 1)
    if twice:
        raise ValueError(f"two sets of other-area cards ask on one question map, {' '.join(twice)}: give each part of the "
                         "tier a map of its own (other_area_parts.tsv)")
    # The country cards: each M49 region's map, every country card in view tappable.
    countries = [c.value for c in codes if c.is_country]
    # A card with no click card (`questionmaps.NO_CLICK_CARD`: Null Island, ruled 2026-11-19) is on no question map,
    # not even as a wrong answer, so adding it moves no region map's key.
    tappable = {c: names.get(c, c) for c in countries if c not in questionmaps.NO_CLICK_CARD}
    in_view = {} if outlines is None else {
        "outlines": sharedmaps._digest(sorted((c, outlines.get(c, "")) for c in tappable))}
    for m49, members in sorted(questionmaps.group_by_region(countries).items()):
        stem = f"{media.M49_PREFIX}-{m49}"
        job = questionmaps.QuestionJob(stem, members[0], members[0], Level.COUNTRY.value, tappable, tuple(members),
                                       str(cache.dir), cfg, members=tuple(members), draw_whole=True,
                                       level=Level.COUNTRY.value, odd_rule=stem in odd,
                                       specks=questionmaps.listed_specks(odd, stem),
                                       answered_rings=stem in questionmaps.ANSWERED_RING_MAPS)
        keys[stem] = questionmaps.job_key(job, {c: render_key_of(by_code[c]) for c in members} | in_view)
        jobs.append((job, media.region_question_basename(m49)))
    # Antarctica: a south-polar map of its own, every country card in view tappable but the claims, whose land is
    # Antarctica's there (ruled 2026-11-18 by Jens Nordmark (@nordmarj)).
    polar = questionmaps.POLAR_CARD
    if polar in tappable:
        from .boundaries import ANTARCTIC_SECTORS

        job = questionmaps.QuestionJob(polar, polar, polar, Level.COUNTRY.value,
                                       {c: n for c, n in tappable.items() if c not in ANTARCTIC_SECTORS},
                                       (polar,), str(cache.dir), cfg, members=(polar,), draw_whole=True,
                                       level=Level.COUNTRY.value, whole_name=media.country_question_basename(polar),
                                       odd_rule=polar in odd, specks=questionmaps.listed_specks(odd, polar),
                                       polar_lat=questionmaps.POLAR_VIEW_LAT,
                                       answered_rings=polar in questionmaps.ANSWERED_RING_MAPS)
        keys[polar] = questionmaps.job_key(job, {polar: render_key_of(by_code[polar])} | in_view)
        jobs.append((job, job.whole_name))
    return jobs, keys


def _question_stem(question_map: str) -> str | None:
    """``NPL-q.svg`` and its tile ``NPL-q3-1-2.svg`` -> ``NPL``, ``CHN-l2-q.svg`` -> ``CHN-l2``: the country, and the
    second level apart, whose cards a question map asks; None for an M49 region's map."""
    found = re.match(r"([A-Z]{3}(?:-l2)?)-", question_map)
    return found.group(1) if found else None


def _lent_bases(question_maps: dict[str, str], shared: dict[str, str], read) -> dict[str, tuple[str, str]]:
    """``{question stem: (base, its globe locator)}``: the base most of a country's tap cards take their locator from, for
    those whose own map has none (ruled 2027-01-01 by Jens Nordmark (@nordmarj)). The locator marks the country, never the
    card asked. ``read``: a base's text by its name; a base without a locator lends none."""
    from . import sharedmaps

    counts: dict[str, collections.Counter] = {}
    for code, question_map in question_maps.items():
        stem = _question_stem(question_map)
        if stem and code in shared:
            counts.setdefault(stem, collections.Counter())[shared[code]] += 1
    lent = {}
    for stem, bases in counts.items():
        for base, _ in sorted(bases.items(), key=lambda kv: (-kv[1], kv[0])):
            locator = sharedmaps.base_locator(read(base))
            if locator:
                lent[stem] = (base, locator)
                break
    return lent


def _question_maps(cfg, args, codes: list[RegionCode], cache: MediaCache, render_key_of, build_store,
                   names: dict, outlines: dict[str, str] | None = None, reads=None,
                   narrow_key_of=None) -> dict[str, str]:
    """``code -> question map basename`` for every card a click card asks about (src/questionmaps.py): a
    subdivision on its country's question base (`_share_maps`' state) or a zoomed tile of it, a country
    card on its M49 region's map or a tile of that. Stale maps drawn in a pool; the rest read from the state's
    ``qmaps``. A card on no question map - off its country's base, or in a country with none - gets no click card.
    Each build writes the odd-one-out report (`questionmaps.write_odd_report`), never a gate. ``outlines``: each card's
    `media.geometry_key` (`_question_jobs`). With ``reads`` (`worldreads.Keys`) a set keeps its key while nothing its whole
    map and its tiles read of the other countries moved; ``narrow_key_of`` is ``render_key_of`` without their outlines."""
    import json

    from . import questionmaps, sharedmaps

    state_path = cache.dir / SHARED_MAPS_STATE
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    qmaps = state.setdefault("qmaps", {})
    by_code = {c.value: c for c in codes}
    jobs, keys = _question_jobs(cfg, codes, cache, render_key_of, names,
                                state if reads is None else _bases_keyed(state, reads, False), outlines)
    full_keys, narrow_keys = dict(keys), {}

    def narrow_of(stem: str) -> str:
        """A set's key without the other countries' outlines: each region map's own record holds those of the cards in view."""
        if not narrow_keys:
            reads.ready(codes)
            narrow_keys.update(_question_jobs(cfg, codes, cache, narrow_key_of, names, _bases_keyed(state, reads, True))[1])
        from . import prepared, zoneborders, zonecoast

        listed = [name for name, module in (("zone_borders", zoneborders), ("zone_coast", zonecoast))
                  if stem in module.questions(cfg)]
        return sharedmaps._digest([narrow_keys[stem], prepared.derived_contents(prepared.store_dir(cfg), listed)])

    if reads is not None:
        keys = {stem: reads.key(f"tap:{stem}", full, functools.partial(narrow_of, stem)) for stem, full in keys.items()}
    stale = [job for job, _ in jobs
             if args.force_render or (qmaps.get(job.stem) or {}).get("key") != keys[job.stem]
             or not all(cache.path(f).exists() for f in (qmaps.get(job.stem) or {}).get("files", ["-"]))]
    keys |= {job.stem: full_keys[job.stem] for job in stale}            # what they are drawn from now
    if reads is not None and reads.recording:
        drawn = {job.stem for job in stale}
        _record_tap_reads(args, [job for job, _ in jobs if job.stem not in drawn and reads.unrecorded(f"tap:{job.stem}")],
                          reads, cache, full_keys, narrow_of, qmaps)
    if stale:
        build_store([by_code[job.host] for job in stale])
        print(f"drawing {len(stale)} question map set(s) for the click cards...")
        failure = None
        try:
            drawn = _render_questions(stale, args.jobs)
        except RenderFailed as exc:
            drawn, failure = exc.finished, exc
        for stem, result in drawn:
            if reads is not None:
                reads.put(f"tap:{stem}", full_keys[stem], narrow_of(stem), result)
            result.pop(READS_KEY, None)
            qmaps[stem] = {"key": keys[stem], **result}
        # Every set drawn is recorded, a failure in another included, so a rerun draws only what failed.
        state_path.write_text(json.dumps({**state, "qmaps": dict(sorted(qmaps.items()))}, indent=1, sort_keys=True)
                              + "\n", encoding="utf-8")
        if reads is not None:
            reads.book.flush()
        if failure is not None:
            raise failure.error
    if reads is not None:
        reads.book.flush()
    out: dict[str, str] = {}
    tally: collections.Counter = collections.Counter()
    for job, whole in jobs:
        done = qmaps.get(job.stem) or {}
        how = done.get("how") or job.how or {}
        for code in job.cards:
            h = how.get(code)
            if h in ("whole", "ringed", "inset"):
                out[code] = whole
                if h == "inset":
                    tally["in an inset"] += 1
            elif h == "tile":
                out[code] = done.get("tiles", {}).get(code) or whole
                tally["tile" if code in done.get("tiles", {}) else
                      "a speck on the whole map" if code in done.get("specks", ()) else "no tile shows it"] += 1
            else:
                tally[f"no click card ({h or 'not on the map'})"] += 1
                continue
    asked = len(out)
    print(f"click cards: {asked} of {len(codes)} card(s) on a question map "
          f"({sum(1 for c, f in out.items() if '-q' in f and not f.endswith('-q.svg'))} on a zoomed tile); "
          + ", ".join(f"{n} {what}" for what, n in sorted(tally.items()) if n))
    report = questionmaps.write_odd_report(Path(cfg.reports_dir) / questionmaps.ODD_REPORT.name,
                                           [(job, qmaps.get(job.stem) or {}) for job, _ in jobs], out)
    print(f"  odd one out: {report}")
    lonely = sorted(c for job, _ in jobs for c in (qmaps.get(job.stem) or {}).get("lonely", ()))
    if lonely:
        print(f"  no tile offers a wrong answer: {' '.join(lonely)}")
    missing = sorted(c.value for c in codes if c.value not in out and c.value not in questionmaps.NO_CLICK_CARD)
    if missing:
        print(f"  no click card: {' '.join(missing[:40])}" + (f" ... and {len(missing) - 40} more"
                                                              if len(missing) > 40 else ""))
    return out


def _bases_keyed(state: dict, reads, narrow: bool) -> dict:
    """The shared maps' state, each base's key as everything stands, or its narrow key: what a base's tap maps are keyed
    on. The key a base is cached under may be an earlier day's (`worldreads.Book.key`), and says nothing of what its tiles,
    which reach deeper, read."""
    bases = {name: ({**entry, "key": reads.bases[name][1]() if narrow else reads.bases[name][0]}
                    if name in reads.bases else entry) for name, entry in state.get("bases", {}).items()}
    return {**state, "bases": bases}


# --- the reads of the maps already drawn (`--record-reads`; src/worldreads.py) ------------------------------------------

RECORD_AT_ONCE = 1500           # how many maps are drawn between two writes of what was recorded


def _record_map_reads(cfg, args, codes: list[RegionCode], reads, cache_of, basenames: dict, full_keys: dict,
                      data_keys: dict) -> None:
    """What each of these cached maps reads, where nothing says: the map drawn again into a scratch folder and, where it
    comes out as the cached file, its reads kept. Nothing in the cache is written but the record."""
    import tempfile

    from .worldreads import same_files

    todo = [c for c in codes if reads.unrecorded(basenames[c.value]) and data_keys[c.value] == full_keys[c.value]]
    print(f"recording what {len(todo)} cached map(s) read of the other countries (the cache is not touched)...")
    differ: list[str] = []
    todo.sort(key=lambda c: (c.country, c.value))
    for at in range(0, len(todo), RECORD_AT_ONCE):
        part = todo[at:at + RECORD_AT_ONCE]
        reads.ready(part)
        with tempfile.TemporaryDirectory(dir=cfg.build_dir.parent) as scratch:
            jobs = [RenderJob(code=c.value, level=c.level.value, country=c.country,
                              out_path=str(Path(scratch) / basenames[c.value]), config=cfg) for c in part]
            error = None
            try:
                stats = _render_all(jobs, workers=args.jobs)
            except RenderFailed as exc:
                stats, error = exc.finished, exc
            for c in part:
                if c.value not in stats:
                    continue
                name = basenames[c.value]
                files = [name, *([overlay_basename(c)] if (Path(scratch) / overlay_basename(c)).exists() else [])]
                if all(same_files(Path(scratch) / f, cache_of(c).path(f)) for f in files):
                    reads.put(name, full_keys[c.value], reads.narrow(c), stats[c.value])
                else:
                    differ.append(c.value)
        reads.book.flush()
        if error is not None:
            raise error.error
    _say_differ(differ)


def _say_differ(names: list) -> None:
    if names:
        print(f"  drawn otherwise than cached, so not recorded: {' '.join(names[:40])}"
              + (f" ... and {len(names) - 40} more" if len(names) > 40 else ""))


def _record_base_reads(cfg, args, frames: list, reads, cache: MediaCache, question_of: dict, no_ring_of: dict,
                       rules: tuple) -> None:
    """`_record_map_reads` for the shared bases."""
    import tempfile

    from . import sharedmaps
    from .worldreads import same_files

    print(f"recording what {len(frames)} shared base(s) read...")
    differ = []
    for frame in frames:
        reads.ready(reads.bases[frame.name][2])
    with tempfile.TemporaryDirectory(dir=cfg.build_dir.parent) as scratch:
        jobs = [sharedmaps.FrameJob(f.iso3, f.base_code, str(Path(scratch) / f.name), True, {}, cfg,
                                    question_of.get(f.name), no_ring_of.get(f.name, ()),
                                    *(rule.get(f.name, False) for rule in rules)) for f in frames]
        for out, result in (_render_frames(jobs, args.jobs) if jobs else ()):
            name = Path(out).name
            full, narrow, _codes = reads.bases[name]
            if same_files(Path(out), cache.path(name)):
                reads.put(name, full, narrow(), result["stats"])
            else:
                differ.append(name)
    reads.book.flush()
    _say_differ(differ)


def _record_tap_reads(args, jobs: list, reads, cache: MediaCache, full_keys: dict, narrow_of, qmaps: dict) -> None:
    """`_record_map_reads` for the question maps, each set with its tiles."""
    import tempfile

    from .worldreads import same_files

    print(f"recording what {len(jobs)} question map set(s) read...")
    differ = []
    with tempfile.TemporaryDirectory(dir=Path(cache.dir).parent) as scratch:
        failure = None
        try:
            drawn = _render_questions([dataclasses.replace(job, out_dir=scratch, reuse={}) for job in jobs],
                                      args.jobs) if jobs else []
        except RenderFailed as exc:
            drawn, failure = exc.finished, exc
        for stem, result in drawn:
            kept = qmaps.get(stem) or {}
            if result["files"] == kept.get("files") and all(same_files(Path(scratch) / f, cache.path(f))
                                                            for f in result["files"]):
                reads.put(f"tap:{stem}", full_keys[stem], narrow_of(stem), result)
            else:
                differ.append(stem)
    reads.book.flush()
    _say_differ(differ)
    if failure is not None:
        raise failure.error


def _question_cost(job) -> tuple[float, int]:
    """What orders the question maps, the largest first: how long the prepared store took over the countries a map draws
    (`_store_seconds`), which measures their coasts and borders, once for the whole map and once more for each tile;
    then the cards. A country's map draws its own entries, or its tier's; a map of country cards its members'. The
    cards alone put Canada, 13 cards and one of the longest, among the last."""
    if job.level == Level.COUNTRY.value:
        drawn = sum(_store_seconds(job.config, iso3) for iso3 in job.members or ())
    else:
        drawn = _store_seconds(job.config, job.stem) or _store_seconds(job.config, job.host_country)
    return drawn * (1 + sum(1 for how in (job.how or {}).values() if how == "tile")), len(job.cards)


def _render_questions(jobs: list, workers: int | None) -> list[tuple[str, dict]]:
    """`questionmaps.render_question` over every job, one to a batch, in parallel unless one process will do: the
    largest started first (`_question_cost`), so none is left running alone at the end; in job order."""
    from .questionmaps import render_question, render_questions

    workers = _worker_count(workers, len(jobs))
    finished: dict[str, dict] = {}
    failed: list[BaseException] = []
    if workers == 1:
        for job in jobs:
            try:
                finished[job.stem] = render_question(job)
            except Exception as exc:
                raise RenderFailed([(j.stem, finished[j.stem]) for j in jobs if j.stem in finished], exc) from exc
        return [(job.stem, finished[job.stem]) for job in jobs]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(render_questions, [job]) for job in sorted(jobs, key=_question_cost, reverse=True)]
        try:
            for future in as_completed(futures):
                try:
                    finished.update(future.result())
                except Exception as exc:
                    # The other sets run on and are recorded, so a rerun draws only the set that failed.
                    if not failed:
                        print(f"error: a question map set failed, the others run on: {exc}", file=sys.stderr)
                    failed.append(exc)
        except BaseException:
            for future in futures:
                future.cancel()
            raise
    done = [(job.stem, finished[job.stem]) for job in jobs if job.stem in finished]
    if failed:
        raise RenderFailed(done, failed[0])
    return done


def _render_frames(jobs: list, workers: int | None) -> list[tuple[str, dict]]:
    """`sharedmaps.render_frame` over every job, one country to a batch, in parallel unless one process will do;
    in job order."""
    from .sharedmaps import render_frame, render_frames

    workers = _worker_count(workers, len(jobs))
    if workers == 1:
        return [render_frame(job) for job in jobs]
    groups: dict[str, list] = {}
    for job in jobs:
        groups.setdefault(job.iso3, []).append(job)
    batches = sorted(groups.values(), key=len, reverse=True)
    print(f"drawing {sum(j.draw for j in jobs)} shared base(s) and checking their cards across "
          f"{min(workers, len(batches))} processes...")
    finished: dict[str, dict] = {}
    with ProcessPoolExecutor(max_workers=min(workers, len(batches))) as pool:
        futures = [pool.submit(render_frames, batch) for batch in batches]
        try:
            for future in as_completed(futures):
                finished.update(future.result())
        except BaseException:
            for future in futures:
                future.cancel()
            raise
    return [(job.base_out, finished[job.base_out]) for job in jobs]


def _worker_count(requested: int | None, job_count: int) -> int:
    if requested is not None:
        return max(1, min(requested, job_count))
    # Cores are the ceiling, not memory: on the 6-core, 12-thread, 128 GB machine a
    # render process peaked at 1.9 GB on Russia and 3.4 GB on Canada, so even twelve fit
    # several times over, while ten already share six cores.
    return max(1, min(os.cpu_count() or 1, MAX_WORKERS, job_count))


def _report(done: int, total: int, code: str, stats: dict) -> None:
    shown = "" if stats["area_share"] >= 0.995 else f", shows {stats['area_share']:.0%} of it"
    extras = "".join(
        [
            ", eez" if stats["uses_eez"] else "",
            ", + ring" if stats["has_marker"] else "",
            ", + detail" if stats["has_detail"] else "",
            ", + inset" if stats["has_inset"] else "",
        ]
    )
    print(
        f"  [{done}/{total}] {code} "
        f"({stats['width']}x{stats['height']}, {stats['canvas_km']} km{shown}{extras})"
    )


def _expand_to_adm2(
    store: BoundaryStore, parsed: list[RegionCode]
) -> tuple[list[RegionCode], list[CodeProblem]]:
    """``--level 2`` means: expand to second-level units, one tier at a time.

    A bare country stands for all of its second-level units - Brazil is 5572 of them, so
    this is opt-in and never the default - and a first-level code stands for the units
    inside that one, which is the useful case.
    """
    expanded: list[RegionCode] = []
    problems: list[CodeProblem] = []
    seen: set[str] = set()

    for code in parsed:
        if code.level is Level.ADM2:
            children = [code]
        else:
            try:
                children = store.adm2_codes(code)
            except (LookupError, RuntimeError, FileNotFoundError) as exc:
                problems.append(CodeProblem(raw=code.value, reason=str(exc)))
                continue
            if not children:
                problems.append(
                    CodeProblem(raw=code.value, reason="no second-level subdivisions found")
                )
                continue
        for child in children:
            if child.value not in seen:
                seen.add(child.value)
                expanded.append(child)

    return expanded, problems


def _expand_to_adm1(
    store: BoundaryStore, parsed: list[RegionCode], cfg: RunConfig
) -> tuple[list[RegionCode], list[CodeProblem]]:
    """``--level 1`` means: a bare ISO3 stands for all of that country's subdivisions."""
    expanded: list[RegionCode] = []
    problems: list[CodeProblem] = []
    seen: set[str] = set()

    for code in parsed:
        if not code.is_country:
            children = [code]
        else:
            try:
                children = store.adm1_codes(code.country, cfg.subdivision_source(code.country))
            except (LookupError, RuntimeError, FileNotFoundError) as exc:
                problems.append(CodeProblem(raw=code.value, reason=str(exc)))
                continue
            if not children:
                problems.append(CodeProblem(raw=code.value, reason="no first-level subdivisions found"))
                continue
            # A country's defunct units (`assets/notes/defunct.tsv`) are rendered with it, from the
            # dataset that still draws them, into build/defunct/; `defunct.for_package` leaves
            # them out of the deck. Already among the children where that dataset is the country's.
            defunct_codes = getattr(store, "defunct_codes", None)
            children = [*children, *(defunct_codes(code.country) if defunct_codes else [])]
        for child in children:
            if child.value not in seen:
                seen.add(child.value)
                expanded.append(child)

    return expanded, problems


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())


def _report_crosswalk(cfg: RunConfig) -> int:
    """Build the GID_1 <-> ISO 3166-2 crosswalk and say what it found.

    Its own command rather than a step in a run: it reads every GADM country file, which is
    minutes of I/O nothing else needs, and its output is a durable audit artifact rather
    than something a deck consumes.
    """
    from . import crosswalk as crosswalk_mod

    store = BoundaryStore.from_config(cfg)
    countries = [
        code for code in sorted(store.level0_codes())
        if store.subdivision_source(code) == "gadm" and code not in store.no_subdivisions
    ]
    print(f"cross-walking {len(countries)} GADM-sourced countries...")
    matches = crosswalk_mod.build(store, countries)
    # Keys from geoBoundaries and Overture too, wherever they draw the same unit (reports/agreement.json).
    matches = crosswalk_mod.combine_from_reports(matches, store, cfg.reports_dir)
    report = crosswalk_mod.summary(matches)

    print(f"\n{report['units']} level-1 units")
    for verdict in crosswalk_mod.VERDICTS:
        print(f"  {report['verdicts'][verdict]:5d}  {verdict}")
    print(f"\n{report['trusted']} usable as a join key "
          f"({report['trusted_names_agree']} with matching names, "
          f"{report['trusted_names_differ']} without)")

    # The disagreements are the point of running this, so they are printed rather than
    # left in the file: two datasets naming the same polygon differently is either a
    # translation or an error, and only a person can tell which.
    disagreeing = crosswalk_mod.disagreements(matches)
    if disagreeing:
        print(f"\n{len(disagreeing)} trusted match(es) whose names disagree:")
        for m in disagreeing[:30]:
            print(f"  {m.code:<12} {m.name}  !=  {m.ne_name}  [{m.iso_3166_2}]")
        if len(disagreeing) > 30:
            print(f"  ... and {len(disagreeing) - 30} more")

    # The other question: does the code on the matched polygon belong to that ground? The
    # bidirectional test cannot say, and Iran's 26 wrong codes all passed it.
    import pycountry

    def register_name(code):
        held = pycountry.subdivisions.get(code=code)
        return held.name if held else None

    suspects = crosswalk_mod.register_suspects(matches, register_name)
    print(f"\n{len(suspects)} trusted key(s) whose code the ISO register names as something "
          "unlike the unit - transliteration, or a code on the wrong ground:")
    for m, held in suspects:
        print(f"  {m.code:<12} {m.name:<28} [{m.join_key}] register: {held}")

    crosswalk_mod.describe_keys(matches)
    path = crosswalk_mod.write_report(matches, cfg.reports_dir)
    print(f"\nwrote {path}")
    return 0


def _wikidata_keys(store: BoundaryStore, cfg: RunConfig, asked: set[str] | None = None
                   ) -> tuple[dict[str, str], dict[str, str], dict[str, str], dict[str, str], set[str]]:
    """``our code -> the code Wikidata knows it by``, for each level, and a fallback item per region.

    Three sources of key, and none of them is a name:

    - a country is its own ISO 3166-1 alpha-3, except the fourteen level-0 units that have
      no ISO code at all - Kosovo, Northern Cyprus and the rest - which join on a checked item;
    - a subdivision already keyed on ISO 3166-2 *is* the key;
    - a subdivision keyed on GADM's ``GID_1`` gets one from the crosswalk, and **only from
      its bidirectional matches**. A tier mismatch would map several of our regions onto
      one Wikidata item and write the same wrong capital into every one of them.

    The fourth mapping is ``our code -> item`` from the Overture region drawing the same unit -
    the connections report's counterpart, or the Overture region itself where the country is
    Overture's. A region with no code key joins on it; a keyed one keeps it as a fallback for when
    the code goes unanswered or answers several items (see :func:`_report_wikidata`).

    The fifth value is every region asked for by all it could be, a region with no key among them: the ones a pull
    may call unanswered. It is empty where the Overture counterparts cannot be read. A region only they reach then has
    no key, and a pull is refused if the report holds such a region (one of ``asked``, where the pull is narrowed to
    those), for it would leave the report as one Wikidata does not know.
    """
    from . import crosswalk as crosswalk_mod
    from .boundaries import NON_ISO_LEVEL0

    level0 = {c: c for c in sorted(store.level0_codes()) if c not in NON_ISO_LEVEL0}

    level1: dict[str, str] = {}
    regions: list[tuple[str, str, str]] = []     # (code, country, dataset the code comes from)
    for iso3 in sorted(store.level0_codes()):
        try:
            source = store.subdivision_source(iso3)
            children = store.adm1_codes(iso3, source)
        except (LookupError, RuntimeError, FileNotFoundError):
            continue
        for child in children:
            regions.append((child.value, iso3, "gadm" if "." in child.value else source))
            if "-" in child.value:      # already an ISO 3166-2 code
                level1[child.value] = child.value

    matches = crosswalk_mod.load_report(cfg.reports_dir)
    level1.update(crosswalk_mod.join_keys(matches))

    # Codes Wikidata cannot know - non-ISO level-0 units and provisional subdivision codes - join on
    # the item: a hand-checked table for the former, Overture's own `wikidata` field for the latter.
    from . import wikidata as wikidata_mod

    items = {c: q for c, q in wikidata_mod.ITEMS_BY_CODE.items() if c in set(store.level0_codes())}
    own_items: dict[str, str] = {}      # an Overture-sourced region's own item, for the fallback
    for iso3 in sorted(store.level0_codes()):
        if store.subdivision_source(iso3) != "ovt" or iso3 in store.no_subdivisions:
            continue
        try:
            frame = store.admin1_ovt(iso3)
        except (LookupError, RuntimeError, FileNotFoundError):
            continue
        for code, qid in frame["wikidata"].items():
            if not str(qid or "").startswith("Q"):
                continue
            if code in iso3166_2.PROVISIONAL:
                items[code] = str(qid)
                level1.pop(code, None)
            else:
                own_items[code] = str(qid)
    # A second-level card an Overture division draws is the item that division names, whatever its code: the register
    # may still hold the code for a unit of other ground, and Wikidata's P300 with it.
    from . import secondlevel as secondlevel_mod

    for code, qid in secondlevel_mod.own_items(store).items():
        items[code] = qid
        level1.pop(code, None)
    # COD-AB carries no Wikidata item at all, so its provisional codes join on a hand-checked table.
    from .boundaries import CODAB_ITEMS, OVERTURE_ITEM_REFUSED, WIKIDATA_ITEMS, WORLDBANK_ITEMS

    # Nor does the World Bank's admin 1 (`boundaries.WORLDBANK_ITEMS`).
    for code, qid in {**CODAB_ITEMS, **WORLDBANK_ITEMS}.items():
        items[code] = qid
        level1.pop(code, None)

    # The Overture region drawing the same unit, and its item: what reaches the
    # regions the crosswalk refused a key - Puerto Rico's municipalities, the Crown Dependencies'
    # parishes, Kosovo's districts.
    from . import connections as connections_mod
    from . import overture

    fallback: dict[str, str] = {}
    try:
        connections = connections_mod.load(cfg.reports_dir)
        items_of = overture.region_items(store.overture_dir)
    except (FileNotFoundError, OSError, RuntimeError) as exc:
        print(f"no Overture counterpart items ({exc}); regions without a code stay unjoined", file=sys.stderr)
        connections, items_of, unread = None, {}, exc
    candidates = dict(own_items)
    if connections is not None:
        joined, refused = connections_mod.overture_items(
            connections, [r for r in regions if r[2] in ("gadm", "ne", "gb")], items_of)
        candidates.update(joined)
    # An item already answering for another region of ours is that region's, however the geometry
    # read: West Grand Bahama's Overture item is Freeport's.
    recorded = _recorded(cfg)
    held = {qid: r.code for r in recorded for qid in r.item}
    for code, qid in sorted(candidates.items()):
        if code in OVERTURE_ITEM_REFUSED or code in items or held.get(qid, code) != code:
            continue
        if code in level1:
            fallback[code] = qid
        else:
            items[code] = qid
    for code, qid in WIKIDATA_ITEMS.items():
        items[code] = qid
        level1.pop(code, None)
        fallback.pop(code, None)
    if connections is None:
        keyed = {*level0, *level1, *items, *fallback}
        lost = sorted(code for code in {r.code for r in recorded} - keyed if asked is None or code in asked)
        if lost:
            raise wikidata_mod.ReportMissing(
                f"{Path(cfg.reports_dir) / connections_mod.REPORT} or the Overture mirror could not be read ({unread}), "
                f"and without them {len(lost)} region(s) the Wikidata report holds cannot be asked for: "
                f"{' '.join(lost[:12])}{' ...' if len(lost) > 12 else ''}; write the connections with "
                "`uv run python -m src.crosswalk --combine`")
        return level0, level1, items, fallback, set()
    return level0, level1, items, fallback, set(store.level0_codes()) | {code for code, _, _ in regions}


def _recorded(cfg: RunConfig) -> list:
    """The Wikidata report's records, none where it is missing or cut off half way: a full pull is what replaces it."""
    from . import wikidata as wikidata_mod

    try:
        return wikidata_mod.load_report(cfg.reports_dir)
    except ValueError:
        return []


def _report_wikidata(cfg: RunConfig, only: list[str] | None = None) -> int:
    """Pull what Wikidata has for every region we can reach by code.

    ``only`` narrows the pull to some regions and merges them into the existing report: a
    country's alpha-3 means that country and every subdivision of it, any other code means
    that region. A region asked for and not answered leaves the report, as a full pull would
    leave it out - which is what makes a narrowed pull a refresh rather than an append - and is
    named in it as unanswered, so that no tool takes it for one the report was made before. With
    no report to merge into, a narrowed pull is refused: it would write one that every tool after
    it read as the whole world's.
    """
    from . import wikidata as wikidata_mod

    before = wikidata_mod.require_report(cfg.reports_dir) if only else _recorded(cfg)
    store = BoundaryStore.from_config(cfg)
    selected: set[str] = set()
    if only:
        for code in only:
            selected.add(code)
            if "." not in code and "-" not in code:
                try:
                    selected.update(c.value for c in store.adm1_codes(code, store.subdivision_source(code)))
                except (LookupError, RuntimeError, FileNotFoundError):
                    pass
    try:
        level0, level1, items, fallback, live = _wikidata_keys(store, cfg, selected if only else None)
    except FileNotFoundError:
        print("no crosswalk report yet - run `geo-deck --crosswalk` first, so the GADM-keyed "
              "regions have a code Wikidata knows", file=sys.stderr)
        return 2
    if only:
        level0, level1, items, fallback = ({k: v for k, v in keys.items() if k in selected}
                                           for keys in (level0, level1, items, fallback))

    print(f"joining on {len(level0)} country codes, {len(level1)} subdivision codes and {len(items)} items")

    def progress(done, total, found):
        print(f"  batch {done}/{total}, {found} matched so far")

    records = wikidata_mod.fetch(level0, wikidata_mod.ISO_ALPHA3, progress)
    records += wikidata_mod.fetch(level1, wikidata_mod.ISO_3166_2, progress)
    # A code with no answer, or answering several items one of which is the Overture region's own,
    # is asked again by that item - geometry settling what the code could not.
    by_code = {r.code: r for r in records}
    retry = wikidata_mod.fallback_joins(by_code, fallback)
    for code, why in sorted(retry.items()):
        print(f"  {code}: by Overture's item {fallback[code]} - {why}")
    records += wikidata_mod.fetch(items, wikidata_mod.ITEM, progress)
    if retry:
        again = {r.code: r for r in wikidata_mod.fetch({c: fallback[c] for c in retry}, wikidata_mod.ITEM, progress)}
        # An item that no longer answers leaves the code's own record as it was.
        records = [again.get(r.code, r) for r in records] + [r for c, r in again.items() if c not in by_code]
    fresh = len(records)
    unanswered = (live & selected if only else live) - {r.code for r in records}
    if only:
        unanswered |= wikidata_mod.load_unanswered(cfg.reports_dir) - selected
        records = [r for r in before if r.code not in selected] + records
        records.sort(key=lambda r: r.code)
        print(f"merged {fresh} fresh record(s) for {len(selected)} asked into the existing report")

    report = wikidata_mod.summary(records)
    asked = len(level0) + len(level1) + len(items)
    print(f"\n{fresh} of {asked} codes answered" + (f"; the report holds {report['records']}" if only else ""))
    for field_name in ("capital", "status", "parent", "native",
                       "language", "official", "flag", "arms"):
        print(f"  {report['with_' + field_name]:5d}  with {field_name}")

    gone = sorted({r.code for r in before} - {r.code for r in records})
    if gone:
        print(f"\n{len(gone)} region(s) the report held leave it: {' '.join(gone)}")
    path = wikidata_mod.write_report(records, cfg.reports_dir, unanswered)
    print(f"\nwrote {path}; it names {len(unanswered)} region(s) as unanswered")
    return 0


def _join_corrections(cfg: RunConfig) -> dict[str, str]:
    """``our code -> Natural Earth's code`` where the crosswalk corrected the join key."""
    from . import crosswalk as crosswalk_mod
    from . import evidence

    try:
        return evidence.corrections(crosswalk_mod.load_report(cfg.reports_dir))
    except FileNotFoundError:
        return {}


def _hold_back(cfg: RunConfig):
    """The gate every `--fill-*` passes its writes through: `questions.HoldBack` over the
    committed `questions.tsv` beside the master file."""
    from . import questions as questions_mod

    return questions_mod.HoldBack(
        questions_mod.load(Path(cfg.notes_file).with_name(questions_mod.FILE)))


def _print_held(hold) -> None:
    """What a fill left alone because somebody asked about the cell - printed on every run, a
    dry run above all, so a held write is visible before `--apply` rather than silently absent."""
    print(f"{len(hold.held)} held back: an open question in questions.tsv sits on the cell - "
          f"rule on it there first")
    for line in hold.lines():
        print(f"  {line}")


def _apply_reading(cfg: RunConfig, paths: list[Path], apply: bool, corrections: bool = True) -> int:
    """Check a reading's rulings against the mirror and write them - see :mod:`src.reading`.

    Every problem in every file is listed before anything is written, and one problem refuses
    the run: a quote that is not on the cited page is a reason to distrust the batch. The dry
    run lists each correction old beside new, because a correction is the one ruling that
    overwrites a value somebody else wrote.
    """
    from . import commons as commons_mod
    from . import questions as questions_mod
    from . import reading
    from . import research as research_mod

    rulings, problems = [], []
    for path in paths:
        got, bad = reading.load(path)
        rulings += got
        problems += bad
    header, rows = notedata.read_table(cfg.notes_file)
    codes = {row[0].strip() for row in rows if row and row[0].strip()}
    pages, missing = reading.pages_for(rulings)
    questions_path = Path(cfg.notes_file).with_name(questions_mod.FILE)
    existing = questions_mod.load(questions_path)
    problems += missing + reading.verify(rulings, pages, codes, existing)
    if problems:
        print(f"{len(problems)} problem(s) - nothing written:")
        for problem in problems:
            print(f"  {problem}")
        return 1

    choices_path = Path(cfg.notes_file).with_name(commons_mod.CHOICES_FILE)
    no_image_path = noimage.table_path(cfg.notes_file)
    research_path = research_mod.path_for(cfg.notes_file)
    pictures = None
    if any(r.ruling in (reading.CHOOSE, reading.NO_IMAGE) for r in rulings):
        pictures = _reading_pictures(cfg, {r.code for r in rulings
                                           if r.field in reading.PICTURE_FIELDS}, choices_path)
    drawn = None
    if any(r.ruling in reading.REVIEWS for r in rulings):
        from . import maskreview

        reviewed = {r.code for r in rulings if r.ruling in reading.REVIEWS}
        drawn = maskreview.drawn(cfg.asset_layers, maskreview.card_names(cfg.notes_file, reviewed, rulings),
                                 textmask.table_path(cfg.notes_file), maskreview.vocabulary(cfg.types_file))
    plan = reading.plan(rulings, header, rows, existing, pages,
                        _today(), corrections=corrections, pictures=pictures, drawn=drawn)

    print(f"{len(rulings)} rulings from {len(paths)} file(s), every quote found on its cited page")
    if plan.reviews or plan.pictured(reading.UNDRAWN):
        verdicts = collections.Counter(v["verdict"] for v in plan.reviews)
        print("  picture review: " + ", ".join(f"{n} {v}" for v, n in sorted(verdicts.items()))
              + (f"; {len(plan.pictured(reading.UNDRAWN))} on a slot that draws no picture"
                 if plan.pictured(reading.UNDRAWN) else ""))
    for kind in (reading.FILL, reading.CORRECT, reading.AGREE, reading.NONE_FOUND, reading.BLANKED,
                 reading.CLEARED, reading.ALREADY_EMPTY, reading.REFUSED):
        if plan.of(kind):
            print(f"  {len(plan.of(kind)):5d}  {kind}")
    asked = sum(1 for r in rulings if r.ruling == reading.QUESTION)
    if asked:
        print(f"  {asked:5d}  question")
    for c in plan.of(reading.CORRECT) + plan.of(reading.CLEARED):
        print(f"  {'correct' if c.kind == reading.CORRECT else 'clear  '}  {c.code} {c.field}: "
              f"{c.old!r} -> {c.new!r}   ({c.ruling.where})")
    for c in plan.of(reading.REFUSED):
        print(f"  refused  {c.code} {c.field}: {c.old!r} kept against {c.new!r} - now a question")
    stale = [c for c in plan.changes if c.claimed]
    if stale:
        print(f"{len(stale)} ruling(s) whose reader called it a {'/'.join(sorted({c.claimed for c in stale}))} "
              f"where the cell made it something else - a reader working from stale data:")
        for c in stale[:10]:
            print(f"  {c.code} {c.field}: said {c.claimed}, is {c.kind}   ({c.ruling.where})")
    moved = collections.Counter(what for what, _, _ in plan.question_moves)
    if moved:
        print("questions.tsv: " + ", ".join(f"{n} {what}" for what, n in sorted(moved.items())))
    # A reader's verdict on a question (ruled 2026-09-30 by Jens Nordmark (@nordmarj)): each one said, since a
    # picture question closed releases the file the open-question gate held back.
    for what, before, after in plan.question_moves:
        if what == reading.CLOSED:
            print(f"  close    {after.code} {after.field}: {after.verdict}"
                  f"{'  (was deferred)' if before and before.verdict.strip() else ''}")
        elif what == reading.REOPENED:
            print(f"  reopen   {after.code} {after.field}: was {before.verdict}; {after.question}")
    for notice in plan.notices:
        print(f"note: {notice}")
    _print_reading_extras(plan)

    if not apply:
        print("\ndry run; pass --apply to write")
        for line in plan.follow_up():
            print(f"  then, after --apply: {line}")
        return 0
    written = reading.apply(plan, header, rows, cfg.notes_file, questions_path, cfg.status_file,
                            choices_path=choices_path, no_image_path=no_image_path,
                            research_path=research_path)
    print(f"\nwrote {len(written)} values into {cfg.notes_file}; imported.tsv, "
          f"{questions_path.name} and {Path(cfg.status_file).name} updated. Run the test suite: "
          f"tests/test_name_fields.py checks the shape of every name the reading wrote")
    if plan.choices or plan.no_images or plan.research:
        print(f"added {len(plan.choices)} row(s) to {choices_path.name}, {len(plan.no_images)} to "
              f"{Path(no_image_path).name}, {len(plan.research)} flag(s) to "
              f"{Path(research_path).name}")
    follow = plan.follow_up()
    if follow:
        print("nothing staged. Next, for a person to run:")
        for line in follow:
            print(f"  {line}")
    return 0


def _reading_pictures(cfg: RunConfig, codes: set[str], choices_path: Path):
    """What the picture tables and the configured layers say about these regions, for
    :func:`reading.plan`: the roles a layer fills, `no_image.tsv`, both kinds of choice,
    `rejected.tsv` and every file already some region's card."""
    from . import commons as commons_mod
    from . import infobox as infobox_mod
    from . import reading

    layers = cfg.asset_layers
    tables = {Path(d): assets_mod.load_attribution(d) for d in layers}
    filled = {(code, role) for code in codes
              for role, _, _ in assets_mod.find_layered(layers, code, tables)}
    return reading.Pictures(
        filled=frozenset(filled),
        ruled=frozenset(noimage.load(noimage.table_path(cfg.notes_file))),
        choices=commons_mod.choices_by(choices_path),
        rejected=frozenset(infobox_mod.rejected_files(
            infobox_mod.table_path(cfg.notes_file),
            datasets.path("commons") / infobox_mod.REJECTED_FILE)),
        in_use=_files_in_use(layers, tables))


def _print_reading_extras(plan) -> None:
    """The picture rulings and the research flags, said before `--apply` rather than discovered."""
    from . import reading

    for kind in (reading.CHOSEN, reading.RULED, reading.ASKED, reading.APPENDED, reading.ALREADY):
        changes = plan.pictured(kind)
        if not changes:
            continue
        print(f"  {len(changes):5d}  picture: {kind}")
        for c in changes:
            why = f" - {'; '.join(c.reasons)}" if c.reasons else ""
            print(f"         {c.ruling.code} {c.ruling.field} {c.ruling.ruling}"
                  f"{' ' + repr(c.file) if c.file else ''}{why}   ({c.ruling.where})")
    for row in plan.choices:
        print(f"  choices.tsv  + {row['code']}\t{row['field']}\t{row['file']}\tby={row['by']}")
    for row in plan.no_images:
        print(f"  no_image.tsv + {row['code']}\t{row['role']}\t{row['source']}\t{row['reason'][:70]}")
    research = [f for f in plan.research if f["kind"] == reading.RESEARCH]
    if research:
        by_field = collections.Counter(f["field"] for f in research)
        print(f"  {len(research):5d}  research flag(s): "
              + ", ".join(f"{n} {name}" for name, n in sorted(by_field.items())))
    # Rare, and each one matters: a unit that should be dropped and hopefully replaced.
    for f in plan.research:
        if f["kind"] == reading.STALE:
            print(f"  stale    {f['code']}: {f['reason']}"
                  + (f" - successor(s): {f['successors']}" if f["successors"] else "")
                  + f"   ({f['cite']})")


def _research_queue(cfg: RunConfig) -> int:
    """The open research and stale flags, per country - the queue a deeper pass takes from."""
    from . import research as research_mod

    rows = research_mod.load(research_mod.path_for(cfg.notes_file))
    queue = research_mod.queue(rows)
    total = sum(sum(c.values()) for c in queue.values())
    print(f"{total} open flag(s) in {len(queue)} countries "
          f"({sum(1 for r in rows if r['status'] == research_mod.DONE)} done)")
    for country, counts in sorted(queue.items(), key=lambda kv: (-sum(kv[1].values()), kv[0])):
        print(f"  {country}  {sum(counts.values()):4d}  "
              + ", ".join(f"{n} {kind} {fld}" for (kind, fld), n in sorted(counts.items())))
    for row in rows:
        if row["status"] == research_mod.OPEN and row["kind"] == research_mod.STALE:
            print(f"  stale  {row['code']}: {row['reason']}"
                  + (f" - successor(s): {row['successors']}" if row["successors"] else ""))
    return 0


def _fill_status(cfg: RunConfig, apply: bool) -> int:
    """Choose a `status` for every region we can, and optionally write it.

    Writes only into empty cells - the master file holds what a person typed, and an
    import must never overwrite that. Everything written is recorded in `imported.tsv`, so
    a value that arrived here stays distinguishable from one somebody checked.
    """
    import collections
    import csv
    import io as _io

    from . import status as status_mod
    from . import wikidata as wikidata_mod

    types = notedata.load_types(cfg.types_file)
    records = {r.code: r for r in wikidata_mod.load_report(cfg.reports_dir)}
    if not records:
        print("no wikidata report - run `geo-deck --wikidata` first", file=sys.stderr)
        return 2

    store = BoundaryStore.from_config(cfg)

    header, rows = notedata.read_table(cfg.notes_file)
    # The country name a composed status carries must be the one that country's own card
    # carries, not the dataset's string. GADM writes `United States of America`, `People's
    # Republic of China` and `Cabo Verde` where the cards say `United States`, `China` and
    # `Cape Verde` - the defect `admin` is resolved from the parent code to avoid, which a status
    # composed from the dataset's string would bring back.
    notes_data = notedata.load(cfg.notes_file, store.alpha2_to_alpha3())
    label_country = country_labeller(store, notes_data)
    index = {row[0]: n for n, row in enumerate(rows) if row and row[0]}
    column = header.index("status")
    code_column = header.index(notedata.CODE_COLUMN)
    # An import that writes a value and not its reason is the thing `#why` exists to stop.
    # Absent column means an older file, which is not an error - the value still lands.
    why_column = header.index(notedata.WHY_COLUMN) if notedata.WHY_COLUMN in header else None

    from . import evidence

    corrected = _join_corrections(cfg)
    hold = _hold_back(cfg)
    origins: collections.Counter = collections.Counter()
    written: list[tuple[str, str]] = []
    skipped_placeholder = 0

    for code, position in sorted(index.items()):
        row = rows[position]
        row += [""] * (len(header) - len(row))
        record = records.get(code)
        parsed = None
        try:
            parsed = codes_mod.parse_one(code, store.alpha2_to_alpha3())
            region = store.record(parsed)
        except (LookupError, ValueError):
            continue
        level = 0 if parsed.is_country else 1
        # geoBoundaries carries no unit type, so `category` comes from the ISO 3166-2
        # register and composition is safe wherever the register answered.
        # It answers for 410 of the 426; the rest keep the placeholder `region`, and
        # composing `region of Malta` from that would put a known-bad value into a new
        # field. The test is the register itself rather than the country, so this narrows
        # on its own as the register's stale codes are corrected.
        #
        # A typed `category` is not a placeholder: once somebody has weighed the sources and
        # written the term down, composing from it is exactly what deriving a status asks for. On
        # 2026-09-19 this rule guarded one live unit, `GL-UO`, whose category cell was typed.
        typed_category = notes_data.for_code(parsed.value).get("category", "")
        placeholder = (not parsed.is_country and not typed_category
                       and store.subdivision_source(parsed.country) == "gb"
                       and not iso3166_2.holds(parsed.value))
        # The English term, not the raw category: `status` composes from what a card calls
        # the unit, so Malta reads `local council of Malta` and Russia `oblast of Russia`
        # rather than the dataset's `region`. `choose` falls back to the string it is
        # given where `types.tsv` holds no row for it, which is exactly what is wanted here.
        # A `category` somebody typed wins, so the status composes from the same term the
        # card shows rather than from the one the cell overruled.
        term = unittypes_mod.english(region.category, types, typed=typed_category)
        parent = region.sovereign_code if parsed.is_country else parsed.country
        choice = status_mod.choose(
            record.status if record else (),
            level, term, label_country(parent) or region.admin, types,
            allow_composed=not placeholder,
            parents=record.parent if record else (),
        )
        if placeholder and choice.origin == status_mod.NONE:
            skipped_placeholder += 1
        origins[choice.origin] += 1
        if choice.status and not row[column].strip() and code not in status_mod.KEPT and not hold(code, "status"):
            row[column] = choice.status
            if why_column is not None:
                # Merged into whatever the cell already says rather than replacing it, so a
                # reason somebody typed for another field survives an import.
                existing = attribution.parse(row[why_column], notedata.ATTRIBUTABLE)
                cited = ""
                if record and choice.origin != status_mod.COMPOSED:
                    cited = (f"; P31 offered {' | '.join(evidence.quoted(s) for s in record.status)}"
                             f"; {evidence.wikidata(record, corrected.get(code))}")
                existing["status"] = (
                    f"{status_mod.WHY[choice.origin]}{cited}; filled by rule "
                    f"{_today()}; nobody has checked it")
                row[why_column] = attribution.format(existing)
            rows[position] = row
            written.append((code, "status"))

    print(f"{sum(origins.values())} regions considered")
    for origin in status_mod.ORIGINS:
        if origins[origin]:
            print(f"  {origins[origin]:5d}  {origin}")
    print(f"\n{len(written)} empty cells would be filled"
          f"{'' if apply else ' (dry run; pass --apply to write)'}")
    _print_held(hold)
    if skipped_placeholder:
        print(f"{skipped_placeholder} left empty because their category is geoBoundaries' "
              f"placeholder `region`")

    if not apply:
        return 0

    with safewrite.text_file(cfg.notes_file, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)

    record_path = Path(cfg.notes_file).with_name("imported.tsv")
    existing = set()
    if record_path.exists():
        existing_header, existing_rows = notedata.read_table(record_path)
        existing = {(r[0], r[1]) for r in existing_rows if len(r) >= 2}
    with safewrite.text_file(record_path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(["code", "field"])
        writer.writerows(sorted(existing | set(written)))

    # Declare the groups this touched as `imported` - factual, not a judgement: the cells
    # exist but nobody has checked them. `update_status` never downgrades an existing
    # declaration, so a group already marked `checked` stays checked.
    from .geosiwk import update_status

    # From the whole import record, not just this run's writes: a second run fills nothing
    # and would otherwise declare nothing, leaving the registry permanently behind the
    # data it is supposed to describe.
    touched = update_status(cfg.status_file, sorted(existing | set(written)))
    print(f"wrote {cfg.notes_file}, {record_path} and {cfg.status_file} "
          f"({touched} country x group declarations marked imported)")
    return 0


def _rederive_status(cfg: RunConfig, apply: bool) -> int:
    """Recompose every level-1 `status` from its `category` and `admin`, and write what changed.

    **The step after a category is edited.** A level-1 status is derived from the unit's
    category (ruled 2026-09-18 by Jens Nordmark (@nordmarj)), so editing a `category` cell
    leaves the stored status stale - which `tests/test_category_field.py` catches.

    Unlike `--fill-status` it **overwrites**, and on purpose: at level 1 the field takes no
    independent input, so a hand-written status is recomposed too, and its earlier reasoning is
    kept inside the new `#why` rather than thrown away. **Level 0 is never touched** - a country
    card has no `admin` to compose from, which is why the field exists. No Wikidata is read.

    The store is built from `config.toml`, never bare: a store built without the subdivision
    arguments reads GADM for 33 countries configured elsewhere.
    """
    import collections
    import csv
    import io as _io

    from . import evidence
    from . import status as status_mod

    types = notedata.load_types(cfg.types_file)
    store = BoundaryStore.from_config(cfg)
    header, rows = notedata.read_table(cfg.notes_file)
    notes_data = notedata.load(cfg.notes_file, store.alpha2_to_alpha3())
    label_country = country_labeller(store, notes_data)
    col = {name: i for i, name in enumerate(header)}
    status_at, why_at = col["status"], col.get(notedata.WHY_COLUMN)

    counts: collections.Counter = collections.Counter()
    changed: list[tuple[str, str, str]] = []
    uncategorised: list[str] = []
    today = _today()
    for position, row in enumerate(rows):
        if not row or not row[0]:
            continue
        row += [""] * (len(header) - len(row))
        code = row[0]
        try:
            parsed = codes_mod.parse_one(code, store.alpha2_to_alpha3())
            if parsed.is_country:
                counts["level 0, left alone"] += 1
                continue
            if code in status_mod.KEPT:
                counts["kept as typed (card_rulings.tsv)"] += 1
                continue
            region = store.record(parsed)
        except (LookupError, ValueError):
            counts["not a live unit"] += 1
            continue
        typed = notes_data.for_code(code).get("category", "")
        if not typed:
            # Falls back to `types.tsv` or the dataset's word: said, because every level-1 unit
            # is meant to carry a weighed category, and one without is a gap to fill.
            uncategorised.append(code)
        term = unittypes_mod.english(region.category, types, typed=typed)
        made = status_mod.composed(term, label_country(parsed.country) or region.admin)
        if not made:
            counts["nothing to compose from"] += 1
            continue
        old = row[status_at].strip()
        if made.status == old:
            counts["already equal"] += 1
            continue
        counts["recomposed"] += 1
        changed.append((code, old, made.status))
        row[status_at] = made.status
        if why_at is not None:
            reasons = attribution.parse(row[why_at], notedata.ATTRIBUTABLE)
            earlier = reasons.get("status", "")
            text = (f"{status_mod.WHY[status_mod.COMPOSED]}; recomposed by rule {today} "
                    f"from category {evidence.quoted(term)}")
            if old:
                text += f", replacing {evidence.quoted(old)}"
                # Keep the reasoning behind a value that was not itself the rule's, so a hand
                # correction is recorded rather than erased.
                if earlier and not earlier.startswith(status_mod.COMPOSED_MARK):
                    text += f". The earlier reason: {earlier}"
            reasons["status"] = text
            row[why_at] = attribution.format(reasons)
        rows[position] = row

    for what, n in counts.most_common():
        print(f"  {n:5d}  {what}")
    for code, old, new in changed[:40]:
        print(f"  {code:<12} {old!r} -> {new!r}")
    if len(changed) > 40:
        print(f"  ... and {len(changed) - 40} more")
    if uncategorised:
        print(f"\n{len(uncategorised)} level-1 unit(s) have no category cell, so their status rests "
              f"on types.tsv or the dataset's word - weigh and type one: {' '.join(uncategorised[:20])}")
    if not apply:
        print(f"\n{len(changed)} level-1 status cell(s) would change (dry run; pass --apply to write)")
        return 0

    with safewrite.text_file(cfg.notes_file, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    record_path = Path(cfg.notes_file).with_name("imported.tsv")
    if changed and record_path.exists():
        _, existing_rows = notedata.read_table(record_path)
        existing = {(r[0], r[1]) for r in existing_rows if len(r) >= 2}
        with safewrite.text_file(record_path, encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
            writer.writerow(["code", "field"])
            writer.writerows(sorted(existing | {(code, "status") for code, _, _ in changed}))
    print(f"\nwrote {len(changed)} level-1 status cell(s) to {cfg.notes_file}")
    return 0


def _report_capitals(cfg: RunConfig) -> int:
    """Put every source's answer for a capital beside the others, and say nothing more.

    Its own command, and read-only. There is no authoritative global list of subdivision
    capitals - the authority is each country's own government - so this cannot decide, only
    show. Writing a value into the master file is a separate, human decision.
    """
    import geopandas as gpd

    from . import capitals as capitals_mod
    from . import wikidata as wikidata_mod

    store = BoundaryStore.from_config(cfg)
    alpha2 = store.alpha2_to_alpha3()
    try:
        entered = notedata.load(cfg.notes_file, alpha2)
    except notedata.NoteDataError:
        entered = notedata.EMPTY

    level0 = sorted(store.level0_codes())
    print(f"collecting regions from {len(level0)} countries...")
    codes: list[RegionCode] = []
    for iso3 in level0:
        codes.append(codes_mod.parse_one(iso3, alpha2))
        try:
            codes += store.adm1_codes(iso3, store.subdivision_source(iso3))
        except (LookupError, RuntimeError, FileNotFoundError):
            continue          # a country with no subdivision set; not an error here

    # One join per level, because the capital classes differ: a country's capital is
    # marked "Admin-0 capital" and a subdivision's "Admin-1 capital".
    found: dict[str, list[str]] = {}
    places: dict[str, list[tuple]] = {}
    for level in (0, 1):
        shapes, keys = [], []
        for code in codes:
            if (code.level.value == 0) != (level == 0):
                continue
            try:
                geometry = store.record(code).geometry
            except LookupError:
                continue
            if geometry is not None and not geometry.is_empty:
                shapes.append(geometry)
                keys.append(code.value)
        if not shapes:
            continue
        polygons = gpd.GeoDataFrame({"code": keys}, geometry=shapes, crs="EPSG:4326")
        at_level = capitals_mod.natural_earth_places(store, level, polygons)
        places.update(at_level)
        found.update({k: list(dict.fromkeys(name for name, _, _ in v)) for k, v in at_level.items()})
        print(f"  level {level}: {len(shapes)} regions, "
              f"{sum(1 for k in keys if k in found)} with a Natural Earth capital")

    # The third column, if it has been pulled. Absent is fine and common: `--wikidata` is
    # a separate command because it is the only one that touches the network.
    from_wikidata = wikidata_mod.capitals_by_code(wikidata_mod.load_report(cfg.reports_dir))
    if from_wikidata:
        print(f"  wikidata: {len(from_wikidata)} regions with a capital")

    # The fourth column: Overture's `capital_division_ids`, from the local mirror, joined by
    # code or through the connections report's geometry - never by name.
    from . import boundaries as boundaries_mod
    from . import connections as connections_mod
    from . import overture as overture_mod

    # A second-level card reaches its Overture division on the Wikidata item P300 gives its code; a card a division
    # draws, on the item that division names.
    from . import secondlevel as secondlevel_mod

    second_items = {r.code: r.item for r in wikidata_mod.load_report(cfg.reports_dir)
                    if secondlevel_mod.is_unit(r.code)}
    # An Overture-drawn card also reaches the county it is drawn from by the division id its row names, so a county
    # that names no Wikidata item still gives its capital.
    # A card drawn as several counties is no one of them, and takes no county's capital.
    second_units = {u.code: u.unit for u in secondlevel_mod.units().values()
                    if u.dataset == "ovt" and len(u.units) == 1}
    ovt_table, connections = None, None
    try:
        second_items.update({code: (item,) for code, item in secondlevel_mod.own_items(store).items()})
        ovt_table = overture_mod.read_capitals(
            store.overture_dir, assigned=boundaries_mod.OVERTURE_ASSIGNED_CODES,
            items=[q for found_items in second_items.values() for q in found_items],
            units=sorted(set(second_units.values())))
    except Exception as exc:          # no mirror, or no duckdb: the column stays empty
        print(f"  overture: not read ({exc})")
    try:
        connections = connections_mod.load(cfg.reports_dir)
    except FileNotFoundError:
        print("  overture: no connections report, so GADM-keyed regions cannot join")
    rows = []
    for code in codes:
        how, entries = "", ()
        if ovt_table is not None and secondlevel_mod.is_unit(code):
            how, entries = capitals_mod.overture_item_join(second_items.get(code.value), ovt_table,
                                                           second_units.get(code.value, ""))
        elif ovt_table is not None:
            source = "" if code.level.value == 0 else store.subdivision_source(code.country)
            how, entries = capitals_mod.overture_join(
                code.value, code.country, code.level.value, source,
                connections_mod.alpha2(code.country), ovt_table, connections)
        names, region_ids, capital_ids = capitals_mod.overture_columns(entries)
        ovt_points = tuple(dict.fromkeys(
            (capital_id, name, *ovt_table.points[capital_id])
            for _, caps in entries for capital_id, name in caps if capital_id in ovt_table.points))
        rows.append(capitals_mod.Row(
            code=code.value,
            country=code.country,
            ours=(entered.for_code(code.value) or {}).get("capitalEng", "").strip(),
            natural_earth=tuple(found.get(code.value, ())),
            wikidata=tuple(from_wikidata.get(code.value, ())),
            overture=names, overture_join=how,
            overture_ids=region_ids, overture_capital_ids=capital_ids,
            natural_earth_points=tuple(places.get(code.value, ())), overture_points=ovt_points,
        ))

    report = capitals_mod.summary(rows)
    print(f"\n{report['regions']} regions")
    for verdict in capitals_mod.VERDICTS:
        print(f"  {report['verdicts'][verdict]:5d}  {verdict}")
    print(f"\noverture joins: {report['overture_joins']}")
    decisions = report["unfilled_decisions"]
    print(f"with no capital of ours: fill {decisions[capitals_mod.FILL]}, "
          f"dispute (by dissenting source) {decisions[capitals_mod.DISPUTE]}, "
          f"no agreement {decisions[capitals_mod.NO_AGREEMENT]}")

    disputed = capitals_mod.disputes(rows)
    if disputed:
        print(f"\n{len(disputed)} disagree with every source that has an answer:")
        for row in disputed[:25]:
            print(f"  {row.code:<12} ours={row.ours!r}  vs  {' | '.join(row.others)}")
        if len(disputed) > 25:
            print(f"  ... and {len(disputed) - 25} more")

    path = capitals_mod.write_report(rows, cfg.reports_dir)
    print(f"\nwrote {path}")
    return 0


def _report_coverage(cfg: RunConfig) -> int:
    """What is filled in the note-data master file, and what only claims to be.

    Reads nothing but the two files, so this works with no boundary data on disk. Exits
    non-zero when the status file claims more than the data supports - a declaration
    nothing can contradict would be a comment, not a record.
    """
    if not cfg.notes_file or not Path(cfg.notes_file).exists():
        print(f"no note data file at {cfg.notes_file}", file=sys.stderr)
        return 1

    rows = notedata.coverage(cfg.notes_file, cfg.status_file)
    if not rows:
        print("note data file is empty")
        return 0

    by_group: dict[str, list] = {}
    for r in rows:
        by_group.setdefault(r.group, []).append(r)

    print(f"{cfg.notes_file}\n")
    print(f"{'group':<14}{'filled':>9}{'decided':>9}{'cells':>9}   {'countries done':>14}")
    for group in notedata.FIELD_GROUPS:
        rs = by_group.get(group, [])
        cells = sum(r.cells for r in rs)
        if not cells:
            continue
        filled = sum(r.filled for r in rs)
        decided = sum(r.decided for r in rs)
        done = sum(1 for r in rs if r.complete)
        print(f"{group:<14}{filled:>9}{decided:>9}{cells:>9}   {done:>6} / {len(rs):<5}"
              f"  {100 * decided / cells:5.1f}%")

    declared = collections.Counter(r.declared for r in rows)
    print("\ndeclared status, country x group: " +
          ", ".join(f"{k}={declared[k]}" for k in notedata.STATUSES if declared[k]))

    ready = [r for r in rows if r.complete and r.declared == "todo"]
    if ready:
        print(f"\n{len(ready)} group(s) are fully decided but still declared 'todo' - "
              "mark them 'checked' once reviewed:")
        for r in sorted(ready, key=lambda r: (r.country, r.group))[:15]:
            print(f"   {r.country}.{r.group}")

    problems = notedata.status_problems(rows)
    if problems:
        print(f"\n{len(problems)} contradiction(s) between the status file and the data:",
              file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 2
    return 0


def _report_crosscheck(cfg: RunConfig) -> int:
    """Check the two derived text fields against Wikidata, and say nothing more.

    Read-only, like the crosswalk and the capitals report. `admin` is resolved from the
    parent code and `placeOri` comes from a dataset, so a disagreement here is either a
    dataset defect or a naming decision - and a naming decision belongs in the master file,
    not in a comparison.
    """
    from . import crosscheck as crosscheck_mod
    from . import wikidata as wikidata_mod

    store = BoundaryStore.from_config(cfg)
    records = {r.code: r for r in wikidata_mod.load_report(cfg.reports_dir)}
    if not records:
        print("no wikidata report - run `geo-deck --wikidata` first", file=sys.stderr)
        return 2

    alpha2 = store.alpha2_to_alpha3()
    try:
        entered = notedata.load(cfg.notes_file, alpha2)
    except notedata.NoteDataError:
        entered = notedata.EMPTY
    label_country = country_labeller(store, entered)

    level0 = sorted(store.level0_codes())
    print(f"collecting regions from {len(level0)} countries...")
    codes: list[RegionCode] = []
    for iso3 in level0:
        codes.append(codes_mod.parse_one(iso3, alpha2))
        try:
            codes += store.adm1_codes(iso3, store.subdivision_source(iso3))
        except (LookupError, RuntimeError, FileNotFoundError):
            continue

    notes: dict[str, tuple[str, str, str]] = {}
    for code in codes:
        try:
            record = store.record(code)
        except (LookupError, RuntimeError):
            continue
        row = entered.for_code(code.value) or {}
        # Exactly the expression the note build uses, not a second one that looks like it.
        # Deriving `admin` afresh here would report six Ivorian regions as `Cote d'Ivoire` and
        # four Swazi ones as `Swaziland` - the very defect `country_labeller` exists to fix.
        # The cards say `Ivory Coast` and `Eswatini`; such a report would be wrong, and a report
        # that invents disagreements is worse than no report.
        parent = record.sovereign_code if code.is_country else code.country
        notes[code.value] = (
            resolve_name(record, row),
            label_country(parent) or record.admin,
            row.get("placeOri") or record.name_native,
        )

    # Every name a country card answers to. This is what tells a parent that names another
    # *country* - a real disagreement about the sovereign - from one naming a tier below
    # it, which says nothing about `admin` at all.
    countries = {
        fold_tight(admin_label(notes[c][0])) for c in notes if "." not in c and "-" not in c
    }
    countries |= {fold_tight(notes[c][1]) for c in notes if notes[c][1]}
    countries.discard("")

    rows = crosscheck_mod.build(notes, records, countries)
    report = crosscheck_mod.summary(rows)
    print(f"\n{report['regions']} regions")
    for field in crosscheck_mod.FIELDS:
        print(f"\n  {field}")
        for verdict in crosscheck_mod.VERDICTS:
            count = report["verdicts"][field].get(verdict, 0)
            if count:
                print(f"    {count:5d}  {verdict}")

    # The point of running it, so they are printed rather than left in the file.
    for field in crosscheck_mod.FIELDS:
        interesting = [r for r in crosscheck_mod.actionable(rows, field)
                       if r.verdict != crosscheck_mod.FILLABLE]
        if not interesting:
            continue
        print(f"\n{len(interesting)} {field} row(s) needing a person:")
        for r in interesting[:40]:
            print(f"  [{r.verdict}] {r.code:<12} {r.name[:26]:<27} "
                  f"ours={r.ours[:28]!r}  wikidata={list(r.wikidata[:2])}")
        if len(interesting) > 40:
            print(f"  ... and {len(interesting) - 40} more")

    path = crosscheck_mod.write_report(rows, cfg.reports_dir)
    print(f"\nwrote {path}")
    return 0


def _fill_capitals(cfg: RunConfig, apply: bool) -> int:
    """Write `capitalEng` where at least two of Natural Earth, Wikidata and Overture agree and
    no source that answers names another (`capitals.decide`), and the sentinel where a region
    has no capital at all. A region in `capitals.WITHHELD` is left alone however well the
    sources agree.

    Writes only into empty cells, records every write in `imported.tsv`, and says why in
    `#why` - the same contract as `--fill-status`. Reads `reports/capitals.json` rather
    than recomputing, so the evidence behind a fill is a file somebody can open.
    """
    import csv
    import io as _io

    from . import capitals as capitals_mod

    rows_by_code = {}
    report = Path(cfg.reports_dir) / capitals_mod.REPORT_FILE
    if not report.exists():
        print("no capitals report - run `geo-deck --capitals` first", file=sys.stderr)
        return 2
    import json as _json

    for entry in _json.loads(report.read_text(encoding="utf-8"))["rows"]:
        rows_by_code[entry["code"]] = entry

    header, rows = notedata.read_table(cfg.notes_file)
    index = {row[0]: n for n, row in enumerate(rows) if row and row[0]}
    column = header.index("capitalEng")
    why_column = header.index(notedata.WHY_COLUMN) if notedata.WHY_COLUMN in header else None

    from . import evidence
    from . import overture as overture_mod
    from . import wikidata as wikidata_mod

    records = {r.code: r for r in wikidata_mod.load_report(cfg.reports_dir)}
    corrected = _join_corrections(cfg)
    hold = _hold_back(cfg)
    written: list[tuple[str, str]] = []
    counts = collections.Counter()
    overture_disputes: list = []
    withheld: list = []
    no_row = sorted(set(rows_by_code) - set(index))
    if no_row:
        counts["region with no row in the master file (seed it first)"] = len(no_row)
    for code, position in sorted(index.items()):
        entry = rows_by_code.get(code)
        if entry is None:
            continue
        row = rows[position]
        row += [""] * (len(header) - len(row))
        if row[column].strip():
            counts["already filled"] += 1
            continue

        reason = capitals_mod.NO_CAPITAL.get(code)
        if reason:
            value, why = notedata.SENTINEL, f"no capital to record: {reason}"
            counts["sentinel"] += 1
        else:
            report_row = capitals_mod.row_from_entry(entry)
            decision = report_row.decision
            if decision.outcome == capitals_mod.NO_AGREEMENT:
                counts["left alone: no two sources agree"] += 1
                continue
            if decision.outcome == capitals_mod.DISPUTE:
                label = "+".join(decision.dissenting) or "two pairs agree on different capitals"
                counts[f"dispute, left alone: {label}"] += 1
                if capitals_mod.OVERTURE in decision.dissenting:
                    overture_disputes.append((code, decision, entry))
                continue
            if code in capitals_mod.WITHHELD:
                counts["withheld by hand (capitals.WITHHELD)"] += 1
                withheld.append((code, decision))
                continue
            value = decision.value
            names = {capitals_mod.NATURAL_EARTH: "Natural Earth", capitals_mod.WIKIDATA: "Wikidata",
                     capitals_mod.OVERTURE: "Overture"}
            columns = {capitals_mod.NATURAL_EARTH: "natural_earth", capitals_mod.WIKIDATA: "wikidata",
                       capitals_mod.OVERTURE: "overture"}
            silent = [names[s] for s in capitals_mod.OUTSIDE
                      if s not in decision.agreeing and not entry.get(columns[s])]
            why = (f"{' and '.join(names[s] for s in decision.agreeing)} give this capital and no source "
                   f"that answers names another{' (' + ', '.join(silent) + ' silent)' if silent else ''}; "
                   "Natural Earth is matched positionally, Wikidata by code and Overture by code or "
                   "geometry, never by name. Spelling is "
                   f"{'Wikidata' if capitals_mod.WIKIDATA in decision.agreeing else 'Overture'}'s")
            quote = lambda values: " | ".join(evidence.quoted(n) for n in values) or "none"  # noqa: E731
            why += (f"; Natural Earth's populated place inside the polygon: {quote(entry.get('natural_earth') or ())}"
                    f"; Wikidata P36: {quote(entry.get('wikidata') or ())}"
                    f"; Overture {overture_mod.RELEASE} capital_division_ids: {quote(entry.get('overture') or ())}")
            if entry.get("overture"):
                why += (f" (capital division {' '.join(entry.get('overture_capital_ids') or ())} of region "
                        f"division {' '.join(entry.get('overture_ids') or ())}, joined {entry.get('overture_join')})")
            if decision.by_position:
                why += f"; {capitals_mod.position_evidence(decision, report_row.distances)}"
            if code in records:
                why += f"; {evidence.wikidata(records[code], corrected.get(code))}"
            counts["agree: " + "+".join(decision.agreeing)
                   + (" (Natural Earth by position)" if decision.by_position else "")] += 1

        if hold(code, "capitalEng"):
            continue
        row[column] = value
        if why_column is not None:
            existing = attribution.parse(row[why_column], notedata.ATTRIBUTABLE)
            existing["capitalEng"] = (f"{why}; filled by rule "
                                      f"{_today()}; nobody has checked it")
            row[why_column] = attribution.format(existing)
        rows[position] = row
        written.append((code, "capitalEng"))

    for name, count in counts.most_common():
        print(f"  {count:5d}  {name}")
    if overture_disputes:
        print(f"\n{len(overture_disputes)} where two sources agree and Overture names another:")
        for code, decision, entry in overture_disputes:
            print(f"  {code:<12} {decision.value!r} ({'+'.join(decision.agreeing)})  vs  "
                  f"Overture {' | '.join(entry.get('overture') or ())}")
    if withheld:
        print(f"\n{len(withheld)} withheld by hand: "
              + ", ".join(f"{code} {decision.value!r}" for code, decision in withheld))
    print(f"\n{len(written)} empty cells would be filled"
          f"{'' if apply else ' (dry run; pass --apply to write)'}")
    _print_held(hold)
    if not apply:
        return 0

    with safewrite.text_file(cfg.notes_file, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)

    record_path = Path(cfg.notes_file).with_name("imported.tsv")
    existing_pairs = set()
    if record_path.exists():
        _, existing_rows = notedata.read_table(record_path)
        existing_pairs = {(r[0], r[1]) for r in existing_rows if len(r) >= 2}
    with safewrite.text_file(record_path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(["code", "field"])
        writer.writerows(sorted(existing_pairs | set(written)))

    from .geosiwk import update_status

    touched = update_status(cfg.status_file, sorted(existing_pairs | set(written)))
    print(f"wrote {cfg.notes_file}, {record_path} and {cfg.status_file} "
          f"({touched} country x group declarations marked imported)")
    return 0


def _report_name_types(cfg: RunConfig) -> int:
    """Build the candidate list for the naming policy's unit-type rule, and write nothing.

    Its own command and read-only. Which English names conventionally carry their type is a
    decision per row, and the master file is where decisions live - this only assembles the
    evidence in a form a person can rule on in a spreadsheet.
    """
    from . import crosswalk as crosswalk_mod
    from . import nametypes as nametypes_mod

    store = BoundaryStore.from_config(cfg)
    alpha2 = store.alpha2_to_alpha3()
    try:
        entered = notedata.load(cfg.notes_file, alpha2)
    except notedata.NoteDataError:
        entered = notedata.EMPTY
    types = notedata.load_types(cfg.types_file)

    candidates = nametypes_mod.candidates_from(store.admin1_ne_all())
    print(f"{len(candidates)} Natural Earth rows name the type in their English column")

    # Our level-1 units, and the ISO 3166-2 code each can be reached by. Only the
    # crosswalk's bidirectional matches: a tier mismatch would hand one unit's name to
    # another, which is the failure this project keeps catching.
    try:
        keys = crosswalk_mod.join_keys(crosswalk_mod.load_report(cfg.reports_dir))
    except FileNotFoundError:
        print("no crosswalk report yet - run `geo-deck --crosswalk` first", file=sys.stderr)
        return 2

    reachable: dict[str, tuple[str, str]] = {}
    for iso3 in sorted(store.level0_codes()):
        try:
            children = store.adm1_codes(iso3, store.subdivision_source(iso3))
        except (LookupError, RuntimeError, FileNotFoundError):
            continue
        for child in children:
            if child.value in candidates:
                reachable[child.value] = (child.value, "direct")
            elif keys.get(child.value) in candidates:
                reachable[child.value] = (keys[child.value], "crosswalk")

    rows = []
    for our_code, (iso_code, how) in sorted(reachable.items()):
        _, english, type_word, country = candidates[iso_code]
        try:
            record = store.record(codes_mod.parse_one(our_code, alpha2))
        except (LookupError, ValueError):
            continue
        typed = entered.for_code(our_code) or {}
        current = resolve_name(record, typed)
        rows.append(nametypes_mod.Candidate(
            code=our_code,
            country=country or record.sovereign_code,
            current=current,
            proposed=english,
            type_word=type_word,
            category=record.category.lower(),
            reached_by=how,
            flags=nametypes_mod.flags_for(current, english, type_word,
                                          record.category.lower(), types,
                                          bool(typed.get("placeEng"))),
        ))

    reached = {v[0] for v in reachable.values()}
    unreachable = [candidates[c][3] for c in candidates if c not in reached]

    report = nametypes_mod.summary(rows)
    print(f"\n{report['candidates']} reachable  ({report['clean']} clean, "
          f"{report['flagged']} needing a second look)")
    print(f"  reached by: {report['reached_by']}")
    print(f"  by country: {report['by_country']}")
    print(f"  type words: {report['by_type']}")

    counted = collections.Counter(unreachable)
    print(f"\n{len(unreachable)} candidate(s) this project cannot reach by code: "
          f"{dict(counted.most_common())}")

    flagged = [r for r in rows if not r.clean]
    if flagged:
        print(f"\n{len(flagged)} flagged:")
        for row in flagged[:40]:
            print(f"  {row.code:<12} {row.current[:24]:<25} -> {row.proposed[:28]:<29} "
                  f"{'; '.join(row.flags)}")
        if len(flagged) > 40:
            print(f"  ... and {len(flagged) - 40} more")

    json_path, tsv_path = nametypes_mod.write_report(rows, unreachable, cfg.reports_dir)
    print(f"\nwrote {json_path}\n      {tsv_path}")
    return 0


def _report_questions(cfg: RunConfig, apply: bool) -> int:
    """Gather every open question the reports raise into one file a ruling sticks in.

    Reads the reports rather than recomputing: `--capitals`, `--crosscheck` and
    `--name-types` each already measure their own disagreements, and running them is
    minutes of I/O this does not need. A missing report contributes nothing and says so.

    **A report only speaks for its own questions.** Each section registers its source
    here as it reads its report, and the merge may rewrite - and mark "no longer raised" -
    only the rows those sources own. Everything else in the file, the ~350 questions written
    by the offline readings and the hand fills, passes through untouched. A report that is not
    on disk registers nothing, so an absent report cannot retire its own questions either.
    """
    import collections as _collections
    import json as _json

    from . import capitals as capitals_mod
    from . import crosscheck as crosscheck_mod
    from . import nametypes as nametypes_mod
    from . import questions as questions_mod

    today = _today()
    reports = Path(cfg.reports_dir)
    path = Path(cfg.notes_file).with_name(questions_mod.FILE)
    raised: list[questions_mod.Question] = []
    missing: list[str] = []
    gathered: set[str] = set()
    stale: list[str] = []

    def gather(source: str, report: Path) -> None:
        """Register a source as this run's to speak for, and flag a report older than the file.

        Age is mtime and nothing cleverer: a report written before the questions file was last
        edited was measured against values that have since moved, so its candidates may be
        stale and its questions already answered. Reported, never acted on.
        """
        gathered.add(source)
        if path.exists() and report.stat().st_mtime < path.stat().st_mtime:
            stale.append(f"{report.name} ({source})")

    def read(name, source):
        report = reports / name
        if not report.exists():
            missing.append(name)
            return None
        gather(source, report)
        return _json.loads(report.read_text(encoding="utf-8"))

    # --- capitals: ours and a source disagree, or two sources disagree with each other ---
    payload = read(capitals_mod.REPORT_FILE, "capitals")
    for entry in (payload or {}).get("rows", []):
        verdict = entry.get("verdict")
        others = (list(entry.get("natural_earth") or ()) + list(entry.get("wikidata") or ())
                  + list(entry.get("overture") or ()))
        if verdict == capitals_mod.FILLABLE and entry["code"] in capitals_mod.WITHHELD:
            raised.append(questions_mod.Question(
                code=entry["code"], field="capitalEng",
                question=f"withheld from the capital fill: {capitals_mod.WITHHELD[entry['code']]}",
                candidates=tuple(others), source="capitals", opened=today))
        elif verdict == capitals_mod.DISPUTED:
            raised.append(questions_mod.Question(
                code=entry["code"], field="capitalEng",
                question="our capital disagrees with every source that has one",
                candidates=tuple([entry.get("ours", "")] + others),
                source="capitals", opened=today))
        elif verdict == capitals_mod.FILLABLE and len(others) > 1:
            folded = {f for value in others for f in capitals_mod.comparable(value)}
            if len(folded) > 1:
                raised.append(questions_mod.Question(
                    code=entry["code"], field="capitalEng",
                    question="we have no capital and the sources do not agree on one",
                    candidates=tuple(others), source="capitals", opened=today))

    # --- crosscheck: placeOri and admin against Wikidata -------------------------------
    payload = read(crosscheck_mod.REPORT_FILE, "crosscheck")
    for row in (payload or {}).get("rows", []):
        if row.get("verdict") != crosscheck_mod.DISPUTED:
            continue
        raised.append(questions_mod.Question(
            code=row["code"], field=row["field"],
            question=f"ours disagrees with Wikidata on {row['field']}",
            candidates=tuple([row.get("ours", "")] + list(row.get("wikidata") or ())),
            source="crosscheck", opened=today))

    # --- language: what P37 offers but cannot settle -----------------------------------
    # Recomputed rather than read, because there is no report file for it: the verdict is
    # cheap and depends on the master file, which the other reports do not.
    from . import language as language_mod
    from . import wikidata as wikidata_mod

    records = {r.code: tuple(r.language) for r in wikidata_mod.load_report(reports)}
    if records:
        # Its report is Wikidata's: no P37 pull, no language questions, and none of the file's
        # `language` rows are this run's to retire.
        gather("language", reports / wikidata_mod.REPORT_FILE)
        header, note_rows = notedata.read_table(cfg.notes_file)
        at = {name: header.index(name) for name in ("code", "language", "placeOri")
              if name in header}

        def cell(row, name):
            i = at.get(name)
            return row[i].strip() if i is not None and i < len(row) else ""

        index = {cell(r, "code"): r for r in note_rows if r and cell(r, "code")}
        ours = {c: cell(r, "language") for c, r in index.items()}
        natives = {c: cell(r, "placeOri") for c, r in index.items()}
        state = language_mod.country_state(index, ours, records, natives,
                                           notedata.country_of)
        asked = {
            language_mod.AMBIGUOUS: "Wikidata gives several official languages; which one "
                                    "the native name is in is a fact about the name",
            language_mod.CONTESTED: "we and Wikidata already disagree about the language "
                                    "somewhere in this country",
            language_mod.UNTESTED: "Wikidata gives one language and nothing here can check "
                                   "it, but this row has a native name",
        }
        for code in sorted(index):
            got = language_mod.verdict(code, ours, records, state, notedata.country_of,
                                       natives)
            if got in asked:
                raised.append(questions_mod.Question(
                    code=code, field="language", question=asked[got],
                    candidates=records[code], source="language", opened=today))

    # --- flags and emblems: regions left with nothing trusted --------------------------
    # Only a gap is a question. A 1990 flag set aside beside the chosen current one is
    # history; a region whose every candidate was set aside is a place a wrong exclusion
    # would otherwise leave a card with no flag and nobody the wiser.
    from . import commons as commons_mod

    payload = read(commons_mod.REPORT_FILE, "commons")
    if payload:
        decided = [commons_mod.Candidate(**{k: r.get(k, "") for k in
                                            ("code", "role", "filename", "set_aside", "detail")})
                   for r in payload.get("rows", [])]
        for code, role, items in commons_mod.gaps(decided):
            reasons = "; ".join(dict.fromkeys(
                f"{c.set_aside} ({c.detail})" if c.detail else c.set_aside for c in items))
            raised.append(questions_mod.Question(
                code=code, field=commons_mod.ROLE_FIELD[role],
                question=f"no current {'flag' if role == 'flag' else 'emblem'} could be "
                         f"trusted: {reasons}",
                candidates=tuple(c.filename for c in items),
                source="commons", opened=today))

    # --- the infobox comparison ---------------------------------------------------------
    # A disagreement is a question whatever the images showed, because below the removal line
    # the image score cannot tell one design in two files from two different ones. A gap the
    # infobox can fill *enriches* the commons gap question for that cell rather than raising a
    # second one - questions.tsv holds one question per cell, and the second would overwrite
    # the evidence of the first.
    from . import infobox as infobox_mod

    from . import commons as commons_mod

    if (reports / infobox_mod.REPORT_FILE).exists():
        gather("infobox", reports / infobox_mod.REPORT_FILE)
    else:
        missing.append(infobox_mod.REPORT_FILE)
    compared = infobox_mod.load_report(reports)
    # A cell a person chose a file for is settled: the infobox disagreeing is why they chose.
    chosen = commons_mod.load_choices(Path(cfg.notes_file).with_name(commons_mod.CHOICES_FILE))
    by_key = {q.key: n for n, q in enumerate(raised)}
    for c in compared:
        field = infobox_mod.ROLE_FIELD[c.role]
        if (c.code, c.role) in chosen:
            continue
        if c.verdict == infobox_mod.DISAGREE:
            state = ("the images plainly differ" if c.clearly_different
                     else "the images may be one design in two files")
            score_text = f"image difference {c.score}" if c.score is not None else "images not compared"
            raised.append(questions_mod.Question(
                code=c.code, field=field,
                question=(f"English Wikipedia's infobox shows a different file ({score_text}; "
                          f"{state}, which is not proof ours is wrong: civil and state flags, lesser and greater "
                          f"arms differ too). Candidates: ours, then the infobox's. Rule `reject` to "
                          f"remove ours"),
                candidates=(c.ours, c.infobox), source="infobox", opened=today))
        elif c.verdict in (infobox_mod.OFFERS_NEW, infobox_mod.OFFERS_REJECTED):
            hint = ("the infobox shows the very file that was set aside"
                    if c.verdict == infobox_mod.OFFERS_REJECTED
                    else "the infobox offers a file Wikidata did not name")
            n = by_key.get((c.code, field))
            if n is None:
                raised.append(questions_mod.Question(
                    code=c.code, field=field, question=hint, candidates=(c.infobox,),
                    source="infobox", opened=today))
            else:
                old = raised[n]
                raised[n] = questions_mod.Question(
                    code=old.code, field=old.field, question=f"{old.question}; {hint}",
                    candidates=tuple(dict.fromkeys(old.candidates + (c.infobox,))),
                    source=f"{old.source}+infobox", opened=old.opened)

    # --- imported images that may be outdated ----------------------------------------
    from . import outdated as outdated_mod

    if (reports / outdated_mod.REPORT_FILE).exists():
        gather("outdated", reports / outdated_mod.REPORT_FILE)
    else:
        missing.append(outdated_mod.REPORT_FILE)
    by_key = {q.key: n for n, q in enumerate(raised)}
    for c in outdated_mod.load_report(reports):
        n = by_key.get((c.code, c.field))
        text = outdated_mod.question(c)
        if n is None:
            raised.append(questions_mod.Question(code=c.code, field=c.field, question=text,
                                                 candidates=(c.source, c.current),
                                                 source="outdated", opened=today))
        else:
            old = raised[n]
            raised[n] = questions_mod.Question(
                code=old.code, field=old.field, question=f"{old.question}; {text}",
                candidates=tuple(dict.fromkeys(old.candidates + (c.source, c.current))),
                source=f"{old.source}+outdated", opened=old.opened)

    # --- name types: the flagged candidates -------------------------------------------
    payload = read(nametypes_mod.REPORT_FILE, "name-types")
    for row in (payload or {}).get("rows", []):
        if not row.get("flags"):
            continue
        raised.append(questions_mod.Question(
            code=row["code"], field="placeEng",
            question="; ".join(row["flags"]),
            candidates=(row.get("current", ""), row.get("proposed", "")),
            source="name-types", opened=today))

    # --- English names: what `--fill-english` found and could not settle -----------------
    # One question per cell, so a name-types question on the same placeEng is enriched rather
    # than overwritten, as the infobox and outdated sections do.
    from . import english as english_mod

    by_key = {q.key: n for n, q in enumerate(raised)}
    english_report = english_mod.load_report(reports)
    if english_report:
        gather("english", reports / english_mod.REPORT_FILE)
    for row in english_report.get("rows", []):
        text = english_mod.ASKED.get(row.get("verdict"))
        if not text:
            continue
        text = f"{text} ({row['detail']})" if row.get("detail") else text
        candidates = tuple(dict.fromkeys(c for c in (row.get("ours", ""), row.get("wikidata", ""),
                                                     row.get("overture", ""), row.get("title", "")) if c))
        n = by_key.get((row["code"], "placeEng"))
        if n is None:
            raised.append(questions_mod.Question(code=row["code"], field="placeEng", question=text,
                                                 candidates=candidates, source="english", opened=today))
        else:
            old = raised[n]
            raised[n] = questions_mod.Question(
                code=old.code, field=old.field, question=f"{old.question}; {text}",
                candidates=tuple(dict.fromkeys(old.candidates + candidates)),
                source=f"{old.source}+english", opened=old.opened)
    if not english_report:
        missing.append(english_mod.REPORT_FILE)

    try:
        existing = questions_mod.load(path)
    except questions_mod.QuestionsError as exc:
        for problem in exc.problems:
            print(f"  {problem}", file=sys.stderr)
        return 2

    merged = questions_mod.merge(existing, raised, today, gathered=gathered)
    report = questions_mod.summary(merged)
    if missing:
        print(f"no report yet for: {', '.join(missing)} - those raise nothing, and cannot "
              f"retire their own questions either")
    if stale:
        print(f"older than {path.name}, so measured against values that have since moved: "
              f"{', '.join(sorted(stale))}")
    print(f"\n{len(raised)} question(s) raised by the reports")
    ungathered = sorted(set(questions_mod.GATHERED_SOURCES) - gathered)
    print(f"gathered, and so this run's to rewrite: {', '.join(sorted(gathered)) or 'nothing'}"
          + (f" (not gathered: {', '.join(ungathered)})" if ungathered else ""))

    # What the merge would do, by the source of the row it does it to. Every source here must
    # be one this run gathered, or a `+` form of gathered sources being enriched onto a row it
    # does not own - that is the whole of the rule that a report speaks only for its own questions, and this is
    # where it is visible before --apply.
    moved = questions_mod.changes(existing, merged)
    added = sum(1 for old, _ in moved if old is None)
    retired = sum(1 for old, new in moved
                  if old is not None and questions_mod.GONE in new.note
                  and questions_mod.GONE not in old.note)
    touched = _collections.Counter(old.source for old, _ in moved if old is not None)
    print(f"{len(moved)} row(s) would change: {added} new, {retired} marked {questions_mod.GONE!r}, "
          f"{len(moved) - added - retired} refreshed")
    if touched:
        print(f"  of rows that existed, by their source: {dict(touched.most_common())}")
    untouchable = sorted({s for s in touched if not questions_mod.owns(s, gathered)})
    if untouchable:
        print(f"  enriched rather than overwritten (not this run's sources): "
              f"{', '.join(untouchable)}")
    print(f"{report['questions']} in the file: {report['open']} open, "
          f"{report['settled']} settled")
    print(f"  by source:  {report['by_source']}")
    print(f"  by field:   {report['by_field']}")
    print(f"  by verdict: {report['by_verdict']}")

    if not apply:
        print(f"\ndry run; pass --apply to write {path}")
        return 0
    questions_mod.write(path, merged)
    print(f"\nwrote {path}")
    return 0


def _fill_capital_native(cfg: RunConfig, apply: bool) -> int:
    """Write `capitalOri` where every gate in :mod:`src.capital_native` passes.

    Candidates are rows with a `capitalEng` (not the sentinel) and an empty `capitalOri`. Reads
    `reports/capitals.json` for the Overture capital divisions, `reports/crosscheck.json` for each
    region's emitted `placeOri` (the country's script) and `reports/wikidata.json` for the region
    items, then pulls the P36 capitals and their labels. Never overwrites a non-empty cell.
    """
    import csv
    import io as _io
    import json as _json

    from . import capital_native as cn
    from . import evidence
    from . import native as native_mod
    from . import overture as overture_mod
    from . import wikidata as wikidata_mod

    reports = Path(cfg.reports_dir)
    for name, command in (("capitals.json", "--capitals"), ("crosscheck.json", "--crosscheck"),
                          ("wikidata.json", "--wikidata")):
        if not (reports / name).exists():
            print(f"no {name} - run `geo-deck {command}` first", file=sys.stderr)
            return 2
    entries = {e["code"]: e for e in _json.loads((reports / "capitals.json").read_text(encoding="utf-8"))["rows"]}
    natives = {r["code"]: r["ours"] for r in _json.loads((reports / "crosscheck.json").read_text(encoding="utf-8"))["rows"]
               if r["field"] == "placeOri"}
    records = {r.code: r for r in wikidata_mod.load_report(cfg.reports_dir)}
    corrected = _join_corrections(cfg)

    header, rows = notedata.read_table(cfg.notes_file)
    rows = [row + [""] * (len(header) - len(row)) for row in rows]
    index = {row[0]: n for n, row in enumerate(rows) if row and row[0]}
    eng, column, lang_column = header.index("capitalEng"), header.index("capitalOri"), header.index("language")
    why_column = header.index(notedata.WHY_COLUMN) if notedata.WHY_COLUMN in header else None
    before = sum(1 for row in rows if row[0] and row[column].strip())
    candidates = {row[0]: (row[eng].strip(), row[lang_column]) for row in rows
                  if row[0] and row[eng].strip() and row[eng].strip() != notedata.SENTINEL and not row[column].strip()}
    terms = notedata.load_types(cfg.types_file)
    words = native_mod.english_types([t.english for t in terms.values()]
                                     + [t.qualifier for t in terms.values()]) | native_mod.NAME_WORDS

    print(f"{len(candidates)} rows with a capital and no capitalOri; reading the capitals' labels from Wikidata...")
    decided, verdicts, extra = cn.plan(candidates, entries, records, natives,
                                       {row[0]: row[lang_column] for row in rows if row[0]},
                                       notedata.country_of, requests_session(), english_words=words)
    report = cn.write_report(decided, reports, extra)

    written: list[tuple[str, str]] = []
    hold = _hold_back(cfg)
    for d in decided:
        v = verdicts[d["code"]]
        if v.verdict != cn.FILL or d["code"] not in index:
            continue
        row = rows[index[d["code"]]]
        if row[column].strip() or hold(d["code"], "capitalOri"):
            continue
        row[column] = v.value
        if why_column is not None:
            record = records.get(d["code"])
            joined = f"; region {evidence.wikidata(record, corrected.get(d['code']))}" if record else ""
            existing = attribution.parse(row[why_column], notedata.ATTRIBUTABLE)
            existing["capitalOri"] = (
                f"{cn.WHY}; {cn.cite(v, overture_mod.RELEASE)}; language {', '.join(d['languages'])} from "
                f"{d['language_from']}, script {d['script']} from {d['script_from']}{joined}; "
                f"filled by rule {_today()}; nobody has checked it")
            row[why_column] = attribution.format(existing)
        written.append((d["code"], "capitalOri"))

    tally = collections.Counter(d["verdict"] for d in decided)
    for name in cn.VERDICTS:
        if tally[name]:
            examples = ", ".join(f"{d['code']} {d['capitalEng']}" + (f" ({d['detail']})" if d["detail"] else "")
                                 for d in decided if d["verdict"] == name)[:160]
            print(f"  {tally[name]:5d}  {name:34} {'' if name == cn.FILL else examples}")
    print(f"type words learned: {extra['type_words_learned']}")
    print(f"endings withheld where both sources carry them: {extra['endings_shared']}")
    print(f"\ncapitalOri filled: {before} -> {before + len(written)} of {sum(1 for r in rows if r[0])}")
    print(f"{len(written)} empty cells would be filled"
          f"{'' if apply else ' (dry run; pass --apply to write)'}; every verdict in {report}")
    _print_held(hold)
    if not apply:
        return 0

    with safewrite.text_file(cfg.notes_file, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    record_path = Path(cfg.notes_file).with_name("imported.tsv")
    existing_pairs = set()
    if record_path.exists():
        _, existing_rows = notedata.read_table(record_path)
        existing_pairs = {(r[0], r[1]) for r in existing_rows if len(r) >= 2}
    with safewrite.text_file(record_path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(["code", "field"])
        writer.writerows(sorted(existing_pairs | set(written)))

    from .geosiwk import update_status

    touched = update_status(cfg.status_file, sorted(existing_pairs | set(written)))
    print(f"wrote {cfg.notes_file}, {record_path} and {cfg.status_file} "
          f"({touched} country x group declarations marked imported)")
    return 0


_IPA_LABEL = None


def _ipa_parts(cell: str) -> list[tuple[str, str]]:
    """``[(label, transcription)]`` of an IPA cell; one ``("", cell)`` where it carries no label."""
    import re

    global _IPA_LABEL
    if _IPA_LABEL is None:
        _IPA_LABEL = re.compile(r"(?:^|\s+-\s+)([^\[\]/:]+?)\s+:\s+")
    found = list(_IPA_LABEL.finditer(cell))
    if not found or found[0].start() != 0:
        return [("", cell.strip())]
    return [(m.group(1).strip(), cell[m.end():(found[k + 1].start() if k + 1 < len(found) else len(cell))].strip())
            for k, m in enumerate(found)]


def _stored_wiktionary_ipa() -> dict[str, set[str]]:
    """``title -> {language sections}`` of every stored Wiktionary entry that renders a transcription:
    a name one of these pronounces is the reading's to fill from its source, never a rule's."""
    import csv
    import json as _json

    from . import wikipedia as wikipedia_mod
    from . import wiktionary as wiktionary_mod

    index = Path(wikipedia_mod.DEST) / wiktionary_mod.INDEX_FILE
    out: dict[str, set[str]] = collections.defaultdict(set)
    if not index.exists():
        return out
    with index.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            path = Path(wikipedia_mod.DEST) / (row.get("file") or "")
            if row.get("status") not in ("stored", "reused") or not row.get("file") or not path.exists():
                continue
            rendered = _json.loads(path.read_text(encoding="utf-8")).get("rendered", "")
            for head, _ in wiktionary_mod.pronunciation_lines(rendered):
                out[row["title"]].add(head)
    return out


def _fill_ipa_derived(cfg: RunConfig, apply: bool) -> int:
    """Write rule-derived IPA (:mod:`src.g2p`, adopted 2026-10-19 by Jens Nordmark (@nordmarj)).

    Only an empty `placeIPA` / `capitalIPA`, or the missing half of a labelled bilingual one, and only
    for a native-name half in Spanish, Macedonian, Azerbaijani or Swahili that the language's guard
    accepts. Left alone, and counted: a name a stored Wiktionary entry pronounces in that language (the
    reading's to source; not an entry the cell's own none-found cites, `wiktionary.refused_titles`), a
    name the row's other field shares where that field's IPA is filled (the shared-name rule copies it),
    and a cell an open question sits on. Phonemic, in slashes; the `#why` says it is derived,
    `imported.tsv` records it, and a sourced IPA replaces it.
    """
    import csv

    from . import g2p
    from . import wikipedia as wikipedia_mod
    from . import wiktionary as wiktionary_mod

    header, rows = notedata.read_table(cfg.notes_file)
    rows = [row + [""] * (len(header) - len(row)) for row in rows]
    col = {name: header.index(name) for name in ("placeIPA", "capitalIPA", "placeOri", "capitalOri", "language")}
    why_column = header.index(notedata.WHY_COLUMN)
    stored = _stored_wiktionary_ipa()
    if not stored:
        print("no stored Wiktionary entries found - run `python -m src.wiktionary --pull` first", file=sys.stderr)
        return 2
    titles = wiktionary_mod.index_titles()
    hold = _hold_back(cfg)
    source_of = {"placeIPA": "placeOri", "capitalIPA": "capitalOri"}
    other = {"placeIPA": "capitalIPA", "capitalIPA": "placeIPA"}
    written: list[tuple[str, str]] = []
    tally: collections.Counter = collections.Counter()
    samples: dict[str, list[str]] = collections.defaultdict(list)
    refused: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)

    for row in rows:
        code = row[0].strip() if row else ""
        if not code:
            continue
        country = notedata.country_of(code)
        languages = wikipedia_mod.split_languages(row[col["language"]])
        before = {f: row[col[f]].strip() for f in ("placeIPA", "capitalIPA")}   # this run's writes are no source
        for field in ("placeIPA", "capitalIPA"):
            native = row[col[source_of[field]]].strip()
            cell = row[col[field]].strip()
            if not native or native == notedata.SENTINEL or cell == notedata.SENTINEL:
                continue
            halves = wiktionary_mod.halves(native, row[col["language"]])
            parts = _ipa_parts(cell) if cell else []
            if cell and parts[0][0] == "":
                continue                                    # filled, unlabelled: nothing missing
            have = {label for label, _ in parts}
            new: list[tuple[str, str]] = []                 # (label, derived)
            for half, langs in halves:
                ours = [l for l in langs if l in g2p.LANGUAGES]
                if not ours:
                    continue
                lang = ours[0]
                if lang in have:
                    continue
                spoken = g2p.without_type_word(lang, half)
                not_this = wiktionary_mod.refused_titles(row[why_column], field, titles)
                pronounced = set().union(*(stored.get(t, set()) for t in {half, spoken} - not_this))
                if lang in pronounced:
                    tally[f"{lang}: left for the reading, a stored Wiktionary entry pronounces it"] += 1
                    continue
                twin = row[col[source_of[other[field]]]].strip()
                if twin and before[other[field]] and \
                        any(spoken == g2p.without_type_word(lang, t) for t, _ in wiktionary_mod.halves(twin, row[col["language"]])):
                    tally[f"{lang}: left, the row's other field shares the name and has an IPA"] += 1
                    continue
                why_not = g2p.refusal(lang, spoken, country)
                if why_not:
                    refused[lang][why_not] += 1
                    continue
                non_english = [l for l in languages if l != "English"]
                label = "" if (len(halves) == 1 and non_english == [lang] and not cell) else lang
                new.append((label, g2p.derive(lang, half, country), lang, half != spoken))
            if not new:
                continue
            if hold(code, field):
                continue
            if not cell and len(new) == 1 and new[0][0] == "":
                value = new[0][1]
            else:
                labelled = [(label, ipa) for label, ipa in parts] + [(n[0] or n[2], n[1]) for n in new]
                order = {l: k for k, l in enumerate(languages)}
                labelled.sort(key=lambda p: order.get(p[0].split(" / ")[0], len(order)))
                value = " - ".join(f"{label} : {ipa}" for label, ipa in labelled)
            row[col[field]] = value
            entries = attribution.parse(row[why_column], notedata.ATTRIBUTABLE)
            for _, ipa, lang, dropped in new:
                rate, n = g2p.MEASURED[lang]
                half_note = f"the {lang} half " if (cell or len(new) > 1 or new[0][0]) else ""
                text = (f"{half_note}derived by rule 2026-10-19 from {source_of[field]}, no source pronounces it: "
                        f"the {lang} spelling-to-sound rules, measured {rate} exact on {n} sourced names; a sourced IPA replaces "
                        f"it (adopted 2026-10-19)"
                        + ("; the type word the card keeps is not pronounced (ruled 2026-09-15)" if dropped else ""))
                entries[field] = f"{entries[field]}; {text}" if entries.get(field) else text
                tally[f"{lang}: derived"] += 1
                if len(samples[lang]) < 12:
                    samples[lang].append(f"{code} {field} {native} -> {value}")
            row[why_column] = attribution.format(entries)
            written.append((code, field))

    for key in sorted(tally):
        print(f"  {tally[key]:5d}  {key}")
    for lang in sorted(refused):
        for why_not, n in refused[lang].most_common():
            print(f"  {n:5d}  {lang}: refused by the guard - {why_not}")
    for lang in sorted(samples):
        print(f"\n{lang}:")
        for line in samples[lang]:
            print(f"  {line}")
    print(f"\n{len(written)} cells would be written{'' if apply else ' (dry run; pass --apply to write)'}")
    _print_held(hold)
    if not apply:
        return 0

    with safewrite.text_file(cfg.notes_file, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    record_path = Path(cfg.notes_file).with_name("imported.tsv")
    existing_pairs = set()
    if record_path.exists():
        _, existing_rows = notedata.read_table(record_path)
        existing_pairs = {(r[0], r[1]) for r in existing_rows if len(r) >= 2}
    with safewrite.text_file(record_path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(["code", "field"])
        writer.writerows(sorted(existing_pairs | set(written)))

    from .geosiwk import update_status

    touched = update_status(cfg.status_file, sorted(existing_pairs | set(written)))
    print(f"wrote {cfg.notes_file}, {record_path} and {cfg.status_file} "
          f"({touched} country x group declarations marked imported)")
    return 0


def _fill_ipa_joined(cfg: RunConfig, apply: bool, today: str | None = None) -> int:
    """Write IPA joined word by word (:mod:`src.wikipron`; ruled 2026-10-18 and 2026-10-20 by Jens
    Nordmark (@nordmarj)): WikiPron finds the headwords, and each word is cited through its stored
    English Wiktionary entry, whose line for the card's language (and variety: the UK line for
    English) must give the transcription WikiPron lists. Only an empty `placeIPA` / `capitalIPA` or the
    missing half of a labelled one, only where every word of the half is confirmed, through
    `questions.HoldBack`; `imported.tsv` records it, never checked. The entries must be stored first:
    `python -m src.wikipron --store-words --apply`."""
    import csv
    import datetime as dt

    from . import wikipron

    today = today or dt.date.today().isoformat()
    header, rows = notedata.read_table(cfg.notes_file)
    rows = [row + [""] * (len(header) - len(row)) for row in rows]
    why_column = header.index(notedata.WHY_COLUMN)
    dicts = [dict(zip(header, row)) | {"code": row[0].strip()} for row in rows if row and row[0].strip()]
    halves, _ = wikipron.halves_to_join(dicts, stored_whole=wikipron.stored_whole_names())
    wikipron.confirm_halves(halves)
    writes = wikipron.plan_fill(dicts, halves, today)
    hold = _hold_back(cfg)
    index = {row[0].strip(): row for row in rows if row and row[0].strip()}
    col = {name: header.index(name) for name in ("placeIPA", "capitalIPA")}
    written: list[tuple[str, str]] = []
    tally: collections.Counter = collections.Counter()
    samples: dict[str, list[str]] = collections.defaultdict(list)
    for w in writes:
        if hold(w.code, w.field):
            continue
        row = index[w.code]
        row[col[w.field]] = w.value
        entries = attribution.parse(row[why_column], notedata.ATTRIBUTABLE)
        for text in w.whys:
            entries[w.field] = f"{entries[w.field]}; {text}" if entries.get(w.field) else text
        row[why_column] = attribution.format(entries)
        written.append((w.code, w.field))
        for h in w.halves:
            tally[f"{h.language}: joined"] += 1
            samples[h.language].append(
                f"{w.code} {w.field} {h.half} -> {w.value}   [" + " + ".join(
                    f"{x.word}{'' if x.headword_is_word() else '=' + x.confirmed.headword} {x.confirmed.ipa}"
                    + ("" if x.confirmed.variety in ("", "UK") else f" ({x.confirmed.variety})") for x in h.words) + "]")
    refused: collections.Counter = collections.Counter()
    for h in halves:
        if h.refused:
            continue
        for x in h.words:
            if not x.confirmed and x.why_not and x.why_not != "not in WikiPron":
                refused[(h.language, x.word, x.why_not)] += 1
    for key in sorted(tally):
        print(f"  {tally[key]:5d}  {key}")
    for lang in sorted(samples):
        print(f"\n{lang}:")
        for line in samples[lang]:
            print(f"  {line}")
    if refused:
        print("\nwords refused - a homograph, or the stored entry does not confirm WikiPron (their halves not written):")
        for (lang, word, why), n in sorted(refused.items()):
            print(f"  {lang} {word} x{n}: {why}")
    print(f"\n{len(written)} cells would be written{'' if apply else ' (dry run; pass --apply to write)'}")
    _print_held(hold)
    if not apply:
        return 0

    with safewrite.text_file(cfg.notes_file, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    record_path = Path(cfg.notes_file).with_name("imported.tsv")
    existing_pairs = set()
    if record_path.exists():
        _, existing_rows = notedata.read_table(record_path)
        existing_pairs = {(r[0], r[1]) for r in existing_rows if len(r) >= 2}
    with safewrite.text_file(record_path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(["code", "field"])
        writer.writerows(sorted(existing_pairs | set(written)))

    from .geosiwk import update_status

    touched = update_status(cfg.status_file, sorted(existing_pairs | set(written)))
    print(f"wrote {cfg.notes_file}, {record_path} and {cfg.status_file} "
          f"({touched} country x group declarations marked imported)")
    return 0


def _fill_capital_coord(cfg: RunConfig, apply: bool) -> int:
    """Write `capitalCoord` from R1's decided points (:mod:`src.capitalcoord`): every city the card's
    `capitalEng` names must have an `outcome` `point` row in `capital_points.tsv`, `-` where
    `capitalEng` is `-`. Only an empty cell; a cell with an open `capitalPoint` question is held back.
    The column is appended to the master file where it is not there yet."""
    import csv

    from . import capitalcoord, capitalpick

    try:
        table = capitalpick.load(capitalpick.table_path(Path(cfg.notes_file)))
    except capitalpick.CapitalPointsError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    by_code: dict[str, dict[str, dict[str, str]]] = {}
    for (code, city), row in table.items():
        by_code.setdefault(code, {})[city] = row

    header, rows = notedata.read_table(cfg.notes_file)
    if capitalcoord.FIELD not in header:
        header = header + [capitalcoord.FIELD]
    rows = [row + [""] * (len(header) - len(row)) for row in rows]
    column = header.index(capitalcoord.FIELD)
    eng = header.index("capitalEng")
    why_column = header.index(notedata.WHY_COLUMN) if notedata.WHY_COLUMN in header else None
    before = sum(1 for row in rows if row[0] and row[column].strip())

    hold = _hold_back(cfg)
    today = _today()
    written: list[tuple[str, str]] = []
    tally: collections.Counter = collections.Counter()
    examples: dict[str, list[str]] = collections.defaultdict(list)
    for row in rows:
        code = row[0].strip() if row else ""
        if not code or code.startswith(notedata.IGNORED_PREFIX):
            continue
        if row[column].strip():
            tally["already filled"] += 1
            continue
        fill = capitalcoord.plan(code, row[eng], by_code.get(code, {}), today)
        if fill.verdict not in (capitalcoord.FILL, capitalcoord.FILL_NONE):
            tally[fill.verdict] += 1
            examples[fill.verdict].append(code)
            continue
        if hold(code, capitalcoord.QUESTION_FIELD) or hold(code, capitalcoord.FIELD):
            tally["held back: an open question"] += 1
            continue
        row[column] = fill.value
        if why_column is not None:
            existing = attribution.parse(row[why_column], notedata.ATTRIBUTABLE)
            existing[capitalcoord.FIELD] = fill.why
            row[why_column] = attribution.format(existing)
        tally[fill.verdict] += 1
        written.append((code, capitalcoord.FIELD))

    for name, count in sorted(tally.items(), key=lambda kv: -kv[1]):
        shown = " ".join(examples.get(name, [])[:12])
        print(f"  {count:5d}  {name}{'  ' + shown if shown else ''}")
    print(f"\ncapitalCoord filled: {before} -> {before + len(written)} of {sum(1 for r in rows if r and r[0])}")
    print(f"{len(written)} empty cells would be filled{'' if apply else ' (dry run; pass --apply to write)'}")
    _print_held(hold)
    if not apply:
        return 0

    with safewrite.text_file(cfg.notes_file, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    record_path = Path(cfg.notes_file).with_name("imported.tsv")
    existing_pairs = set()
    if record_path.exists():
        _, existing_rows = notedata.read_table(record_path)
        existing_pairs = {(r[0], r[1]) for r in existing_rows if len(r) >= 2}
    with safewrite.text_file(record_path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(["code", "field"])
        writer.writerows(sorted(existing_pairs | set(written)))

    from .geosiwk import update_status

    touched = update_status(cfg.status_file, sorted(set(written)))
    print(f"wrote {cfg.notes_file}, {record_path} and {cfg.status_file} "
          f"({touched} country x group declarations marked imported)")
    return 0


def _fill_english(cfg: RunConfig, apply: bool) -> int:
    """Write `placeEng` where every gate in :mod:`src.english` passes.

    Every region of levels 0 and 1, named exactly as the build names it (`resolve_name`); Wikidata's
    item as `reports/wikidata.json` joined it, with its English label and English Wikipedia title
    pulled again; Overture's division by `capitals.overture_join` - code, or the connections
    report's geometry. Only an empty `placeEng` cell is filled; every verdict goes to
    `reports/english.json`, which `--questions` reads.
    """
    import csv
    import io as _io

    from . import boundaries as boundaries_mod
    from . import capitals as capitals_mod
    from . import connections as connections_mod
    from . import english as en
    from . import evidence
    from . import overture as overture_mod
    from . import wikidata as wikidata_mod

    records = {r.code: r for r in wikidata_mod.load_report(cfg.reports_dir)}
    if not records:
        print("no wikidata report - run `geo-deck --wikidata` first", file=sys.stderr)
        return 2
    try:
        connections = connections_mod.load(cfg.reports_dir)
    except FileNotFoundError:
        print("no connections report - run `uv run python -m src.crosswalk --combine` first", file=sys.stderr)
        return 2
    corrected = _join_corrections(cfg)

    store = BoundaryStore.from_config(cfg)
    alpha2 = store.alpha2_to_alpha3()
    try:
        entered = notedata.load(cfg.notes_file, alpha2)
    except notedata.NoteDataError as exc:
        for problem in exc.problems:
            print(f"  - {problem}", file=sys.stderr)
        return 2
    label_country = country_labeller(store, entered)
    header, rows = notedata.read_table(cfg.notes_file)
    rows = [row + [""] * (len(header) - len(row)) for row in rows]
    index = {row[0]: n for n, row in enumerate(rows) if row and row[0]}
    column, native_column = header.index("placeEng"), header.index("placeOri")
    why_column = header.index(notedata.WHY_COLUMN) if notedata.WHY_COLUMN in header else None

    level0 = sorted(store.level0_codes())
    print(f"collecting regions from {len(level0)} countries...")
    codes: list[RegionCode] = []
    for iso3 in level0:
        codes.append(codes_mod.parse_one(iso3, alpha2))
        try:
            codes += store.adm1_codes(iso3, store.subdivision_source(iso3))
        except (LookupError, RuntimeError, FileNotFoundError):
            continue

    table, divisions = en.read_divisions(store.overture_dir, assigned=boundaries_mod.OVERTURE_ASSIGNED_CODES)
    print(f"reading English labels and Wikipedia titles for {len(records)} Wikidata records...")
    names = en.pull_names({q for r in records.values() for q in r.item}, requests_session())

    regions: dict[str, en.Region] = {}
    sources: dict[str, en.Sources] = {}
    for code in codes:
        try:
            record = store.record(code)
        except (LookupError, RuntimeError):
            continue
        row = entered.for_code(code.value) or {}
        cells = rows[index[code.value]] if code.value in index else [""] * len(header)
        source = "" if code.is_country else store.subdivision_source(code.country)
        regions[code.value] = en.Region(
            code=code.value, level=code.level.value, country=code.country,
            ours=resolve_name(record, row), typed=cells[column].strip(), category=record.category,
            native=row.get("placeOri") or record.name_native, native_cell=cells[native_column].strip(),
            capital=row.get("capitalEng", ""), dataset=source or "level 0")
        how, entries = capitals_mod.overture_join(code.value, code.country, code.level.value, source,
                                                  connections_mod.alpha2(code.country), table, connections)
        items = records[code.value].item if code.value in records else ()
        sources[code.value] = en.Sources(
            items=tuple(items), labels=tuple(names.get(q, {}).get("label", "") for q in items),
            titles=tuple(names.get(q, {}).get("title", "") for q in items),
            overture=tuple(divisions[i] for i, _ in entries if i in divisions), overture_join=how)

    types = notedata.load_types(cfg.types_file)
    categories = {w for r in regions.values() for w in r.category.lower().split()}
    vocab = en.vocabulary(types, extra=categories)
    country_names = {iso3: label_country(iso3) for iso3 in {r.country for r in regions.values()}}
    verdicts = en.plan(regions, sources, vocab, types, set(capitals_mod.WITHHELD), country_names)
    decided = [en.as_row(regions[c], sources[c], verdicts[c]) for c in sorted(regions)]
    report = en.write_report(decided, cfg.reports_dir, {"release": overture_mod.RELEASE})

    written: list[tuple[str, str]] = []
    no_row = []
    hold = _hold_back(cfg)
    for code, v in sorted(verdicts.items()):
        if v.verdict != en.FILL:
            continue
        if code not in index:
            no_row.append(code)
            continue
        row = rows[index[code]]
        if row[column].strip() or hold(code, "placeEng"):
            continue
        row[column] = v.value
        if why_column is not None:
            record = records.get(code)
            joined = f"; {evidence.wikidata(record, corrected.get(code))}" if record else ""
            existing = attribution.parse(row[why_column], notedata.ATTRIBUTABLE)
            existing["placeEng"] = (f"{en.WHY}; {en.cite(regions[code], sources[code], v, overture_mod.RELEASE)}"
                                    f"{joined}; filled by rule {_today()}; nobody has checked it")
            row[why_column] = attribution.format(existing)
        written.append((code, "placeEng"))

    tally = collections.Counter(v.verdict for v in verdicts.values())
    for name in en.VERDICTS:
        if tally[name]:
            examples = "" if name in (en.FILL, en.TYPED, en.SAME) else ", ".join(
                f"{c} {regions[c].ours}" for c, v in sorted(verdicts.items()) if v.verdict == name)[:120]
            print(f"  {tally[name]:5d}  {name:34} {examples}")
    by_country = collections.Counter(regions[c].country for c, _ in written)
    print(f"\nby country: {dict(by_country.most_common(20))}")
    asked = sum(tally[name] for name in en.ASKED)
    print(f"{asked} raised for questions.tsv by `geo-deck --questions`")
    if no_row:
        print(f"{len(no_row)} with no row in the master file (seed it first): {', '.join(no_row[:10])}")
    print(f"\n{len(written)} empty placeEng cells would be filled"
          f"{'' if apply else ' (dry run; pass --apply to write)'}; every verdict in {report}")
    _print_held(hold)
    if not apply:
        return 0

    with safewrite.text_file(cfg.notes_file, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    record_path = Path(cfg.notes_file).with_name("imported.tsv")
    existing_pairs = set()
    if record_path.exists():
        _, existing_rows = notedata.read_table(record_path)
        existing_pairs = {(r[0], r[1]) for r in existing_rows if len(r) >= 2}
    with safewrite.text_file(record_path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(["code", "field"])
        writer.writerows(sorted(existing_pairs | set(written)))

    from .geosiwk import update_status

    touched = update_status(cfg.status_file, sorted(existing_pairs | set(written)))
    print(f"wrote {cfg.notes_file}, {record_path} and {cfg.status_file} "
          f"({touched} country x group declarations marked imported)")
    return 0


def _fill_language(cfg: RunConfig, apply: bool) -> int:
    """Write `language` from Wikidata's P37, but only where the two ask the same question.

    `language` is the language of the *native-script* fields; P37 is the official language
    of the polity. :mod:`src.language` tests per country whether those coincide, and only a
    country where every checkable row agrees is filled.
    """
    import csv
    import io as _io

    from . import evidence
    from . import language as language_mod
    from . import wikidata as wikidata_mod

    corrected = _join_corrections(cfg)
    records = {r.code: r for r in wikidata_mod.load_report(cfg.reports_dir)}
    if not records:
        print("no wikidata report - run `geo-deck --wikidata` first", file=sys.stderr)
        return 2

    header, rows = notedata.read_table(cfg.notes_file)
    index = {row[0]: n for n, row in enumerate(rows) if row and row[0]}
    column = header.index("language")
    native_column = header.index("placeOri")
    why_column = header.index(notedata.WHY_COLUMN) if notedata.WHY_COLUMN in header else None

    def padded(position):
        row = rows[position]
        return row + [""] * (len(header) - len(row))

    ours = {code: padded(n)[column].strip() for code, n in index.items()}
    natives = {code: padded(n)[native_column].strip() for code, n in index.items()}
    theirs = {code: tuple(r.language) for code, r in records.items()}
    state = language_mod.country_state(index, ours, theirs, natives, notedata.country_of)

    written: list[tuple[str, str]] = []
    counts = collections.Counter()
    queued: list[tuple[str, str, tuple[str, ...]]] = []
    hold = _hold_back(cfg)
    for code, position in sorted(index.items()):
        got = language_mod.verdict(code, ours, theirs, state, notedata.country_of,
                                   natives)
        if got is None:
            continue
        counts[got] += 1
        if got not in language_mod.FILLABLE:
            queued.append((code, got, theirs[code]))
            continue
        if hold(code, "language"):
            continue
        row = padded(position)
        row[column] = theirs[code][0]
        if why_column is not None:
            existing = attribution.parse(row[why_column], notedata.ATTRIBUTABLE)
            existing["language"] = (f"{language_mod.WHY[got]}; "
                                    f"P37 {evidence.quoted(theirs[code][0])}; "
                                    f"{evidence.wikidata(records[code], corrected.get(code))}; "
                                    f"filled by rule {_today()}; "
                                    "nobody has checked it")
            row[why_column] = attribution.format(existing)
        rows[position] = row
        written.append((code, "language"))

    for verdict_name in language_mod.VERDICTS:
        if counts[verdict_name]:
            print(f"  {counts[verdict_name]:5d}  {verdict_name}")
    print(f"\n{len(written)} empty cells would be filled"
          f"{'' if apply else ' (dry run; pass --apply to write)'}")
    _print_held(hold)
    print(f"{len(queued)} left for a person")
    if not apply:
        return 0

    with safewrite.text_file(cfg.notes_file, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)

    record_path = Path(cfg.notes_file).with_name("imported.tsv")
    existing_pairs = set()
    if record_path.exists():
        _, existing_rows = notedata.read_table(record_path)
        existing_pairs = {(r[0], r[1]) for r in existing_rows if len(r) >= 2}
    with safewrite.text_file(record_path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(["code", "field"])
        writer.writerows(sorted(existing_pairs | set(written)))

    from .geosiwk import update_status

    touched = update_status(cfg.status_file, sorted(existing_pairs | set(written)))
    print(f"wrote {cfg.notes_file}, {record_path} and {cfg.status_file} "
          f"({touched} country x group declarations marked imported)")
    return 0


def _fill_native(cfg: RunConfig, apply: bool) -> int:
    """Write `placeOri` from Wikidata's P1705 where every gate in :mod:`src.native` passes.

    Works from `reports/crosscheck.json`'s `fillable` rows - no native name in the master file
    or any dataset - and pulls P1705 again with the language tags and labels the gates need.
    A cell somebody filled since the report was written is left alone.
    """
    import csv
    import io as _io
    import json as _json

    from dataclasses import replace

    from . import evidence
    from . import native as native_mod
    from . import wikidata as wikidata_mod

    corrected = _join_corrections(cfg)
    path = Path(cfg.reports_dir) / "crosscheck.json"
    if not path.exists():
        print("no crosscheck report - run `geo-deck --crosscheck` first", file=sys.stderr)
        return 2
    rows_checked = [r for r in _json.loads(path.read_text(encoding="utf-8"))["rows"]
                    if r["field"] == "placeOri"]
    fillable = [r for r in rows_checked if r["verdict"] == "fillable"]
    card = {r["code"]: r["ours"] for r in rows_checked
            if "." not in r["code"] and "-" not in r["code"]}
    records = {r.code: r for r in wikidata_mod.require_report(cfg.reports_dir)}

    def prop(code):
        return (wikidata_mod.ISO_ALPHA3 if "." not in code and "-" not in code
                else wikidata_mod.ISO_3166_2)

    keys = {r["code"]: (prop(r["code"]), records[r["code"]].external)
            for r in fillable if r["code"] in records}
    print(f"reading P1705 with language tags and labels for {len(keys)} regions...")
    session = requests_session()
    statements = native_mod.pull(keys, session)
    # The country's own native label says which language its regions' names should be in.
    countries_needed = sorted({notedata.country_of(c) for c in keys} & set(records))
    country_statements = native_mod.pull(
        {c: (wikidata_mod.ISO_ALPHA3, records[c].external) for c in countries_needed}, session)

    terms = notedata.load_types(cfg.types_file)
    types = native_mod.english_types([t.english for t in terms.values()]
                                     + [t.qualifier for t in terms.values()])
    by_country: dict[str, list[str]] = collections.defaultdict(list)
    for code, found in statements.items():
        by_country[notedata.country_of(code)] += [native_mod.plain(s["value"]) for s in found]
    affix = native_mod.affixes(by_country)

    decided = []
    for r in fillable:
        code = r["code"]
        country = notedata.country_of(code)
        want = native_mod.country_script(card.get(country, ""), by_country[country])
        languages = native_mod.country_languages(
            country_statements.get(country, []),
            [found for other, found in statements.items()
             if notedata.country_of(other) == country])
        verdict, value = native_mod.decide(r["name"], want, statements.get(code, []),
                                           affix.get(country), types, languages)
        decided.append({"code": code, "name": r["name"], "verdict": verdict, "value": value})
    report = Path(cfg.reports_dir) / "native.json"
    report.write_text(_json.dumps({"affixes": {c: list(a) for c, a in sorted(affix.items())},
                                   "rows": decided}, ensure_ascii=False, indent=1),
                      encoding="utf-8")

    header, rows = notedata.read_table(cfg.notes_file)
    index = {row[0]: n for n, row in enumerate(rows) if row and row[0]}
    column = header.index("placeOri")
    why_column = header.index(notedata.WHY_COLUMN) if notedata.WHY_COLUMN in header else None
    written: list[tuple[str, str]] = []
    hold = _hold_back(cfg)
    for d in decided:
        if d["verdict"] != native_mod.FILL or d["code"] not in index:
            continue
        position = index[d["code"]]
        row = rows[position] + [""] * (len(header) - len(rows[position]))
        if row[column].strip() or hold(d["code"], "placeOri"):
            continue
        row[column] = d["value"]
        if why_column is not None:
            found = statements.get(d["code"], [])
            record = records.get(d["code"])
            source = ""
            if record is not None:
                items = tuple(sorted({s["qid"] for s in found if s.get("qid")}))
                source = "; " + evidence.wikidata(replace(record, item=items or record.item),
                                                  corrected.get(d["code"]))
            existing = attribution.parse(row[why_column], notedata.ATTRIBUTABLE)
            existing["placeOri"] = (f"{native_mod.WHY}; {native_mod.cite(found, d['value'])}"
                                    f"{source}; filled by rule "
                                    f"{_today()}; nobody has checked it")
            row[why_column] = attribution.format(existing)
        rows[position] = row
        written.append((d["code"], "placeOri"))

    tally = collections.Counter(d["verdict"] for d in decided)
    for verdict_name in native_mod.VERDICTS:
        if tally[verdict_name]:
            print(f"  {tally[verdict_name]:5d}  {verdict_name}")
    print(f"type words dropped per country: "
          f"{', '.join(f'{c} {w!r}' for c, (_, w) in sorted(affix.items())) or 'none'}")
    print(f"\n{len(written)} empty cells would be filled"
          f"{'' if apply else ' (dry run; pass --apply to write)'}; every verdict in {report}")
    _print_held(hold)
    if not apply:
        return 0

    with safewrite.text_file(cfg.notes_file, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    record_path = Path(cfg.notes_file).with_name("imported.tsv")
    existing_pairs = set()
    if record_path.exists():
        _, existing_rows = notedata.read_table(record_path)
        existing_pairs = {(r[0], r[1]) for r in existing_rows if len(r) >= 2}
    with safewrite.text_file(record_path, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(["code", "field"])
        writer.writerows(sorted(existing_pairs | set(written)))

    from .geosiwk import update_status

    touched = update_status(cfg.status_file, sorted(existing_pairs | set(written)))
    print(f"wrote {cfg.notes_file}, {record_path} and {cfg.status_file} "
          f"({touched} country x group declarations marked imported)")
    return 0


def _check_attribution(cfg: RunConfig, apply: bool) -> int:
    """Check every sourced flag and emblem's `source` against the picture itself.

    See :mod:`src.reattribute`. Fetches small renders of the candidates it does not already
    have into `data/attribution/`, compares, and writes `reports/attribution.json`; with
    `--apply` it corrects `assets/media/sources.tsv` where the picture settles it and fills the
    licence and credit the import never had.
    """
    import json as _json

    from . import infobox as infobox_mod
    from . import reattribute
    from . import wikidata as wikidata_mod

    assets_dir = Path(cfg.assets_dir)
    table = assets_mod.load_attribution(assets_dir)
    records = {r.code: r for r in wikidata_mod.require_report(cfg.reports_dir)}
    candidates = reattribute.region_candidates(table, records,
                                               infobox_mod.load_report(Path(cfg.reports_dir)))
    everything = {n for names in candidates.values() for n in names}
    paths = reattribute.local_files(datasets.path("commons"), datasets.path("infobox"), candidates.values())
    hosts = {}
    for row in table.values():
        host, name = reattribute.filename_of(row.get("source", ""))
        if name:
            hosts[name] = host
    session = requests_session()
    missing = sorted(everything - set(paths))
    print(f"{len(table)} attribution rows, {len(everything)} candidate files, "
          f"{len(missing)} not on disk")
    paths.update(reattribute.thumbnails(missing, datasets.path("attribution"), session, hosts))
    print("comparing pictures...")
    scores = reattribute.score_all(table, assets_dir, candidates, paths)
    decisions = reattribute.one_file_per_region(
        [reattribute.decide(f, v["recorded"], v["scores"]) for f, v in scores.items()])
    tally = collections.Counter(d.verdict for d in decisions)
    for verdict in reattribute.VERDICTS:
        if tally[verdict]:
            print(f"  {tally[verdict]:5d}  {verdict}")
    report = Path(cfg.reports_dir) / "attribution.json"
    report.write_text(_json.dumps([d.__dict__ for d in decisions], ensure_ascii=False, indent=1),
                      encoding="utf-8")
    for d in sorted((d for d in decisions if d.verdict in (reattribute.CORRECTED, reattribute.FOUND)),
                    key=lambda d: d.file)[:40]:
        print(f"  {d.verdict:9} {d.file:18} {d.recorded or '-'}  ->  {d.chosen}")
    print(f"every decision in {report}")
    if not apply:
        print("dry run; pass --apply to write assets/media/sources.tsv")
        return 0
    chosen = {d.chosen for d in decisions if d.chosen}
    print(f"reading licences for {len(chosen)} files...")
    pages = reattribute.file_pages(chosen, session, hosts)
    written = reattribute.apply(assets_dir / assets_mod.ATTRIBUTION_FILE, decisions, pages, _today())
    print(f"wrote {assets_dir / assets_mod.ATTRIBUTION_FILE}: {written}")
    return 0


def _report_outdated(cfg: RunConfig) -> int:
    """Imported flags and emblems whose picture differs from a file two current sources agree on."""
    import json as _json

    from . import infobox as infobox_mod
    from . import outdated as outdated_mod
    from . import reattribute
    from . import wikidata as wikidata_mod

    assets_dir = Path(cfg.assets_dir)
    table = assets_mod.load_attribution(assets_dir)
    records = {r.code: r for r in wikidata_mod.require_report(cfg.reports_dir)}
    # The report this run rewrites decides which questions `--questions` keeps open: never one from half its inputs.
    inputs.require_file(Path(cfg.reports_dir) / infobox_mod.REPORT_FILE, "geo-deck --config config.toml --infobox")
    rows = infobox_mod.load_report(Path(cfg.reports_dir))
    report = Path(cfg.reports_dir) / "attribution.json"
    decisions = ({d["file"]: d["chosen"] for d in _json.loads(report.read_text(encoding="utf-8"))
                  if d.get("chosen")} if report.exists() else {})
    candidates = reattribute.region_candidates(table, records, rows)
    paths = reattribute.local_files(datasets.path("commons"), datasets.path("infobox"), candidates.values())
    wanted = {c for c in (b.infobox for b in rows) if c}
    paths.update(reattribute.thumbnails(sorted(wanted - set(paths)), datasets.path("attribution"),
                                        requests_session()))
    cache: dict[str, object] = {}

    def thumb_of(name):
        if name not in cache:
            image = reattribute.open_any(paths[name]) if name in paths else None
            cache[name] = reattribute.thumbnail(image) if image is not None else None
        return cache[name]

    def image_of(file):
        image = reattribute.open_any(assets_dir / file)
        return reattribute.thumbnail(image) if image is not None else None

    found = outdated_mod.find(table, records, rows, decisions, thumb_of, image_of,
                              reattribute.MATCH_AT)
    path = outdated_mod.write_report(found, cfg.reports_dir)
    print(f"{len(found)} imported image(s) differ from a file Wikidata and the infobox agree on")
    for c in found:
        print(f"  {c.file:18} {c.distance:>6}  {c.source}  ->  {c.current}")
    print(f"wrote {path}")
    print("run `geo-deck --questions --apply` to queue them for a ruling")
    return 0


def _replace_outdated(cfg: RunConfig, apply: bool) -> int:
    """Carry out the `replace` rulings: the current file takes the imported image's place."""
    from . import outdated as outdated_mod
    from . import questions as questions_mod
    from . import reattribute

    path = Path(cfg.notes_file).with_name(questions_mod.FILE)
    ruled = {q.key: q.verdict for q in questions_mod.load(path)
             if q.verdict in (questions_mod.REPLACE, questions_mod.BOTH)}
    table = assets_mod.load_attribution(Path(cfg.assets_dir))
    report = outdated_mod.load_report(cfg.reports_dir)
    todo = [c for c in report
            if (c.code, c.field) in ruled and not outdated_mod.already_done(table, c)]
    verdict = {c.file: ruled[(c.code, c.field)] for c in todo}
    reason = {}
    print(f"{len(ruled)} replace or both ruling(s); {len(todo)} match an outdated candidate")
    for c in todo:
        print(f"  {verdict[c.file]:8} {c.file:18} {c.source}  ->  {c.current}")
    # A `replace` no outdated candidate covers takes the file a person chose for the cell.
    from . import commons as commons_mod
    covered = {(c.code, c.field) for c in report}
    rest = {key: v for key, v in ruled.items() if v == questions_mod.REPLACE and key not in covered}
    chosen, skipped = outdated_mod.chosen_replacements(
        rest, commons_mod.load_choices(Path(cfg.notes_file).with_name(commons_mod.CHOICES_FILE)),
        table, commons_mod.FIELD_ROLE)
    if rest:
        print(f"{len(rest)} replace ruling(s) no outdated candidate covers; {len(chosen)} name a chosen file")
    for field, c in chosen:
        todo.append(c)
        verdict[c.file] = questions_mod.REPLACE
        reason[c.file] = outdated_mod.CHOSEN_REASON.format(current=c.current)
        print(f"  replace  {c.file:18} {c.source}  ->  {c.current}  (chosen)")
    unchosen = [line for line in skipped if "no person's" in line]
    if unchosen:          # most were carried out another way (an earlier report, the infobox fetch)
        print(f"  left     {len(unchosen)} with no person's choices.tsv row naming a file")
    for line in skipped:
        if line not in unchosen:
            print(f"  left     {line}")
    if not apply or not todo:
        print("dry run; pass --apply to replace" if not apply else "nothing to do")
        return 0
    session = requests_session()
    pages = reattribute.file_pages([c.current for c in todo], session)
    where = commons_mod.addresses([c.current for c in todo], session)
    server = commons_mod.FileServer(session)
    staging = datasets.path("replace")
    staging.mkdir(parents=True, exist_ok=True)
    for c in todo:
        page = pages.get(c.current)
        if not page or not page.get("licence"):
            print(f"  skipped {c.file}: no licence found for {c.current}", file=sys.stderr)
            continue
        if c.current not in where:
            print(f"  skipped {c.file}: {c.current}: {commons_mod.NO_SUCH_FILE}", file=sys.stderr)
            continue
        target = staging / (Path(c.file).stem + Path(c.current).suffix.lower())
        target.write_bytes(server.read(where[c.current]))
        if verdict[c.file] == questions_mod.BOTH:
            new = outdated_mod.add_slot(Path(cfg.assets_dir), c, target, page, _today())
            print(f"  kept {c.file}, added {new.name}")
        else:
            new = outdated_mod.replace(Path(cfg.assets_dir), c, target, page, _today(),
                                       reason=reason.get(c.file, ""))
            print(f"  replaced {c.file} with {new.name}")
    return 0


def _cite_sources(cfg: RunConfig, apply: bool) -> int:
    """Add the source to every `#why` a Wikidata fill wrote without one - after re-deriving it.

    The four fills wrote the rule and not the evidence until 2026-09-13. This goes back over
    what they wrote and, per cell, repeats the derivation against today's data: the status
    rule over today's P31, the capital agreement over today's report, P37, P1705. **The source
    is written only where that reproduces the cell exactly.** A cell that no longer reproduces
    is listed and left alone, because citing an item that does not support the value would be
    worse than citing nothing.

    It also settles the `language` notes that said "no native name yet": where a native name
    has since been filled and its P1705 language tag names the same language, the note says
    so; where it does not, the cell is listed.
    """
    import csv
    import io as _io
    import json as _json
    from dataclasses import replace

    import pycountry

    from . import capitals as capitals_mod
    from . import evidence
    from . import language as language_mod
    from . import native as native_mod
    from . import status as status_mod
    from . import wikidata as wikidata_mod
    from .text import fold_tight

    records = {r.code: r for r in wikidata_mod.load_report(cfg.reports_dir)}
    if not records or not any(r.item for r in records.values()):
        print("the wikidata report has no item ids - rerun `geo-deck --wikidata`", file=sys.stderr)
        return 2
    corrected = _join_corrections(cfg)
    capital_rows = {}
    capital_path = Path(cfg.reports_dir) / capitals_mod.REPORT_FILE
    if capital_path.exists():
        capital_rows = {e["code"]: e for e in
                        _json.loads(capital_path.read_text(encoding="utf-8"))["rows"]}
    types = notedata.load_types(cfg.types_file)

    header, rows = notedata.read_table(cfg.notes_file)
    col = {name: i for i, name in enumerate(header)}
    why_column = col[notedata.WHY_COLUMN]
    today = _today()
    # The four fields a Wikidata fill wrote: its sentence reads "filled by rule <date>", or, in an older cell,
    # names the command.
    commands = {"status": "fill-status", "capitalEng": "fill-capitals",
                "language": "fill-language", "placeOri": "fill-native"}
    filled_by_rule = evidence.FILLED_BY.lstrip("; ")

    todo: list[tuple[int, str]] = []
    for n, row in enumerate(rows):
        row += [""] * (len(header) - len(row))
        entries = attribution.parse(row[why_column], notedata.ATTRIBUTABLE)
        for field, command in commands.items():
            text = entries.get(field, "")
            if ((command in text or filled_by_rule in text) and not evidence.has_source(text)
                    and row[col[field]].strip()):
                todo.append((n, field))
    print(f"{len(todo)} cells a Wikidata fill wrote without a source")

    # P1705 again for the native names, with the item and the raw value the gates saw.
    native_codes = sorted({rows[n][0] for n, f in todo if f == "placeOri"} |
                          {rows[n][0] for n, f in todo if f == "language"})
    keys = {c: ("P298" if "." not in c and "-" not in c else "P300", records[c].external)
            for c in native_codes if c in records}
    statements = native_mod.pull(keys, requests_session()) if keys else {}

    store = None
    cited: collections.Counter = collections.Counter()
    unverified: list[tuple[str, str, str]] = []
    for n, field in todo:
        row = rows[n]
        code, value = row[0], row[col[field]].strip()
        record = records.get(code)
        entries = attribution.parse(row[why_column], notedata.ATTRIBUTABLE)
        text = entries[field]
        if field == "status" and status_mod.COMPOSED_MARK in text:
            continue      # composed from our own category and admin; nothing to cite
        if field == "capitalEng" and value == notedata.SENTINEL:
            continue      # capitals.NO_CAPITAL: a hand-made reason, no outside source
        if record is None:
            unverified.append((code, field, "no Wikidata record today"))
            continue
        source = evidence.wikidata(record, corrected.get(code))

        if field == "status":
            if store is None:
                store = BoundaryStore.from_config(cfg)
            try:
                parsed = codes_mod.parse_one(code, store.alpha2_to_alpha3())
                region = store.record(parsed)
            except (LookupError, ValueError):
                unverified.append((code, field, "region not found"))
                continue
            typed = row[col["category"]].strip() if "category" in col else ""
            term = unittypes_mod.english(region.category, types,
                                         typed="" if typed == notedata.SENTINEL else typed)
            choice = status_mod.choose(record.status, 0 if parsed.is_country else 1,
                                       term, region.admin, types,
                                       parents=record.parent)
            if choice.status != value:
                unverified.append((code, field, f"today's rule gives {choice.status!r}"))
                continue
            if choice.origin == status_mod.COMPOSED:
                continue      # composed from our own category and admin; nothing to cite
            got = f"P31 offered {' | '.join(evidence.quoted(s) for s in record.status)}; {source}"

        elif field == "capitalEng":
            entry = capital_rows.get(code, {})
            again = capitals_mod.agreement(entry.get("natural_earth") or (), entry.get("wikidata") or ())
            if value == notedata.SENTINEL or again != value:
                if value != notedata.SENTINEL:
                    unverified.append((code, field, f"today's agreement gives {again!r}"))
                continue
            got = (f"Natural Earth's populated place inside the polygon: "
                   f"{' | '.join(evidence.quoted(x) for x in entry.get('natural_earth') or ())}"
                   f"; Wikidata P36: {' | '.join(evidence.quoted(x) for x in entry.get('wikidata') or ())}"
                   f"; {source}")

        elif field == "language":
            if value not in record.language:
                unverified.append((code, field, f"P37 today: {record.language}"))
                continue
            got = f"P37 {evidence.quoted(value)}; {source}"
            native = row[col["placeOri"]].strip()
            if native and language_mod.WHY[language_mod.NO_NATIVE] in text:
                tags = {s.get("lang", "") for s in statements.get(code, [])
                        if native_mod.shorten(native_mod.plain(s.get("value", "")), "", None, set())
                        and native in native_mod.plain(s.get("value", ""))}
                names = {fold_tight(getattr(pycountry.languages.get(alpha_2=t) or
                                            pycountry.languages.get(alpha_3=t) or object(), "name", ""))
                         for t in tags if t}
                if any(fold_tight(value) in nm for nm in names if nm):
                    text = text.replace(
                        language_mod.WHY[language_mod.NO_NATIVE],
                        language_mod.WHY[language_mod.NO_NATIVE].split(". This row")[0]
                        + f". A native name was filled later ({evidence.quoted(native)}), and its "
                        f"P1705 language tag ({', '.join(sorted(tags))}) is this language")
                    cited["language note settled"] += 1
                else:
                    # The source for the value still stands; only the note stays unsettled.
                    unverified.append((code, "language note", f"native {native!r} tagged "
                                                             f"{sorted(tags)}, not confirmed as {value!r}"))

        else:  # placeOri
            found = [s for s in statements.get(code, []) if native_mod.plain(s.get("value", ""))]
            raws = {native_mod.plain(s["value"]) for s in found}
            if len(raws) != 1 or not (value == next(iter(raws)) or value in next(iter(raws))):
                unverified.append((code, field, f"P1705 today: {sorted(raws)}"))
                continue
            items = tuple(sorted({s["qid"] for s in found if s.get("qid")}))
            got = (f"{native_mod.cite(found, value)}; "
                   f"{evidence.wikidata(replace(record, item=items or record.item), corrected.get(code))}")

        entries[field] = evidence.add(text, got, today)
        row[why_column] = attribution.format(entries)
        cited[field] += 1

    for name, count in sorted(cited.items()):
        print(f"  {count:5d}  {name}")
    print(f"{len(unverified)} left without a source because today's data does not reproduce them:")
    for code, field, why in unverified[:40]:
        print(f"  {code:<12} {field:<11} {why}")
    if len(unverified) > 40:
        print(f"  ... and {len(unverified) - 40} more")
    report = Path(cfg.reports_dir) / "cite_sources.json"
    report.write_text(_json.dumps({"cited": cited, "unverified": unverified}, ensure_ascii=False,
                                  indent=1), encoding="utf-8")
    print(f"every unverified cell in {report}")
    if not apply:
        print("dry run; pass --apply to write")
        return 0
    with safewrite.text_file(cfg.notes_file, encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    print(f"wrote {cfg.notes_file}")
    return 0


def _live_cards() -> set[str]:
    """Every live card's code, of every level, from `entities.tsv`: the deck's own list."""
    from . import keys as keys_mod

    return {e.code for e in keys_mod.load_entities() if e.status == keys_mod.LIVE}


def _split_words(store: BoundaryStore, words: list[str], cards=None) -> tuple[list[str], list[str]]:
    """``(countries, cards)`` among a mode's code arguments, each in the order given.

    A country stands for itself and every card under it; any other live card - a first-level
    unit, a second-level one - stands for itself alone. **Every other word is refused, all of
    them at once, before anything is read or fetched**: a word that is no country must never
    reach the boundary store as one, which asks a dataset's download host for it.
    """
    level0 = set(store.level0_codes())
    cards = _live_cards() if cards is None else set(cards)
    countries = [w for w in dict.fromkeys(words) if w in level0]
    named = [w for w in dict.fromkeys(words) if w not in level0 and w in cards]
    unknown = [w for w in dict.fromkeys(words) if w not in level0 and w not in cards]
    if unknown:
        raise SystemExit("neither a country nor a card of the deck: " + ", ".join(unknown))
    return countries, named


def _live_codes(cfg: RunConfig, store: BoundaryStore, countries: list[str], cards=None) -> list[str]:
    """Every region a deck would have today: each country and the cards under it, first level
    and second.

    From the boundary store rather than a saved report, because a report lags a source switch -
    Madagascar's six provinces became 24 Overture regions on 2026-09-16 and `crosscheck.json`
    still holds the six. A word that is a card and no country (`ES-A`, `VN-01`) names that card
    alone (:func:`_split_words`).
    """
    wanted, named = _split_words(store, countries, cards) if countries else ([], [])
    wanted = set(wanted)
    codes: list[str] = list(named)
    for iso3 in sorted(store.level0_codes()):
        if (wanted or named) and iso3 not in wanted:
            continue
        codes.append(iso3)
        try:
            codes += [c.value for c in store.adm1_codes(iso3, store.subdivision_source(iso3))]
        except (LookupError, RuntimeError, FileNotFoundError):
            continue
    return sorted(dict.fromkeys(codes))


def _english_pages(codes=None):
    """``code -> its stored English Wikipedia page``, from the mirror's index."""
    from . import wikipedia as wikipedia_mod

    wanted = set(codes) if codes is not None else None
    rows = wikipedia_mod.read_index(Path(wikipedia_mod.DEST) / wikipedia_mod.INDEX_FILE)
    return {row.code: row for row in rows
            if row.wiki == "en" and (wanted is None or row.code in wanted)}


def _stored_wikitext(page) -> str:
    """The wikitext of one stored page. An unreadable file reads as empty, not as a crash."""
    import json as _json

    from . import wikipedia as wikipedia_mod

    path = Path(wikipedia_mod.DEST) / page.file
    try:
        return _json.loads(path.read_text(encoding="utf-8")).get("wikitext", "")
    except (OSError, ValueError):
        return ""


def _capital_pages(codes=None) -> dict[str, list]:
    """``code -> its capital's stored English article(s)``, from the mirror's followup index.

    `scope` can hold several codes in one cell - one city is the capital of a country and of the
    region around it - so it is read **by token**, never as a string.
    """
    from . import wikipedia as wikipedia_mod

    wanted = set(codes) if codes is not None else None
    out: dict[str, list] = {}
    for row in wikipedia_mod.read_tsv(Path(wikipedia_mod.DEST) / wikipedia_mod.FOLLOWUP_INDEX_FILE):
        if row.get("kind") != "capital" or row.get("wiki") != "en" or not row.get("file"):
            continue
        for code in (row.get("scope") or "").split():
            if wanted is None or code in wanted:
                out.setdefault(code, []).append(row)
    return out


def _capital_files(pages, own=None) -> dict[str, set[str]]:
    """``code -> every flag or emblem its capital's article shows``. Read once, cached by page.

    ``own`` maps a code to its **own** stored English page, and a capital page that *is* that
    page contributes nothing: Nelson Region is a unitary authority whose region and city share
    one article, so "the capital's article shows this file" would be true of the region's own article
    and take away both its arms and its flag (ruled 2026-09-17: a region coextensive with its capital takes the
    capital's insignia).

    **Same article, not "no capital article".** The loose form - treat the evidence as absent
    wherever the mirror holds no separate capital page - flips `LU-GR` and `LU-RD`, whose
    capitals have only a Luxembourgish article stored: that is a gap in the mirror, and a gap is
    not coextensivity.
    """
    from . import infobox as infobox_mod
    from . import wikipedia as wikipedia_mod

    import json as _json

    own = {code: getattr(page, "file", "") for code, page in (own or {}).items()}
    seen: dict[str, set[str]] = {}
    out: dict[str, set[str]] = {}
    for code, rows in pages.items():
        for row in rows:
            key = row["file"]
            if key and key == own.get(code):
                continue
            if key not in seen:
                try:
                    text = _json.loads((Path(wikipedia_mod.DEST) / key).read_text(
                        encoding="utf-8")).get("wikitext", "")
                except (OSError, ValueError):
                    text = ""
                boxes = infobox_mod.infobox_files(infobox_mod.lead_infobox(text),
                                                  infobox_mod.OFFER_PARAMS)
                seen[key] = {name for name in boxes.values() if name}
            out.setdefault(code, set()).update(seen[key])
    return out


def _files_in_use(layers, tables) -> dict[str, str]:
    """``Commons filename -> the region already carrying it``, across every asset layer.

    From each layer's `sources.tsv`, whose `source` column is the Commons file page. A file that
    is already some region's card is not another region's to stage.
    """
    from urllib.parse import unquote

    from . import commons as commons_mod
    from . import infobox as infobox_mod

    out: dict[str, str] = {}
    for directory in layers:
        for name, row in tables.get(Path(directory), {}).items():
            url = row.get("source", "")
            code = commons_mod.code_of(name)
            if code and "File:" in url:
                filename = infobox_mod.normalise(
                    unquote(url.rsplit("File:", 1)[-1]).replace("_", " "))
                out.setdefault(filename, code)
    return out


def _own_files(cfg: RunConfig, codes=()) -> dict[str, dict[str, set[str]]]:
    """``code -> {role: the files its **own** Wikidata item names}`` (`P41`, `P94`).

    The same `reports/wikidata.json` the Commons fetch joins on, read here so a refusal can ask
    whose file it is before deciding it is the capital's. A file a region's own item names is
    the region's, whoever else's article shows it - and that outranks the capital's-article
    evidence rather than merely competing with it (ruled 2026-09-17). Kept per role because
    `infobox.COEXTENSIVE_WITH_CAPITAL` asks a narrower question: whether the region's own item
    answers *this* role, and so whether the capital's picture would displace one of its own.
    """
    from urllib.parse import unquote

    from . import infobox as infobox_mod
    from . import wikidata as wikidata_mod

    wanted = set(codes) if codes else None
    out: dict[str, dict[str, set[str]]] = {}
    for record in wikidata_mod.require_report(cfg.reports_dir):
        if wanted is not None and record.code not in wanted:
            continue
        for role, names in (("flag", record.flag), ("arms", record.arms)):
            for name in names or ():
                filename = infobox_mod.normalise(unquote(str(name or "")))
                if filename:
                    out.setdefault(record.code, {}).setdefault(role, set()).add(filename)
    return out


def _coextensive(pages, capital_pages) -> dict[str, str]:
    """``code -> why the region and its capital are one place``, where the mirror can show it.

    The one form of the ruling's evidence the stored pages carry: the region's **own** English
    article *is* its capital's, which is what a unitary authority looks like from here - Nelson
    Region's page is `Nelson, New Zealand`, and the city council is the regional council. The
    other forms are a shared Wikidata item and an entry in
    :data:`infobox.COEXTENSIVE_WITH_CAPITAL`.

    **Same article, never "no capital article".** Read loosely - the capital has no stored page,
    so assume they are one place - it flips `LU-GR` and `LU-RD`, whose capitals have only a
    Luxembourgish article in the mirror. A gap in the mirror is not a fact about the ground.
    """
    from . import infobox as infobox_mod

    out: dict[str, str] = {}
    for code, rows in (capital_pages or {}).items():
        own = getattr(pages.get(code), "file", "")
        if own and any(row.get("file") == own for row in rows):
            out[code] = infobox_mod.SAME_ARTICLE
    return out


def _region_names(cfg: RunConfig, codes=(), entered=None) -> dict[str, list[str]]:
    """``code -> the names it goes by``: the English one first, then its native form.

    Both, because the capital rules ask whether a filename names the region, and half the
    filenames use the native name - Latvia's `Bauskas novads COA.svg` for Bauska Municipality.
    """
    import json as _json

    out: dict[str, list[str]] = {}

    def add(code, value):
        if value and value not in out.setdefault(code, []):
            out[code].append(value)

    path = Path(cfg.reports_dir) / "crosscheck.json"
    if path.exists():
        for row in _json.loads(path.read_text(encoding="utf-8"))["rows"]:
            add(row["code"], row.get("name", ""))
            if row["field"] == "placeOri":
                add(row["code"], row.get("ours", ""))
    if entered is not None:
        for code in sorted(set(codes) | set(out)):
            typed = entered.for_code(code) or {}
            add(code, typed.get("placeEng", ""))
            add(code, typed.get("placeOri", ""))
    return out


def _asked_roles(cfg: RunConfig) -> dict[tuple[str, str], str]:
    """``(code, asset role) -> the open question on it``, from the committed `questions.tsv`."""
    from . import infobox as infobox_mod
    from . import questions as questions_mod

    return infobox_mod.asked(
        questions_mod.load(Path(cfg.notes_file).with_name(questions_mod.FILE)))


def _merged_offers(offers, path: Path, scope=None) -> list:
    """The rows `infobox_offers.tsv` should hold after a scan: a scan of everything (``scope`` None)
    is the list; a narrowed scan replaces the rows of the regions it read and keeps every other
    region's as they were, as the Commons report and the category walk's list are merged."""
    from . import infobox as infobox_mod

    if scope is None:
        return list(offers)
    scope = set(scope)
    kept = [o for o in infobox_mod.read_offers(path) if o.code not in scope]
    return sorted(kept + list(offers), key=lambda o: (o.code, o.role))


def _infobox_offers(cfg: RunConfig, countries: list[str]) -> int:
    """List every flag and emblem only English Wikipedia's infobox names.

    Entirely offline: the live region set from the boundary store, each region's own English
    article from the Wikipedia mirror, and what a build would use from `assets.find_layered`
    over the configured layers. Writes `reports/infobox_offers.tsv`, which is the input to
    `--fetch-infobox` and the thing a person reads before letting it loose.
    """
    from . import commons as commons_mod
    from . import infobox as infobox_mod

    store = BoundaryStore.from_config(cfg)
    codes = _live_codes(cfg, store, countries)
    pages = _english_pages(codes)
    layers = cfg.asset_layers
    tables = {Path(d): assets_mod.load_attribution(d) for d in layers}
    ruled = noimage.load(noimage.table_path(cfg.notes_file))
    rejected = infobox_mod.rejected_files(infobox_mod.table_path(cfg.notes_file),
                                          datasets.path("commons") / infobox_mod.REJECTED_FILE)
    try:
        entered = notedata.load(cfg.notes_file, store.alpha2_to_alpha3())
    except notedata.NoteDataError:
        entered = notedata.EMPTY
    capitals = {code: infobox_mod.capital_names((entered.for_code(code) or {}).get("capitalEng", ""))
                for code in codes}
    from . import english as en

    vocab = en.vocabulary(notedata.load_types(cfg.types_file))
    native = notedata.load_type_words(notedata.type_words_path(cfg.types_file))
    own = _own_files(cfg, codes)
    choices_path = Path(cfg.notes_file).with_name(commons_mod.CHOICES_FILE)
    chosen = {key: value[0] for key, value in commons_mod.load_choices(choices_path).items()}
    # A reading's choice is a candidate, never a choice: the scan runs every refusal on it.
    put_forward = commons_mod.load_choices(choices_path, by=commons_mod.BY_READING)
    print(f"{len(codes)} live regions, {len(pages)} with a stored English article; "
          f"reading their infoboxes and their capitals'...")
    capital_pages = _capital_pages(codes)
    capital_shows = _capital_files(capital_pages, pages)
    coextensive = _coextensive(pages, capital_pages)
    offers = infobox_mod.scan(codes, pages, _stored_wikitext,
                              lambda code: assets_mod.find_layered(layers, code, tables),
                              names=_region_names(cfg, codes, entered), ruled=set(ruled),
                              rejected=rejected,
                              capital_files=lambda code: capital_shows.get(code, ()),
                              capitals=capitals, used=_files_in_use(layers, tables),
                              is_type=vocab.is_type,
                              own_files=lambda code: own.get(code, {}),
                              native_types=lambda code: notedata.type_words_for(
                                  native, notedata.country_of(code)),
                              chosen=chosen,
                              coextensive=lambda code: coextensive.get(code, ""),
                              asked=_asked_roles(cfg), put_forward=put_forward)
    path = infobox_mod.write_offers(
        _merged_offers(offers, Path(cfg.reports_dir) / infobox_mod.OFFERS_FILE, codes if countries else None),
        cfg.reports_dir)

    by_state = collections.Counter((o.state, o.role) for o in offers)
    print(f"\n{len(offers)} (region, role) pair(s) whose layers hold nothing and whose "
          f"infobox names a file")
    for (state, role), count in sorted(by_state.items()):
        print(f"  {count:5d}  {role:<5} {state}")
    live = [o for o in offers if o.state == infobox_mod.STATE_OFFER]
    for role in ("flag", "arms"):
        formats = collections.Counter(o.format for o in live if o.role == role)
        print(f"  {role} formats: " + ", ".join(f"{n} {f}" for f, n in formats.most_common()))
    countries_with = collections.Counter(o.country for o in live)
    print("  largest countries: " + ", ".join(f"{c} {n}" for c, n in countries_with.most_common(12)))
    print(f"wrote {path}")
    return 0


def _national_evidence(cfg: RunConfig, countries, pages, layers, tables):
    """``alpha-3 -> the files that are that country's own flag or emblem``.

    Three code-joined sources, never a name: Wikidata's `P41`/`P94` on the country item, the
    country's own English infobox, and what its own staged or committed asset already cites.
    """
    from . import infobox as infobox_mod
    from . import wikidata as wikidata_mod

    records = {r.code: r for r in wikidata_mod.require_report(cfg.reports_dir)
               if r.code in countries}
    infoboxes = {code: infobox_mod.infobox_files(
        infobox_mod.lead_infobox(_stored_wikitext(pages[code])), infobox_mod.OFFER_PARAMS)
        for code in sorted(countries) if code in pages}
    cited: dict[str, list[str]] = {}
    for code in sorted(countries):
        for role, ordinal, path in assets_mod.find_layered(layers, code, tables):
            row = tables.get(Path(path).parent, {}).get(Path(path).name, {})
            url = row.get("source", "")
            if "File:" in url:
                from urllib.parse import unquote

                cited.setdefault(code, []).append(
                    unquote(url.rsplit("File:", 1)[-1]).replace("_", " "))
    return infobox_mod.national_files(records, infoboxes, cited)


def _fetch_infobox(cfg: RunConfig, countries: list[str], directory: Path, apply: bool) -> int:
    """Stage the files only an infobox names, through the checks a Wikidata file passes.

    Dry run unless ``apply``, because the list it acts on is 560 files against Wikimedia and a
    summary printed first is what lets a person see which rules are firing before it runs.

    The order is `commons.py`'s own, with this path's additions in it: the filename, the ruling
    table, a person's choice, an open question on the cell, Commons' categories, the
    licence, then the national flag refused
    twice - once on the filename and, after the download, once on the picture - and a file that
    is already another region's card refused as well. The scan has said the same things about
    the list; these are said again against the folder as it stands, which is what makes a second
    run, or a run after another country was staged, safe.
    """
    from . import commons as commons_mod
    from . import infobox as infobox_mod

    offers_path = Path(cfg.reports_dir) / infobox_mod.OFFERS_FILE
    offers = infobox_mod.read_offers(offers_path)
    if not offers:
        print(f"no {offers_path} - run `geo-deck --infobox-offers` first", file=sys.stderr)
        return 2
    # A named code is a country *or* a region: `--fetch-infobox VNM` stages every Vietnamese
    # offer, `--fetch-infobox VN-01 VN-02` stages exactly those two cells. A ruling is made about
    # a region, and a run that carried out a ruling by staging its whole country would stage
    # files nobody had looked at alongside the ones somebody had.
    wanted = set(countries)
    offers = [o for o in offers if o.state == infobox_mod.STATE_OFFER
              and (not wanted or o.country in wanted or o.code in wanted)]

    layers = cfg.asset_layers
    tables = {Path(d): assets_mod.load_attribution(d) for d in layers}
    # The scan may be older than the staging folder. A role some layer has filled since is not
    # an offer any more, and re-reading disk is what makes a second run idempotent.
    filled = 0
    fresh = []
    for offer in offers:
        have = {role for role, _, _ in assets_mod.find_layered(layers, offer.code, tables)}
        if infobox_mod.ASSET_ROLE[offer.role] in have:
            filled += 1
        else:
            fresh.append(offer)
    offers = fresh
    if filled:
        print(f"{filled} offer(s) skipped: a layer has filled that role since the scan")

    today = _today()
    by_code: dict[str, list[commons_mod.Statement]] = {}
    for offer in offers:
        by_code.setdefault(offer.code, []).append(
            commons_mod.Statement(offer.role, offer.file))
    # `commons.choose` is the currency judgement a Wikidata file gets - the same filename rules,
    # in the same order. Nothing is invented here.
    found = [c for code, statements in sorted(by_code.items())
             for c in commons_mod.choose(code, statements, today)]

    found = commons_mod.apply_rejections(
        found, infobox_mod.rejected_files(infobox_mod.table_path(cfg.notes_file),
                                          directory / infobox_mod.REJECTED_FILE))
    # A person's choice for a cell outranks an infobox, exactly as it outranks Wikidata - and
    # it outranks the *filename* checks `commons.choose` has just run, which is what
    # `commons.apply_choices` says about a chosen file and what makes the choice a choice: a person
    # has looked at the file, and a filename rule has not (Cusco's `Flag of Cusco (2021).svg`, the
    # department's own `P41`, carries a year a filename rule could misread as a date range). A
    # choice is a person's, not a workaround. The licence and national-flag checks still run after
    # this, as they do for a Wikidata file. A `reject` is the one thing a choice does not outrank,
    # whenever it was recorded. A reading's row (`by` = `reading`) is not loaded - it reaches
    # this path only as an ordinary offer, through every refusal.
    choices = commons_mod.load_choices(Path(cfg.notes_file).with_name(commons_mod.CHOICES_FILE))
    found = commons_mod.choose_offered(found, choices)
    # A question opened since the scan - usually by somebody reading the offers list - holds
    # its file back exactly as the scan would have, unless a choice for this very file answers it.
    found = infobox_mod.hold_asked(found, _asked_roles(cfg), choices)

    session = requests_session()
    standing = [c.filename for c in found if not c.set_aside]
    print(f"reading Commons categories for {len(standing)} files...")
    found = commons_mod.apply_categories(found, commons_mod.categories(standing, session))
    standing = [c.filename for c in found if not c.set_aside]
    print(f"reading licences for {len(standing)} files...")
    licences = commons_mod.metadata(standing, session)
    found = commons_mod.apply_licences(found, licences)

    # The national-flag refusal: the country's own flag on a subdivision's article. Evidence, not a name guess.
    scope = {o.country for o in offers}
    pages = _english_pages(scope)
    national = _national_evidence(cfg, scope, pages, layers, tables)
    in_use = _files_in_use(layers, tables)
    names = [c.filename for c in found if not c.set_aside]
    names += [n for code in scope for n in national.get(code, ())]
    redirects = infobox_mod.canonical(names, session) if names else {}

    def left():
        return sum(1 for c in found if not c.set_aside)

    print(f"  evidence: {sum(len(v) for v in national.values())} national file(s) for "
          f"{len(national)} countries; {len(in_use)} file(s) already a region's card")
    before = left()
    found = infobox_mod.refuse_national(found, national, redirects)
    print(f"  {before - left()} refused: the country's own flag or emblem, by filename")
    before = left()
    found = infobox_mod.refuse_duplicates(found, in_use, redirects)
    print(f"  {before - left()} refused: already another region's card")

    chosen = [c for c in found if not c.set_aside]
    reasons = collections.Counter(c.set_aside for c in found if c.set_aside)
    print(f"\n{len(offers)} offer(s) in {len({o.country for o in offers})} countries: "
          f"{len(chosen)} to stage")
    for reason, count in reasons.most_common():
        print(f"  {count:5d} set aside: {reason}")
    formats = collections.Counter(c.filename.rsplit('.', 1)[-1].lower() for c in chosen)
    print("  formats: " + ", ".join(f"{n} {f}" for f, n in formats.most_common()))
    if not apply:
        _write_infobox_fetch(cfg, found, [], [])
        print("\ndry run: nothing downloaded or staged. Add --apply to fetch.")
        return 0

    def progress(done, total):
        if done % 25 == 0 or done == total:
            print(f"  {done}/{total}", flush=True)

    print(f"\nstoring all {len({c.filename for c in found})} candidate files in "
          f"{commons_mod.STORE_DIR}...")
    stored, already, store_failed = commons_mod.store(found, commons_mod.STORE_DIR, session,
                                                     licences, today, progress)
    # A store failure is reported rather than fatal, and only a *chosen* file that does not
    # arrive makes the run fail. A file that is not on Commons is fetched from English Wikipedia
    # instead (`commons.addresses`), which is where the emblem parameters this path reads
    # usually point - so what fails here is a file neither wiki holds.
    print(f"  {stored} downloaded, {already} already stored, {len(store_failed)} not on Commons")
    for name, reason in store_failed[:5]:
        print(f"    {name[:60]}: {reason[:60]}")

    # The picture check, which needs the bytes: the same design under another filename.
    def file_of(candidate):
        path = commons_mod.STORE_DIR / commons_mod.store_name(candidate.filename)
        return path if path.exists() and path.stat().st_size else None

    def national_file_of(country, role):
        for asset_role, _, path in assets_mod.find_layered(layers, country, tables):
            if asset_role == infobox_mod.ASSET_ROLE[role]:
                return path
        for name in sorted(national.get(country, ())):
            path = commons_mod.STORE_DIR / commons_mod.store_name(name)
            if path.exists() and path.stat().st_size:
                return path
        return None

    before = sum(1 for c in found if not c.set_aside)
    found = infobox_mod.refuse_national_pictures(found, file_of, national_file_of)
    print(f"  {before - sum(1 for c in found if not c.set_aside)} refused: the same picture as "
          f"the country's own")

    chosen = [c for c in found if not c.set_aside]
    staged, missing = commons_mod.stage_from_store(chosen, directory, commons_mod.STORE_DIR)
    note = {(o.code, o.role): o.note for o in offers}
    rows = [{"file": c.target, "source": commons_mod.page_for(c, licences),
             "licence": licences.get(c.filename, {}).get("licence", ""),
             "credit": licences.get(c.filename, {}).get("credit", ""),
             "note": note.get((c.code, c.role), ""), "keyline": ""}
            for c in staged]
    path = commons_mod.add_sources(directory, rows)
    report = _write_infobox_fetch(cfg, found, staged, missing)
    print(f"\n{len(staged)} staged into {directory}; {len(missing)} had no stored file")
    for candidate in missing:
        print(f"  MISSING {candidate.code} {candidate.role}: {candidate.filename}",
              file=sys.stderr)
    print(f"wrote {path}\n      {report}")
    return 0 if not missing else 1


def _write_infobox_fetch(cfg: RunConfig, found, staged, missing) -> Path:
    """Every decision this run made, staged or refused, as a report a person can re-read."""
    import json as _json

    staged_names = {(c.code, c.role) for c in staged}
    rows = [{"code": c.code, "role": c.role, "filename": c.filename,
             "set_aside": c.set_aside, "detail": c.detail,
             "staged": (c.code, c.role) in staged_names} for c in found]
    rows.sort(key=lambda r: (r["code"], r["role"]))
    path = Path(cfg.reports_dir) / "infobox_fetch.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_json.dumps({"rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def _commons_categories(cfg: RunConfig, words: list[str], item_statements: bool = False) -> int:
    """Walk each undecided region's own Commons category for a flag or emblem.

    The pairs are every `(region, flag|emblem)` no asset layer fills and `no_image.tsv` does not
    rule, over the regions `--image-coverage` counts; an ISO3 narrows to a country, and a region
    code named outright is walked for both roles whatever it holds - which is how a walk is
    checked against cards already made. A region's own category is the one its joined Wikidata
    item names (`commons.item_categories`); the matching rule and the checks are
    `commons.finds_for` and `commons.judge_walk`. Every API answer is cached in the store, so an
    interrupted walk resumes; the candidates are downloaded into `data/commons_store/`, which no
    build reads, and **nothing is staged**: the output is `reports/commons_category_offers.tsv`.
    With ``item_statements`` an item's category is read through Wikidata's `api.php`, not the
    query service.
    """
    import time as _time

    from . import commons as commons_mod
    from . import english as en
    from . import infobox as infobox_mod
    from . import wikidata as wikidata_mod

    started = _time.monotonic()
    regions = _image_regions(cfg)
    known = set(regions)
    countries = {w for w in words if len(w) == 3 and w.isalpha()}
    named = [w for w in words if w not in countries]
    unknown = [w for w in named if w not in known]
    if unknown:
        raise SystemExit(f"not a region the reports know: {', '.join(unknown)}")
    if words:
        regions = [c for c in regions if c in named or notedata.country_of(c) in countries]
    layers = cfg.asset_layers
    tables = {Path(d): assets_mod.load_attribution(d) for d in layers}
    ruled = noimage.load(noimage.table_path(cfg.notes_file))
    held = {code: assets_mod.find_layered(layers, code, tables) for code in regions}
    pairs: list[tuple[str, str]] = []
    for code in regions:
        have = {role for role, _, _ in held[code]}
        for role, asset_role in commons_mod.WALK_ASSET_ROLE.items():
            if code in named or (asset_role not in have and (code, asset_role) not in ruled):
                pairs.append((code, role))
    codes = sorted({code for code, _ in pairs})
    print(f"{len(pairs)} (region, role) pair(s) to walk over {len(codes)} regions")

    records = {r.code: r for r in wikidata_mod.require_report(cfg.reports_dir)}
    # Where the deck now keys a region on its ISO code and the report still on the GADM code it
    # was pulled under (Iraq's `IQ-BA` is the report's `IRQ.2_1`, joined on `IQ-BA`), the join is
    # the report's own `external` - a code, and only where exactly one record carries it.
    by_external = collections.defaultdict(list)
    for record in records.values():
        by_external[str(record.external)].append(record.code)
    alias = {code: by_external[code][0] for code in codes
             if code not in records and len(by_external.get(code, ())) == 1}
    no_root: dict[str, str] = {}
    item_of: dict[str, str] = {}
    for code in codes:
        items = tuple(getattr(records.get(alias.get(code, code)), "item", ()) or ())
        if len(items) == 1:
            item_of[code] = items[0]
        else:
            no_root[code] = "no Wikidata item joined" if not items else "several Wikidata items joined"
    session = requests_session()
    cache = commons_mod.WalkCache(commons_mod.STORE_DIR / commons_mod.CATEGORY_CACHE_FILE)
    wanted_items = sorted({q for q in item_of.values() if not cache.has("item", q)})
    if wanted_items:
        print(f"reading P373 and Commons sitelinks for {len(wanted_items)} items...")
        read_items = commons_mod.item_categories_api if item_statements else commons_mod.item_categories
        for q, roots in read_items(wanted_items, session).items():
            cache.put("item", q, roots)

    calls = [0]

    def members_of(title):
        if not cache.has("members", title):
            cache.put("members", title, commons_mod.category_members(title, session))
            calls[0] += 1
        return cache.get("members", title)

    finds: list = []
    skipped = collections.Counter()
    roles_of = collections.defaultdict(set)
    for code, role in pairs:
        roles_of[code].add(role)
    for number, code in enumerate(codes, start=1):
        roots = [tuple(r) for r in cache.get("item", item_of.get(code, ""), []) or []]
        if code in item_of and not roots:
            no_root[code] = "its Wikidata item names no Commons category"
        if roots:
            found, passed = commons_mod.finds_for(code, roots, members_of, tuple(roles_of[code]))
            finds += found
            skipped.update(why for _, why in passed)
        if number % 50 == 0 or number == len(codes):
            print(f"  {number}/{len(codes)} regions walked, {calls[0]} categories asked, "
                  f"{len(finds)} candidates, {_time.monotonic() - started:.0f}s", flush=True)

    # The two per-file questions, asked only of files no filename check has already refused.
    def cheap_refusal(name):
        return (commons_mod.NOT_THE_PICTURE.search(name.rsplit(".", 1)[0])
                or commons_mod.NOT_CURRENT.search(name))

    names = sorted({f.filename for f in finds if not cheap_refusal(f.filename)})
    for kind, ask in (("categories", lambda batch: commons_mod.categories(batch, session)),
                      ("meta", lambda batch: commons_mod.metadata(batch, session, fallback=False))):
        missing = [n for n in names if not cache.has(kind, n)]
        if missing:
            print(f"reading {kind} for {len(missing)} files...")
        for start in range(0, len(missing), commons_mod.METADATA_BATCH):
            batch = missing[start:start + commons_mod.METADATA_BATCH]
            answer = ask(batch)
            for n in batch:
                cache.put(kind, n, answer.get(n, [] if kind == "categories" else {}))

    try:
        entered = notedata.load(cfg.notes_file, BoundaryStore.from_config(cfg).alpha2_to_alpha3())
    except notedata.NoteDataError:
        entered = notedata.EMPTY
    def by_deck_code(found):
        return {code: found[alias.get(code, code)] for code in codes if alias.get(code, code) in found}

    looked_up = set(codes) | set(alias.values())
    pages = by_deck_code(_english_pages(looked_up))
    capital_pages = by_deck_code(_capital_pages(looked_up))
    vocab = en.vocabulary(notedata.load_types(cfg.types_file))
    native = notedata.load_type_words(notedata.type_words_path(cfg.types_file))
    rejected = set()
    for code, role, name in infobox_mod.rejected_files(
            infobox_mod.table_path(cfg.notes_file), datasets.path("commons") / infobox_mod.REJECTED_FILE):
        rejected.add((code, "arms" if role == "seal" else role, name))
    choices_path = Path(cfg.notes_file).with_name(commons_mod.CHOICES_FILE)
    on_card = {}
    for code in codes:
        for role, _, path in held.get(code, ()):
            row = tables.get(Path(path).parent, {}).get(Path(path).name, {})
            url = row.get("source", "")
            if "File:" in url:
                from urllib.parse import unquote

                on_card.setdefault((code, "flag" if role == "flag" else "arms"), infobox_mod.normalise(
                    unquote(url.rsplit("File:", 1)[-1]).replace("_", " ")))
    country_scope = {notedata.country_of(c) for c in codes}
    evidence = commons_mod.WalkEvidence(
        rejected=rejected,
        chosen={key: value[0] for key, value in commons_mod.load_choices(choices_path).items()},
        file_categories={n: cache.get("categories", n, []) for n in names},
        licences={n: cache.get("meta", n, {}) for n in names},
        capital_files=_capital_files(capital_pages, pages),
        capitals={code: infobox_mod.capital_names(
            (entered.for_code(code) or {}).get("capitalEng", "")) for code in codes},
        regions=_region_names(cfg, codes, entered), is_type=vocab.is_type,
        native={code: tuple(notedata.type_words_for(native, notedata.country_of(code)))
                for code in codes},
        own=by_deck_code(_own_files(cfg, looked_up)), coextensive=_coextensive(pages, capital_pages),
        used=_files_in_use(layers, tables), on_card=on_card,
        national=_national_evidence(cfg, country_scope, _english_pages(country_scope), layers,
                                    tables),
        filled={code: {role for role, _, _ in held.get(code, ())} for code in codes},
        ruled=set(ruled), asked=_asked_roles(cfg))
    rows = commons_mod.judge_walk(finds, evidence)

    # The store: every candidate a person might still want, under its own Commons filename.
    not_stored = {commons_mod.WALK_NOT_PICTURE, commons_mod.WALK_PHOTO, commons_mod.WALK_REJECTED,
                  commons_mod.WALK_NO_LICENCE, commons_mod.WALK_ON_ITS_CARD}
    keep = [commons_mod.Candidate(r["code"], r["role"], r["file"],
                                  "" if r["state"] == commons_mod.WALK_OFFER else r["state"],
                                  f"found in the Commons category {r['category']}")
            for r in rows if r["state"] not in not_stored]
    if keep:
        print(f"storing {len({c.filename for c in keep})} candidate file(s) in {commons_mod.STORE_DIR}...")

        def progress(done, total):
            if done % 50 == 0 or done == total:
                print(f"  {done}/{total}", flush=True)

        stored, already, failed = commons_mod.store(
            keep, commons_mod.STORE_DIR, session, {n: cache.get("meta", n, {}) for n in names},
            _today(), progress)
        print(f"  {stored} downloaded, {already} already stored, {len(failed)} failed")

    def file_of(row):
        path = commons_mod.STORE_DIR / commons_mod.store_name(row["file"])
        return path if path.exists() and path.stat().st_size else None

    def national_file_of(country, role):
        for asset_role, _, path in assets_mod.find_layered(layers, country, tables):
            if asset_role == commons_mod.WALK_ASSET_ROLE[role]:
                return path
        return None

    def other_role_files(code, role):
        other = "emblem" if role == "flag" else "flag"
        return [path for asset_role, _, path in held.get(code, ()) if asset_role == other]

    rows = commons_mod.refuse_walk_pictures(rows, file_of, national_file_of, other_role_files)
    for row in rows:
        row["layers"] = ";".join(f"{role}{ordinal}={infobox_mod._short(path)}"
                                 for role, ordinal, path in held.get(row["code"], ()))
    path = commons_mod.write_category_offers(rows, cfg.reports_dir, codes if words else None)

    with_find = {(r["code"], r["role"]) for r in rows}
    with_offer = {(r["code"], r["role"]) for r in rows if r["state"] == commons_mod.WALK_OFFER}
    print(f"\n{len(pairs)} pair(s) walked; {len(with_find)} with any candidate, "
          f"{len(with_offer)} with an offer; {len(rows)} candidate row(s)")
    for (state, role), count in sorted(collections.Counter((r["state"], r["role"]) for r in rows).items()):
        print(f"  {count:5d}  {role:<5} {state}")
    print(f"  regions with no category to walk: " + ", ".join(
        f"{n} {why}" for why, n in collections.Counter(no_root.values()).most_common()))
    print(f"  subcategories not entered: " + ", ".join(
        f"{n} {why}" for why, n in skipped.most_common()))
    print(f"{calls[0]} categories asked this run; {_time.monotonic() - started:.0f}s\nwrote {path}")
    return 0


def _fetch_commons_codes(store: BoundaryStore, words: list[str], cards=None) -> list[str]:
    """The cards `--fetch-commons` reads for, in the order named: a country, then every card
    under it; any other card of the deck for itself alone (:func:`_split_words`)."""
    countries, named = _split_words(store, words, cards)
    codes: list[str] = []
    for word in dict.fromkeys(words):
        codes.append(word)
        if word in named:
            continue
        try:
            codes += [c.value for c in store.adm1_codes(word, store.subdivision_source(word))]
        except (LookupError, RuntimeError, FileNotFoundError) as exc:
            print(f"  {word}: no subdivisions ({exc})", file=sys.stderr)
    return codes


def _fetch_commons(cfg: RunConfig, countries: list[str], directory: Path, *,
                   item_statements: bool = False, dry_run: bool = False, cards=None) -> int:
    """Fetch the flags and emblems Wikidata names for some countries, into a staging folder.

    Never into `assets/media/`. Fetching is mechanical; deciding a file belongs on a card is
    not, so what lands here is a candidate set to look at - and a build can be pointed at it
    with `[paths] assets` to see real cards without anything unverified being committed.

    Three currentness signals decide what is fetched - Wikidata's own statement, the filename,
    and Commons' categories - and a region left with nothing trusted is reported rather than
    silently skipped, so `--questions` can put it in front of a person.

    A word that is a card and no country names that card alone. With ``item_statements`` the
    statements are read from each region's own Wikidata item through `api.php`, not from the
    query service. With ``dry_run`` every question is still asked (statements, categories,
    licences) and every decision printed, and nothing is downloaded, removed or written.

    A file a person staged is never removed or staged over (`commons.staged_by_hand`). A code
    with no Wikidata record and no statement read loses nothing: it is named, and the run
    exits 1, because nothing could be decided for it. A missing report is refused.
    """
    from . import commons as commons_mod
    from . import wikidata as wikidata_mod

    if not countries:
        print("name the countries to fetch for, e.g. `--fetch-commons EST LTU`",
              file=sys.stderr)
        return 2
    records = {r.code: r for r in wikidata_mod.require_report(cfg.reports_dir)}

    store = BoundaryStore.from_config(cfg)
    codes = _fetch_commons_codes(store, countries, cards)

    session = requests_session()

    # 1. What Wikidata's own statements say - rank and end dates, which the truthy pull hid.
    print(f"reading flag and emblem statements for {len(codes)} regions...")
    if item_statements:
        # From each region's own item, through Wikidata's api.php: no query-service request.
        found_statements = commons_mod.item_statements(
            {c: tuple(records[c].item or ()) for c in codes if c in records}, session)
    else:
        item_keys = {c: records[c].external for c in codes
                     if c in records and str(records[c].external).startswith("Q")}
        countries_keys = {c: records[c].external for c in codes
                          if c in records and "." not in c and "-" not in c and c not in item_keys}
        subdivision_keys = {c: records[c].external for c in codes
                            if c in records and c not in countries_keys and c not in item_keys}
        found_statements = {}
        found_statements.update(commons_mod.statements(countries_keys, wikidata_mod.ISO_ALPHA3,
                                                       session))
        found_statements.update(commons_mod.statements(subdivision_keys, wikidata_mod.ISO_3166_2,
                                                        session))
        found_statements.update(commons_mod.statements(item_keys, wikidata_mod.ITEM, session))
    found = commons_mod.candidates(records, codes, found_statements, _today())

    # 2. What Commons' categories say about the files still standing.
    standing = [c.filename for c in found if not c.set_aside]
    print(f"reading Commons categories for {len(standing)} files...")
    found = commons_mod.apply_categories(found, commons_mod.categories(standing, session))
    from . import infobox as infobox_mod

    # 3. Where an earlier infobox comparison found Wikipedia showing a file a category set
    #    aside, Wikidata and Wikipedia agree against one category, and the file comes back.
    shown = [(c.code, c.role, c.infobox) for c in infobox_mod.load_report(cfg.reports_dir)
             if c.verdict == infobox_mod.OFFERS_REJECTED]
    if shown:
        doubted = [c.filename for c in found if c.set_aside == commons_mod.SET_ASIDE_CATEGORY]
        print(f"checking {len(shown)} infobox file(s) against {len(doubted)} category set-asides...")
        redirects = infobox_mod.canonical([name for _, _, name in shown] + doubted, session)
        before = sum(1 for c in found if c.set_aside == commons_mod.SET_ASIDE_CATEGORY)
        found = commons_mod.apply_corroboration(found, shown, redirects)
        after = sum(1 for c in found if c.set_aside == commons_mod.SET_ASIDE_CATEGORY)
        print(f"  {before - after} taken back: Wikipedia's infobox shows the file too")
    # 4. What an earlier infobox comparison rejected stays rejected, or a rerun downloads it back.
    rejected = infobox_mod.rejected_files(infobox_mod.table_path(cfg.notes_file),
                                          directory / infobox_mod.REJECTED_FILE)
    found = commons_mod.apply_rejections(found, rejected)
    # 5. A file a person chose replaces whatever Wikidata named for that cell - except a file
    #    ruled `reject`, which no choice re-admits. A reading's row is not loaded here.
    choices = commons_mod.load_choices(Path(cfg.notes_file).with_name(commons_mod.CHOICES_FILE))
    found = commons_mod.apply_choices(found, choices, codes, rejected)
    # 6. A file no wiki publishes a licence for is not staged. Read before downloading, so an
    #    unlicensed file is never fetched rather than fetched and then flagged. Commons is asked
    #    first; whatever it answers nothing for is asked of English Wikipedia, which is where a
    #    non-free upload lives - licence, rationale and bytes alike (`commons.local_metadata`).
    standing = [c.filename for c in found if not c.set_aside]
    print(f"reading licences for {len(standing)} files...")
    licences = commons_mod.metadata(standing, session)
    found = commons_mod.apply_licences(found, licences)
    # 6b. A seal stands in for the arms only where no coat of arms survived all of the above.
    found = commons_mod.apply_seals(found)

    chosen = [c for c in found if not c.set_aside]
    reasons = collections.Counter(c.set_aside for c in found if c.set_aside)
    print(f"\n{len(codes)} regions in {len(countries)} countries: "
          f"{len(chosen)} files to fetch")
    for reason, count in reasons.most_common():
        print(f"  {count:5d} set aside: {reason}")

    # 7. A slot a person filled is theirs: nothing is staged over it.
    from .assets import source_name

    chosen, held = commons_mod.hold_hand_slots(chosen, directory)
    staged_rows = commons_mod.load_attribution_rows(directory)
    for candidate, name in held:
        same = source_name(staged_rows[name].get("source", "")) == candidate.filename.replace("_", " ").lower()
        print(f"  {candidate.code:<12} {candidate.role:<5} kept {name}, staged by hand"
              + ("" if same else f"; {candidate.filename} not staged over it"))
    # 7a. Stale staged files go before anything is fetched: the build finds assets by name. Only
    #     a code whose statements were read can have a file no longer chosen.
    not_read = commons_mod.unread(codes, records, found_statements)
    read = [c for c in codes if c not in set(not_read)]
    removed = commons_mod.prune(directory, read, chosen, dry_run=dry_run)
    for path in removed:
        print(f"  {'would remove' if dry_run else 'removed'} from staging, no longer chosen: {path.name}")
    if not_read:
        print(f"{len(not_read)} region(s) not read - no Wikidata record or statement, so nothing of "
              f"theirs is removed: {' '.join(not_read)}", file=sys.stderr)
        unrecorded = [c for c in not_read if c not in records]
        if unrecorded:
            print(f"  {Path(cfg.reports_dir) / wikidata_mod.REPORT_FILE} has no record for {len(unrecorded)} of them; "
                  f"refresh it with `{wikidata_mod.REPORT_COMMAND} CODE ...`", file=sys.stderr)
    if dry_run:
        for candidate in sorted(found, key=lambda c: (c.code, c.role, c.filename)):
            meta = licences.get(candidate.filename, {})
            if candidate.set_aside:
                print(f"  {candidate.code:<12} {candidate.role:<5} set aside: {candidate.filename} - "
                      f"{candidate.set_aside}{' (' + candidate.detail + ')' if candidate.detail else ''}")
            else:
                print(f"  {candidate.code:<12} {candidate.role:<5} would stage {candidate.target} <- "
                      f"{candidate.filename} [{meta.get('licence', '') or 'no licence read'}]")
        for name, match, gap in commons_mod.unstage_duplicate_seals(directory, cfg.asset_layers, dry_run=True):
            print(f"  would unstage {name}: the same picture as {Path(match).name} (distance {gap})")
        with_statements = sum(1 for c in codes if c in found_statements)
        print(f"{with_statements} of {len(codes)} regions had their statements read; "
              f"{len(commons_mod.gaps(found))} region/role pair(s) left with nothing trusted")
        print("dry run: nothing downloaded, removed or written; run again with --apply (and without "
              "--dry-run) to stage")
        return 0 if not not_read else 1

    def progress(done, total):
        if done % 10 == 0 or done == total:
            print(f"  fetched {done}/{total}")

    result = commons_mod.fetch(chosen, directory, session, progress, licences)
    path = commons_mod.write_sources(directory, result.fetched, licences, read, set(choices))
    # 7b. A seal that is the picture the region already shows is not a second emblem.
    for name, match, gap in commons_mod.unstage_duplicate_seals(directory, cfg.asset_layers):
        print(f"  unstaged {name}: the same picture as {Path(match).name} (distance {gap})")
    report = commons_mod.write_report(found, cfg.reports_dir, codes)

    # 8. Every candidate, set aside or not, into the store: source material a build never reads.
    print(f"\nstoring all {len({c.filename for c in found})} candidate files in {commons_mod.STORE_DIR}...")
    stored, already, store_failed = commons_mod.store(found, commons_mod.STORE_DIR, session, licences, _today(),
                                                      progress)
    print(f"  {stored} downloaded, {already} already stored, {len(store_failed)} failed")

    missing = [c for c in result.fetched if not licences.get(c.filename, {}).get("licence")]
    open_gaps = commons_mod.gaps(found)
    print(f"\n{len(result.fetched)} fetched into {directory}; "
          f"{len(result.fetched) - len(missing)} carry a licence, {len(missing)} do not")
    print(f"{len(open_gaps)} region/role pair(s) left with nothing trusted - "
          "run `geo-deck --questions --apply` to queue them")
    for code, role, items in open_gaps[:20]:
        print(f"  {code:<12} {role:<5} {items[0].set_aside}"
              f"{' (' + items[0].detail + ')' if items[0].detail else ''}")
    for candidate, reason in result.failed:
        print(f"  FAILED {candidate.code} {candidate.role}: {reason}", file=sys.stderr)
    print(f"wrote {path}\n      {report}")
    return 0 if not result.failed and not not_read else 1


UNIFORM_STD = 6.0         # opaque pixels this close to one colour read as a blank card
TRANSPARENT_SHARE = 0.02  # an image less than 2% opaque shows nothing


def _prepare_assets(cfg: RunConfig, countries: list[str], detect: bool = False, reread: bool = False) -> int:
    """Rasterise every flag and emblem a deck would use, into the render cache, without maps.

    The asset half of a build, run on its own: an SVG that resvg cannot draw, draws blank or
    draws black is found before a deck is, and the prepared files sit in `build/media/` under the
    fingerprint a later build asks for, so it reuses them. Reads the region list from
    `reports/crosscheck.json`, which carries the names redaction needs, rather than resolving
    3,800 records again.

    `reports/assets.json` records every prepared file - its layer, source, size and the two
    blank-card measurements - and contact sheets of every file a fallback layer supplied go to
    `reports/asset_sheets/`, because what a picture shows is settled by looking at it.

    With ``detect``, every drawn file, in any layer, not yet in `assets/notes/masks.tsv` is first drawn
    unmasked and handed to the text detector (`src/textmask.py`); what it finds is added to the
    table, and this pass then paints it. Every masked asset appears before and after on
    `reports/mask_sheets/`. With ``reread``, boxes already in the table and not painted are read
    again by the recogniser for their card's script (`textmask.scripts_for`: the country's, and its
    native name's), without detecting again.
    """
    from PIL import Image, ImageStat

    regions = _asset_regions(cfg, countries)
    if regions is None:
        return 2
    codes, names, entered, alpha2 = regions
    layers = cfg.asset_layers
    tables = {Path(d): assets_mod.load_attribution(d) for d in layers}
    cache = MediaCache(cfg.build_dir, cfg.fingerprint())
    rows, problems = [], []
    prepared = reused = 0
    # What this run establishes: every basename it found a source for, and the regions whose
    # renders it settled completely. `MediaCache.unreferenced` sweeps against exactly these.
    referenced: set[str] = set()
    visited: set[str] = set()
    mask_file = textmask.table_path(cfg.notes_file)
    if detect:
        _detect_text(cfg, codes, layers, mask_file, names, entered)
    if reread:
        _reread_text(cfg, codes, layers, mask_file, names, entered)
    masks = textmask.load(mask_file)
    scanned = textmask.scanned_shas(mask_file)
    from . import maskreview
    reviews = maskreview.Reviews.for_config(cfg, codes)   # each row's masking verdict
    unmasked_dir = Path(cfg.reports_dir) / "mask_sheets" / "unmasked"
    print(f"preparing flags and emblems for {len(codes)} regions from {', '.join(str(d) for d in layers)}...")
    for number, value in enumerate(codes, start=1):
        code = codes_mod.parse_one(value, alpha2)
        typed = entered.for_code(value) or {}
        redact = assets_mod.redaction_names(*names[value], typed.get("placeEng", ""), typed.get("placeOri", ""))
        settled = True            # did this run establish the whole of this code's renders?
        for role, ordinal, source in assets_mod.find_layered(layers, value, tables):
            asset_name = assets_mod.deck_basename(value, role, ordinal, spec=cfg.asset_spec)
            table = tables[Path(source).parent]
            try:
                assets_mod.attribution_for(table, source)
                keyline = assets_mod.wants_keyline(table, source, role)
                painted = textmask.for_source(masks, source)
                made = assets_mod.prepare_cached(cache, code, source, role, ordinal, cfg.asset_spec,
                                                 keyline, redact, painted)
                if made.rendered:
                    prepared += 1
                else:
                    reused += 1
            except Exception as exc:  # an image that cannot be drawn is a finding, not a crash
                problems.append({"code": value, "file": source.name, "layer": str(Path(source).parent),
                                 "problem": f"{type(exc).__name__}: {str(exc)[:200]}"})
                # Nothing was established about this asset - not even whether it has a twin -
                # so the sweep leaves the whole region alone rather than guessing.
                settled = False
                continue
            referenced.update(f.name for f in made.files)
            rgba = made.question_image()
            alpha = rgba.getchannel("A")
            opaque = sum(alpha.histogram()[128:]) / (rgba.width * rgba.height)
            if opaque:
                mask = alpha.point(lambda a: 255 if a >= 128 else 0)
                spread = max(ImageStat.Stat(rgba.convert("RGB"), mask=mask).stddev)
            else:
                spread = 0.0
            rows.append({"code": value, "role": role, "ordinal": ordinal, "asset": asset_name,
                         "layer": str(Path(source).parent), "source": source.name,
                         "format": source.suffix.lower().lstrip("."), "opaque": round(opaque, 3),
                         "colour_std": round(spread, 1), "masks": len(painted),
                         # The unmasked twin the answer side shows, where the picture the
                         # question asks with is not the picture as published.
                         "full": made.unmasked_basename or "",
                         # The overlay of its paint the question stacks over that twin, where it is one.
                         "overlay": made.overlay_basename or "",
                         # Whether --detect-text has ever looked at this file: a row in masks.tsv.
                         "scanned": textmask.source_sha(source) in scanned,
                         # current:<verdict>, stale:<what changed> or none (mask_review.tsv)
                         "review": reviews.state(value, role, ordinal, source, painted),
                         "blank": opaque < TRANSPARENT_SHARE or spread < UNIFORM_STD})
            if painted:
                unmasked_dir.mkdir(parents=True, exist_ok=True)
                before = unmasked_dir / f"{textmask.source_sha(source)}.png"
                if not before.exists():
                    assets_mod.prepare(source, before, cfg.asset_spec, keyline, redact)
                rows[-1]["unmasked"] = before.as_posix()
        if settled:
            visited.add(value)
        if number % 250 == 0:
            print(f"  {number}/{len(codes)} regions, {prepared} prepared, {reused} reused, {len(problems)} problems",
                  flush=True)
            cache.flush()
    status = _prepare_assets_report(cfg, rows, problems, prepared, reused, cache, visited, referenced, mask_file)
    maskreview.write_render_keys(cfg.build_dir, reviews.pictures)   # what each render was drawn under
    print(f"masking verdicts: {reviews.summary()}")   # reported only: the build never refuses on it
    return status


def _check_masks(cfg: RunConfig, countries: list[str], jobs: int | None = None,
                 unmasked: bool = False, require_review: bool = False) -> int:
    """Is a card's own name still legible on the picture it asks with? See :mod:`src.maskcheck`.

    Every flag and emblem a build draws is rendered as the question shows it - the same
    `assets.prepare` call the build makes, into a scratch folder - and read by a detector more
    sensitive than the one that filled `masks.tsv`, three ways: as it stands, unrolled
    round its centre, and in enlarged tiles. Writes `reports/mask_check.json`; exits 1 while any
    finding is a defect. ``jobs`` splits the regions over that many processes.

    The masking verdicts (:func:`src.maskreview.gate`) join in: a current `name-legible` or
    `damaged` verdict also exits 1, the pictures with no current verdict are reported - failing
    only with ``require_review`` - and the miss rate goes into the report's ``review``.
    """
    import json as _json
    from concurrent.futures import ProcessPoolExecutor

    from . import maskcheck, maskreview

    regions = _asset_regions(cfg, countries)
    if regions is None:
        return 2
    total = len(regions[0])
    jobs = max(1, min(jobs or 1, total or 1))
    print(f"reading the flags and emblems of {total} regions as their cards show them, "
          f"{'/'.join(maskcheck.VARIANTS)}, {jobs} process(es)...", flush=True)
    if jobs == 1:
        parts = [_check_masks_part(cfg, countries, 0, 1, unmasked)]
    else:
        with ProcessPoolExecutor(max_workers=jobs) as pool:
            parts = list(pool.map(_check_masks_part, [cfg] * jobs, [countries] * jobs, range(jobs), [jobs] * jobs,
                                  [unmasked] * jobs))
    looked = sum(p["looked"] for p in parts)
    findings = [maskcheck.Finding(**{**f, "quad": tuple(f["quad"]), "lines": tuple(f["lines"]),
                                     "arc": tuple(tuple(q) for q in f["arc"])})
                for p in parts for f in p["findings"]]
    table = [maskcheck.Finding(**{**f, "quad": tuple(f["quad"]), "lines": tuple(f["lines"]),
                                  "arc": tuple(tuple(q) for q in f["arc"])})
             for p in parts for f in p["table"]]
    problems = [x for p in parts for x in p["problems"]]
    read = {asset: lines for p in parts for asset, lines in p["readings"].items()}
    findings.sort(key=lambda f: (f.asset, f.variant))
    table.sort(key=lambda f: f.asset)

    review = None
    if not unmasked:
        review = maskreview.gate(maskreview.load(maskreview.path_for(cfg.notes_file)),
                                 maskreview.from_plain(d for p in parts for d in p.get("drawn", [])),
                                 {f.asset.rsplit(".", 1)[0] for f in findings + table}, require_review)
    report = Path(cfg.reports_dir) / (maskcheck.UNMASKED_REPORT_FILE if unmasked else maskcheck.REPORT_FILE)
    report.write_text(_json.dumps({"looked_at": looked, "unmasked": unmasked, "variants": list(maskcheck.VARIANTS),
                                   "seconds": round(sum(p["seconds"] for p in parts), 1),
                                   "findings": [f.as_dict() for f in findings],
                                   "table": [f.as_dict() for f in table], "problems": problems,
                                   "readings": dict(sorted(read.items())), "review": review},
                                  ensure_ascii=False, indent=1), encoding="utf-8")
    assets_with = lambda items, place: sorted({f.asset for f in items if f.where == place})  # noqa: E731
    print(f"\n{looked} pictures read; {len(problems)} could not be drawn; "
          f"{sum(p['seconds'] for p in parts) / max(1, looked):.2f} s of reading a picture")
    for place in (*maskcheck.DEFECTS, maskcheck.RULED, maskcheck.PAINTED_INSIDE):
        print(f"  name legible, {place:<14} {len(assets_with(findings, place)):4d} pictures "
              f"(table readings: {len(assets_with(table, place))})")
    for variant in maskcheck.VARIANTS:
        print(f"  found by {variant:<6} {len({f.asset for f in findings if f.variant == variant}):4d} pictures")
    defects = [f for f in findings + table if f.where in maskcheck.DEFECTS]
    for f in sorted(defects, key=lambda f: (f.asset, f.where, f.variant)):
        print(f"  {f.where:<14} {f.asset:<20} {f.variant:<6} {f.kind:<9} `{f.reading}` {f.score} ({f.reader}) "
              f"lines {list(f.lines)}")
    for line in (maskreview.gate_lines(review) if review else []):
        print(line)
    print(f"every finding in {report}")
    return 0 if unmasked else 1 if (defects or review["exit"]) else 0


def _check_masks_part(cfg: RunConfig, countries: list[str], index: int, of: int,
                      unmasked: bool = False) -> dict:
    """One process's share of `--check-masks`: every ``of``-th region from ``index``, as plain data."""
    import tempfile
    import time

    from PIL import Image

    from . import english
    from . import maskcheck

    codes, names, entered, alpha2 = _asset_regions(cfg, countries)
    shared = _shared_words(codes, names, entered,
                           notedata.load_type_words(notedata.type_words_path(cfg.types_file)))
    affixes = _native_affixes(entered)
    codes = list(codes)[index::of]
    layers = cfg.asset_layers
    tables = {Path(d): assets_mod.load_attribution(d) for d in layers}
    mask_file = textmask.table_path(cfg.notes_file)
    masks = textmask.load(mask_file)
    by_sha: dict[str, list[tuple[int, dict]]] = collections.defaultdict(list)
    for line, row in enumerate(textmask.read_rows(mask_file) if mask_file and mask_file.exists() else [], start=2):
        by_sha[row["sha"]].append((line, row))
    vocab = english.vocabulary(notedata.load_types(cfg.types_file))
    from . import maskreview
    reviews = maskreview.Reviews.for_config(cfg, codes, with_rows=False)   # the verdicts' keys
    # Side by side, each process's onnxruntime gets its share of the cores: left at "all", four
    # processes took longer than one.
    threads = max(1, (os.cpu_count() or 1) // of) if of > 1 else None
    detector = textmask.Detector(Path(cfg.data_dir).parent / textmask.MODELS_DIR, maskcheck.SENSITIVE, threads)
    reader = maskcheck.Reader(detector)
    findings: list[maskcheck.Finding] = []
    table: list[maskcheck.Finding] = []
    problems, looked, seconds = [], 0, 0.0
    read: dict[str, list] = {}
    with tempfile.TemporaryDirectory() as scratch:
        for number, value in enumerate(codes, start=1):
            typed = entered.for_code(value) or {}
            card_names = [*names[value], typed.get("placeEng", ""), typed.get("placeOri", "")]
            country = notedata.country_of(value)
            forms = maskcheck.name_forms(card_names, vocab, affixes.get(country) if country != value else None)
            parts = maskcheck.name_parts(card_names, vocab, shared.get(country, ()) if country != value else ())
            short = maskcheck.short_forms(card_names, vocab)
            abbreviations = maskcheck.initials(card_names, vocab)
            redact = assets_mod.redaction_names(*card_names)
            scripts = textmask.scripts_for(notedata.country_of(value), _native_name(value, names, entered))
            for role, ordinal, source in assets_mod.find_layered(layers, value, tables):
                asset = assets_mod.deck_basename(value, role, ordinal)
                sha = textmask.source_sha(source)
                reviews.picture(value, role, ordinal, source, textmask.for_source(masks, source), sha)
                target = Path(scratch) / asset
                try:
                    keyline = assets_mod.wants_keyline(tables[Path(source).parent], source, role)
                    assets_mod.prepare(source, target, cfg.asset_spec, keyline, redact,
                                       () if unmasked else textmask.for_source(masks, source))
                    started = time.perf_counter()
                    with Image.open(target) as image:
                        lines = reader.lines(image.convert("RGBA"), scripts)
                    seconds += time.perf_counter() - started
                except Exception as exc:  # noqa: BLE001 - a picture that cannot be read is reported
                    problems.append({"code": value, "file": source.name, "problem": f"{type(exc).__name__}: {exc}"[:200]})
                    continue
                looked += 1
                file = _relative(source)
                # Every reading is kept, so the matching can be revised without reading again.
                read[asset] = [[list(line.quad), [[r.reader, r.text, round(r.score, 2)] for r in line.readings
                                                  if r.text.strip()], line.variant] for line in lines]
                for line in lines:
                    for reading in line.readings:
                        found = maskcheck.match(reading.text, forms, parts, short, abbreviations)
                        if found:
                            place, there = maskcheck.where(line.quad, by_sha.get(sha, []), line.arc)
                            findings.append(maskcheck.Finding(value, asset, file, sha, reading.text, reading.reader,
                                                              round(reading.score, 2), found[0], found[1], place,
                                                              line.quad, tuple(there), line.variant, line.arc))
                            break
                table += maskcheck.table_findings(value, asset, file, sha, by_sha.get(sha, []), forms, parts, short,
                                                  abbreviations)
            if number % 100 == 0:
                print(f"  [{index + 1}/{of}] {number}/{len(codes)} regions, {looked} pictures, "
                      f"{len(findings)} findings", flush=True)
    return {"looked": looked, "seconds": seconds, "findings": [f.as_dict() for f in findings],
            "table": [f.as_dict() for f in table], "problems": problems, "readings": read,
            "drawn": [maskreview.plain(d) for d in reviews.pictures.values()]}


def _asset_codes(store: BoundaryStore, words: list[str], reported: list[str], cards=None,
                 second_level=None) -> list[str]:
    """The cards the flag-and-emblem passes visit.

    With no word: the crosscheck report's regions, and the second-level cards
    (`second_level_units.tsv`), which that report does not list. With words: a named country's
    cards from the boundary store, which is current - the report lags a source switch (Latvia's
    LV-077 was missing from it, its retired LV-102 present) - and any other card of the deck
    for itself alone (:func:`_split_words`).
    """
    if not words:
        if second_level is None:
            from . import secondlevel

            second_level = secondlevel.units()
        return sorted({*reported, *second_level})
    countries, named = _split_words(store, words, cards)
    current = list(named)
    for iso3 in sorted(countries):
        current.append(iso3)
        try:
            current += [c.value for c in store.adm1_codes(iso3, store.subdivision_source(iso3))]
        except (LookupError, RuntimeError, FileNotFoundError):
            pass
    return sorted(set(current))


def _asset_regions(cfg: RunConfig, countries: list[str]):
    """``(codes, names, entered, alpha2)`` for the flag-and-emblem passes, or None with a message.

    Reads the region list from `reports/crosscheck.json`, which carries the names redaction
    needs; a named country's regions come from the boundary store instead, which is current.
    """
    import json as _json

    path = Path(cfg.reports_dir) / "crosscheck.json"
    if not path.exists():
        print("no crosscheck report - run `geo-deck --crosscheck` first", file=sys.stderr)
        return None
    names: dict[str, list[str]] = collections.defaultdict(list)
    for row in _json.loads(path.read_text(encoding="utf-8"))["rows"]:
        names[row["code"]].append(row.get("name", ""))
        if row["field"] == "placeOri":
            names[row["code"]].append(row.get("ours", "") or "")
    store = BoundaryStore.from_config(cfg)
    alpha2 = store.alpha2_to_alpha3()
    codes = _asset_codes(store, countries, sorted(names))
    # Redact with the names the deck build redacts with - the dataset's own record - so the picture
    # `--prepare-assets` writes and `--check-masks` reads is the one the deck ships: the report's names may
    # carry type words the dataset's do not, which would key the masked picture apart.
    # The report's names stand only where the store cannot resolve a code.
    for value in sorted({*codes, *(notedata.country_of(c) for c in codes)}):
        try:
            record = store.record(codes_mod.parse_one(value, alpha2))
        except (LookupError, RuntimeError, FileNotFoundError, ValueError):
            continue
        names[value] = [record.name_en or "", record.name_native or ""]
    try:
        entered = notedata.load(cfg.notes_file, alpha2)
    except notedata.NoteDataError:
        entered = notedata.EMPTY
    return codes, names, entered, alpha2


def _question_picture(cache, row: dict):
    """The picture a card's question shows for one `reports/assets.json` row: its masked copy, or its unmasked twin with
    the overlay of its paint stacked over it."""
    files = ((cache.path(row["full"]), cache.path(row["overlay"])) if row.get("overlay")
             else (cache.path(row["asset"]),))
    return assets_mod.question_image(files)


def _prepare_assets_report(cfg: RunConfig, rows, problems, prepared: int, reused: int, cache,
                           visited: set[str], referenced: set[str], mask_file) -> int:
    """The second half of :func:`_prepare_assets`: the sweep, the report and the sheets."""
    import json as _json

    from PIL import Image, ImageDraw

    # Sweep what this run has just shown nothing refers to: an unmasked twin whose mask was
    # turned off, a render whose slot moved, a picture that went. Scoped to the regions this
    # run actually visited and to flags and emblems - `--prepare-assets` takes a subset of
    # countries, and "everything not touched this run" would delete another country's cache.
    swept = cache.forget(cache.unreferenced(visited, referenced))
    cache.flush()

    report = Path(cfg.reports_dir) / "assets.json"
    report.write_text(_json.dumps({"assets": rows, "problems": problems, "swept": swept},
                                  ensure_ascii=False, indent=1),
                      encoding="utf-8")
    by_layer = collections.Counter(r["layer"] for r in rows)
    print(f"\n{len(rows)} assets ready ({prepared} prepared, {reused} reused); {len(problems)} could not be drawn")
    if swept:
        print(f"  swept {len(swept)} cached render(s) nothing refers to any more: "
              f"{', '.join(swept[:8])}{' ...' if len(swept) > 8 else ''}")
    for layer, count in by_layer.most_common():
        blank = sum(1 for r in rows if r["layer"] == layer and r["blank"])
        print(f"  {count:5d} from {layer}  ({blank} look blank)")
    for p in problems[:20]:
        print(f"  PROBLEM {p['code']:<12} {p['file']}: {p['problem']}")
    for r in [r for r in rows if r["blank"]][:20]:
        print(f"  BLANK?  {r['code']:<12} {r['source']} (opaque {r['opaque']}, colour spread {r['colour_std']})")
    unscanned = textmask.unscanned_line([r["source"] for r in rows if not r.get("scanned", True)])
    if unscanned:
        print(unscanned)

    # Contact sheets of what the fallback layers supplied: looked at, not scored.
    sheets = Path(cfg.reports_dir) / "asset_sheets"
    sheets.mkdir(parents=True, exist_ok=True)
    for stale in sheets.glob("*.png"):
        stale.unlink()
    fallback = [r for r in rows if Path(r["layer"]) != Path(cfg.assets_dir)]
    per_sheet, columns, cell_w, cell_h = 40, 8, 230, 170
    for start in range(0, len(fallback), per_sheet):
        chunk = fallback[start:start + per_sheet]
        sheet = Image.new("RGB", (cell_w * columns, cell_h * ((len(chunk) + columns - 1) // columns)), "white")
        draw = ImageDraw.Draw(sheet)
        for i, r in enumerate(chunk):
            x, y = (i % columns) * cell_w, (i // columns) * cell_h
            thumb = _question_picture(cache, r)
            thumb.thumbnail((cell_w - 10, cell_h - 26))
            ground = Image.new("RGBA", thumb.size, (255, 255, 255, 255))
            ground.alpha_composite(thumb)
            sheet.paste(ground.convert("RGB"), (x + 5, y + 18))
            draw.text((x + 5, y + 3), (r["asset"] + (" BLANK?" if r["blank"] else ""))[:36], fill="black")
        sheet.save(sheets / f"sheet-{start // per_sheet + 1:03d}.png")
    print(f"every asset in {report}; {len(fallback)} fallback-supplied assets on "
          f"{(len(fallback) + per_sheet - 1) // per_sheet} contact sheets in {sheets}")

    # Every masked asset, before and after: whether the paint hid lettering or a lion is seen, not scored.
    masked = [r for r in rows if r["masks"]]
    mask_sheets = Path(cfg.reports_dir) / "mask_sheets"
    mask_sheets.mkdir(parents=True, exist_ok=True)
    for stale in mask_sheets.glob("*.png"):
        stale.unlink()
    pairs_per_sheet = 16
    for start in range(0, len(masked), pairs_per_sheet):
        chunk = masked[start:start + pairs_per_sheet]
        sheet = Image.new("RGB", (cell_w * columns, cell_h * ((2 * len(chunk) + columns - 1) // columns)), "white")
        draw = ImageDraw.Draw(sheet)
        for i, r in enumerate(chunk):
            for j in (0, 1):
                cell = 2 * i + j
                x, y = (cell % columns) * cell_w, (cell // columns) * cell_h
                if j:
                    thumb = _question_picture(cache, r)
                else:
                    with Image.open(Path(r["unmasked"])) as image:
                        thumb = image.convert("RGBA")
                thumb.thumbnail((cell_w - 10, cell_h - 26))
                ground = Image.new("RGBA", thumb.size, (255, 255, 255, 255))
                ground.alpha_composite(thumb)
                sheet.paste(ground.convert("RGB"), (x + 5, y + 18))
                draw.text((x + 5, y + 3), (r["asset"] + (f" x{r['masks']}" if j else " before"))[:36], fill="black")
        sheet.save(mask_sheets / f"masks-{start // pairs_per_sheet + 1:03d}.png")
    if masked:
        print(f"{len(masked)} assets painted out by {mask_file}; before and after in {mask_sheets}")
    return 0 if not problems else 1


def _relative(path: Path) -> str:
    """A path as the committed tables write it: relative to the working directory where it can be."""
    return datasets.label(path)


def _image_regions(cfg: RunConfig) -> list[str]:
    """Every live card's code, level 0 and level 1, from `entities.tsv` - the deck's own list.

    Not `reports/crosscheck.json`, which goes stale whenever a country changes dataset: after Angola, the Congo
    and Oman moved off GADM on 2026-10-20 it still counted their GADM units, which would show as 68 undecided
    roles on cards the deck no longer has.
    """
    from . import keys as keys_mod

    return sorted(e.code for e in keys_mod.load_entities() if e.status == keys_mod.LIVE)


def _roles_on_disk(cfg: RunConfig, code: str) -> set[str]:
    return {role for role, _, _ in assets_mod.find_layered(cfg.asset_layers, code)}


def _image_coverage(cfg: RunConfig) -> int:
    """Flag and emblem fill, with a ruled absence counted as decided - and each ruling a file contradicts."""
    ruled = noimage.load(noimage.table_path(cfg.notes_file))
    regions = _image_regions(cfg)
    contradictions = []
    print(f"{'':12} {'role':6} {'files':>12} {'ruled none':>11} {'decided':>16}")
    for level, pick in (("countries", lambda c: "." not in c and "-" not in c),
                        ("subdivisions", lambda c: "." in c or "-" in c), ("all", lambda c: True)):
        codes = [c for c in regions if pick(c)]
        on_disk = {c: _roles_on_disk(cfg, c) for c in codes}
        for role in ("flag", "emblem"):
            files = sum(1 for c in codes if role in on_disk[c])
            none = sum(1 for c in codes if (c, role) in ruled and role not in on_disk[c])
            if level == "all":
                contradictions += [(c, role) for c in codes if (c, role) in ruled and role in on_disk[c]]
            n = len(codes)
            print(f"{level:12} {role:6} {files:5} {100 * files / n:5.1f}% {none:11} "
                  f"{files + none:5}/{n} {100 * (files + none) / n:5.1f}%")
    for code, role in contradictions:
        print(f"  CONTRADICTION {code} {role}: ruled to have none, but a file exists ({ruled[(code, role)]})")
    return 1 if contradictions else 0


def _reject(cfg: RunConfig, words: list[str], *, reason, evidence, source, no_image, apply,
            undo: bool = False, checked: bool = False, filename: str | None = None) -> int:
    """Carry out - or reverse - a ruling that discards a staged flag or emblem.

    See :mod:`src.discard` for what the four steps are and what each refusal is there for. This
    half owns the run config: which folders count as staging, which layers outrank them, and the
    render cache the removed pictures have to leave as well, since `reports/asset_sheets/` and
    `reports/mask_sheets/` are read by a person deciding what a card shows.
    """
    from . import discard
    from . import infobox as infobox_mod
    from . import questions as questions_mod

    if cfg.notes_file is None:
        raise SystemExit("--reject needs a notes_file, beside which questions.tsv, "
                         f"{infobox_mod.REJECTED_FILE} and {noimage.NO_IMAGE_FILE} are kept")
    table = infobox_mod.table_path(cfg.notes_file)
    questions_path = Path(cfg.notes_file).with_name(questions_mod.FILE)
    today = _today()
    try:
        staging = discard.staging_folders(cfg.assets_dir, cfg.assets_fallback)
    except discard.DiscardProblem as exc:
        raise SystemExit(str(exc))
    if not staging:
        raise SystemExit("no staging folder: [paths] assets_fallback names none, so there is "
                         "nothing a ruling could discard")
    if len(words) not in (0, 2) or (undo and len(words) != 2):
        raise SystemExit("--reject takes `<code> <field>` (flag1, emblem1, emblem2, or a checked "
                         "flag2..flag5), or "
                         "nothing at all to carry out every `reject` verdict; --unreject takes "
                         "the pair")

    if filename and not undo:
        raise SystemExit("--filename is for --unreject only: --reject finds the staged file "
                         "from the cell")
    existing = questions_mod.load(questions_path)
    if undo:
        ruling = discard.Ruling(code=words[0], field=words[1], reason=reason or "")
        try:
            changed = discard.unreject(ruling, table=table, notes_file=cfg.notes_file,
                                       today=today, apply=apply, filename=filename or "")
        except discard.DiscardProblem as exc:
            raise SystemExit(str(exc))
        for row in changed["rejected"]:
            print(f"  {infobox_mod.REJECTED_FILE}: drop {row['code']} {row['role']} "
                  f"{row['filename']}")
        for row in changed["no_image"]:
            print(f"  {noimage.NO_IMAGE_FILE}: drop {row['code']} {row['role']} "
                  f"(this command wrote it)")
        for path in changed["restored"]:
            print(f"  {discard.short(path)}: restore from git, with its attribution row")
        for question in changed["questions"]:
            print(f"  {questions_mod.FILE}: {question.code} {question.field} -> open")
        if not (changed["rejected"] or changed["no_image"] or changed["questions"]):
            print(f"  nothing recorded for {ruling.code} {ruling.field}")
        print("dry run - pass --apply to write" if not apply else "written")
        return 0

    # The one ruling table, and a stray copy in any staging folder refuses the read.
    rejected = infobox_mod.rejected_files(table)
    for folder in staging:
        rejected = infobox_mod.rejected_files(table, Path(folder) / infobox_mod.REJECTED_FILE)
    ruled_no_image = set(noimage.load(noimage.table_path(cfg.notes_file)))
    verdicts = {q.key: q.verdict for q in existing if q.verdict}
    if words:
        code, field = words
        row = next((q for q in existing if q.key == (code, field)), None)
        text = reason or (row.question.strip() if row else "") or (row.note.strip() if row else "")
        if not text:
            raise SystemExit(f"no question for {code} {field} and no --reason: a ruling with no "
                             "stated reason is what this command exists to stop writing")
        rulings = [discard.Ruling(code=code, field=field, reason=text, evidence=evidence or "",
                                  source=source or "", no_image=no_image, checked=checked)]
    else:
        if no_image or source or evidence or reason:
            raise SystemExit("--reason, --evidence, --source and --no-image belong to one cell; "
                             "name `<code> <field>`")
        rulings = discard.from_questions(existing, checked=checked)
        print(f"{len(rulings)} `reject` verdict(s) on a picture field in {questions_mod.FILE}")

    tables = {Path(d): assets_mod.load_attribution(d) for d in cfg.asset_layers}
    # A checked file is removed only where its attribution row names this picture, compared against a copy of
    # that file already on disk: a checked slot can hold another picture than its row names (Samoa's once held
    # a locator map).
    from . import commons as commons_mod

    copies = discard.local_copies(staging, commons_mod.STORE_DIR, datasets.path("attribution"))
    chosen = commons_mod.load_choices(Path(cfg.notes_file).with_name(commons_mod.CHOICES_FILE))
    decisions = [discard.decide(r, layers=cfg.asset_layers, staging=staging, rejected=rejected,
                                ruled_no_image=ruled_no_image, verdicts=verdicts, tables=tables,
                                cited=discard.cites_ruling(existing), copies=copies,
                                chosen=chosen)
                 for r in rulings]
    renders: list[str] = []
    for d in decisions:
        if d.state == discard.STATE_REFUSED:
            print(f"{d.code:<12} {d.field:<8} {discard.STATE_REFUSED} - {d.refusal}")
            continue
        if d.state == discard.STATE_ALREADY:
            if d.other:
                print(f"{d.code:<12} {d.field:<8} {discard.STATE_ALREADY} ({d.filename}) - staged "
                      f"since is another file, {d.other}, which the ruling did not see: left; "
                      f"name the cell with --reason to remove it")
                continue
            if d.carried:
                print(f"{d.code:<12} {d.field:<8} {discard.STATE_ALREADY} - no row in "
                      f"{infobox_mod.REJECTED_FILE}, but the question's note records it: "
                      f"{d.carried}; nothing to do")
                continue
            print(f"{d.code:<12} {d.field:<8} {discard.STATE_ALREADY}"
                  + (f" - its no_image ruling is still missing, and no layer has a "
                     f"{d.image_role} for {d.code}" if d.rule_no_image else " - nothing to do"))
            continue
        renders += list(d.renders)
        for item in d.checked:
            print(f"{d.code:<12} {d.field:<8} git rm {discard.short(item.path)}   "
                  f"({item.filename}, the picture at distance {item.distance:.1f}); drop its "
                  "attribution row")
        if d.files:
            print(f"{d.code:<12} {d.field:<8} remove "
                  f"{', '.join(discard.short(p) for p in d.files)}   ({d.filename})")
        for path in d.kept:
            print(f"{'':21} keep {discard.short(path)}: it names another file, not the one "
                  "the verdict reaches")
        print(f"{'':21} drop its sources.tsv row; add {infobox_mod.REJECTED_FILE} row: "
              f"{d.ruling.reason[:90]}")
        if d.ruling.no_image:
            print(f"{'':21} no_image: "
                  + ("yes - no other layer has a "
                     f"{d.image_role} for {d.code}" if d.rule_no_image
                     else f"no - {discard.short(d.outranked_by) if d.outranked_by else 'already ruled'}"
                          " outranks the ruling"))
        if d.renders:
            print(f"{'':21} build/media: prune {', '.join(d.renders)}")
        old = next((q for q in existing if q.key == d.key), None)
        print(f"{'':21} {questions_mod.FILE}: "
              + (f"stamp {d.code} {d.field} (verdict {questions_mod.REJECT}, "
                 f"opened {old.opened})" if old else
                 f"write {d.code} {d.field} (verdict {questions_mod.REJECT}, opened {today})"))

    acted = discard.acted(decisions)
    refused = [d for d in decisions if d.state == discard.STATE_REFUSED]
    already = [d for d in decisions if d.state == discard.STATE_ALREADY]
    rows = discard.no_image_rows(decisions, today)
    print(f"\n{len(acted)} to remove, {len(already)} already rejected, {len(refused)} refused, "
          f"{len(rows)} no_image ruling(s), {len(renders)} render(s) to prune")
    if not apply:
        print("dry run - pass --apply to write")
        return 1 if refused else 0

    gone = discard.remove_files(acted)
    infobox_mod.record_rejections(table, discard.rejected_rows(acted, today))
    added = noimage.merge(noimage.table_path(cfg.notes_file), rows) if rows else 0
    questions_mod.write(questions_path, discard.stamped(existing, acted, today))
    cache = MediaCache(cfg.build_dir, cfg.fingerprint())
    pruned = cache.forget(renders)
    cache.flush()
    print(f"removed {len(gone)} file(s); {table} and {questions_path} written; "
          f"{added} no_image ruling(s); {len(pruned)} stale render(s) pruned from {cfg.build_dir}")
    return 1 if refused else 0


def _seed_no_image(cfg: RunConfig, apply: bool) -> int:
    """Rows for no_image.tsv from the iso3166-flags readings; conflicts with existing files are listed, not written."""
    table = noimage.table_path(cfg.notes_file)
    rows, conflicts, skipped = _seed_no_image_rows(cfg)
    by_country = collections.Counter(r["code"].split(".")[0].split("-")[0] for r in rows)
    print(f"{len(rows)} flag rulings from the iso3166-flags notes, in {len(by_country)} countries:")
    print("  " + ", ".join(f"{k} {v}" for k, v in sorted(by_country.items())))
    print(f"{len(conflicts)} units the notes say have no official flag, but a flag file exists - not written:")
    for code, iso, says in conflicts:
        print(f"  {code:<12} {iso:<10} \"{says}\"")
    print(f"{len(skipped)} units whose seed ruling was dropped on evidence (noimage.OVERTURNED) - not written:")
    for code in skipped:
        print(f"  {code:<12} {noimage.OVERTURNED[code].date}")
    fresh = noimage.new_rows(table, rows)
    print(f"{len(fresh)} of the {len(rows)} are not in {table} yet"
          + (": " + ", ".join(r["code"] for r in fresh) if fresh else ""))
    if not apply:
        print("dry run - pass --apply to write")
        return 0
    added = noimage.merge(table, rows)
    print(f"added {added} rows to {table}")
    return 0


def _seed_no_image_rows(cfg: RunConfig):
    """``(rows, conflicts, skipped)``: what the seed would write, the units a file contradicts, and
    the units in the readings' scope whose ruling :data:`noimage.OVERTURNED` names. Writes nothing."""
    from . import crosswalk

    store = BoundaryStore.from_config(cfg)
    to_alpha2 = store.alpha3_to_alpha2()
    keys = crosswalk.join_keys(crosswalk.load_report(Path(cfg.reports_dir)))
    units: dict[str, list[tuple[str, str]]] = collections.defaultdict(list)
    for code in _image_regions(cfg):
        if "." not in code and "-" not in code:
            continue
        country = notedata.country_of(code)
        alpha2 = to_alpha2.get(country) or (code.split("-")[0] if "-" in code else "")
        iso = code if "-" in code else (keys.get(code) or "")
        units[alpha2].append((code, iso))
    rows, conflicts = noimage.rows_from_readings(units, lambda c: "flag" in _roles_on_disk(cfg, c), _today())
    skipped = sorted(code for alpha2 in noimage.ISO3166_FLAGS_READINGS
                     for code, _ in units.get(alpha2, []) if code in noimage.OVERTURNED)
    return rows, conflicts, skipped


def _mask_sources(codes: list[str], layers) -> tuple[dict[str, Path], dict[str, str]]:
    """``sha -> source`` and ``sha -> alpha-3`` for every flag and emblem a build draws for ``codes``.

    **Every layer, the checked one included**, though geosiwk's images in `assets/media/` might seem
    to have covered their names already: measured on 2026-09-16 over all 2,416 of them, 414 carried
    lettering the rule paints and at least six spelled the answer
    (`SHKODËR`, `REGIONE ABRUZZO`, `UTAH`, `NAOERO`, `전북`, `제주특별자치도`). The build paints a
    row whatever folder its file sits in, so what a detector is shown must not depend on it either.
    """
    source_of: dict[str, Path] = {}
    country: dict[str, str] = {}
    for value in codes:
        for _, _, source in assets_mod.find_layered(layers, value):
            sha = textmask.source_sha(source)
            source_of.setdefault(sha, Path(source))
            country.setdefault(sha, notedata.country_of(value))
    return source_of, country


def _native_name(value: str, names=None, entered=None) -> str:
    """A card's native name, for the scripts it is read in (`textmask.scripts_for`): the typed
    `placeOri`, else the names `reports/crosscheck.json` gives it (its derived `placeOri` among them)."""
    typed = (entered.for_code(value) or {}) if entered is not None else {}
    return typed.get("placeOri", "") or " ".join((names or {}).get(value, []))


def _mask_scripts(codes: list[str], layers, names=None, entered=None) -> dict[str, tuple[str, ...]]:
    """``sha -> scripts`` for every file a build draws for ``codes``: each card's
    (`textmask.scripts_for`), joined over the cards that draw one file, in the order met."""
    out: dict[str, tuple[str, ...]] = {}
    for value in codes:
        scripts = textmask.scripts_for(notedata.country_of(value), _native_name(value, names, entered))
        for _, _, source in assets_mod.find_layered(layers, value):
            sha = textmask.source_sha(source)
            out[sha] = tuple(dict.fromkeys((*out.get(sha, ()), *scripts)))
    return out


def _shared_words(codes, names, entered, type_words=None) -> dict:
    """country -> the words its subdivisions' names share (`maskcheck.shared_words`), from every
    subdivision's names: the master file's, and the datasets' for ``codes`` - and the country's
    own type words (`type_words.tsv`, ``type_words``), which no single card's name is either:
    Greenland's five municipalities spread `Kommune`, `Kommunia` and `Kommuneqarfik` so thinly
    that none is shared by three."""
    from . import maskcheck
    from .text import fold_tight

    siblings: dict = collections.defaultdict(dict)
    for value, typed in [*entered.rows.items(), *((v, {}) for v in codes)]:
        country = notedata.country_of(value)
        if country != value:
            siblings[country].setdefault(value, set()).update(
                [*names.get(value, ()), typed.get("placeEng", ""), typed.get("placeOri", "")])
    table = type_words or {}
    return {country: maskcheck.shared_words(cards.values())
            | {fold_tight(w) for w in notedata.type_words_for(table, country)}
            for country, cards in siblings.items()}


def _native_affixes(entered) -> dict:
    """country -> `maskcheck.sibling_affixes` of its subdivisions' native names (`placeOri` only:
    counted with the English and dataset names, Thailand's จังหวัด would be on a third of them)."""
    from . import maskcheck

    natives: dict = collections.defaultdict(list)
    for value, typed in entered.rows.items():
        country = notedata.country_of(value)
        if country != value and typed.get("placeOri"):
            natives[country].append([typed["placeOri"]])
    return {country: maskcheck.sibling_affixes(cards) for country, cards in natives.items()}


def _card_names(cfg: RunConfig, codes, names, entered):
    """code -> `maskcheck.CardNames`: what a box on that card's picture is compared with.

    The card's names as `--check-masks` takes them (every dataset name, the typed `placeEng` and
    `placeOri`), the names it shows, its capital's - counted as its own only where the region is
    its capital (`infobox.COEXTENSIVE_WITH_CAPITAL`) - and its country's."""
    from . import english, infobox, maskcheck

    vocab = english.vocabulary(notedata.load_types(cfg.types_file))
    shared = _shared_words(codes, names, entered,
                           notedata.load_type_words(notedata.type_words_path(cfg.types_file)))
    affixes = _native_affixes(entered)
    out = {}
    for value in codes:
        typed = entered.for_code(value) or {}
        own = [*names[value], typed.get("placeEng", ""), typed.get("placeOri", "")]
        shown = [typed.get("placeEng", ""), typed.get("placeOri", "")]
        country = notedata.country_of(value)
        country_names = [] if country == value else [
            *names[country], *((entered.for_code(country) or {}).get(f, "") for f in ("placeEng", "placeOri"))]
        out[value] = maskcheck.card_names(
            own, shown, [typed.get("capitalEng", ""), typed.get("capitalOri", "")], country_names,
            value in infobox.COEXTENSIVE_WITH_CAPITAL, vocab,
            shared.get(country, frozenset()) if country != value else frozenset(),
            affixes.get(country) if country != value else None)
    return out


def _merged_names(cards):
    """One `CardNames` for a file several cards draw: a box is the name if it names any of them."""
    from dataclasses import fields, replace

    first = cards[0]
    if len(cards) == 1:
        return first
    joined = {}
    for f in fields(first):
        values = [getattr(c, f.name) for c in cards]
        if f.name in ("country", "capital"):
            joined[f.name] = tuple(tuple(sorted({x for v in values for x in v[i]})) for i in range(2))
        elif f.name == "scripts":
            joined[f.name] = frozenset().union(*values)
        else:
            joined[f.name] = tuple(sorted({x for v in values for x in v}))
    return replace(first, **joined)


def _detect_text(cfg: RunConfig, codes: list[str], layers, mask_file: Path, names=None, entered=None) -> None:
    """Run the text detector over every drawn file the mask table has not seen, and add what it finds.

    With the cards' ``names`` (and ``entered``, the master file), a box is painted only where it
    is the card's name (:meth:`textmask.Detector.named_boxes`); every other reading is
    recorded unpainted, its note saying why."""
    import datetime
    import tempfile

    from PIL import Image

    if mask_file is None:
        raise SystemExit("--detect-text needs a notes_file, beside which masks.tsv is kept")
    known = {row["sha"] for row in textmask.read_rows(mask_file)} if mask_file.exists() else set()
    source_of, country = _mask_sources(codes, layers)
    script_of = _mask_scripts(codes, layers, names, entered)
    todo = {sha: source for sha, source in source_of.items() if sha not in known}
    print(f"detecting text in {len(todo)} files not yet in {mask_file}...", flush=True)
    if not todo:
        return
    users: dict[str, list[str]] = collections.defaultdict(list)
    if names is not None:
        for value in codes:
            for _, _, source in assets_mod.find_layered(layers, value):
                sha = textmask.source_sha(source)
                if sha in todo:
                    users[sha].append(value)
        cards = _card_names(cfg, sorted({c for v in users.values() for c in v}), names,
                            entered if entered is not None else notedata.EMPTY)
    detector = textmask.Detector(Path(cfg.data_dir).parent / textmask.MODELS_DIR)
    found = {}
    with tempfile.TemporaryDirectory() as scratch:
        for number, (sha, source) in enumerate(sorted(todo.items(), key=lambda kv: kv[1].name), start=1):
            target = Path(scratch) / f"{sha}.png"
            cjk, scripts = country[sha] in textmask.CJK_COUNTRIES, script_of.get(sha, textmask.scripts_for(country[sha]))
            try:
                assets_mod.prepare(source, target, cfg.asset_spec)
                with Image.open(target) as image:
                    image = image.convert("RGBA")
                    if users.get(sha):
                        boxes = detector.named_boxes(image, _merged_names([cards[c] for c in users[sha]]),
                                                     cjk, scripts)
                    else:
                        boxes = detector.boxes(image, cjk, scripts)
                    found[sha] = (_relative(source), boxes)
            except Exception as exc:  # noqa: BLE001 - a file that cannot be drawn is reported by the pass itself
                print(f"  skipped {source.name}: {type(exc).__name__}: {str(exc)[:120]}")
            if number % 50 == 0:
                print(f"  {number}/{len(todo)}", flush=True)
                textmask.merge(mask_file, found, datetime.date.today().isoformat())
    files, boxes = textmask.merge(mask_file, found, datetime.date.today().isoformat())
    with_text = sum(1 for _, b in found.values() if any(x.lettering for x in b))
    painted = sum(1 for _, b in found.values() for x in b
                  if (x.lettering if x.use is None else x.use) or x.narrowed)
    left = sum(1 for _, b in found.values() for x in b if x.lettering and x.use is False and not x.narrowed)
    print(f"looked at {len(found)} files: {with_text} carry lettering, {painted} boxes to paint (the name), "
          f"{left} lettering left unpainted as not the name, recorded in {mask_file}")


def _reread_text(cfg: RunConfig, codes: list[str], layers, mask_file: Path, names=None, entered=None) -> None:
    """Read the boxes already in `masks.tsv` again with the recogniser for each card's script.

    Detection is not repeated: the quads are recorded, so each drawn file, in any layer, with an
    unpainted, un-ruled box on a card `textmask.scripts_for` gives a script is drawn unmasked,
    exactly as detection drew it, and those boxes are handed to the script recognisers.
    `textmask.apply_rereads` decides what changes; a rerun skips every box a recogniser has already read.
    A finder-only recogniser (Tesseract's) is not asked: a re-read turns a box on because it reads
    as lettering, which a finder's reading never is, and it has no card name to match here.
    """
    import datetime
    import tempfile

    from PIL import Image

    if mask_file is None or not mask_file.exists():
        raise SystemExit("--reread-text needs assets/notes/masks.tsv; run --detect-text first")
    rows = textmask.read_rows(mask_file)
    script_of = {sha: tuple(s for s in scripts if not textmask.finder_only(s))
                 for sha, scripts in _mask_scripts(codes, layers, names, entered).items()}
    source_of, _ = _mask_sources(codes, layers)
    source_of = {sha: source for sha, source in source_of.items() if script_of.get(sha)}
    todo: dict[str, list[int]] = collections.defaultdict(list)
    for index, row in enumerate(rows):
        sha = row["sha"]
        if sha in source_of and any(textmask.rereadable(row, textmask.reader_name(s))
                                    for s in script_of[sha]):
            todo[sha].append(index)
    print(f"re-reading {sum(len(v) for v in todo.values())} unpainted boxes on {len(todo)} files "
          f"with their countries' script recognisers...", flush=True)
    if not todo:
        return
    detector = textmask.Detector(Path(cfg.data_dir).parent / textmask.MODELS_DIR)
    readings: dict[int, list[textmask.Reading]] = {}
    with tempfile.TemporaryDirectory() as scratch:
        for number, sha in enumerate(sorted(todo, key=lambda s: source_of[s].name), start=1):
            source = source_of[sha]
            target = Path(scratch) / f"{sha}.png"
            try:
                assets_mod.prepare(source, target, cfg.asset_spec)
                with Image.open(target) as image:
                    rgb = textmask.composite(image.convert("RGBA"))
                    width, height = image.size
            except Exception as exc:  # noqa: BLE001 - reported, and the file's rows stay as they are
                print(f"  skipped {source.name}: {type(exc).__name__}: {str(exc)[:120]}")
                continue
            for index in todo[sha]:
                row = rows[index]
                quad = textmask.quad_pixels(textmask.parse_quad(row["quad"]), width, height)
                scripts = tuple(s for s in script_of[sha]
                                if textmask.rereadable(row, textmask.reader_name(s)))
                readings[index] = detector.reread(rgb, quad, scripts)
            if number % 50 == 0:
                print(f"  {number}/{len(todo)}", flush=True)
    turned = textmask.apply_rereads(rows, readings, datetime.date.today().isoformat())
    textmask.write_rows(mask_file, rows)
    files = len({rows[i]["sha"] for i in readings if rows[i]["use"] == "yes"})
    print(f"re-read {len(readings)} boxes: {sum(turned.values())} now read as lettering, on {files} files")
    for reader, count in sorted(turned.items()):
        print(f"  {count:4d} by {reader}")


def _report_infobox(cfg: RunConfig, apply: bool, only: list[str] | None = None) -> int:
    """Compare every staged flag and emblem against English Wikipedia's infobox.

    Retroactive: it works from what `data/commons/` already holds and what the fetch already
    decided, so it runs over a finished download, and writes `reports/infobox.json`. Every
    disagreement becomes a question through `--questions`; nothing is removed on a score.

    `--apply` is the second half and is offline: it reads that saved report and the rulings in
    `questions.tsv`, removes each staged file a person ruled `reject`, and records it so a later
    fetch does not bring it back. Re-reading Wikipedia for ~2,600 files to act on a handful of
    rulings would be the wrong trade, and the comparison is only evidence - the ruling acts.
    """
    import json as _json

    from . import commons as commons_mod
    from . import infobox as infobox_mod
    from . import questions as questions_mod
    from . import wikidata as wikidata_mod

    staging = datasets.path("commons")
    path = Path(cfg.notes_file).with_name(questions_mod.FILE)
    if apply:
        comparisons = infobox_mod.load_report(Path(cfg.reports_dir))
        if not comparisons:
            print("no infobox report - run `geo-deck --infobox` first", file=sys.stderr)
            return 2
        settled = infobox_mod.rulings(questions_mod.load(path))
        table = infobox_mod.table_path(cfg.notes_file)
        if table is None:
            raise SystemExit("--infobox --apply needs a notes_file, beside which "
                             f"{infobox_mod.REJECTED_FILE} is kept")
        removed = infobox_mod.reject(staging, table, comparisons, settled, _today())
        print(f"removed {len(removed)} file(s) ruled `reject` from {staging}; "
              f"recorded in {table}")
        for c in removed:
            print(f"  {c.code:<12} {c.role:<5} {c.ours}")
        return 0

    records = {r.code: r for r in wikidata_mod.load_report(cfg.reports_dir)}
    if not records:
        print("no wikidata report - run `geo-deck --wikidata` first", file=sys.stderr)
        return 2
    decided_path = Path(cfg.reports_dir) / commons_mod.REPORT_FILE
    if not decided_path.exists():
        print("no commons report - run `geo-deck --fetch-commons` first", file=sys.stderr)
        return 2

    ours = infobox_mod.staged(staging)
    aside = infobox_mod.set_aside(_json.loads(decided_path.read_text(encoding="utf-8"))["rows"])
    codes = sorted({code for code, _ in ours} | {code for code, _ in aside})
    if only:
        from .notedata import country_of

        codes = [c for c in codes if country_of(c) in set(only)]
    print(f"{len(ours)} staged files and {len(aside)} set-aside cells across {len(codes)} regions")

    session = requests_session()
    countries = {c: records[c].external for c in codes
                 if c in records and "." not in c and "-" not in c}
    subdivisions = {c: records[c].external for c in codes if c in records and c not in countries}
    print("finding English Wikipedia articles...")
    titles = {}
    titles.update(infobox_mod.articles(countries, wikidata_mod.ISO_ALPHA3, session))
    titles.update(infobox_mod.articles(subdivisions, wikidata_mod.ISO_3166_2, session))
    print(f"reading the lead section of {len(titles)} articles...")
    text = infobox_mod.leads(titles.values(), session)
    boxes = {code: infobox_mod.infobox_files(text.get(title, "")) for code, title in titles.items()}

    names = list(ours.values()) + [f for b in boxes.values() for f in b.values()] \
        + [f for files in aside.values() for f in files]
    print(f"resolving Commons redirects for {len(set(names))} filenames...")
    canon = infobox_mod.canonical(names, session)

    comparisons = [
        infobox_mod.compare(code, role, ours.get((code, role), ""), aside.get((code, role), ()),
                            boxes.get(code, {}).get(role, ""), canon, titles.get(code, ""))
        for code in codes for role in ("flag", "arms")
    ]
    disagreements = sum(1 for c in comparisons if c.verdict == infobox_mod.DISAGREE)
    print(f"comparing the images behind {disagreements} disagreement(s)...")
    comparisons = infobox_mod.score(comparisons, staging, datasets.path("infobox"), session)
    if only:
        # Named countries are compared again and merged over the saved report, so a refetch
        # of a few countries does not leave the rest of the world's rows stale or gone.
        saved = infobox_mod.load_report(Path(cfg.reports_dir))
        report = infobox_mod.write_report(infobox_mod.merged(saved, codes, comparisons),
                                          cfg.reports_dir)
    else:
        report = infobox_mod.write_report(comparisons, cfg.reports_dir)

    for role in ("flag", "arms"):
        tally = collections.Counter(c.verdict for c in comparisons if c.role == role)
        print(f"\n  {role}")
        for verdict in infobox_mod.VERDICTS:
            if tally[verdict]:
                print(f"    {tally[verdict]:5d}  {verdict}")
    clear = [c for c in comparisons if c.clearly_different]
    unsure = [c for c in comparisons if c.verdict == infobox_mod.DISAGREE and not c.clearly_different]
    print(f"\n{len(clear)} disagreement(s) whose images plainly differ "
          f"(score >= {infobox_mod.CLEARLY_DIFFERENT_AT:g}), {len(unsure)} that may be one design")
    print("nothing is removed on a score - a person rules `reject` on the question to remove a file")
    for c in sorted(clear, key=lambda c: -(c.score or 0))[:30]:
        print(f"  {c.score:>6}  {c.code:<12} {c.role:<5} ours={c.ours[:36]}  infobox={c.infobox[:36]}")

    settled = infobox_mod.rulings(questions_mod.load(path))
    ruled = sum(1 for c in comparisons if c.ours and settled.get(
        (c.code, infobox_mod.ROLE_FIELD[c.role])) == infobox_mod.RULING_REJECT)
    print(f"\nwrote {report}\n{ruled} file(s) ruled `reject` - `--infobox --apply` removes them")
    print("run `geo-deck --questions --apply` to queue the disagreements")
    return 0


def requests_session():
    import requests

    return requests.Session()
