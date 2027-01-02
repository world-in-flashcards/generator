"""What the boundary data says today, as a short string a map's cache key can carry.

A map draws far more than the region it highlights. :meth:`BoundaryStore.context` hands the
renderer the rest of the world, every country's maritime outline, the lakes, the subdivision
gap and the sibling subdivisions - and **none of that is in the region's own geometry key**, so
without this stamp a boundary change leaves every cached map looking fresh. Measured: a 53-code
subset built warm and built cold differed in 7 of 188 zip members, all of them maps, which breaks
the requirement that a deck rebuilt after `build/` is deleted be identical.

The stamp is **two components**, and the split is the whole design:

```
data key for a level-0 map      = H(world)
data key for a subdivision map  = H(world, country(code.country))
```

**A map never draws a foreign country's subdivisions.** `context` adds `subdivision_gap`,
`_iso_frame`/`adm1` and `adm2` for `code.country` and nothing else; the world layer is Natural
Earth's countries, which no subdivision source touches. So a GADM edit for Brazil cannot change
Finland's map, and the stamp does not pretend it can - which is what keeps the invalidation
proportionate rather than re-rendering all 4,064 maps on any boundary commit.

**Both components are a pure function of what is on disk plus the tables, never of the code
list.** That is a hard requirement rather than a nicety: if a subset run computed a different
stamp from a world run, the two would invalidate each other's files for ever.

**How each input is stood in for**: hash the *outcome* where the layer is already materialised
in the parent and its assembly is non-trivial (the countries layer); hash the *file* where the
layer is read as published (lakes, the EEZ zip, Natural Earth's admin-1); *stat* the file where
reading it is expensive (GADM and geoBoundaries, 17.3 GB between them); take the *pin* where the
publisher gives one (COD-AB's edition, the World Bank's version). **Never Overture's release** (ruled
2026-10-22 by Jens Nordmark (@nordmarj)): a component that reads Overture holds what it reads - ids and the
sha256 of the WKB as stored, or the outcome drawn - so a new release moves only the cards whose data moved. Measured on this machine, the whole
stamp costs well under a second per run, and no multi-gigabyte file is read to answer "is this
cached file fresh".

**On `mtime`.** `data/` and `build/` are gitignored local trees that move together, so an mtime
that changes without the bytes changing - a restore, a copy to another machine - costs one
re-render and nothing else; `BoundaryStore._fetch` never rewrites a file that already exists, so
it does not happen in normal use. If it ever became routine the upgrade is a digest sidecar keyed
on `(path, size, mtime)`, not a change to this design.

What is deliberately **out**, with the reason: `iso3166_2.PROVISIONAL` (never
read on the boundary path), the map-units layer and `ISO_MULTI_UNIT` (records, whose geometry is
already in :func:`media.geometry_key`), `NE_MERGED_NAMES` and every table that reaches note text
rather than a pixel, the Wikidata join tables, and `subdivision_sources.toml`'s bytes - the
*resolved* values go in, so editing a comment in a file that is mostly comments does not
re-render the world.

The *selection logic* those tables feed is covered by `boundaries.BOUNDARY_ALGORITHM_VERSION`, a
hand-bumped integer exactly like `render.RENDER_ALGORITHM_VERSION`. Hashing the source of
`boundaries.py` was considered and rejected: this project rewrites that file's prose constantly,
a prose-triggered full re-render would fire weekly, and a check people learn to silence is worse
than no check.
"""

from __future__ import annotations

import hashlib
import json
import weakref
from dataclasses import dataclass, field
from pathlib import Path

from . import boundaries, gadmiso, iso3166_2
from .codes import RegionCode
from . import datasets

# How a key holds what it reads from Overture, in the Overture part of every component that has no version of
# its own scoped to the same cards (`country_component`'s `ovt`, `panel_zoom`'s `overture`, `disputed`'s parts):
# the content, never the release (ruled 2026-10-22 by Jens Nordmark (@nordmarj)).
OVERTURE_CONTENT_VERSION = 1

# What a missing input hashes as. Absent is a state like any other: it has to key
# differently from present, and a stamp must still be computable on a machine where a
# dataset has not been pulled, so this can never raise.
ABSENT = "absent"

_HASH_CHUNK = 1 << 20


def _digest(payload) -> str:
    """Canonical JSON of a nested structure, hashed. Key order never reaches the value."""
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# Memo for :func:`file_digest`, keyed on the file's own identity rather than its path, so an
# entry cannot outlive the bytes it describes. Natural Earth's admin-1 zip is asked for once
# per `ne` country, and re-reading 14.9 MB thirty times to get thirty identical answers is the
# difference between a stamp that costs a fraction of a second and one people notice.
_FILE_DIGESTS: dict[tuple[str, int, int], str] = {}


def file_digest(path: Path) -> str:
    """``sha256`` of a file's bytes, or :data:`ABSENT`.

    For a layer read exactly as published and small enough to hash in hundredths of a
    second: the lakes zip (2.3 MB), the EEZ zip (26.4 MB), Natural Earth's admin-1 (14.9 MB).
    """
    path = Path(path)
    try:
        st = path.stat()
    except OSError:
        return ABSENT
    key = (str(path), st.st_size, st.st_mtime_ns)
    if key in _FILE_DIGESTS:
        return _FILE_DIGESTS[key]
    try:
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            while chunk := fh.read(_HASH_CHUNK):
                digest.update(chunk)
    except OSError:
        return ABSENT
    _FILE_DIGESTS[key] = digest.hexdigest()[:16]
    return _FILE_DIGESTS[key]


def layer_digest(data_dir: Path, name: str) -> str:
    """What a key holds of one Natural Earth layer: its zip's digest, or, where only the unpacked files are there (the
    fetch list names those), one digest over the files. The two differ, so a map drawn beside the zip is drawn again
    beside the files."""
    root = Path(data_dir)
    zipped = file_digest(root / f"{name}.zip")
    if zipped != ABSENT or not (root / name).is_dir():
        return zipped
    files = "".join(f"{p.name} {file_digest(p)}\n" for p in sorted((root / name).iterdir()) if p.is_file())
    return hashlib.sha256(files.encode("utf-8")).hexdigest()[:16]


def file_stamp(path: Path) -> str:
    """``size:mtime_ns``, or :data:`ABSENT`.

    For the files it would be absurd to read: GADM's 254 GPKGs and geoBoundaries' 711
    GeoJSONs come to 17.3 GB, and a country needs exactly one of them. See the module
    docstring on what an mtime that moves without the bytes costs.
    """
    path = Path(path)
    try:
        st = path.stat()
    except OSError:
        return ABSENT
    return f"{st.st_size}:{st.st_mtime_ns}"


_LIBRARIES: dict[str, str] | None = None


def library_versions() -> dict[str, str]:
    """The rendering stack, as strings.

    Not a dataset, but it moves pixels, and without it a library bump could be ruled out as the
    cause of a changed map only by hand. Four strings already in memory,
    and no rendering dependency has moved since 2026-09-11, so it costs nothing today and one
    re-render the day one does.
    """
    global _LIBRARIES
    if _LIBRARIES is not None:
        return _LIBRARIES
    from importlib.metadata import PackageNotFoundError, version

    out: dict[str, str] = {}
    for name in ("matplotlib", "shapely", "pyogrio", "numpy"):
        try:
            out[name] = version(name)
        except PackageNotFoundError:  # pragma: no cover - every one is a hard dependency
            out[name] = ABSENT
    try:
        import shapely

        out["geos"] = str(shapely.geos_version_string)
    except Exception:  # pragma: no cover - shapely is a hard dependency
        out["geos"] = ABSENT
    try:
        import pyogrio

        out["gdal"] = str(pyogrio.__gdal_version_string__)
    except Exception:  # pragma: no cover - pyogrio is a hard dependency
        out["gdal"] = ABSENT
    _LIBRARIES = out
    return out


# The digest of the world layer each store last gave, with the frame it was made of: every country's entry key holds the
# world component, so a plan asks for it once per country, seconds each. A store that gives another frame is hashed anew.
_COUNTRIES_DIGESTS: "weakref.WeakKeyDictionary[object, tuple]" = weakref.WeakKeyDictionary()


def countries_digest(store) -> str:
    """The assembled world layer as it is drawn: ``iso3`` plus normalised WKB, per row, sorted.

    **The outcome, not the ingredients.** `_load_ne_layer` refiles by `GU_A3`
    (`NE_REFILED_UNITS`), remaps `NE_MERGED_LEVEL0`, sorts by area, de-duplicates and unions
    the shared codes - hashing `ne_10m_admin_0_countries.zip` alone would miss every one of
    those. Normalising the geometry means a vertex or part order that shifts for no reason
    keys the same, exactly as in :func:`media.geometry_key`.

    Free in practice: the parent has already loaded this layer to build a record for every
    code before the freshness loop runs.

    **The layer before Antarctica's ice shelves are joined to it** (`countries_as_published`,
    ruled 2026-10-13 by Jens Nordmark (@nordmarj)): every map carries this component, and the shelves are
    drawn on the 132 cards whose canvases reach Antarctica (measured 2026-10-13) - so they are keyed there, by
    :func:`ice_shelf_component`, and nowhere else.
    """
    try:
        published = getattr(store, "countries_as_published", None)
        frame = published() if published is not None else store.countries()
    except (FileNotFoundError, LookupError, RuntimeError, OSError):
        return ABSENT
    try:
        memo = _COUNTRIES_DIGESTS.get(store)
    except TypeError:                       # a store that cannot be a weak key; memo skipped
        memo = None
    if memo is not None and memo[0] is frame:
        return memo[1]

    import shapely

    rows: list[tuple[str, bytes]] = []
    for iso3, geometry in zip(frame["iso3"], frame.geometry):
        if geometry is None or geometry.is_empty:
            rows.append((str(iso3), b""))
            continue
        rows.append((str(iso3), shapely.to_wkb(shapely.normalize(geometry), output_dimension=2)))
    rows.sort()
    digest = hashlib.sha256()
    for iso3, wkb in rows:
        digest.update(iso3.encode("utf-8"))
        digest.update(b"\0")
        digest.update(wkb)
        digest.update(b"\0")
    out = digest.hexdigest()[:16]
    try:
        _COUNTRIES_DIGESTS[store] = (frame, out)
    except TypeError:
        pass
    return out


# One alpha-2 table per store. `alpha3_to_alpha2` rebuilds it from the layer and consults
# pycountry each time, which is 30 ms - fine once, and most of the stamp's cost if it is paid
# once per country.
_ALPHA2: "weakref.WeakKeyDictionary[object, dict[str, str]]" = weakref.WeakKeyDictionary()


def _alpha2(store, iso3: str) -> str:
    """The alpha-2 the readers are given, resolved the way they resolve it.

    `admin1_gb` hands `normalise_iso3166_2` whatever the country table says, or "" when the
    table cannot be built, and takes the codes as written in that case - so the stamp has to
    ask the same question rather than a better one.
    """
    try:
        table = _ALPHA2.get(store)
    except TypeError:                       # a store that cannot be a weak key; memo skipped
        table = None
    if table is None:
        try:
            table = store.alpha3_to_alpha2()
        except (FileNotFoundError, LookupError, RuntimeError, OSError):
            table = {}
        try:
            _ALPHA2[store] = table
        except TypeError:
            pass
    return table.get(iso3, "")


def _renamed_for(alpha2: str) -> dict[str, str]:
    """The slice of `iso3166_2.RENAMED` that can touch one country.

    Sliced because the table is already keyed on the country: Estonia's eleven renames must
    not re-render Latvia. `admin1_ne` and `admin1_gb` both run every code through
    `iso3166_2.current`; `admin1_ovt` and `admin1_cod` never do, which is why their
    components leave it out.
    """
    if not alpha2:
        return {}
    prefix = f"{alpha2}-"
    return {code: new for code, new in sorted(iso3166_2.RENAMED.items())
            if code.startswith(prefix)}


def world_component(store, cfg, outlines: bool = True) -> str:
    """What every map draws, whichever region it highlights. Without ``outlines``, all of it but the countries' outlines,
    whose codes alone it then holds, in order: what a map's narrow key carries (`prepared.narrow_key`), the outlines it
    draws being compared as it read them (`src/worldreads.py`)."""
    payload: dict[str, object] = {
        "algorithm": boundaries.BOUNDARY_ALGORITHM_VERSION,
        "countries": countries_digest(store) if outlines else {"codes": [str(k) for k in store.countries().index]},
        # Read as published; *which* lakes are drawn is a render constant and is already in
        # `RunConfig.fingerprint()`. The parent never reads this layer - only the workers do -
        # so hashing the zip is strictly cheaper than materialising it.
        "lakes": layer_digest(store.data_dir, "ne_10m_lakes"),
        "libraries": library_versions(),
    }
    eez_path = getattr(cfg, "eez_path", None)
    if eez_path is not None:
        # Read as published behind a column filter and a geometric assignment for the rows
        # the dataset leaves unkeyed; every constant of both is here.
        payload["eez"] = {
            "file": file_digest(eez_path) if Path(eez_path).is_file() else _tree_stamp(eez_path),
            "policy": boundaries.EEZ_POLICY_TYPE,
            "territory": boundaries.EEZ_TERRITORY_COLUMN,
            # How a zone with no territory code finds its card: a change here moves
            # which card draws Chagos's or Clipperton's water, so it is part of the key.
            "unkeyed": [boundaries.EEZ_UNKEYED_REACH_KM, boundaries.EEZ_UNKEYED_MIN_SHARE],
            # The cards such a zone is looked for beside are the countries above, and those joined from map units.
            "multi_units": {code: list(row["units"]) for code, row in sorted(boundaries.ISO_MULTI_UNIT.items())},
            "map_units": layer_digest(store.data_dir, "ne_10m_admin_0_map_units"),
        }
    return _digest(payload)


