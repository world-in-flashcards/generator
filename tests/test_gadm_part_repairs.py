"""Three repairs of GADM's units, at either level, as rows of `geometry_repairs.tsv`: the parts a unit draws on another
country's ground, each named by a point (`boundaries.GADM_PARTS_DROPPED`), the islands GADM draws in no unit, added
from Overture's land (`boundaries.GADM_ISLANDS_FROM_OVERTURE`), and the ground along the border it leaves outside every
unit, added from Overture's counties (`boundaries.GADM_BORDER_FROM_OVERTURE`). Each is keyed on the defective unit, sliced into
the keys of its own country and level only, and refuses once the dataset no longer holds the defect."""
from __future__ import annotations

import shutil
from types import SimpleNamespace

import geopandas as gpd
import pytest
from shapely import get_parts
from shapely.geometry import MultiPolygon, box

from src import boundaries, datasets, datastamp, judgements, level0
from src.config import RunConfig

# A unit of three parts on a line: its main part, a far part it keeps (an exclave it holds) and, between the two, a
# part on another country's ground. No reach from one point divides them.
MAIN, BETWEEN, EXCLAVE = box(0.0, 0.0, 1.0, 1.0), box(1.2, 0.0, 1.3, 0.1), box(1.5, 0.0, 1.6, 0.1)
OTHER = box(-1.0, 0.0, 0.0, 1.0)


def _gadm(rows: dict, level: int = 1) -> gpd.GeoDataFrame:
    column = f"GID_{level}"
    gdf = gpd.GeoDataFrame({column: list(rows)}, geometry=list(rows.values()), crs="EPSG:4326")
    return gdf.set_index(column, drop=False)


@pytest.fixture(autouse=True)
def empty_tables(monkeypatch):
    monkeypatch.setattr(boundaries, "GADM_PARTS_DROPPED", {})
    monkeypatch.setattr(boundaries, "GADM_ISLANDS_FROM_OVERTURE", {})
    monkeypatch.setattr(boundaries, "GADM_BORDER_FROM_OVERTURE", {})


# --- parts dropped ----------------------------------------------------------------------------------------------------

def test_the_parts_a_point_names_are_dropped_and_every_other_part_kept(monkeypatch):
    monkeypatch.setattr(boundaries, "GADM_PARTS_DROPPED", {"XXX.1_1": (((1.25, 0.05),), ((0.5, 0.5), (1.55, 0.05)))})
    frame = _gadm({"XXX.1_1": MultiPolygon([MAIN, BETWEEN, EXCLAVE]), "XXX.2_1": OTHER})
    fixed = boundaries.drop_gadm_parts(frame, "XXX", 1)
    assert fixed.at["XXX.1_1", "geometry"].equals(MultiPolygon([MAIN, EXCLAVE]))
    assert fixed.at["XXX.2_1", "geometry"].equals(OTHER)
    assert frame.at["XXX.1_1", "geometry"].equals(MultiPolygon([MAIN, BETWEEN, EXCLAVE]))     # the input untouched


def test_an_entry_acts_on_its_own_level_and_country_only(monkeypatch):
    monkeypatch.setattr(boundaries, "GADM_PARTS_DROPPED", {"XXX.1.1_1": (((1.25, 0.05),), ())})
    first = _gadm({"XXX.1_1": MultiPolygon([MAIN, BETWEEN])})
    assert boundaries.drop_gadm_parts(first, "XXX", 1) is first
    second = _gadm({"XXX.1.1_1": MultiPolygon([MAIN, BETWEEN])}, level=2)
    assert boundaries.drop_gadm_parts(second, "XXX", 2).at["XXX.1.1_1", "geometry"].equals(MAIN)
    assert boundaries.drop_gadm_parts(second, "YYY", 2) is second


