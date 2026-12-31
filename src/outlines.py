"""Which dataset draws each country card's outline correctly, measured over every country card.

`level0_sources.toml` is written by `src/level0_derive.py` from `reports/outline_sources.json`; this
module writes that report. It measures exactly as the report of 2026-09-26 was measured, so that
report can be reproduced: **what is measured and how a verdict is reached are fixed**, and where that
measurement did something odd it is kept, and a comment says so.

    uv run python -m src.outlines --all [--jobs 6]       # the whole pipeline, resumable
    uv run python -m src.outlines --inventory            # which sources are on disk
    uv run python -m src.outlines --measure [--only ISO3 ...] [--jobs N]
    uv run python -m src.outlines --published
    uv run python -m src.outlines --analyse [--only ISO3 ...]
    uv run python -m src.outlines --extra [--only ISO3 ...] [--jobs N]
    uv run python -m src.outlines --posfix [--only ISO3 ...] [--jobs N]
    uv run python -m src.outlines --poolchange [--drop]
    uv run python -m src.outlines --report [--out DIR]
    uv run python -m src.outlines --compare reports/outline_sources.json   # field by field

The steps, and what each writes under ``--work`` (default `reports/outlines/`, gitignored):

1. **inventory** - which of the seven outline sources are on disk (prints).
2. **measure** - `measure.jsonl` and `geoms/`: each card's outline from the five candidate sources
   (Natural Earth, GADM, geoBoundaries, COD-AB, Overture), its geodesic area and vertex spacing,
   the card's finest pixel, and round one: each source against the majority of the others.
3. **published** - `published.json`: the published area, Wikidata's best-ranked P2046 and the
   stored English infobox's figures.
4. **extra** - `extra.jsonl` and `geoms_extra/`: the sixth and seventh opinions, geoBoundaries
   CGAZ (an area and ground vote, never a candidate) and the World Bank's admin 0 (a candidate),
   tested against the consensus the first five formed and never joining it. Reads `analysis.json`.
5. **posfix** - `posfix.json`: position per landmass, for cards whose outline is several
   landmasses. Reads `analysis.json`.
6. **poolchange** - the cards whose consensus pool changed between `analysis_prev.json` and
   `analysis.json`; `--drop` removes their extra and posfix entries so the two steps redo them.
7. **analyse** - `analysis.json` (and `round2_cache.json`): round two and the verdicts,
   correctness first (extent, same ground, position), economy second.
8. **report** - `outline_sources.json` and `.md` in ``--out`` (default `reports/`), the shape
   `level0_derive` reads.

Steps 4 and 5 need an analysis, and the analysis needs them, so the clean order is measure,
published, analyse, extra, analyse, posfix, analyse, report: what ``--all`` runs. Given as single
flags, the steps run in the order above. Measure, extra and posfix are resumable (a card already
measured without an error is skipped); analyse caches round two by card, source, pool and the
measure's timing.

**`--only ISO3 ...`** restricts a step to named cards; analyse then merges its rows into the
existing `analysis.json`. A report built that way names only what was analysed, so `--report`
with `--only` must be given an explicit ``--out`` - a partial report must never replace
`reports/outline_sources.json`, which `level0_derive` reads whole.

**`--pixels-from REPORT`** takes each card's pixel (``px_m``, the main and detail scales and the
render stats) from a stored report instead of `build/media/index.json`: the reproduction of a
report, where today's renders - themselves drawn from the table the report produced - would move
the pixel under it. Cards the stored report lacks fall back to the index.

Stores come only from `BoundaryStore.from_config(cfg)`. Natural Earth is measured as the card
draws it from Natural Earth (``record(code).geometry``) with `level0_sources.toml` set aside: the
table is this report's output, and with it ``record`` would return the replacement the report chose.
"""

from __future__ import annotations

import argparse
import collections
import itertools
import json
import pickle
import re
import shutil
import sys
import time
import traceback
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from . import judgements as _judgements
from . import datasets

REPO = Path(__file__).resolve().parents[1]
WORK = REPO / "reports" / "outlines"
REPORT_DIR = REPO / "reports"
REPORT_NAME = "outline_sources"
CONFIG = REPO / "config.toml"

# The five candidate sources measured together; ALL_SOURCES adds the two extra opinions measured against them.
SOURCES = ("ne", "gadm", "gb", "cod", "ovt")
ALL_SOURCES = ("ne", "gadm", "gb", "cod", "ovt", "wb", "cgaz")
LABEL = {"ne": "Natural Earth", "gadm": "GADM 4.1", "gb": "geoBoundaries ADM0", "cod": "COD-AB",
         "ovt": "Overture", "wb": "World Bank", "cgaz": "CGAZ (LSIB)"}

# GADM codes the project states in its own words, beside GADM_CODE_ALIASES: GADM's XCL carries no
# first-level layer and is Clipperton, and XSP is the Spratly Islands (the Spratlys' own code is PGA).
# The rows: assets/notes/level0_rulings.tsv, rows `gadm-code`.
GADM_STATED_IN_COMMENTS = _judgements.loaded()['outlines.GADM_STATED_IN_COMMENTS']

# ---- the pixel
# Not in the render index: frame as a country card would at least be, the 3000 km floor over the
# widest (1536 px) canvas - the coarsest a country card can be.
FALLBACK_CANVAS_M = 3_000_000
FALLBACK_WIDTH_PX = 1536
# Outlines are simplified to a tenth of a pixel (never below half a metre) before any overlay.
SIMPLIFY_PX = 0.1
SIMPLIFY_MIN_M = 0.5
# Perimeters, for turning an area of difference into an edge displacement, at half a pixel.
PERIMETER_SIMPLIFY_PX = 0.5
# `safe`'s fallback grid, in metres, where an overlay of two outlines raises.
SAFE_GRID_M = 0.01

# ---- the tests (the report records them as `thresholds`)
EXTENT_TOL = 0.25          # area more than this share from the closest published figure fails extent
# The position threshold is Thresholds.centroid_px, 2 px (1 px was tried and dropped; see the
# report's Markdown).


@dataclass(frozen=True)
class Thresholds:
    sd_px: float = 1.0          # ground: mean edge displacement above this many pixels fails
    sd_share: float = 99.0      # ground: difference as a share of the area (in effect off; tried at 0.5, dropped)
    gross_share: float = 0.9    # round two: a source this far off in round one leaves the consensus ...
    gross_px: float = 3.0       # ... or this many pixels of edge, if also twice the median source's
    match_px: float = 2.0       # composition: parts farther apart than this are different parts
    composition: float = 0.01   # composition_differs above this share of the area (reported, not failed)
    near_px: float = 3.0        # no passer: a source failing only on position by at most this is provisional
    centroid_px: float = 2.0    # position: centroid more than this many pixels off fails
    visible_px2: float = 9.0    # the share rule applies only where the largest part is this many px2

    def as_report(self) -> dict:
        return {"extent_rel": EXTENT_TOL, "centroid_px": self.centroid_px, "sd_px": self.sd_px,
                "sd_share": self.sd_share, "visible_px2": self.visible_px2, "gross_share": self.gross_share,
                "gross_px": self.gross_px, "match_px": self.match_px, "composition": self.composition,
                "near_px": self.near_px}


# The two extra sources are tested at a fixed 2.0 px, not the analysis's match_px (the same value).
EXTRA_MATCH_PX = 2.0
# posfix: landmasses are anything within this many pixels of each other; a card is examined
# only where some source's single centroid is more than POSFIX_TRIGGER_PX off.
POSFIX_REACH_PX = 2.0
POSFIX_TRIGGER_PX = 1.0
# The report: two sources are copies of each other at the same area to 1 part in 10,000 and the
# same vertex spacing within 1 m; passing sources more than 10% apart in area are noted.
TWIN_AREA_REL = 1e-4
TWIN_SPACING_M = 1.0
PASSER_SPREAD = 0.1
WORST_SHOWN = 15

# Slow countries first, so a pool is not left waiting on them at the end (measure, extra).
HEAVY_MEASURE = ("CAN", "RUS", "USA", "GRL", "AUS", "CHL", "NOR", "IDN", "CHN", "BRA", "ATA", "PHL", "JPN",
                 "GBR", "NZL", "FRA")
HEAVY_EXTRA = ("CAN", "CHL", "RUS", "USA", "GRL", "AUS", "IDN", "MEX", "NOR")

# ---- published areas (step 3)
UNIT_KM2 = {"Q712226": 1.0, "Q35852": 0.01, "Q25343": 1e-6, "Q232291": 2.589988, "Q81292": 0.00404686}
WHOLE = {"Q16868672"}          # whole
LAND = {"Q11081619"}           # land
INFOBOX_KEYS = ("area_km2", "area_total_km2", "area_land_km2", "area_data2", "area_label2")
FOOTNOTE_KEYS = ("area_footnotes", "area_footnote", "area_note", "area_ref")

# Territories whose outline is a sovereignty claim as well as a shape: Jens Nordmark (@nordmarj) decides
# these, never the measurement.
# The rows: assets/notes/level0_rulings.tsv, rows `outline-contested`.
CONTESTED = _judgements.loaded()['outlines.CONTESTED']

# The fields of a card's row that carry a verdict: `--compare` reports these apart from figures.
VERDICT_CARD = ("excluded_from_consensus", "consensus_pool", "passers", "recommended", "provisional",
                "recommended_five", "ne_fails")
VERDICT_SOURCE = ("extent_fail", "fails", "passes", "candidate", "corroborated", "composition_differs")


@dataclass
class Work:
    """The intermediate files of one run, under one directory."""

    root: Path = WORK

    @property
    def measure(self) -> Path:
        return self.root / "measure.jsonl"

    @property
    def geoms(self) -> Path:
        return self.root / "geoms"

    @property
    def published(self) -> Path:
        return self.root / "published.json"

    @property
    def analysis(self) -> Path:
        return self.root / "analysis.json"

    @property
    def analysis_prev(self) -> Path:
        return self.root / "analysis_prev.json"

    @property
    def cache(self) -> Path:
        return self.root / "round2_cache.json"

    @property
    def extra(self) -> Path:
        return self.root / "extra.jsonl"

    @property
    def geoms_extra(self) -> Path:
        return self.root / "geoms_extra"

    @property
    def posfix(self) -> Path:
        return self.root / "posfix.json"


# =========================================================================== geometry

def polygonal(g):
    import shapely
    from shapely.geometry import MultiPolygon, Polygon
    if g is None or g.is_empty:
        return None
    g = shapely.make_valid(g)
    if isinstance(g, (Polygon, MultiPolygon)):
        return g
    parts = [p for p in shapely.get_parts(g) if isinstance(p, (Polygon, MultiPolygon))]
    if not parts:
        return None
    return shapely.union_all(parts)


