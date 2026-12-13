"""Which subdivision cards are overseas, and the frame of a card its parent's outline does not draw.

A subdivision card is framed on its parent's primary frame; an **overseas** one is framed on itself,
its parent anonymised. The test is not "the parent's primary frame misses the region": that frame
drops every part under `frame_part_min_share` of the *parent*, so Prince Edward Island (15 km off
the coast) would be overseas in Canada while Corsica (166 km) was not in France. It is a distance -
more than `render.OVERSEAS_MIN_KM` from the parent's mainland, less the region's own parts - so the
same island decides alike off a big country and a small one.

And a recognised state's claiming unit (`disputed_units.tsv`) is framed on its state's outline with
the ground its claiming units claim (`BoundaryStore.claimed_ground`): Natural Earth's outline follows
who holds the ground, so Awdal and Sevastopol, on ground it draws as another country's, were taken as
overseas and their country drawn as foreign grey. The build says which way each first-level card is
framed (`workers.framing_case`), and only the cards the rules decide carry them in their cache key.
"""

import dataclasses
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import MultiPolygon, Polygon, box

from src import datastamp, workers
from wif_map import render
from src.boundaries import BoundaryStore
from src.codes import Level, RegionCode
from src.config import RunConfig
from wif_map.render import DEFAULT_SPEC, choose_frame, mainland_distance_km, primary_frame
from src import datasets

# At the equator a degree is 111 km. An island of 0.09 square degrees 50 km off a mainland's east coast.
ISLAND = box(30.45, 10.0, 30.75, 10.3)
BIG = box(0.0, 0.0, 30.0, 30.0)        # the island is 0.01% of it: under `frame_part_min_share`
SMALL = box(28.0, 9.0, 30.0, 11.0)     # the island is 2% of it: significant, and in its cluster
FAR = box(36.0, 10.0, 36.3, 10.3)      # 670 km off the same coast


def _parent(mainland, island):
    return MultiPolygon([mainland, island])


def test_the_old_test_turned_on_the_parents_size():
    # The defect, kept visible: the primary frame drops the island in the big country only.
    assert not primary_frame(_parent(BIG, ISLAND), DEFAULT_SPEC).intersects(ISLAND)
    assert primary_frame(_parent(SMALL, ISLAND), DEFAULT_SPEC).intersects(ISLAND)


def test_an_island_near_a_big_parent_and_a_small_one_decides_alike():
    for mainland in (BIG, SMALL):
        frame, detached = choose_frame(ISLAND, _parent(mainland, ISLAND), DEFAULT_SPEC)
        assert not detached, mainland.bounds
        assert frame.intersects(ISLAND) or frame.covers(ISLAND)
        assert 45.0 < mainland_distance_km(ISLAND, primary_frame(_parent(mainland, ISLAND), DEFAULT_SPEC)) < 55.0


def test_a_unit_beyond_the_threshold_is_detached():
    for mainland in (BIG, SMALL):
        frame, detached = choose_frame(FAR, _parent(mainland, FAR), DEFAULT_SPEC)
        assert detached
        assert frame.bounds == FAR.bounds


def test_an_island_in_the_cluster_is_measured_to_the_rest(monkeypatch):
    # 333 km off: significant in the small country and inside its 400 km cluster, so the old test
    # kept it; measured to the mainland less its own island, it decides by the distance alone.
    island = box(33.0, 10.0, 33.3, 10.3)
    parent = _parent(SMALL, island)
    assert primary_frame(parent, DEFAULT_SPEC).intersects(island)
    assert 320.0 < mainland_distance_km(island, primary_frame(parent, DEFAULT_SPEC)) < 340.0
    assert not choose_frame(island, parent, DEFAULT_SPEC)[1]
    monkeypatch.setattr(render, "OVERSEAS_MIN_KM", 300.0)
    assert choose_frame(island, parent, DEFAULT_SPEC)[1]
    assert choose_frame(island, _parent(BIG, island), DEFAULT_SPEC)[1]


