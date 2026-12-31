"""Peru's 26 first-level cards on Overture's outline and its 194 provinces (`src/boundaries.py`, `src/judgements.py`,
`src/secondlevel.py`, `src/mapparts.py`): the islands Overture's divisions leave out, given to their county from GADM
(`OVERTURE_ISLANDS_FROM_GADM`); a part that is no ground of its county, dropped, its islands kept where a water is
named (`OVERTURE_PARTS_DROPPED`); a region's ground in no county, given to one (`OVERTURE_GAPS_FILLED`: Huamanga); a county that is a first-level card of its own (`OVERTURE_COUNTY_UNITS`: Lima
Province); the crumbs a move of ground along another dataset's line leaves (`tidy_moved`: Ferreñafe); the credits and
the key of both. Small inputs; the table rows themselves are pinned at the end."""

import shutil
import tomllib
from pathlib import Path

import geopandas as gpd
import pytest
import shapely
from shapely.geometry import box

from src import boundaries, codab, judgements, mapparts, secondlevel

A, B, C = (f"{letter * 8}-0000-4000-8000-{letter * 12}" for letter in "abc")
SOURCE = ("gadm", 2, "XXX.1.1_1")
ISLAND, FAR = box(-3, 4, -2, 5), box(-6, 4, -5, 5)


def _counties(*rows):
    return gpd.GeoDataFrame({"region": [r[1] for r in rows]}, index=[r[0] for r in rows],
                            geometry=[r[2] for r in rows], crs="EPSG:4326")


def _regions(*rows):
    names = ("code", "name_en", "name_local", "local_type", "wikidata", "other")
    return gpd.GeoDataFrame({n: [r[0] if n == "code" else "x" for r in rows] for n in names},
                            index=[r[0] for r in rows], geometry=[r[1] for r in rows], crs="EPSG:4326")


# --- islands from GADM ------------------------------------------------------------------------------------------------

def _unit(source):
    assert source == SOURCE
    return shapely.union_all([box(-0.5, 0, 10, 10), ISLAND, FAR])


def test_an_island_a_point_names_goes_to_its_county_and_region_and_no_other_part_does():
    frame = _counties((A, "XX-A", box(0, 0, 10, 10)), (B, "XX-B", box(10, 0, 20, 10)))
    out, gained = boundaries.add_county_islands(frame, "XXX", _unit, {A: (("XXX", SOURCE, ((-2.5, 4.5),)),)})
    assert out.loc[A].geometry.equals(shapely.union_all([box(0, 0, 10, 10), ISLAND]))
    assert out.loc[B].geometry.equals(box(10, 0, 20, 10)) and frame.loc[A].geometry.area == 100
    assert list(gained) == ["XX-A"] and gained["XX-A"].equals(ISLAND)
    # Another country's rows add nothing.
    assert boundaries.add_county_islands(frame, "YYY", _unit, {A: (("XXX", SOURCE, ((-2.5, 4.5),)),)}) == (frame, {})


def test_every_island_that_cannot_be_added_is_named_at_once():
    frame = _counties((A, "XX-A", box(0, 0, 10, 10)))
    rows = {A: (("XXX", SOURCE, ((5.0, 5.0), (-9.0, 4.5), (-0.25, 5.0), (-2.5, 4.5), (-2.4, 4.4))),),
            C: (("XXX", SOURCE, ((-5.5, 4.5),)),)}
    with pytest.raises(LookupError) as error:
        boundaries.add_county_islands(frame, "XXX", _unit, rows)
    for part in ("already lies in a county", "no part of the unit covers -9", "touches a county: it is no island",
                 "names an island another point names", f"{C} from gadm 2 XXX.1.1_1: Overture draws no such county"):
        assert part in str(error.value)


# --- parts dropped, and ground of no county -----------------------------------------------------------------------------

DETACHED, ISLE = box(20, 0, 24, 4), box(21, 1, 22, 2)


