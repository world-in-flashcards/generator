"""China's prefecture-level units and the province cards they nest in (`src/boundaries.py`, `src/secondlevel.py`,
`src/judgements.py`): ground an Overture county holds that the law gives another, moved to it and between their
regions (`OVERTURE_GROUND_MOVED`: Tanggula, and the two areas folded into the city that holds them); a county clipped
to its region's ground (`OVERTURE_CLIPPED_TO_REGION`: Xiamen, Haikou and twelve more); the route reading the national
division code (Wikidata P442) of the item Overture's county names (`ovt2-p442`), its pull and its stored answers; the
route reading it from the infobox or the division-code table of that item's English article (`wp-division`), and how
its pairs key a unit; GeoNames' admin-2 codes of a provisional code's shape; ground that is no card drawn by an
Overture localadmin or by a county of the tier's dataset. Small inputs; the table rows themselves are pinned at the
end."""

import json
import shutil
import tomllib
from pathlib import Path

import geopandas as gpd
import pytest
import shapely
from shapely.geometry import box

from src import boundaries, datasets, judgements, overture, secondlevel
from src.config import RunConfig

A, B, C, D = (f"{letter * 8}-0000-4000-8000-{letter * 12}" for letter in "abcd")
KARAMAY, TACHENG = "6522e812-194a-4235-944d-65db4119c1ad", "11ca264d-cffa-4f4e-9b26-d28f5746d10b"
HEADER = "country\tcard\tdataset\tlevel\tunit\tlon\tlat\t#why"
UNITS_HEADER = "code\tcountry\tdataset\tlevel\tunit\tparent\tcategory\tlon\tlat\t#why"


def _counties(*rows):
    """A frame of Overture counties by division id: (id, region, geometry)."""
    return gpd.GeoDataFrame({"division": [r[0] for r in rows], "region": [r[1] for r in rows]},
                            index=[r[0] for r in rows], geometry=[r[2] for r in rows], crs="EPSG:4326")


# --- ground moved between counties, and between their regions ---------------------------------------------------------

def test_ground_moves_to_the_receiver_and_between_regions_and_the_frame_read_is_not_changed():
    # The giver A (region XZ) holds a strip the law gives B (region QH); C is B's neighbour in QH.
    frame = _counties((A, "XZ", box(0, 0, 10, 10)), (B, "QH", box(10, 0, 20, 10)), (C, "QH", box(0, 10, 20, 20)))
    moves = {A: (("CHN", B, ("gadm", 3, "G"), (8.0, 5.0)),)}
    out, changes = boundaries.move_county_ground(frame, "CHN", {("gadm", 3, "G"): box(7, 0, 10, 10)}.__getitem__, moves)
    assert out.loc[A].geometry.area == pytest.approx(70) and out.loc[B].geometry.area == pytest.approx(130)
    assert out.loc[C].geometry.equals(box(0, 10, 20, 20)) and frame.loc[A].geometry.area == 100
    assert sorted(changes) == ["QH", "XZ"]
    assert changes["QH"][0].area == pytest.approx(30) and changes["QH"][1].is_empty
    assert changes["XZ"][1].area == pytest.approx(30) and changes["XZ"][0].is_empty
    # Another country's rows move nothing.
    assert boundaries.move_county_ground(frame, "BEL", lambda clip: None, moves) == (frame, {})


def test_a_fragment_the_clip_cuts_off_goes_to_the_receiver_or_to_the_neighbour_it_shares_most_edge_with():
    # The clip stops short of C's edge and cuts A's corner, leaving A a sliver (x 7.2-10, y 9.9-10, 0.28) cut off
    # from the rest of it, between the moved ground, B and C.
    def run(region_of_c):
        frame = _counties((A, "XZ", box(0, 0, 10, 10)), (B, "QH", box(10, 0, 20, 10)),
                          (C, region_of_c, box(0, 10, 20, 20)))
        moves = {A: (("CHN", B, ("gadm", 3, "G"), (8.0, 5.0)),)}
        clip = shapely.union_all([box(7, 0, 10, 9.9), box(6.5, 9.5, 7.2, 10)])
        return boundaries.move_county_ground(frame, "CHN", lambda c: clip, moves)

    out, changes = run("QH")                 # the sliver touches B and C, both in QH: it goes to B
    assert out.loc[A].geometry.area == pytest.approx(69.75) and out.loc[B].geometry.area == pytest.approx(130.25)
    assert changes["XZ"][1].area == pytest.approx(30.25)
    out, _ = run("SC")                       # C is in another region: B, with 2.9 of its edge against C's 2.8, takes it
    assert out.loc[A].geometry.area == pytest.approx(69.75) and out.loc[B].geometry.area == pytest.approx(130.25)
    assert out.loc[C].geometry.area == pytest.approx(200)


def test_a_county_moved_whole_is_folded_and_one_the_receiver_already_holds_only_leaves_the_frame():
    frame = _counties((A, "HE", box(0, 0, 10, 10)), (B, "HE", box(10, 0, 20, 10)), (C, "FJ", box(30, 0, 40, 10)),
                      (D, "FJ", box(32, 2, 34, 4)))
    moves = {A: (("CHN", B, ("ovt", None, A), (5.0, 5.0)),), D: (("CHN", C, ("ovt", None, D), (33.0, 3.0)),)}
    lands = {("ovt", None, A): box(0, 0, 10, 10), ("ovt", None, D): box(32, 2, 34, 4)}
    out, changes = boundaries.move_county_ground(frame, "CHN", lands.__getitem__, moves)
    assert list(out.index) == [B, C] and out.loc[B].geometry.area == pytest.approx(200)
    assert out.loc[C].geometry.equals(box(30, 0, 40, 10))
    assert changes == {}                     # each move stays inside one region, which keeps its ground


