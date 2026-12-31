"""Overture's water in the detail panels Natural Earth's lakes get wrong.

Ruled 2026-09-26 by Jens Nordmark (@nordmarj): only the cards listed in
`assets/notes/panel_water.tsv` use it, only in their detail panel, and nothing else re-renders.
So the properties here are containment properties: the panel changes, the main map does not; a
listed card's cache key moves, an unlisted card's does not; the water is chosen by geometry and
kind, never by name; and a mirror that is not there stops the run instead of quietly drawing
the lakes the card was listed for getting wrong.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import duckdb
import geopandas as gpd
import numpy as np
import pytest
from shapely.geometry import LineString, Polygon, box

from src import boundaries, datastamp, engine, overture, prepared
from wif_map import engine as wif_engine
from wif_map import render
from src.codes import parse_one
from wif_map.render import DEFAULT_SPEC, WGS84, WORLD, ContextLayer
from src import datasets

# --- a scene: an island in a lake, far too small to read on a 3000 km canvas ----------------

LAKE = box(30.0, -13.0, 31.0, -11.0)
ISLAND = box(30.40, -12.02, 30.44, -11.98)          # about 4 x 4 km: a speck, so it gets a panel
SHORES = [box(31.0, -14.0, 33.0, -10.0), box(28.0, -14.0, 30.0, -10.0)]


def _world():
    return [ContextLayer(frame=gpd.GeoDataFrame(geometry=SHORES, index=["AAA", "BBB"], crs=WGS84),
                         role=WORLD)]


def _ne_lakes():
    # Natural Earth's defect in miniature: the lake has no hole where the island is.
    return gpd.GeoDataFrame(geometry=[LAKE], crs=WGS84)


class Reader:
    """A stand-in for `BoundaryStore.overture_water`: the lake with the island cut out, and a
    record of every box it was asked for."""

    def __init__(self):
        self.asked: list[tuple] = []

    def __call__(self, bbox):
        self.asked.append(tuple(bbox))
        hole = ISLAND.buffer(0.004).exterior.coords
        return gpd.GeoDataFrame(geometry=[Polygon(LAKE.exterior.coords, [hole])], crs=WGS84)


PANEL_PX = 300.0


def _panel(panel_water=None, geometry=ISLAND):
    """The detail panel alone, as `engine.Card.draw_detail_stored` draws a wrapped card's: `render._draw_detail_panel`
    on the subject `choose_detail_subject` frames, Natural Earth's lakes given, ``panel_water`` the Overture reader."""
    import matplotlib.pyplot as plt

    subject = render.choose_detail_subject(geometry, PANEL_PX, DEFAULT_SPEC)
    assert subject is not None
    fig = plt.figure(figsize=(PANEL_PX / DEFAULT_SPEC.dpi, PANEL_PX / DEFAULT_SPEC.dpi), dpi=DEFAULT_SPEC.dpi)
    try:
        render._draw_detail_panel(fig, geometry, _world(), DEFAULT_SPEC, [0.0, 0.0, 1.0, 1.0], subject,
                                  _ne_lakes(), panel_water=panel_water)
        fig.canvas.draw()
        return np.asarray(fig.canvas.buffer_rgba()).astype(int)
    finally:
        plt.close(fig)


def test_the_panel_draws_overture_water_and_the_main_map_does_not():
    plain = _panel()
    reader = Reader()
    listed = _panel(panel_water=reader)
    assert plain.shape == listed.shape
    assert (plain != listed).any(), "the panel should draw the island Overture leaves as land"

    # Asked once, for the panel's own box - which holds the island - and not for the canvas.
    assert len(reader.asked) == 1
    lon0, lat0, lon1, lat1 = reader.asked[0]
    assert lon0 < 30.40 and lon1 > 30.44 and lat0 < -12.02 and lat1 > -11.98
    assert lon1 - lon0 < 2.0

    # The main map and the locator are drawn from the store's levels and never see the reader; the wrapped
    # detail panel takes it (next test). Drawing a whole card needs a prepared store, so this half stays a read
    # of the source.
    import inspect

    for drawer in (wif_engine.Card.draw, engine.Card.draw_locator):
        assert "panel_water" not in inspect.getsource(drawer)


