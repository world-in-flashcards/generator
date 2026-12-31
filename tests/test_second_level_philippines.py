"""Ground that is no card on a second level's maps, and the routes and repairs the Philippines' provinces need
(`src/secondlevel.py`, `src/engine.py`, `src/boundaries.py`): a gap row whose card is `NO_CARD` (an independent city,
the Special Geographic Area), read strictly, kept on the map with the ordinary edge; a county read less the ground the
law gives no part of it (`OVERTURE_COUNTY_CUTS`); a pair of routes that share a dataset, accepted for one country
(`SHARED_PAIRS`). Small inputs; the table rows themselves are pinned at the end."""

import shutil
from types import SimpleNamespace

import geopandas as gpd
import numpy as np
import pytest
import shapely
from shapely.geometry import LineString, box

from src import boundaries, engine, judgements, secondlevel
from src.codes import Level, RegionCode
from wif_map import render

HEADER = "country\tcard\tdataset\tlevel\tunit\tlon\tlat\t#why"
UNITS_HEADER = "code\tcountry\tdataset\tlevel\tunit\tparent\tcategory\tlon\tlat\t#why"
A, B, C = (f"{letter * 8}-0000-4000-8000-{letter * 12}" for letter in "abc")
CITY = f"PHL\t-\tovt\tlocality\t{A}\t120.33\t16.04\tan independent city"
SANTIAGO = "PHL\t-\tcod\t3\tPH0203135\t121.56\t16.69\tan independent city Overture does not draw"
MANILA = f"PHL\tPH-00\tovt\t2\t{B}\t121.03\t14.66\ta first-level card"
TIER = f"{UNITS_HEADER}\nPH-PAN\tPHL\tovt\t2\t{C}\tPH-01\tprovince\t120.4\t15.9\tcoded\n"


# --- the gap row that is no card, read strictly ---------------------------------------------------------------------

def test_ground_that_is_no_card_is_keyed_on_its_dataset_and_unit():
    gaps = secondlevel.parse_gaps(f"{HEADER}\n{MANILA}\n{CITY}\n{SANTIAGO}\n", tier=secondlevel.parse(TIER))
    assert list(gaps) == ["PH-00", f"ovt:{A}", "cod:PH0203135"]
    city, santiago = gaps[f"ovt:{A}"], gaps["cod:PH0203135"]
    assert (city.card, city.level, city.is_card, city.units) == ("-", "locality", False, (A,))
    assert (santiago.level, santiago.is_card) == (3, False) and gaps["PH-00"].is_card
    # Its dataset and level are not the tier's, nor the country's card gap's, and need not be.
    assert gaps["PH-00"].key == "PH-00"


@pytest.mark.parametrize("row, message", [
    (CITY.replace("\tlocality\t", "\t3\t"), "no card is read from one of ovt locality, ovt localadmin, ovt 2, cod 2, cod 3, not ovt 3"),
    (CITY.replace("\tovt\t", "\tgadm\t"), "not gadm locality"),
    (SANTIAGO.replace("\t3\t", "\t1\t"), "not cod 1"),
    (CITY.replace(A, ""), "no dataset unit"),
    (CITY.replace("16.04", "106.04"), "not a longitude and latitude"),
])
def test_a_malformed_row_of_ground_that_is_no_card_is_refused(row, message):
    with pytest.raises(secondlevel.SecondLevelTableError, match=message):
        secondlevel.parse_gaps(f"{HEADER}\n{row}\n")


def test_the_same_ground_twice_is_refused_and_a_card_row_is_still_held_to_the_tier():
    with pytest.raises(secondlevel.SecondLevelTableError, match=f"ovt:{A} is listed twice"):
        secondlevel.parse_gaps(f"{HEADER}\n{CITY}\n{CITY}\n")
    with pytest.raises(secondlevel.SecondLevelTableError, match="drawn from ovt level 2, not gadm level 2"):
        secondlevel.parse_gaps(f"{HEADER}\n{MANILA.replace('ovt', 'gadm')}\n{CITY}\n", tier=secondlevel.parse(TIER))
    with pytest.raises(secondlevel.SecondLevelTableError, match="PHL has no second level"):
        secondlevel.parse_gaps(f"{HEADER}\n{CITY}\n", tier={})