def test_a_dropped_part_leaves_the_county_and_its_region_and_keeps_its_islands_where_a_water_is_named():
    frame = _counties((A, "XX-A", shapely.union_all([box(0, 0, 10, 10), DETACHED])), (B, "XX-B", box(10, 0, 20, 10)))
    whole = {A: ("XXX", ((23.0, 3.0),), ((5.0, 5.0),), "")}
    out, lost = boundaries.drop_county_parts(frame, "XXX", None, whole)
    assert out.loc[A].geometry.equals(box(0, 0, 10, 10)) and list(lost) == ["XX-A"] and lost["XX-A"].equals(DETACHED)
    assert out.loc[B].geometry.equals(frame.loc[B].geometry) and frame.loc[A].geometry.area == 116
    # The water reaches beyond the part, over the county's own shore: only the named part loses ground to it.
    lake = box(5, -9, 40, 40).difference(ISLE)
    out, lost = boundaries.drop_county_parts(frame, "XXX", lambda water, near: {"w": lake}[water], {
        A: ("XXX", ((23.0, 3.0),), ((5.0, 5.0), (21.5, 1.5)), "w")})
    assert out.loc[A].geometry.equals(shapely.union_all([box(0, 0, 10, 10), ISLE]))
    assert lost["XX-A"].equals(DETACHED.difference(ISLE))
    assert boundaries.drop_county_parts(frame, "YYY", None, whole) == (frame, {})


def test_every_part_that_cannot_be_dropped_is_named_at_once():
    frame = _counties((A, "XX-A", shapely.union_all([box(0, 0, 10, 10), DETACHED])), (B, "XX-B", box(10, 0, 20, 10)))
    rows = {A: ("XXX", ((23.0, 3.0), (50.0, 50.0)), ((22.5, 3.5),), "far"), B: ("XXX", ((15.0, 5.0),), (), ""),
            C: ("XXX", ((1.0, 1.0),), (), "")}
    with pytest.raises(LookupError) as error:
        boundaries.drop_county_parts(frame, "XXX", lambda water, near: box(90, 0, 91, 1), rows)
    for part in (f"50 50 is in no part of {A}", f"the water far covers none of the parts of {A}",
                 f"the row drops every part of {B}", f"Overture draws no county {C}"):
        assert part in str(error.value)
    with pytest.raises(LookupError, match=f"22.5 3.5 is in no ground of {A} the row keeps"):
        boundaries.drop_county_parts(frame, "XXX", None, {A: ("XXX", ((23.0, 3.0),), ((22.5, 3.5),), "")})


def test_a_regions_ground_in_no_county_goes_whole_to_the_county_named():
    region = {"XX-A": box(0, 0, 10, 10), "XX-B": box(10, 0, 20, 10)}
    frame = _counties((A, "XX-A", box(0, 0, 4, 10)), (C, "XX-A", box(6, 0, 10, 10)), (B, "XX-B", box(10, 0, 20, 10)))
    out = boundaries.fill_county_gaps(frame, "XXX", region.get, {A: ("XXX", (5.0, 5.0))})
    assert out.loc[A].geometry.equals(box(0, 0, 6, 10)) and out.loc[[B, C]].geometry.equals(frame.loc[[B, C]].geometry)
    assert sum(g.area for g in out.geometry) == 200 and frame.loc[A].geometry.area == 40
    assert boundaries.fill_county_gaps(frame, "YYY", None, {A: ("XXX", (5.0, 5.0))}) is frame


def test_every_gap_that_cannot_be_filled_is_named_at_once():
    region = {"XX-A": box(0, 0, 10, 10), "XX-B": box(10, 0, 20, 10)}
    D = "dddddddd-0000-4000-8000-dddddddddddd"
    frame = _counties((A, "XX-A", box(0, 0, 4, 10)), (C, "XX-A", box(6, 0, 8, 10)), (B, "XX-B", box(10, 0, 20, 10)))
    rows = {A: ("XXX", (9.0, 5.0)), C: ("XXX", (3.0, 5.0)), B: ("XXX", (5.0, 5.0)), D: ("XXX", (1.0, 1.0))}
    with pytest.raises(LookupError) as error:
        boundaries.fill_county_gaps(frame, "XXX", region.get, rows)
    for part in (f"{A}: the ground at 9 5 shares no edge", f"{C}: 3 5 lies in a county", f"{B}: 5 5 lies outside",
                 f"Overture draws no county {D}"):
        assert part in str(error.value)


