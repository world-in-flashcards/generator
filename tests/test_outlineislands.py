"""The islands a country's own units draw and its outline lacks (`src/outlineislands.py`): what is an island, the list
that decides which countries gain them, and the keys that move with it."""
from __future__ import annotations

from types import SimpleNamespace

import geopandas as gpd
import pytest
from shapely.geometry import MultiPolygon, box

from src import boundaries, datasets, datastamp, level0, outlineislands as oi

MAIN = box(0.0, 0.0, 1.0, 1.0)
ISLET = box(1.01, 0.5, 1.02, 0.51)             # about 1 km off the outline: the same coast, drawn by another dataset
FAR = box(3.0, 0.0, 3.1, 0.1)
FARTHER = box(5.0, 0.0, 5.1, 0.1)


def test_an_island_is_a_units_part_with_none_of_the_outline_near():
    assert [g.bounds for g in oi.islands([MultiPolygon([box(0, 0, 1.005, 1), ISLET]), FAR], MAIN)] == [FAR.bounds]
    assert oi.with_islands([MAIN, FAR], MAIN).equals(MultiPolygon([MAIN, FAR]))
    assert oi.with_islands([MAIN, ISLET], MAIN) is MAIN


def test_a_part_across_180_degrees_is_compared_with_the_outline_there():
    outline = box(179.9, 0.0, 180.0, 0.1)
    assert oi.islands([box(-180.0, 0.0, -179.95, 0.1)], outline) == []
    assert len(oi.islands([box(-179.0, 0.0, -178.95, 0.1)], outline)) == 1


def test_a_large_part_beside_a_small_island_of_the_outline_is_near_it():
    """The distance is between the ground, not the boxes: an atoll's box reaches an islet its rim does not."""
    ring = box(10.0, 0.0, 10.5, 0.5).difference(box(10.02, 0.02, 10.48, 0.48))
    assert len(oi.islands([ring], box(10.24, 0.24, 10.26, 0.26))) == 1
    assert oi.islands([ring], box(10.03, 0.24, 10.04, 0.26)) == []


def test_the_parts_of_an_atoll_are_one_group():
    assert [len(g) for g in oi.groups([FAR, box(3.12, 0.0, 3.13, 0.01), FARTHER])] == [2, 1]
    assert oi.groups([]) == []


def _table(tmp_path, *rows):
    path = tmp_path / oi.FILE
    path.write_text("\n".join(["\t".join(oi.COLUMNS), *("\t".join(r) for r in rows)]) + "\n", encoding="utf-8")
    return path


def test_the_table_is_read_strictly_and_absent_lists_nothing(tmp_path):
    assert oi.load(tmp_path / oi.FILE) == {}
    row = ("XXX", "units", "2", "1.00", "0.80", "gadm", "2026-12-28", "why it is listed")
    assert oi.load(_table(tmp_path, row))["XXX"]["islands_from"] == "units"
    for bad, said in (((row, row), "listed twice"), ((("XX", *row[1:]),), "not an alpha-3"),
                      ((("XXX", "gb", *row[2:]),), "takes islands from 'gb'"),
                      (((*row[:-1], " "),), "XXX has no #why")):
        with pytest.raises(ValueError, match=said):
            oi.load(_table(tmp_path, *bad))
    (tmp_path / oi.FILE).write_text("country\tmeasured\n", encoding="utf-8")
    with pytest.raises(ValueError, match="columns"):
        oi.load(tmp_path / oi.FILE)


def test_a_new_measurement_keeps_the_rows_reason_and_a_new_row_needs_one():
    old = {"XXX": {"country": "XXX", "km2": "1.00", "#why": "kept"}}
    assert oi.merged(old, {"XXX": {"country": "XXX", "km2": "2.00"}})["XXX"] == {
        "country": "XXX", "km2": "2.00", "#why": "kept"}
    assert oi.merged(old, {"YYY": {"country": "YYY"}}, "new").keys() == {"XXX", "YYY"}
    with pytest.raises(ValueError, match="YYY is not in the table"):
        oi.merged(old, {"YYY": {"country": "YYY"}})