def test_a_redrawn_unit_or_a_guard_astray_stops_the_read_with_every_problem(monkeypatch):
    monkeypatch.setattr(boundaries, "GADM_PARTS_DROPPED", {
        "XXX.1_1": (((1.25, 0.05), (5.0, 5.0)), ((1.55, 0.05),)),       # a point in no part; a kept point dropped
        "XXX.2_1": (((-0.5, 0.5),), ()),                                 # every part dropped
        "XXX.3_1": (((9.0, 9.0),), ())})                                 # a unit the file lacks
    frame = _gadm({"XXX.1_1": MultiPolygon([MAIN, BETWEEN]), "XXX.2_1": OTHER})
    with pytest.raises(LookupError) as caught:
        boundaries.drop_gadm_parts(frame, "XXX", 1)
    said = str(caught.value)
    assert "5 5 is in no part of XXX.1_1" in said and "1.55 0.05 is in no part of XXX.1_1 the entry keeps" in said
    assert "drops every part of XXX.2_1" in said and "has no XXX.3_1" in said


def test_a_country_card_gadm_draws_loses_the_parts_the_files_code_names(monkeypatch):
    monkeypatch.setattr(boundaries, "GADM_PARTS_DROPPED", {"XXX": (((1.25, 0.05),), ((0.5, 0.5),))})
    monkeypatch.setattr(level0, "read", lambda source, data_dir, key: MultiPolygon([MAIN, BETWEEN]))

    def outline(source):
        store = SimpleNamespace(_level0_geometry={}, data_dir=None,
                                level0=SimpleNamespace(source=lambda iso3: source, key=lambda iso3: "XXX"))
        return boundaries.BoundaryStore.level0_geometry(store, "XYZ")

    assert outline("gadm").equals(MAIN)
    assert outline("wb").equals(MultiPolygon([MAIN, BETWEEN]))         # another dataset's outline has no such row


# --- islands from Overture --------------------------------------------------------------------------------------------

ISLAND = box(3.0, 0.0, 3.2, 0.2)
COAST = box(0.9, 0.0, 1.1, 1.0)          # Overture's coast reaching past GADM's: never added


def test_an_island_is_the_overture_part_covering_the_point_less_gadms_units():
    frame = _gadm({"XXX.1_1": MAIN, "XXX.2_1": OTHER})
    entries = {"XXX.2_1": ("ovt county", ((3.1, 0.1),))}
    fixed = boundaries.add_gadm_islands(frame, "XXX", entries, [ISLAND, COAST, MAIN])
    assert fixed.at["XXX.2_1", "geometry"].equals(MultiPolygon([OTHER, ISLAND]))
    assert fixed.at["XXX.1_1", "geometry"].equals(MAIN)
    assert boundaries.add_gadm_islands(frame, "XXX", {}, [ISLAND]) is frame


def test_an_island_gadm_draws_or_overture_lacks_stops_the_read():
    frame = _gadm({"XXX.1_1": MAIN})
    with pytest.raises(LookupError) as caught:
        boundaries.add_gadm_islands(frame, "XXX", {"XXX.1_1": ("ovt county", ((0.5, 0.5), (7.0, 7.0))),
                                                    "XXX.9_1": ("ovt county", ((3.1, 0.1),))}, [ISLAND, MAIN])
    said = str(caught.value)
    assert "0.5 0.5 already lies in a GADM unit" in said and "no part of Overture's land covers 7 7" in said
    assert "has no XXX.9_1" in said
    with pytest.raises(ValueError, match="no reader for ovt region"):
        boundaries.add_gadm_islands(frame, "XXX", {"XXX.1_1": ("ovt region", ((3.1, 0.1),))}, [ISLAND])


