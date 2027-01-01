"""Lakes Natural Earth omits entirely, drawn from Overture on the cards `added_lakes.tsv` lists.

Ruled 2026-09-27 by Jens Nordmark (@nordmarj): Lake Chilwa, the central Swiss lakes, Lake Dojran
and the Ebrie lagoon system, which Natural Earth's 1:10m layer does not have, are added to the main
map and the detail panel of every card on which the ordinary lake rule draws them. The properties
here are the containment ones: a listed card draws the lake by the lake rule, an unlisted card gets
Natural Earth's frame back as the very same object and keeps its exact cache key, and a lake is the
Overture polygon its point lands in - one polygon, or the card stops.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import Point, box

from src import boundaries, datastamp, overture
from wif_map import render
from src.codes import parse_one
from wif_map.render import DEFAULT_SPEC, WGS84
from src import datasets

TABLE = datasets.tables() / boundaries.ADDED_LAKES_FILE
HEADER = "lake\tpoints\tcards\treason\tevidence\n"

LAKE = box(30.0, -13.0, 30.4, -12.6)            # about 44 x 44 km
OTHER = box(31.0, -13.0, 31.2, -12.8)
INNER = box(30.1, -12.9, 30.2, -12.8)            # an Overture polygon nested in LAKE
AGAIN = box(30.002, -13.0, 30.4, -12.6)          # LAKE traced a second time, a little off


def _write(tmp_path, text):
    path = tmp_path / boundaries.ADDED_LAKES_FILE
    path.write_text(text, encoding="utf-8")
    return path


def _ne_lakes():
    return gpd.GeoDataFrame({"name": ["Natural Earth's"]}, geometry=[box(20.0, 0.0, 21.0, 1.0)], crs=WGS84)


def _store(tmp_path, cards=("AAA.1_1", "AAA"), point=(30.2, -12.7), water=(LAKE, OTHER)):
    store = boundaries.BoundaryStore(tmp_path, allow_download=False, added_lakes={
        "the lake": {"lake": "the lake", "points": "x", "cards": " ".join(cards), "reason": "r",
                     "evidence": "e", "_points": (point,), "_cards": frozenset(cards)}})
    frame = gpd.GeoDataFrame({"id": [f"w{i}" for i in range(len(water))], "kind": ["lake/lake"] * len(water)},
                             geometry=list(water), crs=WGS84)
    store.overture_water = lambda bbox: frame          # the point test does the selecting
    return store


# --- the table ------------------------------------------------------------------------------------


def test_an_absent_table_adds_nothing(tmp_path):
    assert boundaries.load_added_lakes(tmp_path / "nope.tsv") == {}


def test_the_table_is_read_strictly(tmp_path):
    path = _write(tmp_path, HEADER
                  + "Chilwa\t35.67 -15.27\tMWI.12_1 MWI.24_1\tr\te\n"
                  + "Chilwa\t35.67 -15.27\tMWI.12_1\tr\te\n"         # twice
                  + "\t35.0 -15.0\tMWI.12_1\tr\te\n"                 # no lake
                  + "Zug\t8.48\tCHE.25_1\tr\te\n"                    # half a point
                  + "Dojran\t22.75 41.21\tMKD.65_1 MKD.65_1\tr\te\n"  # a card twice
                  + "Ebrie\t-4.5 5.25\t\tr\te\n"                      # no card
                  + "Lucerne\t8.5 46.99\tCHE.14_1\tr\t\n")            # no evidence
    with pytest.raises(ValueError) as caught:
        boundaries.load_added_lakes(path)
    text = str(caught.value)
    for expected in ("Chilwa is listed twice", "no lake", "Zug point '8.48' is not `lon lat`",
                     "Dojran lists MKD.65_1 twice", "Ebrie has no cards", "Lucerne has no evidence"):
        assert expected in text
    _write(tmp_path, "lake\tpoints\n")
    with pytest.raises(ValueError, match="missing column"):
        boundaries.load_added_lakes(tmp_path / boundaries.ADDED_LAKES_FILE)


def test_points_and_cards_are_parsed(tmp_path):
    path = _write(tmp_path, HEADER + "Dojran\t22.7 41.2; 22.8 41.25\tMKD.65_1 GR-B\tr\te\n")
    row = boundaries.load_added_lakes(path)["Dojran"]
    assert row["_points"] == ((22.7, 41.2), (22.8, 41.25))
    assert row["_cards"] == {"MKD.65_1", "GR-B"}


def test_the_table_sits_beside_the_master_file():
    cfg = SimpleNamespace(notes_file=Path("somewhere/notes/regions.tsv"))
    assert boundaries.added_lakes_path(cfg) == Path("somewhere/notes") / boundaries.ADDED_LAKES_FILE


# --- the lake is the polygon its point lands in -------------------------------------------------------


def test_a_lake_is_the_one_polygon_its_point_lands_in(tmp_path):
    store = _store(tmp_path)
    got = store.added_lake("the lake")
    assert list(got["id"]) == ["w0"] and got.geometry.iloc[0].equals(LAKE)
    assert list(got["lake"]) == ["the lake"]


def test_a_point_in_no_water_stops_the_card(tmp_path):
    store = _store(tmp_path, point=(35.0, -12.0))
    with pytest.raises(LookupError, match="lies in 0 Overture water polygons"):
        store.added_lake("the lake")


def test_a_point_in_two_polygons_stops_the_card(tmp_path):
    """Lake Zurich's upper lake is its own polygon inside the whole lake's: a point cannot say which."""
    store = _store(tmp_path, point=(30.15, -12.85), water=(LAKE, INNER))
    with pytest.raises(LookupError, match="lies in 2 Overture water polygons"):
        store.added_lake("the lake")


@pytest.mark.parametrize("water", [(LAKE, AGAIN), (AGAIN, LAKE), (LAKE, AGAIN, AGAIN)])
def test_a_lake_held_twice_is_the_outline_with_the_lower_id(tmp_path, water):
    """Overture has some lakes as a lake and again as a reservoir: one lake, not two (ruled 2026-12-30 by Jens Nordmark
    (@nordmarj))."""
    got = _store(tmp_path, water=water).added_lake("the lake")
    assert list(got["id"]) == ["w0"] and got.geometry.iloc[0].equals(water[0])


def test_a_pool_inside_a_lake_held_twice_still_stops_the_card(tmp_path):
    store = _store(tmp_path, point=(30.15, -12.85), water=(LAKE, AGAIN, INNER))
    with pytest.raises(LookupError, match="lies in 2 Overture water polygons"):
        store.added_lake("the lake")


def test_near_identical_is_a_share_of_the_joint_ground():
    def shifted(by):                                  # two unit squares ``by`` apart share (1 - by) of (1 + by)
        return boundaries.near_identical(box(0, 0, 1, 1), box(by, 0, 1 + by, 1))

    assert shifted(0) and shifted(0.05) and not shifted(0.06)
    assert not boundaries.near_identical(LAKE, INNER) and not boundaries.near_identical(LAKE, OTHER)
    assert not boundaries.near_identical(box(0, 0, 1, 1), box(5, 0, 6, 1))        # of one size, elsewhere


def test_water_with_no_lake_held_twice_is_the_very_same_frame():
    frame = gpd.GeoDataFrame({"id": ["b", "a", "c"]}, geometry=[LAKE, INNER, OTHER], crs=WGS84)
    assert boundaries.without_twins(frame) is frame
    twice = gpd.GeoDataFrame({"id": ["b", "a", "c"]}, geometry=[LAKE, AGAIN, OTHER], crs=WGS84)
    assert list(boundaries.without_twins(twice)["id"]) == ["a", "c"]


def test_an_unlisted_card_gets_the_very_same_frame(tmp_path):
    store = _store(tmp_path)
    lakes = _ne_lakes()
    assert store.with_added_lakes("AAA.2_1", lakes) is lakes
    assert store.with_added_lakes(parse_one("BBB", {}), lakes) is lakes
    assert store.added_lakes_for("AAA.2_1") == ()


def test_a_listed_card_gets_natural_earth_and_the_lake_one_object_per_set(tmp_path):
    store = _store(tmp_path)
    lakes = _ne_lakes()
    combined = store.with_added_lakes("AAA.1_1", lakes)
    assert len(combined) == 2 and combined.index.is_unique
    assert combined.geometry.iloc[0].equals(lakes.geometry.iloc[0])      # Natural Earth's first
    assert combined.geometry.iloc[1].equals(LAKE)
    # The siblings of a canvas share one object, so the canvas memo is hit from card to card.
    assert store.with_added_lakes("AAA", lakes) is combined


def test_the_added_lake_is_drawn_by_the_ordinary_lake_rule(tmp_path):
    """Punched like a Natural Earth lake where it is at least `lake_min_px` across, and not below."""
    store = _store(tmp_path)
    lakes = store.with_added_lakes("AAA.1_1", _ne_lakes())
    crs = "+proj=laea +lat_0=-12.8 +lon_0=30.2 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"
    extent = (-400_000.0, -400_000.0, 400_000.0, 400_000.0)
    centre = gpd.GeoSeries([Point(30.2, -12.8)], crs=WGS84).to_crs(crs).iloc[0]
    water = render.water_mask(lakes, extent, crs, 1000.0, DEFAULT_SPEC)        # 1 km a pixel
    assert water is not None and water.contains(centre)
    # At 20 km a pixel the lake is about two pixels across: under the floor, as any lake would be.
    assert render.water_mask(lakes, extent, crs, 20_000.0, DEFAULT_SPEC) is None


def test_a_listed_cards_record_credits_overture(tmp_path):
    store = _store(tmp_path)
    record = SimpleNamespace(sources=[boundaries.NE_ATTRIBUTION])
    store._country_record = lambda code: record
    assert boundaries.OVERTURE_WATER_ATTRIBUTION in store.record(parse_one("AAA", {})).sources
    other = SimpleNamespace(sources=[boundaries.NE_ATTRIBUTION])
    store._country_record = lambda code: other
    assert boundaries.OVERTURE_WATER_ATTRIBUTION not in store.record(parse_one("BBB", {})).sources


def test_a_listed_card_with_no_mirror_stops_the_store_build(tmp_path):
    """No fallback to Natural Earth: the supply entry, and every listed card's map, would be keyed as though
    Overture drew the lake. The mirror is checked before any lake is read (`prepared.added_lake_parts`)."""
    from src import prepared

    asked = []
    fake = SimpleNamespace(overture_dir=tmp_path / "overture", added_lake=lambda name: asked.append(name))
    with pytest.raises(FileNotFoundError, match="no Overture water mirror"):
        prepared.added_lake_parts(fake, {"the lake"})
    assert asked == []
    assert prepared.added_lake_parts(fake, set()) == {}          # a country with no listed card needs no mirror


# --- the cache key: the listed cards move, nothing else does ------------------------------------------


@dataclass
class StampStore:
    data_dir: Path
    added_lakes: dict = field(default_factory=dict)
    no_subdivisions: set = field(default_factory=set)
    gadm_adm1_stale: set = field(default_factory=set)
    # what each lake's point lands in, as `BoundaryStore.added_lake` reads it: (id, polygon)
    polygons: dict = field(default_factory=lambda: {"Chilwa": ("08b0000000000000000000000000000a", LAKE)})

    def subdivision_source(self, iso3):
        return "gadm"

    def added_lake(self, lake):
        row_id, geom = self.polygons[lake]
        return gpd.GeoDataFrame({"id": [row_id], "kind": ["lake/lake"], "lake": [lake]}, geometry=[geom], crs=WGS84)

    def countries(self):
        return gpd.GeoDataFrame({"iso3": ["MWI"]}, geometry=[box(0, 0, 1, 1)], crs=WGS84)

    def lakes(self):
        """Natural Earth's lakes: none here, so no added lake replaces one (`datastamp.replaced_lakes`)."""
        return gpd.GeoDataFrame({"name": []}, geometry=[], crs=WGS84)

    def alpha3_to_alpha2(self):
        return {"MWI": "MW"}