def test_a_mainland_unit_is_at_no_distance():
    province = box(10.0, 10.0, 12.0, 12.0)
    assert mainland_distance_km(province, BIG) == 0.0
    assert not choose_frame(province, _parent(BIG, ISLAND), DEFAULT_SPEC)[1]


def test_a_unit_off_its_parents_frame_is_framed_with_it_only_outside_the_frames_box():
    # Off the box: the frame is the parent's mainland with the island, so the island is on the canvas.
    frame, _ = choose_frame(ISLAND, _parent(BIG, ISLAND), DEFAULT_SPEC)
    assert frame.bounds[2] >= ISLAND.bounds[2] and frame.bounds[0] == 0.0
    # Inside the box (an island in a lake, Likoma): the frame its siblings share, unchanged.
    lake = Polygon(BIG.exterior.coords, [box(10.0, 10.0, 12.0, 12.0).exterior.coords])
    island = box(10.8, 10.8, 11.2, 11.2)
    parent = _parent(lake, island)
    candidate = primary_frame(parent, DEFAULT_SPEC)
    assert not candidate.intersects(island)
    frame, detached = choose_frame(island, parent, DEFAULT_SPEC)
    assert not detached and frame.equals(candidate)


def test_the_rule_reads_geometry_not_names():
    # Two codes, one shape: decided alike, wherever on the equator it lies.
    from shapely.affinity import translate

    for dx in (-100.0, 40.0, 120.0):
        parent = translate(_parent(BIG, ISLAND), xoff=dx)
        assert not choose_frame(translate(ISLAND, xoff=dx), parent, DEFAULT_SPEC)[1]
        assert choose_frame(translate(FAR, xoff=dx), translate(_parent(BIG, FAR), xoff=dx), DEFAULT_SPEC)[1]


# --- framing counts grounded land (ruled 2026-10-13 by Jens Nordmark (@nordmarj): Peter I Island) -----

CONTINENT = box(0.0, 0.0, 10.0, 10.0)               # grounded land
SHELF_GROUND = box(10.0, 4.0, 11.0, 6.0)            # a shelf off its east coast, 111 km out
TIED = box(10.9, 4.5, 11.0, 4.7)                    # a grounded island at the shelf front, joined by it
SHELF = SHELF_GROUND.difference(TIED)               # the shelf part alone, as `iceshelf.Joined.shelves`
OUTLIER = box(14.2, 4.9, 14.5, 5.2)                 # 356 km off the shelf front and the tied island, 467 km
                                                    # off the grounded coast; 0.09% of the parent


def _shelved_parent():
    return MultiPolygon([CONTINENT.union(SHELF_GROUND), OUTLIER])   # the land drawn: shelves joined


def test_the_overseas_distance_does_not_count_the_shelves():
    parent = _shelved_parent()
    # Counting the shelf, the island is within reach and framed on the continent.
    assert 350.0 < mainland_distance_km(OUTLIER, primary_frame(parent, DEFAULT_SPEC)) < 365.0
    assert not choose_frame(OUTLIER, parent, DEFAULT_SPEC)[1]
    # Measured to the grounded frame it is overseas, framed on itself.
    measured = render.overseas_frame(parent, DEFAULT_SPEC, SHELF)
    assert 460.0 < mainland_distance_km(OUTLIER, measured) < 475.0
    frame, detached = choose_frame(OUTLIER, parent, DEFAULT_SPEC, SHELF)
    assert detached and frame.bounds == OUTLIER.bounds


def test_a_grounded_island_the_shelf_ties_to_the_frame_is_not_mainland():
    # The frame less the shelves still holds TIED, 356 km off: the cluster and size rules are taken on the
    # grounded land, where it is a speck apart.
    parent = _shelved_parent()
    rest = render.grounded(primary_frame(parent, DEFAULT_SPEC), SHELF)
    assert mainland_distance_km(OUTLIER, rest) < 365.0
    measured = render.overseas_frame(parent, DEFAULT_SPEC, SHELF)
    assert not measured.intersects(TIED) and measured.equals(CONTINENT)