def test_the_key_holds_the_ordinary_lines_only_where_a_country_lists_ground_that_is_no_card(monkeypatch):
    gaps = secondlevel.parse_gaps(f"{HEADER}\n{MANILA}\n{CITY}\n")
    brussels = secondlevel.Gap("BEL", "BE-BRU", "gadm", 2, "BEL.1.1_1", (4.3665, 50.8357))
    monkeypatch.setattr(secondlevel, "gaps", lambda: {**gaps, "BE-BRU": brussels})
    phl, bel = secondlevel.gap_stamp("PHL"), secondlevel.gap_stamp("BEL")
    assert phl["no_card"] == [secondlevel.NO_CARD_LINES_VERSION] and ["-", "ovt", "locality", A, [120.33, 16.04]] \
        in phl["rows"]
    assert "no_card" not in bel and set(bel) == {"rows", "linewidth", "tolerance_px", "min_px"}
    monkeypatch.setattr(secondlevel, "NO_CARD_LINES_VERSION", 2)
    assert secondlevel.gap_stamp("PHL")["no_card"] == [2] and secondlevel.gap_stamp("BEL") == bel


# --- the ground of a gap, and its lines -----------------------------------------------------------------------------

def test_a_gaps_ground_is_read_from_the_tier_from_overtures_divisions_or_from_cod_ab(monkeypatch):
    counties = gpd.GeoDataFrame(index=[C], geometry=[box(0, 0, 1, 1)], crs="EPSG:4326")
    asked = []
    store = SimpleNamespace(admin2_ovt=lambda iso3: counties, data_dir=boundaries.Path("x/boundaries"),
                            ovt_division_land=lambda ids: asked.append(ids) or {i: box(5, 5, 6, 6) for i in ids})
    monkeypatch.setattr("src.codab.read_unit", lambda iso3, level, key, dest: box(level, 0, level + 1, 1))
    tier = secondlevel.Gap("PHL", "PH-PAN", "ovt", 2, C, (0.5, 0.5))
    assert secondlevel.gap_ground(store, "PHL", tier).equals(box(0, 0, 1, 1)) and asked == []
    region = secondlevel.Gap("PHL", "PH-00", "ovt", 2, B, (5.5, 5.5))         # a region no county draws
    assert secondlevel.gap_ground(store, "PHL", region).equals(box(5, 5, 6, 6)) and asked == [[B]]
    city = secondlevel.Gap("PHL", "-", "ovt", "locality", A, (5.5, 5.5))
    assert secondlevel.gap_ground(store, "PHL", city).equals(box(5, 5, 6, 6))
    santiago = secondlevel.Gap("PHL", "-", "cod", 3, "PH0203135", (3.5, 0.5))
    assert secondlevel.gap_ground(store, "PHL", santiago).equals(box(3, 0, 4, 1))
    store.ovt_division_land = lambda ids: {}
    with pytest.raises(LookupError, match=f"ovt:{A}: .* names {A}, which ovt level locality does not hold"):
        secondlevel.gap_ground(store, "PHL", city)


def test_a_cards_edge_along_ground_that_is_no_card_is_a_border_and_two_such_grounds_give_an_ordinary_one():
    card, city, other = box(0, 0, 10, 10), box(10, 0, 20, 10), box(20, 0, 30, 10)
    heavy = secondlevel.gap_divide_lines({"PH-00": card}, 0.75, 3.0, other=[city])
    assert len(heavy) == 1 and heavy[0].within(LineString([(10, 0), (10, 10)]).buffer(0.8))
    assert secondlevel.gap_divide_lines({"PH-00": card}, 0.75, 3.0) == []        # a card alone: no line
    ordinary = secondlevel.gap_divide_lines({"a": city, "b": other}, 0.75, 3.0)
    assert len(ordinary) == 1 and ordinary[0].within(LineString([(20, 0), (20, 10)]).buffer(0.8))


