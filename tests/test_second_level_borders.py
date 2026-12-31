"""The first-level borders on a second-level card's maps (`src/secondlevel.py`, `engine.Card.paint_claimed_ground`;
ruled 2026-12-09 by Jens Nordmark (@nordmarj)): drawn heavier along the tier's own geometry, the edge of a gap too
where the gap is a first-level card `second_level_gaps.tsv` lists, never a seam sliver's."""

from types import SimpleNamespace

import numpy as np
import pytest
import shapely
import shapely.affinity
from shapely.geometry import LineString, Point, Polygon, box

from src import boundaries, datasets, datastamp, engine, secondlevel
from src.codes import Level, RegionCode
from wif_map import render

DATA = datasets.path() / "boundaries"
GADM_BEL = DATA / "gadm41_BEL.gpkg"

TOL, MIN = 0.1, 1.0
HEADER = "country\tcard\tdataset\tlevel\tunit\tlon\tlat\t#why"
GOOD = "BEL\tBE-BRU\tgadm\t2\tBEL.1.1_1\t4.3665\t50.8357\tthe dataset's unit is the first-level card"
UNITS_HEADER = "code\tcountry\tdataset\tlevel\tunit\tparent\tcategory\tlon\tlat\t#why"
UNITS = (f"{UNITS_HEADER}\n"
         "BE-VAN\tBEL\tgadm\t2\tBEL.2.1_1\tBE-VLG\tprovince\t4.7643\t51.2526\tjoined on geometry\n"
         "BE-WNA\tBEL\tgadm\t2\tBEL.3.5_1\tBE-WAL\tprovince\t4.8094\t50.2165\tjoined on geometry\n")


def _length(lines) -> float:
    return sum(line.length for line in lines)


def _within(lines, where, slack=2 * TOL) -> bool:
    return all(line.within(where.buffer(slack)) for line in lines)


# --- the lines: a pure function of the drawn polygons --------------------------------------------------------------

def test_the_edge_two_groups_share_is_one_line_and_no_other_outline_is_drawn():
    # Two units of one first-level card, stacked, and one unit of another to their east.
    groups = {"X-A": [box(0, 0, 10, 10), box(0, 10, 10, 20)], "X-B": [box(10, 0, 20, 20)]}
    lines = secondlevel.region_border_lines(groups, [], TOL, MIN)
    shared = LineString([(10, 0), (10, 20)])
    # Once, not once from each side: one line of the edge's own length (a tolerance's stub at each end).
    assert len(lines) == 1
    assert 20 <= _length(lines) <= 20 + 4 * TOL
    # Neither the outer outline (the coast, the country's border) nor the edge between two units of one group.
    assert _within(lines, shared)
    assert not any(line.intersects(LineString([(0.5, 10), (9.5, 10)])) for line in lines)


def test_the_line_is_the_same_whichever_order_the_groups_come_in():
    a, b, c = [box(0, 0, 10, 10)], [box(10, 0, 20, 10)], [box(0, 10, 20, 20)]
    one = secondlevel.region_border_lines({"X-A": a, "X-B": b, "X-C": c}, [], TOL, MIN)
    other = secondlevel.region_border_lines({"X-C": c, "X-B": b, "X-A": a}, [], TOL, MIN)
    assert [line.wkb for line in one] == [line.wkb for line in other]
    # Three borders meeting at one point, each drawn once: 10 + 10 + 10 and the stubs.
    assert 30 <= _length(one) <= 30 + 8 * TOL


def test_neighbours_whose_drawn_edges_differ_within_the_tolerance_still_share_a_border():
    near = {"X-A": [box(0, 0, 10, 20)], "X-B": [box(10 + TOL / 2, 0, 20, 20)]}
    assert 20 <= _length(secondlevel.region_border_lines(near, [], TOL, MIN)) <= 20 + 4 * TOL
    apart = {"X-A": [box(0, 0, 10, 20)], "X-B": [box(10 + 5 * TOL, 0, 20, 20)]}
    assert secondlevel.region_border_lines(apart, [], TOL, MIN) == []