@pytest.mark.parametrize("point, message", [
    ((2.0, 5.0), "no longer holds the guard point"),          # outside the clip
    ((15.0, 5.0), "no longer holds the guard point"),         # in the receiver, not the giver
])
def test_a_move_whose_guard_point_is_not_where_the_row_says_is_refused(point, message):
    frame = _counties((A, "XZ", box(0, 0, 10, 10)), (B, "QH", box(10, 0, 20, 10)))
    moves = {A: (("CHN", B, ("gadm", 3, "G"), point),)}
    with pytest.raises(LookupError, match=message):
        boundaries.move_county_ground(frame, "CHN", lambda clip: box(7, 0, 10, 10), moves)


def test_a_move_the_receiver_already_holds_or_naming_a_lost_county_is_refused():
    frame = _counties((A, "XZ", box(0, 0, 10, 10)), (B, "QH", box(5, 0, 20, 10)))
    with pytest.raises(LookupError, match="already holds the guard point"):
        boundaries.move_county_ground(frame, "CHN", lambda clip: box(7, 0, 10, 10),
                                      {A: (("CHN", B, ("gadm", 3, "G"), (8.0, 5.0)),)})
    with pytest.raises(LookupError, match=f"hold no {C}"):
        boundaries.move_county_ground(frame, "CHN", lambda clip: box(7, 0, 10, 10),
                                      {A: (("CHN", C, ("gadm", 3, "G"), (8.0, 5.0)),)})


def test_a_part_of_its_own_goes_whole_to_the_receiver_or_only_leaves_the_giver_where_the_receiver_holds_it():
    # A holds an exclave inside B, a dot B's land covers too, and its main part.
    main, exclave, dot = box(0, 0, 10, 10), box(14, 4, 16, 6), box(18, 8, 18.5, 8.5)
    round_it = box(10, 0, 20, 10).difference(exclave)
    frame = _counties((A, "XJ", shapely.union_all([main, exclave, dot])), (B, "XJ", round_it))
    moves = {A: (("CHN", B, ("part", None, A), (15.0, 5.0)), ("CHN", B, ("part", None, A), (18.2, 8.2)))}

    def no_clip(clip):
        raise AssertionError("a part of its own needs no other dataset's line")

    out, changes = boundaries.move_county_ground(frame, "CHN", no_clip, moves)
    assert out.loc[A].geometry.equals(main) and out.loc[B].geometry.equals(box(10, 0, 20, 10))
    assert changes == {} and shapely.get_num_geometries(frame.loc[A].geometry) == 3
    # A point in no part of the giver, and a giver of one part, whose whole ground a fold moves, are refused.
    for giver, point in ((frame.loc[A].geometry, (30.0, 30.0)), (main, (5.0, 5.0))):
        with pytest.raises(LookupError, match="no part of its own"):
            boundaries.move_county_ground(_counties((A, "XJ", giver), (B, "XJ", round_it)), "CHN", no_clip,
                                          {A: (("CHN", B, ("part", None, A), point),)})


def test_a_seam_a_move_leaves_is_closed_and_a_hole_that_is_ground_is_kept():
    seam, pond = box(1, 1, 9, 1 + 1e-9), box(3, 3, 3.0001, 3.0001)
    region = box(0, 0, 10, 10).difference(shapely.union_all([seam, pond]))
    assert len(region.interiors) == 2
    closed = boundaries.close_seams(shapely.union_all([region, box(20, 0, 21, 1)]))
    main = max(closed.geoms, key=lambda p: p.area)
    assert len(closed.geoms) == 2 and len(main.interiors) == 1
    assert shapely.Polygon(main.interiors[0]).equals(pond)
    sound = box(0, 0, 10, 10).difference(pond)
    assert boundaries.close_seams(sound) is sound


def test_no_province_card_whose_counties_changed_holds_a_seam():
    """Qinghai held sixteen, along the line of the ground that came with Tanggula: kilometres long, under a millimetre
    wide."""
    if not list((datasets.path("overture") / overture.prefix()).glob("type=division_area/*.parquet")):
        pytest.skip("Overture's mirror is not on this machine")
    store = boundaries.BoundaryStore.from_config(RunConfig.load(datasets.REPO / "config.toml"))
    regions = store.admin1_ovt("CHN")
    for code in store.county_ground_moved("CHN"):
        holes = [shapely.Polygon(r) for p in shapely.get_parts(regions.loc[code].geometry) for r in p.interiors]
        assert all(2 * h.area / h.length > 1e-7 for h in holes), code
    # Tibet's industrial park near Golmud stays a hole in Qinghai, and Tibet's.
    park = shapely.Point(95.1212, 36.3173)
    assert regions.loc["CN-XZ"].geometry.covers(park) and not regions.loc["CN-QH"].geometry.covers(park)
    counties = store.admin2_ovt("CHN")
    for point in ((85.12898, 46.92341), (85.97663, 46.54481)):       # Hoboksar's, in no part of Karamay
        assert [c for c in (KARAMAY, TACHENG) if counties.loc[c].geometry.covers(shapely.Point(*point))] == [TACHENG]


