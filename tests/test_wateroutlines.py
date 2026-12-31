"""The outlines rebuilt from their sources: the limits a person drew, the joins, the cleaning, and what each row asks for."""

import json

import pytest
import shapely

from src import datasets, physical, wateroutlines as W


def limits(*rows):
    out = []
    for kind, points in rows:
        out.append({"code": "Q1", "kind": kind, "value": points, "source": "a source"})
    return out


def island(x0, y0, x1, y1):
    return shapely.box(x0, y0, x1, y1)


# a bay open to the west, between two arms of land
BAY = shapely.union_all([island(1, 3, 10, 4), island(9, 0, 10, 4), island(1, 0, 10, 1)])


def test_a_bay_is_what_the_line_closes():
    sea = W.draw_by_hand(limits(("box", [(0, -1), (11, 5)]), ("line", [(1, 1), (1, 3)]), ("inside", [(5, 2)])), BAY)
    assert sea.area == pytest.approx(8 * 2, rel=1e-3)


def test_a_line_short_of_the_coast_is_refused():
    with pytest.raises(W.OutlineError, match="edge of its box"):
        W.draw_by_hand(limits(("box", [(0, -1), (11, 5)]), ("line", [(1, 1), (1, 2.5)]), ("inside", [(5, 2)])), BAY)


def test_a_point_on_land_is_refused():
    with pytest.raises(W.OutlineError, match="on land"):
        W.draw_by_hand(limits(("box", [(0, -1), (11, 5)]), ("line", [(1, 1), (1, 3)]), ("inside", [(9.5, 2)])), BAY)


def test_an_island_in_the_water_is_a_hole():
    land = shapely.union_all([BAY, island(4, 1.5, 5, 2)])
    sea = W.draw_by_hand(limits(("box", [(0, -1), (11, 5)]), ("line", [(1, 1), (1, 3)]), ("inside", [(7, 2)])), land)
    assert len(sea.interiors) == 1


def test_a_width_leaves_out_the_narrow_arm():
    ground = limits(("limit", [(0, 0), (2, 0), (2, 2), (0, 2)]), ("inside", [(0.5, 0.5)]))
    land = shapely.difference(island(1, 0, 2, 2), island(1, 1, 2, 1.02))        # an inlet about 2 km wide
    wide, narrow = W.draw_by_hand(ground, land), W.draw_by_hand(ground + limits(("width", 8.0)), land)
    assert wide.bounds[2] == pytest.approx(2) and narrow.bounds[2] < 1.05


def test_points_are_latitude_first():
    assert W.read_points("-33.5 115; 60 5") == [(115, -33.5), (5, 60)]
    with pytest.raises(W.OutlineError, match="off the globe"):
        W.read_points("115 -33.5")


@pytest.mark.parametrize("row, message", [
    ("Q1\tA\troute\t\t1 1\ts\tme", "none of"),
    ("Q1\tA\tbox\t\t1 1\ts\tme", "of 1 points"),
    ("Q1\tA\tline\t\t1 1; 2 2\t\tme", "no source"),
])
def test_a_bad_limit_is_refused(tmp_path, row, message):
    path = tmp_path / "c.tsv"
    path.write_text("code\twater\tkind\tname\tpoints\tsource\tby\n" + row + "\n", encoding="utf-8")
    with pytest.raises(W.OutlineError, match=message):
        W.load_closings(path)


def test_two_pieces_with_a_seam_are_one_water():
    whole = W.join([island(0, 0, 1, 1), island(1.0005, 0, 2, 1)])
    assert len(shapely.get_parts(whole)) == 1
    assert len(shapely.get_parts(W.join([island(0, 0, 1, 1), island(1.1, 0, 2, 1)]))) == 2


def test_cleaning_drops_only_specks_and_keeps_segments_short():
    lake = shapely.union_all([island(0, 0, 8, 4), island(9, 0, 9.001, 0.001), island(9, 2, 9.5, 2.5)])
    done = W.clean(lake)
    assert len(shapely.get_parts(done)) == 2 and done.area == pytest.approx(32.25, rel=1e-3)
    ring = shapely.get_coordinates(max(shapely.get_parts(done), key=lambda p: p.area).exterior)
    assert max(abs(b - a).max() for a, b in zip(ring, ring[1:])) <= 1.0 + 1e-9


ROW = {"key": "P000900", "code": "Q1", "kind": "lake", "placeEng": "A Lake", "geomSource": W.HYDROLAKES, "geomId": "7 + 8", "neId": "5+6"}


def test_what_a_row_asks_for():
    assert W.wanted_of([ROW], {}) == {W.HYDROLAKES: ["7", "8"], W.NE_LAKES: ["5", "6"],
                                       W.LAKES_TODAY: ["5", "6"]}
    assert W.wanted_of([ROW | {"geomSource": W.NE_LAKES, "geomId": "5"}], {}) == {W.NE_LAKES: ["5"]}
    assert W.replaces(ROW | {"kind": "sea"}) == []
    two = ROW | {"kind": "sea", "geomSource": f"{W.IHO} + {W.SEAVOX}"}
    assert W.wanted_of([two], {}) == {W.IHO: ["7", "8"], W.SEAVOX: ["7", "8"]}


