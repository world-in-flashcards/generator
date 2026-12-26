"""Where the fetched datasets live: one folder, which need not be inside this repository.

Everything fetched or downloaded - the boundary datasets, the Overture and COD-AB mirrors, the Wikipedia and
Flags of the World stores, the staging layers, the inboxes - sits under one root. ``data/`` is its name in
every path this project writes or reads: a relative path whose first part is ``data`` means "under the
datasets root", wherever that is. So `config.toml`, the documented commands (``--eez data/boundaries/...``)
and the file labels the committed tables carry (``data/commons/X-e1.png`` in `masks.tsv`) stay as they are.

The root is, in order:

1. the environment variable ``WIF_DATASETS``;
2. ``datasets`` under ``[paths]`` in ``local.toml`` beside `config.toml` - a per-machine file, never committed;
3. ``data/`` in this repository, as before.

The tables - the data repository, `world-in-flashcards/data` - are found the same way (ruled 2026-11-23 by Jens
Nordmark (@nordmarj): a sibling checkout, not a submodule). ``assets/notes/`` is their name in every path, read under
the tables root:

1. the environment variable ``WIF_TABLES``;
2. ``tables`` under ``[paths]`` in ``local.toml``;
3. ``../data`` beside this repository.

A relative ``assets/notes`` path is taken as the tables only where it is read from this repository's own folder (the
working directory, or a config file's): a test that builds its own ``assets/notes`` in a temporary folder keeps it.
The data commit a build uses is pinned in ``data.lock`` (`src/datalock.py`).

The pictures - every flag and emblem layer the build reads, in the private repository `world-in-flashcards/media` -
are found the same way (ruled 2026-11-24 by Jens Nordmark (@nordmarj): the full, exact picture set kept apart from the
generator and from the fetched data). Their old paths stay their names, so `config.toml`, `sources.tsv`, `masks.tsv`
and every other table keep their labels:

======================  ==========================
name                    folder in the media root
======================  ==========================
``assets/media/``       ``checked/``
``data/commons/``       ``commons/``
``data/government/``    ``government/``
``data/reconstructed/`` ``reconstructed/``
``data/fotw_images/``   ``fotw_images/``
``data/government_inbox/`` ``government_inbox/``
``data/currency_signs/`` ``currency_signs/``
======================  ==========================

The media root is ``WIF_MEDIA``, else ``media`` under ``[paths]`` in ``local.toml``, else ``../media`` beside this
repository; ``assets/media`` is read there only from this repository's folder, as ``assets/notes`` is. The media
commit a build uses is pinned in ``media.lock`` (`src/datalock.py`).

The layout of a fresh setup (2026-11-23, at Jens Nordmark (@nordmarj)'s request) keeps the fetched data and the
tables beside the project's repositories: ``world-in-flashcards/{generator, data, media, map-renderer, deck-writer,
website, datasets}``.
"""
from __future__ import annotations

import os
import tomllib
from pathlib import Path, PurePath

ENV = "WIF_DATASETS"
PREFIX = "data"
TABLES_ENV = "WIF_TABLES"
TABLES_PREFIX = ("assets", "notes")
MEDIA_ENV = "WIF_MEDIA"
CHECKED_PREFIX = ("assets", "media")
# Each picture folder's name -> its folder in the media root.
MEDIA_FOLDERS = {
    CHECKED_PREFIX: "checked",
    (PREFIX, "commons"): "commons",
    (PREFIX, "government"): "government",
    (PREFIX, "reconstructed"): "reconstructed",
    (PREFIX, "fotw_images"): "fotw_images",
    (PREFIX, "government_inbox"): "government_inbox",
    (PREFIX, "currency_signs"): "currency_signs",
}
REPO = Path(__file__).resolve().parent.parent
LOCAL_CONFIG = REPO / "local.toml"


def _local_root(key: str = "datasets") -> str | None:
    try:
        with LOCAL_CONFIG.open("rb") as fh:
            value = tomllib.load(fh).get("paths", {}).get(key)
    except FileNotFoundError:
        return None
    return str(value) if value else None


