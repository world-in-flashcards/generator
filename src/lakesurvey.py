"""Lakes Natural Earth omits, found world-wide and added to `added_lakes.tsv` by a rule.

**Ruled 2026-09-27 by Jens Nordmark (@nordmarj).** The first 45 rows of `added_lakes.tsv` were
found card by card, on the detail panels Natural Earth's lakes got wrong. A world survey then
found 5,549 more lakes a card would draw by the ordinary lake rule and Natural Earth's 1:10m layer
covers less than half of, and the ruling adds them by rule rather than by hand. A lake from the survey is added when

- **(a)** it reaches at least :data:`MIN_PX` pixels on some card, by the survey's measure: the
  square root of its area over the canvas's metres a pixel, on the main map or the detail panel;
- **(b)** Overture marks none of its polygons salt (`is_salt`) or intermittent (`is_intermittent`),
  and none of its names carries a salt, pan or seasonal word (:data:`SALT_WORDS`);
- **(c)** it is not river water: not a channel of even width (:func:`channel`);
- **(d)** it is not mostly sea: each polygon kept lies at least :data:`MIN_LAND_SHARE` inside
  Natural Earth's countries;

and it is not in :data:`EXCLUDED`, the named list of lakes the rule gets wrong, each with a reason.

Three commands, each writing what the next reads, so the rows are re-derivable end to end:

    uv run python -m src.lakesurvey --canvases --jobs 10   # every card's canvases -> reports/lake_canvases.json
    uv run python -m src.lakesurvey --survey               # the lakes cards would draw -> reports/lake_survey*.
    uv run python -m src.lakesurvey --rule [--apply]       # the rule's rows -> assets/notes/added_lakes.tsv
    uv run python -m src.lakesurvey --replaced             # the Natural Earth lakes they replace -> reports/replaced_lakes.tsv

**The canvases are recorded through the renderer itself** (`render.CANVAS_OBSERVER`), stopped once
the framing is settled and before anything is drawn - a reimplementation of the framing would be
a second framing, and it would drift. **The survey is measured, not evaluated at run time**: a
lake's row lists every card on whose canvas the lake rule draws it, exactly as the hand rows do,
so no card draws it as land beside one that draws it as water. The card test is the lake rule's:
the lake's whole area at least `lake_min_px` pixels squared, and the lake meeting the canvas.

**A rule row is recognised by :data:`RULE_MARK` in its reason**; `--rule --apply` replaces exactly
those rows, and the rule never re-adds a hand row's lake (their polygons are taken out of the
survey). The rule rows go after the hand rows, largest on a card first. **A hand row's lake is
chosen by a person, its cards are measured** (:func:`hand_cards`): `--rule --apply` writes each hand
row's `cards`, and the counts in its evidence, from the same survey the rule rows come from, so a
card or a whole tier added later draws the hand rows' lakes as it draws the rule's. Its name, points
and reason are never touched.

**An added lake replaces Natural Earth's own copy of it** (ruled 2026-11-08 by Jens Nordmark (@nordmarj):
"Overture's replaces NE's"): a Natural Earth lake at least `prepared.LAKE_REPLACED_MIN_SHARE` inside a row's
polygons is not drawn on the cards the row lists (`engine.Card.fill_back`). `--replaced` writes every Natural Earth
lake a row meets, its share inside and the verdict, to `reports/replaced_lakes.tsv`: derived from the geometry, never
read by a build, so the table cannot disagree with what the cards draw.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import replace
from pathlib import Path

from . import safewrite
from . import judgements as _judgements
from . import datasets

REPORTS = Path("reports")
CANVASES_FILE = "lake_canvases.json"
SURVEY_FILE = "lake_survey.tsv"             # one row per lake (a group of touching polygons)
DRAWN_FILE = "lake_survey_drawn.json"       # polygon id -> [[card, role, px], ...]
REPLACED_FILE = "replaced_lakes.tsv"        # each Natural Earth lake an added lake meets, and whether it replaces it
REPLACED_COLUMNS = ("lake", "ne_index", "ne_name", "ne_km2", "inside_share", "outside_km2", "replaced", "cards")

# --- the rule ------------------------------------------------------------------------------------

RULE_DATE = "2026-09-27"
# (a) The smallest a lake may be on its best card, in pixels across (square root of its area over
# the canvas's metres a pixel). Four times the lake rule's own floor (`lake_min_px`, 4): the ruling's
# line between a lake a learner notices missing and one they do not.
MIN_PX = 16.0
# The survey's own line: a lake Natural Earth covers at least half of is Natural Earth's, drawn
# generalised, not omitted. Under it the whole Overture polygon is added beside Natural Earth's -
# the lake rule punches the union, so adding only the part Natural Earth misses would draw the
# same water.
MAX_NE_SHARE = 0.5
# (d) The share of a polygon that must lie inside Natural Earth's countries for it not to be sea.
MIN_LAND_SHARE = 0.5
# (b) A salt, pan or seasonal word in any of a lake's names, in the languages the survey met them
# in: the Maghreb's chott / sebkha / garaet (guerrah), the salar, salina and laguna salada of the
# Americas, the pans of
# southern Africa, Persian namak and kavir, Turkish tuz, Kazakh and Russian sor and solonchak, and
# the words that say water is not always there. Word-bounded, so `Pando` and `Tuzla` pass.
SALT_WORDS = re.compile(
    r"\b(?:salt|saline|salar|salinas?|salines?|salée?s?|salad[ao]s?|salgad[ao]s?|sebkh?a?|sebkhet|sabkh?a|sabkhat|"
    r"chott|shott|garaet|garaat|guerrah|gueraa|playa|pans?|kavir|namak|tuz|tuzlu|sor|"
    r"seasonal|intermittent|ephemeral|temporary|dry)\b"
    r"|солон|солён|соленое|солёное|сор\b|شط|سبخ|ملح|مالح|نمک|فصلی|کویر",
    re.IGNORECASE)
# (c) River water: a channel - long against its width, and as wide along its course as at its
# widest. A lake or a reservoir bulges: its mean width is well under its greatest, however long it
# is (a flooded valley's side arms make that worse, not better). Measured on the lake's largest
# polygon (:func:`channel`): elongation = its greatest extent (the convex hull's diameter) over its
# width (the diameter of the largest circle it holds), and uniformity = its mean width (twice the
# area inside its outer ring over that ring's length) over the same width. Measured over the 383
# lakes of at least 16 px: the Tonle Sap river channel reads 36.9 and 1.19, an unnamed Mekong
# channel 43.6 and 0.76, and no lake or reservoir as long as 15 widths reaches 0.53 (Lake Bunyonyi
# 0.52, Khor al-Zubair 0.45, Randsfjorden 0.43; Hoa Binh 0.21).
CHANNEL_MIN_ELONGATION = 15.0
CHANNEL_MIN_UNIFORMITY = 0.6
CHANNEL_SIMPLIFY_M = 50.0     # the outer ring's length is measured at this detail, not the mirror's

# Lakes the rule gets wrong, keyed on the Overture id of the lake's largest polygon (never a name),
# each with the lake's label and the reason. Checked by eye on 2026-09-27: the 100 largest on a card,
# and every other lake the rule adds whose name, place or OpenStreetMap tags said it might not be a lake.
# The rows: assets/notes/excluded_lakes.tsv.
EXCLUDED: dict[str, tuple[str, str]] = _judgements.loaded()['lakesurvey.EXCLUDED']

# The phrase every rule row's reason carries; `--rule --apply` replaces exactly the rows that do.
RULE_MARK = "under the world lake rule"
REASON = (
    "Natural Earth's 1:10m lakes layer {ne}, so the cards drew it as land; added from Overture's base "
    "water to the main map and the detail panel of every card on which the ordinary lake rule draws "
    "it, " + RULE_MARK + " ruled " + RULE_DATE + " by Jens Nordmark (@nordmarj): at least "
    f"{MIN_PX:g} px on some card, neither salt nor intermittent nor named for a salt pan or seasonal "
    "water, not river water, not mostly sea")

# --- the survey's grouping and measures ---------------------------------------------------------

CELL_DEG = 0.25             # the finest-floor grid the one-pass prefilter reads
COVER_SIMPLIFY_DEG = 0.001  # the Natural Earth and land shares are measured on this simplification
CARD_SIMPLIFY_DEG = 0.0002  # the "meets the canvas" test, about 20 m: under a pixel on every canvas
GROUP_TOUCH_DEG = 0.0005    # polygons this close are one lake (about 50 m)
GROUP_NAME_DEG = 0.05       # ... and polygons of one name this close (about 5 km)
INSIDE_ANOTHER = 0.5        # a polygon less than this share of which lies outside every other water
                            # polygon is part of another lake, and adds nothing of its own


def _log(t0: float, *parts) -> None:
    print(f"[{time.time() - t0:7.1f}s]", *parts, flush=True)


# --- 1. canvases ---------------------------------------------------------------------------------


class _Recorded(Exception):
    """Raised by the observer once a card's canvases are known: nothing is drawn."""