def test_every_part_of_the_gap_inside_ground_that_is_no_card_is_found():
    parts = [box(0, 0, 1, 1), box(2, 0, 3, 1), box(9, 0, 10, 1), box(179.5, 0, 180.5, 1)]
    assert secondlevel.gap_parts_within(parts, box(0, 0, 3.5, 1)) == {0, 1}
    assert secondlevel.gap_parts_within(parts, box(-180, 0, -179, 1) | box(179, 0, 180, 1)) == {3}


# --- the hooks on the map -------------------------------------------------------------------------------------------

def _card(monkeypatch, gap_full, ground):
    listed = secondlevel.parse_gaps(f"{HEADER}\n{MANILA.replace('121.03', '0.5').replace('14.66', '0.5')}\n"
                                    f"{CITY.replace('120.33', '2.5').replace('16.04', '0.5')}\n")
    monkeypatch.setattr(secondlevel, "gaps", lambda: listed)
    card = engine.Card.__new__(engine.Card)
    card.code, card.iso3, card.spec = "PH-PAN", "PHL", render.DEFAULT_SPEC
    card.card = {}                                                # no row of gap_ground_cards.tsv
    card.sc = SimpleNamespace(gap_full=gap_full)
    card.eng = SimpleNamespace(gap_units=lambda iso3: ground)
    return card


def test_a_part_of_ground_that_is_no_card_is_kept_but_gets_no_heavy_edge(monkeypatch):
    # Parts: Metro Manila, the city where its point lies, another piece of the city, a sliver of nobody's.
    gap_full = [box(0, 0, 1, 1), box(2, 0, 3, 1), box(4, 0, 5, 1), box(7, 0, 8, 1)]
    card = _card(monkeypatch, gap_full, {"PH-00": box(0, 0, 1, 1), f"ovt:{A}": box(2, 0, 5, 1)})
    assert card.listed_gap_rows() == frozenset({0, 1, 2}) and card.card_gap_rows() == frozenset({0})
    monkeypatch.setattr(secondlevel, "is_unit", lambda code: True)
    monkeypatch.setattr(engine._engine.Card, "gap_keep", lambda self, view, rows: {3})
    assert card.gap_keep(None, np.asarray([0, 1, 2, 3])) == {0, 1, 2, 3}
    # The heavy lines read only the card's part of the gap.
    seen = []
    card.pc = SimpleNamespace(own_of={})
    card.card = {"own_row": ("siblings", 0)}
    card._as_sibling = True
    card.gap_polys = lambda view: (np.asarray(gap_full, dtype=object), np.asarray([0, 1, 2, 3]))
    monkeypatch.setattr(secondlevel, "region_border_lines", lambda groups, gaps, t, m: seen.append(gaps) or [])
    monkeypatch.setattr(engine.Card, "gap_divides", lambda self, view: [])
    monkeypatch.setattr(secondlevel, "units", lambda: {})
    card.region_borders(SimpleNamespace(mpp=1.0), [], np.asarray([], dtype=np.int64))
    assert seen == [[gap_full[0]]]


def test_a_country_with_cards_gaps_only_reads_no_ground_for_its_parts(monkeypatch):
    listed = secondlevel.parse_gaps(f"{HEADER}\n{MANILA.replace('121.03', '0.5').replace('14.66', '0.5')}\n")
    monkeypatch.setattr(secondlevel, "gaps", lambda: listed)
    card = engine.Card.__new__(engine.Card)
    card.iso3 = "PHL"
    card.sc = SimpleNamespace(gap_full=[box(0, 0, 1, 1), box(2, 0, 3, 1)])
    card.eng = SimpleNamespace(gap_units=lambda iso3: pytest.fail("read the ground"))
    assert card.listed_gap_rows() == card.card_gap_rows() == frozenset({0})