def test_one_group_alone_gives_no_line():
    alone = {"X-A": [box(0, 0, 10, 10), box(0, 10, 10, 20), box(10, 0, 20, 20)]}
    assert secondlevel.region_border_lines(alone, [], TOL, MIN) == []
    assert secondlevel.region_border_lines({}, [], TOL, MIN) == []
    assert secondlevel.region_border_lines({"X-A": []}, [box(0, 0, 1, 1)], TOL, MIN) == []


def test_a_crumb_shorter_than_the_minimum_is_no_border():
    # Two groups meeting along half a unit of edge.
    groups = {"X-A": [box(0, 0, 10, 10)], "X-B": [box(10, 9.5, 20, 20)]}
    assert secondlevel.region_border_lines(groups, [], TOL, MIN) == []
    assert secondlevel.region_border_lines(groups, [], TOL, 0.25) != []


def _holed():
    """One group round a hole, the hole's ground a gap part, and a seam sliver along the group's east side."""
    hole = box(10, 10, 20, 20)
    group = Polygon(box(0, 0, 30, 30).exterior, [hole.exterior])
    sliver = box(30, 0, 30.3, 30)
    return group, [sliver, hole]


def test_a_listed_gaps_ring_is_drawn_and_an_unlisted_slivers_edge_is_not():
    group, parts = _holed()
    listed = secondlevel.gap_parts_listed(parts, [(15.0, 15.0)])
    assert listed == [1]                                         # the part holding the point, never the sliver
    lines = secondlevel.region_border_lines({"X-A": [group]}, [parts[i] for i in listed], TOL, MIN)
    assert _length(lines) == pytest.approx(40.0)
    assert _within(lines, parts[1].exterior)
    assert not any(line.intersects(LineString([(30, 1), (30, 29)])) for line in lines)
    # With no row for it, the same ground is a gap like any other: no line at all.
    assert secondlevel.region_border_lines({"X-A": [group]}, [], TOL, MIN) == []


def test_only_the_groups_edge_along_a_listed_gap_is_drawn_never_the_gaps_own_outline():
    # A gap at the country's edge: its side along the group is a border, its other three sides are the outline.
    group, gap = box(0, 0, 10, 10), box(10, 0, 15, 10)
    lines = secondlevel.region_border_lines({"X-A": [group]}, [gap], TOL, MIN)
    assert _within(lines, LineString([(10, 0), (10, 10)]))
    assert 10 <= _length(lines) <= 10 + 4 * TOL


def test_two_listed_gaps_that_touch_are_divided_by_one_line_and_gaps_apart_by_none():
    # Two communities with no province card side by side, a third across the country.
    units = {"X-AS": box(0, 0, 10, 10), "X-CB": box(10, 0, 20, 10), "X-MC": box(50, 0, 60, 10)}
    lines = secondlevel.gap_divide_lines(units, TOL, MIN)
    assert _within(lines, LineString([(10, 0), (10, 10)]))
    assert 10 <= _length(lines) <= 10 + 4 * TOL
    assert lines == secondlevel.gap_divide_lines(dict(reversed(list(units.items()))), TOL, MIN)
    assert secondlevel.gap_divide_lines({"X-AS": units["X-AS"], "X-MC": units["X-MC"]}, TOL, MIN) == []
    assert secondlevel.gap_divide_lines({"X-AS": units["X-AS"]}, TOL, MIN) == []
    assert secondlevel.gap_divide_lines({}, TOL, MIN) == []


def test_a_divide_is_thinned_without_leaving_its_course():
    wavy = [(10 + 0.01 * (i % 2), i * 0.1) for i in range(101)]
    left = Polygon([(0, 0), *wavy, (0, 10)])
    right = Polygon([(20, 0), (20, 10), *reversed(wavy)])
    plain = secondlevel.gap_divide_lines({"X-A": left, "X-B": right}, TOL, MIN)
    thin = secondlevel.gap_divide_lines({"X-A": left, "X-B": right}, TOL, MIN, simplify=0.05)
    assert sum(len(line.coords) for line in thin) < sum(len(line.coords) for line in plain)
    assert all(line.distance(Point(10, 5)) < 0.1 for line in thin)
    assert _length(thin) == pytest.approx(10.0, abs=0.5)


