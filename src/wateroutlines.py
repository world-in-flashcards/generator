"""The outline of every water of ``physical_features.tsv``, rebuilt from the datasets its row names.

``geomSource`` names the dataset and ``geomId`` the feature in it, or several joined by `` + ``. A water no dataset draws whole is closed by
hand: its row says ``by hand on ... base land``, and ``water_closings.tsv`` holds its limits, each with its source:

- ``box``: two corners, the ground looked at;
- ``limit``: a polygon; the water is what lies inside it. It also cuts a reservoir off at its dams, out of the river it is drawn with;
- ``line``: a closing line from shore to shore, through the points given;
- ``inside``: a point in the water, which picks it out of what the lines leave;
- ``width``: in km; an arm of the sea narrower than this is left out.

A lake drawn from another dataset than Natural Earth's takes the place of the Natural Earth lake ``neId`` names, which the world layer
under every map draws: that one is written to the layer ``replaced``, less where another lake lies in it today (:func:`gives_way`).

Every outline is cleaned the same way (:func:`clean`): simplified to a 4000th of its longer side, its smallest islets of water dropped, no
segment over one degree.

    uv run python -m src.wateroutlines --out build/physical/outlines.gpkg
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import sys
import tempfile
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import shapely

from . import datasets, overture, physical

CLOSINGS = "water_closings.tsv"
KINDS = ("box", "limit", "line", "inside", "width")

IHO, SEAVOX, GOAS = "IHO S-23 v3", "SeaVoX v19", "GOaS v1"
GAZETTEER = "Marine Regions gazetteer"
NE_SEAS, NE_LAKES, NE_PLAYAS = "Natural Earth 5.1.1 marine polys", "Natural Earth 5.1.1 lakes", "Natural Earth 10m playas"
HYDROLAKES = "HydroLAKES 1.0"
OVERTURE_WATER = f"Overture {overture.RELEASE} base water"
OVERTURE_LAND = f"Overture {overture.RELEASE} base land"
BY_HAND = f"by hand on {OVERTURE_LAND}"

# path under data/, the layer's file inside the archive, the id's column
VECTOR_FILES = {
    IHO: ("marine/iho_sea_areas/World_Seas_IHO_v3.zip", "World_Seas_IHO_v3/World_Seas_IHO_v3.shp", "MRGID"),
    SEAVOX: ("marine/seavox/SeaVoX_sea_areas_polygons_v19.zip", "SeaVoX_sea_areas_polygons_v19.shp", "MRGID_SR"),
    GOAS: ("marine/global_oceans_seas/GOaS_v1_20211214_gpkg.zip", "goas_v01.gpkg", "name"),
    HYDROLAKES: ("hydrolakes_inbox/HydroLAKES_polys_v10.gdb.zip", "", "Hylak_id"),
    NE_SEAS: ("boundaries/ne_10m_geography_marine_polys/ne_10m_geography_marine_polys.shp", None, "ne_id"),
    NE_LAKES: ("boundaries/ne_10m_lakes/ne_10m_lakes.shp", None, "ne_id"),
    NE_PLAYAS: ("boundaries/ne_10m_playas/ne_10m_playas.shp", None, "ne_id"),
}
SEAM_DEG = 0.0006            # two pieces of one water this close are joined: about 65 m
FINEST = 0.0008              # no outline is kept finer than this: about 90 m
LAND_CLASSES = ("land", "island", "islet")
LAKES_TODAY = "the lakes there today"
LAKE_CLASSES = ("lake", "reservoir", "water")
NEIGHBOUR_KM2 = 20           # a lake this large keeps its place in a Natural Earth lake that gives way
OWN_SHARE = 0.1              # a lake with more of itself than this inside the outline is the same water, not a neighbour


RULES = 2                    # raise it when the code below draws an outline differently: `ensure` then rebuilds them


class OutlineError(physical.FeatureTableError):
    pass


def split_ids(text: str) -> list[str]:
    return [i.strip() for i in text.split("+") if i.strip() not in ("", "-")]


def areal(geom):
    """The polygons of ``geom``, made valid, as one geometry."""
    parts = [p for p in shapely.get_parts(shapely.make_valid(geom)) if not p.is_empty]
    parts = [q for p in parts for q in (shapely.get_parts(p) if p.geom_type != "Polygon" else [p]) if q.geom_type == "Polygon"]
    return shapely.multipolygons(parts)


def span_deg(geom) -> float:
    """The longer side of the largest part, in degrees of latitude."""
    x0, y0, x1, y1 = max(shapely.get_parts(geom), key=lambda p: p.area).bounds
    return max((x1 - x0) * math.cos(math.radians((y0 + y1) / 2)), y1 - y0)


def tolerance(geom) -> float:
    return min(0.05, max(FINEST, span_deg(geom) / 4000))


def clean(geom):
    """``geom`` for drawing at card scale."""
    geom = shapely.force_2d(geom)
    span, tol = span_deg(geom), tolerance(geom)
    parts = shapely.get_parts(geom)
    largest = max(parts, key=lambda p: p.area)
    kept = [p for p in parts if p.area > (span / 800) ** 2 / 4 or p is largest]
    return areal(shapely.segmentize(areal(shapely.simplify(shapely.multipolygons(kept), tol, preserve_topology=False)), 1.0))


def lighter(geom):
    """``geom`` as read, thinned to a fifth of what :func:`clean` leaves, then made valid: repairing millions of points is what takes long."""
    geom = shapely.force_2d(geom)
    return areal(shapely.simplify(geom, tolerance(geom) / 5, preserve_topology=False))


def join(pieces: list):
    """The pieces of one water as one geometry, the seams between them closed."""
    if len(pieces) == 1:
        return areal(pieces[0])
    fine = [areal(shapely.simplify(p, min(FINEST, tolerance(areal(p))), preserve_topology=False)) for p in pieces]
    whole = shapely.union_all(fine)
    near = seams(fine)
    if near.is_empty:
        return areal(whole)
    strip = shapely.intersection(whole, near)
    closed = shapely.buffer(shapely.buffer(strip, SEAM_DEG, quad_segs=2), -SEAM_DEG, quad_segs=2)
    return areal(shapely.union(whole, closed))


def seams(pieces: list):
    """The ground along the edges two pieces share. Only there can a seam be left, and closing it along a whole coast takes minutes."""
    found = []
    for i, a in enumerate(pieces):
        rings = shapely.get_rings(shapely.get_parts(a))
        points, ring = shapely.get_coordinates(rings, return_index=True)
        same = ring[1:] == ring[:-1]
        edges = shapely.linestrings(np.stack([points[:-1][same], points[1:][same]], axis=1))
        for b in pieces[i + 1:]:
            shapely.prepare(b)
            found.append(edges[shapely.dwithin(b, edges, 3 * SEAM_DEG)])
    edges = np.concatenate(found) if found else np.array([])
    return shapely.union_all(shapely.buffer(edges, 6 * SEAM_DEG, quad_segs=2))


# --- the hand-drawn limits ---------------------------------------------------------------------------------------------------------

def load_closings(path: Path | None = None) -> dict[str, list[dict]]:
    """``code -> its limits`` from ``water_closings.tsv``, the points read."""
    path = path or datasets.tables(CLOSINGS)
    out: dict[str, list[dict]] = {}
    with open(path, encoding="utf-8-sig", newline="") as fh:
        for n, row in enumerate(csv.DictReader(fh, delimiter="\t", quoting=csv.QUOTE_NONE), start=2):
            kind = row["kind"]
            if kind not in KINDS:
                raise OutlineError(f"{path}:{n}: {kind!r} is none of {', '.join(KINDS)}")
            row["value"] = float(row["points"]) if kind == "width" else read_points(row["points"], f"{path}:{n}")
            need = {"box": 2, "inside": 1, "limit": 3, "line": 2, "width": 0}[kind]
            if kind != "width" and (len(row["value"]) < need or kind in ("box", "inside") and len(row["value"]) != need):
                raise OutlineError(f"{path}:{n}: a {kind} of {len(row['value'])} points")
            if not row["source"]:
                raise OutlineError(f"{path}:{n}: a limit with no source")
            out.setdefault(row["code"], []).append(row)
    return out


def read_points(text: str, where: str = "") -> list[tuple[float, float]]:
    """``lat lon; lat lon`` as ``(lon, lat)`` pairs."""
    out = []
    for pair in text.split(";"):
        try:
            lat, lon = (float(v) for v in pair.split())
        except ValueError:
            raise OutlineError(f"{where}: {pair.strip()!r} is not a latitude and a longitude") from None
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise OutlineError(f"{where}: {pair.strip()!r} is off the globe")
        out.append((lon, lat))
    return out


def one(limits: list[dict], kind: str):
    found = [r["value"] for r in limits if r["kind"] == kind]
    if len(found) > 1:
        raise OutlineError(f"{limits[0]['code']}: {len(found)} rows of kind {kind}")
    return found[0] if found else None


def ground_of(limits: list[dict]):
    """The polygon a hand-drawn water is looked for in."""
    if (corners := one(limits, "box")) is not None:
        (x0, y0), (x1, y1) = corners
        return shapely.box(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
    if (ring := one(limits, "limit")) is not None:
        return shapely.Polygon(ring)
    raise OutlineError(f"{limits[0]['code']}: neither a box nor a limit")


def bar(points: list[tuple[float, float]]):
    """A closing line with a breadth, each stretch run 30 m past its ends so that it meets the coast."""
    stretches = []
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        length = math.hypot(x1 - x0, y1 - y0)
        dx, dy = (x1 - x0) / length * 3e-4, (y1 - y0) / length * 3e-4
        stretches.append(shapely.LineString([(x0 - dx, y0 - dy), (x1 + dx, y1 + dy)]))
    return shapely.buffer(shapely.union_all(stretches), 1e-6)


def draw_by_hand(limits: list[dict], land):
    """The water the limits close, on the coast of ``land``. Refused where it runs out to the edge of its box: a line is open."""
    code, ground = limits[0]["code"], ground_of(limits)
    lines = [bar(r["value"]) for r in limits if r["kind"] == "line"]
    sea = shapely.difference(ground, shapely.union_all([land, *lines]))
    if (width := one(limits, "width")) is not None:
        from pyproj import Transformer

        mid = ground.centroid
        plane = f"+proj=laea +lat_0={mid.y:.1f} +lon_0={mid.x:.1f} +units=m"
        there, back = (Transformer.from_crs(a, b, always_xy=True) for a, b in ((4326, plane), (plane, 4326)))
        flat = shapely.transform(sea, there.transform, interleaved=False)
        opened = shapely.buffer(shapely.buffer(flat, -500 * width), 500 * width)
        sea = shapely.transform(shapely.intersection(opened, flat), back.transform, interleaved=False)
    seed = one(limits, "inside")
    if seed is None:
        raise OutlineError(f"{code}: no point inside")
    found = [p for p in shapely.get_parts(areal(sea)) if p.contains(shapely.Point(seed[0]))]
    if len(found) != 1:
        raise OutlineError(f"{code}: the point inside lies on land or on a closing line")
    if one(limits, "box") is not None and shapely.intersects(found[0], shapely.buffer(ground.exterior, 1e-9)):
        raise OutlineError(f"{code}: the water runs to the edge of its box; a closing line does not meet the coast")
    return found[0]


# --- the sources -------------------------------------------------------------------------------------------------------------------

def read_vector(source: str, ids: list[str]) -> dict[str, object]:
    """``id -> geometry`` of the features asked for in one of :data:`VECTOR_FILES`; several features of one id are joined."""
    import pyogrio

    # A shapefile's holes wind the other way, so only those rings are looked into: a sea with 10,000 islands reads in seconds.
    os.environ["OGR_ORGANIZE_POLYGONS"] = "ONLY_CCW"
    where, inner, column = VECTOR_FILES[source]
    path = datasets.path(where)
    if not path.exists():
        raise OutlineError(f"{datasets.label(path)} is missing; {source} draws {len(ids)} waters")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        name = path
        if inner is not None:                    # unpacked first: a read by id jumps about, and a jump in a zip reads it again from the start
            with zipfile.ZipFile(path) as packed:
                packed.extractall(folder)
            name = Path(folder) / inner if inner else next(Path(folder).glob("**/*.gdb"))
        info = pyogrio.read_info(name)
        text = info["dtypes"][list(info["fields"]).index(column)] == "object"
        listed = ", ".join("'" + i.replace("'", "''") + "'" if text else str(int(i)) for i in ids)
        frame = pyogrio.read_dataframe(name, where=f"{column} IN ({listed})", columns=[column])
    out: dict[str, list] = {}
    for value, geom in zip(frame[column], frame.geometry):
        out.setdefault(value if text else str(int(value)), []).append(geom)
    return {k: lighter(v[0]) if len(v) == 1 else areal(shapely.union_all([lighter(g) for g in v])) for k, v in out.items()}


def read_gazetteer(ids: list[str]) -> dict[str, object]:
    out = {}
    for i in ids:
        path = datasets.path(f"marine/gazetteer/geometries/{i}.jsonld")
        if path.exists():
            shapes = json.loads(path.read_text(encoding="utf-8"))["mr:hasGeometry"]
            texts = [re.sub(r"^<[^>]*>\s*", "", s["gsp:asWKT"]) for s in shapes]
            areas = [shapely.from_wkt(t) for t in texts if re.match(r"(MULTI)?POLYGON", t)]
            if areas:
                out[i] = lighter(areas[0])
    return out


def read_overture(kind: str, ids: list[str], threads: int = 3) -> dict[str, object]:
    con = overture_connection(threads)
    rows = con.execute(f"SELECT id, ST_AsWKB(geometry) FROM read_parquet('{overture.parquet_glob(kind, theme='base')}') "
                       f"WHERE id IN ({', '.join(['?'] * len(ids))})", ids).fetchall()
    return {i: lighter(shapely.from_wkb(bytes(g))) for i, g in rows}


def overture_connection(threads: int):
    import duckdb

    con = duckdb.connect()
    con.execute(f"SET threads={int(threads)}; LOAD spatial;")
    return con


def km2(geom) -> float:
    return geom.area * 111.32 ** 2 * math.cos(math.radians((geom.bounds[1] + geom.bounds[3]) / 2))


def read_lakes_today(ids: list[str], threads: int = 3) -> dict[str, object]:
    """``id -> geometry`` of the lakes of :data:`NEIGHBOUR_KM2` or more that lie by the Natural Earth lakes ``ids``, from Overture."""
    boxes = " OR ".join("(bbox.xmin<{2} AND bbox.xmax>{0} AND bbox.ymin<{3} AND bbox.ymax>{1})".format(*map(float, g.bounds))
                        for g in read_vector(NE_LAKES, ids).values())
    rows = overture_connection(threads).execute(
        f"SELECT id, ST_AsWKB(geometry) FROM read_parquet('{overture.parquet_glob('water', theme='base')}') WHERE ({boxes}) "
        f"AND class IN {LAKE_CLASSES} AND ST_GeometryType(geometry) IN ('POLYGON', 'MULTIPOLYGON') "
        f"AND (bbox.xmax - bbox.xmin) * (bbox.ymax - bbox.ymin) > {NEIGHBOUR_KM2 / 111.32 ** 2}").fetchall()
    found = {i: lighter(shapely.from_wkb(bytes(g))) for i, g in rows}
    return {i: g for i, g in found.items() if km2(g) >= NEIGHBOUR_KM2}


def gives_way(old, outline, lakes: list):
    """The Natural Earth lake ``old`` where ``outline`` takes its place. Natural Earth draws some neighbours as one lake (the
    IJsselmeer with the Markermeer): where another lake lies today, the old shape stays, and with it that neighbour."""
    beside = [g for g in lakes if shapely.intersects(g, old) and shapely.intersection(g, outline).area <= OWN_SHARE * g.area]
    if not beside:
        return areal(old)
    return areal(shapely.difference(old, shapely.buffer(shapely.union_all(beside), 5 * SEAM_DEG, quad_segs=2)))


def read_coasts(grounds: dict[str, object], threads: int = 3) -> dict[str, object]:
    """``code -> the land inside its ground``, from Overture's base land."""
    con = overture_connection(threads)
    boxes = " OR ".join("(bbox.xmin<{2} AND bbox.xmax>{0} AND bbox.ymin<{3} AND bbox.ymax>{1})".format(*map(float, g.bounds))
                        for g in grounds.values())
    rows = con.execute(f"SELECT ST_AsWKB(geometry) FROM read_parquet('{overture.parquet_glob('land', theme='base')}') WHERE ({boxes}) "
                       f"AND class IN {LAND_CLASSES} AND ST_GeometryType(geometry) IN ('POLYGON', 'MULTIPOLYGON')").fetchall()
    land = [shapely.from_wkb(bytes(g)) for g, in rows]             # a continent in one piece: cut to the ground before it is repaired
    boxes_of = shapely.bounds(np.array(land, dtype=object)) if land else np.zeros((0, 4))
    out = {}
    for code, ground in grounds.items():
        x0, y0, x1, y1 = ground.bounds
        near = np.nonzero((boxes_of[:, 0] < x1) & (boxes_of[:, 2] > x0) & (boxes_of[:, 1] < y1) & (boxes_of[:, 3] > y0))[0]
        out[code] = shapely.union_all([shapely.make_valid(shapely.clip_by_rect(land[i], x0, y0, x1, y1)) for i in near])
    return out