def _keys(tmp_path, cards, reason="r", polygons=None, points="35.67 -15.27"):
    rows = {"Chilwa": {"lake": "Chilwa", "points": points, "cards": " ".join(cards), "reason": reason,
                       "evidence": "e", "_points": ((35.67, -15.27),), "_cards": frozenset(cards)}} if cards else {}
    store = StampStore(tmp_path, added_lakes=rows)
    if polygons is not None:
        store.polygons = polygons
    stamp = datastamp.dataset_stamp(store, SimpleNamespace(eez_path=None))
    return {c: stamp.key(parse_one(c, {})) for c in ("MWI", "MWI.12_1", "MWI.11_1")}


def test_only_the_listed_cards_change_key(tmp_path):
    before = _keys(tmp_path, [])
    after = _keys(tmp_path, ["MWI.12_1", "MWI"])
    assert after["MWI.12_1"] != before["MWI.12_1"] and after["MWI"] != before["MWI"]
    assert after["MWI.11_1"] == before["MWI.11_1"]
    # A row's prose and its card list move no key (a rewrite of `reason` alone would otherwise move about 3,100
    # cards); its points do, and a card joining moves only that card.
    edited = _keys(tmp_path, ["MWI.12_1", "MWI"], reason="another reason")
    assert edited == after
    moved = _keys(tmp_path, ["MWI.12_1", "MWI"], points="35.68 -15.27")
    assert moved["MWI.12_1"] != after["MWI.12_1"] and moved["MWI.11_1"] == before["MWI.11_1"]
    joined = _keys(tmp_path, ["MWI.12_1", "MWI", "MWI.11_1"])
    assert joined["MWI.12_1"] == after["MWI.12_1"] and joined["MWI.11_1"] != before["MWI.11_1"]