def test_only_a_country_listing_two_gaps_holds_the_divide_in_its_key(monkeypatch):
    brussels = secondlevel.Gap("BEL", "BE-BRU", "gadm", 2, "BEL.1.1_1", (4.3665, 50.8357))
    asturias = secondlevel.Gap("ESP", "ES-AS", "gadm", 2, "ESP.17.1_1", (-6.565, 43.2656))
    cantabria = secondlevel.Gap("ESP", "ES-CB", "gadm", 2, "ESP.3.1_1", (-4.1245, 43.1672))
    monkeypatch.setattr(secondlevel, "gaps", lambda: {"BE-BRU": brussels, "ES-AS": asturias, "ES-CB": cantabria})
    assert "between" not in secondlevel.gap_stamp("BEL") and "between" not in secondlevel.gap_stamp("FRA")
    assert secondlevel.gap_stamp("ESP")["between"] == [secondlevel.GAP_DIVIDE_VERSION,
                                                       secondlevel.GAP_DIVIDE_SIMPLIFY_PX]
    monkeypatch.setattr(secondlevel, "GAP_DIVIDE_VERSION", secondlevel.GAP_DIVIDE_VERSION + 1)
    assert secondlevel.gap_stamp("ESP")["between"][0] == 2 and "between" not in secondlevel.gap_stamp("BEL")
    monkeypatch.setattr(secondlevel, "gaps", lambda: {"BE-BRU": brussels, "ES-AS": asturias})
    assert "between" not in secondlevel.gap_stamp("ESP")


def test_the_tables_as_they_stand_give_seven_nations_a_divide():
    listing = {iso3: len(secondlevel.gaps_of(iso3)) for iso3 in {g.country for g in secondlevel.gaps().values()}}
    assert {iso3 for iso3, n in listing.items() if n >= 2} == {"BIH", "CHN", "CIV", "ESP", "PER", "PHL"}
    assert "between" in secondlevel.gap_stamp("ESP") and "between" not in secondlevel.gap_stamp("BEL")


def test_a_card_whose_country_lists_fewer_than_two_gaps_reads_no_unit(monkeypatch):
    card = engine.Card.__new__(engine.Card)
    card.iso3 = "BEL"                                            # no engine on the card: reading a unit would fail
    assert card.gap_divides(SimpleNamespace(mpp=1.0, crs="+proj=laea")) == []


def test_the_divide_is_drawn_from_the_gaps_units_as_the_canvas_projects_them(monkeypatch):
    asturias = secondlevel.Gap("ESP", "ES-AS", "gadm", 2, "ESP.17.1_1", (0.5, 0.5))
    cantabria = secondlevel.Gap("ESP", "ES-CB", "gadm", 2, "ESP.3.1_1", (1.5, 0.5))
    monkeypatch.setattr(secondlevel, "gaps", lambda: {"ES-AS": asturias, "ES-CB": cantabria})
    monkeypatch.setattr(engine.P, "project_geoms", lambda geoms, crs: [shapely.affinity.scale(g, 100, 100, origin=(0, 0))
                                                                         for g in geoms])
    monkeypatch.setattr(engine.P, "heal", lambda g: (g, False))
    card = engine.Card.__new__(engine.Card)
    card.iso3 = "ESP"
    card.eng = SimpleNamespace(gap_units=lambda iso3: {"ES-CB": box(1, 0, 2, 1), "ES-AS": box(0, 0, 1, 1)})
    lines = card.gap_divides(SimpleNamespace(mpp=1.0, crs="any"))
    # Within the border's tolerance of the shared edge (0.75 px), as every first-level border is.
    assert _within(lines, LineString([(100, 0), (100, 100)]), slack=secondlevel.REGION_BORDER_TOLERANCE_PX + 0.01)
    assert _length(lines) == pytest.approx(100.0, abs=4)


def test_a_point_no_part_holds_finds_none_and_a_part_past_the_antimeridian_is_found():
    _, parts = _holed()
    assert secondlevel.gap_parts_listed(parts, [(50.0, 50.0), (15.0, 15.0)]) == [None, 1]
    assert secondlevel.gap_parts_listed([], [(15.0, 15.0)]) == [None]
    # A part cut at 180 degrees and joined again lies past it: a western point is tried 360 degrees east.
    assert secondlevel.gap_parts_listed([box(179, 0, 181, 1)], [(-179.5, 0.5), (179.5, 0.5)]) == [0, 0]