def test_the_ground_moved_rows_are_judgement_rows(tmp_path):
    for table in judgements.COLUMNS:
        shutil.copy(judgements.NOTES / table, tmp_path / table)
    with (tmp_path / "geometry_repairs.tsv").open("a", encoding="utf-8") as handle:
        handle.write(f"ovt\tground-moved\tXXX\t{A}\t{B}\t-\tgadm 3 XXX.1.2_1\t1.5 2.5\t-\t-\t-\t-\twhy\n"
                     f"ovt\tground-moved\tXXX\t{C}\t{B}\t-\tovt {C}\t3.5 4.5\t-\t-\t-\t-\twhy\n"
                     f"ovt\tground-moved\tXXX\t{D}\t{B}\tpart\t-\t5.5 6.5\t-\t-\t-\t-\twhy\n")
    loaded = judgements.load(tmp_path)
    assert loaded["OVERTURE_GROUND_MOVED"][D] == (("XXX", B, ("part", None, D), (5.5, 6.5)),)
    assert loaded["OVERTURE_GROUND_MOVED"][A] == (("XXX", B, ("gadm", 3, "XXX.1.2_1"), (1.5, 2.5)),)
    assert loaded["OVERTURE_GROUND_MOVED"][C] == (("XXX", B, ("ovt", None, C), (3.5, 4.5)),)
    with (tmp_path / "geometry_repairs.tsv").open("a", encoding="utf-8") as handle:
        handle.write(f"ovt\tground-moved\tXXX\t{D}\t-\t-\tovt {C}\t3.5 4.5\t-\t-\t-\t-\twhy\n")
    with pytest.raises(judgements.JudgementTableError, match="names no other county to move it to"):
        judgements.load(tmp_path)


# --- counties clipped to their region's ground --------------------------------------------------------------------------

def test_a_county_is_clipped_to_its_regions_ground_and_no_other_county_or_country_moves():
    # A (region FJ) holds harbour water x 8-12 that FJ's land, x 0-10, leaves out; B, also in FJ, is not listed.
    frame = _counties((A, "FJ", box(0, 0, 12, 10)), (B, "FJ", box(0, 10, 10, 20)), (C, "HI", box(20, 0, 30, 10)))
    regions = {"FJ": box(0, 0, 10, 20), "HI": box(20, 0, 30, 10)}
    clips = {A: ("CHN", "FJ", (11.0, 5.0))}
    out = boundaries.clip_counties_to_regions(frame, "CHN", regions.__getitem__, clips)
    assert out.loc[A].geometry.equals(box(0, 0, 10, 10)) and frame.loc[A].geometry.area == 120
    assert out.loc[B].geometry.equals(frame.loc[B].geometry) and out.loc[C].geometry.equals(frame.loc[C].geometry)
    assert all(g.within(regions[r]) for r, g in zip(out["region"], out.geometry))
    assert boundaries.clip_counties_to_regions(frame, "BEL", regions.__getitem__, clips) is frame


@pytest.mark.parametrize("clips, message", [
    ({D: ("CHN", "FJ", (11.0, 5.0))}, f"hold no {D}"),
    ({A: ("CHN", "HI", (11.0, 5.0))}, "files the county under FJ"),
    ({A: ("CHN", "FJ", (5.0, 5.0))}, "no longer lies in the county's ground outside the region"),   # inside FJ
    ({A: ("CHN", "FJ", (15.0, 5.0))}, "no longer lies in the county's ground outside the region"),  # not in A
])
def test_a_clip_whose_county_region_or_guard_point_is_not_where_the_row_says_is_refused(clips, message):
    frame = _counties((A, "FJ", box(0, 0, 12, 10)))
    with pytest.raises(LookupError, match=message):
        boundaries.clip_counties_to_regions(frame, "CHN", {"FJ": box(0, 0, 10, 20), "HI": box(20, 0, 30, 10)}.get,
                                            clips)


def test_a_clip_that_leaves_the_county_nothing_is_refused():
    frame = _counties((A, "FJ", box(20, 0, 30, 10)))
    with pytest.raises(LookupError, match="leaves the county no ground"):
        boundaries.clip_counties_to_regions(frame, "CHN", {"FJ": box(0, 0, 10, 10)}.get,
                                            {A: ("CHN", "FJ", (25.0, 5.0))})


def test_the_clipped_to_region_rows_are_judgement_rows(tmp_path):
    for table in judgements.COLUMNS:
        shutil.copy(judgements.NOTES / table, tmp_path / table)
    with (tmp_path / "geometry_repairs.tsv").open("a", encoding="utf-8") as handle:
        handle.write(f"ovt\tclipped-to-region\tXXX\t{A}\tXX-FJ\t-\t-\t1.5 2.5\t-\t-\t-\t-\twhy\n")
    assert judgements.load(tmp_path)["OVERTURE_CLIPPED_TO_REGION"][A] == ("XXX", "XX-FJ", (1.5, 2.5))
    with (tmp_path / "geometry_repairs.tsv").open("a", encoding="utf-8") as handle:
        handle.write(f"ovt\tclipped-to-region\tXXX\t{B}\t-\t-\t-\t1.5 2.5\t-\t-\t-\t-\twhy\n")
    with pytest.raises(judgements.JudgementTableError, match="which is no region's code"):
        judgements.load(tmp_path)


# --- the national division code of the county's item ------------------------------------------------------------------

@pytest.mark.parametrize("value, code", [
    ("44 03", "CN-4403"), ("44 03 00", "CN-4403"), ("440300000000", "CN-4403"), ("4403", "CN-4403"),
    ("44 03 05", None), ("44", None), ("44 03 0", None), ("4403x", None), ("44 03 00 001 000", None),
])
def test_a_division_code_gives_the_tier_code_only_at_the_prefecture_level(value, code):
    assert secondlevel.division_code("CN", value) == code


def _answer(path, asked, items, bindings):
    query = secondlevel.DIVISION_CODES_QUERY % (" ".join(f"wd:{i}" for i in items), "P442", "P442")
    path.write_text(json.dumps({"asked": asked, "query": query, "bindings": bindings}), encoding="utf-8")