def test_a_store_with_no_table_at_all_keys_as_it_always_did(tmp_path):
    bare = SimpleNamespace(data_dir=tmp_path, no_subdivisions=set(), gadm_adm1_stale=set(),
                           subdivision_source=lambda iso3: "gadm", countries=StampStore(tmp_path).countries,
                           alpha3_to_alpha2=StampStore(tmp_path).alpha3_to_alpha2)
    stamp = datastamp.dataset_stamp(bare, SimpleNamespace(eez_path=None))
    assert stamp.key(parse_one("MWI.12_1", {})) == _keys(tmp_path, [])["MWI.12_1"]


def test_the_stamp_carries_the_polygons_not_the_release(tmp_path, monkeypatch):
    """Ruled 2026-10-21 by Jens Nordmark (@nordmarj): a release bump moves only the cards whose lakes changed."""
    first = _keys(tmp_path, ["MWI.12_1"])
    monkeypatch.setattr(overture, "RELEASE", "2099-01-01.0")
    assert _keys(tmp_path, ["MWI.12_1"]) == first
    redrawn = _keys(tmp_path, ["MWI.12_1"], polygons={"Chilwa": ("08b0000000000000000000000000000a", OTHER)})
    assert redrawn["MWI.12_1"] != first["MWI.12_1"] and redrawn["MWI.11_1"] == first["MWI.11_1"]
    renumbered = _keys(tmp_path, ["MWI.12_1"], polygons={"Chilwa": ("08b0000000000000000000000000000b", LAKE)})
    assert renumbered["MWI.12_1"] != first["MWI.12_1"]