# --- the gaps' table, read strictly ---------------------------------------------------------------------------------

def test_a_well_formed_gap_row_parses():
    (gap,) = secondlevel.parse_gaps(f"{HEADER}\n{GOOD}\n").values()
    assert gap == secondlevel.Gap("BEL", "BE-BRU", "gadm", 2, "BEL.1.1_1", (4.3665, 50.8357))
    assert secondlevel.parse_gaps(f"{HEADER}\n") == {}             # a table with no gap is a table


@pytest.mark.parametrize("row, message", [
    ("BE\tBE-BRU\tgadm\t2\tBEL.1.1_1\t4.3\t50.8\tx", "not an alpha-3 code"),
    ("BEL\tBrussels\tgadm\t2\tBEL.1.1_1\t4.3\t50.8\tx", "not a first-level card code"),
    ("BEL\tBE-BRU\tosm\t2\tBEL.1.1_1\t4.3\t50.8\tx", "dataset 'osm'"),
    ("BEL\tBE-BRU\tgadm\t4\tBEL.1.1_1\t4.3\t50.8\tx", "no level 4"),
    ("BEL\tBE-BRU\tgadm\ttwo\tBEL.1.1_1\t4.3\t50.8\tx", "not a number"),
    ("BEL\tBE-BRU\tgadm\t2\t\t4.3\t50.8\tx", "no dataset unit"),
    ("BEL\tBE-BRU\tgadm\t2\tBEL.1.1_1\t4.3\t150.8\tx", "not a longitude and latitude"),
    ("BEL\tBE-BRU\tgadm\t2\tBEL.1.1_1\teast\t50.8\tx", "not a pair of numbers"),
    ("BEL\tBE-BRU\tgadm\t2\tBEL.1.1_1\t4.3\t50.8\t", "no #why"),
    ("BEL\tBE-BRU\tgadm\t2\tBEL.1.1_1\t4.3\t50.8", "cells"),
])
def test_a_malformed_gap_row_is_refused(row, message):
    with pytest.raises(secondlevel.SecondLevelTableError, match=message):
        secondlevel.parse_gaps(f"{HEADER}\n{row}\n")


def test_every_problem_of_the_gaps_table_is_reported_at_once():
    rows = [GOOD, GOOD,                                               # the same card and unit twice
            GOOD.replace("BE-BRU", "BE-XXX").replace("BEL.1.1_1", "BEL.9.9_1").replace("\t2\t", "\t3\t")]
    with pytest.raises(secondlevel.SecondLevelTableError) as caught:
        secondlevel.parse_gaps("\n".join([HEADER, *rows]) + "\n")
    text = str(caught.value)
    assert "BE-BRU is listed twice" in text and "unit BEL.1.1_1 is listed twice" in text and "level 3" in text


def test_a_gap_may_be_several_units_each_listed_once_and_none_of_them_a_unit_of_the_tier():
    row = GOOD.replace("BEL.1.1_1", "BEL.1.1_1 BEL.1.2_1")
    (gap,) = secondlevel.parse_gaps(f"{HEADER}\n{row}\n", tier=secondlevel.parse(UNITS)).values()
    assert (gap.unit, gap.units) == ("BEL.1.1_1 BEL.1.2_1", ("BEL.1.1_1", "BEL.1.2_1"))
    for units, message in (("BEL.1.1_1 BEL.1.1_1", "unit BEL.1.1_1 is listed twice"),
                           ("BEL.1.1_1 BEL.2.1_1", "unit BEL.2.1_1 is a unit of the second level"),
                           ("BEL.1.1_1  BEL.1.2_1", "not separated by single spaces")):
        with pytest.raises(secondlevel.SecondLevelTableError, match=message):
            secondlevel.parse_gaps(f"{HEADER}\n{GOOD.replace('BEL.1.1_1', units)}\n", tier=secondlevel.parse(UNITS))