def test_a_region_map_draws_the_islands_a_listed_countrys_row_lacks(monkeypatch):
    """A region's question map draws the countries from Natural Earth's rows: a listed country keeps its row, nothing is
    cut, and the islands of its card the row lacks are drawn beside it."""
    from src import sharedmaps

    def moved(listed):
        store = _store(monkeypatch, listed)
        monkeypatch.setattr(store, "natural_earth_geometry", lambda iso3: MAIN, raising=False)
        return sharedmaps.moved_land(store, ["XXX", "ZZZ"])

    assert moved({}) == {} and moved({"YYY": {"islands_from": "units"}}) == {}
    copy, own = moved({"XXX": {"islands_from": "units"}})["XXX"]
    assert copy.is_empty and own.equals(FAR)


def test_only_the_region_map_a_listed_country_belongs_to_takes_a_new_key(tmp_path):
    from src import questionmaps
    from src.codes import Level

    def key(members, *rows):
        _table(tmp_path, *rows)
        cfg = SimpleNamespace(notes_file=tmp_path / "regions.tsv")
        job = questionmaps.QuestionJob("M49-1", members[0], members[0], Level.COUNTRY.value, {c: c for c in "ABC"},
                                       tuple(members), "out", cfg, members=tuple(members), draw_whole=True,
                                       level=Level.COUNTRY.value)
        return questionmaps.job_key(job, {})

    row = ("XXX", "units", "2", "1.00", "0.80", "gadm", "2026-12-28", "why it is listed")
    assert key(["FRA", "XXX"]) != key(["FRA", "XXX"], row)
    assert key(["FRA", "DEU"]) == key(["FRA", "DEU"], row)


def _store(monkeypatch, listed):
    store = boundaries.BoundaryStore.__new__(boundaries.BoundaryStore)
    store.outline_island_countries, store._outlines_with_islands, store.data_dir = listed, {}, "."
    monkeypatch.setattr(store, "published_outline", lambda iso3: MAIN, raising=False)
    monkeypatch.setattr(store, "subdivision_frame",
                        lambda iso3: gpd.GeoDataFrame(geometry=[MAIN, FAR], crs="EPSG:4326"), raising=False)
    monkeypatch.setattr(store, "alpha3_to_alpha2", lambda: {"XXX": "XX"}, raising=False)
    return store


def test_only_a_listed_countrys_outline_gains_islands(monkeypatch):
    monkeypatch.setattr(level0, "read", lambda source, data_dir, key: MultiPolygon([MAIN, FAR, FARTHER]))
    assert _store(monkeypatch, {}).country_geometry("XXX") is MAIN
    assert _store(monkeypatch, {"YYY": {"islands_from": "units"}}).country_geometry("XXX") is MAIN
    listed = _store(monkeypatch, {"XXX": {"islands_from": "units"}})
    assert listed.country_geometry("XXX").equals(MultiPolygon([MAIN, FAR])) and listed.published_outline("XXX") is MAIN
    both = _store(monkeypatch, {"XXX": {"islands_from": "units+ovt"}})
    assert both.country_geometry("XXX").equals(MultiPolygon([MAIN, FAR, FARTHER]))


def test_the_component_moves_with_the_units_and_where_the_islands_come_from(monkeypatch):
    monkeypatch.setattr(datastamp, "country_component", lambda store, cfg, iso3: units[iso3])
    monkeypatch.setattr(datastamp, "_alpha2", lambda store, iso3: "XX")
    monkeypatch.setattr(level0, "edition", lambda source, data_dir, key: edition[0])
    units, edition = {"XXX": "a"}, ["one"]

    def key(source):
        store = SimpleNamespace(outline_island_countries={"XXX": {"islands_from": source}}, data_dir=".")
        return datastamp.outline_islands_component(store, None, "XXX")

    before = key("units"), key("units+ovt")
    assert before[0] != before[1]
    edition[0] = "two"
    assert key("units") == before[0] and key("units+ovt") != before[1]
    units["XXX"] = "b"
    assert key("units") != before[0]


def test_the_component_is_part_of_the_prepared_entries():
    from src import prepared

    assert "outline_islands" in prepared.STAGE1_PARTS


def test_the_table_lies_beside_the_notes_file(tmp_path):
    assert oi.table_path(SimpleNamespace(notes_file=tmp_path / "regions.tsv")) == tmp_path / oi.FILE
    assert oi.table_path(SimpleNamespace(notes_file=None)) == datasets.resolve("assets/notes") / oi.FILE