def _read(task: tuple):
    began = time.monotonic()
    what, found = _read_one(*task)
    return what, found, time.monotonic() - began


def _read_one(what: str, wanted):
    if what == BY_HAND:
        return what, read_coasts(wanted)
    if what == OVERTURE_WATER:
        return what, read_overture("water", wanted)
    if what == OVERTURE_LAND:
        return what, read_overture("land", wanted)
    if what == LAKES_TODAY:
        return what, read_lakes_today(wanted)
    if what == GAZETTEER:
        return what, read_gazetteer(wanted)
    return what, read_vector(what, wanted)


def sources_of(row: dict[str, str]) -> list[str]:
    """The datasets a row's outline is read from: one, or two joined by `` + ``."""
    named = [row["geomSource"]] if row["geomSource"] == BY_HAND else [s.strip() for s in row["geomSource"].split(" + ")]
    known = {*VECTOR_FILES, GAZETTEER, OVERTURE_WATER, OVERTURE_LAND, BY_HAND}
    if unknown := [s for s in named if s not in known]:
        raise OutlineError(f"{row['key']} {row['placeEng']}: no reader for geomSource {', '.join(unknown)}")
    return named


def replaces(row: dict[str, str]) -> list[str]:
    """The Natural Earth lakes whose place the row's outline takes."""
    return split_ids(row["neId"]) if row["kind"] == "lake" and not row["geomSource"].startswith("Natural Earth") else []


