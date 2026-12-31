# World in Flashcards generator

A command-line tool: region codes in, an Anki `.apkg` of maps, flags, emblems, names and capitals out.

```
codes in  ->  boundary lookup  ->  map render  ->  note assembly  ->  deck.apkg out
```

## Setup

The generator works beside three sibling checkouts, found through an uncommitted `local.toml` (`[paths]`), else
the defaults shown:

```
world-in-flashcards/
  generator/   this repository
  data/        the tables, read as `assets/notes/` (default ../data); `data.lock` pins its commit
  media/       the sourced flags and emblems, read as `assets/media/`, `data/commons/` and the other picture folders
               (default ../media); a private checkout pinned by `media.lock`, or a folder `src.fetch` filled
  datasets/    the boundary datasets and every other fetched source, read as `data/` (default `data/` inside this
               repository); never committed
```

Python runs through `uv`: `uv run pytest`, `uv run geo-deck --help`, `uv run python -m src.<module> --help`.
`uv run python -m src.datalock --status` checks the sibling checkouts against their pins. A map run needs the EEZ
file: `--eez data/boundaries/World_EEZ_v12_20231025_LR.zip`.

## Hard rules

- **The generator never contacts a running Anki.** Its whole interface is a file on disk. A test rig may import a
  built deck into a scratch profile or test account, never anyone's own collection.
- **Never commit a boundary dataset or anything fetched** (`data/`): GADM's licence forbids redistributing it.
  Rendered maps are maps, not data.
- **No picture is committed to this repository**: the sourced flags and emblems live in the media checkout, and every
  one needs an attribution row in its own folder's `sources.tsv`; the build refuses one without.
- **Never change the model or deck IDs, nor a note's GUID.** GUIDs are read from `assets/notes/entities.tsv`, never
  recomputed; a deck's name is frozen once it is public.
- **Never key anything on a display name** where a code exists; join datasets on geometry or codes.
- **A table edit is two commits**: one in the data checkout, then this repository's, bumping `data.lock`
  (`python -m src.datalock --bump`). Media likewise with `media.lock`.
- **Write a committed table through `src/safewrite.py`**, never by opening it yourself; never rewrite a hand-curated
  table wholesale.
- `build/` is a cache and `reports/` is output: deleting either costs time, never correctness.
- The Windows console mangles UTF-8: check non-ASCII output by reading the file, not the terminal.
