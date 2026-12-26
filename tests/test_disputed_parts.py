"""The disputed areas Natural Earth's layer lacks, read as Overture parts (the Qazax exclaves ruled
claimed-not-held 2026-10-22 by Jens Nordmark (@nordmarj)), and Artsvashen given back to Gadabay."""

from pathlib import Path

import pytest
from shapely.geometry import Point

from src import boundaries, disputed
from src import datasets

AREAS = datasets.resolve("assets/notes/disputed_areas.tsv")
UNITS = datasets.resolve("assets/notes/disputed_units.tsv")


def test_every_part_key_has_an_entry_and_a_row():
    areas = disputed.load_areas(AREAS)
    parts = {k for k in areas if disputed.is_part_key(k)}
    assert parts == set(boundaries.OVERTURE_DISPUTED_PARTS)
    for key in parts:
        region, points = boundaries.OVERTURE_DISPUTED_PARTS[key]
        assert points and areas[key]["case"] == disputed.HELD


def test_holders_and_claimants():
    areas = disputed.load_areas(AREAS)
    for key in ("O01", "O02", "O03"):
        assert (areas[key]["held_by"], areas[key]["claimed_by"]) == ("ARM", "AZE")
    assert (areas["O04"]["held_by"], areas["O04"]["claimed_by"]) == ("AZE", "ARM")


def test_qazax_is_the_claiming_unit():
    units = disputed.load_units(UNITS, disputed.load_areas(AREAS))
    assert set(units["AZ-QAZ"]) >= {"O01", "O02"}


def test_the_three_kinds_of_key_are_told_apart():
    assert disputed.is_ne_key("B38") and disputed.is_ne_key("C04") and not disputed.is_ne_key("O01")
    assert not disputed.is_ne_key("K01") and disputed.is_card_key("K01") and not disputed.is_part_key("K01")
    assert disputed.is_part_key("O01") and not disputed.is_card_key("O01")


def test_part_keys_draw_no_line_zone(tmp_path, monkeypatch):
    # An Overture part's outline is the recognised border itself (accepted 2026-10-22 by Jens Nordmark
    # (@nordmarj)), so it widens no line comparison: the store's lines are the same with or without one.
    # A Natural Earth area on the same spot does draw lines there, so the scene is not one that draws none.
    import geopandas as gpd
    from shapely.geometry import box

    from src import worldbank

    world = gpd.GeoDataFrame({"geometry": [box(0, 0, 1, 1), box(1, 0, 2, 1)]}, index=["AAA", "BBB"], crs="EPSG:4326")
    # the World Bank draws the AAA-BBB border 33 km east of the fills' edge
    monkeypatch.setattr(worldbank, "is_present", lambda *args, **kwargs: True)
    monkeypatch.setattr(disputed, "read_wb_units", lambda path: [("A", "AAA", False, box(0, 0, 1.3, 1)),
                                                                 ("B", "BBB", False, box(1.3, 0, 2, 1))])

    def lines(keys):
        row = {"held_by": "AAA", "claimed_by": "BBB", "case": disputed.HELD}
        store = boundaries.BoundaryStore(tmp_path, disputed_areas={k: dict(row) for k in keys})
        store.countries = lambda *args, **kwargs: world
        store.disputed_features = lambda: {k: box(0.9, 0.4, 1.0, 0.5) for k in keys}
        return disputed.lines_digest(store.disputed_lines())

    nothing = lines([])
    assert lines(["O01"]) == nothing
    assert lines(["B01"]) != nothing


@pytest.mark.skipif(not datasets.path("overture/release").exists(), reason="no Overture mirror")
def test_parts_read_by_code_and_point():
    parts = boundaries.read_overture_parts(sorted(boundaries.OVERTURE_DISPUTED_PARTS), datasets.path("overture"))
    for key, (_region, points) in boundaries.OVERTURE_DISPUTED_PARTS.items():
        assert all(parts[key].covers(Point(*p)) for p in points)