def wanted_of(rows: list[dict[str, str]], closings: dict[str, list[dict]]) -> dict[str, object]:
    """``dataset -> what to read of it``: ids, or for the coasts a ground per code."""
    out: dict[str, object] = {}
    for row in rows:
        named, code = sources_of(row), physical.code_of(row)
        if named == [BY_HAND]:
            if code not in closings:
                raise OutlineError(f"{row['key']} {row['placeEng']}: by hand, and {CLOSINGS} has no limits for {code}")
            out.setdefault(BY_HAND, {})[code] = ground_of(closings[code])
            continue
        for source in named:
            out.setdefault(source, set()).update(split_ids(row["geomId"]))
        out.setdefault(NE_LAKES, set()).update(replaces(row))
        out.setdefault(LAKES_TODAY, set()).update(replaces(row))
    return {k: v if k == BY_HAND else sorted(v) for k, v in out.items() if v}


def outline(row: dict[str, str], read: dict[str, dict], closings: dict[str, list[dict]]):
    """One water's outline from what was read, uncleaned."""
    named, code = sources_of(row), physical.code_of(row)
    if named == [BY_HAND]:
        return draw_by_hand(closings[code], read[BY_HAND][code])
    pieces = []
    for i in split_ids(row["geomId"]):
        found = [read[s][i] for s in named if i in read.get(s, {})]
        if not found:
            raise OutlineError(f"{row['key']} {row['placeEng']}: {row['geomSource']} holds no feature {i}")
        pieces.append(found[0])
    whole = join(pieces)
    limit = one(closings.get(code, []), "limit")
    return areal(shapely.intersection(whole, shapely.Polygon(limit))) if limit is not None else whole


