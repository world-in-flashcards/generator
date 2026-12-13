"""Do the boundary datasets draw the same first-level units? Compared on geometry, pairwise.

A matching count proves little: GADM still has Cuba's pre-2011 La Habana province, and the
old and new sets both number 16. So every country's first level is compared as shapes, in every
pair of the datasets held locally - GADM 4.1, Natural Earth admin-1, geoBoundaries (gbOpen, the
countries on disk) and Overture Maps (the pinned mirror) - and the deck's own source is judged by
how many of the others agree with each of its units.

**How two units are called the same.** Both layers are projected equal-area, and a unit's shares
are taken against the part of it the other layer covers at all, so a coastline drawn in more or
less detail is not a disagreement. For every unit, the share of its area inside each unit of the
other layer is measured; two units
are **the same** when each is the other's best match and both shares are at least
:data:`SAME_AT`. Anything else is reported as what it is: **redrawn** when each is still the
other's best match and both shares reach :data:`REDRAWN_AT` - one unit, its border drawn
differently; a unit **split** across several of the other layer's (at least two parts over
:data:`PART_AT`); or **unmatched**.

The redrawn verdict exists because a world run needs it: GADM's Turkish, Russian and
Moldovan units are the same provinces as everyone else's, at shares of 0.8 to 0.9, because GADM's
lines are generalised - while geoBoundaries and Overture, both traced from OpenStreetMap, agree at
1.00. Counting those as disagreements would report precision as staleness. **Redrawn is not "fine"**,
though: Cuba's Pinar del Río lost three municipalities to Artemisa in 2011 and GADM's still holds
them - a share of 0.81, redrawn. The shares are in the report to be read.

A disagreement is evidence, not a verdict: two datasets can agree on a stale set, and a different
tier is a disagreement by design (Slovenia's 12 statistical regions against Overture's 212
municipalities). The report is for a person.

**Six datasets**: besides those four, COD-AB (`cod`, OCHA's P-coded edition) and
the **World Bank Official Boundaries** (`wb`, version 3 of 2026-09-10, `src/worldbank.py`) - an
independently maintained admin 1, read under the Bank's `ISO_A3` exactly as
published: Spain's units include Ceuta and Melilla, the United Kingdom's the Sovereign Base Areas,
Australia's Ashmore and Cartier, and the French overseas departments sit under their own codes
(`REU`, `GUF`...) as our cards do. Its `ADM1CD_c` (`UKR001`) is the Bank's SALB-style code, never ISO
3166-2, so like COD-AB it is a counterpart and never a source of a join key. Land the Bank assigns
to nobody - its 24 Non-Determined Legal Status Areas - is in no country's admin 1 at all;
:func:`ndlsa_overlaps` compares those polygons with our cards (``--ndlsa``).

**A dataset with no row says why.** Every dataset not in a country's `datasets` is in its `missing`,
with a reason and the detail behind it, because "the source draws nothing here" and "reading it
raised" are different facts, and without a reason both would leave the same trace - none.

    uv run python -m src.agreement --jobs 8                # every country
    uv run python -m src.agreement CUB KEN --jobs 2        # some
    uv run python -m src.agreement --ndlsa                 # the Bank's unassigned land against our cards
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import time
import tomllib
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from . import datasets

SAME_AT = 0.90       # both units at least this much inside each other: the same unit
REDRAWN_AT = 0.75    # each other's best match at least this much: the same unit, bordered differently
PART_AT = 0.10       # a share this large counts as a real part of a split
SIMPLIFY_M = 250.0   # metres; enough to make overlays fast, far below any border that matters
MIN_PART_M2 = 500_000.0  # islets under half a square kilometre are dropped before comparing
DATASETS = ("gadm", "ne", "gb", "ovt", "cod", "wb")
REPORT = "agreement.json"
SUMMARY = "agreement.tsv"
NDLSA_REPORT = "ndlsa.json"
NDLSA_MIN_KM2 = 1.0  # an overlap smaller than this is a border drawn a few metres apart, not a holding


def report_name(name: str, overture_release: str | None = None) -> str:
    """The report file a run against ``overture_release`` writes: ``name`` itself for the pinned release.

    Any other release is a **side-by-side measurement**: its reports go beside the
    pinned ones as ``<stem>_ovt<release><suffix>`` - ``agreement_ovt2026-09-23.0.json`` - and never
    under a name the build, ``unitcodes`` or ``keys`` reads, so the ISO fields on the cards cannot
    move until the pin itself does. One name rule for agreement, connections and the crosswalk.
    """
    from . import overture

    if overture_release in (None, overture.RELEASE):
        return name
    stem, dot, suffix = name.rpartition(".")
    return f"{stem}_ovt{overture_release}{dot}{suffix}"


def _release(overture_release: str | None) -> dict:
    """The keyword a reader or stamp takes for a side release - none at all for the pinned one, so the
    default path calls :func:`_read`, :func:`_load` and :func:`edition` exactly as it always did."""
    return {"overture_release": overture_release} if overture_release else {}

# The datasets that say, per unit, what the unit *is*. geoBoundaries records its tier's local
# name once per country rather than per feature, and COD-AB carries P-codes and names only - the
# reason `src/iso3166_2.py` exists - so neither has a type to store. They get no key at all rather
# than an empty one, which keeps "this dataset has no type" apart from "its type is blank here".
TYPED = ("gadm", "ne", "ovt")

# Why a dataset has no row in a country's comparison. A dataset that *has nothing here* and a
# dataset that *raised* would otherwise leave the same trace - none at all - and a geometry that fails
# preparation (Canada's Overture rows) would drop the dataset without a word. Every dataset not in
# `datasets` carries one of these in `missing`, so the report says which it was.
ABSENT = "absent"            # the source draws no first-level units for this country
NOT_ON_DISK = "not-on-disk"  # the file it would be read from is not in data/
UNREADABLE = "unreadable"    # reading it raised
UNPREPARED = "unprepared"    # it read, but its geometry could not be made comparable
ONE_UNIT = "one-unit"        # a first level of one unit is the country itself; nothing to compare
FAILURES = (UNREADABLE, UNPREPARED)  # the reasons that are this tool's problem rather than the data's


@dataclass(frozen=True)
class PairResult:
    a: str
    b: str
    n_a: int
    n_b: int
    same: int
    redrawn: int
    a_split: int
    b_split: int
    # per unit of a: (unit, best unit of b, share of a inside it, share of that b inside a)
    units: list


_STORES: dict = {}
_NE: dict = {}


def _store(data_dir: Path):
    """One store per worker process: its GADM and Natural Earth tables are cached inside it."""
    from .boundaries import BoundaryStore

    if data_dir not in _STORES:
        _STORES[data_dir] = BoundaryStore(data_dir, allow_download=False)
    return _STORES[data_dir]


def _ne_admin1(data_dir: Path):
    """Natural Earth's admin-1 layer as shipped - every row, `~` placeholder codes included."""
    from .boundaries import NE_ADMIN1_MIRROR, NE_ADMIN1_URL

    if data_dir not in _NE:
        _NE[data_dir] = _store(data_dir)._read_ne_shapefile("ne_10m_admin_1_states_provinces",
                                                             NE_ADMIN1_URL, NE_ADMIN1_MIRROR)
    return _NE[data_dir]