def test_a_frame_no_shelf_meets_is_measured_as_before():
    far_shelf = box(-50.0, -80.0, 50.0, -70.0)
    for mainland, island in ((BIG, ISLAND), (SMALL, ISLAND), (BIG, FAR)):
        parent = _parent(mainland, island)
        candidate = primary_frame(parent, DEFAULT_SPEC)
        assert render.overseas_frame(parent, DEFAULT_SPEC, far_shelf, candidate) is candidate
        assert render.overseas_frame(parent, DEFAULT_SPEC, None, candidate) is candidate
        assert choose_frame(island, parent, DEFAULT_SPEC, far_shelf) == choose_frame(island, parent, DEFAULT_SPEC)
    # A shelf the frame meets but no part of it floats away from: the same decision.
    assert not choose_frame(ISLAND, _parent(BIG, ISLAND), DEFAULT_SPEC, box(29.0, 5.0, 30.0, 6.0))[1]


# --- the claimed ground ----------------------------------------------------------------------------

OUTLINE = box(0.0, 0.0, 10.0, 10.0)                 # ABC's outline, as Natural Earth draws it
CLAIMED = box(10.0, 0.0, 20.0, 6.0)                 # held by DEF, claimed by ABC: B01
CLAIMING = box(15.0, 1.0, 18.0, 4.0)                # ABC.2_1, wholly on the claimed ground, 555 km off


def _claim_store():
    store = BoundaryStore.__new__(BoundaryStore)
    store.disputed_areas = {"B01": {"held_by": "DEF", "claimed_by": "ABC", "case": "held"}}
    store.disputed_units = {"ABC.2_1": ("B01",)}
    store._claimed_keys = {}
    store._claimed_ground = {}
    store.country_geometry = lambda iso3: OUTLINE if iso3 == "ABC" else None
    store.disputed_features = lambda: {"B01": CLAIMED}
    return store


def _adm1(value, country="ABC"):
    return RegionCode(value=value, level=Level.ADM1, country=country)


def test_a_claiming_unit_is_framed_on_its_states_claimed_ground_and_not_anonymised():
    store = _claim_store()
    unit = _adm1("ABC.2_1")
    assert store.claimed_keys("ABC") == ["B01"]
    assert store.frames_on_claimed_ground(unit)
    ground = store.parent_geometry(unit)
    assert ground.covers(OUTLINE) and ground.covers(CLAIMED)
    frame, detached = choose_frame(CLAIMING, ground, DEFAULT_SPEC)
    assert not detached                      # so `engine.Card.land_layers` does not anonymise its parent
    assert frame.covers(CLAIMING) and frame.covers(OUTLINE)
    # Framed on the outline alone it was overseas, its country drawn as foreign grey.
    assert choose_frame(CLAIMING, OUTLINE, DEFAULT_SPEC)[1]


def test_only_the_claiming_units_take_the_claimed_ground():
    store = _claim_store()
    ordinary = _adm1("ABC.1_1")
    assert not store.frames_on_claimed_ground(ordinary)
    assert store.parent_geometry(ordinary).equals(OUTLINE)
    # A state claiming nothing it does not hold frames on its outline.
    store.disputed_areas["B01"]["held_by"] = "ABC"
    store._claimed_keys.clear()
    store._claimed_ground.clear()
    assert store.claimed_keys("ABC") == []
    assert not store.frames_on_claimed_ground(_adm1("ABC.2_1"))


# --- the guard, and the cache key ------------------------------------------------------------------