def test_the_wrapped_detail_panel_is_handed_the_cards_reader(monkeypatch):
    """`engine.Card.draw_detail_stored` passes the card's panel entry's Overture reader to the panel drawer."""
    import wif_map.engine as wif_engine

    reader, drawn = Reader(), {}
    monkeypatch.setattr(wif_engine.P, "panel_covers", lambda entry, reach: True)
    monkeypatch.setattr(render, "_draw_detail_panel", lambda *args, **kwargs: drawn.update(kwargs))
    inputs = {"entry": {"reach": None}, "layers": _world(), "geometry": ISLAND, "lakes": _ne_lakes(),
              "eez_geometry": None, "panel_water": reader, "ice_shelves": None, "panel_rings": None,
              "panel_zoom": None}
    card = SimpleNamespace(panel_inputs=lambda detached: inputs, overlays=None, border_lines=None,
                           spec=DEFAULT_SPEC, code="AAA", card={},
                           eng=SimpleNamespace(lists=SimpleNamespace(panel_own_water_cards=frozenset(),
                                                                     panel_lake_edge_cards=frozenset())))
    plan = {"detached": False, "reefs": None, "detail_subject": (ISLAND, None, (0.0, 0.0, 1000.0, 1000.0))}
    wif_engine.Card.draw_detail_stored(card, None, plan, [0.0, 0.0, 1.0, 1.0])
    assert drawn["panel_water"] is reader


def test_a_card_without_a_detail_panel_never_reads_it():
    """A card with no detail panel never calls the panel drawer, so the reader is never asked and its pixels are
    the unlisted card's. The engine draws the panel only under the plan's ``with_detail``, and never into a shared
    base (`src/sharedmaps.py`), which leaves the panel to each card's overlay."""
    import inspect

    source = inspect.getsource(wif_engine.Card.draw)
    guard = source.index('if plan["with_detail"] and not base:\n')
    assert source.index("self.draw_detail(fig", guard) - guard < 120
    assert source.count("self.draw_detail(") == 1


# --- the mask: the lake rule, applied to finer polygons ------------------------------------------


def test_the_lake_floor_is_measured_on_the_whole_polygon_before_it_is_clipped():
    crs = render.laea(30.5, -12.0)
    extent = (-10_000.0, -10_000.0, 10_000.0, 10_000.0)
    mpp = 100.0                                     # 4 px floor = 400 m, so 0.16 km2
    frame = gpd.GeoDataFrame(geometry=[
        # a big lake barely reaching the panel: its sliver inside is tiny, but it is a lake
        box(30.5 + 0.08, -12.2, 31.5, -11.8),
        # a pond wholly inside the panel, under the floor
        box(30.5, -12.0, 30.5 + 0.002, -12.0 + 0.002),
    ], crs=WGS84)
    mask = render.panel_water_mask(frame, extent, crs, mpp, 0.4 * mpp, DEFAULT_SPEC)
    assert mask is not None
    # The pond is gone; what is left is the big lake, clipped to the panel and its padding.
    pad = render.PANEL_WATER_CLIP_PAD_PX * mpp
    minx, miny, maxx, maxy = mask.bounds
    assert maxx <= extent[2] + pad + 1 and miny >= extent[1] - pad - 1
    assert mask.intersects(box(*extent))
    assert not mask.intersects(gpd.GeoSeries([box(30.5, -12.0, 30.502, -11.998)], crs=WGS84)
                               .to_crs(crs).iloc[0])


def test_nothing_to_draw_is_none():
    crs = render.laea(0.0, 0.0)
    empty = gpd.GeoDataFrame(geometry=[], crs=WGS84)
    assert render.panel_water_mask(empty, (0, 0, 1, 1), crs, 1.0, 0.4, DEFAULT_SPEC) is None
    assert render.panel_water_mask(None, (0, 0, 1, 1), crs, 1.0, 0.4, DEFAULT_SPEC) is None


# --- the reader: by geometry and kind, never by name, and never without the mirror -------------