def _polygonal(geometry):
    """Only the polygon parts: clipping and repair leave lines and points an overlay refuses."""
    from shapely import get_parts
    from shapely.geometry import MultiPolygon, Polygon

    parts = []
    for part in get_parts(geometry):
        if isinstance(part, Polygon):
            parts.append(part)
        elif isinstance(part, MultiPolygon):
            parts.extend(part.geoms)
        elif part.geom_type == "GeometryCollection":
            sub = _polygonal(part)
            if not sub.is_empty:
                parts.extend(getattr(sub, "geoms", [sub]))
    return MultiPolygon(parts) if parts else Polygon()


def _column(frame, name: str) -> list[str]:
    """A text column as shipped, or blanks where the dataset lacks it - never a KeyError."""
    from .boundaries import _text

    if name not in frame.columns:
        return [""] * len(frame)
    return [_text(v) for v in frame[name]]


def _read(dataset: str, iso3: str, data_dir: Path, overture_release: str | None = None):
    """One dataset's first level for a country, as (unit id, name, geometry) in EPSG:4326.

    The datasets in :data:`TYPED` also give each unit's **type word as shipped** - `type`, and
    `type_local` where the dataset carries the local-language word too. Raw, not cleaned: GADM's
    32-character truncation and Natural Earth's pipe-separated alternatives are evidence about the
    source, and :func:`unit_types` records what the repairs make of them beside it.

    Drawing nothing here is a `LookupError` saying what was looked for; nothing is swallowed, because
    a swallowed exception is indistinguishable from an empty layer. :func:`_load` classifies both.
    ``overture_release`` is the Overture release read, the pinned one by default.
    """
    import geopandas as gpd

    store = _store(data_dir)
    if dataset == "gadm":
        frame = store.adm1(iso3)
        return gpd.GeoDataFrame({"unit": frame["GID_1"].astype(str), "name": frame["NAME_1"].astype(str),
                                 "type": _column(frame, "ENGTYPE_1"),
                                 "type_local": _column(frame, "TYPE_1")},
                                geometry=frame.geometry.values, crs=frame.crs)
    if dataset == "ne":
        raw = _ne_admin1(data_dir)
        frame = raw[raw["adm0_a3"] == iso3]
        if frame.empty:
            raise LookupError(f"no admin-1 row with adm0_a3 {iso3} in Natural Earth")
        unit = frame["iso_3166_2"].astype(str).where(~frame["iso_3166_2"].astype(str).str.contains("~"),
                                                      frame["adm1_code"].astype(str))
        return gpd.GeoDataFrame({"unit": unit, "name": frame["name"].astype(str),
                                 "type": _column(frame, "type_en"),
                                 "type_local": _column(frame, "type")},
                                geometry=frame.geometry.values, crs=frame.crs)
    if dataset == "gb":
        import pyogrio

        path = data_dir / "geoboundaries" / f"geoBoundaries-{iso3}-ADM1.geojson"
        if not path.exists():
            raise LookupError(f"no {path.name} in {path.parent}")
        pyogrio.set_gdal_config_options({"OGR_GEOJSON_MAX_OBJ_SIZE": "0"})
        frame = gpd.read_file(path, engine="pyogrio")
        unit = frame["shapeISO"].fillna("").astype(str)
        unit = unit.where(unit.str.len() > 2, frame["shapeID"].astype(str))
        return gpd.GeoDataFrame({"unit": unit, "name": frame["shapeName"].astype(str)},
                                geometry=frame.geometry.values, crs=frame.crs)
    if dataset == "ovt":
        return _read_overture(iso3, data_dir, store, overture_release)
    if dataset == "cod":
        from . import codab

        frame = codab.read_admin1(iso3, data_dir.parent / "codab")
        if frame.empty:
            raise LookupError(f"COD-AB {codab.EDITION} holds no first-level units for {iso3}")
        return gpd.GeoDataFrame({"unit": frame["pcode"], "name": frame["name_en"]},
                                geometry=frame.geometry.values, crs=frame.crs)
    if dataset == "wb":
        from . import worldbank

        # Read under the Bank's ISO_A3 as published (our `KOS` is its `XKX`). A missing mirror is the
        # reader's FileNotFoundError, which `_load` files as not-on-disk.
        frame = worldbank.read_admin1(iso3, data_dir / "worldbank")
        if frame.empty:
            raise LookupError(f"World Bank Official Boundaries version {worldbank.VERSION} hold no admin-1 "
                              f"unit with ISO_A3 {worldbank.CODE_ALIASES.get(iso3, iso3)}")
        return gpd.GeoDataFrame({"unit": frame["code"], "name": frame["name"]},
                                geometry=frame.geometry.values, crs=frame.crs)
    return None


def _problem(reason: str, detail) -> dict:
    """One line of `missing`: why a dataset has no row, and enough to act on it."""
    if isinstance(detail, BaseException):
        detail = f"{type(detail).__name__}: {str(detail)[:200]}"
    return {"reason": reason, "detail": detail}


def _load(dataset: str, iso3: str, data_dir: Path, overture_release: str | None = None):
    """`(frame, problem)` - the dataset's first level, or `None` and why there is none.

    The reasons are told apart because they mean different things: Anguilla has no Overture
    division areas at all, while Canada's read fine and broke on the way into the comparison. Without
    a reason both would come out as a dataset missing from the country's row, with nothing said anywhere.
    """
    try:
        frame = _read(dataset, iso3, data_dir, **_release(overture_release))
    except FileNotFoundError as exc:
        return None, _problem(NOT_ON_DISK, exc)
    except LookupError as exc:  # every store says "no X for ISO3" this way
        return None, _problem(ABSENT, exc)
    except Exception as exc:  # noqa: BLE001 - recorded verbatim rather than swallowed
        return None, _problem(UNREADABLE, exc)
    if frame is None or len(frame) == 0:
        return None, _problem(ABSENT, "the dataset draws no first-level units for this country")
    return frame, None


def unit_types(dataset: str, frame, units=None) -> dict[str, dict]:
    """``unit -> what its dataset says it is``, for the datasets in :data:`TYPED`.

    Each entry holds ``type``, the English type word **as shipped**, and where they apply:

    - ``type_local`` - the dataset's local-language word (GADM's `TYPE_1`, Natural Earth's `type`);
    - ``type_repaired`` - what the loader's repair makes of it, only where the repair changed more
      than case and quoting. GADM truncates at 32 characters and misspells four types
      (`GADM_TRUNCATIONS`, `GADM_TYPE_SPELLING`); the repair lives where it always has, and the
      defect is recorded here beside it, because it is evidence about the source;
    - ``type_variants`` - every distinct word, where several rows share one unit id and disagree.
      Natural Earth's rows are dissolved by code, and the stored name is the first row's.

    A blank type is stored as ``""``: the dataset has the column and says nothing for this unit,
    which is a different fact from a dataset with no column at all.
    """
    from .boundaries import _category, gadm_type

    if dataset not in TYPED or "type" not in frame.columns:
        return {}
    has_local = "type_local" in frame.columns
    out: dict[str, dict] = {}
    for unit, group in frame.groupby("unit", sort=True):
        unit = str(unit)
        if units is not None and unit not in units:
            continue
        raws = [str(v or "") for v in group["type"]]
        entry = {"type": raws[0]}
        if has_local and group["type_local"].iloc[0]:
            entry["type_local"] = str(group["type_local"].iloc[0])
        if dataset == "gadm" and raws[0]:
            repaired = gadm_type(raws[0])
            if repaired != _category(raws[0]):
                entry["type_repaired"] = repaired
        distinct = sorted(set(raws))
        if len(distinct) > 1:
            entry["type_variants"] = distinct
        out[unit] = entry
    return out