def _tree_stamp(path: Path) -> str:
    """An already-extracted EEZ directory, as its files' names and stats."""
    path = Path(path)
    try:
        entries = sorted(
            (p.relative_to(path).as_posix(), p.stat().st_size, p.stat().st_mtime_ns)
            for p in path.rglob("*") if p.is_file()
        )
    except OSError:
        return ABSENT
    return _digest(entries)


def island_land_digest(store, iso3: str, level: int) -> list:
    """The rows of Overture's `base` land the islands of ``iso3``'s units of ``level`` are read from
    (`boundaries.GADM_ISLANDS_LAND`), ``[id, sha256]`` per point's box: what the key holds in place of the release. A
    mirror that cannot be read is held as the error; the card's worker raises the same one."""
    boxes = boundaries.island_land_boxes(boundaries.gadm_island_entries(iso3, level))
    try:
        return [store.overture_base_digest("coast", bbox) for bbox in boxes]
    except (FileNotFoundError, LookupError, OSError) as exc:
        return ["unreadable", str(exc)]


def gadm_part_repairs(iso3: str, level: int, store=None) -> dict:
    """The rows of `boundaries.GADM_PARTS_DROPPED`, `boundaries.GADM_ISLANDS_FROM_OVERTURE` and
    `boundaries.GADM_BORDER_FROM_OVERTURE` that redraw ``iso3``'s GADM units of ``level``, sliced to that country and
    level: empty where none does, so every other country and tier keeps its key. With ``store``, the country's Overture
    counties the islands and the border ground are read from join it as they are read (`ovt_counties_digest`), or the
    rows of `base` land (`island_land_digest`), never the release (ruled 2026-10-22 by Jens Nordmark (@nordmarj))."""
    from wif_map.readers import gadm_gid_level

    out: dict[str, object] = {}
    dropped = {gid: [[list(p) for p in points], [list(p) for p in kept]]
               for gid, (points, kept) in sorted(boundaries.GADM_PARTS_DROPPED.items())
               if gid.split(".")[0] == iso3 and gadm_gid_level(gid) == level}
    if dropped:
        out["parts_dropped"] = {"units": dropped, "algorithm": boundaries.GADM_PARTS_DROPPED_ALGORITHM_VERSION}
    islands = {gid: [source, [list(p) for p in points]]
               for gid, (source, points) in sorted(boundaries.gadm_island_entries(iso3, level).items())}
    if islands:
        out["islands_from_overture"] = {"units": islands, "algorithm": boundaries.GADM_ISLANDS_ALGORITHM_VERSION,
                                        **({"counties": ovt_counties_digest(store, iso3)}
                                           if store is not None and any(source != boundaries.GADM_ISLANDS_LAND
                                                                        for source, _points in islands.values()) else {}),
                                        **({"land": island_land_digest(store, iso3, level)}
                                           if store is not None and any(source == boundaries.GADM_ISLANDS_LAND
                                                                        for source, _points in islands.values()) else {})}
    border = {gid: [source, [list(p) for p in points]]
              for gid, (source, points) in sorted(boundaries.gadm_border_entries(iso3, level).items())}
    if border:
        out["border_from_overture"] = {"units": border, "algorithm": boundaries.GADM_BORDER_ALGORITHM_VERSION,
                                       **({"counties": ovt_counties_digest(store, iso3)} if store is not None else {})}
    return out


def gadm_repairs(iso3: str, overture_dir: Path | None = None, data_dir: Path | None = None, store=None) -> dict:
    """The repairs that redraw ``iso3``'s GADM ground, sliced to that country: empty where none applies.

    One answer for two keys: a map's (:func:`country_component`) and the agreement report's GADM edition
    (`agreement.edition`, so `crosswalk --combine` names a comparison made before a repair stale). A country
    with no entry keeps both exactly as they were before the tables existed.
    """
    out: dict[str, object] = {}
    # Ground moved between units (`GADM_MISFILED_GROUND`): every subdivision card of the country
    # draws the moved parts among its siblings, painted in another row's turn - measured on the
    # Bahamas' 32 cards on 2026-10-18, each differed by about 40 antialiased pixels - so the whole
    # country moves, sliced: a country with no entry keeps its key exactly as before the table.
    # `GB_SWAPPED_GEOMETRY` needs no such slice: `swap_gb_geometry` leaves every polygon where it
    # was in the frame, so the siblings are painted byte for byte as before and only the two
    # cards' own geometry keys move.
    if iso3 in boundaries.GADM_MISFILED_GROUND:
        out["misfiled"] = [list(move) for move in boundaries.GADM_MISFILED_GROUND[iso3]]
        if any(move[2] == "near" for move in boundaries.GADM_MISFILED_GROUND[iso3]):
            out["misfiled_near_m"] = boundaries.GADM_MISFILED_NEAR_M
    # Many parts moved by a box, and ground dropped from a unit (2026-11-18): sliced the same way, so only the
    # countries an entry names move.
    if iso3 in boundaries.GADM_MISFILED_PARTS:
        out["misfiled_parts"] = {
            "moves": [[giver, receiver, list(bbox), [list(p) for p in moved], [list(p) for p in kept]]
                      for giver, receiver, bbox, moved, kept in boundaries.GADM_MISFILED_PARTS[iso3]],
            "near_m": boundaries.GADM_MISFILED_NEAR_M,
            "algorithm": boundaries.GADM_MISFILED_ALGORITHM_VERSION,
        }
    dropped = {gid: [list(point), reach, [list(p) for p in points]]
               for gid, (point, reach, points) in sorted(boundaries.GADM_GROUND_DROPPED.items())
               if gid.split(".")[0] == iso3}
    if dropped:
        out["dropped"] = {"units": dropped, "near_m": boundaries.GADM_MISFILED_NEAR_M,
                          "algorithm": boundaries.GADM_MISFILED_ALGORITHM_VERSION}
    # A unit carved out of GADM's ground (`GADM_CARVED`): every subdivision card of the country draws the
    # new line among its siblings, so the whole country moves - sliced, a country with no entry keeping
    # its key exactly as before the table.
    carved = {code: [entry[1], entry[2], list(entry[3])] for code, entry in sorted(boundaries.GADM_CARVED.items())
              if entry[0] == iso3}
    if carved:
        out["carved"] = {"units": carved, "algorithm": boundaries.GADM_CARVED_ALGORITHM_VERSION}
    # A unit divided along an Overture division's line (`GADM_DIVIDED`) and one GADM lacks (`GADM_ADDED`): sliced the
    # same way, the division's stored polygons joining the key, never the release - and for a unit added, Overture's
    # base land in its box, which its ground is cut to.
    divided = {code: list(entry[1:]) for code, entry in sorted(boundaries.GADM_DIVIDED.items()) if entry[0] == iso3}
    lacked = {code: list(entry[1:]) for code, entry in sorted(boundaries.GADM_ADDED.items()) if entry[0] == iso3}
    if divided or lacked:
        from . import overture

        mirror = Path(overture_dir) if overture_dir is not None else overture.DEST
        if divided:
            out["divided"] = {"units": divided, "algorithm": boundaries.GADM_DIVIDED_ALGORITHM_VERSION,
                              "divisions": {code: boundaries.division_digest(entry[-1], mirror)
                                            for code, entry in divided.items()}}
        if lacked:
            out["added_units"] = {"units": lacked, "algorithm": boundaries.GADM_ADDED_ALGORITHM_VERSION,
                                  "divisions": {code: boundaries.division_digest(entry[-1], mirror)
                                                for code, entry in lacked.items()},
                                  "coast": {code: boundaries.division_coast_digest(entry[-1], mirror)
                                            for code, entry in lacked.items()}}
    # Ground moved between two units (`GADM_GROUND_MOVED`), clipped by an Overture region of the pinned
    # release: sliced the same way, the clip's polygons joining the key (`boundaries.ground_clip_digest`), never
    # the release (ruled 2026-10-22 by Jens Nordmark (@nordmarj)). ``overture_dir`` is the mirror the caller
    # draws from.
    moved = {receiver: [giver, list(clip)] for receiver, (giver, clip) in sorted(boundaries.GADM_GROUND_MOVED.items())
             if receiver.split(".")[0] == iso3}
    if moved:
        from . import overture

        mirror = Path(overture_dir) if overture_dir is not None else overture.DEST
        out["ground_moved"] = {
            "moves": moved,
            "clips": {receiver: boundaries.ground_clip_digest(clip[1], mirror)
                      for receiver, (_giver, clip) in sorted(boundaries.GADM_GROUND_MOVED.items())
                      if receiver.split(".")[0] == iso3},
            "strip": [boundaries.OVERTURE_UNIT_STRIP_DEG, boundaries.OVERTURE_UNIT_STRIP_REACH_DEG],
            "algorithm": boundaries.GADM_GROUND_MOVED_ALGORITHM_VERSION,
        }
        # The guards only refuse (they never change ground), but a country that has them keys them, so a
        # changed guard is seen; Egypt, which has none, keeps its key.
        guards = {receiver: [list(p) for p in boundaries.GADM_GROUND_MOVED_GUARDS[receiver]]
                  for receiver in moved if receiver in boundaries.GADM_GROUND_MOVED_GUARDS}
        if guards:
            out["ground_moved"]["guards"] = guards
    # Ground GADM leaves in no unit, added to the unit administering it (`GADM_GROUND_ADDED`, ruled 2026-11-12 by Jens
    # Nordmark (@nordmarj)): every subdivision card of the country draws it among the siblings, so the whole country
    # moves, sliced. The source layer as published joins it; the country outline it is cut to is the world component's.
    added = {receiver: [list(source), [list(p) for p in points]]
             for receiver, (source, points) in sorted(boundaries.GADM_GROUND_ADDED.items())
             if receiver.split(".")[0] == iso3}
    if added:
        # The boundary datasets' folder: the caller's, else the one beside the Overture mirror (data/boundaries).
        root = Path(data_dir) if data_dir is not None else \
            (Path(overture_dir).parent if overture_dir is not None else datasets.root()) / "boundaries"
        out["ground_added"] = {
            "additions": added,
            "features": layer_digest(root, boundaries.NE_DISPUTED_AREAS),
            "reach_deg": boundaries.GADM_GROUND_ADDED_REACH_DEG,
            "algorithm": boundaries.GADM_GROUND_ADDED_ALGORITHM_VERSION,
        }
    # Parts on another country's ground dropped, and islands added from Overture, on the first level's units.
    out.update(gadm_part_repairs(iso3, 1, store))
    return out