def test_the_store_applies_both_on_the_level_the_rows_name(monkeypatch):
    monkeypatch.setattr(boundaries, "GADM_PARTS_DROPPED", {"XXX.1.1_1": (((1.25, 0.05),), ())})
    monkeypatch.setattr(boundaries, "GADM_ISLANDS_FROM_OVERTURE", {"XXX.1.1_1": ("ovt county", ((3.1, 0.1),))})
    read = []

    class Store:
        def admin2_ovt(self, iso3):
            read.append(iso3)
            return gpd.GeoDataFrame(geometry=[ISLAND], crs="EPSG:4326")

    second = _gadm({"XXX.1.1_1": MultiPolygon([MAIN, BETWEEN])}, level=2)
    fixed = boundaries.BoundaryStore._gadm_part_repairs(Store(), second, "XXX", 2)
    assert fixed.at["XXX.1.1_1", "geometry"].equals(MultiPolygon([MAIN, ISLAND])) and read == ["XXX"]
    first = _gadm({"XXX.1_1": MAIN})
    assert boundaries.BoundaryStore._gadm_part_repairs(Store(), first, "XXX", 1) is first and read == ["XXX"]


def test_an_island_no_county_draws_is_read_from_overtures_land_round_its_point(monkeypatch):
    """The source `ovt land`: the coast itself, read in a small box round each point, and the counties never read."""
    monkeypatch.setattr(boundaries, "GADM_ISLANDS_FROM_OVERTURE", {
        "XXX.1_1": ("ovt land", ((3.1, 0.1),)), "XXX.2_1": ("ovt land", ((7.05, 0.05),))})
    boxes = []

    class Store:
        def admin2_ovt(self, iso3):
            raise AssertionError("no entry names the counties")

        def overture_coast(self, bbox):
            boxes.append(bbox)
            return [land for land in (ISLAND, box(7.0, 0.0, 7.1, 0.1)) if land.intersects(box(*bbox))]

    fixed = boundaries.BoundaryStore._gadm_part_repairs(Store(), _gadm({"XXX.1_1": MAIN, "XXX.2_1": OTHER}), "XXX", 1)
    assert fixed.at["XXX.1_1", "geometry"].equals(MultiPolygon([MAIN, ISLAND]))
    assert fixed.at["XXX.2_1", "geometry"].equals(MultiPolygon([OTHER, box(7.0, 0.0, 7.1, 0.1)]))
    assert len(boxes) == 2 and all(b[2] - b[0] == pytest.approx(2 * boundaries.GADM_ISLANDS_LAND_BOX) for b in boxes)


def test_an_island_from_overture_is_credited_to_the_theme_that_draws_it(monkeypatch):
    monkeypatch.setattr(boundaries, "GADM_GROUND_MOVED", {"MMM.1_1": ()})
    monkeypatch.setattr(boundaries, "GADM_ISLANDS_FROM_OVERTURE", {
        "XXX.1_1": ("ovt land", ((3.1, 0.1),)), "YYY.1_1": ("ovt county", ((3.1, 0.1),)),
        "ZZZ.1.1_1": ("ovt land", ((3.1, 0.1),))})
    credits = boundaries.gadm_overture_credits
    assert credits("XXX") == [boundaries.OVERTURE_LAND_ATTRIBUTION]
    assert credits("YYY") == credits("MMM") == [boundaries.OVERTURE_ATTRIBUTION]
    assert credits("ZZZ") == credits("AAA") == []          # a second-level row, and a country with none


def test_tokyo_and_pernambuco_hold_the_islands_gadm_lacks(monkeypatch):
    """Chichijima and Mukojima in Tokyo, the Saint Peter and Saint Paul rocks in Pernambuco: in no unit of GADM's."""
    if not all((datasets.path("boundaries") / f"gadm41_{iso3}.gpkg").exists() for iso3 in ("JPN", "BRA")):
        pytest.skip("GADM's files are not on this machine")
    from shapely.geometry import Point
    monkeypatch.setattr(boundaries, "GADM_ISLANDS_FROM_OVERTURE", judgements.loaded()["GADM_ISLANDS_FROM_OVERTURE"])
    store = boundaries.BoundaryStore.from_config(RunConfig.load(datasets.REPO / "config.toml"))
    for iso3, gid, points in (("JPN", "JPN.41_1", ((142.214, 27.069), (142.1383, 27.6829))),
                              ("BRA", "BRA.17_1", ((-29.3458, 0.91675),))):
        frame = store.adm1(iso3)
        for point in points:
            assert list(frame.index[frame.covers(Point(point))]) == [gid]