def edition(dataset: str, iso3: str, data_dir: Path, overture_release: str | None = None) -> dict:
    """Which edition of ``dataset`` a comparison of ``iso3`` read.

    The pinned edition where the project pins one; otherwise a stamp of the file actually read, in
    `src/datastamp.py`'s idiom - a hash for Natural Earth's 15 MB layer, `size:mtime` for the
    per-country files it would be absurd to read whole. **Per country**, because GADM and
    geoBoundaries are one file each: a single global stamp would force a 75-minute world rerun over
    one re-pulled country. **Overture is stamped by the rows read** (`ovt_edition`), never by its release
    (ruled 2026-10-22 by Jens Nordmark (@nordmarj)), so a new release reports stale only the countries whose
    regions it changed.
    """
    from . import datastamp
    from .boundaries import GADM_CODE_ALIASES

    data_dir = datasets.resolve(data_dir)
    if dataset == "gadm":
        alias = GADM_CODE_ALIASES.get(iso3, iso3)
        # With the repairs that redraw this country's ground (`datastamp.gadm_repairs`: GADM_MISFILED_GROUND,
        # GADM_CARVED and its version, GADM_GROUND_MOVED), sliced: a country none touches is stamped exactly
        # as before, and a comparison made before a repair reads as stale.
        return {"version": "4.1", "file": datastamp.file_stamp(data_dir / f"gadm41_{alias}.gpkg"),
                **datastamp.gadm_repairs(iso3, data_dir.parent / "overture", data_dir)}
    if dataset == "ne":
        return {"file": datastamp.file_digest(data_dir / "ne_10m_admin_1_states_provinces.zip")}
    if dataset == "gb":
        return {"file": datastamp.file_stamp(data_dir / "geoboundaries" / f"geoBoundaries-{iso3}-ADM1.geojson")}
    if dataset == "ovt":
        return ovt_edition(iso3, data_dir, overture_release)
    if dataset == "cod":
        from . import codab

        return {"edition": codab.EDITION, "size": datastamp._size(codab.path(data_dir.parent / "codab"))}
    if dataset == "wb":
        from . import worldbank

        # The pin, not the file: `worldbank.pull` refuses a file whose hash moved, so a new version
        # can only arrive by changing these constants - which is what makes a stored stamp stale.
        return {"version": worldbank.VERSION, "edition": worldbank.EDITION,
                "sha256": worldbank.FILES[worldbank.ADMIN1][2]}
    return {}


# How the `ovt` edition holds Overture: the rows a comparison reads, never the release (ruled 2026-10-22 by Jens
# Nordmark (@nordmarj)). Bump when `ovt_edition` changes what it hashes.
OVT_EDITION_VERSION = 1
_OVT_DIGESTS: dict[tuple[str, str], object] = {}


def _overture_alpha2(iso3: str) -> str | None:
    """The alpha-2 Overture is keyed on, as `_read_overture` resolves it."""
    import pycountry

    found = pycountry.countries.get(alpha_3=iso3)
    return "XK" if iso3 == "KOS" else (found.alpha_2 if found else None)


def _overture_world_digests(mirror: Path, release: str) -> dict[str, str]:
    """``alpha-2 -> digest`` of the rows `_read_overture` reads for each country - its unit key, name, type word
    and the sha256 of the stored WKB - in one pass over the mirror (about 8 s), sorted per country."""
    import duckdb

    from . import overture

    con = duckdb.connect()
    try:
        con.execute("SET enable_geoparquet_conversion = false")
        rows = con.execute(f"""
            SELECT a.country, coalesce(a.region, a.division_id), coalesce(d.names.common['en'], d.names."primary"),
                   d.local_type['en'], sha256(a.geometry)
            FROM read_parquet('{overture.parquet_glob('division_area', mirror, release)}') a
            JOIN read_parquet('{overture.parquet_glob('division', mirror, release)}') d ON d.id = a.division_id
            WHERE a.subtype = 'region' AND a.is_land""").fetchall()
    finally:
        con.close()
    by_country: dict[str, list] = {}
    for country, unit, name, kind, digest in rows:
        by_country.setdefault(str(country), []).append([str(unit), name or "", (kind or "").strip(), str(digest)])
    return {country: hashlib.sha256(json.dumps(sorted(entries), separators=(",", ":")).encode("utf-8")).hexdigest()[:16]
            for country, entries in by_country.items()}


def ovt_edition(iso3: str, data_dir: Path, overture_release: str | None = None) -> dict:
    """The `ovt` edition of ``iso3``: the digest of the rows `_read_overture` reads for it (`OVT_EDITION_VERSION`),
    from the pinned release or ``overture_release``. The whole mirror is digested once per process; a country
    with no rows digests as ``none``, a mirror that cannot be read as the error."""
    from . import overture

    mirror = Path(data_dir).parent / "overture"
    release = overture_release or overture.RELEASE
    memo = (str(mirror.resolve()), release)
    if memo not in _OVT_DIGESTS:
        try:
            _OVT_DIGESTS[memo] = _overture_world_digests(mirror, release)
        except Exception as exc:  # duckdb raises its own IOException where the mirror is absent
            _OVT_DIGESTS[memo] = f"unreadable: {type(exc).__name__}"
    table = _OVT_DIGESTS[memo]
    if isinstance(table, str):
        return {"content": OVT_EDITION_VERSION, "rows": table}
    alpha2 = _overture_alpha2(iso3)
    return {"content": OVT_EDITION_VERSION, "rows": table.get(alpha2, "none") if alpha2 else "no alpha-2"}


# The two kinds of stamp a stored result can carry, and what each one vouches for. They are kept
# apart deliberately: an attribute pass reads type words and must never stamp the geometry, or a
# report whose overlays were computed on older files would claim to have been computed on today's.
STAMPS = {"editions": "the geometry was compared", "type_editions": "the type words were read"}


def stale_editions(results: list[dict], data_dir: Path, overture_release: str | None = None) -> list[dict]:
    """Every stored edition that no longer matches what is on disk.

    A **report, never a refusal**: a stale correspondence is still the best answer available until
    the country is recomputed. A result with no stamp at all was written before stamps existed,
    which means "compared before editions were recorded" - not "unchanged" - and is not listed.
    """
    out = []
    for result in results:
        iso3 = result.get("iso3")
        for key, meaning in STAMPS.items():
            for dataset, stored in sorted((result.get(key) or {}).items()):
                now = edition(dataset, iso3, data_dir, **_release(overture_release))
                if stored != now:
                    out.append({"iso3": iso3, "stamp": key, "meaning": meaning, "dataset": dataset,
                                "stored": stored, "now": now})
    return out