def country_component(store, cfg, iso3: str, source: str | None = None) -> str:
    """What only that country's own subdivision maps draw.

    A global table enters only through the source that reads it, so an Overture table cannot
    invalidate a GADM country. ``source`` overrides the country's own for a defunct unit drawn from
    another dataset (`defunct_drawn_by`), whose map draws that dataset's first level.
    """
    source = source or store.subdivision_source(iso3)
    payload: dict[str, object] = {
        "algorithm": boundaries.BOUNDARY_ALGORITHM_VERSION,
        "source": source,
        # Both decide whether a subdivision exists at all, and neither is in the render
        # constants. The *resolved* values, not the file they are read from.
        "no_subdivisions": iso3 in store.no_subdivisions,
        "gadm_adm1_stale": iso3 in store.gadm_adm1_stale,
    }
    # The first-level cards keyed on an ISO code and read from GADM's frame (`gadm_iso.tsv`), whatever the country's
    # source: a card listed there draws GADM's siblings, one that is not its source's. A country with no row keeps its key.
    rekeyed = sorted((gid, code) for code, gid in gadmiso.tables()[0].items() if gid.split(".")[0] == iso3)
    if rekeyed:
        payload["gadm_iso"] = [list(row) for row in rekeyed]
        if source != "gadm":
            payload["gadm_iso_file"] = file_stamp(
                Path(store.data_dir) / f"gadm41_{boundaries.gadm_file_code(iso3)}.gpkg")
    alpha2 = _alpha2(store, iso3)
    if source == "gadm":
        # The file that holds the country's first level: its own, its alias's, or the holder's (`GADM_FILED_IN`).
        alias = boundaries.gadm_file_code(iso3)
        payload["gadm"] = {
            "alias": alias,
            # One stat, on the one file this country uses. Covers level 2 as well: a level-2
            # card is refused unless its country is on GADM at level 1 too.
            "file": file_stamp(Path(store.data_dir) / f"gadm41_{alias}.gpkg"),
            "non_admin_types": sorted(boundaries.GADM_NON_ADMIN_TYPES),
        }
        # A type the file writes wrong that reads as one of those once repaired (`GADM_TRUNCATIONS`, `GADM_TYPE_SPELLING`)
        # takes its units out of the frame too; every other repair of a type is text no map draws.
        repaired = sorted(raw for raw in {*boundaries.GADM_TRUNCATIONS, *boundaries.GADM_TYPE_SPELLING}
                          if boundaries.gadm_type(raw) in boundaries.GADM_NON_ADMIN_TYPES)
        if repaired:
            payload["gadm"]["non_admin_repaired"] = repaired
        # A country GADM files inside another's (`GADM_FILED_IN`): the unit whose children are its first level, and
        # how they are read. Sliced: a country with no row keeps its key exactly as before the table.
        if iso3 in boundaries.GADM_FILED_IN:
            payload["gadm"]["filed_in"] = {"unit": boundaries.GADM_FILED_IN[iso3],
                                           "algorithm": boundaries.GADM_FILED_IN_ALGORITHM_VERSION}
        payload["gadm"].update(gadm_repairs(iso3, getattr(store, "overture_dir", None), Path(store.data_dir), store))
        # Cards that are several of GADM's units taken as one (`GADM_JOINED`): sliced the same way. Not a repair of
        # GADM's units, which the agreement report reads as they are.
        joined = {code: [entry[1], entry[2], list(entry[3])]
                  for code, entry in sorted(boundaries.GADM_JOINED.items()) if entry[0] == iso3}
        if joined:
            payload["gadm"]["joined"] = {"units": joined, "algorithm": boundaries.GADM_JOINED_ALGORITHM_VERSION}
    elif source == "ne":
        payload["ne"] = {
            "file": layer_digest(store.data_dir, "ne_10m_admin_1_states_provinces"),
            "renamed": _renamed_for(alpha2),
        }
    elif source == "gb":
        payload["gb"] = {
            "file": file_stamp(Path(store.data_dir) / boundaries.GEOBOUNDARIES_DIR
                               / boundaries.GEOBOUNDARIES_FILE.format(iso3=iso3)),
            "renamed": _renamed_for(alpha2),
            "alpha2": alpha2,
        }
        # Ground moved between units (`GB_MISFILED_GROUND`): every subdivision card draws it among the siblings,
        # so the whole country moves, sliced as GADM's - a country with no entry keeps its key as before the table.
        if iso3 in boundaries.GB_MISFILED_GROUND:
            payload["gb"]["misfiled"] = [list(move) for move in boundaries.GB_MISFILED_GROUND[iso3]]
        # Codes the file writes wrong (`GB_CODE_REPAIRS`), as the second level's below.
        if boundaries.GB_CODE_REPAIRS.get((iso3, 1)):
            payload["gb"]["repairs"] = dict(sorted(boundaries.GB_CODE_REPAIRS[(iso3, 1)].items()))
        # Units coded by hand on their `shapeID` (`GB_ASSIGNED_CODES`), and their type (`GB_CATEGORY`): sliced the
        # same way.
        if iso3 in boundaries.GB_ASSIGNED_CODES:
            payload["gb"]["assigned"] = dict(sorted(boundaries.GB_ASSIGNED_CODES[iso3].items()))
        if iso3 in boundaries.GB_CATEGORY:
            payload["gb"]["category"] = boundaries.GB_CATEGORY[iso3]
        # Islands added from Overture (`GB_ISLANDS_FROM_OVERTURE`): sliced the same way, each unit's Overture rows as
        # their WKB's sha256 (`ground_clip_digest`), never the release (ruled 2026-10-22 by Jens Nordmark
        # (@nordmarj)).
        islands = boundaries.GB_ISLANDS_FROM_OVERTURE.get(iso3)
        if islands:
            from . import overture

            overture_dir = getattr(store, "overture_dir", None)
            mirror = Path(overture_dir) if overture_dir is not None else overture.DEST
            payload["gb"]["islands"] = {
                "points": {code: [list(p) for p in pts] for code, pts in sorted(islands.items())},
                "rows": {code: boundaries.ground_clip_digest(code, mirror) for code in sorted(islands)},
                "max_shared": boundaries.GB_ISLANDS_MAX_SHARED,
                "algorithm": boundaries.GB_ISLANDS_ALGORITHM_VERSION,
            }
    elif source == "level2":
        # A second level's frame (`second_level_units.tsv`, `BoundaryStore.second_level_frame`): its dataset's file -
        # for a tier Overture draws, the country's counties as read, never the release (ruled 2026-10-22 by Jens
        # Nordmark (@nordmarj)) - and the country's rows, each unit and the point guarding it, and how the frame is
        # read; and what its
        # maps draw the first-level borders by (`second_level_gaps.tsv`, `secondlevel.gap_stamp`): the country's gaps
        # that are first-level cards, sliced, and the lines' numbers. Only a second-level card reads either table.
        from . import secondlevel

        alias = boundaries.GADM_CODE_ALIASES.get(iso3, iso3)
        tier_datasets = {u.dataset for u in secondlevel.of_country(iso3)}
        # A tier COD-AB draws: the country's units as read (`BoundaryStore.admin2_cod`), never the edition's name;
        # an edition that cannot be read stops the run here, as the frame would.
        drawn = ({"content": OVERTURE_CONTENT_VERSION, "counties": ovt_counties_digest(store, iso3)}
                 if tier_datasets == {"ovt"} else
                 {"cod_units": cod_units_digest(store, iso3)} if tier_datasets == {"cod"} else
                 {"file": file_stamp(Path(store.data_dir) / f"gadm41_{alias}.gpkg")})
        payload["level2"] = {
            "algorithm": secondlevel.ALGORITHM_VERSION,
            **drawn,
            "rows": secondlevel.stamp(iso3),
            **secondlevel.stamp_joined(iso3),
            "borders": secondlevel.gap_stamp(iso3),
        }
        # Counties clipped to their region's ground (`OVERTURE_CLIPPED_TO_REGION`): the counties' digest above already
        # holds the clipped ground; the rows themselves, sliced by country, so a country with none keeps its key.
        clipped = [[county, region, list(point)]
                   for county, (country, region, point) in sorted(boundaries.OVERTURE_CLIPPED_TO_REGION.items())
                   if country == iso3]
        if clipped and tier_datasets == {"ovt"}:
            payload["level2"]["clipped_to_region"] = clipped
        # Ground of no county given to one (`OVERTURE_GAPS_FILLED`): in the digest above too, and sliced the same way.
        filled = {county: list(point) for county, (country, point) in sorted(boundaries.OVERTURE_GAPS_FILLED.items())
                  if country == iso3}
        if filled and tier_datasets == {"ovt"}:
            payload["level2"]["gaps_filled"] = {"points": filled,
                                                "algorithm": boundaries.OVERTURE_GAPS_FILLED_ALGORITHM_VERSION}
        # The repairs of the tier's own GADM units (`gadm_part_repairs`, and on GADM's first level every repair of it,
        # `gadm_repairs`), where a row names one: none, no key moved.
        repairs = {}
        if "file" in drawn and secondlevel.of_country(iso3):
            level = int(secondlevel.of_country(iso3)[0].level)
            repairs = (gadm_repairs(iso3, getattr(store, "overture_dir", None), Path(store.data_dir), store)
                       if level == 1 else gadm_part_repairs(iso3, level, store))
        if repairs:
            payload["level2"]["gadm_repairs"] = repairs
    elif source == "gb2":
        # geoBoundaries' ADM2 taken as the first level, its file and the codes repaired in it (`GB_CODE_REPAIRS`).
        payload["gb2"] = {
            "file": file_stamp(Path(store.data_dir) / boundaries.GEOBOUNDARIES_DIR
                               / boundaries.GEOBOUNDARIES_LEVEL_FILE.format(iso3=iso3, level=2)),
            "renamed": _renamed_for(alpha2),
            "alpha2": alpha2,
            "repairs": dict(sorted(boundaries.GB_CODE_REPAIRS.get((iso3, 2), {}).items())),
        }
    elif source == "ovt2":
        # Overture's counties taken as the first level (`admin1_ovt2`): the frame as read, each county's code and
        # geometry, never the release (ruled 2026-10-22 by Jens Nordmark (@nordmarj)), and the country's code rows.
        payload["ovt2"] = {
            "content": OVERTURE_CONTENT_VERSION,
            "counties": _ovt_frame_digest(store, "admin1_ovt2", iso3, "code"),
            "assigned_codes": dict(sorted(boundaries.OVERTURE_COUNTY_CODES.get(iso3, {}).items())),
        }
    elif source == "union":
        # Other-area cards drawn as unions of listed cards (`TIER_UNIONS`): the country's rows, and the component of
        # the source its member cards are drawn from, whose ground they join.
        payload["union"] = {
            "frame": boundaries.UNION_FRAME_VERSION,
            "cards": {code: [name, category, list(members)]
                      for code, (name, category, members) in sorted(boundaries.TIER_UNIONS.items())
                      if store._country_of(code) == iso3},
            "members_drawn_by": country_component(store, cfg, iso3),
        }
    elif source == "ovt-division":
        # Other-area cards drawn as Overture divisions (`TIER_DIVISIONS`): the country's rows and each division's stored
        # polygons, never the release; the rest of the country is its outline, which the world's component holds.
        from . import overture

        mirror = getattr(store, "overture_dir", None) or overture.DEST
        cards = {code: list(entry) for code, entry in sorted(boundaries.TIER_DIVISIONS.items())
                 if store._country_of(code) == iso3}
        payload["ovt-division"] = {
            "frame": boundaries.UNION_FRAME_VERSION,
            "cards": cards,
            "divisions": {code: boundaries.division_digest(entry[2], mirror) for code, entry in cards.items()},
        }
    elif source == "ne-disputed":
        # Other-area cards that are claims (`TIER_CLAIMS`): the country's rows and each disputed area's polygon.
        cards = {code: list(entry) for code, entry in sorted(boundaries.TIER_CLAIMS.items())
                 if store._country_of(code) == iso3}
        payload["ne-disputed"] = {
            "frame": boundaries.UNION_FRAME_VERSION,
            "cards": cards,
            "areas": {code: claim_area_digest(store, code) for code in cards},
        }
    elif source in boundaries.JOINED_SOURCES:
        # Other-area cards that are a dataset's units taken as one (`TIER_JOINED`): the country's rows, and every row of
        # their frame by its ground, the rest of the country's too, never the release or the file.
        dataset = boundaries.JOINED_SOURCES[source]
        payload["source"] = store.source_in_key(iso3, source)
        payload[payload["source"]] = {
            "frame": boundaries.UNION_FRAME_VERSION,
            "rest": boundaries.JOINED_REST_VERSION,
            **({"content": OVERTURE_CONTENT_VERSION} if dataset == "ovt" else {}),
            "cards": {code: [*entry[:2], list(entry[2]), *entry[3:]]
                      for code, entry in sorted(boundaries.TIER_JOINED.items()) if store._country_of(code) == iso3},
            "ground": _ovt_frame_digest(store, "joined_frame", iso3, "GID_1"),
        }
    elif source == "ovt":
        payload["ovt"] = {
            # The country's regions as read and assembled (`admin1_ovt`), every one: each subdivision card draws
            # all its siblings, so a region redrawn moves the whole country, and a release that redraws none of
            # them moves none (ruled 2026-10-22 by Jens Nordmark (@nordmarj): the release string would move every
            # card of the country on any release).
            "content": OVERTURE_CONTENT_VERSION,
            "regions": ovt_regions_digest(store, iso3),
            # Whole, not sliced: these are keyed on Wikidata items and division ids, so they
            # cannot be cut by country. Containing them to `ovt` countries is the containment
            # that is available.
            "not_units": dict(sorted(boundaries.OVERTURE_NOT_UNITS.items())),
            "assigned_codes": dict(sorted(boundaries.OVERTURE_ASSIGNED_CODES.items())),
            "gathered": {k: list(v) for k, v in sorted(boundaries.OVERTURE_GATHERED.items())},
            "carved_from": dict(sorted(boundaries.OVERTURE_CARVED_FROM.items())),
        }
        # A region that is no unit, named with its country (`OVERTURE_COUNTRY_NOT_UNITS`): sliced, so a country with
        # none keeps its key exactly as before the table.
        here = boundaries.OVERTURE_COUNTRY_NOT_UNITS.get(iso3)
        if here:
            payload["ovt"]["not_units_here"] = sorted(here)
        # This one *is* keyed on our codes, so it is sliced: only the country whose unit takes the
        # pieces (and so whose units give them) moves, and a country with none keeps its key as it
        # was before the table existed. A piece clipped by COD-AB brings that edition's pin with it.
        # The alpha-2 is resolved as `admin1_ovt` resolves it: the country table, else the register.
        ovt_alpha2 = alpha2
        if not ovt_alpha2:
            import pycountry

            found = pycountry.countries.get(alpha_3=iso3)
            ovt_alpha2 = found.alpha_2 if found else ""
        pieces = {code: [[i, list(clip) if clip else None] for i, clip in entries]
                  for code, entries in sorted(boundaries.OVERTURE_PIECES_MOVED.items())
                  if ovt_alpha2 and code.split("-")[0] == ovt_alpha2}
        # A country `subdivision_overture_land.tsv` lists: its units are their region's whole area cut to
        # Overture's base land (same release), so the cut's version and the row join the key - sliced, a
        # country not listed keeping its key exactly as before the table.
        listed = getattr(store, "subdivision_overture_land", None) or {}
        if iso3 in listed:
            payload["ovt"]["land_cut"] = {
                "algorithm": boundaries.SUBDIVISION_OVERTURE_LAND_ALGORITHM_VERSION,
                "coast": [boundaries.OVERTURE_COAST_SUBTYPE, sorted(boundaries.OVERTURE_COAST_CLASSES)],
                "row": {k: v for k, v in sorted(listed[iso3].items()) if not k.startswith("_")},
            }
        # Ground the country holds that its regions leave out (`OVERTURE_HELD_GROUND`, Artsvashen): every
        # subdivision card draws it among the siblings, so the whole country moves - sliced, a country with no
        # entry keeping its key exactly as before the table.
        held = {code: [[key, *boundaries.OVERTURE_DISPUTED_PARTS[key][:1],
                        [list(p) for p in boundaries.OVERTURE_DISPUTED_PARTS[key][1]]] for key in keys]
                for code, keys in sorted(boundaries.OVERTURE_HELD_GROUND.items())
                if ovt_alpha2 and code.split("-")[0] == ovt_alpha2}
        if held:
            payload["ovt"]["held_ground"] = held
        # Ground the country's release left in no region (`OVERTURE_UNASSIGNED_GROUND`, Tiris Zemmour's corner), given
        # back to the region: sliced the same way, so only the receiving country's subdivision cards move.
        unassigned = {code: [list(point), list(bounds)]
                      for code, (point, bounds) in sorted(boundaries.OVERTURE_UNASSIGNED_GROUND.items())
                      if ovt_alpha2 and code.split("-")[0] == ovt_alpha2}
        if unassigned:
            payload["ovt"]["unassigned_ground"] = unassigned
        # Ground moved from one county to another and so between their regions (`OVERTURE_GROUND_MOVED`, Tanggula):
        # sliced by country, so a country with no row keeps its key exactly as before the table.
        ground_moved = [[giver, receiver, list(clip), list(point)]
                        for giver, entries in sorted(boundaries.OVERTURE_GROUND_MOVED.items())
                        for country, receiver, clip, point in entries if country == iso3]
        if ground_moved:
            payload["ovt"]["ground_moved"] = ground_moved
        # Islands given to a county, and so to its region, from GADM (`OVERTURE_ISLANDS_FROM_GADM`), and a county that is
        # a first-level card (`OVERTURE_COUNTY_UNITS`): sliced by country the same way.
        islands = [[county, list(source), [list(p) for p in points]]
                   for county, entries in sorted(boundaries.OVERTURE_ISLANDS_FROM_GADM.items())
                   for country, source, points in entries if country == iso3]
        if islands:
            payload["ovt"]["islands_from_gadm"] = {"islands": islands,
                                                   "algorithm": boundaries.OVERTURE_ISLANDS_ALGORITHM_VERSION}
        # Parts dropped from a county and its region (`OVERTURE_PARTS_DROPPED`), sliced by country the same way.
        dropped = {county: [[list(p) for p in points], water]
                   for county, (country, points, _kept, water) in sorted(boundaries.OVERTURE_PARTS_DROPPED.items())
                   if country == iso3}
        if dropped:
            payload["ovt"]["parts_dropped"] = {"parts": dropped,
                                               "algorithm": boundaries.OVERTURE_PARTS_DROPPED_ALGORITHM_VERSION}
        county_units = {code: list(entry[1:]) for code, entry in sorted(boundaries.OVERTURE_COUNTY_UNITS.items())
                        if entry[0] == iso3}
        if county_units:
            payload["ovt"]["county_units"] = {"units": county_units,
                                              "algorithm": boundaries.OVERTURE_COUNTY_UNITS_ALGORITHM_VERSION}
        # Ground nobody holds, cut out of its region (`OVERTURE_UNHELD_GROUND`, Perejil out of ES-CE): sliced the same way,
        # so only the country's subdivision cards move.
        unheld = {code: [list(point), reach_m, max_km2]
                  for code, (point, reach_m, max_km2) in sorted(boundaries.OVERTURE_UNHELD_GROUND.items())
                  if ovt_alpha2 and code.split("-")[0] == ovt_alpha2}
        if unheld:
            payload["ovt"]["unheld_ground"] = unheld
        # A unit Overture does not draw, cut out of its givers by COD-AB's polygons (`OVERTURE_UNITS_CUT`):
        # keyed on our codes, so sliced as the pieces are; a country with none keeps its key.
        cut = {code: [entry[0], entry[1], entry[2], list(entry[3]), [entry[4][0], entry[4][1], list(entry[4][2])]]
               for code, entry in sorted(boundaries.OVERTURE_UNITS_CUT.items())
               if ovt_alpha2 and code.split("-")[0] == ovt_alpha2}
        if cut:
            from . import codab

            payload["ovt"]["units_cut"] = {
                "units": cut, "cod_edition": codab.EDITION,
                "strip": [boundaries.OVERTURE_UNIT_STRIP_DEG, boundaries.OVERTURE_UNIT_STRIP_REACH_DEG],
                "algorithm": boundaries.OVERTURE_UNITS_CUT_ALGORITHM_VERSION,
            }
        if pieces:
            payload["ovt"]["pieces_moved"] = pieces
            if any(clip and clip[0] == "cod" for entries in pieces.values() for _, clip in entries):
                from . import codab

                payload["ovt"]["cod_edition"] = codab.EDITION
    elif source == "cod":
        from . import codab

        payload["cod"] = {
            "edition": codab.EDITION,
            # The size the pull already checks against HDX, taken from the file on disk.
            "size": _size(codab.path(Path(store.data_dir).parent / "codab")),
            "codes": dict(sorted(boundaries.CODAB_CODES.get(iso3, {}).items())),
        }
    elif source == "wb":
        from . import worldbank

        payload["wb"] = {
            # The version pins its files by size and SHA-256 (`worldbank.FILES`), so the admin 1 file's pin
            # stands in for its 92 MB.
            "version": worldbank.VERSION,
            "edition": worldbank.EDITION,
            "admin1": list(worldbank.FILES[worldbank.ADMIN1][1:]),
            "size": _size(worldbank.path(worldbank.ADMIN1, Path(store.data_dir) / "worldbank")),
            "codes": dict(sorted(boundaries.WORLDBANK_CODES.get(iso3, {}).items())),
            "read_as": worldbank._iso3(iso3),
        }
    return _digest(payload)