def _binding(item, code, rank="NormalRank", end=False):
    b = {"item": {"value": f"http://www.wikidata.org/entity/{item}"}, "code": {"value": code},
         "rank": {"value": f"http://wikiba.se/ontology#{rank}"}}
    if end:
        b["end"] = {"value": "2019-01-09T00:00:00Z"}
    return b


def test_the_stored_division_codes_are_the_current_ones_of_the_newest_answer(tmp_path):
    _answer(tmp_path / "CHN-p442-2026-12-01-r001-001.json", "2026-12-01", ["Q1", "Q2", "Q3"],
            [_binding("Q1", "44 03"), _binding("Q2", "37 12"), _binding("Q3", "63 02")])
    _answer(tmp_path / "CHN-p442-2026-12-23-r001-001.json", "2026-12-23", ["Q2", "Q3"],
            [_binding("Q2", "37 12", end=True), _binding("Q2", "37 01"), _binding("Q3", "63 02", "DeprecatedRank")])
    _answer(tmp_path / "ITA-p442-2026-12-23-r001-001.json", "2026-12-23", ["Q9"], [_binding("Q9", "99 99")])
    stored = secondlevel.stored_division_codes("CHN", tmp_path)
    assert stored == {"Q1": (("44 03",), "2026-12-01"), "Q2": (("37 01",), "2026-12-23"), "Q3": ((), "2026-12-23")}
    with pytest.raises(FileNotFoundError, match="--pull-division-codes BEL"):
        secondlevel.stored_division_codes("BEL", tmp_path)


def test_the_pull_asks_in_batches_and_never_overwrites_an_answer(tmp_path, monkeypatch):
    from src import planned

    monkeypatch.setattr(planned, "SPARQL_BATCH", 2)
    asked = []

    def sparql(http, query):
        asked.append(query)
        return [_binding("Q1", "44 03")] if "wd:Q1" in query else []

    paths = secondlevel.pull_division_codes("CHN", ["Q3", "Q1", "Q2", "Q1"], "2026-12-23", sparql=sparql,
                                            dest=tmp_path, sleep=lambda s: None)
    assert [p.name for p in paths] == ["CHN-p442-2026-12-23-r001-001.json", "CHN-p442-2026-12-23-r001-002.json"]
    assert "VALUES ?item { wd:Q1 wd:Q2 }" in asked[0] and "pq:P582" in asked[0] and "wikibase:rank" in asked[0]
    again = secondlevel.pull_division_codes("CHN", ["Q1"], "2026-12-23", sparql=sparql, dest=tmp_path,
                                            sleep=lambda s: None)
    assert [p.name for p in again] == ["CHN-p442-2026-12-23-r002-001.json"]
    assert secondlevel.stored_division_codes("CHN", tmp_path)["Q1"] == (("44 03",), "2026-12-23")
    with pytest.raises(ValueError, match="is not a Wikidata item"):
        secondlevel.pull_division_codes("CHN", ["X1"], "2026-12-23", sparql=sparql, dest=tmp_path)


class _Store:
    """Four Overture counties of China, three naming an item."""

    def __init__(self):
        self.counties = gpd.GeoDataFrame({"division": [A, B, C, D], "wikidata": ["Q1", "Q2", "", "Q4"]},
                                         index=[A, B, C, D], geometry=[box(i, 0, i + 1, 1) for i in range(4)],
                                         crs="EPSG:4326")

    def admin2_ovt(self, iso3):
        return self.counties

    def alpha3_to_alpha2(self):
        return {"CHN": "CN"}


def test_the_route_reads_the_code_of_the_countys_own_item(monkeypatch, tmp_path):
    _answer(tmp_path / "CHN-p442-2026-12-23-r001-001.json", "2026-12-23", ["Q1", "Q2"],
            [_binding("Q1", "44 03"), _binding("Q2", "44 03 05")])
    monkeypatch.setattr(secondlevel, "ITEM_PULLS", tmp_path)
    route = secondlevel.reference_route("ovt2-p442", "ovt")
    assert route.reads == frozenset({"Overture", "Wikidata"})
    secondlevel.check_routes([route, secondlevel.reference_route("gn2", "ovt")], "CHN")
    store = _Store()
    out = route.find(store, "CHN", store.counties)
    assert out[A].code == "CN-4403" and "has the division code 44 03 (P442, current)" in out[A].text
    assert out[B].code is None and "give no prefecture-level code" in out[B].text
    assert out[C].code is None and "names no Wikidata item" in out[C].text
    assert out[D].code is None and "no stored answer asked for" in out[D].text


# --- a card whose county names no item: its item by its division code ("By its division code", 2026-12-24) ----------

def test_a_tier_code_is_asked_in_every_form_that_reads_back_to_it():
    values = secondlevel.division_code_values("CN-4331")
    assert values == sorted(["4331", "43 31", "433100", "43 31 00", "433100000000", "43 31 00 000 000"])
    assert {secondlevel.division_code("CN", v) for v in values} == {"CN-4331"}
    with pytest.raises(ValueError, match="is not a tier code"):
        secondlevel.division_code_values("CN-XZ")


def _by_value(asked, sparql_answer):
    def sparql(http, query):
        asked.append(query)
        return [b for b in sparql_answer if f'"{b["code"]["value"]}"' in query]
    return sparql