class _Store:
    """A country ABC: a mainland unit, an island 670 km off on nobody's ground, a unit 670 km off on
    ground the map draws as DEF's, a claiming unit on DEF-held ground ABC claims, and an island 50 km off
    that the old test called overseas."""

    def __init__(self):
        self.geometry = {"ABC.1_1": box(2.0, 2.0, 4.0, 4.0), "ABC.2_1": box(16.0, 20.0, 16.3, 20.3),
                         "ABC.3_1": box(16.0, 25.0, 16.3, 25.3), "ABC.4_1": CLAIMING,
                         "ABC.5_1": box(10.45, 8.0, 10.75, 8.3)}
        self.outline = MultiPolygon([OUTLINE, self.geometry["ABC.2_1"], self.geometry["ABC.5_1"]])
        self.world = gpd.GeoDataFrame({"iso3": ["ABC", "DEF", "DEF"]},
                                      geometry=[self.outline, box(15.0, 24.0, 18.0, 27.0), CLAIMED],
                                      crs="EPSG:4326", index=["ABC", "DEF", "DEF"])
        self.disputed_units = {"ABC.4_1": ("B01",)}

    def land_area_km2(self, code):
        return 1e6

    def parent_code(self, code):
        return RegionCode(value="ABC", level=Level.COUNTRY, country="ABC")

    def frames_on_claimed_ground(self, code):
        return code.value in self.disputed_units

    def claimed_keys(self, iso3):
        return ["B01"]

    def parent_geometry(self, code):
        if self.frames_on_claimed_ground(code):
            return MultiPolygon([*self.outline.geoms, CLAIMED])
        return self.outline

    def country_geometry(self, iso3):
        return self.outline

    def countries(self):
        return self.world

    def record(self, code):
        return type("Record", (), {"geometry": self.geometry[code.value]})()

    def drawn_geometry(self, code, geometry):
        return geometry


def _config():
    return dataclasses.replace(RunConfig(), eez_path=None)


def test_the_guard_says_which_way_each_card_is_framed():
    store, cfg = _Store(), _config()
    cases = {c: workers.framing_case(store, cfg, _adm1(c)) for c in store.geometry}
    assert cases == {"ABC.1_1": workers.FRAMING_PARENT, "ABC.2_1": workers.FRAMING_OVERSEAS,
                     "ABC.3_1": workers.FRAMING_NOT_DRAWN, "ABC.4_1": workers.FRAMING_CLAIMED,
                     "ABC.5_1": workers.FRAMING_PARENT}
    # A country card is no first-level card.
    assert workers.framing_case(store, cfg, RegionCode(value="ABC", level=Level.COUNTRY, country="ABC")) is None


def test_only_the_cards_the_rules_decide_are_named():
    store, cfg = _Store(), _config()
    named = {c for c in store.geometry if workers.framing_moves(store, cfg, _adm1(c))}
    # ABC.5_1: the old test called it overseas, it lies 50 km off. ABC.4_1: framed on the claimed ground.
    # ABC.2_1 and ABC.3_1 are overseas by both tests; ABC.1_1 is on the mainland by both.
    assert named == {"ABC.4_1", "ABC.5_1"}


def test_the_cache_key_moves_for_those_cards_alone(monkeypatch, tmp_path):
    monkeypatch.setattr(datastamp, "country_component", lambda store, cfg, iso3: "c")
    store = _Store()
    store.data_dir = tmp_path
    stamp = datastamp.DatasetStamp(world="w", _store=store, _cfg=_config())
    keys = {code: stamp.key(_adm1(code)) for code in store.geometry}
    assert keys == {code: stamp.key(_adm1(code)) for code in store.geometry}
    # The key every card had before the framing rules: no card named by them.
    monkeypatch.setattr(workers, "framing_moves", lambda *args, **kwargs: False)
    before = datastamp.DatasetStamp(world="w", _store=store, _cfg=_config())
    plain = {code: before.key(_adm1(code)) for code in store.geometry}
    for code in ("ABC.1_1", "ABC.2_1", "ABC.3_1"):
        assert keys[code] == plain[code], code            # exactly the key it had before
    for code in ("ABC.4_1", "ABC.5_1"):
        assert keys[code] != plain[code], code
    assert keys["ABC.4_1"] != keys["ABC.5_1"]                # it carries the claimed ground too