def panel_water_component(store, cfg, code: RegionCode) -> str:
    """What a listed card's detail panel draws in place of Natural Earth's lakes.

    Overture's `base` water **the panel can read** (`panel_overture_rows`), the kinds taken from it, and the two
    constants of how a panel draws it. **The rows, not the release** (ruled 2026-10-22 by Jens Nordmark
    (@nordmarj)): a key holding the pin would re-render the card on every release although its lake had not
    moved. A mirror that is absent or half-pulled is held as the error - the card is stale and
    the worker refuses to draw it (`check_overture_water`).

    **Not a `RENDER_ALGORITHM_VERSION` bump**, and not a RenderSpec field, because both reach
    every map (a bump re-renders the world). Only `DatasetStamp.key` of a listed
    card carries this.
    """
    from wif_map import render

    return _digest({
        "theme": "base",
        "type": "water",
        "kinds": {k: list(v) for k, v in sorted(boundaries.OVERTURE_WATER_KINDS.items())},
        "algorithm": render.PANEL_WATER_ALGORITHM_VERSION,
        "clip_pad_px": render.PANEL_WATER_CLIP_PAD_PX,
        "rows": panel_overture_rows(store, cfg, code, ("water",)),
    })


def panel_overture_rows(store, cfg, code: RegionCode, which: tuple[str, ...]) -> dict:
    """``{reader: [[id, sha256 of its WKB], ...]}``: every row each `base` reader in ``which`` keeps in the box a
    card's detail panel can read (`BoundaryStore.detail_read_box`, a superset of what the panel reads), with
    the box's pad. What a panel key holds in place of the release (ruled 2026-10-22 by Jens Nordmark
    (@nordmarj)). A mirror or card that cannot be read is held as the error, so the key still computes and the
    worker raises the same error."""
    from wif_map import render

    spec = getattr(cfg, "spec", None) or render.DEFAULT_SPEC
    out: dict[str, object] = {"pad": render.PANEL_READ_BOX_PAD}
    if getattr(store, "detail_read_box", None) is None:      # a store that reads no Overture
        out["absent"] = ABSENT
        return out
    try:
        box = store.detail_read_box(code, spec)
        for reader in which:
            out[reader] = store.overture_base_digest(reader, box)
    except (FileNotFoundError, LookupError, RuntimeError, ValueError, OSError) as exc:
        out["unreadable"] = f"{type(exc).__name__}: {exc}"
    return out


def ovt_regions_digest(store, iso3: str):
    """A country's Overture regions as the build reads and assembles them (`BoundaryStore.admin1_ovt`): each
    region's code and `media.geometry_key`, sorted. Free in a run that draws the country - the parent has read
    the frame to build its records - and the error, not a raise, where it cannot be read."""
    return _ovt_frame_digest(store, "admin1_ovt", iso3, "code")


def ovt_counties_digest(store, iso3: str):
    """A country's Overture counties as a second level's frame reads them (`BoundaryStore.admin2_ovt`): each division's
    id and `media.geometry_key`, sorted, as `ovt_regions_digest`."""
    return _ovt_frame_digest(store, "admin2_ovt", iso3, "division")


def cod_units_digest(store, iso3: str) -> str:
    """A country's COD-AB `admin2` units as a second level's frame reads them (`BoundaryStore.admin2_cod`): each
    P-code, its version and its `media.geometry_key`, sorted. Unlike `ovt_counties_digest` it raises where the pinned
    edition cannot be read: a tier drawn from COD-AB has no other source to fall back on."""
    from . import media

    frame = store.admin2_cod(iso3)
    return _digest(sorted((str(pcode), str(version), media.geometry_key(geometry))
                          for pcode, version, geometry in zip(frame["pcode"], frame["version"], frame.geometry)))


def _ovt_frame_digest(store, reader: str, iso3: str, unit: str):
    """The frame ``store.<reader>`` gives for a country, each row by its ``unit`` column and geometry."""
    from . import media

    read = getattr(store, reader, None)
    if read is None:
        return ABSENT
    try:
        frame = read(iso3)
    except (FileNotFoundError, LookupError, RuntimeError, ValueError, OSError) as exc:
        return ["unreadable", f"{type(exc).__name__}: {exc}"]
    return _digest(sorted((str(code), media.geometry_key(geometry))
                          for code, geometry in zip(frame[unit], frame.geometry)))


def territorial_sea_component(code: str) -> str:
    """What a card `boundaries.TERRITORIAL_SEA_NM` lists draws as its own waters: the breadth and how
    the band is built. The land it is built from is the card's geometry, already in its key; the
    EEZ file is in the world component. Only that card's key carries this."""
    return _digest({
        "nautical_miles": boundaries.TERRITORIAL_SEA_NM[code],
        "nautical_mile_m": boundaries.NAUTICAL_MILE_M,
        "algorithm": boundaries.TERRITORIAL_SEA_ALGORITHM_VERSION,
    })


def outline_islands_component(store, cfg, iso3: str) -> str:
    """The islands a country `outline_island_countries.tsv` lists gains from its own units (`src/outlineislands.py`):
    the rule, the units they are read from, and Overture's rows of the country where its row names them. Its
    country card and all its subdivision cards carry it, which are framed on its outline and tint its waters; no other
    country's do. The table's measures are information, not in the key."""
    from . import level0, outlineislands

    overture = store.outline_island_countries[iso3]["islands_from"] == outlineislands.UNITS_AND_OVERTURE
    return _digest({"algorithm": outlineislands.ALGORITHM_VERSION, "apart_km": outlineislands.APART_KM,
                    "units": country_component(store, cfg, iso3),
                    **({"ovt": level0.edition("ovt", Path(store.data_dir), _alpha2(store, iso3))} if overture else {})})


def zone_holes_component() -> str:
    """The holes of a country's zone within a territorial sea of its land, tinted as its internal waters (ruled
    2026-11-12 by Jens Nordmark (@nordmarj)), on a country `zone_hole_countries.tsv` lists. Only the listed countries'
    entries carry it - every card of the country, since the country entry's backfill reads its waters - so the rule
    moves those countries' cards and no other. The polygons are the EEZ file's and Natural Earth's, already in the
    world component."""
    return _digest({"algorithm": boundaries.ZONE_HOLE_ALGORITHM_VERSION, "reach_nm": boundaries.ZONE_HOLE_REACH_NM,
                    "nautical_mile_m": boundaries.NAUTICAL_MILE_M})


def held_seas_component(store, iso3: str) -> str:
    """The contested and joint seas a country card holds (`disputed_seas.tsv`), joined to its own waters.

    Only the holder countries' entries carry it - every card of the country, since the country entry's
    backfill reads its waters - so a row moves its holders' cards and nothing else. It holds the rows'
    MRGIDs, types and holders; the polygons are the EEZ file's, already in the world component."""
    return _digest({
        "algorithm": boundaries.DISPUTED_SEAS_ALGORITHM_VERSION,
        "rows": [[m, store.disputed_seas[m]["pol_type"], list(store.disputed_seas[m]["_held"])]
                 for m in store.held_sea_rows(iso3)],
    })