def geodesic(g) -> tuple[float, float, int]:
    """(area km2, median segment metres, vertices), on the raw lon/lat outline."""
    import numpy as np
    import shapely
    from pyproj import Geod
    geod = Geod(ellps="WGS84")
    area = 0.0
    for poly in shapely.get_parts(g):
        a, _ = geod.geometry_area_perimeter(poly)
        area += abs(a)
    rings = shapely.get_rings(shapely.get_parts(g))
    coords, idx = shapely.get_coordinates(rings, return_index=True)
    same = idx[1:] == idx[:-1]
    lon1, lat1 = coords[:-1, 0][same], coords[:-1, 1][same]
    lon2, lat2 = coords[1:, 0][same], coords[1:, 1][same]
    _, _, dist = geod.inv(lon1, lat1, lon2, lat2)
    dist = np.asarray(dist)
    dist = dist[dist > 0]
    med = float(np.median(dist)) if len(dist) else float("nan")
    return area / 1e6, med, int(len(coords))


def project(g, crs):
    import numpy as np
    import shapely
    from pyproj import Transformer
    t = Transformer.from_crs("EPSG:4326", crs, always_xy=True)

    def f(xy):
        x, y = t.transform(xy[:, 0], xy[:, 1])
        return np.column_stack([x, y])
    return polygonal(shapely.transform(g, f))


def safe(op, a, b):
    """``op(a, b)``, retried on a 1 cm grid where GEOS raises."""
    import shapely
    try:
        return op(a, b)
    except Exception:  # noqa: BLE001
        a2 = shapely.make_valid(shapely.set_precision(a, SAFE_GRID_M))
        b2 = shapely.make_valid(shapely.set_precision(b, SAFE_GRID_M))
        return op(a2, b2)


def cover_levels(others):
    """[A_1 .. A_k]: A_j is the ground covered by at least j of the others."""
    import shapely
    k = len(others)
    levels = []
    for j in range(1, k + 1):
        parts = []
        for combo in itertools.combinations(others, j):
            inter = combo[0]
            for g in combo[1:]:
                inter = safe(shapely.intersection, inter, g)
                if inter is None or inter.is_empty:
                    break
            if inter is not None and not inter.is_empty:
                parts.append(inter)
        levels.append(shapely.union_all(parts) if parts else shapely.Polygon())
    return levels


def centroid_xy(g):
    c = g.centroid
    return (c.x, c.y)