# --- a county that is a first-level card ------------------------------------------------------------------------------

UNIT = {"XX-C": ("XXX", "C Province", "C", "Province", "Q1", "XX-A", C)}


def test_a_county_that_is_a_first_level_card_leaves_its_region_with_one_line_between_them():
    # The region's coast runs 0.1 seaward of the county's: the strip the cut leaves is the county's.
    region = shapely.union_all([box(0, 0, 10, 10), box(-0.1, 4, 0, 6)])
    frame = _regions(("XX-A", region), ("XX-B", box(10, 0, 20, 10)))
    counties = _counties((C, "XX-A", box(0, 4, 3, 6)), (A, "XX-A", box(3, 0, 10, 10)))
    out = boundaries.take_county_units(frame, "XXX", counties, UNIT)
    assert list(out.index) == ["XX-A", "XX-B", "XX-C"]
    assert out.loc["XX-C", ["code", "name_en", "name_local", "local_type", "wikidata", "other"]].tolist() == [
        "XX-C", "C Province", "C", "Province", "Q1", ""]
    assert out.loc["XX-C"].geometry.area == pytest.approx(6.2) and out.loc["XX-A"].geometry.area == pytest.approx(94)
    assert out.loc["XX-A"].geometry.intersection(out.loc["XX-C"].geometry).area == 0
    assert boundaries.take_county_units(frame, "YYY", counties, UNIT) is frame


@pytest.mark.parametrize("regions, counties, message", [
    ([("XX-A", box(0, 0, 9, 9)), ("XX-C", box(0, 0, 1, 1))], [(C, "XX-A", box(0, 0, 1, 1))], "draws the region already"),
    ([("XX-B", box(0, 0, 9, 9))], [(C, "XX-A", box(0, 0, 1, 1))], "draws no region XX-A"),
    ([("XX-A", box(0, 0, 9, 9))], [(A, "XX-A", box(0, 0, 1, 1))], f"hold no {C}"),
    ([("XX-A", box(0, 0, 9, 9))], [(C, "XX-B", box(0, 0, 1, 1))], "under XX-B, not XX-A"),
    ([("XX-A", box(0, 0, 9, 9))], [(C, "XX-A", box(0, 0, 9, 9))], "or all of it"),
])
def test_a_county_unit_the_release_no_longer_draws_as_the_row_says_is_refused(regions, counties, message):
    with pytest.raises(LookupError, match=message):
        boundaries.take_county_units(_regions(*regions), "XXX", _counties(*counties), UNIT)


# --- the crumbs of a move along another dataset's line ----------------------------------------------------------------

def test_a_crumb_the_moved_line_leaves_goes_to_the_neighbour_with_most_of_its_edge():
    # The other dataset's line runs a little inside the giver's border with C, in the giver's far corner, away from
    # what the giver keeps; C is in a third region.
    frame = _counties((A, "XX-A", box(0, 0, 10, 10)), (B, "XX-B", box(10, 0, 20, 10)), (C, "XX-C", box(0, 10, 9, 20)))
    out, changes = boundaries.move_county_ground(frame, "XXX", lambda clip: box(4, 0, 10, 9.99),
                                                 {A: (("XXX", B, ("cod", 2, "P"), (8.0, 5.0)),)})
    assert out.loc[A].geometry.area == pytest.approx(40.0, abs=0.07)
    assert sum(g.area for g in out.geometry) == pytest.approx(sum(g.area for g in frame.geometry))
    clip = shapely.union_all([box(4, 0, 10, 9.99), box(3.9, 9.5, 4, 10)])          # now the strip is cut off
    out, changes = boundaries.move_county_ground(frame, "XXX", lambda c: clip,
                                                 {A: (("XXX", B, ("cod", 2, "P"), (8.0, 5.0)),)})
    assert out.loc[A].geometry.geom_type == "Polygon" and sorted(changes) == ["XX-A", "XX-B"]
    assert out.loc[B].geometry.area == pytest.approx(100 + 60 + 0.05)
    assert sum(g.area for g in out.geometry) == pytest.approx(sum(g.area for g in frame.geometry))