def test_the_component_moves_with_the_rule(monkeypatch):
    store = _Store()
    before = datastamp.framing_component(store, _adm1("ABC.5_1"))
    monkeypatch.setattr(render, "OVERSEAS_MIN_KM", render.OVERSEAS_MIN_KM + 1)
    assert datastamp.framing_component(store, _adm1("ABC.5_1")) != before
    monkeypatch.setattr(render, "OVERSEAS_ALGORITHM_VERSION", render.OVERSEAS_ALGORITHM_VERSION + 1)
    assert datastamp.framing_component(store, _adm1("ABC.5_1")) != before


# --- on the real data -------------------------------------------------------------------------------

DATA = datasets.path("boundaries")
needs_data = pytest.mark.skipif(
    not ((DATA / "ne_10m_admin_0_countries").exists() and (DATA / "ne_10m_admin_0_disputed_areas").exists()),
    reason="Natural Earth's layers not downloaded")


@pytest.fixture(scope="module")
def world():
    from src.codes import parse_one

    cfg = RunConfig.load(Path("config.toml"))
    store = BoundaryStore.from_config(cfg, allow_download=False)
    return store, cfg, parse_one


@needs_data
@pytest.mark.parametrize("value", ["CA-PE", "TZ-06", "ID-KR", "SO-AW", "SO-TO", "SO-WO", "UA-40"])
def test_the_cards_of_the_issue_are_framed_on_their_parent(world, value):
    store, cfg, parse_one = world
    code = parse_one(value, store.alpha2_to_alpha3())
    drawn = store.drawn_geometry(code, store.record(code).geometry)
    assert not choose_frame(drawn, store.parent_geometry(code), cfg.spec)[1], value


@needs_data
@pytest.mark.parametrize("value", ["US-HI", "ES-CN", "PT-20", "EC-W"])
def test_far_islands_stay_overseas(world, value):
    store, cfg, parse_one = world
    code = parse_one(value, store.alpha2_to_alpha3())
    drawn = store.drawn_geometry(code, store.record(code).geometry)
    assert choose_frame(drawn, store.parent_geometry(code), cfg.spec)[1], value


@needs_data
def test_famagusta_is_framed_on_the_whole_island(world):
    store, cfg, parse_one = world
    code = parse_one("CY-04", store.alpha2_to_alpha3())
    land = store.drawn_geometry(code, store.record(code).geometry)
    frame, detached = choose_frame(land, store.parent_geometry(code), cfg.spec)
    assert not detached
    # The Karpas peninsula, off the top of the card framed on Natural Earth's (southern) Cyprus.
    assert frame.bounds[2] >= land.bounds[2] - 0.05 and frame.bounds[3] >= land.bounds[3] - 0.05


@needs_data
def test_peter_i_island_is_framed_on_itself(world):
    """Peter I Island (`XQP`) is 387 km from the nearest ice-shelf front and 416 km from Antarctica's
    grounded frame: overseas, as it was before the shelves were joined (ruled 2026-10-13 by Jens Nordmark
    (@nordmarj): framing counts grounded land), while every other claim stays framed on the continent."""
    store, cfg, parse_one = world
    alpha2 = store.alpha2_to_alpha3()
    shelves = store.ice_shelves()
    continent = workers.claim_frame(store)
    land = store.record(parse_one("XQP", alpha2)).geometry
    assert 380.0 < mainland_distance_km(land, primary_frame(continent, cfg.spec)) < 395.0
    assert 410.0 < mainland_distance_km(land, render.overseas_frame(continent, cfg.spec, shelves)) < 425.0
    assert not choose_frame(land, continent, cfg.spec)[1]
    assert choose_frame(land, continent, cfg.spec, shelves)[1]
    # The predicate the cache key and the build's report read decides alike: the parent's-frame test and the
    # overseas distance agree, so XQP carries no framing component; the other claims are on the mainland.
    assert workers._tests(store, cfg, parse_one("XQP", alpha2), {}) == (True, True)
    assert not workers.framing_moves(store, cfg, parse_one("XQP", alpha2), {})
    for value in ("XQN", "XQB", "XQM"):
        code = parse_one(value, alpha2)
        assert workers._tests(store, cfg, code, {}) == (False, False), value
        assert not choose_frame(store.record(code).geometry, continent, cfg.spec, shelves)[1], value