def test_a_gap_of_several_units_is_drawn_as_one_ground(monkeypatch):
    import geopandas as gpd

    frame = gpd.GeoDataFrame(index=["X.1", "X.2", "X.3"], geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1), box(2, 0, 3, 1)],
                             crs="EPSG:4326")
    both = secondlevel.Gap("BIH", "BA-SRP", "gadm", 2, "X.1 X.2", (0.5, 0.5))
    one = secondlevel.Gap("BIH", "BA-BRC", "gadm", 2, "X.3", (2.5, 0.5))
    monkeypatch.setattr(secondlevel, "gaps", lambda: {"BA-SRP": both, "BA-BRC": one})
    eng = engine.Engine.__new__(engine.Engine)
    eng.today = lambda: SimpleNamespace(adm2=lambda iso3: frame)
    ground = eng.gap_units("BIH")
    assert ground["BA-SRP"].equals(box(0, 0, 2, 1)) and ground["BA-BRC"].equals(box(2, 0, 3, 1))


def test_bosnias_two_gaps_are_overtures_regions_of_the_entity_and_the_district():
    gaps = {card: gap for card, gap in secondlevel.load_gaps(tier=secondlevel.load()).items() if gap.country == "BIH"}
    assert {card: (gap.dataset, gap.level, gap.units) for card, gap in gaps.items()} == {
        "BA-BRC": ("ovt", 2, ("ae9b0ec0-0104-4dc8-be74-5bb9f52f1b20",)),
        "BA-SRP": ("ovt", 2, ("0002c3d2-4035-47fa-b167-73bdc6fba0c5",))}


def test_wrong_columns_and_a_missing_gaps_table_are_refused(tmp_path):
    with pytest.raises(secondlevel.SecondLevelTableError, match="columns"):
        secondlevel.parse_gaps(HEADER.replace("\tlat", "") + "\n")
    with pytest.raises(secondlevel.SecondLevelTableError, match="missing"):
        secondlevel.load_gaps(tmp_path / secondlevel.GAPS_TABLE)


@pytest.mark.parametrize("row, message", [
    (GOOD.replace("BE-BRU", "BE-VAN"), "BE-VAN is a unit of the second level"),
    (GOOD.replace("BE-BRU", "BE-VLG"), "BE-VLG holds units of the second level"),
    (GOOD.replace("BEL.1.1_1", "BEL.2.1_1"), "unit BEL.2.1_1 is a unit of the second level"),
    (GOOD.replace("\t2\t", "\t3\t"), "drawn from gadm level 2, not gadm level 3"),
    ("NLD\tNL-LI\tgadm\t2\tNLD.8_1\t5.9\t51.2\tx", "NLD has no second level"),
])
def test_a_gap_that_does_not_fit_the_units_table_is_refused(row, message):
    tier = secondlevel.parse(UNITS)
    assert set(secondlevel.parse_gaps(f"{HEADER}\n{GOOD}\n", tier=tier)) == {"BE-BRU"}
    with pytest.raises(secondlevel.SecondLevelTableError, match=message):
        secondlevel.parse_gaps(f"{HEADER}\n{row}\n", tier=tier)


# --- Belgium's gap, pinned --------------------------------------------------------------------------------------------

def _belgian_gaps() -> dict:
    """The committed table's Belgian rows, checked against the committed units: another nation's rows change nothing
    here."""
    return {card: gap for card, gap in secondlevel.load_gaps(tier=secondlevel.load()).items() if gap.country == "BEL"}


def test_the_table_lists_brussels_as_belgiums_one_gap():
    gaps = _belgian_gaps()
    assert {card: (g.dataset, g.level, g.unit) for card, g in gaps.items()} == {"BE-BRU": ("gadm", 2, "BEL.1.1_1")}
    assert [g.card for g in secondlevel.gaps_of("BEL")] == ["BE-BRU"]
    # The card is a first-level card of its own, no unit of the tier and no unit's parent.
    assert not secondlevel.is_unit("BE-BRU") and "BE-BRU" not in secondlevel.parents()
    # A country whose tier leaves no first-level card out has no row: every French region holds departments.
    assert secondlevel.gaps_of("FRA") == []