def _finish(task: tuple):
    row, read, limits = task
    return row["key"], clean(outline(row, read, limits))


def build(rows: list[dict[str, str]], closings: dict[str, list[dict]], jobs: int = 4, log=print) -> tuple[dict, dict]:
    """``(key -> outline, key -> the Natural Earth lake it replaces)`` of every row."""
    wanted = wanted_of(rows, closings)
    read: dict[str, dict] = {}
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        for done in as_completed([pool.submit(_read, item) for item in wanted.items()]):
            source, found, seconds = done.result()
            read[source] = found
            log(f"{source}: {len(found)}{'' if source == LAKES_TODAY else f' of {len(wanted[source])}'}, {seconds:.0f} s")
        tasks = []
        for row in rows:
            code, ids = physical.code_of(row), set(split_ids(row["geomId"]))
            own = {s: {i: g for i, g in read.get(s, {}).items() if i in ids or s == BY_HAND and i == code} for s in sources_of(row)}
            tasks.append((row, own, {code: closings[code]} if code in closings else {}))
        done = dict(pool.map(_finish, tasks, chunksize=8))
        log(f"{len(done)} outlines cleaned")
    lakes = read.get(NE_LAKES, {})
    replaced = {}
    for row in rows:
        ids = replaces(row)
        if missing := [i for i in ids if i not in lakes]:
            raise OutlineError(f"{row['key']} {row['placeEng']}: neId {', '.join(missing)} is no Natural Earth lake")
        if ids:
            replaced[row["key"]] = gives_way(shapely.union_all([lakes[i] for i in ids]), done[row["key"]],
                                             list(read[LAKES_TODAY].values()))
    return done, replaced