def test_an_unknown_source_and_a_missing_limit_are_refused():
    with pytest.raises(W.OutlineError, match="no reader"):
        W.wanted_of([ROW | {"geomSource": "Somebody's lakes"}], {})
    with pytest.raises(W.OutlineError, match="no limits for Q1"):
        W.wanted_of([ROW | {"geomSource": W.BY_HAND, "geomId": "Q1"}], {})


def test_a_feature_the_dataset_lacks_is_refused():
    with pytest.raises(W.OutlineError, match="holds no feature 8"):
        W.outline(ROW, {W.HYDROLAKES: {"7": island(0, 0, 1, 1)}}, {})


def test_a_limit_cuts_a_joined_water():
    read = {W.HYDROLAKES: {"7": island(0, 0, 1, 1), "8": island(1, 0, 3, 1)}}
    cut = W.outline(ROW, read, {"Q1": limits(("limit", [(0, 0), (2, 0), (2, 1), (0, 1)]))})
    assert cut.area == pytest.approx(2, rel=1e-3)


def test_a_gazetteer_shape_is_read(tmp_path, monkeypatch):
    folder = tmp_path / "marine" / "gazetteer" / "geometries"
    folder.mkdir(parents=True)
    text = "<http://www.opengis.net/def/crs/OGC/1.3/CRS84> MULTIPOLYGON (((0 0, 1 0, 1 1, 0 1, 0 0)))"
    (folder / "9.jsonld").write_text(json.dumps({"mr:hasGeometry": [{"gsp:asWKT": text}]}), encoding="utf-8")
    monkeypatch.setenv("WIF_DATASETS", str(tmp_path))
    assert W.read_gazetteer(["9", "10"])["9"].area == 1


@pytest.mark.parametrize("ids", [["7", "8"], [7, 8]])
def test_a_shapefile_is_asked_by_text_or_number_and_a_split_feature_is_joined(tmp_path, monkeypatch, ids):
    import geopandas as gpd

    boxes = [island(0, 0, 1, 1), island(1, 0, 2, 1), island(5, 5, 6, 6)]
    gpd.GeoDataFrame({"ID": [ids[0], ids[0], ids[1]]}, geometry=boxes, crs=4326).to_file(tmp_path / "seas.shp")
    monkeypatch.setattr(W.datasets, "path", lambda where: tmp_path / where)
    monkeypatch.setitem(W.VECTOR_FILES, "a source", ("seas.shp", None, "ID"))
    found = W.read_vector("a source", ["7", "9"])
    assert set(found) == {"7"} and found["7"].area == pytest.approx(2, rel=1e-3)


def test_the_outlines_are_rebuilt_only_where_what_they_follow_from_moved(tmp_path, monkeypatch):
    rows, built = physical.load_table()[:2], []
    monkeypatch.setattr(W, "load_closings", lambda: {})
    monkeypatch.setattr(W, "build", lambda rows, closings, jobs, log: (built.append(1) or {}, {}))
    monkeypatch.setattr(W, "write", lambda path, outlines, replaced: path.write_text("x", encoding="utf-8"))
    path = tmp_path / "outlines.gpkg"
    W.ensure(path, rows, log=lambda m: None)
    W.ensure(path, rows, log=lambda m: None)
    assert len(built) == 1
    W.ensure(path, [{**rows[0], "geomId": "1"}, rows[1]], log=lambda m: None)
    assert len(built) == 2


def test_the_committed_limits_fit_the_committed_table():
    if not datasets.tables(W.CLOSINGS).exists() or not datasets.tables("physical_features.tsv").exists():
        pytest.skip("no table of waters")
    rows, closings = physical.load_table(), W.load_closings()
    by_code = {physical.code_of(r): r for r in rows}
    assert set(closings) <= set(by_code)
    drawn = {c for c, r in by_code.items() if r["geomSource"] == W.BY_HAND}
    assert drawn <= set(closings)
    W.wanted_of(rows, closings)
    for code in drawn:
        ground, seed = W.ground_of(closings[code]), W.one(closings[code], "inside")
        assert ground.contains(shapely.Point(seed[0])), code
        assert all(shapely.intersects(ground, shapely.Point(p)) for r in closings[code] if r["kind"] == "line" for p in r["value"]), code


def test_a_lake_that_gives_way_leaves_its_neighbour():
    old, outline = shapely.box(0, 0, 3, 1), shapely.box(0, 0, 1, 1)
    neighbour, itself = shapely.box(2, 0, 3, 1), shapely.box(0, 0, 1.2, 1)       # what lies between them is dry today
    left = W.gives_way(old, outline, [neighbour, itself, shapely.box(8, 8, 9, 9)])
    assert left.contains(shapely.Point(0.5, 0.5)) and left.contains(shapely.Point(1.5, 0.5))
    assert not left.intersects(neighbour)
    assert W.gives_way(old, outline, [itself]).equals(old), "the same water read from another dataset is no neighbour"