def _mirror(root: Path, rows, stamp: str | None = "PULLED-base-water-land") -> Path:
    """A tiny local mirror of Overture's `base/water`, laid out as `src.overture` pulls it."""
    where = boundaries.overture_water_dir(root)
    where.mkdir(parents=True)
    con = duckdb.connect()
    con.execute("CREATE TABLE w (id VARCHAR, subtype VARCHAR, class VARCHAR, names STRUCT(\"primary\" VARCHAR), "
                "bbox STRUCT(xmin DOUBLE, xmax DOUBLE, ymin DOUBLE, ymax DOUBLE), geometry BLOB)")
    for row_id, subtype, klass, name, geom in rows:
        x0, y0, x1, y1 = geom.bounds
        con.execute("INSERT INTO w VALUES (?, ?, ?, {'primary': ?}, {'xmin': ?, 'xmax': ?, 'ymin': ?, 'ymax': ?}, ?)",
                    [row_id, subtype, klass, name, x0, x1, y0, y1, geom.wkb])
    con.execute(f"COPY w TO '{(where / 'part-0.parquet').as_posix()}' (FORMAT parquet)")
    con.close()
    if stamp:
        (root / f"release/{overture.RELEASE}" / stamp).write_text("test\n", encoding="utf-8")
    return where


TITICACA = [
    # One lake, two polygons, two names: Lago Titicaca and Wiñaymarca (Lago Menor).
    ("b", "lake", "lake", "Lago Titicaca", box(-70.0, -16.0, -69.0, -15.2)),
    ("a", "lake", "lake", "Wiñaymarca", box(-69.2, -16.6, -68.6, -16.0)),
    ("c", "water", "water", None, box(-69.5, -15.1, -69.4, -15.0)),
    ("d", "reservoir", "reservoir", "a dam", box(-69.8, -16.4, -69.7, -16.3)),
    ("e", "pond", "pond", "a pond", box(-69.6, -16.2, -69.59, -16.19)),                 # not a kind we take
    ("f", "stream", "stream", "a stream", LineString([(-69.5, -16.0), (-69.4, -15.9)])),  # a line
    ("g", "river", "river", "a river", box(-69.3, -15.5, -69.2, -15.4)),                  # rivers stay out
    ("h", "lake", "lake", "far away", box(10.0, 10.0, 11.0, 11.0)),                       # outside the box
    ("i", "ocean", "ocean", "the sea", box(-72.0, -18.0, -71.5, -17.5)),
]


def test_selection_is_by_geometry_and_kind_never_by_name(tmp_path):
    _mirror(tmp_path, TITICACA)
    got = boundaries.read_overture_water((-70.5, -17.0, -68.0, -14.5), tmp_path)
    # Both halves of Titicaca, whatever they are called, in id order; no line, pond, river or
    # sea, and nothing outside the box.
    assert list(got["id"]) == ["a", "b", "c", "d"]
    assert set(got.geometry.geom_type) <= {"Polygon", "MultiPolygon"}
    assert "name" not in got.columns


def test_a_missing_mirror_fails_loudly(tmp_path):
    with pytest.raises(FileNotFoundError, match="--theme base --type water --pull"):
        boundaries.read_overture_water((0, 0, 1, 1), tmp_path)


def test_a_mirror_still_downloading_fails_loudly(tmp_path):
    where = _mirror(tmp_path, TITICACA)
    (where / "part-1.parquet.part").write_bytes(b"half")
    with pytest.raises(RuntimeError, match="still downloading"):
        boundaries.check_overture_water(tmp_path)


def test_a_mirror_without_its_pull_stamp_fails_loudly(tmp_path):
    _mirror(tmp_path, TITICACA, stamp=None)
    with pytest.raises(RuntimeError, match="no pull stamp"):
        boundaries.check_overture_water(tmp_path)
    # The divisions stamp, or a land-only one, is not a water stamp.
    (tmp_path / f"release/{overture.RELEASE}" / "PULLED-base-land").write_text("x", encoding="utf-8")
    with pytest.raises(RuntimeError, match="no pull stamp"):
        boundaries.check_overture_water(tmp_path)