def added_lakes_component(store, code: str) -> str:
    """What a card `added_lakes.tsv` lists draws beside Natural Earth's lakes.

    **Only the listed cards carry it**, and each only its own rows - the lakes it names, as
    written - so an edited row re-renders the cards that row lists and no other. With them **the
    polygons those rows draw** (`added_lake_polygons`), the kinds a point may land in, and the
    algorithm version. The lake rule that draws them is the render's own, already in every map's
    fingerprint.

    **The polygons, not the release** (ruled 2026-10-21 by Jens Nordmark (@nordmarj)): a key holding
    `overture.RELEASE` would re-render all ~3,100 listed cards on a release bump although no lake had
    moved. It holds each drawn polygon's Overture id and the sha256 of its WKB as read
    (`ADDED_LAKES_READ_SIMPLIFY_DEG`), so a release moves only the cards whose lakes changed.

    **A row's points, never its prose nor its card list**: a key holding the whole row would move every listed
    card - about 3,100, through the supply entry, which holds this component - on an edit of `reason`, `#note`
    or an `evidence` count of the cards drawing it, with no lake drawn differently. The points decide the
    polygons, which the key holds; the card's own listing is what carries the component at all.
    """
    from wif_map import render

    rows = {lake: {"points": row["points"]}
            for lake, row in sorted(store.added_lakes.items()) if code in row["_cards"]}
    return _digest({
        "algorithm": boundaries.ADDED_LAKES_ALGORITHM_VERSION,
        "read_simplify_deg": boundaries.ADDED_LAKES_READ_SIMPLIFY_DEG,
        "to_pixel": [render.ADDED_WATER_SIMPLIFY_PX, render.ADDED_WATER_MIN_HOLE_PX],
        "theme": "base",
        "type": "water",
        "kinds": {k: list(v) for k, v in sorted(boundaries.OVERTURE_WATER_KINDS.items())},
        "rows": rows,
        "polygons": {lake: added_lake_polygons(store, lake) for lake in rows},
    })


def replaced_lakes(store, code: str) -> dict:
    """``{lake: [(Natural Earth lake index, share inside)]}``: the Natural Earth lakes each of this card's
    `added_lakes.tsv` rows replaces (`prepared.replaced_lakes`, ruled 2026-11-08 by Jens Nordmark (@nordmarj)),
    only the rows with one; empty for every unlisted card. Cached per row for the store; a row that cannot be read
    replaces nothing here (its `added_lakes` component holds the error and the worker refuses it)."""
    from . import prepared

    cache = store.__dict__.setdefault("_replaced_lakes", {})
    out = {}
    for lake, row in sorted((getattr(store, "added_lakes", None) or {}).items()):
        if code not in row["_cards"]:
            continue
        if lake not in cache:
            try:
                polys = list(store.added_lake(lake).geometry.values)
            except LookupError:
                polys = []
            cache[lake] = prepared.replaced_lakes(prepared.ne_lake_geoms(store), polys)
        if cache[lake]:
            out[lake] = cache[lake]
    return out


def lake_replaced_component(store, code: str) -> str:
    """What a card drawing an added lake leaves out of Natural Earth's lakes: each lake it replaces (index and the
    sha256 of its WKB as `prepared.build_lakes` holds it), the share rule and its version. **Only the cards that draw
    a replaced lake carry it** - every other card, a listed one whose lakes replace nothing included (Keurusselkä),
    keeps its key. In the map key, never the supply entry's: the supply digest is the country's, and a country's
    cards do not all list the lake (`prepared.MAP_PARTS`)."""
    from . import prepared

    full = prepared.ne_lake_geoms(store)
    return _digest({
        "version": prepared.LAKE_REPLACED_VERSION,
        "min_share": prepared.LAKE_REPLACED_MIN_SHARE,
        "fill_overlap_px": prepared.LAKE_FILL_OVERLAP_PX,
        "replaced": {lake: [[li, hashlib.sha256(full[li].wkb).hexdigest()] for li, _ in rows]
                     for lake, rows in replaced_lakes(store, code).items()},
    })


def added_lake_polygons(store, lake: str) -> list:
    """One `added_lakes.tsv` row's drawn polygons as the key holds them: ``[id, sha256 of its WKB]``
    each, in the row's point order, read as `BoundaryStore.added_lake` reads them (simplified to
    `ADDED_LAKES_READ_SIMPLIFY_DEG`), and cached for the store.

    **A row whose point lands in no polygon or in several** cannot be read; the key holds the error
    instead, so the card is stale and its worker refuses it with the same message, as before - the
    run is not stopped at the key for one row.
    """
    cache = store.__dict__.setdefault("_added_lake_polygons", {})
    if lake not in cache:
        try:
            frame = store.added_lake(lake)
        except LookupError as exc:
            cache[lake] = [["unreadable", str(exc)]]
        else:
            cache[lake] = [[str(row_id), hashlib.sha256(geom.wkb).hexdigest()]
                           for row_id, geom in zip(frame["id"], frame.geometry)]
    return cache[lake]


def subdivision_water_rows(store, iso3: str, second_level: bool) -> dict[str, dict]:
    """A country's rows of `subdivision_water.tsv` that the subdivision maps of a tier draw. A first-level map draws no
    second-level card, so a row for one is in no first-level key: the councils' rows leave Scotland's released map as it
    is. A second-level map's key holds every row, as it did before a second-level card was listed."""
    from . import secondlevel

    listed = getattr(store, "subdivision_water", None) or {}
    return {code: row for code, row in sorted(listed.items())
            if row.get("country") == iso3 and (second_level or not secondlevel.is_unit(code))}


def subdivision_water_component(store, iso3: str, second_level: bool = False) -> str:
    """What a country's subdivision maps cut out of the cards `subdivision_water.tsv` lists.

    **Only the listed countries' subdivision cards carry it** - the listed card and its siblings,
    which draw the listed polygon in their siblings layer - so a row edited re-renders one
    country's subdivision cards and nothing else. It holds the country's own rows (never another
    country's), the minimum piece size and the cut's algorithm version. The water itself is the
    EEZ dataset and Natural Earth's countries, both already in the world component.
    """
    # An empty `floor`, `within` or `from` is the default, and is left out so that adding the column moved no key.
    rows = {code: {k: v for k, v in row.items()
                   if not k.startswith("_") and not (k in ("floor", "within", "from") and not v)}
            for code, row in subdivision_water_rows(store, iso3, second_level).items()}
    return _digest({
        "algorithm": boundaries.SUBDIVISION_WATER_ALGORITHM_VERSION,
        "min_km2": boundaries.SUBDIVISION_WATER_MIN_KM2,
        "rows": rows,
    })


def subdivision_trim_component(store, iso3: str) -> str:
    """What a country's subdivision maps are clipped to, where `subdivision_trim.tsv` lists it.

    **Only the listed countries' subdivision cards carry it** - every one of them, since each card
    draws all its siblings clipped as well as itself - so listing a country re-renders its
    subdivision cards and nothing else. It holds the country's own row (never another country's)
    and the clip's algorithm version. The outline itself is the country card's, already in the
    world component (Natural Earth) or the level-0 component (a listed outline).
    """
    row = {k: v for k, v in sorted(store.subdivision_trim[iso3].items()) if not k.startswith("_")}
    return _digest({
        "algorithm": boundaries.SUBDIVISION_TRIM_ALGORITHM_VERSION,
        "row": row,
    })


def subdivision_land_component(store, iso3: str) -> str:
    """What a country's subdivision maps are cut to, where `subdivision_land.tsv` lists it.

    **Only the listed countries' subdivision cards carry it** - every one of them, since each card draws
    all its siblings cut as well as itself - so listing a country re-renders its subdivision cards and
    nothing else. It holds the country's own row and the cut's algorithm version and threshold. The land
    itself is Natural Earth's countries layer, already in the world component.
    """
    row = {k: v for k, v in sorted(store.subdivision_land[iso3].items()) if not k.startswith("_")}
    return _digest({
        "algorithm": boundaries.SUBDIVISION_LAND_ALGORITHM_VERSION,
        "min_cut": boundaries.SUBDIVISION_LAND_MIN_CUT,
        "row": row,
    })


def claimant_component(store, code: str) -> str:
    """What a claimant-subdivision card (`boundaries.CLAIMANT_UNITS`) draws beyond its claimant's own.

    **Only the claimant cards carry it.** Its ground is in its geometry key already; this holds the
    table's entry (the recipe, the ground's style) and the recipe's version, and for a card drawn over a
    recognised subdivision that country's component - its dataset's file and any land cut - so a change
    there re-renders the claimant card too. No other card's key moves: no other card draws one.
    """
    unit = boundaries.CLAIMANT_UNITS[code]
    payload: dict[str, object] = {
        "algorithm": boundaries.CLAIMANT_ALGORITHM_VERSION,
        "unit": list(unit),
        "less_reach_km": boundaries.CLAIMANT_LESS_REACH_KM,
        # It is framed on its claimant's ground and every claimant unit of the same claimant
        # (`BoundaryStore.claimant_ground`), and draws the held ones as siblings.
        "frame_units": {c: list(u) for c, u in sorted(boundaries.CLAIMANT_UNITS.items())
                        if u.claimant == unit.claimant},
    }
    if unit.recipe == boundaries.CLAIM_SUBDIVISION:
        country = store._country_of(unit.source)
        payload["source_country"] = country_component(store, None, country)
        if country in (getattr(store, "subdivision_land", None) or {}):
            payload["land"] = subdivision_land_component(store, country)
    elif unit.recipe == boundaries.CLAIM_DISPUTED:
        payload["features"] = layer_digest(store.data_dir, boundaries.NE_DISPUTED_AREAS)
    return _digest(payload)


def held_claimants_component(store, iso3: str) -> str:
    """What a country's subdivision maps draw of its held claimant units (`BoundaryStore.held_claimant_codes`:
    Crimea and Sevastopol on Russia's), as siblings. **Only that country's subdivision cards carry it** -
    Russia's, since no other claimant holds one - so the rule re-renders those and nothing else. It holds
    each held unit's own component (its recipe and its source's data)."""
    return _digest({code: claimant_component(store, code) for code in store.held_claimant_codes(iso3)})


def level0_component(store, iso3: str) -> str:
    """What a country card `level0_sources.toml` moves off Natural Earth draws of other datasets.

    **Only a listed country's cards carry it** - its country card and its subdivision cards, the
    cards whose own outline or parent outline changes - so a table edit re-renders those and nothing
    else. It holds the gap rule's version, the chosen source's edition (the pin where the publisher
    gives one, else the one file's ``size:mtime``), **the country's own row** (so an edited reason
    re-renders its card, and another country's row cannot), and the editions of every neighbour its
    gap can go to, in the card's own source and in GADM. The neighbours are Natural Earth's rows
    beside the old outline, already covered by the world component, so the list costs no read.
    """
    from . import level0, worldbank

    table = store.level0
    source, key = table.source(iso3), table.key(iso3)
    data_dir = Path(store.data_dir)
    neighbours = {}
    for neighbour in store.level0_neighbours(iso3):
        own_key = level0.neighbour_key(source, neighbour, _alpha2(store, neighbour))
        neighbours[neighbour] = {
            "own": level0.edition(source, data_dir, own_key) if own_key else ABSENT,
            "gadm": level0.edition("gadm", data_dir, level0.neighbour_key("gadm", neighbour)),
            # The World Bank's edition is one file for all, so the code a neighbour is read under is no part of it.
            **({"read_as": worldbank._iso3(neighbour)} if source == "wb" else {}),
        }
    return _digest({
        "algorithm": level0.LEVEL0_ALGORITHM_VERSION,
        "seam": level0.SEAM_DEG,
        "source": source,
        "key": key if source != "wb" else worldbank._iso3(key),
        "edition": level0.edition(source, data_dir, key),
        "row": table.row_digest(iso3),
        "neighbours": neighbours,
        # The parts dropped from GADM's outline of the country (`boundaries.GADM_PARTS_DROPPED`): sliced the same way.
        **(gadm_part_repairs(key, 0) if source == "gadm" else {}),
        # Ground given back to the outline (`boundaries.LEVEL0_HELD_GROUND`): only a listed country carries it, so every
        # other country keeps its key. The NDLSA layer is the World Bank's pinned edition; the areas it holds by key
        # (their polygons are Natural Earth's layer, in the world component).
        **({"held_ground": {"points": [list(p) for p in boundaries.LEVEL0_HELD_GROUND[iso3]],
                            "wb_edition": f"{worldbank.VERSION}:{worldbank.EDITION}",
                            "held": sorted(key for key, row in (getattr(store, "disputed_areas", None) or {}).items()
                                           if row["case"] == "held" and iso3 in [c.strip() for c in row["held_by"].split(",")]),
                            "algorithm": boundaries.LEVEL0_HELD_GROUND_ALGORITHM_VERSION}}
           if iso3 in boundaries.LEVEL0_HELD_GROUND else {}),
    })


def off_canvas_component() -> str:
    """The off-canvas fallback a subdivision card may take (`engine.Card.decide`'s ``may_detach``).

    **Only the cards `workers.frame_may_miss_region` names carry it** - a subdivision framed by
    its country's waters whose country's primary frame misses its own land (34 on 2026-09-27) -
    so the fallback re-renders those and no other card; it redraws only the ones it moves off a
    canvas that held none of them (eight that day). Not a `RENDER_ALGORITHM_VERSION` bump, which
    reaches every map.
    """
    from wif_map import render

    return _digest({"algorithm": render.OFF_CANVAS_ALGORITHM_VERSION})


def frame_span_component() -> str:
    """The span rule a card framed on its own region takes (`render.FRAME_WHOLE_SPAN_KM`).

    **Only the cards `workers.frame_span_moves` names carry it** - the rule fires on what the card
    can be framed on, and the card is framed on its own region (seven of 4,144 maps on
    2026-10-06) - so the rule re-renders those and no other card. Not a `RenderSpec` field or a
    `RENDER_ALGORITHM_VERSION` bump, either of which reaches every map.
    """
    from wif_map import render

    return _digest({"algorithm": render.FRAME_SPAN_ALGORITHM_VERSION,
                    "span_km": render.FRAME_WHOLE_SPAN_KM})