def test_two_touching_grounds_that_are_no_card_are_divided_at_the_tiers_own_weight(monkeypatch):
    other = f"PHL\t-\tovt\tlocality\t{C}\t3.5\t0.5\tanother city"
    listed = secondlevel.parse_gaps(f"{HEADER}\n{CITY}\n{other}\n")
    monkeypatch.setattr(secondlevel, "gaps", lambda: listed)
    monkeypatch.setattr(engine.P, "project_geoms", lambda geoms, crs: [shapely.affinity.scale(g, 100, 100, origin=(0, 0))
                                                                         for g in geoms])
    monkeypatch.setattr(engine.P, "heal", lambda g: (g, False))
    card = engine.Card.__new__(engine.Card)
    card.iso3, card.spec = "PHL", render.DEFAULT_SPEC
    # Each city's dataset draws it out over the sea; only its part of the gap counts.
    card.sc = SimpleNamespace(gap_full=[box(2, 0, 4, 1)])
    card.eng = SimpleNamespace(gap_units=lambda iso3: {f"ovt:{A}": box(2, -5, 3, 1), f"ovt:{C}": box(3, -5, 4, 1)})
    view = SimpleNamespace(mpp=1.0, crs="any")
    lines = card.no_card_divides(view)
    assert len(lines) == 1 and lines[0].within(LineString([(300, 0), (300, 100)]).buffer(1.0))
    assert card.gap_divides(view) == []                                    # no card among the gaps: no heavy line
    drawn = []
    monkeypatch.setattr(engine._engine.Card, "paint_claimed_ground", lambda self, *args: None)
    monkeypatch.setattr(engine, "draw_lines", lambda *args: drawn.append(args))
    monkeypatch.setattr(engine.Card, "region_borders", lambda self, view, punched, rows: [])
    monkeypatch.setattr(secondlevel, "is_unit", lambda code: True)
    card.code = "PH-PAN"
    card.paint_claimed_ground("ax", view, [], [], 3.6)
    ((_ax, drawn_lines, colour, width, _alpha, z),) = drawn
    assert (colour, width) == (render.DEFAULT_SPEC.sibling_edge, render.DEFAULT_SPEC.sibling_linewidth) and z > 3.6
    assert len(drawn_lines) == 1


# --- the cut out of a county ----------------------------------------------------------------------------------------

def test_a_county_is_read_less_the_ground_cut_and_the_guard_point_holds_it():
    county, city = box(0, 0, 10, 10), box(2, 2, 4, 4)
    left = boundaries.cut_county(county, city, (3, 3), "x")
    assert left.area == pytest.approx(96) and not left.covers(shapely.Point(3, 3))
    with pytest.raises(LookupError, match="no longer holds the guard point"):
        boundaries.cut_county(box(5, 5, 10, 10), city, (3, 3), "x")
    with pytest.raises(LookupError, match="does not hold its guard point"):
        boundaries.cut_county(county, city, (6, 6), "x")
    # A clip reaching beyond the county cuts only the county's ground: the rest is another unit's.
    assert boundaries.cut_county(county, box(8, 2, 12, 4), (9, 3), "x").area == pytest.approx(96)


def test_a_countrys_counties_are_cut_by_their_rows_and_a_lost_county_is_refused():
    frame = gpd.GeoDataFrame(index=[A, B], geometry=[box(0, 0, 10, 10), box(10, 0, 20, 10)], crs="EPSG:4326")
    cuts = {A: (("PHL", ("ovt", None, "city"), (3.0, 3.0)), ("PHL", ("cod", 3, "PH0203135"), (7.0, 7.0))),
            B: (("OTH", ("ovt", None, "other"), (15.0, 5.0)),)}
    clips = {("ovt", None, "city"): box(2, 2, 4, 4), ("cod", 3, "PH0203135"): box(6, 6, 8, 8)}
    out = boundaries.cut_counties(frame, "PHL", clips.__getitem__, cuts)
    assert out.loc[A].geometry.area == pytest.approx(92) and out.loc[B].geometry.equals(box(10, 0, 20, 10))
    assert frame.loc[A].geometry.area == 100                                   # the frame read is not changed
    assert boundaries.cut_counties(frame, "BEL", clips.__getitem__, cuts) is frame
    with pytest.raises(LookupError, match=f"hold no {B}"):
        boundaries.cut_counties(frame.loc[[A]], "OTH", lambda clip: box(14, 4, 16, 6), cuts)


# --- the judgement rows ---------------------------------------------------------------------------------------------