def test_the_items_of_a_division_code_are_asked_by_value_stored_and_read_current_and_newest(tmp_path, monkeypatch):
    from src import planned

    monkeypatch.setattr(planned, "SPARQL_BATCH", 6)
    monkeypatch.setattr(secondlevel, "of_country", lambda iso3: [
        secondlevel.Unit("CN-4331", "CHN", "ovt", 2, C, "CN-HN", "autonomous prefecture", (109.7, 28.3))])
    asked = []
    first = [_binding("Q1", "43 31"), _binding("Q8", "43 31", end=True), _binding("Q9", "433100", "DeprecatedRank"),
             _binding("Q5", "44 03")]
    paths = secondlevel.pull_division_code_items("CHN", ["CN-4331", "CN-4403"], "2026-12-24",
                                                 sparql=_by_value(asked, first), dest=tmp_path, sleep=lambda s: None)
    assert [p.name for p in paths] == ["CHN-p442value-2026-12-24-r001-001.json",
                                       "CHN-p442value-2026-12-24-r001-002.json"]
    assert '"43 31"' in "".join(asked) and "ps:P442 ?code" in asked[0] and "pq:P582" in asked[0]
    # The value answers never mix with the item answers `stored_division_codes` reads.
    with pytest.raises(FileNotFoundError):
        secondlevel.stored_division_codes("CHN", tmp_path)
    assert secondlevel.division_code_items("CHN", tmp_path) == {"CN-4331": ("Q1",), "CN-4403": ("Q5",)}
    # A newer answer stands; a code it asked that no item holds now has none.
    secondlevel.pull_division_code_items("CHN", ["CN-4331"], "2026-12-25", sparql=_by_value([], []), dest=tmp_path,
                                         sleep=lambda s: None)
    assert secondlevel.division_code_items("CHN", tmp_path) == {"CN-4331": (), "CN-4403": ("Q5",)}
    assert secondlevel.division_code_items("ITA", tmp_path) == {}


def test_a_card_whose_county_names_no_item_takes_the_one_item_of_its_division_code(tmp_path, monkeypatch):
    held = {"CN-4401": secondlevel.Unit("CN-4401", "CHN", "ovt", 2, A, "CN-GD", "prefecture-level city", (0.5, 0.5)),
            "CN-4331": secondlevel.Unit("CN-4331", "CHN", "ovt", 2, C, "CN-HN", "autonomous prefecture", (2.5, 0.5)),
            "CN-4332": secondlevel.Unit("CN-4332", "CHN", "ovt", 2, D, "CN-HN", "autonomous prefecture", (3.5, 0.5))}
    monkeypatch.setattr(secondlevel, "units", lambda: held)
    monkeypatch.setattr(secondlevel, "of_country", lambda iso3: [u for u in held.values() if u.country == iso3])
    store = _Store()
    store.counties.loc[D, "wikidata"] = ""
    # Nothing stored: the cards whose county names no item are left out, as before.
    assert secondlevel.own_items(store, tmp_path) == {"CN-4401": "Q1"}
    # CN-4331's code is held by one item; CN-4332's by an item another card already is, so it stays out; a card whose
    # county names an item keeps it, whatever its code's answer says.
    from src import planned

    query = secondlevel.DIVISION_CODE_ITEMS_QUERY % ('"43 31" "43 32" "44 01"', "P442", "P442")
    planned._keep(tmp_path, "CHN-p442value-2026-12-24-r001-001", query,
                  [_binding("Q7", "43 31"), _binding("Q1", "43 32"), _binding("Q6", "44 01")], "2026-12-24")
    assert secondlevel.own_items(store, tmp_path) == {"CN-4401": "Q1", "CN-4331": "Q7"}


INFOBOX = """{{Infobox settlement
| name = Somewhere
| postal_code_type = [[Postal code of China|Postal code]]
| postal_code = 152500
| custom_label2_sec1 = Major [[List of ethnic groups in China|Nationalities]]
| custom_data2_sec1 = 440900
| custom_label4_sec1 = [[Administrative division codes of the People's Republic of China|Administrative division code]]
| custom_data4_sec1 = %s<ref>{{cite web|title=440100}}</ref><!-- 440200 -->
}}
'''Somewhere''' is a city.

== Administrative divisions ==
{| class="wikitable"
! [[Administrative division codes of the People's Republic of China|Division code]]
|-
| 449900
|}
"""


@pytest.mark.parametrize("value, found", [
    ("440300", [("custom_label4_sec1", "custom_data4_sec1", "440300")]),
    ("44 03 00", [("custom_label4_sec1", "custom_data4_sec1", "440300")]),
    ("440300000000", [("custom_label4_sec1", "custom_data4_sec1", "440300000000")]),
    ("", []),
])
def test_the_infobox_gives_a_division_code_only_under_a_label_naming_it(value, found):
    # The postal code, the other custom field and the body's table are never read, whatever their digits; nor the
    # reference and the comment beside the value.
    out = secondlevel.infobox_division_codes(INFOBOX % value)
    assert [(key, value_key, digits) for key, _label, value_key, digits in out] == found
    if found:
        assert out[0][1] == "Administrative division code"


def test_the_infobox_reads_the_other_label_forms_and_a_page_with_no_infobox_gives_nothing():
    yunnan = "{{Infobox settlement\n| subdivision_type2 = GB/T 2260\n| subdivision_name2 = [[530600]]\n}}\nText."
    blank = "{{Infobox settlement\n| blank1_name_sec2 = Division code\n| blank1_info_sec2 = 63 02 00\n}}\nText."
    assert [d for *_, d in secondlevel.infobox_division_codes(yunnan)] == ["530600"]
    assert [(k, v, d) for k, _l, v, d in secondlevel.infobox_division_codes(blank)] == [
        ("blank1_name_sec2", "blank1_info_sec2", "630200")]
    assert secondlevel.infobox_division_codes("No infobox here; division code 440300.") == []