def write(path: Path, outlines: dict, replaced: dict) -> None:
    """The GeoPackage ``src.physical --outlines`` reads."""
    import geopandas as gpd

    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    for layer, shapes in (("outlines", outlines), ("replaced", replaced)):
        keys = sorted(shapes)
        gpd.GeoDataFrame({"key": keys}, geometry=[shapes[k] for k in keys], crs=4326).to_file(path, layer=layer, driver="GPKG")


def digest(rows: list[dict[str, str]], closings: dict[str, list[dict]]) -> str:
    """What the outlines follow from: each row's sources, the limits a person drew, and this module's rules."""
    asked = [[r[c] for c in ("key", "kind", "geomSource", "geomId", "neId")] for r in rows]
    drawn = {code: [[r["kind"], r["points"]] for r in limits] for code, limits in sorted(closings.items())}
    return hashlib.sha256(json.dumps([RULES, overture.RELEASE, asked, drawn]).encode()).hexdigest()[:16]


def ensure(path: Path, rows: list[dict[str, str]], jobs: int = 4, log=print) -> Path:
    """The GeoPackage at ``path``, rebuilt only where what it follows from has moved (a stamp beside it)."""
    closings = load_closings()
    if stray := sorted(set(closings) - {physical.code_of(r) for r in rows}):
        raise OutlineError(f"{CLOSINGS} holds limits for no water of the table: {', '.join(stray)}")
    stamp, now = path.with_suffix(".stamp"), digest(rows, closings)
    if path.exists() and stamp.exists() and stamp.read_text(encoding="utf-8").strip() == now:
        return path
    stamp.unlink(missing_ok=True)
    outlines, replaced = build(rows, closings, jobs, log)
    write(path, outlines, replaced)
    stamp.write_text(now + "\n", encoding="utf-8")
    log(f"{len(outlines)} outlines, {len(replaced)} replaced lakes: {path}")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.wateroutlines", description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, required=True, help="the GeoPackage to write")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args(argv)
    try:
        ensure(args.out, physical.load_table(), args.jobs)
    except OutlineError as problem:
        print(problem, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