def world_codes(store, cfg) -> list:
    """Every card of a world run: each level-0 unit, its first level where it has one, its second-level cards where
    `second_level_units.tsv` declares a tier (after the first level's; a tier is measured like any other card, so no
    list is re-measured without it), and its defunct units (`defunct.tsv`: rendered though never packaged, so measured
    like any card; ruled 2026-11-02)."""
    from . import secondlevel
    from .codes import parse_one

    alpha2 = store.alpha2_to_alpha3()
    defunct = sorted(getattr(store, "defunct", None) or {})
    codes, seen = [], set()
    for iso3 in store.level0_codes():
        country = parse_one(iso3, alpha2)
        members = [country]
        if iso3 not in store.no_subdivisions:
            try:
                members += store.adm1_codes(iso3, cfg.subdivision_source(iso3))
            except (LookupError, RuntimeError, FileNotFoundError):
                pass
        members += [parse_one(unit.code, alpha2) for unit in secondlevel.of_country(iso3)]
        members += [parse_one(value, alpha2) for value in defunct if store._country_of(value) == iso3]
        for code in members:
            if code.value not in seen:
                seen.add(code.value)
                codes.append(code)
    return codes


def _record_batch(jobs, declined_panels_drawn: bool = False) -> list[tuple[str, dict | None, str | None]]:
    """One process: each job rendered up to the observer, which records and stops it."""
    from . import workers
    from wif_map import render

    render.WEAK_PANELS_DECLINED = not declined_panels_drawn

    got: dict = {}

    def observe(canvases):
        got.update(canvases)
        raise _Recorded()

    render.CANVAS_OBSERVER = observe
    out = []
    try:
        for job in jobs:
            got.clear()
            try:
                workers.render_one(job)
                out.append((job.code, None, "the card drew without reaching the observer"))
            except _Recorded:
                out.append((job.code, dict(got), None))
            except Exception as exc:  # noqa: BLE001 - reported per card, the run goes on
                out.append((job.code, None, f"{type(exc).__name__}: {exc}"[:300]))
    finally:
        render.CANVAS_OBSERVER = None
        render.WEAK_PANELS_DECLINED = True
    return out


def record_canvases(cfg, codes, jobs: int, scratch: Path,
                    declined_panels_drawn: bool = False) -> tuple[dict, dict]:
    """``code -> {"main": ..., "detail": ...}`` for every card, and ``code -> problem``. ``declined_panels_drawn``
    records a weak panel `weak_panel_cards.tsv` declines as if drawn: the lake survey's canvases, so declining a panel
    never removes a lake from another card (ruled 2026-11-22 by Jens Nordmark (@nordmarj))."""
    from . import workers

    render_jobs = [workers.RenderJob(code=c.value, level=c.level.value, country=c.country,
                                     out_path=str(scratch / f"{c.value}-m.png"), config=cfg) for c in codes]
    batches = workers.plan_batches(render_jobs, jobs)
    record, problems = {}, {}
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=max(1, jobs)) as pool:
        futures = [pool.submit(_record_batch, [render_jobs[i] for i in b], declined_panels_drawn) for b in batches]
        for done, future in enumerate(as_completed(futures), start=1):
            for code, canvases, problem in future.result():
                if problem:
                    problems[code] = problem
                else:
                    record[code] = canvases
            _log(t0, f"batch {done}/{len(batches)}: {len(record)} cards recorded, {len(problems)} problems")
    return dict(sorted(record.items())), problems


