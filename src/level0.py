"""Which dataset draws a country card's own outline.

Natural Earth draws every country card by default, and for the large countries it is the right
choice: generalised for about 1:10,000,000, it is adequate at the scale their cards render at.
It fails where a card zooms in - Monaco drawn 9x too big, the Vatican 40x too small, San Marino
2 km west of itself - and `level0_sources.toml` names, per country, the dataset that draws that
card instead. A country with no row stays on Natural Earth.

**The choice was measured, not asserted**: `reports/outline_sources.json` (`src.outlines --all`) puts
every card's outline from six datasets through four tests - extent against a published area, ground and
position against the other sources' consensus, and vertex spacing against the rendered pixel -
and the rulings of 2026-09-26 by Jens Nordmark (@nordmarj) turned that into a table:

1. Only where Natural Earth **fails** a correctness test does a card move ("only where it is an
   improvement", so no large country is re-sourced).
2. Among the sources that pass, the one **closest to the published area** is taken; vertex spacing
   against the pixel only breaks a tie.
3. The World Bank's admin 0 is accepted as a source.
4. Where no source passes, and where the sources split along a sovereignty line, the card
   keeps Natural Earth, and the table says so and why.

Ruled 2026-09-27: a passing source more than 4 card pixels between vertices cannot be picked (the
fallback, Natural Earth, is exempt), and single cards Jens Nordmark (@nordmarj) ruled on stand under
``[ruled]``.
The table is written by `src/level0_derive.py` from the report, never edited by hand.

This module owns the table's format and the readers; `BoundaryStore` asks it for a listed
country's outline. **Joined by code only**, exactly as the comparison joined: GADM's
``gadm41_<key>.gpkg`` layer ``ADM_ADM_0``, geoBoundaries' ``geoBoundaries-<key>-ADM0.geojson``,
COD-AB's global ``admin0`` where ``iso3 = key``, Overture's ``country``/``dependency`` land areas
where ``country = key`` (an alpha-2), and the World Bank's admin 0 rows where ``ISO_A3 = key``, every
row unioned. A key that finds nothing raises: a listed card with no outline is a broken table, not
a reason to fall back to Natural Earth unannounced.
"""

from __future__ import annotations

import hashlib
import json
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_FILE = "level0_sources.toml"
DEFAULT_SOURCE = "ne"
SOURCES = ("ne", "gadm", "gb", "cod", "ovt", "wb")
# The measured fields a row must carry, so a row cannot be written without the evidence for it.
REQUIRED = ("source", "key", "area_km2", "published_km2", "published_from", "ground_px",
            "position_px", "spacing_m", "pixel_m", "reason")
# A card named here keeps Natural Earth, and the section says why: `flagged` where no source
# passes the correctness tests, `contested` where the sources split along a sovereignty line,
# `ruled` where Jens Nordmark (@nordmarj) kept it on Natural Earth although sources pass (Turkmenistan,
# 2026-09-27).
# A [ruled] card that names a `source` is not held but drawn from it, as a [country] row is (the
# Caribbean Netherlands onto GADM, 2026-09-27), and must carry the same evidence.
HELD = ("flagged", "contested", "ruled")


class Level0Error(ValueError):
    def __init__(self, path, problems: list[str]) -> None:
        self.problems = problems
        super().__init__(f"{path}: {len(problems)} problem(s): " + "; ".join(problems))