def test_a_row_that_cannot_be_read_makes_its_card_stale_without_stopping_the_key(tmp_path):
    class Unreadable(StampStore):
        def added_lake(self, lake):
            raise LookupError(f"{lake} in added_lakes.tsv: 35.67 -15.27 lies in 0 Overture water polygons")

    rows = {"Chilwa": {"lake": "Chilwa", "points": "35.67 -15.27", "cards": "MWI.12_1", "reason": "r",
                       "evidence": "e", "_points": ((35.67, -15.27),), "_cards": frozenset({"MWI.12_1"})}}
    stamp = datastamp.dataset_stamp(Unreadable(tmp_path, added_lakes=rows), SimpleNamespace(eez_path=None))
    assert stamp.key(parse_one("MWI.12_1", {})) != _keys(tmp_path, ["MWI.12_1"])["MWI.12_1"]


def test_nothing_about_it_is_in_the_render_spec():
    """A RenderSpec field or a version bump would re-render every map in the world."""
    assert not any("added" in name or "overture" in name for name in vars(DEFAULT_SPEC))


# --- the committed table ----------------------------------------------------------------------------


def _committed():
    return boundaries.load_added_lakes(TABLE)


def test_the_committed_table_names_the_ruled_lakes_and_cards():
    rows = _committed()
    cards = set().union(*(row["_cards"] for row in rows.values()))
    # The cards the ruling of 2026-09-27 names.
    for code in ("MW-MH", "MW-PH", "MW-ZO", "CH-NW", "CH-OW", "CH-ZG", "MK-406", "CI-AB"):
        assert code in cards, code
    for lake, row in rows.items():
        assert re.search(r"\brul(?:e|ed|ing)\b[^;:]{0,20}\d{4}-\d\d-\d\d", row["reason"]), lake
    # Live: every card is a code the configured datasets draw today.
    from src.config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    if not all(any(Path(cfg.data_dir).glob(name)) for name in
               ("ne_10m_admin_0_countries*", "geoboundaries/*", "gadm41_*")) or not datasets.path("overture/release").exists():
        pytest.skip("the boundary data is not on disk")
    store = boundaries.BoundaryStore.from_config(cfg, allow_download=False)
    alpha2 = store.alpha2_to_alpha3()
    from src import mapparts

    for code in sorted(cards - set(mapparts.country_stems())):       # beside the whole countries' tap maps
        region = parse_one(code, alpha2)
        assert region.value == code
        store.record(region)                         # raises for a code no dataset draws