def framing_component(store, code: RegionCode) -> str:
    """The overseas framing rules, on a card whose frame or detached flag they decide (`workers.framing_moves`).

    **Only the cards `framing_moves` names carry it**: where the overseas test
    (`render.OVERSEAS_MIN_KM`, from the parent's mainland less the region's own parts) and the old test
    (the parent's primary frame misses the region) disagree, and the claiming units framed on their
    state's claimed ground (`BoundaryStore.claimed_ground`). It holds the rule's constants and version,
    and on a claiming unit the ground it is framed on: the claimed areas, their rows and Natural Earth's
    disputed layer they are read from. Not a `RenderSpec` field or a `RENDER_ALGORITHM_VERSION` bump,
    either of which reaches every map.
    """
    from wif_map import render

    payload: dict[str, object] = {"algorithm": render.OVERSEAS_ALGORITHM_VERSION,
                                  "overseas_km": render.OVERSEAS_MIN_KM,
                                  "own_share": render.OWN_PART_MIN_SHARE}
    frames = getattr(store, "frames_on_claimed_ground", None)
    if frames is not None and frames(code):
        areas = getattr(store, "disputed_areas", None) or {}
        payload["claimed"] = {key: [areas[key]["held_by"], areas[key]["claimed_by"], areas[key]["case"]]
                              for key in store.claimed_keys(code.country) if key in areas}
        payload["features"] = layer_digest(store.data_dir, boundaries.NE_DISPUTED_AREAS)
        # An Overture part among them (`OVERTURE_DISPUTED_PARTS`): its polygon, so a release that moves it moves
        # the frame's key. Absent where none is claimed, so every other claiming unit keeps its key.
        from . import disputed, media

        parts = [key for key in payload["claimed"] if not disputed.is_ne_key(key)]
        if parts:
            features = store.disputed_features()
            payload["parts"] = {key: media.geometry_key(features[key]) for key in sorted(parts)}
    return _digest(payload)


def held_ground_component(store, code: RegionCode, held) -> str:
    """A card framed on the ground it holds (ruled 2026-10-22 by Jens Nordmark (@nordmarj)): the parts of its land
    another state holds (`BoundaryStore.held_elsewhere`), left out of its framing and its detail panel's decision.
    **Only a card with such a part carries it**, so every other card is keyed exactly as before the rule."""
    from . import media

    return _digest({
        "algorithm": boundaries.HELD_ELSEWHERE_ALGORITHM_VERSION,
        "share": [boundaries.HELD_PART_MIN_SHARE, boundaries.HELD_CARD_MAX_SHARE],
        "held": media.geometry_key(held),
    })


def claim_area_digest(store, code: str) -> str | list[str]:
    """The polygon a `TIER_CLAIMS` card takes its shape from, as its key holds it; one that cannot be read is held as
    the error, as `boundaries.division_digest` holds a division, and stops the run where the card is read."""
    from . import media

    try:
        return media.geometry_key(store.claim_area(code))
    except (LookupError, FileNotFoundError, RuntimeError) as exc:
        return ["unreadable", type(exc).__name__]


def disputed_component(store, code: RegionCode) -> str:
    """What a card `disputed_cards.tsv` lists draws of the disputed areas and the line changes.

    **Only the listed cards carry it**, so the table re-renders those and nothing else - every other
    card is drawn, and keyed, exactly as before it existed. It holds the card's own row in the list
    (less the measuring date), the rows of `disputed_areas.tsv` the card draws (`disputed.card_rows`),
    every drawn row's holders, claimants and case (the line changes are compared near all of them),
    the Natural Earth layer the areas are read from, the World Bank's pinned file the recognised lines
    come from, the line constants, the drawing constants and both algorithm versions. Not a
    `RenderSpec` field or a `RENDER_ALGORITHM_VERSION` bump, either of which reaches every map.
    """
    from . import disputed, media, worldbank
    from wif_map import render

    areas = getattr(store, "disputed_areas", None) or {}
    units = getattr(store, "disputed_units", None) or {}
    listed = (getattr(store, "disputed_cards", None) or {}).get(code.value, {})
    rows = disputed.card_rows(areas, units, code.value, code.country, code.is_country)
    # Natural Earth's rows only: an Overture part or a card's area adds no line zone
    # (`disputed.PART_KEYS_DRAW_NO_LINES`), so it reaches only the cards that draw it, below.
    drawn = {key: [row["held_by"], row["claimed_by"], row["case"]]
             for key, row in sorted(areas.items()) if row["case"] in disputed.DRAWN_CASES and disputed.is_ne_key(key)}
    extra = {}
    parts = sorted({key for key, _style in rows if disputed.is_part_key(key)})
    if parts:
        # The Overture parts the card draws: their rows, entries and the polygons themselves - never the release
        # (ruled 2026-10-22 by Jens Nordmark (@nordmarj)), so a release moves the card only where a part moved.
        features = store.disputed_features()
        extra["parts"] = {
            "content": OVERTURE_CONTENT_VERSION,
            "rows": {key: [areas[key]["held_by"], areas[key]["claimed_by"], areas[key]["case"],
                           boundaries.OVERTURE_DISPUTED_PARTS[key][0],
                           [list(p) for p in boundaries.OVERTURE_DISPUTED_PARTS[key][1]]] for key in parts},
            "geometry": {key: media.geometry_key(features[key]) for key in parts},
        }
    cards = sorted({key for key, _style in rows if disputed.is_card_key(key)})
    if cards:
        # The cards' areas the card draws (`CARD_DISPUTED_AREAS`, ruled 2026-10-22 by Jens Nordmark (@nordmarj)):
        # their rows, entries and the polygons themselves, so a change to the named card's ground moves the card
        # that draws it.
        features = store.disputed_features()
        extra["cards"] = {
            "rows": {key: [areas[key]["held_by"], areas[key]["claimed_by"], areas[key]["case"],
                           boundaries.CARD_DISPUTED_AREAS[key][0], list(boundaries.CARD_DISPUTED_AREAS[key][1])]
                     for key in cards},
            "geometry": {key: media.geometry_key(features[key]) for key in cards},
        }
    unit = boundaries.CLAIMANT_UNITS.get(code.value)
    if unit is not None and not code.is_country:
        # A claimant card's own ground and how it is drawn; no other card's digest moves.
        extra["ground"] = [disputed.own_style(unit.ground), sorted(render.OWN_STYLES.items())]
    return _digest({
        **extra,
        "algorithm": disputed.DISPUTED_ALGORITHM_VERSION,
        # Whose inner edge the line changes dash (`disputed.compute_lines`).
        "de_facto": sorted(boundaries.NE_BREAKAWAY_UNITS),
        "drawing": render.OVERLAY_ALGORITHM_VERSION,
        "card": {k: v for k, v in sorted(listed.items()) if k != "measured" and not k.startswith("#")},
        "rows": [[key, style] for key, style in rows],
        "drawn": drawn,
        "features": layer_digest(store.data_dir, boundaries.NE_DISPUTED_AREAS),
        "worldbank": [worldbank.VERSION, worldbank.FILES[worldbank.ADMIN0_ALL][2]],
        "lines": [disputed.LINE_ZONE_KM, disputed.LINE_SAME_KM, disputed.LINE_MIN_KM],
        "style": [render.OVERLAY_MIN_AREA_PX, render.OVERLAY_MIN_WIDTH_PX, render.HATCH_SPACING_PX,
                  render.HELD_HATCH, render.CLAIMED_HATCH, render.CLAIMED_OUTLINE, render.NEUTRAL_TINT,
                  render.NEUTRAL_HATCH, render.NEUTRAL_OUTLINE, render.OVERLAY_ZORDER_MAIN,
                  render.OVERLAY_ZORDER_PANEL, render.BORDER_LINE_COLOUR, render.BORDER_LINE_WIDTH_PX,
                  render.BORDER_DASH_PX, render.BORDER_ERASE_PX, render.BORDER_LINE_MIN_PX,
                  render.LINES_ZORDER_MAIN, render.LINES_ZORDER_PANEL, render.FRAME_WHOLE_SPAN_KM,
                  render.OVERLAY_HATCH_MIN_LINES, render.OVERLAY_HATCH_MIN_WIDTH, render.OVERLAY_BARE_OUTLINE_PX,
                  render.HELD_FINE_HATCH, render.OVERLAY_WIDTH_CLOSING_PX],
        "clip": disputed.CLAIM_CLIP_MIN_SHARE,
    })


def ice_shelf_component(store) -> str:
    """Antarctica's ice shelves as land, on a card `ice_shelf_cards.tsv` lists (ruled 2026-10-13 by Jens Nordmark
    (@nordmarj)).

    **Only the listed cards carry it** - the cards measured to draw or measure Antarctica's changed
    land on some canvas, its own card and every claim's among them (`src/iceshelf.py --cards`) - so the
    shelves re-render those and no other card, whose world the world component hashes as published
    (:func:`countries_digest`). It holds the shelves layer as published, how they are joined to the
    land and its version, and how they are drawn: the tint, the polar rule and the full-circle test,
    and their version. Not a `RenderSpec` field or a `RENDER_ALGORITHM_VERSION` bump, either of which
    reaches every map.
    """
    from . import iceshelf
    from wif_map import render

    return _digest({
        "shelves": layer_digest(store.data_dir, boundaries.NE_ICE_SHELVES),
        "join": [iceshelf.ICE_SHELF_ALGORITHM_VERSION, iceshelf.CLOSE_DEG, iceshelf.MERIDIAN_CLEAR_DEG,
                 iceshelf.MERIDIAN_SNAP_DEG],
        "drawing": [render.ICE_SHELF_DRAWING_VERSION, render.SHELF_TINT, render.POLAR_FRAME_DEG,
                    sorted(render.POLAR_UP_LON.items()), render.FULL_CIRCLE_DEG],
    })


def zones_overlap_own_waters(store, code: RegionCode) -> bool:
    """Whether any of a card's outlying zones (`BoundaryStore.outlying_zones`) overlaps its country's own waters by
    area: where `render.ZONE_LESS_OWN_ALGORITHM_VERSION`'s rule changes what the card draws."""
    if getattr(store, "eez_path", None) is None:
        return False                     # no zones are drawn without an EEZ dataset
    zones = store.outlying_zones(code) if hasattr(store, "outlying_zones") else None
    own = store.own_waters(code.country) if hasattr(store, "own_waters") else None
    if not zones or own is None or own.is_empty:
        return False
    return any(zone.intersects(own) and zone.intersection(own).area > 0 for zone, _ in zones)


def outlying_component(store, code: RegionCode) -> str:
    """The outlying-part rules (a part the frame would cut brought in or left out, never cut; the locator), on a card
    `outlying_cards.tsv` lists (ruled 2026-10-13 by Jens Nordmark (@nordmarj)).

    **Only the listed cards carry it** - and only a listed card applies the rules (`workers.render_one`) -
    so the rules re-render those and no other card. It holds the card's own row (less the measuring
    date), the rules' constants and `render.OUTLYING_ALGORITHM_VERSION`, how an outlying zone finds its
    card and island (the EEZ file is in the world component), and on a card that draws a reef the reef's
    selection and style and **the reef itself** (`BoundaryStore.reefs_for`, as drawn), never the Overture
    release (ruled 2026-10-22 by Jens Nordmark (@nordmarj)). Not a `RenderSpec` field or a
    `RENDER_ALGORITHM_VERSION` bump, either of which reaches every map.
    """
    from wif_map import render

    row = (getattr(store, "outlying_cards", None) or {}).get(code.value, {})
    payload: dict[str, object] = {
        "algorithm": render.OUTLYING_ALGORITHM_VERSION,
        "card": {k: v for k, v in sorted(row.items()) if k != "measured"},
        "span_km": render.FRAME_WHOLE_SPAN_KM,
        "constants": [render.OUTLYING_CLEAR_PX, render.OUTLYING_MAX_STEPS, render.FRAMED_PART_SHARE,
                      render.LOCATOR_DOTS_MAX, render.LOCATOR_DOT_SAME_PX],
        "zones": [boundaries.EEZ_UNKEYED_REACH_KM, boundaries.EEZ_UNKEYED_MIN_SHARE,
                  code.value in boundaries.SUBDIVISION_OWN_ZONES],
    }
    if "zones" in (row.get("changes") or "").split(",") and zones_overlap_own_waters(store, code):
        # Its tinted zone drawn less its own waters (`render.ZONE_LESS_OWN_ALGORITHM_VERSION`): Ecuador.
        payload["zone_less_own"] = render.ZONE_LESS_OWN_ALGORITHM_VERSION
    if "reefs" in (row.get("changes") or "").split(","):
        from . import media

        try:
            drawn = media.geometry_key(store.reefs_for(code)) if hasattr(store, "reefs_for") else ABSENT
        except (FileNotFoundError, LookupError, RuntimeError, OSError) as exc:
            drawn = ["unreadable", f"{type(exc).__name__}: {exc}"]
        payload["reefs"] = [boundaries.REEF_ALGORITHM_VERSION, boundaries.REEF_CARD_MAX_KM2,
                            boundaries.REEF_REACH_KM, boundaries.REEF_SUBTYPE, list(render.REEF_STYLE),
                            drawn]
    return _digest(payload)


def _frame_clip_cards(cfg) -> dict:
    """`frame_clip_cards.tsv` (`src/frameclip.py`), read once per notes folder."""
    from . import frameclip

    path = frameclip.table_path(cfg)
    if path not in _FRAME_CLIP_CACHE:
        _FRAME_CLIP_CACHE[path] = frameclip.load_cards(path)
    return _FRAME_CLIP_CACHE[path]