class _Untouched:
    """A store whose geometry must not be read before the mirror is checked."""

    def __init__(self, overture_dir, panel_water=True, zoom=None):
        self.overture_dir, self._water, self._zoom = overture_dir, panel_water, zoom

    def uses_panel_water(self, code):
        return self._water

    def panel_zoom_for(self, code):
        return self._zoom

    def __getattr__(self, name):
        raise AssertionError(f"read {name} before the mirror was checked")


def test_a_listed_card_with_no_mirror_stops_the_store_build(tmp_path):
    """No fallback to Natural Earth: the panel entry, and the map, would be keyed as though Overture drew it."""
    code = parse_one("MWI.10_1", {})
    cfg = SimpleNamespace(spec=DEFAULT_SPEC)
    with pytest.raises(FileNotFoundError, match="no Overture water mirror"):
        prepared.build_panel(_Untouched(tmp_path / "overture"), cfg, code, {})
    # A panel_zoom.tsv card drawn on Overture needs the mirror too.
    zoom = {"floor_km": "5", "context": "overture"}
    with pytest.raises(FileNotFoundError, match="no Overture"):
        prepared.build_panel(_Untouched(tmp_path / "overture", panel_water=False, zoom=zoom), cfg, code, {})


def test_an_unlisted_card_is_not_wrapped():
    """An unlisted card has no panel entry: its detail panel is the engine's own, from the store's levels."""
    store = SimpleNamespace(panel_water={"MWI.10_1": {}}, panel_zoom={"MWI.12_1": {"context": "dataset"},
                                                                       "MWI.13_1": {"context": "overture"}})
    assert prepared.wrapped_panel(store, parse_one("MWI.10_1", {}))
    assert not prepared.wrapped_panel(store, parse_one("MWI.11_1", {}))
    assert not prepared.wrapped_panel(store, parse_one("MWI.12_1", {}))
    assert prepared.wrapped_panel(store, parse_one("MWI.13_1", {}))


# --- the cache key: the listed cards move, nothing else does ------------------------------------


@dataclass
class StampStore:
    data_dir: Path
    panel_water: dict = field(default_factory=dict)
    no_subdivisions: set = field(default_factory=set)
    gadm_adm1_stale: set = field(default_factory=set)
    # The rows the panel's box holds, as `overture_base_digest` returns them: what the key carries (2026-10-22).
    water: list = field(default_factory=lambda: [["w1", "aa"], ["w2", "bb"]])

    def subdivision_source(self, iso3):
        return "gadm"

    def detail_read_box(self, code, spec):
        return (33.0, -13.0, 35.0, -11.0)

    def overture_base_digest(self, which, bbox):
        assert which == "water" and bbox == (33.0, -13.0, 35.0, -11.0)
        return self.water

    def countries(self):
        return gpd.GeoDataFrame({"iso3": ["MWI"]}, geometry=[box(0, 0, 1, 1)], crs=WGS84)

    def alpha3_to_alpha2(self):
        return {"MWI": "MW"}


def _keys(tmp_path, listed, **rows):
    store = StampStore(tmp_path, panel_water={c: {"code": c, "reason": "r"} for c in listed}, **rows)
    stamp = datastamp.dataset_stamp(store, SimpleNamespace(eez_path=None))
    return {c: stamp.key(parse_one(c, {})) for c in ("MWI", "MWI.10_1", "MWI.11_1")}


def test_an_unlisted_card_keeps_its_exact_cache_key(tmp_path):
    before = _keys(tmp_path, [])
    after = _keys(tmp_path, ["MWI.10_1"])
    assert after["MWI"] == before["MWI"]
    assert after["MWI.11_1"] == before["MWI.11_1"]
    assert after["MWI.10_1"] != before["MWI.10_1"]


def test_a_store_with_no_list_at_all_keys_as_it_always_did(tmp_path):
    bare = SimpleNamespace(**{k: v for k, v in vars(StampStore(tmp_path)).items() if k != "panel_water"},
                           subdivision_source=lambda iso3: "gadm",
                           countries=StampStore(tmp_path).countries,
                           alpha3_to_alpha2=StampStore(tmp_path).alpha3_to_alpha2)
    stamp = datastamp.dataset_stamp(bare, SimpleNamespace(eez_path=None))
    assert stamp.key(parse_one("MWI.10_1", {})) == _keys(tmp_path, [])["MWI.10_1"]