# --- border ground from Overture --------------------------------------------------------------------------------------

# Two counties, OTHER and MAIN, whose ground reaches past GADM's units at the top in two pieces, one named by a point.
COUNTIES = [box(-1.0, 0.0, 0.0, 1.0), MAIN.union(box(0.2, 0.9, 0.4, 1.2)).union(box(0.7, 0.9, 0.8, 1.05))]


def test_border_ground_is_the_countys_piece_covering_the_point_that_no_unit_holds():
    frame = _gadm({"XXX.1_1": MAIN, "XXX.2_1": OTHER})
    fixed = boundaries.add_gadm_border(frame, "XXX", {"XXX.1_1": ("ovt county", ((0.3, 1.1),))}, COUNTIES)
    assert fixed.at["XXX.1_1", "geometry"].equals(MAIN.union(box(0.2, 1.0, 0.4, 1.2)))      # the unnamed piece stays out
    assert fixed.at["XXX.2_1", "geometry"].equals(OTHER)
    assert frame.at["XXX.1_1", "geometry"].equals(MAIN)
    assert boundaries.add_gadm_border(frame, "XXX", {}, COUNTIES) is frame


def test_border_ground_gadm_draws_or_no_county_holds_stops_the_read():
    frame = _gadm({"XXX.1_1": MAIN})
    with pytest.raises(LookupError) as caught:
        boundaries.add_gadm_border(frame, "XXX", {"XXX.1_1": ("ovt county", ((0.5, 0.5), (7.0, 7.0))),
                                                   "XXX.9_1": ("ovt county", ((0.3, 1.1),))}, COUNTIES)
    said = str(caught.value)
    assert "0.5 0.5 already lies in a GADM unit" in said and "no Overture county covers 7 7" in said
    assert "has no XXX.9_1" in said
    with pytest.raises(ValueError, match="no reader for ovt region"):
        boundaries.add_gadm_border(frame, "XXX", {"XXX.1_1": ("ovt region", ((0.3, 1.1),))}, COUNTIES)


def test_the_same_points_on_both_levels_keep_a_unit_the_union_of_its_own(monkeypatch):
    points = ("ovt county", ((0.3, 1.1),))
    monkeypatch.setattr(boundaries, "GADM_BORDER_FROM_OVERTURE", {"XXX.1_1": points, "XXX.1.2_1": points})

    class Store:
        def admin2_ovt(self, iso3):
            return gpd.GeoDataFrame(geometry=COUNTIES, crs="EPSG:4326")

    halves = {"XXX.1.1_1": box(0.0, 0.0, 1.0, 0.5), "XXX.1.2_1": box(0.0, 0.5, 1.0, 1.0)}
    first = boundaries.BoundaryStore._gadm_part_repairs(Store(), _gadm({"XXX.1_1": MAIN}), "XXX", 1)
    second = boundaries.BoundaryStore._gadm_part_repairs(Store(), _gadm(halves, level=2), "XXX", 2)
    assert second.at["XXX.1.1_1", "geometry"].equals(halves["XXX.1.1_1"])
    assert second.geometry.union_all().equals(first.at["XXX.1_1", "geometry"])


def test_every_point_of_a_units_border_row_stands_in_its_parents_row():
    rows = judgements.loaded()["GADM_BORDER_FROM_OVERTURE"]
    for gid, (source, points) in rows.items():
        assert source in boundaries.GADM_BORDER_SOURCES and points
        if gid.count(".") == 2:
            assert set(points) <= set(rows[gid.rsplit(".", 1)[0] + "_1"][1]), gid


# --- the rows and the keys --------------------------------------------------------------------------------------------