def test_every_committed_point_lands_in_exactly_one_overture_water_polygon():
    store = _live_store()
    for lake in store.added_lakes:
        got = store.added_lake(lake)                # raises unless each point is in one polygon
        assert len(got) >= 1, lake
        for lon, lat in store.added_lakes[lake]["_points"]:
            assert got.geometry.covers(Point(lon, lat)).any(), (lake, lon, lat)


# --- the second ruling: Thun, Neuchatel, Biel, Lugano, Walensee, Como ------------------------------


SECOND_RULING = {  # lake -> a card the measurement found drawing it
    "Lake Neuchâtel": "CH-NE", "Lake Como": "IT-25", "Lake Lugano": "CH-TI",
    "Lake Thun": "CH-BE", "Lake Biel": "CH-BE", "Walensee": "CH-SG",
}
MAGGIORE = (8.6342, 45.9511)                     # inside Overture's `Lago Maggiore`


def test_the_second_ruling_lakes_are_listed():
    """Ruled 2026-09-27 by Jens Nordmark (@nordmarj): the Swiss and Italian lakes no ruled card showed."""
    rows = _committed()
    for lake, card in SECOND_RULING.items():
        assert lake in rows, lake
        assert card in rows[lake]["_cards"], (lake, card)
        assert "2026-09-27" in rows[lake]["reason"], lake


_LIVE: list = []


def _live_store():
    """One store for the file, so each of the ~340 rows' polygons is read from the mirror once."""
    from src.config import RunConfig

    if not _LIVE:
        cfg = RunConfig.load(Path("config.toml"))
        store = boundaries.BoundaryStore.from_config(cfg, allow_download=False)
        try:
            boundaries.check_overture_water(store.overture_dir)
            store.lakes()
        except (FileNotFoundError, RuntimeError, OSError):
            pytest.skip("the Overture water mirror or Natural Earth's lakes are not on disk")
        _LIVE.append(store)
    return _LIVE[0]


def test_no_added_lake_is_one_natural_earth_already_draws_nor_another_row():
    """An added lake is one Natural Earth omits, and each row is its own polygon: drawing a lake twice
    would be harmless to the pixels but would make the table lie about what it adds. A hand row's lake
    is one Natural Earth does not draw at all; a row of the world lake rule (`src/lakesurvey.py`) may be
    one Natural Earth draws under half of, as Kaniv Reservoir (43%) is - the whole Overture polygon is
    added, since the lake rule punches the union and the part Natural Earth misses would draw the same."""
    from src.boundaries import EQUAL_AREA
    from src.lakesurvey import MAX_NE_SHARE, RULE_MARK

    store = _live_store()
    ne = store.lakes().to_crs(WGS84)
    seen, drawn = {}, []
    for lake in sorted(store.added_lakes):
        got = store.added_lake(lake)
        for oid in got["id"]:
            assert oid not in seen, (lake, seen.get(oid))
            seen[oid] = lake
        drawn.append(got)
        whole = got.geometry.union_all()
        near = ne[ne.intersects(whole)]
        under = 0.0
        if len(near):
            area = lambda g: gpd.GeoSeries([g], crs=WGS84).to_crs(EQUAL_AREA).area.iloc[0]
            under = area(whole.intersection(near.geometry.union_all())) / area(whole)
        limit = MAX_NE_SHARE if RULE_MARK in store.added_lakes[lake]["reason"] else 0.05
        assert under < limit, (lake, round(under, 3))
    # Nor the second outline of a lake another row draws.
    drawn = pd.concat(drawn, ignore_index=True)
    assert len(boundaries.without_twins(drawn)) == len(drawn)