@pytest.mark.skipif(not GADM_BEL.exists(), reason="GADM's Belgium not downloaded")
def test_brussels_point_lies_in_its_unit_and_names_one_part_of_the_provinces_gap():
    (gap,) = _belgian_gaps().values()
    store = boundaries.BoundaryStore(DATA, allow_download=False)
    unit = store.adm2("BEL").loc[gap.unit].geometry
    assert unit.covers(Point(*gap.point))
    # Deep inside, not at an edge a simplified outline could lose: kilometres from the unit's outline.
    assert unit.boundary.distance(Point(*gap.point)) > 0.03
    province = RegionCode(value="BE-VAN", level=Level.ADM1, country="BEL")
    parts = [p for p in shapely.get_parts(store.subdivision_gap(province)) if p.geom_type == "Polygon"]
    (found,) = secondlevel.gap_parts_listed(parts, [gap.point])
    assert found is not None
    # That part is the Brussels-Capital Region, the gap's one large part: every other part is a seam sliver between
    # the country's outline and the provinces', which holds no listed point and so gets no line.
    areas = shapely.area(shapely.transform(np.asarray(parts, dtype=object), lambda xy: xy * [71.0, 111.2]))
    assert 140 < areas[found] < 180                                   # km2, on a flat approximation at 50 degrees N
    assert int(np.argmax(areas)) == found
    assert parts[found].covers(Point(4.3517, 50.8503))               # the Grand-Place


# --- the key: every second-level card's, no first-level card's -----------------------------------------------------

class _KeyStore:
    """What `datastamp.country_component` asks of a store for a GADM country with no repairs."""

    no_subdivisions: set = set()
    gadm_adm1_stale: set = set()

    def __init__(self, data_dir):
        self.data_dir = data_dir

    def alpha3_to_alpha2(self):
        return {"BEL": "BE", "FRA": "FR"}

    def subdivision_source(self, iso3):
        return "gadm"


def test_the_key_part_holds_the_countrys_gap_rows_and_only_the_second_levels(monkeypatch, tmp_path):
    store = _KeyStore(tmp_path)
    brussels = secondlevel.Gap("BEL", "BE-BRU", "gadm", 2, "BEL.1.1_1", (4.3665, 50.8357))
    monkeypatch.setattr(secondlevel, "gaps", lambda: {"BE-BRU": brussels})
    assert secondlevel.gap_stamp("BEL")["rows"] == [["BE-BRU", "gadm", 2, "BEL.1.1_1", [4.3665, 50.8357]]]
    assert secondlevel.gap_stamp("FRA")["rows"] == []

    def parts():
        return {(iso3, source): datastamp.country_component(store, None, iso3, source)
                for iso3 in ("BEL", "FRA") for source in ("level2", "gadm")}

    before = parts()
    moved = secondlevel.Gap("BEL", "BE-BRU", "gadm", 2, "BEL.1.1_1", (4.35, 50.85))
    monkeypatch.setattr(secondlevel, "gaps", lambda: {"BE-BRU": moved})
    after = parts()
    # The row's country's second level moves; its first level, and another country's either level, do not.
    assert after[("BEL", "level2")] != before[("BEL", "level2")]
    assert {k: v for k, v in after.items() if k != ("BEL", "level2")} == \
        {k: v for k, v in before.items() if k != ("BEL", "level2")}
    # A row gone moves it again, and so does the weight the lines are drawn at.
    monkeypatch.setattr(secondlevel, "gaps", lambda: {})
    assert parts()[("BEL", "level2")] not in (before[("BEL", "level2")], after[("BEL", "level2")])
    monkeypatch.setattr(secondlevel, "gaps", lambda: {"BE-BRU": brussels})
    monkeypatch.setattr(secondlevel, "REGION_BORDER_LINEWIDTH", 1.6)
    heavier = parts()
    assert heavier[("BEL", "level2")] != before[("BEL", "level2")]
    assert heavier[("FRA", "level2")] != before[("FRA", "level2")]
    assert heavier[("BEL", "gadm")] == before[("BEL", "gadm")] and heavier[("FRA", "gadm")] == before[("FRA", "gadm")]


