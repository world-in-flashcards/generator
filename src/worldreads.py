"""What each map reads of the world layer, so that a country's outline that moves redraws only the maps that read it.

    uv run geo-deck --config config.toml --eez <zip> --codes-file <codes> --record-reads    # for the maps already drawn

Every map draws the other countries as context, from one layer of the prepared store (`prepared.World.countries`, with
each row's lake crossings in `prepared.Sea`). Keyed on that layer whole, one island's new outline redraws every map of
the world. So while a map is decided and drawn, every read of the layer is written down (`recording`), and the map is
fresh while

- its **inputs** are the same (`prepared.map_key`, which holds the layer whole), or
- its **narrow key** is the same (`prepared.narrow_key`: everything it is drawn from but the countries' outlines) and
  **every read it made gives the same answer today** (`Now.answer`).

A map is a function of its narrow key and of the answers to its reads, each of which depends on nothing else, so a map
whose narrow key and answers all stand would make the same reads again and come out the same. Nothing is estimated and
there is no threshold: an answer is compared whole.

**The reads**, each a short list, with its answer:

| read | made by | answer |
|---|---|---|
| ``view, level, lon, lat, reach, dropped, only, crs, extent, mpp, clip, pad`` | a canvas (`engine.Card._layer_polys`): the parts within its reach, projected and cut to it (`store.project_parts`) | a digest of the coordinates and rows, in order, of the parts whose box meets the canvas, less the rows the country's entry drops (``dropped``, or with ``only`` all but those): a part outside leaves the canvas as it is |
| ``parts, level, lon, lat, reach, dropped, only`` | any other `store.cull` of a level | the same of every part within the reach |
| ``row, what, labels`` | each row's ``lakes``, whether it was ``healed``, its ``area_m2`` or its ``crossings`` | their digest |
| ``full, label`` | a row's outline at full detail (`engine.Card._pieces_of`) | the outline's digest |
| ``ground, source, canvas`` | `sharedmaps.question_layer`: every row, or every country card, on a tap map's canvas | each code's ground on that canvas, as a digest; a code with none there is left out |
| ``copies, codes`` | `sharedmaps.moved_land` | every outline of each moved card |
| ``checks, members`` | `questionmaps.plan_question`'s refusals | the cards each would refuse |
| ``whole, why`` | any other use of the layer | the digest of the whole layer |

**Any use of the layer that is none of these marks the map as reading the whole of it** (`Guarded`, `GuardedParts`,
`GuardedRows`): the layer a card is given answers the reads above and hands out nothing else unmarked, so a reader added
later is conservative until it is taught. So do the hooks that compute from today's `BoundaryStore` what an entry lacks
(`engine.Engine.disputed_lines` and its like), and a call of `BoundaryStore.countries` outside a listed read.

The **labels** of the layer, in order, are in every narrow key: a row added, dropped or moved redraws every map. So are
the lakes, the ice shelves and the zones, whole, and everything else `datastamp.world_component` holds but the outlines.

**Where they are kept**: `world_reads.json` beside the cached maps (`Book`), by the map's name: the key it is cached under,
which is its `prepared.map_key` of the day it was drawn, its narrow key, its reads and the digest of their answers.
`Book.key` gives a map the key it is cached under while the above holds, and today's `prepared.map_key` otherwise, which
no cached map has. **A map with no record has the latter too**: it is fresh while nothing at all has moved, as before the
reads were kept, and is drawn at the first change. ``--record-reads`` gives the maps already drawn their records: each map fresh
under its `prepared.map_key` is decided and drawn again into a scratch folder, and its reads kept where the file comes out
as the cached one."""

from __future__ import annotations

import functools
import hashlib
import json
import os
import time
from dataclasses import fields, is_dataclass, replace
from pathlib import Path

import numpy as np
import shapely

from wif_map import store as _store

READS_VERSION = 1              # bump when a read's form or its answer's changes: every map is then drawn once
CONTENT_VERSION = 2            # bump when `entry_content` changes: every entry is then digested once
READS_FILE = "world_reads.json"
READS_KEY = "world_reads"      # under which a render's stats carry its reads, as `CANVASES_KEY` its canvases


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode("utf-8")).hexdigest()[:16]


# --- the content of a store entry --------------------------------------------------------------------------------

