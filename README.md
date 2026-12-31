# World in Flashcards generator

The command-line tool that builds the [World in Flashcards](https://github.com/world-in-flashcards/decks) Anki deck:
every country, territory and first-level subdivision of the world, the second-level subdivisions of seventeen countries,
and some other areas, each with its map, flags, emblems, capital, names in English and in the region's own languages,
pronunciations and recordings; and the world's currencies, seas and lakes.

```
codes in  ->  boundary lookup  ->  map render  ->  note assembly  ->  deck.apkg out
```

Region codes go in; one Anki `.apkg` and a `manifest.json` describing every note come out. The tool never contacts a
running Anki: its whole interface is files on disk. Prebuilt decks are published as releases of
[world-in-flashcards/decks](https://github.com/world-in-flashcards/decks).

## Status

The code is published as it is used. From a fresh clone you can read it, run the offline tests and fetch the
pictures, the recordings and the map data other than Overture's. **A map or a deck cannot be built from the public
repositories alone, nor a list of region codes checked**: both read Overture Maps release 2026-09-23.1, which its
server no longer holds, and a few files have to be downloaded by hand (see [Fetching the data](#fetching-the-data)).
Getting those is up to whoever rebuilds; this project does not host them. Moving to a newer Overture release has
not been tried, and its maps would differ from the published deck's. To use the cards, take a prebuilt deck from
[decks](https://github.com/world-in-flashcards/decks).

## The parts

| repository | what it holds |
|---|---|
| `generator` (this one) | the command line: validation, the boundary store, the fills and checks of the note fields, deck assembly |
| [`data`](https://github.com/world-in-flashcards/data) | the tables: every hand-entered and adjudicated value, with its sources and reasons (`#why`), and the rules they follow (`RULES.md`) |
| [`map-renderer`](https://github.com/world-in-flashcards/map-renderer) | `wif_map`: the prepared store, the engine that draws each card's map, the SVG writer |
| [`deck-writer`](https://github.com/world-in-flashcards/deck-writer) | `wif_deck`: the three note types (Region, Currency, Physical Feature), their card templates, and the `.apkg` writer |

The map renderer and the deck writer are installed from their version tags, `v0.4.0` and `v0.9.0` (`pyproject.toml`).

## Setup

Python 3.13 and [uv](https://docs.astral.sh/uv/). Check out the data repository beside this one, and make a folder
for the fetched datasets:

```
world-in-flashcards/
  generator/   this repository
  data/        git clone https://github.com/world-in-flashcards/data
  media/       the flags and emblems, fetched below (never committed)
  datasets/    the boundary datasets and every other fetched source (never committed)
```

In every path in this repository, `assets/notes/` names the data checkout and `data/` names the datasets folder;
`assets/media/`, `data/commons/` and the other picture folders name folders in `media/` (`src/datasets.py`). A
`local.toml` here, never committed, says where the three are:

```toml
[paths]
tables = "../data"
media = "../media"
datasets = "../datasets"
```

Without it the tables are read from `../data`, the pictures from `../media` and the datasets from `data/` inside this
checkout. `data.lock` pins the data commit each generator commit builds from; `uv run python -m src.datalock --status`
checks the checkout against it, and a fetched picture folder against the picture list. A build from a checkout off its
pin, or with uncommitted changes, is stamped with the build time instead of the last commit's.

### Fetching the data

No picture, recording or boundary file is in these repositories, apart from the pictures this project drew or put
together: not everything may be redistributed. The data repository lists where each file is from, with its size, hash,
licence and credit, and one command gets them:

```bash
uv run python -m src.fetch                            # what is missing and how much; downloads nothing
uv run python -m src.fetch --pictures --recordings    # flags, emblems, pronunciations: 1.7 GB, about 13 hours
uv run python -m src.fetch --maps                     # the map datasets: 70 GB, but 64 GB of it, Overture Maps, can no longer be got
uv run python -m src.fetch --cited                    # the pages the tables cite; no build reads them
```

The pictures go into `../media`, the rest into the datasets folder. A file is kept only if it has the listed hash.
Whatever cannot be got is listed at the end, and running the command again fetches what is still missing. It asks each
server for one file at a time, at least four seconds apart, and obeys its robots.txt. Some files have to be downloaded
by hand, because their page sits behind a form or its robots.txt closes it to tools:

- nine map files: four of Marine Regions' (the EEZ file, IHO Sea Areas, Global Oceans and Seas, SeaVoX), HydroLAKES,
  three of the World Bank's Official Boundaries files and OCHA's global COD-AB edition.
  `fetch_list.tsv` marks them `hand`, with each one's page, size and SHA-256;
- the flags, emblems and recordings whose file Wikimedia Commons has replaced since. The cards use the version listed,
  which only the file's history on Commons still holds, and Commons' robots.txt closes that history to tools. The
  command names each file, its version and its page.

Put them in one folder and give the command that folder with `--from`: it takes each file whose hash matches the list.
A build downloads nothing by itself.

The GeoNames dump is read only by the tools that fill and check the tables' capitals and names, never by a build.
GeoNames' robots.txt closes its server to every tool, so download it by hand from
https://download.geonames.org/export/dump/ into `geonames_inbox/` in the datasets folder, and unzip it into
`geonames/` beside it: `allCountries.zip`, `alternateNamesV2.zip`, `adminCode5.zip`, `no-country.zip`,
`admin2Codes.txt` and `iso-languagecodes.txt`.

## Running it

```bash
uv run geo-deck FIN NOR SWE --validate-only
uv run geo-deck --config config.toml --eez data/boundaries/World_EEZ_v12_20231025_LR.zip
uv run geo-deck FIN NOR SWE --config config.toml --eez data/boundaries/World_EEZ_v12_20231025_LR.zip --out out/nordics/nordics.apkg --deck "Geography::Nordics"
uv run geo-deck FIN --level 1 --config config.toml --eez data/boundaries/World_EEZ_v12_20231025_LR.zip --out out/finland/finland.apkg
```

The second command builds the codes `config.toml` names, which are Finland, Norway and Sweden. Without `--config` a run
has no recordings, and of the pictures only the `assets/media/` layer. The manifest is written beside the deck.

`--validate-only` checks a code list and stops; `--maps-only` renders the maps and stops, building no deck; `--jobs N`
renders N regions at once. `uv run geo-deck --help` lists the many report, fill and check modes. The reports go into
`reports/`; a mode that fills a table, or fetches or removes a picture the build reads, is a dry run unless given
`--apply`, except that `--prepare-assets` with `--detect-text` or `--reread-text` writes `masks.tsv` at once.

`config.toml` holds everything that is not a region code: output paths, the deck name, the picture layers, render
overrides, and the per-country dataset choices (`subdivision_sources.toml`, `level0_sources.toml`).

Marine Regions' EEZ file sits behind a form, so download it yourself (marineregions.org: Maritime Boundaries, World EEZ
v12, low resolution) and pass `--eez`; without it a run draws no map.

To build the whole world, give `--codes-file` a file with every region code that the data repository's `entities.tsv`
marks `live`, one to a line, leaving out the currencies (keys `C...`) and the waters (`P...`), which a world build adds by
itself.

**The website's data.** `uv run python -m src.publish out/<deck folder>` turns a finished world deck into the files the
[website](https://github.com/world-in-flashcards/website) reads. It writes a local folder and uploads nothing.

## Input

| form | meaning |
|---|---|
| `FIN`, `fin` | ISO 3166-1 alpha-3: a country or territory |
| `FI` | alpha-2, normalised to alpha-3 |
| `FI-18` | ISO 3166-2: one first-level subdivision |
| `AIA.1_1` | GADM `GID_1`: a first-level subdivision with no agreed ISO code |
| `CN-1301`, `DE-091` | the card's own code in `entities.tsv`: a second-level subdivision or another area |
| `FIN` + `--level 1` | every first-level subdivision of Finland |

The whole list is validated before anything renders, and every bad entry is reported at once. Nothing is ever keyed
on a display name: names are ambiguous, contested and change.

## Output

- **`out/World_in_Flashcards.apkg`**: the `World in Flashcards` deck with its `::Regions` subdeck, one note per region
  of the `Region (World in Flashcards)` note type. A card exists only where its field is filled: flag and emblem
  recognition, recalling the flag, naming the region highlighted on a map, tapping it on a question map, and its capital,
  internet domain, currency and calling code. When the whole world is built it also has a `::Currencies` subdeck
  (`Currency` notes) and a `::Physical` one (`Physical Feature` notes: oceans, seas, straits and lakes).
- **`out/World_in_Flashcards_Europe.apkg`**, **`..._Asia_and_Oceania.apkg`** and **`..._Africa_and_the_Americas.apkg`**:
  the countries, territories, first-level subdivisions and other areas, and the second-level subdivisions of eleven
  countries, by continent. Three more files hold the rest: **`..._More_Second_Level_Subdivisions.apkg`** (six more
  countries'), **`..._Currencies.apkg`** and **`..._Physical_Geography.apkg`**. Each of the six is a deck of its own, small
  enough for AnkiWeb's shared decks, and all six are written only when the whole world is built. The world deck holds
  everything they do.
- **`out/manifest.json`**: every note's code, GUID, field values and media files, so the deck can be audited without
  opening Anki.
- **`out/capital_points.tsv`**: the deck's capital points, with `capital_points.README.txt`, under the ODbL as
  OpenStreetMap-derived data.

Three properties hold the deck together:

1. **Stable identity.** The note types' and the decks' IDs are fixed constants, and each note's GUID is read from the
   data repository's `entities.tsv`, never recomputed, so a new version imports over an old one as an update.
2. **Reproducibility.** The same input and the same commits give a byte-identical deck.
3. **Attribution travels with the card.** Every note's `source` field lists the map's datasets, each picture's and
   recording's source, licence and credit, and the sources of its values.

## Directories

| path | holds | committed |
|---|---|---|
| `assets/notes/` | the tables: a name for the data checkout | in the data repository |
| `assets/media/` | flag and emblem originals, with `sources.tsv`: a name for `checked/` in the media folder | no |
| `data/` | the fetched datasets: a name for the datasets folder; its picture folders lie in the media folder | no |
| `build/` | the render cache and the prepared store; deleting it costs time, never correctness | no |
| `reports/` | report and measurement output | no |
| `out/` | the deliverable | no |

Rendered media is written flat into `build/media/`, named from the region code and a role suffix (`FIN-m.svg`,
`US-KS-f1u.png`, `BMU.3_1-e1.png`), so every basename is unique across the deck and parses back to its code.

## Licensing

**The code is MIT** (`LICENSE`). The data the deck is built from is not ours, and the deck inherits its terms:

| source | terms |
|---|---|
| Natural Earth | public domain |
| GADM 4.1 | GADM 4.1, https://gadm.org/; the data itself is not redistributed here |
| geoBoundaries | per country, as each file's metadata states |
| OCHA COD-AB | CC BY-IGO |
| World Bank Official Boundaries | CC BY 4.0 |
| Overture Maps | ODbL (from OpenStreetMap), credited on every map that uses it |
| Marine Regions: EEZ, Global Oceans and Seas, SeaVoX, gazetteer | CC BY 4.0 |
| Marine Regions: IHO Sea Areas | CC BY-NC-SA 4.0 |
| HydroLAKES | CC BY 4.0 |
| GeoNames | CC BY 4.0 |
| Wikimedia Commons, Lingua Libre | per file, as each card's sources list it |
| Voice of America Pronunciation Guide | public domain |
| Flags of the World | its own terms, credited per picture and in the deck description |

Nothing under `data/` is committed or redistributed: it is downloaded or supplied locally.

## Tests

```bash
uv run pytest
```

Offline: no network and no download. Some tests read the real tables in the data checkout, since the defects they
catch are data defects.