def test_the_rule_is_version_four_of_the_second_levels_key():
    assert secondlevel.ALGORITHM_VERSION == 4
    assert secondlevel.REGION_BORDER_LINEWIDTH == 2.4 == pytest.approx(3 * render.DEFAULT_SPEC.sibling_linewidth)


# --- the hook: the renderer's call over the sibling layer as drawn -------------------------------------------------

def _card(code, own_of, own_row, as_sibling):
    """A card with just what `engine.Card.region_borders` reads; its own unit, where the sibling layer leaves it out,
    is ``own``, and its canvas has no lake and no gap."""
    card = engine.Card.__new__(engine.Card)
    card.code, card.iso3, card.spec = code, "BEL", render.DEFAULT_SPEC
    card.pc = SimpleNamespace(own_of=own_of)
    card.sc = SimpleNamespace(gap_full=[])
    card.card = {"own_row": own_row}
    card._as_sibling = as_sibling
    card._listed_gap_rows = frozenset()
    card.water = lambda view: {"band": None}
    return card


VIEW = SimpleNamespace(mpp=1.0)
# Antwerp and Flemish Brabant (Flemish Region) above Walloon Brabant and Namur (Walloon Region), as four squares.
OWN_OF = {"BE-VAN": ("siblings", 0), "BE-VBR": ("siblings", 1), "BE-WBR": ("siblings", 2), "BE-WNA": ("siblings", 3)}
SQUARES = [box(0, 10, 10, 20), box(10, 10, 20, 20), box(0, 0, 10, 10), box(10, 0, 20, 10)]


def test_the_whole_card_draws_the_borders_its_frames_base_draws():
    polys = np.asarray(SQUARES, dtype=object)
    base = _card("BE-VBR", OWN_OF, ("siblings", 1), as_sibling=True)
    on_base = base.region_borders(VIEW, polys, np.arange(4))
    # The whole card: its own unit is not in the sibling layer, and joins its group as the card draws it.
    whole = _card("BE-VBR", OWN_OF, ("siblings", 1), as_sibling=False)
    whole.target_drawn = lambda view: polys[[1]]
    on_whole = whole.region_borders(VIEW, polys[[0, 2, 3]], np.asarray([0, 2, 3]))
    assert shapely.equals(shapely.union_all(on_whole), shapely.union_all(on_base))
    # The Flemish-Walloon border, the whole width; neither the provinces' own borders nor the outline.
    assert 20 <= _length(on_base) <= 20 + 4 * secondlevel.REGION_BORDER_TOLERANCE_PX
    assert all(line.within(LineString([(0, 10), (20, 10)]).buffer(1.0)) for line in on_base)
    # Without its own unit the card would lose the border along it: that is what joining the group is for.
    whole.target_drawn = lambda view: polys[[]]
    assert _length(whole.region_borders(VIEW, polys[[0, 2, 3]], np.asarray([0, 2, 3]))) < 15


def test_a_listed_gap_is_found_on_the_gap_at_full_detail_and_a_lost_point_stops_the_map(monkeypatch):
    brussels = secondlevel.Gap("BEL", "BE-BRU", "gadm", 2, "BEL.1.1_1", (4.3665, 50.8357))
    monkeypatch.setattr(secondlevel, "gaps", lambda: {"BE-BRU": brussels})
    card = _card("BE-VBR", OWN_OF, ("siblings", 1), as_sibling=True)
    card._listed_gap_rows = None
    card.sc = SimpleNamespace(gap_full=[box(2.5, 51.0, 2.6, 51.1), box(4.2, 50.7, 4.5, 50.95)])
    assert card.listed_gap_rows() == frozenset({1})
    # Only the listed row's polygons on the canvas join the lines: the sliver's row never does.
    card.gap_polys = lambda view: (np.asarray([box(20, 0, 20.4, 20), box(8, 8, 12, 12)], dtype=object),
                                   np.asarray([0, 1]))
    ring = Polygon(box(0, 0, 20, 20).exterior, [box(8, 8, 12, 12).exterior])
    lines = card.region_borders(VIEW, np.asarray([ring], dtype=object), np.asarray([1]))
    assert _length(lines) == pytest.approx(16.0)
    assert all(line.within(box(8, 8, 12, 12).exterior.buffer(0.5)) for line in lines)
    # The tier's ground no longer leaves the card out where its point lies: refused, never silently undrawn.
    lost = _card("BE-VBR", OWN_OF, ("siblings", 1), as_sibling=True)
    lost._listed_gap_rows = None
    lost.sc = SimpleNamespace(gap_full=[box(2.5, 51.0, 2.6, 51.1)])
    with pytest.raises(LookupError, match="no part of its gap holds the point of BE-BRU"):
        lost.listed_gap_rows()
    # A country with no listed gap reads no ground at all.
    monkeypatch.setattr(secondlevel, "gaps", lambda: {})
    none = _card("BE-VBR", OWN_OF, ("siblings", 1), as_sibling=True)
    none._listed_gap_rows = None
    none.sc = None
    assert none.listed_gap_rows() == frozenset()