def _feed(h, v, seen: dict) -> None:
    """``v`` into the hash ``h``: every value an entry holds, by type. **Raises TypeError** on a type it does not know."""
    if v is None or isinstance(v, (bool, int, float, str)):
        h.update(f"{type(v).__name__}:{v!r};".encode("utf-8"))
    elif isinstance(v, bytes):
        h.update(b"bytes:%d;" % len(v) + v)
    elif isinstance(v, np.generic):
        h.update(f"np{v.dtype.str}:{v.item()!r};".encode("utf-8"))
    elif isinstance(v, np.ndarray):
        h.update(f"array{v.dtype.str}{v.shape};".encode("utf-8"))
        if v.dtype == object:
            for x in v.ravel():
                _feed(h, x, seen)
        else:
            h.update(np.ascontiguousarray(v).tobytes())
    elif isinstance(v, shapely.Geometry):
        h.update(b"geom;" + shapely.to_wkb(v, byte_order=1, include_srid=False))
    elif isinstance(v, _store.Parts):
        if id(v) not in seen:                       # levels that share one geometry are one object
            own = hashlib.sha256()
            for f in fields(v):
                _feed(own, getattr(v, f.name), seen)
            seen[id(v)] = own.digest()
        h.update(b"parts;" + seen[id(v)])
    elif isinstance(v, dict):
        h.update(f"dict{len(v)};".encode("utf-8"))
        for k, x in v.items():
            _feed(h, k, seen)
            _feed(h, x, seen)
    elif isinstance(v, (list, tuple)):
        h.update(f"{type(v).__name__}{len(v)};".encode("utf-8"))
        for x in v:
            _feed(h, x, seen)
    elif isinstance(v, (set, frozenset)):
        h.update(f"set{len(v)};".encode("utf-8"))
        for x in sorted(v, key=repr):
            _feed(h, x, seen)
    elif is_dataclass(v):
        h.update(f"{type(v).__name__};".encode("utf-8"))
        for f in fields(v):
            if isinstance(v, _store.Layer) and f.name == "seconds":
                continue                            # how long it took is not what it holds
            _feed(h, f.name, seen)
            _feed(h, getattr(v, f.name), seen)
    elif hasattr(v, "to_wkt") and hasattr(v, "srs"):
        h.update(b"crs;" + v.to_wkt().encode("utf-8"))
    elif hasattr(v, "columns") and hasattr(v, "iloc"):
        h.update(b"frame;")
        _feed(h, [str(c) for c in v.columns], seen)
        _feed(h, list(v.index), seen)
        _feed(h, getattr(v, "crs", None), seen)
        for i in range(len(v.columns)):
            _feed(h, list(v.iloc[:, i]), seen)
    elif isinstance(v, type(_NA)):
        h.update(b"na;")
    elif hasattr(v, "__dict__") and type(v).__module__.split(".")[0] in ("wif_map", "src"):
        h.update(f"{type(v).__name__};".encode("utf-8"))
        _feed(h, dict(sorted(vars(v).items())), seen)
    else:
        raise TypeError(f"worldreads: no digest for a {type(v).__module__}.{type(v).__name__}")


import pandas as _pd  # noqa: E402

_NA = _pd.NA


def content(obj) -> str:
    """A digest of what a value holds, the same for the same coordinates, rows and order, whenever it was built."""
    h = hashlib.sha256(b"content1")
    _feed(h, obj, {})
    return h.hexdigest()[:16]


def entry_content(obj) -> dict:
    """``field -> digest`` of a store entry's contents, without its key and the seconds it took: what a map drawn from it
    reads. An entry rebuilt from data that moved somewhere else has the same."""
    if is_dataclass(obj):
        items = {f.name: getattr(obj, f.name) for f in fields(obj)}
    else:
        items = dict(obj)
    out = {}
    for name, value in items.items():
        if name in ("key", "seconds", "notes"):
            continue
        if name == "gap_table" and isinstance(value, dict):
            value = {k: v for k, v in value.items() if k != "seconds"}
        if isinstance(value, _store.Layer):             # its rows' names, in order, which are in every narrow key
            out[f"{name} labels"] = content(value.labels)
        # A supply entry's cards one by one: a card's map reads its own.
        out[name] = ({code: content(card) for code, card in value.items()}
                     if name == "cards" and is_dataclass(obj) else content(value))
    return out


# --- the record --------------------------------------------------------------------------------------------------