@dataclass(frozen=True)
class Level0Table:
    """The parsed table. ``rows`` holds only the countries that leave Natural Earth."""

    default: str = DEFAULT_SOURCE
    rows: dict[str, dict] = field(default_factory=dict)
    held: dict[str, dict[str, dict]] = field(default_factory=dict)

    def source(self, iso3: str) -> str:
        row = self.rows.get(iso3)
        return row["source"] if row else self.default

    def key(self, iso3: str) -> str | None:
        row = self.rows.get(iso3)
        return row["key"] if row else None

    def row_digest(self, iso3: str) -> str:
        """The row's own content, canonicalised: what a country's cache key carries of the table.

        The row and not the file, so a comment or another country's row edited re-renders nothing.
        """
        row = self.rows.get(iso3)
        if row is None:
            return ""
        text = json.dumps(row, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

    def pairs(self) -> tuple[tuple[str, str, str], ...]:
        """``(iso3, source, key)`` per listed country, sorted: hashable, for a store's identity."""
        return tuple(sorted((c, r["source"], r["key"]) for c, r in self.rows.items()))


EMPTY = Level0Table()


def load(path: Path | None) -> Level0Table:
    """Read the table; every problem is reported at once. An absent file is all Natural Earth.

    Like `config.load_subdivision_sources`, this cannot tell an absent file from a missing one -
    it is handed a path either way - so a config that *names* a file that is not there is refused
    in `RunConfig.load`, where the difference is visible.
    """
    if path is None or not Path(path).exists():
        return EMPTY
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    problems: list[str] = []
    default = str(data.get("default", DEFAULT_SOURCE))
    if default not in SOURCES:
        problems.append(f"default = {default!r} is not one of {', '.join(SOURCES)}")
    rows: dict[str, dict] = {}

    def drawing_row(section: str, code: str, row) -> None:
        if not isinstance(row, dict):
            problems.append(f"[{section}.{code}] must be a table")
            return
        missing = [k for k in REQUIRED if k not in row]
        if missing:
            problems.append(f"[{section}.{code}] lacks {', '.join(missing)}")
        source = str(row.get("source", ""))
        if source not in SOURCES or source == "ne":
            problems.append(f"[{section}.{code}] source = {source!r} must be one of "
                            f"{', '.join(s for s in SOURCES if s != 'ne')} (Natural Earth needs no row)")
        if not str(row.get("key", "")).strip():
            problems.append(f"[{section}.{code}] has an empty key")
        if code in rows:
            problems.append(f"{code} is both in [country] and in [{section}]")
        rows[code] = dict(row)

    for code, row in (data.get("country") or {}).items():
        drawing_row("country", str(code).upper(), row)
    # A [ruled] card naming a source is drawn from it: a ruling on one card, carrying the
    # same measured fields as a [country] row (the Caribbean Netherlands onto GADM, 2026-09-27).
    ruled_rows = {str(c).upper(): r for c, r in (data.get("ruled") or {}).items()
                  if isinstance(r, dict) and "source" in r}
    for code, row in ruled_rows.items():
        if not str(row.get("reason", "")).startswith("ruled "):
            problems.append(f"[ruled.{code}] reason must open with the ruling (\"ruled <date> by ...\")")
        drawing_row("ruled", code, row)
    held: dict[str, dict[str, dict]] = {}
    for section in HELD:
        for code, row in (data.get(section) or {}).items():
            code = str(code).upper()
            if section == "ruled" and code in ruled_rows:
                continue
            if not isinstance(row, dict) or not str(row.get("reason", "")).strip():
                problems.append(f"[{section}.{code}] needs a reason")
            if code in rows:
                problems.append(f"{code} is both in [country] and in [{section}]")
            for other, codes in held.items():
                if code in codes:
                    problems.append(f"{code} is both in [{other}] and in [{section}]")
            held.setdefault(section, {})[code] = dict(row) if isinstance(row, dict) else {}
    if problems:
        raise Level0Error(path, problems)
    return Level0Table(default=default, rows=rows, held=held)


# --------------------------------------------------------------------------- the readers

def _polygonal(geometry):
    """The polygonal part of a repaired geometry, or None."""
    import shapely
    from shapely.geometry import MultiPolygon, Polygon

    if geometry is None or geometry.is_empty:
        return None
    geometry = shapely.make_valid(geometry)
    if isinstance(geometry, (Polygon, MultiPolygon)):
        return geometry
    parts = [p for p in shapely.get_parts(geometry) if isinstance(p, (Polygon, MultiPolygon))]
    return shapely.union_all(parts) if parts else None


def _union(geometries):
    import shapely

    parts = [_polygonal(g) for g in geometries]
    parts = [p for p in parts if p is not None and not p.is_empty]
    if not parts:
        return None
    if len(parts) == 1:
        # The same rings as the union of one geometry, which on Spain's 660,000 vertices takes nine seconds.
        return parts[0] if len(shapely.get_parts(parts[0])) > 1 else shapely.get_parts(parts[0])[0]
    return _polygonal(shapely.union_all(parts))


def gadm_path(data_dir: Path, key: str) -> Path:
    return Path(data_dir) / f"gadm41_{key}.gpkg"


def gb_path(data_dir: Path, key: str) -> Path:
    from .boundaries import GEOBOUNDARIES_DIR

    return Path(data_dir) / GEOBOUNDARIES_DIR / f"geoBoundaries-{key}-ADM0.geojson"


def codab_dir(data_dir: Path) -> Path:
    return Path(data_dir).parent / "codab"


def overture_dir(data_dir: Path) -> Path:
    return Path(data_dir).parent / "overture"


def worldbank_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "worldbank"


def read_gadm(data_dir: Path, key: str):
    import pyogrio

    path = gadm_path(data_dir, key)
    if not path.exists():
        raise FileNotFoundError(f"no GADM file {path} for the level-0 outline")
    layers = [name for name, _ in pyogrio.list_layers(path)]
    layer = next((n for n in layers if n.upper() in ("ADM_ADM_0", "ADM_0")), None)
    if layer is None:
        raise LookupError(f"{path.name} has no ADM_ADM_0 layer")
    frame = pyogrio.read_dataframe(path, layer=layer)
    return _union(frame.to_crs("EPSG:4326").geometry.values)


def read_gb(data_dir: Path, key: str):
    import pyogrio

    path = gb_path(data_dir, key)
    if not path.exists():
        raise FileNotFoundError(f"no geoBoundaries ADM0 file {path} for the level-0 outline")
    frame = pyogrio.read_dataframe(path)
    return _union(frame.to_crs("EPSG:4326").geometry.values)


def cod_source(data_dir: Path) -> str:
    """The pinned COD-AB edition, as GDAL reads it in place; refused unless it is on disk whole."""
    from . import codab

    dest = codab_dir(data_dir)
    if not codab.is_present(dest):
        raise FileNotFoundError(f"no COD-AB edition {codab.EDITION} at {codab.path(dest)}")
    return codab.source(dest)


def read_cod(data_dir: Path, key: str):
    import pyogrio

    source = cod_source(data_dir)
    if not (key.isalpha() and len(key) == 3):
        raise ValueError(f"COD-AB is keyed on an alpha-3 code, not {key!r}")
    pyogrio.set_gdal_config_options({"OGR_ORGANIZE_POLYGONS": "ONLY_CCW"})
    frame = pyogrio.read_dataframe(source, layer="admin0", where=f"iso3 = '{key.upper()}'")
    return _union(frame.to_crs("EPSG:4326").geometry.values) if len(frame) else None


def _ovt_rows(data_dir: Path, key: str) -> list[bytes]:
    """The stored WKB of a country's Overture outline rows (subtype `country` or `dependency`, `is_land`), in
    `division_id` order: one read for the outline (:func:`read_ovt`) and its key (:func:`edition`)."""
    import duckdb

    from . import overture

    root = overture_dir(data_dir)
    if not list((root / overture.prefix()).glob("type=division_area/*.parquet")):
        raise FileNotFoundError(f"no Overture mirror at {root}; `uv run python -m src.overture --pull`")
    if not (key.isalpha() and len(key) == 2):
        raise ValueError(f"Overture is keyed on an alpha-2 code, not {key!r}")
    area = overture.parquet_glob("division_area", root)
    con = duckdb.connect()
    try:
        # The stored WKB, as `BoundaryStore.admin1_ovt` reads it: no spatial extension download.
        con.execute("SET enable_geoparquet_conversion = false")
        rows = con.execute(f"""SELECT geometry FROM read_parquet('{area}')
            WHERE country = ? AND subtype IN ('country', 'dependency') AND is_land
            ORDER BY division_id""", [key.upper()]).fetchall()
    finally:
        con.close()
    return [bytes(r[0]) for r in rows]


def read_ovt(data_dir: Path, key: str):
    from shapely import wkb

    return _union([wkb.loads(blob) for blob in _ovt_rows(data_dir, key)])


# How a key holds an Overture outline (`edition`): the rows read, never the release (ruled 2026-10-22 by Jens
# Nordmark (@nordmarj)). In the `ovt` edition only, so a change here moves the cards of `ovt` rows and no other.
OVT_EDITION_VERSION = 1
_OVT_EDITIONS: dict[tuple[str, str], list] = {}


def _ovt_edition(data_dir: Path, key: str) -> dict:
    """The sha256 of each stored WKB :func:`read_ovt` unions, in its order - memoised for the process; a mirror
    or key that cannot be read is held as the error, so the key computes and the worker raises it."""
    memo = (str(overture_dir(data_dir).resolve()), key)
    if memo not in _OVT_EDITIONS:
        try:
            _OVT_EDITIONS[memo] = [hashlib.sha256(blob).hexdigest() for blob in _ovt_rows(data_dir, key)]
        except (FileNotFoundError, ValueError, OSError) as exc:
            _OVT_EDITIONS[memo] = ["unreadable", str(exc)]
    return {"content": OVT_EDITION_VERSION, "rows": _OVT_EDITIONS[memo]}


# The World Bank's admin 0 is one 60 MB file for the whole world, and an attribute filter scans all
# of it, so it is read once per process and filtered in memory: 23 cards and their neighbours come
# from it.
_WB_FRAMES: dict[str, object] = {}


def wb_path(data_dir: Path) -> Path:
    """The pinned World Bank admin 0 file; refused unless it is on disk at its pinned size."""
    from . import worldbank

    return worldbank._require(worldbank.ADMIN0, worldbank_dir(data_dir))


def read_wb(data_dir: Path, key: str):
    import pyogrio

    from . import worldbank

    path = wb_path(data_dir)
    frame = _WB_FRAMES.get(str(path))
    if frame is None:
        frame = pyogrio.read_dataframe(path, columns=["ISO_A3"]).to_crs("EPSG:4326")
        _WB_FRAMES[str(path)] = frame
    rows = frame[frame["ISO_A3"] == worldbank._iso3(key)]
    return _union(rows.geometry.values) if len(rows) else None


READERS = {"gadm": read_gadm, "gb": read_gb, "cod": read_cod, "ovt": read_ovt, "wb": read_wb}


def read(source: str, data_dir: Path, key: str):
    """One country's outline from ``source``, repaired and polygonal, in lon/lat. Raises when the
    key finds nothing, so a listed card never falls back to Natural Earth unannounced."""
    if source not in READERS:
        raise ValueError(f"no level-0 reader for {source!r}")
    geometry = READERS[source](Path(data_dir), key)
    if geometry is None or geometry.is_empty:
        raise LookupError(f"{source} draws nothing for key {key!r}")
    return geometry


# --------------------------------------------------------------------------- the world around it

# Bump when `neighbours`, `gap_fills` or how `BoundaryStore.context` applies them changes what a
# listed card draws. It is in the data key of exactly the listed countries' cards
# (`datastamp.level0_component`), never in `RENDER_ALGORITHM_VERSION`, which reaches every map.
LEVEL0_ALGORITHM_VERSION = 1
# How far a neighbour's share of the gap is grown before it is joined to the neighbour's row, in
# degrees (about 10 cm). Natural Earth's rows do not share vertices exactly, so a share cut from the
# card's old outline met its neighbour's row along a seam a few nanometres open, and the renderer
# drew that seam as a border line inside Sint Maarten on Saint Martin's panel.
SEAM_DEG = 1e-6


def neighbour_key(source: str, iso3: str, alpha2: str = "") -> str:
    """The key a neighbour ``iso3`` is read under in ``source`` - the same joins as the card's own."""
    if source == "gadm":
        from .boundaries import GADM_CODE_ALIASES

        return GADM_CODE_ALIASES.get(iso3, iso3)
    if source == "ovt":
        return alpha2
    return iso3


def folds(world, old, new) -> list[str]:
    """Rows of the world layer holding at least half of the old or the new outline: the sovereign a
    territory is folded into (France around Reunion), whose row must lose the card's ground."""
    import shapely

    out = []
    for code, geometry in zip(world.index, world.geometry.values):
        if geometry is None or geometry.is_empty:
            continue
        geometry = shapely.make_valid(geometry)
        for own in (old, new):
            if own is not None and own.area and geometry.intersects(own) \
                    and geometry.intersection(own).area >= 0.5 * own.area:
                out.append(str(code))
                break
    return sorted(set(out))


def neighbours(world, old) -> list[str]:
    """Rows of the world layer that share ground or a border with Natural Earth's old outline and
    are not a fold: the countries whose hole in Natural Earth is shaped like the old outline."""
    import shapely

    fold = set(folds(world, old, None))
    near = world[world.geometry.intersects(old)]
    return sorted(str(c) for c in near.index if str(c) not in fold
                  and not shapely.make_valid(near.loc[c].geometry).intersection(old).is_empty)


def gap_fills(gap, candidates, outline_for) -> dict[str, object]:
    """Who owns each part of ``gap``, the ground Natural Earth drew as the card's and its new
    source does not: ``{neighbour: its share}``.

    ``outline_for(neighbour, stage)`` gives a neighbour's outline, or None: stage 0 is the card's
    own source, stage 1 GADM. **The card's own source first**, so the border between the card and
    its neighbour is one dataset's and meets without a sliver; **GADM for what that leaves**,
    because some sources draw a neighbour simplified - geoBoundaries' France is a few straight lines
    past Monaco, and would leave Beausoleil white; **what neither claims is water**, which is what
    both of them say it is - the sea along Gibraltar's east face, which Natural Earth drew as land.
    Never by nearness: a coastal gap touching a neighbour would hand it a band of sea.
    """
    import shapely

    fills: dict[str, object] = {}
    remaining = _polygonal(gap)
    for stage in (0, 1):
        for code in candidates:
            if remaining is None or remaining.is_empty:
                return fills
            outline = outline_for(code, stage)
            if outline is None or outline.is_empty:
                continue
            outline = shapely.clip_by_rect(outline, *remaining.bounds)
            piece = _polygonal(remaining.intersection(outline))
            if piece is None or piece.is_empty or piece.area == 0:
                continue
            fills[code] = _union([fills.get(code), piece])
            remaining = _polygonal(remaining.difference(piece))
    return fills


def attribution(source: str, iso3: str) -> str:
    """The credit of the dataset that draws one country card's outline; geoBoundaries' and GADM's name the
    file's own terms."""
    from . import boundaries, codab, worldbank

    if source == "gb":
        return boundaries.geoboundaries_attribution(iso3, 0)
    if source == "gadm":
        return boundaries.gadm_attribution(iso3)
    return {
        "ne": boundaries.NE_ATTRIBUTION,
        "cod": codab.ATTRIBUTION,
        "ovt": boundaries.OVERTURE_ATTRIBUTION,
        "wb": worldbank.ATTRIBUTION,
    }[source]


def edition(source: str, data_dir: Path, key: str) -> dict:
    """What stands in for the source's data in a cache key: the pin where the publisher gives one,
    else the one file's ``size:mtime`` - `datastamp`'s idiom - and for Overture the outline's rows as read,
    since a release is no promise that a country's outline moved (ruled 2026-10-22)."""
    from . import datastamp

    data_dir = Path(data_dir)
    if source == "gadm":
        return {"file": datastamp.file_stamp(gadm_path(data_dir, key)), "layer": "ADM_ADM_0"}
    if source == "gb":
        return {"file": datastamp.file_stamp(gb_path(data_dir, key))}
    if source == "cod":
        from . import codab

        return {"edition": codab.EDITION, "size": datastamp.file_stamp(codab.path(codab_dir(data_dir))).split(":")[0]}
    if source == "ovt":
        # The rows read, never the release (ruled 2026-10-22): a release moves only the outlines it redrew.
        return _ovt_edition(data_dir, key)
    if source == "wb":
        from . import worldbank

        name = worldbank.ADMIN0
        return {"version": worldbank.VERSION, "edition": worldbank.EDITION,
                "sha256": worldbank.FILES[name][2],
                "size": datastamp.file_stamp(worldbank.path(name, worldbank_dir(data_dir))).split(":")[0]}
    raise ValueError(f"no level-0 source {source!r}")