def test_the_rows_read_into_the_shapes_the_repairs_take(tmp_path):
    for table in judgements.COLUMNS:
        shutil.copy(judgements.NOTES / table, tmp_path / table)
    path = tmp_path / "geometry_repairs.tsv"
    text = path.read_text(encoding="utf-8-sig").rstrip("\n")
    rows = ["gadm\tparts-dropped\tXXX\tXXX.1.1_1\t-\t-\t-\t-\t1.25 0.05; 1.35 0.05\t-\t0.5 0.5\t-\tparts on another's ground",
            "gadm\tislands-from-overture\tXXX\tXXX.1_1\t-\t-\tovt county\t-\t3.1 0.1\t-\t-\t-\tan island GADM lacks",
            "gadm\tborder-from-overture\tXXX\tXXX.1_1\t-\t-\tovt county\t-\t0.3 1.1\t-\t-\t-\tborder ground GADM lacks"]
    path.write_text(text + "\n" + "\n".join(rows) + "\n", encoding="utf-8-sig")
    loaded = judgements.load(tmp_path)
    assert loaded["GADM_PARTS_DROPPED"]["XXX.1.1_1"] == (((1.25, 0.05), (1.35, 0.05)), ((0.5, 0.5),))
    assert loaded["GADM_ISLANDS_FROM_OVERTURE"]["XXX.1_1"] == ("ovt county", ((3.1, 0.1),))
    assert loaded["GADM_BORDER_FROM_OVERTURE"]["XXX.1_1"] == ("ovt county", ((0.3, 1.1),))


def test_the_tables_entries_are_keyed_on_their_own_countrys_units():
    for gid, (dropped, _kept) in judgements.loaded()["GADM_PARTS_DROPPED"].items():
        assert dropped and (gid.isalpha() and len(gid) == 3 or gid.count(".") in (1, 2) and gid.endswith("_1"))
    for gid, (source, points) in judgements.loaded()["GADM_ISLANDS_FROM_OVERTURE"].items():
        assert source in boundaries.GADM_ISLANDS_SOURCES and points


def test_no_square_at_a_whole_degree_point_is_left_in_a_unit_gadm_draws(monkeypatch):
    """Antigua and Barbuda's units and outline and Tobago: each held a square one arc-second wide on a whole meridian and
    a whole parallel, in open sea."""
    if not all((datasets.path("boundaries") / f"gadm41_{iso3}.gpkg").exists() for iso3 in ("ATG", "TTO")):
        pytest.skip("GADM's files are not on this machine")
    monkeypatch.setattr(boundaries, "GADM_PARTS_DROPPED", judgements.loaded()["GADM_PARTS_DROPPED"])
    store = boundaries.BoundaryStore.from_config(RunConfig.load(datasets.REPO / "config.toml"))
    grounds = [store.level0_geometry("ATG"), *store.adm1("ATG").geometry, *store.adm1("TTO").geometry]
    left = [part for ground in grounds for part in get_parts(ground)
            if part.area < 1e-6 and all(abs(v - round(v)) < 0.002 for v in part.centroid.coords[0])]
    assert not left