def test_the_stamp_carries_the_water_rows_and_never_the_release(tmp_path, monkeypatch):
    """Ruled 2026-10-22 by Jens Nordmark (@nordmarj): the rows the panel can read, not the release label."""
    first = _keys(tmp_path, ["MWI.10_1"])["MWI.10_1"]
    monkeypatch.setattr(overture, "RELEASE", "2099-01-01.0")
    assert _keys(tmp_path, ["MWI.10_1"])["MWI.10_1"] == first
    monkeypatch.undo()
    assert _keys(tmp_path, ["MWI.10_1"], water=[["w1", "aa"], ["w2", "cc"]])["MWI.10_1"] != first
    assert _keys(tmp_path, ["MWI.10_1"], water=[["w1", "aa"]])["MWI.10_1"] != first
    monkeypatch.setitem(boundaries.OVERTURE_WATER_KINDS, "pond", ("pond",))
    assert _keys(tmp_path, ["MWI.10_1"])["MWI.10_1"] != first
    monkeypatch.undo()
    monkeypatch.setattr(render, "PANEL_WATER_ALGORITHM_VERSION", render.PANEL_WATER_ALGORITHM_VERSION + 1)
    assert _keys(tmp_path, ["MWI.10_1"])["MWI.10_1"] != first


def test_nothing_about_it_is_in_the_render_spec():
    """A RenderSpec field or a version bump would re-render every map in the world."""
    assert not any("panel_water" in name or "overture" in name for name in vars(DEFAULT_SPEC))


# --- the table ----------------------------------------------------------------------------------


def test_the_table_is_read_strictly(tmp_path):
    path = tmp_path / "panel_water.tsv"
    assert boundaries.load_panel_water(path) == {}
    path.write_text("code\treason\t#note\nMWI.10_1\tislands drawn as lake\tx\n", encoding="utf-8")
    assert list(boundaries.load_panel_water(path)) == ["MWI.10_1"]
    path.write_text("code\treason\nMWI.10_1\ta\nMWI.10_1\tb\n\tc\nKE-17\t\n", encoding="utf-8")
    with pytest.raises(ValueError) as caught:
        boundaries.load_panel_water(path)
    assert "twice" in str(caught.value) and "no code" in str(caught.value) and "no reason" in str(caught.value)
    path.write_text("code\n", encoding="utf-8")
    with pytest.raises(ValueError, match="reason"):
        boundaries.load_panel_water(path)


COMMITTED = datasets.tables() / boundaries.PANEL_WATER_FILE


def test_the_committed_table_reads_and_names_likoma():
    rows = boundaries.load_panel_water(COMMITTED)
    assert "MW-LK" in rows                       # Likoma: an island in Lake Malawi
    import pycountry

    alpha3 = {c.alpha_2: c.alpha_3 for c in pycountry.countries}
    for code, row in rows.items():
        assert parse_one(code, alpha3).value == code
        assert row["reason"].strip()


def test_the_table_sits_beside_the_master_file():
    cfg = SimpleNamespace(notes_file=Path("somewhere/notes/regions.tsv"))
    assert boundaries.panel_water_path(cfg) == Path("somewhere/notes") / boundaries.PANEL_WATER_FILE


def test_a_listed_cards_record_credits_overture(tmp_path):
    store = boundaries.BoundaryStore(tmp_path, allow_download=False,
                                     panel_water={"XYZ": {"code": "XYZ", "reason": "r"}})
    record = SimpleNamespace(sources=[boundaries.NE_ATTRIBUTION])
    store._country_record = lambda code: record
    assert boundaries.OVERTURE_WATER_ATTRIBUTION in store.record(parse_one("XYZ", {})).sources
    other = SimpleNamespace(sources=[boundaries.NE_ATTRIBUTION])
    store._country_record = lambda code: other
    assert boundaries.OVERTURE_WATER_ATTRIBUTION not in store.record(parse_one("ABC", {})).sources