def test_noise_goes_and_an_island_the_county_had_stays():
    islet, noise = box(-3, 0, -2, 1), box(-9, 0, -9 + 1e-6, 1e-6)
    first = {A: shapely.union_all([box(0, 0, 10, 10), islet])}
    frame = _counties((A, "XX-A", shapely.union_all([box(0, 0, 9, 10), islet, noise])))
    out = boundaries.tidy_moved(frame, first, set(), {A})
    assert out.loc[A].geometry.equals(shapely.union_all([box(0, 0, 9, 10), islet]))


# --- the rows, their credits and their key ----------------------------------------------------------------------------

def _tables(tmp_path, geometry="", units=""):
    for table in judgements.COLUMNS:
        shutil.copy(judgements.NOTES / table, tmp_path / table)
    for table, text in (("geometry_repairs.tsv", geometry), ("reorganised_units.tsv", units)):
        with (tmp_path / table).open("a", encoding="utf-8") as handle:
            handle.write(text)
    return tmp_path


def test_both_kinds_are_judgement_rows(tmp_path):
    loaded = judgements.load(_tables(
        tmp_path, f"ovt\tislands-from-gadm\tXXX\t{A}\t-\t-\tgadm 2 XXX.1.1_1\t-\t-2.5 4.5; -5.5 4.5\t-\t-\t-\twhy\n",
        f"XX-C\tovt-x\tXXX\tn\tn\tt\tQ1\tp\tXX-A\t-\twhy\n".replace("ovt-x", "overture-county").replace(
            "\tp\t", f"\tovt {C}\t")))
    assert loaded["OVERTURE_ISLANDS_FROM_GADM"][A] == (("XXX", SOURCE, ((-2.5, 4.5), (-5.5, 4.5))),)
    assert loaded["OVERTURE_COUNTY_UNITS"]["XX-C"] == ("XXX", "n", "n", "t", "Q1", "XX-A", C)


def test_a_dropped_part_and_a_filled_gap_are_judgement_rows(tmp_path):
    row = f"ovt\tparts-dropped\tXXX\t{A}\t-\t-\tovt water w1\t-\t2.5 4.5\t-\t1 1\t-\twhy\n"
    gap = f"ovt\tgap-filled\tXXX\t{B}\t-\t-\t-\t1.5 2.5\t-\t-\t-\t-\twhy\n"
    loaded = judgements.load(_tables(tmp_path, row + gap))
    assert loaded["OVERTURE_PARTS_DROPPED"][A] == ("XXX", ((2.5, 4.5),), ((1.0, 1.0),), "w1")
    assert loaded["OVERTURE_GAPS_FILLED"][B] == ("XXX", (1.5, 2.5))
    assert judgements.load(_tables(tmp_path, row.replace("ovt water w1", "-")))["OVERTURE_PARTS_DROPPED"][A][3] == ""
    for bad in (row.replace("ovt water w1", "gadm 2 X"), row.replace("1 1", "-")):
        with pytest.raises(ValueError):
            judgements.load(_tables(tmp_path, bad))


def test_the_repairs_of_a_countrys_counties_are_credited(monkeypatch):
    monkeypatch.setattr(boundaries, "OVERTURE_ISLANDS_FROM_GADM", {A: (("XXX", SOURCE, ((0.0, 0.0),)),)})
    monkeypatch.setattr(boundaries, "OVERTURE_GROUND_MOVED",
                        {A: (("YYY", B, ("cod", 2, "P"), (0.0, 0.0)), ("ZZZ", B, ("gadm", 3, "G"), (0.0, 0.0)))})
    monkeypatch.setattr(boundaries, "OVERTURE_PARTS_DROPPED", {A: ("VVV", ((0.0, 0.0),), ((1.0, 1.0),), "w1"),
                                                               B: ("UUU", ((0.0, 0.0),), ((1.0, 1.0),), "")})
    sources = boundaries.BoundaryStore._county_repair_sources
    assert sources(None, "VVV") == [boundaries.OVERTURE_WATER_ATTRIBUTION] and sources(None, "UUU") == []
    assert sources(None, "XXX") == [boundaries.gadm_attribution("XXX")]
    assert sources(None, "YYY") == [codab.ATTRIBUTION] and sources(None, "ZZZ") == [
        boundaries.gadm_attribution("ZZZ")]
    assert sources(None, "WWW") == []