_FRAME_CLIP_CACHE: dict = {}


def frame_clip_component() -> str:
    """A detail frame reaching past the main map, cut at its edge and closed there (ruled 2026-11-12 by Jens Nordmark
    (@nordmarj)), on a card `frame_clip_cards.tsv` lists: **only the listed cards carry it** and only they apply it
    (`engine.Lists`), so it re-renders those and no other card. The frame's constants are `render`'s."""
    from wif_map import render

    return _digest({"algorithm": render.PANEL_FRAME_CLIP_ALGORITHM_VERSION, "frame_px": render.PANEL_FRAME_PX})


def _overlay_table(cfg, name: str) -> dict:
    """One of `src/overlaycards.py`'s tables, read once per notes folder."""
    from . import overlaycards

    path = overlaycards.table_path(cfg, name)
    if path not in _OVERLAY_TABLE_CACHE:
        _OVERLAY_TABLE_CACHE[path] = overlaycards.load(path)
    return _OVERLAY_TABLE_CACHE[path]


_OVERLAY_TABLE_CACHE: dict = {}


def frame_ring_component() -> str:
    """The ring where the detail frame would be smaller than it, and no frame where the panel is no finer than the map
    (ruled 2026-11-20 by Jens Nordmark (@nordmarj)), on a card `frame_ring_cards.tsv` lists: only the listed cards
    carry it and apply it (`engine.Lists`). Drawn on the overlay only, never a base."""
    from wif_map import render

    return _digest({"algorithm": render.FRAME_RING_ALGORITHM_VERSION, "frame_min_px": render.PANEL_FRAME_MIN_PX})


def overlay_above_component() -> str:
    """A stacked card's overlay redrawing the lines and disputed overlays above its highlight (ruled 2026-11-20 by Jens
    Nordmark (@nordmarj)), on a card `overlay_above_cards.tsv` lists: only the listed cards carry it and apply it. Its
    whole map is unchanged; the overlay alone moves, never a base. The overlays' and lines' own constants are in
    `disputed_component`."""
    from wif_map import render

    return _digest({"algorithm": render.ABOVE_HIGHLIGHT_ALGORITHM_VERSION, "aa_px": render.ABOVE_HIGHLIGHT_AA_PX})


def _map_rule_cards(cfg, name: str) -> dict:
    """One of `src/maprules.py`'s tables, read once per notes folder; none for a config without a notes file."""
    from . import maprules

    if getattr(cfg, "notes_file", None) is None:
        return {}
    path = maprules.table_path(cfg, name)
    if path not in _MAP_RULE_CACHE:
        _MAP_RULE_CACHE[path] = maprules.load(path)
    return _MAP_RULE_CACHE[path]


_MAP_RULE_CACHE: dict = {}


def part_rings_component() -> str:
    """The parts the main map's frame or ring leaves out, ringed (the whole-deck inspection of 2026-11-29), on a card
    `part_ring_cards.tsv` lists: only the listed cards carry it and apply it. Drawn on the overlay only, never a
    base (`prepared.OVERLAY_ONLY_PARTS`)."""
    from wif_map import render

    return _digest({"algorithm": render.PART_RINGS_ALGORITHM_VERSION, "link_px": render.PART_RING_LINK_PX,
                    "room_px": [render.PART_RING_CLEAR_PX, render.PART_RING_GAP_PX, render.PART_RING_EDGE_PX],
                    "max_px": render.PART_RING_MAX_PX, "split_max": render.PART_RING_SPLIT_MAX})


def frame_growth_component() -> str:
    """Growth on the country's frame measuring the card's own region too (the whole-deck inspection of 2026-11-29),
    on a card `frame_growth_cards.tsv` lists: only the listed cards carry it and apply it. It moves the canvas, so
    the base too."""
    from wif_map import render

    return _digest({"algorithm": render.FRAME_GROWTH_ALGORITHM_VERSION})


def lake_open_component() -> str:
    """A dendritic added lake drawn without its sub-pixel arms (the whole-deck inspection of 2026-11-29), on a card
    `lake_open_cards.tsv` lists: only the listed cards carry it and apply it, on every canvas, the base's too."""
    from wif_map import render

    return _digest({"algorithm": render.LAKE_OPEN_ALGORITHM_VERSION, "open_px": render.LAKE_OPEN_PX,
                    "min_share": render.LAKE_OPEN_MIN_SHARE})


_WEAK_PANEL_CACHE: dict = {}


def _weak_panel_cards(cfg) -> dict:
    """`weak_panel_cards.tsv` (`src/weakpanels.py`), read once per notes folder."""
    from . import weakpanels

    path = weakpanels.table_path(cfg)
    if path not in _WEAK_PANEL_CACHE:
        _WEAK_PANEL_CACHE[path] = weakpanels.load(path)
    return _WEAK_PANEL_CACHE[path]


def weak_panel_component() -> str:
    """A weak detail panel declined (ruled 2026-11-20 by Jens Nordmark (@nordmarj); `src/weakpanels.py`), on a card
    `weak_panel_cards.tsv` lists: only the listed cards carry it and apply it. Their own drawing alone moves - the
    panel and its frame or ring - never a base (`prepared.OVERLAY_ONLY_PARTS`)."""
    from wif_map import render

    return _digest({"algorithm": render.WEAK_PANEL_ALGORITHM_VERSION, "useful_zoom": render.PANEL_USEFUL_ZOOM})


def panel_own_water_component() -> str:
    """A detail panel drawing only the polygon parts of its own water, on a card
    `engine.PANEL_OWN_WATER_CARDS` lists: only they carry it."""
    from wif_map import render

    return _digest({"algorithm": render.PANEL_OWN_WATER_VERSION})


def panel_lake_edge_component() -> str:
    """A detail panel drawing only the line parts of its lake edges, on a card
    `engine.PANEL_LAKE_EDGE_CARDS` lists: only they carry it."""
    from wif_map import render

    return _digest({"algorithm": render.PANEL_LAKE_EDGE_VERSION})


def _gap_lake_countries(cfg) -> dict:
    """`gap_lake_countries.tsv` (`src/gaplakes.py`), read once per notes folder."""
    from . import gaplakes

    path = gaplakes.table_path(cfg)
    if path not in _GAP_LAKE_CACHE:
        _GAP_LAKE_CACHE[path] = gaplakes.load(path)
    return _GAP_LAKE_CACHE[path]


_GAP_LAKE_CACHE: dict = {}


def gap_lakes_component() -> str:
    """A parent-gap row the drawn lakes cover whole, left out (ruled 2026-11-18 by Jens Nordmark (@nordmarj)), on the
    subdivision cards of a country `gap_lake_countries.tsv` lists: **only they carry it** and only they apply it
    (`engine.Card.gap_polys`), so it re-renders those and no other card. The lakes are the world entry's."""
    from . import engine

    return _digest({"algorithm": engine.GAP_LAKE_ALGORITHM_VERSION, "cover": engine.GAP_LAKE_COVER})


# --- claimed-but-not-held ground grey on a country's subdivision maps (ruled 2026-11-20) --------------------------

def _claimed_ground_countries(cfg) -> dict:
    """`claimed_ground_countries.tsv` (`src/claimedground.py`), read once per notes folder."""
    from . import claimedground

    path = claimedground.table_path(cfg)
    if path not in _CLAIMED_GROUND_CACHE:
        _CLAIMED_GROUND_CACHE[path] = claimedground.load(path)
    return _CLAIMED_GROUND_CACHE[path]


_CLAIMED_GROUND_CACHE: dict = {}


def claimed_ground_component(store, iso3: str, second_level: bool | None = None) -> str:
    """The ground a country's claiming units claim and do not hold, painted grey in its sibling layer (ruled
    2026-11-20 by Jens Nordmark (@nordmarj)), on the subdivision cards of a country `claimed_ground_countries.tsv`
    lists: **only they carry it** and only they apply it (`engine.Card.paint_claimed_ground`). It holds what the
    ground is made of - each claiming unit's rows (`disputed.card_rows`), the Natural Earth layer the areas are read
    from, the Overture parts' and cards' areas among them, the clipping rule - never the hatch's style, so restyling
    the overlays moves no sibling card. The units' own geometry is the country entry's, in every card's key.

    ``second_level`` keeps the claiming units of one tier: True the country's second-level cards' (`secondlevel`),
    False every other; a card's sibling layer holds only its own tier's units, so a claiming unit of one tier moves no
    key of the other. None keeps them all."""
    from . import claimedground, disputed, media, secondlevel

    areas = getattr(store, "disputed_areas", None) or {}
    units = getattr(store, "disputed_units", None) or {}
    mine = claimedground.claiming_units(units, lambda c: disputed.store_country(store, c)).get(iso3, [])
    if second_level is not None:
        mine = [card for card in mine if secondlevel.is_unit(card) == second_level]
    rows = {card: disputed.card_rows(areas, units, card, iso3, False) for card in mine}
    keys = sorted({key for r in rows.values() for key, _s in r if not disputed.is_ne_key(key)})
    features = store.disputed_features() if keys else {}
    return _digest({
        "algorithm": claimedground.CLAIMED_GROUND_VERSION,
        "disputed": disputed.DISPUTED_ALGORITHM_VERSION,
        "clip": [disputed.CLAIM_CLIP_MIN_SHARE, disputed.UNIT_MIN_UNIT_SHARE],
        "rows": {card: [[k, s] for k, s in r] for card, r in sorted(rows.items())},
        "drawn": {k: [areas[k]["held_by"], areas[k]["claimed_by"], areas[k]["case"]]
                  for r in rows.values() for k, _s in r if k in areas},
        "features": layer_digest(store.data_dir, boundaries.NE_DISPUTED_AREAS),
        "parts": {k: media.geometry_key(features[k]) for k in keys if k in features},
    })


def panel_ring_component(changes: str = "") -> str:
    """The panel-ring rules (ruled 2026-10-17 by Jens Nordmark (@nordmarj)), on a card `panel_ring_cards.tsv` lists.

    **Only the listed cards carry it** - the cards on whose detail panel the rules change the rings,
    measured through the renderer (`src/panelrings.py --cards`) - and only a listed card applies them
    (`workers.render_one`), so the rules re-render those and no other card. It holds the rules' version
    and names; the contour and ring constants they read are `RenderSpec` fields, already in every key.
    The row's counts and date are not in it. Not a `RenderSpec` field or a `RENDER_ALGORITHM_VERSION`
    bump, either of which reaches every map. A row whose ``changes`` name ``edge`` holds that rule's version
    too (`render.rings_in_panel`): no other row applies it.
    """
    from wif_map import render

    held = {"algorithm": render.PANEL_RING_ALGORITHM_VERSION, "rules": list(render.PANEL_RING_RULES)}
    if "edge" in changes.split(","):
        held["edge"] = render.PANEL_RING_EDGE_ALGORITHM_VERSION
    return _digest(held)


def panel_zoom_component(store, code: RegionCode, cfg=None) -> str:
    """A listed card's own detail panel floor (ruled 2026-10-16 by Jens Nordmark (@nordmarj)), on a card
    `panel_zoom.tsv` lists.

    **Only the listed cards carry it**, and only a listed card reaches the code (`workers.render_one`), so
    the table re-renders those and no other card. It holds the card's row (its floor and context; the
    prose columns are the person's reasons, not the drawing), `render.PANEL_ZOOM_ALGORITHM_VERSION` and,
    on an `overture` row, what the panel reads and how it draws it: **the coast, reef and water rows the panel
    can read** (`panel_overture_rows`; never the release, ruled 2026-10-22), the coast's subtype and
    classes, the reefs' subtype, the water's kinds and clip, the partition's step and both reef styles. An
    absent or half-pulled mirror is held as the error - the worker refuses to draw the card. A row whose `frame_point`
    names the part its panel frames on (ruled 2026-10-20 by Jens Nordmark (@nordmarj)) adds the point and
    `render.PART_AT_RULE`; an empty `frame_point` adds nothing. Not a `RenderSpec` field or a
    `RENDER_ALGORITHM_VERSION` bump, either of which reaches every map.
    """
    from wif_map import render

    row = (getattr(store, "panel_zoom", None) or {}).get(code.value, {})
    payload: dict[str, object] = {
        "algorithm": render.PANEL_ZOOM_ALGORITHM_VERSION,
        "card": {k: row.get(k, "") for k in ("floor_km", "context")},
    }
    if row.get("context") == "overture":
        payload["overture"] = {
            "content": OVERTURE_CONTENT_VERSION,
            "rows": panel_overture_rows(store, cfg, code, ("coast", "reefs", "zoom_water")),
            "coast": [boundaries.OVERTURE_COAST_SUBTYPE, sorted(boundaries.OVERTURE_COAST_CLASSES)],
            "reefs": boundaries.REEF_SUBTYPE,
            "water": {k: list(v) for k, v in sorted(boundaries.PANEL_ZOOM_WATER_KINDS.items())},
            "water_drawing": [render.PANEL_WATER_ALGORITHM_VERSION, render.PANEL_WATER_CLIP_PAD_PX],
            "ownership": [render.OVERTURE_UNIT_REACH_M, render.OVERTURE_REEF_TOUCH_M],
            "atolls": [render.ATOLL_LAGOON_MIN_SHARE, render.ATOLL_RING_MAX_FILL, render.ATOLL_ENCLOSE_MIN_SHARE,
                       render.ATOLL_RAYS],
            "partition": [render.PANEL_PARTITION_STEP_PX, render.PANEL_PARTITION_JITTER,
                          render.PANEL_PARTITION_SEED],
            "styles": [list(render.REEF_STYLE), list(render.NEUTRAL_REEF_STYLE)],
        }
    point = boundaries.parse_frame_point(row.get(boundaries.PANEL_ZOOM_FRAME_POINT, ""))
    if point is not None:
        # A row naming the part its panel frames on (ruled 2026-10-20 by Jens Nordmark (@nordmarj), Kili): only such
        # a row carries it, so a
        # row with the column empty keeps the key it had before the column existed.
        payload["frame_point"] = {"lonlat": [point[0], point[1]], "rule": render.PART_AT_RULE}
    return _digest(payload)