def test_the_key_holds_a_countrys_rows_of_one_level_and_nothing_where_it_has_none(monkeypatch):
    monkeypatch.setattr(boundaries, "GADM_PARTS_DROPPED", {"XXX.1_1": (((1.25, 0.05),), ()),
                                                           "XXX.1.1_1": (((1.25, 0.05),), ((0.5, 0.5),))})
    monkeypatch.setattr(boundaries, "GADM_ISLANDS_FROM_OVERTURE", {"XXX.1.1_1": ("ovt county", ((3.1, 0.1),))})
    monkeypatch.setattr(datastamp, "ovt_counties_digest", lambda store, iso3: f"counties of {iso3}")
    assert datastamp.gadm_part_repairs("YYY", 1) == {} and datastamp.gadm_part_repairs("YYY", 2) == {}
    first = datastamp.gadm_part_repairs("XXX", 1)
    assert first == {"parts_dropped": {"units": {"XXX.1_1": [[[1.25, 0.05]], []]},
                                       "algorithm": boundaries.GADM_PARTS_DROPPED_ALGORITHM_VERSION}}
    second = datastamp.gadm_part_repairs("XXX", 2, store=object())
    assert second["parts_dropped"]["units"] == {"XXX.1.1_1": [[[1.25, 0.05]], [[0.5, 0.5]]]}
    assert second["islands_from_overture"]["units"] == {"XXX.1.1_1": ["ovt county", [[3.1, 0.1]]]}
    assert second["islands_from_overture"]["counties"] == "counties of XXX"
    assert "counties" not in datastamp.gadm_part_repairs("XXX", 2)["islands_from_overture"]
    # An island of Overture's `base` land: the key holds the rows round its point, not the counties.
    monkeypatch.setattr(boundaries, "GADM_ISLANDS_FROM_OVERTURE", {"XXX.1.1_1": ("ovt land", ((3.1, 0.1),))})
    store = SimpleNamespace(overture_base_digest=lambda kind, bbox: [kind, [round(v, 6) for v in bbox]])
    land = datastamp.gadm_part_repairs("XXX", 2, store=store)["islands_from_overture"]
    assert land["land"] == [["coast", [3.09, 0.09, 3.11, 0.11]]] and "counties" not in land
    # A country card's outline has a key of its own (`datastamp.level0_component`), apart from its units'.
    monkeypatch.setitem(boundaries.GADM_PARTS_DROPPED, "XXX", (((1.25, 0.05),), ()))
    assert datastamp.gadm_part_repairs("XXX", 0)["parts_dropped"]["units"] == {"XXX": [[[1.25, 0.05]], []]}
    assert datastamp.gadm_part_repairs("XXX", 1) == first
    # The first level's repairs join the country's GADM repairs; a country with none keeps them as they were.
    assert datastamp.gadm_repairs("XXX")["parts_dropped"] == first["parts_dropped"]
    assert "parts_dropped" not in datastamp.gadm_repairs("YYY")


def test_a_country_cards_key_moves_with_its_own_row_only(monkeypatch):
    monkeypatch.setattr(level0, "edition", lambda source, data_dir, key: f"{source} {key}")

    def key(source):
        table = SimpleNamespace(source=lambda iso3: source, key=lambda iso3: "XXX", row_digest=lambda iso3: "row")
        return datastamp.level0_component(SimpleNamespace(level0=table, data_dir=".", level0_neighbours=lambda iso3: []),
                                          "XYZ")

    before = key("gadm"), key("wb")
    monkeypatch.setattr(boundaries, "GADM_PARTS_DROPPED", {"YYY": (((1.25, 0.05),), ()), "XXX.1_1": (((1.25, 0.05),), ())})
    assert (key("gadm"), key("wb")) == before
    monkeypatch.setattr(boundaries, "GADM_PARTS_DROPPED", {"XXX": (((1.25, 0.05),), ())})
    assert key("gadm") != before[0] and key("wb") == before[1]


def test_the_key_holds_a_countrys_border_rows_and_the_counties_they_are_cut_from(monkeypatch):
    monkeypatch.setattr(boundaries, "GADM_BORDER_FROM_OVERTURE", {"XXX.1_1": ("ovt county", ((0.3, 1.1),))})
    monkeypatch.setattr(datastamp, "ovt_counties_digest", lambda store, iso3: f"counties of {iso3}")
    assert datastamp.gadm_part_repairs("XXX", 2) == {} and datastamp.gadm_part_repairs("YYY", 1) == {}
    held = datastamp.gadm_part_repairs("XXX", 1)["border_from_overture"]
    assert "XXX.1_1" in str(held) and str(boundaries.GADM_BORDER_ALGORITHM_VERSION) in str(held)