def canvas_list(record: dict, spec) -> list[dict]:
    """Every canvas: card, role, crs, extent, metres a pixel, lon/lat box, and the lake rule's floor."""
    from wif_map.render import _lonlat_bounds

    out = []
    for card, rec in sorted(record.items()):
        for role in ("main", "detail"):
            c = rec.get(role)
            if not c:
                continue
            out.append({"card": card, "role": role, "crs": c["crs"], "extent": c["extent"], "mpp": c["mpp"],
                        "lonlat": list(_lonlat_bounds(tuple(c["extent"]), c["crs"])),
                        "floor": (spec.lake_min_px * c["mpp"]) ** 2})
    return out


# --- 2. the survey -------------------------------------------------------------------------------


def _kinds_sql() -> str:
    from .boundaries import _overture_water_wanted

    return _overture_water_wanted()


def survey(store, canvases: list[dict], t0: float):
    """Every Overture water polygon of the lake kinds that the lake rule draws on some canvas and
    Natural Earth's lakes cover less than :data:`MAX_NE_SHARE` of: ``(polygons, drawn)``.

    ``polygons`` is a GeoDataFrame with `id`, `kind`, `name`, `name_en`, `wikidata`, `is_salt`,
    `is_intermittent`, `km2`, `ne_share`, `land_share`, `country`; ``drawn`` is polygon id ->
    ``[[card, role, px], ...]``, px the square root of its area over the canvas's metres a pixel.
    """
    import duckdb
    import geopandas as gpd
    import numpy as np
    import pyproj
    import shapely
    from shapely import wkb
    from shapely.geometry import box

    from .boundaries import EQUAL_AREA, overture_water_dir

    where = (overture_water_dir(store.overture_dir) / "*.parquet").as_posix()
    kinds = _kinds_sql()

    # The finest floor over the canvases covering each grid cell.
    nx, ny = int(360 / CELL_DEG), int(180 / CELL_DEG)
    grid = np.full((ny, nx), np.inf)
    for c in canvases:
        x0, y0, x1, y1 = c["lonlat"]
        i0, i1 = max(0, int((x0 + 180) // CELL_DEG)), min(nx - 1, int((x1 + 180) // CELL_DEG))
        j0, j1 = max(0, int((y0 + 90) // CELL_DEG)), min(ny - 1, int((y1 + 90) // CELL_DEG))
        grid[j0:j1 + 1, i0:i1 + 1] = np.minimum(grid[j0:j1 + 1, i0:i1 + 1], c["floor"])

    # One pass over the bounding boxes: a polygon's box area is an upper bound on its own.
    con = duckdb.connect()
    con.execute("SET enable_geoparquet_conversion = false")
    try:
        df = con.execute(f"""SELECT id, bbox.xmin AS x0, bbox.xmax AS x1, bbox.ymin AS y0, bbox.ymax AS y1
                             FROM read_parquet('{where}') WHERE {kinds}""").df()
        _log(t0, "bounding boxes read:", len(df))
        lat = np.radians((df.y0.values + df.y1.values) / 2)
        upper = (df.x1.values - df.x0.values) * 111_320 * np.cos(lat) * (df.y1.values - df.y0.values) * 110_574
        ci0 = np.clip(((df.x0.values + 180) // CELL_DEG).astype(int), 0, nx - 1)
        ci1 = np.clip(((df.x1.values + 180) // CELL_DEG).astype(int), 0, nx - 1)
        rj0 = np.clip(((df.y0.values + 90) // CELL_DEG).astype(int), 0, ny - 1)
        rj1 = np.clip(((df.y1.values + 90) // CELL_DEG).astype(int), 0, ny - 1)
        floor = np.minimum.reduce([grid[rj0, ci0], grid[rj0, ci1], grid[rj1, ci0], grid[rj1, ci1]])
        for k in np.nonzero((ci1 - ci0 > 1) | (rj1 - rj0 > 1))[0]:
            floor[k] = grid[rj0[k]:rj1[k] + 1, ci0[k]:ci1[k] + 1].min()
        keep = df[upper >= floor].assign(floor=floor[upper >= floor])
        _log(t0, "survive the bounding-box floor:", len(keep))
        con.register("keep", keep[["id"]])
        rows = con.execute(f"""SELECT w.id, w.subtype, w.class, w.is_salt, w.is_intermittent,
                                      w.names.primary AS name, w.names.common['en'] AS name_en, w.wikidata, w.geometry
                               FROM read_parquet('{where}') w JOIN keep USING (id) WHERE {kinds}
                               ORDER BY w.id""").df()
    finally:
        con.close()
    geoms = [wkb.loads(bytes(b)) for b in rows.pop("geometry")]
    geo = gpd.GeoDataFrame(rows, geometry=geoms, crs="EPSG:4326")
    geo = geo[geo.geometry.geom_type.isin(["Polygon", "MultiPolygon"])].copy()
    geo["kind"] = geo["subtype"] + "/" + geo["class"]
    geo["km2"] = geo.to_crs(EQUAL_AREA).area / 1e6
    geo = geo.merge(keep[["id", "floor"]], on="id")
    geo = geo[geo.km2 * 1e6 >= geo.floor].reset_index(drop=True)
    _log(t0, "whole area passes the finest floor:", len(geo))

    # Natural Earth's cover and the land share, on a light simplification.
    ea = pyproj.Transformer.from_crs("EPSG:4326", EQUAL_AREA, always_xy=True)

    def ea_km2(g):
        return shapely.transform(g, lambda xy: np.column_stack(ea.transform(xy[:, 0], xy[:, 1]))).area / 1e6

    ne = store.lakes().to_crs("EPSG:4326")
    ne_geoms = [shapely.make_valid(g) for g in ne.geometry.values]
    ne_tree = shapely.STRtree(ne_geoms)
    countries = store.countries().to_crs("EPSG:4326")
    c_geoms = [shapely.make_valid(g) for g in countries.geometry.values]
    c_iso = list(countries["iso3"]) if "iso3" in countries.columns else list(countries.index)
    c_tree = shapely.STRtree(c_geoms)
    simple, ne_share, land_share, country = [], [], [], []
    for n, g in enumerate(geo.geometry.values):
        s = shapely.make_valid(g.simplify(COVER_SIMPLIFY_DEG, preserve_topology=True))
        simple.append(s)
        area = max(ea_km2(s), 1e-9)
        hits = ne_tree.query(s, predicate="intersects")
        cover = ea_km2(s.intersection(shapely.union_all([ne_geoms[h] for h in hits]))) / area if len(hits) else 0.0
        ne_share.append(round(min(1.0, cover), 3))
        land, best, who = 0.0, 0.0, None
        for h in c_tree.query(s, predicate="intersects"):
            a = ea_km2(s.intersection(c_geoms[h]))
            land += a
            if a > best:
                best, who = a, c_iso[h]
        land_share.append(round(min(1.0, land / area), 3))
        country.append(who if who is not None else c_iso[int(c_tree.nearest(s))])
        if n % 2000 == 0:
            _log(t0, "shares", n, "of", len(geo))
    geo = geo.assign(ne_share=ne_share, land_share=land_share, country=country)
    lack = geo.geometry.index[geo.ne_share < MAX_NE_SHARE]
    _log(t0, "Natural Earth covers under half of:", len(lack), "of", len(geo))

    # The lake rule, canvas by canvas: whole area at least the floor, and the lake meeting the canvas.
    cards_simple = {i: shapely.make_valid(geo.geometry.iat[i].simplify(CARD_SIMPLIFY_DEG, preserve_topology=True))
                    for i in lack}
    tree = shapely.STRtree([box(*c["lonlat"]) for c in canvases])
    floors = np.array([c["floor"] for c in canvases])
    lack_arr = np.array(list(lack))
    area_m2 = geo.km2.values * 1e6
    pairs = tree.query(np.array([cards_simple[i].envelope for i in lack_arr]), predicate="intersects")
    pairs = np.vstack([lack_arr[pairs[0]], pairs[1]])
    pairs = pairs[:, area_m2[pairs[0]] >= floors[pairs[1]]]
    _log(t0, "polygon-canvas pairs passing the floor:", pairs.shape[1])
    transformers: dict = {}
    projected: dict = {}
    drawn: dict[str, list] = {}
    for gi, ci in zip(*pairs):
        c = canvases[ci]
        tr = transformers.get(c["crs"])
        if tr is None:
            tr = transformers[c["crs"]] = pyproj.Transformer.from_crs("EPSG:4326", c["crs"], always_xy=True)
        extent = box(*c["extent"])
        g = cards_simple[gi]
        rp = g.representative_point()
        x, y = tr.transform(rp.x, rp.y)
        if not extent.contains(shapely.Point(x, y)):
            key = (gi, c["crs"])
            if key not in projected:
                projected[key] = shapely.make_valid(
                    shapely.transform(g, lambda xy: np.column_stack(tr.transform(xy[:, 0], xy[:, 1]))))
            if not projected[key].intersects(extent):
                continue
        drawn.setdefault(geo.id.iat[gi], []).append(
            [c["card"], c["role"], round(math.sqrt(area_m2[gi]) / c["mpp"], 1)])
    polys = geo[geo.id.isin(drawn)].drop(columns=["floor", "subtype", "class"]).reset_index(drop=True)
    _log(t0, "drawn on some card and under half covered by Natural Earth:", len(polys))
    return polys, {k: drawn[k] for k in sorted(drawn)}


def group(polys, drawn: dict, hand_ids: set[str]):
    """The polygons as lakes: touching or overlapping ones, and ones of one name close together.

    Polygons that are mostly sea (:data:`MIN_LAND_SHARE`) and the polygons a hand row already adds, with any second
    outline of one of those, are left out first. **A lake Overture holds twice is measured once**
    (`boundaries.without_twins`): its second outline lends its names and its salt and seasonal marks, and is written in
    `twins`; the area, the shares and the cards are the counted outline's. Returns ``(lakes, at_sea)``: a list of
    dicts, largest on a card first, and the number of polygons dropped as sea.
    """
    import shapely

    from .boundaries import near_identical, without_twins

    at_sea = int((polys.land_share < MIN_LAND_SHARE).sum())
    by_hand = polys[polys.id.isin(hand_ids)].geometry.values
    polys = polys[(polys.land_share >= MIN_LAND_SHARE) & ~polys.id.isin(hand_ids)]
    if len(by_hand):
        again = {int(i) for i, j in zip(*shapely.STRtree(by_hand).query(polys.geometry.values, predicate="intersects"))
                 if near_identical(polys.geometry.values[i], by_hand[j])}
        polys = polys[[i not in again for i in range(len(polys))]]
    polys = polys.reset_index(drop=True)
    counted = set(without_twins(polys)["id"])
    geoms = polys.geometry.values
    tree = shapely.STRtree(geoms)
    parent = list(range(len(polys)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a, b):
        a, b = find(a), find(b)
        if a != b:
            parent[max(a, b)] = min(a, b)

    for i, j in zip(*tree.query(geoms, predicate="dwithin", distance=GROUP_TOUCH_DEG)):
        if i != j:
            union(i, j)
    names = polys["name"].fillna("").values
    for i, j in zip(*tree.query(geoms, predicate="dwithin", distance=GROUP_NAME_DEG)):
        if i != j and names[i] and names[i] == names[j]:
            union(i, j)
    polys = polys.assign(group=[find(i) for i in range(len(polys))])
    lakes = []
    for _, members in polys.groupby("group"):
        outlines = members.sort_values(["km2", "id"], ascending=[False, True])      # a second outline among them
        members = outlines[outlines.id.isin(counted)]
        big = members.iloc[0]
        cards: dict[str, float] = {}
        roles: dict[str, set] = {}
        for oid in members.id:
            for card, role, px in drawn[oid]:
                cards[card] = max(cards.get(card, 0.0), px)
                roles.setdefault(role, set()).add(card)
        best = max(cards.items(), key=lambda kv: (kv[1], kv[0]))
        names_all = sorted({n for n in outlines["name"].dropna() if n} | {n for n in outlines["name_en"].dropna() if n})
        again = [r for _, r in outlines[~outlines.id.isin(counted)].iterrows() if near_identical(big.geometry, r.geometry)]
        label = next((n for r in (big, *again) for n in (r["name_en"], r["name"]) if isinstance(n, str) and n), "")
        km2 = float(members.km2.sum())
        lakes.append({
            "key": big["id"], "label": label,
            "names": names_all, "country": big["country"], "km2": round(km2, 2),
            "ids": list(members.id), "twins": sorted(set(outlines.id) - counted), "kinds": sorted(set(members.kind)),
            "salt": bool(outlines.is_salt.fillna(False).any()),
            "intermittent": bool(outlines.is_intermittent.fillna(False).any()),
            "ne_share": round(float((members.ne_share * members.km2).sum() / km2), 3),
            "land_share": round(float((members.land_share * members.km2).sum() / km2), 3),
            "max_px": round(best[1], 1), "best_card": best[0],
            "cards": sorted(cards), "main": len(roles.get("main", ())), "detail": len(roles.get("detail", ())),
            "wikidata": sorted({w for w in outlines.wikidata.dropna() if w}),
        })
    lakes.sort(key=lambda r: (-r["max_px"], r["key"]))
    return lakes, at_sea


def salt_word(names: list[str]) -> str | None:
    """The first salt, pan or seasonal word in any of a lake's names, or None."""
    for name in names:
        hit = SALT_WORDS.search(name or "")
        if hit:
            return hit.group(0)
    return None


def channel(lake_geoms) -> tuple[float, float, int]:
    """``(elongation, uniformity, width m)`` of one lake's largest polygon (lon/lat parts in).

    Width is the diameter of the largest circle the polygon holds; elongation its convex hull's
    diameter over that width; uniformity its mean width - twice the area inside its outer ring over
    the ring's length, the ring simplified to :data:`CHANNEL_SIMPLIFY_M` - over the same width. A
    channel of even width reads about 1, a round lake 0.5, a bulging or branching lake less.
    """
    import numpy as np
    import pyproj
    import shapely

    lake = shapely.make_valid(shapely.union_all(list(lake_geoms)))
    c = lake.representative_point()
    tr = pyproj.Transformer.from_crs(
        "EPSG:4326", f"+proj=laea +lat_0={c.y} +lon_0={c.x} +datum=WGS84 +units=m +no_defs", always_xy=True)
    projected = shapely.make_valid(
        shapely.transform(lake, lambda xy: np.column_stack(tr.transform(xy[:, 0], xy[:, 1])))
    ).simplify(CHANNEL_SIMPLIFY_M)
    parts = sorted((q for q in getattr(projected, "geoms", [projected]) if q.geom_type == "Polygon"),
                   key=lambda q: -q.area)
    if not parts:
        return 0.0, 0.0, 0
    big = parts[0]
    width = 2 * shapely.maximum_inscribed_circle(big, tolerance=20).length
    if width <= 0:
        return 0.0, 0.0, 0
    hull = np.asarray(big.convex_hull.exterior.coords)
    diameter = max(float(np.sqrt(((hull[i + 1:] - hull[i]) ** 2).sum(axis=1)).max(initial=0.0))
                   for i in range(len(hull)))
    shell = shapely.Polygon(big.exterior)
    mean = 2 * shell.area / big.exterior.length
    return round(diameter / width, 1), round(mean / width, 2), int(round(width))


def verdict(lake: dict) -> str | None:
    """Why the rule refuses this lake, or None when it adds it. ``lake`` as :func:`group` gives it,
    with `elongation` and `uniformity` filled for a lake that passes (a) and (b)."""
    for oid in (lake["key"], *lake.get("twins", ())):           # an exclusion may name either outline of a lake held twice
        if oid in EXCLUDED:
            return f"excluded: {EXCLUDED[oid][1]}"
    if lake["max_px"] < MIN_PX:
        return f"(a) {lake['max_px']:g} px at most, under {MIN_PX:g}"
    if lake["salt"] or lake["intermittent"]:
        flags = [f for f, on in (("salt", lake["salt"]), ("intermittent", lake["intermittent"])) if on]
        return f"(b) Overture marks it {' and '.join(flags)}"
    word = salt_word(lake["names"])
    if word:
        return f"(b) its name carries `{word}`"
    if lake.get("elongation") is None:
        return "(c) not measured"
    if lake["elongation"] >= CHANNEL_MIN_ELONGATION and lake["uniformity"] >= CHANNEL_MIN_UNIFORMITY:
        return (f"(c) river water: a channel {lake['elongation']:g} widths long and "
                f"{lake['uniformity']:.2f} as wide along its course as at its widest")
    return None


# --- 3. the rows ---------------------------------------------------------------------------------


def _point_in_one(store, geom, oid: str):
    """``(point, id)``: a lon/lat point inside ``geom`` that lies in exactly one Overture water polygon of the lake
    kinds - this one - rounded to five places, and the id of the polygon it draws; or None where no such point exists
    (the polygon is covered by others). A second outline of this lake (`boundaries.near_identical`) is not another
    polygon: `BoundaryStore.added_lake` reads the point the same way, and the id is the counted outline's."""
    import shapely
    from shapely.geometry import Point

    from .boundaries import near_identical, without_twins

    geom = shapely.make_valid(geom)
    x0, y0, x1, y1 = geom.bounds
    near = store.overture_water((x0, y0, x1, y1))
    others = near[near["id"] != oid]
    others = others[others.geometry.intersects(geom)]
    others = others[[not near_identical(geom, g) for g in others.geometry.values]]
    free = geom if others.empty else geom.difference(shapely.union_all(list(others.geometry.values)))
    if free.is_empty or free.area < INSIDE_ANOTHER * geom.area:
        # Mostly inside another water polygon - Lake Zurich's Obersee inside the whole lake, a bay of
        # Lake Geneva inside Geneva's: it adds no lake of its own.
        return None
    parts = sorted(getattr(free, "geoms", [free]), key=lambda q: -q.area)
    for part in parts[:5]:
        for candidate in (part.representative_point(), part.centroid):
            p = Point(round(candidate.x, 5), round(candidate.y, 5))
            hit = without_twins(near[near.geometry.covers(p)])
            if len(hit) == 1 and (hit["id"].iloc[0] == oid or near_identical(geom, hit.geometry.iloc[0])):
                return p, hit["id"].iloc[0]
    return None


def rows_for(store, lakes: list[dict], polys, taken: set[str], t0: float) -> tuple[list[dict], list[str]]:
    """The table rows for the lakes the rule adds, and the problems that kept any out."""
    from . import overture

    by_id = polys.set_index("id")
    rows, problems, used = [], [], set(taken)
    for lake in lakes:
        points, kept = [], []
        for oid in lake["ids"]:
            found = _point_in_one(store, by_id.loc[oid].geometry, oid)
            if found is None or found[1] in kept:
                continue
            p, drawn_id = found
            points.append(f"{p.x!r} {p.y!r}")
            kept.append(drawn_id)
        if not points:
            problems.append(f"{lake['label'] or lake['key']}: inside another water polygon, so it adds "
                            f"no lake of its own - not written")
            continue
        label = lake["label"] or f"unnamed {lake['kinds'][0].split('/')[0]}"
        name = label
        if name in used or not lake["label"]:
            name = f"{label} ({lake['country']}, {points[0]})"
        used.add(name)
        big = by_id.loc[lake["ids"][0]]
        ne = ("does not have it" if lake["ne_share"] < 0.005
              else f"draws only {lake['ne_share']:.0%} of it")
        evidence = (
            f"Overture `{big['kind']}` `{big['name'] if isinstance(big['name'], str) else ''}` "
            f"({', '.join(kept)}, release {overture.RELEASE}), {lake['km2']:,.2f} km2, "
            f"{lake['ne_share']:.0%} under Natural Earth's lakes, {lake['land_share']:.0%} inside its countries; "
            f"widest on a card {lake['max_px']:g} px ({lake['best_card']}); river test: {lake['elongation']:g} "
            f"widths long, mean width {lake['uniformity']:.2f} of its greatest ({lake['width_m']:,} m); drawn by the lake rule on {len(lake['cards'])} cards: "
            f"{lake['main']} main maps, {lake['detail']} detail panels")
        if lake["twins"]:
            evidence += (f"; Overture holds a second outline of nearly the same shore ({', '.join(lake['twins'])}), and the "
                         f"one with the lower id counts (ruled 2026-12-30 by Jens Nordmark (@nordmarj))")
        rows.append({
            "lake": name, "points": "; ".join(points), "cards": " ".join(lake["cards"]),
            "reason": REASON.format(ne=ne), "evidence": evidence,
            "#note": (f"Derived {RULE_DATE} by the world lake rule from a survey of every card's canvases; a card "
                      f"listed where the lake's whole area passes the ordinary lake rule's pixel floor and the "
                      f"lake meets the canvas"),
        })
    _log(t0, f"rows: {len(rows)}; problems: {len(problems)}")
    return rows, problems


# The card count in a hand row's evidence, rewritten with its cards; a count's source in brackets goes with it.
HAND_COUNT = re.compile(r"drawn by the lake rule on [\d,]+ cards?(?:: [\d,]+ main maps?, [\d,]+ detail panels?)?"
                        r"(?: \([^()]*\))?")
HAND_NOTE = "the cards measured again, with the rule's rows, from the survey of every card's canvases"


def hand_cards(ids_of: dict[str, list[str]], drawn: dict) -> tuple[dict[str, dict], list[str]]:
    """``(lake -> {"cards", "main", "detail"}, problems)``: the cards the lake rule draws each hand row's lake on, from
    the survey's own record (``drawn``, `reports/lake_survey_drawn.json`). ``ids_of`` is each hand row's Overture ids.
    A lake one of whose polygons the survey records on no card - it lies half under Natural Earth's lakes, or no
    canvas draws it - is a problem and keeps the cards it has: an absence says nothing of which cards draw it."""
    measured, problems = {}, []
    for lake, ids in ids_of.items():
        absent = [oid for oid in ids if oid not in drawn]
        if absent or not ids:
            problems.append(f"{lake}: a hand row the survey records on no card ({', '.join(absent) or 'no polygon'}) "
                            f"- its cards are left as they stand")
            continue
        roles: dict[str, set] = {"main": set(), "detail": set()}
        for oid in ids:
            for card, role, _ in drawn[oid]:
                roles[role].add(card)
        measured[lake] = {"cards": sorted(roles["main"] | roles["detail"]), "main": len(roles["main"]),
                          "detail": len(roles["detail"])}
    return measured, problems


def _hand_line(line: str, header: list[str], measured: dict[str, dict]) -> str:
    """One hand row's line with its measured cards; the line itself where nothing was measured or nothing moved."""
    cells = line.split("\t")
    cells += [""] * (len(header) - len(cells))
    got = measured.get(cells[header.index("lake")])
    if got is None or set(cells[header.index("cards")].split()) == set(got["cards"]):
        return line
    cells[header.index("cards")] = " ".join(got["cards"])
    count = (f"drawn by the lake rule on {len(got['cards'])} cards: {got['main']} main maps, "
             f"{got['detail']} detail panels")
    cells[header.index("evidence")] = HAND_COUNT.sub(lambda _: count, cells[header.index("evidence")])
    if "#note" in header and HAND_NOTE not in cells[header.index("#note")]:
        note = cells[header.index("#note")]
        cells[header.index("#note")] = f"{note}; {HAND_NOTE}" if note else HAND_NOTE
    return "\t".join(cells)


def write_table(path: Path, rule_rows: list[dict], hand: dict[str, dict] | None = None) -> tuple[int, int]:
    """Rewrite the table: every hand row in place, its cards as ``hand`` measured them (:func:`hand_cards`; a row it
    does not name stays as it stands), then the rule rows. Returns ``(hand rows kept, rule rows written)``."""
    from .boundaries import ADDED_LAKES_COLUMNS

    text = path.read_text(encoding="utf-8") if path.exists() else ""
    # A byte-order mark is kept, and kept off the first column's name: read as part of `lake`, it made
    # every rule row's name cell empty.
    bom = "﻿" if text.startswith("﻿") else ""
    lines = text[len(bom):].splitlines()
    header = lines[0].split("\t") if lines else [*ADDED_LAKES_COLUMNS, "#note"]
    kept = [_hand_line(line, header, hand or {}) for line in lines[1:] if line.strip() and RULE_MARK not in line]
    out = ["\t".join(header), *kept]
    for row in rule_rows:
        cells = [str(row.get(c, "")) for c in header]
        if any("\t" in cell or "\n" in cell for cell in cells):
            raise ValueError(f"{row['lake']}: a cell holds a tab or a newline")
        out.append("\t".join(cells))
    safewrite.write_text(path, bom + "\n".join(out) + "\n", encoding="utf-8", newline="\n")
    return len(kept), len(rule_rows)


# --- the survey's files --------------------------------------------------------------------------

SURVEY_COLUMNS = ("key", "label", "names", "country", "km2", "max_px", "best_card", "n_cards", "main",
                  "detail", "kinds", "salt", "intermittent", "ne_share", "land_share", "elongation",
                  "uniformity", "width_m", "ids", "twins", "wikidata", "cards")


def write_survey(lakes: list[dict], drawn: dict) -> None:
    """`reports/lake_survey.tsv`, one row per lake, and `reports/lake_survey_drawn.json`."""
    REPORTS.mkdir(exist_ok=True)
    lines = ["\t".join(SURVEY_COLUMNS)]
    for lake in lakes:
        cells = {**lake, "names": json.dumps(lake["names"], ensure_ascii=False), "kinds": ",".join(lake["kinds"]),
                 "ids": " ".join(lake["ids"]), "twins": " ".join(lake["twins"]), "wikidata": ",".join(lake["wikidata"]),
                 "cards": " ".join(lake["cards"]), "n_cards": len(lake["cards"])}
        lines.append("\t".join(_clean(cells.get(c)) for c in SURVEY_COLUMNS))
    (REPORTS / SURVEY_FILE).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    (REPORTS / DRAWN_FILE).write_text(json.dumps(drawn), encoding="utf-8")


def _clean(value) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    return str(value).replace("\t", " ").replace("\n", " ")


def read_survey() -> list[dict]:
    """The survey's lakes as :func:`group` gave them, with the river test, read back from the report."""
    text = (REPORTS / SURVEY_FILE).read_text(encoding="utf-8").splitlines()
    cols = text[0].split("\t")
    lakes = []
    for line in text[1:]:
        r = dict(zip(cols, line.split("\t")))
        lake = {
            "key": r["key"], "label": r["label"], "names": json.loads(r["names"]),
            "country": r["country"], "km2": float(r["km2"]), "max_px": float(r["max_px"]),
            "best_card": r["best_card"], "main": int(r["main"]), "detail": int(r["detail"]),
            "kinds": r["kinds"].split(","), "salt": r["salt"] == "True", "intermittent": r["intermittent"] == "True",
            "ne_share": float(r["ne_share"]), "land_share": float(r["land_share"]), "ids": r["ids"].split(),
            "twins": r.get("twins", "").split(),
            "wikidata": [w for w in r["wikidata"].split(",") if w], "cards": r["cards"].split(),
        }
        if r.get("elongation"):
            lake.update(elongation=float(r["elongation"]), uniformity=float(r["uniformity"]),
                        width_m=int(float(r["width_m"])))
        lakes.append(lake)
    return lakes


def lake_polygons(store, ids: list[str]):
    """The survey's polygons by Overture id, read again from the pinned mirror: `id`, `kind`, `name`."""
    import duckdb
    import geopandas as gpd
    import pandas as pd
    from shapely import wkb

    from .boundaries import check_overture_water

    where = check_overture_water(store.overture_dir)
    con = duckdb.connect()
    try:
        con.execute("SET enable_geoparquet_conversion = false")
        con.register("wanted", pd.DataFrame({"id": sorted(set(ids))}))
        rows = con.execute(f"""SELECT w.id, w.subtype || '/' || w.class AS kind, w.names.primary AS name, w.geometry
                               FROM read_parquet('{(where / "*.parquet").as_posix()}') w JOIN wanted USING (id)
                               WHERE {_kinds_sql()} ORDER BY w.id""").fetchall()
    finally:
        con.close()
    return gpd.GeoDataFrame({"id": [r[0] for r in rows], "kind": [r[1] for r in rows],
                             "name": [r[2] for r in rows]},
                            geometry=[wkb.loads(bytes(r[3])) for r in rows], crs="EPSG:4326")


def measure_rivers(lakes: list[dict], polys, t0: float) -> int:
    """The river test on every lake (a) and (b) leave standing; the others are refused before it."""
    by_id = polys.set_index("id")
    measured = 0
    for lake in lakes:
        if lake["max_px"] >= MIN_PX and not (lake["salt"] or lake["intermittent"]) and not salt_word(lake["names"]):
            elongation, uniformity, width = channel([by_id.loc[i].geometry for i in lake["ids"]])
            lake.update(elongation=elongation, uniformity=uniformity, width_m=width)
            measured += 1
            if measured % 50 == 0:
                _log(t0, "river test", measured)
    return measured


# --- the command ---------------------------------------------------------------------------------


def _config(eez: Path | None):
    from .config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    if eez is not None:
        cfg = replace(cfg, eez_path=eez)
    return cfg


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="lakesurvey", description=__doc__.split("\n")[0])
    ap.add_argument("--canvases", action="store_true", help="record every card's canvases")
    ap.add_argument("--survey", action="store_true", help="measure every lake a card would draw")
    ap.add_argument("--rule", action="store_true",
                    help="the rows the rule adds, and every hand row's cards (dry run unless --apply)")
    ap.add_argument("--replaced", action="store_true",
                    help=f"the Natural Earth lakes each added lake replaces -> reports/{REPLACED_FILE}")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--eez", type=datasets.resolve, default=datasets.path("boundaries/World_EEZ_v12_20231025_LR.zip"),
                    help="the EEZ dataset a world run renders with; it frames island cards")
    ap.add_argument("--codes", nargs="*", help="record only these cards (merged into the file)")
    args = ap.parse_args(argv)
    if not (args.canvases or args.survey or args.rule or args.replaced):
        ap.error("one of --canvases, --survey, --rule, --replaced")
    from . import workers
    from .boundaries import added_lakes_path, load_added_lakes

    t0 = time.time()
    cfg = _config(args.eez)
    store = workers.store_for(cfg)
    REPORTS.mkdir(exist_ok=True)
    table = added_lakes_path(cfg)
    if args.canvases:
        import tempfile

        from .codes import parse_one

        alpha2 = store.alpha2_to_alpha3()
        codes = [parse_one(c, alpha2) for c in args.codes] if args.codes else world_codes(store, cfg)
        _log(t0, f"{len(codes)} cards")
        from . import prepared

        prepared.ensure_for(store, cfg, codes, jobs=args.jobs)    # the engine's store, where it draws the maps
        with tempfile.TemporaryDirectory() as scratch:
            # A declined weak panel counts (ruled 2026-11-22): `record_canvases`' ``declined_panels_drawn``.
            record, problems = record_canvases(cfg, codes, args.jobs, Path(scratch), declined_panels_drawn=True)
        path = REPORTS / CANVASES_FILE
        if args.codes and path.exists():
            record = {**json.loads(path.read_text(encoding="utf-8")), **record}
        path.write_text(json.dumps(dict(sorted(record.items()))), encoding="utf-8")
        _log(t0, f"{len(record)} cards recorded to {path}; {len(problems)} problems")
        for code, problem in sorted(problems.items()):
            print(f"  {code}: {problem}")
        if problems:
            return 1
    if args.survey:
        record = json.loads((REPORTS / CANVASES_FILE).read_text(encoding="utf-8"))
        from . import mapparts

        # A country drawn in parts has its tap card's map too, the whole country, listed under its own name.
        canvases = canvas_list({**record, **mapparts.country_canvases(cfg)}, cfg.spec)
        _log(t0, f"{len(canvases)} canvases of {len(record)} cards")
        polys, drawn = survey(store, canvases, t0)
        hand_ids: set[str] = set()
        for lake, row in load_added_lakes(table).items():
            if RULE_MARK not in row.get("reason", ""):
                hand_ids.update(store.added_lake(lake)["id"])
        lakes, at_sea = group(polys, drawn, hand_ids)
        _log(t0, f"{len(lakes)} lakes; {at_sea} polygons mostly sea; {len(hand_ids)} polygons in hand rows")
        _log(t0, f"river test measured on {measure_rivers(lakes, polys, t0)} lakes")
        write_survey(lakes, drawn)
        _log(t0, f"wrote {REPORTS / SURVEY_FILE}")
    if args.rule:
        lakes = read_survey()
        refused: dict[str, int] = {}
        chosen = []
        for lake in lakes:
            why = verdict(lake)
            if why is None:
                chosen.append(lake)
            else:
                refused[why.split(" ")[0]] = refused.get(why.split(" ")[0], 0) + 1
        _log(t0, f"{len(lakes)} lakes in the survey; the rule adds {len(chosen)}; refused: {refused}")
        standing = {lake: row for lake, row in load_added_lakes(table).items()
                    if RULE_MARK not in row.get("reason", "")}
        polys = lake_polygons(store, [i for lake in chosen for i in lake["ids"]])
        rows, problems = rows_for(store, chosen, polys, set(standing), t0)
        hand, unmeasured = hand_cards({lake: list(store.added_lake(lake)["id"]) for lake in standing},
                                      json.loads((REPORTS / DRAWN_FILE).read_text(encoding="utf-8")))
        for problem in problems + unmeasured:
            print("  problem:", problem)
        for lake, got in hand.items():
            was, now = set(standing[lake]["_cards"]), set(got["cards"])
            if was != now:
                print(f"  {lake}: {len(was)} -> {len(now)} cards (+{len(now - was)}, -{len(was - now)})")
        if args.apply:
            kept, written = write_table(table, rows, hand)
            load_added_lakes(table)          # read back strictly
            _log(t0, f"{table}: {kept} hand rows kept, {written} rule rows written")
        else:
            _log(t0, "dry run; --apply writes the rows")
    if args.replaced:
        rows = replaced_rows(store, load_added_lakes(table))
        write_replaced(REPORTS / REPLACED_FILE, rows)
        _log(t0, f"{sum(r['replaced'] == 'yes' for r in rows)} of {len(rows)} Natural Earth lakes met are replaced; "
                 f"wrote {REPORTS / REPLACED_FILE}")
    return 0


# --- the Natural Earth lakes an added lake replaces ----------------------------------------------


def replaced_rows(store, table: dict) -> list[dict]:
    """Every Natural Earth lake an `added_lakes.tsv` row's polygons meet, its share inside them and whether it is
    replaced (`prepared.replaced_lakes`, ruled 2026-11-08): the audit of what the engine leaves out, derived from
    the geometry each time and never read back by a build. The Natural Earth name is for a reader only."""
    from . import prepared

    full = prepared.ne_lake_geoms(store)
    names = list(store.lakes()["name"]) if "name" in store.lakes().columns else [""] * len(full)
    out = []
    for lake, row in sorted(table.items()):
        polys = list(store.added_lake(lake).geometry.values)
        for li, share, area in prepared.lake_shares(full, polys):
            outside = area * (1.0 - share)
            name = names[li]
            out.append({"lake": lake, "ne_index": li, "ne_name": "" if name is None or name != name else str(name),
                        "ne_km2": f"{area / 1e6:.1f}", "inside_share": f"{share:.3f}",
                        "outside_km2": f"{outside / 1e6:.1f}",
                        "replaced": "yes" if share >= prepared.LAKE_REPLACED_MIN_SHARE else "no",
                        "cards": str(len(row["_cards"]))})
    return out


def write_replaced(path: Path, rows: list[dict]) -> None:
    lines = ["\t".join(REPLACED_COLUMNS)] + ["\t".join(str(r[c]) for c in REPLACED_COLUMNS) for r in rows]
    safewrite.write_text(path, "\n".join(lines) + "\n")


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
