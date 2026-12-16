"""Two repairs of GADM's units, at either level, as rows of `geometry_repairs.tsv`: the parts a unit draws on another
country's ground, each named by a point (`boundaries.GADM_PARTS_DROPPED`), and the islands GADM draws in no unit,
added from Overture's land (`boundaries.GADM_ISLANDS_FROM_OVERTURE`). Each is keyed on the defective unit, sliced into
the keys of its own country and level only, and refuses once the dataset no longer holds the defect."""
from __future__ import annotations

import shutil

import geopandas as gpd
import pytest
from shapely.geometry import MultiPolygon, box

from src import boundaries, datastamp, judgements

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


# --- the rows and the keys --------------------------------------------------------------------------------------------

def test_the_rows_read_into_the_shapes_the_repairs_take(tmp_path):
    for table in judgements.COLUMNS:
        shutil.copy(judgements.NOTES / table, tmp_path / table)
    path = tmp_path / "geometry_repairs.tsv"
    text = path.read_text(encoding="utf-8-sig").rstrip("\n")
    rows = ["gadm\tparts-dropped\tXXX\tXXX.1.1_1\t-\t-\t-\t-\t1.25 0.05; 1.35 0.05\t-\t0.5 0.5\t-\tparts on another's ground",
            "gadm\tislands-from-overture\tXXX\tXXX.1_1\t-\t-\tovt county\t-\t3.1 0.1\t-\t-\t-\tan island GADM lacks"]
    path.write_text(text + "\n" + "\n".join(rows) + "\n", encoding="utf-8-sig")
    loaded = judgements.load(tmp_path)
    assert loaded["GADM_PARTS_DROPPED"]["XXX.1.1_1"] == (((1.25, 0.05), (1.35, 0.05)), ((0.5, 0.5),))
    assert loaded["GADM_ISLANDS_FROM_OVERTURE"]["XXX.1_1"] == ("ovt county", ((3.1, 0.1),))


def test_the_tables_entries_are_keyed_on_their_own_countrys_units():
    for gid, (dropped, _kept) in judgements.loaded()["GADM_PARTS_DROPPED"].items():
        assert gid.count(".") in (1, 2) and gid.endswith("_1") and dropped
    for gid, (source, points) in judgements.loaded()["GADM_ISLANDS_FROM_OVERTURE"].items():
        assert source in boundaries.GADM_ISLANDS_SOURCES and points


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
    # The first level's repairs join the country's GADM repairs; a country with none keeps them as they were.
    assert datastamp.gadm_repairs("XXX")["parts_dropped"] == first["parts_dropped"]
    assert "parts_dropped" not in datastamp.gadm_repairs("YYY")