class Ledger:
    """One map's reads, each once, in the order they were first made; ``ground`` the answers only the drawing can give."""

    def __init__(self):
        self.reads: dict[str, list] = {}
        self.ground: dict[str, dict] = {}
        self._culled: dict[int, np.ndarray] = {}
        self._kept: dict[int, np.ndarray] = {}
        self._rows: dict[str, set] = {}
        self._pending = None                            # the cull a canvas's projection is to follow (`dropping`)
        self.excused = 0

    def note(self, *read) -> str:
        key = json.dumps(read)
        self.reads.setdefault(key, list(read))
        return key

    def whole(self, why: str) -> None:
        if not any(r[0] == "whole" for r in self.reads.values()):
            self.note("whole", why)

    def row(self, what: str, label: str) -> None:
        self._rows.setdefault(what, set()).add(label)

    def _masks(self, parts: "GuardedParts") -> tuple:
        n = len(_raw(parts).part_row)
        return tuple(m.setdefault(parts.level, np.zeros(n, dtype=bool)) for m in (self._culled, self._kept))

    def cull(self, parts: "GuardedParts", lon, lat, reach, idx: np.ndarray) -> None:
        culled, kept = self._masks(parts)
        drop = sorted({int(r) for r in _DROPPED.rows}) if _DROPPED is not None else []
        left = idx[~np.isin(_raw(parts).part_row[idx], drop)] if drop else idx
        named, only = drop, False
        if 2 * len(drop) > len(parts.labels):           # a layer all but a few rows are left out of: those few are named
            named, only = sorted(set(range(len(parts.labels))) - set(drop)), True
        read = [int(parts.level), float(lon), float(lat), float(reach), [parts.labels[r] for r in named], only]
        if _DROPPED is not None and _DROPPED.canvas:
            self._pending = (parts.level, left, read, culled.copy())
            culled[idx] = True                          # until it is projected, for the rows to be left out by
            return
        culled[idx] = kept[left] = True
        self.note("parts", *read)

    def project(self, parts: "GuardedParts", idx: np.ndarray, view, clip: bool, pad_px: float, found: np.ndarray) -> None:
        """A canvas's projection of the parts ``idx``, which its cull left, and the parts ``found`` on it."""
        pending, self._pending = self._pending, None
        culled, kept = self._masks(parts)
        if pending is not None and pending[0] == parts.level:
            culled[:] = pending[3]
        if pending is None or pending[0] != parts.level or not np.array_equal(pending[1], idx):
            if len(idx) and not kept[idx].all():
                self.whole("project_parts")
            return
        canvas = [view.crs, list(view.extent), view.mpp, bool(clip), float(pad_px)]
        seen = on_view(_raw(parts), idx, *canvas)
        if len(np.setdiff1d(found, seen)):
            self.whole("project_parts")                 # the renderer keeps what `on_view` says it leaves out
        culled[seen] = kept[seen] = True
        self.note("view", *pending[2], *canvas)

    def covers(self, parts: "GuardedParts", idx, kept: bool) -> bool:
        mask = (self._kept if kept else self._culled).get(parts.level)
        return (mask is not None and isinstance(idx, np.ndarray) and idx.dtype.kind in "iu"
                and bool(mask[idx].all()))

    def as_stats(self) -> dict:
        return {"reads": [*self.reads.values(), *(["row", what, sorted(labels)] for what, labels in sorted(self._rows.items()))],
                "ground": self.ground}


_NOW: Ledger | None = None          # the map being drawn in this process
_DROPPED = None                     # the read being made (`dropping`): the rows it leaves out, and whether for a canvas


class recording:
    """``with recording() as ledger:`` - every read of the world layer until the end is ``ledger``'s."""

    def __enter__(self) -> Ledger:
        global _NOW
        if _NOW is not None:
            raise RuntimeError("worldreads: a map is being recorded already")
        _NOW = Ledger()
        return _NOW

    def __exit__(self, *exc):
        global _NOW
        _NOW = None
        return False