def configured_sources(path: Path = Path("subdivision_sources.toml")):
    """``iso3 -> deck source`` by the rule a geometry run writes into `deck_source`.

    One function for both the writer and the check, so the two cannot disagree. A `BoundaryStore`
    built bare, without config.toml's subdivision arguments, reads every country as the default
    `gadm`: asked instead, it reported 54 countries stale that were not. And even a store built
    from config answers differently for a country in `no_subdivisions`, which the run writes as
    `-`: two rules make a mismatch of their own.
    """
    conf = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    refused = set(conf.get("no_subdivisions", ()))
    table = conf.get("country", {})
    default = conf.get("default", "gadm")
    return lambda iso3: "-" if iso3 in refused else table.get(iso3, default)


def unstamped(results: list[dict]) -> list[str]:
    """Countries compared before `editions` existed: the key is **absent**, not merely empty.

    A country with no dataset rows at all - Aruba, the Vatican, the uninhabited rocks - is compared
    and stamped with an empty `{}`, because there was nothing to stamp. Counting that as unstamped
    reported 26 countries as never recorded on 2026-09-19 when all 26 had been.
    """
    return [r["iso3"] for r in results if "error" not in r and "editions" not in r]


def stale_deck_sources(results: list[dict], source_of) -> list[tuple[str, str, str]]:
    """``(iso3, stored, configured)`` wherever the report's `deck_source` is not what the build uses.

    `deck_source` is frozen from `subdivision_sources.toml` when a country's geometry is compared,
    and re-pointing a country afterwards does not touch it - so on 2026-09-19 eight countries and
    144 units still named the dataset they had been drawn from before (Burkina Faso `gadm` where
    the build reads COD-AB). Anything reading "the dataset this card is drawn from" off the report
    reads the old one. ``source_of`` is `BoundaryStore.subdivision_source`, the build's own answer.
    """
    out = []
    for result in results:
        if "error" in result:
            continue
        configured = source_of(result["iso3"])
        if result.get("deck_source") != configured:
            out.append((result["iso3"], result.get("deck_source"), configured))
    return out


def attributes(iso3: str, data_dir: str, units: dict[str, list[str]]) -> dict:
    """The type words of one country's :data:`TYPED` datasets, read without touching geometry.

    ``units`` names, per dataset, the units the stored comparison holds - only those are recorded,
    so the type words line up exactly with the correspondences they will sit beside. Runs in a
    worker process.
    """
    data_dir = datasets.resolve(data_dir)
    types, stamps, missing = {}, {}, {}
    for dataset in TYPED:
        if dataset not in units:
            continue
        frame, problem = _load(dataset, iso3, data_dir)
        if problem is not None:
            missing[dataset] = problem
            continue
        types[dataset] = unit_types(dataset, frame, set(units[dataset]))
        stamps[dataset] = edition(dataset, iso3, data_dir)
    return {"iso3": iso3, "types": types, "type_editions": stamps, "missing": missing}


def _read_overture(iso3: str, data_dir: Path, store, release: str | None = None):
    """Overture's regions with a land area - coded or not, since here a shape is enough.

    ``release`` defaults to the pinned :data:`overture.RELEASE`; another one is read only for a
    side-by-side measurement (:func:`report_name`)."""
    import duckdb
    import geopandas as gpd
    from shapely import wkb

    from . import overture

    mirror = data_dir.parent / "overture"
    release = release or overture.RELEASE
    alpha2 = _overture_alpha2(iso3)
    if not alpha2:
        raise LookupError(f"no ISO 3166-1 alpha-2 code for {iso3}, which Overture is keyed on")
    con = duckdb.connect()
    con.execute("SET enable_geoparquet_conversion = false")
    rows = con.execute(f"""
        SELECT coalesce(a.region, a.division_id), coalesce(d.names.common['en'], d.names."primary"), a.geometry,
               d.local_type['en']
        FROM read_parquet('{overture.parquet_glob('division_area', mirror, release)}') a
        JOIN read_parquet('{overture.parquet_glob('division', mirror, release)}') d ON d.id = a.division_id
        WHERE a.country = ? AND a.subtype = 'region' AND a.is_land""", [alpha2]).fetchall()
    con.close()
    if not rows:
        raise LookupError(f"Overture {release} draws no land region areas for {alpha2}")
    return gpd.GeoDataFrame({"unit": [r[0] for r in rows], "name": [r[1] or "" for r in rows],
                             "type": [(r[3] or "").strip() for r in rows]},
                            geometry=[wkb.loads(bytes(r[2])) for r in rows], crs="EPSG:4326")


def _prepared(frame):
    """Equal-area, valid, simplified, one row per unit."""
    from shapely import make_valid, set_precision

    from .boundaries import EQUAL_AREA

    from shapely.geometry import MultiPolygon

    frame = frame.to_crs(EQUAL_AREA)

    def clean(geometry):
        # Simplify, then snap to a one-metre grid and repair: without the snap, two datasets'
        # nearly identical borders produce "non-noded intersection" failures inside the overlay.
        simplified = make_valid(geometry).simplify(SIMPLIFY_M)
        # Douglas-Peucker can fold a valid outline onto itself, and `set_precision` raises on the
        # result rather than repairing it, which would cost Canada its Overture row for the whole
        # dataset - Quebec alone, valid until simplified. Repairing only what the simplify
        # broke leaves every other geometry exactly as it was, and Quebec's area to the km2.
        if not simplified.is_valid:
            simplified = make_valid(simplified)
        shape = _polygonal(make_valid(set_precision(simplified, 1.0)))
        # Islets under MIN_PART_M2 barely move an area share but dominate the overlay's work:
        # Norway's coast alone is thousands of them.
        parts = [p for p in getattr(shape, "geoms", [shape]) if p.area >= MIN_PART_M2]
        return MultiPolygon(parts) if parts else shape

    frame["geometry"] = [clean(g) for g in frame.geometry]
    frame = frame[~frame.geometry.is_empty]
    if not frame["unit"].is_unique:
        frame = frame.dissolve(by="unit", as_index=False, aggfunc="first")
    return frame.reset_index(drop=True)