def _absolute(value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else (REPO / path).resolve()


def root() -> Path:
    """The datasets root: ``WIF_DATASETS``, else ``local.toml``'s ``[paths] datasets``, else ``data/`` here.
    A relative value is taken from this repository's top level."""
    value = os.environ.get(ENV) or _local_root()
    return _absolute(value) if value else REPO / PREFIX


def tables_root() -> Path:
    """The tables root: ``WIF_TABLES``, else ``local.toml``'s ``[paths] tables``, else ``../data`` beside this
    repository. A relative value is taken from this repository's top level."""
    value = os.environ.get(TABLES_ENV) or _local_root("tables")
    return _absolute(value) if value else REPO.parent / "data"


def tables(*parts: str | PurePath) -> Path:
    """A path under the tables root: ``tables("regions.tsv")``; ``tables()`` is the root itself."""
    return tables_root().joinpath(*parts)


def media_root() -> Path:
    """The pictures' root: ``WIF_MEDIA``, else ``local.toml``'s ``[paths] media``, else ``../media`` beside this
    repository. A relative value is taken from this repository's top level."""
    value = os.environ.get(MEDIA_ENV) or _local_root("media")
    return _absolute(value) if value else REPO.parent / "media"


def media(*parts: str | PurePath) -> Path:
    """A path under the media root: ``media("checked", "SWE-f1.svg")``; ``media()`` is the root itself."""
    return media_root().joinpath(*parts)


def _media_folder(parts: tuple[str, ...]) -> Path | None:
    """The media path a ``assets/media/...`` or ``data/<picture folder>/...`` name stands for, else None."""
    folder = MEDIA_FOLDERS.get(tuple(parts[:2]))
    return media_root().joinpath(folder, *parts[2:]) if folder else None


def _is_tables(parts: tuple[str, ...]) -> bool:
    return parts[:2] == TABLES_PREFIX


def _here(base: str | PurePath | None) -> bool:
    try:
        return Path(base if base is not None else Path.cwd()).resolve() == REPO
    except OSError:
        return False


def path(*parts: str | PurePath) -> Path:
    """A path under the datasets root: ``path("boundaries", "x.zip")`` or ``path("boundaries/x.zip")``;
    ``path()`` is the root itself. A picture folder (``path("commons")``) is the media root's."""
    joined = PurePath(*parts) if parts else None
    if joined is not None and joined.parts:
        moved = _media_folder((PREFIX, *joined.parts))
        if moved is not None:
            return moved
    return root().joinpath(*parts)


def resolve(value: str | PurePath, base: str | PurePath | None = None) -> Path:
    """``value`` with a leading picture folder (``data/commons/``, and ``assets/media/`` where read from this
    repository's folder) read as the media root's, a leading ``data/`` as the datasets root, and a leading
    ``assets/notes/`` as the tables root where it is read from this repository's folder (``base``, default the working
    directory); any other path unchanged. For a path a person or a table wrote: an argument, a config entry, a file
    label."""
    value = Path(value)
    if not value.is_absolute() and value.parts:
        if value.parts[0] == PREFIX or _here(base):
            moved = _media_folder(value.parts)
            if moved is not None:
                return moved
        if value.parts[0] == PREFIX:
            return root().joinpath(*value.parts[1:])
        if _is_tables(value.parts) and _here(base):
            return tables_root().joinpath(*value.parts[2:])
    return value


def under(tree: str | PurePath, rel: str | PurePath) -> Path:
    """``rel`` inside ``tree``: in this repository a ``data/`` path goes to the datasets root (a picture folder to the
    media root), ``assets/notes`` and ``assets/media`` to theirs; in any other tree (a test's, a copy's) it stays under
    that tree, as before."""
    if Path(tree).resolve() == REPO:
        parts = Path(rel).parts
        named = parts[:1] == (PREFIX,) or _is_tables(parts) or tuple(parts[:2]) == CHECKED_PREFIX
        return resolve(rel, base=REPO) if named else Path(tree) / rel
    return Path(tree) / rel


def label(value: str | PurePath) -> str:
    """``value`` as the committed tables and the reports write a path: ``assets/media/...`` and ``data/commons/...``
    for the media root's folders, ``data/...`` under the datasets root, ``assets/notes/...`` under the tables root,
    relative to the working directory where it can be, else as given."""
    value = Path(value)
    full = value.resolve()
    try:
        inside = full.relative_to(media_root().resolve()).parts
    except ValueError:
        inside = ()
    if inside:
        for name, folder in MEDIA_FOLDERS.items():
            if inside[0] == folder:
                return PurePath(*name, *inside[1:]).as_posix()
    try:
        return PurePath(PREFIX, full.relative_to(root().resolve())).as_posix()
    except ValueError:
        pass
    try:
        return PurePath(*TABLES_PREFIX, full.relative_to(tables_root().resolve())).as_posix()
    except ValueError:
        pass
    try:
        return full.relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return value.as_posix()