class dropping:
    """A canvas's read of a layer (`engine.Card._layer_polys`): a `cull`, less these rows - an entry names them, so a part of
    one that moves is none of the map's - and then the projection of what is left (`project_parts`). With ``canvas`` false
    nothing is projected, and the read is of every part its `cull` leaves."""

    def __init__(self, layer, rows, canvas: bool = True):
        guarded = isinstance(layer, Guarded)
        self.canvas = guarded and canvas
        self.rows = rows if guarded and rows is not None else ()

    def __enter__(self):
        global _DROPPED
        self.before, _DROPPED = _DROPPED, self

    def __exit__(self, *exc):
        global _DROPPED
        _DROPPED = self.before
        if _NOW is not None and _NOW._pending is not None:
            _NOW._pending = None
            _NOW.whole("a cull no projection followed")
        return False


def on_view(parts, idx: np.ndarray, crs: str, extent, mpp: float, clip: bool, pad_px: float) -> np.ndarray:
    """Which of these parts a canvas may hold: those whose projected box meets it, by the arithmetic of
    `store.project_parts`, which leaves out every other. `Ledger.project` checks each render against it."""
    if not len(idx):
        return idx
    coords, rings, offsets = _gather(parts, idx)
    x, y = _store.fwd(crs).transform(coords[:, 0], coords[:, 1])
    starts = rings[offsets[:-1]]                        # a part's box is its rings': every coordinate of it
    lo = [np.minimum.reduceat(v, starts) for v in (x, y)]
    hi = [np.maximum.reduceat(v, starts) for v in (x, y)]
    finite = np.isfinite([*lo, *hi]).all(axis=0)
    x0, y0, x1, y1 = extent
    px, py = (pad_px * mpp,) * 2 if clip else (0.5 * (x1 - x0), 0.5 * (y1 - y0))
    return idx[~finite | ~((hi[0] < x0 - px) | (lo[0] > x1 + px) | (hi[1] < y0 - py) | (lo[1] > y1 + py))]


class excused:
    """A stretch whose use of today's `BoundaryStore` is written down as reads of its own (`ground`, `copies`, `checks`)."""

    def __enter__(self):
        if _NOW is not None:
            _NOW.excused += 1

    def __exit__(self, *exc):
        if _NOW is not None:
            _NOW.excused -= 1
        return False


def _whole(why: str) -> None:
    if _NOW is not None:
        _NOW.whole(why)


def excusing(f):
    """A function whose body is `excused`: what it reads of the countries it writes down itself."""
    @functools.wraps(f)
    def inner(*args, **kwargs):
        with excused():
            return f(*args, **kwargs)
    return inner


def whole(why: str) -> None:
    """The map being drawn depends on the whole layer, by a use of today's `BoundaryStore` no read covers; nothing where
    no map is, or in an `excused` stretch."""
    if _NOW is not None and not _NOW.excused:
        _NOW.whole(why)


def note_ground(source: str, canvas: list, grounds: dict) -> None:
    """A tap map's read of every outline of ``source`` (``"rows"``: the layer's; ``"cards"``: the country cards' own) on a
    canvas (`sharedmaps.canvas_of`): ``grounds`` is ``code -> its ground there``, in canvas px."""
    if _NOW is None:
        return
    key = _NOW.note("ground", source, canvas)
    _NOW.ground[key] = {code: ground_digest(g) for code, g in sorted(grounds.items()) if g is not None and not g.is_empty}


def note(*read) -> None:
    if _NOW is not None:
        _NOW.note(*read)


def ground_digest(g) -> str:
    return hashlib.sha256(shapely.to_wkb(g, byte_order=1, include_srid=False)).hexdigest()[:12]


# --- the guarded layer ------------------------------------------------------------------------------------------

def _raw(x):
    return object.__getattribute__(x, "_raw")


class GuardedRows:
    """A list, a dict or an array with one entry a row: an entry asked for by its row is a read of that row; anything
    else, of the whole layer."""

    def __init__(self, raw, labels: list, what: str):
        object.__setattr__(self, "_raw", raw)
        object.__setattr__(self, "_labels", labels)
        object.__setattr__(self, "_what", what)

    def _row(self, r) -> None:
        if _NOW is None:
            return
        if isinstance(r, (int, np.integer)) and not isinstance(r, bool) and 0 <= int(r) < len(self._labels):
            _NOW.row(self._what, self._labels[int(r)])
        else:
            _NOW.whole(f"{self._what}[{type(r).__name__}]")

    def __getitem__(self, r):
        self._row(r)
        return _raw(self)[r]

    def get(self, r, default=None):
        self._row(r)
        return _raw(self).get(r, default)

    def __contains__(self, r):
        self._row(r)
        return r in _raw(self)

    def __len__(self):
        _whole(f"{self._what} len")
        return len(_raw(self))

    def __iter__(self):
        _whole(f"{self._what} iter")
        return iter(_raw(self))

    def __array__(self, *args, **kwargs):
        _whole(f"{self._what} array")
        return np.asarray(_raw(self), *args, **kwargs)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        _whole(f"{self._what}.{name}")
        return getattr(_raw(self), name)