def compare(a_name: str, a, b_name: str, b) -> PairResult:
    """Shares of every unit of `a` inside every unit of `b`, on the land both layers cover.

    "The land both cover" is measured rather than built: a unit's shares are taken against the
    part of it the other layer covers at all - the sum of its overlaps - so a coastline drawn in
    more detail on one side is not a disagreement. Building the common footprint and clipping
    every unit to it gave the same answer at about 60 seconds a pair for Norway.
    """
    import geopandas as gpd
    import shapely

    a = a.reset_index(drop=True)
    b = b.reset_index(drop=True)
    joined = gpd.sjoin(a[["geometry"]], b[["geometry"]], predicate="intersects", how="inner")
    left, right = joined.index.to_numpy(), joined["index_right"].to_numpy()
    geoms_a, geoms_b = a.geometry.values[left], b.geometry.values[right]
    try:
        overlap = shapely.area(shapely.intersection(geoms_a, geoms_b))
    except shapely.errors.GEOSException:
        overlap = [shapely.area(shapely.intersection(shapely.make_valid(x), shapely.make_valid(y)))
                   for x, y in zip(geoms_a, geoms_b)]
    units_a, units_b = a["unit"].to_numpy(), b["unit"].to_numpy()
    shared: dict[tuple[str, str], float] = collections.defaultdict(float)
    for i, j, area in zip(left, right, overlap):
        if area > 0:
            shared[(units_a[i], units_b[j])] += float(area)
    covered_a: dict[str, float] = collections.defaultdict(float)
    covered_b: dict[str, float] = collections.defaultdict(float)
    for (ua, ub), area in shared.items():
        covered_a[ua] += area
        covered_b[ub] += area
    in_a: dict[str, list] = collections.defaultdict(list)
    in_b: dict[str, list] = collections.defaultdict(list)
    for (ua, ub), area in shared.items():
        in_a[ua].append((area / covered_a[ua], ub))
        in_b[ub].append((area / covered_b[ub], ua))
    best_a = {u: max(v) for u, v in in_a.items()}
    best_b = {u: max(v) for u, v in in_b.items()}
    units = []
    for ua in dict.fromkeys(units_a):
        share, ub = best_a.get(ua, (0.0, ""))
        back = best_b.get(ub, (0.0, ""))
        mutual = round(back[0], 3) if ub and back[1] == ua else 0.0
        parts = sum(1 for s, _ in in_a.get(ua, ()) if s >= PART_AT)
        # The verdict is taken from the share as *stored*, so a fresh run and `--revise` agree. From
        # the unrounded share, 0.8996 would come out `redrawn` here and `same` from the stored 0.9: ten
        # units flipped that way on the 2026-09-19 world run with nothing drawn differently, each row
        # reading `0.9, redrawn` - a verdict its own share contradicts.
        share = round(share, 3)
        units.append((ua, ub, share, mutual, unit_verdict(share, mutual, parts >= 2)))
    counts = collections.Counter(u[4] for u in units)
    b_split = sum(1 for ub, v in in_b.items()
                  if not (best_b[ub][0] >= SAME_AT) and sum(1 for s, _ in v if s >= PART_AT) >= 2)
    return PairResult(a_name, b_name, len(set(units_a)), len(set(units_b)), counts["same"], counts["redrawn"],
                      counts["split"], b_split, units)


def unit_verdict(share: float, mutual: float, several_parts: bool) -> str:
    """`share` of a unit inside its best match; `mutual` that match's share back, 0 if its best is another."""
    if share >= SAME_AT and mutual >= SAME_AT:
        return "same"
    if share >= REDRAWN_AT and mutual >= REDRAWN_AT:
        return "redrawn"
    return "split" if several_parts else "unmatched"


def deck_verdicts(pairs: list[dict], deck_source: str, units: list[str], names: dict[str, str]) -> list[dict]:
    """The deck source's units, each with which other datasets draw it the same, or redrawn."""
    others = [p for p in pairs if p.get("a") == deck_source and "units" in p]
    verdicts = []
    for unit in units:
        found = {p["b"]: next((u for u in p["units"] if u[0] == unit), None) for p in others}
        verdicts.append({"unit": unit, "name": names.get(unit, ""),
                         "confirmed_by": [b for b, u in found.items() if u and u[4] == "same"],
                         "redrawn_by": [b for b, u in found.items() if u and u[4] == "redrawn"],
                         "of": len(others), "detail": {b: list(u[1:]) for b, u in found.items() if u}})
    return verdicts


def revise(result: dict) -> dict:
    """Re-derive every verdict of a stored result from its stored shares, without re-reading geometry.

    A stored "split" keeps that fact (the parts are not stored) unless the new rules call it redrawn.
    """
    if "error" in result:
        return result
    for p in result["pairs"]:
        if "units" not in p:
            continue
        p["units"] = [[u[0], u[1], u[2], u[3], unit_verdict(u[2], u[3], u[4] == "split")] for u in p["units"]]
        counts = collections.Counter(u[4] for u in p["units"])
        p["same"], p["redrawn"], p["a_split"] = counts["same"], counts["redrawn"], counts["split"]
    if result["deck_source"] in result["names"]:
        result["deck_units"] = deck_verdicts(result["pairs"], result["deck_source"],
                                             [u["unit"] for u in result["deck_units"]],
                                             result["names"][result["deck_source"]])
    return result


def country(iso3: str, data_dir: str, deck_source: str, overture_release: str | None = None) -> dict:
    """Every pair of datasets for one country. Runs in a worker process.

    ``overture_release`` reads another Overture release than the pinned one, as ``ovt`` still: two
    releases of one dataset are one opinion, never two voters (see :func:`report_name`)."""
    started = time.time()
    data_dir = datasets.resolve(data_dir)
    frames, names, missing, types = {}, {}, {}, {}
    for dataset in DATASETS:
        frame, problem = _load(dataset, iso3, data_dir, **_release(overture_release))
        if problem is not None:
            missing[dataset] = problem
            continue
        # A "first level" of one unit is the country itself - geoBoundaries' Spain is a single
        # country-wide shape - and comparing it would only report every unit as a disagreement.
        if len(frame) < 2:
            missing[dataset] = _problem(ONE_UNIT, f"{len(frame)} unit: the country itself")
            continue
        try:
            prepared = _prepared(frame)
        except Exception as exc:  # noqa: BLE001 - one broken dataset must not lose the country,
            missing[dataset] = _problem(UNPREPARED, exc)  # but it is recorded here and printed
            continue
        if len(prepared) < 2:
            missing[dataset] = _problem(ONE_UNIT, f"{len(prepared)} unit after preparing {len(frame)} rows")
            continue
        frames[dataset] = prepared
        names[dataset] = dict(zip(prepared["unit"], prepared["name"]))
        if dataset in TYPED:  # from the rows as read, before the dissolve keeps only the first
            types[dataset] = unit_types(dataset, frame, set(names[dataset]))
    pairs = []
    present = [d for d in DATASETS if d in frames]
    for i, a in enumerate(present):
        for b in present[i + 1:]:
            try:
                for x, y in ((a, b), (b, a)):
                    pairs.append(compare(x, frames[x], y, frames[y]).__dict__)
            except Exception as exc:
                pairs.append({"a": a, "b": b, "error": f"{type(exc).__name__}: {str(exc)[:160]}"})
    verdicts = []
    if deck_source in frames:
        verdicts = deck_verdicts(pairs, deck_source, list(frames[deck_source]["unit"]), names[deck_source])
    return {"iso3": iso3, "deck_source": deck_source, "datasets": {d: len(frames[d]) for d in present},
            "missing": missing, "pairs": pairs, "deck_units": verdicts, "names": names,
            "types": types, "type_editions": {d: edition(d, iso3, data_dir, **_release(overture_release))
                                              for d in types},
            "editions": {d: edition(d, iso3, data_dir, **_release(overture_release)) for d in present},
            "seconds": round(time.time() - started, 1)}