def test_the_cut_and_the_shared_pair_are_judgement_rows(tmp_path):
    for table in judgements.COLUMNS:
        shutil.copy(judgements.NOTES / table, tmp_path / table)
    with (tmp_path / "geometry_repairs.tsv").open("a", encoding="utf-8") as handle:
        handle.write(f"ovt\tcounty-cut\tXXX\t{A}\t-\t-\tovt {B}\t1.5 2.5\t-\t-\t-\t-\twhy\n"
                     f"ovt\tcounty-cut\tXXX\t{A}\t-\t-\tcod 3 PH0203135\t3.5 4.5\t-\t-\t-\t-\twhy\n")
    with (tmp_path / "code_keys.tsv").open("a", encoding="utf-8") as handle:
        handle.write("shared-pair\t-\t-\tovt\tXXX\tovt2-ne,ovt2-wd\tthe ruling's words\n")
    loaded = judgements.load(tmp_path)
    assert loaded["OVERTURE_COUNTY_CUTS"][A] == (("XXX", ("ovt", None, B), (1.5, 2.5)),
                                                 ("XXX", ("cod", 3, "PH0203135"), (3.5, 4.5)))
    assert loaded["secondlevel.SHARED_PAIRS"][("XXX", frozenset({"ovt2-ne", "ovt2-wd"}))] == "the ruling's words"
    with (tmp_path / "geometry_repairs.tsv").open("a", encoding="utf-8") as handle:
        handle.write(f"ovt\tcounty-cut\tXXX\t{B}\t-\t-\tgadm XYZ.1_1\t1 2\t-\t-\t-\t-\twhy\n")
    with pytest.raises(judgements.JudgementTableError, match="not `ovt <division id>`, `cod <level> <P-code>` or `gadm <level> <GID>`"):
        judgements.load(tmp_path)


# --- the routes -----------------------------------------------------------------------------------------------------

def test_two_routes_that_share_a_dataset_are_accepted_only_for_the_country_a_row_names(monkeypatch):
    one, two = (secondlevel.reference_route(name, "ovt") for name in ("ovt2-ne", "ovt2-wd"))
    monkeypatch.setattr(secondlevel, "SHARED_PAIRS", {})
    with pytest.raises(ValueError, match="both read their codes from Overture"):
        secondlevel.check_routes([one, two], "PHL")
    monkeypatch.setattr(secondlevel, "SHARED_PAIRS", {("PHL", frozenset({"ovt2-ne", "ovt2-wd"})): "ruled"})
    secondlevel.check_routes([one, two], "PHL")
    secondlevel.check_routes([two, one], "PHL")
    for country in ("ITA", None):
        with pytest.raises(ValueError, match="must be independent"):
            secondlevel.check_routes([one, two], country)


class _Store:
    """A Philippines of two counties in two regions, and a city's ground that is no card in the first."""

    def __init__(self):
        self.counties = gpd.GeoDataFrame({"division": [A, C], "wikidata": ["Q1", "Q2"]}, index=[A, C],
                                         geometry=[box(0, 10, 1, 11), box(1, 10, 2, 11)], crs="EPSG:4326")

    def admin2_ovt(self, iso3):
        return self.counties

    def adm1_codes(self, iso3, source):
        return [RegionCode(value=v, level=Level.ADM1, country="PHL") for v in ("PH-01", "PH-14")]

    def subdivision_source(self, iso3):
        return "ovt"

    def subdivision_frame(self, iso3):
        return gpd.GeoDataFrame(index=["PH-01", "PH-14"], geometry=[box(-1, 9, 1, 12), box(1, 9, 3, 12)],
                                crs="EPSG:4326")

    def country_geometry(self, iso3):
        return box(-1, 9, 3, 12)


def _route(name, reads, codes):
    return secondlevel.Route(name, frozenset(reads), lambda store, iso3, units: {
        u: secondlevel.Answer(codes.get(u), f"{name} says {codes.get(u)}") for u in units.index})