class _PartRows:
    """`Parts.part_row`, or `polar`'s answer, of a guarded level: asked for the parts a read of this map found."""

    def __init__(self, raw: np.ndarray, parts: "GuardedParts", what: str):
        self._raw, self._parts, self._what = raw, parts, what

    def __getitem__(self, idx):
        if _NOW is not None and not _NOW.covers(self._parts, idx, kept=False):
            _NOW.whole(self._what)
        return self._raw[idx]

    def __array__(self, *args, **kwargs):
        _whole(self._what)
        return np.asarray(self._raw, *args, **kwargs)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        _whole(f"{self._what}.{name}")
        return getattr(self._raw, name)

    def _compared(self, other, how):
        _whole(self._what)
        return getattr(self._raw, how)(other)

    def __eq__(self, other):
        return self._compared(other, "__eq__")

    def __ne__(self, other):
        return self._compared(other, "__ne__")

    def __len__(self):
        _whole(self._what)
        return len(self._raw)

    def __iter__(self):
        _whole(self._what)
        return iter(self._raw)

    __hash__ = None


class GuardedParts:
    """One level of the world layer: `cull` writes the read down, `gather`, `polar` and ``part_row`` answer for the parts
    it found, and any other use of it is one of the whole layer."""

    def __init__(self, raw, level: int, labels: list):
        object.__setattr__(self, "_raw", raw)
        object.__setattr__(self, "level", level)
        object.__setattr__(self, "labels", labels)

    @property
    def part_row(self):
        return _PartRows(_raw(self).part_row, self, "part_row")

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        _whole(f"parts.{name}")
        return getattr(_raw(self), name)


class Guarded:
    """The world layer as a card is given it (see the module's docstring). Its name, its labels (in every narrow key) and
    that it holds no unpunched levels are free; the rest is a read."""

    def __init__(self, layer):
        object.__setattr__(self, "_raw", layer)
        self.name, self.labels = layer.name, layer.labels
        self.plain = layer.plain
        self.levels = {i: GuardedParts(p, i, layer.labels) for i, p in layer.levels.items()}
        self.lakes = None if layer.lakes is None else GuardedRows(layer.lakes, layer.labels, "lakes")
        self.healed = GuardedRows(layer.healed, layer.labels, "healed")
        self.area_m2 = GuardedRows(layer.area_m2, layer.labels, "area_m2")
        if layer.plain is not None:
            raise ValueError("worldreads: the world layer holds unpunched levels, which no read covers")

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        _whole(f"layer.{name}")
        return getattr(_raw(self), name)


def guard_world(world):
    return replace(world, countries=Guarded(world.countries))


def guard_sea(sea, labels: list):
    return replace(sea, world_crossings=_store.Crossings(GuardedRows(sea.world_crossings.rows, labels, "crossings")))


class Entries(_store.Entries):
    """`wif_map.store.Entries` whose world layer is guarded."""

    @property
    def world(self):
        if self._world is None:
            self._world = guard_world(super().world)
        return self._world

    @property
    def sea(self):
        if self._sea is None:
            self._sea = guard_sea(super().sea, self.world.countries.labels)
        return self._sea


_cull, _gather, _polar, _project = _store.cull, _store.gather, _store.polar, _store.project_parts


def cull(parts, lon, lat, reach_km):
    if not isinstance(parts, GuardedParts):
        return _cull(parts, lon, lat, reach_km)
    idx = _cull(_raw(parts), lon, lat, reach_km)
    if _NOW is not None:
        _NOW.cull(parts, lon, lat, reach_km, idx)
    return idx


def gather(parts, idx):
    if not isinstance(parts, GuardedParts):
        return _gather(parts, idx)
    if _NOW is not None and len(idx) and not _NOW.covers(parts, idx, kept=True):
        _NOW.whole("gather")
    return _gather(_raw(parts), idx)