def dissolve_suspects(results: list[dict], dissolved: dict[str, tuple[str, int]],
                      confirms_within: float = 0.1, finer_by: float = 1.5) -> list[dict]:
    """Countries where Natural Earth confirms the deck's tier only because rows were merged.

    The loader dissolves a Natural Earth code carried by several rows (`BoundaryStore._ne_dissolved`).
    Where those rows are parts of one unit that union is right; where they are a *finer tier*
    stamped with a parent's code, it rebuilds the parent - and a rebuilt parent that no longer
    exists reads here as a dataset agreeing with the deck. That way Madagascar's six provinces,
    abolished in 2009, pass this report with `confirmed_by_none = 0`.

    The signature, in counts alone: a dissolve happened; Natural Earth *after* it matches the deck's
    unit count; and its rows *before* it match some other dataset that draws substantially more units
    than the deck. Counts, not geometry, so it runs on a stored report in a second - and it is a
    flag for a person, never a switch, like the rest of this module.
    """
    rows_by_country: dict[str, int] = {}
    for country_code, rows in dissolved.values():
        rows_by_country[country_code] = rows_by_country.get(country_code, 0) + rows - 1
    out = []
    for record in results:
        counts = record.get("datasets") or {}
        deck_source = record.get("deck_source")
        merged = rows_by_country.get(record["iso3"], 0)
        if not merged or "ne" not in counts or deck_source not in counts:
            continue
        deck_n, after = counts[deck_source], counts["ne"]
        before = after + merged
        if abs(after - deck_n) > max(1, confirms_within * deck_n):
            continue                                    # Natural Earth does not confirm the deck anyway
        finer = {name: n for name, n in counts.items()
                 if name not in ("ne", deck_source)
                 and n >= finer_by * deck_n
                 and abs(before - n) <= max(1, confirms_within * n)}
        if finer:
            out.append({"iso3": record["iso3"], "deck_source": deck_source, "deck_units": deck_n,
                        "ne_dissolved": after, "ne_rows": before, "agrees_with_rows": finer})
    return sorted(out, key=lambda r: r["iso3"])


def opinion(results: list[dict], dataset: str) -> list[dict]:
    """What one dataset says about each country's deck units, beside what the others say.

    Per country with a deck source and ``dataset`` compared: how many deck units it draws `same`
    or `redrawn`; its own units no deck unit draws (by its pair against the deck source); the
    deck units **only it** holds among the other datasets (``alone``: it sides with the deck
    against the rest), and the deck units every other dataset holds and **it does not**
    (``against``). Read off the stored verdicts; no geometry.
    """
    out = []
    for r in results:
        if "error" in r or dataset not in (r.get("datasets") or {}) or r.get("deck_source") == dataset:
            continue
        deck = r.get("deck_units") or []
        if not deck:
            continue
        names = (r.get("names") or {}).get(dataset, {})
        holds = lambda u, d: d in u.get("confirmed_by", ()) or d in u.get("redrawn_by", ())
        others = [d for d in (r.get("datasets") or {}) if d not in (dataset, r["deck_source"])]
        alone, against = [], []
        for u in deck:
            mine = holds(u, dataset)
            theirs = [d for d in others if holds(u, d)]
            if mine and others and not theirs:
                alone.append(u["unit"])
            if not mine and others and len(theirs) == len(others):
                against.append(u["unit"])
        pair = next((p for p in r.get("pairs", []) if p.get("a") == dataset and p.get("b") == r["deck_source"]
                     and "units" in p), None)
        unmatched = [u[0] for u in (pair or {}).get("units", []) if u[4] not in ("same", "redrawn")]
        out.append({"iso3": r["iso3"], "deck_source": r["deck_source"], "deck_units": len(deck),
                    "units": len(names), "others": others,
                    "same": sum(1 for u in deck if dataset in u.get("confirmed_by", ())),
                    "redrawn": sum(1 for u in deck if dataset in u.get("redrawn_by", ())),
                    "deck_units_lacking": [u["unit"] for u in deck if not holds(u, dataset)],
                    "unmatched": [f"{u} {names.get(u, '')}".strip() for u in unmatched],
                    "alone": alone, "against": against})
    return out


def write_opinion(rows: list[dict], path: Path) -> None:
    """:func:`opinion` as one TSV row per country, lists space-separated."""
    import csv

    columns = ["iso3", "deck_source", "deck_units", "units", "same", "redrawn", "deck_units_lacking",
               "unmatched", "alone", "against", "others"]
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([" ; ".join(v) if isinstance(v, list) and c == "unmatched" else
                             (" ".join(v) if isinstance(v, list) else v)
                             for c, v in ((c, row[c]) for c in columns)])


def overlaps(areas, cards, min_km2: float = NDLSA_MIN_KM2) -> list[dict]:
    """For each row of ``areas``, every row of ``cards`` it overlaps, with both shares.

    Both frames carry ``unit`` and a geometry in any CRS; any other column of ``areas`` is copied
    into its entry. Areas are taken equal-area and **not simplified**, unlike :func:`compare`: the
    question is "whose card holds this ground", asked of a few dozen polygons, where a sliver of a
    few km2 can be the answer (Chumar, Kalapani). An entry is ``{"unit", ..., "km2", "in": [{"unit",
    "km2", "share", "back"}]}`` - ``share`` of the area inside that card, ``back`` of the card inside
    the area - largest first; an overlap under ``min_km2`` is a border drawn metres apart and left
    out, and ``uncovered`` is the share no card holds.
    """
    import geopandas as gpd
    import shapely

    from .boundaries import EQUAL_AREA

    a = areas.to_crs(EQUAL_AREA).reset_index(drop=True)
    b = cards.to_crs(EQUAL_AREA).reset_index(drop=True)
    a["geometry"] = shapely.make_valid(a.geometry.values)
    b["geometry"] = shapely.make_valid(b.geometry.values)
    joined = gpd.sjoin(a[["geometry"]], b[["geometry"]], predicate="intersects", how="left")
    extra = [c for c in a.columns if c not in ("unit", "geometry")]
    out = []
    for i, row in a.iterrows():
        area_m2 = float(row.geometry.area)
        found = []
        hits = joined.loc[[i], "index_right"].dropna().astype(int).tolist() if i in joined.index else []
        for j in hits:
            card = b.geometry.iloc[j]
            shared = float(shapely.area(shapely.intersection(row.geometry, card)))
            if shared / 1e6 < min_km2:
                continue
            found.append({"unit": str(b["unit"].iloc[j]), "km2": round(shared / 1e6, 1),
                          "share": round(shared / area_m2, 3) if area_m2 else 0.0,
                          "back": round(shared / float(card.area), 3) if card.area else 0.0})
        found.sort(key=lambda f: (-f["km2"], f["unit"]))
        held = sum(f["km2"] for f in found) * 1e6
        entry = {"unit": str(row["unit"]), **{c: row[c] for c in extra}, "km2": round(area_m2 / 1e6, 1),
                 "in": found, "uncovered": round(max(0.0, 1 - held / area_m2), 3) if area_m2 else 0.0}
        out.append(entry)
    return out


def _cards_frame(store, codes) -> tuple:
    """``(frame of unit, geometry in EPSG:4326, {code: why it could not be read})`` for our cards."""
    import geopandas as gpd

    units, geoms, failed = [], [], {}
    for code in codes:
        try:
            geometry = store.record(code).geometry
        except Exception as exc:  # noqa: BLE001 - recorded, never swallowed
            failed[code.value] = f"{type(exc).__name__}: {str(exc)[:160]}"
            continue
        if geometry is None or geometry.is_empty:
            failed[code.value] = "empty geometry"
            continue
        units.append(code.value)
        geoms.append(geometry)
    return gpd.GeoDataFrame({"unit": units}, geometry=geoms, crs="EPSG:4326"), failed