TABLE = """'''Elsewhere''' is a city.
{| class="wikitable"
! colspan=4 | '''Map'''
|-
| colspan=4 | {{Image label|text=[[Somewhere|440000]]}}
|-
!! scope="col" rowspan=2 | [[Administrative division codes of the People's Republic of China|Division code]]<ref>{{cite web|title=449900}}</ref>
!! scope="col" rowspan=2 | English name
!! scope="col" rowspan=2 | Postal code
|- style="font-weight: bold"
! %s !! Elsewhere City
|| 519000
|-
| '''44 04 02''' || A District || 519000
|-
| style="text-align:left" | 440403 || Another District || 518000
|}
{| class="wikitable"
! Name !! [[Administrative division codes of the People's Republic of China|Division code]] !! Postal code
|-
| Elsewhere City || 450100 || 530000
|}
"""


@pytest.mark.parametrize("first, found", [
    ("440400", ["440400", "440402", "440403"]),
    ("440400000000", ["440400000000", "440402", "440403"]),
    ("Total", ["440402", "440403"]),
])
def test_a_division_code_table_is_read_in_its_first_column_only(first, found):
    # Never the postal codes beside them, the reference in the heading, the map's label, nor a table whose codes stand
    # in another column (the second, 450100).
    assert secondlevel.table_division_codes(TABLE % first) == found


def test_a_table_is_read_only_after_a_heading_that_opens_with_the_division_code():
    zhongshan = ("{| class=\"wikitable\"\n|+ Administrative divisions\n|-\n! scope=\"col\" | Division<br />code\n"
                 "! English name\n|- style=\"font-weight: bold\"\n| 442000\n! Zhongshan City\n|}")
    assert secondlevel.table_division_codes(zhongshan) == ["442000"]
    before = "{| class=\"wikitable\"\n|-\n| 442000\n|-\n! Division code\n|-\n| 442001\n|}"
    assert secondlevel.table_division_codes(before) == ["442001"]
    assert secondlevel.table_division_codes("No table; division code 440300.") == []


def _mirror(dest, pages):
    """A mirror holding one English page per item: {item: (pageid, revid, wikitext)}."""
    (dest / "en").mkdir(parents=True)
    rows = ["code\tcountry\titem\twiki\ttitle\tpageid\trevid\tfile\twhy"]
    for n, (item, (pageid, revid, text)) in enumerate(sorted(pages.items())):
        (dest / "en" / f"{pageid}.json").write_text(json.dumps(
            {"wiki": "en", "title": f"Page {item}", "pageid": pageid, "revid": revid, "wikitext": text}),
            encoding="utf-8")
        rows.append(f"CN-990{n}\tCHN\t{item}\ten\tPage {item}\t{pageid}\t{revid}\ten/{pageid}.json\tenglish")
    (dest / "index.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8")


def test_the_infobox_route_reads_the_code_of_the_article_of_the_countys_own_item(tmp_path):
    # The fixture's body table gives 449900: as the infobox's, where they agree.
    agreeing = (INFOBOX % "440300").replace("449900", "440300")
    _mirror(tmp_path, {"Q1": (11, 101, agreeing), "Q2": (12, 102, INFOBOX % "440305")})
    route = secondlevel.reference_route("wp-division", "ovt")
    assert route.reads == frozenset({"Wikipedia"})
    assert secondlevel.reference_route("wp-division", "gadm").reads == frozenset({"Wikipedia", "Overture"})
    for other in ("ovt2-p442", "gn2"):
        secondlevel.check_routes([route, secondlevel.reference_route(other, "ovt")], "CHN")
    store = _Store()
    out = secondlevel._find_by_infobox_division_code(store, "CHN", store.counties, dest=tmp_path)
    assert out[A].code == "CN-4403"
    assert out[A].text.endswith(
        "has the English article `Page Q1` (wiki:en:11@101): its infobox gives the division code 440300 "
        "(`custom_data4_sec1`, labelled `Administrative division code`); its division-code table gives the division "
        "code 440300 in a row's first cell: CN-4403, its first 4 digits")
    # An infobox giving a county's code is a county's article, whatever its table says.
    assert out[B].code is None and out[B].text.endswith(
        "gives the division codes 440305, 449900, which give the code CN-4499 and no prefecture-level code")
    assert out[C].code is None and "names no Wikidata item" in out[C].text
    assert out[D].code is None and "hold no English article" in out[D].text
    # The revision the index names, never a newer file: a page the store holds at another revision gives nothing.
    (tmp_path / "en" / "11.json").write_text(json.dumps({"wiki": "en", "title": "Page Q1", "pageid": 11,
                                                         "revid": 999, "wikitext": INFOBOX % "440300"}),
                                             encoding="utf-8")
    out = secondlevel._find_by_infobox_division_code(store, "CHN", store.counties, dest=tmp_path)
    assert out[A].code is None and "the store does not hold" in out[A].text


def test_the_route_reads_a_table_where_the_infobox_gives_none_and_a_page_giving_two_codes_gives_none(tmp_path):
    no_code = "{{Infobox settlement\n| name = Elsewhere\n| postal_code = 519000\n}}\n"
    _mirror(tmp_path, {"Q1": (11, 101, no_code + TABLE % "440400"),           # Zhuhai's shape
                       "Q2": (12, 102, INFOBOX % "440300"),                   # infobox 440300, table 449900
                       "Q9": (19, 109, no_code)})
    store = _Store()
    store.counties.loc[D, "wikidata"] = "Q9"
    out = secondlevel._find_by_infobox_division_code(store, "CHN", store.counties, dest=tmp_path)
    assert out[A].code == "CN-4404" and out[A].text.endswith(
        ": its division-code table gives the division code 440400 in a row's first cell: CN-4404, its first 4 digits")
    assert out[B].code is None and out[B].text.endswith(
        "gives the division codes 440300, 449900, which give the codes CN-4403, CN-4499")
    assert out[D].code is None and out[D].text.endswith("gives no division code in its infobox or a division-code table")