def polar(parts):
    if not isinstance(parts, GuardedParts):
        return _polar(parts)
    return _PartRows(_polar(_raw(parts)), parts, "polar")


def project_parts(parts, idx, view, clip=True, pad_px=_store.PAD_PX):
    if not isinstance(parts, GuardedParts):
        return _project(parts, idx, view, clip=clip, pad_px=pad_px)
    out = _project(_raw(parts), idx, view, clip=clip, pad_px=pad_px)
    if _NOW is not None:
        _NOW.project(parts, idx, view, clip, pad_px, out[1])
    return out


# The renderer's readers ask for these by name in `wif_map.store`, its own functions among them; on a layer that is not
# guarded each is what it was.
_store.cull, _store.gather, _store.polar, _store.project_parts = cull, gather, polar, project_parts


# --- the answers today ------------------------------------------------------------------------------------------

def outline_digest(geom) -> str:
    return "-" if geom is None else hashlib.sha256(shapely.to_wkb(geom, byte_order=1, include_srid=False)).hexdigest()[:16]


class Now:
    """The world layer as it stands, answering the reads of `Book`. ``root`` is the prepared store, ``store`` today's
    `BoundaryStore` and ``cards`` the codes of the country cards a tap map may ask; without them only the layer itself can be
    asked. The parts are read on their first need: a run whose layer has not moved asks nothing."""

    def __init__(self, root: Path, store=None, cards=()):
        from . import prepared

        self.root, self.store = Path(root), store
        world, sea = prepared.contents(self.root, "world"), prepared.contents(self.root, "sea")
        self.world = digest([READS_VERSION, world["countries"], sea["world_crossings"]])
        # Every outline at full detail, beside the layer: one can move by less than the layer's finest level shows.
        self._tables = {"rows": {}, "cards": {}}
        if store is not None:
            frame = store.countries()
            self._tables = {"rows": {str(k): outline_digest(g) for k, g in zip(frame.index, frame.geometry.values)},
                            "cards": {code: outline_digest(self.outline("cards", code)) for code in sorted(set(cards))}}
        self.at = {"world": self.world, **{source: digest(table) for source, table in self._tables.items()}}
        self._layer = self._crossings = None
        self._level: dict = {}
        self._memo: dict = {}
        self._rows: dict = {}

    def table(self, source: str) -> dict:
        """``code -> its outline's digest``: every row of the layer at full detail, or every country card's own land."""
        return self._tables[source]

    def _load(self):
        if self._layer is None:
            self._layer = _store.load(_store.entry_path(self.root, "world")).countries
            self._crossings = _store.load(_store.entry_path(self.root, "sea")).world_crossings.rows
            self._index = {k: i for i, k in enumerate(self._layer.labels)}

    def _parts(self, level: int) -> tuple:
        """``(boxes, rows, digests)`` of a level's parts; a part's digest is of its rings' coordinates as `gather` hands
        them out."""
        if level not in self._level:
            self._load()
            p = self._layer.levels[level]
            first, last = p.ring_offsets[p.part_offsets[:-1]], p.ring_offsets[p.part_offsets[1:]]
            coords, out = np.ascontiguousarray(p.coords), []
            for i in range(len(p.part_row)):
                h = hashlib.blake2b(coords[first[i]:last[i]].tobytes(), digest_size=12)
                h.update((p.ring_offsets[p.part_offsets[i]:p.part_offsets[i + 1] + 1] - first[i]).tobytes())
                out.append(h.digest())
            self._level[level] = (_store.bounds(p), p.part_row, out)
        return self._level[level]

    def answer(self, read: list, recorded: dict | None, at: dict, tables: dict):
        """The read's answer today. ``recorded`` is a ``ground`` read's answer when it was made and ``at`` the digests it
        was made under: only the codes whose outline moved since (``tables``) are worked out again."""
        if read[0] == "ground":
            return self._ground(read, recorded or {}, tables.get(at.get(read[1], ""), {}))
        key = json.dumps(read)
        if key not in self._memo:
            self._memo[key] = self._answer(read)
        return self._memo[key]

    def _answer(self, read: list):
        kind = read[0]
        if kind in ("parts", "view"):
            _, level, lon, lat, reach, named, only, *canvas = read
            boxes, rows, digests = self._parts(level)
            if not len(rows):
                return "-"
            idx = np.nonzero(_store.bbox_distance_km(boxes, lon, lat) <= reach)[0]
            if named or only:
                idx = idx[np.isin(rows[idx], [self._index[k] for k in named if k in self._index], invert=not only)]
            if canvas:
                idx = on_view(self._layer.levels[level], idx, *canvas)
            h = hashlib.blake2b(rows[idx].tobytes(), digest_size=12)
            for i in idx:
                h.update(digests[i])
            return h.hexdigest()
        if kind == "row":
            self._load()
            return digest([self._row(read[1], label) for label in read[2]])
        if kind == "full":
            return self.table("rows").get(read[1], "-")
        if kind == "copies":
            return {code: [*self._copy(code), self.table("cards").get(code, "-")] for code in read[1]}
        if kind == "checks":
            from . import sharedmaps

            return [sorted(sharedmaps.under_other_rows(self.store, read[1])),
                    sorted(sharedmaps.lumped_rows(self.store, read[1]))]
        if kind == "whole":
            return self.world
        raise LookupError(f"worldreads: no such read {read!r}")

    def _row(self, what: str, label: str) -> str:
        if (what, label) not in self._rows:
            r, layer = self._index.get(label), self._layer
            self._rows[what, label] = "-" if r is None else content(
                {"lakes": lambda: None if layer.lakes is None else layer.lakes[r],
                 "healed": lambda: bool(layer.healed[r]), "area_m2": lambda: float(layer.area_m2[r]),
                 "crossings": lambda: self._crossings.get(r)}[what]())
        return self._rows[what, label]

    def _copy(self, code: str) -> list:
        out = []
        for outline in (self.store.natural_earth_geometry, self.store.country_geometry):
            try:
                out.append(outline_digest(outline(code)))
            except LookupError:
                out.append("-")
        return out

    def _ground(self, read: list, recorded: dict, before: dict) -> dict:
        from . import sharedmaps

        _, source, canvas = read
        today, out = self.table(source), dict(recorded)
        for code in sorted(set(before) | set(today)):
            if before.get(code) == today.get(code):
                continue
            key = json.dumps([read, code])
            if key not in self._memo:
                self._memo[key] = None
                if code in today:
                    g = sharedmaps.on_canvas(canvas, self.outline(source, code), source)
                    self._memo[key] = None if g.is_empty else ground_digest(g)
            out.pop(code, None)
            if self._memo[key] is not None:
                out[code] = self._memo[key]
        return dict(sorted(out.items()))

    def outline(self, source: str, code: str):
        if source == "rows":
            return self.store.countries().geometry[code]
        from .codes import Level, RegionCode

        rc = RegionCode(value=code, level=Level.COUNTRY, country=code)
        return self.store.drawn_geometry(rc, self.store.record(rc).geometry)