def test_china_whose_ground_moves_along_gadms_line_credits_gadm():
    assert ("gadm", 3, "CHN.21.2.2_1") in {clip for entries in boundaries.OVERTURE_GROUND_MOVED.values()
                                            for country, _receiver, clip, _point in entries if country == "CHN"}
    assert boundaries.BoundaryStore._county_repair_sources(None, "CHN") == [boundaries.gadm_attribution("CHN")]


# --- Peru's rows, as they stand ---------------------------------------------------------------------------------------

PARTS = {"north": "TUM PIU LAM CAJ AMA SAM LAL", "centre": "ANC HUC PAS JUN LIM LMA CAL HUV ICA AYA",
         "south": "APU CUS ARE PUN MOQ TAC", "east": "LOR UCA MDD"}
LIMA, CALLAO = "53298c6f-df84-4c9b-ac9c-07c20c6aca80", "cdc29798-db9e-46c5-9c49-63c67215ebfa"


def test_perus_first_level_is_overtures_with_lima_province_a_county_and_58_islands():
    sources = tomllib.loads(Path("subdivision_sources.toml").read_text(encoding="utf-8"))
    assert sources["country"]["PER"] == "ovt"
    assert {code: (row[0], *row[5:]) for code, row in boundaries.OVERTURE_COUNTY_UNITS.items() if row[0] == "PER"} == {
        "PE-LMA": ("PER", "PE-LIM", LIMA)}
    islands = [point for entries in boundaries.OVERTURE_ISLANDS_FROM_GADM.values()
               for country, _source, points in entries if country == "PER" for point in points]
    assert len(islands) == len(set(islands)) == 58


def test_perus_provinces_are_194_with_lima_and_callao_grounds_of_first_level_cards():
    tier = [u for u in secondlevel.load().values() if u.country == "PER"]
    assert len(tier) == 194 and {(u.dataset, u.category) for u in tier} == {("ovt", "province")}
    # The code's first two digits are the department's: one of them a card.
    parents = {}
    for u in tier:
        parents.setdefault(u.code[:5], set()).add(u.parent)
    assert all(len(cards) == 1 for cards in parents.values()) and len(parents) == 24
    gaps = {g.card: g.unit for g in secondlevel.load_gaps(tier=secondlevel.load()).values() if g.country == "PER"}
    assert gaps == {"PE-LMA": LIMA, "PE-CAL": CALLAO}


def test_perus_four_parts_are_whole_regions_of_56_75_48_and_15_provinces():
    rows = {region: part for region, (country, part, _frame) in mapparts.parse(
        mapparts.table_path().read_text(encoding="utf-8-sig")).items() if country == "PER"}
    assert rows == {f"PE-{r}": part for part, regions in PARTS.items() for r in regions.split()}
    count = {}
    for u in secondlevel.load().values():
        if u.country == "PER":
            count[rows[u.parent]] = count.get(rows[u.parent], 0) + 1
    assert count == {"north": 56, "centre": 75, "south": 48, "east": 15}


def test_the_ground_of_no_province_in_ayacucho_is_huamangas():
    huamanga = "cae4cdd8-00b3-46a5-ba47-1fddee8f7b81"
    assert boundaries.OVERTURE_GAPS_FILLED[huamanga] == ("PER", (-74.2359, -13.0533))
    assert {u.code for u in secondlevel.load().values() if u.unit == huamanga} == {"PE-0501"}


def test_yunguyo_loses_the_lake_of_its_detached_piece_and_keeps_anapias_islands():
    yunguyo = "1a8e4a42-3c1e-438a-ac45-b1e6fd9600f6"
    country, dropped, kept, water = boundaries.OVERTURE_PARTS_DROPPED[yunguyo]
    assert country == "PER" and len(dropped) == 1 and water == "d15edf33-09db-3c85-8b46-a085b7dba3f2"
    assert (-68.85291, -16.31381) in kept                                      # Anapia, the district's seat
    assert {u.code for u in secondlevel.load().values() if u.unit == yunguyo} == {"PE-2113"}