def test_a_route_disagreeing_with_an_agreeing_pair_does_not_unkey_the_unit_and_two_agreeing_pairs_must_agree():
    # Panjin: GeoNames and Wikidata give CN-2111, its article CN-2113. Zhuhai: only Wikidata and the article.
    routes = {n: secondlevel.Route(n, frozenset({n}), None) for n in ("gn2", "ovt2-p442", "wp-division")}
    pairs = [[routes["gn2"], routes["ovt2-p442"]], [routes["ovt2-p442"], routes["wp-division"]],
             [routes["gn2"], routes["wp-division"]]]

    def answers(gn2, p442, wp):
        return {n: {"u": secondlevel.Answer(code, "said")} for n, code in
                (("gn2", gn2), ("ovt2-p442", p442), ("wp-division", wp))}

    one, two, _ = secondlevel._agreed(pairs, answers("CN-2111", "CN-2111", "CN-2113"), "u")
    assert one.code == two.code == "CN-2111"
    one, two, _ = secondlevel._agreed(pairs, answers(None, "CN-4404", "CN-4404"), "u")
    assert one.code == two.code == "CN-4404"
    one, two, _ = secondlevel._agreed(pairs, answers("CN-2111", None, "CN-2111"), "u")
    assert one.code == two.code == "CN-2111"
    # Three routes, three codes: no pair agrees. (Two pairs agreeing on different codes needs four routes.)
    one, two, _ = secondlevel._agreed(pairs, answers("CN-2111", "CN-2112", "CN-2113"), "u")
    assert (one.code, two.code) == ("CN-2111", "CN-2112")


def test_geonames_admin2_codes_of_four_digits_reach_the_register_check(monkeypatch):
    entry = secondlevel.Admin2Entry("CN.30.4403", 1795565, (0.5, 0.5), "geonames:1795565")
    monkeypatch.setattr(secondlevel, "geonames_admin2", lambda alpha2: [entry])
    store = _Store()
    out = secondlevel._find_by_admin2_point(store, "CHN", store.counties)
    assert out[A].code == "CN-4403" and out[B].code is None


# --- ground that is no card -------------------------------------------------------------------------------------------

TIER = f"{UNITS_HEADER}\nCN-4403\tCHN\tovt\t2\t{A}\tCN-GD\tprefecture-level city\t0.5\t0.5\tcoded\n"


def test_ground_that_is_no_card_may_be_an_overture_localadmin_or_a_county_of_the_tier():
    rows = (f"CHN\t-\tovt\tlocaladmin\t{B}\t1.5\t0.5\ta city directly under a province\n"
            f"CHN\t-\tovt\t2\t{C}\t2.5\t0.5\ta county that is no unit of the tier\n"
            f"CHN\tCN-BJ\tovt\t2\t{D}\t3.5\t0.5\ta municipality\n")
    gaps = secondlevel.parse_gaps(f"{HEADER}\n{rows}", tier=secondlevel.parse(TIER))
    assert [(g.key, g.level, g.is_card) for g in gaps.values()] == [
        (f"ovt:{B}", "localadmin", False), (f"ovt:{C}", 2, False), ("CN-BJ", 2, True)]
    with pytest.raises(secondlevel.SecondLevelTableError, match="not ovt county"):
        secondlevel.parse_gaps(f"{HEADER}\nCHN\t-\tovt\tcounty\t{B}\t1.5\t0.5\twhy\n")


def test_a_county_listed_as_ground_that_is_no_card_does_not_hold_its_own_point(monkeypatch):
    class Store(_Store):
        def adm1_codes(self, iso3, source):
            from src.codes import Level, RegionCode

            return [RegionCode(value="CN-XJ", level=Level.ADM1, country="CHN")]

        def subdivision_source(self, iso3):
            return "ovt"

        def subdivision_frame(self, iso3):
            return gpd.GeoDataFrame(index=["CN-XJ"], geometry=[box(-1, -1, 5, 2)], crs="EPSG:4326")

        def country_geometry(self, iso3):
            return box(-1, -1, 5, 2)

    route = secondlevel.Route("p", frozenset({"x"}), lambda store, iso3, units: {
        u: secondlevel.Answer(None, "nothing") for u in units.index})
    other = secondlevel.Route("q", frozenset({"y"}), route.find)
    monkeypatch.setattr(secondlevel, "units", lambda: {})
    listed = secondlevel.parse_gaps(f"{HEADER}\nCHN\t-\tovt\t2\t{C}\t2.5\t0.5\tgrey\n"
                                    f"CHN\t-\tovt\tlocaladmin\t{B}\t2.6\t0.5\tgrey\n")
    _, _, left_out = secondlevel.measure_tier(Store(), "CHN", "prefecture-level city", [route, other], listed,
                                              dataset="ovt")
    assert [line for line in left_out if line.startswith("gap ")] == [
        f"gap ovt:{B}: ground that is no card by its row in {secondlevel.GAPS_TABLE}, but its point 2.6 0.5 lies in "
        f"{C}: cut it out of the unit (`geometry_repairs.tsv`, `ovt county-cut`) or mend the row"]