class Book:
    """The reads of every cached map of one folder (`READS_FILE`)."""

    def __init__(self, folder: Path, now):
        self.path = Path(folder) / READS_FILE
        self._make = now                    # makes the `Now`, once something is asked of it: the store is built by then
        state = {}
        if self.path.exists():
            try:
                state = json.loads(self.path.read_text(encoding="utf-8"))
            except ValueError:
                state = {}
        if state.get("version") != READS_VERSION:
            state = {}
        self.maps: dict = state.get("maps", {})
        self.tables: dict = state.get("tables", {})
        self._dirty = False

    @functools.cached_property
    def now(self) -> Now:
        return self._make()

    def holds(self, name: str, narrow: str) -> bool:
        """Whether ``name`` would come out today as it was drawn: under the same narrow key, every read answered alike."""
        entry = self.maps.get(name)
        if entry is None or entry["narrow"] != narrow:
            return False
        at, now = entry["at"], self.now.at
        if all(at.get(k) == v for k, v in now.items()):
            return True
        given = {json.dumps(r): g for r, g in entry.get("ground", [])}
        for i, read in enumerate(entry["reads"]):
            if read[0] == "view":                       # the same parts in reach: the canvas need not be projected
                near = self.now.answer(["parts", *read[1:7]], None, at, self.tables)
                if near == entry["near"].get(str(i)):
                    continue
            if digest(self.now.answer(read, given.get(json.dumps(read)), at, self.tables)) != entry["answers"][i]:
                return False
        entry["near"] = self._near(entry["reads"])
        entry["at"] = dict(now)             # the same answers: compared with today's layer from now on
        self._keep_tables(entry)
        self._dirty = True
        return True

    def key(self, name: str, inputs: str, narrow) -> str:
        """The key ``name`` is cached under where it would come out today as it was drawn, else ``inputs``, its key as
        everything stands (`prepared.map_key`). ``narrow`` gives its narrow key, and is asked only where its inputs moved
        since it was last compared."""
        entry = self.maps.get(name)
        if entry is None:
            return inputs
        if entry["inputs"] != inputs:
            if not self.holds(name, narrow()):
                return inputs
            entry["inputs"] = inputs
            self._dirty = True
        return entry["key"]

    def asks(self, name: str, inputs: str) -> bool:
        """Whether `key` needs the narrow key, and so the prepared entries."""
        return name in self.maps and self.maps[name]["inputs"] != inputs

    def put(self, name: str, inputs: str, narrow: str, stats: dict) -> None:
        """A map just drawn under ``inputs``: its reads (`Ledger.as_stats`), and their answers on the layer it was drawn
        from."""
        given, now = stats["ground"], self.now.at
        answers = [digest(given[json.dumps(r)] if r[0] == "ground" else self.now.answer(r, None, now, self.tables))
                   for r in stats["reads"]]
        entry = self.maps[name] = {"key": inputs, "inputs": inputs, "narrow": narrow, "at": dict(now),
                                   "reads": stats["reads"], "answers": answers, "near": self._near(stats["reads"])}
        if given:
            entry["ground"] = [[r, given[json.dumps(r)]] for r in stats["reads"] if r[0] == "ground"]
        self._keep_tables(entry)
        self._dirty = True

    def _near(self, reads: list) -> dict:
        """Of each canvas's read, the answer as if its canvas filled its reach: where that stands, so does the read's."""
        return {str(i): self.now.answer(["parts", *r[1:7]], None, {}, {}) for i, r in enumerate(reads) if r[0] == "view"}

    def _keep_tables(self, entry: dict) -> None:
        for source in {r[1] for r in entry["reads"] if r[0] == "ground"}:
            self.tables.setdefault(entry["at"][source], self.now.table(source))

    def flush(self) -> None:
        if not self._dirty:
            return
        used = {e["at"][r[1]] for e in self.maps.values() for r in e["reads"] if r[0] == "ground"}
        self.tables = {k: v for k, v in self.tables.items() if k in used}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"version": READS_VERSION, "maps": dict(sorted(self.maps.items())),
                                   "tables": self.tables}, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.path)
        self._dirty = False