def test_natural_earths_lago_di_como_is_lake_maggiore_and_the_added_como_is_como():
    """Natural Earth's lakes layer labels Lake Maggiore `Lago di Como` (Q15523). The
    renderer draws geometry and never names, so Maggiore is drawn - and the Como the table adds must be
    the real one, by position, not a second Maggiore. A Natural Earth edition that fixes the label
    fails here rather than going unnoticed."""
    store = _live_store()
    ne = store.lakes().to_crs(WGS84)
    labelled = ne[ne["name"] == "Lago di Como"]
    assert len(labelled) == 1
    water = store.overture_water((MAGGIORE[0], MAGGIORE[1], MAGGIORE[0], MAGGIORE[1]))
    maggiore = water[water.geometry.covers(Point(*MAGGIORE))].geometry.iloc[0]
    assert maggiore.covers(labelled.geometry.iloc[0].representative_point())
    como = store.added_lake("Lake Como").geometry.union_all()
    assert not como.intersects(labelled.geometry.iloc[0]) and not como.intersects(maggiore)


# --- drawn to the pixel: what 294 rule rows of Overture shoreline cost (version 2) -----------------


def test_the_added_rows_are_marked_and_natural_earths_are_not(tmp_path):
    store = _store(tmp_path)
    combined = store.with_added_lakes("AAA.1_1", _ne_lakes())
    marks = combined[render.ADDED_WATER_COLUMN].fillna(False).astype(bool).tolist()
    assert marks == [False, True]


def test_to_pixel_drops_islands_under_a_pixel_and_keeps_the_rest():
    from shapely.geometry import Polygon

    shell = [(0, 0), (10_000, 0), (10_000, 10_000), (0, 10_000)]
    speck = [(1_000, 1_000), (1_010, 1_000), (1_010, 1_010), (1_000, 1_010)]       # 10 m across
    island = [(5_000, 5_000), (7_000, 5_000), (7_000, 7_000), (5_000, 7_000)]     # 2 km across
    lake = Polygon(shell, [speck, island])
    drawn = render.to_pixel(lake, 100.0)                                             # 100 m a pixel
    assert drawn.is_valid and len(drawn.interiors) == 1
    assert abs(drawn.area - (100e6 - 4e6)) < 1e4


def test_only_a_marked_row_is_drawn_to_the_pixel():
    """Natural Earth's lakes reach `water_mask` as they always did; a row the table adds is simplified."""
    from shapely.geometry import Polygon

    crs = "+proj=laea +lat_0=0 +lon_0=0 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"
    ring = [(x * 50.0, (x % 2) * 30.0) for x in range(200)] + [(10_000, 5_000), (0, 5_000)]
    wiggly = Polygon(ring)                                        # a shore of 30 m teeth
    frame = gpd.GeoDataFrame({"n": [1]}, geometry=[wiggly], crs=crs)
    extent = (-20_000.0, -20_000.0, 30_000.0, 30_000.0)
    plain = render.water_mask(frame, extent, crs, 500.0, DEFAULT_SPEC)
    assert plain.equals(wiggly)
    marked = frame.assign(**{render.ADDED_WATER_COLUMN: [True]})
    drawn = render.water_mask(marked, extent, crs, 500.0, DEFAULT_SPEC)
    assert len(drawn.exterior.coords) < len(wiggly.exterior.coords) / 10