def ndlsa_report(store, wb_dir: Path, min_km2: float = NDLSA_MIN_KM2) -> dict:
    """The World Bank's unassigned land against our cards, and our unassigned cards against the Bank.

    - ``ndlsa``: each of the 24 Non-Determined Legal Status Areas, with every level-0 card and every
      level-1 card it overlaps - the level-1 cards of each country whose level-0 card it touches, or
      whose administration the Bank names (``SOV_ISO_A3``: India's and Pakistan's Kashmir).
    - ``cards_without_a_row``: each of our level-0 cards whose code has no admin-0 or NDLSA row of
      its own, with the Bank's rows it lies in - where the Bank assigns that ground (Crimea's
      cards are Ukraine's, Northern Cyprus is Cyprus's).
    - ``cards_on_ndlsa``: each level-0 card overlapping an NDLSA polygon, with every Bank row it
      lies in, so the share the Bank assigns to the card's own country is beside the share it does not.

    ``store`` is built with :meth:`BoundaryStore.from_config`: the cards are what the build draws.
    """
    from . import worldbank
    from .codes import Level, RegionCode

    bank = worldbank.read_admin0_all(wb_dir)
    ndlsa = bank[bank["status"] == worldbank.NDLSA_STATUS].reset_index(drop=True)
    level0 = sorted(store.level0_codes())
    cards0, failed = _cards_frame(store, [RegionCode(value=c, level=Level.COUNTRY, country=c) for c in level0])
    first = overlaps(ndlsa[["unit", "name", "iso3", "sovereign", "geometry"]], cards0, min_km2)
    touched = sorted({f["unit"] for e in first for f in e["in"]} | {s for s in ndlsa["sovereign"] if s})
    codes1 = []
    for iso3 in touched:
        try:
            codes1 += store.adm1_codes(iso3, store.subdivision_source(iso3))
        except (LookupError, FileNotFoundError) as exc:  # a card with no subdivision cards (CNM, KAS)
            failed[f"{iso3} level 1"] = f"{type(exc).__name__}: {str(exc)[:160]}"
    cards1, failed1 = _cards_frame(store, codes1)
    failed.update(failed1)
    second = {e["unit"]: e["in"] for e in overlaps(ndlsa[["unit", "geometry"]], cards1, min_km2)}
    for entry in first:
        entry["level0"] = entry.pop("in")
        entry["level1"] = second.get(entry["unit"], [])
    own = {worldbank.CODE_ALIASES.get(c, c) for c in bank["iso3"] if c}
    own |= {k for k, v in worldbank.CODE_ALIASES.items() if v in own}
    lacking = cards0[~cards0["unit"].isin(own)]
    on_ndlsa = cards0[cards0["unit"].isin(sorted({f["unit"] for e in first for f in e["level0"]}))]
    keep = bank[["unit", "iso3", "name", "status", "sovereign", "geometry"]]
    return {"edition": {"version": worldbank.VERSION, "edition": worldbank.EDITION},
            "min_km2": min_km2,
            "ndlsa": first,
            "cards_without_a_row": overlaps(lacking, keep, min_km2),
            "cards_on_ndlsa": overlaps(on_ndlsa, keep, min_km2),
            "failed": failed}