def _size(path: Path) -> str:
    try:
        return str(Path(path).stat().st_size)
    except OSError:
        return ABSENT


@dataclass
class DatasetStamp:
    """The stamp for one run: one world component, and a country component per country asked.

    Computed **once in the parent**. Workers never see it - they render, they do not decide
    freshness.
    """

    world: str
    _store: object = None
    _cfg: object = None
    _countries: dict[str, str] = field(default_factory=dict)
    # (iso3, dataset) -> the country component for a defunct unit drawn from another dataset.
    _drawn_by: dict[tuple[str, str], str] = field(default_factory=dict)
    _level0: dict[str, str] = field(default_factory=dict)
    _framing: dict = field(default_factory=dict)

    def country(self, iso3: str) -> str:
        if iso3 not in self._countries:
            self._countries[iso3] = country_component(self._store, self._cfg, iso3)
        return self._countries[iso3]

    def key(self, code: RegionCode) -> str:
        """The value that goes in the index entry's ``data`` field for this map: :meth:`parts` folded,
        each component hashed onto the one before.

        A card listed in `panel_water.tsv` carries a third component, the Overture water its
        detail panel draws; **every other card's key is exactly what it was before that
        table existed**, so listing a card re-renders that card and nothing else.
        """
        parts = self.parts(code)
        base = parts[0][1]
        for _name, component in parts[1:]:
            base = _digest([base, component])
        return base

    def parts(self, code: RegionCode) -> list[tuple[str, str]]:
        """The components of :meth:`key`, named, in the order it folds them: ``[("base", ...), (name,
        component), ...]``. The prepared store (`src/prepared.py`) keys its entries on the ones it holds
        and a map on the rest, so it reads them by name; :meth:`key` is their fold, unchanged."""
        out: list[tuple[str, str]] = []
        if code.is_country:
            base = self.world
        else:
            # A defunct unit (`defunct.tsv`) drawn by a dataset its country no longer uses, or a second tier's card
            # (`boundaries.TIER_UNITS`) drawn by its own, keys on that dataset's component (`apart_source`); every
            # other card's key is exactly what it was.
            apart = getattr(self._store, "apart_source", None)
            source = apart(code) if apart is not None else (getattr(self._store, "defunct", None) or {}).get(code.value)
            if source and source != self._store.subdivision_source(code.country):
                if (code.country, source) not in self._drawn_by:
                    self._drawn_by[(code.country, source)] = country_component(
                        self._store, self._cfg, code.country, source)
                base = _digest([self.world, self._drawn_by[(code.country, source)]])
            else:
                base = _digest([self.world, self.country(code.country)])
        out.append(("base", base))
        # A country `level0_sources.toml` moves off Natural Earth: its country card and its
        # subdivision cards carry the outline's component; every other card's key is unchanged.
        table = getattr(self._store, "level0", None)
        if table is not None and code.country in table.rows:
            if code.country not in self._level0:
                self._level0[code.country] = level0_component(self._store, code.country)
            out.append(("level0", self._level0[code.country]))
        # A country `outline_island_countries.tsv` lists: its country card draws the islands only its units draw, and its
        # subdivision cards are framed on that outline; every other card's key is unchanged.
        if code.country in (getattr(self._store, "outline_island_countries", None) or {}):
            out.append(("outline_islands", outline_islands_component(self._store, self._cfg, code.country)))
        # A country with a card in `subdivision_water.tsv`: all its subdivision cards draw that card's
        # polygon cut, as their own or as a sibling. Only where an EEZ dataset defines the water cut,
        # which is when the store cuts anything (`BoundaryStore.drawn_geometry`).
        if not code.is_country and getattr(self._store, "eez_path", None) is not None:
            from . import secondlevel

            second = secondlevel.is_unit(code)
            if subdivision_water_rows(self._store, code.country, second):
                out.append(("subdivision_water", subdivision_water_component(self._store, code.country, second)))
        # A country `subdivision_trim.tsv` lists: all its subdivision cards draw their own polygon and
        # their siblings' clipped to the country card's outline; every other card's key is unchanged.
        trim = getattr(self._store, "subdivision_trim", None) or {}
        if not code.is_country and code.country in trim:
            out.append(("subdivision_trim", subdivision_trim_component(self._store, code.country)))
        # A country `subdivision_land.tsv` lists: all its subdivision cards draw their own polygon and
        # their siblings' cut to land; every other card's key is unchanged.
        land = getattr(self._store, "subdivision_land", None) or {}
        if not code.is_country and code.country in land:
            out.append(("subdivision_land", subdivision_land_component(self._store, code.country)))
        # A country holding claimant units (`held_claimant_codes`) draws them among its subdivisions'
        # siblings; every other card's key is unchanged.
        held = getattr(self._store, "held_claimant_codes", None)
        if not code.is_country and held is not None and held(code.country):
            out.append(("held_claimants", held_claimants_component(self._store, code.country)))
        # A claimant-subdivision card (`CLAIMANT_UNITS`) draws another dataset's ground as its own.
        if not code.is_country and code.value in boundaries.CLAIMANT_UNITS:
            out.append(("claimant", claimant_component(self._store, code.value)))
        # A card `added_lakes.tsv` lists draws Overture's lakes beside Natural Earth's; every other
        # card's key is unchanged.
        added = getattr(self._store, "added_lakes", None) or {}
        if any(code.value in row["_cards"] for row in added.values()):
            out.append(("added_lakes", added_lakes_component(self._store, code.value)))
            if replaced_lakes(self._store, code.value):
                # ... and leaves out the Natural Earth lakes they replace (ruled 2026-11-08).
                out.append(("lake_replaced", lake_replaced_component(self._store, code.value)))
        # A card whose sea is a territorial sea (`TERRITORIAL_SEA_NM`), drawn where an EEZ dataset is
        # (the waters are `eez_for`'s); every other card's key is unchanged.
        if (code.value in boundaries.TERRITORIAL_SEA_NM
                and getattr(self._cfg, "eez_path", None) is not None):
            out.append(("territorial_sea", territorial_sea_component(code.value)))
        if self._may_miss(code):
            # A card whose country's frame can leave it off the canvas (`engine.Card.decide`'s fallback).
            out.append(("off_canvas", off_canvas_component()))
        if self._span_moves(code):
            # A card framed on its own region whose parts the span rule frames together.
            out.append(("frame_span", frame_span_component()))
        if self._framing_moves(code):
            # A card whose frame or detached flag the framing rules decide: the overseas test, the claimed ground.
            out.append(("framing", framing_component(self._store, code)))
        held_elsewhere = getattr(self._store, "held_elsewhere", None)
        held = held_elsewhere(code) if held_elsewhere is not None else None
        if held is not None:
            # A card with land another state holds is framed on the ground it holds (ruled 2026-10-22).
            out.append(("held_ground", held_ground_component(self._store, code, held)))
        if code.value in (getattr(self._store, "disputed_cards", None) or {}):
            # A card `disputed_cards.tsv` lists draws its disputed areas and the line changes.
            out.append(("disputed", disputed_component(self._store, code)))
        if code.value in (getattr(self._store, "ice_shelf_cards", None) or {}):
            # A card `ice_shelf_cards.tsv` lists draws Antarctica's ice shelves (ruled 2026-10-13).
            out.append(("ice_shelf", ice_shelf_component(self._store)))
        if code.value in (getattr(self._store, "outlying_cards", None) or {}):
            # A card `outlying_cards.tsv` lists applies the outlying-part rules (ruled 2026-10-13).
            out.append(("outlying", outlying_component(self._store, code)))
        if code.value in (getattr(self._store, "panel_zoom", None) or {}):
            # A card `panel_zoom.tsv` lists frames its detail panel on its own floor.
            out.append(("panel_zoom", panel_zoom_component(self._store, code, self._cfg)))
        if code.value in (getattr(self._store, "panel_ring_cards", None) or {}):
            # A card `panel_ring_cards.tsv` lists applies the panel-ring rules (ruled 2026-10-17).
            out.append(("panel_ring", panel_ring_component(self._store.panel_ring_cards[code.value]["changes"])))
        listed =getattr(self._store, "panel_water", None) or {}
        if code.value in listed:
            out.append(("panel_water", panel_water_component(self._store, self._cfg, code)))
        if not code.is_country and self._cfg is not None and code.country in _gap_lake_countries(self._cfg):
            # A subdivision card of a country `gap_lake_countries.tsv` lists leaves out the parent-gap rows its drawn
            # lakes cover whole (ruled 2026-11-18).
            out.append(("gap_lakes", gap_lakes_component()))
        if not code.is_country and self._cfg is not None and code.country in _claimed_ground_countries(self._cfg):
            # A subdivision card of a country `claimed_ground_countries.tsv` lists paints the ground the country's
            # claiming units claim and it does not hold grey in its sibling layer (ruled 2026-11-20).
            # A second-level card paints its own tier's claiming units, a first-level card the first level's.
            from . import secondlevel

            tier = (code.country, secondlevel.is_unit(code))
            memo = self.__dict__.setdefault("_claimed_ground_memo", {})
            if tier not in memo:
                memo[tier] = claimed_ground_component(self._store, code.country, second_level=tier[1])
            out.append(("claimed_ground", memo[tier]))
        if self._cfg is not None and code.value in _frame_clip_cards(self._cfg):
            # A card `frame_clip_cards.tsv` lists cuts its detail frame at the main map's edge (ruled 2026-11-12).
            out.append(("frame_clip", frame_clip_component()))
        # The overlay rules ruled 2026-11-20 by Jens Nordmark (@nordmarj), each on the cards its list names; none
        # reaches a base (`prepared.OVERLAY_ONLY_PARTS`).
        if self._cfg is not None and code.value in _overlay_table(self._cfg, "frame_ring_cards.tsv"):
            # The ring where the detail frame would be smaller than it, or the panel no finer than the map.
            out.append(("frame_ring", frame_ring_component()))
        if self._cfg is not None and code.value in _weak_panel_cards(self._cfg):
            # A weak detail panel declined (ruled 2026-11-20; `src/weakpanels.py`).
            out.append(("weak_panel", weak_panel_component()))
        if self._cfg is not None and code.value in _overlay_table(self._cfg, "overlay_above_cards.tsv"):
            # A stacked card's overlay redraws the lines and overlays above its highlight.
            out.append(("overlay_above", overlay_above_component()))
        # The map rules of the whole-deck inspection of 2026-11-29, each on the cards its list names (`src/maprules.py`).
        if self._cfg is not None and code.value in _map_rule_cards(self._cfg, "part_ring_cards.tsv"):
            out.append(("part_rings", part_rings_component()))
        if self._cfg is not None and code.value in _map_rule_cards(self._cfg, "frame_growth_cards.tsv"):
            out.append(("frame_growth", frame_growth_component()))
        if self._cfg is not None and code.value in _map_rule_cards(self._cfg, "lake_open_cards.tsv"):
            out.append(("lake_open", lake_open_component()))
        from .engine import PANEL_LAKE_EDGE_CARDS, PANEL_OWN_WATER_CARDS

        if code.value in PANEL_OWN_WATER_CARDS:
            # A detail panel drawing only the polygon parts of its own water.
            out.append(("panel_own_water", panel_own_water_component()))
        if code.value in PANEL_LAKE_EDGE_CARDS:
            # A detail panel drawing only the line parts of its lake edges (2026-11-22).
            out.append(("panel_lake_edge", panel_lake_edge_component()))
        return out

    def _may_miss(self, code: RegionCode) -> bool:
        """`workers.frame_may_miss_region`, asked only where it can be true: a subdivision, on a
        run with an EEZ dataset (the fallback's condition is a card framed by its waters)."""
        if (code.is_country or self._store is None or getattr(self._cfg, "eez_path", None) is None
                or getattr(self._cfg, "spec", None) is None):
            return False
        from .workers import frame_may_miss_region

        return frame_may_miss_region(self._store, self._cfg, code, self._framing)

    def _span_moves(self, code: RegionCode) -> bool:
        """`workers.frame_span_moves`, asked wherever a store and a render spec are known."""
        if self._store is None or getattr(self._cfg, "spec", None) is None:
            return False
        from .workers import frame_span_moves

        return frame_span_moves(self._store, self._cfg, code, self._framing)

    def _framing_moves(self, code: RegionCode) -> bool:
        """`workers.framing_moves`, asked wherever a store and a render spec are known."""
        if self._store is None or getattr(self._cfg, "spec", None) is None:
            return False
        from .workers import framing_moves

        return framing_moves(self._store, self._cfg, code, self._framing)


def dataset_stamp(store, cfg) -> DatasetStamp:
    """The world component now; each country's when it is first asked for."""
    return DatasetStamp(world=world_component(store, cfg), _store=store, _cfg=cfg)