def test_held_ground_constants():
    assert boundaries.OVERTURE_HELD_GROUND == {"AZ-GAD": ("O04",)}
    assert 0 < boundaries.HELD_PART_MIN_SHARE <= 1 and 0 < boundaries.HELD_CARD_MAX_SHARE <= 1


@pytest.fixture(scope="module")
def store():
    if not (datasets.path("overture/release").exists() and datasets.path("boundaries").exists()):
        pytest.skip("no boundary data")
    from src import workers

    return workers.store_for(disputed._config())


def _code(store, value):
    from src.codes import Level, RegionCode

    if len(value) == 3:
        return RegionCode(value=value, level=Level.COUNTRY, country=value)
    return RegionCode(value=value, level=Level.ADM1, country=disputed.store_country(store, value))


def test_artsvashen_is_gadabays_ground(store):
    gad = store.subdivision_frame("AZE").loc["AZ-GAD"].geometry
    assert gad.covers(Point(*boundaries.OVERTURE_DISPUTED_PARTS["O04"][1][0]))


def test_unassigned_ground_constants():
    # Ruled 2026-10-27: Tiris Zemmour's corner, left in no region by release 2026-09-23.1, goes back to MR-11.
    # Ruled 2026-12-24 ("Lhasa, who runs it"): the Golmud Tibet-Qinghai Industrial Park, in no region, is CN-XZ's.
    assert set(boundaries.OVERTURE_UNASSIGNED_GROUND) == {"MR-11", "CN-XZ"}
    for (x, y), (x0, y0, x1, y1) in boundaries.OVERTURE_UNASSIGNED_GROUND.values():
        assert x0 < x < x1 and y0 < y < y1


@pytest.mark.skipif(not datasets.path("overture/release").exists(), reason="no Overture mirror")
@pytest.mark.parametrize("code", ["MR-11", "CN-XZ"])
def test_unassigned_ground_read_by_code_and_point(code):
    from shapely.geometry import box

    # A country's own entries, as `admin1_ovt` passes them.
    alpha2 = code.split("-")[0]
    mine = {c: e for c, e in boundaries.OVERTURE_UNASSIGNED_GROUND.items() if c.split("-")[0] == alpha2}
    pieces = boundaries.read_overture_unassigned(alpha2, mine, datasets.path("overture"))
    point, bounds = boundaries.OVERTURE_UNASSIGNED_GROUND[code]
    assert pieces[code].covers(Point(*point)) and box(*bounds).covers(pieces[code])


def test_tiris_zemmours_corner_is_mr11s_ground(store):
    frame = store.subdivision_frame("MRT")
    point = Point(*boundaries.OVERTURE_UNASSIGNED_GROUND["MR-11"][0])
    assert frame.loc["MR-11"].geometry.covers(point)
    assert not any(frame.loc[c].geometry.covers(point) for c in frame.index if c != "MR-11")


def test_a_card_is_framed_on_the_ground_it_holds(store):
    # Ruled 2026-10-22: Karki and the Qazax exclaves are left out of their cards' framing; a card held mostly by
    # another (Famagusta) and a state's own dependencies and subdivisions (Spain's Ceuta, France's Mayotte) are not.
    nx = store.held_elsewhere(_code(store, "AZ-NX"))
    assert nx is not None and nx.covers(Point(*boundaries.OVERTURE_DISPUTED_PARTS["O03"][1][0]))
    qaz = store.held_elsewhere(_code(store, "AZ-QAZ"))
    assert qaz is not None and all(qaz.covers(Point(*p)) for k in ("O01", "O02")
                                   for p in boundaries.OVERTURE_DISPUTED_PARTS[k][1])
    for value in ("CY-04", "ESP", "FRA", "UMI", "ARM", "AZ-GAD"):
        assert store.held_elsewhere(_code(store, value)) is None, value