class Keys:
    """The keys of one run's maps (`Book.key`), for `cli`. ``full(code, base)`` is a card's `prepared.map_key` and
    ``narrow(code, base)`` its narrow key; ``ready(codes)`` builds what the narrow keys of these cards read. ``bases`` holds
    what each frame's base is keyed on, ``name -> (inputs, narrow key's maker, codes)``, for the tap maps drawn on it. With
    ``recording`` the maps already drawn are given their records (``--record-reads``)."""

    def __init__(self, book: Book, full, narrow, ready, recording: bool = False):
        self.book, self.full, self.recording = book, full, recording
        self._ready, self._narrow, self._seen, self._done = ready, narrow, {}, set()
        self.bases: dict = {}

    def ready(self, codes) -> None:
        new = {c.value: c for c in codes if c.value not in self._done}
        if new:
            self._ready(list(new.values()))
            self._done |= set(new)

    def narrow(self, code, base: bool = False) -> str:
        if (code.value, base) not in self._seen:
            self.ready([code])
            self._seen[code.value, base] = self._narrow(code, base)
        return self._seen[code.value, base]

    def key(self, name: str, inputs: str, narrow, codes=()) -> str:
        if self.book.asks(name, inputs):
            self.ready(codes)
        return self.book.key(name, inputs, narrow)

    def put(self, name: str, inputs: str, narrow: str, stats: dict | None) -> None:
        """The reads in a drawn map's ``stats``, taken out of them and kept."""
        reads = (stats or {}).pop(READS_KEY, None)
        if reads is not None:
            self.book.put(name, inputs, narrow, reads)

    def unrecorded(self, name: str) -> bool:
        return self.recording and name not in self.book.maps


def same_files(drawn: Path, kept: Path) -> bool:
    return Path(drawn).exists() and Path(kept).exists() and Path(drawn).read_bytes() == Path(kept).read_bytes()