def against_consensus(s, others):
    """Symmetric difference of `s` against the majority of `others`, ties counted half; and centroids.

    The consensus is the ground a strict majority of ``others`` covers (``M``); with an even count
    the ground exactly half of them cover (``T``) counts half, in the area and in the centroid."""
    import shapely
    k = len(others)
    levels = cover_levels(others)
    if k % 2:
        M = levels[(k + 1) // 2 - 1]
        T = shapely.Polygon()
    else:
        M = levels[k // 2] if k // 2 < k else shapely.Polygon()   # >= k/2+1
        T = safe(shapely.difference, levels[k // 2 - 1], M)
    aM, aT = M.area, T.area
    cons_area = aM + 0.5 * aT
    MuT = safe(shapely.union, M, T) if aT > 0 else M
    sd = safe(shapely.difference, M, s).area + safe(shapely.difference, s, MuT).area + 0.5 * aT
    if cons_area <= 0:
        return None
    cx = cy = 0.0
    if aM > 0:
        mx, my = centroid_xy(M)
        cx += mx * aM
        cy += my * aM
    if aT > 0:
        tx, ty = centroid_xy(T)
        cx += tx * 0.5 * aT
        cy += ty * 0.5 * aT
    cx, cy = cx / cons_area, cy / cons_area
    sx, sy = centroid_xy(s)
    return {
        "sd_km2": sd / 1e6,
        "consensus_km2": cons_area / 1e6,
        "outside_consensus_km2": safe(shapely.difference, s, MuT).area / 1e6,
        "centroid_offset_m": ((sx - cx) ** 2 + (sy - cy) ** 2) ** 0.5,
    }


def round_one(proj: dict, px: float) -> tuple[dict, dict]:
    """Round one on projected outlines: each source against the majority of all the others, and
    every pair. ``({source: figures}, {"a/b": {"iou", "sd_px"}})``."""
    import shapely
    per: dict[str, dict] = {s: {} for s in proj}
    peri = {s: shapely.simplify(g, PERIMETER_SIMPLIFY_PX * px, preserve_topology=True).length
            for s, g in proj.items()}
    for s in proj:
        others = [proj[o] for o in proj if o != s]
        per[s]["k_others"] = len(others)
        if not others:
            continue
        c = against_consensus(proj[s], others)
        if c is None:
            continue
        p_others = sum(peri[o] for o in proj if o != s) / len(others)
        c["perimeter_km"] = p_others / 1000
        c["sd_share"] = c["sd_km2"] / c["consensus_km2"] if c["consensus_km2"] else None
        c["sd_px"] = (c["sd_km2"] * 1e6 / p_others) / px if p_others else None
        c["centroid_px"] = c["centroid_offset_m"] / px
        per[s].update(c)
    pairs = {}
    for a, b in itertools.combinations(sorted(proj), 2):
        ga, gb = proj[a], proj[b]
        inter = safe(shapely.intersection, ga, gb).area
        uni = ga.area + gb.area - inter
        sd = uni - inter
        pairs[f"{a}/{b}"] = {"iou": inter / uni if uni else None,
                             "sd_px": (sd / ((peri[a] + peri[b]) / 2)) / px if (peri[a] + peri[b]) else None}
    return per, pairs


def drop_subpixel(g, px):
    """Parts smaller than one rendered pixel cannot be seen on the card; dropping them keeps the
    overlays tractable for skerry coasts (Norway, Canada) without moving any visible edge.
    Where every part is below a pixel, the outline is kept whole."""
    import shapely
    parts = shapely.get_parts(g)
    big = parts[shapely.area(parts) >= px * px]
    if len(big):
        return polygonal(shapely.union_all(big))
    return g


def test_against(g, others, pool, px, match_px):
    """Composition, then ground and position on the parts both sides draw."""
    import shapely
    reach = match_px * px
    # Composition: whole parts one side has and the other lacks (Svalbard in Natural Earth's
    # Norway, the overseas departments in its France). Shape and position are then judged on
    # the parts both sides draw, so a missing island is not read as a misplaced mainland.
    ou = shapely.union_all(others)
    parts = shapely.get_parts(g)
    keep = shapely.dwithin(parts, ou, reach)
    g_m = polygonal(shapely.union_all(parts[keep])) if keep.any() else None
    o_m = []
    unmatched_o = []
    for o in others:
        op = shapely.get_parts(o)
        ok = shapely.dwithin(op, g, reach)
        o_m.append(polygonal(shapely.union_all(op[ok])) if ok.any() else None)
        unmatched_o.append(float(sum(p.area for p in op[~ok])))
    unmatched_s = float(sum(p.area for p in parts[~keep]))
    base_area = sum(o.area for o in others) / len(others)
    o_m = [x for x in o_m if x is not None and not x.is_empty]
    r = {"k_others": len(pool), "consensus_of": list(pool),
         "only_here_km2": unmatched_s / 1e6, "only_there_km2": (sum(unmatched_o) / len(others)) / 1e6,
         "composition_share": (unmatched_s + sum(unmatched_o) / len(others)) / base_area if base_area else None}
    whole = against_consensus(g, others)
    if whole:
        r["whole_sd_share"] = whole["sd_km2"] / whole["consensus_km2"]
        r["whole_centroid_px"] = whole["centroid_offset_m"] / px
    if g_m is not None and o_m:
        c = against_consensus(g_m, o_m)
        if c:
            peri = sum(shapely.simplify(x, PERIMETER_SIMPLIFY_PX * px, preserve_topology=True).length
                       for x in o_m) / len(o_m)
            r.update({"sd_km2": c["sd_km2"], "sd_share": c["sd_km2"] / c["consensus_km2"],
                      "sd_px": c["sd_km2"] * 1e6 / peri / px if peri else None,
                      "centroid_offset_m": c["centroid_offset_m"], "centroid_px": c["centroid_offset_m"] / px,
                      "outside_consensus_km2": c["outside_consensus_km2"]})
    else:
        r.update({"sd_share": 1.0, "sd_px": None, "centroid_px": None, "disjoint": True})
    return r


# =========================================================================== step 1: inventory

def inventory(cfg=None) -> dict[str, str]:
    """Which outline sources are on disk: ``{source: what was found}``, asked of the paths the
    steps read: the COD-AB layers, the GADM files and Overture's schema."""
    from . import codab, level0, overture
    from .boundaries import GEOBOUNDARIES_DIR
    from .config import RunConfig

    cfg = cfg or RunConfig.load(CONFIG)
    data = Path(cfg.data_dir)
    out = {}
    out["ne"] = "Natural Earth through BoundaryStore.from_config(cfg)"
    out["gadm"] = f"{len(list(data.glob('gadm41_*.gpkg')))} gadm41_*.gpkg files in {data}"
    out["gb"] = f"{len(list((data / GEOBOUNDARIES_DIR).glob('geoBoundaries-*-ADM0.geojson')))} ADM0 files"
    dest = level0.codab_dir(data)
    out["cod"] = (f"COD-AB {codab.EDITION} at {codab.path(dest)}" if codab.is_present(dest)
                  else f"MISSING: COD-AB {codab.EDITION} at {codab.path(dest)}")
    odir = level0.overture_dir(data)
    have = list((odir / overture.prefix()).glob("type=division_area/*.parquet"))
    out["ovt"] = (f"Overture {overture.RELEASE}: {len(have)} division_area files" if have
                  else f"MISSING: Overture {overture.RELEASE} at {odir}")
    try:
        out["wb"] = f"World Bank admin 0: {level0.wb_path(data)}"
    except FileNotFoundError as exc:
        out["wb"] = f"MISSING: {exc}"
    cg = cgaz_path(data)
    out["cgaz"] = f"CGAZ ADM0: {cg}" if cg.exists() else f"MISSING: {cg}"
    for name, path in (("wikidata", REPO / "reports" / "wikidata.json"),
                       ("wikipedia", datasets.path() / "wikipedia" / "index.tsv"),
                       ("render index", REPO / "build" / "media" / "index.json")):
        out[name] = str(path) if path.exists() else f"MISSING: {path}"
    return out


def cgaz_path(data_dir: Path) -> Path:
    from .boundaries import GEOBOUNDARIES_DIR
    return Path(data_dir) / GEOBOUNDARIES_DIR / "CGAZ" / "geoBoundariesCGAZ_ADM0.gpkg"


# =========================================================================== step 2: measure

_M: dict = {}


def _init_measure(config_path: str, pixels_from: str | None, geom_dir: str) -> None:
    """A worker's store, codes, render spec and render index."""
    from . import level0
    from .boundaries import BoundaryStore
    from .config import RunConfig
    from wif_map.render import DEFAULT_SPEC

    cfg = RunConfig.load(Path(config_path))
    store = BoundaryStore.from_config(cfg, allow_download=False)
    # Natural Earth as the card draws it from Natural Earth: the table this report decides is set
    # aside, or `record` would hand back the replacement it chose (see the module docstring).
    store.level0 = level0.EMPTY
    store.neighbour_outlines = {}
    _M.clear()
    _M["store"] = store
    _M["a3a2"] = store.alpha3_to_alpha2()
    _M["spec"] = DEFAULT_SPEC
    index = REPO / "build" / "media" / "index.json"
    _M["index"] = json.loads(index.read_text(encoding="utf-8")) if index.exists() else {}
    _M["pinned"] = {}
    if pixels_from:
        _M["pinned"] = json.loads(Path(pixels_from).read_text(encoding="utf-8"))["countries"]
        _M["pinned_from"] = Path(pixels_from).name
    _M["geom_dir"] = Path(geom_dir)


def read_sources(code: str) -> tuple[dict, dict]:
    """code -> {source: lon/lat polygonal geometry}, {source: how it joined or why not}."""
    import pyogrio
    import shapely

    from . import level0
    from .boundaries import GADM_CODE_ALIASES, GEOBOUNDARIES_DIR
    from .codes import parse_one

    store = _M["store"]
    data = store.data_dir
    geoms, join = {}, {}
    # Natural Earth: exactly what the card draws from it today.
    try:
        rec = store.record(parse_one(code))
        geoms["ne"] = polygonal(rec.geometry)
        join["ne"] = "store.record (countries/map_units, NE_* tables, ISO_MULTI_UNIT)"
    except Exception as exc:  # noqa: BLE001
        join["ne"] = f"error: {exc}"
    # GADM ADM_0 (not reprojected: GADM is lon/lat already)
    gcode = GADM_CODE_ALIASES.get(code) or GADM_STATED_IN_COMMENTS.get(code) or code
    how = ("GADM_CODE_ALIASES" if code in GADM_CODE_ALIASES else
           "boundaries.py comment" if code in GADM_STATED_IN_COMMENTS else "same code")
    path = level0.gadm_path(data, gcode)
    if path.exists():
        try:
            layers = [lay[0] for lay in pyogrio.list_layers(path)]
            layer = next((lay for lay in layers if lay.upper() in ("ADM_ADM_0", "ADM_0")), None)
            if layer:
                df = pyogrio.read_dataframe(path, layer=layer)
                geoms["gadm"] = polygonal(shapely.union_all(df.geometry.values))
                join["gadm"] = f"{how}: gadm41_{gcode}.gpkg/{layer}"
            else:
                join["gadm"] = f"no ADM_0 layer in gadm41_{gcode}.gpkg"
        except Exception as exc:  # noqa: BLE001
            join["gadm"] = f"error: {exc}"
    else:
        join["gadm"] = f"no file gadm41_{gcode}.gpkg"
    # geoBoundaries ADM0
    path = data / GEOBOUNDARIES_DIR / f"geoBoundaries-{code}-ADM0.geojson"
    if path.exists():
        try:
            df = pyogrio.read_dataframe(path)
            geoms["gb"] = polygonal(shapely.union_all(df.to_crs("EPSG:4326").geometry.values))
            join["gb"] = f"same code: {path.name}"
        except Exception as exc:  # noqa: BLE001
            join["gb"] = f"error: {exc}"
    else:
        join["gb"] = f"no file {path.name}"
    # COD-AB admin0
    try:
        pyogrio.set_gdal_config_options({"OGR_ORGANIZE_POLYGONS": "ONLY_CCW"})
        df = pyogrio.read_dataframe(level0.cod_source(data), layer="admin0", where=f"iso3 = '{code}'")
        if len(df):
            geoms["cod"] = polygonal(shapely.union_all(df.to_crs("EPSG:4326").geometry.values))
            join["cod"] = f"same code: admin0 iso3 = {code}"
        else:
            join["cod"] = "not in the global edition"
    except Exception as exc:  # noqa: BLE001
        join["cod"] = f"error: {exc}"
    # Overture country/dependency land area, by alpha-2
    alpha2 = _M["a3a2"].get(code, "")
    a2how = "store.alpha3_to_alpha2"
    if not alpha2:
        import pycountry
        found = pycountry.countries.get(alpha_3=code)
        alpha2 = found.alpha_2 if found else ""
        a2how = "pycountry"
    if alpha2:
        try:
            import duckdb
            from shapely import wkb

            from . import overture
            area = overture.parquet_glob("division_area", store.overture_dir)
            con = duckdb.connect()
            con.execute("SET enable_geoparquet_conversion = false")
            rows = con.execute(f"""SELECT subtype, geometry, division_id FROM read_parquet('{area}')
                WHERE country = ? AND subtype IN ('country','dependency') AND is_land""", [alpha2]).fetchall()
            con.close()
            if rows:
                subtypes = sorted({r[0] for r in rows})
                geoms["ovt"] = polygonal(shapely.union_all([wkb.loads(bytes(r[1])) for r in rows]))
                join["ovt"] = (f"alpha-2 {alpha2} ({a2how}); {', '.join(subtypes)}; "
                               f"{', '.join(sorted({r[2] for r in rows}))}")
            else:
                join["ovt"] = f"alpha-2 {alpha2} ({a2how}): no country/dependency land area"
        except Exception as exc:  # noqa: BLE001
            join["ovt"] = f"error: {exc}"
    else:
        join["ovt"] = "no alpha-2 in the project's table or the register"
    geoms = {k: v for k, v in geoms.items() if v is not None and not v.is_empty}
    return geoms, join


def pixel_scales(code, raw):
    """(main m/px, detail m/px or None, stats) for the card, from build/media/index.json."""
    import statistics

    from wif_map.render import _detail_extent, panel_size_px, primary_frame, projection_for
    spec = _M["spec"]
    entry = _M["index"].get(f"{code}-m.svg") or _M["index"].get(f"{code}-m.png")
    if not entry:
        return None, None, None
    st = entry.get("stats", {})
    height = st.get("height", spec.output_height_px)
    inset_margin_px, panel_px = panel_size_px(height, spec)
    panels = int(bool(st.get("has_detail"))) + int(bool(st.get("has_inset")))
    gutter = int(round(panel_px + 2 * inset_margin_px)) if panels else 0
    map_w = st["width"] - gutter
    main = st["canvas_km"] * 1000.0 / map_w
    detail = None
    if st.get("has_detail"):
        scales = []
        for g in raw.values():
            try:
                subject = primary_frame(g, spec)
                ext = _detail_extent(subject, projection_for(subject), spec)
                scales.append((ext[2] - ext[0]) / panel_px)
            except Exception:  # noqa: BLE001
                pass
        detail = statistics.median(scales) if scales else None
    return main, detail, {**st, "map_width_px": map_w, "panel_px": round(panel_px, 2)}


def measure(code: str) -> dict:
    """One card through the four tests' raw figures."""
    import shapely

    from wif_map.render import projection_for
    t0 = time.time()
    out = {"code": code}
    try:
        raw, join = read_sources(code)
        out["join"] = join
        out["sources"] = sorted(raw)
        if not raw:
            out["error"] = "no source draws it"
            return out
        pinned = _M["pinned"].get(code)
        if pinned:
            main, detail, stats = pinned.get("main_m_per_px"), pinned.get("detail_m_per_px"), pinned.get("render")
            out["pixels_from"] = _M["pinned_from"]
        else:
            main, detail, stats = pixel_scales(code, raw)
        out["render"] = stats
        out["main_m_per_px"] = main
        out["detail_m_per_px"] = detail
        px = detail or main
        if px is None:
            px = FALLBACK_CANVAS_M / FALLBACK_WIDTH_PX
            out["px_note"] = "no render stats; assumed 3000 km over 1536 px"
        if pinned:
            px = pinned["px_m"]
        out["px_m"] = px
        per = {}
        for s, g in raw.items():
            a, med, n = geodesic(g)
            per[s] = {"area_km2": a, "spacing_m": med, "vertices": n}
        base = raw.get("ne") or next(iter(raw.values()))
        crs = projection_for(base)
        tol = max(SIMPLIFY_PX * px, SIMPLIFY_MIN_M)
        proj = {}
        for s, g in raw.items():
            p = project(g, crs)
            proj[s] = polygonal(shapely.simplify(p, tol, preserve_topology=True)) if p is not None else None
        proj = {s: g for s, g in proj.items() if g is not None and not g.is_empty}
        # keep a lightly simplified copy for the analysis and the sheets
        geom_dir = _M["geom_dir"]
        geom_dir.mkdir(parents=True, exist_ok=True)
        with open(geom_dir / f"{code}.pkl", "wb") as fh:
            pickle.dump({"crs": crs, "px": px, "geoms": {s: shapely.to_wkb(g) for s, g in proj.items()}}, fh)
        figures, pairs = round_one(proj, px)
        for s, f in figures.items():
            per[s].update(f)
        out["per_source"] = per
        out["pairs"] = pairs
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"{exc}\n{traceback.format_exc()[-1500:]}"
    out["seconds"] = round(time.time() - t0, 1)
    return out


def _done(path: Path) -> set[str]:
    """Codes a jsonl step already holds without an error (the steps' resumability)."""
    done = set()
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
                if "error" not in r:
                    done.add(r["code"])
            except Exception:  # noqa: BLE001
                pass
    return done


def _append(path: Path, record: dict) -> None:
    from . import safewrite
    path.parent.mkdir(parents=True, exist_ok=True)
    safewrite.append_text(path, json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def run_measure(work: Work, only=None, jobs: int = 6, redo: bool = False, pixels_from: Path | None = None,
                config: Path = CONFIG) -> None:
    args = (str(config), str(pixels_from) if pixels_from else None, str(work.geoms))
    _init_measure(*args)
    codes = list(only) if only else _M["store"].level0_codes()
    done = set() if redo else _done(work.measure)
    todo = [c for c in codes if c not in done]
    todo.sort(key=lambda c: (c not in HEAVY_MEASURE, HEAVY_MEASURE.index(c) if c in HEAVY_MEASURE else 0, c))
    print(f"{len(codes)} level-0 codes, {len(todo)} to measure", flush=True)
    if jobs <= 1:
        for c in todo:
            r = measure(c)
            _append(work.measure, r)
            print(c, r.get("seconds"), r.get("error", "")[:200], flush=True)
        return
    from multiprocessing import Pool
    with Pool(jobs, initializer=_init_measure, initargs=args) as pool:
        for r in pool.imap_unordered(measure, todo):
            _append(work.measure, r)
            print(r["code"], r.get("seconds"), r.get("error", "")[:200], flush=True)


def read_measure(work: Work) -> dict[str, dict]:
    recs = {}
    for line in work.measure.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        recs[r["code"]] = r   # last wins
    return recs


# =========================================================================== step 3: published

def wikidata_areas(rec):
    from .wikidata import area_parts
    toks = [area_parts(t) for t in rec.get("area") or []]
    # A statement with two P518 values arrives as two tokens with one amount: it covers both parts.
    by_amount: dict = {}
    for t in toks:
        by_amount.setdefault((t["amount"], t["unit"], t.get("when", "")), []).append(t)
    values = []
    for (amount, unit, when), group in by_amount.items():
        parts = sorted({t.get("part_label") or t.get("part") or "" for t in group})
        qids = {t.get("part") for t in group if t.get("part")}
        if not qids:
            kind = "unqualified"
        elif qids <= WHOLE:
            kind = "whole"
        elif qids <= LAND:
            kind = "land"
        else:
            kind = "+".join(p for p in parts if p)
        km2 = float(amount) * UNIT_KM2.get(unit, float("nan"))
        values.append({"km2": km2, "kind": kind, "when": when, "raw": [
            f"{t['amount']} {t['unit']}" + (f" @{t['when']}" if t.get("when") else "")
            + (f" of {t.get('part')} {t.get('part_label', '')}" if t.get("part") else "")
            for t in group]})
    return values


def primary(values):
    """Whole, else unqualified, else land; latest date first; the larger where still tied."""
    order = {"whole": 0, "unqualified": 1, "land": 2}
    cands = [v for v in values if v["kind"] in order]
    if not cands:
        return None
    cands.sort(key=lambda v: (order[v["kind"]], "" if not v["when"] else "~" + v["when"]), reverse=False)
    best_kind = cands[0]["kind"]
    same = [v for v in cands if v["kind"] == best_kind]
    same.sort(key=lambda v: (v["when"] or "", v["km2"]), reverse=True)
    return same[0]


NUM = re.compile(r"(\d[\d,]*(?:\.\d+)?)")


def ref_urls(text, fragment):
    """URLs of the refs attached to one infobox parameter, named refs resolved elsewhere in the page."""
    urls = []
    for m in re.finditer(r"<ref([^>]*?)(/?)>", fragment):
        attrs, selfclosing = m.group(1), m.group(2)
        name = re.search(r'name\s*=\s*"?([^"/>]+?)"?\s*$', attrs.strip())
        body = ""
        if not selfclosing:
            end = fragment.find("</ref>", m.end())
            body = fragment[m.end(): end if end > 0 else None]
        if not body and name:
            nm = re.escape(name.group(1).strip())
            full = re.search(r'<ref[^>]*name\s*=\s*"?' + nm + r'"?\s*>(.*?)</ref>', text, re.S)
            body = full.group(1) if full else ""
        urls += re.findall(r"url\s*=\s*(https?://[^\s|}]+)", body) or re.findall(r"\[(https?://[^\s\]]+)", body)
        if not body and name:
            urls.append(f"ref:{name.group(1).strip()}")
    return urls


def classify(url):
    from urllib.parse import urlparse
    if url.startswith("ref:"):
        n = url[4:].lower()
        return "CIA" if ("cia" in n or "factbook" in n) else "unresolved ref"
    arch = re.match(r"https?://web\.archive\.org/web/[^/]+/(https?://.+)", url)
    if arch:
        url = arch.group(1)
    host = urlparse(url).netloc.lower()
    if "cia.gov" in host:
        return "CIA"
    if host.endswith("un.org") or "unstats" in host:
        return "UN"
    if re.search(r"(\.|^)(gov|gouv|gob|go|govt)\.|\.gov$|\.gouv\.fr$|\.gv\.at$|\.admin\.ch$|stat|statistik|census|"
                 r"insee|istat|ine\.|\.gv\.|regierung|gouvernement|government", host):
        return "official"
    return "other"


def infobox_area(text):
    out = {}
    for key in INFOBOX_KEYS:
        m = re.search(r"\|\s*" + key + r"\s*=([^\n]*)", text)
        if not m:
            continue
        val = m.group(1)
        if key == "area_label2":
            out[key] = re.sub(r"<[^>]+>|\[\[|\]\]", "", val).strip()
            continue
        stripped = re.sub(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>|\{\{efn.*$", "", val)
        num = NUM.search(stripped)
        if not num:
            continue
        try:
            km2 = float(num.group(1).replace(",", ""))
        except ValueError:
            continue
        urls = ref_urls(text, val)
        if not urls:
            for fkey in FOOTNOTE_KEYS:
                fm = re.search(r"\|\s*" + fkey + r"\s*=([^\n]*)", text)
                if fm:
                    urls = ref_urls(text, fm.group(1))
                    if urls:
                        break
        out[key] = {"km2": km2, "refs": urls, "ref_kinds": sorted({classify(u) for u in urls})}
    return out


def run_published(work: Work) -> dict:
    import csv

    from .wikidata import REPORT_FILE
    from .wikipedia import DEST, INDEX_FILE

    records = json.loads((REPO / "reports" / REPORT_FILE).read_text(encoding="utf-8"))["records"]
    wd = {r["code"]: r for r in records}
    wiki = REPO / DEST
    pages = {}
    with open(wiki / INDEX_FILE, encoding="utf-8") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            if row["wiki"] == "en" and re.fullmatch(r"[A-Z]{3}", row["code"]):
                pages[row["code"]] = row
    measured = [json.loads(line)["code"] for line in work.measure.read_text(encoding="utf-8").splitlines()] \
        if work.measure.exists() else []
    codes = sorted(set(measured) | {c for c in wd if re.fullmatch(r"[A-Z]{3}", c)})
    out = {}
    for code in codes:
        entry = {}
        rec = wd.get(code)
        if rec:
            vals = wikidata_areas(rec)
            entry["wikidata_item"] = (rec.get("item") or [""])[0]
            entry["wikidata"] = vals
            entry["wikidata_primary"] = primary(vals)
        page = pages.get(code)
        if page:
            try:
                d = json.loads((wiki / page["file"]).read_text(encoding="utf-8"))
                ib = infobox_area(d["wikitext"])
                entry["wikipedia"] = {"title": page["title"], "cite": f"wiki:en:{page['pageid']}@{page['revid']}", **ib}
            except Exception as exc:  # noqa: BLE001
                entry["wikipedia_error"] = str(exc)
        out[code] = entry
    _write_json(work.published, out, indent=1)
    have_wd = sum(1 for e in out.values() if e.get("wikidata_primary"))
    have_wp = sum(1 for e in out.values() if (e.get("wikipedia") or {}).get("area_km2")
                  or (e.get("wikipedia") or {}).get("area_total_km2"))
    print(len(out), "codes;", have_wd, "with a Wikidata area;", have_wp, "with an infobox area")
    return out


def published(pub: dict) -> tuple[dict | None, list[dict]]:
    """(the primary published figure, every candidate figure) with where each came from."""
    cands = []
    for v in pub.get("wikidata") or []:
        if v["kind"] in ("whole", "unqualified", "land") and v["km2"] == v["km2"]:
            cands.append({"km2": v["km2"], "from": f"Wikidata {pub.get('wikidata_item', '')} P2046 ({v['kind']}"
                          + (f", {v['when']}" if v["when"] else "") + ")", "kind": v["kind"]})
    w = pub.get("wikipedia") or {}
    for key, kind in (("area_km2", "total"), ("area_total_km2", "total"), ("area_land_km2", "land"),
                      ("area_data2", w.get("area_label2", "second row"))):
        if w.get(key):
            refs = ",".join(w[key]["ref_kinds"]) or "no ref in the infobox"
            cands.append({"km2": w[key]["km2"], "from": f"English Wikipedia infobox {key} [{refs}] {w['cite']}",
                          "kind": kind, "refs": w[key]["refs"][:3]})
    prim = None
    wp = pub.get("wikidata_primary")
    if wp:
        prim = {"km2": wp["km2"], "from": f"Wikidata {pub.get('wikidata_item', '')} P2046 ({wp['kind']}"
                + (f", {wp['when']}" if wp["when"] else "") + ")", "kind": wp["kind"]}
    elif cands:
        prim = cands[0]
    return prim, cands


# =========================================================================== geometry the later steps read

def load_geoms(geom_dir: Path, code: str):
    """A card's projected outlines as measure stored them, less parts under one rendered pixel."""
    import shapely
    path = Path(geom_dir) / f"{code}.pkl"
    if not path.exists():
        return None
    with open(path, "rb") as fh:
        d = pickle.load(fh)
    px = d["px"]
    return {s: drop_subpixel(shapely.from_wkb(b), px) for s, b in d["geoms"].items()}


def load_crs(geom_dir: Path, code: str):
    path = Path(geom_dir) / f"{code}.pkl"
    with open(path, "rb") as fh:
        return pickle.load(fh)["crs"]


def extra_geom(geoms_extra: Path, code: str, s: str):
    import shapely
    p = Path(geoms_extra) / f"{code}-{s}.wkb"
    return shapely.from_wkb(p.read_bytes()) if p.exists() else None


# =========================================================================== step 4: extra

_X: dict = {}


def _init_extra(config_path: str, analysis_path: str, geom_dir: str, geoms_extra: str) -> None:
    import pyogrio

    from . import level0
    from .config import RunConfig

    cfg = RunConfig.load(Path(config_path))
    data = Path(cfg.data_dir)
    c = pyogrio.read_dataframe(cgaz_path(data))
    # CGAZ's CRS is overridden to EPSG:4326 rather than reprojected from what the file declares,
    # as the report was measured; the coordinates are lon/lat.
    _X["cgaz"] = c.set_crs(4326, allow_override=True)
    _X["wb"] = pyogrio.read_dataframe(level0.wb_path(data)).to_crs(4326)
    _X["analysis"] = json.loads(Path(analysis_path).read_text(encoding="utf-8"))["countries"]
    _X["geom_dir"] = Path(geom_dir)
    _X["geoms_extra"] = Path(geoms_extra)


def extra_one(code):
    """The sixth and seventh sources for one card, against the five's consensus."""
    import shapely

    from .worldbank import CODE_ALIASES
    t0 = time.time()
    out = {"code": code, "sources": {}, "join": {}}
    try:
        a = _X["analysis"].get(code) or {}
        px = a.get("px_m")
        pk = _X["geom_dir"] / f"{code}.pkl"
        if not pk.exists() or not px:
            out["error"] = "no stored outlines"
            return out
        crs = load_crs(_X["geom_dir"], code)
        geoms = load_geoms(_X["geom_dir"], code)
        excluded = set(a.get("excluded_from_consensus") or [])
        pool = [s for s in a["sources"] if s not in excluded and s in geoms and s in SOURCES]
        raw = {}
        cg = _X["cgaz"]
        rows = cg[(cg["shapeGroup"] == code) & (cg["shapeType"] == "ADM0")]
        if len(rows):
            raw["cgaz"] = polygonal(shapely.union_all(rows.geometry.make_valid().values))
            out["join"]["cgaz"] = f"shapeGroup = {code}, shapeType ADM0 ({len(rows)} rows)"
        else:
            out["join"]["cgaz"] = "no ADM0 row with this shapeGroup"
        wcode = CODE_ALIASES.get(code, code)
        wb = _X["wb"]
        rows = wb[wb["ISO_A3"] == wcode]
        if len(rows):
            raw["wb"] = polygonal(shapely.union_all(rows.geometry.make_valid().values))
            out["join"]["wb"] = (f"ISO_A3 = {wcode} ({len(rows)} rows: {', '.join(sorted(rows['ADM0CD_c'].astype(str)))})"
                                 if "ADM0CD_c" in rows else f"ISO_A3 = {wcode}")
        else:
            out["join"]["wb"] = f"no row with ISO_A3 = {wcode}"
        for s, g in raw.items():
            if g is None or g.is_empty:
                continue
            area, med, n = geodesic(g)
            e = {"area_km2": area, "spacing_m": med, "vertices": n}
            p = project(g, crs)
            if p is not None:
                p = polygonal(shapely.simplify(p, max(SIMPLIFY_PX * px, SIMPLIFY_MIN_M), preserve_topology=True))
                p = drop_subpixel(p, px)
                if pool:
                    e["test"] = test_against(p, [geoms[o] for o in pool], pool, px, EXTRA_MATCH_PX)
                _X["geoms_extra"].mkdir(parents=True, exist_ok=True)
                (_X["geoms_extra"] / f"{code}-{s}.wkb").write_bytes(shapely.to_wkb(p))
            out["sources"][s] = e
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"{exc} {traceback.format_exc()[-800:]}"
    out["seconds"] = round(time.time() - t0, 1)
    return out


def run_extra(work: Work, only=None, jobs: int = 6, config: Path = CONFIG) -> None:
    if not work.analysis.exists():
        raise SystemExit(f"{work.analysis} is not there: run --analyse first")
    analysis = json.loads(work.analysis.read_text(encoding="utf-8"))["countries"]
    # A card is done where its line holds no '"error"' anywhere - a text test, kept equivalent
    # here by reading the records.
    done = _done(work.extra)
    todo = [c for c in (only or sorted(analysis)) if c not in done]
    todo.sort(key=lambda c: (c not in HEAVY_EXTRA, c))
    print(len(todo), "to measure", flush=True)
    args = (str(config), str(work.analysis), str(work.geoms), str(work.geoms_extra))
    if jobs <= 1:
        _init_extra(*args)
        for c in todo:
            r = extra_one(c)
            _append(work.extra, r)
            print(r["code"], r.get("seconds"), (r.get("error") or "")[:200], flush=True)
        return
    from multiprocessing import Pool
    with Pool(jobs, initializer=_init_extra, initargs=args) as pool:
        for r in pool.imap_unordered(extra_one, todo):
            _append(work.extra, r)
            print(r["code"], r.get("seconds"), (r.get("error") or "")[:200], flush=True)


def read_extra(work: Work) -> dict[str, dict]:
    out = {}
    if work.extra.exists():
        for line in work.extra.read_text(encoding="utf-8").splitlines():
            x = json.loads(line)
            out[x["code"]] = x.get("sources", {})
    return out


# =========================================================================== step 5: posfix

def per_landmass(geoms: dict, a: dict) -> dict:
    """Position per landmass, for a card whose outline is several landmasses.

    A single centroid of a scattered unit (Bonaire, Saba and Sint Eustatius; the US Minor Outlying
    Islands; Tokelau's three atolls) moves by hundreds of pixels when one source's majority region
    drops a sliver of one island, which is not a position error on the card. So the parts every
    source draws are grouped into landmasses (anything within POSFIX_REACH_PX of each other), and
    position is the area-weighted mean of the per-landmass centroid offsets. ``geoms`` holds every
    source's outline, the extra two included; ``a`` is the card's analysis row."""
    import shapely
    px = a["px_m"]
    reach = POSFIX_REACH_PX * px
    res: dict = {}
    allg = [g for g in geoms.values() if g is not None]
    if not allg:
        return res
    clusters = shapely.get_parts(shapely.union_all([shapely.buffer(g, reach, quad_segs=2) for g in allg]))
    if len(clusters) < 2:
        return {"clusters": 1}
    res["clusters"] = int(len(clusters))
    for s, e in a["sources"].items():
        t = e.get("test") or {}
        pool = t.get("consensus_of") or []
        if s not in geoms or not pool:
            continue
        num = den = 0.0
        for cl in clusters:
            gs = polygonal(shapely.intersection(geoms[s], cl))
            os_ = [polygonal(shapely.intersection(geoms[o], cl)) for o in pool if o in geoms]
            os_ = [o for o in os_ if o is not None and not o.is_empty]
            if gs is None or gs.is_empty or not os_:
                continue      # composition, reported elsewhere
            c = against_consensus(gs, os_)
            if c is None:
                u = shapely.union_all(os_)
                off = shapely.distance(gs.centroid, u.centroid)
                w = u.area
            else:
                off, w = c["centroid_offset_m"], c["consensus_km2"] * 1e6
            num += off * w
            den += w
        if den:
            res[s] = num / den / px
    return res


def _posfix_work(args):
    code, a, geom_dir, geoms_extra = args
    try:
        geoms = load_geoms(Path(geom_dir), code) or {}
        for s in ("wb", "cgaz"):
            g = extra_geom(Path(geoms_extra), code, s)
            if g is not None:
                geoms[s] = g
        return code, per_landmass(geoms, a)
    except Exception as exc:  # noqa: BLE001
        return code, {"error": str(exc)}


def run_posfix(work: Work, only=None, jobs: int = 6) -> None:
    if not work.analysis.exists():
        raise SystemExit(f"{work.analysis} is not there: run --analyse first")
    A = json.loads(work.analysis.read_text(encoding="utf-8"))["countries"]
    done = json.loads(work.posfix.read_text(encoding="utf-8")) if work.posfix.exists() else {}
    todo = [(c, a, str(work.geoms), str(work.geoms_extra)) for c, a in A.items()
            if (not only or c in only) and c not in done and any(
                ((e.get("test") or {}).get("centroid_px") or 0) > POSFIX_TRIGGER_PX for e in a["sources"].values())]
    print(len(todo), "cards", flush=True)

    def record(code, res):
        done[code] = res
        _write_json(work.posfix, done, indent=0)
        print(code, res, flush=True)
    if jobs <= 1:
        for item in todo:
            record(*_posfix_work(item))
        return
    from multiprocessing import Pool
    with Pool(jobs) as pool:
        for code, res in pool.imap_unordered(_posfix_work, todo):
            record(code, res)


# =========================================================================== step 6: pool change

def pool_changes(old: dict, new: dict) -> list[str]:
    """The cards whose consensus pool (``excluded_from_consensus``) differs between two analyses."""
    return sorted(c for c in new if (old.get(c) or {}).get("excluded_from_consensus")
                  != new[c].get("excluded_from_consensus"))


def run_poolchange(work: Work, drop: bool = False) -> list[str]:
    old = json.loads(work.analysis_prev.read_text(encoding="utf-8"))["countries"]
    new = json.loads(work.analysis.read_text(encoding="utf-8"))["countries"]
    changed = pool_changes(old, new)
    print(len(changed), " ".join(changed))
    if drop:
        from . import safewrite
        if work.extra.exists():
            lines = [line + "\n" for line in work.extra.read_text(encoding="utf-8").splitlines()
                     if json.loads(line)["code"] not in changed]
            safewrite.write_text(work.extra, "".join(lines), encoding="utf-8", newline="\n")
        if work.posfix.exists():
            p = json.loads(work.posfix.read_text(encoding="utf-8"))
            for c in changed:
                p.pop(c, None)
            _write_json(work.posfix, p, indent=0)
        print("dropped")
    return changed


# =========================================================================== step 7: analyse

def _extent(e: dict, area: float, prim, cands) -> None:
    e["extent_rel"] = (area - prim["km2"]) / prim["km2"]
    best = min(cands or [prim], key=lambda c: abs(area - c["km2"]) / c["km2"])
    e["extent_best_rel"] = (area - best["km2"]) / best["km2"]
    e["extent_best_against"] = best["from"]
    e["extent_fail"] = abs(e["extent_best_rel"]) > EXTENT_TOL


def economy(sources: dict, names, px: float) -> tuple[str, str]:
    """Among ``names``: the coarsest whose median vertex spacing is within one pixel, else the finest."""
    fine_enough = [s for s in names if sources[s]["spacing_m"] <= px]
    if fine_enough:
        return (max(fine_enough, key=lambda s: sources[s]["spacing_m"]),
                "coarsest passing source whose median vertex spacing is within one rendered pixel")
    return (min(names, key=lambda s: sources[s]["spacing_m"]),
            "no passing source resolves to a pixel; the finest passing source")


def analyse(rec: dict, pub: dict, th: Thresholds, geoms: dict | None, extra: dict | None = None,
            posfix: dict | None = None, cache: dict | None = None) -> dict:
    """One card's verdicts (analyse.py's ``analyse``). ``geoms``: its projected outlines as
    `load_geoms` gives them; ``extra``: its CGAZ and World Bank figures; ``posfix``: its
    per-landmass positions; ``cache``: round two, keyed on card, source, pool, match_px and the
    measure's timing."""
    import shapely
    cache = {} if cache is None else cache
    extra = extra or {}
    fix = posfix or {}
    code = rec["code"]
    px = rec.get("px_m")
    per = rec.get("per_source") or {}
    prim, cands = published(pub)
    out = {"code": code, "px_m": px, "main_m_per_px": rec.get("main_m_per_px"),
           "detail_m_per_px": rec.get("detail_m_per_px"),
           "published": prim, "published_candidates": cands, "join": rec.get("join"), "render": rec.get("render"),
           "sources": {}}
    if rec.get("error"):
        out["error"] = rec["error"][:300]
        return out
    # extent
    for s, p in per.items():
        e = {"area_km2": p["area_km2"], "spacing_m": p["spacing_m"], "vertices": p["vertices"],
             "spacing_px": p["spacing_m"] / px if px else None}
        if prim:
            _extent(e, p["area_km2"], prim, cands)
        else:
            e["extent_fail"] = None
        e["round1"] = {k: p.get(k) for k in ("k_others", "sd_km2", "sd_share", "sd_px", "centroid_offset_m",
                                             "centroid_px", "outside_consensus_km2")}
        out["sources"][s] = e
    # round two: sources grossly wrong in round one (or on extent) leave the consensus
    # A round-one figure is itself contaminated by the grossly wrong source (Natural Earth's
    # Christmas Island pushed GADM and Overture over 3 px against a consensus it was part of), so a
    # source leaves on round one only when it is also at least twice the median source's figure.
    r1 = sorted((e["round1"].get("sd_px") or 0) for e in out["sources"].values())
    med = r1[len(r1) // 2] if r1 else 0
    gross = {s for s, e in out["sources"].items()
             if e.get("extent_fail")
             or (((e["round1"].get("sd_share") or 0) > th.gross_share or (e["round1"].get("sd_px") or 0) > th.gross_px)
                 and (e["round1"].get("sd_px") or 0) >= 2 * med)}
    clean = [s for s in out["sources"] if s not in gross]
    geoms = geoms or {}
    out["excluded_from_consensus"] = sorted(gross) if len(clean) >= 2 else []
    for s, e in out["sources"].items():
        r = dict(e["round1"])
        pool = [o for o in (clean if len(clean) >= 2 else out["sources"]) if o != s and o in geoms]
        key = f"{code}|{s}|{','.join(pool)}|{th.match_px}|{rec.get('seconds')}"
        if key in cache:
            r = cache[key]
        elif s in geoms and pool:
            r = test_against(geoms[s], [geoms[o] for o in pool], pool, px, th.match_px)
            cache[key] = r
        elif not pool:
            r = {"k_others": 0}
        # else (the source has no stored outline but a pool exists): the round-one figures stand,
        # as the report was measured.
        e["test"] = r
    # the extra sources (CGAZ, World Bank): measured against the same consensus, never part of it
    out["consensus_pool"] = clean if len(clean) >= 2 else list(out["sources"])
    for s, x in extra.items():
        e = {"area_km2": x["area_km2"], "spacing_m": x["spacing_m"], "vertices": x["vertices"],
             "spacing_px": x["spacing_m"] / px if px else None, "candidate": s != "cgaz",
             "test": x.get("test") or {"k_others": 0}}
        if prim:
            _extent(e, x["area_km2"], prim, cands)
        out["sources"][s] = e
    # How big the unit's largest visible part is, in rendered pixels: a symmetric difference as a
    # share of the area means something only where the shape is large enough to be seen.
    sizes = sorted(float(shapely.area(shapely.get_parts(geoms[o])).max()) for o in out["consensus_pool"] if o in geoms)
    out["largest_part_px2"] = sizes[len(sizes) // 2] / (px * px) if sizes else None
    for s, e in out["sources"].items():
        r = e["test"]
        k = r.get("k_others") or 0
        e.setdefault("candidate", True)
        e["corroborated"] = k > 0
        fails = []
        if e.get("extent_fail"):
            fails.append("extent")
        if k:
            if r.get("disjoint"):
                fails.append("ground")
            elif (r.get("sd_px") or 0) > th.sd_px:
                fails.append("ground")
            elif (r.get("sd_share") or 0) > th.sd_share and (out["largest_part_px2"] or 0) >= th.visible_px2:
                fails.append("ground")
            pos = r.get("centroid_px") or 0
            if (fix.get("clusters") or 1) > 1 and s in fix:
                # several landmasses: the area-weighted per-landmass offset (posfix)
                e["position_px_single_centroid"] = pos
                pos = fix[s]
                e["position_landmasses"] = fix["clusters"]
            e["position_px"] = pos
            if pos > th.centroid_px:
                fails.append("position")
        e["fails"] = fails
        e["passes"] = not fails
        e["composition_differs"] = bool(k and (r.get("composition_share") or 0) > th.composition)
    # economy among the passers
    passers = [s for s, e in out["sources"].items() if e["passes"] and e["candidate"]]
    out["passers"] = passers
    if passers:
        out["recommended"], out["recommended_why"] = economy(out["sources"], passers, px)
    else:
        out["recommended"] = None
        # Nothing passes all three. Where sources fail only on position by a few pixels - they agree
        # on extent and ground and disagree among themselves about where the edge is - the published
        # area is the tie-breaker, provisional until Jens Nordmark (@nordmarj) confirms it.
        near = [s for s, e in out["sources"].items()
                if set(e["fails"]) <= {"position"} and (e.get("position_px") or 0) <= th.near_px
                and e.get("candidate", True) and e.get("extent_best_rel") is not None]
        if near:
            pick = min(near, key=lambda s: abs(out["sources"][s]["extent_best_rel"]))
            out["provisional"] = pick
            out["provisional_why"] = (f"no source passes; {', '.join(near)} fail only on position by at most "
                                      f"{th.near_px:g} px, and {pick} is closest to the published area")
    # the same rule over the five candidate sources, the World Bank left out
    five = [s for s in passers if s != "wb"]
    out["recommended_five"] = economy(out["sources"], five, px)[0] if five else None
    ne = out["sources"].get("ne")
    out["ne_fails"] = ne["fails"] if ne else ["absent"]
    return out


def run_analyse(work: Work, th: Thresholds, only=None) -> dict:
    pub = json.loads(work.published.read_text(encoding="utf-8"))
    recs = read_measure(work)
    extra = read_extra(work)
    posfix = json.loads(work.posfix.read_text(encoding="utf-8")) if work.posfix.exists() else {}
    cache = json.loads(work.cache.read_text(encoding="utf-8")) if work.cache.exists() else {}
    results = {}
    previous = None
    if work.analysis.exists():
        previous = json.loads(work.analysis.read_text(encoding="utf-8"))
        # Kept for --poolchange, which compares it with the new analysis.
        shutil.copyfile(work.analysis, work.analysis_prev)
    if only and previous and previous.get("thresholds") == th.as_report():
        # A run restricted to named cards replaces their rows and keeps the rest.
        results = dict(previous["countries"])
    from . import safewrite
    for c, r in sorted(recs.items()):
        if only and c not in only:
            continue
        t0 = time.time()
        results[c] = analyse(r, pub.get(c, {}), th, load_geoms(work.geoms, c), extra.get(c), posfix.get(c), cache)
        if time.time() - t0 > 5:
            print(f"  {c} took {time.time() - t0:.0f}s", flush=True)
            safewrite.write_text(work.cache, json.dumps(cache), encoding="utf-8")
    results = dict(sorted(results.items()))
    safewrite.write_text(work.cache, json.dumps(cache), encoding="utf-8")
    _write_json(work.analysis, {"thresholds": th.as_report(), "countries": results}, indent=1)
    cover = {s: sum(1 for r in results.values() if s in r["sources"]) for s in ALL_SOURCES}
    fails = {s: sum(1 for r in results.values() if s in r["sources"] and not r["sources"][s]["passes"])
             for s in ALL_SOURCES}
    print("covers", cover)
    print("fails ", fails)
    ne_fail = [c for c, r in results.items() if r["ne_fails"] and r["ne_fails"] != ["absent"]]
    print("NE fails", len(ne_fail), ne_fail)
    if previous:
        changed = pool_changes(previous["countries"], results)
        if changed:
            print(f"consensus pool changed on {len(changed)}: {' '.join(changed)} - "
                  f"`--poolchange --drop`, then --extra, --posfix and --analyse again")
    return results


# =========================================================================== step 8: report

def _f(x, n=2):
    if x is None:
        return "-"
    if isinstance(x, float):
        if abs(x) >= 1000:
            return f"{x:,.0f}"
        return f"{x:.{n}f}" if abs(x) >= 0.01 or x == 0 else f"{x:.3g}"
    return str(x)


def _km2(x):
    if x is None:
        return "-"
    if x >= 100:
        return f"{x:,.0f}"
    if x >= 1:
        return f"{x:.2f}"
    return f"{x:.3f}"


def severity(r, th: dict):
    e = r["sources"].get("ne")
    if not e or e["passes"]:
        return -1
    t = e.get("test") or {}
    vis = (r.get("largest_part_px2") or 0) >= th["visible_px2"]
    return max(abs(e.get("extent_best_rel") or 0), (t.get("sd_share") or 0) if vis else 0,
               (t.get("sd_px") or 0) / 10, (e.get("position_px") or 0) / 20)


def card_names() -> dict[str, str]:
    """Each country card's name from regions.tsv, for the Markdown only. The file is read twice, as
    the report was first made: column 1 for every country row first, then `placeEng` where filled."""
    path = datasets.tables() / "regions.tsv"
    names: dict[str, str] = {}
    if not path.exists():
        return names
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    for line in lines:
        cells = line.split("\t")
        if cells and cells[0] and len(cells) > 1 and "." not in cells[0] and "-" not in cells[0]:
            names.setdefault(cells[0], cells[1])
    header = lines[0].split("\t") if lines else []
    col = header.index("placeEng") if "placeEng" in header else 1
    for line in lines:
        cells = line.split("\t")
        if len(cells) > col and cells[0] and "." not in cells[0] and "-" not in cells[0] and cells[col]:
            names[cells[0]] = cells[col]
    return names


METHOD = {
    "sources": {
        "ne": "Natural Earth 10m admin_0_countries + map_units, exactly as the card draws it: BoundaryStore.from_config(cfg).record(code).geometry",
        "gadm": "GADM 4.1 gadm41_<code>.gpkg layer ADM_ADM_0; code via boundaries.GADM_CODE_ALIASES (KOS->XKO, CYN->ZNC), and CLP->XCL, PGA->XSP as stated in boundaries.py's comments on the removed aliases",
        "gb": "geoBoundaries gbOpen ADM0, data/boundaries/geoboundaries/geoBoundaries-<code>-ADM0.geojson",
        "cod": "OCHA COD-AB global edition, admin0 where iso3 = <code>",
        "ovt": "Overture division_area of the pinned release (overture.RELEASE; the report's editions name it), subtype country/dependency, is_land, country = alpha-2 from store.alpha3_to_alpha2() (register fallback)",
        "wb": "World Bank Official Boundaries admin 0 (v3), ISO_A3 = <code> (worldbank.CODE_ALIASES KOS->XKX), every row unioned; optional candidate, never in the consensus",
        "cgaz": "geoBoundaries CGAZ ADM0 (US DoS LSIB), shapeGroup = <code> and shapeType ADM0; an area/ground vote only, never a candidate and never in the consensus",
    },
    "published_area": "Wikidata P2046 best rank from reports/wikidata.json: whole, else unqualified, else land; latest date. The extent test takes the closest of every candidate figure (Wikidata whole/land/unqualified and the stored English infobox's area_km2 / area_total_km2 / area_land_km2 / second row).",
    "pixel": "One rendered pixel of the card's finest view: the detail panel where build/media/index.json says the card has one (square extent max(bbox of render.primary_frame, min_extent_m 40 km) x (1 + 2 x 0.25), over panel_px = 0.5 x (768 - 3 x 0.022 x 768) = 358.7 px, median over sources), else the main map (canvas_km / map width, the 392 px gutter taken off).",
    "consensus": "For each source, the other sources' coverage: ground covered by a strict majority, with ties (even counts) counted half. Round two drops sources that fail extent, or whose round-one symmetric difference exceeds 0.9 of the area or 3 px of edge, from everyone's consensus, where at least two others remain.",
    "composition": "Whole parts one side draws and the other does not (more than 2 px apart) are separated out as composition (Svalbard in Natural Earth's Norway) and reported, not failed; ground and position are measured on the parts both draw.",
    "ground": "symmetric difference against the consensus, as a mean edge displacement (area / consensus perimeter at half-pixel simplification) in pixels, and as a share of the consensus area",
    "position": "distance between the source's area centroid and the consensus centroid, in pixels, in the card's own LAEA projection",
    "fineness": "median geodesic spacing between consecutive vertices of the raw outline",
    "economy": "among the passing candidates, the coarsest whose median vertex spacing is within one pixel; if none resolves, the finest passing one",
}


def build_report(analysis: dict, generated: str | None = None) -> dict:
    """The JSON report from an analysis. ``generated`` defaults to today."""
    TH = analysis["thresholds"]
    C = analysis["countries"]
    cover = {s: sum(1 for r in C.values() if s in r["sources"]) for s in ALL_SOURCES}
    fails = {s: collections.Counter() for s in ALL_SOURCES}
    failing: dict[str, list] = {s: [] for s in ALL_SOURCES}
    for code, r in C.items():
        for s, e in r["sources"].items():
            if not e["passes"]:
                failing[s].append(code)
                for k in e["fails"]:
                    fails[s][k] += 1
    ne_fail = sorted(failing["ne"])
    worst = sorted((c for c in ne_fail), key=lambda c: -severity(C[c], TH))[:WORST_SHOWN]
    contested = sorted(c for c in C if c in CONTESTED)
    no_passer = sorted(c for c, r in C.items() if not r.get("recommended"))
    comp = sorted(c for c, r in C.items() if (r["sources"].get("ne") or {}).get("composition_differs"))
    unjoined = collections.defaultdict(list)
    for code, r in C.items():
        for s in ("gadm", "gb", "cod", "ovt"):
            if s not in r["sources"]:
                unjoined[s].append(code)
    for code in C:
        for s in ("wb", "cgaz"):
            if s not in C[code]["sources"]:
                unjoined[s].append(code)
    return {"generated": generated or date.today().isoformat(), "thresholds": TH,
            "method": METHOD, "coverage": cover, "failures": {s: dict(v) for s, v in fails.items()},
            "failing": failing, "worst_ne": worst, "no_passer": no_passer, "contested": contested,
            "ne_composition_differs": comp, "unjoined": dict(unjoined), "countries": C}


def report_markdown(out: dict, names: dict[str, str]) -> str:
    """The Markdown report. The card count and the date are read off the report."""
    TH, C = out["thresholds"], out["countries"]
    cover, failing = out["coverage"], out["failing"]
    fails = {s: collections.Counter(out["failures"].get(s, {})) for s in ALL_SOURCES}
    n = len(C)
    ne_fail = sorted(failing["ne"])
    detail_cards = sum(1 for r in C.values() if r.get("detail_m_per_px"))
    ne_fail_detail = [c for c in ne_fail if C[c].get("detail_m_per_px")]
    L: list[str] = []
    w = L.append
    w("# Level-0 outline sources: the four tests, measured\n")
    w(f"Measured {out['generated']} for every level-0 card ({n}), read-only; figures in `reports/outline_sources.json`. "
      f"Produced by `uv run python -m src.outlines`.\n")
    w("## Coverage and correctness failures\n")
    w("| source | cards drawn | fail | extent | ground | position |")
    w("|---|---|---|---|---|---|")
    for s in ALL_SOURCES:
        w(f"| {LABEL[s]} | {cover[s]} | {len(failing[s])} | {fails[s]['extent']} | {fails[s]['ground']} | {fails[s]['position']} |")
    w("")
    w(f"Natural Earth fails on **{len(ne_fail)}** of {n} cards; {len(ne_fail_detail)} of them are among the {detail_cards} cards with a detail panel "
      f"(1 px = 167 m or finer), where its 1.3-2 km vertex spacing is ten pixels wide.\n")
    w("## Thresholds, and how they were calibrated\n")
    w("- **pixel**: one pixel of the card's finest view - the detail panel where the card has one (167 m for anything under 40 km across), else the main map.")
    w(f"- **extent**: area more than {TH['extent_rel']:.0%} from the closest published figure (Wikidata P2046 best rank; the stored English infobox's figures as further candidates).")
    w(f"- **ground**: symmetric difference against the other sources' majority, expressed as mean edge displacement (area / consensus perimeter), above {TH['sd_px']} px. "
      "A second rule - difference above 50% of the area where the shape is visible - was tried and dropped after looking: every case it alone caught was a thin atoll (IOT, CCK, COK, PLW) where the outlines coincide on the sheet, and the one real case (the Vatican) already fails extent.")
    w(f"- **position**: centroid more than {TH['centroid_px']} px from the consensus centroid, measured per landmass for scattered units. "
      "1 px was tried first: good sources that agree on edges to 0.1-0.2 px still sit 1.1-1.5 px apart at centroid on large countries (Chile, Nepal, Bangladesh), and a single centroid of a scattered unit (BES, UMI, Tokelau) moved by 100+ px when one source's majority lost a sliver of one island. "
      "2 px per landmass keeps San Marino (10 px), Monaco (12 px) and Macau (21 px) failing and lets the agreeing sources through.")
    w("- **consensus**: for each source, ground covered by a strict majority of the others (ties counted half); a source failing extent, or more than 3 px of edge in round one, is dropped from everyone else's consensus.")
    w("- **composition**: whole parts one side draws and the other lacks (more than 2 px apart) are reported, not failed; ground and position are measured on the parts both draw.")
    w("- **economy**: among passing candidates, the coarsest whose median vertex spacing is within one pixel; if none resolves, the finest passing one. CGAZ is measured but never a candidate (area and ground vote only); the World Bank is an optional candidate. Neither joins the consensus.\n")
    w(f"## The {WORST_SHOWN} worst Natural Earth cards\n")
    w("| card | published km2 (source) | NE km2 | NE fails | NE edge px / share | NE centroid px | recommended | its km2 |")
    w("|---|---|---|---|---|---|---|---|")
    for c in out["worst_ne"]:
        r = C[c]
        e = r["sources"]["ne"]
        t = e.get("test") or {}
        pub = r.get("published") or {}
        rec = r.get("recommended") or (r.get("provisional") and r["provisional"] + " (provisional)") or "owner"
        rs = r.get("recommended") or r.get("provisional")
        w(f"| {c} {names.get(c, '')} | {_km2(pub.get('km2'))} ({pub.get('from', '-')}) | {_km2(e['area_km2'])} | {'+'.join(e['fails'])} | "
          f"{_f(t.get('sd_px'))} / {_f(t.get('sd_share'))} | {_f(e.get('position_px'), 1)} | {rec} | {_km2(r['sources'][rs]['area_km2']) if rs else '-'} |")
    w("")
    w("## Recommended source for every card where Natural Earth fails\n")
    w("| card | px (m) | NE fails | passing | recommended | without World Bank | spacing (m) | why |")
    w("|---|---|---|---|---|---|---|---|")
    for c in ne_fail:
        r = C[c]
        rs = r.get("recommended")
        prov = r.get("provisional")
        pick = rs or (f"{prov} (provisional)" if prov else "**owner**")
        why = r.get("recommended_why") or r.get("provisional_why") or "no source passes"
        sp = r["sources"][rs or prov]["spacing_m"] if (rs or prov) else None
        own = " (contested)" if c in CONTESTED else ""
        if c in CONTESTED:
            pick = f"**owner (contested)**; measured: {pick}"
        areas = [r["sources"][s]["area_km2"] for s in (r.get("passers") or [])]
        if len(areas) > 1 and (max(areas) - min(areas)) / min(areas) > PASSER_SPREAD:
            why += f"; the passing sources differ by {(max(areas) - min(areas)) / min(areas):.0%} in area"
        w(f"| {c} {names.get(c, '')}{own} | {r['px_m']:,.0f} | {'+'.join(r['sources']['ne']['fails'])} | {', '.join(r.get('passers') or []) or '-'} | {pick} | {r.get('recommended_five') or '-'} | {_f(sp, 0) if sp else '-'} | {why} |")
    w("")
    rec_counts = collections.Counter(r.get("recommended") or "none" for r in C.values())
    w(f"Over all {n} cards the rule recommends: {', '.join(f'{LABEL.get(k, k)} {v}' for k, v in rec_counts.most_common())}.\n")
    five_counts = collections.Counter(r.get("recommended_five") or "none" for r in C.values())
    w(f"Without the World Bank: {', '.join(f'{LABEL.get(k, k)} {v}' for k, v in five_counts.most_common())}.\n")
    w("## Cards for a ruling\n")
    w("### No source passes\n")
    for c in out["no_passer"]:
        r = C[c]
        bits = "; ".join(f"{s} {'+'.join(e['fails'])}" for s, e in r["sources"].items() if e.get("candidate", True))
        extra_note = f" provisional: {r['provisional']}" if r.get("provisional") else ""
        w(f"- **{c}** {names.get(c, '')}{' (contested: ' + CONTESTED[c] + ')' if c in CONTESTED else ''} - {bits}.{extra_note}")
    w("")
    w("### Claimed versus de facto outlines\n")
    for c in out["contested"]:
        r = C[c]
        areas = ", ".join(f"{s} {_km2(e['area_km2'])}" for s, e in r["sources"].items())
        pub = r.get("published") or {}
        w(f"- **{c}** {CONTESTED[c]}. Published {_km2(pub.get('km2'))} km2; drawn: {areas}.")
    w("")
    w("### Natural Earth's composition differs from the others\n")
    for c in out["ne_composition_differs"]:
        t = C[c]["sources"]["ne"].get("test") or {}
        w(f"- {c} {names.get(c, '')}: NE alone draws {_km2(t.get('only_here_km2'))} km2, the others alone {_km2(t.get('only_there_km2'))} km2")
    w("")
    w("## Every card\n")
    w("| card | px (m) | published km2 | " + " | ".join(LABEL[s] for s in ALL_SOURCES) + " | recommended | without WB |")
    w("|---|---|---|" + "---|" * len(ALL_SOURCES) + "---|---|")
    for c, r in sorted(C.items()):
        cells = []
        for s in ALL_SOURCES:
            e = r["sources"].get(s)
            if not e:
                cells.append("")
                continue
            mark = "ok" if e["passes"] else "+".join(x[:3] for x in e["fails"])
            cells.append(f"{_km2(e['area_km2'])} {mark} {_f(e['spacing_m'], 0)}m")
        pub = (r.get("published") or {}).get("km2")
        rec = r.get("recommended") or (f"{r['provisional']}?" if r.get("provisional") else "owner")
        if c in CONTESTED:
            rec = f"owner (contested), measured {rec}"
        w(f"| {c} | {r['px_m']:,.0f} | {_km2(pub)} | " + " | ".join(cells) + f" | {rec} | {r.get('recommended_five') or '-'} |")
    w("\nEach source cell: area km2, verdict (ok, or ext/gro/pos), median vertex spacing.\n")
    w("## Sources that are copies of each other\n")
    w("Same area to 1 part in 10,000 and the same vertex spacing within 1 m, so the same outline: these are not independent votes, and where one is Natural Earth its copy props up Natural Earth's consensus.\n")
    twins = collections.defaultdict(list)
    for c, r in C.items():
        s = r["sources"]
        for a, b in itertools.combinations(sorted(s), 2):
            x, y = s[a]["area_km2"], s[b]["area_km2"]
            if x and abs(x - y) / x < TWIN_AREA_REL and abs(s[a]["spacing_m"] - s[b]["spacing_m"]) < TWIN_SPACING_M:
                twins[f"{LABEL[a]} = {LABEL[b]}"].append(c)
    for k, v in sorted(twins.items(), key=lambda kv: -len(kv[1])):
        w(f"- {k}: {', '.join(v)}")
    w("")
    w("## Not joined, by source\n")
    for s, codes in out["unjoined"].items():
        w(f"- {LABEL[s]} ({len(codes)}): {', '.join(sorted(codes))}")
    w("")
    return "\n".join(L)


def run_report(work: Work, out_dir: Path) -> dict:
    from . import safewrite
    analysis = json.loads(work.analysis.read_text(encoding="utf-8"))
    out = build_report(analysis)
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_json(out_dir / f"{REPORT_NAME}.json", out, indent=1)
    safewrite.write_text(out_dir / f"{REPORT_NAME}.md", report_markdown(out, card_names()), encoding="utf-8")
    print("worst", out["worst_ne"])
    print("no passer", len(out["no_passer"]), out["no_passer"])
    print("contested", out["contested"])
    print("cover", out["coverage"])
    print("fails", {s: (len(out["failing"][s]), out["failures"][s]) for s in ALL_SOURCES})
    print(f"wrote {out_dir / (REPORT_NAME + '.json')} and .md")
    return out


# =========================================================================== --compare

def _same(a, b, rel: float) -> str:
    """'exact', 'close' (floats within ``rel``) or 'differs'."""
    if a == b:
        return "exact"
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) \
            and not isinstance(b, bool):
        if abs(a - b) <= rel * max(abs(a), abs(b), 1e-12):
            return "close"
    return "differs"


def _flatten(x, prefix=""):
    if isinstance(x, dict):
        out = {}
        for k, v in x.items():
            out.update(_flatten(v, f"{prefix}.{k}" if prefix else str(k)))
        return out
    return {prefix: x}


def compare_rows(new: dict, old: dict, rel: float = 1e-6) -> dict:
    """Two rows of one card compared field by field: ``{"verdicts": [...], "figures": [...],
    "close": n, "exact": n}``, each difference ``(field, new, old)``."""
    fn, fo = _flatten(new), _flatten(old)
    verdict_fields = set(VERDICT_CARD) | {f"sources.{s}.{k}" for s in ALL_SOURCES for k in VERDICT_SOURCE}
    res = {"verdicts": [], "figures": [], "close": 0, "exact": 0}
    for k in sorted(set(fn) | set(fo)):
        a, b = fn.get(k, "<absent>"), fo.get(k, "<absent>")
        how = _same(a, b, rel)
        if how == "exact":
            res["exact"] += 1
        elif how == "close":
            res["close"] += 1
        else:
            top = k.split(".")[0]
            src = ".".join(k.split(".")[:3]) if k.startswith("sources.") else top
            is_verdict = top in VERDICT_CARD or src in verdict_fields or (
                k.startswith("sources.") and len(k.split(".")) == 2)
            res["verdicts" if is_verdict else "figures"].append((k, a, b))
    return res


def compare_reports(new: dict, old: dict, rel: float = 1e-6) -> dict:
    cards = {}
    for code in sorted(set(new["countries"]) | set(old["countries"])):
        if code not in old["countries"]:
            cards[code] = {"only": "new"}
        elif code not in new["countries"]:
            cards[code] = {"only": "stored"}
        else:
            cards[code] = compare_rows(new["countries"][code], old["countries"][code], rel)
    return {"rel": rel, "thresholds_same": new.get("thresholds") == old.get("thresholds"), "cards": cards}


def run_compare(out_dir: Path, stored: Path, work: Work) -> int:
    new = json.loads((out_dir / f"{REPORT_NAME}.json").read_text(encoding="utf-8"))
    old = json.loads(stored.read_text(encoding="utf-8"))
    res = compare_reports(new, old)
    _write_json(work.root / "comparison.json", res, indent=1)
    both = [c for c, r in res["cards"].items() if "only" not in r]
    vd = [c for c in both if res["cards"][c]["verdicts"]]
    fd = [c for c in both if res["cards"][c]["figures"]]
    print(f"{len(both)} cards in both; thresholds {'same' if res['thresholds_same'] else 'DIFFER'}")
    print(f"only in the new report: {[c for c, r in res['cards'].items() if r.get('only') == 'new']}")
    print(f"only in the stored report: {[c for c, r in res['cards'].items() if r.get('only') == 'stored']}")
    print(f"verdicts differ on {len(vd)}: {' '.join(vd)}")
    print(f"figures differ (beyond {res['rel']:g} relative) on {len(fd)}: {' '.join(fd)}")
    print(f"wrote {work.root / 'comparison.json'}")
    return 1 if vd else 0


# =========================================================================== CLI

def _write_json(path: Path, data, indent=None) -> None:
    from . import safewrite
    path.parent.mkdir(parents=True, exist_ok=True)
    safewrite.write_text(path, json.dumps(data, ensure_ascii=False, indent=indent), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="outlines", description=__doc__.split("\n")[0])
    for mode in ("inventory", "measure", "published", "extra", "posfix", "poolchange", "analyse", "report"):
        ap.add_argument(f"--{mode}", action="store_true")
    ap.add_argument("--all", action="store_true",
                    help="measure, published, analyse, extra, analyse, posfix, analyse, report")
    ap.add_argument("--compare", type=datasets.resolve, metavar="REPORT",
                    help="compare the report in --out with REPORT, card by card and field by field")
    ap.add_argument("--only", nargs="+", metavar="ISO3", help="restrict the steps to these cards")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--redo", action="store_true", help="measure again cards already measured")
    ap.add_argument("--drop", action="store_true", help="with --poolchange: drop the changed cards' extra and posfix")
    ap.add_argument("--work", type=datasets.resolve, default=WORK, help="intermediates (default reports/outlines)")
    ap.add_argument("--out", type=datasets.resolve, default=None, help="the report's directory (default reports)")
    ap.add_argument("--config", type=datasets.resolve, default=CONFIG)
    ap.add_argument("--pixels-from", type=datasets.resolve, default=None,
                    help="take each card's pixel from this stored report, not build/media/index.json")
    defaults = Thresholds()
    for name, value in asdict(defaults).items():
        ap.add_argument(f"--{name.replace('_', '-')}", type=float, default=value)
    args = ap.parse_args(argv)
    th = Thresholds(**{k: getattr(args, k) for k in asdict(defaults)})
    work = Work(args.work)
    only = [c.upper() for c in args.only] if args.only else None
    if args.out is None:
        if only and (args.report or args.all):
            ap.error("--report with --only writes a partial report: name its directory with --out "
                     "(reports/outline_sources.json is read whole by level0_derive)")
        args.out = REPORT_DIR
    work.root.mkdir(parents=True, exist_ok=True)
    if args.inventory:
        for k, v in inventory().items():
            print(f"{k:12} {v}")
    if args.all:
        run_measure(work, only, args.jobs, args.redo, args.pixels_from, args.config)
        run_published(work)
        run_analyse(work, th, only)
        run_extra(work, only, args.jobs, args.config)
        run_analyse(work, th, only)
        run_posfix(work, only, args.jobs)
        run_analyse(work, th, only)
        run_report(work, args.out)
    else:
        if args.measure:
            run_measure(work, only, args.jobs, args.redo, args.pixels_from, args.config)
        if args.published:
            run_published(work)
        if args.extra:
            run_extra(work, only, args.jobs, args.config)
        if args.posfix:
            run_posfix(work, only, args.jobs)
        if args.poolchange:
            run_poolchange(work, args.drop)
        if args.analyse:
            run_analyse(work, th, only)
        if args.report:
            run_report(work, args.out)
    if args.compare:
        return run_compare(args.out, args.compare, work)
    return 0


if __name__ == "__main__":
    sys.exit(main())