def test_a_row_coded_by_an_accepted_pair_says_so_and_a_city_still_in_a_county_is_reported(monkeypatch):
    monkeypatch.setattr(secondlevel, "units", lambda: {})
    monkeypatch.setattr(secondlevel, "SHARED_PAIRS", {("PHL", frozenset({"p", "q"})): "accepted by the ruling."})
    p = _route("p", {"Overture", "Natural Earth"}, {A: "PH-PAN", C: "PH-BAS"})
    q = _route("q", {"Overture", "Wikidata"}, {A: "PH-PAN", C: "PH-BAS"})
    listed = secondlevel.parse_gaps(f"{HEADER}\n{CITY.replace('120.33', '0.5').replace('16.04', '10.5')}\n")
    rows, _, left_out = secondlevel.measure_tier(_Store(), "PHL", "province", [p, q], listed, dataset="ovt")
    assert [r["code"] for r in rows] == ["PH-BAS", "PH-PAN"]
    assert all("The two routes share Overture, a pair a person accepted for PHL (`code_keys.tsv`, `shared-pair`): "
               "accepted by the ruling." in r["#why"] for r in rows)
    assert left_out == [f"gap ovt:{A}: ground that is no card by its row in {secondlevel.GAPS_TABLE}, but its point "
                        f"0.5 10.5 lies in {A}: cut it out of the unit (`geometry_repairs.tsv`, `ovt county-cut`) or "
                        f"mend the row"]


def test_a_unit_no_card_holds_ninety_percent_of_stands_on_a_persons_row(monkeypatch):
    store = _Store()
    store.counties = gpd.GeoDataFrame({"division": [A], "wikidata": ["Q1"]}, index=[A],
                                      geometry=[box(0.5, 10, 1.5, 11)], crs="EPSG:4326")
    p = _route("p", {"Natural Earth"}, {A: "PH-BAS"})
    q = _route("q", {"Wikidata"}, {A: "PH-BAS"})
    monkeypatch.setattr(secondlevel, "units", lambda: {})
    _, _, left_out = secondlevel.measure_tier(store, "PHL", "province", [p, q], {}, dataset="ovt")
    assert left_out == [f"{A} (PH-BAS): no first-level card holds 90% of it (50.00% in PH-14, 50.00% in PH-01)"]
    hand = secondlevel.Unit("PH-BAS", "PHL", "ovt", 2, A, "PH-14", "province", (1.0, 10.5))
    monkeypatch.setattr(secondlevel, "units", lambda: {"PH-BAS": hand})
    rows, _, left_out = secondlevel.measure_tier(store, "PHL", "province", [p, q], {}, dataset="ovt")
    assert rows == [] and left_out[0].endswith(f"its row in {secondlevel.TABLE}, a person's, stands: PH-BAS under PH-14")


# --- the Philippines' rows, as they stand -------------------------------------------------------------------------

def test_the_philippines_tier_is_82_provinces_with_metro_manila_and_23_grounds_that_are_no_card():
    tier = [u for u in secondlevel.load().values() if u.country == "PHL"]
    assert len(tier) == 82 and {u.dataset for u in tier} == {"ovt"} and {u.category for u in tier} == {"province"}
    basilan = next(u for u in tier if u.code == "PH-BAS")
    assert basilan.parent == "PH-14" and "\"Basilan whole\"" in \
        (judgements.NOTES / secondlevel.TABLE).read_text(encoding="utf-8")
    gaps = [g for g in secondlevel.load_gaps(tier=secondlevel.load()).values() if g.country == "PHL"]
    assert [g.card for g in gaps if g.is_card] == ["PH-00"]
    others = [g for g in gaps if not g.is_card]
    assert len(others) == 23
    assert sorted((g.dataset, g.level) for g in others) == [("cod", 2), ("cod", 3)] + [("ovt", "locality")] * 21
    # The three cities Overture draws inside their province, and the Special Geographic Area, are cut out of it.
    cuts = {county: entries for county, entries in boundaries.OVERTURE_COUNTY_CUTS.items()
            if entries[0][0] == "PHL"}
    assert sorted(entry[1][0] for entries in cuts.values() for entry in entries) == ["cod", "cod", "ovt", "ovt"]
    ruled = {code for (country, _ds, _unit), code in judgements.ruled_units().items() if country == "PHL"}
    assert ruled == {"PH-DIN", "PH-DVO", "PH-SUN"}
    assert ("PHL", frozenset({"ovt2-ne", "ovt2-wd"})) in secondlevel.SHARED_PAIRS