def test_a_listed_gap_is_kept_where_the_renderer_drops_it_on_a_second_level_card_only(monkeypatch):
    # The renderer keeps row 0 (a thin sliver) and drops rows 1 and 2: wide pieces touching the sea.
    monkeypatch.setattr(engine._engine.Card, "gap_keep", lambda self, view, rows: {0})
    rows = np.asarray([0, 1, 1, 2])
    card = engine.Card.__new__(engine.Card)
    card.card = {}                                                # no row of gap_ground_cards.tsv
    card._listed_gap_rows = frozenset({1})
    # A second-level card: the listed gap's row comes back, the unlisted wide piece stays dropped.
    card.code = "BE-VAN"
    assert card.gap_keep(VIEW, rows) == {0, 1}
    # A listed row that is not on the canvas is not invented.
    assert card.gap_keep(VIEW, np.asarray([0, 2])) == {0}
    # A first-level card, a country card and another country's card: the renderer's answer, and no table read.
    card._listed_gap_rows = None
    card.listed_gap_rows = lambda: (_ for _ in ()).throw(AssertionError("no first-level card reads the gaps"))
    for code in ("BE-VLG", "BEL", "NL-LI"):
        card.code = code
        assert card.gap_keep(VIEW, rows) == {0}


def test_the_hook_keeps_the_renderers_paint_and_adds_lines_on_a_second_level_card_only(monkeypatch):
    painted, drawn = [], []
    monkeypatch.setattr(engine._engine.Card, "paint_claimed_ground",
                        lambda self, ax, view, punched, rows, z: painted.append((self.code, z)))
    monkeypatch.setattr(engine, "draw_lines", lambda *args: drawn.append(args))
    border = LineString([(0, 10), (20, 10)])
    monkeypatch.setattr(engine.Card, "region_borders", lambda self, view, punched, rows: [border])
    card = engine.Card.__new__(engine.Card)
    card.spec = render.DEFAULT_SPEC
    card.iso3 = "BEL"                                             # Belgium lists no gap that is no card
    # A first-level card, a country card and another country's card: the renderer's own paint, nothing more.
    for code in ("BE-VLG", "BE-BRU", "BEL", "NL-LI"):
        card.code = code
        card.paint_claimed_ground("ax", VIEW, [], [], 3.6)
    assert [code for code, _ in painted] == ["BE-VLG", "BE-BRU", "BEL", "NL-LI"] and drawn == []
    # A second-level card: the paint first, then the borders at 2.4 points in the sibling edge's colour and alpha,
    # just above the paint and under the next layer.
    card.code = "BE-VAN"
    card.paint_claimed_ground("ax", VIEW, [], [], 3.6)
    assert painted[-1] == ("BE-VAN", 3.6)
    ((ax, lines, colour, width, alpha, z),) = drawn
    assert (ax, lines, colour, width) == ("ax", [border], render.DEFAULT_SPEC.sibling_edge, 2.4)
    assert alpha == render._context_alpha(render.SIBLINGS, render.DEFAULT_SPEC)
    assert 3.6 < z < 4.0
    # No border on the canvas, no empty collection drawn.
    monkeypatch.setattr(engine.Card, "region_borders", lambda self, view, punched, rows: [])
    card.paint_claimed_ground("ax", VIEW, [], [], 3.6)
    assert len(drawn) == 1