def test_ground_that_is_no_card_with_its_point_outside_the_countrys_outline_is_reported(monkeypatch):
    """The tier's gap is cut from the country's outline: a point past it, in ground another dataset draws, is in no
    part of the gap, and the map refuses the row; the measurement says so first (Baiyang, 2026-12-24)."""
    class Store(_Store):
        def adm1_codes(self, iso3, source):
            from src.codes import Level, RegionCode

            return [RegionCode(value="CN-XJ", level=Level.ADM1, country="CHN")]

        def subdivision_source(self, iso3):
            return "ovt"

        def subdivision_frame(self, iso3):
            return gpd.GeoDataFrame(index=["CN-XJ"], geometry=[box(-1, -1, 5, 2)], crs="EPSG:4326")

        def country_geometry(self, iso3):
            return box(-1, -1, 4, 2)

    route = secondlevel.Route("p", frozenset({"x"}), lambda store, iso3, units: {
        u: secondlevel.Answer(None, "nothing") for u in units.index})
    other = secondlevel.Route("q", frozenset({"y"}), route.find)
    monkeypatch.setattr(secondlevel, "units", lambda: {})
    listed = secondlevel.parse_gaps(f"{HEADER}\nCHN\t-\tovt\tlocaladmin\t{B}\t4.5\t0.5\tgrey\n"
                                    f"CHN\t-\tovt\t2\t{C}\t2.5\t0.5\tgrey\n")
    _, _, left_out = secondlevel.measure_tier(Store(), "CHN", "prefecture-level city", [route, other], listed,
                                              dataset="ovt")
    assert [line for line in left_out if line.startswith("gap ")] == [
        f"gap ovt:{B}: ground that is no card by its row in {secondlevel.GAPS_TABLE}, but its point 4.5 0.5 lies "
        f"outside CHN's outline, which the tier's gap is cut from: move the point to the centre of the largest circle "
        f"inside its ground in the gap"]


# --- China's rows, as they stand --------------------------------------------------------------------------------------

def test_chinas_province_cards_are_overtures_with_tanggula_moved_back_and_aksai_chin_no_unit():
    sources = tomllib.loads(Path("subdivision_sources.toml").read_text(encoding="utf-8"))
    assert sources["country"]["CHN"] == "ovt"
    assert boundaries.OVERTURE_COUNTRY_NOT_UNITS["CHN"] == ("Q230830",)
    moved = {giver: entries for giver, entries in boundaries.OVERTURE_GROUND_MOVED.items() if entries[0][0] == "CHN"}
    nagqu, haixi = "10d5b265-1bad-4ce8-9a59-9471d3ca299c", "4302aeb3-d5d8-423c-af19-d96910055865"
    assert moved[nagqu] == (("CHN", haixi, ("gadm", 3, "CHN.21.2.2_1"), (92.01667, 33.58333)),)
    assert moved[KARAMAY] == (("CHN", TACHENG, ("part", None, KARAMAY), (85.12898, 46.92341)),
                              ("CHN", TACHENG, ("part", None, KARAMAY), (85.97663, 46.54481)))
    folded = sorted(entries[0][1] for giver, entries in moved.items() if entries[0][2] == ("ovt", None, giver))
    assert folded == ["85d3cf17-8c46-4d67-b0dd-c29a064de0c3", "d3f303c8-146c-4828-a4fd-dfa8525241ed"]


def test_chinas_tier_is_332_units_in_four_kinds_with_the_municipalities_and_33_grounds_that_are_no_card():
    tier = [u for u in secondlevel.load().values() if u.country == "CHN"]
    assert len(tier) == 332 and {u.dataset for u in tier} == {"ovt"}
    kinds = {}
    for u in tier:
        kinds[u.category] = kinds.get(u.category, 0) + 1
    assert kinds == {"prefecture-level city": 292, "autonomous prefecture": 30, "prefecture": 7, "league": 3}
    assert all(u.code.startswith("CN-") and len(u.code) == 7 for u in tier)
    provisional = {code for (country, dataset, _unit), code in judgements.provisional_units().items()
                   if (country, dataset) == ("CHN", "ovt")}
    assert {u.code for u in tier} <= provisional and len(provisional) == 332
    gaps = [g for g in secondlevel.load_gaps(tier=secondlevel.load()).values() if g.country == "CHN"]
    assert sorted(g.card for g in gaps if g.is_card) == ["CN-BJ", "CN-CQ", "CN-SH", "CN-TJ"]
    # Shanghai's region leaves out its farms in Jiangsu and Anhui, which only its Baoshan District holds.
    shanghai = next(g for g in gaps if g.card == "CN-SH")
    assert "22708c13-6e5f-4fbd-a41d-472fb77905b2" in str(shanghai.unit).split()
    others = [g for g in gaps if not g.is_card]
    assert sorted((g.dataset, str(g.level)) for g in others) == [("ovt", "2")] * 2 + [("ovt", "localadmin")] * 31


def test_chinas_thirteen_counties_outside_their_province_are_clipped_to_it_xiamen_and_haikou_among_them():
    clipped = {county: entry for county, entry in boundaries.OVERTURE_CLIPPED_TO_REGION.items() if entry[0] == "CHN"}
    assert len(clipped) == 13
    # Lhasa's ground outside Tibet is the Golmud Tibet-Qinghai Industrial Park, land Tibet runs: Tibet's card takes it
    # ("Lhasa, who runs it", 2026-12-24), so Lhasa's county is not clipped.
    assert "6487fb22-aacd-4c5c-bff3-ff3140bb4744" not in clipped
    assert boundaries.OVERTURE_UNASSIGNED_GROUND["CN-XZ"] == ((95.1212, 36.3173), (95.05, 36.27, 95.19, 36.36))
    assert clipped["272eb949-bc97-4a43-b0e2-f4d3d901cc24"][1] == "CN-FJ"        # Xiamen
    assert clipped["2ec7ec6a-0dfc-4035-b508-ce3018d049b0"][1] == "CN-HI"        # Haikou
    tier = {u.unit: u for u in secondlevel.load().values() if u.country == "CHN"}
    assert {tier[c].parent for c in clipped} == {r for _, r, _ in clipped.values()}
    assert all(tier[c].parent == r for c, (_, r, _) in clipped.items())