def _ndlsa_main(args) -> int:
    from .boundaries import BoundaryStore
    from .config import RunConfig

    store = BoundaryStore.from_config(RunConfig.load(args.config), allow_download=False)
    report = ndlsa_report(store, args.data / "worldbank")
    out = args.reports / NDLSA_REPORT
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    for entry in report["ndlsa"]:
        cards = ", ".join(f"{f['unit']} {f['share']:.3f}" for f in entry["level0"]) or "no card"
        print(f"  {entry['unit']:<52} {entry['km2']:>10,.0f} km2  {cards}")
    if report["failed"]:
        print(f"{len(report['failed'])} card(s) could not be read: " + ", ".join(sorted(report["failed"])))
    print(f"wrote {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="agreement", description=__doc__.split("\n")[0])
    ap.add_argument("countries", nargs="*", help="ISO3 codes; default every level-0 unit")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--data", type=datasets.resolve, default=datasets.path("boundaries"))
    ap.add_argument("--reports", type=datasets.resolve, default=Path("reports"))
    ap.add_argument("--sources", type=datasets.resolve, default=Path("subdivision_sources.toml"))
    ap.add_argument("--dissolve-check", action="store_true",
                    help="flag countries whose tier Natural Earth confirms only because the loader "
                         "dissolved several rows into one code; reads the stored report, no geometry")
    ap.add_argument("--revise", action="store_true",
                    help="re-derive the verdicts in an existing report from its stored shares; no geometry is read")
    ap.add_argument("--attributes", action="store_true",
                    help="read each unit's type word into the existing report; no geometry is compared, "
                         "and the geometry's own editions are left exactly as they are")
    ap.add_argument("--ndlsa", action="store_true",
                    help="the World Bank's Non-Determined Legal Status Areas against our level-0 and level-1 "
                         f"cards, and our cards with no Bank row against its admin 0; writes reports/{NDLSA_REPORT}")
    ap.add_argument("--config", type=datasets.resolve, default=Path("config.toml"),
                    help="the run config the cards are drawn under (--ndlsa only)")
    ap.add_argument("--opinion", metavar="DATASET",
                    help="what one dataset says about every country's deck units, from the stored report; "
                         "writes reports/agreement_<DATASET>.tsv")
    ap.add_argument("--overture-release", metavar="RELEASE", default=None,
                    help="read this mirrored Overture release as `ovt` instead of the pinned one, for a "
                         "side-by-side measurement: the reports go to agreement_ovt<RELEASE>.json/.tsv, never "
                         "to the pinned names (default: the pinned release, overture.RELEASE)")
    args = ap.parse_args(argv)
    from . import overture

    side = args.overture_release not in (None, overture.RELEASE)
    if side and (args.ndlsa or args.attributes or args.dissolve_check):
        ap.error("--overture-release names a side-by-side geometry run; --ndlsa, --attributes and "
                 "--dissolve-check read or write only the pinned report")
    report = report_name(REPORT, args.overture_release)
    summary_file = report_name(SUMMARY, args.overture_release)

    if args.ndlsa:
        return _ndlsa_main(args)

    if args.opinion:
        rows = opinion(json.loads((args.reports / report).read_text(encoding="utf-8")), args.opinion)
        out = args.reports / report_name(f"agreement_{args.opinion}.tsv", args.overture_release)
        write_opinion(rows, out)
        print(f"{len(rows)} countries; {args.opinion} draws {sum(r['same'] + r['redrawn'] for r in rows)} of "
              f"{sum(r['deck_units'] for r in rows)} deck units the same or redrawn; holds "
              f"{sum(len(r['alone']) for r in rows)} no other dataset holds, and lacks "
              f"{sum(len(r['against']) for r in rows)} every other holds; wrote {out}")
        return 0

    if args.attributes:
        return _attributes_main(args)

    if args.dissolve_check:
        from .boundaries import BoundaryStore

        results = json.loads((args.reports / REPORT).read_text(encoding="utf-8"))
        store = BoundaryStore(args.data)
        store.admin1_ne("___")
        suspects = dissolve_suspects(results, store._ne_dissolved)
        out = args.reports / "ne_dissolve.json"
        out.write_text(json.dumps(suspects, ensure_ascii=False, indent=1), encoding="utf-8")
        for row in suspects:
            print(f"  {row['iso3']}: deck {row['deck_source']} {row['deck_units']} units, Natural Earth "
                  f"{row['ne_rows']} rows dissolved to {row['ne_dissolved']}; its rows match "
                  + ", ".join(f"{k} {v}" for k, v in row["agrees_with_rows"].items()))
        print(f"{len(suspects)} country(ies) confirmed only by a dissolve; wrote {out}")
        return 0

    if args.revise:
        path = args.reports / report
        results = [revise(r) for r in json.loads(path.read_text(encoding="utf-8"))]
        path.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
        write_summary(results, args.reports / summary_file)
        print(f"revised {path} and {args.reports / summary_file}")
        return 0

    source_of = configured_sources(args.sources)
    if args.countries:
        todo = [c.upper() for c in args.countries]
    else:
        crosscheck = json.loads((args.reports / "crosscheck.json").read_text(encoding="utf-8"))["rows"]
        todo = sorted({r["code"] for r in crosscheck if "." not in r["code"] and "-" not in r["code"]})
    results = []
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        futures = {pool.submit(country, iso3, str(args.data), source_of(iso3),
                               **_release(args.overture_release)): iso3 for iso3 in todo}
        for done, future in enumerate(as_completed(futures), start=1):
            iso3 = futures[future]
            try:
                result = future.result()
            except Exception as exc:
                result = {"iso3": iso3, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
            results.append(result)
            gaps = missing_line(result)
            print(f"  [{done}/{len(todo)}] {iso3} {result.get('datasets', result.get('error'))} "
                  f"{gaps + ' ' if gaps else ''}{result.get('seconds', '')}s", flush=True)
            for dataset, problem in (result.get("missing") or {}).items():
                if problem["reason"] in FAILURES:  # loud: this is a defect here, not a gap in the data
                    print(f"      {iso3} {dataset}: {problem['reason']} - {problem['detail']}", flush=True)
    if args.countries and (args.reports / report).exists():
        # A run over some countries replaces those countries and keeps every other: overwriting the
        # world report with a handful would lose 75 minutes of overlays.
        fresh = {r["iso3"] for r in results}
        kept = [r for r in json.loads((args.reports / report).read_text(encoding="utf-8")) if r["iso3"] not in fresh]
        results = kept + results
    results.sort(key=lambda r: r["iso3"])
    args.reports.mkdir(parents=True, exist_ok=True)
    (args.reports / report).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    write_summary(results, args.reports / summary_file)
    print(f"wrote {args.reports / report} and {args.reports / summary_file}")
    return 0


def merge_types(result: dict, got: dict) -> dict:
    """Write one :func:`attributes` answer into a stored result, and touch nothing else.

    Only `types` and `type_editions` are written. `pairs`, `names` and above all `editions` are the
    geometry's, and an attribute pass that stamped them would certify overlays nobody recomputed.
    """
    result["types"] = got["types"]
    result["type_editions"] = got["type_editions"]
    return result


def _attributes_main(args) -> int:
    """Merge type words into the stored report, one country at a time, geometry untouched.

    Only :data:`TYPED` datasets are read, and only for units the stored comparison already holds.
    `types` and `type_editions` are replaced for the countries read; `pairs`, `names` and `editions`
    are never written here - stamping the geometry from an attribute pass would claim overlays
    were computed on files nobody compared.
    """
    path = args.reports / REPORT
    results = json.loads(path.read_text(encoding="utf-8"))
    wanted = {c.upper() for c in args.countries}
    todo = [r for r in results if "error" not in r and (not wanted or r["iso3"] in wanted)]
    by_iso3 = {r["iso3"]: r for r in results}
    problems = []
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        futures = {pool.submit(attributes, r["iso3"], str(args.data),
                               {d: list(u) for d, u in r.get("names", {}).items() if d in TYPED}): r["iso3"]
                   for r in todo}
        for done, future in enumerate(as_completed(futures), start=1):
            iso3 = futures[future]
            try:
                got = future.result()
            except Exception as exc:  # noqa: BLE001 - reported, and the country keeps what it had
                problems.append(f"{iso3}: {type(exc).__name__}: {str(exc)[:160]}")
                continue
            merge_types(by_iso3[iso3], got)
            for dataset, problem in got["missing"].items():
                problems.append(f"{iso3} {dataset}: {problem['reason']} - {problem['detail']}")
            if done % 25 == 0 or done == len(todo):
                print(f"  [{done}/{len(todo)}]", flush=True)
    path.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")

    # What the vocabulary looks like, without opening a 9 MB file.
    vocab: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for r in results:
        for dataset, table in (r.get("types") or {}).items():
            for entry in table.values():
                vocab[dataset][entry["type"]] += 1
    print(f"\nwrote type words into {path}")
    for dataset in TYPED:
        words = vocab.get(dataset, collections.Counter())
        blank = words.pop("", 0)
        print(f"  {dataset:<5} {sum(words.values()) + blank:>6} units, {len(words):>4} distinct type words, "
              f"{blank} blank; commonest: " + ", ".join(f"{w} {n}" for w, n in words.most_common(6)))
    repaired = sum(1 for r in results for t in (r.get("types") or {}).get("gadm", {}).values()
                   if "type_repaired" in t)
    variants = sum(1 for r in results for table in (r.get("types") or {}).values()
                   for t in table.values() if "type_variants" in t)
    print(f"  GADM type words the loader repairs: {repaired}; units whose rows disagree: {variants}")
    if problems:
        print(f"\n{len(problems)} dataset(s) could not be read:")
        for line in problems:
            print(f"  {line}")
    return 0


def missing_line(result: dict) -> str:
    """`ovt=unprepared cod=absent` - why each dataset has no row here. Empty where none is missing."""
    missing = result.get("missing") or {}
    return " ".join(f"{d}={p['reason']}" for d, p in missing.items())


def write_summary(results: list[dict], path: Path) -> None:
    """One row per country: its deck source, and for each dataset pair how many units correspond.

    A pair cell reads `same+redrawn/units of a:units of b`. A deck unit counts as confirmed by a
    dataset that draws it the same or redrawn; `confirmed_by_none` are the units no other dataset
    holds at all - the ones worth reading. `missing` says why each dataset with no row has none,
    so a country compared against three datasets cannot be read as one compared against four.
    """
    import csv

    columns = ["iso3", "deck_source", "deck_units", "confirmed_by_all_others", "confirmed_by_none",
               "datasets", "missing"]
    pair_names = [f"{a}~{b}" for i, a in enumerate(DATASETS) for b in DATASETS[i + 1:]]
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
        writer.writerow(columns + pair_names)
        for r in results:
            if "error" in r:
                writer.writerow([r["iso3"], "", "", "", "", r["error"], ""] + [""] * len(pair_names))
                continue
            deck = r["deck_units"]
            held = lambda u: len(u["confirmed_by"]) + len(u.get("redrawn_by", ()))
            full = sum(1 for u in deck if u["of"] and held(u) == u["of"])
            none = sum(1 for u in deck if u["of"] and not held(u))
            cells = {}
            for p in r["pairs"]:
                if "units" in p and f"{p['a']}~{p['b']}" in pair_names:
                    cells[f"{p['a']}~{p['b']}"] = f"{p['same']}+{p.get('redrawn', 0)}/{p['n_a']}:{p['n_b']}"
            writer.writerow([r["iso3"], r["deck_source"], len(deck), full, none,
                             " ".join(f"{k}={v}" for k, v in r["datasets"].items()), missing_line(r)]
                            + [cells.get(n, "") for n in pair_names])


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
